# Vanilla 1.12.1 rules spec: Shadow Priest vs Arms Warrior (CMaNGOS Classic)

Scope: the data and engine rules that a `rules/vanilla1121/` ruleset needs for a level 60 1v1 duel, Undead Shadow
Priest vs Orc Arms Warrior. 2v2 comes later and is out of scope here. The referee is CMaNGOS Classic, so every
formula cites that core. Where the core differs from common vanilla knowledge, this file follows the core and says
so. The WotLK counterparts of these sections are in [mechanics_damage_stats.md](mechanics_damage_stats.md),
[mechanics_time_move_auras.md](mechanics_time_move_auras.md), [warrior.md](warrior.md) and [priest.md](priest.md).

## 0. Sources and conventions

| Key | Source |
|---|---|
| core | `celguar/mangos-classic`, branch `ike3-bots`, commit `3e0e725` (the SPP Classics core). All line numbers refer to it. |
| up | `cmangos/mangos-classic`, commit `e3e1c68`. Checked for the tick constants and the 78 key spell rows (§3, §4). |
| DBC | `sql/base/dbc/original_data/Spell.sql` plus `sql/base/dbc/cmangos_fixes/Spell.sql` of core. `classic-db/InstallFullDB.sh:1361-1380` applies both over the world DB, so this is the live `spell_template`. core and up give the same values for all 78 rows that §3 and §4 use. |
| CDB | `cmangos/classic-db` commit `9f8848e`, `Full_DB/ClassicDB_1_12_1_z2815.sql.gz`: `item_template`, `player_levelstats`, `player_classlevelstats`, `playercreateinfo_spell`, `spell_proc_event`, `npc_trainer_template`, `creature_model_info`. |
| IDX | SpellDuration, SpellCastTimes, SpellRange and SpellRadius rows. Three exports agree on every row: wowsims-turtle `fcb786f` (1.12.1 build 5875 base, custom rows removed), mangostools/aowow `bfa17ba` (mangos-zero) and wow-dbc-archive Classic Era `be462c5`. Durations and ranges below are already resolved to ms and yards. |
| WH | Wowhead Classic PvP guides and talent calculator (1.12 trees). |
| IV | Icy Veins Classic PvP guides. |
| CDBch | classicdb.ch (1.12 item and item set pages). |

Path abbreviations (all under `src/game/` of core unless marked):

| Abbrev. | File |
|---|---|
| `U` | `Entities/Unit.cpp` |
| `U.h` | `Entities/Unit.h` |
| `P` | `Entities/Player.cpp` |
| `SS` | `Entities/StatSystem.cpp` |
| `O` | `Entities/Object.cpp` |
| `OD` | `Entities/ObjectDefines.h` |
| `S` | `Spells/Spell.cpp` |
| `S.h` | `Spells/Spell.h` |
| `SA` | `Spells/SpellAuras.cpp` |
| `SE` | `Spells/SpellEffects.cpp` |
| `SM` | `Spells/SpellMgr.cpp` |
| `SM.h` | `Spells/SpellMgr.h` |
| `SD` | `Spells/SpellDefines.h` |
| `UAP` | `Spells/UnitAuraProcHandler.cpp` |
| `WAR` | `Spells/Scripts/Scripting/ClassScripts/Warrior.cpp` |
| `W` | `World/World.cpp` |
| `MM.h` | `Maps/MapManager.h` |
| `M` | `Maps/Map.cpp` |
| `GD` | `Maps/GridDefines.h` |
| `WSn` | `Server/WorldSession.cpp` |
| `WR` | `src/mangosd/WorldRunnable.cpp` |
| `CONF` | `src/mangosd/mangosd.conf.dist.in` |

Conventions:
* Confidence per claim: **high** (read in code or data), **med** (read, but behaviour depends on code I did not trace
  to the end), **low** (guide opinion or inference).
* Spell values: the effect value is `BasePoints + 1 .. BasePoints + DieSides` (BaseDice 1), plus
  `RealPointsPerLevel * (min(level, MaxLevel) - BaseLevel)`. All numbers below are already resolved for level 60.
* Rage in the core is stored as rage x 10. This file gives plain rage.
* Mark **D** = the current sim schema can hold the field (data only). Mark **G** = the schema cannot hold it. The
  G item names the missing piece.
* "Schema" means the `DUEL_ENUM_LIST` in `src/sim/src/duelcore.h` and the JSON keys used by
  `src/sim/data/rules/wotlk335/*.json` (spell keys `cast_ms`, `cooldown_ms`, `gcd_ms`, `cost`, `range`, `category`,
  `flags`, `flags2`, `stances`, `effects`; aura keys `duration_ms`, `period_ms`, `mechanic`, `dr`, `dispel`,
  `charges`, `break_threshold`, `pvp_cap_ms`, `effects`; proc keys `events`, `chance`, `cond`, `action`).

## 1. Quick reference

| Item | WotLK sim today | Vanilla CMaNGOS | Kind | Cite |
|---|---|---|---|---|
| Melee table | one roll, no glance, no weapon skill | one roll; skill diff 0.04 %/point to miss, dodge, parry, block; no glance and no crush vs players | C++ | `U:2745-2795`, `U:3172`, `U:3036` |
| Yellow attacks | two rolls | two rolls (avoid roll, then crit roll) | same | `U:2869-2909`, `U:3969` |
| Spell miss | 4 % base, floor 0 (`spell_miss_min` unread) | 4 % base, +1 %/level up to +2, then +7/level vs players; floor 1 % | C++ | `U:3925-3967` |
| Spell resist | none | binary vs partial; resistance 0.75 x res/300, cap 75 % | C++ | `U:3988-4125`, `SM.h:696` |
| Crit multiplier | 2.0 melee, 1.5 spell | same (2.0 melee and ranged, 1.5 magic) | data | `U:3609-3648` |
| Armor | `armor/(armor+15232.5)`, ceil | `armor/(armor+5500)` at L60, float, min 1 dmg | data + small C++ | `U:2370-2394` |
| Rage conversion | 453.3, TBC hit formula | 230.6; attacker 7.5 x dmg/c (white only), victim 2.5 x dmg/c (any damage) | C++ | `P:2458-2479`, `U:930-933`, `U:973-979` |
| Rage on dodge/parry | yes | no | C++ | `U:973-979` |
| OOC rage decay | 1.0/s | 1.25/s (2.5 per 2 s tick) | data | `P:2500-2570` |
| Mana regen | 5 s rule, sqrt formula | 2 s ticks; priest (Spi/4 + 12.5) per tick; FSR 5 s | data + Python | `U:12240-12259`, `SS:557-574`, `P:1536-1540` |
| Pushback | 500 ms, max 2; channel 25 % | 1000, 800, 600, 400, 200, 200... ms, no cap; channel loses the same ms | C++ | `S.h:828`, `S:6873-6953` |
| Spell queue | 400 ms window | none (no queue, no batching) | data (`queue_window_ms` 0) | §5.10 |
| DR | 15 s reset, 1/0.5/0.25/0, PvP cap 10 s | 15 s reset, same levels, no 10 s cap, vanilla groups | data | `SM:2637-2777`, `U:8943-9020` |
| Server tick | sim tick | world loop 50 ms, map update 100 ms default, 50 ms minimum | patch | `WR:32`, `GD:44`, `W:563` |
| Melee reach | 5 + 2.66 leeway | max(5, reachA + reachB + 1.33) + 2.66 if both run; Tauren reach 4.05 | C++ small | `U:803-820`, `O:1737-1750` |
| Duel end | 0 HP | loser stays at 1 HP | data | `U:~985-995` |

## 2. Builds, races and gear

### 2.1 Shadow Priest: 18/0/33 (Undead)

Source: WH "Shadow PvP" guide, variant "with Improved Inner Fire" (calc
`https://www.wowhead.com/classic/talent-calc/priest/500232123--0502322103511251`). WH says to take Improved Inner
Fire when the enemy is a warrior or rogue, and Improved Mind Blast is the first talent to cut. IV lists the same
swaps. Confidence: med (guide consensus, not one fixed "standard").

