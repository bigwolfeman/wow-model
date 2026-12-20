"""Recurrent PPO self-play trainer for the arena (2v2 / 3v3), in the spirit of OpenAI Five: train_arena.py's torso and
heads with one LSTM layer between them, trained on sequence chunks.

Everything that is not about the recurrence is train_arena.py's and imported from there: the engine setup (make_sim),
the action order (env_action), the comps / --teams pool, the play statistics, the PFSP league and the opponent slots,
checkpoints, progress.csv / play.jsonl columns. The differences:

  * Network: torso (as ArenaPolicy) -> one LSTM layer (--lstm-hidden, default --hidden) -> the ArenaPolicy heads
    (target slot, per-class ability, move, face, per-class value; the STOP logic and the stop-to-cast table). The
    heads read [LSTM output, torso output] (a skip connection, --no-lstm-skip turns it off): the heads keep the
    feed-forward features, so the recurrent policy starts where the feed-forward one does and the gradient reaches the
    torso without going through the LSTM's gates.
  * State: one (h, c) per agent (env x unit), zero at the start of an episode. The engine resets an env on done, so the
    state of every unit of a done env is zeroed right after the step. Dead units keep their slot (and a state) until
    the match ends, as in train_arena: their steps carry the team reward (value targets) but not the policy loss.
  * Rollout: ppo.rollout steps (64) cut into chunks of ppo.bptt steps (16); the state at the start of every chunk is
    kept.
  * PPO: minibatches of whole chunks of learner agents; each chunk is re-run through the LSTM with the current weights
    from its stored start state, zeroing the state where an episode starts inside the chunk. GAE as in train_arena
    (gamma 1, lambda 0.95) with the values the rollout computed.
  * Opponents: every pool opponent model (the PFSP league slots, or the recent snapshots) keeps the states of the
    agents it drives; they are zeroed on done and when the slot loads another snapshot. Evaluation against the bots and
    the recorded replays carry the state through the match.
  * Checkpoints: the same files and keys as train_arena (ckpt_latest.pt, ckpt_itNNNNN.pt milestones for the league),
    with config["arch"] = "lstm"; the league only loads milestones of the same architecture. States are not saved:
    a resume starts from zero states (and drops the log rows written after the checkpoint).
  * Extra config: model.lstm_hidden, model.lstm_skip, model.forget_bias, ppo.bptt, record.sampled and init_from
    (a warm start; a train_arena checkpoint is grafted so the policy first acts exactly as it did).
    Hydra config: configs/train/arena_lstm.yaml.

  python python/train_arena_lstm.py run=l_smoke teams=[rogue+mage+warrior] envs=64 device=cpu amp=none model.hidden=64 max_iters=3
  python python/train_arena_lstm.py run=arena4l comps=[rogue+mage+priest:rogue+mage+priest] envs=1536 league=pfsp

Design notes, measured throughput and memory, launch lines: docs/lstm.md.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402
from duelgym.league import League, OpponentSlots  # noqa: E402
from duelgym.sampling import StackedActors, categorical  # noqa: E402
from trainkit import config as tc  # noqa: E402
from trainkit.ckpt import Checkpoints, arch_kw, compile_rules_of, prune_replays  # noqa: E402
from trainkit.loop import PhaseClock, ReviewHook, StatSum, Updater, drive, gae  # noqa: E402
from trainkit.tracking import Tracker  # noqa: E402

import train_arena as ta  # noqa: E402
from train_arena import (LAZY, NEG, PLAY, PairStats, PlayStats, T_N, class_bots, comp_name, env_action,  # noqa: E402
                         parse_comps, parse_teams, save_atomic, slot_class_indices, team_name)

ARCH = "lstm"


# ---------------------------------------------------------------------------------------------------------------------
# the arena sims: train_arena's, with the --max-s time limit
# ---------------------------------------------------------------------------------------------------------------------
def max_ticks_of(args) -> int:
    """train_arena.max_ticks_of: the max_s time limit in ticks of the run's own tick."""
    return ta.max_ticks_of(args)


def make_sim(R, args, n, **kw):
    """train_arena.make_sim (training and evaluation sims; the time limit comes from args.max_s)."""
    return ta.make_sim(R, args, n, **kw)


def sim_kw_of(args) -> dict:
    """train_arena.sim_kw_of (the arena layout, rules and timing, for the recorder)."""
    return ta.sim_kw_of(args)


# ---------------------------------------------------------------------------------------------------------------------
# network
# ---------------------------------------------------------------------------------------------------------------------
class LSTMCore(nn.Module):
    """One LSTM layer (nn.LSTM's gate order i, f, g, o) whose state is zeroed where an episode starts.

    The input projection of a whole chunk is one matmul, the recurrence a loop over the chunk's steps. The state and
    the gate arithmetic stay fp32; under bf16 autocast only the two matmuls run in bf16."""

    def __init__(self, n_in: int, n_hidden: int, forget_bias: float = 1.0):
        super().__init__()
        L = n_hidden
        self.n_hidden = L
        self.w_ih = nn.Parameter(torch.empty(4 * L, n_in))
        self.w_hh = nn.Parameter(torch.empty(4 * L, L))
        self.bias = nn.Parameter(torch.zeros(4 * L))
        k = 1.0 / math.sqrt(L)
        nn.init.uniform_(self.w_ih, -k, k)                 # nn.LSTM's default for the input weights
        with torch.no_grad():
            for j in range(4):                             # orthogonal recurrent weights per gate
                nn.init.orthogonal_(self.w_hh[j * L:(j + 1) * L])
            self.bias[L:2 * L] = forget_bias               # forget-gate bias 1: keep the memory by default

    def cell(self, xg: torch.Tensor, h: torch.Tensor, c: torch.Tensor):
        g = (xg + F.linear(h, self.w_hh)).float()
        i, f, gg, o = g.chunk(4, -1)
        c = torch.sigmoid(f) * c + torch.sigmoid(i) * torch.tanh(gg)
        h = torch.sigmoid(o) * torch.tanh(c)
        return h, c

    def forward(self, x: torch.Tensor, state, first: torch.Tensor | None = None):
        """x [T, B, n_in]; state (h, c), each [B, L] fp32; first [T, B]: 1 where step t starts an episode (the state is
        zeroed before that step). Returns the outputs [T, B, L] (fp32) and the state after the last step."""
        h, c = state
        xg = F.linear(x, self.w_ih, self.bias)
        outs = []
        for t in range(x.shape[0]):
            if first is not None:
                keep = (1.0 - first[t].float()).unsqueeze(-1)
                h, c = h * keep, c * keep
            h, c = self.cell(xg[t], h, c)
            outs.append(h)
        return torch.stack(outs), (h, c)


