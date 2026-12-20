# Subtlety Rogue (Blood Elf) — WoW 3.3.5a (build 12340), level 80, end of Season 8

Research notes for the RL_Duel simulator. Companion machine-readable files (kept locally, not published: see `README.md`): `rogue_loadout.json` (race, talents,
glyphs, gear, poisons, paperdoll) and `rogue_spells.json` (131 decoded spell rows: abilities, finishers, poisons,
talents, procs, glyphs, racials, trinket). Engine-level rules shared with the other classes are in
`mechanics_damage_stats.md`, `mechanics_time_move_auras.md` and `mechanics_v2.md` (stealth, CC, interrupts, absorbs,
DR, dual wield, poisons). This file repeats them only where a rogue rule depends on them; where both documents cover
a point they agree (checked against the same AC commit).

**Convention: where AzerothCore (AC) behaviour differs from retail 3.3.5a, the AC behaviour is the default and the
retail reading is noted.**

**Source:** AzerothCore `azerothcore-wotlk`, HEAD `93927ec9477f` (2026-10-07), read only.
World-DB values are the effective rows (base dump + every later update replayed in file order).
DBC values come from the 3.3.5a 12340 client files, decoded locally (no client file is part of this repository).

**Tags:** `[CODE] X:n` verified in C++ (abbreviations below); `[SQL] table` effective world-DB row; `[DBC]` client
Spell.dbc/other DBC value; `[INFER]` inference or unverified retail knowledge.

| Abbrev. | File (under `src/server/` unless noted) |
|---|---|
| `SRo` | `scripts/Spells/spell_rogue.cpp` |
| `U` / `U.h` | `game/Entities/Unit/Unit.cpp` / `Unit.h` |
| `SS` | `game/Entities/Unit/StatSystem.cpp` |
| `P` / `PU` | `game/Entities/Player/Player.cpp` / `PlayerUpdates.cpp` |
| `O` | `game/Entities/Object/Object.cpp` |
| `S` / `S.h` | `game/Spells/Spell.cpp` / `Spell.h` |
| `SE` | `game/Spells/SpellEffects.cpp` |
| `SI` | `game/Spells/SpellInfo.cpp` |
| `SM` / `SM.h` | `game/Spells/SpellMgr.cpp` / `SpellMgr.h` |
| `SA` / `SAE` | `game/Spells/Auras/SpellAuras.cpp` / `SpellAuraEffects.cpp` |
| `SD` | `shared/SharedDefines.h` |
| `DB/` | `data/sql/base/db_world/` |

---

## 0. Default loadout at a glance

| Item | Default |
|---|---|
| Race | Blood Elf (Arcane Torrent: 2 s AoE silence 8 yd + 15 energy, 2 min; Magic Resistance −2% spell hit taken) |
| Talents | **12/3/56 Subtlety "Dance"** — armory string `30230310000000000000000000030000000000000000000000000005320232030022121050135231251` (Arena Junkies, 18 Aug 2010 = patch 3.3.5) |
| Glyphs | Major: Shadow Dance, Preparation, Vigor. Minor: Vanish, Safe Fall, Blurred Speed |
| Weapons | MH **Wrathful Gladiator's Spike** 51518 (277 dagger 360–541 @ 1.80), OH **Wrathful Gladiator's Dirk** 51442 (277 OH dagger 245–456 @ 1.40), ranged **War Edge** 51535 (264 thrown 448–672 @ 1.90, for Deadly Throw) |
| Gear | Full Wrathful Gladiator's Leather (5/5 set 776, ilvl 270) + Wrathful offset pieces, pure PvP, profession-free |
| Trinkets | Medallion of the Horde 51378 (PvP trinket 42292) + Battlemaster's Rage 42136 |
| Poisons | MH **Instant Poison IX** (8.53 PPM → 25.59% per MH hit), OH **Crippling Poison** (50% per OH hit, −70% speed, 10 s vs players) |
| Paperdoll (AC) | **30,244 HP · 130 energy (10/s) · 5,228 AP (RAP 4,573) · 41.47% melee crit (poisons 20.30% spell crit) · 5.18% melee / 6.48% spell hit · 0 expertise · 9% ArP (Serrated Blades) · 1,402 resilience (−14.87% crit taken, −32.72% crit damage, −29.74% player damage) · 7,299 armor (32.39%) · 31.11% dodge · 5% parry** |
| Weapon sheet (×1.05 SftS) | MH 1,083.8–1,273.9 (normalized 1.7: 1,044.6–1,234.7), OH 403.1–513.9 (×0.525; normalized 461.9–572.7), thrown 1,122.1–1,357.3 |

---

## A. Talent build

### A.1 Which build was standard

- Two independent Arena Junkies posts give the same 66-point Subtlety core: Mik._. "[Talents] Rogue BS+Hemo ShD
  template" (2 Apr 2010, armory string with 5 free points) and Stealthlink "Talents for rogues 3.3" (18 Aug 2010, patch
  3.3.5, i.e. S8), whose "Dance spec for 3's/5's" spends the 5 points on Improved Gouge 3/3 + Heightened Senses 2/2.
  The default reproduces Stealthlink's string digit for digit.
- The WotLK-Classic "standard" (Warcraft Tavern) is the same 12/3/56 shape with Initiative 3/3 + Master of Subtlety
  3/3 instead of Master of Deception 2 of 3 + Improved Ambush 2/2 + Heightened Senses 2/2 (`rogue_loadout.json`
  talents.alternatives). Confidence: high that the 12/3/56 "Dance" shape was the S8 Sub standard; med on which variant
  dominated at the very end of S8.
- Why it fits a duel: Premeditation + Cheap Shot/Ambush openers, Shadowstep (gets behind for Backstab/Ambush), Shadow
  Dance burst, Preparation (second Vanish/Evasion/Sprint/Shadowstep), Cheat Death, Elusiveness (2 min Vanish/Blind,
  1 min Cloak), Dirty Tricks (15 yd, 15-energy Blind), Waylay (100% snare on Backstab/Ambush), Camouflage + Master of
  Deception (4.5 yd detection, 85% stealth speed).

### A.2 Every point (Assassination 12 / Combat 3 / Subtlety 56 = 71)

| Tree | Tier | Talent | Rank | Spell | Effect (DBC) | Kind |
|---|---|---|---|---|---|---|
| Ass | 1 | Improved Eviscerate | 3/3 | 14164 | Eviscerate +20% (SPELLMOD_DAMAGE) | static |
| Ass | 1 | Malice | 2/5 | 14139 | +2% crit (MOD_WEAPON_CRIT_PERCENT, all weapons) | static |
| Ass | 2 | Ruthlessness | 3/3 | 14161 → 14157 | melee finishers: 60% to add 1 CP (FINISH phase) | runtime |
| Ass | 2 | Puncturing Wounds | 3/3 | 13866 | Backstab +30% crit (Mutilate +15%) | static |
| Ass | 3 | Vigor | 1/1 | 14983 | +10 max energy | static |
| Com | 1 | Improved Gouge | 3/3 | 13792 | Gouge +1.5 s (5.5 s) | static |
| Sub | 1 | Relentless Strikes | 5/5 | 58425 → 14181 | finishers: 20%×CP to restore 25 energy | runtime |
| Sub | 1 | Master of Deception | 3/3 | 13971 | +15 stealth level | static |
| Sub | 1 | Opportunity | 2/2 | 14072 | Backstab/Ambush/Mutilate +20% (SPELLMOD_DAMAGE), Garrote +20% (SPELLMOD_DOT) | static |
| Sub | 2 | Dirty Tricks | 2/2 | 14094 | Blind/Sap +5 yd, −50% energy | static |
| Sub | 2 | Camouflage | 3/3 | 14063 | stealth slow −30% → −15%, Stealth CD −6 s (4 s) | static |
| Sub | 3 | Elusiveness | 2/2 | 14066 | Vanish/Blind −60 s, Cloak −30 s | static |
| Sub | 3 | Serrated Blades | 3/3 | 14173 | 9% armor penetration; Rupture +30% (SPELLMOD_DOT) | static |
| Sub | 4 | Improved Ambush | 2/2 | 14080 | Ambush +50% crit | static |
| Sub | 5 | Heightened Senses | 2/2 | 30895 | +6 stealth detection; enemy spells/ranged −4% to hit | static |
| Sub | 5 | Preparation | 1/1 | 14185 | reset Vanish, Evasion, Sprint, Shadowstep, Cold Blood (+Kick, Dismantle with glyph) | ability |
| Sub | 5 | Dirty Deeds | 2/2 | 14083 | Cheap Shot/Garrote −20 energy; +20% ability damage vs <35% HP | static + runtime |
| Sub | 5 | Hemorrhage | 1/1 | 16511 (trainer → 48660) | front-usable strike + 10-charge +75 physical damage taken | ability |
| Sub | 6 | Deadliness | 5/5 | 30906 | +10% melee AP | static |
| Sub | 7 | Premeditation | 1/1 | 14183 | +2 CP from stealth/Shadow Dance, 20 s CD | ability |
| Sub | 7 | Cheat Death | 3/3 | 31230 → 45182, 31231 | lethal hit → 10% HP, −90% damage 3 s, 1/min | runtime |
| Sub | 8 | Sinister Calling | 5/5 | 31220 | +15% total Agility; Backstab/Hemo weapon % ×1.10 | static |
| Sub | 8 | Waylay | 2/2 | 51696 → 51693 | Backstab/Ambush: 100% −50% speed, +20% swing time, 8 s | runtime |
| Sub | 9 | Honor Among Thieves | 3/3 | 51701 → 52916 → 51699 | own crits +1 CP, max 1/s | runtime |
| Sub | 9 | Shadowstep | 1/1 | 36554 → 36563, 44373 | teleport behind target 25 yd, +70% speed 3 s, next ability +20% | ability |
| Sub | 9 | Filthy Tricks | 2/2 | 58415 | Shadowstep −10 s / −10 energy, Preparation −3 min | static |
| Sub | 10 | Slaughter from the Shadows | 5/5 | 51712 | Backstab/Ambush −20 energy, Hemo −5, +5% all damage | static |
| Sub | 11 | Shadow Dance | 1/1 | 51713 | 6 s (8 s glyph): openers without stealth, 1 min CD | ability |

