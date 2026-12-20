# Class mechanics spec: Frost Mage and Arms Warrior (AzerothCore 3.3.5a)

**Scope:** class-specific spell and talent behaviour for a standalone 1v1 duel simulator (level 80 vs level 80, Frost Mage vs Arms Warrior). Generic damage, hit-table and stat formulas are in `mechanics_damage_stats.md`. Time, casting, movement, generic aura handling and the full DR tables are in `mechanics_time_move_auras.md`. This file repeats generic engine rules only where a class mechanic depends on them.

**Source:** `azerothcore-wotlk`, HEAD `93927ec9477f` (2026-10-07, "chore(DB): import pending files"). I only read and grepped the code. Nothing was built or run.

**How the SQL values were obtained.** `data/sql/base/db_world/*.sql` already contains every update up to `2026_06_01_01.sql` (see `DB/updates.sql`). I replayed the 483 later files in `data/sql/updates/db_world/` (`2026_06_01_02` … `2026_10_07_03`) on top of the base dump with a small script, in file-name order. `pending_db_world/` holds no SQL. Every `[SQL]` value below is the **effective** value after that replay. None of the replayed updates touched a row quoted here, except where noted.

**Tags**

| Tag | Meaning |
|---|---|
| `[CODE]` | Verified in C++ source (file:line given). |
| `[SQL]` | Verified in the effective world-DB table (table name given). |
| `[DBC]` | Lives only in client `Spell.dbc` (or the linked SpellDuration/CastTimes/Radius/Range DBCs). Not in the repo. The field names to fill are the `spell_dbc` column names (that schema mirrors `Spell.dbc` 3.3.5.12340). |
| `[INFER]` | My inference from code structure, or 3.3.5 tooltip knowledge. Not verified. Treat as a hint only. |

**Path abbreviations**

| Abbrev. | File |
|---|---|
| `SMg` | `src/server/scripts/Spells/spell_mage.cpp` |
| `SWr` | `src/server/scripts/Spells/spell_warrior.cpp` |
| `U` / `U.h` | `src/server/game/Entities/Unit/Unit.cpp` / `Unit.h` |
| `SS` | `src/server/game/Entities/Unit/StatSystem.cpp` |
| `S` | `src/server/game/Spells/Spell.cpp` |
| `SE` | `src/server/game/Spells/SpellEffects.cpp` |
| `SI` | `src/server/game/Spells/SpellInfo.cpp` |
| `SM` / `SM.h` | `src/server/game/Spells/SpellMgr.cpp` / `SpellMgr.h` |
| `SIC` | `src/server/game/Spells/SpellInfoCorrections.cpp` |
| `SA` | `src/server/game/Spells/Auras/SpellAuras.cpp` |
| `SAE` | `src/server/game/Spells/Auras/SpellAuraEffects.cpp` |
| `DB/` | `data/sql/base/db_world/` |

---

## 0. Things to know before reading the per-spell sections

1. **No spell in this document has a `spell_dbc` override row.** I checked every ID listed in sections 2 and 3 against the effective `spell_dbc` table (4,491 rows). So all base numbers (damage, durations, cooldowns, costs, proc flags/chance/charges, class masks) come from client `Spell.dbc`. The only exceptions are the few C++ overrides in `SIC`, which are quoted where they apply.
2. **The proc system is the TrinityCore "QAston" system,** ported in `UPD/2026_02_18_01.sql`. Only `spell_proc` is read: `SM:2006-2013`. The legacy `spell_proc_event` table still exists in `DB/` but nothing in `src/` reads it. Ignore it.
3. **`spell_proc` zero values mean "use the DBC value"** `[CODE] SM:2078-2084`:
   - `ProcFlags = 0` → DBC `ProcTypeMask`.
   - `Charges = 0` → DBC `ProcCharges`. `SIC` corrections are already applied at that point: `World.cpp:413` (corrections) runs before `World.cpp:503` (procs).
   - `Chance = 0` and `ProcsPerMinute = 0` → DBC `ProcChance`.
   - A negative `SpellId` applies the row to every rank (`SM:2028-2049`, `2069-2152`).
4. **Auras with no `spell_proc` row can still proc.** This applies when the aura has a "trigger" aura type and DBC `ProcTypeMask` ≠ 0. A default entry is then generated (`SM:2159-2289`):
   - Family mask = OR of the trigger effects' `EffectSpellClassMask`.
   - `SpellTypeMask` = DAMAGE only for ROOT/STUN/FEAR/CONFUSE/TRANSFORM (`SM:1996-2001`); ALL otherwise.
   - Phase = HIT. HitMask = default. Chance = DBC `ProcChance`. Cooldown = 0. Charges = DBC `ProcCharges`.
   - `PROC_ATTR_TRIGGERED_CAN_PROC` is set only for "always-triggered" aura types (root, stun, fear, confuse, transform, override-class-script, …: `SM:1986-1994`), and for PROC_TRIGGER_SPELL/DAMAGE auras whose proc flags include TAKEN flags (`SM:2195-2211`).
   - Frostbite, Blood Frenzy, Juggernaut's buff, Frost Nova's damage-break and similar mechanics depend on this path.
5. **Many talent IDs are never referenced by class or core logic.** I grepped `src/` and the spell tables. The only hits were unrelated constants such as quest/NPC/criteria IDs, or NPC scripts that cast Blink. This covers Bladestorm 46924, Deep Freeze 44572, Endless Rage 29623, Anger Management 12296, Improved Charge 12285/12697, Improved Overpower 12290/12963, Blood Frenzy 29836/29859, Permafrost 11175/12569/12571, Ice Shards 11207/12672/15047, Shatter 11170/12982/12983, Frostbite 11071/12496/12497, Hamstring 1715 and Blink 1953. The code reaches them by family flags, spell icon or aura type, or they are pure DBC. The IDs were cross-checked with `spell_ranks` / `spell_proc` / `spell_script_names` where they occur. Talent rank chains come from `Talent.dbc` at load time (`SM:1279-1282`, `LoadSpellTalentRanks`), not from `spell_ranks`.

---

## 1. Engine rules the class mechanics rely on

### 1.1 Spell timeline (`Spell::_cast` → hit → finish)

| Step | What happens | Where |
|---|---|---|
| 1 | `PrepareTriggersExecutedOnHit`: snapshot of the caster's `SPELL_AURA_ADD_TARGET_TRIGGER` auras that affect this spell. Chance = the aura's base amount. | `S:4026`, `S:9130-9204` |
| 2 | **Launch phase.** For every target, all `SCHOOL_DAMAGE` and `WEAPON_DAMAGE` effects are computed at `SPELL_EFFECT_HANDLE_LAUNCH_TARGET`, with all done **and** taken modifiers. The crit roll also happens here (`SpellDoneCritChance` → `SpellTakenCritChance`). | `S:4069`, `S:8582-8658`, `S:8660-8726`, `SE:333`, `SE:3534` |
| 3 | **CAST-phase procs**, only for non-triggered spells. The victim pointer is null. hitMask = NORMAL plus CRIT if any target pre-rolled a crit. | `S:4088-4124` |
| 4 | If `Speed > 0` and the spell is not channeled, the hit is delayed by `floor(max(dist, 5) / Speed × 1000)` ms. Miss/resist/reflect was already rolled when the target was added, i.e. at cast completion: targets are selected in `_cast`. | `S:2461-2489`, `S:4008-4009`, `S:4127-` |
| 5 | **Hit.** `DoSpellHitOnUnit` applies auras (with DR) → `CalculateSpellDamageTaken` (armor, block, crit multiplier, resilience, absorb/resist) → `DealSpellDamage` → **HIT-phase procs** (attacker and victim) → `DoTriggersOnSpellHit` (`ADD_TARGET_TRIGGER` rolls, deliberately *after* damage). | `S:2627-3080` (`2744`, `2882-2976`, `2962-2967`, `3074`), `S:3350-3417` |
| 6 | **Finish.** Combo points are consumed (`m_needComboPoints`). **FINISH-phase procs.** | `S:4394-4473` (`4400-4404`, `4434-4472`) |

**Consequence for frost.** The Ice Lance ×3 multiplier and Shatter's crit bonus are evaluated at **launch**. The frozen state when the projectile lands does not matter (see 2.2 and 2.6).

### 1.2 Proc evaluation (summary)

- **Event filter** `[CODE] SM:875-945`, checked in order:
  1. `ProcFlags`.
  2. `SchoolMask`.
  3. Family name and flags (spell events only).
  4. `SpellTypeMask` (spell and periodic events).
  5. `SpellPhaseMask` (done-spell events).
  6. `HitMask`: the default is NORMAL|CRIT for taken and NORMAL|CRIT|ABSORB for done. At CAST phase the HitMask is checked only if explicitly set.
- **`Aura::GetProcEffectMask`** `[CODE] SA:2228-2362`:
  - An aura never procs from a spell it triggered itself.
  - **Triggered spells cannot proc an aura** unless that aura has `SPELL_ATTR3_CAN_PROC_FROM_PROCS` (DBC) or `PROC_ATTR_TRIGGERED_CAN_PROC (0x2)`. Auto-attacks and kill/death events are exempt (`SA:2246-2253`). This applies to victim-side auras too, e.g. Second Wind (3.11).
  - It also needs charges > 0, no proc cooldown, conditions, script checks, at least one effect passing `CheckEffectProc`, and finally `roll_chance_f(CalcProcChance)` (`SA:2364-2401`; PPM handling at `SA:2371-2390`).
