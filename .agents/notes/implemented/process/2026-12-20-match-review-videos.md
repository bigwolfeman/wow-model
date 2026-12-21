# Agent Note: Match review videos and "something stupid" flags

Status: implemented

## Problem

Win rates and losses do not show a policy that stands still in a Frostbolt, jitters left and right, or never casts
half its kit. Wolfe has to watch matches to catch that, and he needs to watch them regularly during a run, not
once at the end. The trainers write about 18 replay JSONL files per record step to the spinning HDD and nothing
turns them into something to watch. Wolfe is red-green colour blind, and the viewer used red against green for
buff against debuff, health, heals against damage and friend actions.

## Decision

- **Renderer** ([render.py](../../../../src/sim/python/duelgym/render.py)). Headless Chromium (Playwright, the
  headless shell only) opens the existing 2D viewer `viewer/duel.html`. The page's `window.Review` hook (end of
  `viewer/duel.js`) loads the replay text, and the renderer steps it one video frame at a time in rising tick order,
  takes a CDP screenshot (JPEG) and pipes it to ffmpeg (libx264, yuv420p, CRF 26). The video is a pure function of
  the replay, fps, speed and size. The camera eases once per tick, not per animation frame. A frame that shows the
  same tick as the previous one reuses its image. A request route serves `viewer/`, `data/rules/` and the optional
  `icons/` folder, so the page needs no HTTP server. `body.review` hides the controls and puts the auras above the
  ability grid.
- **Flags** ([replay_flags.py](../../../../src/sim/python/duelgym/replay_flags.py)). Plain Python over the JSONL, per
  watched unit (the policy's units, else all). The flags are: idle share, standing still while an enemy casts at the
  unit, direction reversals per second, casts per ability, unused abilities, ability entropy, failed casts per
  minute by reason, time out of range, mean enemy distance, enemy loss-of-control share, interrupts per minute,
  timeout and won. Priests also get overheal and mana left at death. They are monitoring signals, not gates.
- **Choosing the videos.** For each record step: the first replay of each matchup, plus the most anomalous replay
  (`AnomalyRanker`). The ranker sums each unit's positive z-scores against the recent history of each flag. A single
  flag's z is bounded by (n - 1) / sqrt(n) in a batch of n, so one noisy flag cannot beat a unit that is odd in
  several ways at once. The caption names the flag with the largest z.
- **Worker** ([review.py](../../../../src/sim/python/duelgym/review.py)). `ReviewWorker` starts
  `python -m duelgym.review` as a separate process. The process runs at `nice` 15 and, where `ionice` exists, in
  the idle I/O class. Jobs go in on stdin and results come back as JSON lines. Chromium and ffmpeg inherit the
  priority. `submit` and `poll` never block. A failed render or a dead process makes `poll` raise `ReviewError` with
  the traceback. If the next step is already waiting when a non-milestone step starts, the worker skips that step's
  videos and `poll` warns. Flags, logs and archives still happen for it.
- **Storage** (`Store`, under `runs/<run>/review/`): `videos/`, `replays/it<it>.tar.xz` (one xz archive per record
  step, read back before the JSONL is deleted), `manifest.json`, `flags.jsonl` and `worker.log`. The newest
  `max_videos_kept` videos stay, and every `milestone_every`-th step keeps all its videos. The newest
  `keep_raw_steps` steps keep raw JSONL for the dashboard.
- **Palette** ([viewer/palette.js](../../../../src/sim/viewer/palette.js)) is the one home for viewer colours. It
  uses Okabe-Ito: teams and buff/debuff are sky blue `#56B4E9` against orange `#E69F00`. Health is bluish green
  `#009E73` (yellow `#F0E442` when low), rage is vermillion `#D55E00`, loss of control is reddish purple `#CC79A7`,
  and friend links and damage numbers are white. Shape repeats each hue cue. A debuff has a heavy border and a
  corner notch, a stun ring is dashed, a friend link is dotted with a "+", and a heal number has a "+".
  `duel.js`, `keyauras.js`, `duel3d.js` (its 2D overlays), `runs.js` and `style.css` use it.
- **CLI** [tools/render_replay.py](../../../../src/sim/tools/render_replay.py) renders a `.jsonl`, a packed step,
  a scripted duel or a checkpoint's duels on demand.

## Alternatives considered

- **Draw the frames in Python (Pillow, Cairo or matplotlib).** No browser is needed and it may be faster. It loses
  because it would copy about 900 lines of viewer drawing (key auras, pets, cast bars, the combat log, the panels),
  and the two pictures would drift apart. What Wolfe scrubs in the browser and what he watches in wandb should be
  the same drawing.
- **Playwright's built-in video recording (`record_video_dir`).** It records in real time. Its frames depend on wall
  time and machine load, and the output is VP8 WebM at a fixed low quality. Frame stepping is deterministic and
  lets the renderer skip duplicate ticks.
- **CDP `Page.startScreencast`.** It streams frames as the compositor makes them. That is not deterministic, and it
  drops frames under load, which is the normal case when the trainer shares the box.
- **`HeadlessExperimental.beginFrame` with begin-frame control.** It may cut the per-frame paint wait further. I
  measured that the capture, not the encoding, takes the time (about 31 ms for JPEG, PNG and WebP alike). Turning
  off the frame-rate limit brought it to about 25 ms. Begin-frame control needs Playwright to create targets in a
  mode it does not expose. Not tried.
- **A `multiprocessing` worker (spawn).** Spawn imports the trainer's `__main__` module, and with it torch and CUDA
  state, into the child. A plain subprocess with a JSON-lines pipe imports only `duelgym`. When the trainer dies,
  the subprocess sees EOF on stdin, finishes its queue and exits.
- **Rank anomalies by the largest single z.** I tried it first. In a 3-replay batch, one failed cast in 5 s outranked
  a unit that never acted, because a single flag's z cannot pass (n - 1) / sqrt(n). The summed positive z fixed it.
- **Keep every raw JSONL, or raise `record_every`.** Raw JSONL breaks the HDD rule (no small-file growth: about
  27k files for a 150k-iteration run). Recording less often means fewer chances to catch a bad phase. One archive
  per step keeps every replay at about 1 file per step.
- **Colour-only fixes (swap red for orange).** Hue alone fails when two cues sit side by side at small sizes, so
  each semantic pair also differs in shape or line style.

## Consequences

- Each record step costs Chromium time on the CPU at nice 15. The "Measured" section below has the numbers.
- `ReviewResult.replay_path` points at the raw JSONL. Once the step is packed, the replay lives in
  `review/replays/it<it>.tar.xz` (`tools/render_replay.py <archive> --member <name>` renders it).
- The trainers own the call sites: `submit` at each record step, `poll` every iteration, `close` and a last `poll`
  at the end. They log `wandb.Video(str(video_path), caption=caption)` and the flags. The worker's keyword
  arguments (`milestone_every`, `workers`, `nice`, `keep_raw_steps`, `width`, `height`, `crf`) belong in the Hydra
  `review` config, so wandb holds the full config.
- `tools/dashboard.py` lists raw JSONL only. Packed steps are not in the dashboard.
- The 3D view's particle effects keep their school tints (green heal sparkles). Only its 2D overlays (nameplate
  bars, aura borders, stun ring, team and friend colours) use the palette.
