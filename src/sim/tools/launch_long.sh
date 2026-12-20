#!/usr/bin/env bash
# launch_long.sh — resume the main box's two arena runs for several more days (2026-10-12).
# launch_augment.sh's main-box command lines with two changes:
#   --steps 1e11             the 5e10 budget would have ended arena5 ~37 h and arena3 ~49 h later; 1e11 lasts ~5.5 days
#                            (arena5) and ~7 days (arena3) at the 2026-10-12 rates
#   --ckpt-keep-every 1000   a milestone every 1000 iterations instead of 250: the box's 25 GB disk filled at ~0.24 GB/h,
#                            ~0.18 GB/h of it milestones. The league keeps every older milestone.
# and since 2026-10-13 (ABI 15) --healer-heal 10: the healers' healing done +10 % (healers died every ~40 s).
#   bash tools/launch_long.sh
set -u
cd "$(dirname "$0")/.."
D2="--damp --damp-start 10 --damp-start-healer 30 --damp-rate 1 --damp-step 10"
D3="--damp --damp-start 10 --damp-rate 1 --damp-step 2.4 --damp-delay 60"
TEAMS="--teams rogue+mage,mage+priest,warrior+priest,rogue+priest,warrior+mage,warrior+rogue"
RMP="--comps rogue+mage+priest:rogue+mage+priest"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
BASE="--resume --device cuda --amp bf16 --steps 1e11 --ckpt-keep-every 1000 --hidden 1024 --league --league-slots 4 \
  --opp-every 10 --league-from 1000 --pool-frac 0.35 --bot-frac 0.05 --max-s 360 --win-hp 0 --win-fast 0.5 \
  --rand-cd 0.15 --rand-stat 0.1 --first-death --ab-floor 1e-3 --healer-immune 0.1 --hp-bonus 50 --healer-heal 10"
GRAFT="--lr 1.4e-4 --lr-final 1e-4 --ent 0.0045 --ent-final 0.003 --anneal-iters 1300"
# arena3 keeps launch_abi11.sh's schedule (its 6000-iteration anneal is done); arena5 the graft schedule
setsid nohup python3 -u python/train_arena.py --run arena3 $TEAMS --envs 2048 --threads "${T2:-9}" $BASE $D2 \
  --ent 0.01 --ent-final 0.003 --lr 3e-4 --lr-final 1e-4 --anneal-iters 6000 >> runs/arena3.log 2>&1 < /dev/null &
echo "arena3 pid $!"
setsid nohup python3 -u python/train_arena.py --run arena5 $RMP --envs 1536 --threads "${T3:-9}" $BASE $D3 \
  $GRAFT >> runs/arena5.log 2>&1 < /dev/null &
echo "arena5 pid $!"
