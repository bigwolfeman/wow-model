# Agent Note: Two-tier simulator, RL_WoW_Arena fork plus CMaNGOS referee

Status: proposed

## Problem

PPO self-play needs billions of decisions. Strong Rocket League bots used 8B to 500B+ steps on RocketSim, which runs about 1200x real time. CMaNGOS Classic cannot run faster than real time:

- `WORLD_SLEEP_CONST 50` is a hardcoded `#define` (`src/mangosd/WorldRunnable.cpp:32`).
- `Map::DoUpdate` (`src/game/Maps/Map.cpp:886-897`) ignores the diff it gets, recomputes it from `WorldTimer::getMSTime`, and can sleep.
- About 180 `time(nullptr)` calls touch combat. PlayerBots values cache by `time(0)`.
- Startup loads about 125 stages of DB, DBC, vmaps and mmaps.

So we cannot train against the server. We also cannot trust a simulator that nobody checks against the server.

## Proposal

**Tier A: training simulator.** Fork Sorrow321/RL_WoW_Arena (commit 68ef3fc) into `src/sim/`.

- Keep these parts as they are:
  - The C ABI and the zero-copy numpy binding.
  - The splitmix64 RNG and the update order.
- Run at 20 Hz: `tick_ms` 50 with `frame_skip` 1. This matches the stock CMaNGOS world loop and the 50 ms floor on map updates. 30 Hz was rejected because it needs core patches on every server, which breaks portability. Both fields are already config, defaulting to 50 ms and 10 Hz. Fix the readers that bypass the live config: `train_arena.py:398` and `train_arena_lstm.py:71` read `DEFAULT_CONFIG["tick_ms"]`, and `combatlog.py:13` defaults to 50. Done: [decision-rate-independent timing](../../implemented/bug-fix/2026-12-20-decision-rate-independent-timing.md).
  - The data-driven effect, aura and proc engine.
  - Target slots, ability masks, the league, the ladder and the replay viewer.
- Add `rules/vanilla1121/`. Port every value and formula from CMaNGOS Classic (`celguar/mangos-classic`, branch `ike3-bots`), and cite file and function for each.
- Turn off the WotLK-only systems: resilience, ArP, glyphs, meta gems, arena dampening.
- Check the vanilla timing rules against CMaNGOS: spell queue or batching, DR groups, the 5-second rule.
- Replace the 2D circle-pillar world:
  - Movement goes through Detour `moveAlongSurface` on CMaNGOS mmaps tiles.
  - LoS uses a raycast on the vmaps BIH tree.
- Add one move action: follow the Detour path to the goal point.
- Add role and goal-point observation features (see [goal-conditioned combat policy](2026-12-20-goal-conditioned-combat-policy.md)).
- Add a WSG capture-the-flag mode after the WSG navmesh loads.
- Replace `run.json` with Hydra configs and wandb logging. Done: [Hydra and wandb trainers](../../implemented/process/2026-12-20-hydra-wandb-trainers.md).

**Tier B: referee.** Patch CMaNGOS Classic for a fixed-step fake clock. The injection points are `WorldTimer::getMSTime`, `World::m_currentTime`, `Map::DoUpdate` and the time-seeded RNG. Many duel or WSG instances then run in one process (`MapManager::CreateBgMap`, the `MapUpdater` pool). Tier B runs the same scripted scenarios as Tier A and compares the outcomes.

## Alternatives considered

- **Train against the live server.** Real time at best, so it gives far too few steps. Rejected.
- **Make CMaNGOS itself the fast sim.** This means pulling `Unit`, `Spell` and `SpellAuras` (about 107k lines) out of Map, ObjectMgr and the DB. I expect weeks of untangling, and it still serializes every packet. Kept only as the Tier B referee, where speed does not matter.
- **Write a vanilla sim from scratch.** It would repeat the work RL_WoW_Arena already did and tested: 383 C tests, 203 Python tests and a determinism fingerprint. Its results (82B decisions in about a week on one 4090, warrior and priest included) show the design works. Rejected in favor of the fork.
- **GPU-resident sim (CARL-style CUDA port).** About 10 to 50x more throughput in Rocket League. It is too early: the rules must be right first. This is a later option once Tier A is stable.

## Acceptance criteria

- The fork builds on Linux, and its own test suites pass before any change.
- The determinism fingerprint stays bit-identical for any thread count after the vanilla port.
- Each `vanilla1121` rule entry has a CMaNGOS citation.
- Tier A and Tier B agree on scripted duel outcomes within Tier B's own seed spread.
- Throughput on the training machine is measured and logged to wandb. It is a measurement, not a pass/fail line.

## Risks

- **The license.** PolyForm Noncommercial 1.0.0. The fork keeps the `Required Notice:` line, and the project stays noncommercial.
- **WotLK assumptions in engine code**, not only in data: resilience, the spell queue, DR tables. The vanilla port may touch `combat.cpp`, not just JSON.
- **The vmaps/mmaps formats.** The CMaNGOS formats must load outside the core. I have not checked if the core's vmap and Detour code builds standalone.
- **CPU-bound training on 8 cores** (5800X). Throughput will be lower than the authors' 4090 box.
- **Replays flood the HDD with small files.** The default `record_every 100` writes about 18 files per record step, about 27k files in a 150k-iteration run. Records must be bounded or packed into one file. The review worker packs each submitted record step into one archive ([match review videos](../../implemented/process/2026-12-20-match-review-videos.md)).
- **20 Hz costs 2x the decisions per game second of 10 Hz**, and it stretches the credit-assignment horizon in steps. The discount must come from a half-life in seconds, not a fixed gamma.
