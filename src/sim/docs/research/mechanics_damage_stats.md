# Damage, hit tables and stats: mechanics spec (AzerothCore 3.3.5a)

Scope: damage formulas, attack/hit tables and character stats for a standalone 1v1 duel simulator
(level 80 vs level 80 players; first pairing Frost Mage vs Arms Warrior). Time/movement/auras/DR and
class-specific spell scripts are covered by other documents.

Source: `azerothcore-wotlk` (read only). All line numbers refer to that checkout.

Path abbreviations used below:

| Abbrev. | File |
|---|---|
| `U` | `src/server/game/Entities/Unit/Unit.cpp` |
| `U.h` | `src/server/game/Entities/Unit/Unit.h` |
| `SS` | `src/server/game/Entities/Unit/StatSystem.cpp` |
| `P` | `src/server/game/Entities/Player/Player.cpp` |
| `PU` | `src/server/game/Entities/Player/PlayerUpdates.cpp` |
| `O` | `src/server/game/Entities/Object/Object.cpp` |
| `S` | `src/server/game/Spells/Spell.cpp` |
| `SE` | `src/server/game/Spells/SpellEffects.cpp` |
| `SI` | `src/server/game/Spells/SpellInfo.cpp` |
| `SM` | `src/server/game/Spells/SpellMgr.cpp` |
| `SAE` | `src/server/game/Spells/Auras/SpellAuraEffects.cpp` |
| `OM` | `src/server/game/Globals/ObjectMgr.cpp` |
| `DB/` | `data/sql/base/db_world/` |

Conventions:
* "chance" values are float percent (5.0 = 5%) unless marked "hundredths" (int, 500 = 5%).
* `AddPct(x, p)`: `x += T(x * p / 100)`. `CalculatePct(x, p)`: `T(x * p / 100)`. `ApplyPct(x, p)`: `x = T(x*p/100)`.
  `T` is the type of `x`, so integer `x` truncates toward zero (`src/common/Utilities/Util.h:51-68`).
* Auras of type "modifier" are summed (`GetTotalAuraModifier`). Auras of type "multiplier" are multiplied as
  `prod(1 + amount/100)` (`GetTotalAuraMultiplier`, `U:5964-6016`). Spell-group "same effect" rules take the
  highest amount within a group.
* Spell modifiers (talents that use `SPELLMOD_*`), `P:10021-10100`: FLAT mods are summed. PCT mods are summed
  additively, as `totalmul = 1 + sum(pct)/100`, except `SPELLMOD_DAMAGE` and `SPELLMOD_DOT`, which multiply. The
  result is `value = value*totalmul + totalflat` (for CASTING_TIME, DURATION and COST it is
  `(value+flat)*mul`), then cast back to the type of `value`, so integer values truncate.

---------------------------------------------------------------------------------------------------

## 0. Level-80 quick reference

| Quantity | Value at 80 | Source |
|---|---|---|
| Max skill for level (weapon, defense) | `5*level = 400` | `U.h:1212` |
| Melee hit rating per 1% | 32.79 | `gtCombatRatings` id 579 (`DB/gtcombatratings_dbc.sql`) |
| Spell hit rating per 1% | 26.232 | id 779 |
| Crit rating per 1% (melee/ranged/spell) | 45.906 | ids 879/979/1079 |
| Haste rating per 1% (melee/ranged/spell) | 32.79 | ids 1779/1879/1979 |
| Expertise rating per 1 expertise point (0.25% dodge/parry) | 8.1975 | id 2379 |
| Armor penetration rating per 1% | 15.3953 / 1.1 = **13.99573** (all classes have scalar 1.1) | id 2479 + `gtOCTClassCombatRatingScalar` ids 25 (Warrior) / 249 (Mage) |
| Resilience rating per 1% (`CR_CRIT_TAKEN_*`) | 94.2712 | ids 1479/1579/1679 |
| Dodge / parry rating per 1% | 45.2502 | ids 279 / 379 |
| Block rating per 1% | 16.395 | id 479 |
| Defense rating per defense skill point | 4.9185 | id 179 |
| Armor DR (attacker level 80) | `armor / (armor + 15232.5)`, cap 75% | `U:2287-2299` |
| ArP armor cap constant (victim level 80) | 15232.5 | `U:2269-2276` |
| Resistance constant (caster level 80) | 400 | `U:2327-2335` |
| Rage conversion `c` | 453.32216 | `U:15680-15684` |
| Base melee miss vs player (1H/2H, same level) | 5% | `U:3578` |
| Base spell hit vs same-level target | 96% (4% miss) | `O:3577-3579` |
| Resilience: crit-chance reduction | 1 x res% | `U:14836-14868` |
| Resilience: crit-damage reduction | min(2.2 x res%, 33%) | `U.h:1281-1283` |
| Resilience: damage reduction (player sources) | min(2.0 x res%, 100%) | `U.h:1270-1272` |
| Max rage | 1000 internal units = 100 rage | `U:12129-12130` |
| GCD clamp | [1000, 1500] ms | `S:9207-9211` |

All game-table (gt*) values are present in the repo as complete SQL mirrors of the client DBCs
(`gtcombatratings_dbc.sql`: 3200 rows; `gtoctclasscombatratingscalar_dbc.sql`: 352 rows; the gtChanceTo* and gtRegen*
tables: 1100 rows; their base tables: 11 rows). The core loads the `.dbc` file and then the SQL table into the same store
(`src/server/game/DataStores/DBCStores.cpp:274`, e.g. `LOAD_DBC(sGtCombatRatingsStore, "gtCombatRatings.dbc", "gtcombatratings_dbc")` at :316).
**Spell.dbc is not in the repo.** That covers spell base points, die sides, `EffectBonusMultiplier`, DmgClass,
attributes, mechanics and talent effects. See §13.

---------------------------------------------------------------------------------------------------

## 1. Melee white attack (player attacker vs player victim)

### 1.1 Weapon damage roll

Entry: `Unit::CalculateMeleeDamage` (`U:1678-2018`). For each item damage index `i ∈ {0,1}` (index 1 is the
secondary/elemental damage of the weapon, usually 0):

```
damage = CalculateDamage(attType, normalized=false, addTotalPct=(school&NORMAL), itemDamagesMask=1<<i)   // U:1768
damage = MeleeDamageBonusDone(victim, damage, attType, nullptr, school)                                // U:1770
damage = victim->MeleeDamageBonusTaken(this, damage, attType, nullptr, school)                         // U:1771
if physical: damages[i] = CalcArmorReducedDamage(this, victim, damage, nullptr, 0, attType)            // U:1782-1786
```

`Unit::CalculateDamage` (`U:3174-3228`) ends with `return urand(uint32(minDamage), uint32(maxDamage));`. Both
bounds are truncated to integers and the roll is uniform over the inclusive range.

`Player::CalculateMinMaxDamage` (`SS:544-624`), damage index 0:

```
attackSpeedMod = GetAPMultiplier(attType, normalized)      // non-normalized: GetAttackTime(att)/1000 = UNHASTED weapon delay in s
baseValue  = UNIT_MOD_DAMAGE_MAINHAND[BASE_VALUE] + TotalAP(attType) / 14 * attackSpeedMod
basePct    = UNIT_MOD_DAMAGE_MAINHAND[BASE_PCT]
totalValue = UNIT_MOD_DAMAGE_MAINHAND[TOTAL_VALUE]         // SPELL_AURA_MOD_DAMAGE_DONE(physical) + weapon "+N damage" enchants (U:11707-11735, P:5196-5209)
totalPct   = addTotalPct ? UNIT_MOD_DAMAGE_MAINHAND[TOTAL_PCT] : 1   // = prod of SPELL_AURA_MOD_DAMAGE_PERCENT_DONE(physical, weapon-fit) (U:11743-11779)
min = ((weaponMin + baseValue) * basePct + totalValue) * totalPct
max = ((weaponMax + baseValue) * basePct + totalValue) * totalPct
```

Damage index 1 adds no AP and no modifiers (`SS:547-559`).

* `GetAttackTime(att)` is `BASEATTACKTIME_field / m_modAttackSpeedPct` (`U.h:917-921`). The field stores
  `delay * m_modAttackSpeedPct` (`U.h:928`), so this returns the **unhasted** weapon delay. AP/14 therefore uses
  base weapon speed.
* `TotalAP` = `(int(AP_base) + int(AP_mods)) * (1 + AP_multiplier)` (`U:11904-11926`). Its construction is in §9.4.
* The weapon's min/max/delay come from `item_template` (`dmg_min1`, `dmg_max1`, `delay`, ...), which is in the repo
  (`DB/item_template.sql`). With no weapon or a disarm: `BASE_MINDAMAGE/BASE_MAXDAMAGE` (`SS:596-607`).
* Off-hand is out of scope. For reference, it has a 0.5 factor in TOTAL_PCT (`U:11753-11756`) and +19% miss (§1.3).

`MeleeDamageBonusDone` (`U:9925-10113`), as relevant for white hits (`spellProto == nullptr`):

```
DoneFlat = SPELL_AURA_MOD_DAMAGE_DONE_CREATURE(creatureTypeMask)
APbonus  = victim.SPELL_AURA_MELEE_ATTACK_POWER_ATTACKER_BONUS + SPELL_AURA_MOD_MELEE_ATTACK_POWER_VERSUS(type)
if APbonus: DoneFlat += int32(APbonus / 14 * GetAPMultiplier(att, normalized))
DoneMod  = 1
if !(school & NORMAL): DoneMod *= MOD_DAMAGE_PERCENT_DONE(school)      // physical %-done is already in TOTAL_PCT
DoneMod *= MOD_DAMAGE_DONE_VERSUS(type) * MOD_DAMAGE_DONE_VERSUS_AURASTATE * class-script cases
tmp = (pdamage + DoneFlat) * DoneMod ; (SPELLMOD_DAMAGE only if spellProto) ; return uint32(max(tmp,0))
```

`MeleeDamageBonusTaken` (`U:10115-10205`):

