# Recurrent arena trainer (`python/train_arena_lstm.py`)

An LSTM version of `python/train_arena.py` (2v2 / 3v3 PPO self-play), in the spirit of OpenAI Five. The feed-forward
policy decides from the current observation alone; the `mem.*` features hand it some memory (last sightings, the
cooldown tracker, health deltas). The recurrent policy can also learn what to remember from one decision to the next.

Everything that is not about recurrence is imported from `train_arena.py`: the arena sims, the action order, the comps
and the `--teams` pool, the play and pair statistics, the PFSP league and opponent slots, checkpoint saving, and the
`progress.csv` / `play.jsonl` columns. So the dashboard shows an LSTM run like any arena run. `train_arena.py` itself is
unchanged. The flags are `train_arena.py`'s (keep them in sync), plus:

| Flag | Default | Meaning |
|---|---|---|
| `--lstm-hidden` | `--hidden` | LSTM units |
| `--bptt` | 16 | steps per training sequence; `--rollout` (64) must be a multiple |
| `--no-lstm-skip` | off | the heads read the LSTM output only (default: LSTM output and torso output) |
| `--init-from PATH` | none | start a fresh run from a checkpoint (see below) |
| `--record-sampled` | off | also record sampled replays (`..._policy_sampled`, `..._bots_sampled`) |
| `--max-s` | 180 | the arena time limit in seconds (training, eval and recorded matches) |

`--hidden` defaults to 1024 here, the width of the live arena runs; `train_arena.py` defaults to 512.

## Network

```
observation (2,526 features at ABI 9, 2,844 at ABI 10)
  torso, as ArenaPolicy: Linear 1024 + LayerNorm + ReLU, Linear 1024 + LayerNorm + ReLU, Linear 1024 + ReLU
  LSTM, one layer, 1024 units (--lstm-hidden); one (h, c) state per unit
  z = [LSTM output, torso output]   (2,048 wide; with --no-lstm-skip the LSTM output alone)
  heads, as ArenaPolicy, on z:
    target slot: per class, over the 6 slots of the unit's frame, masked by entry 0 of each mask row
    ability: per class; input z + the slot's embedding + the class of the unit in that slot (tg_emb, tg_cls);
             masked by the chosen slot's row, plus STOP while casting
    move, face: input z + slot embedding + ability embedding (ab_emb); a cast-time spell is cast standing
    value: per class
```

- **Parameters:** 15.5 M at ABI 9 (the LSTM is 8.4 M of them) and 15.9 M at ABI 10, against 5.9 M / 6.3 M for the
  feed-forward policy. With `--lstm-hidden 512` it is 9.7 M.
- **Heads:** the head code is a copy of `ArenaPolicy.act` after its torso: the target masking, the slot class, the
  ability mask, STOP and the stop-to-cast table (the `stop_cast` and `slot_cls_idx` buffers).
  `test_the_masked_heads_match_train_arena` grafts an `ArenaPolicy` into the LSTM policy and checks that both give the
  same actions, log-probs, entropies and values on real masks. That test also fails, with a message, when
  `ArenaPolicy` gains parameters: port such a change here.
- **Classes:** nothing assumes three. Class counts come from `R.n_classes`, the slot classes from the observation names
  (`train_arena.slot_class_indices`).

### The skip connection (on by default)

The heads read the LSTM output and the torso output side by side. The choice:

- **The same features as before.** The heads keep exactly the features the feed-forward policy has. The recurrent part
  adds to them; the policy does not have to relearn everything through the LSTM's gates first.
- **A direct gradient path.** The heads' gradient reaches the torso without passing through the gates.
- **A warm start.** `--init-from` can graft a trained feed-forward policy with zero weights on the LSTM half (below).
- **The cost is small:** about 1 ms of a 67 ms minibatch, since only the heads' first layers get wider.

`--no-lstm-skip` gives the plain layout (LSTM output only).

### The LSTM cell

- **Why not `nn.LSTM`:** it is a small cell of its own (gate order i, f, g, o). The state must be zeroed in the middle
  of a training sequence where an episode starts, and cuDNN's LSTM cannot do that in one call.
- **The loop:** the input projection of a whole chunk is one matmul, then a loop over its 16 steps.
- **Precision:** the state (h, c) and the gate arithmetic stay fp32. Under `--amp bf16` only the two matmuls run in
  bf16.
