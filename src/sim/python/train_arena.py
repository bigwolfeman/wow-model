"""PPO self-play trainer for the arena (duelcore MODE_ARENA): 2v2 or 3v3, two teams of the same size.
Hydra config: configs/train/arena.yaml.

Every env holds 2 x team_size agents (team 0 = slots [0, ts), team 1 = the rest), all driven by one shared policy
with per-class heads. A decision is autoregressive: which target slot (the unit's own frame, ABI 9: enemies 0-2,
itself, allies 0-1, each group in class order), then the ability (masked by that slot's mask row), then move and
face. Each agent gets its team's reward: win / loss / timeout plus team-HP shaping whose potential is zero at the
end, so the shaping never changes which policy is best. gamma is 1 for the same reason as in the duel.

Matchups:
  comps="rogue+mage:rogue+mage,warrior+mage:rogue+mage"   explicit matchups, env i keeps comps[i % n]
  teams="rogue+mage,warrior+mage,warrior+rogue"            a pool: every episode draws both teams independently
                                                            and uniformly from the list (mirrors allowed)
All comps of a run must have one team size (2 or 3 per team).

Dead agents keep their slot until the match ends: their steps still carry the team reward (value targets),
but they decide nothing, so they are left out of the policy loss.

  python python/train_arena.py run=a3v3_smoke teams=rogue+mage+warrior envs=256 device=cpu amp=none max_iters=5
  python python/train_arena.py run=arena3 teams=rogue+mage,warrior+mage,warrior+rogue model.hidden=1024 league=pfsp

Outputs in run_dir: .hydra/, run.json, progress.csv, play.jsonl, bounded checkpoints, replays/, review/.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import sys
import time
import types
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402
from duelgym.league import League, OpponentSlots  # noqa: E402
from duelgym.sampling import categorical  # noqa: E402
from trainkit import config as tc  # noqa: E402
from trainkit.ckpt import Checkpoints, prune_replays, save_atomic  # noqa: E402,F401  (save_atomic: tools import it)
from trainkit.loop import PhaseClock, ReviewHook, StatSum, Updater, drive, gae  # noqa: E402
from trainkit.tracking import Tracker  # noqa: E402

NEG = -1e9
T_N = core.N_TARGETS       # target slots of a unit's frame


def slot_class_indices(names: list[str], n_classes: int) -> list[int]:
    """Observation indices of the class one-hot of every target slot ([T_N * n_classes], slot-major): enemyK for
    slots 0-2, self for 3, allyK for 4-5."""
    pos = {n: i for i, n in enumerate(names)}
    blocks = [f"enemy{k}" for k in range(core.N_ENEMY_SLOTS)] + ["self"] + [f"ally{k}" for k in range(core.N_ALLY_SLOTS)]
    return [pos[f"{b}.class[{c}]"] for b in blocks for c in range(n_classes)]


class ArenaPolicy(nn.Module):
    """Shared torso; a target head over the unit's T_N target slots; per-class ability heads conditioned on the
    chosen slot and on the class of the unit in it; move and face heads conditioned on (class, ability); per-class
    value heads. The STOP action works as in the duel policy (keep casting by default, STOP to move and cancel).

    Which slots can be chosen comes from the engine: entry 0 of each mask row (an absent, dead or unseen unit has a
    row of zeros, the unit's own slot is always allowed)."""

    STOP_PRIOR = -4.0

    def __init__(self, obs_dim: int, n_classes: int, hidden: int = 512, emb: int = 32, cast_idx: int = -1,
                 slot_cls_idx: list[int] | None = None, *, torso_layers: int = 3, head_hidden: int | None = None,
                 stop_prior: float = STOP_PRIOR, head_init_gain: float = 0.01, value_init_gain: float = 1.0):
        """Keyword defaults: upstream's architecture (for checkpoints from before the Hydra configs); the trainer
        passes every value from model/."""
        super().__init__()
        from train_selfplay import mlp_torso
        hh = hidden // 2 if head_hidden is None else head_hidden
        self.n_classes = n_classes
        self.cast_idx = cast_idx
        self.n_ab = core.MASK_DIM + (1 if cast_idx >= 0 else 0)
        self.torso = mlp_torso(obs_dim, hidden, torso_layers)
        self.target = nn.Linear(hidden, n_classes * T_N)
        self.tg_emb = nn.Embedding(n_classes * T_N, emb)
        self.tg_cls = nn.Linear(n_classes, emb, bias=False)   # the class of the unit in the chosen slot
        self.ability = nn.Linear(hidden + emb, n_classes * self.n_ab)
        self.ab_emb = nn.Embedding(n_classes * self.n_ab, emb)
        self.move = nn.Sequential(nn.Linear(hidden + 2 * emb, hh), nn.ReLU(), nn.Linear(hh, core.N_MOVE))
        self.face = nn.Sequential(nn.Linear(hidden + 2 * emb, hh), nn.ReLU(), nn.Linear(hh, core.N_FACE))
        self.value = nn.Linear(hidden, n_classes)
        for m in (self.target, self.ability, self.move[-1], self.face[-1]):
            nn.init.orthogonal_(m.weight, head_init_gain)
            nn.init.zeros_(m.bias)
        if cast_idx >= 0:
            with torch.no_grad():
                self.ability.bias.view(n_classes, self.n_ab)[:, core.MASK_DIM] = stop_prior
        nn.init.orthogonal_(self.value.weight, value_init_gain)
        nn.init.zeros_(self.value.bias)
        # cast-time abilities stop the unit (train_selfplay.Policy); saved with the weights
        self.register_buffer("stop_cast", torch.zeros(n_classes, self.n_ab, dtype=torch.bool))
        idx = slot_cls_idx if slot_cls_idx is not None else [0] * (T_N * n_classes)
        self.register_buffer("slot_cls_idx", torch.as_tensor(idx, dtype=torch.long))
        self.use_slot_cls = slot_cls_idx is not None
        # abilities reset by tools/revive_abilities.py: their head output is an offset on the others' normaliser
        self.register_buffer("rel_ab", torch.zeros(n_classes, self.n_ab, dtype=torch.bool))

    def _load_from_state_dict(self, state_dict, prefix, *args, **kwargs):
        state_dict.setdefault(prefix + "rel_ab", torch.zeros_like(self.rel_ab))   # checkpoints before 2026-10-11
        super()._load_from_state_dict(state_dict, prefix, *args, **kwargs)

    def value_of(self, obs, cls):
        return self.value(self.torso(obs)).gather(1, cls.view(-1, 1)).squeeze(1)

    def act(self, obs, cls, masks, action=None, greedy=False, floor=0.0):
        """obs [B, D], cls [B], masks [B, T_N, MASK_DIM] bool; action [B, 4] = (target slot, ability, move, face)
        with the policy's ability index (STOP = MASK_DIM). Returns action, log-prob, entropy, value; with floor > 0
        (--ab-floor) also the ability_floor term of each row."""
        B = obs.shape[0]
        h = self.torso(obs)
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
        ab = ability_logits(ab, rel, mask)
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
        if floor > 0:   # the ability head alone: the torso and the target embeddings are detached
            abf = self.ability(ht.detach()).view(B, self.n_classes, self.n_ab)
            abf = abf.gather(1, cls.view(B, 1, 1).expand(B, 1, self.n_ab)).squeeze(1)
            out = out + (ability_floor(ability_logits(abf, rel, mask), mask & rel, floor),)
        return out

    forward = act


def ability_logits(raw: torch.Tensor, rel: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    """The masked ability logits (float) from the head's output raw [B, n_ab]. An ability reset by
    tools/revive_abilities.py (rel [B, n_ab] bool) has its output added to the log-sum-exp of the other castable
    abilities, so its probability is sigmoid(output) in every state however sure of itself the policy is.
    Reset to logit(1e-3), it starts at 1e-3 everywhere: a plain logit row cannot do that when the normaliser spans
    ~70 nats between states (2026-10-11's arena3).

    The log-sum-exp must stay attached. Its value is the same either way, but detached, the gradient sees the reset
    abilities' logits as constants: then raising every other logit together looks like a way to make a reset ability
    rarer, although it changes no probability. Each time a reset ability was tried and did badly, PPO pushed the
    torso to raise the favoured ability's logit, always the same way and never satisfied. On 2026-10-11 that
    collapsed three of four runs within hours (entropy to ~0.001, 0 wins against the bots; experiments_sheep.md)."""
    ab = raw.float().masked_fill(~mask, NEG)
    base = torch.logsumexp(ab.masked_fill(rel, NEG), -1, keepdim=True)
    return torch.where(rel & mask, base + raw.float(), ab)


def ability_floor(ab: torch.Tensor, mask: torch.Tensor, eps: float) -> torch.Tensor:
    """--ab-floor: per row, the mean over the floored abilities (mask: the trainers pass the castable abilities that
    tools/revive_abilities.py reset; "no ability" and STOP never count) of max(0, log eps - log p).

    Its gradient lifts an ability below the floor at a constant rate however small its probability. PPO moves only the
    logits of sampled actions, and an entropy bonus pushes in proportion to p, so an ability that looked bad early
    (Polymorph at p ~ 1e-16 in 2026-10-11's arena3) is otherwise never tried again. Only the reset abilities are
    floored: on every castable ability, a CPU test from arena3 made the whole policy noisier (these policies are far
    below 1e-3 on most abilities in most states; in 30 iterations the mage's "no ability" fell from 66% to 42% with a
    detached normaliser, to under 5% with it attached).
    A reset ability's log p is its offset minus log(1 + the sum of the reset abilities' exp(offset)) (ability_logits),
    so the exact log-softmax pushes only the reset offsets and leaves the other abilities alone; a detached normaliser
    here would push them all up, as the detached one in ability_logits did. Abilities above the floor feel nothing.
    ab [B, n_ab] masked logits from ability_logits, mask [B, n_ab] bool."""
    lp = torch.log_softmax(ab.float(), -1)
    legal = mask.clone()
    legal[:, 0] = False
    legal[:, core.MASK_DIM:] = False
    below = torch.relu(math.log(eps) - lp) * legal
    return below.sum(-1) / legal.sum(-1).clamp(min=1)


def make_policy_for(names: list[str], R, hidden: int, dev, stop_cast: bool = True, slot_class: bool = True,
                    **model_kw) -> ArenaPolicy:
    """An ArenaPolicy for an observation layout (names), as the trainer builds it. model_kw: the rest of the
    model/ config (trainkit.config.model_kw, without hidden)."""
    from train_selfplay import stop_cast_table
    m = ArenaPolicy(len(names), int(R.n_classes), hidden, cast_idx=names.index("self.casting"),
                    slot_cls_idx=slot_class_indices(names, int(R.n_classes)) if slot_class else None,
                    **model_kw).to(dev)
    if stop_cast:
        m.stop_cast.copy_(stop_cast_table(R, m.n_ab).to(dev))
    return m


def env_action(act: torch.Tensor) -> torch.Tensor:
    """Policy action (target, ability, move, face) -> engine action (ability, move, face, target); STOP is
    ability 0 plus the chosen move."""
    ab = torch.where(act[..., 1] >= core.MASK_DIM, torch.zeros_like(act[..., 1]), act[..., 1])
    return torch.stack([ab, act[..., 2], act[..., 3], act[..., 0]], -1)


def parse_team(spec: str, man) -> tuple[int, ...]:
    """"rogue+mage+warrior" -> class indices."""
    return tuple(man.class_index(k) for k in spec.split("+"))


def parse_comps(spec: str, man) -> list[tuple[int, ...]]:
    """"rogue+mage:rogue+mage,warrior+mage:rogue+mage" -> class indices per slot (team 0 then team 1). Two or three
    per team; every comp of a run must have the same team size."""
    out = []
    for m in spec.split(","):
        a, b = m.split(":")
        t0, t1 = parse_team(a, man), parse_team(b, man)
        if len(t0) != len(t1) or len(t0) not in (2, 3):
            raise SystemExit(f"--comps {m}: both teams need 2 or 3 classes")
        out.append(t0 + t1)
    if len({len(c) for c in out}) != 1:
        raise SystemExit("--comps: every matchup of a run must have the same team size")
    return out


def parse_teams(spec: str, man) -> list[tuple[int, ...]]:
    """--teams pool: "rogue+mage,warrior+mage" -> the team comps both sides draw from."""
    out = [parse_team(t, man) for t in spec.split(",")]
    if len({len(t) for t in out}) != 1 or len(out[0]) not in (2, 3):
        raise SystemExit("--teams: every team needs the same size, 2 or 3")
    return out


def team_name(man, team) -> str:
    return "+".join(man.classes[c]["key"] for c in team)


def comp_name(man, comp) -> str:
    ts = len(comp) // 2
    return f"{team_name(man, comp[:ts])}_vs_{team_name(man, comp[ts:])}"


def class_bots(man, E, classes) -> list[int]:
    return [E["BOT_" + man.classes[c]["class"].upper()] for c in classes]


# "Lazy partner" statistics (ABI 9 EpStats): a unit's share of its team's damage and healing, the share of its time
# alive it is engaged (in combat or within 30 yd of a living enemy) or sits in stealth while a teammate fights, and the
# last two again while its team is ahead (more units alive, e.g. the 2v1 after a death).
LAZY = ("dmg_share", "heal_share", "engaged_pct", "stealth_pct", "ahead_engaged_pct", "ahead_stealth_pct")
PLAY = ("cc_per_min", "enemy_loc_pct", "interrupts_per_min", "heal_per_min") + LAZY


def lazy_summary(rows) -> dict:
    """rows: (damage share or nan, healing share or nan, alive, engaged, stealth, ahead, ahead engaged, ahead stealth
    ms) per unit and episode -> the LAZY metrics in % (missing where there is nothing to divide by)."""
    out = {}
    d = [r[0] for r in rows if r[0] == r[0]]
    h = [r[1] for r in rows if r[1] == r[1]]
    alive, eng, hide, ahead, a_eng, a_hide = (sum(r[i] for r in rows) for i in range(2, 8))
    if d:
        out["dmg_share"] = round(100.0 * float(np.mean(d)), 2)
    if h:
        out["heal_share"] = round(100.0 * float(np.mean(h)), 2)
    if alive:
        out["engaged_pct"] = round(100.0 * eng / alive, 2)
        out["stealth_pct"] = round(100.0 * hide / alive, 2)
    if ahead:
        out["ahead_engaged_pct"] = round(100.0 * a_eng / ahead, 2)
        out["ahead_stealth_pct"] = round(100.0 * a_hide / ahead, 2)
    return out


class PlayStats:
    """Per class: CC landed per minute, enemy-team time under loss of control, interrupts, healing, casts per
    ability, and the LAZY statistics; the LAZY ones also per team comp and class (progress.csv) and per comp pair and
    class (play.jsonl)."""

    def __init__(self, man, tick_ms: int, window: int = 400):
        self.man, self.tick_ms, self.window = man, tick_ms, window
        self.rows = {i: [] for i in range(len(man.classes))}
        self.team_rows: dict[tuple[str, int], list] = {}
        self.pair_rows: dict[tuple[str, int], list] = {}

    def _push(self, r, row):
        r.append(row)
        if len(r) > self.window:
            del r[:len(r) - self.window]

    def add(self, st, envs):
        for e in envs:
            sec = max(float(st["ticks"][e]) * self.tick_ms / 1000.0, 1.0)
            U = int(st["n_units"][e])
            ts = U // 2
            cls = [int(x) for x in st["cls"][e][:U]]
            teams = [team_name(self.man, cls[t * ts:(t + 1) * ts]) for t in (0, 1)]
            dmg = [float(x) for x in st["dmg_done"][e][:U]]
            heal = [float(x) for x in st["heal_done"][e][:U]]
            tdmg = [sum(dmg[t * ts:(t + 1) * ts]) for t in (0, 1)]
            theal = [sum(heal[t * ts:(t + 1) * ts]) for t in (0, 1)]
            for k in range(U):
                c, t = cls[k], k // ts
                foes = [j for j in range(U) if j // ts != t]
                lazy = (dmg[k] / tdmg[t] if tdmg[t] > 0 else float("nan"),
                        heal[k] / theal[t] if theal[t] > 0 else float("nan"),
                        *(float(st[f][e][k]) for f in ("alive_ms", "engaged_ms", "stealth_ms", "ahead_ms",
                                                       "ahead_engaged_ms", "ahead_stealth_ms")))
                self._push(self.rows[c], (sec, float(st["cc_landed"][e][k]),
                                          sum(float(st["loc_ms"][e][j]) for j in foes) / (1000.0 * len(foes)),
                                          float(st["interrupts"][e][k]), st["casts"][e][k].astype(np.float32).copy(),
                                          heal[k]) + lazy)
                self._push(self.team_rows.setdefault((teams[t], c), []), lazy)
                self._push(self.pair_rows.setdefault((f"{teams[t]}_vs_{teams[1 - t]}", c), []), lazy)

    def summary(self) -> dict:
        """play/<class>/<metric> and play/<team comp>/<class>/<LAZY metric>, for progress.csv."""
        out = {}
        for c, rows in self.rows.items():
            if not rows:
                continue
            key = self.man.classes[c]["key"]
            sec = sum(r[0] for r in rows)
            out[f"play/{key}/cc_per_min"] = round(sum(r[1] for r in rows) / (sec / 60.0), 3)
            out[f"play/{key}/enemy_loc_pct"] = round(100.0 * sum(r[2] for r in rows) / sec, 2)
            out[f"play/{key}/interrupts_per_min"] = round(sum(r[3] for r in rows) / (sec / 60.0), 3)
            out[f"play/{key}/heal_per_min"] = round(sum(r[5] for r in rows) / (sec / 60.0), 1)
            out.update({f"play/{key}/{m}": v for m, v in lazy_summary([r[6:] for r in rows]).items()})
        for (team, c), rows in self.team_rows.items():
            key = self.man.classes[c]["key"]
            out.update({f"play/{team}/{key}/{m}": v for m, v in lazy_summary(rows).items()})
        return out

    def pairs(self) -> dict:
        """{"<my team>_vs_<their team>": {class: {LAZY metric: value}}}, for play.jsonl."""
        out: dict[str, dict] = {}
        for (pair, c), rows in self.pair_rows.items():
            out.setdefault(pair, {})[self.man.classes[c]["key"]] = lazy_summary(rows)
        return out

    def usage(self) -> dict:
        out = {}
        for c, rows in self.rows.items():
            if not rows:
                continue
            mc = self.man.classes[c]
            mins = sum(r[0] for r in rows) / 60.0
            tot = np.sum([r[4] for r in rows], axis=0)
            out[mc["key"]] = {k: round(float(tot[j]) / mins, 3) for j, k in enumerate(mc["slots"])}
        return out


class PairStats:
    """Self-play results per comp pair: the share of the matches between comps a and b that a won (either team);
    in explicit-matchup runs, the share team 0 won per matchup."""

    def __init__(self, keys: list[str], window: int = 400):
        self.window = window
        self.res: dict[str, list[float]] = {k: [] for k in keys}

    def add(self, key: str, won: float):
        if key not in self.res:
            return
        r = self.res[key]
        r.append(won)
        if len(r) > self.window:
            del r[:len(r) - self.window]

    def summary(self) -> dict:
        return {f"rollout/pair/{k}": round(float(np.mean(v)), 4) for k, v in self.res.items() if v}


def max_ticks_of(args) -> int:
    """The arena time limit (max_s, 180 s by default) in engine ticks of the run's own tick (args.tick_ms; a
    namespace from before the Hydra configs ran at the default 50 ms). The engine's timeout, its time_left
    observation and the fast-win bonus (reward_win_fast x the share of the limit left) all follow cfg.max_ticks."""
    tick = int(getattr(args, "tick_ms", core.DEFAULT_CONFIG["tick_ms"]))
    return int(round(float(getattr(args, "max_s", 180.0)) * 1000.0 / tick))


def make_sim(R, args, n, **kw):
    """An arena sim of the run `args` (run_namespace, or a tool's namespace from a run config) with n envs; kw
    adds or overrides DuelCore fields (the training sim's rewards and randomization)."""
    base = sim_kw_of(args)
    base.update(kw)
    return core.DuelCore(R, num_envs=n, num_threads=args.threads, mode=core.enums()["MODE_ARENA"],
                         flag_out_radius=0.0, **base)


def arena_rules_kw(args) -> dict:
    """The arena's healing rules from a namespace of the old flag names (also used by the recorder and eval tools)."""
    return dict(arena_heal_done_pct=float(getattr(args, "arena_heal_done", -10.0)),
                dampening=1 if getattr(args, "damp", False) else 0,
                damp_start_pct=float(getattr(args, "damp_start", 0.0)), damp_rate_pct=float(getattr(args, "damp_rate", 1.0)),
                damp_step_s=float(getattr(args, "damp_step", 10.0)), damp_max_pct=float(getattr(args, "damp_max", 100.0)),
                damp_delay_s=float(getattr(args, "damp_delay", 0.0)),                  # ABI 12
                damp_start_healer_pct=float(getattr(args, "damp_start_healer", 0.0)),
                arena_first_death=1 if getattr(args, "first_death", False) else 0,    # ABI 13
                healer_heal_done_pct=float(getattr(args, "healer_heal", 0.0)))        # ABI 15


SIM_KW_SKIP = ("mode", "flag_out_radius", "record_events", "num_envs", "num_threads")


def sim_kw_of(args) -> dict:
    """The arena layout, rules and timing of a run, for make_sim and the recorder (recorder.record_arena sim_kw).
    A run namespace from the Hydra config carries its full engine config (args.engine); a namespace with only
    the old flag names gets those plus the engine defaults."""
    if getattr(args, "engine", None) is not None:
        kw = {k: v for k, v in dict(args.engine).items() if k not in SIM_KW_SKIP}
        kw["team_size"] = getattr(args, "team_size", 2)
        return kw
    kw = dict(team_size=getattr(args, "team_size", 2), arena_radius=args.arena_radius,
              arena_start_dist=args.start_dist, countdown_ms=args.countdown_ms,
              arena_pillars=getattr(args, "pillars", 0), max_ticks=max_ticks_of(args), **arena_rules_kw(args))
    for k in ("tick_ms", "frame_skip"):
        if hasattr(args, k):
            kw[k] = int(getattr(args, k))
    return kw


def run_namespace(cfg, tm: tc.Timing, team_size: int) -> types.SimpleNamespace:
    """The run's sim settings under the old flag names (eval_arena.run_args reads these back from a checkpoint)
    plus the full engine config (engine) that make_sim and sim_kw_of use."""
    e = cfg.engine
    return types.SimpleNamespace(
        threads=int(cfg.threads), eval_envs=int(cfg.eval.envs), eval_seed=int(cfg.eval.seed), team_size=team_size,
        tick_ms=tm.tick_ms, frame_skip=tm.frame_skip, max_s=float(e.max_s), arena_radius=float(e.arena_radius),
        start_dist=float(e.arena_start_dist), countdown_ms=int(e.countdown_ms), pillars=int(e.arena_pillars),
        arena_heal_done=float(e.arena_heal_done_pct), damp=bool(e.dampening), damp_start=float(e.damp_start_pct),
        damp_rate=float(e.damp_rate_pct), damp_step=float(e.damp_step_s), damp_max=float(e.damp_max_pct),
        damp_delay=float(e.damp_delay_s), damp_start_healer=float(e.damp_start_healer_pct),
        first_death=bool(e.arena_first_death), healer_heal=float(e.healer_heal_done_pct), ruleset=cfg.sim.ruleset,
        engine={**tc.eval_sim_kw(cfg, tm), "team_size": team_size})


def evaluate_vs_bots(pol, R, man, E, args, dev, pairs) -> dict:
    """Greedy policy as team 0 against the scripted class bots as team 1, every comp pair (team 0, team 1)."""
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
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev).view(n * U, -1)
                m = torch.as_tensor(masks, device=dev).bool().view(n * U, T_N, -1)
                act, _, _, _ = pol.act(o, cls, m, greedy=True)
            obs, masks, _, done, _, _, st = sim.step(env_action(act).view(n, U, 4).cpu().numpy().astype(np.int32))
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
    """One recorded match per comp, policy vs policy or policy vs bots, for the viewers: greedy, or sampled (the
    file name ends in _sampled)."""
    from duelgym import recorder
    out_dir.mkdir(parents=True, exist_ok=True)
    pol.eval()
    E = core.enums()
    paths = []
    for c in comps:
        ci = torch.as_tensor(list(c), device=dev).long()

        def policy(obs, masks):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev)
                m = torch.as_tensor(masks, device=dev).bool()
                act, _, _, _ = pol.act(o, ci, m, greedy=not sampled)
            return env_action(act).cpu().numpy()

        ts = len(c) // 2
        bots = [0] * ts + (class_bots(man, E, c[ts:]) if vs_bots else [0] * ts)
        tag = ("bots" if vs_bots else "policy") + ("_sampled" if sampled else "")
        p = out_dir / f"it{it:05d}_{comp_name(man, c).replace('+', '-')}_{tag}.jsonl"   # dashboard-safe name
        recorder.record_arena(R, man, c, bots, seed=it, policy=policy, path=p, sim_kw=sim_kw_of(args),
                              ruleset_name=getattr(args, "ruleset", "wotlk335"))
        paths.append(p)
    return paths


def check_rewards(rw):
    """A timeout must stay the worst result for both teams: loss - win_hp > timeout."""
    if not (rw.reward_loss - rw.reward_win_hp > rw.reward_timeout and rw.reward_win_fast >= 0.0):
        raise SystemExit(f"reward.reward_win_hp {rw.reward_win_hp}: a loss would be worth "
                         f"{rw.reward_loss - rw.reward_win_hp}, not more than a timeout ({rw.reward_timeout}); keep "
                         f"reward_win_hp below {rw.reward_loss - rw.reward_timeout:.2f} and reward_win_fast >= 0")


def spec_str(x) -> str | None:
    """A matchup spec from the config: a string "a,b" or a list [a, b] (Hydra override teams=[a,b])."""
    if x is None or isinstance(x, str):
        return x
    return ",".join(str(v) for v in x)


def matchup_setup(cfg, man):
    """(pool_mode, teams, pairs, team size) from cfg.comps / cfg.teams."""
    comps, tms = spec_str(cfg.comps), spec_str(cfg.teams)
    if comps and tms:
        raise SystemExit("give comps or teams, not both")
    if tms:
        teams = parse_teams(tms, man)
        return True, teams, [a + b for a in teams for b in teams], len(teams[0])   # every ordered pair, mirrors too
    pairs = parse_comps(comps or "rogue+mage:rogue+mage", man)
    return False, [], pairs, len(pairs[0]) // 2


def legacy_config(cfg, tm: tc.Timing, ns) -> dict:
    """The upstream argparse names of this run's settings (tools/ and the viewer read ck["config"] / run.json)."""
    out = {k: v for k, v in vars(ns).items() if k != "engine"}
    out.update(run=cfg.run, envs=int(cfg.envs), steps=float(cfg.total_steps), comps=spec_str(cfg.comps),
               teams=spec_str(cfg.teams),
               rollout=int(cfg.ppo.rollout), epochs=int(cfg.ppo.epochs), minibatches=int(cfg.ppo.minibatches),
               lr=float(cfg.ppo.lr), gamma=tm.gamma, gae=tm.gae_lambda, clip=float(cfg.ppo.clip),
               ent=float(cfg.ppo.ent), vf=float(cfg.ppo.vf), hidden=int(cfg.model.hidden),
               shaping=float(cfg.reward.shaping_hp_coef), pool_frac=float(cfg.opponents.pool_frac),
               bot_frac=float(cfg.opponents.bot_frac), pool_every=int(cfg.opponents.pool_every),
               pool_size=int(cfg.opponents.pool_size), league=bool(cfg.league.enabled),
               league_from=int(cfg.league.from_iter), league_slots=int(cfg.league.slots), opp_every=tm.opp_every,
               eval_every=int(cfg.eval.every), record_every=int(cfg.record.every),
               record_pairs=int(cfg.record.pairs), device=cfg.device, seed=int(cfg.seed),
               max_iters=int(cfg.max_iters), amp=cfg.amp, ent_final=float(cfg.ppo.ent_final),
               lr_final=float(cfg.ppo.lr_final), anneal_iters=int(cfg.ppo.anneal_iters),
               win_hp=float(cfg.reward.reward_win_hp), win_fast=float(cfg.reward.reward_win_fast),
               rand_cd=float(cfg.rand.rand_cd_prob), rand_stat=float(cfg.rand.rand_stat_pct),
               healer_immune=float(cfg.rand.rand_healer_immune_prob), hp_bonus=float(cfg.rand.rand_hp_bonus_pct),
               no_stop_cast=not cfg.model.stop_cast, ab_floor=float(cfg.ppo.ab_floor),
               ab_floor_coef=float(cfg.ppo.ab_floor_coef), init_from=cfg.init_from)
    return out


TIME_COLS = ["time/iter_s", "time/rollout_s", "time/env_s", "time/fwd_s", "time/update_s", "time/update_wait_s",
             "time/eval_s", "time/record_s", "time/ckpt_s", "time/sps", "time/sps_rollout", "time/sps_update",
             "time/policy_lag"]


def arena_columns(man, keys, pair_keys, team_keys, rollout_pairs, pairs, ts, pool_mode) -> list[str]:
    side_teams = list(dict.fromkeys(tuple(c[:ts]) for c in pairs)) + list(dict.fromkeys(tuple(c[ts:]) for c in pairs))
    side_teams = list(dict.fromkeys(side_teams))      # every team comp that plays, in order
    play_cols = ([f"play/{k}/{m}" for k in keys for m in PLAY]
                 + [f"play/{team_name(man, t)}/{man.classes[c]['key']}/{m}" for t in side_teams
                    for c in dict.fromkeys(t) for m in LAZY])
    return (["time/total_timesteps", "time/iter", "time/fps", "rollout/ep_len_mean", "rollout/win_rate_team0",
             "rollout/timeout_rate", "rollout/draw_rate", "rollout/episodes", "rollout/damp_end", "train/loss",
             "train/pg_loss", "train/value_loss", "train/entropy", "train/approx_kl", "train/clip_frac",
             "train/explained_var", "eval/win_vs_bots"] + [f"eval/{k}" for k in pair_keys]
            + ([f"eval/team/{k}" for k in team_keys] if pool_mode else [])
            + [f"rollout/pair/{k}" for k in rollout_pairs] + ["pool/size"] + play_cols
            + ["league/size", "league/min_win", "league/opponent_win", "train/lr", "train/ent_coef", "train/ab_floor"]
            + TIME_COLS)


def run(cfg) -> dict:
    """One training run from a composed config (configs/train/arena.yaml). Returns the last iteration's numbers."""
    tm = tc.timing(cfg)
    o_cfg, p_cfg = cfg.opponents, cfg.ppo
    torch.manual_seed(cfg.seed)
    rng = np.random.default_rng(cfg.seed)
    dev = torch.device(cfg.device)
    globals_override = ruleset.check_trainer_globals(cfg.sim.get("globals_override"))   # server timing knobs
    R, man, _ = ruleset.compile_ruleset(cfg.sim.ruleset, globals_override=globals_override)
    E = core.enums()
    run_dir = Path(cfg.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    check_rewards(cfg.reward)
    pool_mode, teams, pairs, ts = matchup_setup(cfg, man)
    U = 2 * ts
    ns = run_namespace(cfg, tm, ts)
    train_kw = {k: v for k, v in tc.train_sim_kw(cfg, tm).items() if k not in ns.engine}

    N = int(cfg.envs)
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

    from train_selfplay import schedule
    mkw = {k: v for k, v in tc.model_kw(cfg).items() if k != "hidden"}

    def make_policy():
        return make_policy_for(names, R, int(cfg.model.hidden), dev, stop_cast=bool(cfg.model.stop_cast),
                               slot_class=bool(cfg.model.slot_class), **mkw)
    pol = make_policy()
    init_note = None
    if cfg.init_from and not cfg.resume:   # a warm start (a resume ignores it)
        ck0 = torch.load(cfg.init_from, map_location=dev, weights_only=False)
        c0 = ck0.get("config", {})
        if c0.get("obs_dim") != D or c0.get("n_targets", 2) != T_N:
            raise SystemExit(f"init_from {cfg.init_from}: observation layout {c0.get('obs_dim')} features, this "
                             f"engine has {D}: migrate the checkpoint first (tools/migrate_ckpt.py / migrate_class.py)")
        if c0.get("arch"):
            raise SystemExit(f"init_from {cfg.init_from}: a {c0['arch']} checkpoint (train_arena_lstm.py), not a "
                             f"feed-forward one")
        try:
            pol.load_state_dict(ck0["policy"])
        except RuntimeError as ex:   # another model.hidden
            raise SystemExit(f"init_from {cfg.init_from}: {ex}")
        init_note = {"path": str(cfg.init_from), "iter": ck0.get("iter"), "arch": "feed-forward",
                     "team_size": c0.get("team_size")}
        print(f"initialized from {cfg.init_from} (iter {init_note['iter']})", flush=True)
        del ck0
    opt = torch.optim.Adam(pol.parameters(), lr=float(p_cfg.lr), eps=float(p_cfg.adam_eps), fused=dev.type == "cuda")
    if cfg.amp not in ("none", "bf16"):
        raise ValueError(f"amp must be none or bf16, got {cfg.amp!r}")
    amp = cfg.amp == "bf16" and dev.type == "cuda"

    def autocast():
        return torch.autocast("cuda", dtype=torch.bfloat16, enabled=amp)
    pool = [copy.deepcopy(pol.state_dict())]
    pool_iters = [0]
    lg = cfg.league
    league = (League(run_dir, D, rng, first_iter=int(lg.from_iter), power=float(lg.power), floor=float(lg.floor),
                     ema=float(lg.ema), ema_batch_games=int(lg.ema_batch_games), ema_max_batches=int(lg.ema_max_batches))
              if lg.enabled else None)
    slots = OpponentSlots(make_policy, int(lg.slots) if league else 1, N, np.flatnonzero(kind == 1),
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

    from omegaconf import OmegaConf
    config = legacy_config(cfg, tm, ns)
    config.update(obs_dim=D, obs_names=names, n_classes=int(R.n_classes), mask_dim=core.MASK_DIM, ruleset=cfg.sim.ruleset,
                  globals_override=globals_override,
                  cast_idx=cast_idx, sim=core.config_to_dict(sim.cfg), classes=[c["key"] for c in man.classes],
                  class_names=[c["class"] for c in man.classes], mode="arena", team_size=ts, n_targets=T_N,
                  comps_idx=[list(c) for c in pairs], teams_idx=[list(t) for t in teams],
                  hydra=OmegaConf.to_container(cfg, resolve=True), timing=tm.as_dict(), engine=ns.engine,
                  trainer="train_arena.py")
    total, it = 0, 0
    resume_iter = None
    if cfg.resume:
        ck = torch.load(run_dir / "ckpt_latest.pt", map_location=dev, weights_only=False)
        if ck["config"].get("obs_dim") != D or ck["config"].get("n_targets", 2) != T_N:
            raise SystemExit("resume: the checkpoint was trained on a different observation layout / target head")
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
        print(f"resumed {cfg.run} at iter {it}, {total:,} steps", flush=True)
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
    cols = arena_columns(man, keys, pair_keys, team_keys, rollout_pairs, pairs, ts, pool_mode)
    n_params = sum(p.numel() for p in pol.parameters())
    tracker = Tracker(cfg, run_dir, cols, resume_iter=resume_iter,
                      extra_config={"derived": {**tm.as_dict(), "obs_dim": D, "n_params": n_params, "team_size": ts,
                                                "n_classes": int(R.n_classes), "learner_rows_per_step": int(learn.sum())},
                                    "engine_struct": core.config_to_dict(sim.cfg),
                                    "code": tc.code_fingerprint(__file__)})
    review = ReviewHook(cfg.review, run_dir, int(cfg.record.every))
    play = PlayStats(man, sim.cfg.tick_ms, int(cfg.log.play_window))

    T = int(p_cfg.rollout)
    MD = core.MASK_DIM
    obs_dtype = torch.bfloat16 if amp else torch.float32   # bf16 matmuls read bf16 inputs anyway

    def new_buffer():
        return {"obs": torch.zeros((T, N, U, D), device=dev, dtype=obs_dtype),
                "mask": torch.zeros((T, N, U, T_N, MD), dtype=torch.bool, device=dev),
                "act": torch.zeros((T, N, U, 4), dtype=torch.long, device=dev),
                "cls": torch.zeros((T, N, U), dtype=torch.long, device=dev),   # teams: classes change per episode
                "logp": torch.zeros((T, N, U), device=dev), "val": torch.zeros((T, N, U), device=dev),
                "rew": torch.zeros((T, N, U), device=dev), "done": torch.zeros((T, N), device=dev), "last_v": None}
    bufs = [new_buffer()] + ([new_buffer()] if updater.is_async else [])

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
        """One rollout of T decisions per env into buf with `model` (the learner, or the async actor)."""
        nonlocal obs, masks
        t_start = time.perf_counter()
        model.eval()
        for t in range(T):
            ta0 = time.perf_counter()
            o = torch.from_numpy(obs).to(dev, non_blocking=True)
            m = torch.from_numpy(masks).to(dev, non_blocking=True).bool()
            with torch.no_grad(), autocast():
                fo, fm, fc = o.view(N * U, D), m.view(N * U, T_N, MD), cls_t.view(N * U)
                act, logp, _, v = model.act(fo, fc, fm)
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
            buf["done"][t] = torch.from_numpy(done).to(dev, non_blocking=True).float()
            if done.any():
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
        with torch.no_grad():   # the bootstrap value after the last step (fp32, as upstream)
            o = torch.as_tensor(obs, device=dev).view(N * U, D)
            buf["last_v"] = model.value_of(o, cls_t.view(N * U)).view(N, U)
        if dev.type == "cuda":
            torch.cuda.current_stream(dev).synchronize()
        clock.add("rollout", time.perf_counter() - t_start)

    lm = learn_t.unsqueeze(0).expand(T, N, U).reshape(-1)
    rows = lm.nonzero().squeeze(1)            # learner rows; minibatches gather from the buffer
    clip = float(p_cfg.clip)
    ab_floor, ab_coef = float(p_cfg.ab_floor), float(p_cfg.ab_floor_coef)
    eps = float(p_cfg.adv_eps)

    def update(buf, ent_c) -> dict:
        """GAE per agent and PPO on the learner slots; the policy term only where the agent was alive to decide."""
        with torch.no_grad():
            adv, ret = gae(buf["rew"], buf["val"], buf["done"], buf["last_v"], tm.gamma, tm.gae_lambda)
        pol.train()
        flat_obs = buf["obs"].view(-1, D)
        b_mask = buf["mask"].view(-1, T_N, MD)[lm]
        b_act = buf["act"].view(-1, 4)[lm]
        b_logp = buf["logp"].view(-1)[lm]
        b_adv = adv.view(-1)[lm]
        b_ret = ret.view(-1)[lm]
        b_cls = buf["cls"].view(-1)[lm]
        b_alive = (flat_obs[:, self_alive][rows] > 0.5).float()
        nb = rows.numel()
        mb = max(1, nb // int(p_cfg.minibatches))
        stats = StatSum()
        for _ in range(int(p_cfg.epochs)):
            perm = torch.randperm(nb, device=dev)
            for s in range(0, nb, mb):
                idx = perm[s:s + mb]
                with autocast():
                    out = pol.act(flat_obs[rows[idx]].float(), b_cls[idx], b_mask[idx], action=b_act[idx],
                                  floor=ab_floor)
                _, logp, ent, v = out[:4]
                v = v.float()
                al = b_alive[idx]
                na = al.sum().clamp(min=1.0)
                a = b_adv[idx]
                am = (a * al).sum() / na
                astd = (((a - am) ** 2 * al).sum() / na).sqrt()
                a = (a - am) / (astd + eps)
                ratio = torch.exp(logp - b_logp[idx])
                pg = -(torch.min(ratio * a, torch.clamp(ratio, 1 - clip, 1 + clip) * a) * al).sum() / na
                vl = 0.5 * F.mse_loss(v, b_ret[idx])
                el = (ent * al).sum() / na
                loss = pg + float(p_cfg.vf) * vl - ent_c * el
                if ab_floor > 0:
                    fl = (out[4] * al).sum() / na
                    loss = loss + ab_coef * fl
                    stats.add(fl=fl)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                nn.utils.clip_grad_norm_(pol.parameters(), float(p_cfg.max_grad_norm))
                opt.step()
                with torch.no_grad():
                    stats.add(loss=loss, pg=pg, vl=vl, ent=el, kl=((b_logp[idx] - logp) * al).sum() / na,
                              cf=(((ratio - 1).abs() > clip).float() * al).sum() / na)
        with torch.no_grad():
            ev = 1 - torch.var(b_ret - buf["val"].view(-1)[lm]) / (torch.var(b_ret) + eps)
        out = stats.total()
        out["ev"] = float(ev)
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

    def row_of(stats, n) -> dict:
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
               "eval/win_vs_bots": last_eval.get("all", ""), "pool/size": len(pool)}
        row.update({f"eval/{k}": last_eval.get(k, "") for k in pair_keys})
        row.update({f"eval/team/{k}": last_eval.get(f"team/{k}", "") for k in team_keys})
        row.update(pair_stats.summary())
        row.update(play.summary())
        row.update({"train/lr": f"{lr_now:.3g}", "train/ent_coef": f"{ent_coef:.3g}",
                    "train/ab_floor": round(stats["fl"] / n, 4) if ab_floor > 0 else ""})
        if league and league.p:
            row.update({"league/size": len(league.names()), "league/min_win": round(min(league.p.values()), 3),
                        "league/opponent_win": round(float(np.mean([league.p.get(n, 0.5) for n in slots.names])), 3)})
        return row

    batch = T * N * U
    learner_rows = int(rows.numel())
    result = {"iter": it, "total_steps": total}
    t_it = time.perf_counter()
    fps = 0.0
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
        row = row_of(stats, n)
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
        print(f"it {it:5d} steps {total:,} fps {fps:,.0f} ent {row['train/entropy']} kl {row['train/approx_kl']} "
              f"ev {row['train/explained_var']} eplen {row['rollout/ep_len_mean']} "
              f"(it {iter_s:.2f}s roll {roll_s:.2f}s env {ph.get('env', 0.0):.2f}s upd {t_upd:.2f}s "
              f"wait {t_wait:.2f}s) eval {short}", flush=True)
        if league and it % int(cfg.eval.every) == 0:
            print(f"   league ({len(league.names())}): hardest {league.summary()}; now vs {', '.join(slots.names)}",
                  flush=True)
        result = {"iter": it, "total_steps": total, "fps": fps, **{k: row[k] for k in row if k.startswith("time/")},
                  **{k: row[k] for k in ("train/loss", "train/approx_kl", "train/clip_frac", "train/entropy")}}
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


CONFIG_NAME = "train/arena"


def main(overrides: list[str] | None = None) -> dict:
    """Programmatic entry (tests, tools): compose configs/train/arena.yaml with Hydra overrides and train."""
    return run(tc.compose(CONFIG_NAME, overrides or []))


if __name__ == "__main__":
    import hydra

    hydra.main(config_path=str(tc.CONFIG_DIR), config_name=CONFIG_NAME, version_base="1.3")(run)()
