# AGENTS.md — src/sim (Tier A training simulator)

A fork of RL_WoW_Arena at `68ef3fc` ([UPSTREAM.md](UPSTREAM.md)). Keep `LICENSE.md` and its `Required Notice:` line.

- **Core.** C++17 in `src/` (`engine.cpp`, `combat.cpp`, `obs.cpp`, `bots.cpp`). `./build.sh [--test]` makes `build/libduelcore.so` and the C tests.
- **ABI.** `src/duelcore.h` is the versioned C ABI (`DUEL_ABI_VERSION`). Main calls: `duel_create`, `duel_reset_all`, `duel_step`, `duel_destroy`. Bump the version on every struct or semantic change.
- **Binding.** `python/duelgym/core.py` (ctypes, zero-copy numpy). `DuelCore` is the batched env. `ruleset.py` compiles the JSON rules into C tables.
- **Rules are data.** `data/rules/<ruleset>/*.json` (upstream ships `wotlk335/`). Talents are baked in by `ruleset.py`. Each number must cite its emulator source.
- **Determinism.** `tools/fingerprint.py --save` / `--check` hashes many duels (`--arena` for 2v2/3v3). The reference digest lives in the untracked `build/fingerprint.txt`, so save it from a known-good build first.
- **Trainers.** `python/train_selfplay.py` (duel), `python/train_arena.py` (2v2/3v3). They write `runs/<run>/`. On `wolfe@3070`, `runs` is a symlink to the HDD.
- **Tests.** `./build.sh --test` (C) and `python -m pytest tests/python -q` (Python).

## Match review videos

- **Pipeline.** `python/duelgym/review.py` `ReviewWorker`: the trainer calls `submit(paths, it)` at each record step and `poll()` every iteration. A niced subprocess computes flags (`replay_flags.py`), renders MP4s (`render.py`, headless Chromium driving `viewer/duel.html` through its `window.Review` hook) and bounds the files under `runs/<run>/review/`.
- **Viewer hook.** Keep `window.Review` (`load`, `show`) and `rec.ready` in `viewer/duel.js` working when you edit the viewer. `tests/python/test_review.py` renders through them.
- **Colours.** Every viewer colour comes from `viewer/palette.js`, which is safe for red-green colour blindness. Never add a red/green pair. Pair each hue cue with a shape cue. The palette test checks the side-by-side pairs.
- **On demand.** `tools/render_replay.py` takes a `.jsonl` file, a packed `.tar.xz` step, `--scripted` or `--ckpt`. Why: [the Agent Note](../../.agents/notes/implemented/process/2026-12-20-match-review-videos.md).