- **Init:** forget-gate bias 1, orthogonal recurrent weights, input weights as `nn.LSTM`.
- **Speed:** cell variants with fused gates, `addmm` and `addcmul`, or TorchScript, were not faster. The update is
  bound by matmul FLOPs (below).

## Recurrence in training

- **State:** one (h, c) per agent (env x unit), zero at the start of an episode.
  - The engine resets an env when it is done, so right after each step the state of every unit of a done env is
    zeroed.
  - Dead units keep their slot and a state until the match ends, as in `train_arena.py`. Their steps carry the team
    reward (value loss) but not the policy loss.
- **Rollout:** 64 steps, cut into 4 chunks of `--bptt` 16. The trainer stores:
  - the state at the start of each chunk;
  - a flag for each step whose observation starts an episode.
- **PPO:**
  - The training sequences are (chunk, learner agent) pairs.
  - A minibatch is a random set of whole sequences. `--minibatches` splits the sequences, so a minibatch holds as many
    rows as `train_arena.py`'s.
  - Each sequence is run again through the torso and the LSTM with the current weights, from its stored start state.
    The state is zeroed where an episode starts inside the chunk.
  - Losses, clipping, advantage normalisation (over the rows of living units) and the logged statistics are
    `train_arena.py`'s.
  - GAE is unchanged (gamma 1, lambda 0.95), with the values the rollout computed. The bootstrap value after the last
    step uses the live state.
- **The replay check:** the first minibatch of every iteration still has the rollout's weights, so it must give back
  the rollout's log-probs. The console prints the largest difference over the minibatch as `replay`:
  - **fp32:** about 1e-6 to 1e-5.
  - **bf16:** matmul rounding that depends on the batch shape adds noise. That is about 1e-3 for a fresh policy and
    0.05–0.1 for a trained, sharp one (arena4-level). The feed-forward policy has the same noise: 3e-2 against 2e-2
    for the grafted LSTM on the same weights and rows. The same trained policy in fp32 stays at 1e-5.
  - **A broken replay** (a wrong start state, misplaced episode starts) gives errors of order 1 on a trained policy.
    Anything above about 0.5 is worth a look.
  - The tests check the replay end to end in fp32 with `--lr 0`.
- **No burn-in:** states are not refreshed after an update. The stored start states come from the rollout of the same
  iteration. They match the weights for the first minibatch and lag by at most that iteration's updates after it. The
  states carried from one rollout into the next were computed by the previous weights, as in other recurrent PPO
  implementations.
- **Truncated BPTT:** the state carries a whole match, but gradients flow back 16 steps (1.6 s). The LSTM learns to
  keep information over longer times only through what the stored states already hold. Long-term facts (enemy
  cooldowns, last sightings) stay in the `mem.*` features.
  - `--bptt 32` is possible.
  - `--bptt 64` doubles the update time: 137 ms against 67 ms per minibatch, because the 64-step loop runs on small
    batches.

## Opponents, evaluation, replays

- **Pool opponents** (`RecurrentOpponentSlots`, a subclass of `duelgym.league.OpponentSlots`) work as before:
  - env e of the pool keeps slot e % k;
  - an episode only counts for the league if its slot kept one opponent the whole time.
- **Opponent states:** each slot's model keeps the states of the agents it drives. They are zeroed when their env is
  done, and all of a slot's states are zeroed when the slot loads another snapshot. All slots run in one `vmap` call
  over the stacked weights, as `StackedActors` does; on failure they fall back to one call per model.
- **League milestones** (`LSTMLeague`): the league only takes milestones of the same architecture. A feed-forward
  checkpoint, or another LSTM size, in the same folder is skipped. The architecture is `arch`, obs size, classes,
  `hidden`, `lstm_hidden` and skip.
- **Evaluation** against the bots and **recorded replays** carry the state through each match:
  - Replays are greedy, named as `train_arena.py`'s.
  - With `--record-sampled`, sampled replays are recorded as well. The dashboard lists them under "iteration ?" until
    its `_ROLLOUT_ARENA` pattern in `tools/dashboard.py` accepts the `_sampled` suffix.

## Checkpoints and logs

