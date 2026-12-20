#!/usr/bin/env bash
# ablation_watch.sh A B [reference checkpoints...] — whenever runs A and B both have the milestone of the same
# iteration (every 500), play A's against B's (tools/ladder.py: every class pairing, both sides) and each of them
# against the fixed references. Results: runs/<A>/ladder_ckpt_itNNNNN.json and runs/<B>/... (ladder.py), and a
# line per comparison in runs/<A>/ablation.log.
set -u
cd "$(dirname "$0")/.."
A="$1"; B="$2"; shift 2
REFS="$*"
DONE="runs/$A/ablation_done.txt"
touch "$DONE"
while true; do
  for fa in runs/"$A"/ckpt_it*.pt; do
    [ -f "$fa" ] || continue
    f=$(basename "$fa")
    it=$((10#${f:7:5}))
    [ $((it % 500)) -eq 0 ] || continue
    [ -f "runs/$B/$f" ] || continue
    grep -qx "$f" "$DONE" && continue
    sleep 20   # a milestone just written: let the trainer finish with it
    echo "== $f $(date -u +%H:%M:%SZ)" >> "runs/$A/ablation.log"
    python3 tools/ladder.py "$fa" "runs/$B/$f" $REFS --games 32 2>&1 | grep -E "score|skip" >> "runs/$A/ablation.log"
    python3 tools/ladder.py "runs/$B/$f" $REFS --games 32 2>&1 | grep -E "score|skip" >> "runs/$A/ablation.log"
    echo "$f" >> "$DONE"
  done
  sleep 120
done
