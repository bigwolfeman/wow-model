"""Behaviour fingerprint of the engine: a hash of every observation, mask, reward, done flag and episode
statistic over many scripted and random duels in all class pairings. A refactor that must not change the
duel (for example the N-unit work for 2v2) has to reproduce the same digest bit for bit.

  python tools/fingerprint.py              # prints the digest
  python tools/fingerprint.py --save       # also writes build/fingerprint.txt
  python tools/fingerprint.py --check      # compares with build/fingerprint.txt (exit 1 if different)
  python tools/fingerprint.py --dll old/duelcore.dll --save   # the reference digest from an older build
  python tools/fingerprint.py --arena --check   # the same for 2v2 and 3v3 (build/fingerprint_arena.txt)
  python tools/fingerprint.py --ruleset vanilla1121 --check   # the vanilla duel against its tracked reference
  python tools/fingerprint.py --ruleset vanilla1121 --threads 1 --check   # must match at 1, 4, 8 and 16 threads

ABI 9 (2026-10-09, 3v3 and target slots of friends and foes): the duel digest did not change (e6fafcb1...): the duel
is bit-identical to ABI 8. Only the hashing was adapted: the episode statistics are hashed field by field for the
ABI 8 fields (new ones such as heal_done are not hashed) and per-unit arrays of 6 units are cut to the duel's two.
The arena digest (--arena) is new with ABI 9; it changes with any arena change, so re-save it on purpose.

ABI 10 (2026-10-09, the Discipline Priest): both digests changed and were re-saved (duel e1256d8c..., arena
1f3fdb68...): they run every class pairing, now with the priest (16 duel pairings), and hash the wider observation
(duel 999 features). The warrior / mage / rogue duel itself was shown unchanged with a per-step hash of the 893 ABI 9
features, the masks, rewards, done flags, statistics and 18 recorded duels (docs/2v2_design.md, section ABI 10).

ABI 11 (2026-10-10, control, dispels and counters): both digests changed and were re-saved. The older classes change
on purpose (the mage's Spellsteal slot, Cloak of Shadows' AzerothCore rule, the fixed dispel types, Intimidating
Shout's area fear in the arena); without those four the per-step hashes equal ABI 10's (docs/2v2_design.md, ABI 11).

ABI 16 (2026-12-20, decision-rate-free health history): the hp_d1 / hp_d3 windows and the priest bot's "hit in the
last second" check count game time (1 s, 3 s) instead of 10 / 30 decisions. At 100 ms decisions (50 ms ticks, frame
skip 2, the digest's settings) they are the same 10 / 30 decisions, so both digests stay the upstream ones.

ABI 17 (2026-12-20, the vanilla 1.12.1 ruleset): both wotlk335 digests stay the upstream ones (84f759ed..., 3ffee5d6...):
every vanilla mechanic is gated by a ruleset field. The vanilla duel has its own digest (--ruleset vanilla1121): the
same three modes over its four pairings at the vanilla decision rate (50 ms ticks, frame skip 1 = 20 Hz) for the same
game time (6000 ticks), checked against the tracked reference data/rules/vanilla1121/fingerprint.txt (not build/:
the reference ships with the ruleset). It must not depend on the thread count.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402


# The EpStats fields of ABI 8, in their order: the digest hashes these only, so that it survives a wider EpStats
# (more units for 2v2 and 3v3, new fields such as heal_done) as long as the duel itself is unchanged.
_HASHED_STATS = ("ticks", "winner", "cls", "dmg_done", "hp_frac", "end_reason", "cc_landed", "cc_ms", "loc_ms",
                 "root_ms", "interrupts", "casts")


def canonical_stats(st: np.ndarray) -> bytes:
    """Episode statistics field by field, the duel's two units only (MAX_UNITS was 2 or 4 before ABI 9, 6 since)."""
    out = []
    for f in st.dtype.names:
        if f not in _HASHED_STATS:
            continue
        v = np.ascontiguousarray(st[f])
        if v.ndim >= 2 and v.shape[1] in (2, 4, 6) and f not in ("ticks", "winner", "end_reason"):
            v = np.ascontiguousarray(v[:, :2])
        out.append(f.encode() + v.tobytes())
    return b"".join(out)


# per ruleset: the decisions that cover the same game time (300 s) at its own decision rate (ruleset.default_timing)
_RULESET_RUN = {"wotlk335": 3000, "vanilla1121": 6000}