| Talent | Rank | Spell id (top rank taken) | Effect in core data | Kind |
|---|---|---|---|---|
| Unbreakable Will | 5/5 | 14791 | +15 % chance to resist stun, fear, silence (aura 117, mech 12/5/9) | G: mechanic resist chance (§5.13) |
| Improved PW: Fortitude | 2/2 | 14767 | PW:F +30 % (SPELLMOD_ALL_EFFECTS, pct) | D (loadout) |
| Improved PW: Shield | 3/3 | 14769 | PW:S absorb +15 % | D |
| Martyrdom | 2/2 | 14774 | on melee crit taken: 27828 "Focused Casting" 6 s, 100 % pushback immunity, +20 % interrupt resist | D (PROC + PUSHBACK_IMMUNE); interrupt resist is G |
| Inner Focus | 1/1 | 14751 | next spell costs 0, +25 % crit; 3 min cd | D |
| Meditation | 2/3 | 14776 | 10 % of spirit regen in the FSR | D (`regen_interrupt_pct` 10) |
| Improved Inner Fire | 3/3 | 14771 | Inner Fire armor +30 % | D (loadout) |
| Blackout | 5/5 | 15326 | 10 % proc (ProcChance 10), stun 15269 for 3 s, on SW:P, MB, MF, DP, ToW (family mask from CDB `spell_proc_event` 15268) | D |
| Improved SW: Pain | 2/2 | 15317 | SW:P duration +6 s | D |
| Shadow Focus | 3/5 | 15328 | -6 % chance to be missed (SPELLMOD_RESIST_MISS_CHANCE, `U:3736-3737`) for the spells of its class mask only (EffectItemType 0x68B8000: SW:P, Psychic Scream, MF, DP, Silence, VE, ToW). Not Mind Blast (0x2000), Mana Burn (0x10) or Blackout | D (per-spell `hit_bonus`, ABI 18) |
| Improved Psychic Scream | 2/2 | 15448 | Psychic Scream cooldown -4 s | D |
| Improved Mind Blast | 2/5 | 15312 | Mind Blast cooldown -1 s | D |
| Mind Flay | 1/1 | 15407 learns 18807 R6 at 60 | see §3 | D |
| Shadow Reach | 3/3 | 17325 | +20 % range for SW:P, MF, DP only (mask `0x2808000`, Mind Blast is not in it) | D |
| Shadow Weaving | 5/5 | 15334 | 100 % chance to apply Shadow Vulnerability 15258 (+3 % shadow damage taken per stack, 5 stacks, 15 s) on SW:P, MB, MF, DP, ToW | D (STACK_SCALES) |
| Silence | 1/1 | 15487 | see §3 | D |
| Vampiric Embrace | 1/1 | 15286 | see §3 | G |
| Improved VE | 2/2 | 27840 | VE heal 20 % to 30 % (flat +10 to effect points) | D (on top of the VE G item) |
| Darkness | 5/5 | 15310 | +10 % to MB and DP (all effects), SW:P and MF (DoT), ToW (damage) | D |
| Shadowform | 1/1 | 15473 | see §3 | G |

Note: Shadow Focus 3/5 gives 6 % hit to the spells of its class mask. Same-level spell miss is 4 % with a 1 % floor
(§5.3), so 2/5 (4 %) already reaches the floor for those spells. The third point is wasted in CMaNGOS duels. Mind
Blast is not in the mask: it misses 4 - 1 (gear) = 3 %. Errata 2026-12-20: the first port gave the 6 % to the whole
shadow school. Keep the guide build for the
first baseline; a talent sweep can move the point. Confidence: high (core), the "wasted" claim is high for 1v1 at
equal level.

### 2.2 Arms Warrior: 31/20/0 axe (Orc)

Source: WH warrior PvP guide (sword variant) and shokadezz / wowcalc "Mortal Strike Duelist" (axe variant). Calc for
the axe variant: `https://www.wowhead.com/classic/talent-calc/warrior/023050213325100031-55000131005`. Confidence:
med.

| Talent | Rank | Spell id | Effect in core data | Kind |
|---|---|---|---|---|
| Deflection | 2/5 | 13853 | +2 % parry | D (loadout) |
| Improved Rend | 3/3 | 12659 | Rend +35 % | D |
| Tactical Mastery | 5/5 | 12679 | keep up to 25 rage on stance change (script id 835 -> 250 rage x 10, `SA:1946-1971`) | D (`stance_rage_keep` 25) |
| Improved Overpower | 2/2 | 12963 | Overpower +50 % crit (SPELLMOD_CRITICAL_CHANCE) | D |
| Anger Management | 1/1 | 12296 | +0.9 rage every 3 s in combat (`SA:3690-3697`, `SA:5053-5057`: amount 15 x 3 / 5 = 9 rage x 10) | D (PERIODIC_ENERGIZE) |
| Deep Wounds | 3/3 | 12867 | on crit: bleed 12721, see §4 MS row and §5.17 | D (SCR_DEEP_WOUNDS, new factor) |
| Two-Handed Weapon Spec. | 3/5 | 12712 | +3 % physical damage with 2H | D (loadout) |
| Impale | 2/2 | 16494 | +20 % crit damage bonus for abilities (SPELLMOD_CRIT_DAMAGE_BONUS, on the bonus part, `U:3609-3648`) | D (`crit_bonus`) |
| Axe Specialization | 5/5 | 12785 | +5 % crit with axes (aura 52) | D (loadout) |
| Sweeping Strikes | 1/1 | 12292 | prerequisite, no 1v1 value | D |
| Improved Hamstring | 3/3 | 23695 | 15 % proc on Hamstring hit (CDB `spell_proc_event` 12289 mask 0x2): root 23694 for 5 s | D |
| Mortal Strike | 1/1 | 12294 learns 21553 R4 | see §4 | D |
| Booming Voice | 5/5 | 12838 | shout duration +50 % | D |
| Cruelty | 5/5 | 12856 | +5 % crit | D (loadout) |
| Piercing Howl | 1/1 | 12323 | see §4 | D |
| Blood Craze | 3/3 | 16492 | on crit taken: regen 3 % max HP over 6 s (16491, 3 ticks of 2 s) | D (PROC + PERIODIC_HEAL_PCT) |
| Improved Battle Shout | 1/5 | 12318 | Battle Shout +5 % | D |
| Enrage | 5/5 | 14204 | on crit taken: +25 % melee damage, 12 s or 12 swings | D (PROC, charges) |

Fury tier 5 (Improved Intercept, Death Wish) is out of reach with 20 points.

### 2.3 Race choice

| Class | Horde pick | Why | Alliance mirror | Why |
|---|---|---|---|---|
| Priest | **Undead** | Will of the Forsaken 7744 breaks and blocks the warrior's Intimidating Shout (mechanic fear, §4). Devouring Plague and Touch of Weakness add damage and healing. +10 shadow resistance 20579. | Dwarf | Fear Ward 6346 (but blocked in Shadowform, §3), Stoneform 20594 removes Rend, Deep Wounds and other bleeds, Desperate Prayer (also blocked in Shadowform). |
| Warrior | **Orc** | Hardiness 20573: 25 % chance to resist stuns, which hits Blackout, the priest's only stun. Axe Specialization 20574 (+5 axe skill) fits Arcanite Reaper. Blood Fury 20572. | Human or Gnome | Human: +5 sword/mace skill. Gnome: Escape Artist removes Mind Flay snare and the Improved Hamstring root. |

Sources: IV priest PvP guide (Undead and Dwarf top picks), IV warrior guide ranks Orc > Tauren > Troll > Undead. WH
picks Tauren for War Stomp and reach. Confidence: med for "best", high for the mechanics listed.

Tauren note: core reach for the Tauren male model 59 is 4.05 yd and female 60 is 3.75 yd (CDB `creature_model_info`;
all other player models 1.5, Gnome 1.725). With `U:803-820` a Tauren warrior hits from 4.05 + 1.5 + 1.33 = 6.88 yd
against 5.0 yd for an Orc. That is a large edge for a melee bot and a reason to keep Orc as the first baseline:
it keeps the reach rule out of the first port. Confidence: high.

Fit with the deploy server: SPP Classics (celguar `spp-classics-cmangos`) runs the core above with random bots of
both factions; the player picks a faction at creation. A duel needs both characters on the same faction or a duel
across factions in a contested zone. Both pairs above are same-faction pairs. Open question for Wolfe: which faction
his own test character uses. The bot pair should match it for the 1v1 test.

