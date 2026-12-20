"""Thread-count invariance of the upstream determinism fingerprint.

Pseudocode:
    for n in thread_counts:
        patch duelgym.core.DuelCore so every sim is built with num_threads = n
        d_duel[n]  = fingerprint.digest()        # the same function `tools/fingerprint.py` runs
        d_arena[n] = fingerprint.arena_digest()
    print every digest; exit 1 if any two differ

`tools/fingerprint.py` hardcodes num_threads=4. This script does not change the sim: it wraps the
constructor from outside, so the digests are the upstream digests at other thread counts.

Usage: python thread_fingerprint.py --sim <path to src/sim> --threads 1,4,16
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", required=True, help="path to the sim tree (src/sim)")
    ap.add_argument("--threads", default="1,4,16")
    a = ap.parse_args()
    sim = Path(a.sim).resolve()
    sys.path.insert(0, str(sim / "python"))
    sys.path.insert(0, str(sim / "tools"))
    from duelgym import core  # noqa: E402
    import fingerprint  # noqa: E402

    real = core.DuelCore

    def make(n: int):
        def patched(*args, **kw):
            kw["num_threads"] = n
            return real(*args, **kw)
        return patched

    rows = []
    for n in [int(x) for x in a.threads.split(",")]:
        fingerprint.core.DuelCore = make(n)
        d, _ = fingerprint.digest()
        da, _ = fingerprint.arena_digest()
        rows.append((n, d, da))
        print(f"threads={n:2d} duel={d} arena={da}", flush=True)
    fingerprint.core.DuelCore = real
    same = len({r[1] for r in rows}) == 1 and len({r[2] for r in rows}) == 1
    print("thread-invariant" if same else "DIFFERENT across thread counts")
    sys.exit(0 if same else 1)


if __name__ == "__main__":
    main()