Tier gates and prerequisites (Serrated Blades 3/3 → Hemorrhage; Preparation → Premeditation → Sinister Calling)
are satisfied; Subtlety per tier 10/5/5/2/6/5/4/7/6/5/1. Skipped Subtlety talents: Sleight of Hand, Ghostly Strike,
Setup, Initiative, Master of Subtlety, Enveloping Shadows. Not reachable: Seal Fate, Cold Blood, Improved Kidney Shot,
Vitality, Adrenaline Rush (all documented as `not_in_build` rows in `rogue_spells.json`).

---

## B. Glyphs

| Slot | Glyph | Item | Learn → aura | Effect `[DBC]` |
|---|---|---|---|---|
| Major | **Shadow Dance** | 45764 | 63880 → 63253 | Shadow Dance +2000 ms (SPELLMOD_DURATION) |
| Major | **Preparation** | 42968 | 57297 → 56819 | Preparation also resets Kick, Dismantle, Blade Flurry (dummy read by `SRo:476`) |
| Major | **Vigor** | 42971 | 57300 → 56805 | Vigor +10 (130 energy with the 4 pc) |
| Minor | **Vanish** | 43380 | 58259 → 58038 | +30% run speed while 26888 (10 s) is up (SPELLMOD_EFFECT3 on its MOD_INCREASE_SPEED 0) |
| Minor | Safe Fall | 43378 | 58257 → 58033 | irrelevant on flat ground |
| Minor | Blurred Speed | 43379 | 58258 → 58039 | water walking during Sprint (irrelevant) |
| alt. major | Sprint | 42974 | → 56811 | Sprint +30% (100%) — the pick vs a kiting Frost Mage instead of Vigor |
| alt. major | Cloak of Shadows | 45769 | → 63269 | −40% physical damage taken during Cloak (vs warriors) |
| alt. major | Hemorrhage | 42967 | → 56807 | Hemorrhage debuff +40% (+105) |

3.3.5a has 3 major + 3 minor slots. All rogue glyphs (35) are listed with their aura text in the research scratch
(`GlyphProperties.dbc` via AC `item_template` class 16 / subclass 4).

---

## C. Race, base stats, conversions (level 80)

| Quantity | Value | Source |
|---|---|---|
| Str / Agi / Sta / Int / Spi | 110 / 191 / 105 / 46 / 65 | `[SQL] player_class_stats` (4, 80: 113/189/105/43/67, BaseHP 7604) + `player_race_stats` (10: −3/+2/0/+3/−2), summed in `ObjectMgr.cpp:4823-4833` |
| Base health / energy | 7,604 / 100 | `[SQL]`; `GetCreatePowers(ENERGY) = 100` `[CODE] U:12133-12134` |
| Melee AP | 2·80 + Str + Agi − 20 + flat, × (1 + Deadliness 10%) | `[CODE] SS:395-398, 490-520` |
| Ranged AP | 80 + Agi − 10 + flat (item AP feeds both; Deadliness is melee only) | `[CODE] SS:369-371`, `P:6966-6969` |
| Melee crit | −0.295% + Agi × 0.012% + rating/45.906 + Malice | `[CODE] P:5270-5284` (`gtChanceToMeleeCritBase[3] = −0.00295`, `gtChanceToMeleeCrit[379] = 0.00012`) |
| Spell crit (poisons) | rating/45.906 only (rogue `gtChanceToSpellCrit(Base)` = 0) | `[SQL] gtchancetospellcrit(base)_dbc` |
| Dodge | 2.0957% + Agi × 0.012 × 2.00/1.15 %; agility above the create stat 191 diminished (cap 145.560408, k 0.988) | `[CODE] P:5286-5332, SS:799-838` |
| Parry | 5% (rogues learn Parry 3127) | `[CODE] SS:753-797`, `[DBC] SkillLineAbility` |
| Ratings per 1% | hit 32.79 (spell 26.232), crit 45.906, haste 32.79, ArP 13.996, resilience 94.2712, expertise 8.1975/pt | `[SQL] gtcombatratings`, rogue scalars 1.0 (ArP 1.1) |
| Weapon normalization | dagger 1.7, other one-hand 2.4, thrown 2.8 | `[CODE] U:13239-13262` |
| Off-hand factor | TOTAL_PCT = 0.5 × %done (no Dual Wield Specialization) | `[CODE] U:400, U:11742-11780` |

Blood Elf racials: **Arcane Torrent** 25046 (rogue version) — AoE 8 yd silence 2000 ms + ENERGIZE 15 energy, 120 s,
off the GCD, DmgClass MAGIC (rolls spell hit per target), interrupts a SILENCE-prevention cast in progress through the
silence aura (`[CODE] SAE:3149-3176`) but locks no school; the 3 s "non-player" interrupt does not apply to players;
breaks stealth; SILENCE DR. **Magic Resistance** 822: −2% chance to be hit by spells. Arcane Affinity: irrelevant.

---

## D. Gear (Season 8, pure PvP, profession-free)

### D.1 Slots (stats from `[SQL] DB/item_template.sql`; no later update changes these rows, only locale names)

| Slot | Item | ilvl | Stats | Armor | Gems (socket bonus) | Enchant | Cost |
|---|---|---|---|---|---|---|---|
| Head | 51494 W.G. Leather Helm | 270 | AP 174, Agi 155, Sta 195, crit 98, res 98 | 551 | Relentless Earthsiege + Delicate (+8 crit) | Arcanum of Triumph 3795: +50 AP, +20 res | 2370 AP, 1950 rtg |
| Neck | 51355 W.G. Pendant of Triumph | 264 | AP 181, Sta 136, crit 60, res 60 | – | – | – | 52.2k honor |
| Shoulder | 51496 W.G. Leather Spaulders | 270 | AP 129, Agi 119, Sta 145, crit 77, res 85 | 509 | Rigid (+4 crit) | Inscription of Triumph 3793: +40 AP, +15 res | 1930 AP, 2000 rtg |
| Back | 51356 W.G. Cloak of Victory | 264 | AP 181, Sta 136, hit 60, res 60 | 177 | – | Major Agility 1099: +22 Agi | 52.2k honor |
| Chest | 51492 W.G. Leather Tunic | 270 | AP 174, Agi 155, Sta 195, crit 98, res 114 | 678 | Delicate + Rigid (+6 res) | Exceptional Resilience 3245: +20 res | 2370 AP, 1600 rtg |
| Wrist | 51370 W.G. Armwraps of Triumph | 264 | AP 92, Agi 90, Sta 103, crit 60, res 60 | 291 | – | Greater Assault 3845: +50 AP | 43.4k honor |
| Hands | 51493 W.G. Leather Gloves | 270 | AP 129, Agi 119, Sta 145, crit 77, res 85; equip 61249 Kick −10 energy | 424 | Shifting (+4 crit) | Major Agility 3222: +20 Agi | 1430 AP, 1400 rtg |
| Waist | 51368 W.G. Belt of Triumph | 264 | AP 122, Agi 112, Sta 137, crit 72, res 80 | 374 | Shifting + buckle Delicate (+4 Agi) | Eternal Belt Buckle | 68.2k honor, 1300 rtg |
| Legs | 51495 W.G. Leather Legguards | 270 | AP 174, Agi 155, Sta 195, crit 98, res 114 | 594 | Delicate + Shifting (+6 Agi) | Icescale Leg Armor 3823: +75 AP, +22 crit | 2370 AP, 1500 rtg |
| Feet | 51369 W.G. Boots of Triumph | 264 | AP 122, Agi 112, Sta 137, crit 72, res 80 | 457 | Rigid (+4 res) | Tuskarr's Vitality 3232: +15 Sta, +8% speed | 68.2k honor, 1400 rtg |
| Ring 1 | 51358 W.G. Band of Triumph | 264 | AP 181, Sta 136, crit 60, res 60 | – | – | – | 52.2k honor |
| Ring 2 | 42119 Relentless Gladiator's Band of Victory | 245 | AP 151, Sta 114, hit 50, res 50 | – | – | – | 26.1k honor |
| Trinket 1 | 51378 Medallion of the Horde | 264 | res 153; use 42292 (2 min, cat 1182) | – | – | – | 68.2k honor |
| Trinket 2 | 42136 Battlemaster's Rage | 245 | AP 256; use 67596 +4,608 HP 15 s (3 min, cat 1190) | – | – | – | 34.1k honor |
| Main hand | **51518 W.G. Spike** (dagger) | 277 | AP 141, Sta 118, crit 44, res 52; **360–541 @ 1.80** | – | Shifting (+8 AP) | Berserking 3789 | 3300 AP, 2200 rtg |
| Off hand | **51442 W.G. Dirk** (dagger) | 277 | AP 141, Sta 118, crit 44, res 52; **245–456 @ 1.40** | – | Shifting (+8 AP) | Berserking 3789 | 1370 AP, 2200 rtg |
| Thrown | 51535 W.G. War Edge | 264 | AP 102, Sta 77, crit 34, res 34; 448–672 @ 1.90 | – | – | – | 1260 AP, 1700 rtg |

