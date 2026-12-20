#!/usr/bin/env bash
# launch_abi11.sh — the priest runs (2026-10-10) on the main box (20 threads, RTX 4090), detached (logs in
# runs/<run>.log). All three resume from checkpoints migrated to the 4-class ruleset by tools/migrate_class.py:
#   duel5   the 1v1 duel, warrior/mage/rogue matchups only (the priest is not part of the duel run)
#   arena3  2v2 random matchups over the six mixed pairs, priest included (was RM/WM/WR)
#   arena4  3v3 Rogue/Mage/Priest mirror (was the Rogue/Mage/Warrior stand-in)
# Arena reward (user, 2026-10-09): no winner's-health bonus, fast-win bonus 0.5, growing dampening on top of the
# 3.3.5a arena -10% healing. MAXS / DAMP_* below: the time limit and dampening chosen from the bot game lengths.
#   bash tools/launch_abi11.sh [duel threads] [2v2 threads] [3v3 threads]
set -u
cd "$(dirname "$0")/.."
TD="${1:-6}"
T2="${2:-7}"
T3="${3:-7}"
MAXS="${MAXS:-300}"
DAMP="--damp --damp-start ${DAMP_START:-0} --damp-rate ${DAMP_RATE:-1} --damp-step ${DAMP_STEP:-10}"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2   # torch's own CPU pools; the engine sets its threads per call
COMMON="--device cuda --amp bf16 --steps 5e10 --league --league-slots 4 --opp-every 10 --bot-frac 0.05 \
  --rand-cd 0.15 --rand-stat 0.1 --ent 0.01 --ent-final 0.003 --lr 3e-4 --lr-final 1e-4 --anneal-iters 6000"
DUELS="mage-mage,mage-warrior,mage-rogue,warrior-mage,warrior-warrior,warrior-rogue,rogue-mage,rogue-warrior,rogue-rogue"
setsid nohup python3 -u python/train_selfplay.py --run duel5 --resume --matchups "$DUELS" --envs 8192 --threads "$TD" \
  --pool-frac 0.25 --league-from 5000 --stealth-idle-cost 0.003 --win-hp 0.15 --win-fast 0.15 $COMMON \
  >> runs/duel5.log 2>&1 < /dev/null &
echo "duel5 pid $!"
ARENA="--resume --hidden 1024 --pool-frac 0.35 --league-from 1000 $DAMP --max-s $MAXS --win-hp 0 --win-fast 0.5 $COMMON"
setsid nohup python3 -u python/train_arena.py --run arena3 \
  --teams rogue+mage,mage+priest,warrior+priest,rogue+priest,warrior+mage,warrior+rogue \
  --envs 2048 --threads "$T2" $ARENA >> runs/arena3.log 2>&1 < /dev/null &
echo "arena3 pid $!"
setsid nohup python3 -u python/train_arena.py --run arena4 --comps rogue+mage+priest:rogue+mage+priest \
  --envs 1536 --threads "$T3" $ARENA >> runs/arena4.log 2>&1 < /dev/null &
echo "arena4 pid $!"
