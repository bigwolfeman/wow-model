"""PPO self-play trainer for RL_Duel (Hydra config: configs/train/duel.yaml).

Both agent slots of most envs are driven by the learning policy (shared weights, class-conditioned
ability heads); a fraction of envs put a frozen snapshot from the opponent pool in slot 1, another
fraction a scripted bot. Only learner-controlled slots contribute to the PPO loss.

  python python/train_selfplay.py run=smoke envs=256 total_steps=2e5 device=cpu amp=none wandb.mode=disabled
  python python/train_selfplay.py run=duel_20hz                                  # a real run on the training machine (20 Hz)
  python python/train_selfplay.py run=duel_up sim=upstream                       # upstream's 10 Hz, bit for bit

Every hyperparameter comes from the composed config; wandb gets all of it (trainkit/tracking.py). Outputs in
run_dir (${paths.runs_root}/${run}): .hydra/, run.json, progress.csv, play.jsonl, bounded checkpoints
(trainkit/ckpt.py), replays/ (the newest record.keep_steps record steps), review/ (rendered videos).
"""
from __future__ import annotations

import copy
import datetime as dt
import json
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
from duelgym.sampling import categorical  # noqa: E402
from trainkit import config as tc  # noqa: E402
from trainkit.ckpt import Checkpoints, prune_replays, save_atomic  # noqa: E402,F401  (save_atomic: tools import it)
from trainkit.loop import PhaseClock, ReviewHook, StatSum, Updater, drive, gae  # noqa: E402
from trainkit.tracking import Tracker  # noqa: E402

NEG = -1e9


def mlp_torso(obs_dim: int, hidden: int, layers: int) -> nn.Sequential:
    """`layers` Linear layers of width `hidden`, LayerNorm after all but the last, ReLU after each. With 3 layers
    this is upstream's torso (same module indices, so old checkpoints load)."""
    mods, d = [], obs_dim
    for i in range(layers):
        mods.append(nn.Linear(d, hidden))
        if i < layers - 1:
            mods.append(nn.LayerNorm(hidden))
        mods.append(nn.ReLU())
        d = hidden
    return nn.Sequential(*mods)


class Policy(nn.Module):
    """Shared torso, per-class ability and value heads. The move and face heads are conditioned on
    the sampled ability (autoregressive).

    With `cast_idx` (index of the self.casting feature) the policy structures casting the way a player
    does: while a cast bar runs, the default is to keep casting (move forced to none, no facing away),
    and a policy-only STOP action (ability index MASK_DIM, low prior) is the way to move and thereby
    cancel. The engine only ever sees ability 0 plus the move, so the game rules are unchanged."""

    STOP_PRIOR = -4.0   # initial STOP logit: ~2% per casting decision, so most early casts complete

    def __init__(self, obs_dim: int, n_classes: int, hidden: int = 512, emb: int = 32, cast_idx: int = -1, *,
                 torso_layers: int = 3, head_hidden: int | None = None, stop_prior: float = STOP_PRIOR,
                 head_init_gain: float = 0.01, value_init_gain: float = 1.0):
        """The keyword defaults are upstream's architecture (tools rebuild checkpoints from before the Hydra
        configs with them); the trainer passes every value from model/ (trainkit.config.model_kw)."""
        super().__init__()
        hh = hidden // 2 if head_hidden is None else head_hidden
        self.n_classes = n_classes
        self.cast_idx = cast_idx
        self.n_ab = core.MASK_DIM + (1 if cast_idx >= 0 else 0)
        self.torso = mlp_torso(obs_dim, hidden, torso_layers)
        self.ability = nn.Linear(hidden, n_classes * self.n_ab)       # per-class ability heads
        self.ab_emb = nn.Embedding(n_classes * self.n_ab, emb)        # (class, chosen ability)
        self.move = nn.Sequential(nn.Linear(hidden + emb, hh), nn.ReLU(), nn.Linear(hh, core.N_MOVE))
        self.face = nn.Sequential(nn.Linear(hidden + emb, hh), nn.ReLU(), nn.Linear(hh, core.N_FACE))
        self.value = nn.Linear(hidden, n_classes)                      # per-class value heads
        for m in (self.ability, self.move[-1], self.face[-1]):
            nn.init.orthogonal_(m.weight, head_init_gain)
            nn.init.zeros_(m.bias)
        if cast_idx >= 0:
            with torch.no_grad():
                self.ability.bias.view(n_classes, self.n_ab)[:, core.MASK_DIM] = stop_prior
        nn.init.orthogonal_(self.value.weight, value_init_gain)
        nn.init.zeros_(self.value.bias)
        # Abilities with a cast or channel time: choosing one stops the unit for this decision, as a player
        # stops to cast. Without it "cast-time spell + move" is a silent no-op (FAIL_MOVING) that the entropy
        # bonus keeps feeding. Saved with the weights; checkpoints from before it load with the table off.
        self.register_buffer("stop_cast", torch.zeros(n_classes, self.n_ab, dtype=torch.bool))

    def _load_from_state_dict(self, state_dict, prefix, *args, **kwargs):
        if prefix + "stop_cast" not in state_dict:   # an older checkpoint: keep the current table
            state_dict[prefix + "stop_cast"] = self.stop_cast.clone()
        super()._load_from_state_dict(state_dict, prefix, *args, **kwargs)

    def value_of(self, obs, cls):
        h = self.torso(obs)
        return self.value(h).gather(1, cls.view(-1, 1)).squeeze(1)

    def act(self, obs, cls, mask, action=None, greedy=False):
        """Sample (or score a given `action` [B, 3]). Returns action, log-prob, entropy, value.
        Actions use the policy's ability index (STOP = MASK_DIM); convert with env_action()."""
        h = self.torso(obs)
        B = obs.shape[0]
        ab = self.ability(h).view(B, self.n_classes, self.n_ab)
        ab = ab.gather(1, cls.view(B, 1, 1).expand(B, 1, self.n_ab)).squeeze(1)
        casting = None
        if self.cast_idx >= 0:
            casting = obs[:, self.cast_idx] > 0.5
            mask = torch.cat([mask, casting.unsqueeze(1)], 1)          # STOP only while casting
        ab = ab.masked_fill(~mask, NEG)
        v = self.value(h).gather(1, cls.view(B, 1)).squeeze(1)
        a_ab, lp_ab, en_ab = categorical(ab, None if action is None else action[:, 0], greedy)
        hm = torch.cat([h, self.ab_emb(cls * self.n_ab + a_ab)], -1)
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
        a_mv, lp_mv, en_mv = categorical(mv, None if action is None else action[:, 1], greedy)
        a_fc, lp_fc, en_fc = categorical(fc, None if action is None else action[:, 2], greedy)
        if action is None:
            action = torch.stack([a_ab, a_mv, a_fc], -1)
        return action, lp_ab + lp_mv + lp_fc, en_ab + en_mv + en_fc, v

    forward = act


