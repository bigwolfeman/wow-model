#!/usr/bin/env bash
# launch_retail_damp.sh — resume the four arena runs (2026-10-10) with retail's dampening schedules (ABI 12), detached
# (logs appended to runs/<run>.log). A design choice, from Blizzard's Dragonflight pre-patch values (Nov 2022):
#   2v2 (arena3, arena3l): 10 % at the gate, 30 % when a healer is in the match; +1 % every 10 s (6 %/min)
#   3v3 (arena5, arena5l): Solo Shuffle: 10 % at the gate, +1 % every 2.4 s (25 %/min) from 60 s on; 100 % at 4:36
# The flat 3.3.5a arena -10 % healing stays on underneath. Everything else is as launched (launch_abi11.sh,
# launch_lstm.sh, launch_warm3v3.sh); duel5 is stopped, so the main box gives its two runs 9 engine threads each.
# train_arena.py does not trim its logs on a resume: run trim_run.py (or stop right after a checkpoint) first; the
# LSTM trainer trims its own.
#   bash tools/launch_retail_damp.sh main    # main box: arena3 + arena5 (train_arena.py)
#   bash tools/launch_retail_damp.sh lstm    # LSTM box: arena3l + arena5l (train_arena_lstm.py)
set -u
cd "$(dirname "$0")/.."
BOX="${1:?main or lstm}"
D2="--damp --damp-start 10 --damp-start-healer 30 --damp-rate 1 --damp-step 10"
D3="--damp --damp-start 10 --damp-rate 1 --damp-step 2.4 --damp-delay 60"
TEAMS="--teams rogue+mage,mage+priest,warrior+priest,rogue+priest,warrior+mage,warrior+rogue"
RMP="--comps rogue+mage+priest:rogue+mage+priest"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
BASE="--resume --device cuda --amp bf16 --steps 5e10 --hidden 1024 --league --league-slots 4 --opp-every 10 \
  --league-from 1000 --pool-frac 0.35 --bot-frac 0.05 --max-s 360 --win-hp 0 --win-fast 0.5 --rand-cd 0.15 \
  --rand-stat 0.1"
GRAFT="--lr 1.4e-4 --lr-final 1e-4 --ent 0.0045 --ent-final 0.003 --anneal-iters 1300"
case "$BOX" in
  main)
    # arena3 keeps launch_abi11.sh's schedule (its 6000-iteration anneal is done); arena5 the graft schedule
    setsid nohup python3 -u python/train_arena.py --run arena3 $TEAMS --envs 2048 --threads "${T2:-9}" $BASE $D2 \
      --ent 0.01 --ent-final 0.003 --lr 3e-4 --lr-final 1e-4 --anneal-iters 6000 >> runs/arena3.log 2>&1 < /dev/null &
    echo "arena3 pid $!"
    setsid nohup python3 -u python/train_arena.py --run arena5 $RMP --envs 1536 --threads "${T3:-9}" $BASE $D3 \
      $GRAFT >> runs/arena5.log 2>&1 < /dev/null &
    echo "arena5 pid $!" ;;
  lstm)
    export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
    L="--lstm-hidden 1024 --bptt 16 --rollout 64 $GRAFT"
    setsid nohup python3 -u python/train_arena_lstm.py --run arena3l $TEAMS --envs 2048 --threads "${T2:-15}" \
      --minibatches 16 $BASE $D2 $L >> runs/arena3l.log 2>&1 < /dev/null &
    echo "arena3l pid $!"
    setsid nohup python3 -u python/train_arena_lstm.py --run arena5l $RMP --envs 1536 --threads "${T3:-15}" \
      $BASE $D3 $L >> runs/arena5l.log 2>&1 < /dev/null &
    echo "arena5l pid $!" ;;
  *) echo "main or lstm"; exit 1 ;;
esac
