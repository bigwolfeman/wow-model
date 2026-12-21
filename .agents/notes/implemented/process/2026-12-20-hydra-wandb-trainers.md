# Agent Note: Hydra configs and wandb tracking for the trainers

Status: implemented

## Problem

The three upstream trainers (`train_selfplay.py`, `train_arena.py`, `train_arena_lstm.py`) took argparse flags and
wrote `run.json` and `progress.csv`. Many values that shape a run were constants in Python: network depth and head
sizes, init gains, the STOP prior, the forget-gate bias, GAE lambda, the opponent cadence in iterations, league
batch sizes, the stats windows, the eval seeds. No run was reproducible from a tracked config, and nothing reached
wandb. The house rules require Hydra for every training script and the full config in every wandb run.

## Decision

- **Configs at the repo root**, `configs/`, composed by Hydra 1.3:
  - `train/duel.yaml`, `train/arena.yaml`, `train/arena_lstm.yaml` (global package; `arena_lstm` is `arena` with
    `model: arena_lstm`).
  - Groups: `sim` (`hz20` default, `upstream`), `engine` (`duel`, `arena`: every engine rule field plus `max_s`),
    `reward`, `rand`, `model` (`duel_mlp`, `arena_mlp`, `arena_lstm`), `ppo`, `league` (`recent`, `pfsp`),
    `rollout` (`sync`, `async`), `review`, `ckpt`, `wandb`, `paths`.
  - Paths: `paths.runs_root` is `${oc.env:WOW_RUNS_ROOT,runs}` and `paths.wandb_dir` is
    `${oc.env:WOW_WANDB_DIR,runs/wandb}`, relative to the launch folder `src/sim`, so a fresh clone runs anywhere. On the
    training machine `src/sim/runs` is a symlink to the HDD. Hydra's own output is the run dir
    (`hydra.run.dir: ${run_dir}`), so `.hydra/` sits next to the checkpoints.
- **`src/sim/python/trainkit/`** holds what the three trainers share:
  - `config.py`: `compose()` for tests and tools, derived `Timing`, and the engine kwargs.
  - `tracking.py`: `Tracker` writes progress.csv and play.jsonl (trimmed on resume) and the same numbers to wandb.
  - `ckpt.py`: bounded checkpoints and checkpoint metadata readers.
  - `loop.py`: GAE, `PhaseClock`, `StatSum`, `Updater`, `drive`, `ReviewHook`.
- **Each trainer is `run(cfg)`**, with `main(overrides)` for tests and `hydra.main` for the CLI. Policy constructors
  take every shape and init value as keyword arguments. The defaults are upstream's, so old checkpoints and tools
  still load.
- **wandb, project `wow-model`.** The run config is the full resolved Hydra config. It also holds the derived timing,
  the engine struct as the C library sees it, and code hashes (ABI, `libduelcore` sha256, trainer and core sha256, a
  rules hash). The run id is in `run_dir/wandb_id.txt`, so a resume continues the same wandb run.
  - Training metrics use `time/iter` as their step, one `define_metric` per prefix. A resume that repeats
    iterations is still logged.
  - Review results use their own step `review/it`, because renders finish after training has moved on.
  - Per iteration, wandb gets every progress.csv number, play.jsonl's usage and pair numbers, and the phase timers:
    `time/rollout_s`, `env_s`, `fwd_s`, `update_s`, `update_wait_s`, `eval_s`, `record_s`, `ckpt_s`, `sps`,
    `sps_rollout`, `sps_update`, `policy_lag`.
- **Bounded checkpoints** (`configs/ckpt/default.yaml`). One `ckpt_latest.pt`, one `ckpt_best.pt` (by
  `eval/win_vs_bots`), and at most `milestone_keep` milestones every `milestone_every` iterations. When the cap is
  passed, the milestone with the smallest gap between its neighbours goes, so the PFSP league keeps opponents from
  the whole run. Writes are atomic (temporary file, then rename). The league drops milestones whose files are gone.
- **Bounded replays.** `record.keep_steps` record steps of raw JSONL. Steps given to the review worker are its own:
  the worker packs them, and the trainer does not prune them.
- **Review** (`configs/review/default.yaml`). This is the hook into
  [match review videos](2026-12-20-match-review-videos.md). It submits greedy and sampled replays at iteration 1 and
  every `review.every` iterations, and polls every iteration and once after `close()`. Videos go to wandb on every
  `video_every`-th submitted step. Flags go every step. `max_videos_kept` (100) stays well above one step's videos
  (17 for the duel). A video that the worker pruned before the poll is skipped with a warning and counted in
  `review/videos_missing`, and its flags are still logged.

## Alternatives considered

- **Keep argparse and log `vars(args)` to wandb.** This is the smallest change, but the constructor and loop
  constants stay untracked, and there are no config groups for sweeps. Rejected: the house rule is Hydra.
- **One generic training loop for all three trainers.** I tried `train_loop(cfg, tm, locals())` and rejected it.
  The duel, arena and LSTM buffers and updates differ too much, and a loop that reads its caller's locals hides the
  contract. The shared part is the schedule (`drive`, a generator) and the pieces in `trainkit`.
- **Configs under `src/sim/configs/`.** Rejected. The configs describe experiments, not the engine, and the Tier B
  trainers will use the same groups.

## Consequences

- Launch: `python src/sim/python/train_selfplay.py run=<name> [group=option] [key=value]`. Lists need Hydra list
  syntax, for example `'teams=[rogue+mage,warrior+priest]'` and `'comps=[rogue+mage:rogue+mage]'`.
- With `sim=upstream`, the trainers reproduce the upstream argparse trainers bit for bit. I checked this with 8
  iterations each of duel (8192 envs, bf16) and 2v2 (768 envs, bf16) at seed 1. Every train/, rollout/ and eval/
  column was identical. The LSTM trainer passed the same check at 256 envs, hidden 256.
- The upstream `tools/launch_*.sh` scripts use the old flags. They are history; new runs use Hydra overrides.
- The default `envs`, `threads` and `amp` are the 3070 baseline settings, not upstream's argparse defaults.
- Recorder errors now fail the run. Upstream swallowed them, which left silent gaps in the review.
- A duel review step records 32 single-env duels (greedy and sampled), one after another, in 33 to 47 s
  (measured at 8192 envs, 20 Hz, async, with the renderer busy). At `record.every` 100 and 1.6 s iterations that is
  about 20% of the wall time. Raise `record.every` and `review.every` together for long runs.
- Tests compose configs through `trainkit.config.compose` and drive trainers with overrides
  (`tests/python/trainer_overrides.py`). `tests/python/test_trainkit.py` covers the configs, the timing, the
  checkpoint bounds and the schedule.
