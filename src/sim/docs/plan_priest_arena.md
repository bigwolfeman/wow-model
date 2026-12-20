# Plan: Discipline Priest, multi-comp 2v2, 3v3 RMP (2026-10-09)

## Decisions (2026-10-09)

| Topic | Choice |
|---|---|
| New class | Discipline Priest (healer), **Blood Elf** (Arcane Torrent, the mana version; changed from Undead on 2026-10-09 to match the 3D model), standard S8 3.3.5a PvP build |
| 2v2 run | All six mixed pairs: Rogue/Mage, Mage/Priest, Warrior/Priest, Rogue/Priest, Warrior/Mage, Warrior/Rogue. Every comp meets every comp; one shared network |
| 3v3 run | Rogue/Mage/Priest mirror |
| Long games | **Dampening**: healing gets weaker over time, so games end (not a 3.3.5 rule, chosen on purpose) |
| Anti-healer tools | Frost Mage gets **Spellsteal**; Subtlety Rogue gets **Wound Poison** (−50% healing) for matches against a healer |
| Order | After the crowd-control audit (`docs/cc_audit.md`) |

## Phases

0. **Now (in parallel):** crowd-control audit of the engine; priest research
   (`docs/research/priest.md`, `priest_spells.json`, `priest_loadout.json`, `healer_counters.md`); pets get
   bodies in the 3D view.
1. **Arena engine for healers and 3v3** (one ABI change), built and tested with the existing three classes:
   - Up to 6 units per env (3v3).
   - The target head covers enemies and friends, relative to the acting unit: enemies 1–3, self, allies 1–2.
     Absent units are masked. There is one ability mask per target, as the 2v2 policy already has.
   - Hostile spells need an enemy target, friendly spells a friendly one. Penance and Dispel Magic take
     either.
   - Observation blocks: self, allies and enemies, each listed in a slot-independent order (no slot or team
     leaks, as fixed before for orbs and pillars).
   - Spawns: three per gate; the same 40 yd arena with 4 pillars.
   - **Healing reduction in two layers:**
     - The real 3.3.5a arena rule (spell 74410, since patch 3.3.2): a flat −10% healing done, also on Power
       Word: Shield, Sacred Shield and Divine Aegis but not on other shields. Always on in arenas.
     - The **growing dampening**, a deliberate addition so healer games end: it reduces healing
       taken and absorb shields when cast. It starts at the gate opening and rises by 1% every 10 s; the start
       value, rate and cap are config fields. It is off by default, and the new training runs turn it on.
     - A hard time limit stays as a safety net.
   - **Status, 2026-10-09: done (ABI 9).** Details are in `docs/2v2_design.md`, section ABI 9.
     - 3v3: up to three per gate, in random order.
     - Target slots `[enemy 0-2, self, ally 0-1]`, each group by class (then the gate formation), with one mask
       row per slot.
     - Spell sides come from the data (`"target"`: enemy, friendly, any), with `FAIL_BAD_TARGET` and `TGT_FRIEND`
       effects.
     - The auto attack and the pets stay on the last enemy targeted (the victim).
     - The observation has 2,526 features for both 2v2 and 3v3, with presence flags.
     - Both healing layers:
       - `arena_heal_done_pct`, −10, on by default; `AF_HEAL_ABSORB` marks the heal-like shields for Power Word:
         Shield.
       - `dampening` with `damp_start_pct`, `damp_rate_pct`, `damp_step_s` and `damp_max_pct`, off by default.
     - Trainer: `--comps` and a `--teams` pool, with win rates per comp pair.
     - Bot teams focus one target and control the others.
     - The duel is bit-identical; `duel5`'s checkpoint plays as it is.
     - Tests: 371 C checks, 171 pytest.
     - Left for Phase 2:
       - an `"any"` spell on a friend still counts as hostile (the preparation blocks it, and it starts combat);
       - Unrelenting Assault as a healing-done modifier;
       - a 3v3 HUD in the viewers.
