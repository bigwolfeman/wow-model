# Arms Warrior (Human) — WoW 3.3.5a (build 12340), level 80, end of Season 8

Research notes for the RL_Duel simulator. Companion machine-readable files (kept locally, not published: see `README.md`):
`warrior_loadout.json` (race, talents, glyphs, gear, buffs, paperdoll) and `warrior_spells.json` (ability table,
procs, stances, DR, rage). Generic damage/hit/stat pipelines are in `mechanics_damage_stats.md`, class code paths in
`mechanics_classes.md`, timing/movement/aura/DR engine rules in `mechanics_time_move_auras.md`.

**Convention (coordinator rule): where AzerothCore (AC) behaviour differs from retail 3.3.5a, the AC behaviour is the
default and the retail reading is noted.**

**Confidence:** **high** = value read from the 3.3.5a client DBCs and matching AC code / two 3.3.5a databases;
**med** = one source or an inference; **low** = unverified or conflicting.

**Source keys**

| Key | Source |
|---|---|
| DBC | 3.3.5a client `Spell.dbc` (49,839 records, max id 80864), `Talent.dbc`, `SpellItemEnchantment.dbc`, `GemProperties.dbc`, `ItemSet.dbc`, `GlyphProperties.dbc`, `SpellDuration/Range/CastTimes.dbc`, `ItemExtendedCost.dbc`, decoded locally with the AC `DBCStructure.h` layouts (no client file is part of this repository) |
| WDB / RG / EVO | aowow 3.3.5a databases: `https://wotlkdb.com/?spell=ID`, `https://db.rising-gods.de/?spell=ID` / `?item=ID`, `https://wotlk.evowow.com/?item=ID` |
| WH-C | Wowhead WotLK Classic (`https://www.wowhead.com/wotlk/...`), used only for comparison |
| AC | AzerothCore checkout `azerothcore-wotlk` (paths below are relative to `src/server/` unless they start with `data/`) |
| Wiki | warcraft.wiki.gg patch-history pages |
| AJ | archived Arena Junkies posts (web.archive.org) |

---

## 0. Default loadout at a glance

