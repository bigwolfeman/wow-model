"""Bounded checkpoints for the HDD (/mnt/bigdata): one ckpt_latest.pt, one ckpt_best.pt and at most
`milestone_keep` ckpt_itNNNNN.pt milestones. Large sequential writes, never unbounded growth.

Milestone thinning: when a new milestone makes the count exceed the cap, the milestone (not the oldest, not the
newest) with the smallest gap between its neighbours is deleted. The survivors stay spread over the whole run,
which is what the PFSP league (duelgym/league.py, it reads the milestones) needs against forgetting.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import torch

MILESTONE = re.compile(r"ckpt_it(\d+)\.pt")
SIM_TIMING = ("tick_ms", "frame_skip", "max_ticks")
UPSTREAM_TIMING = {"tick_ms": 50, "frame_skip": 2, "max_ticks": 3600}   # every checkpoint without a "sim" entry


def sim_timing(config: dict) -> dict:
    """tick_ms, frame_skip and max_ticks of the sim a checkpoint was trained in (ck["config"]["sim"]), for the tools
    that evaluate or record it: a 20 Hz policy must play at 20 Hz."""
    sim = config.get("sim") or {}
    return {k: int(sim.get(k, UPSTREAM_TIMING[k])) for k in SIM_TIMING}


def ruleset_of(config: dict) -> str:
    """The rule set a checkpoint was trained on (data/rules/<name>; sim.ruleset). Older checkpoints: wotlk335."""
    return str(config.get("ruleset") or "wotlk335")


def ruleset_of_file(path) -> str:
    """ruleset_of for a checkpoint file (the tools compile the rules before they build its policy)."""
    return ruleset_of(torch.load(path, map_location="cpu", weights_only=False)["config"])


def globals_override_of(config: dict) -> dict:
    """The server-timing globals a checkpoint was trained with (sim.globals_override, stored as
    config["globals_override"]; ruleset.TRAINER_GLOBALS). Older checkpoints: {} (the ruleset's own values)."""
    go = config.get("globals_override")
    if go is None:
        go = ((config.get("hydra") or {}).get("sim") or {}).get("globals_override")
    return dict(go or {})


def compile_rules_of(config: dict):
    """(core.Ruleset, Manifest, report) of the rules a checkpoint was trained on: its ruleset and its globals override.
    Every tool that plays or records a checkpoint compiles through this, and plays at sim_timing(config)."""
    from duelgym import ruleset
    return ruleset.compile_ruleset(ruleset_of(config), globals_override=globals_override_of(config))


def compile_rules_of_file(path):
    """compile_rules_of for a checkpoint file."""
    return compile_rules_of(torch.load(path, map_location="cpu", weights_only=False)["config"])


def arch_kw(config: dict, arena: bool = False) -> dict:
    """The shape-defining model settings of a Hydra-trained checkpoint (ck["config"]["hydra"]["model"]) as
    Policy / make_policy_for keyword arguments; {} for older checkpoints (upstream's architecture)."""
    m = (config.get("hydra") or {}).get("model") or {}
    keys = ("torso_layers", "head_hidden") + (("slot_class",) if arena else ())
    return {k: m[k] for k in keys if k in m}


def save_atomic(obj, path):
    """torch.save to a temporary file renamed into place: a reader (the league, a resume) never sees a half-written
    checkpoint."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    torch.save(obj, tmp)
    os.replace(tmp, path)


def thin(iters: list[int], keep: int) -> list[int]:
    """The milestone iterations to delete so that at most `keep` remain (see the module docstring)."""
    its = sorted(iters)
    drop = []
    while len(its) > max(keep, 2):
        gaps = [(its[i + 1] - its[i - 1], i) for i in range(1, len(its) - 1)]
        _, i = min(gaps)
        drop.append(its.pop(i))
    if keep < 2:
        drop += its[:len(its) - keep]
    return drop


class Checkpoints:
    def __init__(self, run_dir: Path, latest_every: int, milestone_every: int, milestone_keep: int, best_metric: str):
        if milestone_every and milestone_keep < 1:
            raise ValueError("ckpt.milestone_keep must be >= 1 when milestones are on")
        self.dir = Path(run_dir)
        self.latest_every, self.milestone_every = int(latest_every), int(milestone_every)
        self.keep, self.best_metric = int(milestone_keep), best_metric
        self.best = None                      # best value of best_metric so far

    def latest_due(self, it: int) -> bool:
        return self.latest_every > 0 and it % self.latest_every == 0

    def save_latest(self, obj: dict):
        save_atomic({**obj, "ckpt_best": self.best}, self.dir / "ckpt_latest.pt")

    def restore(self, ck: dict):
        self.best = ck.get("ckpt_best")

    def offer_best(self, value, make_obj):
        """Save ckpt_best.pt when `value` (the eval metric) beats the best so far. make_obj() builds the payload."""
        if value is None or value == "":
            return False
        value = float(value)
        if self.best is not None and value <= self.best:
            return False
        self.best = value
        save_atomic({**make_obj(), "best_metric": self.best_metric, "best_value": value}, self.dir / "ckpt_best.pt")
        return True

    def maybe_milestone(self, it: int, make_obj) -> Path | None:
        if not (self.milestone_every and it % self.milestone_every == 0):
            return None
        p = self.dir / f"ckpt_it{it:05d}.pt"
        save_atomic(make_obj(), p)
        have = [int(m.group(1)) for f in self.dir.glob("ckpt_it*.pt") if (m := MILESTONE.fullmatch(f.name))]
        for i in thin(have, self.keep):
            (self.dir / f"ckpt_it{i:05d}.pt").unlink(missing_ok=True)
        return p


REPLAY_IT = re.compile(r"it(\d+)_")


def prune_replays(replay_dir: Path, keep_steps: int, owned=frozenset()):
    """Delete the replay files of all but the newest `keep_steps` record steps (0 = keep all). Steps in `owned`
    (given to the review worker, which packs and deletes them itself) are left alone and not counted."""
    if keep_steps <= 0 or not Path(replay_dir).exists():
        return
    files = [(int(m.group(1)), f) for f in Path(replay_dir).glob("it*_*.jsonl")
             if (m := REPLAY_IT.match(f.name)) and int(m.group(1)) not in owned]
    steps = sorted({i for i, _ in files})
    old = set(steps[:-keep_steps])
    for i, f in files:
        if i in old:
            f.unlink(missing_ok=True)
