# Experiment: Async rollout wall-clock learning

Status: refuted

Date proposed: 2026-12-20
Algorithm: none. The method is in [the async rollout note](../../../.agents/notes/implemented/architecture/2026-12-20-async-rollout-update.md).
Owner: Claude (orchestrator session), for Wolfe

## Question

The async rollout (`rollout=async`) runs 1.39x to 1.49x more decisions per second than sync. It does this by training on data that is one policy version old. Does the speed gain survive that lag? In other words, does an async run learn faster per wall-clock hour than a sync run? The answer decides the default `rollout` config for every vanilla training run.

## Hypothesis

I think async learns faster per wall-clock hour, because the one-iteration lag is small next to PPO's clip range, and the importance ratio already corrects for it. The approx KL under async ran 0.02 to 0.07 by iteration 20 to 30, against about 0.002 in short sync runs. Part of that rise may be the lag, so per decision, async may learn a little worse than sync.

## Predictions

Main prediction (only this one answers the Question):

- The curve of eval win rate vs scripted bots against wall-clock time lies above the sync curve for most of the run. "Above" means outside the spread between the two sync seeds at the same wall-clock time.

Other predictions (at most two):

- Against decisions seen (not wall-clock), the async curve is the same as sync (inside the sync seed spread) or below it. It is never above it.
- Approx KL is higher under async than under sync at matched iterations, in both seeds.

If supported, we do: set `rollout=async` as the default in `configs/train/duel.yaml` and `arena.yaml`, and record the change in the async note.

If not supported, we do: keep `rollout=sync` as the default. Then test async with a lower LR or a tighter clip as a new planned experiment, because the speed is still worth having.

Gates (the run is broken if one fails; gates are not predictions):

- Finite loss in every iteration of every run.
- Peak VRAM under 8 GB (3070).
- No other GPU job on the 3070 during the runs, and no other agent building or testing there. Wall-clock is the measure, so contention would break it.
- Each run logs its full resolved config to wandb.

## Method

The change under test (from the async note):

```
sync:   for k: batch_k = rollout(theta_k); theta_{k+1} = ppo_update(theta_k, batch_k)
async:  for k: in parallel {
            worker thread, low-priority stream:  theta_{k+1} = ppo_update(theta_k, batch_k)
            main thread, high-priority stream:   batch_{k+1} = rollout(theta_k)      # one version stale
        }
        PPO ratio = pi_theta(a|s) / mu(a|s), with mu = the stored behaviour log-probs of theta_k
```

Protocol:

- **Rules:** the vanilla 1.12.1 duel ruleset, once the port lands (`sim.ruleset=vanilla1121`), with Shadow Priest vs Arms Warrior and `sim=hz20`. If the port is not ready, run on `wotlk335` and say so in an amendment.
- **Arms**, 2 seeds each (seed 1, seed 2), run one after another, never two at once on the GPU:
  - Sync rollout control (`rollout=sync`)
  - Async rollout (`rollout=async`)
- **Equal budgets:** each run gets the same wall-clock budget, 30 minutes from the first iteration. Everything else is the same config.
- **Metric:** eval win rate vs the scripted bots (`eval/win_vs_bots`), logged against both wall-clock seconds and total decisions. Also approx KL and clip fraction.
- **Spread:** the noise band is the gap between the two sync seeds at each wall-clock point. If that band is wider than the gap between the arms, the verdict is can't tell, and the next test adds seeds.
- **Artifacts:** wandb group `async-wall-clock`. Curves and a summary table go in `results/2026-12-20-async-rollout-wall-clock/`.

## Results

Runs: wandb group `async-wall-clock`, `sync s1` = `4c9sus1k`, `sync s2` = `4hi079y5`, `async s1` = `uhr7g6cp`,
`async s2` = `gxxkkj0f`. All four ran on the training machine on 2026-12-20, one after another, from commit `f3f1227`
(vanilla ABI 17, the old warrior bot). Artifacts in [results/2026-12-20-async-rollout-wall-clock/](../results/2026-12-20-async-rollout-wall-clock/):
`curves.json` (every eval and train row: minutes, decisions, win rate, KL, clip fraction) and `curves.png`.

![curves](../results/2026-12-20-async-rollout-wall-clock/curves.png)

Gates:

- Finite loss in every iteration of all four runs.
- No GPU compute process before any arm (`gpu_before_*.txt` empty), and sync throughput matched the earlier
  idle-machine measure (436k and 440k decisions/s against 434k in the async note). No contention.
