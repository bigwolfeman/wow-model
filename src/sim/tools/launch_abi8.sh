#!/usr/bin/env bash
# launch_abi8.sh — the duel5 and arena2 runs (2026-10-09) on one rented box, detached (logs in runs/<run>.log).
# Both resume from checkpoints migrated to the ABI 8 observation layout (tools/migrate_ckpt.py).
#   bash tools/launch_abi8.sh [duel threads] [arena threads]
set -u
cd "$(dirname "$0")/.."
TD="${1:-10}"
TA="${2:-10}"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2   # torch's own CPU pools; the engine sets its threads per call
COMMON="--device cuda --amp bf16 --steps 5e10 --league --league-slots 4 --opp-every 10 --bot-frac 0.05 \
  --win-hp 0.15 --win-fast 0.15 --rand-cd 0.15 --rand-stat 0.1 \
  --ent 0.01 --ent-final 0.003 --lr 3e-4 --lr-final 1e-4 --anneal-iters 6000"
setsid nohup python3 -u python/train_selfplay.py --run duel5 --resume --envs 8192 --threads "$TD" \
  --pool-frac 0.25 --league-from 5000 --stealth-idle-cost 0.003 $COMMON > runs/duel5.log 2>&1 < /dev/null &
echo "duel5 pid $!"
setsid nohup python3 -u python/train_arena.py --run arena2 --resume --envs 2048 --threads "$TA" \
  --pillars 4 --arena-radius 40 --start-dist 66 --pool-frac 0.35 --league-from 1000 $COMMON > runs/arena2.log 2>&1 < /dev/null &
echo "arena2 pid $!"
