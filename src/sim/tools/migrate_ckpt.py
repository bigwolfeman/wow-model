"""Carry a checkpoint over to a changed observation layout (new auras, new features): the first layer
gets zero weights for every new feature and keeps the weights of the features it already had, matched
by name, so the policy behaves exactly as before until it learns to use the new inputs. The Adam state
and every opponent-pool snapshot are converted the same way.

  python tools/migrate_ckpt.py runs/duel4/ckpt_latest.pt --old-names old_names.json
  python tools/migrate_ckpt.py runs/duel4/ckpt_latest.pt              # old names stored in the checkpoint

The new layout is the current build's (duelcore + data/rules). The original file is kept as
<name>.pre_migrate.pt.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402

FIRST = "torso.0.weight"


def expand(w: torch.Tensor, src_of: list[int]) -> torch.Tensor:
    """Columns of the new input layout: copy of old column src_of[j], or zeros where src_of[j] < 0."""
    out = torch.zeros(w.shape[0], len(src_of), dtype=w.dtype, device=w.device)
    for j, k in enumerate(src_of):
        if k >= 0:
            out[:, j] = w[:, k]
    return out


def migrate_state(sd: dict, src_of: list[int]) -> dict:
    sd = dict(sd)
    sd[FIRST] = expand(sd[FIRST], src_of)
    return sd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("--old-names", help="JSON list of the checkpoint's observation names")
    ap.add_argument("--pillars", type=int, default=None, help="2v2: the pillar count the new layout is built with")
    a = ap.parse_args()
    path = Path(a.ckpt)
    ck = torch.load(path, map_location="cpu", weights_only=False)
    if a.old_names:
        old = json.loads(Path(a.old_names).read_text(encoding="utf-8"))
    else:
        old = ck["config"].get("obs_names")
        if not old:
            raise SystemExit("no obs_names in the checkpoint: pass --old-names")
    R, man, _ = ruleset.compile_ruleset()
    cfg = ck["config"]
    if cfg.get("mode") == "arena" and cfg.get("n_targets", 2) != core.N_TARGETS:
        raise SystemExit("an arena checkpoint from before ABI 9: its target head has 2 enemy slots, the engine now has "
                         f"{core.N_TARGETS} target slots (enemies, self, allies); it cannot be migrated, train afresh")
    if cfg.get("mode") == "arena":   # an arena checkpoint: the arena's layout (2v2 and 3v3 share it since ABI 9)
        kw = {"mode": core.enums()["MODE_ARENA"]}
        if "arena_pillars" in core.DEFAULT_CONFIG:
            kw["arena_pillars"] = int(a.pillars if a.pillars is not None else cfg.get("pillars", 0))
        sim = core.DuelCore(R, num_envs=1, **kw)
    else:
        sim = core.DuelCore(R, num_envs=1)
    new = sim.obs_names()
    sim.close()
    w = ck["policy"][FIRST]
    if w.shape[1] != len(old):
        raise SystemExit(f"the checkpoint has {w.shape[1]} inputs, the old name list {len(old)}")
    pos = {n: i for i, n in enumerate(old)}
    src_of = [pos.get(n, -1) for n in new]
    dropped = [n for n in old if n not in set(new)]
    added = [n for n in new if n not in pos]
    print(f"{len(old)} -> {len(new)} inputs; {len(added)} new (zero weights), {len(dropped)} dropped")
    for n in added[:20]:
        print("  +", n)
    for n in dropped[:20]:
        print("  -", n)

    ck["policy"] = migrate_state(ck["policy"], src_of)
    if "pool" in ck:
        ck["pool"] = [migrate_state(p, src_of) for p in ck["pool"]]
    if "optimizer" in ck:
        # Adam keeps moments per parameter, in parameters() order: the first layer's weight is index 0
        st = ck["optimizer"]["state"].get(0)
        if st is not None:
            for key in ("exp_avg", "exp_avg_sq"):
                if key in st and st[key].shape == w.shape:
                    st[key] = expand(st[key], src_of)
    ck["config"]["obs_dim"] = len(new)
    ck["config"]["obs_names"] = new
    if cfg.get("mode") == "arena" and a.pillars is not None:
        ck["config"]["pillars"] = a.pillars
    ck["config"].setdefault("migrations", []).append({"from": len(old), "to": len(new), "added": added,
                                                      "dropped": dropped})
    backup = path.with_name(path.stem + ".pre_migrate.pt")
    shutil.copyfile(path, backup)
    torch.save(ck, path)
    print(f"saved {path} (original kept as {backup.name})")


if __name__ == "__main__":
    main()