- **Files:** the same as `train_arena.py`: `run.json`, `progress.csv` (same columns), `play.jsonl`, `ckpt_latest.pt`
  (policy, optimizer, pool, league state) and the `ckpt_itNNNNN.pt` milestones the league loads.
- **Config:** it adds `arch: "lstm"`, `lstm_hidden`, `bptt`, `lstm_skip`, `n_params`, `max_s`.
- **States** are not saved: a resume starts from zero states.
- **`--resume`:**
  - It refuses a checkpoint of another network.
  - It drops the `progress.csv` rows and `play.jsonl` lines written after the checkpoint's iteration. They are trained
    again, not duplicated.
- **`--init-from PATH`** (fresh runs only; the optimizer and the league start fresh):
  - **From a `train_arena.py` checkpoint:** it needs the same observation layout and `--hidden`. The checkpoint is
    grafted: torso, embeddings, heads and values are copied, and the heads' weights on the LSTM half start at zero.
    The policy then acts exactly as the feed-forward one until training gives the memory a say (OpenAI Five's
    "surgery", in spirit).
  - **From a `train_arena_lstm.py` checkpoint of the same network:** it is loaded as is.
  - **Learning rate:** take `--lr` and `--ent` from the feed-forward run's last `train/lr` and `train/ent_coef`
    (`progress.csv`), not the fresh-run 3e-4 / 0.01. A trained policy with a fresh Adam over 2.6x the parameters takes
    big steps at 3e-4: KL 0.02–0.04 and clip fraction ~0.23, against 0.008 / 0.10 in the feed-forward run. At the
    feed-forward run's 1.4e-4 the KL is 0.008–0.012.
  - **Checked on arena4:** iteration 4650 (3v3, 0.98 against the bots) was grafted and trained at its own settings; see
    "Measured" below.
- **Head to head:** `tools/h2h_arena.py A B` loads either kind and plays A against B on both sides of every comp pair
  (sampled, or `--greedy`), with each LSTM's states carried through the match.
- **Tools that only know the feed-forward policy:** `tools/eval_arena.py`, `ladder.py`, `migrate_ckpt.py`,
  `migrate_class.py` and `profile_train.py` do not load LSTM checkpoints. For scripts, `train_arena_lstm.py` offers:
  - `load_policy(path)`;
  - `evaluate_vs_bots(...)`;
  - `record_matches(...)`.

## How it differs from OpenAI Five

| | OpenAI Five (2019, as published) | here |
|---|---|---|
| core | one 4,096-unit LSTM layer, ~159 M parameters | one 1,024-unit LSTM layer, ~16 M parameters |
| input | about 16,000 values, per-unit embeddings and pooling | a flat 2.5k–2.8k vector in a fixed frame (6 target slots) |
| target choice | attention of the LSTM output over unit embeddings | a fixed 6-slot head, plus slot and class embeddings |
| heads read | the LSTM output | LSTM output and torso output (skip connection; optional) |
| units | five heroes, one replica each with its own state | 4 or 6 units, one state each, one shared network |
| training | asynchronous: rollout workers lag the optimizer; short (16-step) training samples | synchronous PPO, 3 epochs per rollout; 16-step chunks |
| discount | a horizon of minutes | gamma 1 (a 180 s match; the losing side must not want to stall) |
| reward | individual and team reward blended ("team spirit") | the team's reward |
| opponents | 80 % latest policy, 20 % past versions by quality score | self-play, PFSP league of milestones and snapshots, scripted bots |
| changes | "surgery" to keep training through game and network changes | `--init-from` grafts a feed-forward run; migrating an LSTM checkpoint across observation changes is not written yet |

## Measured