def stop_cast_table(R, n_ab: int) -> torch.Tensor:
    """[class, policy ability index] True where the class's slot is a spell with a cast or channel time."""
    t = torch.zeros(int(R.n_classes), n_ab, dtype=torch.bool)
    for c in range(int(R.n_classes)):
        k = R.classes[c]
        for j in range(k.n_slots):
            if R.spells[k.slots[j]].cast_ms > 0:
                t[c, j + 1] = True
    return t


IDLE_NOT_A_REASON = {"evocation_aura", "bloodrage_buff", "pvp_trinket_immunity", "wotf_immunity"}


def major_cd_aura_features(R, names: list[str], man=None, min_cd_ms: int = 60000) -> list[int]:
    """Observation indices of `enemy.aura[<id>].active` for the enemy's major cooldown buffs: auras a spell with a
    base cooldown of 60 s or more puts on its caster (Ice Block, Icy Veins, the Water Elemental, Mirror Image,
    Retaliation, Recklessness, Bladestorm, Evasion, Cloak of Shadows, Shadow Dance, ...). Not the 30 s wards
    (one could be kept up all the time), and not what is no reason to wait (IDLE_NOT_A_REASON: a channeled
    Evocation is a reason to attack)."""
    E = core.enums()
    skip = {int(a["wow_id"]) for a in (man.auras if man else []) if a.get("key") in IDLE_NOT_A_REASON}
    ids = set()
    for s in range(int(R.n_spells)):
        sd = R.spells[s]
        if sd.cooldown_ms < min_cd_ms:
            continue
        for k in range(sd.n_effects):
            ef = sd.effects[k]
            if ef.type == E["EFF_APPLY_AURA"] and ef.target == E["TGT_SELF"] and ef.aura >= 0:
                ad = R.auras[ef.aura]
                if not (ad.flags & E["AF_DEBUFF"]) and not (ad.flags & E["AF_HIDDEN"]) and int(ad.wow_id) not in skip:
                    ids.add(int(ad.wow_id))
    return [i for i, n in enumerate(names) if n.startswith("enemy.aura[") and n.endswith("].active")
            and int(n[len("enemy.aura["):-len("].active")]) in ids]


def schedule(it: int, start: int, iters: int, a: float, b: float) -> float:
    """Linear from a (at iteration `start`) to b (at start + iters), then b; iters 0 = always a."""
    if iters <= 0:
        return a
    f = min(max((it - start) / iters, 0.0), 1.0)
    return a + (b - a) * f


def env_action(act: torch.Tensor) -> torch.Tensor:
    """Policy action -> engine action: STOP (ability MASK_DIM) is ability 0 plus the chosen move."""
    out = act.clone()
    out[..., 0] = torch.where(out[..., 0] >= core.MASK_DIM, torch.zeros_like(out[..., 0]), out[..., 0])
    return out


def eval_set(man) -> list[tuple[str, str, str, str]]:
    """Eval rollouts recorded for the dashboard: (class A, controller A, class B, controller B), controller
    "policy" = the network, "bot" = the class's scripted bot. Every class against every other class's bot,
    plus policy vs policy for every pair of classes."""
    keys = [c["key"] for c in man.classes]
    out = [(a, "policy", b, "bot") for a in keys for b in keys if a != b]
    out += [(a, "policy", b, "policy") for i, a in enumerate(keys) for b in keys[i + 1:]]
    return out