Costs: AC `npc_vendor.ExtendedCost` → `ItemExtendedCost.dbc`. Gems: Relentless Earthsiege 41398 (+21 Agi, +3% crit
damage, needs 1 red/1 yellow/1 blue), Delicate Cardinal Ruby 40112 (+20 Agi) ×4, Rigid King's Amber 40125 (+20 hit)
×3, Shifting Dreadstone 40130 (+10 Agi/+15 Sta, purple) ×5 — every socket bonus active.

### D.2 Set bonus — itemset 776 "Gladiator's Vestments" (5/5)

2 pc: +100 resilience (56449), +50 AP (71850). 4 pc: **+10 maximum energy** (21975 "Vigor"), +150 AP (71858).
All WotLK rogue gladiator seasons share the set id. `[DBC] ItemSet.dbc`.

### D.3 Totals (items + gems + socket bonuses + enchants + set)

| AP | Agi | Sta | Crit | Hit | Haste | Expertise | ArP | Resilience | Item armor |
|---|---|---|---|---|---|---|---|---|---|
| 2,881 | 1,220 | 2,177 | 932 | 170 | 0 | 0 | 0 | 1,402 | 4,055 |

Hit: Cloak of Victory 60 + Relentless ring 50 + 3 Rigid 60 = 170 = 5.18% melee (special-attack cap vs players is 5% =
164) and 6.48% spell (poison cap 4% = 105). White swings still miss 18.82% (dual wield, §10).

### D.4 Weapons: why daggers, why a fast off-hand