Measured on 2026-10-10:
- **Machine:** RTX 5090 (alone), engine `--threads 8`, `OMP_NUM_THREADS=2`.
- **Settings:** arena4's live settings, `--hidden 1024 --rollout 64 --minibatches 8 --epochs 3 --amp bf16 --league
  --pool-frac 0.35 --bot-frac 0.05`.
- **Throughput:** decisions per second over iterations 2–4. Iteration 1 carries the first evaluation and the warm-up.
- **Memory:** `torch.cuda.max_memory_allocated` / `max_memory_reserved` over the whole run.

| run | trainer | s / iteration | decisions / s | GPU peak alloc / reserved |
|---|---|---|---|---|
| 3v3 mirror, 1536 envs (ABI 9) | train_arena (FF) | 1.33 | 443k | 6.1 / 6.5 GB |
| 3v3 mirror, 1536 envs (ABI 9) | LSTM | 2.64 (rollout 0.9, update 1.7) | 223k | 8.8 / 10.2 GB |
| 2v2 `--teams` (3 comps), 2048 envs (ABI 9) | train_arena (FF) | 1.19 | 439k | 5.4 / 5.6 GB |
| 2v2 `--teams` (3 comps), 2048 envs (ABI 9) | LSTM | 2.34 (0.8, 1.5) | 224k | 7.9 / 9.1 GB |
| 3v3 RMP, 1536 envs (ABI 10) | LSTM | 2.72 (1.0, 1.7) | 217k | 9.3 / 10.6 GB |
| 2v2 six comps, 2048 envs (ABI 10) | LSTM | 2.43 (0.9, 1.5) | 216k | 8.3 / 9.5 GB |

CPU only (3v3 mirror, 128 envs, `--hidden 256`, 8 threads): feed-forward 35.1k decisions/s, LSTM 17.2k decisions/s
(rollout 0.7 s, update 2.2 s per iteration).

- **Where the time goes:** the update. One minibatch (16 x 3,700 rows, forward and backward, bf16) takes:

  | policy | ms |
  |---|---|
  | feed-forward | 19 |
  | LSTM 1024 | 67 |
  | LSTM 512 | 42 |
  | LSTM 1024 without skip | 66 |

  That is about 80 TFLOPS. The LSTM layer and the wider heads make 2.6x the matmul work per row, and the step loop adds
  the rest. The rollout costs about the same: 0.9 s, against an estimated 0.85 s for the feed-forward run (1.33 s minus
  its update).
- **Memory:** a 24 GB card has room. One run peaks at about 9–11 GB reserved. Two LSTM runs (3v3 and 2v2) on one 24 GB
  card would reserve about 20–21 GB, which is tight. For that, set `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`
  and give one of them `--minibatches 16`, which halves the update's activations.
- **On an RTX 4090:** not measured. Expect the update to take about 1.3–1.5x as long as on the 5090, so roughly 3–3.5 s
  per iteration, or 170–200k decisions/s for 3v3 at 1536 envs.
- **Grafted from arena4** (3v3 mirror, ABI 9, iteration 4650; its own eval against the bots is 0.98), 1536 envs and
  its live settings, against the bots:

  | lr, entropy coefficient | eval after 1 iteration | later | KL |
  |---|---|---|---|
  | 3e-4, 0.01 (30 iterations) | 0.934 | 0.996 at 10, 0.984–0.988 at 20–30 | 0.02–0.04, clip ~0.23 |
  | 1.43e-4, 0.0045 (12 iterations; the feed-forward run's current values) | 0.957 | 0.969 at 6, 0.988 at 12 | 0.008–0.012 |

  The memory starts with zero weight and the policy keeps the feed-forward level. The same graft in fp32 for 6
  iterations: replay 1e-5, 4.8 s per iteration, 13.3 / 15.8 GB.

## Compared with the feed-forward runs (2026-10-10)

### Setup

- **The runs:** `arena3l` (2v2, six pairs) and `arena4l` (3v3 RMP) on their own RTX 4090 box. Since 2026-10-09 23:30Z
  they were warm-started from the migrated feed-forward checkpoints, `arena3`@5600 and `arena4`@5350.
- **The feed-forward runs** kept training on the main box (a 4090 shared with `duel5`).
- **The measure:** `tools/h2h_arena.py`, sampled actions, both sides of every comp pair (2v2: 36 ordered pairs x 2 sides x
  32 matches = 2,304 matches; 3v3: 512 matches).
- **Check:** a checkpoint against a copy of itself scores 0.524 (0.495–0.553).
- **Scores:** the LSTM's, with the 95% interval; 0.5 = equal strength.

### Results after about 3.3 h

| | 2v2 | 3v3 |
|---|---|---|
| iterations since the warm start (LSTM / FF) | 1,350 / 1,850 | 1,400 / 1,850 |
| LSTM vs FF, equal wall-clock | 0.484 (0.464–0.505) | 0.403 (0.362–0.446) |
| LSTM vs FF at equal iterations (FF milestone 7000 / 6750) | 0.550 (0.530–0.571) | 0.467 (0.424–0.510) |
| LSTM vs the start (FF 5500 / 5250, fresh priest heads) | 0.768 | 0.988 |
| FF vs the start | 0.798 | 0.992 |

- **Per iteration:** the LSTM learns a little more in 2v2 and about the same in 3v3.
- **Per hour:** it runs at about 70% of the iterations, so it is even in 2v2 and behind in 3v3.

### The 3v3 warm start from 2v2 (2026-10-10 03:20Z)

The 2v2 networks, never trained on 3v3, beat their 3v3 siblings at 3v3:

| matchup | 2v2 network wins |
|---|---|
| `arena3`@7450 vs `arena4`@7200 | 79% sampled, 90% greedy |
| `arena3l`@1350 vs `arena4l`@1400 | 97% |
| `arena3`@8000 vs `arena4`@7750 | 81% |
| `arena3l`@1700 vs `arena4l`@1750 | 89% |

- **What the 3v3 runs had learned:** both teams killed the priest in about 26 s. Two damage dealers and their pets
  trained it. Its policy had started fresh, and it spammed Renew and burned Pain Suppression and Power Infusion in the
  countdown, where the gate rule removes them (Inner Focus, which waits for the next spell, stays).
- **The 2v2 runs' priest heals:** Flash Heal and Penance. In 3v3 self-play with the 2v2 network, the priests survive
  and the rogues die first.
- **Against the scripted 3v3 bots** the order is reversed: the 3v3 network won 0.23 greedy at 7200 and 0.59 by 7775,
  the 2v2 network 0.05.
- **The change:** both 3v3 runs restarted from their 2v2 siblings with `tools/launch_warm3v3.sh`:
  - `arena5` (FF) from `arena3`@8000;
  - `arena5l` (LSTM) from `arena3l`@1750;
  - both on tonight's graft schedule (lr 1.4e-4 -> 1e-4, entropy 0.0045 -> 0.003 over 1,300 iterations).
- **The old runs:** `arena4` (to 7750) and `arena4l` (to 1800) are stopped, not deleted. `--resume` continues them.

**After one hour (04:15Z)**, 3v3 RMP, sampled, 512 matches each:

| A vs B | A's score |
|---|---|
| `arena5`@500 vs its start `arena3`@8000 | 0.918 |
| `arena5`@500 vs the old `arena4`@7750 | 0.614 (0.571–0.655) |
| `arena5l`@350 vs its start `arena3l`@1700 | 0.951 |
| `arena5l`@350 vs the old `arena4l`@1750 | 0.866 |
| `arena5l`@350 vs `arena5`@500 (LSTM vs FF, equal wall-clock) | 0.885 |
| the starts: `arena3l`@1700 vs `arena3`@8000 at 3v3 | 0.811 |

- **The LSTM pipeline is far ahead at 3v3:** 2v2 training, then 3v3. Most of its lead was already in the 2v2 networks.
  Even in 2v2 itself, the LSTM network plays 3v3 better.
- **The bot evaluation can mislead here:** both new runs fell to about 0.01 against the scripted 3v3 bots.
- **Rogue stealth time** while teammates fight rose to 36% (FF) and 55% (LSTM) in the first hour.

**After two hours (05:25Z):**

| A vs B | A's score |
|---|---|
| `arena5`@1100 vs `arena4`@7750 | 0.694 (0.653–0.733) |
| `arena5l`@800 vs `arena4l`@1750 | 0.814 (0.778–0.846) |
| `arena5l`@800 vs `arena5`@1100 | 0.662 (0.620–0.702) |

| run | wins vs the scripted 3v3 bots, sampled |
|---|---|
| `arena5` (0 wins, 39% losses, 61% timeouts) | 0% |
| `arena4` | 63% |
| `arena5l` | 1% |
| `arena4l` | 13% |

Against the bots, the new runs' priest and mage die first. Their rogue then stays in stealth until the time limit,
although a timeout (−1.25) pays less than a loss (−1).

## Launch

On the box, from the repository root. These lines are for ABI 10, with Rogue/Mage/Priest. When this was written,
`BOT_PRIEST` still played as the random bot (until the scripted priest of Phase 2b), so priest comps were evaluated
against a random priest.

```bash
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
COMMON="--device cuda --amp bf16 --steps 5e10 --hidden 1024 --lstm-hidden 1024 --bptt 16 --rollout 64 \
  --league --league-slots 4 --opp-every 10 --league-from 1000 --pool-frac 0.35 --bot-frac 0.05 \
  --damp --win-hp 0 --win-fast 0.5 --rand-cd 0.15 --rand-stat 0.1 \
  --ent 0.01 --ent-final 0.003 --lr 3e-4 --lr-final 1e-4 --anneal-iters 6000"
