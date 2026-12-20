#!/usr/bin/env bash
# launch_ablation.sh — network width ablation (2026-10-09): two duel runs from scratch, identical but for
# --hidden, side by side on one box (logs in runs/<run>.log), plus the evaluation loop (tools/ablation_watch.sh).
#   bash tools/launch_ablation.sh [threads per run]
set -u
cd "$(dirname "$0")/.."
TH="${1:-10}"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
COMMON="--envs 8192 --device cuda --amp bf16 --steps 5e10 --seed 1 --pool-frac 0.25 --bot-frac 0.15 \
  --league --league-slots 4 --opp-every 10 --win-hp 0.15 --win-fast 0.15 --rand-cd 0.15 --rand-stat 0.1"
for H in 512 1024; do
  setsid nohup python3 -u python/train_selfplay.py --run abl_h$H --hidden $H --threads "$TH" $COMMON \
    > runs/abl_h$H.log 2>&1 < /dev/null &
  echo "abl_h$H pid $!"
done
setsid nohup bash tools/ablation_watch.sh abl_h1024 abl_h512 runs/duel5/ckpt_it05000.pt runs/duel5/ckpt_it08000.pt \
  runs/duel5/ckpt_it11000.pt > runs/ablation_watch.log 2>&1 < /dev/null &
echo "watch pid $!"
