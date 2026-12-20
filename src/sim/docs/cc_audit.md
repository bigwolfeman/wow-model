# Crowd-control audit (2026-10-09)

What each class can do in every crowd-control state the rules can produce, checked on the real engine and the
real `wotlk335` data against AzerothCore (commit 93927ec) and the
decoded 3.3.5a `Spell.dbc`.

- Tool: `python tools/cc_matrix.py` writes `build/cc_matrix.json` and `build/cc_matrix.md` in about 2 s.
- Tests: `tests/python/test_cc_rules.py` (54 tests) and six new groups in `tests/test_engine.cpp`.

Answer to the replays question: no mage casts from inside Ice Block or Polymorph. The only actions available
there are the escapes in the tables below, the Ice Block cancel and the pets. The damage seen from a mage in Ice
Block or in Polymorph comes from the Water Elemental, Mirror Image, or bolts already in flight.

## How the matrix is made

- **Rows:** every action slot (mage 26, warrior 30, rogue 32).
- **Columns:** 26 states.
  - Stuns: Kidney Shot, Cheap Shot, Deep Freeze, Charge stun, Intercept stun.
  - Incapacitates (MOD_STUN auras whose mechanic is not STUN): Sap, Gouge, the Intimidating Shout cower.
  - Confuses: Polymorph, Blind.
  - Roots: Frost Nova, Freeze, Frostbite, Improved/Glyph of Hamstring.
  - Silences: Improved Counterspell, Garrote, Arcane Torrent.
  - Frost lockouts: Counterspell, Kick, Pummel.
  - Disarms: Disarm, Dismantle.
  - The unit's own Ice Block, Bladestorm and Evocation channel.
- **How a unit is put into a state:** the real spell, cast by an opponent through the normal decision path, or by
  the unit itself for the own states.
  - Each cell is a fresh fight with its own preparation: stealth for openers, rage, combo points, a frozen target
    for Deep Freeze, the Water Elemental.
  - The preparation is tailored to the slot under test, so that the slot's own cooldown and stance are ready.
- **Three things are recorded per cell:**
  - (a) the action-mask bit;
  - (b) the result of pressing the slot: `ok` or the `FAIL_*` code;
  - (c) the fate of the same request queued in the 400 ms spell-queue window just before the state lands.
- **Baseline:** the same fight without the CC. A cell counts as "blocked" only when the state's own failure code
  appears and the baseline did not fail that way. This keeps unrelated prerequisites from looking like crowd
  control: range, stance, combo points, a cooldown used by the setup.
- **Expected verdict:** `cc_matrix.expected()` applies AzerothCore's checks to the decoded DBC fields of the slot's
  spell and of the CC aura.
  - The checks: `Spell::CheckCasterAuras` S:7122-7280 with the escape path, `ALLOW_ONLY_ABILITY` S:5874,
    `ProhibitSpellSchool` P:10726, the weapon checks S:7584 and S:8040-8076, CHARGE while rooted S:6426, casting
    through a channel U:3866-3896, and pet casts in PetHandler.cpp.
  - The DBC fields: PreventionType, ATTR5 ALLOW_WHILE_STUNNED / FLEEING / CONFUSED, ATTR1
    IMMUNITY_PURGES_EFFECT with the spell's own immunity effects, and EquippedItemClass.
  - The aura fields: aura types, spell and effect mechanics, and school.
- **Static data check:** every slot's PreventionType, ATTR5 flags, escape immunities and weapon requirement in
  `data/rules` matches the DBC.
  - The only intended difference: Freeze, the pet's spell, has no owner prevention.
- **Size:** 1,832 cells over 63 class/state pairs.
  - 12 pairs cannot be reached. A school lockout needs a PreventionType-SILENCE cast to interrupt, and warriors and
    rogues have none (Slam is PACIFY, Shattering Throw NONE). The other cases are another class's own state.
  - 35 cells cannot be decided by any setup:
    - the rogue's openers need stealth, and every hostile aura removes it;
    - Overpower needs a dodge window;
    - Evocation is on its own cooldown inside its own channel.

## Per state: what each class can use

**Hard states.** Everything not listed is blocked, the cast fails and the mask hides it.

