#!/usr/bin/env bash
# launch_warm3v3.sh — the 3v3 Rogue/Mage/Priest mirror warm-started from the 2v2 run (2026-10-10), detached (logs in
# runs/<run>.log). Why: after 4 h, the 2v2 networks beat their 3v3 siblings at 3v3 (tools/h2h_arena.py, sampled:
# feed-forward 79 %, LSTM 97 %). The 3v3 runs had settled into "both teams kill the priest in ~26 s", and their priests
# never learned to heal under focus.
#   bash tools/launch_warm3v3.sh ff  INIT.pt [threads]    # main box:  arena5  (train_arena.py, replaces arena4)
#   bash tools/launch_warm3v3.sh lstm INIT.pt [threads]   # LSTM box:  arena5l (train_arena_lstm.py, replaces arena4l)
# INIT.pt: a copy of the 2v2 run's ckpt_latest.pt (arena3 for ff, arena3l for lstm). The rules, reward and league
# settings are those of launch_abi11.sh / launch_lstm.sh as launched (MAXS=360 DAMP_RATE=1 DAMP_STEP=5). The learning
# rate and entropy are those of tonight's LSTM graft (1.4e-4 -> 1e-4, 0.0045 -> 0.003 over 1300 iterations): the policy
# is trained, the optimizer fresh.
set -u
cd "$(dirname "$0")/.."
KIND="${1:?ff or lstm}"
INIT="${2:?the 2v2 checkpoint to start from}"
T="${3:-}"
test -f "$INIT" || { echo "no $INIT"; exit 1; }
MAXS="${MAXS:-360}"
DAMP="--damp --damp-start ${DAMP_START:-0} --damp-rate ${DAMP_RATE:-1} --damp-step ${DAMP_STEP:-5}"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
COMMON="--device cuda --amp bf16 --steps 5e10 --hidden 1024 --league --league-slots 4 --opp-every 10 \
  --league-from 1000 --pool-frac 0.35 --bot-frac 0.05 $DAMP --max-s $MAXS --win-hp 0 --win-fast 0.5 \
  --rand-cd 0.15 --rand-stat 0.1 --lr 1.4e-4 --lr-final 1e-4 --ent 0.0045 --ent-final 0.003 --anneal-iters 1300"
COMPS="--comps rogue+mage+priest:rogue+mage+priest --envs 1536"
case "$KIND" in
  ff)
    setsid nohup python3 -u python/train_arena.py --run arena5 $COMPS --threads "${T:-7}" --init-from "$INIT" \
      $COMMON > runs/arena5.log 2>&1 < /dev/null &
    echo "arena5 pid $!" ;;
  lstm)
    export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
    setsid nohup python3 -u python/train_arena_lstm.py --run arena5l $COMPS --threads "${T:-15}" --init-from "$INIT" \
      --lstm-hidden 1024 --bptt 16 --rollout 64 $COMMON > runs/arena5l.log 2>&1 < /dev/null &
    echo "arena5l pid $!" ;;
  *) echo "ff or lstm"; exit 1 ;;
esac
