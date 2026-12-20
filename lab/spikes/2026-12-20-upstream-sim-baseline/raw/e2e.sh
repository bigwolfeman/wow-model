#!/usr/bin/env bash
cd ~/projects/wow-model/src/sim
B=/mnt/bigdata/wow-model/baseline
N=$1; IT=$2
nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu,power.draw --format=csv,noheader -l 1 > $B/gpu_e2e_$N.csv & G=$!
vmstat 5 > $B/vmstat_e2e_$N.txt & V=$!
time ../../.venv/bin/python python/train_selfplay.py --run base_duel_$N --envs $N --threads 16 --amp bf16 --device cuda --max-iters $IT > $B/e2e_$N.log 2>&1
kill $G $V