def record_eval_set(pol, R, man, out_dir: Path, it: int, dev, mode: str = "greedy", seed: int = 1,
                    sim_kw: dict | None = None, ruleset_name: str = "wotlk335") -> list[Path]:
    """Record one duel per eval_set() pairing to out_dir/it{it}_{a}-{ctrl}_vs_{b}-{ctrl}_s{seed}_{mode}.jsonl.
    sim_kw: the run's engine config (trainkit.config.eval_sim_kw: tick, time limit, rules); None = the defaults."""
    from duelgym import recorder
    out_dir.mkdir(parents=True, exist_ok=True)
    pol.eval()
    paths = []
    for a, ca, b, cb in eval_set(man):
        ci = torch.as_tensor([man.class_index(a), man.class_index(b)], device=dev).long()

        def policy(obs, masks):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev)
                m = torch.as_tensor(masks, device=dev).bool()
                act, _, _, _ = pol.act(o, ci, m, greedy=(mode == "greedy"))
            return env_action(act).cpu().numpy()

        bots = (man.classes[man.class_index(a)]["class"] if ca == "bot" else "none",
                man.classes[man.class_index(b)]["class"] if cb == "bot" else "none")
        p = out_dir / f"it{it:05d}_{a}-{ca}_vs_{b}-{cb}_s{seed}_{mode}.jsonl"
        recorder.record_duel(R, man, (a, b), bots, seed=seed, policy=policy, path=p, ruleset_name=ruleset_name,
                             **(sim_kw or {}))
        paths.append(p)
    return paths


def parse_matchups(spec: str, man) -> list[tuple[int, int]]:
    """"all" = every ordered pair of classes (mirrors included), else "a-b,c-d" with class keys."""
    if spec == "all":
        n = len(man.classes)
        return [(i, j) for i in range(n) for j in range(n)]
    out = []
    for m in spec.split(","):
        a, b = m.split("-")
        out.append((man.class_index(a), man.class_index(b)))
    return out


class PlayStats:
    """Rolling play-style statistics per class from finished self-play episodes: crowd control landed per
    minute, the share of the fight the enemy spent under loss of control, interrupts per minute, and
    casts per minute of every ability. Scripted-looking play without control is a bad sign even when
    the win rate looks fine."""

    def __init__(self, man, tick_ms: int, window: int = 400):
        self.man, self.tick_ms, self.window = man, tick_ms, window
        self.rows = {i: [] for i in range(len(man.classes))}

    def add(self, st, envs, matchup):
        for e in envs:
            sec = max(float(st["ticks"][e]) * self.tick_ms / 1000.0, 1.0)
            for k in range(2):
                c = int(matchup[e][k])
                r = self.rows[c]
                r.append((sec, float(st["cc_landed"][e][k]), float(st["loc_ms"][e][1 - k]) / 1000.0,
                          float(st["root_ms"][e][1 - k]) / 1000.0, float(st["interrupts"][e][k]),
                          st["casts"][e][k].astype(np.float32).copy()))
                if len(r) > self.window:
                    del r[:len(r) - self.window]

    def summary(self) -> dict:
        out = {}
        for c, rows in self.rows.items():
            if not rows:
                continue
            key = self.man.classes[c]["key"]
            sec = sum(r[0] for r in rows)
            mins = sec / 60.0
            out[f"play/{key}/cc_per_min"] = round(sum(r[1] for r in rows) / mins, 3)
            out[f"play/{key}/enemy_loc_pct"] = round(100.0 * sum(r[2] for r in rows) / sec, 2)
            out[f"play/{key}/enemy_root_pct"] = round(100.0 * sum(r[3] for r in rows) / sec, 2)
            out[f"play/{key}/interrupts_per_min"] = round(sum(r[4] for r in rows) / mins, 3)
        return out

    def usage(self) -> dict:
        """{class key: {spell key: casts per minute}} over the window."""
        out = {}
        for c, rows in self.rows.items():
            if not rows:
                continue
            mc = self.man.classes[c]
            mins = sum(r[0] for r in rows) / 60.0
            tot = np.sum([r[5] for r in rows], axis=0)
            out[mc["key"]] = {k: round(float(tot[j]) / mins, 3) for j, k in enumerate(mc["slots"])}
        return out


