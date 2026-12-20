"""Batch scripted duels -> summary statistics (shared by tools/sim_duel.py and the dashboard)."""
from __future__ import annotations

import time

import numpy as np

from . import core
from .ruleset import Manifest

END = {1: "kill", 2: "fled", 3: "timeout", 4: "double_ko"}


def run_batch(R: core.Ruleset, man: Manifest, a: str, b: str, bot_a: str | None = None, bot_b: str | None = None,
              n_envs: int = 2048, episodes: int = 2, seed: int = 1, threads: int = 8, **cfg) -> dict:
    E = core.enums()
    ca, cb = man.class_index(a), man.class_index(b)
    bot_a = bot_a or man.classes[ca]["class"]
    bot_b = bot_b or man.classes[cb]["class"]
    sim = core.DuelCore(R, num_envs=n_envs, num_threads=threads, **cfg)
    try:
        sim.set_matchups(np.tile(np.array([ca, cb], np.int32), (n_envs, 1)))
        sim.set_bots(np.tile(np.array([E["BOT_" + bot_a.upper()], E["BOT_" + bot_b.upper()]], np.int32), (n_envs, 1)))
        sim.reset(seed)
        # Each env contributes exactly its first `episodes` duels. Taking whatever finishes first
        # until a total is reached over-samples short duels (inspection paradox) and biases win rates.
        target = n_envs * episodes
        counts = np.zeros(n_envs, np.int64)
        got, chunks, steps = 0, [], 0
        t0 = time.perf_counter()
        while got < target:
            _, _, _, done, _, _, st = sim.step(None)
            steps += 1
            if done.any():
                dn = done.astype(bool)
                take = dn & (counts < episodes)
                counts += dn
                if take.any():
                    chunks.append(st[take].copy())
                    got += int(take.sum())
        dt = time.perf_counter() - t0
        tick_ms, fs = sim.cfg.tick_ms, sim.cfg.frame_skip
    finally:
        sim.close()
    ep = np.concatenate(chunks)[:target]
    w, secs = ep["winner"], ep["ticks"] * tick_ms / 1000.0
    hist, edges = np.histogram(secs, bins=24, range=(0, max(10.0, float(np.percentile(secs, 99)) * 1.05)))
    ends = {name: float(np.mean(ep["end_reason"] == k)) for k, name in END.items()}
    return {
        "a": a, "b": b, "bot_a": bot_a, "bot_b": bot_b, "episodes": int(len(ep)), "seed": seed,
        "win_a": float(np.mean(w == 0)), "win_b": float(np.mean(w == 1)), "timeout": float(np.mean(w == 2)),
        "double_ko": float(np.mean(w == 3)), "end_reasons": ends,
        "duration": {"mean": float(secs.mean()), "p10": float(np.percentile(secs, 10)),
                     "p50": float(np.median(secs)), "p90": float(np.percentile(secs, 90))},
        "dps_a": float(np.mean(ep["dmg_done"][:, 0] / secs)), "dps_b": float(np.mean(ep["dmg_done"][:, 1] / secs)),
        "hp_left_winner": float(np.mean(np.where(w == 0, ep["hp_frac"][:, 0], ep["hp_frac"][:, 1])[w < 2]))
        if np.any(w < 2) else 0.0,
        "hist": {"counts": hist.tolist(), "edges": edges.tolist()},
        "throughput_env_steps_s": float(steps * n_envs / dt), "ticks_per_s": float(steps * n_envs * fs / dt),
        "threads": threads,
    }
