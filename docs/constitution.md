# Project Constitution

**Status**: Ratified

**Version**: 1.0.1
**Ratified**: 2026-12-20
**Last Amended**: 2026-12-20

This file is the long-term track for the project. It holds the full vision: what we build, for whom, what success looks like, what we refuse to build, and the principles that keep later work from drifting. Standing orders and file layout live in [AGENTS.md](../AGENTS.md). **Why this project exists** lives here.

## Vision

A learned PvP brain for server-side bots on a vanilla 1.12.1 private server (CMaNGOS Classic with the cmangos/playerbots module). The first classes are the Shadow Priest and the Arms Warrior. The brain controls combat and footwork: which ability, on which target, and where to stand, 20 times a second. The bot is both strong and human-like. It wins because it plays well, not because it reacts faster or knows more than a player can.

The brain does not replace PlayerBots. PlayerBots stays the body and the executive: it buffs, eats, paths across the world, and runs the battleground plan. When an enemy player comes near, the learned policy takes over combat. The executive tells the policy its role (carry, escort, intercept, hold, skirmish) and its goal point, so one policy plays duels, world PvP and every battleground.

The policy trains in a fast, deterministic simulator. The simulator is a fork of RL_WoW_Arena, moved to vanilla rules taken from CMaNGOS source, and given the real navmesh and line of sight. The real server is the referee: a patched CMaNGOS with a fake clock measures how far the simulator is from the truth. Years out, "done" means a friend logs into Warsong Gulch and cannot tell which players are bots, and the bots still win. Every policy obeys human limits, the strongest one included.

## Problem

Today PlayerBots PvP comes from hand-written rules (a relevance queue of triggers and actions). The rules are predictable, easy to exploit, and do not feel like players. Hand-tuning them for "human feel" does not scale across classes, specs and battlegrounds. No one has published a neural PvP policy for a 1.12 core.

## Users and operators

- **Players:** Wolfe's friend (Buddy) and the people who play on his private, non-commercial server. They fight with and against the bots.
- **Operators:** Wolfe trains and ships the policy. Buddy runs the server.
- **Harmed if wrong:** the players. A broken policy makes bots stand still, chain-exploit, or crash the world update. A bot that is too strong or too inhuman makes the server no fun.

## Scope

**In scope**

