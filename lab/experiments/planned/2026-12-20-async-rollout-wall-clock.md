# Experiment: Async rollout wall-clock learning

Status: planned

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

## Related

- [Async rollout note](../../../.agents/notes/implemented/architecture/2026-12-20-async-rollout-update.md)
- [Hydra and wandb trainers note](../../../.agents/notes/implemented/process/2026-12-20-hydra-wandb-trainers.md)
- [Upstream baseline spike](../../spikes/2026-12-20-upstream-sim-baseline/README.md)