- **Main-hand dagger is mandatory for this build.** Backstab (48657) and Ambush (48691) have
  `EquippedItemSubClassMask 0x8000` (dagger) `[DBC]`, and the build pays for them: Opportunity, Improved Ambush,
  Puncturing Wounds, Slaughter from the Shadows, Sinister Calling, and Waylay procs only from Backstab/Ambush. AC also
  gives Hemorrhage, Ghostly Strike and Fan of Knives ×1.5 with a dagger (`[CODE] SE:3597-3611`). A slow main hand
  (e.g. Wrathful Gladiator's Longblade, 2.6 s sword) would raise white, Hemorrhage and Sinister Strike damage but lose
  Backstab and Ambush entirely — that is a Hemo-only or Combat choice, not this spec.
- **Fast (1.4 s) off-hand:** Shiv costs `20 + unhasted OH delay/100` energy (`[CODE] SI:2882-2896`): 34 with the Dirk vs
  38 with the 1.8 s Eviscerator; flat-chance poisons (Crippling/Mind-numbing 50%, Deadly 30%) roll per hit, so more
  hits = more uptime, while PPM poisons are speed-neutral; OH white damage is only ×0.525 anyway. (The 3.3.5 guides
  list exactly this "1.8 MH dagger, 1.4 OH dagger" pattern; e.g. Heaven's Fall / Kryss MH + Wrathful Shiv OH.)
- **Thrown, not a 277 bow:** Deadly Throw requires a thrown weapon (`EquippedItemSubClassMask 0x10000`). The 277
  bow/crossbow/gun would add 13 AP, 9 Sta, 4 crit, 4 res (and AC's ArmorDamageModifier 62.6 bonus armor) but no Deadly
  Throw.

### D.5 Poisons (temporary weapon enchants, applied before the duel)

| Hand | Poison | Item → apply spell → enchant → proc | Chance (AC) | Effect |
|---|---|---|---|---|
| MH (default) | Instant Poison IX | 43231 → 57968 → 3769 → 57965 | **8.53 PPM** `[SQL] spell_enchant_proc_data` → 1800·8.53/600 = **25.59%** per MH hit | Nature U(300,400) + 0.10·AP |
| OH (default) | Crippling Poison | 3775 → 3408 → 22 → 3409 | **50%** (enchant amount) | −70% speed 12 s, **10 s vs players** (LIMITONLY) |
| alt | Wound Poison VII | 43235 → 57978 → 3773 → 57975 | 21.43 PPM → 64.29% MH / 50.0% OH | 231 + 0.04·AP Nature, −50% healing 15 s |
| alt OH vs casters | Mind-numbing Poison | 5237 → 5761 → 35 → 5760 | 50% | +30% cast time 10 s |
| alt | Deadly Poison IX | 43233 → 57973 → 3771 → 57970 | 30% | 74 + 0.03·AP per 3 s tick per stack, 5 stacks, 12 s |
| alt | Anesthetic Poison II | 43237 → 57982 → 3774 → 57981 | 50% | Nature U(218,280), dispels 1 Enrage |

---

## Paperdoll (AC formulas, default loadout, no proc buffs)

| Stat | Value | Note |
|---|---|---|
| Str / Agi / Sta | 110 / **1,622** / 2,282 | Agi = ((191 + 1,017) + 203) × 1.15 (Sinister Calling, TOTAL_PCT) |
| Health | **30,244** | 7,604 + 20 + (2,282 − 20) × 10; Battlemaster's Rage use: 34,852 |
| Energy | **130** max, 10.0/s | 100 + Vigor 10 + Glyph 10 + 4 pc 10 |
| Attack power | **5,228** (5,228.3) | (1,872 + 2,881) × 1.10; one Berserking 5,668, two 6,108 |
| Ranged AP | 4,573 | 1,692 + 2,881 (no Deadliness) |
| Melee crit | **41.47%** | −0.295 + 19.464 (Agi) + 20.302 (rating) + 2 (Malice); vs 1,400 res: ≈26.6% |
| Spell crit (poisons) | 20.30% | rating only |
| Hit | 5.18% melee, 6.48% spell | 170 rating |
| Expertise | 0 | no Weapon Expertise, no gear expertise |
| Armor penetration | 9% (Serrated Blades) | 0 rating |
| Haste | 0 rating | Slice and Dice +40% melee haste when up |
| Resilience | 1,402 | −14.87% crit taken, −32.72% crit damage, −29.74% player damage |
| Armor | 7,299 | 4,055 + 2 × 1,622 → 32.39% vs a level-80 attacker |
| Dodge / Parry / Block | **31.11%** / 5.00% / 0 | rogue agility dodge is large (≈47.9 Agi per 1% before diminishing) |
| MH weapon | 1,083.8–1,273.9 @ 1.80 (1.286 with SnD) | (min + AP/14 × 1.8) × 1.05 |
| OH weapon | 403.1–513.9 @ 1.40 (1.000 with SnD) | × 0.5 × 1.05 |
| Normalized (abilities) | MH 1,044.6–1,234.7, OH 461.9–572.7 | AP/14 × 1.7 |
| Crit multiplier | ×2.06 melee/ranged (incl. melee-class spells), ×1.545 poisons | meta +3% (`[CODE] U:9161-9198`) |

Formulas: AC `StatSystem.cpp` / `Player.cpp`; all inputs are in `rogue_loadout.json` (not published).

---

## 1. Energy

- **Maximum** = `GetCreatePowers(ENERGY)` 100 (`[CODE] U:12133-12134`) + Σ MOD_INCREASE_ENERGY as TOTAL_VALUE
  (`[CODE] SAE:4515-4533`, `SS:326-339`): Vigor 14983 +10, Glyph of Vigor 56805 +10 (modifies Vigor), set 4 pc 21975
  +10 → **130**. The duel starts at full energy (regen runs out of combat).
- **Rate** `[CODE] SS:973-981`: `10 × Π(1 + MOD_POWER_REGEN_PERCENT(energy)/100) + Σ MOD_POWER_REGEN(energy)/5000`
  (the /5000 is an AC quirk; no rogue aura uses it). **No haste interaction.** Not in the build: Vitality (+25%),
  Adrenaline Rush (+100%, 15 s). Default: exactly **10.0 energy/s**.
- **Application** `[CODE] PU:316-320 → P:1801-1809 → P:1939-1947, P:2001-2018`: every player update adds
  `rate × dt_ms/1000` with a fractional carry; no 2 s ticks in AC (retail 3.3.5a client showed smooth regen; server
  granularity `[INFER]`). Regeneration continues in and out of combat, stealthed, stunned or feared.
- **Costs** `[CODE] SI:2829-2905`: flat DBC cost + (Shiv only) unhasted weapon delay/100, then SPELLMOD_COST (flat, then
  pct; AC truncates: Sap 65 × 0.5 = 32), then the power-cost multiplier. Charged at execution.
- **Refund on failure** `[CODE] S:5496-5548`: if the explicit target's result is not NONE/BLOCK/ABSORB/REFLECT (miss,
  dodge, parry, immune, resist, evade, deflect), the cost charged is `irand(0, cost/4)` → 75–100% refunded; combo
  points are kept too (§2).
- **Energy gains**: Relentless Strikes (25 per proc, §3.1), Arcane Torrent (+15).

## 2. Combo points

- **Storage** `[CODE] U.h:1022-1025, U:12847-12888`: on the rogue (`m_comboTarget`, `m_comboPoints`), 0–5. Gaining
  points on a different target **replaces** the old points (`AddComboPoints`: new target → count = gain). No decay.
  Cleared by a finisher, the target's or the rogue's death, the end of the duel (see `mechanics_v2.md` §9.3).
- **Gain** `[CODE] SE:4263-4276, S.h:545-557, S:4399-4417`: `SPELL_EFFECT_ADD_COMBO_POINTS` runs only on HIT (miss,
  dodge, parry → nothing), is summed per spell and **added in the finish phase**; a gain also removes Premeditation's
  retain aura (except Premeditation itself).

| Source | Points | Notes |
|---|---|---|
| Sinister Strike, Backstab, Gouge, Garrote, Shiv | 1 | DBC effect |
| Hemorrhage | 1 | hard-coded `AddComboPointGain` (`[CODE] SE:3601-3604`), the DBC row has no CP effect |
| Ambush, Cheap Shot | 2 | DBC |
| Premeditation | 2 | 20 s RETAIN_COMBO_POINTS: on expiry the 2 points are removed again (`[CODE] SAE:5152-5166`), otherwise kept |
| Ruthlessness | +1 after a melee finisher, 60% | `[SQL] spell_proc −14156` FINISH phase, family [0x3E0000, 0x9]; 14157 lands on the player's selection (`[CODE] SAE:6918-6933`, `S:766-795`) |
| Honor Among Thieves | +1 on any own crit, ≤ 1/s | `[SQL] spell_proc 51701`: FINISH phase, HitMask CRIT, 100%, 1000 ms; party area aura includes the owner (`[CODE] SA:2928-2935`); script and 1 s marker 51699 `[CODE] SRo:957-1036`. White crits never count (DBC mask 0x55510 has no auto-attack); DoT-tick crits never count (HIT-phase events, `SM.h:184`); **poison crits do** (51701 has `ATTR3_CAN_PROC_FROM_PROCS`, `SA:2244-2253`) |
| (not in build) Seal Fate, Initiative | — | documented in `rogue_spells.json` |

- **Finishers** = `ATTR1_FINISHING_MOVE_DAMAGE|DURATION` (`[CODE] SI:1311-1314`): need ≥ 1 point on the explicit target
  (`[CODE] S:7057-7074`); points are read live while the spell resolves (value `+ PointsPerComboPoint × CP`,
  `[CODE] SI:451-456`; duration `min + int((max − min) × CP / 5)`, `[CODE] O:3376-3392`), cleared at FINISH
  (`S:4401-4404`) — **kept if the finisher missed/was dodged/parried on the main target** (`S:2761-2768`). Order inside
  one finisher: effects use CP → finish phase clears → own gain → FINISH procs (Ruthlessness, HAT): a crit 5-CP
  Eviscerate can leave 2 points.

## 3. Finishers (5-CP values with the default paperdoll; averages before armor/crit/resilience)

### 3.1 Relentless Strikes (all finishers)
`ADD_TARGET_TRIGGER` with `PointsPerComboPoint 20`: chance = 20% × CP computed with the CP at cast, rolled on hit
(`[CODE] S:9178-9204, S:3376-3381`) → 25 energy (14181). A 5-CP finisher that hits always refunds 25 energy.

### 3.2 Table

| Finisher | Cost | Formula (AC) | 1 → 5 CP |
|---|---|---|---|
| **Eviscerate** 48668 | 35 | `(U(127,381) + 370·CP + 0.07·AP·CP) × 1.05 SftS × 1.20 Imp. Evisc [× 1.20 Dirty Deeds <35%] [× 1.20 Shadowstep]`; physical vs armor, crit ×2.06 | avg 1,247 / 2,175 / 3,102 / 4,029 / **4,957** (min 4,797, max 5,117) |
| **Kidney Shot** 8643 | 25 | stun `1000 + 1000·CP` ms, 20 s CD, CONTROLLED_STUN DR | 2 / 3 / 4 / 5 / **6 s** |
| **Rupture** 48672 | 25 | per 2 s tick `int((127 + 18·CP) × 1.05 × 1.30) + int(AP × c[CP])`, c = 0.015/0.024/0.03/0.03428571/0.0375; 6 + 2·CP s; ticks can crit ×2.06; bleed (no armor); Hemorrhage +75 per tick | 1,100 (8 s) / 1,735 / 2,418 / 3,150 / **3,936 (16 s, 492/tick)** |
| **Slice and Dice** 6774 | 25 | +40% melee haste (both hands), `6 + 3·CP` s; ALWAYS_HIT, keeps stealth | 9 / 12 / 15 / 18 / **21 s** |
| **Expose Armor** 8647 | 25 | −20% armor, `6·CP` s; exclusive with Sunder (spell_group 1013) | 6 … 30 s |
| **Deadly Throw** 48674 | 35 | thrown damage (RAP/14×1.9) + `(U(126,162) + 224·CP) × 1.05`; 50% snare 6 s; 30 yd; RANGED class (no dodge/parry) | avg 1,626 / 1,861 / 2,097 / 2,332 / **2,567** |
| Envenom 57993 (not default) | 35 | needs Deadly Poison (TargetAuraState 16): `(216 × doses + 0.09·AP·CP) × 1.05` Nature; consumes `min(stacks, CP)` doses (`[CODE] SE:516-561`) | 5 doses: 3,604 |

AC-specific details:
- **Eviscerate** adds the full `0.07 × AP × CP` (`[CODE] SE:564-577`); the 3.3.5a tooltip is a random 3–7% per CP.
- **Rupture**: `CalculateAmount` applies the caster's done bonuses (SftS, Serrated Blades SPELLMOD_DOT, Dirty Deeds) to
  the base part, then the script adds the AP part raw (`[CODE] SAE:553-566`, `SRo:551-590`), so the AP part is not
  scaled. Rupture is the only rogue DoT that can crit (`[CODE] SAE:1073-1104`, "since 3.3.3").
- **Envenom**: the AP part uses CP, not doses.

## 4. Stealth

Engine details (visibility pipeline, update cadence) are in `mechanics_v2.md` §1; the rogue numbers:

- **Stealth 1784** `[DBC]`: MOD_SHAPESHIFT form 30 + MOD_STEALTH **400** at level 80 (`4 + int(5 × 79) + 1`) +
  MOD_DECREASE_SPEED −30% (−15% with Camouflage 3/3; mechanic NONE so nothing removes it). Off the GCD, cost 0,
  cooldown category 38: 10 s → **4 s** (Camouflage), started when stealth ends (`ATTR0_COOLDOWN_ON_EVENT`).
  **Cannot be cast in combat** (`ATTR0_NOT_IN_COMBAT_ONLY_PEACEFUL`, `[CODE] S:5984-5985`; PvP combat ends 5 s after
  the last direct hostile action, DoT ticks do not refresh it), nor under Faerie Fire (CasterAuraStateNot 12).
  Can be cast during the 3 s duel countdown.
- **Speed**: run 7.0 × 0.85 = **5.95 yd/s** stealthed; with Sprint 7.0 × 1.7 × 0.85 = **10.1 yd/s** (only the
  largest MOD_INCREASE_SPEED and the strongest MOD_DECREASE_SPEED count, `mechanics_time_move_auras.md` §5.2).
- **Openers** need the Stealth form (`Stances 0x20000000`) and/or `ATTR0_ONLY_STEALTHED`: Ambush, Cheap Shot, Garrote,
  Sap (both), Premeditation (form only), checked only at cast start; Shadow Dance's MOD_IGNORE_SHAPESHIFT skips both
  (`[CODE] S:5919-5945`).
- **Detection formula** `[CODE] O:2069-2146` (observer O, rogue R; centre-to-centre distance d; O's combat reach 1.5):

  ```text
  if d < 1.5: detected                                  # any direction
  if R is outside O's front 180° (HasInArc(pi)): NOT detected
  det = 30 + (O.level - 1) * 5 + O.stealthDetect - R.stealth        # 30 + 395 = 425 at level 80
  range = min(det * 0.3 + 1.5, 30)                     # MAX_PLAYER_STEALTH_DETECT_RANGE (U.h:642)
  detected iff d <= range
  ```

  | Rogue | R.stealth | Range in front (level-80 observer) |
  |---|---|---|
  | Stealth, no talent | 400 | 9.0 yd |
  | **Stealth + Master of Deception 3/3 (default)** | **415** | **4.5 yd** (inside melee reach: the rogue reaches 5 yd behind or in front unseen until 4.5 yd) |
  | + Shadow Armor cloak enchant (alt., Lesser Stealth +5) | 420 | 3.0 yd |
  | observer = rogue with Heightened Senses 2/2 (mirror) | — | +1.8 yd |
  | Vanish 26888 active (+460, 10 s) | 875 | none beyond 1.5 yd |

  Duel opponents use this normal test (`Player::IsAlwaysDetectableFor` returns false for the duel opponent,
  `[CODE] P:11647-11663`). AoE spells ignore stealth when picking targets (`[CODE] U:10516-10519`).
- **What breaks it** (`mechanics_v2.md` §1.5 has the full table): (1) the rogue casts anything without
  `ATTR1_ALLOW_WHILE_STEALTHED` — item uses included (`[CODE] S:3755-3769`); keeps stealth: Sap, Premeditation,
  Sprint, Vanish, Shadowstep, Preparation, Cloak of Shadows, Slice and Dice, Distract; breaks it: every strike and
  finisher, the openers themselves, Shadow Dance, Evasion, Feint, Kick, Blind, Dismantle, Arcane Torrent, the PvP
  trinket; (2) the first white swing (MELEE_ATTACK aura interrupt, `[CODE] U:2760-2790`); (3) any hostile non-positive
  spell that lands on the rogue removes **all** MOD_STEALTH auras (`[CODE] S:3218-3219`; exempt: spells with
  `CU_DONT_BREAK_STEALTH`, e.g. Piercing Howl, Distract, Premeditation); (4) the 1-charge proc of 1784 on taken
  melee/ranged/spell/**periodic** events from a hostile actor (`[DBC] ProcFlags 0xA22A8`; `[CODE] SA:2260-2266`,
  `SM:1960, 1994-1996`).

## 5. Vanish (26889, rank 3)

- Category 39, 180 s → **120 s** (Elusiveness), off the GCD, cost 0, `ALLOW_WHILE_STEALTHED`, CasterAuraStateNot 12.
  **Not usable while stunned/feared/sapped/polymorphed** (no ALLOW_WHILE_* attribute) — trinket first.
- e0 → **26888** improved stealth: MOD_STEALTH 370 + 5/level above 62 = **460**, 10 s, ProcFlags 0 (damage does not
  break it), AuraInterruptFlags TALK|USE|MELEE_ATTACK|SPELL_ATTACK|0x10000 (no CAST flag) — the rogue's own
  attacks/hostile casts end it; Glyph of Vanish +30% speed on its e2.
- e1 → **18461 Vanish Purge** (server-side, `[SQL] spell_dbc`): script removes every ROOT- and SNARE-mechanic aura
  (except 38132) and the auras give 1 s ROOT/SNARE immunity (`[CODE] SRo:726-754`). Does not remove stuns, fears,
  silences, disarms, DoTs or bleeds.
- e2 **SANCTUARY** (`[CODE] SE:4203-4261`): `CombatStop` for the rogue (drops combat, stops everyone auto-attacking
  him, suppresses PvP combat); every enemy currently casting a unit-targeted spell **at the rogue** is interrupted;
  `m_lastSanctuaryTime = now`. Script `spell_rog_vanish` (`[CODE] SRo:756-790`): removes MOD_STALKED, casts Stealth
  1784 (clearing its cooldown) if not stealthed.
- **Spells in flight**: at impact every hostile **delayed** spell launched at or before the Vanish is silently dropped,
  and hostile non-delayed spells landing within 400 ms after it are dropped too (`[CODE] S:2670-2679`). No lasting
  immunity: later spells land (an AoE still hits and reveals).
- **Targeting**: the opponent cannot target or start attacking an undetected rogue (`_IsValidAttackTarget`,
  `[CODE] U:10516-10519`; the stealthed-in-combat exception does not apply because Sanctuary suppressed combat).
- **DoTs on the rogue**: a tick consumes Stealth 1784's charge but not 26888, so the rogue stays hidden for the 10 s;
  after 26888 expires he is visible if 1784 is gone.
- Duel use: Vanish → (combat drops after 5 s with no direct hostile action) → Sap is possible again (target must not be
  in combat, `[CODE] SI:1694-1695`); Vanish → Shadowstep/Premeditation → Cheap Shot/Ambush.

## 6. Shadowstep, Shadow Dance, Premeditation, Preparation

- **Shadowstep 36554**: 25 yd, cost 0 (Filthy Tricks), CD **20 s**, off the GCD, keeps stealth, NO_THREAT, usable while
  rooted (TELEPORT_UNITS has no root check; only CHARGE/JUMP/LEAP do, `[CODE] S:6395-6431, 6826-6843`), does not remove
  roots/snares. e0 → 36563 cast at the enemy: **teleport to TARGET_DEST_TARGET_BACK = 2 yd + target bounding radius
  directly behind the target** (first collision; `[CODE] S:1781-1810`), taking the target's orientation
  (`[CODE] SE:1281-1283`); 36563 also gives **+20% damage to the next ability** (SPELLMOD_DAMAGE on
  [0x6020206, 0x10a], 10 s, 1 charge) and +20% to the next Rupture/Garrote base (SPELLMOD_EFFECT1); 44373 −50% threat.
  e2: **+70% run speed for 3 s** (largest-increase rule).
- **Shadow Dance 51713**: 6 s (**8 s** glyph), 60 s CD, off the GCD; MOD_IGNORE_SHAPESHIFT for
  [0x80000780, 0x2020] = Sap, Garrote, Ambush, Cheap Shot, Premeditation, Pick Pocket, Disarm Trap → usable without
  stealth (`[CODE] S:5921-5945`). It is not a stealth (visible, in combat) and casting it **breaks** stealth.
  Not reset by Preparation.
- **Premeditation 14183**: +2 CP on the target, 20 s retain, 20 s CD, 30 yd, off the GCD, needs Stealth form or Shadow
  Dance, keeps stealth, `CU_DONT_BREAK_STEALTH` (§2).
- **Preparation 14185** (`[CODE] SRo:456-514`, flags `SM.h:57-63`): on the GCD, CD 8 min → **5 min** (Filthy Tricks);
  clears the cooldown of every known rogue spell with family [0] & 0x860 (**Vanish, Evasion, Sprint**) or [1] & 0x240
  (**Shadowstep, Cold Blood**); with Glyph of Preparation also **Kick**, **Dismantle**, Blade Flurry. Does not reset
  Cloak of Shadows, Blind, Kidney Shot, Gouge, Premeditation, Shadow Dance, Stealth, trinkets or Arcane Torrent.

## 7. Cheat Death (31230, 3/3)

Quoted from `[CODE] SRo:166-215` (`spell_rog_cheat_death`, bound to −31228 in `[SQL] spell_script_names`):

```cpp
void CalculateAmount(AuraEffect const*, int32& amount, bool&) { amount = -1; }   // unlimited absorb
void Absorb(AuraEffect*, DamageInfo& dmgInfo, uint32& absorbAmount)
{
    Player* target = GetTarget()->ToPlayer();
    if (dmgInfo.GetDamage() < target->GetHealth() || target->HasSpellCooldown(SPELL_ROGUE_CHEAT_DEATH_COOLDOWN) || !roll_chance_i(absorbChance))
        return;
    target->CastSpell(target, SPELL_ROGUE_CHEAT_DEATH_COOLDOWN, true);     // 31231
    target->CastSpell(target, SPELL_ROGUE_CHEATING_DEATH, true);           // 45182
    target->AddSpellCooldown(SPELL_ROGUE_CHEAT_DEATH_COOLDOWN, 0, MINUTE * IN_MILLISECONDS);
    uint32 health10 = target->CountPctFromMaxHealth(10);
    if (target->GetHealth() > health10)
        absorbAmount = dmgInfo.GetDamage() - target->GetHealth() + health10;
    else
        absorbAmount = dmgInfo.GetDamage();
}
```

- `absorbChance` = effect 0 = **100%** at 3/3 `[DBC]`. Internal cooldown 60 s (31231). Leaves the rogue at **10% max
  HP** (3,024 HP default) or absorbs everything if already below 10%.
- **It triggers in a duel.** Absorbs run in `CalcAbsorbResist` before `DealDamage`; the duel end is decided inside
  `DealDamage` (`damage >= health − 1`, `[CODE] U:1158-1172`) with the already-reduced damage, so the duel goes on.
  Edge case: a hit of exactly `health − 1` does not trigger Cheat Death but still ends the duel at 1 HP. Works for
  white hits, abilities, spells and DoT ticks.
- **45182 Cheating Death** (3 s): `Unit::processDummyAuras` (`[CODE] U:8783-8815`) multiplies every melee and spell
  taken-damage roll by `1 − min(4 × min(2.2·R%, 33%), 90%)` → **−90%** with ≥ ~964 resilience (default 1,402).
  Projectiles launched before the proc keep their launch-time numbers.

## 8. Defensive cooldowns

| Ability | Numbers | Rules |
|---|---|---|
| **Cloak of Shadows** 31224 | 5 s, CD 90 s → **60 s**, **on the GCD** (1 s), cost 0, keeps stealth | e1 → 35729 purge (`[CODE] SE:881-925`): removes harmful auras that are DmgClass MAGIC, or have a dispel type, or are generic DmgClass-NONE auras made only of periodic damage/trigger/dummy effects; positive/passive stay. **AC quirk:** the loop **returns** at the first bleed-mechanic aura (meant for Pounce), so with Deep Wounds/Rend on the rogue later auras survive. e0: MOD_ATTACKER_SPELL_HIT_CHANCE −90 for all magic schools: hit = 96 − 90 − 2 (Magic Resistance) + caster hit%, floor 1% (`[CODE] O:3534-3672`) — also hits the warrior's Charge Stun 7922 and Intercept 20253 (DmgClass MAGIC). Physical abilities, white hits, bleeds unaffected. Not usable while stunned/feared/confused. |
| **Evasion** 26669 | +50% dodge, −25% ranged hit taken, 15 s, CD 180 s, off the GCD | dodge added to the undiminished part; no dodge from behind, while casting or while CC-controlled; breaks stealth; reset by Preparation |
| **Sprint** 11305 | +70% run speed (+30% glyph alt.), 15 s, CD 180 s, off the GCD | MOD_INCREASE_SPEED (largest only; Tuskarr +8% and Shadowstep +70% do not add); slows still multiply; keeps stealth; reset by Preparation |
| Feint 48659 | −50% AoE damage 6 s, 20 energy, 10 s CD, GCD | threat part irrelevant |
| PvP trinket 42292 | 2 min (item category 1182), off the GCD, usable stunned/feared/confused | removes and 100 ms immunity to the IMMUNE_TO_MOVEMENT_IMPAIRMENT_AND_LOSS_CONTROL_MASK mechanics (`[CODE] SI:2444-2461, SD:1354-1370, S:7150-7160`); **not** silence, disarm, lockouts, DoTs; breaks stealth |

## 9. CC, interrupts and disarm

| Ability | Numbers (default) | Rules |
|---|---|---|
| **Cheap Shot** 1833 | 40 energy, 4 s stun, 2 CP | opener; NO_ACTIVE_DEFENSE (only misses); no facing/behind requirement; never breaks on damage; OPENING_STUN DR (own group) |
| **Kidney Shot** 8643 | 25 energy, 1 + CP s, 20 s CD | finisher; CONTROLLED_STUN DR (shared with Deep Freeze/Intercept) |
| **Gouge** 1776 | 45 energy, **5.5 s**, 10 s CD, 1 CP, (1 + 0.21·AP) × 1.05 ≈ 1,154 damage | target must **face the rogue** (`CU_REQ_TARGET_FACING_CASTER`, `[CODE] S:6097-6099`); can be dodged/parried/blocked; **breaks on any damage** except its own hit (TAKE_DAMAGE); stops the rogue's auto attack; no poisons; DISORIENT DR |
| **Sap** 51724 | **32** energy, **10 yd**, 60 s → **10 s** vs players | opener; target must be **out of combat** (`ATTR1_ONLY_PEACEFUL_TARGETS`, `[CODE] SI:1694-1695`); does not put the target in combat (NO_THREAT + SUPPRESS_TARGET_PROCS); NO_ACTIVE_DEFENSE; breaks on any damage incl. DoT ticks; one Sap at a time; DISORIENT DR (shared with Gouge and Polymorph) |
| **Blind** 2094 | **15** energy, **15 yd**, 10 s, CD **120 s**, on the GCD | MOD_CONFUSE + 60% slow; DmgClass RANGED (miss/resist/deflect only); breaks on any damage incl. the rogue's own DoTs; FEAR DR (shared with Intimidating Shout); removed by the PvP trinket |
| **Kick** 1766 | **15** energy (gloves), 10 s CD, off the GCD | interrupts a cast (cast time > 0) or channel with the INTERRUPT flag and PreventionType SILENCE, **locks that school 5 s** (`[CODE] SE:3921-3954`); melee table (miss, dodge/parry in front, block) |
| **Garrote** 48676 | 30 energy, 18 s bleed (6 × ≈611), 1 CP, opener, behind | triggers **Garrote – Silence 1330: 3 s** (SILENCE DR, not capped, not removed by the PvP trinket) |
| **Dismantle** 51722 | 25 energy, 10 s, 60 s CD, GCD | MOD_DISARM + OFFHAND + RANGED; DISARM DR; not removed by the trinket; useless vs a mage |
| **Arcane Torrent** 25046 | 2 s silence 8 yd, +15 energy, 2 min | SILENCE DR; interrupts through the silence aura |
| Deadly Throw / Waylay / Crippling | 50% 6 s / 50% + 20% swing time 8 s / 70% 10 s | snares, no DR (Crippling LIMITONLY 10 s cap) |

## 10. Dual wield and weapon abilities

- **White miss** `[CODE] U:14876-14924`: `5 + 19 (any off-hand weapon, both hands' white swings) − hit%` → **18.82%**
  default; yellow abilities do not get the +19 (5% − 5.18% → 0%). Behind a player: no dodge/parry/block.
- **Two swing timers** (MH 1.8 s, OH 1.4 s; /1.4 under Slice and Dice). When one hand swings the other is pushed to
  ≥ 200 ms (`[CODE] PU:196-222`, `mechanics_v2.md` §9.4).
- **Off-hand damage** = `(weapon + AP/14 × speed) × 0.5 × %done` (`[CODE] U:11742-11780`); OH crit uses its own sheet
  value (same 41.47%).
- **Which hand**: DmgClass MELEE with `ATTR3_REQUIRES_OFF_HAND_WEAPON` uses the off hand (`[CODE] S:628-647`): **Shiv
  (5940), Mutilate OH (48664), Fan of Knives OH (52874)**; everything else (Sinister Strike, Backstab, Ambush, Hemorrhage,
  Ghostly Strike, Eviscerate, Envenom, Gouge, Kick) uses the main hand; Deadly Throw/Throw use the ranged slot.
- **Weapon-ability pipeline** (`[CODE] SE:3528-3870`): fixed bonus × hand TOTAL_PCT; normalized weapon damage (dagger
  1.7); effects in index order (+fixed at the NORMALIZED index, then ×WEAPON_PERCENT, so Backstab = (W + 325) × 165%);
  rogue factors (Hemorrhage/Ghostly/FoK ×1.5 with a dagger; Mutilate ×1.2 vs poisoned); `MeleeDamageBonusDone`
  (Dirty Deeds +20% <35% HP, `U:10068-10079`; SPELLMOD_DAMAGE Opportunity/Shadowstep); `MeleeDamageBonusTaken`
  (+Hemorrhage flat before % taken); armor (9% ArP); crit ×2.06; resilience.

| Ability | Cost | Default average (before mitigation) | Notes |
|---|---|---|---|
| Backstab | 40 | (1,139.65 + 325) × 1.65 × 1.20 = **2,900** | behind + dagger; crit +30% (71.47%); Waylay 100% |
| Ambush | 40 | (1,139.65 + 346) × 2.75 × 1.20 = **4,903** | opener, behind + dagger; crit +50% (91.47%); 2 CP |
| Hemorrhage | 30 | 1,139.65 × 1.21 × 1.5 = **2,069** | any angle; debuff +75/hit, 10 charges, 15 s (AC ×1.5 dagger vs tooltip ×1.45) |
| Sinister Strike | 45 | 1,139.65 + 189 = **1,329** | any angle |
| Shiv | 34 | OH normalized ≈ **517**, cannot crit, never misses | applies the OH poison 100% |
| Fan of Knives | 50 | MH 1,238 + OH 481 (8 yd AoE) | reveals stealthed units in range |
| Gouge | 45 | ≈1,154 | §9 |

## 11. Poisons

- **Roll** `[CODE] P:7416-7600`: on every melee hit with that weapon that dealt damage (white swing, or a MELEE/RANGED
  ability without `ATTR0_CANCELS_AUTO_ATTACK_COMBAT`/`ATTR4_SUPPRESS_WEAPON_PROCS`; non-damaging hits like Cheap Shot,
  Kidney Shot, Garrote roll too, `[CODE] U:2133-2137, S:2968-2995`). Gouge, Sap and Blind never apply poisons; Deadly
  Throw uses the thrown slot (no poison). Only the weapon in the attack's slot rolls.
- **Chance**: enchant amount, or AC `spell_enchant_proc_data` PPM → `unhasted_delay_ms × PPM / 600`
  (`[CODE] U:10249-10261`; `GetAttackTime` is unhasted, `U.h:917-921`), then SPELLMOD_CHANCE_OF_SUCCESS; Shiv forces
  100% (`[CODE] P:7568-7571`). Haste (Slice and Dice) does not lower the per-hit chance → more procs per minute.

  | Poison | MH 1.8 s | OH 1.4 s |
  |---|---|---|
  | Instant IX (8.53 PPM) | **25.59%** | 19.90% |
  | Wound VII (21.43 PPM) | 64.29% | 50.00% |
  | Deadly IX / Crippling / Mind-numbing / Anesthetic II | 30% / 50% / 50% / 50% | same |

- **Hit roll**: the poison spell is cast triggered (with the item) and rolls MagicSpellHitResult: 96% + 6.48% hit →
  never misses a normal target; ~10% under Cloak of Shadows; Nature resistance (partial resists for non-binary Instant
  Poison; Wound Poison is binary). Poison crit = 20.30% spell crit, ×1.545.
- **Default values**: Instant Poison (350 + 0.10·AP) × 1.05 = **916.5** avg Nature; Crippling −70% for 10 s vs players.
- **Deadly Poison** (`[SQL] spell_bonus_data 57970 ap_dot 0.03`): per 3 s tick `(74 + 0.03·AP) × 1.05 × stacks`
  (242/stack, 1,212 at 5); each application +1 stack (max 5), refreshes 12 s, re-snapshots; both weapons feed one aura;
  at 5 stacks each further Deadly application casts the **other** weapon's non-Deadly poison with no roll
  (`[CODE] SRo:217-303`).
- **Mind-numbing**: HASTE_SPELLS −30 → `UNIT_MOD_CAST_SPEED × 1.30` (`[CODE] U:13087-13097`), i.e. casts take 30% longer
  (the hasted mage GCD is clamped to 1.0–1.5 s, so it can at most cancel GCD haste); spell_group 1096
  EXCLUSIVE_HIGHEST (Curse of Tongues, Slow).
- **Crippling**: MOD_DECREASE_SPEED −70% (strongest-slow rule), mechanic SNARE (Vanish purge, trinket and Cloak remove
  it), LIMITONLY → 10 s cap vs players, no DR (`[CODE] SM:210-212`).
- **Wound**: −50% healing 15 s (exclusive with Mortal Strike per `mechanics_v2.md` §9.5).

## 12. Talent procs and hidden modifiers (runtime)

| Talent | Runtime rule |
|---|---|
| Relentless Strikes | §3.1 |
| Ruthlessness | §2 (60%, FINISH phase, selection target) |
| Honor Among Thieves | §2 (own crits incl. poisons, 1/s) |
| Waylay | `[SQL] spell_proc −51692`: 100% on Backstab/Ambush hit → 51693: −50% speed, +20% target melee/ranged attack interval (MOD_MELEE_RANGED_HASTE −20), 8 s, SNARE mechanic; spell_group 1059 (attack-speed debuffs) |
| Hemorrhage debuff | MOD_DAMAGE_TAKEN +75 physical (TakenFlat, before % taken); 10 charges consumed by taken melee/ranged/spell hits from anyone (DBC ProcFlags 0x222A8, default proc entry because MOD_DAMAGE_TAKEN is a trigger aura `SM:1958`); also added to Rupture/Garrote ticks without using charges (`[CODE] U:8852-8861`) |
| Dirty Deeds | +20% vs targets below 35% HP for the abilities in [0x2682021E, 0x10F] (`U:10068-10079`) and Rupture/Garrote (`U:8360-8373`) |
| Cheat Death | §7 |
| Serrated Blades | 9% ArP (aura, added to rating ArP before the `(armor + 15,232.5)/3` cap, `[CODE] U:2229-2283`): warrior 15,950 armor → 51.15% → **49.64%**; Ice-Armor mage 5,392 → 26.1% → 24.4% |
| Master of Deception / Heightened Senses | §4 |
| Shadowstep buff | §6 |

## 13. Diminishing returns (AC `GetDiminishingReturnsGroupForSpell`, `[CODE] SM:107-292`; rogue block `SM:199-213`)

Levels 100% → 50% → 25% → immune; reset 15 s after the last aura of the group fades (`[CODE] U:11353-11391`);
player-vs-player duration cap 10 s for the listed groups (`[CODE] SM:324-401, U:11393-11413`).

| Spell | Group (rule) | Type | 10 s cap | Base → vs player |
|---|---|---|---|---|
| Gouge 1776 | DISORIENT (explicit flag 0x8) | player | yes | 5,500 |
| Sap 51724 | DISORIENT (mechanic SAPPED fallback) | player | yes | 60,000 → **10,000** |
| Blind 2094 | **FEAR** (explicit 0x1000000) | player | yes | 10,000 |
| Cheap Shot 1833 | OPENING_STUN (explicit 0x400; **not** shared with Kidney) | all | yes | 4,000 |
| Kidney Shot 8643 | CONTROLLED_STUN (mechanic stun, not triggered) | all | yes | 1,000 + 1,000·CP |
| Garrote – Silence 1330 | SILENCE | player | no | 3,000 |
| Arcane Torrent 25046 | SILENCE | player | no | 2,000 |
| Improved Kick 18425 (n/a) | SILENCE | player | no | 2,000 |
| Dismantle 51722 | DISARM | player | no | 10,000 |
| Crippling Poison 3409 | LIMITONLY (icon 163) | none | yes | 12,000 → **10,000 every time** |
| Deadly Throw, Waylay, Mind-numbing, Kick lockout | none | — | — | full |

In the duel: Sap → Gouge share DISORIENT; Cheap Shot → Kidney Shot do not share; Garrote → Arcane Torrent share
SILENCE. vs an Orc warrior, Hardiness (−15% stun duration) applies after DR to Cheap Shot/Kidney (`mechanics_v2.md`
§10.4).

## 14. Worked examples (default paperdoll vs the default opponents)

Mage: Ice Armor 5,392 armor (24.4% after 9% ArP), 1,421 resilience; warrior: 15,950 armor (49.6%), 1,386 resilience.
"Hit/crit" are final damage after armor (physical), crit ×2.06 (poisons ×1.545) and resilience; crit chance = sheet +
talent − resilience%.

| Attack | Raw avg | vs Mage hit / crit (crit %) | vs Warrior hit / crit (crit %) |
|---|---|---|---|
| White MH / OH | 1,179 / 459 | 623 / 860 (26.4) · 242 / 334 | 419 / 584 (26.8) · 163 / 227 |
| Backstab | 2,900 | 1,532 / 2,115 (56.4) | 1,031 / 1,437 (56.8) |
| Ambush | 4,903 | 2,590 / 3,575 (76.4) | 1,743 / 2,429 (76.8) |
| Hemorrhage | 2,069 | 1,093 / 1,508 | 735 / 1,025 |
| Eviscerate 5 CP | 4,957 | 2,619 / 3,614 | 1,762 / 2,456 |
| Deadly Throw 5 CP | 2,567 | 1,356 / 1,872 | 913 / 1,272 |
| Rupture 5 CP (per tick, ×8) | 492 | 344 / 474 | 347 / 484 |
| Garrote (per tick, ×6) | 611 | 427 | 431 |
| Instant Poison | 917 | 640 / 663 (5.2) | 647 / 676 (5.6) |
| Deadly Poison ×5 (per tick) | 1,212 | 847 | 856 |

Hemorrhage adds +75 per physical hit before the % multipliers (≈ +40–50 after mitigation). `rogue_spells.json`
`default_build_values` has the per-CP tables.

## 15. What the simulator must support (engine work list)

Already in the engine per the coordinator: continuous 10/s energy, dual wield (+19% white miss, OH ×0.5), PPM/flat
poison rolls, Kidney 1 + CP s, the stealth front-arc formula. Still needed for a faithful Sub rogue:

1. **Combo points**: per-target store, replace on target change, max 5, gain at finish phase, keep on a missed finisher,
   CP-scaled values (`PointsPerComboPoint`) and durations (`min + (max − min)·CP/5`).
2. **Finisher procs**: Relentless Strikes (20%·CP → 25 energy, on hit), Ruthlessness (60% +1 CP after the finisher),
   Honor Among Thieves (own ability/poison crit → +1 CP, 1 s ICD, not white/DoT).
3. **Stealth state**: 400 + 15 stealth value, 85% speed, 4 s cooldown started on break, no casting in combat (5 s PvP
   combat timer), break rules (non-ALLOW_WHILE_STEALTHED casts incl. trinket/racial, first white swing, hostile spell
   impact, any taken hit or DoT tick), detection range 4.5 yd front only, AoE ignores stealth. Duel countdown stealth.
4. **Openers/Shadow Dance**: stealth-form gating for Ambush/Cheap Shot/Garrote/Sap/Premeditation, Shadow Dance bypass,
   behind-target checks (Backstab/Ambush/Garrote), target-facing check (Gouge), main-hand dagger checks.
5. **Vanish**: 26888 (+460 stealth 10 s, not broken by damage/DoTs), root/snare purge + 1 s immunity, combat drop,
   interrupt of casts targeting the rogue, drop of in-flight projectiles launched before it (+400 ms window).
6. **Shadowstep**: teleport to 2 yd + bounding radius behind the target with its facing (usable rooted), 3 s +70% speed,
   next-ability +20% (one charge).
7. **Preparation** reset list; **Premeditation** retain/expiry; **Cheat Death** absorb-to-10% + 3 s −90% (resilience-
   scaled) with a 60 s ICD, triggering before the duel-end clamp.
8. **Cloak of Shadows**: purge rules incl. the bleed early-return quirk, −90% spell hit for 5 s (on the GCD).
9. **CC set**: Sap (out-of-combat target only, 10 s cap, breaks on damage), Gouge (5.5 s, breaks on damage, facing),
   Blind (15 yd, breaks on any damage incl. own DoTs, FEAR DR), Cheap Shot/Kidney (OPENING vs CONTROLLED stun), Garrote
   3 s silence, Kick 5 s school lockout, Arcane Torrent 2 s AoE silence, Dismantle.
10. **Weapon abilities**: the EffectWeaponDmg order (flat × TOTAL_PCT, then × weapon %), dagger normalization 1.7,
    Hemorrhage/FoK ×1.5 dagger factor, Opportunity/Shadowstep/Dirty Deeds multipliers, Hemorrhage flat debuff with 10
    charges (also on bleed ticks), Serrated Blades ArP, Waylay snare/attack-speed debuff.
11. **DoTs**: Rupture (snapshot; AP part unscaled; can crit) and Garrote (0.07 AP per tick; Opportunity), Deadly Poison
    stacking (5, shared aura, 5-stack cross-application), poison DoT ticks breaking Blind/Sap/stealth.
12. **Energy cost/refund**: Shiv speed-scaled cost (34), 75–100% refund on avoided abilities, talent cost reductions.
13. Optional: Slice and Dice haste, Expose Armor, Evasion (+50% dodge undiminished), Sprint, Feint, Fan of Knives,
    Deadly Throw (thrown slot), Berserking procs, Battlemaster's Rage use.

## Ambiguities and open questions

1. **Talent variant**: AJ 2010 "Dance" (MoD 3, HS 2, Imp Ambush 2) is the default; the WotLK-Classic variant (Initiative
   + Master of Subtlety) is an equally plausible S8 choice (med).
2. **Third major glyph**: Vigor (default) vs Sprint (vs kiting mage) vs Cloak of Shadows (vs warrior) — modelling choice.
3. **Eviscerate AP part**: AC fixed 7%·AP·CP vs tooltip/retail random 3–7% per CP (AC-first: 7%).
4. **Hemorrhage/Ghostly Strike dagger factor**: AC ×1.5 vs tooltip ×1.45/×1.44.
5. **Rupture AP part** not scaled by SftS/Serrated Blades/Dirty Deeds in AC (script order); retail likely scaled `[INFER]`.
6. **Envenom AP part** multiplied by CP instead of doses (AC); irrelevant in the default kit (no Deadly Poison).
7. **Cloak bleed early return** (AC quirk) — Deep Wounds/Rend on the rogue can stop the purge loop.
8. **Vanish in-flight drop** (AC `m_lastSanctuaryTime` rule, S:2670-2679) — matches the common retail understanding
   that Vanish dodges projectiles in flight `[INFER]`; DoT ticks during the 10 s do not reveal (26888 has no proc flags).
9. **Energy regen granularity**: AC continuous per update; retail server ticks not verified `[INFER]`.
10. **HAT from poison crits** (AC: yes via CAN_PROC_FROM_PROCS); retail behaviour not verified `[INFER]`.
11. **Berserking on both weapons** stacking as two separate auras (cast item differs) — med; excluded from the paperdoll.
12. **Sap energy rounding** 32 (AC truncation of 32.5) — retail may show 33 `[INFER]`.
13. **Grouped duelists see each other's stealth** in AC (`mechanics_v2.md` §1.1) — the sim should treat duelists as
    ungrouped.
14. **Arcane Torrent AoE leeway**: 8 yd + AC moving leeway (10.66 yd while running, `mechanics_v2.md` §11.3).
15. **Base HP 7,604** and the rogue dodge base 2.0957% are AC data (Blizzard-exactness med).
16. **Item rating requirements** (1300–2200) from ItemExtendedCost.dbc; the 277 weapons need 2200 personal rating.

## Sources

- 3.3.5a client DBCs (Spell, Talent, TalentTab, SkillLineAbility, SpellItemEnchantment, GemProperties, GlyphProperties,
  ItemSet, ItemExtendedCost, SpellDuration/Range/CastTimes/Radius), decoded with the AC `DBCStructure.h` layout.
- AzerothCore (HEAD 93927ec9477f): `scripts/Spells/spell_rogue.cpp`; `game/Spells/{Spell,SpellEffects,SpellInfo,SpellMgr}.cpp`,
  `Auras/{SpellAuras,SpellAuraEffects}.cpp`; `game/Entities/{Unit/Unit.cpp,Unit/StatSystem.cpp,Object/Object.cpp,Player/Player.cpp,Player/PlayerUpdates.cpp}`;
  `game/Globals/ObjectMgr.cpp`; world DB (`spell_proc`, `spell_bonus_data`, `spell_script_names`, `spell_custom_attr`,
  `spell_enchant_proc_data`, `spell_group(_stack_rules)`, `spell_linked_spell`, `spell_dbc`, `spell_ranks`,
  `player_class_stats`, `player_race_stats`, `item_template`, `npc_vendor`, `gt*_dbc`).
- Arena Junkies (web.archive.org): topic 162072 "[Rogue] Talents for rogues 3.3" (Stealthlink, 18 Aug 2010),
  topic 137099 "[Talents] Rogue BS+Hemo ShD template" (Mik._., 2 Apr 2010).
- https://www.warcrafttavern.com/wotlk/guides/pvp-subtlety-rogue-talents-builds-glyphs/ (WotLK Classic builds/glyphs);
  http://talentsflux.blogspot.com/2014/11/subtlety-rogue-335-pvp.html and
  http://wowbesttalentguides.blogspot.com/2014/03/Best-PVP-Subtlety-Rogue-talent-guide-wotlk-335.html (later 3.3.5
  guides: glyphs, poisons, 1.8/1.4 daggers).
- https://wotlkdb.com/?spell=ID, https://db.rising-gods.de/?spell=ID (3.3.5a tooltips) for cross-checks.
- `mechanics_v2.md` (same AC commit) for the engine-level stealth, CC, absorb and DR rules referenced above.
