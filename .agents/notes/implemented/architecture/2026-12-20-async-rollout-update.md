# Agent Note: Overlap the rollout with the PPO update (one iteration of policy lag)

Status: implemented

## Problem

The upstream loop alternates: collect a rollout (CPU env threads, one small GPU forward pass per decision), then run
the PPO update (GPU). Each phase leaves the other resource idle. On the training machine, the duel at 8192 envs in bf16 took
a median 2.45 s per iteration. The rollout took 1.08 s (env 0.58 s, forward 0.48 s), and the update took 1.38 s.
The GPU was busy 78% of the time.

## Decision

`rollout=async` (`configs/rollout/async.yaml`; `trainkit/loop.py` `Updater` and `drive`):

- The update of iteration k runs in one worker thread on a side CUDA stream at the lowest priority. Meanwhile the
  main thread collects rollout k+1 into a second buffer set. ctypes releases the GIL during `duel_step`, so the env
  threads and the update thread run at the same time.
- **The overlapped rollout runs on the highest-priority CUDA stream** (`rollout.priority_stream`). Its forward
  passes are small and latency bound. Without the priority they queue behind the update's kernels and the rollout
  doubles in length.
- After the join, the actor copy gets the new weights. So rollout k+1 is sampled by theta_{k-1} and trained from
  theta_k: **one iteration of policy lag**. PPO's ratio uses the stored behaviour log-probs, so the lag shows as a
  larger ratio spread in the first epoch, not as a bias. The lag is in the config (`rollout.policy_lag: 1`, logged
  with the full config) and in every progress row (`time/policy_lag`: 0 for the first iteration of a process, 1
  after).
- Stream safety: the side stream waits on the current stream at start, and the current stream waits on the side
  stream at join. Each rollout ends with a host sync of its stream, and the high-priority stream waits on the
  current stream (the weight copy) before it starts.
- `rollout=sync` (the default) is the upstream loop, bit for bit.

Measured on the training machine (Ryzen 7 5800X, RTX 3070 8 GB), bf16, seed 1, 14 iterations. The table gives the median of
iterations 3 to 13, from the `time/*` columns. The only other load was a background service at about 20% of one
core.

| run | iter s | rollout s | update s | decisions/s | GPU busy | peak VRAM |
|---|---|---|---|---|---|---|
| duel 8192, upstream trainer | 2.49 | | | 421k | 74% | 5.3 GB |
| duel 8192, `sim=upstream` sync | 2.45 | 1.08 | 1.38 | 428k | 78% | 5.0 GB |
| duel 8192, `sim=upstream` async | 1.64 | 1.61 | 1.64 | 639k | 76% | 7.7 GB |
| duel 8192, async, no priority stream | 2.15 | 2.15 | 1.49 | 489k | 83% | 7.6 GB |
| duel 8192, `sim=hz20` sync | 2.42 | 1.04 | 1.38 | 434k | 77% | 5.0 GB |
| duel 8192, `sim=hz20` async | 1.64 | 1.51 | 1.64 | 638k | 99% | 7.4 GB |
| 2v2 768, `sim=upstream` sync | 0.92 | 0.56 | 0.36 | 213k | 64% | 2.2 GB |
| 2v2 768, `sim=upstream` async | 0.67 | 0.67 | 0.41 | 295k | 74% | 3.6 GB |
| 2v2 768, async, no priority stream | 0.74 | 0.74 | 0.39 | 267k | 72% | 3.5 GB |
| 2v2 768, `sim=hz20` sync | 0.91 | 0.55 | 0.36 | 217k | 60% | 2.2 GB |
| 2v2 768, `sim=hz20` async | 0.65 | 0.65 | 0.41 | 301k | 61% | 3.6 GB |

Async gives 1.49x the decisions per second on the duel and 1.39x on the 2v2. In the async rows the iteration time
equals the longer of the two phases. The 2v2 is rollout bound, and the duel at 20 Hz keeps the GPU 99% busy.

## Alternatives considered

- **Double-buffered envs** (two env halves, one steps while the other's actions are computed). This hides only the
  env time (about 0.6 s of 2.45 s), keeps the update serial, and is exact on-policy. Rejected for now: it saves less
  than half of what async saves, and it needs engine-side splitting.
- **Env groups with a pipelined forward pass** inside the rollout. Same limit: the update stays serial. Not built.
- **Async without stream priorities.** Built first. The forward passes queued behind the update kernels, and the
  rollout grew from 1.08 s to 2.15 s (see the table). The priority stream fixes this.
- **Separate processes** (actor process plus learner process, weights over shared memory). This removes all GIL
  contention, but it doubles the CUDA context memory on an 8 GB card and needs weight transport. Rejected while the
  threaded version reaches the phase bound.

## Consequences

- Async needs a second set of rollout buffers. The duel at 8192 envs peaks at 7.7 GB of the 3070's 8 GB, so more
  envs or a longer rollout need fewer envs or sync mode.
- The first epoch's clip fraction and approximate KL are higher under async (KL about 0.004 to 0.008 against 0.002
  sync in these runs), as the lag predicts.
- **Async learns worse per wall-clock hour than sync under plain PPO,** so `rollout=sync` stays the default. On the
  vanilla duel at 20 Hz, async ran 1.40x the decisions, but its eval win rate was below the sync seed band at 13 of
  15 wall-clock points, and below it per decision too. Record:
  [Async rollout wall-clock learning](../../../../lab/experiments/refuted/2026-12-20-async-rollout-wall-clock.md).
  The proposed fix is decoupled-clip PPO (clip against the proximal policy, correct the lag with an importance
  weight). It is not built.
- The LSTM trainer's `train/replay_err` checks that the first minibatch replays the rollout's log-probs. It is near 0
  only in sync mode. Under async it measures the lag.
- The last iteration of a run has no rollout to overlap, so it runs at the update's own length.
- `tests/python/test_trainkit.py::test_the_schedule_and_its_policy_lag` pins which weights sample each rollout in
  both modes. A tiny async run of every trainer is also in the tests.
