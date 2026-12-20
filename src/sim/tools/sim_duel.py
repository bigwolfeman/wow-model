"""Run scripted (handwritten) duels and print a combat log and/or batch stats.

  python tools/sim_duel.py --log                    # one mage-bot vs warrior-bot duel, full combat log
  python tools/sim_duel.py --n 4096                 # batch: win rates, durations, damage
  python tools/sim_duel.py --a mage --b warrior --bot-a mage --bot-b idle --log
  python tools/sim_duel.py --ruleset vanilla1121 --a priest --b warrior --log   # vanilla: 50 ms ticks, a decision per tick
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
from duelgym import core, ruleset  # noqa: E402
from duelgym.combatlog import format_event  # noqa: E402

BOTS = {"none": "BOT_NONE", "idle": "BOT_IDLE", "random": "BOT_RANDOM", "warrior": "BOT_WARRIOR", "mage": "BOT_MAGE",
        "rogue": "BOT_ROGUE", "priest": "BOT_PRIEST"}   # BOT_PRIEST: the scripted Discipline priest (ABI 11)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="mage")
    ap.add_argument("--b", default="warrior")
    ap.add_argument("--bot-a", default=None, help="default: the class bot")
    ap.add_argument("--bot-b", default=None)
    ap.add_argument("--n", type=int, default=0, help="batch size for statistics (0 = single logged duel)")
    ap.add_argument("--episodes", type=int, default=4, help="episodes per env in batch mode")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--ruleset", default="wotlk335")
    ap.add_argument("--tick-ms", type=int, default=None, help="default: the config default (vanilla1121: 50)")
    ap.add_argument("--frame-skip", type=int, default=None, help="default: the config default (vanilla1121: 1 = 20 Hz)")
    args = ap.parse_args()

    R, man, _ = ruleset.compile_ruleset(args.ruleset)
    cfg = {}
    if args.ruleset == "vanilla1121":   # the vanilla policy decides at 20 Hz on the 50 ms server loop
        cfg = {"tick_ms": 50, "frame_skip": 1}
    if args.tick_ms is not None:
        cfg["tick_ms"] = args.tick_ms
    if args.frame_skip is not None:
        cfg["frame_skip"] = args.frame_skip
    E = core.enums()
    ca, cb = man.class_index(args.a), man.class_index(args.b)
    bot_a = E[BOTS[args.bot_a or man.classes[ca]["class"]]]
    bot_b = E[BOTS[args.bot_b or man.classes[cb]["class"]]]

    if args.n <= 0 or args.log:
        sim = core.DuelCore(R, num_envs=1, record_events=1, **cfg)
        sim.set_matchups(np.array([[ca, cb]]))
        sim.set_bots(np.array([[bot_a, bot_b]]))
        sim.env_reset(0, args.seed)
        fs = sim.cfg.frame_skip
        names = (f"{args.a}(A)", f"{args.b}(B)")
        tick = 0
        while True:
            sim.env_tick(0, None, decide=(tick % fs == 0))
            tick += 1
            for ev in sim.env_events(0):
                print(format_event(ev, man, E, sim.cfg.tick_ms, names))
            snap = sim.env_snapshot(0)
            if snap.done:
                u = snap.u
                print(f"--- winner={snap.winner} ticks={snap.tick} ({snap.tick * sim.cfg.tick_ms / 1000:.1f}s) "
                      f"A hp {u[0].hp:.0f}/{u[0].max_hp:.0f} dmg {u[0].dmg_done:.0f} | "
                      f"B hp {u[1].hp:.0f}/{u[1].max_hp:.0f} dmg {u[1].dmg_done:.0f}")
                break
        sim.close()
        if args.n <= 0:
            return

    from duelgym.batch import run_batch
    r = run_batch(R, man, args.a, args.b, args.bot_a, args.bot_b, n_envs=args.n, episodes=args.episodes,
                  seed=args.seed, threads=args.threads, **cfg)
    print(f"{r['a']} vs {r['b']}  bots {r['bot_a']}/{r['bot_b']}  episodes {r['episodes']}")
    print(f"  A wins {r['win_a']:.3f}  B wins {r['win_b']:.3f}  timeout {r['timeout']:.3f}  double KO {r['double_ko']:.3f}"
          f"  | ends: " + " ".join(f"{k} {v:.3f}" for k, v in r["end_reasons"].items()))
    d = r["duration"]
    print(f"  duration s: mean {d['mean']:.1f}  p10 {d['p10']:.1f}  p50 {d['p50']:.1f}  p90 {d['p90']:.1f}")
    print(f"  dps A {r['dps_a']:.0f}  dps B {r['dps_b']:.0f}  winner hp left {r['hp_left_winner']:.2f}")
    print(f"  throughput: {r['throughput_env_steps_s']:,.0f} env-steps/s ({r['ticks_per_s']:,.0f} ticks/s), "
          f"{r['threads']} threads")


if __name__ == "__main__":
    main()