### 2.4 Gear tier: Rank 10 PvP set plus pre-raid blues

Both characters use the 1.11+ Rank 10 set (6 pieces: Rank 7 gloves and boots, Rank 8 chest and legs, Rank 10 head
and shoulders) plus pre-raid dungeon items. Same tier on both sides, high stamina, real 1.12 vendor items. Set ids
537 (warrior Horde), 545 (warrior Alliance), 540 (priest Horde), 549 (priest Alliance). Set bonuses from CDBch:
warrior 2 pc +40 AP, 4 pc Intercept cooldown -5 s, 6 pc +20 Stamina; priest 2 pc +23 spell damage and healing, 4 pc
Psychic Scream duration +1 s, 6 pc +20 Stamina. The core reads set bonuses from `ItemSet.dbc`, which is not in the
SQL data; the set bonus values are med confidence. Alliance pieces have the same stat totals as Horde pieces (checked
in CDB).

Warrior (Horde): 23244, 23243, 22872, 22873, 22868, 22858; Insignia 18834; Mark of Fordring 15411; Cape of the Black
Baron 13340; Vambraces of the Sadist 13400; Omokk's Girth Restrainer 13959; Painweaver Band 13098; Blackstone Ring
17713; Blackhand's Breadth 13965; Arcanite Reaper 12784 (153-256, 3.8 s, 2H axe); Satyr's Bow 18323. Gloves 22868
carry 22778: Hamstring costs 3 rage less.

Priest (Horde): 23261, 23262, 22885, 22882, 22869, 22859; Insignia 18851; Dark Advisor's Pendant 18691; Amplifying
Cloak 18350; Sublime Wristguards 18497; Ban'thok Sash 11662; Eye of Orgrimmar 12545; Maiden's Circle 13001;
Briarwood Reed 12930; Scepter of the Unholy 13349 (69-129, 2.4 s, 1H mace); Tome of the Lost 22253; Skul's Ghastly
Touch 13396 (wand, 70-131 shadow, 1.8 s). Gloves 22869 carry 23043: Mind Blast pushback -50 %
(SPELLMOD_NOT_LOSE_CASTING_TIME).

### 2.5 Stat sheets (level 60, no consumables)

Base stats from CDB `player_levelstats` / `player_classlevelstats` at level 60. Item totals from CDB `item_template`
with equip spells resolved through DBC. Formulas from `SS:134-260`, `P:5168-5260`, `U:12240-12259`.