- Shadow Priest and Arms Warrior, level 60, fixed talent builds and fixed gear sets.
- Combat decisions (ability, target) and combat footwork (direction steps, path to goal point).
- Scenario ladder: 1v1 duel, then 2v2, then Warsong Gulch 10v10.
- Goal-conditioned roles fed by the scripted executive.
- Human input/output limits as simulator rules for every policy, the strongest included: reaction delay with jitter, a 20 Hz decision rate (the stock server's own input rate), a bot session latency of 60 ms, the information a player can see.
- A Tier A training simulator (RL_WoW_Arena fork, vanilla ruleset, Detour navmesh, vmaps LoS).
- A Tier B referee (patched CMaNGOS, fake clock, many instances in one process).
- A portable inference runtime and a PlayerBots strategy that calls it.

**Out of scope (non-goals)**

- Other classes and specs until both first classes ship. They come later on the same design.
- PvE, questing, dungeons. Buddy's rule bots keep doing these.
- Learned global pathing. Detour already solves it.
- A learned battleground executive. It is a possible later project. The role interface keeps the door open.
- TBC, WotLK or retail rules.
- Any client-side bot, and any use on servers that we or Buddy do not run. This brain lives inside the server process only.
- Commercial use. The simulator base is PolyForm Noncommercial.

## Success criteria

- **Fidelity:** every vanilla rule in the simulator cites the CMaNGOS Classic file and function it comes from. Tier B replays of the same scenario agree with Tier A within the seed spread of Tier B itself.
- **Strength:** on the real server (Tier B), the policy wins more than half of its duels against the PlayerBots rule bot in every class pairing. It also keeps climbing a ladder against its own frozen checkpoints.
- **Human-likeness:** Wolfe plays 1v1 against the bot on the real server and judges it human-like. This is the deciding test. The hard rule under it: no action reaches the server sooner than the configured reaction delay after the event that caused it.
- **Deployability:** inference for 40 bots fits inside one 100 ms map update on one CPU core of the server machine, with no Python at deploy time.
- **Reproducibility:** every run can be rebuilt from its wandb config alone.

## Constraints

- **Deploy target:** Linux CMaNGOS Classic with cmangos/playerbots (the code SPP Classics V2 builds). Keep it portable to Windows (SPP) and to ARM. The policy runtime has no platform-specific code.
- **Tick rate:** the policy decides at 20 Hz, one decision per 50 ms tick. The stock CMaNGOS world loop (`WORLD_SLEEP_CONST` 50) and `MIN_MAP_UPDATE_DELAY` (50) process every player's input at most 20 times a second, so 20 Hz needs no core patch. The deploy server sets `MapUpdateInterval` to 50 ms (the default is 100 ms). The Tier A tick matches the server. Tick and decision rate are config values, never constants.
- **Model size:** hard cap 100M params. Start at 2 to 5M. Size is an experiment, not a guess.
- **Training box:** `wolfe@3070`, a Ryzen 7 5800X (8 cores, 16 threads), 125 GB RAM, an RTX 3070 (8 GB).
  - The root SSD has about 35 GB free (93% full). Keep code, venv and builds there. Keep it small.
  - `/mnt/bigdata` is a spinning 14 TB disk with about 2.3 TB free. Large artifacts go there as large sequential writes only: bounded checkpoint counts, no per-iteration replay files, no small-file storms.
- **Precision:** bf16 autocast for forward passes. Keep the optimizer state and the PPO math in fp32. An RL bot (Kiari) collapsed from low-precision learner math.
- **License:** the simulator fork keeps RL_WoW_Arena's `Required Notice:` line and the PolyForm Noncommercial terms. The project stays noncommercial.
- **Tooling:** Hydra for every config, wandb for every run, `uv pip` in a venv.

## Principles

### Principle 1: Human limits are rules of the game

**The rule**: reaction delay, decision rate and visible information are simulator rules that apply during training. They are never a filter added after training.

**Why**: a policy trained without them learns superhuman habits (instant interrupts, reacting to hidden cooldowns). A filter added later does not remove those habits. It only breaks them. With the limits in place, strength and human-likeness stop being in conflict.

**How to apply**: the limits have no off switch for "max strength" runs. Every observation goes through the delay buffer. The obs builder exposes only what a player's UI shows. A new feature that a player cannot see needs an Agent Note.

### Principle 2: Learn only what scripts do badly

**The rule**: script what has a known good answer (buffs, eating, global pathing, battleground plans). Learn what does not (combat timing, targeting, footwork under pressure).

**Why**: the policy cannot find rare, slow-payoff actions such as a one-hour buff, and it wastes compute when it relearns A*. Scripted parts are also easy to audit.

**How to apply**: before you add an action to the learned action table, ask if a trigger in PlayerBots already does it well. If yes, it stays in the executive.

### Principle 3: The real server is the referee

**The rule**: when Tier A and CMaNGOS disagree, CMaNGOS is right.

**Why**: the policy exploits every simulator error it finds. A sim bug becomes a learned habit that fails on the real server.

**How to apply**: each ruleset entry cites its CMaNGOS source. Tier B differential tests run before any policy ships. A gap found in Tier B becomes a simulator fix plus a regression test.

### Principle 4: One policy, many roles

**The rule**: battleground objectives reach the policy as role tokens and goal points (carry, escort, intercept, hold, skirmish). Never as a policy per battleground.

**Why**: a policy per battleground multiplies training cost and drifts apart. The five roles cover WSG, AB and AV.

**How to apply**: a new battleground adds executive logic that emits roles. It does not add new policy heads.

### Principle 5: The policy is a file with a contract

**The rule**: what ships is weights plus a versioned observation and action spec. The runtime is a small C++ library that reads both.

**Why**: Linux, Windows and ARM servers, and later AzerothCore, must all run the same policy file. Python or CUDA at deploy time breaks that.

**How to apply**: a change to the observation or action layout bumps the spec version. The runtime refuses a mismatched file and fails loud.

## Architecture sketch

```
Tier A sim (C++, C ABI)          Trainer (Python, Hydra, wandb)        Server (CMaNGOS + PlayerBots)
 src/sim/  RL_WoW_Arena fork  →   src/train/  PPO self-play + league →  src/runtime/  C++ policy runtime
  rules/vanilla1121/*.json         configs/  Hydra YAML                   src/server/   "nn pvp" Strategy
  Detour navmesh, vmaps LoS        exports weights + spec                  patch for cmangos/playerbots
          ↑                                                                       │
          └──────────── Tier B referee: patched CMaNGOS, fake clock ←────────────┘
                         differential tests, sim-to-real gap
```

- The executive and policy split is in [the goal-conditioned policy note](../.agents/notes/proposed/architecture/2026-12-20-goal-conditioned-combat-policy.md).
- The simulator decision is in [the two-tier simulator note](../.agents/notes/proposed/architecture/2026-12-20-two-tier-simulator.md).

## When this constitution applies

- All new work that could change what the project is
- Features, refactors, and promotions into production

**Override**: only with explicit user authorization and a one-line rationale recorded in the change. If the vision itself changed, amend this file with the user; do not silently ignore it.

## Governance

Amend with the user when the vision or a principle is wrong. Bump:

- MAJOR: the project is a different thing
- MINOR: new principle or new in-scope capability
- PATCH: clarification

Record substantial amendments in an Agent Note under `.agents/notes/`.