class ArenaLSTMPolicy(nn.Module):
    """train_arena.ArenaPolicy with an LSTM core: torso -> LSTM -> the same heads.

    The heads read z = [LSTM output, torso output] with the skip connection (default), else the LSTM output alone.
    Target head per class over the T_N slots of the unit's frame (masked by entry 0 of each mask row), the chosen slot's
    embedding plus the class of the unit in it, per-class ability heads masked by the chosen slot's row (+ STOP while
    casting), move and face heads conditioned on (slot, ability), the stand-to-cast rule, per-class values."""

    STOP_PRIOR = -4.0

    def __init__(self, obs_dim: int, n_classes: int, hidden: int = 1024, lstm_hidden: int | None = None, emb: int = 32,
                 cast_idx: int = -1, slot_cls_idx: list[int] | None = None, skip: bool = True, *,
                 torso_layers: int = 3, head_hidden: int | None = None, stop_prior: float = STOP_PRIOR,
                 head_init_gain: float = 0.01, value_init_gain: float = 1.0, forget_bias: float = 1.0):
        """Keyword defaults: upstream's architecture (for checkpoints from before the Hydra configs); the trainer
        passes every value from model/."""
        super().__init__()
        from train_selfplay import mlp_torso
        hh = hidden // 2 if head_hidden is None else head_hidden
        L = int(lstm_hidden or hidden)
        self.n_classes = n_classes
        self.cast_idx = cast_idx
        self.hidden, self.lstm_hidden, self.skip = hidden, L, bool(skip)
        self.n_ab = core.MASK_DIM + (1 if cast_idx >= 0 else 0)
        self.torso = mlp_torso(obs_dim, hidden, torso_layers)
        self.core = LSTMCore(hidden, L, forget_bias)
        Z = L + hidden if self.skip else L
        self.zdim = Z
        self.target = nn.Linear(Z, n_classes * T_N)
        self.tg_emb = nn.Embedding(n_classes * T_N, emb)
        self.tg_cls = nn.Linear(n_classes, emb, bias=False)   # the class of the unit in the chosen slot
        self.ability = nn.Linear(Z + emb, n_classes * self.n_ab)
        self.ab_emb = nn.Embedding(n_classes * self.n_ab, emb)
        self.move = nn.Sequential(nn.Linear(Z + 2 * emb, hh), nn.ReLU(), nn.Linear(hh, core.N_MOVE))
        self.face = nn.Sequential(nn.Linear(Z + 2 * emb, hh), nn.ReLU(), nn.Linear(hh, core.N_FACE))
        self.value = nn.Linear(Z, n_classes)
        for m in (self.target, self.ability, self.move[-1], self.face[-1]):
            nn.init.orthogonal_(m.weight, head_init_gain)
            nn.init.zeros_(m.bias)
        if cast_idx >= 0:
            with torch.no_grad():
                self.ability.bias.view(n_classes, self.n_ab)[:, core.MASK_DIM] = stop_prior
        nn.init.orthogonal_(self.value.weight, value_init_gain)
        nn.init.zeros_(self.value.bias)
        self.register_buffer("stop_cast", torch.zeros(n_classes, self.n_ab, dtype=torch.bool))
        idx = slot_cls_idx if slot_cls_idx is not None else [0] * (T_N * n_classes)
        self.register_buffer("slot_cls_idx", torch.as_tensor(idx, dtype=torch.long))
        self.use_slot_cls = slot_cls_idx is not None
        # abilities reset by tools/revive_abilities.py: their head output is an offset on the others' normaliser
        self.register_buffer("rel_ab", torch.zeros(n_classes, self.n_ab, dtype=torch.bool))

    def _load_from_state_dict(self, state_dict, prefix, *args, **kwargs):
        state_dict.setdefault(prefix + "rel_ab", torch.zeros_like(self.rel_ab))   # checkpoints before 2026-10-11
        super()._load_from_state_dict(state_dict, prefix, *args, **kwargs)

    # ---- state ----
    def initial_state(self, n: int, device=None):
        """Zero (h, c) for n agents (fp32)."""
        dev = device if device is not None else self.value.weight.device
        return (torch.zeros(n, self.lstm_hidden, device=dev), torch.zeros(n, self.lstm_hidden, device=dev))

    # ---- body ----
    def features(self, obs: torch.Tensor, state, first: torch.Tensor | None = None):
        """obs [T, B, D] -> the heads' input z [T * B, zdim] (time-major) and the state after the last step."""
        T_, B = obs.shape[0], obs.shape[1]
        x = self.torso(obs.reshape(T_ * B, obs.shape[-1]))
        y, state = self.core(x.view(T_, B, -1), state, first)
        y = y.reshape(T_ * B, -1)
        z = torch.cat([y.to(x.dtype), x], -1) if self.skip else y
        return z, state

    def heads(self, z, obs, cls, masks, action=None, greedy=False, floor=0.0):
        """ArenaPolicy.act after its torso, on features z [B, zdim]: obs [B, D] (class one-hots of the slots, the cast
        flag), cls [B], masks [B, T_N, MASK_DIM] bool; action [B, 4] = (target slot, ability, move, face) or None to
        sample. Returns action, log-prob, entropy, value; with floor > 0 (--ab-floor) also the ta.ability_floor term
        of each row."""
        B = z.shape[0]
        h = z
        # ---- target slot: one the engine allows (entry 0 of its mask row) ----
        tg = self.target(h).view(B, self.n_classes, T_N).gather(1, cls.view(B, 1, 1).expand(B, 1, T_N)).squeeze(1)
        tg = tg.masked_fill(~masks[:, :, 0], NEG)
        a_tg, lp_tg, en_tg = categorical(tg, None if action is None else action[:, 0], greedy)
        e_tg = self.tg_emb(cls * T_N + a_tg)
        if self.use_slot_cls:   # the chosen unit's class: "enemy 0" is a different class in different comps
            nc = self.n_classes
            sc = obs.index_select(1, self.slot_cls_idx).view(B, T_N, nc)
            e_tg = e_tg + self.tg_cls(sc.gather(1, a_tg.view(B, 1, 1).expand(B, 1, nc)).squeeze(1).to(e_tg.dtype))
        mask = masks.gather(1, a_tg.view(B, 1, 1).expand(B, 1, masks.shape[-1])).squeeze(1)
        # ---- ability for that target ----
        ht = torch.cat([h, e_tg.to(h.dtype)], -1)
        ab = self.ability(ht).view(B, self.n_classes, self.n_ab)
        ab = ab.gather(1, cls.view(B, 1, 1).expand(B, 1, self.n_ab)).squeeze(1)
        casting = None
        if self.cast_idx >= 0:
            casting = obs[:, self.cast_idx] > 0.5
            mask = torch.cat([mask, casting.unsqueeze(1)], 1)
        rel = self.rel_ab[cls]
        ab = ta.ability_logits(ab, rel, mask)
        a_ab, lp_ab, en_ab = categorical(ab, None if action is None else action[:, 1], greedy)
        hm = torch.cat([h, e_tg.to(h.dtype), self.ab_emb(cls * self.n_ab + a_ab).to(h.dtype)], -1)
        mv, fc = self.move(hm), self.face(hm)
        stand = self.stop_cast[cls, a_ab]                               # a cast-time spell: stand to cast it
        if casting is not None:
            stand = stand & ~casting
        mv = mv.masked_fill(stand.unsqueeze(1) & (torch.arange(core.N_MOVE, device=mv.device) != 0), NEG)
        if casting is not None:
            stop = a_ab == core.MASK_DIM
            keep = casting & ~stop
            mv = mv.masked_fill(keep.unsqueeze(1) & (torch.arange(core.N_MOVE, device=mv.device) != 0), NEG)
            mv = mv.masked_fill(stop.unsqueeze(1) & (torch.arange(core.N_MOVE, device=mv.device) == 0), NEG)
            fc = fc.masked_fill(keep.unsqueeze(1) & (torch.arange(core.N_FACE, device=fc.device) == 2), NEG)
        a_mv, lp_mv, en_mv = categorical(mv, None if action is None else action[:, 2], greedy)
        a_fc, lp_fc, en_fc = categorical(fc, None if action is None else action[:, 3], greedy)
        if action is None:
            action = torch.stack([a_tg, a_ab, a_mv, a_fc], -1)
        v = self.value(h).gather(1, cls.view(B, 1)).squeeze(1)
        out = (action, lp_tg + lp_ab + lp_mv + lp_fc, en_tg + en_ab + en_mv + en_fc, v)
        if floor > 0:   # the ability head alone: the torso, the LSTM and the target embeddings are detached
            abf = self.ability(ht.detach()).view(B, self.n_classes, self.n_ab)
            abf = abf.gather(1, cls.view(B, 1, 1).expand(B, 1, self.n_ab)).squeeze(1)
            out = out + (ta.ability_floor(ta.ability_logits(abf, rel, mask), mask & rel, floor),)
        return out

    # ---- one decision / a chunk ----
    def act(self, obs, cls, masks, state, action=None, greedy=False):
        """One decision of B agents: obs [B, D], cls [B], masks [B, T_N, MASK_DIM] bool, state (h, c) [B, L] each.
        Returns action [B, 4], log-prob, entropy, value and the new state. The caller zeroes the state of an agent
        whose episode ended (the env resets on done)."""
        z, state = self.features(obs.unsqueeze(0), state)
        a, lp, en, v = self.heads(z, obs, cls, masks, action, greedy)
        return a, lp, en, v, state

    def act_seq(self, obs, cls, masks, state, first, action, floor=0.0):
        """Score a chunk of T steps of B agents: obs [T, B, D], cls [T, B], masks [T, B, T_N, MASK_DIM], state at the
        chunk start, first [T, B] (episode starts), action [T, B, 4]. Returns log-prob, entropy, value, each [T * B]
        (time-major, step t of sequence b at t * B + b); with floor > 0 also the ability_floor term."""
        T_, B = obs.shape[0], obs.shape[1]
        z, _ = self.features(obs, state, first)
        out = self.heads(z, obs.reshape(T_ * B, -1), cls.reshape(T_ * B), masks.reshape(T_ * B, *masks.shape[2:]),
                         action.reshape(T_ * B, -1), floor=floor)
        return out[1:]

    def value_of(self, obs, cls, state):
        """Values for obs [B, D] after state (the state is not advanced)."""
        z, _ = self.features(obs.unsqueeze(0), state)
        return self.value(z).gather(1, cls.view(-1, 1)).squeeze(1)

    def forward(self, obs, cls, masks, h, c):
        """Flat signature for torch.func (the stacked opponents): a sampled action and the new (h, c)."""
        a, _, _, _, (h, c) = self.act(obs, cls, masks, (h, c))
        return a, h, c