```
TakenFlat = MOD_DAMAGE_TAKEN(school) + MOD_MELEE_DAMAGE_TAKEN
TakenMod  = MOD_DAMAGE_PERCENT_TAKEN(school) [* MOD_DAMAGE_FROM_CASTER * MOD_MECHANIC_DAMAGE_TAKEN_PERCENT if spellProto]
            * Cheat-Death dummy * MOD_MELEE_DAMAGE_TAKEN_PCT
return uint32(max((pdamage + TakenFlat) * TakenMod, 0))
```

### 1.2 Attack table: a single roll

`Unit::RollMeleeOutcomeAgainst` wrapper (`U:2973-2994`) converts each chance to hundredths with `int32(chance*100)`
and calls the table function (`U:2996-3172`):

```
skillBonus = 4 * (attackerWeaponSkill - victimMaxSkillForLevel)        // hundredths; 0 in 80v80 with max skill
roll = urand(0, 10000)                                                  // inclusive: 10001 outcomes
sum = 0
// MISS
if miss > 0 && roll < (sum += miss) -> MISS
// DODGE: skipped entirely if victim is a player and attacker is BEHIND (outside victim's front 180°) and victim has no SPELL_AURA_IGNORE_HIT_DIRECTION
dodge -= int32(attackerExpertise/4 * 100)                               // Player::GetExpertiseDodgeOrParryReduction, P:5378-5390
dodge += attacker.MOD_COMBAT_RESULT_CHANCE(VICTIMSTATE_DODGE) * 100
dodge  = int32(dodge * attacker.MOD_ENEMY_DODGE multiplier)
if victim casting (non-instant generic or channel) or UNIT_STATE_CONTROLLED: dodge = 0
if dodge > 0 && (dodge -= skillBonus) > 0 && roll < (sum += dodge) -> DODGE
// PARRY & BLOCK: both skipped if attacker is behind (any victim)
parry -= int32(attackerExpertise/4 * 100)
if casting/controlled: parry = 0
if parry > 0 && (parry -= skillBonus) > 0 && roll < (sum += parry) -> PARRY
if casting/controlled: block = 0
if block > 0 && (block -= skillBonus) > 0 && roll < (sum += block) -> BLOCK
// GLANCING: only if attacker is player/pet and victim is NOT player/pet and lower level  -> never in PvP (U:3113-3131)
// CRUSHING: only if attacker level >= victim+4 and attacker not player-controlled          -> never in PvP (U:3133-3156)
// CRIT
if crit > 0 && roll < (sum += crit) -> CRIT
-> NORMAL
```

* "Casting" means `victim->IsNonMeleeSpellCast(false, false, true)` (`U:3051, 3083, 3100`; definition `U:4017-4045`).
  It is true while a generic spell with cast time > 0 is being cast (but not once it is `DELAYED`, i.e. launched) and
  while any channel is active. `UNIT_STATE_CONTROLLED = CONFUSED | STUNNED | FLEEING` (`UnitDefines.h:218`). So a
  **casting, stunned, polymorphed (confuse) or feared victim can't dodge, parry or block**. Roots and snares do not
  block avoidance.
* Behind test: `!victim->HasInArc(M_PI, attacker)`, i.e. the attacker is outside the ±90° cone in front of the victim
  (`U:3031, 3066`).
* The table is one roll in fixed order: miss, dodge, parry, block, crit, hit. If the earlier entries already cover
  100%, crit is pushed off the table.
* An auto-attack against a sitting or sleeping player that did not miss becomes a CRIT (`U:1795-1799`, `U:2781`).

### 1.3 Component chances (player victim)

**Miss.** `MeleeSpellMissChance(victim, att, skillDiff, spellId=0)` (`U:14876-14924`):

```
miss = victim.GetUnitMissChance(att)              // 5.0 + victim.GetMissPercentageFromDefence() - victim.MOD_ATTACKER_MELEE_HIT_CHANCE  (U:3576-3589)
if !spellId && dual-wielding && no next-swing spell queued: miss += 19            // U:14888-14891
diff = -skillDiff ; victim is player: miss += diff>0 ? diff*0.04 : diff*0.02       // U:14895-14897
miss -= attacker.m_modMeleeHitChance                                               // = SPELL_AURA_MOD_HIT_CHANCE + hitRating/32.79 (SS:871-875)
clamp miss to [0, 60]
```

`skillDiff = GetWeaponSkillValue(att, victim) - victim->GetMaxSkillValueForLevel(attacker)`. Against a player
target the attacker's weapon skill is `GetMaxSkillValue(skill)` (400) plus `CR_WEAPON_SKILL*` rating (`U:3694-3713`),
so `skillDiff = 0` in 80v80.

`GetMissPercentageFromDefence` (`SS:726-751`), applied to the victim:
`nondim = (curDefenseSkill - 400)*0.04`, `dim = int32(defRating/4.9185)*0.04`,
`miss_bonus = nondim + dim*16/(dim + 16*k)`, where `miss_cap = 16` for every class and `k` is from §9.6.

**Dodge.** `GetUnitDodgeChance()` returns `Player::GetRealDodge()` (`U:3529-3533`). This is the diminished value
from §9.6, not the character-sheet field.

**Parry.** `GetUnitParryChance()` (`U:3546-3574`) is `m_realParry` (§9.6). It is used only if `CanParry()` (the
player has learned a spell with `SPELL_EFFECT_PARRY`, `SE:4910`) **and** has a main-hand or off-hand weapon.
**A mage can never parry**: `parry_cap[Mage] = 0.0f` forces `m_realParry = 0` (`SS:755-786`), and mages have no
Parry spell. A warrior has 5% base parry plus rating.

**Block.** `GetUnitBlockChance()` (`U:3591-3615`) is `PLAYER_BLOCK_PERCENTAGE` only if `CanBlock()` and a
non-broken item with `Block > 0` (a shield) is in the off-hand. Otherwise 0, which covers the mage and a 2H warrior.

**Crit.** `GetUnitCriticalChance(att, victim)` (`U:3617-3673`), player attacker:

```
crit  = PLAYER_CRIT_PERCENTAGE                       // sheet value (§9.5)
crit += victim.MOD_ATTACKER_MELEE_CRIT_CHANCE
crit += victim.MOD_CRIT_CHANCE_FOR_CASTER (auras cast by this attacker)
crit -= victim resilience%                           // ApplyResilience(victim,&crit,..,CR_CRIT_TAKEN_MELEE) -> GetMeleeCritChanceReduction()
crit += (attackerMaxSkillForLevel(400) - victim.GetDefenseSkillValue(attacker)) * 0.04
crit += victim.MOD_ATTACKER_SPELL_AND_WEAPON_CRIT_CHANCE
crit  = max(crit, 0)
```

`victim.GetDefenseSkillValue(player)` = `GetMaxSkillValue(SKILL_DEFENSE)` (400 at 80) + `uint32(defenseRating/4.9185)`
(`U:3514-3527`). Each point of defense rating skill therefore removes 0.04% crit with no diminishing returns.

### 1.4 Post-roll processing (white)

Code: `U:1800-1995`.
* MISS, DODGE and PARRY deal 0 damage. For DODGE and PARRY, `cleanDamage` is set to the post-armor damage that was
  avoided, which feeds rage (§10).
* CRIT: `damage *= 2`. Then `mod = victim.MOD_ATTACKER_MELEE_CRIT_DAMAGE + (prod_mult(attacker.MOD_CRIT_DAMAGE_BONUS, school) - 1)*100 + attacker.MOD_CRIT_PERCENT_VERSUS(creatureType)`
  and `AddPct(damage, mod)` (`U:1831-1857`). `SPELLMOD_CRIT_DAMAGE_BONUS` talents such as Impale are **not** applied to
  white hits.
* BLOCK: `blocked = victim.GetShieldBlockValue()` (×2 on critical block), subtracted from the damage (`U:1880-1916`).
  `GetShieldBlockValue = uint32(max(0,(flatBlockValue + Str*0.5 - 10) * pctMod))` (`P:5261-5268`).
* Resilience (attacker is a player, so `CanApplyResilience()` is true; `P:414`): see §5 (`U:1954-1970`).
* Absorbs via `CalcAbsorbResist`. Physical damage skips partial resists (`U:2354`). Then `DealDamage` (§7).
* Parry haste on the victim (time domain), `U:2040-2073`. If the remaining swing timer `t` is in `(20%,60%]` of the
  unhasted delay `D`, then `t = 0.2D`. If `t > 0.6D`, then `t -= 0.4D`.

---------------------------------------------------------------------------------------------------

## 2. Yellow (special) melee abilities

### 2.1 Two rolls

1. **Hit roll** when the target is added to the spell, `S:2460-2468`: `SpellHitResult` (`O:3743-3828`). This
   handles immunity, positive spells and reflect (`roll_chance_i(reflect%)`). It then dispatches on DmgClass:
   MELEE or RANGED goes to `Unit::MeleeSpellHitResult` (`U:3341-3512`).
2. **Crit roll** at launch, after damage is computed: `S:8720-8725`.
   `critChance = caster.SpellDoneCritChance(...)`, then `critChance = victim.SpellTakenCritChance(..., critChance, ...)`,
   then `crit = roll_chance_f(max(0, critChance))`.

`MeleeSpellHitResult` uses a single `roll = urand(0,10000)` with cumulative `tmp` in hundredths:

