#!/usr/bin/env bash
# bench_box.sh — the training-loop benchmark set, run ON a rented box (detached, results in runs/bench/):
#   setsid nohup bash tools/bench_box.sh 16 > runs/bench.log 2>&1 < /dev/null &
# $1 = engine threads (use the box's effective cores, not nproc: a container often sees the host's 100+).
set -u
cd "$(dirname "$0")/.."
TH="${1:-16}"
OUT=runs/bench
mkdir -p "$OUT"
P="python3 tools/profile_train.py --iters 3 --warmup 1"
D="--ckpt runs/duel4/ckpt_latest.pt"
A="--ckpt runs/arena1/ckpt_latest.pt --opp-slots 4 --pool-frac 0.35"
nvidia-smi --query-gpu=name,clocks.max.sm,power.limit --format=csv,noheader
$P --mode duel --envs 8192 --threads "$TH" --amp bf16 $D --json $OUT/duel_8192_bf16.json
$P --mode duel --envs 8192 --threads "$TH" $D --json $OUT/duel_8192_fp32.json
$P --mode duel --envs 16384 --threads "$TH" --amp bf16 $D --json $OUT/duel_16384_bf16.json
$P --mode arena --envs 2048 --threads "$TH" --amp bf16 $A --json $OUT/arena_2048_bf16.json
$P --mode arena --envs 4096 --threads "$TH" --amp bf16 $A --json $OUT/arena_4096_bf16.json
$P --mode duel --envs 8192 --threads "4,8,$TH" --rollout-only --amp bf16 $D --json $OUT/duel_threads.json
echo BENCH_DONE