def make_policy_for(names: list[str], R, hidden: int, dev, lstm_hidden: int | None = None, skip: bool = True,
                    stop_cast: bool = True, slot_class: bool = True, **model_kw) -> ArenaLSTMPolicy:
    """An ArenaLSTMPolicy for an observation layout (names), as the trainer builds it; any number of classes.
    model_kw: the rest of the model/ config."""
    from train_selfplay import stop_cast_table
    nc = int(R.n_classes)
    m = ArenaLSTMPolicy(len(names), nc, hidden, lstm_hidden, cast_idx=names.index("self.casting"),
                        slot_cls_idx=slot_class_indices(names, nc) if slot_class else None, skip=skip,
                        **model_kw).to(dev)
    if stop_cast:
        m.stop_cast.copy_(stop_cast_table(R, m.n_ab).to(dev))
    return m


HEAD_INPUT_WEIGHTS = ("target.weight", "ability.weight", "move.0.weight", "face.0.weight", "value.weight")


def graft_feedforward(pol: ArenaLSTMPolicy, ff_state: dict):
    """Start the recurrent policy from a train_arena (feed-forward ArenaPolicy) state dict of the same --hidden and
    observation layout: the torso, embeddings, heads and values are copied, and the heads' weights on the LSTM part of
    their input start at zero, so the policy acts exactly as the feed-forward one until training gives the memory a
    say (the spirit of OpenAI Five's "surgery"). Needs the skip connection."""
    if not pol.skip:
        raise ValueError("grafting a feed-forward policy needs the skip connection (drop --no-lstm-skip)")
    sd = pol.state_dict()
    L = pol.lstm_hidden
    ff_state = {"rel_ab": torch.zeros_like(sd["rel_ab"]), **ff_state}   # feed-forward checkpoints before 2026-10-11
    mine = {k for k in sd if not k.startswith("core.")}
    if mine != set(ff_state):
        raise ValueError(f"not a matching ArenaPolicy state dict (differs in {sorted(mine ^ set(ff_state))[:6]})")
    out = {}
    for k, v in sd.items():
        if k.startswith("core."):
            out[k] = v
            continue
        w = ff_state[k].to(device=v.device, dtype=v.dtype)
        if k in HEAD_INPUT_WEIGHTS:
            w = torch.cat([torch.zeros(v.shape[0], L, dtype=v.dtype, device=v.device), w], 1)
        if w.shape != v.shape:
            raise ValueError(f"{k}: {tuple(w.shape)} does not fit {tuple(v.shape)} (another --hidden?)")
        out[k] = w
    pol.load_state_dict(out)


def arch_of(cfg: dict) -> tuple:
    """What must match for a checkpoint to load into this trainer's model."""
    return (cfg.get("arch"), cfg.get("obs_dim"), cfg.get("n_classes"), cfg.get("hidden"), cfg.get("lstm_hidden"),
            bool(cfg.get("lstm_skip", True)))


def load_policy(path, dev="cpu", stop_cast: bool | None = None):
    """(policy, config) from a train_arena_lstm checkpoint (for tools and tests)."""
    ck = torch.load(path, map_location=dev, weights_only=False)
    cfg = ck["config"]
    if cfg.get("arch") != ARCH:
        raise ValueError(f"{path}: not a train_arena_lstm checkpoint (arch {cfg.get('arch')})")
    R, _, _ = compile_rules_of(cfg)   # its ruleset and its server-timing globals
    pol = make_policy_for(cfg["obs_names"], R, cfg["hidden"], dev, cfg["lstm_hidden"], cfg.get("lstm_skip", True),
                          stop_cast=False, **arch_kw(cfg, arena=True))
    pol.load_state_dict(ck["policy"])   # stop_cast is a buffer: saved with the weights
    pol.eval()
    return pol, cfg