2. **Healing framework and the priest class**, from the research:
   - Direct heals and HoTs, with spell power coefficients, crits and healing-taken modifiers (Mortal
     Strike, Wound Poison, dampening).
   - Absorbs: Power Word: Shield, with Weakened Soul blocking it on the target.
   - Penance as a channel on a friend or a foe; Prayer of Mending jumps; Divine Aegis, Grace, Borrowed
     Time, Rapture.
   - Dispel Magic (friendly or offensive) and Mass Dispel (removes Ice Block).
   - Psychic Scream (area fear), Pain Suppression, Power Infusion, Inner Focus, Fear Ward.
   - Shadowfiend (a pet as an aura, restores mana); Shadow Word: Death backlash; Mana Burn.
   - Mana: spirit regeneration and Meditation.
   - Blood Elf racials:
     - Arcane Torrent, the mana version (28730): an area silence that also restores mana, with all numbers
       from the 3.3.5a Spell.dbc. It shares no cooldown with the PvP trinket.
     - Magic Resistance, as the rogue already has.
   - Spellsteal (mage) and Wound Poison (rogue).
   - A scripted priest bot, plus 2v2 and 3v3 bot teams, for evaluation and the bot share of training.
   - Tests: an exact-number test per mechanic, the crowd-control matrix extended to the priest, and
     priest interactions in the audit's style.
   - The duel run's checkpoint is migrated to the new mage and rogue action lists.
   - Rules-data errors the priest research found (`docs/research/priest.md`), fixed with the dispel rework:
     - Dispel types: the Charge, Intercept, Piercing Howl and Demoralizing Shout debuffs and the Fireball DoT
       are None in the DBC, not Magic. Fingers of Frost and Brain Freeze are Magic, not None.
     - `unrelenting_assault_debuff` should be −50% healing done (it has a 0 placeholder).
     - Cloak of Shadows today removes debuffs by these dispel types, so it wrongly clears the warrior's
       stuns, Piercing Howl and Demoralizing Shout. Check AzerothCore's own rule for Cloak (`spell_rog_cloak_of_shadows`) and follow it.
   - The talent build, glyphs, gear and kit come from `docs/research/priest.md` (54/17/0 "Smite" Discipline,
     the most common RMP priest build on the 2010 ladder).
   - **Status, 2026-10-09: 2a done (ABI 10).** The healing framework and the priest's core kit (Power Word: Shield,
     Penance, Flash Heal, Renew, Desperate Prayer, Pain Suppression, Power Infusion, Inner Focus, Smite, Holy Fire,
     Shadow Word: Pain, Arcane Torrent), the talents and glyphs of the default build, the healer observation, the
     targeting fixes and Unrelenting Assault's healing-done fix. Details: `docs/2v2_design.md`, section ABI 10.
     - Left for 2b: Fear Ward, Psychic Scream, Dispel Magic, Mass Dispel, Shadowfiend, Shadow Word: Death,
       Spellsteal, Wound Poison, the dispel rework (random pick, the chance roll with Silent Resolve and Pain
       Suppression, Rapture on dispel/steal through `shield_broken()`), the dispel-type data fixes, the Cloak of
       Shadows rule, the scripted priest bot and bot teams, the CC matrix for the priest, the checkpoint migration.
   - **Status, 2026-10-10: 2b done (ABI 11)**, all of the above but the checkpoint migration (the coordinator's
     `tools/migrate_class.py`). Details: `docs/2v2_design.md`, section ABI 11.