| Stat | Orc warrior | Undead priest | Formula |
|---|---|---|---|
| Base str/agi/sta/int/spi | 123/77/112/27/48 | 34/38/51/118/130 | CDB |
| Base HP / mana | 1689 / 0 | 1387 / 1436 | CDB |
| Gear str/agi/sta/int/spi | 119/27/164+20/0/0 | 0/0/136+20/129/16 | +20 sta is the 6 pc bonus |
| Total str/agi/sta/int/spi | 242/104/296/27/48 | 34/38/207/247/146 | |
| Max HP | 4469 | 3277 (3977 with own PW:F 70 sta) | base + 20 + 10 x (sta - 20), `SS:154-194` |
| Max mana | 0 | 4861 | base + 20 + 15 x (int - 20), `SS:169-210` |
| Melee AP | 828 (1030 with Battle Shout 202) | 24 (Str 34 - 10; errata 2026-12-20, was 48) | warrior 3 x L + 2 x str - 20 + items 144 + set 40, `SS:213-260` |
| Spell damage | 0 | 262 all schools + 53 shadow = 315 shadow | items + 2 pc |
| Healing | 0 | 262 | items + 2 pc |
| Melee crit | 26.2 % battle, 29.2 % berserker | 1.9 % | agi/20 (both classes at 60, `P:5168-5210`) + items 11 + Cruelty 5 + Axe Spec 5 (+3 berserker). No base crit: flat crit comes only from auras, `SA:3906-3907` |
| Spell crit | 0 | 7.14 % | 2.97 + int / (10.03 + 0.82 x 60), `P:5256-5290` |
| Hit | 3 % melee | 1 % spell (+6 % on Shadow Focus's mask, see §2.1) | items |
| Weapon skill | 305 (2H axe, Orc racial) | 300 | `U:4127` uses max(skill, max skill) in PvP |
| Weapon | 153-256, 3.8 s; white hit 389-495 | 69-129, 2.4 s; wand 70-131 shadow, 1.8 s | (weapon + AP/14 x speed) x 1.03 2H spec, `SS:312-375` |
| Armor | 4251 | 903 (2716 with Inner Fire 1813) | items + 2 x agi, `SS:134-152` |
| Dodge / parry / block | 5.2 / 7.0 / 0 % | 4.9 / 0 / 0 % | base (warrior 0, priest 3) + agi/20, `SS:464-513`; priests have no Parry skill |
| Shadow resistance | 0 | 10 (70 with Shadow Protection R3) | racial 20579; 10958 +60 |
| Mana per second | - | 24.5 spirit (2.45 in FSR) + 4.8 mp5 | ((spi/4 + 12.5)/2) per s, Meditation 10 %, `U:12240-12259`, `SS:557-574` |

Self buffs the agent casts before the duel: priest Inner Fire, PW:F, Shadow Protection, Touch of Weakness, Shadowform;
warrior Battle Shout. The loadout should list them as `buffs` like the WotLK files do. Confidence: high for
formulas and data, med for set bonuses.

## 3. Priest ability kit (level 60, trainer ranks)

Rank rule: ranks taught by trainers only. CDB `npc_trainer_template` has no row for Renew R10 25315 or Greater Heal
R5 25314; both come from AQ40 books (Codex 21285, 21284). The baseline uses Renew R9 and Greater Heal R4.

All rows: school shadow unless marked holy; GCD 1500 ms (StartRecoveryCategory 133) unless marked; instant unless
a cast time is given. Range already includes Shadow Reach where it applies. "Bin" = binary spell under `SM.h:696`
(any non-damage effect makes it binary; binary spells get full resists only, see §5.4).

| Ability | Id | Value at 60 | Coef | Cast / CD | Cost | Range | Duration | Mech / dispel | DR | Bin | Schema | Kind |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Shadow Word: Pain R8 | 10894 | 142 per 3 s | 0.167 per tick | - / - | 470 | 36 | 24 s (18 + 6), 8 ticks | magic | - | yes | APPLY_AURA -> PERIODIC_DAMAGE, AF_DEBUFF | D |
| Mind Blast R9 | 10947 | 508-536 | 0.429 | 1.5 s / 7 s (8 - 1), cat 19 | 350 | 30 | - | - | - | no | SCHOOL_DAMAGE, `pushback_red_pct` 50 (gloves) | D |
| Mind Flay R6 | 18807 | 142 per 1 s, snare -50 % | 0.15 per tick | 3 s channel / - | 205 | 24 | 3 s | snare (no DR) | - | yes | CHANNEL; aura PERIODIC_DAMAGE + MOD_SPEED_PCT, AF_CHANNEL | D |
| Vampiric Embrace | 15286 | 30 % of the priest's shadow damage to the target heals the priest and party (15290) | 0 | - / 10 s | 40 | 30 | 60 s | curse (Dispel 2) | - | yes | proc on target, heal caster | **G**: PA heal-caster-pct-of-damage from a debuff on the enemy (`UAP:1024-1037`) |
| Psychic Scream R4 | 10890 | fear, 5 targets, 8 yd radius; +25 % fleeing speed | - | - / 26 s (30 - 4), cat 43 | 210 | self, r 8 | 8 s (9 s with 4 pc) | fear | FEAR | yes | APPLY_AURA ENEMY_AOE -> FEAR | **G**: fear breaks by damage chance, not threshold (§5.12) |
| Silence | 15487 | silence, interrupts the cast | - | - / 45 s | 225 | 20 | 5 s | silence | SILENCE | yes | APPLY_AURA SILENCE + INTERRUPT | D |
| Power Word: Shield R10 | 10901 (holy) | absorb 942 x 1.15 = 1083 | 0.1 | - / 4 s, cat 56 | 500 | 40 | 30 s; Weakened Soul 6788 15 s | shield | - | - | APPLY_AURA ABSORB + weakened_soul, `excl_target_aura` | D |
| Renew R9 | 10929 (holy) | 162 per 3 s | 0.2 per tick | - / - | 365 | 40 | 15 s | magic | - | - | PERIODIC_HEAL | D (not in Shadowform) |
| Flash Heal R7 | 10917 (holy) | 828-974 | 0.429 | 1.5 s / - | 380 | 40 | - | - | - | - | HEAL | D (not in Shadowform) |
| Greater Heal R4 | 10965 (holy) | 1813-2021 | 0.857 | 3.0 s / - | 655 | 40 | - | - | - | - | HEAL | D (not in Shadowform) |
| Dispel Magic R2 | 988 (holy) | removes 2 magic effects | - | - / - | 258 (18 % base mana) | 30 | - | - | - | - | DISPEL | D |
| Fade R6 | 10942 (holy) | threat -820 | - | - / 30 s | 275 | self | 10 s | - | - | - | none (no threat) | **G**: no threat model; no 1v1 value, skip |
| Mana Burn R5 | 10876 | burns 746-788 mana (BP 737 + 8 level scaling, + 1-43; errata 2026-12-20, was 738-781), damage int(0.5 x burned) with the % modifiers, no spell power, no crit | 0 | 3.0 s / - | 270 | 30 | - | - | - | yes | POWER_BURN | Done (ABI 18 `EFF_POWER_BURN`, `SE:1807-1832`). Binary. A target without mana: SPELL_FAILED_BAD_TARGETS, so never at the warrior. `test_mana_burn_*`, C `test_vanilla_rules_abi18` |
| Shadowform | 15473 | +15 % shadow damage done (aura 79), -15 % physical damage taken (aura 87), form 28 | - | - / 1.5 s, cat 39 | 574 (40 % base mana) | self | until cancelled | - | - | - | STANCE + MOD_MAGIC_DMG_DONE_PCT + MOD_DMG_TAKEN_PCT (school) | **G**: spells with ATTR_NOT_SHAPESHIFT and no form-28 bit in `Stances` cannot be cast in form (`SM:389-432`): Renew, Flash Heal, Greater Heal, Fear Ward, Desperate Prayer. Needs a "stances_not" rule |
| Inner Fire R6 | 10952 (holy) | armor 1395 x 1.3 = 1813, 20 charges, one per melee or ranged hit taken (ProcFlags 680) | - | - / - | 315 | self | 10 min | magic | - | - | none | **G**: flat armor aura + charge loss on hit taken |
| Inner Focus | 14751 | next spell: cost 0, +25 % crit | - | - / 3 min, off GCD | 0 | self | until used | - | - | - | NEXT_SPELL; MOD_POWER_COST_PCT, MOD_SPELL_CRIT_PCT | D |
| Devouring Plague R6 (Undead) | 19280 | 113 per 3 s, heals caster the same | 0.063 per tick | - / 3 min, cat 691 | 985 | 36 | 24 s, 8 ticks | disease | - | yes | none for leech | **G**: periodic leech |
| Touch of Weakness R6 (Undead) | 19266 -> 19254 | next melee attacker: 64 damage + -22 melee damage done for 2 min | 0.107 | - / - | 195 | self | buff 10 min, 1 charge | magic (debuff) | - | yes | PROC on melee taken -> TRIGGER_SPELL | **G**: flat damage-done debuff |
| Will of the Forsaken (Undead) | 7744 | immune charm, fear, sleep; removes them | - | - / 2 min, on GCD | 0 | self | 5 s | - | - | - | MECHANIC_IMMUNITY + REMOVE_MECHANIC, USABLE_FEARED | D |
| Shoot (wand) | 5019 | wand 70-131 shadow, 1.8 s | - | auto-repeat, cat 351 | 0 | 30 | - | - | - | - | none | **G**: ranged auto-repeat with its own swing timer |
| PW: Fortitude R6, Shadow Protection R3 | 10938, 10958 | +54 x 1.3 = 70 sta; +60 shadow resistance | - | - | 1695; 650 | 30 | 30 min; 10 min | magic | - | - | loadout buff | D (loadout) |
| Fear Ward (Dwarf) | 6346 (holy) | immune fear, 1 charge | - | - / 30 s | 100 | 30 | 10 min | magic | - | - | MECHANIC_IMMUNITY | **G**: charge used when the immunity blocks an aura. Not castable in Shadowform |
| Desperate Prayer R7 (Human, Dwarf) | 19243 (holy) | self heal 1340-1578 | 0.429 | - / 10 min | 0 | self | - | - | - | - | HEAL SELF | D (not in Shadowform) |
| Hex of Weakness R6 (Troll) | 19285 | -22 damage done, -20 % healing taken | 0 | - / - | 240 | 30 | 2 min | curse | - | yes | MOD_HEAL_TAKEN_PCT | **G**: flat damage-done part |

Other racial priest spells in DBC (not used by the baseline races): Elune's Grace 19293, Feedback 19275, Starshards
19305, Shadowguard 19312 (3 charges of 116, coef 0.267).

Durations resolved from IDX: SpellDuration 85 = 18 s, 27 = 3 s, 3 = 60 s, 31 = 8 s, 28 = 5 s, 9 = 30 s, 8 = 15 s,
6 = 10 min, 106 = 24 s, 4 = 2 min, 1 = 10 s, 21 = until cancelled. Ranges: SpellRange 3 = 20 yd, 4 = 30, 5 = 40.
Radius 14 = 8 yd. Cast times: SpellCastTimes 16 = 1.5 s, 14 = 3 s. Confidence: high.

## 4. Warrior ability kit (level 60, trainer ranks)

Rank rule as in §3: Heroic Strike R9 25286, Battle Shout R7 25289 and Revenge R6 25288 come from AQ books (21297,
21298, 21299). The baseline uses Heroic Strike R8 11567 and Battle Shout R6 11551.

Stance bits: `Stances` 0x10000 = battle (form 17), 0x20000 = defensive (18), 0x40000 = berserker (19). Physical
school, melee range (SpellRange 2 = combat reach, §5.16), two-roll yellow hit (§5.2) unless marked. "Off GCD" =
no StartRecoveryTime in DBC.

| Ability | Id | Value at 60 | Cost | CD / GCD | Stance | Duration | Mech | DR | Schema | Kind |
|---|---|---|---|---|---|---|---|---|---|---|
| Charge R3 | 11578 -> 7922 | +15 rage, stun 1 s | 0 | 15 s, cat 44 / off GCD | battle | 1 s | stun | CTRL_STUN (shared with Intercept) | CHARGE + ENERGIZE + TRIGGER_SPELL, REQ_OUT_OF_COMBAT (ATTR 0x10000000) | D |
| Intercept R3 | 20617 -> 20615 | stun 3 s + 65 damage | 10 | 30 s (25 s with 4 pc), cat 872 / off GCD | berserker | 3 s | stun | CTRL_STUN | CHARGE + TRIGGER_SPELL | D |
| Mortal Strike R4 | 21553 | normalized weapon (3.3 s for 2H) + 160; healing taken -50 % | 30 | 6 s, cat 971 / 1.5 s | any | 10 s debuff | - | - | WEAPON_DAMAGE `normalized`; aura MOD_HEAL_TAKEN_PCT -50 | D |
| Overpower R4 | 11585 | normalized weapon + 35; +50 % crit (talent) | 5 | 5 s, cat 65 / 1.5 s | battle | - | - | - | REQ_ENABLED, NO_AVOID | D: enabled for 4 s after the target dodges (`UAP:335-340`, `U.h:986`) |
| Hamstring R3 | 7373 | 45 damage, snare -50 %; 15 % root 23694 for 5 s | 7 (10 - 3 gloves) | - / 1.5 s | battle, berserker | 15 s | snare; root 5 s | none (LIMITONLY) ; root RAND_ROOT | SCHOOL_DAMAGE + MOD_SPEED_PCT; PROC for root | D |
| Pummel R2 | 6554 | 50 damage, interrupt, 4 s school lockout | 10 | 10 s, cat 88 / 1.5 s | berserker | 4 s | interrupt | - | INTERRUPT | D |
| Shield Bash R3 | 1672 | interrupt 6 s + 45 | 10 | 12 s | battle, defensive; shield | 6 s | - | - | INTERRUPT | deferred (needs weapon swap) |
| Intimidating Shout | 5246 -> 20511 | main target: 8 s "cower" (stun aura 12, mechanic fear, breaks on any damage); others: fear 8 s in 8 yd, max 5 | 25 | 3 min / 1.5 s | any | 8 s | fear | FEAR (shared with Psychic Scream) | APPLY_AURA STUN with `mechanic` FEAR + AF_BREAK_ON_DAMAGE; AoE fear | D (1v1 uses only the cower; script `WAR:22-31` keeps the main target out of the fear effects) |
| Berserker Rage | 18499 | immune fear and knockout; rage from damage taken x 1.3 (`P:2471-2473`) | 0 | 30 s / 1.5 s | berserker | 10 s | - | - | MECHANIC_IMMUNITY + MOD_RAGE_TAKEN_PCT | D (not usable while feared) |
| Recklessness | 1719 | +100 % crit, +20 % damage taken, immune fear | 0 | 30 min, cat 132 / 1.5 s | berserker | 15 s | - | - | MOD_MELEE_CRIT_PCT + MOD_DMG_TAKEN_ALL_PCT + MECHANIC_IMMUNITY | D |
| Retaliation | 20230 -> 20240 | 30 charges, a weapon strike back at each melee hit (the script fails only when the warrior faces the attacker's back, which a melee attacker never shows) | 0 | 30 min, cat 132 (shared with Recklessness) | battle | 15 s | - | - | PROC + WEAPON_DAMAGE, `WAR:63-74` | Done (ABI 18). `test_retaliation_strikes_back_and_locks_recklessness` |
| Shield Wall | 871 | -75 % damage taken | 0 | 30 min, cat 132 | defensive; shield | 10 s | - | - | - | deferred |
| Disarm | 676 | disarm the main hand: fists 1-2 at 2.0 s (`SA:2492-2517`); a wand keeps working | 20 | 60 s, cat 109 / 1.5 s | defensive | 10 s | disarm | DISARM | DISARM | Done (ABI 18). `test_disarm_*` |
| Rend R7 | 11574 | 28 per 3 s (21 x 1.35) | 10 | - / 1.5 s | battle, defensive | 21 s, 7 ticks | bleed | - | PERIODIC_DAMAGE AF_BLEED, coef 0 | D |
| Heroic Strike R8 | 11567 | next swing + 138 | 15 | - / off GCD | any | - | - | - | NEXT_SWING | D |
| Cleave R5 | 20569 | next swing + 50, 2 targets | 20 | - / off GCD | any | - | - | - | NEXT_SWING | D (1v1: skip) |
| Slam R4 | 11605 | weapon + 87 | 15 | - / 1.5 s; 1.5 s cast | any | - | - | - | cast_ms 1500 | D (med: swing timer behaviour during the cast not traced) |
| Execute R5 | 20662 -> 20647 | 600 + 15 per rage left after the cost; all rage spent on hit, kept on miss (`WAR:33-51`) | 15 | - / 1.5 s | battle, berserker | - | - | - | EXECUTE, EXECUTE_RAGE; `per_cp` 15, `misc` 100 (no cap) | D |
| Sunder Armor R5 | 11597 | -450 armor per stack, 5 stacks | 15 | - / 1.5 s | any | 30 s | - | - | none | **G**: flat armor aura with stacks |
| Thunder Clap R6 | 11581 | 103 damage, attack speed -10 % (attack time x 1.1) in 8 yd. DmgClass magic: spell hit and crit (x 1.5), no Two-Handed Weapon Specialization (`U:7157-7168`), crit before armor (`U:1859-1871`) | 20 | 4 s / 1.5 s | battle | 30 s | - | - | SCHOOL_DAMAGE + MOD_ATTACK_SPEED_PCT | Done (ABI 18). `test_thunder_clap_hit_crit_and_slow` |
| Piercing Howl | 12323 | snare -50 % in 10 yd | 10 | - / 1.5 s | any | 6 s | snare | - | MOD_SPEED_PCT ENEMY_AOE | D |
| Battle Stance | 2457 (+21156) | form 17 | 0 | 1 s, cat 47 / off GCD | - | - | - | - | STANCE | D |
| Berserker Stance | 2458 (+7381) | +3 % crit, +10 % damage taken | 0 | 1 s / off GCD | - | - | - | - | STANCE + MOD_MELEE_CRIT_PCT + MOD_DMG_TAKEN_ALL_PCT | D |
| Defensive Stance | 71 (+7376) | -10 % damage taken, -10 % damage done | 0 | 1 s / off GCD | - | - | - | - | STANCE + MOD_DMG_TAKEN_ALL_PCT + MOD_DMG_DONE_PCT | D |
| Bloodrage | 2687 -> 29131 | +10 rage, then +1 rage/s for 10 s; costs 20 % base HP = 337; enters combat | 337 HP | 60 s / off GCD | any | 10 s | - | - | ENERGIZE + LOSE_HEALTH + PERIODIC_ENERGIZE | D |
| Battle Shout R6 | 11551 | +193 AP (185 + 8 level scaling) x 1.05 = 202 | 10 | - / 1.5 s | any | 3 min (2 + 50 %) | - | - | MOD_ATTACK_POWER, radius 20 yd | Done (ABI 18: an aura at the duel start, recast in combat). `test_battle_shout_is_an_aura_and_recasts` |
| Demoralizing Shout R5 | 11556 | -146 AP (BP -141 - 6 level scaling + 1; errata 2026-12-20, was -148) in 15 yd with Booming Voice | 10 | - / 1.5 s | any | 45 s with Booming Voice | - | - | MOD_ATTACK_POWER negative | Done (ABI 18). `test_demoralizing_shout_takes_146_attack_power` |
| Whirlwind | 1680 | normalized weapon, 4 targets in 8 yd | 25 | 10 s, cat 891 / 1.5 s | berserker | - | - | - | WEAPON_DAMAGE `normalized` ENEMY_AOE | D |
| Sweeping Strikes | 12292 | 5 charges, next hits also hit a second target | 30 | 30 s | battle | 20 s | - | - | - | D (1v1: skip) |
| Blood Fury (Orc) | 20572 -> 23234, 23230 | +25 % of current total AP for 15 s (`SE:764-773`), and healing taken -50 % for 25 s on self | 0 | 2 min / 1.5 s | any | 15 s / 25 s | - | - | none for "pct of AP at cast" | **G**: script effect |
| Hardiness (Orc) | 20573 | 25 % chance to resist stun | - | passive | - | - | - | - | none | **G**: mechanic resist chance (§5.13) |
| Weapon swap | - | 2H to 1H + shield for Shield Bash / Shield Wall | - | - | - | - | - | - | - | deferred |

Rage costs above are plain rage (DBC ManaCost / 10). Durations from IDX: 36 = 1 s, 27 = 3 s, 1 = 10 s, 8 = 15 s,
35 = 4 s, 31 = 8 s, 86 = 21 s, 9 = 30 s, 32 = 6 s, 4 = 2 min, 18 = 20 s, 28 = 5 s, 63 = 25 s. Charge and Intercept
range is SpellRange 95 = 8-25 yd. Confidence: high for data, med where marked.

### 4.1 Count

* Priest rows: 25. Data only (D): 13. Gaps (G): 10 (VE, Psychic Scream break rule, Fade, Mana Burn, Shadowform
  restriction, Inner Fire, Devouring Plague, Touch of Weakness, Shoot, Fear Ward), plus Hex of Weakness for Troll.
  Not needed for this pairing: Fade, Mana Burn (built anyway, ABI 18: the priest mirror), Fear Ward, Hex.
* Warrior rows: 32. D: 26. G: 3 (Sunder Armor, Blood Fury, Hardiness). Deferred: 3 (Shield Bash, Shield Wall,
  weapon swap).

## 5. Engine mechanics that differ from the WotLK engine

Each item: what the core does, the cite, and the port kind (data, Python, C++).

### 5.1 Melee hit table (white swings)

* One die, `urand(1, 10000)`, order: miss, dodge, parry, block, glance, crit, crush (`U:2745-2795`). A sitting
  victim takes an auto-crit.
* Glancing blows need a victim that is NOT player controlled (`CanGlanceInCombat`, `U:3172`). Crushing blows are for
  NPC attackers only (`CanCrush`, `U:3036`). So a player duel has **no glancing and no crushing**. This differs from
  the common "glancing blows in vanilla" knowledge, which is about PvE.
* Miss: 5 % base, +19 % for dual wield white swings, +(defense - weapon skill) x 0.04, minus hit %. Floor 0 for melee
  (`U:3834-3896`). Against players both skills use max(skill value, max skill for level) (`U:3023`, `U:4127`), so an
  Orc with a 2H axe has 305 vs 300.
* Dodge, parry, block: base + (defense - weapon skill) x 0.04 (`U:3268`, `U:3298`, `U:3336`). A unit cannot dodge,
  parry or block while it casts (`U:3098-3153`). Players cannot dodge attacks from behind (`U:3104`); nobody can
  parry from behind (`U:3124`). Parry needs a weapon (`U:3108-3122`).
* Crit vs players uses the max skill for level, not weapon skill, so +weapon skill gives no crit (`U:3790-3832`).

Port: C++ (`melee_table` in `combat.cpp:354`). Add weapon skill to the loadout and two globals: `skill_factor` 0.04 and
`dw_miss_pct` 19 (exists). Confidence: high.

### 5.2 Yellow attacks

`MeleeSpellHitResult` (`U:2869-2909`) rolls miss, resist, dodge, parry, deflect, block on one die, without crit.
Crit is a second roll (`U:3969`). Same as the sim's `roll_yellow`. Port: none.

### 5.3 Spell hit

`MagicSpellHitResult` (`U:2911-2937`) has only the resist side: miss and full resist share one die. Miss chance
(`U:3925-3967`): 4 % base (`U:3751-3759`), +1 % per level up to 2 levels, then +7 per level vs players (+11 vs NPCs),
minus spell hit (with SPELLMOD_RESIST_MISS_CHANCE, `U:3717-3739`), clamped to [1 %, 100 %]. Same-level duel: 4 % -
hit, floor 1 %. Port: C++ small (read `spell_miss_min`, which `combat.cpp:328` ignores today), data 1.0.
Confidence: high.

### 5.4 Binary and partial resists, school resistance

* `IsBinarySpell` (`SM.h:696-730`): pre-WotLK, a spell is binary if it has any non-damage effect or aura. SW:P, MF,
  VE, Psychic Scream, Silence and DP are binary. Mind Blast is not. Mana Burn is binary too (`IsSpellEffectDamage`
  leaves POWER_BURN out, `SM.h:644`; errata 2026-12-20).
* Resist chance (`U:4079-4125`): binary spells add the full resistance percent to the miss die. Non-binary spells add
  the "100 % resisted" column of `SPELL_PARTIAL_RESIST_DISTRIBUTION` (`U:~150-220`, interpolated to 10001 rows).
* Effective resistance (`U:3988-4039`): `res / max(attacker max skill, 100) x 100 x 0.75`, cap 75 %. At 60 the
  attacker skill is 300, so 10 shadow resistance = 2.5 %, 70 = 17.5 %. Holy is never resisted.
* Partial resist (`U:4041-4077`): damage is cut by 0, 25, 50, 75 or 100 % from the same table. DoT ticks of a binary
  spell take only 10 % of this mitigation.

Port: C++ medium (resistance per school in the loadout, the table, the binary rule from data flags). The warrior has 0
shadow resistance, so this matters for the priest's damage only through the 1 % floor and Undead's +10. It matters a
lot for later matchups. Confidence: high.

### 5.5 Rage

* Conversion `c = 0.0091107836 x L^2 + 3.225598133 x L + 4.2652911` = 230.6 at 60 (`P:2458-2479`).
* Attacker: `dmg / c x 7.5`, only from direct white melee damage (`U:930-933`: DIRECT_DAMAGE and not ranged).
  **Yellow attacks give no rage.** No rage on the attacker's dodged or parried swings (there is no reward call).
* Victim: `dmg / c x 2.5` from any damage with a clean-damage record except dodge and parry (`U:973-979`), including
  spells and DoT ticks (CleanDamage at `U:1898`, `SA:4656`, `SA:4734`). Berserker Rage x 1.3.
* The result is truncated to 0.1 rage (`ModifyPower(uint32(addRage x 10))`).
* Out of combat: -2.5 rage per 2 s tick (`P:2500-2570`). Max 100.
* Stance change: rage = min(rage, Tactical Mastery x 5) (`SA:1940-1971`).

Port: C++ (`reward_rage_attacker`, `deal_damage`, `white_attack` in `combat.cpp`), globals `rage_conversion` 230.6,
`rage_hit_factor` 7.5, `rage_crit_factor` 7.5, `rage_taken_factor` 2.5, `ooc_rage_decay_per_s` 1.25. Confidence: high.

### 5.6 Mana and health regen

* `RegenerateAll` runs each time `m_regenTimer` reaches 2000 ms, carrying the rest (`P:1536-1540`, `U.h:1005`). Mana
  per tick = seconds x rate (`P:2500-2570`).
* Priest spirit rate per second = (Spi/4 + 12.5)/2 (`U:12240-12259`). mp5 items add /5 per second always.
  SPELL_AURA_MOD_MANA_REGEN_INTERRUPT (Meditation) gives that percent of the spirit part inside the FSR
  (`SS:557-574`).
* FSR: `SetLastManaUse()` in `Spell::TakePower` (`S:4442-4466`) when a mana cost > 0 is paid; a 5000 ms timer
  (`U.h:2232`, `U:503-509`). Inner Focus (cost 0) does not start the FSR.
* Health regen is out of combat only.

Port: data (`regen_tick_ms` 2000 and `fsr_ms` 5000 exist) plus a vanilla branch in `stats.py`. Confidence: high.

### 5.7 Armor

`CalcArmorReducedDamage` (`U:2370-2394`): `x = 0.1 x armor / (8.5 x L_attacker + 40)`, reduction `x / (1 + x)`, cap
75 %. At L60 that is `armor / (armor + 5500)`. The result is a float with a minimum of 1 damage, then truncated by the
caller. Port: data `armor_k` 5500; C++ small (the sim rounds up with ceil at `combat.cpp:454`). Confidence: high.

### 5.8 Crit multipliers

`GetCritMultiplier` (`U:3609-3648`): 2.0 for melee and ranged, 1.5 for magic and heals. CRIT_DAMAGE_BONUS auras
multiply, then SPELLMOD_CRIT_DAMAGE_BONUS (Impale) acts on the bonus part (2.0 -> 2.2 with Impale 2/2). Port: data
(same values as WotLK). A spell crit comes before armor (`CalculateSpellDamage`, `U:1859-1871`): the engine does
that under `RF_ARMOR_FLOAT` (ABI 18). A magic-class physical spell (Thunder Clap) crits as a spell, x 1.5.
Confidence: high.

### 5.9 Spell and channel pushback

* Delay per damage hit: `GetNextDelayAtDamageMsTime()` = 1000, 800, 600, 400, 200, then 200 for every later hit; no
  cap on the count (`S.h:828`).
* Casts need SPELL_INTERRUPT_FLAG_DAMAGE_PUSHBACK; the timer cannot exceed the full cast time (`S:6873-6910`).
  Channels lose the same number of ms from the remaining time, and their auras shorten too (`S:6912-6953`).
* DoT ticks do not delay channels (`U:1327`). `InterruptOrDelaySpell` (`U:1298+`) interrupts spells with
  DAMAGE_CANCELS.
* Resist: SPELLMOD_NOT_LOSE_CASTING_TIME (gloves 23043 give Mind Blast 50 %) and SPELL_AURA_RESIST_PUSHBACK
  (Martyrdom's Focused Casting 27828 gives 100 %).

Common vanilla lore says "1 s per hit". The core uses the shrinking sequence. Port: C++ (`deal_damage`), and drop
`max_pushbacks`. Confidence: high.

### 5.10 Spell queue and batching

The core has no spell queue and no spell batching (no code found in `S`, `U`, `WSn`). The 1.12.1 client has no
queue window either: a key press during the GCD fails with "not ready". Effects resolve inside the map update, so
the map update interval works like a batch window (§5.18). Port: data `queue_window_ms` 0. Confidence: high for
the core, med for the client claim.

### 5.11 Diminishing returns

* Groups (`SM:2637-2711`): by mechanic. Stun from a spell triggered by an aura or an item is TRIGGER_STUN, other stuns
  are CONTROL_STUN (`S:1028-1034`). Charge and Intercept stuns come from a spell effect, not an aura, so both are
  CONTROL_STUN and share one counter. Blackout and Mace Stun are TRIGGER_STUN. Improved Hamstring root is
  TRIGGER_ROOT. Fear: Psychic Scream, Intimidating Shout fear and the Intimidating Shout cower (mechanic fear) share
  FEAR. Silence, disarm, horror and knockout have their own groups. Hamstring is forced to LIMITONLY, which has no
  DR. Snares have no group.
* Levels 1, 0.5, 0.25, 0 (`U:8993-9020`). Reset 15 s after the last apply or removal while no aura of the group is
  active (`U:8943-8969`, `U:9022+`).
* `IsDiminishingReturnsGroupDurationLimited` (`SM:2713`) is never called, so **there is no 10 s PvP duration cap**.
  Hamstring lasts 15 s in PvP. This differs from 1.12 patch notes. The referee is the core, so the sim follows the
  core.

Mapping to sim groups: CONTROL_STUN -> CTRL_STUN, TRIGGER_STUN -> RAND_STUN, CONTROL_ROOT -> CTRL_ROOT, TRIGGER_ROOT ->
RAND_ROOT, FEAR, SILENCE, DISARM, HORROR as named, KNOCKOUT -> INCAP. The sim's CHARGE group is unused. Leave
`pvp_cap_ms` unset. Port: data. Confidence: high.

### 5.12 Fear and cower break rules

* Fear auras proc `HandleRemoveByDamageChanceProc` on damage taken (`UAP:1727-1740`, ProcFlags 664232 on 10890 and
  5246: melee, ranged, spells and periodic). Break chance = damage / (25 x L - 150) x 100 = damage / 1350 at 60.
  A 675 hit breaks it half the time; DoT ticks roll too.
* The Intimidating Shout cower 20511 has AuraInterruptFlags DAMAGE: any damage removes it.

Port: C++ small (new aura field `break_chance_per_dmg`, the WotLK sim has `break_threshold`). Confidence: high.

### 5.13 Mechanic resist chance

Hardiness (stun 25 %) and Unbreakable Will (stun, fear, silence 15 %) use SPELL_AURA_MOD_MECHANIC_RESISTANCE (117): a
chance to resist the whole aura at apply (added to the resist chance in `U:4079-4125`). The WotLK loadout key
`stun_dur_red_pct` is a duration cut and is the wrong model. Port: C++ small. Confidence: med (I read the add to the
resist chance, not every caller).

### 5.14 Racials and PvP trinkets

* Insignia (warrior 18834 / 18854): spell 5579, immunity to root, snare, stun (mechanics 7, 11, 12) for 100 ms
  (SpellDuration 407), which removes those auras. It does **not** remove fear. 5 min item cooldown.
* Insignia (priest 18851 / 18862): spell 23276, removes fear, polymorph, stun (17, 5, 12). 5 min.
* Will of the Forsaken 7744: on the GCD (StartRecoveryTime 1500). Perception 20600, Stoneform 20594 (+10 % armor,
  bleed and poison immunity, 8 s), War Stomp 20549 (0.5 s cast, 2 s stun), Berserking 20554 / 26296.
* Blood Fury uses total AP at cast, not base AP, and adds a self healing debuff (`SE:764-773`).

Port: data for the trinkets (REMOVE_MECHANIC + short MECHANIC_IMMUNITY), C++ small for Blood Fury. Confidence: high.

### 5.15 Healing reduction and VE

* SPELL_AURA_MOD_HEALING_PCT (118) takes only the strongest negative and the strongest positive aura
  (`U:7353-7366`). Mortal Strike -50 % and Hex of Weakness -20 % do not stack: -50 % wins. The WotLK sim sums or
  multiplies `MOD_HEAL_TAKEN_PCT`; a vanilla rule must take the max.
* The reduction applies to every heal, also heals with DmgClass NONE such as VE's 15290 (`U:7369-7373`).
* VE: the debuff on the warrior procs on shadow damage from its own caster (CDB `spell_proc_event` 15286 school mask
  32), heal = 30 % of the damage to the priest and party in range (`UAP:1024-1037`). No coefficient. No internal
  cooldown.

Port: C++ small (strongest-only rule, VE proc action). Confidence: high.

### 5.16 Melee reach and spell range

* Auto attack: reach = max(5.0, reachA + reachB + 1.33) (`O:1737-1750`, `U.h:65`, `OD:26`), +2.66 (`OD:27`, 8/3)
  if both units move and neither walks (`U:803-820`). Distance is 3D for players.
* Melee spells (SpellRange flag 1): max range = the same combined reach, +2.66 if both move forward and do not walk
  (`S:6225-6284`). Other spells: max range + both reaches, and +2.66 if the target is a player and both move forward.
* Casts with a cast time also get 10 % (max 3 yd) extra range when the cast finishes (`S:6286-6300`). Instants skip
  the non-strict check.
* Facing: the core checks the cone only for spells listed in `spell_facing` (`S:6313-6315`).

Port: C++ small (per-unit reach from the race model; today `combat_reach` is one global). Confidence: high.

### 5.17 Talent and proc details that surprised me

* Deep Wounds: the proc sets 60 % of average weapon damage (with AP) / 6 per tick (`UAP:1334-1360`, comment "6
  ticks"), but 12721 lasts 12 s with a 3 s period: 4 ticks. Total = 40 % of average weapon damage, not 60 %.
* Execute keeps the rage on a miss, dodge or parry; it zeroes rage only on a hit (`WAR:44-51`). No cap on extra rage.
* Overpower is enabled by a "combo point" on the target that dodged, for 4 s (`UAP:335-340`, `U.h:986`).
* Shadow Reach does not cover Mind Blast in core data (§2.1).
* Inner Fire loses a charge on each melee or ranged hit taken: about 20 warrior hits.
* Spell coefficients come only from `EffectBonusCoefficient` in DBC (`U:7090-7130`). The classic-db
  `spell_bonus_data` table is not read by the core. A coefficient of 0 means no bonus at all (VE heal, Rend, Mana
  Burn).

### 5.18 Server tick, cast and GCD rounding

* World loop: each loop takes at least 50 ms (`WR:32`, `WR:88-95`). `World::UpdateSessions` (`W:1763`) processes
  CMSG_CAST_SPELL (PROCESS_THREADSAFE) from `m_recvQueue` once per loop (`WSn:251-281`, `WSn:345+`). So client and bot
  actions start at most at 20 Hz.
* Map update: every MapUpdateInterval ms, default 100 (`CONF:255`), with a hard minimum of 50 ms
  (`GD:44` MIN_MAP_UPDATE_DELAY, enforced by `W:563` and `MM.h:87-94`). Upstream `up` has the same constants.
  `Map::DoUpdate` recomputes the diff from the clock (`M:886-897`).
* Casts: `Spell::update` (`S:3554-3610`) does not run in the tick that created the spell, then subtracts the diff and
  fires at the first update where the timer reaches 0. Cast completion rounds up to the next map update: a 1.5 s
  Mind Blast lands 1.5-1.6 s after the key press at 100 ms.
* Instants run `cast()` in the packet handler and add the GCD there (`S:2986-3105`).
* GCD (`P:21057-21090`): StartRecoveryTime, SPELLMOD_GLOBAL_COOLDOWN, then cast speed for category 133 non-melee
  spells, clamped 1000-1500. **If the session has latency > 0, the server GCD is cut by min(latency, 300) plus
  min(map diff, 200) ms.** Bots have latency 0 and get the full 1.5 s. A human with 100 ms ping at 100 ms map diff
  gets a 1.3 s server GCD. This matters for the "Wolfe vs bot" test: the human gets a shorter server GCD than the
  bot.

Conflict with the constitution: it requires "MapUpdateInterval at 33 ms or less". The core forbids values under 50
ms, and the 50 ms world loop caps packet handling at 20 Hz. A 30 Hz policy needs a patch to `MIN_MAP_UPDATE_DELAY`
and `WORLD_SLEEP_CONST` on the Tier B referee and the deploy server. Port: patch (2 constants), plus a sim global
`server_tick_ms` that quantizes cast completion and action start. Confidence: high.

### 5.19 Duel end

Damage from the duel opponent that would drop health below 1 leaves the loser at 1 HP and ends the duel (`U:~985-995`,
`U:1290-1305`). The sim should end the episode at that point and not count a kill. Port: data or a tiny C++ flag.
Confidence: high.

### 5.20 WotLK systems to turn off

Resilience, ratings, haste rating, armor penetration, dodge diminishing returns, expertise, the 10 s PvP DR cap,
the 400 ms queue, `spell_crit_mult` effects of meta gems. Python `stats.py` is level 80 throughout (RATING table, AP
`3 x 80 + 2 x Str - 20`, WotLK dodge DR, `sqrt(int) x spi x 0.003345`). The vanilla branch replaces it with §2.5.

## 6. Port work list

Effort is agent work time. S = under 1 h, M = 1-4 h, L = 4-12 h.

### 6.1 Data only

Status on 2026-12-20 (ABI 18). "Done" means built, cited and covered by a test; the test is named.

| # | Task | Effort | Status |
|---|---|---|---|
| D1 | `rules/vanilla1121/ruleset.json` + `globals.json`: §1 values (armor_k 5500, rage 230.6/7.5/2.5, decay 1.25, queue 0, spell_miss_min 1, pushback fields, dr fields, melee_leeway 2.67, server_tick_ms) with core cites | S | Done. Cites in `globals.json` `_source`. `armor_k` is 550 (the engine computes 0.1 x armor / armor_k, the same 5500 at 60). Also server grid 50/50, session latency 60 (RTT), input delay 30, bot cadence 100/0. `test_globals_are_the_stock_server` |
| D2 | `priest_shadow.json`: the 13 D rows of §3, talents of §2.1, auras, procs (Blackout 10 %, Shadow Weaving, Martyrdom), loadout of §2.5 | M | Done (plus Touch of Weakness, Inner Focus, Will of the Forsaken, the Insignia). `test_mind_blast_hit_size`, `validate.py --ruleset vanilla1121` |
| D3 | `warrior_arms.json` (vanilla): the 26 D rows of §4, talents of §2.2, stances with `stance_rage_keep` 25, procs (Improved Hamstring 15 %, Deep Wounds, Enrage, Blood Craze, Anger Management) | M | Done, 27 slots. ABI 18 added Disarm, Thunder Clap, Demoralizing Shout, Retaliation and Battle Shout (an aura, recast in combat). Left out (listed in the file's `_build`): Cleave, Sweeping Strikes, Shield Bash / Wall, the weapon swap, the bow. `test_mortal_strike_hit_size_and_gcd_latency`, `test_execute_spends_all_rage`, the ABI 18 tests in §4 |
| D4 | DR group table per §5.11 and trinket spells per §5.14 | S | Done (`common.json`: Insignia of the Horde 5579 / 23276) |
| D5 | `stats.py` vanilla branch (Python): §2.5 formulas, no ratings | M | Done (`compute_stats_vanilla`, picked by `"stat_model": "vanilla1121"`). Priest AP is Str - 10 = 24 (§2.5 fixed). `test_stat_sheet_matches_spec` |
| D6 | Validation fixtures: 20 hand-computed values from §2.5 and §3/§4 (HP, mana, MB avg, MS avg, rage per white hit) checked in a test | S | Done. `tests/python/test_vanilla1121.py`, C `test_vanilla_rules_abi17`, `docs/validation_vanilla1121.md` |

### 6.2 C++

Ordered by effect on duel outcome, then by dependency. Every rule is behind a `rule_flags` bit or a vanilla-only
global, so `wotlk335` keeps the upstream digests.

| # | Task | Cite | Effort | Status |
|---|---|---|---|---|
| C1 | Melee table: weapon skill, 0.04/point, no glance or crush in PvP, no dodge from behind for players, no avoidance while casting | §5.1 | M | Done (`RF_MELEE_SKILL`). `validate.py` white table |
| C2 | Rage: vanilla formula, white-only attacker rage, victim rage from all damage, none on dodge/parry, 0.1 truncation | §5.5 | M | Done (`RF_RAGE_VANILLA`; also the Execute rule). C: 32.5 / 10.8 from a 1000 hit, Execute 1650 / 825 |
| C3 | Spell resist: school resistance in the loadout, binary rule, partial resist table, spell miss floor | §5.3, §5.4 | L | Done (`RF_SPELL_RESIST`). C: rows at 0 and 10 resistance (index 250 = 9200/600/200), the 20/40 % portions |
| C4 | Server tick quantization: action start on a 50 ms grid, cast completion on the map grid, GCD latency rule as an option (on for human, off for bot) | §5.18 | M | Done. `server_tick_ms`, `map_update_ms`, `input_delay_ms`, `session_latency_ms` (the bot also gets 60 ms: Wolfe's call). C: GCD 1390, the input delay |
| C5 | Pushback sequence 1000-200 ms without cap; channel same ms; DoTs do not push | §5.9 | S | Done (`RF_PUSHBACK_SEQ`). C: 1000, 800, 600, 400, 200, 200 and the cap |
| C6 | Fear break by damage chance; cower break on any damage | §5.12 | S | Done (`break_chance_div` 1350). C: 675 damage breaks it half the time, 1350 always |
| C7 | Mechanic resist chance auras (Hardiness, Unbreakable Will) | §5.13 | S | Done (`AE_MECHANIC_RESIST_PCT`, also Focused Casting vs interrupts) |
| C8 | New effects: VE heal-caster proc, periodic leech (DP), heal-taken strongest-only rule | §5.15 | M | Done (the strongest-only rule was already upstream's). `test_vampiric_embrace_heals_from_shadow_damage` |
| C9 | Flat armor and flat damage-done auras with charges lost on hit taken (Inner Fire, Sunder stacks, Touch of Weakness) | §3, §4 | M | Done (`RF_ARMOR_FLOAT`, `AE_MOD_ARMOR_FLAT`, `AE_MOD_DMG_DONE_FLAT`). C: 20 Inner Fire charges |
| C10 | Wand auto-repeat (own swing timer, no casting while moving) and Shadowform `stances_not` restriction | §3 | M | Done. `test_wand_auto_repeat` |
| C11 | Per-unit melee reach from race model; spell range leeway and 10 % cast tolerance | §5.16 | S | Not needed for this matchup: Orc and Undead both have reach 1.5, so the one global is exact. Leeway and the 10 % tolerance are upstream's |
| C12 | Blood Fury script, armor formula without ceil, duel end at 1 HP | §5.7, §5.14, §5.19 | S | Done (Blood Fury in data: +25 % of sheet AP, -50 % healing; 1 HP end was upstream's) |
| C13 | Mana Burn, Fade/threat, weapon swap for Shield Bash and Shield Wall | §3, §4 | L | Mana Burn done (ABI 18, `EFF_POWER_BURN`). Fade (no threat model, no 1v1 value) and the weapon swap (needs an item-swap model) are not built |

Also built (not in the list): `RF_REGEN_TICKS` (2 s regen ticks at a random phase), the obs health scale
(`obs_hp_norm` 5000), channels on a target (Mind Flay's snare and damage end together), the vanilla scripted bots
(Shadow Priest, Arms Warrior) with a tick-free cadence (`bot_period_ms`), and the vanilla fingerprint
(`tools/fingerprint.py --ruleset vanilla1121`, reference in `data/rules/vanilla1121/fingerprint.txt`).

ABI 18 also built: the per-spell `hit_bonus` (Shadow Focus on its mask), the vanilla spell-damage path for a
magic-class physical spell (no item-bound %-done, crit before armor), the wand stop when a stun or fear lands
(`CastStop`, `U:1479-1484`), Blood Fury on the total AP, the Arms bot rewrite (Berserker Stance home, early
Recklessness, the Overpower dance) and the trainer knob `sim.globals_override`.

### 6.3 Referee and deploy server patch

| # | Task | Effort | Status |
|---|---|---|---|
| P1 | Lower `MIN_MAP_UPDATE_DELAY` (`GD:44`) and `WORLD_SLEEP_CONST` (`WR:32`) to reach a 33 ms update, and measure CPU on the deploy box | S to patch, M to measure | Dropped: the policy runs at 20 Hz on a stock server (50 ms world loop, 50 ms map update), Wolfe's decision of 2026-12-20 |