# ---------------------------------------------------------------------------------------------------------------------
# opponents with states
# ---------------------------------------------------------------------------------------------------------------------
class RecurrentStack:
    """StackedActors (duelgym/sampling.py) for recurrent models: k models of one architecture, each driving its own
    fixed rows of a flat [envs * units] batch with its own LSTM states, evaluated in one vmap call over the stacked
    weights (a loop over the models when vmap fails).

    States live in the padded layout [k, n, L]: position i < len(rows[j]) belongs to row rows[j][i]; the padding
    repeats the model's first row, and its actions and states are never written back."""

    STACK = True

    def __init__(self, models: list[nn.Module], rows: list[torch.Tensor], units: int, dev):
        self.models, self.rows, self.k = models, rows, len(models)
        self.n = max((len(r) for r in rows), default=0)
        n = max(self.n, 1)
        self.pad = torch.zeros((self.k, n), dtype=torch.long, device=dev)
        valid = torch.zeros((self.k, n), dtype=torch.bool, device=dev)
        for j, r in enumerate(rows):
            if len(r):
                self.pad[j, :len(r)] = r
                self.pad[j, len(r):] = r[0]
                valid[j, :len(r)] = True
        self.sel = valid.view(-1).nonzero().squeeze(1)       # padded positions that are real rows
        self.dst = self.pad.view(-1)[self.sel]                # ... and the rows they write
        self.env_of = self.pad // units                       # [k, n] env of every padded position
        L = models[0].lstm_hidden if models else 1
        self.h = torch.zeros((self.k, n, L), device=dev)
        self.c = torch.zeros((self.k, n, L), device=dev)
        self.params = None
        self.ok = self.STACK and StackedActors.STACK and self.k > 1 and self.n > 0 and all(len(r) for r in rows)

    def refresh(self):
        """Call after any model's weights change."""
        if not self.ok:
            return
        from torch.func import stack_module_state
        for m in self.models:
            m.eval()
        self.params, self.buffers = stack_module_state(self.models)
        self.base = self.models[0]

    def reset_slot(self, j: int):
        self.h[j].zero_()
        self.c[j].zero_()

    def reset_envs(self, done_env: torch.Tensor):
        """Zero the states of every row of the envs where done_env [n_envs] is set."""
        if self.n == 0:
            return
        keep = (1.0 - done_env.float())[self.env_of].unsqueeze(-1)
        self.h.mul_(keep)
        self.c.mul_(keep)

    @torch.no_grad()
    def act(self, act: torch.Tensor, obs: torch.Tensor, cls: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        if self.n == 0:
            return act
        if self.ok and self.params is not None:
            try:
                from torch.func import functional_call, vmap
                base = self.base

                def one(p, b, o, c, m, h, cc):
                    return functional_call(base, (p, b), (o, c, m, h, cc))

                o, c, m = obs[self.pad], cls[self.pad], mask[self.pad]
                a, h, cc = vmap(one, randomness="different")(self.params, self.buffers, o, c, m, self.h, self.c)
                self.h, self.c = h.float(), cc.float()
                act[self.dst] = a.reshape(-1, a.shape[-1])[self.sel]
                return act
            except Exception as ex:   # an op without a vmap rule: loop over the models for good
                print(f"RecurrentStack: vmap failed ({type(ex).__name__}: {ex}); using one call per model", flush=True)
                self.ok = False
        for j, r in enumerate(self.rows):
            n = len(r)
            if n:
                a, _, _, _, (h, c) = self.models[j].act(obs[r], cls[r], mask[r], (self.h[j, :n], self.c[j, :n]))
                act[r] = a
                self.h[j, :n] = h.float()
                self.c[j, :n] = c.float()
        return act


class RecurrentOpponentSlots(OpponentSlots):
    """duelgym.league.OpponentSlots (env e of the pool keeps slot e % k; the league bookkeeping is inherited) whose
    models keep LSTM states for the agents they drive: zeroed on done and when the slot loads another opponent."""

    def __init__(self, make_model, k: int, n_envs: int, pool_envs: np.ndarray, agents: list[int], units: int, dev):
        super().__init__(make_model, k, n_envs, pool_envs, agents, units, dev)
        self.stack = RecurrentStack(self.models, self.rows, units, dev)

    def load(self, j: int, name: str, state_dict: dict):
        super().load(j, name, state_dict)      # weights, version, stack refresh
        self.stack.reset_slot(j)               # the new opponent starts from a zero state

    def reset_envs(self, done_env: torch.Tensor):
        self.stack.reset_envs(done_env)


class LSTMLeague(League):
    """League whose milestones must also be this trainer's architecture (a feed-forward train_arena checkpoint, or
    another LSTM size, in the same run folder would not load into the model)."""

    def __init__(self, run_dir: Path, obs_dim: int, rng: np.random.Generator, arch: tuple, first_iter: int = 0, **kw):
        super().__init__(run_dir, obs_dim, rng, first_iter, **kw)
        self.arch = arch

    def refresh_milestones(self):
        self.drop_missing()
        for f in sorted(self.run_dir.glob("ckpt_it*.pt")):
            m = re.fullmatch(r"ckpt_it(\d+)\.pt", f.name)
            if (not m or int(m.group(1)) < self.first_iter or f.name in self._skip
                    or f"milestone_it{int(m.group(1)):05d}" in self.milestones):
                continue
            try:
                ck = torch.load(f, map_location="cpu", weights_only=False)
            except Exception:  # noqa: BLE001 - a file still being written is picked up next time
                continue
            cfg = ck.get("config", {})
            if cfg.get("obs_dim") != self.obs_dim or arch_of(cfg) != self.arch:
                self._skip.add(f.name)
                continue
            self.milestones[f"milestone_it{int(m.group(1)):05d}"] = f


# ---------------------------------------------------------------------------------------------------------------------
# evaluation and replays (the state is carried through the match)
# ---------------------------------------------------------------------------------------------------------------------
def _reset_rows(state, done_env: torch.Tensor, units: int):
    """Zero the (h, c) rows ([envs * units, L]) of every unit of the envs where done_env [envs] is set."""
    h, c = state
    keep = (1.0 - done_env.float()).view(-1, 1, 1)
    n = done_env.shape[0]
    return (h.view(n, units, -1) * keep).view(n * units, -1), (c.view(n, units, -1) * keep).view(n * units, -1)


def evaluate_vs_bots(pol, R, man, E, args, dev, pairs, greedy: bool = True) -> dict:
    """train_arena.evaluate_vs_bots with the LSTM state: the policy (greedy) as team 0 against the scripted class bots
    as team 1, every comp pair (team 0, team 1); the first episode of every env counts."""
    pol.eval()
    per = max(8, args.eval_envs // len(pairs))
    mu = np.array([c for c in pairs for _ in range(per)], np.int32)
    n, U = len(mu), mu.shape[1]
    ts = U // 2
    sim = make_sim(R, args, n)
    out = {}
    try:
        sim.set_matchups(mu)
        bots = np.zeros((n, U), np.int32)
        for k in range(ts, U):
            bots[:, k] = [E["BOT_" + man.classes[c]["class"].upper()] for c in mu[:, k]]
        sim.set_bots(bots)
        obs, masks = sim.reset(int(getattr(args, "eval_seed", 4321)))
        fin = np.zeros(n, bool)
        win = np.zeros(n)
        cls = torch.as_tensor(mu, device=dev).long().view(-1)
        state = pol.initial_state(n * U, dev)
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev).view(n * U, -1)
                m = torch.as_tensor(masks, device=dev).bool().view(n * U, T_N, -1)
                act, _, _, _, state = pol.act(o, cls, m, state, greedy=greedy)
            obs, masks, _, done, _, _, st = sim.step(env_action(act).view(n, U, 4).cpu().numpy().astype(np.int32))
            state = _reset_rows(state, torch.as_tensor(done, device=dev), U)
            new = done.astype(bool) & ~fin
            win[new] = st["winner"][new] == 0
            fin |= done.astype(bool)
            if fin.all():
                break
    finally:
        sim.close()
    teams: dict[str, list[float]] = {}
    for ci, c in enumerate(pairs):
        w = float(win[ci * per:(ci + 1) * per].mean())
        out[comp_name(man, c)] = round(w, 3)
        teams.setdefault(team_name(man, c[:ts]), []).append(w)
    if len(teams) > 1 or len(pairs) > len(teams):
        out.update({f"team/{k}": round(float(np.mean(v)), 3) for k, v in teams.items()})
    out["all"] = round(float(win.mean()), 3)
    return out


def record_matches(pol, R, man, args, dev, comps, out_dir: Path, it: int, vs_bots: bool, sampled: bool = False):
    """train_arena.record_matches with the LSTM state carried through each match: one recorded match per comp,
    policy vs policy or policy vs bots, greedy (files named as train_arena's) or sampled (suffix _sampled)."""
    from duelgym import recorder
    out_dir.mkdir(parents=True, exist_ok=True)
    pol.eval()
    E = core.enums()
    paths = []
    for c in comps:
        ci = torch.as_tensor(list(c), device=dev).long()
        mem = {"s": pol.initial_state(len(c), dev)}

        def policy(obs, masks, ci=ci, mem=mem):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev)
                m = torch.as_tensor(masks, device=dev).bool()
                act, _, _, _, mem["s"] = pol.act(o, ci, m, mem["s"], greedy=not sampled)
            return env_action(act).cpu().numpy()

        ts = len(c) // 2
        bots = [0] * ts + (class_bots(man, E, c[ts:]) if vs_bots else [0] * ts)
        tag = ("bots" if vs_bots else "policy") + ("_sampled" if sampled else "")
        p = out_dir / f"it{it:05d}_{comp_name(man, c).replace('+', '-')}_{tag}.jsonl"   # dashboard-safe name
        recorder.record_arena(R, man, c, bots, seed=it, policy=policy, path=p, sim_kw=sim_kw_of(args),
                              ruleset_name=getattr(args, "ruleset", "wotlk335"))
        paths.append(p)
    return paths


