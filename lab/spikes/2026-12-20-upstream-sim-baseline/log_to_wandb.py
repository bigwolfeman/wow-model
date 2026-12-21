"""Log the unmodified upstream baseline run to wandb after the fact.

Pseudocode:
    config = run.json["config"] + environment versions + the baseline measurements (scripted SPS, profile splits)
    wandb.init(project, group="upstream-sim-baseline", config=config, dir=<HDD>)
    for row in progress.csv: wandb.log(row as floats, step = time/iter)
    wandb.log(measurements + table, step = last iter + 1)   # summary-only keys draw no line panels

The upstream trainer has no wandb hook and this spike does not change sim code, so the run is replayed from its
own files. Usage: python log_to_wandb.py --run-dir <runs/base_duel_8192> --measurements <json> --wandb-dir <dir>
"""
from __future__ import annotations

import argparse
import csv
import json
import platform
import subprocess
from pathlib import Path

import numpy
import torch
import wandb


def num(v: str):
    try:
        return float(v)
    except ValueError:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--measurements", required=True)
    ap.add_argument("--wandb-dir", required=True)
    ap.add_argument("--project", default="wow-model")
    a = ap.parse_args()
    rd = Path(a.run_dir)
    run_json = json.loads((rd / "run.json").read_text())
    meas = json.loads(Path(a.measurements).read_text())
    gcc = subprocess.run(["gcc", "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    env = {"python": platform.python_version(), "torch": torch.__version__, "cuda": torch.version.cuda,
           "numpy": numpy.__version__, "gcc": gcc, "gpu": torch.cuda.get_device_name(0), "host": "training machine (RTX 3070)",
           "upstream": "Sorrow321/RL_WoW_Arena@68ef3fc", "sim_code_modified": False}
    cfg = {"trainer": run_json["config"], "env": env, "baseline": meas}
    run = wandb.init(project=a.project, group="upstream-sim-baseline", job_type="baseline",
                     name=run_json["label"], config=cfg, dir=a.wandb_dir)
    with open(rd / "progress.csv", newline="") as f:
        for row in csv.DictReader(f):
            vals = {k: x for k, v in row.items() if (x := num(v)) is not None}
            run.log(vals, step=int(vals["time/iter"]))
    # Summary-only keys have no history, so line panels show "no data". Log them once as history and as a table.
    flat = {f"baseline/{k}": v for k, v in meas.items() if isinstance(v, (int, float))}
    last = int(vals["time/iter"])
    tbl = wandb.Table(columns=["measure", "value"], data=[[k.removeprefix("baseline/"), float(v)] for k, v in sorted(flat.items())])
    run.log({**flat, "baseline_table": tbl}, step=last + 1)
    run.finish()


if __name__ == "__main__":
    main()