def digest(steps: int | None = None, envs_per_pair: int = 16, dll: str | None = None, ruleset_name: str = "wotlk335",
           threads: int = 4) -> tuple[str, dict]:
    if dll:
        core.load_library(dll)   # the library is cached process-wide: load the requested build first
    cfg, default_steps = ruleset.default_timing(ruleset_name), _RULESET_RUN[ruleset_name]
    steps = default_steps if steps is None else steps
    R, man, _ = ruleset.compile_ruleset(ruleset_name)
    E = core.enums()
    nc = len(man.classes)
    pairs = [(i, j) for i in range(nc) for j in range(nc)]
    mu = np.array([p for p in pairs for _ in range(envs_per_pair)], np.int32)
    n = len(mu)
    h = hashlib.sha256()
    info = {}
    for mode in ("bots", "random", "actions"):
        # "actions": masked random actions fed through the API (the agents' path) with HP shaping on
        sim = core.DuelCore(R, num_envs=n, num_threads=threads, shaping_hp_coef=0.5 if mode == "actions" else 0.0,
                            **cfg)
        rng = np.random.default_rng(77)
        try:
            sim.set_matchups(mu)
            if mode == "bots":
                bots = np.array([[E["BOT_" + man.classes[a]["class"].upper()], E["BOT_" + man.classes[b]["class"].upper()]]
                                 for a, b in mu], np.int32)
            elif mode == "random":
                bots = np.full((n, 2), E["BOT_RANDOM"], np.int32)
            else:
                bots = np.zeros((n, 2), np.int32)
            sim.set_bots(bots)
            obs, masks = sim.reset(4242)
            h.update(obs.tobytes()); h.update(masks.tobytes())
            eps = 0
            for _ in range(steps if mode != "actions" else steps // 3):
                act = None
                if mode == "actions":   # a masked random ability half the time, random move and face
                    act = np.zeros((n, 2, 3), np.int32)
                    pick = rng.random((n, 2, core.MASK_DIM)) * masks
                    act[:, :, 0] = np.where(rng.random((n, 2)) < 0.5, pick.argmax(-1), 0)
                    act[:, :, 1] = rng.integers(0, core.N_MOVE, (n, 2))
                    act[:, :, 2] = rng.integers(0, core.N_FACE, (n, 2))
                obs, masks, rew, done, trunc, tobs, st = sim.step(act)
                h.update(obs.tobytes()); h.update(masks.tobytes()); h.update(rew.tobytes()); h.update(done.tobytes())
                if done.any():
                    h.update(canonical_stats(st[done.astype(bool)]))
                    h.update(tobs[done.astype(bool)].tobytes())   # terminal observations
                    eps += int(done.sum())
            info[mode] = eps
        finally:
            sim.close()
    info["obs_dim"] = sim.obs_dim
    return h.hexdigest(), info


def arena_digest(steps: int = 1500, envs: int = 48) -> tuple[str, dict]:
    """2v2 and 3v3 (ABI 9): scripted bots, random bots and masked random actions with a selectable target slot,
    with the default arena rules plus a run with the growing dampening; every array and the full statistics."""
    R, man, _ = ruleset.compile_ruleset()
    E = core.enums()
    keys = [c["key"] for c in man.classes]
    h = hashlib.sha256()
    info = {}
    for ts in (2, 3):
        teams = [tuple(keys[(i + j) % len(keys)] for j in range(ts)) for i in range(len(keys))]
        comps = [a + b for a in teams for b in teams]
        mu = np.array([[man.class_index(k) for k in comps[i % len(comps)]] for i in range(envs)], np.int32)
        U = 2 * ts
        for mode in ("bots", "random", "actions", "damp"):
            sim = core.DuelCore(R, num_envs=envs, num_threads=4, mode=E["MODE_ARENA"], team_size=ts, arena_radius=40.0,
                                arena_start_dist=66.0, arena_pillars=4, flag_out_radius=0.0, countdown_ms=5000,
                                shaping_hp_coef=0.5, dampening=1 if mode == "damp" else 0, damp_rate_pct=2.0)
            rng = np.random.default_rng(78)
            try:
                sim.set_matchups(mu)
                if mode in ("bots", "damp"):
                    bots = np.array([[E["BOT_" + man.classes[c]["class"].upper()] for c in row] for row in mu], np.int32)
                elif mode == "random":
                    bots = np.full((envs, U), E["BOT_RANDOM"], np.int32)
                else:
                    bots = np.zeros((envs, U), np.int32)
                sim.set_bots(bots)
                obs, masks = sim.reset(4343)
                h.update(obs.tobytes()); h.update(masks.tobytes())
                eps = 0
                for _ in range(steps):
                    act = None
                    if mode == "actions":
                        act = np.zeros((envs, U, 4), np.int32)
                        tsel = (rng.random((envs, U, core.N_TARGETS)) * masks[..., 0]).argmax(-1)
                        row = np.take_along_axis(masks, tsel[..., None, None], 2)[:, :, 0, :].astype(np.float64)
                        row[..., 0] = 0
                        act[..., 0] = np.where(rng.random((envs, U)) < 0.5, (rng.random(row.shape) * row).argmax(-1), 0)
                        act[..., 1] = rng.integers(0, core.N_MOVE, (envs, U))
                        act[..., 2] = rng.integers(0, core.N_FACE, (envs, U))
                        act[..., 3] = tsel
                    obs, masks, rew, done, trunc, tobs, st = sim.step(act)
                    h.update(obs.tobytes()); h.update(masks.tobytes()); h.update(rew.tobytes()); h.update(done.tobytes())
                    if done.any():
                        h.update(st[done.astype(bool)].tobytes())
                        h.update(tobs[done.astype(bool)].tobytes())
                        eps += int(done.sum())
                info[f"{ts}v{ts}_{mode}"] = eps
            finally:
                sim.close()
    return h.hexdigest(), info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dll", help="digest with another duelcore build (e.g. the one before a refactor)")
    ap.add_argument("--arena", action="store_true", help="the 2v2 / 3v3 digest instead (build/fingerprint_arena.txt)")
    ap.add_argument("--ruleset", default="wotlk335", choices=sorted(_RULESET_RUN))
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()
    if a.arena:
        if a.dll:
            core.load_library(a.dll)
        d, info = arena_digest()
    else:
        d, info = digest(dll=a.dll, ruleset_name=a.ruleset, threads=a.threads)
    print(d, info)
    if a.ruleset != "wotlk335":
        path = REPO / "data" / "rules" / a.ruleset / "fingerprint.txt"
    else:
        path = REPO / "build" / ("fingerprint_arena.txt" if a.arena else "fingerprint.txt")
    if a.save:
        path.write_text(d + "\n", encoding="utf-8")
        print(f"saved {path}")
    if a.check:
        want = path.read_text(encoding="utf-8").strip()
        if want != d:
            print(f"DIFFERENT from {path}: {want}")
            sys.exit(1)
        print("identical")


if __name__ == "__main__":
    main()