# ---------------------------------------------------------------------------------------------------------------------
# trainer
# ---------------------------------------------------------------------------------------------------------------------
def run(cfg) -> dict:
    """One training run from a composed config (configs/train/arena_lstm.yaml). Returns the last iteration's numbers
    (with replay_err: the largest |log-prob - rollout log-prob| of the last iteration's first minibatch)."""
    tm = tc.timing(cfg)
    o_cfg, p_cfg, m_cfg = cfg.opponents, cfg.ppo, cfg.model
    hidden, L, skip = int(m_cfg.hidden), int(m_cfg.lstm_hidden), bool(m_cfg.lstm_skip)
    BP = int(p_cfg.bptt)
    T = int(p_cfg.rollout)
    if BP < 1 or T % BP:
        raise SystemExit(f"ppo.rollout {T} must be a multiple of ppo.bptt {BP}")
    if not float(cfg.engine.max_s) > 0:
        raise SystemExit("engine.max_s must be > 0")

    torch.manual_seed(cfg.seed)
    rng = np.random.default_rng(cfg.seed)
    dev = torch.device(cfg.device)
    globals_override = ruleset.check_trainer_globals(cfg.sim.get("globals_override"))   # server timing knobs
    R, man, _ = ruleset.compile_ruleset(cfg.sim.ruleset, globals_override=globals_override)
    E = core.enums()
    run_dir = Path(cfg.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    ta.check_rewards(cfg.reward)
    pool_mode, teams, pairs, ts = ta.matchup_setup(cfg, man)
    U = 2 * ts
    ns = ta.run_namespace(cfg, tm, ts)
    train_kw = {k: v for k, v in tc.train_sim_kw(cfg, tm).items() if k not in ns.engine}

    N = int(cfg.envs)
    NU = N * U
    sim = make_sim(R, ns, N, pin_memory=dev.type == "cuda", **train_kw)

    def draw(n):   # teams: both teams independently and uniformly from the pool
        return np.array([teams[a] + teams[b] for a, b in rng.integers(len(teams), size=(n, 2))], np.int32)

    comp = draw(N) if pool_mode else np.array([pairs[i % len(pairs)] for i in range(N)], np.int32)   # [N, U]
    sim.set_matchups(comp)
    n_pool, n_bot = int(N * o_cfg.pool_frac), int(N * o_cfg.bot_frac)
    kind = np.zeros(N, np.int32)                    # 0 self-play, 1 pool opponent team, 2 bot team
    kind[N - n_pool - n_bot:N - n_bot] = 1
    kind[N - n_bot:] = 2
    bots = np.zeros((N, U), np.int32)
    for e in np.flatnonzero(kind == 2):
        bots[e, ts:] = class_bots(man, E, comp[e, ts:])
    sim.set_bots(bots)
    learn = np.ones((N, U), bool)
    learn[kind != 0, ts:] = False
    obs, masks = sim.reset(int(cfg.seed))
    comp_next = None
    if pool_mode:   # what each env plays after its current episode (the engine reads it at the reset)
        comp_next = draw(N)
        sim.set_matchups(comp_next)
    D = sim.obs_dim
    names = sim.obs_names()
    cast_idx = names.index("self.casting")
    self_alive = names.index("self.alive")
    cls_t = torch.as_tensor(comp, device=dev).long()
    learn_t = torch.as_tensor(learn, device=dev)
    learn_rows = torch.as_tensor(np.flatnonzero(learn.reshape(-1)), device=dev)   # flat env * U + unit

    from train_selfplay import schedule
    mkw = {k: v for k, v in tc.model_kw(cfg).items() if k != "hidden"}
    mkw["forget_bias"] = float(m_cfg.forget_bias)

    def make_policy():
        return make_policy_for(names, R, hidden, dev, L, skip, stop_cast=bool(m_cfg.stop_cast),
                               slot_class=bool(m_cfg.slot_class), **mkw)
    pol = make_policy()
    init_note = None
    if cfg.init_from and not cfg.resume:   # a warm start (a resume ignores it)
        ck0 = torch.load(cfg.init_from, map_location=dev, weights_only=False)
        c0 = ck0.get("config", {})
        if c0.get("obs_dim") != D or c0.get("n_targets", 2) != T_N:
            raise SystemExit(f"init_from {cfg.init_from}: observation layout {c0.get('obs_dim')} features, this "
                             f"engine has {D}: migrate the checkpoint first (tools/migrate_ckpt.py / migrate_class.py)")
        if c0.get("arch") == ARCH:
            if arch_of(c0) != (ARCH, D, int(R.n_classes), hidden, L, skip):
                raise SystemExit(f"init_from {cfg.init_from}: another LSTM network {arch_of(c0)}")
            pol.load_state_dict(ck0["policy"])
        else:
            try:
                graft_feedforward(pol, ck0["policy"])
            except ValueError as ex:
                raise SystemExit(f"init_from {cfg.init_from}: {ex}")
        init_note = {"path": str(cfg.init_from), "iter": ck0.get("iter"), "arch": c0.get("arch", "feed-forward")}
        print(f"initialized from {cfg.init_from} ({init_note['arch']}, iter {init_note['iter']})", flush=True)
        del ck0
    opt = torch.optim.Adam(pol.parameters(), lr=float(p_cfg.lr), eps=float(p_cfg.adam_eps), fused=dev.type == "cuda")
    if cfg.amp not in ("none", "bf16"):
        raise ValueError(f"amp must be none or bf16, got {cfg.amp!r}")
    amp = cfg.amp == "bf16" and dev.type == "cuda"

    def autocast():
        return torch.autocast("cuda", dtype=torch.bfloat16, enabled=amp)
    pool = [copy.deepcopy(pol.state_dict())]
    pool_iters = [0]
    from omegaconf import OmegaConf
    config = ta.legacy_config(cfg, tm, ns)
    config.update(obs_dim=D, obs_names=names, n_classes=int(R.n_classes), mask_dim=core.MASK_DIM, ruleset=cfg.sim.ruleset,
                  globals_override=globals_override,
                  cast_idx=cast_idx, sim=core.config_to_dict(sim.cfg), classes=[c["key"] for c in man.classes],
                  class_names=[c["class"] for c in man.classes], mode="arena", team_size=ts, n_targets=T_N,
                  comps_idx=[list(c) for c in pairs], teams_idx=[list(t) for t in teams],
                  arch=ARCH, lstm_hidden=L, bptt=BP, lstm_skip=skip, record_sampled=bool(cfg.record.sampled),
                  trainer="train_arena_lstm.py", n_params=sum(p.numel() for p in pol.parameters()),
                  hydra=OmegaConf.to_container(cfg, resolve=True), timing=tm.as_dict(), engine=ns.engine)
    lg = cfg.league
    league = (LSTMLeague(run_dir, D, rng, arch_of(config), first_iter=int(lg.from_iter), power=float(lg.power),
                         floor=float(lg.floor), ema=float(lg.ema), ema_batch_games=int(lg.ema_batch_games),
                         ema_max_batches=int(lg.ema_max_batches)) if lg.enabled else None)
    slots = RecurrentOpponentSlots(make_policy, int(lg.slots) if league else 1, N, np.flatnonzero(kind == 1),
                                   list(range(ts, U)), U, dev)
    updater = Updater(cfg.rollout.mode, dev, rollout_priority=bool(cfg.rollout.priority_stream))
    actor = pol
    if updater.is_async:
        actor = make_policy()
        actor.load_state_dict(pol.state_dict())
        actor.eval()
    anneal_from = 0
    ckpts = Checkpoints(run_dir, cfg.ckpt.latest_every, cfg.ckpt.milestone_every, cfg.ckpt.milestone_keep,
                        cfg.ckpt.best_metric)

    total, it = 0, 0
    resume_iter = None
    if cfg.resume:
        ck = torch.load(run_dir / "ckpt_latest.pt", map_location=dev, weights_only=False)
        if ck["config"].get("obs_dim") != D or ck["config"].get("n_targets", 2) != T_N:
            raise SystemExit("resume: the checkpoint was trained on a different observation layout / target head")
        if arch_of(ck["config"]) != arch_of(config):
            raise SystemExit(f"resume: the checkpoint's network {arch_of(ck['config'])} is not this one "
                             f"{arch_of(config)} (model.hidden / model.lstm_hidden / model.lstm_skip, or a train_arena run)")
        pol.load_state_dict(ck["policy"])
        if "optimizer" in ck:
            opt.load_state_dict(ck["optimizer"])
        total, it = int(ck["global_step"]), int(ck.get("iter", 0))
        pool = ([copy.deepcopy(pol.state_dict())] + [copy.deepcopy(p) for p in ck.get("pool", [])])[-int(o_cfg.pool_size):]
        saved = ck.get("pool_iters") or [it - int(o_cfg.pool_every) * (len(pool) - k) for k in range(1, len(pool))]
        pool_iters = ([it] + list(saved))[-len(pool):]
        anneal_from = int(ck.get("anneal_from", it))
        if league:
            league.load_state(ck.get("league"))
        ckpts.restore(ck)
        if updater.is_async:
            actor.load_state_dict(pol.state_dict())
        resume_iter = it
        meta = json.loads((run_dir / "run.json").read_text())
        meta.setdefault("resumed", []).append({"at": dt.datetime.now().isoformat(timespec="seconds"), "iter": it})
        print(f"resumed {cfg.run} at iter {it}, {total:,} steps (LSTM states start from zero)", flush=True)
    else:
        meta = {"label": cfg.run, "started": dt.datetime.now().isoformat(timespec="seconds"), "mode": "arena",
                "config": {k: v for k, v in config.items() if k not in ("obs_names", "hydra")}}
        if init_note:
            meta["init_from"] = init_note
    (run_dir / "run.json").write_text(json.dumps(meta, indent=2))

    keys = [c["key"] for c in man.classes]
    pair_keys = [comp_name(man, c) for c in pairs]
    team_keys = [team_name(man, t) for t in teams]
    if pool_mode:   # self-play results per unordered pair of different comps
        rollout_pairs = [f"{team_keys[i]}_vs_{team_keys[j]}" for i in range(len(teams)) for j in range(i + 1, len(teams))]
    else:
        rollout_pairs = pair_keys
    pair_stats = PairStats(rollout_pairs, int(cfg.log.pair_window))
    cols = ta.arena_columns(man, keys, pair_keys, team_keys, rollout_pairs, pairs, ts, pool_mode) + ["train/replay_err"]
    tracker = Tracker(cfg, run_dir, cols, resume_iter=resume_iter,
                      extra_config={"derived": {**tm.as_dict(), "obs_dim": D, "n_params": config["n_params"],
                                                "team_size": ts, "n_classes": int(R.n_classes),
                                                "learner_rows_per_step": int(learn.sum())},
                                    "engine_struct": core.config_to_dict(sim.cfg),
                                    "code": tc.code_fingerprint(__file__)})
    review = ReviewHook(cfg.review, run_dir, int(cfg.record.every))
    play = PlayStats(man, sim.cfg.tick_ms, int(cfg.log.play_window))

    NCH = T // BP                                          # chunks per rollout
    MD = core.MASK_DIM
    obs_dtype = torch.bfloat16 if amp else torch.float32   # bf16 matmuls read bf16 inputs anyway

    def new_buffer():
        return {"obs": torch.zeros((T, N, U, D), device=dev, dtype=obs_dtype),
                "mask": torch.zeros((T, N, U, T_N, MD), dtype=torch.bool, device=dev),
                "act": torch.zeros((T, N, U, 4), dtype=torch.long, device=dev),
                "cls": torch.zeros((T, N, U), dtype=torch.long, device=dev),
                "logp": torch.zeros((T, N, U), device=dev), "val": torch.zeros((T, N, U), device=dev),
                "rew": torch.zeros((T, N, U), device=dev), "done": torch.zeros((T, N), device=dev),
                "first": torch.zeros((T, N), device=dev),            # 1 where obs[t] is the first of an episode
                "h": torch.zeros((NCH, NU, L), device=dev),          # the state at the start of every chunk
                "c": torch.zeros((NCH, NU, L), device=dev), "last_v": None}
    bufs = [new_buffer()] + ([new_buffer()] if updater.is_async else [])
    rs = {"state": pol.initial_state(NU, dev),              # the rollout model's (h, c) for every agent
          "first": torch.ones(N, device=dev)}               # the reset's observations start every episode

    def refill(j):
        """Slot j gets a new opponent: a PFSP pick from the league, else a random recent snapshot."""
        if league:
            league.set_recent(pool, pool_iters)
            league.refresh_milestones()
            name, sd = league.pick()
        else:
            q = int(rng.integers(len(pool)))
            name, sd = f"recent_it{pool_iters[q]:05d}", pool[q]
        slots.load(j, name, sd)

    for j in range(slots.k):
        refill(j)
    slots.start()

    team_idx = {t: i for i, t in enumerate(teams)}

    def episode_done(st, envs):
        """Self-play results per comp pair (the episode's classes come from the stats: st["cls"])."""
        for e in envs:
            c = tuple(int(x) for x in st["cls"][e][:U])
            w = int(st["winner"][e])
            if pool_mode:
                a, b = team_idx.get(c[:ts]), team_idx.get(c[ts:])
                if a is None or b is None or a == b:
                    continue
                lo, hi = (a, b) if a < b else (b, a)
                lo_won = float(w == (0 if a == lo else 1))
                pair_stats.add(f"{team_keys[lo]}_vs_{team_keys[hi]}", lo_won)
            else:
                pair_stats.add(comp_name(man, c), float(w == 0))

    ent_coef, lr_now = float(p_cfg.ent), float(p_cfg.lr)
    ent_final, lr_final = float(p_cfg.ent_final), float(p_cfg.lr_final)
    ep_win = int(cfg.log.ep_window)
    clock = PhaseClock()
    t0, steps0 = time.time(), total
    ep_lens, ep_win0, ep_timeout, ep_draw, ep_damp = [], [], [], [], []
    last_eval = {}
    rec_pairs = pairs if not pool_mode else None

    def collect(buf, model):
        """One rollout of T decisions per agent into buf with `model`, carrying the LSTM states across rollouts."""
        nonlocal obs, masks
        t_start = time.perf_counter()
        model.eval()
        state, first = rs["state"], rs["first"]
        for t in range(T):
            ta0 = time.perf_counter()
            o = torch.from_numpy(obs).to(dev, non_blocking=True)
            m = torch.from_numpy(masks).to(dev, non_blocking=True).bool()
            if t % BP == 0:
                buf["h"][t // BP] = state[0]
                buf["c"][t // BP] = state[1]
            buf["first"][t] = first
            with torch.no_grad(), autocast():
                fo, fm, fc = o.view(NU, D), m.view(NU, T_N, MD), cls_t.view(NU)
                act, logp, _, v, state = model.act(fo, fc, fm, state)
                if n_pool:
                    act = slots.act(act, fo, fc, fm)
            buf["obs"][t] = o
            buf["mask"][t] = m
            buf["cls"][t] = cls_t
            buf["act"][t] = act.view(N, U, 4)
            buf["logp"][t] = logp.view(N, U)
            buf["val"][t] = v.view(N, U)
            a_np = env_action(act).view(N, U, 4).cpu().numpy().astype(np.int32)
            ta1 = time.perf_counter()
            obs, masks, rew, done, _, _, st = sim.step(a_np)
            ta2 = time.perf_counter()
            clock.add("fwd", ta1 - ta0)
            clock.add("env", ta2 - ta1)
            buf["rew"][t] = torch.from_numpy(rew).to(dev, non_blocking=True)
            first = torch.from_numpy(done).to(dev, non_blocking=True).float()
            buf["done"][t] = first
            if done.any():
                state = _reset_rows(state, first, U)       # the env reset: its units start a new episode
                if n_pool:
                    slots.reset_envs(first)
                d = done.astype(bool) & (kind == 0)
                ep_lens.extend(st["ticks"][d].tolist())
                ep_win0.extend((st["winner"][d] == 0).tolist())
                ep_timeout.extend((st["winner"][d] == 2).tolist())
                ep_draw.extend((st["winner"][d] == 3).tolist())
                ep_damp.extend(st["damp_pct"][d].tolist())
                play.add(st, np.flatnonzero(d))
                episode_done(st, np.flatnonzero(d))
                dp = np.flatnonzero(done.astype(bool) & (kind == 1))   # the learner is team 0 there
                if len(dp):
                    slots.episodes_done(dp, st["winner"][dp] == 0)
                if pool_mode:   # the finished envs reset with comp_next: mirror it, draw the one after
                    fin = np.flatnonzero(done.astype(bool))
                    comp[fin] = comp_next[fin]
                    cls_t[torch.as_tensor(fin, device=dev)] = torch.as_tensor(comp[fin], device=dev).long()
                    fb = fin[kind[fin] == 2]
                    if len(fb):   # the bots of the new episode (read at its first decision)
                        for e in fb:
                            bots[e, ts:] = class_bots(man, E, comp[e, ts:])
                        sim.set_bots(bots)
                    comp_next[fin] = draw(len(fin))
                    sim.set_matchups(comp_next)
        rs["state"], rs["first"] = state, first
        with torch.no_grad(), autocast():   # the bootstrap value after the current state
            o = torch.as_tensor(obs, device=dev).view(NU, D)
            buf["last_v"] = model.value_of(o, cls_t.view(NU), state).float().view(N, U)
        if dev.type == "cuda":
            torch.cuda.current_stream(dev).synchronize()
        clock.add("rollout", time.perf_counter() - t_start)

    ar_bp = torch.arange(BP, device=dev)
    n_learn = learn_rows.numel()
    n_seq = NCH * n_learn                                  # training sequences per iteration
    lm = learn_t.unsqueeze(0).expand(T, N, U).reshape(-1)
    clip = float(p_cfg.clip)
    ab_floor, ab_coef = float(p_cfg.ab_floor), float(p_cfg.ab_floor_coef)
    eps = float(p_cfg.adv_eps)

    def update(buf, ent_c) -> dict:
        """GAE (the rollout's values) and PPO on chunks of learner agents, re-run through the LSTM from the stored
        chunk states; the policy term only where the agent was alive to decide."""
        with torch.no_grad():
            adv, ret = gae(buf["rew"], buf["val"], buf["done"], buf["last_v"], tm.gamma, tm.gae_lambda)
        pol.train()
        flat_obs = buf["obs"].view(T * NU, D)
        flat_mask = buf["mask"].view(T * NU, T_N, MD)
        flat_act = buf["act"].view(T * NU, 4)
        flat_cls = buf["cls"].view(-1)
        flat_logp = buf["logp"].view(-1)
        flat_adv = adv.view(-1)
        flat_ret = ret.view(-1)
        flat_first = buf["first"].view(-1)
        mbs = max(1, n_seq // int(p_cfg.minibatches))
        stats = StatSum()
        replay_err = None   # max |log-prob - rollout log-prob| of the first minibatch (still the rollout's weights)
        for _ in range(int(p_cfg.epochs)):
            perm = torch.randperm(n_seq, device=dev)
            for s in range(0, n_seq, mbs):
                sid = perm[s:s + mbs]
                B = sid.numel()
                ch = sid // n_learn                               # chunk of each sequence
                r = learn_rows[sid % n_learn]                     # its agent row (env * U + unit)
                tt = ch.unsqueeze(0) * BP + ar_bp.unsqueeze(1)    # [BP, B] rollout steps
                fv = (tt * NU + r.unsqueeze(0)).view(-1)          # flat buffer rows, time-major
                o_mb = flat_obs[fv]
                first_mb = flat_first[tt * N + (r // U).unsqueeze(0)]
                h0, c0 = buf["h"][ch, r], buf["c"][ch, r]
                with autocast():
                    out = pol.act_seq(o_mb.view(BP, B, D), flat_cls[fv].view(BP, B),
                                      flat_mask[fv].view(BP, B, T_N, MD), (h0, c0), first_mb,
                                      flat_act[fv].view(BP, B, 4), floor=ab_floor)
                logp, ent, v = out[:3]
                v = v.float()
                al = (o_mb[:, self_alive] > 0.5).float()
                na = al.sum().clamp(min=1.0)
                a = flat_adv[fv]
                am = (a * al).sum() / na
                astd = (((a - am) ** 2 * al).sum() / na).sqrt()
                a = (a - am) / (astd + eps)
                old_lp = flat_logp[fv]
                if replay_err is None:   # must give back the rollout's log-probs (fp32 ~1e-6; bf16 rounding up to ~0.1)
                    replay_err = float((logp.detach().float() - old_lp).abs().max())
                ratio = torch.exp(logp - old_lp)
                pg = -(torch.min(ratio * a, torch.clamp(ratio, 1 - clip, 1 + clip) * a) * al).sum() / na
                vl = 0.5 * F.mse_loss(v, flat_ret[fv])
                el = (ent * al).sum() / na
                loss = pg + float(p_cfg.vf) * vl - ent_c * el
                if ab_floor > 0:
                    fl = (out[3] * al).sum() / na
                    loss = loss + ab_coef * fl
                    stats.add(fl=fl)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                nn.utils.clip_grad_norm_(pol.parameters(), float(p_cfg.max_grad_norm))
                opt.step()
                with torch.no_grad():
                    stats.add(loss=loss, pg=pg, vl=vl, ent=el, kl=((old_lp - logp) * al).sum() / na,
                              cf=(((ratio - 1).abs() > clip).float() * al).sum() / na)
        with torch.no_grad():
            b_ret = ret.view(-1)[lm]
            ev = 1 - torch.var(b_ret - buf["val"].view(-1)[lm]) / (torch.var(b_ret) + eps)
        out = stats.total()
        out.update(ev=float(ev), replay_err=replay_err)
        out.setdefault("fl", 0.0)
        return out

    t_wall0 = time.monotonic()   # max_minutes: a wall-clock budget, counted from here (eval and records included)

    def keep_going(it_, total_) -> bool:
        return (total_ < float(cfg.total_steps) and (int(cfg.max_iters) == 0 or it_ < int(cfg.max_iters))
                and (float(cfg.max_minutes) <= 0 or time.monotonic() - t_wall0 < 60.0 * float(cfg.max_minutes)))

    def before(it_):
        """Opponent change and the schedules of this iteration's update."""
        nonlocal ent_coef, lr_now
        if it_ % tm.opp_every == 0:
            if league:
                for name, w, g in slots.flush():
                    league.record(name, w, g)
            refill((it_ // tm.opp_every) % slots.k)
        ent_coef = schedule(it_, anneal_from, int(p_cfg.anneal_iters), float(p_cfg.ent), ent_final)
        lr_now = schedule(it_, anneal_from, int(p_cfg.anneal_iters), float(p_cfg.lr), lr_final)
        for g in opt.param_groups:
            g["lr"] = lr_now
        return (ent_coef,)

    def record(it_, sampled: bool):
        """Matches of the record pairs, policy vs policy and vs bots, greedy (and sampled); the replay paths."""
        nonlocal rec_pairs
        if pool_mode:   # a rotating few of the pairs each time
            k0 = (it_ // int(cfg.record.every)) * int(cfg.record.pairs)
            rec_pairs = [pairs[(k0 + j) % len(pairs)] for j in range(min(int(cfg.record.pairs), len(pairs)))]
        paths = []
        for smp in ((False, True) if sampled else (False,)):
            for vs in (False, True):
                paths += record_matches(pol, R, man, ns, dev, rec_pairs, run_dir / "replays", it_, vs_bots=vs,
                                        sampled=smp)
        return paths

    def ckpt_obj(full: bool) -> dict:
        o = {"policy": pol.state_dict(), "global_step": total, "iter": it, "config": config}
        if full:
            k = int(o_cfg.pool_in_ckpt)
            o.update(optimizer=opt.state_dict(), pool=pool[-k:], pool_iters=pool_iters[-k:], anneal_from=anneal_from,
                     league=league.state() if league else None)
        return o

    batch = T * N * U
    learner_rows = int(lm.sum())
    result = {"iter": it, "total_steps": total}
    t_it = time.perf_counter()
    for it, total, stats, t_upd, t_wait, lag, final in drive(updater, bufs, actor, pol, collect, update, batch, it,
                                                             total, keep_going, before, int(cfg.rollout.policy_lag)):
        n = max(stats["n"], 1)
        if it % int(o_cfg.pool_every) == 0:
            pool.append(copy.deepcopy(pol.state_dict()))
            pool_iters.append(it)
            pool, pool_iters = pool[-int(o_cfg.pool_size):], pool_iters[-int(o_cfg.pool_size):]
        te = time.perf_counter()
        is_eval = it % int(cfg.eval.every) == 0 or it == 1
        if is_eval:
            last_eval = evaluate_vs_bots(pol, R, man, E, ns, dev, pairs)
            tracker.log_play({"iter": it, "steps": total, **play.summary(), **pair_stats.summary(),
                              "pairs": play.pairs(), "usage": play.usage()})
        tr = time.perf_counter()
        if int(cfg.record.every) and (it % int(cfg.record.every) == 0 or it == 1):
            due = review.due(it)
            paths = record(it, bool(cfg.record.sampled) or due)   # a recorder failure fails the run
            if due:
                review.submit(paths, it)
            prune_replays(run_dir / "replays", int(cfg.record.keep_steps), review.owned)
        tc_ = time.perf_counter()
        if ckpts.latest_due(it) or total >= float(cfg.total_steps) or final:
            ckpts.save_latest(ckpt_obj(True))
        if is_eval:
            ckpts.offer_best(last_eval.get("all"), lambda: ckpt_obj(False))
        ckpts.maybe_milestone(it, lambda: ckpt_obj(False))
        tk = time.perf_counter()
        ph = clock.reset()
        iter_s = tk - t_it
        fps = (total - steps0) / (time.time() - t0)
        row = {"time/total_timesteps": total, "time/iter": it, "time/fps": round(fps),
               "rollout/ep_len_mean": (round(float(np.mean(ep_lens[-ep_win:])) * sim.cfg.tick_ms / 1000.0, 2)
                                       if ep_lens else ""),
               "rollout/win_rate_team0": round(float(np.mean(ep_win0[-ep_win:])), 4) if ep_win0 else "",
               "rollout/timeout_rate": round(float(np.mean(ep_timeout[-ep_win:])), 4) if ep_timeout else "",
               "rollout/draw_rate": round(float(np.mean(ep_draw[-ep_win:])), 4) if ep_draw else "",
               "rollout/damp_end": round(float(np.mean(ep_damp[-ep_win:])), 2) if ep_damp else "",
               "rollout/episodes": len(ep_lens), "train/loss": round(stats["loss"] / n, 5),
               "train/pg_loss": round(stats["pg"] / n, 5), "train/value_loss": round(stats["vl"] / n, 5),
               "train/entropy": round(stats["ent"] / n, 4), "train/approx_kl": round(stats["kl"] / n, 5),
               "train/clip_frac": round(stats["cf"] / n, 4), "train/explained_var": round(stats["ev"], 4),
               "eval/win_vs_bots": last_eval.get("all", ""), "pool/size": len(pool),
               "train/replay_err": stats["replay_err"]}
        row.update({f"eval/{k}": last_eval.get(k, "") for k in pair_keys})
        row.update({f"eval/team/{k}": last_eval.get(f"team/{k}", "") for k in team_keys})
        row.update(pair_stats.summary())
        row.update(play.summary())
        row.update({"train/lr": f"{lr_now:.3g}", "train/ent_coef": f"{ent_coef:.3g}",
                    "train/ab_floor": round(stats["fl"] / n, 4) if ab_floor > 0 else ""})
        if league and league.p:
            row.update({"league/size": len(league.names()), "league/min_win": round(min(league.p.values()), 3),
                        "league/opponent_win": round(float(np.mean([league.p.get(n, 0.5) for n in slots.names])), 3)})
        roll_s = ph.get("rollout", 0.0)
        row.update({"time/iter_s": round(iter_s, 4), "time/rollout_s": round(roll_s, 4),
                    "time/env_s": round(ph.get("env", 0.0), 4), "time/fwd_s": round(ph.get("fwd", 0.0), 4),
                    "time/update_s": round(t_upd, 4), "time/update_wait_s": round(t_wait, 4),
                    "time/eval_s": round(tr - te, 4), "time/record_s": round(tc_ - tr, 4),
                    "time/ckpt_s": round(tk - tc_, 4), "time/sps": round(batch / iter_s),
                    "time/sps_rollout": round(batch / roll_s) if roll_s else "",
                    "time/sps_update": round(learner_rows / t_upd) if t_upd else "", "time/policy_lag": lag})
        tracker.log(row)
        tracker.log_review(review.poll())
        short = {k: v for k, v in last_eval.items() if k == "all" or k.startswith("team/")} if pool_mode else last_eval
        print(f"it {it:5d} steps {total:,} fps {fps:,.0f} (it {iter_s:.2f}s roll {roll_s:.2f}s upd {t_upd:.2f}s "
              f"wait {t_wait:.2f}s) ent {row['train/entropy']} kl {row['train/approx_kl']} "
              f"ev {row['train/explained_var']} replay {stats['replay_err']:.1e} eplen {row['rollout/ep_len_mean']} "
              f"eval {short}", flush=True)
        result = {"iter": it, "total_steps": total, "replay_err": stats["replay_err"], "fps": fps,
                  "rollout_s": roll_s, "update_s": t_upd,
                  **{k: row[k] for k in row if k.startswith("time/")},
                  **{k: row[k] for k in ("train/approx_kl", "train/clip_frac", "train/entropy")}}
        if league and it % int(cfg.eval.every) == 0:
            print(f"   league ({len(league.names())}): hardest {league.summary()}; now vs {', '.join(slots.names)}",
                  flush=True)
        t_it = time.perf_counter()
    meta["finished"] = dt.datetime.now().isoformat(timespec="seconds")
    meta["total_steps"] = total
    meta["wandb"] = tracker.name
    (run_dir / "run.json").write_text(json.dumps(meta, indent=2))
    updater.close()
    tracker.log_review(review.close())   # the last steps' results (close waits for their renders)
    tracker.close()
    sim.close()
    return result


CONFIG_NAME = "train/arena_lstm"


def main(overrides: list[str] | None = None) -> dict:
    """Programmatic entry (tests, tools): compose configs/train/arena_lstm.yaml with Hydra overrides and train."""
    return run(tc.compose(CONFIG_NAME, overrides or []))


if __name__ == "__main__":
    import hydra

    hydra.main(config_path=str(tc.CONFIG_DIR), config_name=CONFIG_NAME, version_base="1.3")(run)()