- **When a proc fires** (`SA:2207-2226`): an AuraScript `DoPrepareProc` may `PreventDefaultAction()`. If it does not, the aura loses 1 charge and **the ICD starts now** (`now + Cooldown`). A proc that fails its roll does not start the ICD, unless the spell has `SPELL_ATTR2_PROC_COOLDOWN_ON_FAILURE` (`U:12479-12481`).
- **Charges.** The aura is removed when charges reach 0 (`SA:2424-2436`). Max charges at create/refresh = `spell_proc.Charges` (after the DBC fallback), modified by `SPELLMOD_CHARGES` (`SA:996-1006`).
- **`PROC_TRIGGER_SPELL` / `DUMMY` default handler** (`SAE:1305-1308`, `6918-6933`): the aura owner casts `EffectTriggerSpell` on "the other party" (`target = owner == actor ? actionTarget : actor`). The aura effect is passed as `triggeredByAura`.
- **Proc attribute bits** (`SM.h:276-282`): 0x1 REQ_EXP_OR_HONOR, 0x2 TRIGGERED_CAN_PROC, 0x4 REQ_MANA_COST, 0x8 REQ_SPELLMOD (the charge drops only if the spell actually used this aura's spellmod), 0x10 USE_STACKS_FOR_CHARGES, 0x80 REDUCE_PROC_60, 0x100 CANT_PROC_FROM_ITEM_CAST.
- **Flag reference** (`SM.h:108-271`):

| ProcFlags | Value | SpellTypeMask | Value | SpellPhaseMask | Value | HitMask | Value |
|---|---|---|---|---|---|---|---|
| DONE_MELEE_AUTO_ATTACK | 0x4 | DAMAGE | 1 | CAST | 1 | NORMAL | 0x1 |
| DONE_SPELL_MELEE_DMG_CLASS | 0x10 | HEAL | 2 | HIT | 2 | CRITICAL | 0x2 |
| DONE_SPELL_NONE_DMG_CLASS_NEG | 0x1000 | NO_DMG_HEAL | 4 | FINISH | 4 | DODGE | 0x10 |
| DONE_SPELL_MAGIC_DMG_CLASS_POS | 0x4000 | | | | | PARRY | 0x20 |
| DONE_SPELL_MAGIC_DMG_CLASS_NEG | 0x10000 | | | | | IMMUNE | 0x100 |
| DONE_PERIODIC | 0x40000 | | | | | ABSORB | 0x400 |
| TAKEN_PERIODIC | 0x80000 | | | | | REFLECT | 0x800 |
| TAKEN_DAMAGE | 0x100000 | | | | | | |

### 1.3 Spell-power coefficients and level penalty `[CODE]`

`Unit::SpellDamageBonusDone` (`U:8507-8679`):

- **Coefficient lookup.**
  - The coefficient defaults to DBC `EffectBonusMultiplier_N`.
  - A `spell_bonus_data` row for the spell or its rank 1 overrides it (`SM:947-961`). Use `direct_bonus` for direct damage and `dot_bonus` for DoT.
  - With no row, `DmgClass NONE` spells get no SP at all (`U:8651-8656`).
- **Coefficient modifiers.** The coefficient is ×100, passed through `SPELLMOD_BONUS_MULTIPLIER`, then ÷100 (`U:8663-8667`). This is how Empowered-Frostbolt-type talents act `[INFER]`.
- **Level penalty.** The SP part is multiplied by `CalculateLevelPenalty` (`U:3230-3249`): `min(1, (SpellLevel+6)/casterLevel)` × (−3.75 %/level below 20). It is **1.0** for every max-rank spell at level 80.
- **Attack-power part.** `ap_bonus` / `ap_dot_bonus` × total melee AP (ranged AP for ranged-weapon spells).
- **Final value:**

  ```text
  (base + SP·coeff·penalty + AP part) × DoneTotalMod     (U:8673)
  ```

  then `SPELLMOD_DAMAGE` (direct) or `SPELLMOD_DOT` (DoT). `DoneTotalMod` comes from `SpellPctDamageModsDone` (`U:8179-8505`), which holds the class multipliers such as Ice Lance (2.2).
- **Taken side.** `SpellDamageBonusTaken` (`U:8681-8781`) multiplies by `MOD_DAMAGE_PERCENT_TAKEN`(school), `MOD_DAMAGE_FROM_CASTER`, and the max/min `MOD_MECHANIC_DAMAGE_TAKEN_PERCENT` (bleed for Trauma). It is a no-op for white `DIRECT_DAMAGE`.

### 1.4 Weapon-damage abilities (Mortal Strike, Overpower, Slam, …) `[CODE]`

`Spell::EffectWeaponDmg` (`SE:3528-3870`), with `Player::CalculateMinMaxDamage` (`SS:544-623`) and `Unit::GetAPMultiplier` (`U:13239-13262`). The formula is written out in 3.2.

### 1.5 Crit multipliers `[CODE]`

- **Magic** (`U:9161-9198`, `SpellCriticalDamageBonus`):

  ```text
  b = dmg + dmg/2                                           (int)
  b ×= 1 + ΣMOD_CRIT_DAMAGE_BONUS(school)%                  (e.g. meta gem)
  bonus = b − dmg
  bonus ×= 1 + SPELLMOD_CRIT_DAMAGE_BONUS%                  (Ice Shards)
  result = dmg + bonus
  ```

- **Melee/ranged spells** (`U:1548-1578`): `b = 2·dmg`, × (1 + victim `ATTACKER_MELEE_CRIT_DAMAGE`% + `MOD_CRIT_DAMAGE_BONUS`% + `CRIT_PERCENT_VERSUS`%). The bonus portion is then × (1 + `SPELLMOD_CRIT_DAMAGE_BONUS`%) (Impale). The order is confirmed by `src/test/server/game/Spells/SpellCritDamageBonusOrderTest.cpp`.
- **Resilience** is applied after the crit multiplier (`U:1594-1610`, `U:1623-1631`; `ApplyResilience` at `U:14815`).
- **Spell crit chance vs players.** Resilience reduces crit chance **before** class-script bonuses such as Shatter are added (`U:8966-8979`, then `U:8980-9016`). So Shatter's +50 is not reduced by resilience.
- **DoTs never crit** unless an `ABILITY_PERIODIC_CRIT` aura affects them, or the spell is Rupture (`SAE:1073-1104`). Rend and Deep Wounds therefore cannot crit.

### 1.6 Aura states used by these classes `[CODE]`

- **`AURA_STATE_FROZEN`** (=4) is set on a unit while it has any aura whose spell is **frost school** and has a `MOD_STUN` or `MOD_ROOT` effect (`SI:2045-2049`; registration and apply at `U:4515-4516`, `U:4549-4555`; removal at `U:4611-4618`).
  - It is **not per-caster** (`SharedDefines.h:1306-1307`): any frost root or stun counts, from any source.
  - Frozen sources in this matchup: Frost Nova, Frostbite 12494, Water Elemental Freeze 33395, Shattered Barrier 55080, Deep Freeze 44572.
  - Improved Hamstring 23694 is physical and does **not** freeze.
- **HEALTHLESS_20 / HEALTHLESS_35 / HEALTH_ABOVE_75** are refreshed every `Unit::Update` (`U:638-640`). The tests are `HealthBelowPct(20)` and `HealthAbovePct(75)`.
- **`Unit::HasAuraState(state, spell, caster)`** (`U:7434-7458`) returns **true** if the *caster* has a `SPELL_AURA_ABILITY_IGNORE_AURASTATE` (262) aura whose class mask matches `spell` (`U:7438-7443`). This is how Fingers of Frost, Sudden Death and Taste for Blood work.
- In `CheckCast`, the same aura also clears the combo-point requirement. If its `MiscValue == 1` it also clears the "not in combat" requirement (`S:5949-5967`), which is how Juggernaut works.
- `SpellInfo::CheckTarget` uses `HasAuraState(TargetAuraState, this, caster)` (`SI:1850-1855`).

### 1.7 Crowd control broken by damage (Frost Nova, Frostbite, Freeze, Improved Hamstring root, Polymorph, fears) `[CODE]`

Two independent mechanisms exist. Which one applies to a given spell depends on DBC flags.

1. **`AuraInterruptFlags & AURA_INTERRUPT_FLAG_TAKE_DAMAGE`** (DBC). Any damage removes the aura (`U:1031-1043`), except damage from the same spell ID and spells with `SPELL_ATTR4_DAMAGE_DOESNT_BREAK_AURAS`. Absorbed damage also counts.
2. **Damage cap** (only if the CC spell has DBC `ProcTypeMask ≠ 0` and no `PROC_TRIGGER_SPELL` effect) `SAE:489-523`:

   ```text
   amount = CreatureBaseStats(casterLevel, WARRIOR).BaseHealth[WotLK] / 4.75     (SAE:507)
   ```

   - The level-80 warrior `basehp2` is **12600** (`DB/creature_classlevelstats.sql:369`), so the cap is **2652** (int truncation of 2652.63).
   - Glyph-type override-class-script auras with `MiscValue 7801` add their amount as a percent (`SAE:508-519`): Glyph of Fear, and per the comment Glyph of Frost Nova.
   - On each proc the damage is subtracted. The aura is removed at ≤ 0 (`SAE:6908-6916`).
   - The proc requires damage > 0, so absorbed hits do not count (`SAE:1211-1213`).
   - The CC spell's own damage at application is ignored (`SAE:1215-1222`).
   - The generated proc entry has TRIGGERED_CAN_PROC and SpellTypeMask = DAMAGE (§0.4), so DoT ticks and proc damage count if the DBC `ProcTypeMask` includes the matching TAKEN flags.
   - The e2e test `e2e/suites/spells/aura/aura_e2e_test.go:90-99` confirms this live for Fear 6215, threshold "≈ 2648".

### 1.8 Class-relevant DR assignments `[CODE] SM:107-292`

Full DR mechanics are in `mechanics_time_move_auras.md`. In short: levels are 100 % → 50 % → 25 % → immune, reset 15 s after the last aura of the group fades (`U:11353-11391`, `U:11393-11470`). Listed groups get a 10 s cap in PvP (`SM:324-401`, `U:11403-11413`).

| Spell | DR group | Type | 10 s PvP cap | Line |
|---|---|---|---|---|
| Frostbite root 12494 | ROOT | player | yes | `SM:140-141` |
| Shattered Barrier 55080 | ROOT | player | yes | `SM:143-144` |
| Improved Hamstring root 23694 | ROOT (shared with Frostbite) | player | yes | `SM:162-163` |
| Frost Nova, Water Elemental Freeze (SpellIconID 193) | CONTROLLED_ROOT | player | yes | `SM:148-150` |
| Deep Freeze (SpellIconID 2939 and SpellVisual 9963) | CONTROLLED_STUN | all | yes | `SM:145-147` |
| Charge Stun (warrior family flag [0] 0x01000000) | CHARGE | all | **no** | `SM:164-166`, `SM:303`, `SM:379-401` |
| Hamstring (warrior [0] 0x2) | LIMITONLY (no DR, duration capped at 10 s vs players) | none | yes | `SM:158-160` |
| Frostbolt, Cone of Cold, Hamstring snares | none (the mechanic fallback has no SNARE case) | | no | `SM:265-291` |
| Unlisted stun/root | STUN/ROOT if triggered by an aura (`m_triggeredByAuraSpell`), else CONTROLLED_STUN/ROOT | | yes | `SM:282-287`, `S:3197` |
| Polymorph (mechanic) | DISORIENT | player | yes | `SM:273-274` |
| Intercept stun 20253 | CONTROLLED_STUN by fallback, **unless** its DBC family flags include 0x01000000 (then CHARGE) | | | `[DBC]` |

### 1.9 Aura refresh, DoT "rolling" and munching `[CODE]`

**Refresh.** Recasting the same aura from the same caster does `_TryStackingOrRefreshingExistingAura` (`U:4386-4443`): the base points are overwritten with the new values, then `ModStackAmount(+1, periodicReset)` runs (`SA:1056-1092`). That call:
- recalculates the amounts through `CalculateAmount`, including script hooks such as Rend's (`SA:1045-1047`);
- resets the duration to the new max and resets the tick counters (`SA:915-942`, `944-963`);
- resets the charges to max (`SA:1084-1086`).

`periodicReset` = `StackAmount < 2 && !TRIGGERED_NO_PERIODIC_RESET` (`S:3245`), so it is true for normal casts. With `periodicReset` the next tick comes one full amplitude after the refresh (`SAE:662-687`). Without it, PERIODIC_DAMAGE auras keep their tick phase.

**Rolling** (`Unit::CastDelayedSpellWithPeriodicAmount`, `U:15857-15875`, used by Deep Wounds and Ignite):

```text
add = new_per_tick_base
if existing aura (same caster, same spell, same effect):
    add += old.OldAmount * max(totalTicks - ticksDone, 0) / totalTicks
    # OldAmount = per-tick base before caster bonuses (SAE:553-554)
cast spell with BasePoints0 = add            # refreshes duration and tick timer
```

So the remaining damage is spread over the new full duration and nothing is lost.

**Munching.** `MunchingBlizzlike.Enabled` defaults to 1 (`WorldConfig.cpp:535`, `worldserver.conf.dist:4780-4784`). When the target is another unit, the re-cast is delayed to the next **400 ms boundary** of the caster's event clock: `CalculateQueueTime(400)` = `400 − (t mod 400)`, `EventProcessor.cpp:164-167`; `AuraMunchingQueue`, `U:15823-15855`. If two crits land in the same window, both read the same old aura. The later application overwrites the earlier one, so the earlier crit's new damage is lost.

### 1.10 Snares `[CODE]`

Only the strongest `MOD_DECREASE_SPEED` applies (`U:11035-11038`). Frostbolt, Cone of Cold, Hamstring and Piercing Howl do not stack. The strongest one wins.

### 1.11 Rage `[CODE] U:15675-15706`

```text
c = 0.0091107836·L² + 3.225598133·L + 4.2652911;  if L > 70: c += 13.27·(L − 70)
# L = 80 → c = 453.322

attacker (only white DIRECT_DAMAGE swings: U:1116-1136;
          also fully blocked/dodged/parried swings, U:2087-2096; absorbed: U:1146-1147):
    r   = dmg / c × 7.5
    f   = uint32(attackTime_s × 3.5) for main hand (× 1.75 off hand)   # U.h:923-926; note truncation
    f  *= 2 on a crit                                                  # U:1127-1128
    add = min((r + f) / 2, 2r)
    add *= 1 + ΣMOD_RAGE_FROM_DAMAGE_DEALT%                            # Endless Rage, U:15692

victim (any damage from another unit, including absorbed: U:1286-1291, 1140-1144):
    add = dmg / c × 2.5;   × 3 while Berserker Rage 18499 is active    # U:15698-15700

ModifyPower(RAGE, uint32(add × 10 × Rate.Rage.Income))                 # default rate 1.0
```

Yellow abilities (`SPELL_DIRECT_DAMAGE`) generate no rage from damage dealt.

---

## 2. Frost Mage

### 2.1 Frostbolt — 116, 205, 837, 7322, 8406, 8407, 8408, 10179, 10180, 10181, 25304, 27071, 27072, 38697, 42841, 42842 (`[SQL] spell_ranks`, 16 ranks)

**(a) Code / SQL**
- **SP coefficient** `[SQL] spell_bonus_data`: 0.857 for 8406 and every later rank, including 42842. Rank 1-4 values are in §4.
- **Not a "binary" spell.** Partial resists are allowed despite the snare. This is an explicit exclusion: `SM:3439-3440`.
- **The snare has no DR and no PvP duration cap.** There is no explicit group and no SNARE fallback (`SM:107-292`). Only the strongest snare applies (1.10).
- **Glyph of Frostbolt 56370.** If the caster has the glyph, the Frostbolt aura (family [0] 0x20 and `SpellVisual[0] == 13`) gets `SetDuration(0)`, i.e. no snare (`SA:1419-1424`).
- **Hooks that fire from Frostbolt:**
  - Fingers of Frost talent: CAST phase, 7/15 % (2.6).
  - Brain Freeze: HIT phase, DBC chance (2.11).
  - Winter's Chill: `spell_proc -11180`, any frost spell hit.
  - Enduring Winter: `spell_proc -44557`, Frostbolt hit, **ICD 6000 ms**. Its trigger is DBC, `[INFER]` Replenishment 57669, which is bound to `spell_gen_replenishment`.
  - Frostbite and Permafrost: DBC class masks.
  - Spending a Fingers of Frost charge: 74396's mask includes [0] 0x20.

**Pseudocode**

```text
roll = EffectBasePoints_1 + irand(1, EffectDieSides_1) (+ RealPointsPerLevel...) → spellmods   (SI:409-523)
dmg  = (roll + SP×0.857×(1+SPELLMOD_BONUS_MULTIPLIER%)) × DoneTotalMod; dmg = SPELLMOD_DAMAGE(dmg)
dmg  = taken mods; crit roll at launch (SpellDoneCritChance + SpellTakenCritChance incl. Shatter if frozen)
at hit: crit ×1.5 (+ Ice Shards on the bonus), resilience, partial resist/absorb
aura: MOD_DECREASE_SPEED (effect 2), duration +Permafrost (SPELLMOD_DURATION), no DR
```

**(b) DBC needed**
- Damage: `Effect_1` (SCHOOL_DAMAGE), `EffectBasePoints_1`, `EffectDieSides_1`.
- Snare: `EffectAura_2` (MOD_DECREASE_SPEED), `EffectBasePoints_2`. `[INFER]` −40 %.
- `DurationIndex`. `[INFER]` 9 s.
- `CastingTimeIndex`. `[INFER]` 3.0 s, reduced by Improved Frostbolt / Empowered Frostbolt `SPELLMOD_CASTING_TIME`.
- `ManaCostPct`, `RangeIndex`, `Speed` (projectile).
- `SpellClassMask_1` (= family flags, [0] 0x20). `SpellVisualID_1` (= 13, used by the glyph check).
- `Mechanic` / `EffectMechanic_2`, `DefenseType` (MAGIC), `PreventionType`, `SchoolMask`.
- `EffectBonusMultiplier` is ignored because a `spell_bonus_data` row exists.
- Cross-check only: the unit-test fixture `src/test/server/game/Spells/FrostboltPvPTest.cpp:58-62` hard-codes 42842 = 799 base, −40 %, 9000 ms. These are fixture constants, not loaded from DBC.

### 2.2 Ice Lance — 30455, 42913, 42914

**(a) Code / SQL**
- `[CODE] U:8380-8392`, inside `SpellPctDamageModsDone` (non-white damage only, `U:8181`):

  ```text
  if spell.SpellFamilyName == MAGE and spell.SpellIconID == 186:
      if victim.HasAuraState(FROZEN, spell, caster):      # true if the caster's FoF 44544 covers Ice Lance
          if caster has 56377 (Glyph of Ice Lance) and victim.level > caster.level:
              DoneTotalMod *= 4                           # never true in an 80 vs 80 duel
          else:
              DoneTotalMod *= 3
  ```

- The multiplier applies to **base + SP part**: `U:8673` multiplies `(pdamage + DoneTotal)`.
- It is evaluated **at launch**, together with the crit roll (1.1). If Frost Nova breaks or expires while the lance is in flight, it still hits ×3. If the target becomes frozen while the lance is in flight, it does not.
- SP coefficient 0.1429, all three ranks `[SQL] spell_bonus_data`. There is no script binding.

**(b) DBC needed**
- `EffectBasePoints_1`, `EffectDieSides_1`, `CastingTimeIndex` (instant), `ManaCostPct`, `RangeIndex`, `Speed`.
- `SpellIconID` must be 186 for the code check.
- `SpellClassMask_1..3` (family flags), needed to match the Fingers of Frost / Shatter / Ice Shards masks. `[INFER]` probably [0] 0x00020000. That bit appears in the FoF, Clearcasting and Burnout masks but not in Combustion's. Unverified.

### 2.3 Frost Nova — 122, 865, 6131, 10230, 27088, 42917

**(a) Code / SQL**
- **SP coefficient** `[SQL]`: 0.193 (27088, 42917). Lower ranks: 0.043 / 0.018.
- **Frozen.** The root aura is frost school + `MOD_ROOT`, so it sets `AURA_STATE_FROZEN` (1.6).
- **DR.** CONTROLLED_ROOT, matched by SpellIconID 193 and shared with Water Elemental Freeze (1.8).
- **Mutually exclusive** with Freeze 33395 and Shattered Barrier 55080: `[SQL] spell_group 1097`, stack rule 1 = EXCLUSIVE ("Frost Novals"). Ranks are covered through rank 1 (`SM:1700-1760`).
- **Breaking on damage**: see 1.7.
  - If the DBC `ProcTypeMask` ≠ 0, the damage cap is **2652 at caster level 80**. Glyph of Frost Nova adds its percent via misc 7801 (`SAE:508-519`). `[INFER]` +20 % gives ≈ 3182.
  - The existence of that glyph hook strongly suggests Frost Nova uses the cap mechanism rather than break-on-any-damage. The DBC `AuraInterruptFlags` must still be checked.
- **Glyph of Ice Block 56372** resets every Frost Nova rank's cooldown (family [0] 0x40) when Ice Block is cast (`SMg:1170-1212`; `[SQL] spell_proc 56372`).
- **Rooted warriors cannot Charge**: `SPELL_FAILED_ROOTED` for any `SPELL_EFFECT_CHARGE` spell (`S:6426-6433`). This includes Intercept if it uses that effect `[INFER]`.
- Frost Nova feeds the warrior's **Second Wind** (3.11), provided its mechanic is ROOT (or STUN).

**(b) DBC needed**
- Damage: `EffectBasePoints_1`, `EffectDieSides_1`.
- Root: `EffectAura_2` (MOD_ROOT), `DurationIndex`. `[INFER]` 8 s.
- `RecoveryTime`. `[INFER]` 25 s. Ice Floes −7/14/20 % via `SPELLMOD_COOLDOWN`.
- `EffectRadiusIndex`. `[INFER]` 10 yd.
- `AuraInterruptFlags`, `ProcTypeMask`, `ProcChance` (selects the break mechanism).
- `Mechanic` / `EffectMechanic_2`: ROOT(7) vs FREEZE(13). This matters for Second Wind, which only accepts ROOT or STUN.
- `SpellIconID` (193), `ManaCostPct`, `StartRecoveryTime`.

### 2.4 Cone of Cold — 120, 8492, 10159, 10160, 10161, 27087, 42930, 42931

**(a) Code / SQL**
- **SP coefficient** 0.2036, all ranks `[SQL]`.
- **The snare has no DR** (1.8).
- **Cone shape.** None of its ranks is in `spell_cone` (585 effective rows). The cone arc is therefore 60° by default, or 24° / 54° / 104° if the DBC implicit target is `TARGET_UNIT_CONE_ENEMY_24/54/104` (`S:1283-1302`). The arc is the full angle, ±arc/2 (`Position.cpp:148-166`). Targets inside the caster's boundary radius are always hit (`S:9531`).
- **Procs.** It procs the Fingers of Frost talent (mask 0x200, CAST) and Brain Freeze (0x200, HIT), and it spends Fingers of Frost charges.

**(b) DBC needed**
- Damage: `EffectBasePoints_1`, `EffectDieSides_1`.
- Snare: `EffectBasePoints_2`. `[INFER]` −50 %.
- `DurationIndex`. `[INFER]` 8 s.
- `RecoveryTime`. `[INFER]` 10 s.
- `EffectRadiusIndex`. `[INFER]` 10 yd.
- `ImplicitTargetA_1..3` (cone type → angle).
- Improved Cone of Cold and Permafrost spellmods (talents, DBC).

### 2.5 Blink — 1953 (Improved Blink 31569/31570 → 46989/47000)

**(a) Code**
- **Destination.** `TARGET_DEST_CASTER_FRONT_LEAP` (`S:1504-1734`):
  - distance = effect radius plus `SPELLMOD_RADIUS` (`SI:554-571`; Glyph of Blink `[INFER]`);
  - the path is stepped in 2 yd increments along the facing, with collision and terrain checks;
  - on a collision the destination is pulled back 0.6 yd;
  - in a flat arena it is simply `pos + R·(cos o, sin o)`.
- **Movement.** `EffectLeap` (`SE:4926-4939`) is a `NearTeleportTo` with no travel time.
- **No rooted check.** CheckCast has none for `SPELL_EFFECT_LEAP` (`S:6793-6802`), unlike `LEAP_BACK` and `JUMP` (`S:6827-6845`).
- **Casting while stunned** requires `SPELL_ATTR5_ALLOW_WHILE_STUNNED`. In that case only stun auras whose mechanic is STUN, FREEZE or HORROR are ignored (`S:7154-7196`). The "free from stuns/roots" part comes from mechanic-immunity effects, which purge existing auras only if the spell has `SPELL_ATTR1_IMMUNITY_PURGES_EFFECT` (`SI:2556-2564`, `SAE:3949-3956`).
- **Improved Blink.** `[SQL] spell_proc -31569`: family mage, mask [0] 0x10000 (Blink), phase HIT. It triggers 46989/47000 `[DBC]`.

**(b) DBC needed**
- `EffectRadiusIndex_1`. `[INFER]` 20 yd.
- `Effect_2/3`: `EffectAura` MECHANIC_IMMUNITY with `EffectMiscValue` stun/root, plus their duration.
- `AttributesEx` (IMMUNITY_PURGES_EFFECT), `AttributesEx5` (ALLOW_WHILE_STUNNED).
- `RecoveryTime`. `[INFER]` 15 s.
- `ManaCostPct`. Improved Blink spell data.

### 2.6 Fingers of Frost — talent 44543 (rank 1) / 44545 (rank 2) → 44544 (aura-state aura) + 74396 (charge counter)

This mechanic is split across four places.

**(a) Code / SQL**

1. **Talent proc.** `[SQL] spell_proc` rows 44543 and 44545 (not negative IDs):
   - **Chance 7 (r1) / 15 (r2)**.
   - Family mage, Mask0 **0x100220** = Frostbolt 0x20, Cone of Cold 0x200, "chilled" 0x100000 (`SMg:382-384` names 0x100000 the generic chilled flag). Mask1 **0x1000** = Frostfire Bolt.
   - **SpellPhaseMask 1 = CAST**, HitMask 0, AttributesMask 0x2 (TRIGGERED_CAN_PROC), ProcFlags from DBC.
   - It rolls when a non-triggered matching spell is **cast**, before hit/miss is known. The HitMask is not checked at CAST: `SM:923-927`.
   - Triggered chills (armor chill, Blizzard ticks) never generate CAST events (`S:4092`), so they cannot proc it through this path.
   - The talent's effect 0 is `PROC_TRIGGER_SPELL` → **44544**. Code relies on this: `SA:1461-1471` casts `Effects[EFFECT_0].TriggerSpell` of the aura with icon 2947.
2. **Applying 44544** (`SA:1445-1457`):

   ```text
   if mage has 74396: 74396.SetCharges(2); 74396.RefreshDuration()
   else:              AddAura(74396)
   ```

   - `SIC:1158-1163` sets 74396 `ProcCharges = 2` and `StackAmount = 0`. 74396's `spell_proc.Charges = 0`, so it falls back to 2.
   - `SIC:1150-1156` gives 44544 `Dispel = NONE`, cannot be spellstolen, and **effect-0 class mask = (685904631, 1151040, 32) = (0x28E212F7, 0x00119040, 0x00000020)**.
   - 44544 is the `SPELL_AURA_ABILITY_IGNORE_AURASTATE` aura. While it exists, every spell matching that mask treats the target as frozen: `HasAuraState(FROZEN)` returns true (1.6), and `TargetAuraState FROZEN` checks such as Deep Freeze pass (`SI:1850-1851`).
3. **Spending charges.** 74396 has `[SQL] spell_proc 74396`:
   - SchoolMask 84 (fire|frost|arcane), family mage, masks (0x28E212F7, 0x119048, 0).
   - ProcFlags 0x10000 (DONE_SPELL_MAGIC_DMG_CLASS_NEG), SpellTypeMask 0, **Phase 3 (CAST|HIT)**, AttributesMask 0x2.
   - Its AuraScript `spell_mage_fingers_of_frost` (`SMg:963-1004`) has this `DoPrepareProc`:

   ```text
   if spell.IsTriggered():  consume                 # triggered spells consume at their HIT event
   elif spell.IsChanneled(): don't consume
   elif phase is not CAST:   don't consume          # non-triggered spells consume once, at CAST
   ```

   - `PreventDefaultAction` in `DoPrepareProc` skips both the charge decrement and the ICD (`SA:2209-2218`, `SA:2773-2790`).
   - When the charges reach 0 the aura is removed (`SA:2424-2436`). The removal hook drops 44544, both in `SMg:994-997` and in `SA:1669-1672`.
4. **Other FoF sources:**
   - **Frostbite sync** (`SA:1458-1476`). When Frostbite's root 12494 is applied and was triggered by an aura, with `fbRank` = rank of that aura (Frostbite talent 1-3) and `fofRank` = FoF talent rank (1-2):

     ```text
     chance = ceil(fofRank × fbRank × 16.6) %  → cast 44544
     ```

     | FoF rank \ Frostbite rank | 1 | 2 | 3 |
     |---|---|---|---|
     | 1 | 17 % | 34 % | 50 % |
     | 2 | 34 % | 67 % | **100 %** |

     This only works if Frostbite is applied by a `PROC_TRIGGER_SPELL` aura, which passes `triggeredByAura` (2.8).
   - **Improved Blizzard chill.** Each Blizzard tick that procs Improved Blizzard also rolls the FoF talent's `EFFECT_0` amount (`SMg:1334-1337`). That amount is DBC `EffectBasePoints_1+1`, `[INFER]` 7/15.

**Net behaviour in a duel**
- One proc grants **2 charges**.
- Each charge is spent at the **cast** of a non-triggered fire/frost/arcane damaging mage spell matching the 74396 mask, e.g. Frostbolt, Fireball, Fire Blast and Frost Nova (bits verified). Ice Lance, CoC, FFB and Deep Freeze are included only through the `[INFER]` bit names in the table below.
- Because damage and crit are computed at **launch**, before the CAST-phase consumption (1.1), the spell that spends the last charge still benefits.
- So exactly the next two qualifying casts get "frozen" treatment: Ice Lance ×3, Shatter crit, Deep Freeze castable. Re-proccing refreshes to 2 charges.
- The spell that triggers FoF never spends a charge: 74396 does not exist yet when that CAST event's aura list is built (`U:12466-12501`).

**Decoded masks** (bits named only where the repo names them; others unverified):

| Mask | Value | Bits |
|---|---|---|
| 44544 / 74396 [0] | 0x28E212F7 | 0x1 Fireball (`SA:1413`; 57761 row), 0x2 Fire Blast (`U:9022`), 0x4, 0x10, 0x20 Frostbolt (`SM:3439`), 0x40 Frost Nova (`SMg:1199`), 0x80 Blizzard `[INFER]` (Improved Blizzard row -11185), 0x200 Cone of Cold `[INFER]`, 0x1000, 0x20000 (`[INFER]` Ice Lance), 0x200000, 0x400000 (`[INFER]` Pyroblast, Hot Streak row 48108), 0x800000 Dragon's Breath (`SM:152`), 0x8000000 (`[INFER]` Ignite, `SMg:1098`), 0x20000000 Arcane Blast (`SMg:1380`) |
| 44544 [1] | 0x00119040 | 0x40 Blast Wave (`SWr:968`), 0x1000 Frostfire Bolt `[INFER]`, 0x8000 (`[INFER]` Arcane Barrage), 0x10000, 0x100000 (`[INFER]` Deep Freeze, row 71761) |
| 74396 [1] | 0x00119048 | the [1] bits above plus 0x8, Molten Armor damage (`SMg:733`) |
| 44544 [2] | 0x20 | unknown. It grants frozen treatment but is not in 74396's proc mask, so such a spell would not spend a charge. |

**(b) DBC needed**
- 44543/44545: `ProcTypeMask` (`[INFER]` 0x10000), `EffectAura_1` = PROC_TRIGGER_SPELL, `EffectTriggerSpell_1` = 44544, `EffectBasePoints_1` (used by the Improved Blizzard roll).
- 44544: `DurationIndex`, `EffectAura_1` = 262. Also `ProcTypeMask`/`ProcCharges`; see ambiguity A1.
- 74396: `DurationIndex` (`[INFER]` 15 s), `EffectAura_1` (DUMMY).

**Ambiguity A1.** If DBC 44544 itself has `ProcTypeMask ≠ 0`, the default proc generator (§0.4) also builds an entry for it, with HIT phase and DBC `ProcCharges`. That would add a second, hit-time consumption path. Check 44544's `ProcTypeMask` and `ProcCharges`. `[INFER]` Since 3.3.3 these should be 0 / 0.

### 2.7 Shatter — 11170 / 12982 / 12983

**(a) Code** `[CODE] U:8991-9003`, inside `SpellTakenCritChance` (MAGIC damage class):

```text
for each SPELL_AURA_OVERRIDE_CLASS_SCRIPTS on caster that IsAffectedOnSpell(spell):
    case misc 911: mod += 16; fallthrough
    case misc 910: mod += 17; fallthrough
    case misc 849: mod += 17
                   if target.HasAuraState(FROZEN, spell, caster): crit_chance += mod
# 849 → +17, 910 → +34, 911 → +50
```

- "Frozen" means `AURA_STATE_FROZEN`, or the caster's FoF 44544 matching the spell (1.6).
- It is computed at launch (1.1), after resilience's crit-chance reduction (1.5).

**(b) DBC needed**
- `EffectAura_1` = OVERRIDE_CLASS_SCRIPTS (112).
- `EffectMiscValue_1` = 849 / 910 / 911 for ranks 1 / 2 / 3. The code assumes this mapping.
- `EffectSpellClassMask{A,B,C}_1` (which spells benefit). A zero mask matches every mage spell: `SAE:1106-1116`, `SI:1338-1350`.

### 2.8 Frostbite — talent 11071 / 12496 / 12497 → root 12494

**(a) Code / SQL**
- No `spell_proc` row, no script, no SQL anywhere.
- The talent can therefore only proc through a generated default entry (§0.4):
  - DBC `ProcTypeMask` and `ProcChance`;
  - family mask = the `PROC_TRIGGER_SPELL` effect's `EffectSpellClassMask`, which is **the "chill effect" definition**;
  - phase HIT; `SpellTypeMask` ALL;
  - not from triggered spells unless DBC sets `SPELL_ATTR3_CAN_PROC_FROM_PROCS`.
- The FoF sync code (2.6, `SA:1458-1476`) assumes this `PROC_TRIGGER_SPELL` path, because it needs `GetTriggeredByAuraSpellInfo()`.
- Alternatively, if DBC makes the talent an `ADD_TARGET_TRIGGER` (aura 109):
  - it triggers through `DoTriggersOnSpellHit`, with chance = effect base amount (`S:9178-9203`, `S:3370-3401`);
  - the FoF sync would then **not** fire, because that cast has no `triggeredByAura`.
- **Root 12494:** DR group ROOT (`SM:140-141`); frost + root, so `AURA_STATE_FROZEN`. It feeds the FoF sync. It breaks on damage per 1.7, if its DBC proc/interrupt flags say so.

**Code-side definitions of "chill"** that do exist:
- the `0x100000` "chilled" family flag (`SMg:382-384`);
- FoF's chill mask 0x100220 + FFB (2.6);
- Brain Freeze's mask 0x2E0 + FFB (2.11).

**(b) DBC needed**
- 11071/12496/12497: `EffectAura_N` (109 or 42), `EffectTriggerSpell_N` = 12494, `EffectSpellClassMask{A,B,C}_N`, `ProcTypeMask`, `ProcChance` (or `EffectBasePoints_N` if aura 109), `AttributesEx3`.
  - `[INFER]` 5 / 10 / 15 %.
- 12494: `DurationIndex` (`[INFER]` 5 s), `SchoolMask`, `Mechanic` / `EffectMechanic`, `AuraInterruptFlags`, `ProcTypeMask`.

### 2.9 Ice Shards — 11207 / 12672 / 15047

**(a) Code.** No direct reference. The DBC aura is `[INFER]` `ADD_PCT_MODIFIER` with `SPELLMOD_CRIT_DAMAGE_BONUS (15)`. The engine applies it to the **bonus portion** of a magic crit (`U:9190-9194`):

```text
crit = dmg + (dmg/2 × (1 + MOD_CRIT_DAMAGE_BONUS%) − ...)·(1 + IceShards%)
# 0.5 bonus × (1 + 100 %) → 2.0× total at 3/3 (no meta gem)
# with a +3 % meta gem: (1.5 × 1.03 − 1) × 2 = 1.09 → 2.09×
```

**(b) DBC needed**: `EffectAura_1` (108), `EffectMiscValue_1` (15), `EffectBasePoints_1` (`[INFER]` 33/66/100), `EffectSpellClassMask` (the "frost spells" it covers).

### 2.10 Permafrost — 11175 / 12569 / 12571 (+ aura 68391)

**(a) Code**
- The only code reference is `spell_mage_frostfire_bolt` (`SMg:1497-1523`). When FFB's `MOD_DECREASE_SPEED` effect is applied or reapplied, the caster casts **68391** on the target. When that effect is removed, 68391 is removed. The script does **not** check for the talent, so 68391's value must come from the talent through spell mods, or be 0 without it `[INFER]`.
- For Frostbolt / Cone of Cold, nothing in the code applies 68391. It must come from DBC, most likely `ADD_TARGET_TRIGGER`. `S:3370-3373` cites "retail sniffs of permafrost" for that path.
- If the triggered aura has infinite duration, it inherits the chill's duration (`S:3384-3398`).
- The "+duration" and "+snare %" parts are spell mods on the chill spells (`SPELLMOD_DURATION` in `CalcMaxDuration`, `SA:895-900`; `SPELLMOD_EFFECT2` in `CalcValue` via `ApplyEffectModifiers`, `SI:461`). Because only the strongest snare counts (1.10), the extra slow only matters on the snare that wins.

**(b) DBC needed**
- 11175/12569/12571: all three effects (`EffectAura`, `EffectMiscValue` = spellmod op, `EffectBasePoints`, `EffectSpellClassMask`, `EffectTriggerSpell`).
- 68391: `EffectAura` (`[INFER]` MOD_HEALING_PCT), `EffectBasePoints`, `DurationIndex`.
- `[INFER]` Tooltip: +1/2/3 s chill duration, −4/7/10 % extra speed, −7/13/20 % healing received.

### 2.11 Brain Freeze — talent 44546 / 44548 / 44549 → "Fireball!" 57761

**(a) Code / SQL**
- **Talent** `[SQL] spell_proc -44546`:
  - family mage, Mask0 **0x2E0** (Frostbolt 0x20, Frost Nova 0x40, Blizzard 0x80, Cone of Cold 0x200), Mask1 **0x1000** (FFB);
  - **ProcFlags 0x11000** (DONE_SPELL_NONE_DMG_CLASS_NEG | DONE_SPELL_MAGIC_DMG_CLASS_NEG), Phase **HIT**, AttributesMask 0, so triggered spells cannot proc it unless DBC attr3 allows;
  - **Chance from DBC**.
- **Talent script** `spell_mage_brain_freeze` (`SMg:372-393`): if the proccing spell has the chilled flag [0] 0x100000, it only accepts 12486 (Improved Blizzard rank 3 chill). Otherwise it always accepts.
- **Buff 57761** `[SQL] spell_proc 57761`:
  - Mask0 0x1 (Fireball), Mask1 0x1000 (FFB), ProcFlags 0x10000, SpellTypeMask DAMAGE;
  - **Phase CAST**, AttributesMask **0x8 REQ_SPELLMOD**, **Charges 1**;
  - so it is spent when a Fireball/FFB **cast actually used its spell mod** (`SA:2280-2287`).
  - `SIC:261-277` also forces `ProcCharges = 1`.
  - Script `spell_mage_gen_extra_effects` (`SMg:1120-1168`): T8-4P chance not to consume (amount forced to 20 by `SIC:4896-4903`), T10-2P "Pushing the Limit". On expiry with T10-2P: `SA:1673-1680`.

**(b) DBC needed**
- 44546/44548/44549: `ProcChance` (`[INFER]` 5/10/15 %), `EffectTriggerSpell_1` = 57761, `AttributesEx3`.
- 57761: `DurationIndex` (`[INFER]` 15 s), its spellmod effects (`[INFER]` `SPELLMOD_CASTING_TIME` −100 % and `SPELLMOD_COST` −100 % for Fireball/FFB), `EffectSpellClassMask`.

### 2.12 Deep Freeze — 44572 (+ 71757 damage, 71761 immunity-state aura)

**(a) Code / SQL**
- **DR.** CONTROLLED_STUN, matched by SpellIconID 2939 and SpellVisual 9963 (`SM:145-147`).
- **Castable on unfrozen targets via FoF.** Deep Freeze's family flag `[INFER]` [1] 0x100000 is inside the 44544 mask. Its DBC `TargetAuraState` FROZEN check then passes through `HasAuraState` (`SI:1850-1851`).
- **Frozen while stunned.** The stun aura is frost school + `MOD_STUN`, so the target is frozen during the stun (1.6). Ice Lance ×3 and Shatter work on a Deep Freeze-stunned target.
- **71757 damage** (SP coefficient **2.143**, `[SQL] spell_bonus_data`) only fires through 71761. Its proc (`[SQL] spell_proc 71761`: mask1 0x100000, HitMask 0x100 = IMMUNE, type 5) passes `CheckEffectProc` **only if the target is a Creature with stun template immunity** (`SMg:1618-1635`). So **against a player Deep Freeze does no damage**: stun only.

**(b) DBC needed**: `EffectAura` (MOD_STUN), `DurationIndex` (`[INFER]` 5 s), `RecoveryTime` (`[INFER]` 30 s), `TargetAuraState` (FROZEN), `RangeIndex`, `ManaCostPct`, `SpellClassMask_2`, `Mechanic`, `ProcTypeMask` / `AuraInterruptFlags` (whether damage breaks it; `[INFER]` it does not).

### 2.13 Other frost talents that are pure DBC (no code or SQL hooks found)

Improved Frostbolt 11070/12473/16763/16765/16766, Precision 29438-29440, Piercing Ice 11151/12952/12953, Ice Floes 31670/31672/55094, Arctic Reach 16757/16758, Frost Channeling 11160/12518/12519, Improved Cone of Cold 11190/12489, Cold as Ice 55091/55092, Arctic Winds 31674-31678, Empowered Frostbolt 31682/31683, Chilled to the Bone 44566-44571, Frozen Core 31667-31669.

- All are spell mods or stat auras. Fill them from DBC: `EffectAura`, `EffectMiscValue` (spellmod op), `EffectBasePoints`, `EffectSpellClassMask`.
- Winter's Chill (`spell_proc -11180`: school frost, phase HIT, HitMask NORMAL|CRIT) applies 12579, which has `spell_custom_attr 0x400000 SINGLE_AURA_STACK` and is in spell group 1037 (EXCLUSIVE_SAME_EFFECT). It does nothing extra in 1v1.

### 2.14 Other mage spells with code relevant to the duel

| Spell | Code facts | Cite |
|---|---|---|
| Ice Block 45438 | `AfterHit` casts `ExcludeCasterAuraSpell` (Hypothermia 41425) on self. Glyph of Ice Block resets Frost Nova. Removed by warrior **Shattering Throw** if its DBC `Mechanic` = IMMUNE_SHIELD (3.15). | `SMg:1525-1544`, `SMg:1170-1212`, `SWr:604-622` |
| Cold Snap 11958 | Clears the cooldown of **every** known mage frost-school spell with `max(RecoveryTime, CategoryRecoveryTime) > 0`, except itself. | `SMg:484-518`, `SI:2824-2827` |
| Ice Barrier 11426 … 43039 | Absorb = DBC base + **0.8068 × frost SP**, through `ApplyEffectModifiers` (Glyph of Ice Barrier) and the level penalty. A recast fails with `AURA_BOUNCED` if the current absorb is greater than the new one. **Shattered Barrier**: when Ice Barrier is removed by enemy damage (amount ≤ 0) and the caster has the dummy aura with icon 2945, roll that talent's DBC `ProcChance` and cast **55080** (frost root: FROZEN, DR ROOT, exclusive with Frost Nova). | `SMg:627-706`, `SA:1686-1695` |
| Mana Shield 1463 … | Absorb = base + **0.8053 × SP** × level penalty. | `SMg:791-816` |
| Icy Veins 12472 | Glyph of Icy Veins 56374 (`spell_proc`: mask1 0x4000, flags 0x4000): on cast, removes **all** `MOD_DECREASE_SPEED` and `HASTE_SPELLS` auras from the mage. | `SMg:1214-1233` |
| Water Elemental 31687 | Casts 70907 (temporary) or 70908 (permanent, with Glyph of Eternal Water; `SIC:1104-1109`). Waterbolt 31707 coefficient **0.83**, `DmgClass` forced to MAGIC (`SIC:1092-1096`). Pet scaling: 33 % of the owner's frost SP, 30 % stamina/intellect, 40 % resistances, 35 % armor. Freeze 33395 shares the CONTROLLED_ROOT DR (icon 193) and the spell group 1097 with Frost Nova. | `SMg:918-961`, `SMg:260-370` |
| Frost Armor / Ice Armor chill (−168 / −7302 → 6136 / 7321) | `spell_proc`: SpellTypeMask DAMAGE, HitMask NORMAL + CRIT + ABSORB (0x403), AttributesMask TRIGGERED_CAN_PROC, ProcFlags/Chance from DBC. 6136/7321 get `PreventionType = NONE` (`SIC:1136-1140`). They are in spell group 1059 (attack-speed debuffs, EXCLUSIVE_SAME_EFFECT). | `[SQL]`, `SIC` |
| Polymorph 118 … | DR DISORIENT. Glyph of Polymorph (`spell_proc 56375`) removes all periodic damage auras from the target, Shadow Word: Death excepted. | `SM:273-274`, `SMg:1235-1257` |
| Counterspell 2139 | Improved Counterspell `spell_proc -11255` (mask 0x4000) triggers a silence (DBC). Warriors have nothing to counter. | `[SQL]` |
| Mirror Image 55342 | Images cast Frostbolt 59638 (coefficient 0.3, family forced to mage/0x20 by `SIC:1142-1148`) and Fire Blast 59637 (0.15). | `[SQL]`, `SIC` |

---

## 3. Arms Warrior

### 3.1 Charge — 100 / 6178 / 11578 → 34846 (rage), 7922 (stun); Improved Charge 12285/12697; Juggernaut 64976 → 65156

**(a) Code / SQL**
- **Charge movement.** `EffectCharge` runs at LAUNCH_TARGET: `MoveCharge` along a pre-generated path, at the DBC `Speed` if > 0, else **`SPEED_CHARGE` = 42 yd/s** (`SE:5148-5189`, `MotionMaster.h:136`). `SIC:5294-5304` assigns `SPEED_CHARGE` only to generic-family spells, so Charge keeps its DBC `Speed`.
- **Hit timing.** If DBC `Speed > 0`, the hit (rage, stun) is delayed by `max(dist, 5)/Speed` (`S:2474-2486`). Otherwise it lands at cast time.
- **Cast checks** (`S:6413-6523`): fails if the caster is already charging, **fails while rooted** (`SPELL_FAILED_ROOTED`), needs line of sight and a path of length ≤ 1.5 × max range + target reach. Warbringer (prot, override script 6953) removes snares first (`S:6420-6425`).
- **Script** `spell_warr_charge` (bound to −100; `SWr:286-316`), on `EFFECT_1 DUMMY` hit:

  ```text
  bp = GetEffectValue()              # DBC EffectBasePoints_2(+1), + Improved Charge spellmod
  caster.CastCustomSpell(self, 34846, bp)   # energize, value in internal rage units (SE:1975-)
  if caster.HasAura(64976): caster.CastSpell(self, 65156)   # Juggernaut crit buff
  ```

- **Stun 7922.** Gets `SPELL_ATTR0_NO_ACTIVE_DEFENSE` (cannot be dodged/parried/blocked; `SIC:4940-4944`). DR group **CHARGE**, type ALL, **no 10 s cap** (1.8). Nothing in the code casts 7922 (no script, no `spell_linked_spell` row), so it must be a DBC trigger effect of Charge `[INFER]` (`Effect_3` TRIGGER_SPELL 7922).
- **Juggernaut 64976.**
  - `[SQL] spell_proc 64976`: family warrior, Mask0 0x1 (Charge), phase HIT, everything else DBC.
  - "Charge in combat" comes from `ABILITY_IGNORE_AURASTATE` with `MiscValue 1`, which sets `reqCombat = false` (`S:5954-5966`, `5984-5985`) `[INFER]` (DBC).
  - The crit buff 65156 comes from the script above. If DBC 64976 also has a `PROC_TRIGGER_SPELL` to 65156, the buff is simply cast twice (harmless refresh).
  - 65156 has no `spell_proc` row. Its consumption, if it has charges, comes from the generated entry (§0.4: REQ_SPELLMOD when it has ProcCharges and a spellmod effect).

**(b) DBC needed**
- Charge: `EffectBasePoints_2` (rage ×10; `[INFER]` 150 = 15 rage), `Effect_3` / `EffectTriggerSpell_3` (7922), `RangeIndex` (8-25 yd), `RecoveryTime` (`[INFER]` 15 s), `Speed`, `Attributes` (`NOT_IN_COMBAT_ONLY_PEACEFUL`), stance mask (`ShapeshiftMask`).
- 7922: `DurationIndex` (`[INFER]` 1.5 s), `SpellClassMask_1` (must contain 0x01000000 for the CHARGE DR group).
- 12285/12697: spellmod on Charge effect 2 (`[INFER]` +5/+10 rage, i.e. +50/+100 internal).
- 64976: effects (ignore-aurastate misc 1, `SPELLMOD_COOLDOWN` +5 s `[INFER]`).
- 65156: `DurationIndex` (`[INFER]` 10 s), `SPELLMOD_CRITICAL_CHANCE` (`[INFER]` +25 %) and its class mask (MS, Slam), `ProcCharges`, `ProcTypeMask`.

### 3.2 Mortal Strike — 12294, 21551, 21552, 21553, 25248, 30330, 47485, 47486

**(a) Code / SQL**
- There is no script and no `spell_bonus_data` row. Damage goes through the generic `EffectWeaponDmg` (`SE:3528-3870`; warrior special case only for Devastate, `SE:3577-3594`):

```text
speedF  = normalized ? {2H: 3.3, 1H: 2.4, dagger: 1.7, ranged: 2.8, unarmed: 2.4} : weapon speed s   (U:13239-13262)
min/max = ((weapMin/Max + BASE_VALUE + AP/14 × speedF) × BASE_PCT + TOTAL_VALUE) × TOTAL_PCT          (SS:579-615)
wd      = urand(min, max)                                                                            (U:3174-3228)
wd     += fixed_bonus × TOTAL_PCT(mainhand)    # fixed_bonus = Σ CalculateSpellDamage of WEAPON_DAMAGE / NORMALIZED effects (SE:3772-3815)
wd     *= WEAPON_PERCENT_DAMAGE% (if any effect)                                                     (SE:3829-3849)
dmg     = MeleeDamageBonusDone(wd)    # flat AP-vs-target bonus; SPELLMOD_DAMAGE (Improved MS, Glyph of MS) (U:9925-10113)
dmg     = MeleeDamageBonusTaken(dmg)  # MOD_DAMAGE_TAKEN, %TAKEN(physical), MECHANIC% , MELEE_DAMAGE_TAKEN_PCT (U:10115-10205)
at hit: armor (CalcArmorReducedDamage), crit ×2 → ×(1+Impale%) on the bonus (U:1548-1578), resilience
```

- **Healing debuff.** MS is in `[SQL] spell_group 1061` (healing-taken debuffs, rule 4 EXCLUSIVE_HIGHEST) with Aimed Shot, Furious Attacks and Wound Poison (subgroup 1057). Only the strongest applies.
- Juggernaut's 65156 is `[INFER]` a `SPELLMOD_CRITICAL_CHANCE` aura. Such a mod is applied in `SpellDoneCritChance` (`U:8946-8947`) if its class mask covers MS.

**(b) DBC needed**: `Effect_1` (`[INFER]` NORMALIZED_WEAPON_DMG), `EffectBasePoints_1` (`[INFER]` +380 at rank 8), the `MOD_HEALING_PCT` effect value and `DurationIndex` (`[INFER]` −50 %, 10 s), `RecoveryTime` (`[INFER]` 6 s; Improved MS −0.33/0.66/1 s), rage cost (`ManaCost` with `PowerType` rage), `DefenseType` MELEE, `EquippedItemClass`. Improved MS 35446/35448/35449 spell mods.

### 3.3 Rend — 772, 6546, 6547, 6548, 11572, 11573, 11574, 25208, 46845, 47465

**(a) Code** `spell_warr_rend` (bound to −772; `SWr:563-602`). This is `DoEffectCalcAmount` on `EFFECT_0 PERIODIC_DAMAGE`:

```text
ap   = total melee AP;  mws = main-hand attack time (ms)
mwb  = ((Σ weaponMin + Σ weaponMax)/2 + ap × mws / 14000) × 0.2       # raw item damage, both damage slots
amount += ApplyEffectModifiers(spell, eff0, mwb)                      # SPELLMOD_ALL_EFFECTS / EFFECT1 only
if rank ≥ 9 (46845, 47465) and target.HasAuraState(HEALTH_ABOVE_75_PERCENT): amount *= 1 + Effect_3.value%
canBeRecalculated = false                                             # snapshot at apply/refresh
```

- **Order inside `AuraEffect::CalculateAmount`** (`SAE:452-582`):
  1. DBC per-tick base via `CalcValue` (with spellmods);
  2. `SpellDamageBonusDone(DOT)`: physical "done" % mods and `SPELLMOD_DOT`, plus an SP coefficient from DBC `EffectBonusMultiplier`, which is ≈ 0 for warriors because there is no physical spell power;
  3. the script adds the weapon part, which therefore **does not** receive the DoT done-% mods;
  4. the 35 % applies to the total.
- **Refresh** recomputes everything with the current AP and the current >75 % state (1.9).
- **Ticks** (`SAE:6290-6440`): `SpellDamageBonusTaken(DOT)`. Trauma's bleed % and Blood Frenzy's physical % apply here. Bleeds ignore armor (`U:2206-2227`). No crit (1.5). Resilience.
- Each Rend tick is a `DONE_PERIODIC` HIT-phase event, which is Taste for Blood's trigger (3.6).

**(b) DBC needed**: `EffectBasePoints_1` (per tick), `EffectAuraPeriod_1` (`[INFER]` 3000 ms), `DurationIndex` (`[INFER]` 15 s; Glyph of Rending +6 s), `EffectBasePoints_3` (`[INFER]` 35), `Mechanic` (BLEED, needed for the armor bypass and Trauma), rage cost, `EffectBonusMultiplier_1`, `EquippedItemClass`. Improved Rend 12286/12658 spellmod type (DOT vs EFFECT1 decides whether the weapon part benefits).

### 3.4 Hamstring — 1715; Improved Hamstring 12289 / 12668 / 23695 → root 23694

**(a) Code / SQL**
- **Hamstring.** DR group **LIMITONLY**, matched by family [0] 0x2: no diminishing, but **the duration is capped at 10 s player-vs-player** (`SM:158-160`, `SM:324-401`, `U:11403-11413`). The snare does not stack with Frostbolt; the strongest wins (1.10).
- **Improved Hamstring** `[SQL] spell_proc -12289`: family warrior, Mask0 **0x2 (Hamstring)**, phase **HIT**, Cooldown **0**, Chance and ProcFlags from DBC.
  - **There is no code that requires the target to already have Hamstring**, and no ICD.
  - Order at hit: Hamstring's aura is applied first (`S:2744`), then the HIT procs (`S:2962-2967`). So an "already hamstrung" requirement could only exist as DBC data on 23694 (e.g. `TargetAuraSpell` = 1715), and that check would always pass.
- **Root 23694.** DR group **ROOT**, shared with Frostbite (`SM:162-163`). Physical school, so it does **not** make the mage frozen. Damage-break per 1.7, if DBC says so.
- **Glyph of Hamstring 58372** (`spell_proc`: mask 0x2, HIT) triggers its own root (DBC).

**(b) DBC needed**
- 1715: snare value, `DurationIndex` (`[INFER]` −50 %, 15 s, capped to 10 s by code), rage cost, `RecoveryTime`.
- 12289/12668/23695: `ProcChance` (`[INFER]` 5/10/15 %), `ProcTypeMask`, `EffectTriggerSpell` (23694).
- 23694: `DurationIndex` (`[INFER]` 5 s), `TargetAuraSpell` / `CasterAuraSpell` (to settle the "existing Hamstring" question), `Mechanic`, `AuraInterruptFlags` / `ProcTypeMask`.

### 3.5 Overpower — 7384 (also 7887, 11584, 11585 bound to the script); Improved Overpower 12290/12963; Unrelenting Assault 46859/46860

**(a) Code**
- **Enabled by a dodge** (`U:12442-12452`). When a warrior's melee-based attack is dodged, at HIT phase (white or yellow; `procFlag & MELEE_BASED_TRIGGER_MASK`), the warrior gets **1 combo point on that target** and `REACTIVE_OVERPOWER` starts at **5000 ms** (`U.h:618`, `U.h:1861`).
  - On expiry all combo points are cleared (`U:12972-12977`).
  - Each new dodge resets the timer to 5 s.
- **Requirement.** Overpower needs combo points, through DBC `AttributesEx` `FINISHING_MOVE_*` (`SI:1311-1314`). The check is at `S:7057-7074`.
  - Combo points are removed at FINISH (`S:4400-4404`), but not if Overpower missed or was dodged (`S:2762-2765`).
  - Any effect with `EffectPointsPerCombo` would add CP-based value (`SI:455-459`). `[INFER]` That field is 0 for Overpower.
- **Taste for Blood path.** The 60503 buff's `ABILITY_IGNORE_AURASTATE` clears `m_needComboPoints` (`S:5954-5960`), so Overpower is castable without a dodge (3.6).
  - Edge case: if the warrior also has a dodge combo point while TfB is active, the TfB-enabled Overpower does **not** consume it (`m_needComboPoints` is false). A second Overpower is then possible within the 5 s reactive window, limited only by Overpower's own cooldown.
- **Script** `spell_warr_overpower` (`SWr:506-541`), on `EFFECT_0` hit:

  ```text
  if caster has 46859 → spell = 64849 elif has 46860 → spell = 64850 else return
  if target is a Player and target.HasUnitState(UNIT_STATE_CASTING):
      target.CastSpell(target, spell, triggered, originalCaster = warrior)   # UA debuff (DBC: −25/50 % magic dmg & healing, 6 s)
  ```

- **Glyph of Overpower 58386** (`spell_proc`: HitMask 0x20 PARRY, HIT): a parry can also enable Overpower (DBC trigger).

**(b) DBC needed**
- 7384: weapon-damage effect(s) and values, `AttributesEx` (needs combo points), `AttributesEx7` / `DefenseType` (cannot be dodged/parried/blocked), `RecoveryTime` (`[INFER]` 5 s; Unrelenting Assault −2/−4 s), rage cost, stance mask.
- 12290/12963: `SPELLMOD_CRITICAL_CHANCE` (`[INFER]` +25/50 %).
- 46859/46860: spell mods.
- 64849/64850: effects and duration.

### 3.6 Taste for Blood — 56636 / 56637 / 56638 → 60503

**(a) Code / SQL**
- **Talent** `[SQL] spell_proc -56636`: family warrior, Mask0 **0x20 (Rend)**, phase **HIT**, **Cooldown 5800 ms**, ProcFlags from DBC (`[INFER]` DONE_PERIODIC 0x40000), **Chance from DBC**.
  - Rend ticks are HIT-phase events (`SAE:6439` → `U:6554-6586`, default phase HIT).
  - The ICD starts only when it actually procs (1.2).
- **Buff 60503** `[SQL] spell_proc 60503`: SchoolMask 1 (physical), family warrior, Mask0 **0x4 (Overpower)**, phase **HIT**, Charges from DBC.
  - Its `ABILITY_IGNORE_AURASTATE` effect `[INFER]` (DBC) makes Overpower usable without a combo point (`S:5954-5960`).
  - It is spent by Overpower's HIT, and only if DBC `ProcCharges ≥ 1`. With 0 charges it would just time out.

**(b) DBC needed**
- 56636-56638: `ProcChance` (`[INFER]` 33/66/100 %), `ProcTypeMask`, `EffectTriggerSpell` (60503).
- 60503: `DurationIndex` (`[INFER]` 9 s), `EffectAura_1` (262), `EffectSpellClassMaskA_1` (Overpower), `ProcCharges`, `ProcTypeMask`.
- Note: the code ICD is **5.8 s**, not 6 s.

### 3.7 Deep Wounds — talent 12834 / 12849 / 12867 → 12162 / 12850 / 12868 (`spell_ranks` chain) → periodic 12721

**(a) Code / SQL**
- **Talent** `[SQL] spell_proc -12834`: family 0 (any spell or melee), SpellTypeMask DAMAGE, phase HIT, **HitMask 0x2 (CRIT)**, Chance and ProcFlags from DBC.
- **Talent script** `spell_warr_deep_wounds_aura` (`SWr:1065-1093`):

  ```text
  if not player: return
  base = avg(UNIT_FIELD_MAXDAMAGE, UNIT_FIELD_MINDAMAGE)      # main hand; off hand if the proc had DONE_OFFHAND_ATTACK
  # these fields are the character-sheet range: weapon + AP/14 × weapon speed (not normalized) × TOTAL_PCT (SS:60-89, SS:544-623)
  caster.CastCustomSpell(target, Effects[0].TriggerSpell /*12162/12850/12868*/, bp0 = base)
  ```

- **Trigger script** `spell_warr_deep_wounds` (bound to −12162; `SWr:254-284`):

  ```text
  dmg = max(effectValue, 0)
  dmg = target.MeleeDamageBonusTaken(caster, dmg, BASE_ATTACK, 12162)   # target's taken % (e.g. Blood Frenzy)
  dmg = dmg × (16 × rank / 6) / 100                                    # per tick: r1 2.667 %, r2 5.333 %, r3 8 % → total 16/32/48 %
  target.CastDelayedSpellWithPeriodicAmount(caster, 12721, PERIODIC_DAMAGE, dmg)   # rolling + munching, see 1.9
  ```

- **Per tick on 12721:** `SpellDamageBonusDone(DOT)` (caster physical % mods), then on each tick `SpellDamageBonusTaken(DOT)` (the target's `%TAKEN(physical)` again, plus bleed-mechanic % such as Trauma). No armor, no crit.
  - **As coded, a target-side physical-damage-taken aura such as Blood Frenzy is applied twice**: once in the trigger script, once per tick.
- **Refresh.** Every crit re-casts 12721: full duration, tick timer reset (`periodicReset`), and the remaining damage folded in (1.9).

**(b) DBC needed**: talent `ProcChance` (`[INFER]` 100 %), `ProcTypeMask`, `EffectTriggerSpell_1` per rank. For 12721: `DurationIndex` and `EffectAuraPeriod_1` (`[INFER]` 6 s / 1 s → 6 ticks; the script assumes 6), `Mechanic` (BLEED), `SchoolMask`, `EffectBonusMultiplier`. For 12162: `Mechanic` (matters for `MeleeDamageBonusTaken`'s mechanic %).

### 3.8 Trauma — 46854 / 46855 → 46856 / 46857

**(a) SQL**: `spell_proc -46854`: family 0, SpellTypeMask DAMAGE, phase HIT, **HitMask CRIT**, Chance and ProcFlags from DBC. The debuff 46856 is in `spell_group 1032`, which has no stack rule (default).
- The effect is a bleed `MOD_MECHANIC_DAMAGE_TAKEN_PERCENT` `[INFER]`. It is used on DoT ticks (`U:8706-8735`) and on melee hits through `MeleeDamageBonusTaken` (`U:10144-10159`). It amplifies Rend and Deep Wounds.

**(b) DBC needed**: `ProcChance`, `ProcTypeMask`, trigger ID per rank; 46856/46857 `EffectAura`, `EffectMiscValue` (mechanic 15 = bleed), `EffectBasePoints` (`[INFER]` +15/30 %), `DurationIndex` (`[INFER]` 60 s).

### 3.9 Blood Frenzy — 29836 / 29859 → 30069 / 30070

**(a) Code / SQL**: no proc row, no script, no SQL except `spell_group 1108` ("Phys Damage Taken Debuffs", rule 4 EXCLUSIVE_HIGHEST, with Savage Combat 58684).
- The application path must come from DBC: an `ADD_TARGET_TRIGGER` keyed on Rend / Deep Wounds, or a proc entry generated from DBC flags.
- If the triggered debuff has infinite DBC duration and comes through `ADD_TARGET_TRIGGER`, it inherits the duration of the Rend / Deep Wounds aura that applied it (`S:3384-3398`).
- Its damage % acts in `MeleeDamageBonusTaken` / `SpellDamageBonusTaken` (`MOD_DAMAGE_PERCENT_TAKEN`), including the Deep Wounds double application (3.7).

**(b) DBC needed**: all effects of 29836/29859 (aura type 109 or 42, class mask, trigger, haste value `[INFER]` +5/10 % attack speed), and 30069/30070 (`[INFER]` +2/4 % physical damage taken, duration).

### 3.10 Sudden Death — 29723 / 29725 / 29724 → 52437; Execute 5308 … 47471 → 20647

**(a) Code / SQL**
- **Talent** `[SQL] spell_proc -29723`: family warrior, masks 0, SpellTypeMask DAMAGE, phase HIT, Chance and ProcFlags from DBC.
  - The script `spell_warr_extra_proc` (`SWr:1095-1151`) only adds T10-4P behaviour. Without T10 it lets the default `PROC_TRIGGER_SPELL` cast 52437.
  - The script `spell_war_sudden_death_aura` (`SWr:990-1008`) uses `DoAfterCheckProc`. **`Aura::CallScriptAfterCheckProcHandlers` is never called** anywhere in the current proc pipeline (only defined at `SA:2757`), so that script is dead code.
- **Buff 52437** `[SQL]`: school physical, family warrior, Mask0 **0x20000000 (Execute)**, ProcFlags 0x10 (DONE_SPELL_MELEE), **phase FINISH**, Charges from DBC.
  - It lets Execute bypass `TargetAuraState HEALTHLESS_20` through `ABILITY_IGNORE_AURASTATE` `[INFER]` (DBC) and `HasAuraState` (`U:7434-7443`).
  - It is spent at Execute's FINISH, if DBC `ProcCharges ≥ 1`.
- **Execute script** `spell_warr_execute` (bound to −5308; `SWr:380-435`), on `EFFECT_0 DUMMY` hit. All rage values are internal (×10):

  ```text
  rageUsed = min(300 − PowerCost(Execute), currentRage)        # max 30 rage in total, including the base cost
  newRage  = max(0, currentRage − rageUsed)
  if caster has PROC_TRIGGER_SPELL eff0 aura with SpellFamily GENERIC and icon 1989 (Sudden Death):   # SWr:78, 414-418
      newRage = max(newRage, SD.Effects[1].CalcValue() × 10)   # keep 3/7/10 rage [INFER]; applies to ANY Execute
  SetPower(RAGE, newRage)
  if Glyph of Execution 58367: rageUsed += amount × 10          # extra damage, not extra cost
  bp = EffectValue + rageUsed × Effects[0].DamageMultiplier + 0.2 × AP
  cast 20647 (Execute damage) with bp                           # 20647 is ALWAYS_HIT (SIC:43-58); misses are only from 5308 itself (SendMiss)
  ```

  - `DamageMultiplier` is DBC `EffectChainAmplitude_1`, per **internal** rage unit (`SI:338`). `[INFER]` 3.8 at rank 9, i.e. "38 per rage".

**(b) DBC needed**
- 29723/29725/29724: `ProcChance` (`[INFER]` 3/6/9 %), `ProcTypeMask`, `SpellClassSet` (must be 0 = GENERIC), `SpellIconID` 1989, `EffectBasePoints_2` (rage kept).
- 52437: `DurationIndex` (`[INFER]` 10 s), `EffectAura` 262 and class mask, `ProcCharges`.
- Execute: `EffectBasePoints_1`, `EffectChainAmplitude_1`, rage cost, `TargetAuraState` (20 %).
- 20647: effect type, school, `DefenseType`.

### 3.11 Second Wind — 29834 / 29838 → heals 29841 / 29842

**(a) Code / SQL**
- `[SQL] spell_proc -29834`: family 0, SpellTypeMask 5 (DAMAGE|NO_DMG_HEAL), phase 0, HitMask 0, AttributesMask 0, ProcFlags from DBC (`[INFER]` TAKEN spell flags).
- Script `spell_warr_second_wind` (`SWr:1010-1063`):

  ```text
  CheckProc: spell exists and (spell.AllEffectsMechanicMask & (ROOT|STUN)) and actionTarget != actor
  Proc:      29838 → cast 29842;  29834 → cast 29841;  42770 → 42771 (on self)
  ```

- **Triggered roots and stuns do not proc it.** The incoming spell is the attacker's. With `AttributesMask` 0, `GetProcEffectMask` rejects triggered spells (`SA:2246-2253`) unless DBC 29834/29838 has `SPELL_ATTR3_CAN_PROC_FROM_PROCS`.
  - Procs: Frost Nova, Deep Freeze and Water Elemental Freeze (pet cast, not triggered).
  - Does not proc: Frostbite 12494 and Shattered Barrier 55080 (both triggered).
- **Mechanic gate.** The ROOT/STUN mechanic check uses DBC `Mechanic` / `EffectMechanic`. If Frost Nova or Frostbite use FREEZE(13) instead of ROOT(7), they do not qualify.

**(b) DBC needed**: `ProcTypeMask`, `ProcChance`, `AttributesEx3`; 29841/29842 effects (`[INFER]` 5/10 % max HP and 10/20 rage over 10 s), `EffectAuraPeriod`, `DurationIndex`. Also the `Mechanic` fields of every mage CC.

### 3.12 Anger Management 12296, Endless Rage 29623

- **Anger Management** has no repo reference: pure DBC. `[INFER]` `PERIODIC_ENERGIZE` rage, `EffectBasePoints` 10 (= 1 rage) every `EffectAuraPeriod` 3000 ms.
- **Endless Rage** has no repo reference, but its aura type `SPELL_AURA_MOD_RAGE_FROM_DAMAGE_DEALT` (213) is consumed in `RewardRage`. The percent is added only for **damage dealt** by white swings (`U:15692`; see 1.11). DBC: `EffectBasePoints` (`[INFER]` +25 %).

### 3.13 Unrelenting Assault — 46859 / 46860 → 64849 / 64850

See 3.5 for the script. The debuff is cast only on **player** targets that are **casting** (`UNIT_STATE_CASTING`) when Overpower hits. The cooldown/damage spell mods are DBC.

### 3.14 Bladestorm — 46924 (whirlwind ticks 50622 main hand, 44949 off hand)

**(a) Code**: no ID reference.
- **Ability lockout.** The aura `SPELL_AURA_ALLOW_ONLY_ABILITY` sets `PLAYER_ALLOW_ONLY_ABILITY` (`SAE:3216-3235`). While it is set, any non-triggered cast that is not a next-swing spell fails with `SPELL_FAILED_SPELL_IN_PROGRESS` (`S:5870-5875`).
- **Interruption.** If a periodic-trigger tick cannot be cast, the parent aura is ended (`S:3635-3646`; the comment cites Bladestorm vs disarm). However, `Player.cpp:12827-12839` deliberately keeps non-passive auras like Bladestorm alive when disarmed. Treat disarm interplay as uncertain. It is irrelevant against a mage anyway.
- **Sweeping Strikes** special-cases 50622 with a 500 ms internal flag (`SWr:654-660`, `SWr:692-693`). That is irrelevant in 1v1 (3.15).

**(b) DBC needed**: `DurationIndex` (`[INFER]` 6 s), periodic `EffectAuraPeriod` (`[INFER]` 1 s) and `EffectTriggerSpell` (50622), the `MECHANIC_IMMUNITY_MASK` effect (`EffectMiscValue`; immunity mapping in `SI:2256-2400`), `RecoveryTime` (`[INFER]` 90 s), rage cost; 50622 weapon-damage effect.

### 3.15 Other warrior mechanics with code (relevant to the duel)

| Spell / talent | Code / SQL facts | Cite |
|---|---|---|
| Sword Specialization 12281 … (extra attack 16459) | `spell_proc -12281`: SpellTypeMask DAMAGE, HIT, **ICD 6000 ms**, chance from DBC. Extra attacks cannot chain-proc themselves or other Sword Spec / Hack and Slash attacks. | `[SQL]`, `SAE:1260-1281`, `U.h:300` |
| Wrecking Crew 46867 … | `spell_proc -46867`: HitMask CRIT, triggers an Enrage (DBC). Spell group 1104 "Warrior Enrages" EXCLUSIVE. | `[SQL]` |
| Sweeping Strikes 12328 | Needs a *second* nearby target (`SelectNearbyNoTotemTarget` excludes the current one), so in 1v1 `CheckProc` returns false and no charge is used. `SIC:1171-1175` adds `NOT_SHAPESHIFTED`. | `SWr:624-710` |
| Impale | `SPELLMOD_CRIT_DAMAGE_BONUS` on the bonus portion of melee-spell crits. | `U:1573-1575` |
| Slam 1464 … → 50783 | Dummy → `CastCustomSpell(50783, bp0 = effectValue)`, triggered; 50783 is ALWAYS_HIT. A miss of the parent is reported as 50783's miss. | `SWr:318-353`, `SIC:43-58` |
| Heroic Strike 29707 / 30324 / 47449 / 47450 | +35 % hit damage if the target has a Piercing Howl / Dazed snare (warrior [1] 0x20 / 0x200000), any icon-15 daze/snare, Aftermath 18118, Blast Wave or Avenger's Shield. | `SWr:932-988` |
| Victory Rush 34428 | Damage = `EffectValue %` × AP (`SE:370-372`). Consumes Victorious 32216 (`spell_proc`: charges 1, FINISH; and the script `OnCast` removes it). | `SWr:112-126` |
| Shattering Throw 64382 → 64380 | `spell_linked_spell` 64382 → 64380. The script removes every aura with `MECHANIC_IMMUNE_SHIELD` (Ice Block if its DBC `Mechanic` = 29). AP coefficient **0.5** (`spell_bonus_data`). `ALLOW_ITEM_SPELL_IN_PVP` (`SIC:5098-5103`). | `SWr:604-622` |
| Heroic Throw 57755 | AP coefficient 0.5 (`spell_bonus_data`). | `[SQL]` |
| Intercept 20252 → 20253 | Stun 20253: AP coefficient 0.12; corrections add `NO_ATTACK_DODGE` / `PARRY`. If 20252 uses `SPELL_EFFECT_CHARGE` like Charge `[INFER]`, the same check makes it **unusable while rooted**. | `SIC:4978-4992`, `S:6426-6433` |
| Spell Reflection 23920 | `spell_proc`: HitMask 0x800 REFLECT, so a charge drops only on an actual reflect. Reflect is rolled when the target is added, i.e. at the mage's **cast** (`S:2461-2468`). | `[SQL]` |
| Intimidating Shout 5246 | The script removes the primary target from the fear effects (`EFFECT_1` / `EFFECT_2`). In 1v1 the mage gets only effect 0 (DBC). | `SWr:543-561` |
| Retaliation 20230, Recklessness 1719, Shield Wall | Category 132 with `NO_CATEGORY_COOLDOWN_MODS`. Recklessness `spell_proc`: REQ_SPELLMOD, charges from DBC. | `SIC:1184-1192`, `SIC:5359-5363` |
| Glyph of Heroic Strike 58357, Glyph of Revenge 58364, Glyph of Blocking 58375 | `spell_proc` rows in §5. | `[SQL]` |

---

## 4. `spell_bonus_data` (effective rows) for the spells above

Columns: `direct_bonus / dot_bonus / ap_bonus / ap_dot_bonus`. A spell missing a row uses its rank-1 row (`SM:947-961`). With no row at all, it uses DBC `EffectBonusMultiplier`, and `DmgClass NONE` spells get no SP (1.3).

| Spell | Rows | Comment |
|---|---|---|
| Frostbolt | 116: 0.172 · 205: 0.283 · 837: 0.488 · 7322: 0.743 · 8406, 8407, 8408, 10179, 10180, 10181, 25304, 27071, 27072, 38697, 42841, **42842: 0.857** / 0 / 0 / 0 | Mage - Frost Bolt |
| Ice Lance | 30455, 42913, **42914: 0.1429** / 0 / 0 / 0 | Mage - Ice Lance |
| Frost Nova | 122: 0.018 · 865, 6131, 10230: 0.043 · 27088, **42917: 0.193** / 0 / 0 / 0 | Mage - Frost Nova |
| Cone of Cold | 120, 8492, 10159, 10160, 10161, 27087, 42930, **42931: 0.2036** / 0 / 0 / 0 | Mage - Cone of Cold |
| Deep Freeze (damage) | **71757: 2.143** / 0 / 0 / 0 (never fires vs players, 2.12) | Mage - Deep Freeze |
| Frostfire Bolt | 44614, **47610: 0.857** / **0** / 0 / 0 (its DoT part gets no SP) | Mage - Frostfire Bolt |
| Fireball | 133: 0.123 · 143: 0.271 · 145: 0.5 · 3140: 0.793 · 8400 … **42833: 1.0** / **0** / 0 / 0 | Mage - Fire ball |
| Fire Blast | 2136: 0.204 · 2137: 0.332 · 2138 … **42873: 0.4286** | Mage - Fire Blast |
| Arcane Explosion | 1449: 0.166 · 8437 … **42921: 0.214** | |
| Arcane Blast | 30451 … 42897: 0.714 | |
| Blizzard ticks | 42208-42213, 42198, 42937, 42938: 0.1429 | Mage - Blizzard Triggered Spell |
| Water Elemental Waterbolt | 31707, 72898: 0.83 | Pet Mage |
| Mirror Image | 59638 Frostbolt 0.3 · 59637 Fire Blast 0.15 | Pet Mage |
| Thunder Clap | 6343 … 47502: 0 / 0 / **0.12** / 0 | Warrior |
| Intercept (stun hit) | 20253: 0 / 0 / **0.12** / 0 (61491 also 0.12). 30153 / 30195 / 30197 / 47995 at 0.028 are the warlock pet version. | Warrior - Intercept |
| Heroic Throw | 57755: 0 / 0 / **0.5** / 0 | (comment says "Shattering Throw") |
| Shattering Throw | 64382: 0 / 0 / **0.5** / 0 | |
| Revenge | 6572 … 57823: 0 / 0 / 0.31 / 0 | |

**No row:** Blink, Deep Freeze 44572, all Arms abilities (Mortal Strike, Overpower, Slam, Execute 20647, Hamstring, Rend, Deep Wounds 12721, Charge, Bladestorm / Whirlwind) and the Frostbite / Freeze roots.
- Weapon-damage abilities use `MeleeDamageBonusDone`, which has no coefficient table.
- Rend and Deep Wounds use DBC `EffectBonusMultiplier` × physical spell damage, which is ≈ 0.

---

## 5. `spell_proc` (effective rows) for the spells above

Masks are hex. `0` in `ProcFlags` / `Chance` / `Charges` means DBC fallback (§0.3).

| SpellId | Name | School | Fam | Mask0 | Mask1 | Mask2 | ProcFlags | Type | Phase | Hit | Attr | PPM | Chance | CD ms | Charges |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| −168 | Frost Armor chill | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0x403 | 0x2 | 0 | 0 | 0 | 0 |
| −7302 | Ice Armor chill | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0x403 | 0x2 | 0 | 0 | 0 | 0 |
| −1463 | Mana Shield | 0 | 3 | 0 | 0 | 0 | 0 | 1 | 0 | 0x400 | 0 | 0 | 0 | 0 | 0 |
| −11180 | Winter's Chill | 16 | 3 | 0 | 0 | 0 | 0 | 0 | 2 | 0x3 | 0 | 0 | 0 | 0 | 0 |
| −11185 | Improved Blizzard | 0 | 3 | 0x80 | 0 | 0 | 0x10000 | 1 | 2 | 0 | 0x2 | 0 | 0 | 0 | 0 |
| −11255 | Improved Counterspell | 0 | 3 | 0x4000 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| −31569 | Improved Blink | 0 | 3 | 0x10000 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 44543 | Fingers of Frost r1 | 0 | 3 | 0x100220 | 0x1000 | 0 | 0 | 0 | **1** | 0 | 0x2 | 0 | **7** | 0 | 0 |
| 44545 | Fingers of Frost r2 | 0 | 3 | 0x100220 | 0x1000 | 0 | 0 | 0 | **1** | 0 | 0x2 | 0 | **15** | 0 | 0 |
| 74396 | Fingers of Frost (charges) | 84 | 3 | 0x28E212F7 | 0x119048 | 0 | 0x10000 | 0 | **3** | 0 | 0x2 | 0 | 0 | 0 | 0 (→ 2 via `SIC`) |
| −44546 | Brain Freeze | 0 | 3 | 0x2E0 | 0x1000 | 0 | 0x11000 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 57761 | Fireball! | 0 | 3 | 0x1 | 0x1000 | 0 | 0x10000 | 1 | **1** | 0 | **0x8** | 0 | 0 | 0 | **1** |
| −44557 | Enduring Winter | 0 | 3 | 0x20 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | **6000** | 0 |
| 56372 | Glyph of Ice Block | 0 | 3 | 0 | 0x80 | 0 | 0x4000 | 4 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 56374 | Glyph of Icy Veins | 0 | 3 | 0 | 0x4000 | 0 | 0x4000 | 4 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 56375 | Glyph of Polymorph | 0 | 3 | 0x1000000 | 0 | 0 | 0x10000 | 4 | 2 | 0x801 | 0 | 0 | 0 | 0 | 0 |
| 71761 | Deep Freeze immunity state | 0 | 3 | 0 | 0x100000 | 0 | 0 | 5 | 2 | 0x100 | 0 | 0 | 0 | 0 | 0 |
| 1719 | Recklessness | 0 | 4 | 0x2E600444 | 0x404745 | 0 | 0 | 1 | 2 | 0 | 0x8 | 0 | 0 | 0 | 0 |
| −12281 | Sword Specialization | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | 0 | 0 | 0 | 0 | **6000** | 0 |
| −12289 | Improved Hamstring | 0 | 4 | 0x2 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 12328 | Sweeping Strikes | 0 | 4 | 0 | 0 | 0 | 0 | 1 | 2 | 0 | 0x2 | 0 | 0 | 0 | 0 |
| −12834 | Deep Wounds | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | **0x2** | 0 | 0 | 0 | 0 | 0 |
| 23920 | Spell Reflection | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0x800 | 0 | 0 | 0 | 0 | 0 |
| −29723 | Sudden Death | 0 | 4 | 0 | 0 | 0 | 0 | 1 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 52437 | Sudden Death (buff) | 1 | 4 | 0x20000000 | 0 | 0 | 0x10 | 0 | **4** | 0 | 0 | 0 | 0 | 0 | 0 |
| −29834 | Second Wind | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 32216 | Victorious | 0 | 4 | 0 | 0x100 | 0 | 0x10 | 1 | 4 | 0 | 0 | 0 | 0 | 0 | 1 |
| −46854 | Trauma | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | **0x2** | 0 | 0 | 0 | 0 | 0 |
| −46867 | Wrecking Crew | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | 0x2 | 0 | 0 | 0 | 0 | 0 |
| −56636 | Taste for Blood | 0 | 4 | 0x20 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | **5800** | 0 |
| 60503 | Taste for Blood (buff) | 1 | 4 | 0x4 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 64976 | Juggernaut | 0 | 4 | 0x1 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 58357 | Glyph of Heroic Strike | 0 | 4 | 0x40 | 0 | 0 | 0 | 0 | 2 | 0x2 | 0 | 0 | 0 | 0 | 0 |
| 58364 | Glyph of Revenge | 0 | 4 | 0x400 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 58372 | Glyph of Hamstring | 0 | 4 | 0x2 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 58375 | Glyph of Blocking | 0 | 4 | 0 | 0x200 | 0 | 0x10 | 1 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| 58386 | Glyph of Overpower | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0x20 | 0 | 0 | 0 | 0 | 0 |

**No `spell_proc` row** (so the DBC-generated default applies, if DBC `ProcTypeMask ≠ 0`, §0.4): Frostbite 11071+, Shatter, Ice Shards, Permafrost, 44544, 12494, Frost Nova and the other CC auras (damage cap), Blood Frenzy, Improved Overpower, Unrelenting Assault, Anger Management, Endless Rage, Bladestorm, Charge / Improved Charge, 65156, 7922, Hamstring, Mortal Strike, Rend.

---

## 6. Other SQL that touches these spells

| Table | Effective rows | Effect |
|---|---|---|
| `spell_script_names` | Mage: −44546 brain_freeze, 74396 fingers_of_frost, −44614 frostfire_bolt, 48108/57761 gen_extra_effects, 71761 deep_freeze_immunity_state, 45438 ice_block, 11958 cold_snap, −11426 ice_barrier (+ _aura), −1463 mana_shield, −11185 imp_blizzard, 31687 summon_water_elemental, 35657-35660 pet_scaling, 56372/56374/56375 glyphs, 55342 mirror_image, −543/−6143 fire_frost_ward. Warrior: −100 charge, −772 rend, −12162 deep_wounds, −12834 deep_wounds_aura, −5308 execute, −1464 slam, 7384/7887/11584/11585 overpower, −29834 second_wind, −29723 war_sudden_death_aura **and** warr_extra_proc, −46913 extra_proc, 12328/18765/35429 sweeping_strikes, 29707/30324/47449/47450 heroic_strike, 64380/65941 shattering_throw, 5246 intimidating_shout, 34428 victory_rush, 20230 retaliation, 12975 last_stand. No non-class script is bound to any listed ID, except 57669 → `spell_gen_replenishment`. | Scripts quoted in §2 and §3. |
| `spell_ranks` | Chains: Frostbolt (16), Ice Lance (3), Frost Nova (6), Cone of Cold (8), Charge (3), Mortal Strike (8), Rend (10), Execute (9), Slam (8), Heroic Strike (13), 12162→12850→12868 (Deep Wounds triggers), 30069→30070 (Blood Frenzy debuff), 46856→46857 (Trauma debuff), 12484→12485→12486 (Improved Blizzard chill). Hamstring, Overpower, Blink, Deep Freeze, Bladestorm, Whirlwind and Intercept are single rank. Talent ranks come from `Talent.dbc`. | Rank-based logic: `GetRank()` in the Rend, Deep Wounds and FoF-sync code. |
| `spell_group` + `spell_group_stack_rules` | 1097 {122, 33395, 55080} rule 1 EXCLUSIVE · 1061 {12294, 19434, 56112, subgroup 1057 = 13218} rule 4 EXCLUSIVE_HIGHEST · 1108 {30069, 58684} rule 4 · 1059 {6136, 7321, 6343 Thunder Clap, …} rule 3 EXCLUSIVE_SAME_EFFECT · 1062 {1160 Demoralizing Shout, 99, 67, 24423, subgroup 1063 = 702} rule 4 · 1037 {12579, …} rule 3 · 1104 {12880, 57514, 57518} rule 1 · 1032 {46856} (no rule) · 1003 {6673} rule 4 · 1091 {469} rule 0. | Aura exclusivity. |
| `spell_custom_attr` | 12579 → 0x400000 `SINGLE_AURA_STACK`; 12323 → 0 (no-op). | |
| `spell_linked_spell` | 64382 → 64380 (type 0, on cast). No rows for Charge / 7922, Juggernaut, Frost Nova, Frostbite, FoF. | |
| `spell_cooldown_overrides` | No rows for any listed spell. | |
| `spell_cone` | No rows for Cone of Cold (2.4). | |

---

## 7. DBC fill-in checklist (fields the simulator still needs)

The `[INFER]` column holds 3.3.5 tooltip hints only. They are unverified. Use them to sanity-check your DBC import, not as data.

| Spell(s) | Required DBC fields | `[INFER]` tooltip hint |
|---|---|---|
| Frostbolt 42842 | `EffectBasePoints_1`, `EffectDieSides_1`, `EffectBasePoints_2`, `DurationIndex`, `CastingTimeIndex`, `ManaCostPct`, `RangeIndex`, `Speed`, `SpellVisualID_1`, `Mechanic`/`EffectMechanic_2` | 799-861; −40 %; 9 s; 3.0 s |
| Ice Lance 42914 | `EffectBasePoints_1`, `EffectDieSides_1`, `ManaCostPct`, `RangeIndex`, `Speed`, `SpellIconID` (186), `SpellClassMask_1..3` | instant |
| Frost Nova 42917 | damage BP/DieSides, `DurationIndex`, `RecoveryTime`, `EffectRadiusIndex`, `AuraInterruptFlags`, `ProcTypeMask`, `ProcChance`, `Mechanic`/`EffectMechanic`, `SpellIconID` | 8 s root, 25 s CD, 10 yd |
| Cone of Cold 42931 | damage, snare value, `DurationIndex`, `RecoveryTime`, `EffectRadiusIndex`, `ImplicitTargetA` | −50 %, 8 s, 10 s CD |
| Blink 1953 | `EffectRadiusIndex_1`, mechanic-immunity effects (`EffectAura`, `EffectMiscValue`, duration), `Attributes(Ex/Ex5)`, `RecoveryTime`, `ManaCostPct` | 20 yd, 15 s |
| FoF 44543/44545, 44544, 74396 | `ProcTypeMask`, `EffectTriggerSpell_1`, `EffectBasePoints_1`; 44544 `DurationIndex`, `ProcTypeMask`/`ProcCharges` (A1); 74396 `DurationIndex` | 7/15 %, 15 s |
| Shatter 11170/12982/12983 | `EffectMiscValue_1` (849/910/911), `EffectSpellClassMask*_1` | — |
| Frostbite 11071/12496/12497, 12494 | `EffectAura_N`, `EffectTriggerSpell_N`, `EffectSpellClassMask*`, `ProcTypeMask`, `ProcChance`, `AttributesEx3`; 12494 `DurationIndex`, `Mechanic`, `AuraInterruptFlags`, `ProcTypeMask` | 5/10/15 %, 5 s |
| Ice Shards 11207/12672/15047 | `EffectMiscValue_1` (15), `EffectBasePoints_1`, class mask | +33/66/100 % crit bonus |
| Permafrost 11175/12569/12571, 68391 | all effects; 68391 `EffectAura`/BP/`DurationIndex` | +1/2/3 s, −4/7/10 % speed, −7/13/20 % healing |
| Brain Freeze 44546/44548/44549, 57761 | `ProcChance`, `AttributesEx3`; 57761 `DurationIndex`, spellmod effects, class mask | 5/10/15 %, 15 s |
| Deep Freeze 44572 | `DurationIndex`, `RecoveryTime`, `TargetAuraState`, `SpellClassMask_2`, `Mechanic`, `ProcTypeMask`/`AuraInterruptFlags` | 5 s stun, 30 s CD |
| Charge 11578, 7922, 34846, Improved Charge, Juggernaut 64976/65156 | Charge `EffectBasePoints_2`, `Effect_3`/`EffectTriggerSpell_3`, `RangeIndex`, `RecoveryTime`, `Speed`, `Attributes`; 7922 `DurationIndex`, `SpellClassMask_1`; spellmods; 65156 `DurationIndex`, crit mod, `ProcCharges` | 15 rage, 1.5 s stun, 8-25 yd, 15 s; +5/10 rage; +25 % crit, 10 s |
| Mortal Strike 47486 | weapon effect type + BP, healing debuff value + duration, `RecoveryTime`, rage cost | normalized +380; −50 % 10 s; 6 s CD |
| Rend 47465 | per-tick BP, `EffectAuraPeriod_1`, `DurationIndex`, `EffectBasePoints_3`, `Mechanic` | 380 total / 5 ticks / 15 s; +35 % above 75 % |
| Hamstring 1715, Improved Hamstring 12289/12668/23695, 23694 | snare value, duration; `ProcChance`, `ProcTypeMask`; 23694 `DurationIndex`, `TargetAuraSpell` | −50 % 15 s (code caps 10 s); 5/10/15 %, 5 s |
| Overpower 7384, Improved OP, Unrelenting Assault, 64849/64850 | weapon effect(s), `AttributesEx` (combo points), `AttributesEx7`, `RecoveryTime`, rage cost, spellmods | 5 s CD, cannot be dodged/parried/blocked; +25/50 % crit; −2/4 s CD; −25/50 % 6 s |
| Taste for Blood 56636-56638, 60503 | `ProcChance`, `ProcTypeMask`, 60503 `DurationIndex`, `EffectAura`, class mask, `ProcCharges` | 33/66/100 %, 9 s |
| Deep Wounds 12834/12849/12867, 12721 | `ProcChance`, `ProcTypeMask`, `EffectTriggerSpell_1`; 12721 `DurationIndex`, `EffectAuraPeriod_1`, `Mechanic` | 16/32/48 % over 6 s |
| Trauma 46854/46855, 46856/46857 | `ProcChance`, `ProcTypeMask`; debuff misc / BP / duration | +15/30 % bleed taken, 60 s |
| Blood Frenzy 29836/29859, 30069/30070 | all effects | +2/4 % physical taken; +5/10 % attack speed |
| Sudden Death 29723/29725/29724, 52437, Execute 47471, 20647 | `ProcChance`, `SpellClassSet` (0), `SpellIconID` (1989), `EffectBasePoints_2`; 52437 `DurationIndex`, `ProcCharges`; Execute `EffectBasePoints_1`, `EffectChainAmplitude_1`, rage cost | 3/6/9 %; keep 3/7/10 rage; 10 s; 1456 + 38/rage + 0.2 AP |
| Second Wind 29834/29838, 29841/29842 | `ProcTypeMask`, `AttributesEx3`; heal/energize values, period, duration | 5/10 % HP + 10/20 rage over 10 s |
| Anger Management 12296, Endless Rage 29623 | energize amount and period; rage % | 1 rage/3 s; +25 % |
| Bladestorm 46924, 50622 | duration, period, trigger, immunity mask, `RecoveryTime`, rage cost; 50622 weapon effect | 6 s, 1 s ticks, 90 s CD |
| All CC (Frost Nova, Frostbite, Freeze, Deep Freeze, 7922, 23694, Polymorph) | `Mechanic`/`EffectMechanic` (DR fallback, Second Wind, PvP-trinket-type immunities), `AuraInterruptFlags` and `ProcTypeMask` (break mechanism, 1.7) | — |

---

## 8. Ambiguities and open questions

| # | Question |
|---|---|
| A1 | Does DBC 44544 have `ProcTypeMask`/`ProcCharges`? If yes, there is a second, HIT-phase charge path for FoF (2.6). |
| A2 | Is Frostbite DBC `PROC_TRIGGER_SPELL` (FoF sync works) or `ADD_TARGET_TRIGGER` (FoF sync never fires)? (2.8) |
| A3 | Frost Nova break mechanism: `AuraInterruptFlags TAKE_DAMAGE` (any damage) vs the 2652 damage cap (`ProcTypeMask` set). The Glyph of Frost Nova hook suggests the cap. (2.3, 1.7) |
| A4 | Frost Nova / Frostbite mechanic ROOT vs FREEZE decides whether Second Wind procs (3.11) and how mechanic-immunity effects (Blink, Bladestorm, PvP trinket) treat them. |
| A5 | Second Wind can only be triggered by non-triggered roots/stuns, unless DBC 29834/29838 carries `SPELL_ATTR3_CAN_PROC_FROM_PROCS`. |
| A6 | Taste for Blood and Sudden Death buffs: whether DBC `ProcCharges` = 1. With 0 they are never consumed by use, only by expiry. |
| A7 | The "Improved Hamstring needs an existing Hamstring" rule has no code. Only DBC `TargetAuraSpell` on 23694 could express it, and that check would always pass (3.4). |
| A8 | Juggernaut 64976's `spell_proc` row plus the script both may grant 65156. The duplicate is harmless. |
| A9 | Charge hit timing (rage and stun at cast vs on arrival) depends on DBC `Speed` for 100/6178/11578. |
| A10 | Deep Wounds applies target-side `%TAKEN` (e.g. Blood Frenzy) twice, by design of the current scripts (3.7). |
| A11 | Rend's weapon part bypasses DoT done-% mods. Whether Improved Rend boosts it depends on its spellmod op (3.3). |
| A12 | `spell_war_sudden_death_aura` is dead code, since `CallScriptAfterCheckProcHandlers` is never invoked. |
| A13 | Cone of Cold arc: 60° default unless its DBC implicit target is one of the `CONE_ENEMY_24/54/104` IDs, which AC interprets as degrees. |
