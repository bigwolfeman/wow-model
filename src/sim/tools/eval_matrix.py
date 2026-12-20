"""Win-rate matrix of a trained policy: every class against every class (policy vs policy) and against
the scripted bots, with play-style statistics, plus sample replays of each pairing.

  python tools/eval_matrix.py runs/duel3/ckpt_latest.pt --duels 512 --replays 2
  python tools/eval_matrix.py runs/duel3/ckpt_latest.pt --mode stoch     # sample actions like in training

Writes runs/<run>/matrix_<mode>.json (and .md) and replays to runs/<run>/matrix/. Both slots are played by
the same network; each ordered pairing is played from both sides, so first-mover effects cancel out.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, recorder  # noqa: E402
from train_selfplay import Policy, env_action  # noqa: E402
from trainkit.ckpt import arch_kw, compile_rules_of, ruleset_of, sim_timing  # noqa: E402


def play(pol, R, man, E, pairs, bots_for, duels, mode, dev, threads, seed, timing: dict):
    """Run `duels` duels per pairing in one vectorized sim at the checkpoint's decision timing (trainkit.ckpt.
    sim_timing); return per-pairing stats."""
    mu = np.array([p for p in pairs for _ in range(duels)], np.int32)
    n = len(mu)
    sim = core.DuelCore(R, num_envs=n, num_threads=threads, **timing)
    out = {}
    try:
        sim.set_matchups(mu)
        bots = np.array([bots_for(p) for p in pairs for _ in range(duels)], np.int32)
        sim.set_bots(bots)
        obs, masks = sim.reset(seed)
        done_once = np.zeros(n, bool)
        rows = [None] * n
        cls = torch.as_tensor(mu, device=dev).long().view(n * 2)
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev).view(n * 2, -1)
                m = torch.as_tensor(masks, device=dev).bool().view(n * 2, -1)
                act, _, _, _ = pol.act(o, cls, m, greedy=(mode == "greedy"))
            obs, masks, _, done, _, _, st = sim.step(env_action(act).view(n, 2, 3).cpu().numpy().astype(np.int32))
            new = done.astype(bool) & ~done_once
            for e in np.flatnonzero(new):
                rows[e] = {k: (st[k][e].copy() if hasattr(st[k][e], "copy") else st[k][e]) for k in st.dtype.names}
            done_once |= done.astype(bool)
            if done_once.all():
                break
    finally:
        sim.close()
    tick_s = sim.cfg.tick_ms / 1000.0
    for pi, p in enumerate(pairs):
        rs = [rows[pi * duels + j] for j in range(duels) if rows[pi * duels + j] is not None]
        if not rs:
            continue
        w0 = np.mean([r["winner"] == 0 for r in rs])
        w1 = np.mean([r["winner"] == 1 for r in rs])
        to = np.mean([r["winner"] >= 2 for r in rs])
        secs = np.array([r["ticks"] * tick_s for r in rs])
        mins = np.maximum(secs / 60.0, 1e-6)
        out[p] = {
            "n": len(rs), "win_a": round(float(w0), 4), "win_b": round(float(w1), 4), "timeout": round(float(to), 4),
            "seconds_mean": round(float(secs.mean()), 1),
            "fled": round(float(np.mean([r["end_reason"] == 2 for r in rs])), 4),
            "cc_per_min": [round(float(np.mean([r["cc_landed"][k] / m for r, m in zip(rs, mins)])), 2) for k in (0, 1)],
            "enemy_loc_pct": [round(float(np.mean([r["loc_ms"][1 - k] / 1000.0 / s * 100 for r, s in zip(rs, secs)])), 1)
                              for k in (0, 1)],
            "interrupts_per_min": [round(float(np.mean([r["interrupts"][k] / m for r, m in zip(rs, mins)])), 2)
                                   for k in (0, 1)],
            "casts_per_min": [np.mean([r["casts"][k] / m for r, m in zip(rs, mins)], axis=0).round(2).tolist()
                              for k in (0, 1)],
            "casts_per_duel": [np.mean([r["casts"][k] for r in rs], axis=0).round(3).tolist() for k in (0, 1)],
            "used_pct": [(np.mean([np.asarray(r["casts"][k]) > 0 for r in rs], axis=0) * 100).round(1).tolist()
                         for k in (0, 1)],
        }
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ckpt")
    ap.add_argument("--duels", type=int, default=512, help="duels per ordered pairing")
    ap.add_argument("--mode", choices=["greedy", "stoch"], default="greedy")
    ap.add_argument("--replays", type=int, default=2, help="recorded duels per ordered pairing")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--seed", type=int, default=777)
    a = ap.parse_args()

    dev = torch.device(a.device)
    ck = torch.load(a.ckpt, map_location=dev, weights_only=False)
    cfg = ck["config"]
    R, man, _ = compile_rules_of(cfg)
    E = core.enums()
    pol = Policy(cfg["obs_dim"], cfg["n_classes"], cfg["hidden"], cast_idx=cfg.get("cast_idx", -1),
                 **arch_kw(cfg)).to(dev)
    tm = sim_timing(cfg)
    pol.load_state_dict(ck["policy"])
    pol.eval()
    keys = [c["key"] for c in man.classes]
    nc = len(keys)
    pairs = [(i, j) for i in range(nc) for j in range(nc)]
    t0 = time.time()
    pvp = play(pol, R, man, E, pairs, lambda p: (0, 0), a.duels, a.mode, dev, a.threads, a.seed, tm)
    bot_id = {i: E["BOT_" + man.classes[i]["class"].upper()] for i in range(nc)}
    pvb = play(pol, R, man, E, pairs, lambda p: (0, bot_id[p[1]]), a.duels, a.mode, dev, a.threads, a.seed + 1,
               tm)

    # class-vs-class win rate, both sides pooled: P(class i beats class j)
    matrix = {}
    for i in range(nc):
        for j in range(nc):
            if i == j:
                matrix[f"{keys[i]}_vs_{keys[j]}"] = 0.5
                continue
            a_side, b_side = pvp[(i, j)], pvp[(j, i)]
            wins = a_side["win_a"] * a_side["n"] + b_side["win_b"] * b_side["n"]
            matrix[f"{keys[i]}_vs_{keys[j]}"] = round(wins / (a_side["n"] + b_side["n"]), 4)
    run_dir = Path(a.ckpt).parent
    res = {"ckpt": str(a.ckpt), "iter": ck.get("iter"), "steps": ck.get("global_step"), "mode": a.mode,
           "duels_per_pairing": a.duels, "classes": keys, "class_vs_class": matrix,
           "policy_vs_policy": {f"{keys[p[0]]}_vs_{keys[p[1]]}": v for p, v in pvp.items()},
           "policy_vs_bot": {f"{keys[p[0]]}_vs_{keys[p[1]]}_bot": v for p, v in pvb.items()},
           "slots": {k: man.classes[i]["slots"] for i, k in enumerate(keys)},
           "seconds": round(time.time() - t0, 1)}
    (run_dir / f"matrix_{a.mode}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")

    lines = [f"# Win-rate matrix ({a.mode}), {run_dir.name} iter {ck.get('iter')}, {a.duels} duels per ordered pairing", "",
             "Row class beats column class (both sides pooled):", "",
             "| | " + " | ".join(keys) + " |", "|---|" + "---|" * nc]
    for i in range(nc):
        lines.append(f"| **{keys[i]}** | " + " | ".join(f"{matrix[f'{keys[i]}_vs_{keys[j]}']:.0%}" if i != j else "—"
                                                       for j in range(nc)) + " |")
    lines += ["", "| pairing (A vs B) | A wins | B wins | timeout | mean s | CC/min A, B | enemy LOC % A, B | kicks/min A, B |",
              "|---|---|---|---|---|---|---|---|"]
    for p, v in pvp.items():
        lines.append(f"| {keys[p[0]]} vs {keys[p[1]]} | {v['win_a']:.0%} | {v['win_b']:.0%} | {v['timeout']:.0%} | "
                     f"{v['seconds_mean']} | {v['cc_per_min'][0]}, {v['cc_per_min'][1]} | "
                     f"{v['enemy_loc_pct'][0]}, {v['enemy_loc_pct'][1]} | {v['interrupts_per_min'][0]}, {v['interrupts_per_min'][1]} |")
    lines += ["", "Policy vs the scripted bots:", "", "| policy vs bot | win | timeout |", "|---|---|---|"]
    for p, v in pvb.items():
        lines.append(f"| {keys[p[0]]} vs {keys[p[1]]} bot | {v['win_a']:.0%} | {v['timeout']:.0%} |")
    (run_dir / f"matrix_{a.mode}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))

    if a.replays:
        out = run_dir / "matrix"
        out.mkdir(exist_ok=True)

        def policy_fn(ci):
            def f(obs, masks):
                with torch.no_grad():
                    o = torch.as_tensor(obs, device=dev)
                    m = torch.as_tensor(masks, device=dev).bool()
                    act, _, _, _ = pol.act(o, torch.as_tensor(ci, device=dev).long(), m, greedy=(a.mode == "greedy"))
                return env_action(act).cpu().numpy()
            return f
        for (i, j) in pairs:
            for r in range(a.replays):
                seed = a.seed + 100 * r + 10 * i + j
                name = f"it{ck.get('iter', 0):05d}_{keys[i]}-policy_vs_{keys[j]}-policy_s{seed}_{a.mode}.jsonl"
                recorder.record_duel(R, man, (keys[i], keys[j]), ("none", "none"), seed=seed,
                                     policy=policy_fn(np.array([i, j])), path=out / name,
                                     ruleset_name=ruleset_of(cfg), **tm)
        print(f"replays in {out}")


if __name__ == "__main__":
    main()
