# Agent Note: Vanilla 1.12.1 ruleset in the training simulator

Status: implemented

## Problem

The deploy target is a stock CMaNGOS Classic server (client 1.12.1, build 5875). The training simulator in `src/sim`
is a fork of RL_WoW_Arena and plays WotLK 3.3.5a rules: resilience, ratings, a 400 ms spell queue, the TBC rage
formula, `armor / (armor + 15232.5)`, no school resistance, no weapon skill. A policy trained on those rules learns the
wrong game. The first matchup is a level-60 duel: Undead Shadow Priest 18/0/33 against Orc Arms Warrior 31/20/0, both
in Rank 10 PvP gear. The rules, numbers and cites are in
[the spec](../../../../src/sim/docs/research/vanilla1121-shadow-arms-spec.md); its section 6 lists the work and its
status.

Two constraints shape the change. First, `wotlk335` must stay bit-identical: the upstream duel and arena digests
(`84f759ed...`, `3ffee5d6...`) and the upstream C and Python tests are the proof that the fork still runs the engine
that produced upstream's results. Second, the real server is the referee (constitution, Principle 3): every vanilla
number and formula cites a CMaNGOS file and function.

## Decision

- **One engine, rules gated by data.** `data/rules/vanilla1121/` holds `ruleset.json`, `globals.json`,
  `common.json` (the Insignias), `priest_shadow.json` and `warrior_arms.json`. Each spell, aura and global cites its
  CMaNGOS source in a `_doc` or `_source` key; talents are baked in as upstream does. A new mechanic in C++ runs only
  behind a `DuelGlobals.rule_flags` bit (`RF_MELEE_SKILL`, `RF_RAGE_VANILLA`, `RF_SPELL_RESIST`, `RF_PUSHBACK_SEQ`,
  `RF_ARMOR_FLOAT`, `RF_REGEN_TICKS`) or a global that is 0 in `wotlk335` (`server_tick_ms`, `map_update_ms`,
  `session_latency_ms`, `input_delay_ms`, `bot_period_ms`, `bot_reaction_ms`, `obs_hp_norm`). A WotLK path makes no
  new RNG draw and no new float operation. New aura effects and flags (`AE_MECHANIC_RESIST_PCT`, `AE_LEECH_PCT`,
  `AE_HEAL_CASTER_ON_DMG`, `AE_MOD_ARMOR_FLAT`, `AE_MOD_DMG_DONE_FLAT`, `AE_MOD_SCHOOL_DMG_DONE_PCT`,
  `AF_CHARGE_ON_MELEE_TAKEN`, `AF_CHARGE_ON_MELEE_DONE`, `SF2_BINARY`, `SF2_AUTO_REPEAT`) do nothing unless a ruleset
  uses them. The ABI is 17.
- **The stock server's timing.** The policy decides every 50 ms (20 Hz: `tick_ms` 50, `frame_skip` 1). A decision
  reaches the game after `input_delay_ms` (30, the one-way half of a 60 ms round trip) at the next `server_tick_ms`
  grid point (50, `WORLD_SLEEP_CONST`). Each unit has its own FIFO of decisions in flight (`Env.pend_*`). The GCD is cut
  by min(latency, 300) + min(map diff, 200) as `Player::AddGCD` does, with `session_latency_ms` 60. That value is the
  client-reported round trip (`WorldSession::SetLatency`, `Server/WorldSession.h:411`), so 1500 becomes 1390.
