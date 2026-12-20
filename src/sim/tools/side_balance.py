"""Side balance of scripted bot games: in a mirror match both sides should win about equally often.

  python tools/side_balance.py --team-size 3 --comps RMP --games 96 [--damp]
Prints wins of team A, team B, timeouts, and a two-sided binomial p-value for A vs B among decided games.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(REPO / "tests" / "python"))


def binom_p(k: int, n: int) -> float:
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--team-size", type=int, default=3)
    ap.add_argument("--comps", default="RMP")
    ap.add_argument("--games", type=int, default=96)
    ap.add_argument("--damp", action="store_true")
    a = ap.parse_args()
    import test_control_2b as t
    kw = dict(dampening=1, damp_rate_pct=1.0) if a.damp else {}
    fin, win, casts, mu = t._bot_games(a.team_size, a.comps.split(","), a.games, **kw)
    wa, wb, to = int((win == 0).sum()), int((win == 1).sum()), int((win == 2).sum())
    print(f"{a.team_size}v{a.team_size} {a.comps} x{len(win)}: team A {wa}, team B {wb}, timeouts {to}, "
          f"other {len(win) - wa - wb - to}; p(A vs B even) = {binom_p(wa, wa + wb):.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