| Item | Default |
|---|---|
| Race | Human (Every Man for Himself; sword/mace +3 expertise racials inactive with an axe) |
| Talents | **60/11/0 Poleaxe** — the S7–S8 "cookie cutter" arena/duel spec ([wotlkdb calc](https://wotlkdb.com/?talent#LcbIbfIt0frRzGuioGx0o:sVqzM0)) |
| Glyphs | Major: Mortal Strike, Hamstring, Rending. Minor: Bloodrage, Charge, Battle |
| Weapon | Wrathful Gladiator's Sunderer (51389, 2H axe, ilvl 277, 938–1407 @ 3.60) |
| Gear | Full Wrathful Gladiator's Plate Battlegear (5/5, ilvl 270) + Wrathful offset pieces, pure PvP, profession-free |
| Self-buffs | Battle Shout (+550 AP) **and** Commanding Shout (+2,255 HP) — AC allows both from one warrior; Battle Stance (+10% ArP) |
| Paperdoll (self-buffed, AC) | 38,976 HP · 5,537 AP · 35.16% crit · 5.18% hit · 4 expertise · ArP 14.29% (+10% stance) · 1,386 resilience (−14.70% crit taken, −32.34% crit damage, −29.40% player damage) · 15,950 armor (51.15%) · swing 3.27 s |
| Paperdoll (unbuffed, AC) | 36,721 HP · 4,987 AP (other stats as above) |

---

## A. Talent build

### A.1 Which build was standard

- **60/11/0 is the named S7/S8 "cookie cutter".** AJ Warrior FAQ "[Updated S7]" (Powerslave, 2009-12-07) links it
  as "Cookie cutter arena spec"; RedGage "60/11/0".
- **57/14/0** (Improved Hamstring 3/3 → Blood Craze 3/3) is its twin (AJ 57/14/0 page, legacy-wow, Warcraft Tavern for
  WotLK Classic).
- **Weapon spec at the end of S8 was Poleaxe (axe)**, including for Humans: AJ threads May–June 2010 ("axe by far",
  "Sword <<< Axe", "free expertise or not"). Mace Specialization was the S7 ArP-era option and the
  Human alternative.
- **Why 60/11/0 for the duel:** vs a kiting Frost Mage, Improved Hamstring 3/3 + Glyph of Hamstring (≈23.5% root per
  Hamstring) is worth more than Blood Craze. Confidence: high that these were the two standards, med on which one
  dominated at the very end of S8.

### A.2 Default build — every point (Arms 60 / Fury 11 / Prot 0 = 71)

Rank spell IDs and values are from Talent.dbc + Spell.dbc 3.3.5a; tooltip text is identical on WDB and WH-C.
"Kind" says how the simulator should implement it (static = bake at compile time; runtime = proc/aura logic).

| Tree | Tier | Talent | Rank | Spell (rank taken) | 3.3.5a effect at taken rank | Kind | 1v1 relevance (vs Frost Mage / mirror) |
|---|---|---|---|---|---|---|---|
| Arms | 1 | Deflection | 3/5 | 16464 | +3% parry | static | low — filler to open tier 2; nothing vs a mage |
| Arms | 1 | **Improved Rend** | 2/2 | 12658 | Rend bleed damage +20% (SPELLMOD_EFFECT1: base and weapon part) | static | high — Rend uptime feeds Taste for Blood |
| Arms | 2 | **Iron Will** | 3/3 | 12960 | duration of Stun and Charm effects on you −20% | runtime | med-high — Deep Freeze 5→4 s, Charge/Intercept in the mirror; none vs a v1 mage without stuns |
| Arms | 2 | **Tactical Mastery** | 3/3 | 12677 | keep up to 15 more rage on stance change (25 total with base Stance Mastery 12678) | runtime | med; zero if stances are not modelled |
| Arms | 3 | **Improved Overpower** | 2/2 | 12963 | Overpower crit chance +50% | static | high |
| Arms | 3 | **Impale** | 2/2 | 16494 | crit damage bonus of abilities +20% (SPELLMOD_CRIT_DAMAGE_BONUS) | static | high |
| Arms | 3 | **Deep Wounds** | 3/3 | 12867 → 12868 → bleed 12721 | melee crits: bleed for 48% of average main-hand damage over 6 s (requires Impale 2/2) | runtime | high |
| Arms | 4 | **Two-Handed Weapon Specialization** | 3/3 | 12712 | +6% damage with 2H melee weapons | static | high |
| Arms | 4 | **Taste for Blood** | 3/3 | 56638 → buff 60503 | each Rend tick: 100% chance to enable Overpower for 9 s (1 charge); ICD 6 s (AC 5.8 s) | runtime | very high — the main Overpower source vs a mage (mages rarely dodge) |
| Arms | 5 | **Poleaxe Specialization** | 5/5 | 12785 | +5% crit chance and +5% crit damage with axes/polearms | static | high |
| Arms | 5 | Sweeping Strikes | 1/1 | 12328 | next 5 melee attacks hit an extra target | ability | none in 1v1 (only vs a pet); prerequisite of Mortal Strike |
| Arms | 6 | Weapon Mastery | 2/2 | 20505 | your attacks are dodged 2% less; Disarm on you −50% duration | static | med (dodge vs both; disarm in the mirror) |
| Arms | 6 | **Improved Hamstring** | 3/3 | 23695 → root 23694 | Hamstring: 15% chance to root 5 s (random-root DR, no ICD in 3.x) | runtime | very high vs a kiting mage |
| Arms | 6 | **Trauma** | 2/2 | 46855 → 46857 | melee crits (white and specials, DBC ProcFlags 0x14): target +30% bleed damage taken for 60 s | runtime | high (Rend, Deep Wounds) |
| Arms | 7 | **Second Wind** | 2/2 | 29838 → 29842 | struck by a stun or root: +20 rage and +10% health over 10 s (4 rage + 2% every 2 s); DBC has CAN_PROC_FROM_PROCS, so triggered roots (Frostbite) count | runtime | very high vs Frost Nova / Frostbite / Deep Freeze |
| Arms | 7 | Mortal Strike | 1/1 | 12294 (rank 8 = 47486) | learns Mortal Strike | ability | core |
| Arms | 7 | Strength of Arms | 2/2 | 46866 | +4% total Strength and Stamina, +4 expertise | static | high |
| Arms | 8 | **Juggernaut** | 1/1 | 64976 → buff 65156 | Charge usable in combat; Charge CD +5 s; next MS/Slam within 10 s after Charge +25% crit (1 charge) | static + runtime | very high — gap closer every 20 s |
| Arms | 8 | Improved Mortal Strike | 3/3 | 35449 | MS damage +10%, cooldown −1 s (5 s) | static | high |
| Arms | 8 | **Unrelenting Assault** | 2/2 | 46860 → 64850 | Overpower CD −4 s (1 s), damage +20%, **GCD −0.5 s (1.0 s; DBC, not in tooltip)**; Overpower on a casting player: −50% magic damage and healing done for 6 s | static + runtime | very high vs a mage |
| Arms | 9 | **Sudden Death** | 3/3 | 29724 (rank ids 29723, 29725, 29724) → 52437 | melee hits: 9% chance to allow Execute at any HP (10 s, 1 charge); keep ≥10 rage after any Execute | runtime | med-high |
| Arms | 9 | Endless Rage | 1/1 | 29623 | +25% rage from damage dealt | static | high |
| Arms | 9 | **Blood Frenzy** | 2/2 | 29859 → 30070 | +10% melee attack speed; Rend and Deep Wounds make the target take +4% physical damage (lasts as long as the bleed) | static + runtime | high |
| Arms | 10 | Wrecking Crew | 5/5 | 56614 → 57522 | melee crits: +10% **physical** damage done for 12 s (Enrage; tooltip says "all damage") | runtime | high |
| Arms | 11 | Bladestorm | 1/1 | 46924 | 25 rage, 90 s CD, 7 Whirlwinds over 6 s, CC/snare immune, disarmable (3.3.3) | ability | med (breaks roots/snares) |
| Fury | 1 | **Armored to the Teeth** | 3/3 | 61222 | +3 AP per 108 armor (AP += armor/36) | static | high (+443 AP here) |
| Fury | 1 | Booming Voice | 2/2 | 12835 | shout duration and radius +50% | static | low (filler for Fury tier 3) |
| Fury | 1 | **Cruelty** | 5/5 | 12856 | +5% melee crit | static | high |
| Fury | 3 | Piercing Howl | 1/1 | 12323 | 10 rage: enemies in 10 yd −50% movement for 6 s (Daze; no DR) | ability | med-high (anti-kite; enables the Heroic Strike daze bonus) |

Tier gates (5 × (tier − 1) points) and prerequisites (Impale 2/2 → Deep Wounds, Sweeping Strikes → Mortal Strike →
Improved MS) are satisfied; Arms per tier 5/6/7/6/6/7/5/6/6/5/1.

**Skipped Arms talents:** Improved Heroic Strike 0/3, Deflection 2 of 5, **Improved Charge 0/2, Anger Management 0/1**,
Mace Specialization 0/5, Sword Specialization 0/5, Improved Slam 0/2. Improved Berserker Rage (Fury tier 6) is not
reachable with Bladestorm. Other flagged talents not in this build: Commanding Presence, Unbridled Wrath.

### A.3 Alternatives

| Variant | Change | Why |
|---|---|---|
| **60/11/0 duel-v1** ([calc](https://wotlkdb.com/?talent#LcrcdfIt0frRzGuioGx0o)) | Iron Will 3/3 → Improved Charge 2/2 (Charge 25 rage) + Anger Management 1/1 (+1 rage / 3 s) | **Recommended for v1 if the mage has no stuns and stances are not modelled** (the v1 plan listed both talents; the episode starts at 0 rage with a Charge opener). No paperdoll change. |
| 57/14/0 Blood Craze | Improved Hamstring 3/3 → Blood Craze 3/3 (16492: 6% health over 6 s after being crit) | co-standard per AJ |
| 57/14/0 duel (legacy-wow) | Sudden Death 3/3 → Blood Craze 3/3 | |
| Mace (Human) | Poleaxe 5/5 → Mace Specialization 5/5 (12704: ignore 15% armor) + Wrathful Gladiator's Crusher 51391 | uses the +3 expertise racial; −5% crit, −5% crit damage |

### A.4 3.x history notes (talents in the build)

Improved Rend: 2 ranks 10/20% since 3.0.3. Iron Will: live 3.3.5a 7/14/20% (3.0.2 notes said 10/20/30%). Deep Wounds:
16/32/48% over 6 s since 3.0.2, requires Impale; 3.1.0 no longer modified by %-damage-done effects. Taste for Blood:
3.1.0 made it 33/66/100% with a 6 s cooldown, 9 s window. Juggernaut: added 3.1.0 (+100% crit), 3.1.2 25%, 3.1.3 +5 s
Charge CD. Improved MS: live 3/6/10% and −0.33/−0.67/−1 s. Unrelenting Assault: 3.1.0 added +10/20% damage and the
casting-target debuff. Sudden Death: 3.0.3 changed to 3/6/9% on hit; 3.2.0 every Execute capped at 30 rage. Blood
Frenzy: 3.1.0 2/4%, 3.1.3 haste 5/10%. Wrecking Crew: 3.1.0 no stacking with Enrage effects. Bladestorm: 3.0.3
breaks snares/roots, 3.3.3 disarmable. Armored to the Teeth: 3.2.0 per 108 armor (was 180). Trauma: 3.3.3 debuff 60 s.
Sources: Wiki talent/patch pages, AJ FAQ, WDB.

---

## B. Glyphs

| Slot | Glyph | Item | Learn → aura spell | 3.3.5a effect | Note |
|---|---|---|---|---|---|
| Major | **Mortal Strike** | 43421 | 58389 → 58368 | MS damage +10% (multiplicative with Improved MS in AC: ×1.21) | default |
| Major | **Hamstring** | 43417 | 58404 → 58372 | Hamstring: 10% chance to root 5 s (58373, random-root DR) | default |
| Major | **Rending** | 43423 | 58399 → 58385 | Rend duration +6 s (21 s, 7 ticks → up to 4 Taste for Blood procs) | default |
| Minor | **Bloodrage** | 43396 | 58277 → 58096 | Bloodrage costs no health | default |
| Minor | **Charge** | 43397 | 58278 → 58097 | Charge range +5 yd (8–30 yd) | default |
| Minor | **Battle** | 43395 | 58276 → 58095 | Battle Shout +2 min | default (irrelevant inside a 120 s duel) |
| Major | Overpower | 43422 | 58400 → 58386 | 100% chance to enable Overpower (68051, 6 s) when your attack is parried | mirror match only (mages cannot parry) |
| Major | Bladestorm | 45790 | 63945 → 63324 | Bladestorm CD −15 s | arena alternative |
| Major | Sweeping Strikes | 43428 | 58394 → 58384 | Sweeping Strikes costs no rage | arena |
| Major | Execution | 43416 | 58405 → 58367 | Execute as if +10 rage | |
| Minor | Command | 49084 | 68163 → 68164 | Commanding Shout +2 min | |

No glyph exists in 3.3.5a for Intimidating Shout, Heroic Throw or Shattering Throw. Texts match WH-C. Sources: DBC
(GlyphProperties 483–509, 762–767, 851), WDB `?items=16.1`, AJ FAQ.

---

## C. Race, base stats and conversions (level 80)

### C.1 Human Warrior base attributes

| Quantity | Value | Conf. | Source |
|---|---|---|---|
| Strength / Agility / Stamina / Intellect / Spirit | 174 / 113 / 159 / 36 / 59 (Spirit ×1.03 → 60) | high | AC `data/.../player_class_stats.sql` (class 1, L80) + `player_race_stats.sql` (Human 0/0/0/0/0) |
| Base health / mana | 8,121 / 0 (rage, max 100) | high (AC) / med (Blizzard-exact) | `player_class_stats.BaseHP` |
| Naked HP | 8,121 + 20 + (159−20)×10 = 9,531 | high | `StatSystem.cpp:293-324` |
| Naked melee AP / ranged AP | 3×80 + 2×174 − 20 = 568 / 80 + 113 − 10 = 183 | high | `StatSystem.cpp:347-398` |
| Naked crit / dodge / parry | 3.1891 + 113×0.016 = 5.00% / 3.664 + 113×0.011826 = 5.00% / 5.00% | high | `gtChanceToMeleeCrit(Base)`, `Player.cpp:5270-5338`, `StatSystem.cpp:753-838` |

### C.2 Human racials

| Racial | Spell | Effect | Conf. |
|---|---|---|---|
| Sword Specialization | 20597 | +3 expertise with swords / 2H swords (inactive with the axe) | high (WH-C Mod Expertise 3) |
| Mace Specialization | 20864 | +3 expertise with maces / 2H maces | high |
| **Every Man for Himself** | 59752 | removes all movement-impairing and loss-of-control effects (100 ms immunity aura); 2 min, off-GCD; **category 1182 shared with the PvP trinket 42292** (using either puts both on 2 min) | high (DBC category 1182 / 120,000 ms; AC `Spell.cpp:7150`) |
| The Human Spirit / Diplomacy | 20598 / 20599 | +3% spirit / reputation | — |

### C.3 Stat conversion rules (warrior)

| Rule | Value | Source |
|---|---|---|
| Strength → melee AP | AP = 3·level + 2·Str − 20 + flat AP | `StatSystem.cpp:395-398` |
| Agility → ranged AP / crit / armor | RAP = level + Agi − 10; 0.016% crit per Agi (62.5 Agi = 1%); 2 armor per Agi | `StatSystem.cpp:370-373, 275`; gtChanceToMeleeCrit row 79 = 0.00016 |
| Agility → dodge | 0.016 × 0.85/1.15 = 0.011826% per Agi (84.56 Agi = 1%); base 3.664%; non-base agility is diminished (cap 88.129, k 0.956) | `Player.cpp:5287-5338`, `StatSystem.cpp:799-838` |
| Parry | 5% + parry% auras (Deflection) undiminished + rating diminished (cap 47.0035, k 0.956) | `StatSystem.cpp:753-797` |
| Stamina → health | first 20 Sta = 1 HP each, then 10 HP per Sta; HP = (8121 + base flat)×base% + flat + Sta bonus, ×total% | `StatSystem.cpp:293-324` |
| AP → weapon damage | white: + AP/14 × **unhasted** weapon speed; instant abilities: AP/14 × 3.3 (2H normalization) | `StatSystem.cpp:544-624`, `Unit.cpp:13239-13262` |
| Armor mitigation | DR = armor / (armor + 400 + 85·(L + 4.5·(L−59))) = armor / (armor + 15,232.5) for a level-80 attacker, cap 75% | `Unit.cpp:2229-2300` |
| Armor penetration | ignores ArP% × min(armor, (armor + 15,232.5)/3) | `Unit.cpp:2248-2281` |

### C.4 Combat ratings at level 80 (rating for 1%)

`rating per 1% = gtCombatRatings[cr*100 + 79] / gtOCTClassCombatRatingScalar[(class−1)*32 + cr + 1]`
(`Player.cpp:5357-5371`); warrior scalar is 1.0 except armor penetration 1.1.

| Rating | Per 1% | Notes |
|---|---|---|
| Melee hit | 32.79 | PvP hit cap 5% = 164 rating (no hit talents in the build) |
| Melee crit | 45.906 | |
| Melee haste | 32.79 | hybrids (Pal/DK/Sha/Dru) 25.22 |
| Expertise | 8.1975 rating per expertise point; 1 expertise = 0.25% dodge **and** parry reduction (integer expertise) | 32.79 rating per 1% |
| **Armor penetration** | 15.3953 / 1.1 = **13.996** (100% ≈ 1,400 rating hard cap) | 3.3.5a value |
| **Resilience** | **94.2712** per 1% crit-chance reduction | 3.2.0 raised it 15% (81.97 → 94.27) |
| Dodge / Parry | 45.2502 | diminished |
| Defense | 4.9185 per skill point | |

Source: AC `data/sql/base/db_world/gtcombatratings_dbc.sql`, `gtoctclasscombatratingscalar_dbc.sql`.

### C.5 Resilience (3.3.5a, after the 2010-01-20 hotfix)

With R% = rating / 94.2712: crit chance against you −R% (absolute); crit damage taken −min(2.2·R%, 33%) (3.0.3);
**all damage from players/pets −2·R%** (3.2.0 introduced 1·R%, the 2010-01-20 hotfix doubled it). AC applies the crit
reduction first, then the flat reduction (`Unit.cpp:14815-14869`, `Unit.h:1270-1283`). DoT/bleed ticks use the spell
rating, which has the same value. Sources: Wiki Resilience_Rating, engadget 2010-01-20 (Bornakk), AC. Conf.: high.

### C.6 Attack table: warrior → level-80 player

| Step | Rule (AC) |
|---|---|
| Miss | 5% − hit%; yellow and white identical for a 2H |
| Dodge | target dodge − 0.25%·expertise − 2% (Weapon Mastery); **players cannot dodge from behind** |
| Parry / block | nobody parries or blocks from behind; mages cannot parry or block |
| Casting / stunned target | **AC: cannot dodge, parry or block** (`Unit.cpp:3050-3101, 3456-3509`; AC rule, retail unclear) — so a casting mage cannot generate a dodge-Overpower |
| Glancing / crushing | never in PvP |
| Crit | sheet crit − target resilience%; white ×2 × 1.03 (meta) × 1.05 (Poleaxe) = **2.163**; abilities ×2 × (1 + 0.03 + 0.05) = 2.16 with the extra part × 1.2 (Impale) = **2.392** |
| Rolls | white: single roll; yellow: hit roll then separate crit roll (`Unit.cpp:2996-3172, 3341-3512`) |

---

## D. Gear (Season 8, pure PvP, profession-free)

### D.1 Slots

Stats parsed from AC `data/sql/base/db_world/item_template.sql`; every row also matches the wotlk.evowow.com
(3.3.5 aowow) tooltip. Socket bonuses, gems and enchants decoded from SpellItemEnchantment/GemProperties DBCs.
No SQL update touches these items. Costs from ItemExtendedCost.dbc via AC `npc_vendor`.

| Slot | Item | ilvl | Stats | Armor | Sockets → gems | Socket bonus | Enchant |
|---|---|---|---|---|---|---|---|
| Head | 51543 Wrathful Gladiator's Plate Helm | 270 | Str 155, Sta 257, crit 98, res 98 | 2189 | meta + red → Relentless Earthsiege Diamond, Fractured Cardinal Ruby | +8 crit (2787) | Arcanum of Triumph: +50 AP, +20 res |
| Neck | 51353 W.G. Pendant of Sundering | 264 | AP 181, Sta 136, ArP 60, res 60 | – | – | – | – |
| Shoulder | 51545 W.G. Plate Shoulders | 270 | Str 119, Sta 191, crit 77, res 85 | 2020 | yellow → Rigid King's Amber | +4 crit (3263) | Inscription of Triumph: +40 AP, +15 res |
| Back | 51356 W.G. Cloak of Victory | 264 | AP 181, Sta 136, hit 60, res 60 | 177 | – | – | Major Agility: +22 Agi |
| Chest | 51541 W.G. Plate Chestpiece | 270 | Str 155, Sta 257, crit 98, res 114 | 2694 | red + yellow → Fractured, Mystic King's Amber | +6 res (3600) | Exceptional Resilience: +20 res |
| Wrist | 51364 W.G. Bracers of Triumph | 264 | Str 90, Sta 136, crit 60, res 60 | 1155 | – | – | Greater Assault: +50 AP |
| Hands | 51542 W.G. Plate Gauntlets | 270 | Str 119, Sta 191, crit 77, res 85; equip 22778: Hamstring −3 rage | 1684 | blue → Puissant Dreadstone | +4 crit (3263) | Precision: +20 hit |
| Waist | 51362 W.G. Girdle of Triumph | 264 | Str 112, Sta 181, crit 72, res 80 | 1485 | blue + buckle prismatic → Puissant, Fractured | +4 Str (2927) | Eternal Belt Buckle (+1 socket) |
| Legs | 51544 W.G. Plate Legguards | 270 | Str 155, Sta 257, crit 98, res 114 | 2357 | red + blue → Fractured, Puissant | +6 Str (3357) | Icescale Leg Armor: +75 AP, +22 crit |
| Feet | 51363 W.G. Greaves of Triumph | 264 | Str 112, Sta 181, crit 72, res 80 | 1815 | yellow → Rigid | +4 res (2878) | Tuskarr's Vitality: +15 Sta, +8% run speed |
| Finger 1 | 51358 W.G. Band of Triumph (unique) | 264 | AP 181, Sta 136, crit 60, res 60 | – | – | – | – |
| Finger 2 | 42119 Relentless Gladiator's Band of Victory | 245 | AP 151, Sta 114, hit 50, res 50 | – | – | – | – |
| Trinket 1 | 42136 Battlemaster's Rage | 245 | AP 256; use 67596: +4,608 max HP 15 s, 3 min (Battlemaster category 1190) | – | – | – | – |
| Trinket 2 | 46086 Platinum Disks of Battle | 213 | res 95; use 64524: +752 AP 20 s, 2 min | – | – | – | – |
| Main hand | **51389 W.G. Sunderer** (2H axe) | 277 | AP 334, Sta 275, crit 106, res 122; **938–1407 @ 3.60** (325.7 dps) | – | red + blue → Fractured, Puissant | +12 AP (3356) | Berserking: 1 PPM, +400 AP / −5% armor 15 s |
| Ranged | 51412 W.G. Repeater (crossbow) | 277 | AP 115, Sta 86, crit 38, res 38; 731–1003 @ 3.00 | (AC +62.6, see D.6) | – | – | – |

All sockets colour-matched (all bonuses active); Relentless's 1 red + 1 yellow + 1 blue requirement is met.

### D.2 Gems

| Gem | Item | Effect (enchant id) |
|---|---|---|
| Relentless Earthsiege Diamond | 41398 | +21 Agi and 3% increased critical damage (3628; aura 39957) |
| Fractured Cardinal Ruby | 40117 | +20 ArP (3525) ×5 |
| Puissant Dreadstone | 40140 | +10 ArP, +15 Sta (3543) ×4 |
| Rigid King's Amber | 40125 | +20 hit (3528) ×2 |
| Mystic King's Amber | 40127 | +20 resilience (3530) ×1 |

### D.3 Set bonus — itemset 765 "Gladiator's Battlegear" (5/5)

All WotLK warrior gladiator seasons share itemset 765 in 3.3.5a (pieces mix). 2 pc: +100 resilience (56449) and
+50 AP (71850). 4 pc: Intercept cooldown −5 s (22738) and +150 AP (71858). Source: ItemSet.dbc, RG `?itemset=765`. Conf.: high.

### D.4 Gear totals (items + gems + socket bonuses + enchants + set; no base stats or talents)

| Str | Agi | Sta | AP | Crit | Hit | Haste | Expertise | ArP | Resilience | Armor (items) |
|---|---|---|---|---|---|---|---|---|---|---|
| 1,027 | 43 | 2,609 | 1,826 | 894 | 170 | 0 | 0 | 200 | 1,386 | 15,576 |

### D.5 Choices and alternatives

- **Trinkets.** No pure-PvP DPS trinket exists at ilvl 264 in 3.3.5a (no "Badge/Insignia" in WotLK). For a Human the
  S8 Medallion of the Alliance (51377, 153 res) is only a stat stick because its use shares category 1182 with Every Man
  for Himself, so the default takes two DPS-ish PvP trinkets: Battlemaster's Rage (34,100 honor) and Platinum Disks of
  Battle (25 Wintergrasp marks). Alternatives: Medallion (+153 res, −256 AP vs Battlemaster's Rage), Titan-Forged Rune
  of Determination 46082 (+190 AP, redundant PvP-trinket use). Real S8 Humans mostly used Deathbringer's Will (H)
  50363 + Death's Verdict (H) 47131 (PvE). Conf.: med (modelling choice).
- **Weapons (identical stats at 277):** Crusher 51391 (mace; Human +3 expertise), Claymore 51393 (sword), Halberd 51481.
  ilvl 264 (1800 rating): Decapitator 51388 / Bonegrinder 51390 / Greatsword 51392 / Pike 51480 — AP 324, Sta 243,
  crit 92, res 92, 848–1273 @ 3.6.
- **Ranged:** Recurve 51395 (bow) and Shotgun 51450 (gun) are identical to the Repeater; War Edge 51535 (thrown) is
  264 only. No ranged weapon is needed for Heroic/Shattering Throw.
- **Hit-neck variant:** Pendant of Victory 51357 (hit instead of ArP).
- **Gems:** Bold Cardinal Ruby 40111 (+20 Str), Sovereign Dreadstone 40129 (+10 Str/+15 Sta), Resplendent Ametrine 40145
  (+10 Str/+10 res), Chaotic Skyflare 41285 meta (+21 crit, 3% crit damage, needs 2 blue).
- **Enchant alternatives:** Arcanum of Torment (+50 AP/+20 crit), Greater Inscription of the Axe (+40 AP/+15 crit),
  Powerful Stats chest (+10 all), Earthen Leg Armor (+40 res/+28 Sta), Icewalker boots (+12 hit/+12 crit), Massacre
  (+110 AP) / Accuracy (+25 hit/+25 crit) weapon.
- **PvE items common in S8 lists (not default):** Shadowmourne 49623 (284; Str 223, Sta 198, crit 114, ArP 114,
  954–1592 @ 3.7), Deathbringer's Will H 50363 (ArP 167 + proc), Death's Verdict H 47131 (AP 288 + proc),
  Sharpened Twilight Scale H 54590, Ashen Band of Endless Might 52572.
- **Profession perks (optional, excluded):** BS sockets (bracers, gloves), JC Dragon's Eyes (+34), Enchanting rings
  (+40 AP each), Inscription Master's Inscription of the Axe (+120 AP/+15 crit), LW Fur Lining (+130 AP), Tailoring
  Swordguard Embroidery, Engineering gloves/belt/cloak tinkers, Mining Toughness (+60 Sta, unverified), Skinning Master
  of Anatomy (+40 crit, unverified).

### D.6 AC quirk: ranged-weapon bonus armor

The 277 bow/crossbow/gun have `ArmorDamageModifier = 62.6` in item_template; AC adds a positive value as bonus armor
(`Player.cpp:7039-7041`). The client tooltip shows no armor. Following the AC-first rule, the default paperdoll includes
it (armor 15,950 instead of 15,888, +2 AP from Armored to the Teeth). The client values are also in the JSON.

---

## Paperdoll (AC formulas, default loadout)

Talent inputs: Strength of Arms (+4% Str/Sta, +4 expertise), Cruelty + Poleaxe (+10% crit), Armored to the Teeth
(armor/36), Deflection (+3% parry), Two-Handed Weapon Spec (×1.06 weapon damage), Blood Frenzy (+10% attack speed),
Weapon Mastery (−2% dodged). Computed with `StatSystem.cpp` formulas.

| Stat | Unbuffed | Self-buffed (Battle + Commanding Shout, AC) | Note |
|---|---|---|---|
| Strength / Agility / Stamina | 1,249 / 156 / 2,878 | same | (174+1027)×1.04; 113+43; (159+2609)×1.04 |
| Health | **36,721** | **38,976** | Battle Shout only: 36,721; Commanding only: 38,976 |
| Attack power | **4,987** | **5,537** | 2,718 (level+Str) + 1,826 gear + 443 Armored to the Teeth (+550 shout) |
| Ranged AP | 2,052 | 2,602 | |
| Melee crit (Battle Stance) | **35.16%** | 35.16% | 3.19 base + 2.50 agi + 19.48 rating + 5 Cruelty + 5 Poleaxe; Berserker Stance 38.16% |
| Melee hit | 5.18% (170 rating) | same | capped at 5% vs players |
| Expertise | 4 (Strength of Arms) → −1% dodge/parry | same | + Weapon Mastery −2% dodge; Human racial unused (axe) |
| Armor penetration | 200 rating = 14.29% (24.29% in Battle Stance) | same | |
| Haste | 0 rating; Blood Frenzy +10% → swing 3.273 s | same | |
| Resilience | 1,386 → −14.70% crit taken, −32.34% crit damage, −29.40% player damage | same | |
| Armor | 15,950 (51.15% vs L80) | same | client: 15,888 (51.05%) |
| Dodge / Parry / Block | 5.53% / 8.00% / 0% | same | |
| Weapon damage (sheet, ×1.06) | 2,353.6–2,850.7 @ 3.60 (3.273 hasted) | 2,503.5–3,000.6 | normalized (3.3): 2,240.3–2,737.5 / 2,377.7–2,874.9 |

Not included: Wrecking Crew (+10%), Berserking (+400 AP), trinket uses (+752 AP / +4,608 HP). With 0 starting rage the
shouts cost 10 rage and a GCD each in combat unless the environment pre-applies them.

---

## E. Abilities (max rank at 80)

Full machine-readable data, DBC flags and sources: `warrior_spells.json`. All numbers below are DBC values (high
confidence) unless marked. Range is edge-to-edge (AC adds both combat reaches, 1.5 + 1.5 yd for two players).

### E.1 MVP abilities

| | Auto Attack 6603 | Charge 11578 (r3) | Mortal Strike 47486 (r8) | Rend 47465 (r10) | Hamstring 1715 | Overpower 7384 |
|---|---|---|---|---|---|---|
| Cost | – | 0 (generates 15 rage; 25 with Improved Charge 2/2) | 30 rage | 10 rage | 10 rage (7 with W.G. gloves) | 5 rage |
| Cooldown | swing 3.60 s base | 15 s (cat. 1219); **20 s with Juggernaut** | 6 s (cat. 971) → **5 s** Improved MS | – | – | 5 s (cat. 65) → **1 s** Unrelenting Assault |
| GCD | – | **none** (usable during GCD) | 1.5 s | 1.5 s | 1.5 s | 1.5 s → **1.0 s** (UA 2/2) |
| Range | melee 5 yd, 120° cone | **8–25 yd** (30 with Glyph of Charge) | 5 yd | 5 yd | 5 yd | 5 yd |
| Stance | any | **Battle** | any | Battle, Defensive | Battle, Berserker | **Battle** |
| Effect | (U(938,1407) + AP/14·3.6) × %mods | charge (DBC Speed 0 → AC 42 yd/s, effects at cast) + **stun 7922 1.5 s** | (U + AP/14·3.3 + 380) × %mods × 1.10 × 1.10; **−50% healing taken 10 s** | bleed 15 s, 5 ticks/3 s: (76 + 0.2·W) parts, see E.2 | **−50% speed 15 s (AC: 10 s vs players)** | (U + AP/14·3.3) × %mods × 1.20 |
| Avoidable | miss/dodge/parry/block | stun can't be dodged/parried (AC) | miss/dodge/parry, partial block | miss/dodge/parry | miss/dodge/parry/full block | **miss only** |
| Requirements | – | out of combat **unless Juggernaut**; not rooted; facing | weapon | weapon | weapon | target dodged (5 s window) **or Taste for Blood 60503 (9 s)** or Glyph of Overpower 68051 (6 s, after a parry) |
| Crit | 2.163× | – | 2.392×; +25% from Juggernaut buff | no crit | – | 2.392×; +50% (Improved OP) |
| Mechanic / DR | – | stun / **own "charge" DR (AC), no 10 s cap** | – | bleed / none | snare / limit-only (10 s cap) | – |

W = (weapon_min + weapon_max)/2 + AP/14 × unhasted speed. "%mods" = Two-Handed Weapon Spec ×1.06 and Wrecking Crew
×1.10 while enraged; target Blood Frenzy +4% physical taken.

### E.2 MVP mechanics in detail (AC)

- **Charge.** Rage via dummy 150 → energize 34846 (Improved Charge adds +100 internal). Juggernaut buff 65156 (+25%
  crit, next MS or Slam, 10 s, 1 charge) is cast when Charge lands (`scripts/Spells/spell_warrior.cpp:286-316`). AC CD
  with Glyph of Rapid Charge + Juggernaut: 15 × 0.93 + 5 = 18.95 s (base × pct + flat). Cannot be used while rooted;
  does not remove snares (Warbringer only). Stun DR: AC `DIMINISHING_CHARGE` (`Spells/SpellMgr.cpp:164-166`), not capped;
  patch 3.1.0 notes say "no longer has diminishing returns" (conflict, low).
- **Mortal Strike.** The flat +380 is also multiplied by the weapon %mods. Healing debuff does not stack with other
  healing-taken debuffs (AC `spell_group` 1061). Improved MS and the glyph multiply (SPELLMOD_DAMAGE is multiplicative
  in AC, `Entities/Player/Player.cpp:10074-10078`).
- **Rend (AC order, snapshot at apply/refresh).** Per tick = (76 × 1.20 [Improved Rend] × caster DoT %done (2H Spec 1.06,
  Wrecking Crew if active) + 0.2·W × 1.20) × 1.35 if the target is above 75% HP. The AC weapon part skips caster %done
  mods (`Spells/Auras/SpellAuraEffects.cpp:452-582`, `spell_warrior.cpp:563-602`). Each tick then × target %taken
  (Blood Frenzy +4%) × Trauma +30% → no armor, no crit, resilience. Refresh: duration reset, tick phase kept, amount
  recalculated. Glyph of Rending: 21 s, 7 ticks. The +35% exists only on ranks 9–10.
- **Hamstring.** Improved Hamstring 3/3: 15% chance (DBC ProcChance 15, AC spell_proc −12289 mask Hamstring, no ICD)
  to root 5 s (23694, mechanic root, **does not break on damage** — no aura-interrupt or proc flags). Glyph: independent
  10% (58373). Both in the random-root DR group (shared with Frostbite). Strongest snare wins (Frostbolt doesn't stack).
- **Overpower.** A dodge of any warrior melee attack gives 1 "combo point" on that target for 5 s; a missed Overpower
  keeps it. Taste for Blood / Glyph buffs bypass it. UA debuff 64850 (−50% magic damage done and healing done, 6 s) only
  if the target is a casting player (`spell_warrior.cpp:506-541`).
- **Deep Wounds (AC).** Any melee crit (DBC ProcFlags 0x11154, 100%, CAN_PROC_FROM_PROCS; AC HitMask crit): total =
  0.48 × average sheet main-hand damage (includes AP, 2H Spec, Wrecking Crew) × target taken mods at application
  (Trauma +30% via the bleed mechanic, Blood Frenzy +4%); 6 ticks, 1 s; **rolling**: new per-tick = new + old per-tick ×
  remaining/6. At each tick the target's physical %taken (Blood Frenzy) applies **again** (AC quirk), caster mods and
  Trauma do not (12721 has SPELL_ATTR6_IGNORE_CASTER_DAMAGE_MODIFIERS). Application is delayed 400 ms in AC (munching).
  (`spell_warrior.cpp:254-284, 1065-1093`, `Entities/Unit/Unit.cpp:15857-15875`.)
- **Taste for Blood.** 100% per Rend tick (DBC ProcFlags 0x40000 periodic); ICD 6 s (AC 5,800 ms,
  `data/.../spell_proc.sql:65`) → effectively every other 3 s tick: 3 procs per 15 s Rend, 4 per 21 s glyphed Rend.
  Buff 60503: 9 s, 1 charge, consumed by Overpower.

### E.3 Secondary abilities

| Ability | Spell | Rage | CD | GCD | Range | Stance | Effect | Mechanic / DR | Notes |
|---|---|---|---|---|---|---|---|---|---|
| Heroic Strike | 47450 r13 | 15 | – | **off** (next swing) | 5 | any | weapon + 495 (non-normalized) | – | AC: ×1.35 vs Dazed targets (tooltip: +173) |
| Slam | 47475 r8 (→50783) | 15 | – | 1.5 | 5 | any | weapon + 250; **1.5 s cast** (0.5 with Improved Slam, not taken) | – | suspends the swing timer; AC: can only miss |
| Execute | 47471 r9 (→20647) | 15 + ≤15 extra (30 max) | – | 1.5 | 5 | Battle, Berserker | 1456 + 0.2·AP + 38 per extra rage | – | target <20% or Sudden Death; keep ≥10 rage (SD 3/3) |
| Intercept | 20252 (→20253) | 10 | 30 s (**25 s** with 4 pc) | off | 8–25 | **Berserker** | charge + **3 s stun**, 1 + 0.12·AP dmg | stun / controlled stun | in combat OK; not while rooted |
| Pummel | 6552 | 10 | 10 s | off | 5 | **Berserker** | interrupt, 4 s school lockout | interrupt | shares cat. 88 with Shield Bash |
| Disarm | 676 | 15 | 60 s | 1.5 | 5 | **Defensive** | disarm 10 s | disarm DR (no cap) | mirror only |
| Intimidating Shout | 5246 (+20511) | 25 | 120 s | 1.5 | target ≤ 8 yd | any | main target cowers 8 s (stun-type aura, FEAR mechanic, **breaks on any damage**); others fear 8 s | fear | silence-type (blocked by silence) |
| Bladestorm | 46924 | 25 | 90 s (75 s glyph) | 1.5 | self 8 yd | any | 7 × normalized weapon damage over 6 s; immune to CC/snares; no other abilities | – | disarmable (3.3.3) |
| Berserker Rage | 18499 | 0 | 30 s | **1.5** | self | any | remove/immune fear, sap, incapacitate 10 s; extra rage from damage taken (AC ×3) | enrage | on the GCD in 3.3.5a |
| Bloodrage | 2687 | +20 now, +1/s 10 s | 60 s | off | self | any | costs 16% base HP (1,299; 0 with glyph) | enrage | AC: does not enter combat |
| Recklessness | 1719 | 0 | 300 s | 1.5 | self | **Berserker** | next 3 specials +100% crit, +20% damage taken, 12 s; fear immunity (DBC) | – | cat. 132: 12 s lockout of Retaliation/Shield Wall |
| Retaliation | 20230 | 0 | 300 s | 1.5 | self | **Battle** | 12 s / 20 counterattacks (front only) | – | mirror only |
| Spell Reflection | 23920 | 15 | 10 s | off | self | Battle, Def. | reflect next spell, 5 s | – | **needs a shield** (2H: unusable without a weapon swap) |
| Shattering Throw | 64382 (+64380) | 25 | 300 s | 1.5 + **1.5 s cast** | 30 | **Battle** | 12 + 0.5·AP; −20% armor 10 s; removes Ice Block / Divine Shield / HoP | – | 3.3.5a DBC lacks no-dodge flag (med) |
| Heroic Throw | 57755 | 0 | 60 s | 1.5 | 30 | any | 12 + 0.5·AP; can't be dodged/parried/blocked | – | no ranged weapon needed |
| Victory Rush | 34428 | 0 | – | 1.5 | 5 | Battle, Bers. | 0.45·AP | – | **unusable in duels** (needs an honor/XP kill) |
| Whirlwind | 1680 | 25 | 10 s | 1.5 | 8 | **Berserker** | normalized weapon damage, ≤4 targets | – | |
| Battle Shout | 47436 r9 | 10 | – | 1.5 | 30 | any | **+550 AP** at L80 (548 + 1/level), 2 min (3 min Booming Voice, +2 min glyph) | – | AC: stacks with own Commanding Shout |
| Commanding Shout | 47440 r3 | 10 | – | 1.5 | 30 | any | +2,255 max HP, 2 min | – | |
| Demoralizing Shout | 47437 r8 | 10 | – | 1.5 | 10 | any | −411 melee AP 30 s | – | irrelevant vs a caster |
| Piercing Howl (talent) | 12323 | 10 | – | 1.5 | 10 | any | −50% movement 6 s | snare, no DR | Daze for Heroic Strike |
| Thunder Clap | 47502 r9 | 20 | 6 s | 1.5 | 8 | Battle, Def. | 300 + 0.12·AP, −10% attack speed 30 s | – | |
| Sweeping Strikes | 12328 | 30 | 30 s | off | self | Battle, Bers. | 5 extra-target hits | – | only vs a pet |
| Cleave | 47520 r8 | 20 | – | off | 5 | any | weapon + 222, 2 targets | – | |
| Enraged Regeneration | 55694 (L75 trainer) | 15 | 180 s | 1.5 | self | any | 30% HP over 10 s; needs an Enrage (Bloodrage, Berserker Rage, Wrecking Crew) | – | consumes enrages |
| Intervene / Shield Wall / Shield Bash | 3411 / 871 / 72 | – | – | – | – | – | – | – | not usable (no party member / no shield) |

### E.4 Stances

| Stance | Spell / passive | Modifiers (DBC) | Only-here abilities |
|---|---|---|---|
| Battle | 2457 / 21156 | **+10% armor penetration**, −20% threat | Charge, Overpower, Retaliation, Shattering Throw |
| Defensive | 71 / 7376 | −10% damage taken, −5% damage done, +45% threat | Disarm, Intervene, Taunt, Revenge, Shield Wall |
| Berserker | 2458 / 7381 | **+3% crit, +5% damage taken**, −20% threat | Intercept, Pummel, Whirlwind, Recklessness |

Swap: instant, off-GCD, usable during the GCD, 1 s shared cooldown (category 47). Rage above 10 (Stance Mastery 12678)
+ 5 per Tactical Mastery rank (25 at 3/3) is **lost** on swap (`Spells/Auras/SpellAuraEffects.cpp:2185-2225`). Battle or
Defensive: Rend, Thunder Clap; Battle or Berserker: Execute, Hamstring, Victory Rush, Sweeping Strikes; any stance:
MS, Heroic Strike, Slam, Bladestorm, Berserker Rage, Bloodrage, shouts, Intimidating Shout, Heroic Throw. Patch 3.1.0:
Defensive damage-done penalty 10% → 5%, Berserker damage-taken 10% → 5%, Battle gained 10% ArP.

### E.5 Diminishing returns (AC `Spells/SpellMgr.cpp:107-401`, `Entities/Unit/Unit.cpp:11352-11491`)

100% → 50% → 25% → immune; resets 15 s after the last effect of the group ends; durations capped at 10 s player vs
player for stun/root/fear/etc. groups (not disarm, silence, charge).

| Group | Warrior effects |
|---|---|
| Controlled stun | Intercept 20253 (3 s) |
| Charge (own) | Charge Stun 7922 (1.5 s) |
| Fear | Intimidating Shout (5246, 20511) |
| Disarm | Disarm 676 |
| Random root | Improved Hamstring 23694, Glyph of Hamstring 58373 (5 s) |
| Limit only | Hamstring (15 s → 10 s vs players, no DR) |
| None | Piercing Howl, Thunder Clap slow, Demoralizing Shout, Shattering Throw armor, interrupts |

### E.6 Worked examples (self-buffed AP 5,537, averages before armor, crit and resilience)

| Attack | Average |
|---|---|
| White swing | 2,752 |
| Mortal Strike | 3,665 |
| Overpower | 3,152 |
| Heroic Strike / Slam | 3,277 / 3,017 |
| Execute (15 extra rage) | 3,133 (no 2H Spec in AC: 20647 has no weapon requirement) |
| Rend tick (target > 75%) | 972 (1,314 with Trauma + Blood Frenzy) |
| Deep Wounds (one crit) | 1,321 total over 6 s (1,857 with Trauma + Blood Frenzy, incl. the AC double Blood Frenzy) |
| Heroic / Shattering Throw | 2,947 |
| Bladestorm (per hit, ×7) | 2,626 |

---

## F. Rage mechanics (AC `Entities/Unit/Unit.cpp:15675-15706`)

`c(80) = 0.0091107836·80² + 3.225598133·80 + 4.2652911 + 13.27·(80−70) = 453.3` — matches the Blizzard value (Bornakk,
2009-05-29, engadget summary).

| Source | Amount | Conf. |
|---|---|---|
| White hit dealt | R = min(15·d/c, (7.5·d/c + f·s)/2), f = 3.5 normal / 7.0 crit, s = **unhasted** speed; AC computes f·s as `uint32(3.5 × speed)` = 12 (24 on crit) for 3.6; d = damage after mitigation + absorbed; ×1.25 Endless Rage | high |
| White swing dodged / parried / fully blocked | AC: rage as if it hit (would-be damage, normal-hit f); missed: 0 | low vs retail |
| Special attacks | no rage from damage dealt; Heroic Strike/Cleave replace the white swing (its rage is lost) | high |
| Damage taken | 2.5·d/c = d/181.3 (any damage incl. DoTs, absorbs); Berserker Rage: ×3 (AC; TC uses ×2) | high / low |
| Charge | 15 (25 with Improved Charge 2/2) | high |
| Bloodrage | +20 instantly, +1 per second for 10 s (+30 total) | high |
| Anger Management (not in default) | MOD_POWER_REGEN 17 per 5 s ≈ 1 rage per 3 s (AC: +6.8 tenths per 2 s tick, also out of combat) | high |
| Second Wind | +4 rage every 2 s for 10 s (20) when stunned/rooted | high |
| Improved Berserker Rage (not reachable) | +20 rage on Berserker Rage | high |
| Ability failure | AC charges only rand(0, cost/4) on miss/dodge/parry (75–100% refund); retail unverified | low |
| Decay | −1 rage/s out of combat (AC); duel counts as combat | med |
| Cap / storage | 100 rage, stored in tenths | high |

---

## Open questions / low-confidence items

1. **Charge stun DR:** AC own "charge" group (not capped); 3.1.0 patch notes say no DR. Default = AC.
2. **Charge movement speed / timing:** DBC Speed = 0 → AC uses 42 yd/s and applies stun + rage at cast; retail speed unknown.
3. **Hamstring 10 s PvP cap** is an AC/TC rule (DBC 15 s); no retail source found. Default = AC.
4. **Berserker Rage rage-from-damage multiplier:** AC ×3, TrinityCore ×2, tooltip silent.
5. **Rage from dodged/parried white swings** (AC: full) and **ability-fail refund** (AC: 75–100%) — retail values unknown.
6. **Shout exclusivity:** wiki says a warrior keeps only one of his shouts; AC/DBC allow both. Default = both (AC).
7. **Casting/stunned targets cannot dodge, parry or block** (AC rule). Affects dodge-Overpower vs a casting mage.
8. **Slam avoidance:** AC can only miss (forced hit on 50783); retail probably dodge/parry-able.
9. **Taste for Blood ICD** 6 s (tooltip) vs 5.8 s (AC) — equivalent with 3 s ticks.
10. **Deep Wounds AC quirks:** Blood Frenzy applied twice, Trauma once, 400 ms munching delay.
11. **Rend in AC:** weapon part gets no caster %done mods (2H Spec/Wrecking Crew) while the base part does.
12. **Intimidating Shout:** AC damage cap (~2,652) for the AoE fear part; main-target break on any damage is DBC (high).
13. **Bladestorm:** 7 hits (initial + 6) and the immunity set (mask 1733) are med confidence; disarm interplay in AC is ambiguous.
14. **Trinket choice:** no S8 pure-PvP DPS trinket; Battlemaster's Rage (245) + Platinum Disks (213) is a modelling choice; real Humans used PvE trinkets.
15. **Talent popularity:** 60/11/0 vs 57/14/0 at the very end of S8 (med); the duel-v1 variant (Improved Charge + Anger Management) fits a v1 without stuns/stances.
16. **Battle Shout 550** (level scaling 548 + 2) — the 3.3.5a tooltip at 80 should also show 550 (WH-C does); med-high.
17. **Base HP 8,121** is AC data; Blizzard-exactness med.
18. **AC ranged-weapon bonus armor (+62.6)** — emulator artifact; included per the AC-first rule.
19. **Shattering Throw** can be dodged/parried per 3.3.5a DBC (no no-active-defense attribute); WotLK Classic differs.
20. **Recklessness fear immunity** is a DBC effect absent from the tooltip (med).
21. **Spell Reflection needs a shield:** modelling a 1H+shield weapon swap is a design decision (not in the default kit).
22. **Second Wind** procs from triggered roots/stuns (DBC CAN_PROC_FROM_PROCS) — answers `mechanics_classes.md` A5; whether Frost Nova/Frostbite count also depends on their mechanic (root vs freeze), see the mage research.
23. **Item rating requirements** (1300–2200) are from ItemExtendedCost.dbc; the Relentless ring's requirement is low confidence.

## Sources

- 3.3.5a client DBCs (see source keys), decoded with AC `src/server/shared/DataStores/DBCStructure.h` layouts.
- https://wotlkdb.com/?spell=47486 (and every spell id above), https://db.rising-gods.de/?spell=7384, https://db.rising-gods.de/?itemset=765, https://wotlk.evowow.com/?item=51543 (and every item id above)
- https://www.wowhead.com/wotlk/spell=20864 (Mace Specialization), https://www.wowhead.com/wotlk/item-set=765
- https://warcraft.wiki.gg/wiki/Resilience_Rating, https://warcraft.wiki.gg/wiki/Battle_Shout, https://warcraft.wiki.gg/wiki/Berserker_Rage, https://warcraft.wiki.gg/wiki/Charge, Patch_3.0.2 / 3.1.0 / 3.2.0 pages
- https://www.engadget.com/2009-05-30-bornakk-clarifies-rage-generation-formulas.html, https://www.engadget.com/2010-01-20-pvp-resilience-changes.html
- AJ Warrior FAQ [Updated S7]: https://web.archive.org/web/20150909202543/http://www.arenajunkies.com/topic/113405-warrior-faqupdated-s7/
- AJ 57/14/0: https://web.archive.org/web/20100711120102/http://www.arenajunkies.com/talents/warrior/57_14_0/
- AJ axe vs sword/mace (2010): https://web.archive.org/web/20160103194839/http://www.arenajunkies.com/topic/146389-warrior-sword-spec-vs-axe-spec-theorycrafting/
- legacy-wow: https://legacy-wow.com/?p=16137
- AzerothCore: `scripts/Spells/spell_warrior.cpp`, `game/Spells/SpellMgr.cpp`, `game/Spells/Spell.cpp`, `game/Spells/SpellEffects.cpp`, `game/Spells/SpellInfo.cpp`, `game/Spells/SpellInfoCorrections.cpp`, `game/Spells/Auras/SpellAuraEffects.cpp`, `game/Entities/Unit/Unit.cpp` + `Unit.h`, `game/Entities/Unit/StatSystem.cpp`, `game/Entities/Player/Player.cpp` + `PlayerUpdates.cpp`, `game/Movement/MotionMaster.h`; `data/sql/base/db_world/` item_template, player_class_stats, player_race_stats, gtcombatratings_dbc, gtoctclasscombatratingscalar_dbc, gtchancetomeleecrit(base)_dbc, spell_proc, spell_group(_stack_rules), spell_bonus_data, spell_enchant_proc_data, npc_vendor.

---

## Race change: Orc / Undead + PvP medallion

*Added 2026-10-08.* The warrior becomes an **Orc**. Talents, glyphs and gear stay the same, except trinket 2, which is now the PvP medallion.

Machine-readable data (kept locally, not published):
- `warrior_loadout_orc.json`: same schema as `warrior_loadout.json`, plus `pvp_trinket` and `changes_vs_human`.
- `loadout_blocks_v2.json`: the ready-to-paste `loadout` block and the stat sheet it compiles to.

The Undead mage is covered at the end of `mage.md`. Values come from the 3.3.5a Spell.dbc, from AC world tables after replaying every SQL update (`sqlstate.py`), and from AC code. **[INFER]** marks inferred values.

### Orc base stats (warrior, level 80)

| | Str | Agi | Sta | Int | Spi | Base HP |
|---|---|---|---|---|---|---|
| Human | 174 | 113 | 159 | 36 | 59 (×1.03 = 60) | 8,121 |
| **Orc** | **177** | **110** | **160** | **33** | **61** | 8,121 |

- **Source:** `player_class_stats` (1,80) plus the `player_race_stats` Orc offsets +3/−3/+1/−3/+2. `ObjectMgr.cpp:4823-4833` adds the race offset to the class row.
- No SQL update touches either table, and Orcs have no %-stat racial.
- Conf.: high.

### Orc racials

| Racial | Spell | 3.3.5a effect (DBC) | How AC applies it | In the duel |
|---|---|---|---|---|
| **Hardiness** | 20573 | Stun duration on you −15%. Aura 232 MECHANIC_DURATION_MOD, MiscValue 12 (stun) | `WorldObject::ModSpellDuration` (`Object.cpp:3395-3456`) **sums** every aura-232 modifier on the target for the aura's mechanic, then calls `AddPct` (truncates to int). This runs after the 10 s PvP cap and after DR (`Spell.cpp:3264-3296`, `Unit.cpp:11393-11470`). It does not apply to positive auras or to auras with SPELL_ATTR7_NO_TARGET_DURATION_MOD. Iron Will 3/3 is also aura 232 on stun (−20), so the total is **−35% → ×0.65, not ×0.68**. | Deep Freeze 5 s → **3.25 s** (DR 1.625 / 0.813 s; Human with Iron Will: 4 / 2 / 1 s). Charge Stun 1.5 → 0.975 s. Intercept 3 → 1.95 s. Intimidating Shout's cower (20511, FEAR mechanic) and roots are unaffected. |
| **Axe Specialization** | 20574 | +5 expertise. Aura 240 MOD_EXPERTISE, EquippedItemClass 2, subclass mask 0x2003 (axe, 2H axe, fist) | `Player::UpdateExpertise` (`StatSystem.cpp:895-926`) adds weapon-dependent aura 240 when `Item::IsFitToSpellRequirements` (`Item.cpp:885-917`) passes. The Sunderer 51389 is class 2, subclass 1 (2H axe), so **it is active**. AC keeps expertise as a float: reduction = expertise / 4 % (`Player.cpp:5378-5386`). | Expertise 4 → **9**: target dodge and parry −2.25% (was −1%). With Weapon Mastery, the mage's dodge falls by 4.25% in total. Polearms, maces and swords would lose it. |
| **Blood Fury** (warrior version) | 20572 | +AP and +ranged AP for 15 s. 2 min cooldown, category 0, no GCD | `SpellEffectInfo::CalcValue` (`SpellInfo.cpp:409-448`): 5 + int((80 − 1) × 4.0) + 1 = **+322 AP** at 80. It is flat AP and stacks with Battle Shout. It does not reset the swing timer (Ex2 DO_NOT_RESET_COMBAT_TIMERS) and cannot be used while stunned. | **No healing reduction in 3.3.5a.** Spell 23230 (MOD_HEALING_PCT −50) is still in the DBC, but nothing applies it: no trigger effect, linked spell or script. Patch 3.0.2 removed it. With Blood Fury the sheet shows AP 5,864 and white damage 2,592.6–3,089.8. |
| Command | 21563 | Pet damage +5%. The warrior copy has aura type 0 | — | none |

- **Removed Human racials:** Every Man for Himself (the PvP-trinket effect), Sword/Mace Specialization (already inactive with an axe), The Human Spirit, Diplomacy.
- **Patch history** (warcraft.wiki.gg):
  - Hardiness: stun resist became −15% stun duration in 3.0.2.
  - Axe Specialization: extended to fist weapons in 3.2.0.
  - Blood Fury: lost the healing debuff in 3.0.2 and the GCD in 3.0.3.
- **Sim mapping:** ABI 5 adds `ClassDef.stun_dur_mult`, applied after the PvP cap and before DR (`src/combat.cpp:746-748`). Use 0.65 for Hardiness + Iron Will, or 0.85 for Hardiness alone. The different order changes results by at most 1 ms (at DR level 3).

### PvP trinket: Medallion of the Horde (51378)

**Name.** No "Wrathful Gladiator's Medallion" exists in 3.3.5a. The S8 PvP trinket is the plain **Medallion of the Horde**:
- ilvl 264, BoP, unique, Horde races only (AllowableRace 690).
- **+153 resilience.**
- Costs 68,200 honor from Doris Volanthius in Orgrimmar (ItemExtendedCost 2965, no rating requirement).
- The Alliance twin is 51377.

**On use: PvP Trinket 42292.**
- Item cooldown 120 s, **category 1182**, category cooldown 120 s.
- No GCD. Usable while stunned, feared or confused.
- It is a 100 ms immunity that removes charm, disorient, fear, root, sleep, snare, stun, freeze, knockout, polymorph, banish, shackle, turn, horror, daze and sap (AC mask: `SharedDefines.h:1353-1370`, `SpellInfo.cpp:2444-2459`).
- It does **not** remove silence, disarm, bleeds or the Mortal Strike debuff.
- 42292 is linked to 72752, which puts Will of the Forsaken on a 45 s cooldown.

**Which trinket it replaces: Platinum Disks of Battle 46086 (ilvl 213).**
- An Orc has no Every Man for Himself, so the CC break has to come from a trinket.
- The Disks are the weaker item: the lowest item level, a passive (95 resilience) that the Medallion's 153 already covers, and a +752 AP / 20 s burst the sim does not model.
- **Stat change: resilience +58 (1,386 → 1,444); AP unchanged.** Battlemaster's Rage (+256 AP, +4,608 HP on use) stays.
- Alternatives:
  - Keep the Disks and drop Battlemaster's Rage: AP 5,286, resilience 1,539.
  - Use Titan-Forged Rune of Determination 46082 instead of the Medallion: +190 AP, −153 resilience, same on-use effect.
- The swap itself is a modelling choice [INFER].

### Paperdoll, Orc (AC formulas, both shouts, Battle Stance)

| Stat | Human | **Orc** | Δ |
|---|---|---|---|
| Str / Agi / Sta / Int / Spi | 1,249 / 156 / 2,878 / 36 / 60 | 1,252 / 153 / 2,879 / 33 / 61 | +3 / −3 / +1 / −3 / +1 |
| Health (unbuffed) | 38,976 (36,721) | **38,986** (36,731) | +10 |
| Rage | max 100, starts at 0 | same | — |
| Attack power (unbuffed) | 5,537 (4,987) | **5,542** (4,992) | +5: +6 from Str, −1 from Armored to the Teeth |
| Ranged AP | 2,602 | 2,599 | −3 |
| Melee crit | 35.16% | **35.11%** | −0.05 (Agi) |
| Melee hit | 5.18% | 5.18% | — |
| Expertise | 4 (−1.00% dodge/parry) | **9 (−2.25%)** | +5 (Axe Specialization) |
| Armor penetration | 14.29% (24.29% in Battle Stance) | same | — |
| Haste | 0 rating; Blood Frenzy +10%, swing 3.273 s | same | — |
| Resilience | 1,386: −14.70% crit chance, −32.34% crit damage, −29.40% damage | **1,444**: −15.32%, −33.00% (cap), −30.64% | +58 |
| Armor | 15,950 (51.15%) | **15,944** (51.14%) | −6 |
| Dodge / Parry | 5.53% / 8.00% | **5.49%** / 8.00% | −0.04 |
| Weapon, sheet (×1.06) | 2,503.5–3,000.6 | 2,504.9–3,002.0 | +1.4 |
| Weapon, normalized 3.3 | 2,377.7–2,874.9 | 2,379.0–2,876.1 | +1.3 |
| Spell crit / mp5 | n/a (stats.py gives 0) | n/a | — |

Other sheets for the Orc:
- Battle Shout only: 36,731 HP, 5,542 AP.
- Commanding Shout only: 38,986 HP, 4,992 AP.
- Client view (without AC's +62.6 ranged-weapon armor): armor 15,882, AP 4,991 unbuffed and 5,541 with Battle Shout.

### Loadout block and regression values

Changes to `warrior_arms.json` → `loadout`:
- `race`: `"orc"`.
- `base`: `{hp 8121, mana 0, str 177, agi 110, sta 160, int 33, spi 61}`.
- `items[0].stats.resilience_rating`: 1444.
- `expertise_points`: 9.

The ready-to-paste block is in `loadout_blocks_v2.json`. Both `stats.py` and the real `compile_ruleset` (run in memory with this block) produce:
- max_hp **38986**, attack_power **5542**, melee_crit **35.1117**, melee_hit 5.1845, expertise_pct **2.25**, armor_pen_pct 24.2901
- resilience **1444**, armor **15944**, dodge **5.4936**, parry 8.0, melee_crit_mult 2.163, dodge_red_pct 2.0

Update `test_warrior_sheet_matches_researched_paperdoll` to these numbers. `test_mechanics_real.py` reads the manifest and needs no change.

### Sources (race change)

- 3.3.5a `Spell.dbc` 20572, 20573, 20574, 21563, 23230, 12960, 42292, 72752, 72757, 44572, 7922, 20253, 20511; `SkillLineAbility.dbc` skill 125; `ItemExtendedCost.dbc` 2965 (decoded with scratch `loadout_agent/spellq.py`, `skillq.py`, `extcost.py`).
- AC world DB after all updates (`tools/sqlstate.py`):
  - `player_class_stats`, `player_race_stats`, `item_template` 51378 / 51377 / 46086 / 42136, `npc_vendor`.
  - `spell_linked_spell`: 42292 and 59752 → 72752; 7744 → 72757.
  - `spell_script_names`: 72752 and 72757 → `spell_pvp_trinket_wotf_shared_cd`.
  - No `spell_proc`, `spell_group` or `spell_custom_attr` row exists for the racials.
- AC code (`src/server/`): `game/Entities/Object/Object.cpp:3395-3456`, `game/Spells/Spell.cpp:3264-3296, 7137-7280`, `game/Entities/Unit/Unit.cpp:11393-11470`, `game/Entities/Unit/StatSystem.cpp:895-926`, `game/Entities/Item/Item.cpp:885-917`, `game/Entities/Player/Player.cpp:5378-5386, 11097-11278`, `game/Spells/SpellInfo.cpp:409-448, 2444-2459`, `game/Spells/SpellInfoCorrections.cpp:5215-5223`, `game/Globals/ObjectMgr.cpp:4755-4850`, `scripts/Spells/spell_generic.cpp:2043-2108`, `shared/SharedDefines.h:1353-1370`, `common/Utilities/Util.h:52-61`.
- Patch histories: https://warcraft.wiki.gg/wiki/Hardiness, https://warcraft.wiki.gg/wiki/Axe_Specialization, https://warcraft.wiki.gg/wiki/Blood_Fury, https://warcraft.wiki.gg/wiki/Will_of_the_Forsaken. Item page: https://wotlkdb.com/?item=51378.
- Scratch scripts (outside the repo, `loadout_agent/`): `gear_totals_v2.py`, `paperdoll_warrior_v2.py` (`lead/paperdoll2.py` with race inputs; it reproduces every published Human value), `blocks_v2.py`, `compile_check_v2.py`, `build_research_v2.py`.
