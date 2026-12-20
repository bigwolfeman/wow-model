#!/usr/bin/env bash
# launch_lstm.sh — the recurrent (LSTM, OpenAI Five style) arena runs (2026-10-10) on their own box (32 threads, one
# 24 GB GPU), detached (logs in runs/<run>.log). Same tasks, reward and settings as the feed-forward runs on the main
# box, so the two can be compared:
#   arena3l  2v2 random matchups over the six mixed pairs, priest included
#   arena4l  3v3 Rogue/Mage/Priest mirror
# Both are warm-started (--init-from) from the feed-forward runs' migrated checkpoints: the LSTM policy starts out
# acting exactly like the feed-forward one and learns to use its memory from there, with the feed-forward runs'
# current learning rate and entropy (docs/lstm.md). Two runs share the GPU: expandable segments, and 16 minibatches
# for the larger one.
#   bash tools/launch_lstm.sh [2v2 threads] [3v3 threads]
set -u
cd "$(dirname "$0")/.."
T2="${1:-15}"
T3="${2:-15}"
MAXS="${MAXS:-300}"
DAMP="--damp --damp-start ${DAMP_START:-0} --damp-rate ${DAMP_RATE:-1} --damp-step ${DAMP_STEP:-10}"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
COMMON="--device cuda --amp bf16 --steps 5e10 --hidden 1024 --lstm-hidden 1024 --bptt 16 --rollout 64 \
  --league --league-slots 4 --opp-every 10 --league-from 1000 --pool-frac 0.35 --bot-frac 0.05 \
  $DAMP --max-s $MAXS --win-hp 0 --win-fast 0.5 --rand-cd 0.15 --rand-stat 0.1 \
  --lr ${LR:-1.4e-4} --lr-final 1e-4 --ent ${ENT:-0.0045} --ent-final 0.003 --anneal-iters ${ANNEAL:-1300}"
setsid nohup python3 -u python/train_arena_lstm.py --run arena3l \
  --teams rogue+mage,mage+priest,warrior+priest,rogue+priest,warrior+mage,warrior+rogue \
  --envs 2048 --threads "$T2" --minibatches 16 --init-from runs/arena3/ckpt_latest.pt $COMMON \
  > runs/arena3l.log 2>&1 < /dev/null &
echo "arena3l pid $!"
setsid nohup python3 -u python/train_arena_lstm.py --run arena4l --comps rogue+mage+priest:rogue+mage+priest \
  --envs 1536 --threads "$T3" --init-from runs/arena4/ckpt_latest.pt $COMMON \
  > runs/arena4l.log 2>&1 < /dev/null &
echo "arena4l pid $!"
