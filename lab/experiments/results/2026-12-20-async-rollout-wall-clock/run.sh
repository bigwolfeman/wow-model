#!/usr/bin/env bash
# Async rollout wall-clock learning: 2 seeds x {sync, async}, 30 min each, one at a time, vanilla duel at 20 Hz.
# Runs on the training machine from ~/projects/wow-model/src/sim. Record: lab/experiments/refuted/2026-12-20-async-rollout-wall-clock.md
set -euo pipefail
cd ~/projects/wow-model/src/sim
PY=../../.venv/bin/python
OUT=/mnt/bigdata/wow-model/experiments/async-wall-clock
export WOW_RUNS_ROOT=${WOW_RUNS_ROOT:-/mnt/bigdata/wow-model/runs} WOW_WANDB_DIR=${WOW_WANDB_DIR:-/mnt/bigdata/wow-model/wandb}
mkdir -p "$OUT"
for seed in 1 2; do
  for mode in sync async; do
    nvidia-smi --query-compute-apps=pid,process_name --format=csv,noheader > "$OUT/gpu_before_${mode}_s${seed}.txt"
    $PY python/train_selfplay.py run=awc_${mode}_s${seed} seed=$seed rollout=$mode sim.ruleset=vanilla1121 \
        max_minutes=30 total_steps=1e12 wandb.group=async-wall-clock 'wandb.tags=[async-wall-clock]' \
        > "$OUT/awc_${mode}_s${seed}.log" 2>&1
  done
done
touch "$OUT/DONE"
