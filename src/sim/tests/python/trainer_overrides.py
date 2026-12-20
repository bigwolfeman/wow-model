"""Hydra overrides shared by the tests that run a trainer end to end (configs/train/*.yaml): runs in a temporary
folder, no wandb, no review rendering, CPU, two engine threads, upstream's 10 Hz decisions (sim=upstream: the
behaviour these tests pinned before the Hydra configs; test_trainkit.py runs the 20 Hz default)."""
from __future__ import annotations


def common(tmp_path) -> list[str]:
    return [f"paths.runs_root={tmp_path}", "wandb.mode=disabled", "review.enabled=false", "device=cpu", "threads=2",
            "sim=upstream"]


EVERY_ITER = "opponents.change_every_s=0.001"   # an opponent change every iteration (the old --opp-every 1)


def merge(*lists: list[str]) -> list[str]:
    """Concatenate override lists; a later `key=value` replaces an earlier one (Hydra refuses duplicate keys)."""
    out: dict[str, str] = {}
    for lst in lists:
        for o in lst:
            out[o.split("=", 1)[0]] = o
    return list(out.values())