- **Eval bots that do not follow the tick.** The vanilla Shadow Priest bot (`shadow_priest_bot`) and Arms Warrior bot
  (`vanilla_warrior_bot`) in `src/bots.cpp` run only when `rule_flags` is set. Every scripted or random bot decides once
  per `bot_period_ms` (100, upstream's 10 Hz) of game time on a fixed grid, and `bot_reaction_ms` (0) can add a reaction
  delay. Their win rate is the same at 10 Hz and 20 Hz (checked by a test and by `validate.py`).
- **The stat sheet.** `stats.compute_stats_vanilla` builds the level-60 sheets (no ratings), picked by
  `"stat_model": "vanilla1121"` in the globals.
- **Proof.** The vanilla duel has its own digest, `tools/fingerprint.py --ruleset vanilla1121`, tracked in
  `src/sim/data/rules/vanilla1121/fingerprint.txt` and identical at 1, 4, 8 and 16 threads. C tests
  (`test_vanilla_rules_abi17`) and Python scenario tests (`tests/python/test_vanilla1121.py`) check hand-computed
  CMaNGOS values; `tools/validate.py --ruleset vanilla1121` writes `docs/validation_vanilla1121.md`.

## Alternatives considered

- **Fork the engine into a vanilla copy.** Simple to write, no gating. Lost because every upstream fix and every
  shared mechanic (DR, auras, procs, the trainer contract, the viewer) would need two copies, and the WotLK digest
  would no longer prove anything about the code the vanilla policy trains on.
- **Replace WotLK with vanilla in place.** Fewer branches. Lost because it destroys the bit-identical check against
  upstream, the only end-to-end proof that the fork's engine is still the one that produced upstream's results.
- **Model the rules in data only.** Most of the kit is data, but the melee table, rage, resists, pushback, regen
  ticks and armor are formulas in `combat.cpp`. Encoding them as data would need a formula language; the flags are
  smaller and keep each rule next to its cite.
- **A server patch to a 33 ms update** (spec P1). Dropped: Wolfe chose 20 Hz on a stock server, so the deploy box runs
  an unmodified core.
- **Bots decide every policy decision.** That is upstream's behaviour, but then a bot at 20 Hz reacts twice as fast
  as at 10 Hz, and our eval opponents would change strength with the decision rate. A fixed ms cadence removes that.
- **Bots without the network delay** (a playerbot on the server has none). Lost for now: the bots are eval opponents
  in the simulator, and the same input delay as the policy keeps the comparison fair. `bot_reaction_ms` is the knob
  if a test needs a slower or faster bot.

## Consequences

- `wotlk335` keeps the upstream duel and arena digests and its tests; a WotLK change still needs no vanilla thought.
- A vanilla change re-saves the vanilla digest on purpose (`--ruleset vanilla1121 --save`) and says why.
- The trainers select the rules with `sim.ruleset=vanilla1121`. The Hydra key `sim.globals_override` (default `{}`)
  sets the server-timing globals (`ruleset.TRAINER_GLOBALS`: session latency, input delay, server tick, map update,
  bot cadence and reaction, `obs_hp_norm`); an unknown key raises before training. The checkpoint config stores it,
  and every tool that plays a checkpoint compiles through `trainkit.ckpt.compile_rules_of`, so a replay plays the
  server the policy learned on. `ruleset.json` `"timing"` (vanilla: 50 ms, frame skip 1) is the default for the
  tools (`ruleset.default_timing`).
- The replay header (ABI 18) carries the stance names, the procs and the server globals; frames carry a running
  wand (`"w"`). The viewer reads the stance names and the twin-aura tags (Mind Flay "DoT" / "snare") from the header,
  and shows the wand as a running state, not as casts that fail.
- The observation layout depends on the ruleset (its aura and spell lists): a vanilla checkpoint does not load into a
  WotLK sim. Shadowform shows as its aura, not as a fourth stance feature; the wand state shows through the action
  mask (pressing Shoot while it runs is masked).
- ABI 18 adds Mana Burn (`EFF_POWER_BURN`), Disarm, Thunder Clap, Demoralizing Shout, Retaliation and a Battle Shout
  aura with a recast. Shadow Focus is a per-spell `hit_bonus` on its class mask, not a school-wide hit. Under the
  vanilla flags a magic-class physical spell skips the item-bound %-done (Two-Handed Weapon Specialization) and a
  spell crit comes before armor (CMaNGOS `CalculateSpellDamage`).
- The vanilla Arms bot plays from Berserker Stance with Recklessness at the first melee contact. That moved the
  warrior's win rate against the Shadow Priest bot from 0.029 to 0.073 (2 x 8192 duels); the priest bot is unchanged.
  The matchup stays lopsided for scripted bots, and that is a finding about the bots, not a target.
- Not built: Fade, the weapon swap (Shield Bash, Shield Wall), Cleave, Sweeping Strikes, the bow, and per-unit melee
  reach (spec C11, exact for this matchup because both models have reach 1.5).
- Supersedes nothing. It builds the vanilla part of the proposed
  [two-tier simulator](../../proposed/architecture/2026-12-20-two-tier-simulator.md) and uses the 20 Hz timing of
  [decision-rate-independent timing](../bug-fix/2026-12-20-decision-rate-independent-timing.md).
