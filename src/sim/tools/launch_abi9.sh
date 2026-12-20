#!/usr/bin/env bash
# launch_abi9.sh — the ABI 9 runs (2026-10-09) on one rented box (20 threads, RTX 4090), detached (logs in
# runs/<run>.log):
#   duel5   the 1v1 duel, resumed from its checkpoint with its own settings (the duel is bit-identical between the
#           audited ABI 8 engine and ABI 9; this build brings the crowd-control audit fixes)
#   arena3  2v2 random matchups: every episode draws both teams from the --teams pool (fresh, --hidden 1024)
#   arena4  3v3 Rogue/Mage/Warrior mirror, standing in for Rogue/Mage/Priest until the priest exists (fresh, 1024)
# Arena reward (user, 2026-10-09): no winner's-health bonus, fast-win bonus 0.5; growing dampening on (--damp) on top
# of the 3.3.5a arena -10% healing.
#   bash tools/launch_abi9.sh [duel threads] [2v2 threads] [3v3 threads]
set -u
cd "$(dirname "$0")/.."
TD="${1:-6}"
T2="${2:-7}"
T3="${3:-7}"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2   # torch's own CPU pools; the engine sets its threads per call
COMMON="--device cuda --amp bf16 --steps 5e10 --league --league-slots 4 --opp-every 10 --bot-frac 0.05 \
  --rand-cd 0.15 --rand-stat 0.1 --ent 0.01 --ent-final 0.003 --lr 3e-4 --lr-final 1e-4 --anneal-iters 6000"
setsid nohup python3 -u python/train_selfplay.py --run duel5 --resume --envs 8192 --threads "$TD" \
  --pool-frac 0.25 --league-from 5000 --stealth-idle-cost 0.003 --win-hp 0.15 --win-fast 0.15 $COMMON \
  >> runs/duel5.log 2>&1 < /dev/null &
echo "duel5 pid $!"
ARENA="--hidden 1024 --pool-frac 0.35 --league-from 1000 --damp --win-hp 0 --win-fast 0.5 $COMMON"
setsid nohup python3 -u python/train_arena.py --run arena3 --teams rogue+mage,warrior+mage,warrior+rogue \
  --envs 2048 --threads "$T2" $ARENA > runs/arena3.log 2>&1 < /dev/null &
echo "arena3 pid $!"
setsid nohup python3 -u python/train_arena.py --run arena4 --comps rogue+mage+warrior:rogue+mage+warrior \
  --envs 1536 --threads "$T3" $ARENA > runs/arena4.log 2>&1 < /dev/null &
echo "arena4 pid $!"
