# Agent Note: Decision-rate-independent timing (20 Hz default)

Status: implemented

## Problem

Upstream RL_WoW_Arena decides every 100 ms (50 ms ticks, frame skip 2). The deploy target, a stock CMaNGOS world
server, updates every 50 ms and cannot go lower, so the policy decides once per server update: 20 Hz, a decision every
50 ms tick. The engine's game timers are already in ms and count down by `tick_ms`, but many readers assumed 10 Hz.
An audit of the Python and C++ found these:

- **Observation.** `mem.*.hp_d1` and `mem.*.hp_d3` looked back 10 and 30 decisions (`src/obs.cpp`), meant as 1 s
  and 3 s. The history ring held 32 decisions (`DUEL_HP_HIST`, `src/internal.h`).
- **Scripted priest.** The "hit in the last second" check looked back 10 decisions (`src/bots.cpp`).
- **Time limit.** `train_arena.py` and `train_arena_lstm.py` converted `max_s` with `DEFAULT_CONFIG["tick_ms"]`,
  not the live tick. The duel used a fixed `max_ticks` of 3600.
- **Logs.** `ticks / 20` for seconds in the three trainers (`rollout/ep_len_mean`) and in `tools/eval_arena.py`.
- **Tools.** The tools that load a checkpoint built their sims from the defaults, not from the checkpoint's timing,
  so a 20 Hz policy was evaluated and recorded at 10 Hz without a warning. They also always compiled `wotlk335`.
  `combatlog.format_event` defaulted to 50 ms. `revive_abilities --steps` assumed 10 decisions a second.
  `cc_matrix` waited fixed tick counts and divided by 50.
- **RL constants.** A fixed GAE lambda (0.95) and a fixed opponent change (10 iterations) mean different game times
  at a different decision rate.

## Decision

- **Every time is in game seconds or ms; the decision period converts it.** `trainkit/config.py` derives
  `max_ticks = round(max_s * 1000 / tick_ms)`, `gamma` and `gae_lambda` from half-lives in seconds
  (`0.5 ** (decision_s / half_life_s)`), and the opponent change from `opponents.change_every_s`. The upstream
  values give the upstream numbers bit for bit: half-life 1.3513407334 s gives lambda 0.95 in fp32 at 10 Hz, and
  0.9747 (the square root of 0.95) at 20 Hz.
- **`sim=hz20` is the default** (`configs/sim/hz20.yaml`: tick_ms 50, frame_skip 1). `sim=upstream` (frame skip 2)
  is the upstream-equivalence option. `sim.ruleset` (default `wotlk335`) goes to `ruleset.compile_ruleset`, to the
  checkpoint config and to the replay header, ready for the vanilla rules.
- **ABI 16.** `decisions_in_ms(cfg, ms)` in `src/internal.h` converts 1 s and 3 s with `tick_ms * frame_skip`
  (round half up, at least 1). `hp_delta` and the priest bot use it. `DUEL_HP_HIST` is 128, and `duel_create`
  refuses a decision period whose 3 s window does not fit. At 100 ms decisions the windows are the same 10 and 30
  decisions, so both determinism digests stay the upstream ones.
- **Checkpoints carry their timing, rules and shape.** `trainkit/ckpt.py` reads `sim_timing`, `ruleset_of` and
  `arch_kw` from `ck["config"]`, with upstream fallbacks for older checkpoints. `ladder`, `eval_matrix`,
  `record_ckpt`, `eval_arena` (and through it `h2h_arena`), `revive_abilities` and `migrate_class` use them.
  `ladder` skips an opponent with other timing or rules.
- **Tools count time.** `eval_arena` seconds use `sim.cfg.tick_ms`. `revive_abilities` takes `--seconds`.
  `cc_matrix` waits in ms through `Fight.ticks` and `Fight.pass_ms` (the same tick counts at 50 ms, so
  `test_cc_rules.py` pins the same matrix). `combatlog.format_event` needs `tick_ms`.

## Alternatives considered

- **Change `core.DEFAULT_CONFIG` to the new rate.** Every sim built from the defaults would follow, but every old
  checkpoint and test would silently run at the new rate. Rejected: the defaults stay upstream's, and the rate comes
  from the run config or the checkpoint.
- **30 Hz (33 ms ticks).** Built first, then dropped by Wolfe's decision: the stock CMaNGOS world loop and map
  update cannot run below 50 ms, so decisions faster than 20 Hz cannot reach the server.
- **Keep the hp windows in decisions and document the new meaning.** Cheaper, but a 20 Hz policy would see 0.5 s and
  1.5 s windows under names that say 1 s and 3 s, and the bots would react to half a second. Rejected.
- **Derive the ring size from the config.** A variable-size ring needs heap storage per unit. A fixed 128 covers
  decision periods down to 24 ms, and the config check makes a too-short one fail loud.

## Consequences

- At 20 Hz a rollout of 64 decisions is 3.2 s of play, not 6.4 s. The rollout stays 64 because of GPU memory
  (8192 envs x 64 x 2 units x 1029 features in bf16 per buffer, two buffers in async mode). A longer rollout is a
  separate experiment.
- Scripted and random bots act every decision, so at 20 Hz they react in 50 ms instead of 100 ms, and random bots
  jitter twice as often. `eval/win_vs_bots` is not comparable across decision rates. A bot reaction delay in ms is a
  game-behaviour change and is not part of this note.
- The entropy coefficient is per decision: at 20 Hz the same coefficient gives twice the entropy bonus per game
  second.
- `tests/python/test_memory.py::test_the_health_history_counts_time_not_decisions` checks the windows at 100, 50 and
  33 ms decisions against the raw health observations, and the refusal at 10 ms.
- `tests/python/test_trainkit.py` checks the derived timing at both rates and a tiny 20 Hz run of every trainer.
- The tests that drive a trainer pass `sim=upstream` (`tests/python/trainer_overrides.py`), so they keep pinning the
  behaviour they pinned before.