def evaluate_vs_bots(pol, R, man, E, n_envs: int, threads: int, dev, sim_kw: dict, seed: int) -> dict:
    """Greedy policy in slot 0 vs the scripted class bot in slot 1, every class pairing, all pairings
    in one vectorized sim (the run's timing and rules: sim_kw); each env's first duel counts."""
    pol.eval()
    nc = len(man.classes)
    per = max(8, n_envs // (nc * nc))
    pairs = [(ci, cj) for ci in range(nc) for cj in range(nc)]
    mu = np.array([p for p in pairs for _ in range(per)], np.int32)
    n = len(mu)
    sim = core.DuelCore(R, num_envs=n, num_threads=threads, **sim_kw)
    try:
        sim.set_matchups(mu)
        bots = np.zeros((n, 2), np.int32)
        bots[:, 1] = [E["BOT_" + man.classes[cj]["class"].upper()] for cj in mu[:, 1]]
        sim.set_bots(bots)
        obs, masks = sim.reset(seed)
        finished = np.zeros(n, bool)
        res = np.zeros(n)
        cls = torch.as_tensor(mu, device=dev).long().view(n * 2)
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev).view(n * 2, -1)
                m = torch.as_tensor(masks, device=dev).bool().view(n * 2, -1)
                act, _, _, _ = pol.act(o, cls, m, greedy=True)
            obs, masks, _, done, _, _, st = sim.step(env_action(act).view(n, 2, 3).cpu().numpy().astype(np.int32))
            new = done.astype(bool) & ~finished
            res[new] = (st["winner"][new] == 0)
            finished |= done.astype(bool)
            if finished.all():
                break
    finally:
        sim.close()
    out = {}
    for ci, c in enumerate(man.classes):
        wins = []
        for cj, c2 in enumerate(man.classes):
            w = float(res[(mu[:, 0] == ci) & (mu[:, 1] == cj)].mean())
            out[f"{c['key']}_vs_{c2['key']}_bot"] = round(w, 3)
            wins.append(w)
        out[c["key"]] = round(float(np.mean(wins)), 3)
    out["all"] = round(float(np.mean([out[f"{man.classes[a]['key']}_vs_{man.classes[b]['key']}_bot"]
                                      for a, b in pairs])), 3)
    return out


def legacy_config(cfg, tm: tc.Timing) -> dict:
    """The upstream argparse names of this run's settings, for checkpoint consumers (tools/, the league,
    the viewer) that read ck["config"] / run.json. The full Hydra config is stored next to it ("hydra")."""
    return dict(run=cfg.run, envs=int(cfg.envs), steps=float(cfg.total_steps), rollout=int(cfg.ppo.rollout),
                epochs=int(cfg.ppo.epochs), minibatches=int(cfg.ppo.minibatches), lr=float(cfg.ppo.lr),
                gamma=tm.gamma, gae=tm.gae_lambda, clip=float(cfg.ppo.clip), ent=float(cfg.ppo.ent),
                vf=float(cfg.ppo.vf), hidden=int(cfg.model.hidden), matchups=cfg.matchups,
                pool_frac=float(cfg.opponents.pool_frac), bot_frac=float(cfg.opponents.bot_frac),
                pool_every=int(cfg.opponents.pool_every), pool_size=int(cfg.opponents.pool_size),
                shaping=float(cfg.reward.shaping_hp_coef), eval_every=int(cfg.eval.every),
                eval_envs=int(cfg.eval.envs), threads=int(cfg.threads), device=cfg.device, seed=int(cfg.seed),
                max_iters=int(cfg.max_iters), no_stop_action=not cfg.model.stop_action, amp=cfg.amp,
                league=bool(cfg.league.enabled), league_from=int(cfg.league.from_iter),
                league_slots=int(cfg.league.slots), opp_every=tm.opp_every, ent_final=float(cfg.ppo.ent_final),
                lr_final=float(cfg.ppo.lr_final), anneal_iters=int(cfg.ppo.anneal_iters),
                win_hp=float(cfg.reward.reward_win_hp), win_fast=float(cfg.reward.reward_win_fast),
                rand_cd=float(cfg.rand.rand_cd_prob), rand_stat=float(cfg.rand.rand_stat_pct),
                no_stop_cast=not cfg.model.stop_cast, stealth_idle_cost=float(cfg.reward.stealth_idle_cost),
                idle_grace=float(cfg.reward.idle_grace_s), tick_ms=tm.tick_ms, frame_skip=tm.frame_skip,
                max_s=float(cfg.engine.max_s))


TIME_COLS = ["time/iter_s", "time/rollout_s", "time/env_s", "time/fwd_s", "time/update_s", "time/update_wait_s",
             "time/eval_s", "time/record_s", "time/ckpt_s", "time/sps", "time/sps_rollout", "time/sps_update",
             "time/policy_lag"]