# 3v3 Rogue/Mage/Priest mirror
setsid nohup python3 -u python/train_arena_lstm.py --run arena4l --comps rogue+mage+priest:rogue+mage+priest \
  --envs 1536 --threads 16 $COMMON > runs/arena4l.log 2>&1 < /dev/null &
# 2v2, all six mixed comps, every comp against every comp
setsid nohup python3 -u python/train_arena_lstm.py --run arena3l \
  --teams rogue+mage,mage+priest,warrior+priest,rogue+priest,warrior+mage,warrior+rogue \
  --envs 2048 --threads 16 $COMMON > runs/arena3l.log 2>&1 < /dev/null &
```

- **One run per box:** give it `--threads` = vCPUs minus 2–4.
- **Two runs on one box:** split the threads, as `tools/launch_abi9.sh` does.
- **Resume:** add `--resume`, with the same network flags.
- **Warm start** from a feed-forward run of the same observation layout and `--hidden` (for ABI 10, a checkpoint
  migrated or trained at ABI 10). The lr and entropy coefficient are the feed-forward run's last `train/lr` and
  `train/ent_coef`; the anneal continues from there:

  ```bash
  setsid nohup python3 -u python/train_arena_lstm.py --run arena4l --init-from runs/arena4/ckpt_latest.pt \
    --comps rogue+mage+priest:rogue+mage+priest --envs 1536 --threads 16 \
    --device cuda --amp bf16 --steps 5e10 --hidden 1024 --lstm-hidden 1024 --bptt 16 --rollout 64 \
    --league --league-slots 4 --opp-every 10 --league-from 1000 --pool-frac 0.35 --bot-frac 0.05 \
    --damp --win-hp 0 --win-fast 0.5 --rand-cd 0.15 --rand-stat 0.1 \
    --ent 0.0045 --ent-final 0.003 --lr 1.4e-4 --lr-final 1e-4 --anneal-iters 1300 \
    > runs/arena4l.log 2>&1 < /dev/null &
  ```

  The league of a warm-started run still starts from its own snapshots: its first opponent is the grafted policy
  itself.

### What a launcher should know

- **The league starts empty.**
  - There are no milestones before `--league-from` (1000). The first `ckpt_itNNNNN.pt` it uses is `ckpt_it01000.pt`
    (milestones every `--ckpt-keep-every` 250).
  - Until then the league slots draw from the recent snapshots. Up to iteration 50 (`--pool-every`) the only one is the
    initial policy (`recent_it00000`), so the pool envs play a random opponent at first.
  - `league/*` columns appear once results come in.
- **The first iteration is slow:** 11–20 s against 2.4–2.7 s later on the 5090. It holds CUDA warm-up, the first
  evaluation (`--eval-envs` 256 matches to the end) and, with `--record-every`, the first replays. Evaluations then
  come every 25 iterations and add 5–6 s each.
- **About half the speed:** an LSTM run makes about half the decisions per hour of a feed-forward one on the same GPU.
  The per-iteration schedules (`--anneal-iters`, `--league-from`, `--ckpt-keep-every`) are in iterations, so they take
  about twice as long in wall-clock time.
- **The `replay` value** on the console with bf16: about 1e-3 for a fresh policy, up to about 0.1 for a trained one.
- **The time limit:** `--max-s` changes the time limit for training, evaluation and replays alike. The engine's
  timeout, its `time_left` observation and the `--win-fast` bonus follow it.
- **No mixing with feed-forward runs:** an LSTM checkpoint cannot be resumed by `train_arena.py`, and the reverse. Keep
  LSTM runs in their own run folders.