```
if SPELL_ATTR3_ALWAYS_HIT -> HIT
skillDiff = weaponSkill(att, victim) - victimMaxSkillForLevel           // 0 in 80v80
miss = uint32(MeleeSpellMissChance(victim, att, skillDiff, spellId)*100) // as §1.3 but NO dual-wield penalty, and
                                                                         // SPELLMOD_RESIST_MISS_CHANCE applied to a 100 base "hitChance"
if roll < miss -> MISS
if SPELL_ATTR0_NO_ACTIVE_DEFENSE -> HIT                                  // can miss, but no dodge/parry/block/resist
tmp += victim.GetMechanicResistChance(spell)*100 ; if roll < tmp -> RESIST
canDodge = !SPELL_ATTR7_NO_ATTACK_DODGE ; canParry = !SPELL_ATTR7_NO_ATTACK_PARRY
canBlock = SPELL_ATTR3_COMPLETELY_BLOCKED && !CU_DIRECT_DAMAGE           // partial blocks are handled later (§2.4)
if attacker behind victim: (victim is player -> canDodge=false); canParry=false; canBlock=false
SPELL_AURA_IGNORE_COMBAT_RESULT on the attacker can switch off dodge/parry/block for specific spells
dodge = int32(victimRealDodge*100) - skillDiff*4 + COMBAT_RESULT_CHANCE(DODGE)*100 ; dodge = int32(dodge*ENEMY_DODGE mult)
dodge -= int32(expertise/4*100) ; if dodge<0 or victim casting/controlled: dodge=0 ; tmp += dodge ; roll<tmp -> DODGE
parry = int32(victimRealParry*100) - skillDiff*4 - int32(expertise/4*100) ; <0 or casting/controlled -> 0 ; roll<tmp -> PARRY
block (only if canBlock) similar -> BLOCK
-> HIT
```

The same rules as for white attacks apply: no dodge, parry or block while the victim is casting or controlled, no
player dodge from behind, and nobody parries or blocks from behind. A mage has 0 parry and 0 block.

### 2.2 Weapon damage of abilities

`Spell::EffectWeaponDmg`, at `SPELL_EFFECT_HANDLE_LAUNCH_TARGET` (`SE:3528-3870`). All weapon effects of the spell are
handled at once, at the last weapon effect:

```
fixed_bonus  = sum CalculateSpellDamage(j) over WEAPON_DAMAGE / WEAPON_DAMAGE_NOSCHOOL / NORMALIZED_WEAPON_DMG effects
normalized   = any NORMALIZED_WEAPON_DMG effect
weaponPct    = product of WEAPON_PERCENT_DAMAGE effect values (as %)
if physical and (fixed_bonus or spell_bonus): fixed_bonus = int32(fixed_bonus * TOTAL_PCT(mainhand)); same for spell_bonus  // SE:3792-3815
weaponDamage = CalculateDamage(att, normalized, addTotalPct=isPhysical)                                               // SE:3826
   // not normalized and physical: uses the cached UNIT_FIELD_MIN/MAXDAMAGE (index 0 + index 1, TOTAL_PCT included); urand(min,max)
   // normalized: recomputes CalculateMinMaxDamage(att, true, true, ...) for both indices
for effects in order: weapon-damage effects: weaponDamage += fixed_bonus ; WEAPON_PERCENT_DAMAGE: ApplyPct(weaponDamage, weaponPct)
weaponDamage += spell_bonus ; ApplyPct(weaponDamage, totalDamagePercentMod)     // per-spell hardcoded % (e.g. Devastate stacks)
eff = MeleeDamageBonusDone(victim, max(weaponDamage,0), att, spell, school)    // + SPELLMOD_DAMAGE (spell-specific talents)
eff = victim.MeleeDamageBonusTaken(attacker, eff, att, spell, school)          // + MOD_DAMAGE_FROM_CASTER, mechanic-taken %
m_damage += eff
```

**Normalization** (`Unit::GetAPMultiplier`, `U:13239-13262`). Non-normalized uses the unhasted weapon delay in
seconds. Normalized uses:

| Weapon | Normalized speed |
|---|---|
| `INVTYPE_2HWEAPON` | **3.3** |
| 1H weapon | 2.4 |
| Dagger | 1.7 |
| Ranged, thrown | 2.8 |
| No weapon (fist) | 2.4 |