def run(cfg) -> dict:
    """One training run from a composed config (configs/train/duel.yaml). Returns the last iteration's numbers."""
    tm = tc.timing(cfg)
    o_cfg, p_cfg, r_cfg = cfg.opponents, cfg.ppo, cfg.reward
    torch.manual_seed(cfg.seed)
    rng = np.random.default_rng(cfg.seed)
    dev = torch.device(cfg.device)
    globals_override = ruleset.check_trainer_globals(cfg.sim.get("globals_override"))   # server timing knobs
    R, man, _ = ruleset.compile_ruleset(cfg.sim.ruleset, globals_override=globals_override)
    E = core.enums()
    run_dir = Path(cfg.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    eval_kw = tc.eval_sim_kw(cfg, tm)

    N = int(cfg.envs)
    sim = core.DuelCore(R, num_envs=N, num_threads=int(cfg.threads), pin_memory=dev.type == "cuda",
                        **tc.train_sim_kw(cfg, tm))
    mus = parse_matchups(cfg.matchups if isinstance(cfg.matchups, str) else ",".join(cfg.matchups), man)
    matchup = np.array([mus[i % len(mus)] for i in range(N)], np.int32)
    sim.set_matchups(matchup)
    n_pool = int(N * o_cfg.pool_frac)
    n_bot = int(N * o_cfg.bot_frac)
    kind = np.zeros(N, np.int32)                       # 0 self-play, 1 pool opponent in slot 1, 2 bot in slot 1
    kind[N - n_pool - n_bot:N - n_bot] = 1
    kind[N - n_bot:] = 2
    class_bot = {i: E["BOT_" + c["class"].upper()] for i, c in enumerate(man.classes)}
    bots = np.zeros((N, 2), np.int32)
    bots[kind == 2, 1] = [class_bot[c] for c in matchup[kind == 2, 1]]
    sim.set_bots(bots)
    learn = np.ones((N, 2), bool)
    learn[kind != 0, 1] = False
    obs, masks = sim.reset(int(cfg.seed))
    D = sim.obs_dim
    cls_t = torch.as_tensor(matchup, device=dev).long()            # [N, 2]
    learn_t = torch.as_tensor(learn, device=dev)
    cast_idx = sim.obs_names().index("self.casting") if cfg.model.stop_action else -1
    names = sim.obs_names()
    idle_cost = float(r_cfg.stealth_idle_cost)
    idle_idx = None
    if idle_cost > 0:   # (started, stealthed, in combat, time left) and the enemy's major buffs
        idle_idx = ([names.index(k) for k in ("duel.started", "self.stealthed", "self.in_combat", "time_left")],
                    torch.as_tensor(major_cd_aura_features(R, names, man, int(r_cfg.idle_major_cd_ms)),
                                    dtype=torch.long, device=dev))
        print(f"stealth idle cost {idle_cost}/s after {r_cfg.idle_grace_s} s; "
              f"{len(idle_idx[1])} enemy major-cooldown buffs exempt it", flush=True)
    dec_s = tm.decision_s
    max_s = sim.cfg.max_ticks * sim.cfg.tick_ms / 1000.0
    idle = {"n": 0, "tot": 0}
    mkw = tc.model_kw(cfg)

    def make_policy():
        m = Policy(D, R.n_classes, cast_idx=cast_idx, **mkw).to(dev)
        if cfg.model.stop_cast:
            m.stop_cast.copy_(stop_cast_table(R, m.n_ab).to(dev))
        return m
    pol = make_policy()
    opt = torch.optim.Adam(pol.parameters(), lr=float(p_cfg.lr), eps=float(p_cfg.adam_eps), fused=dev.type == "cuda")
    if cfg.amp not in ("none", "bf16"):
        raise ValueError(f"amp must be none or bf16, got {cfg.amp!r}")
    amp = cfg.amp == "bf16" and dev.type == "cuda"

    def autocast():
        return torch.autocast("cuda", dtype=torch.bfloat16, enabled=amp)
    pool: list[dict] = [copy.deepcopy(pol.state_dict())]
    pool_iters = [0]
    lg = cfg.league
    league = (League(run_dir, D, rng, first_iter=int(lg.from_iter), power=float(lg.power), floor=float(lg.floor),
                     ema=float(lg.ema), ema_batch_games=int(lg.ema_batch_games), ema_max_batches=int(lg.ema_max_batches))
              if lg.enabled else None)
    slots = OpponentSlots(make_policy, int(lg.slots) if league else 1, N, np.flatnonzero(kind == 1), [1], 2, dev)
    updater = Updater(cfg.rollout.mode, dev, rollout_priority=bool(cfg.rollout.priority_stream))
    actor = pol
    if updater.is_async:   # the rollout's own copy of the weights (one iteration behind the learner)
        actor = make_policy()
        actor.load_state_dict(pol.state_dict())
        actor.eval()
    anneal_from = 0
    ckpts = Checkpoints(run_dir, cfg.ckpt.latest_every, cfg.ckpt.milestone_every, cfg.ckpt.milestone_keep,
                        cfg.ckpt.best_metric)

    from omegaconf import OmegaConf
    hydra_cfg = OmegaConf.to_container(cfg, resolve=True)
    config = legacy_config(cfg, tm)
    config.update(obs_dim=D, obs_names=sim.obs_names(), n_classes=int(R.n_classes), mask_dim=core.MASK_DIM,
                  ruleset=cfg.sim.ruleset, globals_override=globals_override, cast_idx=cast_idx,
                  sim=core.config_to_dict(sim.cfg), classes=[c["key"] for c in man.classes],
                  class_names=[c["class"] for c in man.classes], hydra=hydra_cfg, timing=tm.as_dict(),
                  trainer="train_selfplay.py")
    total, it = 0, 0
    resume_iter = None
    if cfg.resume:
        ck = torch.load(run_dir / "ckpt_latest.pt", map_location=dev, weights_only=False)
        if ck["config"].get("obs_dim") != D or ck["config"].get("classes", config["classes"]) != config["classes"]:
            raise SystemExit("resume: the checkpoint was trained on a different ruleset/observation layout")
        pol.load_state_dict(ck["policy"])
        if "optimizer" in ck:
            opt.load_state_dict(ck["optimizer"])
        total, it = int(ck["global_step"]), int(ck.get("iter", 0))
        pool = [copy.deepcopy(pol.state_dict())] + [copy.deepcopy(p) for p in ck.get("pool", [])]
        pool = pool[-int(o_cfg.pool_size):]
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
        meta = {"label": cfg.run, "started": dt.datetime.now().isoformat(timespec="seconds"),
                "config": {k: v for k, v in config.items() if k not in ("obs_names", "hydra")}}
    (run_dir / "run.json").write_text(json.dumps(meta, indent=2))
    keys = [c["key"] for c in man.classes]
    pairings = [f"{a}_vs_{b}_bot" for a in keys for b in keys]
    cross = [f"rollout/win_{a}_vs_{b}" for i, a in enumerate(keys) for b in keys[i + 1:]]
    play_cols = [f"play/{k}/{m}" for k in keys for m in ("cc_per_min", "enemy_loc_pct", "enemy_root_pct",
                                                           "interrupts_per_min")]
    cols = (["time/total_timesteps", "time/iter", "time/fps", "rollout/ep_len_mean", "rollout/win_rate_selfplay_slot0",
             "rollout/episodes", "train/loss", "train/pg_loss", "train/value_loss", "train/entropy",
             "train/approx_kl", "train/clip_frac", "train/explained_var", "eval/win_vs_bots"]
            + [f"eval/win_{k}_vs_bot" for k in keys] + ["pool/size", "rollout/timeout_rate"] + cross
            + [f"eval/{p}" for p in pairings] + play_cols
            + ["train/lr", "train/ent_coef", "league/size", "league/min_win", "league/opponent_win",
               "rollout/idle_stealth_pct"] + TIME_COLS)
    n_params = sum(p.numel() for p in pol.parameters())
    tracker = Tracker(cfg, run_dir, cols, resume_iter=resume_iter,
                      extra_config={"derived": {**tm.as_dict(), "obs_dim": D, "n_params": n_params,
                                                "n_classes": int(R.n_classes), "learner_rows_per_step": int(learn.sum())},
                                    "engine_struct": core.config_to_dict(sim.cfg),
                                    "code": tc.code_fingerprint(__file__)})
    review = ReviewHook(cfg.review, run_dir, int(cfg.record.every))
    play = PlayStats(man, sim.cfg.tick_ms, int(cfg.log.play_window))

    T = int(p_cfg.rollout)
    obs_dtype = torch.bfloat16 if amp else torch.float32   # bf16 matmuls read bf16 inputs anyway

    def new_buffer():
        return {"obs": torch.zeros((T, N, 2, D), device=dev, dtype=obs_dtype),
                "mask": torch.zeros((T, N, 2, core.MASK_DIM), dtype=torch.bool, device=dev),
                "act": torch.zeros((T, N, 2, 3), dtype=torch.long, device=dev),
                "logp": torch.zeros((T, N, 2), device=dev), "val": torch.zeros((T, N, 2), device=dev),
                "rew": torch.zeros((T, N, 2), device=dev), "done": torch.zeros((T, N), device=dev), "last_v": None}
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
    ent_coef, lr_now = float(p_cfg.ent), float(p_cfg.lr)
    ent_final, lr_final = float(p_cfg.ent_final), float(p_cfg.lr_final)
    ep_win = int(cfg.log.ep_window)
    cross_win = int(cfg.log.cross_window)
    clock = PhaseClock()

    t0, steps0 = time.time(), total
    ep_lens, ep_win0, ep_timeout = [], [], []
    cross_won = {c: [] for c in cross}        # win of the first class of each cross pairing
    last_eval = {}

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
                flat_o, flat_m, flat_c = o.view(N * 2, D), m.view(N * 2, -1), cls_t.view(N * 2)
                act, logp, _, v = model.act(flat_o, flat_c, flat_m)
                if n_pool:                                 # pool opponents drive slot 1 of their envs
                    act = slots.act(act, flat_o, flat_c, flat_m)
            buf["obs"][t] = o
            buf["mask"][t] = m
            buf["act"][t] = act.view(N, 2, 3)
            buf["logp"][t] = logp.view(N, 2)
            buf["val"][t] = v.view(N, 2)
            a_np = env_action(act).view(N, 2, 3).cpu().numpy().astype(np.int32)
            ta1 = time.perf_counter()
            obs, masks, rew, done, _, _, st = sim.step(a_np)
            ta2 = time.perf_counter()
            clock.add("fwd", ta1 - ta0)
            clock.add("env", ta2 - ta1)
            buf["rew"][t] = torch.from_numpy(rew).to(dev, non_blocking=True)
            if idle_idx is not None:   # o: the observation this decision was taken on
                oo = o.view(N, 2, D)
                (i_st, i_sl, i_cb, i_tl), major = idle_idx
                idl = (oo[..., i_st] > 0.5) & (oo[..., i_sl] > 0.5) & (oo[..., i_cb] < 0.5) & \
                    ((1.0 - oo[..., i_tl]) * max_s - sim.cfg.countdown_ms / 1000.0 > float(r_cfg.idle_grace_s))
                if len(major):
                    idl &= ~(oo[..., major] > 0.5).any(-1)
                buf["rew"][t] -= idle_cost * dec_s * idl.float()
                idle["n"] += int(idl.sum())
                idle["tot"] += N * 2
            buf["done"][t] = torch.from_numpy(done).to(dev, non_blocking=True).float()
            if done.any():
                d = done.astype(bool) & (kind == 0)
                ep_lens.extend(st["ticks"][d].tolist())
                ep_win0.extend((st["winner"][d] == 0).tolist())
                ep_timeout.extend((st["winner"][d] == 2).tolist())
                envs = np.flatnonzero(d)
                play.add(st, envs, matchup)
                dp = np.flatnonzero(done.astype(bool) & (kind == 1))   # the learner is slot 0 there
                if len(dp):
                    slots.episodes_done(dp, st["winner"][dp] == 0)
                for e in envs:                        # cross-class self-play: did the lower-index class win?
                    c0, c1 = int(matchup[e][0]), int(matchup[e][1])
                    if c0 == c1 or st["winner"][e] > 1:
                        continue
                    lo, hi = min(c0, c1), max(c0, c1)
                    lo_won = int(st["winner"][e] == (0 if c0 == lo else 1))
                    lst = cross_won[f"rollout/win_{keys[lo]}_vs_{keys[hi]}"]
                    lst.append(lo_won)
                    if len(lst) > cross_win:
                        del lst[:cross_win // 2]
        with torch.no_grad():   # the bootstrap value after the last step (fp32, as upstream)
            o = torch.as_tensor(obs, device=dev).view(N * 2, D)
            buf["last_v"] = model.value_of(o, cls_t.view(N * 2)).view(N, 2)
        if dev.type == "cuda":
            torch.cuda.current_stream(dev).synchronize()
        clock.add("rollout", time.perf_counter() - t_start)

    lm = learn_t.unsqueeze(0).expand(T, N, 2).reshape(-1)
    rows = lm.nonzero().squeeze(1)            # learner rows; minibatches gather from the buffer
    b_cls = cls_t.unsqueeze(0).expand(T, N, 2).reshape(-1)[lm]
    clip = float(p_cfg.clip)

    def update(buf, ent_c) -> dict:
        """GAE and the PPO epochs on the learner rows of buf. Plain Python values out (it may run on a side
        stream in the async mode)."""
        with torch.no_grad():
            adv, ret = gae(buf["rew"], buf["val"], buf["done"], buf["last_v"], tm.gamma, tm.gae_lambda)
        pol.train()
        flat_obs = buf["obs"].view(-1, D)
        b_mask = buf["mask"].view(-1, core.MASK_DIM)[lm]
        b_act = buf["act"].view(-1, 3)[lm]
        b_logp = buf["logp"].view(-1)[lm]
        b_adv = adv.view(-1)[lm]
        b_ret = ret.view(-1)[lm]
        nb = rows.numel()
        mb = max(1, nb // int(p_cfg.minibatches))
        stats = StatSum()
        for _ in range(int(p_cfg.epochs)):
            perm = torch.randperm(nb, device=dev)
            for s in range(0, nb, mb):
                idx = perm[s:s + mb]
                with autocast():
                    _, logp, ent, v = pol.act(flat_obs[rows[idx]].float(), b_cls[idx], b_mask[idx], action=b_act[idx])
                v = v.float()
                a = b_adv[idx]
                a = (a - a.mean()) / (a.std() + float(p_cfg.adv_eps))
                ratio = torch.exp(logp - b_logp[idx])
                pg = -torch.min(ratio * a, torch.clamp(ratio, 1 - clip, 1 + clip) * a).mean()
                vl = 0.5 * F.mse_loss(v, b_ret[idx])
                el = ent.mean()
                loss = pg + float(p_cfg.vf) * vl - ent_c * el
                opt.zero_grad(set_to_none=True)
                loss.backward()
                nn.utils.clip_grad_norm_(pol.parameters(), float(p_cfg.max_grad_norm))
                opt.step()
                with torch.no_grad():
                    stats.add(loss=loss, pg=pg, vl=vl, ent=el, kl=(b_logp[idx] - logp).mean(),
                              cf=((ratio - 1).abs() > clip).float().mean())
        with torch.no_grad():
            ev = 1 - torch.var(b_ret - buf["val"].view(-1)[lm]) / (torch.var(b_ret) + float(p_cfg.adv_eps))
        out = stats.total()
        out["ev"] = float(ev)
        return out

    t_wall0 = time.monotonic()   # max_minutes: a wall-clock budget, counted from here (eval and records included)

    def keep_going(it_, total_) -> bool:
        return (total_ < float(cfg.total_steps) and (int(cfg.max_iters) == 0 or it_ < int(cfg.max_iters))
                and (float(cfg.max_minutes) <= 0 or time.monotonic() - t_wall0 < 60.0 * float(cfg.max_minutes)))

    def before(it_):
        """Opponent change and the schedules of this iteration's update."""
        nonlocal ent_coef, lr_now
        if n_pool and it_ % tm.opp_every == 0:
            if league:
                for name, w, g in slots.flush():
                    league.record(name, w, g)
            refill((it_ // tm.opp_every) % slots.k)
        ent_coef = schedule(it_, anneal_from, int(p_cfg.anneal_iters), float(p_cfg.ent), ent_final)
        lr_now = schedule(it_, anneal_from, int(p_cfg.anneal_iters), float(p_cfg.lr), lr_final)
        for g in opt.param_groups:
            g["lr"] = lr_now
        return (ent_coef,)

    batch = T * N * 2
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
            last_eval = evaluate_vs_bots(pol, R, man, E, int(cfg.eval.envs), int(cfg.threads), dev, eval_kw,
                                         int(cfg.eval.seed))
        tr = time.perf_counter()
        rec_every = int(cfg.record.every)
        if rec_every and (it % rec_every == 0 or it == 1):
            due = review.due(it)
            paths = []
            for mode in ("greedy", "stoch") if (cfg.record.sampled or due) else ("greedy",):
                paths += record_eval_set(pol, R, man, run_dir / "replays", it, dev, mode=mode, seed=it,
                                         sim_kw=eval_kw, ruleset_name=cfg.sim.ruleset)
            if due:
                review.submit(paths, it)
            prune_replays(run_dir / "replays", int(cfg.record.keep_steps), review.owned)
        tc_ = time.perf_counter()
        if is_eval:
            tracker.log_play({"iter": it, "steps": total, **play.summary(), "usage": play.usage()})

        def ckpt_obj(full: bool) -> dict:
            o = {"policy": pol.state_dict(), "global_step": total, "iter": it, "config": config}
            if full:
                k = int(o_cfg.pool_in_ckpt)
                o.update(optimizer=opt.state_dict(), pool=pool[-k:], pool_iters=pool_iters[-k:],
                         anneal_from=anneal_from, league=league.state() if league else None)
            return o
        if ckpts.latest_due(it) or total >= float(cfg.total_steps) or final:
            ckpts.save_latest(ckpt_obj(True))
        if is_eval:
            ckpts.offer_best(last_eval.get("all"), lambda: ckpt_obj(False))
        ckpts.maybe_milestone(it, lambda: ckpt_obj(False))
        tk = time.perf_counter()
        ph = clock.reset()
        iter_s = tk - t_it
        fps = (total - steps0) / (time.time() - t0)
        learner_rows = int(rows.numel())
        row = {"time/total_timesteps": total, "time/iter": it, "time/fps": round(fps),
               "rollout/ep_len_mean": (round(float(np.mean(ep_lens[-ep_win:])) * sim.cfg.tick_ms / 1000.0, 2)
                                       if ep_lens else ""),
               "rollout/win_rate_selfplay_slot0": round(float(np.mean(ep_win0[-ep_win:])), 4) if ep_win0 else "",
               "rollout/episodes": len(ep_lens), "train/loss": round(stats["loss"] / n, 5),
               "train/pg_loss": round(stats["pg"] / n, 5), "train/value_loss": round(stats["vl"] / n, 5),
               "train/entropy": round(stats["ent"] / n, 4), "train/approx_kl": round(stats["kl"] / n, 5),
               "train/clip_frac": round(stats["cf"] / n, 4), "train/explained_var": round(stats["ev"], 4),
               "eval/win_vs_bots": last_eval.get("all", ""), "pool/size": len(pool),
               "rollout/timeout_rate": round(float(np.mean(ep_timeout[-ep_win:])), 4) if ep_timeout else ""}
        row.update({f"eval/win_{k}_vs_bot": last_eval.get(k, "") for k in keys})
        row.update({c: round(float(np.mean(v[-ep_win:])), 4) if v else "" for c, v in cross_won.items()})
        row.update({f"eval/{p}": last_eval.get(p, "") for p in pairings})
        row.update(play.summary())
        row.update({"train/lr": f"{lr_now:.3g}", "train/ent_coef": f"{ent_coef:.3g}"})
        if idle["tot"]:   # share of decisions (all units) that paid the stealth idle cost this iteration
            row["rollout/idle_stealth_pct"] = round(100.0 * idle["n"] / idle["tot"], 3)
            idle["n"], idle["tot"] = 0, 0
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
        print(f"it {it:5d} steps {total:,} fps {fps:,.0f} ent {row['train/entropy']} kl {row['train/approx_kl']} "
              f"ev {row['train/explained_var']} eplen {row['rollout/ep_len_mean']} "
              f"(it {iter_s:.2f}s roll {roll_s:.2f}s env {ph.get('env', 0.0):.2f}s upd {t_upd:.2f}s "
              f"wait {t_wait:.2f}s) eval {last_eval}", flush=True)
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


CONFIG_NAME = "train/duel"


def main(overrides: list[str] | None = None) -> dict:
    """Programmatic entry (tests, tools): compose configs/train/duel.yaml with Hydra overrides and train."""
    return run(tc.compose(CONFIG_NAME, overrides or []))


if __name__ == "__main__":
    import hydra

    hydra.main(config_path=str(tc.CONFIG_DIR), config_name=CONFIG_NAME, version_base="1.3")(run)()