| State | Mage | Warrior | Rogue |
|---|---|---|---|
| Kidney Shot, Cheap Shot, Deep Freeze, Charge stun, Intercept stun | PvP trinket, Blink, Ice Block, Freeze | PvP trinket | PvP trinket |
| Sap, Gouge | PvP trinket, Ice Block, Freeze | PvP trinket, Berserker Rage | PvP trinket |
| Intimidating Shout cower | PvP trinket, Ice Block, Will of the Forsaken, Freeze | PvP trinket, Berserker Rage | PvP trinket |
| Polymorph, Blind | PvP trinket, Ice Block, Freeze | PvP trinket | PvP trinket |
| own Ice Block | Ice Block (cancels it), Freeze | – | – |
| own Bladestorm | – | Heroic Strike | – |

**Soft states.** Everything not listed stays usable.

| State | Mage | Warrior | Rogue |
|---|---|---|---|
| Roots (Frost Nova, Freeze, Frostbite, Imp./Glyph Hamstring) | nothing | Charge, Intercept | nothing |
| Silences (Improved Counterspell, Garrote, Arcane Torrent) | all 22 PreventionType-SILENCE spells, Ice Block included (contested); left: Will of the Forsaken, Freeze, Battlemaster, PvP trinket | Piercing Howl, Intimidating Shout, Thunder Clap, Demoralizing Shout | Arcane Torrent |
| Frost lockout (Counterspell, Kick, Pummel) | Frostbolt, Ice Lance, Frost Nova, Cone of Cold, Deep Freeze, Ice Block, Cold Snap, Icy Veins, Ice Barrier, Water Elemental, Frostfire Bolt, Frost Ward | – | – |
| Disarm (main hand + ranged) | nothing | the 11 weapon abilities (MS, OP, Rend, Hamstring, HS, Slam, Execute, WW, Bladestorm, Shattering and Heroic Throw) | Deadly Throw (the off-hand dagger still fits the rest) |
| Dismantle (all weapons) | nothing | the same 11 | every weapon ability (14) |
| own Evocation | nothing: a new cast interrupts the channel | – | – |

Notes:
- The PvP trinket, Will of the Forsaken, Cold Snap and Preparation stay castable when they would do nothing, for
  example the trinket against a silence or a disarm. The policy mask hides them in that case, as before. In every
  other cell the mask and the engine agree exactly.
- A queued request fires during the state and passes or fails exactly like a fresh press: 1,386 queue cells were
  run.
  - After a Counterspell, the request also meets the 4 s silence.
  - Will of the Forsaken waits for a running GCD in the queue (fixed, see below).
- The pinned table in `test_cc_rules.py` is AzerothCore's, except for the three contested Ice-Block-while-silenced
  cells.

## Mismatches found (file:line before the fix)