3. **Training** on **one arena box** with the **1024-unit network** (user, 2026-10-09). The arena gets no
   size test: in the duel test 1024 learned faster and was never behind.
   - `arena3`: 2v2, all six comps, PFSP league.
   - `arena4`: 3v3 RMP mirror, sharing that box.
   - Local smoke tests and profiling first, then rented GPUs (Vast.ai).
   - Charts: win rate per comp pair, healing done, dispels, dampening at the end, and game length.
   - Arena reward (user, 2026-10-09):
     - no winner's-health bonus (`--win-hp 0`) and a fast-win bonus of 0.5;
     - per-unit fight-share stats (damage share, engagement, stealth time) to catch a "lazy partner";
     - growing dampening on (`--damp`).
   - **Status, 2026-10-09 16:25Z: interim runs launched** by `tools/launch_abi9.sh` on the main box, before the
     priest exists:
     - `arena3`: 2v2 random matchups over Rogue/Mage, Warrior/Mage and Warrior/Rogue;
     - `arena4`: a 3v3 Rogue/Mage/Warrior mirror, standing in for RMP;
     - both fresh with `--hidden 1024`;
     - `duel5` resumed on the same box with the crowd-control fixes.
     - When the priest lands, arena3 gains the priest pairs and arena4 becomes RMP: a checkpoint migration
       if the new class can be added to the observation, otherwise a fresh start.
     - The viewers and the dashboard's chart list still assume 4 units.
   - **Status, 2026-10-09 23:26Z: priest runs launched** (ABI 11) by `tools/launch_abi11.sh`.
     - Migrations: `tools/migrate_class.py` carried duel5 (29900), arena3 (5600) and arena4 (5350) to the 4-class
       ruleset. The old classes act exactly as before (|Δ log-prob| ≈ 1e-5); the priest heads start fresh.
     - `arena3` now draws from the six mixed pairs; `arena4` is the Rogue/Mage/Priest mirror; `duel5` keeps
       warrior/mage/rogue matchups.
     - Time limit 6 minutes (`--max-s 360`) and dampening +1% every 5 s: the scripted priest bots timed out 25%
       (3v3) and up to 100% (priest-mirror 2v2s) of their games at the old 3 minutes.
     - **LSTM comparison** (user, 2026-10-10), on its own box, by `tools/launch_lstm.sh` (`docs/lstm.md`):
       `arena3l` (2v2 six pairs) and `arena4l` (3v3 RMP), warm-started from the same migrated checkpoints.
     - The viewers handle 3v3, friendly targets and heals (2026-10-10).
   - **Status, 2026-10-10 03:20Z: the 3v3 runs restarted from the 2v2 runs** (`tools/launch_warm3v3.sh`):
     - `arena5` (FF) from `arena3`@8000; `arena5l` (LSTM) from `arena3l`@1750.
     - Why: the 2v2 networks beat the 3v3 networks at 3v3 79–97% (`tools/h2h_arena.py`). The 3v3 runs had settled
       into killing the priest in ~26 s; their priest never learned to heal under focus.
     - `arena4` and `arena4l` are stopped and resumable. Details in `docs/lstm.md`, "Compared with the feed-forward runs".
     - `train_arena.py` got `--init-from` (the policy only; fresh optimizer, pool and league), as the LSTM trainer has.
   - **Status, 2026-10-10 ~09:00Z: retail dampening (ABI 12)**, a design choice, from Blizzard's Dragonflight values,
     applied by `tools/launch_retail_damp.sh`:
     - the 3v3 runs use Solo Shuffle's schedule: 10 %, then +25 %/min after 1 minute;
     - the 2v2 runs use retail 2v2's: 30 % with a healer in the match, 10 % without, +6 %/min.
     - `duel5` was stopped at 36,900. The four arena runs then train ~24 h untouched.
     - Details are in `docs/2v2_design.md`, section ABI 12.
   - **Status, 2026-10-10 ~13:30Z: the first death ends the match (ABI 13)**, a design choice (the endgames after a death
     looked odd), as a retail Solo Shuffle round ends. `--first-death`, applied to all four arena runs
     by `tools/launch_first_death.sh`. Scripted 3v3 RMP matches end in 52 s instead of 109 s.
     Details are in `docs/2v2_design.md`, section ABI 13.
4. **Viewer:**
   - The priest model is done: a Blood Elf female in the Wrathful Mooncloth set, with Blade of
     Alacrity and Endgame, at `assets3d/wow/priest/bloodelf_priest.glb`. It has its item bones and texture
     fixes; spell clips are still to be mapped.
   - Effects: the Power Word: Shield bubble, Renew, Penance beams, the Flash Heal glow, Psychic Scream,
     Mass Dispel, Pain Suppression, Power Infusion and the Shadowfiend body.
   - Green heal numbers and a dampening readout.

## Open points

- The dampening start value and rate: tune so that healer games end within about 5 minutes, without
  making healers useless in the first two minutes.
- What happens at the hard limit (default: both teams lose, as today). This should rarely happen with
  dampening; watch the timeout rate.