- The render box needs Playwright's headless shell (about 300 MB in `~/.cache/ms-playwright`). On Arch it also needs
  `at-spi2-core`, `libxcomposite` and `libxdamage`, which are installed on the training machine.

## Measured

All numbers are from the training machine on 2026-12-20, at 1280x720, 30 fps and 2x speed. The input was the 18 eval replays
of `base_duel_8192` iteration 1, which hold 589 s of matches.

| Measure | Value |
|---|---|
| Frame cost | 25 ms per captured frame (the paint, not the JPEG encode), plus 3 ms of page drawing |
| One worker | 0.41 s of wall time per second of match. A 48 s duel takes 20 s. |
| Two workers, one record step | 18 videos in 126 to 130 s, 0.22 s of wall time per second of match |
| CPU while rendering | about 4 of 16 hardware threads (vmstat: about 20 % user and 7 % system) at nice 15 |
| Disk per record step | raw JSONL 10.9 MB in 18 files, packed to one 0.45 MB `.tar.xz`. Videos are 21.2 MB in 18 files, about 0.036 MB per second of match. |

Steady state: `max_videos_kept` videos at about 1.2 MB each. Each milestone step keeps all of its videos (21 MB with
the 4-class kit, about 4 MB with the 2-class vanilla kit). Each step adds one archive.

## Testing

`tests/python/test_review.py` covers these behaviors:

- Flags on crafted replays: a unit that never moves or acts has idle 1.0 and stands still in every cast. A unit that
  turns at every step has the exact reversal rate. Overheal is replayed event by event, and mana at death is read
  on the tick the unit dies.
- An idle-bot duel. The anomaly ranker picks the idle replay.
- `video_frame_ticks`.
- The palette. Every pair that sits side by side must reach CIE76 Delta E of 25 or more under simulated
  deuteranopia and protanopia (Machado 2009). The old pairs fail this check. No old red or green hex literal is
  left.
- The storage bounds.
- A headless MP4 render, checked with ffprobe for frame count, duration, codec and size.
- The worker end to end: 2 record steps, anomaly picks, pruning and packing.
- The worker fails loud on a missing replay.