AP-scaling school-damage abilities (`SPELL_EFFECT_SCHOOL_DAMAGE` with `ap_bonus` in `spell_bonus_data`) go through
`SpellDamageBonusDone/Taken` instead (§4.5). Warrior entries are Thunder Clap 47502 (`ap_bonus` 0.12),
Intercept 20253/61491 (0.12), Revenge 57823 (0.31), Heroic Throw 57755 (0.5; the SQL comment mislabels it "Shattering
Throw") and Shattering Throw 64382 (0.5) (`DB/spell_bonus_data.sql`).

### 2.3 Crit chance of abilities

`SpellDoneCritChance` for DmgClass MELEE or RANGED (`U:8909-8937`):
`crit = PLAYER_CRIT_PERCENTAGE` (main hand), plus `SPELL_AURA_MOD_SPELL_CRIT_CHANCE_SCHOOL(spell school mask)`, then
`SPELLMOD_CRITICAL_CHANCE` (`U:8946-8947`; e.g. ability-specific crit talents). It returns 0 if the spell has
`SPELL_ATTR2_CANT_CRIT` or is not crit-capable (`SI:1200-1220`: only damage or heal effects can crit).

`SpellTakenCritChance` for MELEE (`U:9081-9137`, falling through into the RANGED branch):
`+ victim.MOD_ATTACKER_MELEE_CRIT_CHANCE`, `- victim resilience%`, `+ (400 - victimDefenseSkill)*0.04`. A sitting or
sleeping player target gives a 100% crit. Then `+ MOD_CRIT_CHANCE_FOR_CASTER` and
`+ MOD_ATTACKER_SPELL_AND_WEAPON_CRIT_CHANCE` (`U:9144-9155`).

### 2.4 Mitigation and crit multiplier of abilities

`CalculateSpellDamageTaken`, DmgClass MELEE or RANGED branch, applied when the spell hits (`U:1505-1611`):

```
if !SPELL_ATTR4_IGNORE_DAMAGE_TAKEN_MODIFIERS && IsDamageReducedByArmor(school, spell):  damage = CalcArmorReducedDamage(...)   // BEFORE crit
blocked = physical ? isSpellBlocked(victim, spell, att) : false          // roll_chance_f(blockChance + (weaponSkill-400)*0.04), front only, no shield -> 0 (U:3287-3311)
if crit:
   crit_bonus = 2*damage
   crit_mod   = victim.MOD_ATTACKER_MELEE_CRIT_DAMAGE (RANGED variant for ranged)
              + attacker.SUM(MOD_CRIT_DAMAGE_BONUS, spell school)        // ADDITIVE here (white uses product)
              + attacker.MOD_CRIT_PERCENT_VERSUS(creature type)
   AddPct(crit_bonus, crit_mod)            // int32 truncation
   crit_bonus -= damage                    // the extra part
   ApplySpellMod(SPELLMOD_CRIT_DAMAGE_BONUS, crit_bonus)   // Impale-type talents scale only the extra part
   damage += crit_bonus
if blocked: damage -= min(blockValue (x2 if critical block), damage)    // a hit can be crit AND blocked
resilience (CR_CRIT_TAKEN_MELEE, or _RANGED if attType == RANGED)       // §5
-> CalcAbsorbResist (absorbs only for physical)
```

Example: a 3% meta gem (`MOD_CRIT_DAMAGE_BONUS` 3) with Impale 2/2 (`SPELLMOD_CRIT_DAMAGE_BONUS` +20%) gives
`(2*1.03 - 1)*1.2 + 1 = 2.272x`. The spell-mod type of Impale comes from Spell.dbc, which is not in the repo. It is
the standard implementation, but verify it against the DBC.

### 2.5 Bleeds

* **Armor.** `IsDamageReducedByArmor` (`U:2206-2227`) returns false for non-physical schools, for
  `SPELL_ATTR0_CU_IGNORE_ARMOR` (set from `DB/spell_custom_attr.sql`: 46 entries, mostly NPC/boss spells, none of
  the standard Arms warrior ability ids), and for an
  effect with `ApplyAuraName == PERIODIC_DAMAGE` or `Effect == SCHOOL_DAMAGE` whose mechanic mask has `MECHANIC_BLEED`.
  The bleed exemption is only checked when an `effIndex` is passed. DoT ticks pass it (`SAE:6364`), so **bleed ticks
  ignore armor**. `CalculateSpellDamageTaken` does not pass it (`U:1526`), so a direct-damage bleed effect is still
  armor-reduced on that path. This is an AC quirk.
* **Miss.** Applying the bleed (e.g. Rend, DmgClass MELEE) uses `MeleeSpellHitResult` (miss, dodge, parry). Ticks
  never roll to hit, except persistent area auras (`SAE:6301-6304`).
* **Crit.** A tick can crit only if the caster has `SPELL_AURA_ABILITY_PERIODIC_CRIT` affecting the spell, or for
  Rupture (`SAE:1073-1104`). The crit chance is snapshotted at aura creation (`SAE:595-596`). **Rend and Deep Wounds
  ticks never crit.** When a tick does crit, it uses `SpellCriticalDamageBonus`, which gives 2x for DmgClass melee.
* **Resilience.** Ticks always use `CR_CRIT_TAKEN_SPELL` (`SAE:6394-6402`), even for physical bleeds.
* **Partial resist.** Physical damage never partially resists (`U:2354`).
* Bleed damage is increased by the victim's `MOD_MECHANIC_DAMAGE_TAKEN_PERCENT` (mechanic bleed) through
  `SpellDamageBonusTaken` (`U:8706-8735`).

---------------------------------------------------------------------------------------------------

## 3. Spells (magic) — hit and resist

### 3.1 `MagicSpellHitResult` (`O:3534-3672`)

```
if SPELL_ATTR3_ALWAYS_HIT or SPELL_ATTR7_NO_ATTACK_MISS -> HIT
levelDiff = victimLevel - casterLevel                            // 0 in 80v80
modHitChance = levelDiff < 3 ? 96 - levelDiff : 94 - (levelDiff-2)*MULT    // MULT = 7 vs players (config, only if levelDiff>=3)
ApplySpellMod(SPELLMOD_RESIST_MISS_CHANCE, modHitChance)         // int32; flat hit talents
modHitChance += caster.MOD_INCREASES_SPELL_PCT_TO_HIT(school)
modHitChance += victim.MOD_ATTACKER_SPELL_HIT_CHANCE(school)
if AoE: modHitChance -= victim.MOD_AOE_AVOIDANCE
modHitChance -= int32(victim CR_HIT_TAKEN_SPELL %)              // no gear source in 3.3.5a
HitChance = modHitChance*100 + int32(caster.m_modSpellHitChance*100)   // m_modSpellHitChance = MOD_SPELL_HIT_CHANCE + hitRating/26.232 (SS:883-887)
clamp HitChance to [100, 10000]
tmp  = 10000 - HitChance
rand = irand(1, 10000)
if rand < tmp -> MISS                                            // P(miss) = (tmp-1)/10000; 4% nominal -> 3.99%
tmp += victim.GetMechanicResistChance(spell)*100
if negative spell (not NO_CAST_LOG):
    if all effects are auras: tmp += max+/min- of victim.MOD_DEBUFF_RESISTANCE(dispel type)*100
    if CU_BINARY_SPELL and school not physical/holy: tmp += int32(GetEffectiveResistChance(caster, school, victim, spell)*10000)
if rand < tmp -> RESIST                                          // full resist
deflect (victim.SPELL_AURA_DEFLECT_SPELLS, only when not stunned and in front) -> DEFLECT
-> HIT
```

The hit result is decided when the target is added at cast completion (`S:2463`), before the projectile travels.
Travel delay is `floor(max(dist,5)/Speed*1000)` ms (`S:2474-2483`).

**80v80 result: 4% base miss (3.99% effective). Hit rating: 26.232 per 1%. Spell hit caps at 100%; there is no
unavoidable 1% miss in AC.**

### 3.2 Partial resists and the resist chance

`GetEffectiveResistChance(owner, school, victim, spell, casterLevel)` (`U:2302-2338`):

```
R = victim.GetResistance(schoolMask)                // lowest resistance among the schools in the mask (U:15884-15893)
R += caster.MOD_TARGET_RESISTANCE(school)           // negative = penetration auras
R -= player.GetSpellPenetrationItemMod()            // ITEM_MOD_SPELL_PENETRATION
R  = max(R, 0)
if !binary: R += max((victimLevel - casterLevel)*5, 0)
C  = level>60 ? 150 + (L-60)*(L-67.5) : level>20 ? 50 + (L-20)*2.5 : 50     // L = caster level -> 400 at 80
return min(R/(R + C), 0.75)
```

`CalcAbsorbResist` partial resists (`U:2340-2410`). These apply only when the school is not physical, holy is not
resisted by players, the spell is not binary and the spell is not `SPELL_ATTR4_NO_CAST_LOG`. Note that it calls
`GetEffectiveResistChance` with `spellInfo = nullptr`, so the level term is always included.

```
a = average resist
p[i] = max(0, 0.5 - 2.5*|0.1*i - a|), i = 0..10
if a <= 0.1: p[0] = 1 - 7.5a ; p[1] = 5a ; p[2] = 2.5a
r = rand_norm()  ; i = first index with cumulative p > r (max 10)
resisted = damage*i/10   (uint32 integer division)
resisted -= resisted*(attacker.MOD_ABILITY_IGNORE_TARGET_RESIST mult - 1)
```

**Frost spells against a player with 0 frost resistance at the same level:** `R = 0`, so `a = 0`, `p[0] = 1`. There is
never a partial resist and the binary full-resist chance adds 0. Only the 4% miss remains.

**Binary spells** (`SPELL_ATTR0_CU_BINARY_SPELL`, `SM:3400-3451`) are spells with any non-damage, non-trigger effect
whose value is non-zero, for example a slow aura. They never partially resist, and resistance becomes a full-resist
chance (`O:3654-3655`). **Frostbolt is explicitly excluded** (`SM:3439-3440`), so it can partially resist like a pure
damage spell. Whether Cone of Cold, Frost Nova and the rest are binary depends on their Spell.dbc effect values (not
in the repo). Cone of Cold carries a slow, so it is binary.

### 3.3 Spell crit chance

Done side, DmgClass MAGIC (`U:8863-8951`):
`crit = PLAYER_SPELL_CRIT_PERCENTAGE1[firstSchool(mask)]`, then `ApplySpellMod(SPELLMOD_CRITICAL_CHANCE)`. A
physical-school magic spell gets 0. The sheet value is set in `Player::UpdateSpellCritChance` (`SS:840-863`):

```
spellCrit[school] = GetSpellCritFromIntellect()                      // §9.5
                  + SPELL_AURA_MOD_SPELL_CRIT_CHANCE + SPELL_AURA_MOD_CRIT_PCT
                  + SPELL_AURA_MOD_SPELL_CRIT_CHANCE_SCHOOL(1<<school)
                  + critRating/45.906
```

Taken side, negative MAGIC spells (`U:8966-9079`):
`+ victim max(+)/min(-) MOD_ATTACKER_SPELL_CRIT_CHANCE(school)`, `- victim resilience%`, then class scripts (e.g.
Shatter 849/910/911: +17/+34/+50 if the target is frozen, `U:8991-9003`; Glyph of Fire Blast), then
`+ MOD_CRIT_CHANCE_FOR_CASTER` and `+ MOD_ATTACKER_SPELL_AND_WEAPON_CRIT_CHANCE`. There is **no defense-skill term for
spells**. The roll is `roll_chance_f(max(0, chance))`.

### 3.4 Spell crit multiplier

`Unit::SpellCriticalDamageBonus` (`U:9161-9198`):

```
crit_bonus = damage + damage/2                // magic/none: 1.5x (integer: damage/2 floors). melee/ranged class: 2x
crit_mod   = caster.SUM(MOD_CRIT_DAMAGE_BONUS, school) + caster.SUM(MOD_CRIT_PERCENT_VERSUS, creature type)
AddPct(crit_bonus, crit_mod)                  // int32 truncation
crit_bonus -= damage
ApplySpellMod(SPELLMOD_CRIT_DAMAGE_BONUS, crit_bonus)   // percent talents add up: Ice Shards, Spell Power etc.
return crit_bonus + damage
```

Example: a 3% meta gem plus a +100% `SPELLMOD_CRIT_DAMAGE_BONUS` frost talent gives `(1.5*1.03 - 1)*2 + 1 = 2.09x`.
The talent amounts are in Spell.dbc (not in the repo).

---------------------------------------------------------------------------------------------------

## 4. Spell damage formulas (done/taken bonuses, coefficients, DoTs)

### 4.1 Base value

`SpellEffectInfo::CalcValue` (`SI:409-523`), called in `Spell::HandleEffects` (`S:5839`) as
`damage = CalculateSpellDamage(i)`:

```
bp = BasePoints (+ int32((clamp(lvl, BaseLevel, MaxLevel) - max(BaseLevel,SpellLevel)) * RealPointsPerLevel))
DieSides: 0 -> +0 ; 1 -> +1 ; else -> + irand(1, DieSides)      // inclusive
value = bp + PointsPerComboPoint*comboPoints
value = ApplyEffectModifiers(value)                              // SPELLMOD_ALL_EFFECTS, SPELLMOD_EFFECT1..3 (U:11331-11350)
return int32(value)
```

The BasePoints, DieSides and per-level values come from Spell.dbc (not in the repo).

### 4.2 Direct spell damage: order

`Spell::EffectSchoolDMG` (`SE:330-689`) runs at `LAUNCH_TARGET`:

```
damage = SpellDamageBonusDone(victim, spell, damage, SPELL_DIRECT_DAMAGE, effIndex)   // SE:683
damage = victim.SpellDamageBonusTaken(caster, spell, damage, SPELL_DIRECT_DAMAGE)       // SE:684
```

Then `DoAllEffectOnLaunchTarget` (`S:8660-8726`) applies AoE avoidance for area or chain effects, the >10-target
split, and the crit roll. At impact, `CalculateSpellDamageTaken` (`U:1505-1650`) applies, in order: armor (physical
only), crit (`SpellCriticalDamageBonus`), resilience (SPELL), `CalcAbsorbResist` (partial resist, then absorbs). Then
`DealDamageMods` and `DealSpellDamage` → `DealDamage` (`S:2882-2956`).

### 4.3 `SpellPctDamageModsDone` (`U:8179-8505`)

It returns 1 for `DIRECT_DAMAGE` (white melee) and for `SPELL_ATTR3_IGNORE_CASTER_MODIFIERS`. Otherwise it is a
multiplicative product of:
* `MOD_DAMAGE_PERCENT_DONE` matching the spell school. Weapon-restricted physical auras do not apply to spells with no
  weapon requirement.
* `MOD_DAMAGE_DONE_VERSUS(creature type)`.
* `MOD_DAMAGE_DONE_VERSUS_AURASTATE`.
* Class-script cases, for example Molten Fury (+% vs targets under 35%). Ice Lance does **x3 against frozen targets**,
  or x4 with Glyph of Ice Lance only if the target is higher level (`U:8381-8392`). Torment the Weak is a dummy aura
  (`U:8395-8398`). These are class-specific; the class-spell spec has them.

### 4.4 `SpellDamageBonusDone` (`U:8507-8679`)

```
if !spell || !victim || damagetype == DIRECT_DAMAGE || ATTR3_IGNORE_CASTER_MODIFIERS: return pdamage
DoneTotalMod = TotalMod ? TotalMod : SpellPctDamageModsDone(...)        // DoTs pass a snapshotted pct
DoneTotal    = MOD_FLAT_SPELL_DAMAGE_VERSUS(creature type)               // unless ATTR6_IGNORE_CASTER_DAMAGE_MODIFIERS
Benefit      = class-script flat cases (totems/idols) + SpellBaseDamageBonusDone(school)
   // SpellBaseDamageBonusDone (U:8818-8850) = SUM MOD_DAMAGE_DONE(school, no item req) + ITEM spell power
   //   + SUM pct(stat) of MOD_SPELL_DAMAGE_OF_STAT_PERCENT + pct(AP) of MOD_SPELL_DAMAGE_OF_ATTACK_POWER
coeff = Effects[effIndex].BonusMultiplier                               // Spell.dbc EffectBonusMultiplier (SI:339) -- not in repo
if bonus = spell_bonus_data[spellId]:
    if DOT:  coeff = bonus.dot_bonus ; if ap_dot_bonus>0: DoneTotal += int32(ap_dot_bonus*stack*ApCoeffMod*(AP(att)+victim.MELEE_AP_ATTACKER_BONUS))
    else:    coeff = bonus.direct_bonus ; if ap_bonus>0: DoneTotal += int32(ap_bonus*stack*ApCoeffMod*(AP+victimBonusAP))
else if DmgClass == NONE: return uint32(max((pdamage + DoneTotal)*DoneTotalMod, 0))    // no SP, no SPELLMOD_DAMAGE
if coeff && Benefit:
    factor = CalculateLevelPenalty(spell) * stack
    coeff  = ApplySpellMod(SPELLMOD_BONUS_MULTIPLIER, coeff*100) / 100      // flat +N adds N/100 to the coefficient
    DoneTotal += int32(Benefit * coeff * factor)
tmp = (pdamage + DoneTotal) * DoneTotalMod
ApplySpellMod(DOT ? SPELLMOD_DOT : SPELLMOD_DAMAGE, tmp)                    // pct mods multiply with each other
return uint32(max(tmp, 0))
```

* **No fallback to the default formula on the done side.** If there is no `spell_bonus_data` row and the DBC
  `EffectBonusMultiplier` is 0, there is no spell-power scaling. `CalculateDefaultCoefficient` (`U:13217-13237`) is used
  only on the taken side.
* The **DoT coefficient is per tick.** Examples: Living Bomb DoT 0.2 per tick, Flamestrike 0.122 per tick. The default
  formula also divides by the tick count (`U:13221-13229`).
* `CalculateLevelPenalty` (`U:3230-3249`): 1.0 unless `0 < SpellLevel < MaxLevel`. Otherwise
  `factor = min((SpellLevel+6)/playerLevel, 1)`, and `AddPct(factor, -(20-SpellLevel)*3.75)` if `SpellLevel < 20`.
  Max-rank spells at 80 (MaxLevel 0) get 1.0.

Relevant `spell_bonus_data` rows (`DB/spell_bonus_data.sql`; columns are `direct_bonus, dot_bonus, ap_bonus, ap_dot_bonus`):

| Spell (max rank id) | direct | dot | Notes |
|---|---|---|---|
| Frostbolt 42842 (also 42841, 27071/2, 25304 ...) | 0.857 | 0 | low ranks 116=0.172, 205=0.283, 837=0.488, 7322=0.743 |
| Ice Lance 42914 / 42913 / 30455 | 0.1429 | 0 | x3 vs frozen via pct mods |
| Cone of Cold 42931 / 42930 / 27087 ... | 0.2036 | 0 | |
| Frost Nova 42917 / 27088 | 0.193 | 0 | lower ranks 0.043 / 0.018 |
| Blizzard tick 42938 / 42937 / 42213 ... | 0.1429 | 0 | triggered direct damage per pulse |
| Deep Freeze damage 71757 | 2.143 | 0 | |
| Frostfire Bolt 47610 / 44614 | 0.857 | 0 | DoT part has no row, so it uses the DBC coefficient |
| Fire Blast 42873 / 42872 | 0.4286 | 0 | |
| Fireball 42833 / 42832 | 1.0 | 0 | |
| Scorch 42859 | 0.4286 | 0 | |
| Pyroblast 42891 | 1.15 | 0.05 | |
| Living Bomb DoT 55360 / DD 55362 | 0 / 0.4 | 0.2 / 0 | |
| Arcane Explosion 42921 | 0.214 | 0 | |
| Arcane Barrage 44781 | 0.714 | 0 | |
| Arcane Blast 42897 | 0.714 | 0 | |
| Arcane Missiles 42845 | 0.2857 | 0 | per missile |
| Dragon's Breath 42950, Blast Wave 42945 | 0.193 | 0 | |
| Flamestrike 42926 | 0.2357 | 0.122 | |
| Thunder Clap 47502 | 0 | 0 | ap 0.12 |
| Heroic Throw 57755 / Shattering Throw 64382 | 0 | 0 | ap 0.5 |

Absorb shields (Ice Barrier, Mana Shield) have no rows; their scaling is scripted and covered in the class-spell spec.
No later SQL update touches `spell_bonus_data`.

### 4.5 `SpellDamageBonusTaken` (`U:8681-8781`)

```
if !spell || damagetype == DIRECT_DAMAGE: return pdamage
TakenMod  = prod MOD_DAMAGE_PERCENT_TAKEN(spell school)        // e.g. Defensive Stance, Shield Wall
TakenMod  = processDummyAuras(TakenMod)                         // Cheat Death only
TakenMod *= prod MOD_DAMAGE_FROM_CASTER (cast by this caster, affecting spell)
TakenMod  = AddPct(max positive) then AddPct(min negative) of MOD_MECHANIC_DAMAGE_TAKEN_PERCENT matching the spell's mechanics
Benefit   = SUM MOD_DAMAGE_TAKEN(school)   (DoTs exclude charge-based auras that proc on periodic)
coeff     = bonus ? (DOT ? dot_bonus : direct_bonus) : 0 ; if coeff<=0: coeff = caster.CalculateDefaultCoefficient(spell, type)*stack
TakenTotal = int32(Benefit * coeff * LevelPenalty * stack)
if CU_NO_POSITIVE_TAKEN_BONUS and TakenMod>1: TakenTotal=0, TakenMod=1
if caster ignores target resist modifiers (Sanctified Wrath) and TakenMod<1: reduce the reduction
return uint32(max((pdamage + TakenTotal) * TakenMod, 0))
```

Default coefficient (`U:13099-13188`, `U:13217-13237`):
`C = clamp(castTime, 1500, 7000)/3500` (or the channel duration). DoTs (non-channel) use 3500, scaled by
`duration/15000/ticks`. Hybrid DoT+DD spells split by `PtOT`. AoE halves C. Leech halves C. Each extra non-damage aura
effect multiplies by 0.95.

### 4.6 DoT pipeline

Aura creation (`SAE:384-403`, `SAE:452-597`):
* `m_pctMods = SpellPctDamageModsDone(target, spell, DOT)` (snapshot).
* `amount = CalcValue()`.
* For `PERIODIC_DAMAGE` and `PERIODIC_LEECH` unit auras: `amount = SpellDamageBonusDone(owner, spell, amount, DOT, eff, m_pctMods, 1)`, then multiplied by the stack amount.
* Crit chance is snapshotted (`CalcPeriodicCritChance`, §2.5).
* `m_applyResilience = caster.CanApplyResilience()`.

Each tick, `HandlePeriodicDamageAurasTick` (`SAE:6290-6440`):

```
damage = max(amount, 0)
(dyn-object auras only: SpellDamageBonusDone now)
damage = target.SpellDamageBonusTaken(caster, spell, damage, DOT, stack)
if IsDamageReducedByArmor(school, spell, effIndex): damage = CalcArmorReducedDamage(caster, target, damage, spell, casterLevel)   // bleeds skip
crit = roll_chance_f(snapshotCrit) ; if crit: damage = SpellCriticalDamageBonus(...)
if area aura: damage = CalculateAOEDamageReduction(...)
resilience (CR_CRIT_TAKEN_SPELL, isCrit)
CalcAbsorbResist(..., casterLevel)   -> partial resist (non-physical) + absorbs
DealDamage(DOT)
```

In leech ticks the crit is applied before armor (`SAE:6471-6483`).

---------------------------------------------------------------------------------------------------

## 5. Resilience (3.3.5a, AC implementation)

Items with `ITEM_MOD_RESILIENCE_RATING` add the same value to `CR_CRIT_TAKEN_MELEE`, `_RANGED` and `_SPELL`
(`P:6953-6957`; enchants `PlayerStorage.cpp:4675-4680`). Let `res% = rating / 94.2712` at level 80
(`Unit::GetCombatRatingReduction` → `Player::GetRatingBonusValue`, `U:15038-15048`).

| Effect | Formula | Cap | Code |
|---|---|---|---|
| Crit chance against you | `crit -= res%` (1:1) | none; crit is floored at 0 | `U:14836-14861` |
| Crit damage against you | `dmg -= uint32(dmg * min(2.2*res%, 33)/100)` (only if the hit crit) | 33% | `U.h:1281-1283` |
| All damage from player sources | `dmg -= uint32(dmg * min(2.0*res%, 100)/100)` | 100% (effectively none) | `U.h:1270-1272` |

`Unit::ApplyResilience(victim, float* crit, int32* damage, bool isCrit, CombatRating type)` (`U:14815-14872`):
the victim must be a player (or a pet owned by one) and not a non-player vehicle. The damage path is
`if isCrit: damage -= CritDamageReduction(damage)`, then `damage -= DamageReduction(damage)` (sequential, each
truncated). `GetCombatRatingDamageReduction(cr, rate, cap, dmg) = CalculatePct(dmg, min(res%*rate, cap))`
(`U:15050-15054`).

Resilience applies only when the **attacker** has `CanApplyResilience()`: always for players (`P:414`), and for pets
or guardians of players that are not vehicles (`U:7469`).

Which damage uses which rating type:

| Damage | Rating type | Code |
|---|---|---|
| White melee | MELEE | `U:1959-1967` |
| Yellow melee abilities (DmgClass MELEE) | MELEE | `U:1595-1609` |
| Ranged-class abilities with ranged attack type | RANGED | `U:1595-1609` |
| Magic and NONE-class spells, including proc-trigger damage auras | SPELL | `U:1623-1631`, `SAE:6972` |
| All periodic damage and leech ticks, **including physical bleeds** | SPELL | `SAE:6394-6402`, `SAE:6487-6495` |
| Damage shields | none (`DealDamageShieldDamage` never calls it) | `U:2144-2196` |
| Split or shared damage | none | |

Crit chance reduction is applied in `GetUnitCriticalChance` (white), `SpellTakenCritChance` (melee or ranged spells,
and negative magic spells) and the DoT crit snapshot.

Worked example: 1000 resilience gives 10.61% less crit chance, 23.34% less crit damage and 21.22% less damage. The
crit-damage cap (33%) is reached at 1414 resilience.

---------------------------------------------------------------------------------------------------

## 6. Armor and armor penetration

`Unit::CalcArmorReducedDamage(attacker, victim, damage, spellInfo, attackerLevel, att)` (`U:2229-2300`):

```
armor  = victim.GetArmor()
armor += attacker.SUM(MOD_TARGET_RESISTANCE, NORMAL)              // negative flat "ignore armor"
ApplySpellMod(SPELLMOD_IGNORE_ARMOR, armor)                       // if spellInfo
for each attacker MOD_ABILITY_IGNORE_TARGET_RESIST (physical, affecting spell): armor = floor(armor*(1 - amt/100))
if attacker is player:
    bonusPct = SUM SPELL_AURA_MOD_ARMOR_PENETRATION_PCT (school/spell/item-fit filtered)      // e.g. stance or spec ArP
    capK     = victimLvl<60 ? 400+85*VL : 400 + 85*VL + 4.5*85*(VL-59)                         // 15232.5 for VL=80
    maxPen   = min((armor + capK)/3, armor)
    armorPen = maxPen * (bonusPct + ArPRating/13.99573)/100
    armor   -= min(armorPen, maxPen)
armor = max(armor, 0)
LM = attackerLevel ; if LM > 59: LM = LM + 4.5*(LM-59)            // 174.5 at 80
t  = 0.1*armor/(8.5*LM + 40) ; t = t/(1+t) ; clamp t to [0, 0.75]   // == armor/(armor + 15232.5) at 80
return uint32(ceil(max(damage*(1 - t), 0)))                         // ROUNDS UP
```

* The level-80 armor DR is `armor/(armor + 15232.5)`, capped at 75%. Examples: 10000 armor gives 39.63%; 20000
  armor gives 56.77%.
* ArP is capped at 100% of `maxPen`. Any total of `ratingPct + auraPct` above 100% is wasted; rating alone reaches
  100% at 1399.6. The ArP cap uses the armor remaining after the flat reductions.
* **What ignores armor:**
  * Non-physical schools. Spells that have both physical and magic schools are stripped of the physical bit
    (`SM:3453-3458`).
  * Spells with `SPELL_ATTR0_CU_IGNORE_ARMOR`.
  * Bleed ticks (§2.5).
  * Spells with `SPELL_ATTR4_IGNORE_DAMAGE_TAKEN_MODIFIERS`, on the direct-spell path only.
  * For `CU_SCHOOLMASK_NORMAL_WITH_MAGIC` spells, the resist step takes `min(resisted, armorReduction)` instead of
    applying both (`U:2400-2406`).

---------------------------------------------------------------------------------------------------

## 7. Order of operations: summary

### 7.1 White melee hit (`U:1678-2142`)

1. `urand(uint32 min, uint32 max)` weapon roll (§1.1).
2. `MeleeDamageBonusDone`, truncated to uint32.
3. `MeleeDamageBonusTaken`, truncated to uint32.
4. Armor (ceil).
5. Single-roll outcome (§1.2).
6. CRIT: x2, then `AddPct(mod)` truncated. BLOCK: subtract the block value.
7. Resilience: crit-damage reduction, then damage reduction, each reduction floored (so the result rounds up).
8. Absorbs (`CalcAbsorbResist`; physical has no partial resist).
9. `DealDamageMods`, then `DealDamage`. Rage (§10) and the duel cap: if `damage >= hp-1` from the duel opponent,
   `damage = hp-1` and the duel ends (`U:1158-1172`).

### 7.2 Yellow melee ability

At launch:
1. Hit roll (`MeleeSpellHitResult`, §2.1).
2. `EffectWeaponDmg` (§2.2): weapon roll (normalized or not), fixed bonus x TOTAL_PCT, %weapon, then spell bonus,
   then `MeleeDamageBonusDone` (+ `SPELLMOD_DAMAGE`), then `MeleeDamageBonusTaken`.
3. AoE avoidance and the >10-target split.
4. Crit roll.

At hit:

5. Armor (ceil).
6. Block roll.
7. Crit: x2, mods additive, `SPELLMOD_CRIT_DAMAGE_BONUS` on the extra part.
8. Block subtraction.
9. Resilience MELEE.
10. Absorbs.
11. `DealDamage` (no rage from damage dealt for abilities).

### 7.3 Direct magic spell

At launch:
1. Hit roll (`MagicSpellHitResult`).
2. `CalcValue` (BasePoints + `irand(1,DieSides)` + spellmods).
3. `SpellDamageBonusDone` (SP x coeff truncated, then x pct mods, then `SPELLMOD_DAMAGE`, truncated).
4. `SpellDamageBonusTaken` (truncated).
5. AoE avoidance.
6. Crit roll.

At impact:

7. Crit x1.5 (`damage/2` floors) + mods.
8. Resilience SPELL.
9. Partial resist (`damage*i/10` floor), then absorbs (school absorbs, then mana shields).
10. `DealDamage` (duel cap).

### 7.4 DoT tick

Section 4.6.

### 7.5 Absorbs (`U:2412-2542`)

* School absorbs are sorted by `AbsorbAuraOrderPred`.
* Each absorbs `min(amount, damage)`, reduced by the attacker's `MOD_TARGET_ABSORB_SCHOOL` %.
* Mana-shield auras then absorb, costing `absorb * multiplier` mana. The absorb shrinks if the mana runs out.
* Shields reaching 0 are removed.

---------------------------------------------------------------------------------------------------

## 8. Combat ratings

`Player::GetRatingBonusValue(cr) = rating[cr] * GetRatingMultiplier(cr)` (`P:5373-5376`), where
`GetRatingMultiplier(cr) = gtOCTClassCombatRatingScalar[(class-1)*32 + cr + 1] / gtCombatRatings[cr*100 + level-1]`
(`P:5357-5371`; `GT_MAX_LEVEL=100`, `GT_MAX_RATING=32`, `DBCStructure.h:1075-1078`). The result is a percent, except
for expertise, defense and weapon skill, where it is points.

`rating[cr]` is `m_baseRatingValue[cr]` (items, enchants, `SPELL_AURA_MOD_RATING`) plus `SPELL_AURA_MOD_RATING_FROM_STAT`
contributions, clamped at 0 (`PU:615-629`). The `CombatRating` enum is at `U.h:224-251`.

Level-80 values (index = `cr*100 + 79`). The class scalar is 1.0 for everything listed, except ArP, which is 1.1 for
every class including Warrior (id 25) and Mage (id 249). Melee haste is 1.3 only for Paladin, DK, Shaman and Druid.

| cr | Name | gtCombatRatings[80] | Rating per 1% (W & M) | Applied in |
|---|---|---|---|---|
| 0 | WEAPON_SKILL | 8.1975 | per skill point | `U:3699` |
| 1 | DEFENSE_SKILL | 4.9185 | per defense point | `U:3522`, `SS:746/781/820` |
| 2 | DODGE | 45.2502 | 45.2502 | `SS:824` |
| 3 | PARRY | 45.2502 | 45.2502 | `SS:778` |
| 4 | BLOCK | 16.395 | 16.395 | `SS:646` |
| 5 | HIT_MELEE | 32.79 | 32.79 | `SS:874` |
| 7 | HIT_SPELL | 26.232 | 26.232 | `SS:886` |
| 8 | CRIT_MELEE | 45.906 | 45.906 | `SS:685` |
| 10 | CRIT_SPELL | 45.906 | 45.906 | `SS:859` |
| 14/15/16 | CRIT_TAKEN_* (resilience) | 94.2712 | 94.2712 | §5 |
| 17 | HASTE_MELEE | 32.79 | 32.79 | `P:5446-5450` |
| 19 | HASTE_SPELL | 32.79 | 32.79 | `P:5456-5458` |
| 23 | EXPERTISE | 8.1975 | 8.1975 per point (32.79 per 1%) | `SS:900` |
| 24 | ARMOR_PENETRATION | 15.3953 | 13.99573 | `U:2278` |

Notes:
* Expertise is kept as a **float** (`m_Expertise`, `SS:895-926`). The dodge/parry reduction is
  `int32(expertise/4*100)` hundredths, so fractional expertise points count. Retail floors expertise; AC does not.
* Hit rating is also fractional: `m_modMeleeHitChance` and `m_modSpellHitChance` are floats.

---------------------------------------------------------------------------------------------------

## 9. Base stats and derived stats

### 9.1 Sources

* `ObjectMgr::LoadPlayerInfo` reads `player_race_stats` (stat offsets) and `player_class_stats` (Class, Level,
  BaseHP, BaseMana, Str, Agi, Sta, Int, Spi). The final base stat is `class stat + race offset` (`OM:4765-4850`).
* `Player::InitStatsForLevel` (`P:2610-2776`) sets the create stats, `CreateHealth = BaseHP`,
  `CreateMana = BaseMana` and armor = `createAgi*2`.
* Stat totals: `GetTotalStatValue = ((BASE_VALUE + createStat)*BASE_PCT + TOTAL_VALUE)*TOTAL_PCT` (`U:11787-11801`),
  stored as `int32(value)` (truncated, `SS:103-105`). Items add to `BASE_VALUE` (`P:6860-6879`).
  `SPELL_AURA_MOD_PERCENT_STAT` goes to BASE_PCT and `SPELL_AURA_MOD_TOTAL_STAT_PERCENTAGE` (e.g. Kings) goes to
  TOTAL_PCT (`SAE:4238-4271`, `SAE:4347-4385`).
* Racial passives (e.g. The Human Spirit, Human Sword/Mace Specialization) are Spell.dbc auras, not table rows.

### 9.2 Level-80 rows (exact, `DB/player_class_stats.sql`, `DB/player_race_stats.sql`)

| Row | BaseHP | BaseMana | Str | Agi | Sta | Int | Spi |
|---|---|---|---|---|---|---|---|
| Warrior (class 1, lvl 80) | 8121 | 0 | 174 | 113 | 159 | 36 | 59 |
| Mage (class 8, lvl 80) | 6963 | 3268 | 36 | 43 | 59 | 181 | 174 |
| Human race offsets (race 1) | – | – | 0 | 0 | 0 | 0 | 0 |

So the Human Warrior and Human Mage base stats equal the class rows.

### 9.3 Health and mana

* `GetHealthBonusFromStamina = min(sta,20) + (sta - min(sta,20))*10` (`SS:293-301`).
* `MaxHP = ((HP_BASE_VALUE + BaseHP)*BASE_PCT + HP_TOTAL_VALUE + staBonus)*TOTAL_PCT`, truncated to uint32 (`SS:313-324`).
* `GetManaBonusFromIntellect = min(int,20) + (int - min(int,20))*15` (`SS:303-311`). It applies only if
  `CreateMana > 0`. `MaxMana` has the same structure (`SS:326-339`).

### 9.4 Attack power (`SS:347-537`)

* Melee AP, base part (BASE_VALUE): Warrior `3*level + 2*Str - 20`; Mage `Str - 10`.
* Ranged AP for a warrior: `level + Agi - 10`.
* `AP_base = BASE_VALUE*BASE_PCT`. `AP_mods = TOTAL_VALUE`, which holds items, Battle Shout and other flat AP auras,
  plus AP from stat% and armor auras.
* `AP_multiplier = TOTAL_PCT - 1`, where TOTAL_PCT is the product of `SPELL_AURA_MOD_ATTACK_POWER_PCT` (`SAE:4926-4941`).
* `TotalAP = (int(AP_base) + int(AP_mods)) * (1 + AP_multiplier)` (`U:11904-11926`).

### 9.5 Crit from agility and intellect

* `GetMeleeCritFromAgility = (gtChanceToMeleeCritBase[class-1] + Agi*gtChanceToMeleeCrit[(class-1)*100+lvl-1])*100`
  (`P:5270-5285`).
* `PLAYER_CRIT_PERCENTAGE = FLAT crit auras + agiCrit + critRating/45.906 + (curWeaponSkill-400)*0.04`, floored at 0
  (`SS:658-709`). The FLAT part is `SPELL_AURA_MOD_WEAPON_CRIT_PERCENT` and `SPELL_AURA_MOD_CRIT_PCT`, weapon-fit.
* `GetSpellCritFromIntellect = (gtChanceToSpellCritBase[class-1] + Int*gtChanceToSpellCrit[idx])*100` (`P:5340-5355`).

| Class | Melee crit base | Agi per 1% melee crit | Spell crit base | Int per 1% spell crit | Table ids |
|---|---|---|---|---|---|
| Warrior | 3.1891% | 62.5 (ratio 0.00016) | 0 | – | gt id 79, base id 0 |
| Mage | 3.454% | 51.02 (ratio 0.000196) | 0.9075% | 166.67 (ratio 0.00006) | gt id 779, base id 7 |

### 9.6 Dodge, parry, block, miss-from-defense: 3.3.5a diminishing returns

`GetDodgeFromAgility` (`P:5287-5338`):

```
baseAgi = createAgi * STAT_AGI[BASE_PCT] ; bonusAgi = totalAgi - baseAgi
diminishing    = 100 * bonusAgi * critRatio(agi) * crit_to_dodge[class]
nondiminishing = 100 * (dodge_base[class] + baseAgi * critRatio(agi) * crit_to_dodge[class])
```

The constants are: Warrior `dodge_base = 0.036640`, `crit_to_dodge = 0.85/1.15`; Mage `0.036587`, `1.00/1.15`.

Dodge (`SS:799-838`):
* `nondim += (curDefenseSkill-400)*0.04 + SPELL_AURA_MOD_DODGE_PERCENT`.
* `dim += int32(defRating/4.9185)*0.04 + dodgeRating/45.2502`.
* `realDodge = nondim + dim*cap/(dim + cap*k)`, clamped at 0 or above.

Parry (`SS:753-797`) requires `CanParry` and a non-zero cap:
* `nondim = 5 + (curDefSkill-400)*0.04 + SPELL_AURA_MOD_PARRY_PERCENT`.
* `dim = parryRating/45.2502 + int32(defRating/4.9185)*0.04`.
* `realParry = nondim + dim*cap/(dim + cap*k)`.

Block (no diminishing returns, `SS:633-656`):
`5 + (curDefSkill + uint32(defRating/4.9185) - 400)*0.04 + SPELL_AURA_MOD_BLOCK_PERCENT + blockRating/16.395`, if
`CanBlock`. The defense-rating points count here without diminishing returns. It is used only with a shield (§1.3).

The character-sheet fields (`PLAYER_DODGE/PARRY_PERCENTAGE`) store the **undiminished** sum. Combat uses `m_realDodge`
and `m_realParry`.

| Class | k (`SS:711-724`) | Dodge cap | Parry cap | Miss cap |
|---|---|---|---|---|
| Warrior | 0.9560 | 88.129021 | 47.003525 | 16.0 |
| Mage | 0.9830 | 150.375940 | 0 (no parry) | 16.0 |

### 9.7 Armor (`SS:269-291`)

`armor = (itemArmor_BASE_VALUE*BASE_PCT + 2*totalAgi + TOTAL_VALUE + stat%-to-armor auras) * TOTAL_PCT`, truncated to int32.

### 9.8 Mana regeneration and the five-second rule (`SS:939-971`, `P:1884-1929`, `P:5415-5432`)

```
spiritRegen/sec = sqrt(Int) * Spirit * gtRegenMPPerSpt[(class-1)*100 + lvl-1] * prod(MOD_POWER_REGEN_PERCENT, mana)
                  // Mage 80: ratio 0.003345 (id 779); Warrior: 0
mp5/sec         = (SUM MOD_POWER_REGEN(mana) + itemMP5) / 5 + SUM Stat*amount/500 (MOD_MANA_REGEN_FROM_STAT)
fsrField        = mp5/sec + spiritRegen * min(SUM MOD_MANA_REGEN_INTERRUPT, 100)/100     // used while under the 5-second rule (combat state irrelevant)
normalField     = mp5/sec + spiritRegen                                                   // used otherwise
```

* Regeneration is applied **every player update**:
  `mana += field * RATE_POWER_MANA(1) * 0.001 * elapsedMs`, with the fractional remainder carried in
  `m_powerFraction`.
* The five-second rule: `IsUnderLastManaUseEffect()` is `now - m_lastManaUse < 5000 ms` (`U:13264-13267`).
  `m_lastManaUse` is set by `Spell::TakePower` whenever the mana cost is > 0 (`S:5543-5547`).
* There is no `+0.001` constant term (unlike the old wowwiki formula).
* Health regen from spirit happens only out of combat, every 2 s (`P:1833-1841`, `P:2026-2074`). It is irrelevant
  during a duel.

### 9.9 Rage cap

`GetCreatePowers(POWER_RAGE) = 1000` (internal units; 1 rage = 10) (`U:12129-12130`). Energy is 100 and runic power
is 1000.

### 9.10 Naked level-80 Human values (computed from the rows above, no talents or racials)

| Stat | Human Warrior | Human Mage |
|---|---|---|
| Max HP | 8121 + 20 + 139*10 = **9531** | 6963 + 20 + 39*10 = **7373** |
| Max mana | 0 | 3268 + 20 + 161*15 = **5703** |
| Melee AP | 240 + 348 - 20 = **568** | 36 - 10 = **26** |
| Melee crit | 3.1891 + 113*0.016 = **4.997%** | 3.454 + 43*0.0196 = **4.297%** |
| Spell crit | 0 | 0.9075 + 181*0.006 = **1.9935%** |
| Dodge | 3.664 + 113*0.016*0.85/1.15 = **5.000%** | 3.6587 + 43*0.0196/1.15 = **4.392%** |
| Parry | **5%** (if a weapon is equipped) | **0** |
| Armor | **226** | **86** |
| Spirit mana regen | 0 | sqrt(181)*174*0.003345 = **7.83 mana/s** (39.2 per 5 s) |

---------------------------------------------------------------------------------------------------

## 10. Rage

`Unit::RewardRage(damage, weaponSpeedHitFactor, attacker)` (`U:15675-15706`):

```
c = 0.0091107836*L^2 + 3.225598133*L + 4.2652911 ; if L>70: c += 13.27*(L-70)      // L=80: c = 453.32216
attacker: r = damage/c*7.5 ; add = (r + f)/2 ; add = min(add, 2r) ; AddPct(add, SUM MOD_RAGE_FROM_DAMAGE_DEALT)
victim:   add = damage/c*2.5 ; if HasAura(18499 Berserker Rage) add *= 3
add *= RATE_POWER_RAGE_INCOME (1) ; ModifyPower(RAGE, uint32(add*10))                // truncated to 0.1 rage; clamped [0,1000]
```

At level 80 that is 16.545 rage per 1000 damage dealt before the hit factor, and 5.515 rage per 1000 damage taken.

**Weapon hit factor** `f = GetRageWeaponSpeedHitFactor(att) = uint32(GetAttackTime(att)/1000 * (MH ? 3.5 : 1.75))`
(`U.h:923-926`). This uses the **unhasted** delay and is **truncated to an integer**: a 3.3 s weapon gives 11, not
11.55; 3.5–3.7 s gives 12; 3.8 s gives 13. A crit gives `f*2`, applied after truncation (`U:1126-1128`).

When rage is awarded (`U:990-1151`, `U:1286-1291`, `U:2087-2102`):
* **Damage dealt** is rewarded only for `damagetype == DIRECT_DAMAGE`, which means auto-attacks. Abilities
  (`SPELL_DIRECT_DAMAGE`) generate no rage from their damage, and an on-next-swing ability (e.g. Heroic Strike)
  replaces the white swing (`U:2797-2821`).
  * The amount is `rage_damage = damage + absorbed`, taken after armor and resilience and before the duel HP clamp
    (`U:995`).
  * A fully dodged, parried or blocked white swing gives `RewardRage(cleanDamage, f, true)`, where `cleanDamage` is
    the post-armor damage that was avoided. A miss gives nothing.
* **Damage taken** is rewarded for every damage type, including spells and DoTs:
  `victim.RewardRage(damage + absorbed, 0, false)` if the attacker is not the victim and the victim survives.
* A fully absorbed hit (`damage == 0`, absorbed > 0) gives the victim `RewardRage(absorbed, 0, false)` **and** the
  attacker `RewardRage(absorbed, 0, true)` for any damage type (`U:1138-1148`). For a white hit this is in addition to
  the dealt-damage reward, an AC double-count quirk.
* **Rage cost on a failed ability** (`S:5496-5541`): if a rage, energy or runic-power spell's main target result is not
  NONE, BLOCK, ABSORB or REFLECT (i.e. miss, dodge, parry, resist, immune), the cost charged is `irand(0, cost/4)`
  instead of the full cost. That is a 75–100% refund.
* **Decay out of combat** (`P:1930-1937`, `P:1833-1848`): every 2000 ms tick, if `!IsInCombat() && !SPELL_AURA_INTERRUPT_REGEN`,
  rage changes by `-20 * RATE_POWER_RAGE_LOSS(1)`, i.e. **-2 rage per 2 s (1 rage/s)**. This is multiplied by
  `MOD_POWER_REGEN_PERCENT(rage)`, plus `MOD_POWER_REGEN(rage)*2000/5000`. There is no decay in combat.
  *Correction (QA review):* a duel adds no combat of its own (`PlayerMisc.cpp:416-427`); duelists are in combat
  only through hostile actions and drop out after the normal 5 s PvP timeout (`CombatManager.h:90`), so rage
  decays during lulls.

---------------------------------------------------------------------------------------------------

## 11. Haste

* **Rating application** (`P:5434-5466`): on any change, the old rating value
  `oldRating*mult` is removed and the new one added. Melee: `ApplyAttackTimePercentMod(BASE/OFF, pct)`. Spell:
  `ApplyCastTimePercentMod(pct)`. `pct = rating/32.79` at 80. Rating-from-stat auras are not included in this part.
* **Combination is multiplicative** (`U:13063-13097`, `ApplyPercentModFloatVar`):
  * Haste `h > 0`: `m_modAttackSpeedPct *= 100/(100+h)` and `UNIT_MOD_CAST_SPEED *= 100/(100+h)`.
  * Slow `h < 0`: multiply by `(100+|h|)/100`.
  * Hasted swing time = `delay * prod 1/(1+h_i)` * `prod (1+s_j)`.
* Aura types (`SAE:4751-4862`):

  | Aura | Affects |
  |---|---|
  | `MOD_MELEE_HASTE` (138) | MH, OH |
  | `MOD_MELEE_RANGED_HASTE` (192) | MH, OH, ranged |
  | `MELEE_SLOW` (193) and 252 | cast, MH, OH, ranged |
  | `MOD_ATTACKSPEED` (9) | MH only |
  | `MOD_CASTING_SPEED_NOT_STACK` (65) and `HASTE_SPELLS` (216) | cast speed |

  Exclusive spell groups keep only the strongest aura. An amount of 1000 or more means instant cast.
* **Swing timer**:
  * After a swing, `m_attackTimer = int32(GetAttackTime*m_modAttackSpeedPct)` (`U:769-772`). This is the full hasted
    value; any overshoot is discarded.
  * The timer is decremented every update and ready at `<= 0` (`U:614-625`, `U.h:891`, `PU:171-231`).
  * When haste changes mid-swing, the remaining time is rescaled proportionally: `remaining *= newSwing/oldSwing`
    (`U:13072-13084`).
  * Out of range or bad facing retries in 100 ms.
* **Cast time** (`SI:2778-2792`, `O:3495-3532`):
  `cast = CastTimes.dbc value` (+500 for ranged-slot spells), then `ApplySpellMod(SPELLMOD_CASTING_TIME)`.
  * MAGIC DmgClass: `cast = int32(cast * UNIT_MOD_CAST_SPEED)`.
  * MELEE DmgClass (e.g. Slam): **not hasted**.
  * RANGED DmgClass: multiplied by the ranged attack speed pct.
* **GCD** (`S:9228-9275`):
  * `gcd = StartRecoveryTime`. If it is in [1000, 1500], apply `SPELLMOD_GLOBAL_COOLDOWN`.
  * If `StartRecoveryCategory == 133`, `StartRecoveryTime == 1500`, DmgClass is not melee or ranged, and the spell
    is not ranged-slot and not `SPELL_ATTR0_IS_ABILITY`, then `gcd = int32(gcd * UNIT_MOD_CAST_SPEED)`.
  * Clamp to **[1000, 1500] ms**.
  * Warrior abilities (melee DmgClass, or flagged `IS_ABILITY`) keep a 1.5 s GCD. Mage spells reach the 1.0 s
    minimum at +50% total haste.

---------------------------------------------------------------------------------------------------

## 12. RNG and rounding

The engine is SFMT (`rand32()`, `src/common/Utilities/Random.cpp:80`), wrapped by `std::uniform_*_distribution`.

| Function | Range | Use |
|---|---|---|
| `urand(min,max)` (`Random.cpp:44`) | integer, **inclusive both ends** | weapon damage `urand(uint32(min),uint32(max))`; melee table roll `urand(0,10000)` |
| `irand(min,max)` (`Random.cpp:37`) | integer, inclusive | spell base damage `irand(1,DieSides)`; spell hit `irand(1,10000)`; rage cost on fail `irand(0,cost/4)` |
| `rand_chance()` (`Random.cpp:91`) | real, [0,100) | `roll_chance_f(c) = c > rand_chance()` (`Random.h:57-60`): spell/ability crit, DoT crit, partial block |
| `roll_chance_i(c)` (`Random.h:63-66`) | `c > irand(0,99)` | reflect chance, critical block |
| `rand_norm()` (`Random.cpp:85`) | real, [0,1) | partial-resist bucket |

Rounding summary:

| Step | Rounding |
|---|---|
| Stats | `int32` truncation |
| AP fields | `uint32` truncation |
| Weapon min/max | truncated before `urand` |
| Done/taken bonus results | `uint32` truncation |
| SP x coeff | `int32` truncation, before the % mods |
| **Armor** | **ceil** |
| Crit | `x2` exact; `damage/2` floor for 1.5x; `AddPct` truncation; spellmod truncation |
| Resilience | the reduction is floored, so the remaining damage effectively rounds up |
| Partial resist | `damage*i/10` floor |
| AoE avoidance | `int32` truncation |
| Rage | 0.1-rage truncation |
| Table chances | `int32(chance*100)` truncation to 0.01% |

Final damage is an integer (`uint32`).

---------------------------------------------------------------------------------------------------

## 13. Data not in the repo

Needs to come from the 3.3.5a client DBC.

* **Spell.dbc**, for every spell and talent used:
  * Damage values: `BasePoints`, `DieSides`, `RealPointsPerLevel`, `PointsPerComboPoint`, `EffectBonusMultiplier`
    (spell-power coefficient when there is no `spell_bonus_data` row; e.g. the Frostfire Bolt DoT).
  * Classification: `DmgClass`, `SchoolMask`, `Mechanic`, `Attributes*`, `SpellFamilyFlags`.
  * Effects: `Effect` and `ApplyAuraName` per effect.
  * Timing: `CastingTimeIndex`, `DurationIndex`, `StartRecoveryTime`, `StartRecoveryCategory`, `Speed`.
  * The aura types and amounts of talents: Impale, Ice Shards, Shatter, Precision, stance ArP and so on.
  * AC's `spell_dbc.sql` (4491 rows) contains only custom or serverside spells, none of the class spells listed here.
* **SpellCastTimes.dbc / SpellDuration.dbc**: `spellcasttimes_dbc.sql` and `spellduration_dbc.sql` exist but are
  empty override tables.
* **Talent.dbc**: `talent_dbc.sql` is an empty override table.
* **Present in repo:**
  * All gt* tables (`gtcombatratings`, `gtoctclasscombatratingscalar`, `gtchancetomeleecrit(+base)`,
    `gtchancetospellcrit(+base)`, `gtregenmpperspt`, `gtregenhpperspt`, `gtoctregenhp`).
  * `player_class_stats`, `player_race_stats`, `spell_bonus_data`, `spell_custom_attr`, and the full `item_template`
    (weapon damage, delay, stats, armor, block).

---------------------------------------------------------------------------------------------------

## 14. AC-specific quirks to reproduce (or deliberately "fix") in the simulator

1. **No avoidance while casting or controlled.** The victim cannot dodge, parry or block while casting a non-instant
   spell or channeling, or while stunned, confused or fleeing (`U:3051/3083/3100`, `U:3471/3490/3503`). This is an
   AC (Xinef) rule and matters a lot for a warrior hitting a casting mage.
2. **Off-by-one rolls.** The melee table uses `urand(0,10000)`, so 10001 outcomes. Spell hit uses `irand(1,10000) < tmp`,
   so the effective miss is `(tmp-1)/10000`.
3. **Expertise and hit are fractional.** They are not floored to whole points.
4. **Integer rage hit factor.** It is `uint32(speed*3.5)`, with crit doubling the truncated value.
5. **`MOD_CRIT_DAMAGE_BONUS` is multiplicative on white crits but additive on yellow and spell crits.** The two are
   identical with a single source.
6. **Armor reduction rounds up (ceil).** All other steps truncate.
7. **DoT resilience always uses the SPELL type**, even for physical bleeds. All three resilience ratings are equal in
   3.3.5a anyway.
8. **Direct-damage bleed effects are armor-reduced** on the `CalculateSpellDamageTaken` path; only periodic bleed
   ticks skip armor.
9. **Absorbed-damage rage double count** for white hits that are fully absorbed (§10).
10. **Duel end at 1 HP.** A lethal hit from the duel opponent is clamped to `hp-1` and ends the duel (`U:1158-1172`).
    A third party can still kill.
11. **Resilience caps.** The crit-damage reduction cap is 33% (2.2x); the general damage reduction is 2x with an
    effectively infinite cap of 100%.
12. **Slam is not hasted.** Melee-class cast times ignore haste (`O:3521-3522`).
13. **Ambiguous / unverified here:**
    * Which frost spells besides Frostbolt are binary. This needs Spell.dbc effect values.
    * The exact talent spell-mod types for Impale, Ice Shards and similar talents. They are expected to be
      `SPELLMOD_CRIT_DAMAGE_BONUS` percent mods, but this needs Spell.dbc.
