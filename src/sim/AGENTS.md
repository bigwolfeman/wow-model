# AGENTS.md — src/sim (Tier A training simulator)

A fork of RL_WoW_Arena at `68ef3fc` ([UPSTREAM.md](UPSTREAM.md)). Keep `LICENSE.md` and its `Required Notice:` line.

- **Core.** C++17 in `src/` (`engine.cpp`, `combat.cpp`, `obs.cpp`, `bots.cpp`). `./build.sh [--test]` makes `build/libduelcore.so` and the C tests.
- **ABI.** `src/duelcore.h` is the versioned C ABI (`DUEL_ABI_VERSION`). Main calls: `duel_create`, `duel_reset_all`, `duel_step`, `duel_destroy`. Bump the version on every struct or semantic change.
- **Binding.** `python/duelgym/core.py` (ctypes, zero-copy numpy). `DuelCore` is the batched env. `ruleset.py` compiles the JSON rules into C tables.
- **Rules are data.** `data/rules/<ruleset>/*.json` (upstream ships `wotlk335/`). Talents are baked in by `ruleset.py`. Each number must cite its emulator source.
- **Determinism.** `tools/fingerprint.py --save` / `--check` hashes many duels (`--arena` for 2v2/3v3). The reference digest lives in the untracked `build/fingerprint.txt`, so save it from a known-good build first.
- **Vanilla 1.12.1.** `data/rules/vanilla1121/` (Shadow Priest vs Arms Warrior, CMaNGOS Classic cites). Every vanilla mechanic is behind a `rule_flags` bit or a global that is 0 in `wotlk335`: keep `wotlk335` bit-identical (`fingerprint.py --check`, `--arena --check`). The vanilla digest is tracked in `data/rules/vanilla1121/fingerprint.txt` (`--ruleset vanilla1121 --check`, any thread count). It runs at `ruleset.default_timing("vanilla1121")` (`ruleset.json` `"timing"`: 50 ms, frame skip 1). Why: [the Agent Note](../../.agents/notes/implemented/feature/2026-12-20-vanilla-1121-ruleset.md); rules and status: [the spec](docs/research/vanilla1121-shadow-arms-spec.md).
- **Trainers.** `python/train_selfplay.py` (duel), `python/train_arena.py` (2v2/3v3), `python/train_arena_lstm.py`. Each is `run(cfg)` on a Hydra config from the repo-root `configs/train/` (`duel`, `arena`, `arena_lstm`). Launch with overrides: `python python/train_selfplay.py run=<name> rollout=async`. Output goes to `paths.runs_root/<run>/` (`/mnt/bigdata/wow-model/runs` on the training machine). No hyperparameter lives in Python. Why: [Hydra and wandb](../../.agents/notes/implemented/process/2026-12-20-hydra-wandb-trainers.md).
- **trainkit.** `python/trainkit/`: `config.py` (compose, derived timing), `tracking.py` (progress.csv + wandb), `ckpt.py` (bounded checkpoints, checkpoint timing, rules and shape readers), `loop.py` (GAE, phase timers, sync or async schedule, review hook).
- **Server globals.** `sim.globals_override` (Hydra, default `{}`) sets the keys in `ruleset.TRAINER_GLOBALS` only; an unknown key raises. The checkpoint config stores it. A tool that plays or records a checkpoint compiles with `trainkit.ckpt.compile_rules_of(_file)`, never with a bare `compile_ruleset`.
- **Time is in seconds.** `sim=hz20` (default, a decision every 50 ms tick) or `sim=upstream` (frame skip 2, bit-identical to upstream). Never write a tick or decision count for a duration: convert ms with `tick_ms * frame_skip` (C: `decisions_in_ms`). Tools read a checkpoint's timing with `trainkit.ckpt.sim_timing`. Why: [decision-rate-independent timing](../../.agents/notes/implemented/bug-fix/2026-12-20-decision-rate-independent-timing.md).
- **Async rollout.** `rollout=async` trains on rollout k while rollout k+1 is collected (one iteration of policy lag). Why: [async rollout](../../.agents/notes/implemented/architecture/2026-12-20-async-rollout-update.md).
- **Tests.** `./build.sh --test` (C) and `python -m pytest tests/python -q` (Python).

## Match review videos

- **Pipeline.** `python/duelgym/review.py` `ReviewWorker`: the trainer calls `submit(paths, it)` at each record step and `poll()` every iteration. A niced subprocess computes flags (`replay_flags.py`), renders MP4s (`render.py`, headless Chromium driving `viewer/duel.html` through its `window.Review` hook) and bounds the files under `runs/<run>/review/`.
- **Replay header.** Stance names (`stances`), procs, server globals and twin-aura `tag`s come from the ruleset; the viewer reads them and has no class list of its own. A running wand is frame field `"w"`, not a cast.
- **Viewer hook.** Keep `window.Review` (`load`, `show`) and `rec.ready` in `viewer/duel.js` working when you edit the viewer. `tests/python/test_review.py` renders through them.
- **Colours.** Every viewer colour comes from `viewer/palette.js`, which is safe for red-green colour blindness. Never add a red/green pair. Pair each hue cue with a shape cue. The palette test checks the side-by-side pairs.
- **On demand.** `tools/render_replay.py` takes a `.jsonl` file, a packed `.tar.xz` step, `--scripted` or `--ckpt`. Why: [the Agent Note](../../.agents/notes/implemented/process/2026-12-20-match-review-videos.md).