- Full resolved config in each wandb run.
- Peak VRAM is not logged per run. No run ran out of memory. The async note measured 7.4 GB for this config.

Throughput: sync 436k and 440k decisions/s, async 609k and 614k (1.40x). In 30 minutes, sync saw 0.79 B decisions
and async saw 1.08 to 1.10 B.

Eval win rate vs the scripted bots (`eval/win_vs_bots`), latest eval at each wall-clock point:

| min | sync s1 | sync s2 | async s1 | async s2 | async mean vs sync band |
|---|---|---|---|---|---|
| 2 | 0.435 | 0.148 | 0.322 | 0.348 | inside |
| 6 | 0.560 | 0.402 | 0.301 | 0.266 | below |
| 10 | 0.588 | 0.560 | 0.402 | 0.352 | below |
| 14 | 0.623 | 0.592 | 0.400 | 0.367 | below |
| 18 | 0.641 | 0.627 | 0.465 | 0.188 | below |
| 22 | 0.642 | 0.600 | 0.445 | 0.144 | below |
| 26 | 0.648 | 0.584 | 0.551 | 0.248 | below |
| 30 | 0.613 | 0.547 | 0.525 | 0.576 | inside |

On the full 2-minute grid (15 points), the async mean is below the sync band at 13 points, inside it at 2, and above
it at none. Sync reaches its plateau (about 0.6) by minute 7. Async reaches the same level only at minutes 24 to 30.
Async seed 2 also falls from 0.37 to 0.12 between minutes 14 and 20 and recovers later. No sync run shows a fall
like that.

Against decisions seen (grid of 50 M, up to 750 M), the async mean is inside the sync band at 50 M and below it at
every later point.

Approx KL, median per iteration window:

| iterations | sync s1 | sync s2 | async s1 | async s2 |
|---|---|---|---|---|
| 1-49 | 0.0018 | 0.0017 | 0.0080 | 0.0140 |
| 50-199 | 0.0020 | 0.0024 | 0.0069 | 0.0066 |
| 200-499 | 0.0022 | 0.0022 | 0.0039 | 0.0039 |
| 500-749 | 0.0024 | 0.0021 | 0.0028 | 0.0044 |

Clip fraction in iterations 1-49 is 0.084 and 0.107 under async against 0.005 and 0.006 under sync. The async KL
has single-iteration spikes up to 0.1. The sync KL never goes above about 0.004.

I read `trainkit/loop.py` `drive` to rule out a weight race: the rollout uses a separate actor copy, and the actor
gets the learner's weights only after the join. The loss is from the stale data, not from a bug.

## Verdict

Main prediction: **not supported.** The async curve is below the sync seed band for most of the run, not above it.

Other predictions, for the record: per decision, async is below sync (the prediction allowed "same or below"), and
the approx KL is higher under async in both seeds at every window.

Action, as stated before the run: `rollout=sync` stays the default in `configs/train/duel.yaml` and `arena.yaml`.

## Updated hypothesis

The 1.40x speed is real, but the policy lag costs more than 1.40x in learning per decision. Under plain PPO, update
k starts at theta_k with data from theta_{k-1}. So the ratio is already away from 1 before the first gradient step,
and the clip range is centred on the wrong policy: about 10x more samples are clipped in the first 50 iterations,
and the update makes less progress per batch. The KL spikes say the trust region is also less stable.

Before the run I named "async with a lower LR or a tighter clip" as the next test. I now think that test is the
wrong shape. A lower LR or a tighter clip makes each update smaller. That cuts learning per decision, and learning
per decision is what async lost. The better test fixes the cause: **decoupled-clip PPO** (Hilton et al. 2021, "Batch
size-invariance for policy optimization"). It clips the ratio against the proximal policy theta_k (one extra forward
pass of the learner over the batch at the start of the update) and corrects the theta_{k-1} -> theta_k gap with a
clamped importance weight. With lag 0 it is the same as plain PPO, so sync is unchanged. Next planned experiment:
"Decoupled clip for async", the same protocol as this one with a third arm `rollout=async ppo.decoupled=true`.

- [Async rollout note](../../../.agents/notes/implemented/architecture/2026-12-20-async-rollout-update.md)
- [Hydra and wandb trainers note](../../../.agents/notes/implemented/process/2026-12-20-hydra-wandb-trainers.md)
- [Upstream baseline spike](../../spikes/2026-12-20-upstream-sim-baseline/README.md)