| # | What | Where | Status |
|---|---|---|---|
| 1 | A channel blocked every cast: `FAIL_CASTING` during Evocation. The mask was empty, and queued requests waited the whole 8 s. AzerothCore and `mechanics_time_move_auras.md` §3.10: a channel does not block a new cast, the new cast interrupts it, and the queue ignores channels. | `combat.cpp:1856`, `:1952`, `:1965` | fixed |
| 2 | Freeze (the Water Elemental's spell) was blocked by Sap, Gouge, the cower and the mage's own Ice Block. It had `USABLE_STUNNED`, and that rule only covers STUN-mechanic stuns. It worked in STUN stuns, confuse, fear and silence. Design and AzerothCore: the pet casts it and the owner's state is not checked. | `combat.cpp:35-43` + `mage_frost.json:35` | fixed |
| 3 | A hit fully absorbed by Ice Barrier, Mana Shield, a ward or Cheat Death did not break Polymorph, Sap, Gouge, Blind or the cower. AzerothCore removes TAKE_DAMAGE auras "before checking !damage (absorbed damage breaks that type of auras)". | `combat.cpp:603-631` (break only when `amount > 0`); AC `Unit.cpp:1031-1043` | fixed |
| 4 | A disarm landing during Slam or Shattering Throw did not interrupt it, so the cast still hit. AzerothCore interrupts casts that need the removed weapon. | `combat.cpp:1024-1035`; AC `Player.cpp:12928-12932` | fixed |
| 5 | Will of the Forsaken (no GCD of its own, but blocked by a running one) was never queued. A press at the end of a GCD failed and was lost. AzerothCore's queue uses the StartRecoveryCategory-133 GCD bucket. | `combat.cpp:1951`, `:1964`; AC `CharmInfo.cpp:397-411`, `PlayerUpdates.cpp:2370-2420` | fixed |
| 6 | Retaliation also skipped counterattacks while its owner was feared or confused. AzerothCore checks only `UNIT_STATE_STUNNED`. No effect with the current data: confuse auras break before procs, and no kit spell fears a player. | `combat.cpp:1221`; AC `spell_warrior.cpp:899-904` | fixed |
| 7 | Ice Block cannot be cast while silenced. The AzerothCore server allows it: its school immunity skips the silence aura in the escape path. | `combat.cpp:62` | contested, not changed |

Where the fixed code is now: `cast_permission` `combat.cpp:33-36`, `weapon_usable` `:74`, the absorbed-hit
break `:619`, the disarm interrupt `:1056`, Retaliation `:1244`, the channel `:1859-1918`, and the queue
`:1975-2000`.

## Dynamic checks (all pass; `test_cc_rules.py` part 2 and `test_engine.cpp`)

- **Interrupts.**
  - A stun, a confuse or a fear landing on a cast bar interrupts it and refunds the GCD (`Spell::cancel`). A
    channel is interrupted too, but keeps its GCD.
  - A silence interrupts only PreventionType SILENCE casts: Frostbolt yes, Slam no.
  - A lockout locks only the interrupted school or schools: a kicked Polymorph locks Arcane, and Frostbolt still
    runs; Frostfire Bolt locks Fire and Frost. A kicked Evocation is locked too and keeps its GCD.
- **Swings.**
  - No white swing during Kidney Shot, Cheap Shot, Deep Freeze, Charge or Intercept stun, Sap, Gouge, the cower,
    Polymorph or Blind, for a warrior and a rogue. A control run without the CC swings in the same geometry.
  - A feared unit does not swing (C fixture).
  - Ice Block: the mage has no auto-attack, and swings at the block come out IMMUNE.
  - Retaliation never counterattacks while its owner is stunned, and does again afterwards.
- **Movement.**
  - None while stunned, Sapped, Gouged, cowering, Deep-Frozen or rooted, even with a move key held.
  - Turning works only when rooted.
  - Blind wanders at 1.0 yd/s (walk speed 2.5 with Blind's -60 %) inside the ±2 yd box; Polymorph wanders likewise
    (existing test).
  - Fear flees from its source whatever is pressed (C fixture).
- **Damage breaks.**
  - Gouge breaks on a Rupture tick, and Blind on a hit that Ice Barrier absorbs whole.
  - Kidney Shot does not break on damage.
  - Frost Nova breaks after 2652 damage taken, absorbed damage not counted.
- **Ice Block.** Only the cancel is castable. The PvP trinket, Blink, Will of the Forsaken, Cold Snap and
  Counterspell fail `FAIL_STUNNED`. Hypothermia stays after the cancel.
- **Pets.**
  - The Water Elemental keeps casting Waterbolt and takes the Freeze command while the mage is Kidney-Shotted,
    Sapped, polymorphed or in Ice Block. Mirror Image keeps casting through a stun.
  - This is by design: pets are separate units in WoW, and here they are abstract auras that cannot be controlled.
    AzerothCore checks the pet, not the owner (PetHandler.cpp:60-125, 330-420, 1011-1083).
- **Bladestorm.** Only Heroic Strike can be used, and it replaces a swing during Bladestorm. Mortal Strike, the
  trinket, Berserker Rage, stances and Intercept fail.
- **Escapes.** The PvP trinket, Blink, Ice Block, Will of the Forsaken and Berserker Rage work in exactly the
  states of `mechanics_v2.md` §3.6, as the tables above show. Each one removes the state it escapes.
- **2v2.** For a stunned warrior and a polymorphed mage in a 2v2:
  - the ability masks are identical for both target choices and match the duel matrix;
  - the scripted bots and the random bot pick only what the engine allows.
- **Bots.** They select with `try_cast(dry_run)`, the same gate as the mask, and act through `apply_decision`, the
  same path as the agents.

## Bugs fixed, with their regression tests

Each test fails on the pre-audit DLL. On the old engine, `test_cc_rules.py` has 6 failures and the new C groups
have 18 failing checks.

1. Casting through a channel (#1).
   - Code: `try_cast_impl` lets a cast start during a channel and cancels the channel first. The queue counts only
     a cast bar as busy.
   - Tests: C `test_cast_through_a_channel`; pytest `test_the_engine_follows_the_pinned_matrix` (Evocation column)
     and `test_a_queued_request_meets_the_same_rules`.
2. Pet command (#2).
   - Code: Freeze is marked `PET_AI` in the data, and `cast_permission` returns OK for the pet's spells. Pet spells
     also skip the owner's lockout, Bladestorm and cast-bar checks, and do not break the owner's channel.
   - Side effect: Freeze no longer gets the mage's Shatter crit against frozen targets.
   - Tests: C `test_pet_spell_ignores_the_owner_state`; pytest `test_pets_keep_acting_while_the_mage_is_controlled`
     and the matrix.
3. Absorbed hits break TAKE_DAMAGE CC (#3).
   - Tests: C `test_absorbed_hit_breaks_take_damage_cc`; pytest
     `test_take_damage_cc_breaks_on_dot_ticks_and_absorbed_hits_but_stuns_do_not`.
4. A disarm interrupts weapon casts and refunds the GCD (#4).
   - Tests: C `test_disarm_interrupts_a_weapon_cast` (an off-hand weapon keeps a rogue cast going); pytest
     `test_a_disarm_interrupts_a_slam_and_refunds_its_gcd`.
5. Will of the Forsaken waits in the queue (#5).
   - Tests: C `test_gcd_blocked_spell_waits_in_the_queue`; pytest
     `test_will_of_the_forsaken_queued_at_the_end_of_a_gcd_breaks_the_cower`.
6. Retaliation's condition (#6).
   - Test: C `test_owner_free_procs_stop_only_while_stunned`.

**Unchanged:** the ABI version (8), every struct, the enums, and the observation layout (893 duel and 1704 arena
features, names identical).

**Changed:** the behaviour fingerprint, re-saved: `7d7cbb46…` → `e6fafcb1…`.
- **Scripted-bot duels:** only fix 3 changes behaviour. In 1 of 480 rogue mirrors, a hit that Cheat Death absorbs
  whole now breaks Blind. Fix 2 changes only hashed mask bits there.
- **Random and masked-action play:** every fix changes it.

The rented boxes need the new build and a trainer restart to get the fixes. The checkpoints stay compatible, and
no migration is needed.

## Not changed, noted

- **Intimidating Shout in 2v2.** The real fear on the other enemies within 8 yd (5246 effects 1 and 2:
  MOD_FEAR plus 25 % speed, 2652 cap) is not modelled; only the explicit target cowers. No spell in the kits
  fears a player, so `AE_FEAR` never happens with the real data. This only matters for 2v2 compositions with a
  warrior; training uses rogue+mage.
- **Fear movement** is simplified. It flees continuously and turns every 1 s within ±90° of straight away.
  AzerothCore flees in legs of up to 30 yd, pausing 0.8–1.5 s between legs. Unused with the current data.
- **Auto-attack after a fear or Polymorph ends** resumes by itself. AzerothCore clears MELEE_ATTACKING, so the
  player must restart it, which players do at once. Agents have no attack action.
- **Bladestorm** cannot be cancelled (there is no action for it). A disarm ends it at once; AzerothCore ends it at
  the next tick, within 1 s.

## Open questions (contested 3.3.5a behaviour, left as is)

For each: what the engine does, the DBC and AzerothCore evidence, and the era sources.

The era sources are 3.x-dated Wowhead comments (`wowhead.com/wotlk/spell=<id>`, comment id and date), WoWWiki
revisions (`warcraft.wiki.gg/wiki/<page>?oldid=<n>`) and patch notes. All are player-written except the patch
notes.

They all point to one rule, which is also AzerothCore's escape path: a spell can be cast through a CC when it
grants immunity to that CC. Blizzard's own 3.x notes apply it:
- 3.0.8: Will of the Forsaken "is no longer useable while disoriented";
- 3.2.0: Pain Suppression can no longer be cast under Incapacitate;
- 3.2.2: Thunderstorm and Shamanistic Rage can no longer be used while Sapped or Incapacitated.

1. **Ice Block out of Polymorph, Sap, Gouge, Blind (and stuns, fear). Engine: allowed.**
   - DBC 45438:
     - `ATTR1_IMMUNITY_PURGES_EFFECT`;
     - SCHOOL_IMMUNITY 1 and 126, so every school;
     - `ATTR7 0x100000`. AzerothCore names it NO_CLIENT_FAIL_WHILE_STUNNED_FLEEING_CONFUSED, but its comment
       says "Unknown attribute 20@Attr7, Invulnerability related?" (`SharedDefines.h:649`).
   - AzerothCore: `Spell.cpp:7137-7147` builds the school immunity, and `:7223-7226` skips every aura whose school
     it covers. Every aura has a school, so the cast is allowed.
   - For:
     - Wowhead #360212, 12 Nov 2008: "Ice block can be used during all stuns, polys, silences, and fears/horrifies".
     - #373580, 22 Dec 2008: "ice block breaks most incapacitates etc like sap".
     - #581848, 26 Jan 2009: "works against almost all player-applied CCs, with the exception of Cyclone".
     - WoWWiki Ice Block, oldid 2515429, 26 Dec 2008: "This includes polymorph and all of a Rogue's stuns".
   - Against: #360212 continues "However, incapacitation (i.e. gouge) and counterspells lock this out".
   - Nothing found for Blind or the cower specifically.
2. **Ice Block while silenced. Engine: blocked (FAIL_SILENCED).** The engine follows an assumed client rule that
   greys PreventionType-SILENCE spells out.
   - The AzerothCore server allows it: `Spell.cpp:7204-7207` sets SILENCED, and then the escape path skips the
     silence aura through the school immunity.
   - The DBC's ATTR7 flag names stunned, fleeing and confused, not silenced. That is the only hint for the
     client rule.
   - For allowing:
     - Wowhead #28706, 20 Mar 2008 (TBC, rated +17): "Flat silences will not stop the mage from ice blocking.
       However, if your frost school gets locked out, then no you cannot use ice block."
     - #360212, Nov 2008: "... silences".
     - MMO-Champion thread 630290, Jan 2009, post 16: "Iceblock and Divine Shield CAN be used while silenced ...
       CAN NOT be used while the cooldown/lockout is in effect".
     - WoWWiki Talk:Ice Block, 19 Aug 2009: "you can cast Ice Block while silenced".
   - Against: Wowhead #324619, Feb 2008, rated +1: "no"; MMO-Champion post 6: "strangulate does block bubble and
     ice block".
   - Assessment:
     - The weight of the evidence is for allowing it through a plain silence (Garrote, Improved Counterspell's
       silence, Arcane Torrent).
     - A Frost lockout still blocks it. The engine already does this: Ice Block is Frost and PreventionType
       SILENCE.
   - What a change would take:
     - Let `cast_permission` (`combat.cpp:66`) skip a silence aura covered by the spell's own immunity, as
       AzerothCore's escape path does.
     - Change the three CONTESTED cells in `test_cc_rules.py`.
     - Re-save the fingerprint.
3. **Berserker Rage out of Sap or Gouge. Engine: allowed.**
   - DBC 18499: `ATTR1_IMMUNITY_PURGES_EFFECT` with MECHANIC_IMMUNITY FEAR, KNOCKOUT and SAPPED; no ATTR5 or
     ATTR7 flags.
   - AzerothCore skips the Sap aura (SAPPED) and the Gouge aura (KNOCKOUT).
   - Era: patch 3.2.0, "[Berserker Rage]: Tooltip clarified to indicate this ability breaks existing [Fear],
     [Sap], and Incapacitate effects". Wowhead #364824, Nov 2008: "Yes, it does break fears and incapacitate
     effects."
   - Well supported.
4. **Will of the Forsaken out of the cower. Engine: allowed.**
   - DBC 7744: `ATTR1_IMMUNITY_PURGES_EFFECT` with MECHANIC_IMMUNITY FEAR, SLEEP and CHARM.
   - The cower 20511 is a MOD_STUN with spell mechanic FEAR, so AzerothCore skips it. Its own comments call 20511
     a "fear-mechanic stun" (`Spell.cpp:7179`).
   - Era:
     - Wowhead #627266, 1 Mar 2009, lists Intimidating Shout among what WotF cancels, without separating the cower
       from the fear.
     - A 2007 comment says the shout's effects are "ALL fear, even the main target".
     - Patch 3.0.8 removed WotF's use while disoriented, consistent with the same rule.
   - No source addresses the primary target directly.
5. **Blink out of Deep Freeze. Engine: allowed.**
   - DBC 1953: `ATTR1_IMMUNITY_PURGES_EFFECT` with MECHANIC_IMMUNITY STUN and ROOT, plus `ATTR7 0x100000`.
   - Deep Freeze 44572 is MOD_STUN with effect mechanic STUN, so AzerothCore skips it.
   - Era:
     - Wowhead #409228 on Deep Freeze, 17 Oct 2008: "Mages can Blink out of this. Tested and confirmed by dueling
       other mages on LIVE server 3.0.2."
     - #68800, Dec 2008: not out of Gouge, Blind, Repentance, Sap or Polymorph, which matches the engine.
     - Patch 3.1.2: rank-2 Maim "is properly considered a stun and can be escaped by [Blink]".
   - Well supported.
6. **Pet commands while the owner is controlled. Engine: allowed in every state (since this audit).**
   - Before the audit, Sap, Gouge, the cower and Ice Block blocked them. The fix follows the stated design and
     AzerothCore: `PetHandler.cpp` never checks the owner's state.
   - Era:
     - WoWWiki Summon Water Elemental, oldid 2403443, Jul 2010: "The Freeze ability can be cast and targeted at
       any time, which includes during a cast and while Ice Blocked."
     - Wowhead #785106 on Spell Lock, Jul 2009: usable "while the warlock is silenced or stunned and the felhunter
       is not".
     - Patch 1.3.0: "You can issue pet commands while you are stunned, fleeing, etc."
   - To make Freeze an ordinary mage spell, blocked by every CC, remove `PET_AI` from it in `mage_frost.json`.
     The pre-audit partial behaviour came from the flags `USABLE_STUNNED`, `USABLE_FEARED` and `USABLE_LOC`.
7. **PvP trinket inside Ice Block. Engine: fails (FAIL_STUNNED).**
   - Ice Block's MOD_STUN carries spell mechanic IMMUNE_SHIELD. That mechanic is neither in the ALLOW_WHILE_STUNNED
     set {STUN, FREEZE, HORROR} (`Spell.cpp:7175`) nor in the trinket's loss-of-control mask
     (`SharedDefines.h:1354`).
   - AzerothCore and TrinityCore both return SPELL_FAILED_STUNNED.
   - No 3.x source found either way; the 3.x buff text reads "Cannot attack, move or use spells".

## The priest (ABI 11)

`tools/cc_matrix.py` now covers four classes and 29 states: the priest as a victim in every state, the priest's Psychic
Scream as a fear state on every class, Holy lockouts (the priest's Flash Heal kicked, countered or pummelled) and the
priest's own Penance channel. Facts from the 12340 Spell.dbc: every priest spell is PreventionType SILENCE; only Pain
Suppression has ATTR5_ALLOW_WHILE_STUNNED, which AzerothCore honours with the Glyph of Pain Suppression (in the build)
and only in STUN / FREEZE / HORROR stuns. The mage's Spellsteal is Arcane, SILENCE.

| State | Priest can use | Others under the priest's fear |
|---|---|---|
| Kidney Shot, Cheap Shot, Deep Freeze, Charge and Intercept stuns | Pain Suppression, PvP trinket | |
| Sap, Gouge, the cower, Polymorph, Blind | PvP trinket | |
| Psychic Scream (fear) | PvP trinket | mage: Ice Block, Will of the Forsaken, Freeze, trinket; warrior: Berserker Rage, trinket; rogue: trinket |
| Silences | the trinkets only | |
| Holy lockout | Inner Focus (Physical), Shadow Word: Pain / Death, Psychic Scream, Shadowfiend, Arcane Torrent, trinkets | |
| Disarm, Dismantle, roots | everything | |
| own Penance | everything (a new cast ends the channel) | |

Result: the same three findings as before (Ice Block while silenced, contested), nothing for the priest. Hidden channel
auras (Penance's) log no aura events, so the queue test reads the channel's cast start instead.
Pinned in `tests/python/test_cc_rules.py`; the interactions of priest.md §10.1 (Psychic Scream against Bladestorm,
Berserker Rage and Will of the Forsaken, Fear Ward against Blind and the shout, the SW:D poly break, Cloak against the
priest's DoTs, Spellsteal's chances, Mass Dispel against Ice Block) in `tests/python/test_control_2b.py`.
Not reachable in the duel matrix: Intimidating Shout's area fear (it needs a third unit; covered in
`test_control_2b.py`).
