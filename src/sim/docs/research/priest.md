# Discipline Priest, WoW 3.3.5a (build 12340): research for the arena simulator

The target is a level-80 **Blood Elf** Discipline priest at the end of Arena Season 8 (Wrathful Gladiator, ICC era), for 2v2 against every kit and a 3v3 Rogue/Mage/Priest mirror. Numbers were read from 3.3.5a game data and the AzerothCore server; every value carries a confidence tag and a source. Companion files (the two JSON files are kept locally, not published: see `README.md`):
- `priest_spells.json`: 138 spells, auras, talents, glyphs, racials, item spells and arena rules. Each has the decoded DBC row, AzerothCore rows, the default build's spell modifiers, default-build values and notes.
- `priest_loadout.json`: race, talents, glyphs, gear, buffs, paperdoll and race alternatives.
- `healer_counters.md`: Spellsteal, Wound Poison and the warrior's anti-healer tools.

**Change on 2026-10-09.** The race is Blood Elf (Arcane Torrent, mana version), replacing an earlier Undead plan. Nothing in this file relies on Will of the Forsaken; the priest's fear answers are Fear Ward and the PvP trinket.

**Confidence legend.**
- **high**: read from 3.3.5a client data (DBC) or AzerothCore code/DB.
- **med**: an AzerothCore approximation of a hidden retail value, or a 2010 community consensus.
- **low**: a single source, or unverified.

## 0. TL;DR

| Topic | Choice | Conf. |
|---|---|---|
| Race | **Blood Elf**: Arcane Torrent 28730 (8 yd AoE silence 2 s, +6% max mana, 2 min, off the GCD, no shared cooldown with the trinket), Magic Resistance (−2% spell hit taken). 2010 opinion favoured it ("Disc= Belf"; WoW Insider rated it 10/10 for disc) | high |
| Talents | **54/17/0 "offensive"**: the split of 45–46% of RMP priests in May and Sep 2010 and the most common 2v2 split. Armory string `5033003130220512331013231151 2040510300200…`, decoded and validated against Talent.dbc. No Twin Disciplines and no Improved Flash Heal, as in every 2010 PvP build | high (split), med (flex points) |
| Glyphs | Major: **Penance, Pain Suppression, Smite**. Minor: **Fortitude, Shadowfiend, Levitate**. Alternatives for the third major: PW:S, Inner Fire | high / med |
| Gear | Full Wrathful **Mooncloth** set + haste off-pieces (Alacrity / Subjugation), Ascendancy neck + Relentless hit ring + Ashen Verdict ring (6.14% hit), Blade of Alacrity + **Compendium** (the model's Endgame is the crit variant), Wand of Alacrity, Medallion of the Horde + Battlemaster's Ruination, Insightful Earthsiege meta | high (items), med (exact choices) |
| Paperdoll (Inner Fire + Fortitude) | 28,670 HP, 22,393 mana, **3,351 SP**, 15.76% Holy crit (11.76% Shadow), 539 haste = 23.42% with Enlightenment (GCD 1.215 s), 6.14% hit, 1,352 resilience (−14.34% crit taken, −31.55% crit damage, −28.68% damage taken), 5,884 armor; regen 80.7 mana/s outside and 40.3 inside the five-second rule | high |
| Key amounts | PW:S **7,502** absorb (6,752 in arena); Flash Heal 4,938 avg (4,444 arena); Penance 3 × 3,511 (3 × 3,160 arena); Renew 5 × 1,600; Divine Aegis 30% of every crit heal (cap 10,000) | high |
| Arena rules | A **flat −10% healing** debuff (74410, also on PW:S) since 3.3.2, never growing. A 45 min time limit (both teams −16 rating). Drinks are delayed in arenas. The growing dampening in the plan is a deliberate deviation | high |
| Engine | New: friendly targets and 6 units, real heals with SP/crits and done/taken modifiers, HoT snapshots, Weakened Soul, a Penance channel on either side, the random dispel roll, Spellsteal, Divine Aegis / Grace / Rapture / Borrowed Time procs, SW:D backlash, Mana Burn, the arena −10%. See §13 | high |

## 1. Sources and method

1. **3.3.5a client DBCs** (the authority for every base value, cast time, cooldown, mana %, range, radius, duration, mechanic, dispel type, proc flag and DBC coefficient).
   - Files: `Spell.dbc`, `SpellRange`, `SpellDuration`, `SpellCastTimes`, `SpellRadius`, `Talent`, `TalentTab`, `GlyphProperties`, `ItemSet`, `SpellItemEnchantment`, `SpellItemEnchantmentCondition`, `GemProperties`, `SkillLineAbility`.
   - Decoded with AzerothCore's `DBCStructure.h` / `DBCfmt.h` layouts. No DBC file is stored in the repo; only derived numbers.
2. **AzerothCore** (`azerothcore-wotlk`, HEAD 93927ec9477f, read only): the 3.3.5a server rules.
   - World DB, effective rows after all SQL updates: `spell_proc`, `spell_bonus_data`, `spell_script_names`, `spell_group(_stack_rules)`, `spell_ranks`, `spell_area`, `spell_custom_attr`, `spell_enchant_proc_data`, `player_class_stats`, `player_race_stats`, `item_template`.
   - Code: `scripts/Spells/spell_priest.cpp`, `spell_generic.cpp`, `spell_paladin.cpp`, and `game/` `Spells/{Spell,SpellEffects,SpellInfo,SpellMgr,SpellInfoCorrections}.cpp`, `Spells/Auras/{SpellAuras,SpellAuraEffects}.cpp`, `Entities/{Unit/Unit,Unit/StatSystem,Player/Player}.cpp`, `Battlegrounds/{Battleground,Arena}.cpp`.
   - Where AzerothCore and the 2010 game differ, the document says which one the numbers follow (AzerothCore by default) and lists the difference in §12.
3. **2010-era community sources**, via a research sub-agent and the Wayback Machine: ArenaJunkies priest threads and talent pages, the AJ rankings (ladder composition, race counts), armory talent-calculator URLs captured by the Wayback Machine (no 2010 Armory profile of a named top priest survives), MMO-Champion threads and blue posts, WoW Insider columns, wotlkdb tooltips.
   - Talent strings from those sources were decoded against `Talent.dbc` (71 points, tier and prerequisite rules checked by `decode_talents.py` and `build_priest_loadout.py`).
   - No WotLK Classic (3.4.x) material was used.
4. **Scripts** (scratch, not in the repo): `priest_scripts/` decode the DBCs (`dbc.py`, `dump.py`, `compact.py`), apply the build's spell modifiers (`pmods.py`, AzerothCore `IsAffectedBySpellMod` + `ApplySpellMod` rules), compute the paperdoll (`paperdoll_priest.py`) and write the JSON files (`build_priest_spells.py`, `build_priest_loadout.py`).

**Tags.**
- **Confidence:**
  - **high**: read from 3.3.5a DBC or AzerothCore code/DB.
  - **med**: an AzerothCore approximation, or a 2010 community consensus.
  - **low**: a single source, or unverified.
- **[INFER]**: my reading of the code, not tested on a running server.
- **Code references:**
  - `[CODE] path:line` points into AzerothCore `src/server/`.
  - `[SQL]` is a world-DB table; `[DBC]` is the client data.

## 2. Race and level-80 base stats (Blood Elf)

**Decision.** The default priest is a **Blood Elf** (user decision, 2026-10-09; it replaces an earlier Undead plan). The 2010 race picks are in §2.3.

### 2.1 Base stats

| Stat | Priest class base (L80) | Blood Elf offset | Blood Elf priest | Source |
|---|---|---|---|---|
| Strength | 43 | −3 | 40 | `[SQL] player_class_stats (5,80)`, `player_race_stats (10)` |
| Agility | 51 | +2 | 53 | same |
| Stamina | 67 | 0 | 67 | same |
| Intellect | 174 | +3 | 177 | same |
| Spirit | 181 | −2 | 179 | same |
| Base health / mana | 6960 / 3863 | — | 6960 / 3863 | same |

Conversions (AzerothCore `StatSystem.cpp`, `Player.cpp`; high):
- HP = 6960 + min(Sta, 20) + 10 × (Sta − 20).
- Mana = 3863 + min(Int, 20) + 15 × (Int − 20).
- Spell crit = 1.2375% + Int × 0.006% + rating / 45.906 (`gtChanceToSpellCritBase[4]`, `gtChanceToSpellCrit[479]`).
- Melee crit 3.1765% + Agi × 0.0192%; dodge 3.4178% + Agi × 0.0192% / 1.15, diminishing above base Agility (cap 150.376, k 0.983).
- Mana per second from Spirit = 0.003345 × √Int × Spirit (`gtRegenMPPerSpt`). Meditation 3/3 keeps 50% of it while casting.
- Ratings at 80: spell hit 26.232, crit 45.906, haste 32.79, resilience 94.2712 per 1%.

### 2.2 Blood Elf racials (3.3.5a Spell.dbc)

| Racial | Data | Use |
|---|---|---|
| **Arcane Torrent** (mana version) 28730 | Instant, no cost, **120 s** cooldown (spell cooldown, no category), **off the GCD**, prevention SILENCE, Arcane, damage class MAGIC (spell hit roll per target). E0 MOD_SILENCE on all enemies within **8 yd** for **2 s** (mechanic SILENCE, dispel Magic, **silence DR**). E1 ENERGIZE_PCT **6% of maximum mana**. ATTR1_NO_REFLECTION, ATTR7_CAN_CAUSE_INTERRUPT: the silence interrupts a cast in progress but locks no school | A 2 s interrupt and silence on every enemy caster within 8 yd (an enemy mage or priest that comes close), plus 6% mana. Against melee it still pulls a rogue out of stealth and blocks a warrior's shouts (see below). **No cooldown is shared with the PvP trinket** |
| **Magic Resistance** 822 | Passive MOD_ATTACKER_SPELL_HIT_CHANCE −2, all magic schools | Spells (Polymorph, Frostbolt, Counterspell, Deep Freeze, Psychic Scream) have 2% less chance to hit |
| Arcane Affinity | +10 Enchanting | none |

**Differences from the rogue's version (25046, already in `rogue_sub.json`).**
- The silence part is identical: 8 yd, 2 s, Magic, SILENCE DR, 120 s, off the GCD.
- Only the second effect differs: 25046 gives a flat 15 energy, 28730 gives 6% of maximum mana (ENERGIZE_PCT).
- The Death Knight version 50613 gives 15 runic power.

**Side effects that matter in arena** (AzerothCore code + DBC; both were 2010 forum claims, MMO-C t=739157):
- **It pulls rogues out of Stealth and Vanish within 8 yd.**
  - Area spells ignore stealth when they pick targets (`Unit.cpp:10518`).
  - Any hostile, non-positive, non-triggered hit then removes stealth auras (`Spell.cpp:3218-3219`).
  - The spell still needs its hit roll.
- **It locks warriors out of their shouts.** Intimidating Shout 5246, Piercing Howl 12323 and Battle/Commanding Shout have prevention type SILENCE, so a silenced warrior cannot use them for 2 s.

### 2.3 Race picks in 2010

| Evidence | Content |
|---|---|
| WoW Insider, "Blood Sport: Horde racials" (C. Christian Moore, 2 Mar 2010) | "Discipline priests are probably the biggest winners here, as they don't have a reliable way to stop spell casts other than fear… The resource regeneration… again, best for priests." Priest ratings: **Blood Elf 10**, Forsaken 7, Troll 7 |
| AJ t=152990, Feb 2010 | "I use Arcane Torrent in every single game, and sometimes it is responsible for wins." (Widow); "Disc= Belf" (Convulse's Horde rule of thumb) |
| MMO-C t=739157, Jul 2010 | "Arcane Torrent is off the GCD, making it exceptionally useful to stop those fast cast fears." (Ryme) |
| MMO-C t=702629, Mar 2010 | "Many of those 'top rated PvPers' went belf for the silence/mana cooldown." (Hole) |
| AJ ladder rosters (31 top-5-team disc priests, 2010) | Undead 14, Human 7, **Blood Elf 4** (Lymbyc 2894, Perfectionz 2891, Kelz 2794, Ichitakaseto), Troll 3, Night Elf 2, Dwarf 1 |

Opinion in 2010 favoured the Blood Elf, but the small ladder sample was still mostly Undead. Med confidence for "the" race pick; the choice here (Blood Elf) is well supported.

**Fear answers without Will of the Forsaken.** A Blood Elf has no fear break of its own; Arcane Torrent only silences. The priest's answers to Intimidating Shout or an enemy Psychic Scream are:
- Fear Ward, on himself or the partner;
- the PvP trinket;
- a Magic dispel from a partner, which works on a Psychic Scream but not on Intimidating Shout, which has dispel type None;
- pre-emption: Arcane Torrent silences a warrior or an enemy priest within 8 yd before the fear goes out. Intimidating Shout and Psychic Scream both have prevention type SILENCE.

No 2010 source describes what Blood Elf priests specifically did about fears. The wiki's Fear Ward tip is to "time it against an enemy fear to lessen the chance that it is dispelled". This part is mechanics, med confidence.

The trinket has no WotF link, so it keeps only its own category (1182). The rules file's `pvp_trinket_wotf` shared cooldown applies only to Undead.

## 3. Talent build: 54/17/0 "offensive" Discipline

### 3.1 Why 54/17/0

ArenaJunkies ladder pages list, for the top 100 teams of a bracket, the share of each priest point split (Wayback captures; high confidence):

| AJ page | Capture | Top priest splits |
|---|---|---|
| 3v3 Priest | 10 Feb 2010 | 57/14/0 29%, 60/11/0 15%, 54/17/0 14% |
| 2v2 Priest | 9 Feb 2010 | **54/17/0 28%**, 57/14/0 13%, 60/11/0 7% |
| 5v5 Priest | 23 Feb 2010 | 57/14/0 38.8%, 60/11/0 8.2%, 59/12/0 7.1%, 54/17/0 5.1% |
| 3v3 EU Priest | 12 Apr 2010 | 57/14/0 28%, 54/17/0 25%, 60/11/0 7% |
| **3v3 Rogue/Mage/Priest** | 26 May 2010 | **54/17/0 44.9%**, 57/14/0 19.4%, 60/11/0 6.1% |
| 2v2 EU Priest | 31 May 2010 | **54/17/0 29%**, 57/14/0 21% |
| 2v2 US Priest | 7 Jun 2010 | 57/14/0 21%, 60/11/0 18%, 54/17/0 13% |
| 3v3 Horde US Priest | 10 Jul 2010 | 57/14/0 17.5%, 60/11/0 13.4%, 54/17/0 12.4% |
| **3v3 Mage/Rogue/Priest** | 21 Sep 2010 | **54/17/0 46.3%**, 57/14/0 12.2%, 60/11/0 8.5% |

**Choice.** The simulator's 3v3 run is a Rogue/Mage/Priest mirror, and its 2v2 runs pair the priest with every kit. 54/17/0 is the split of almost half of RMP priests through S8 and the most common 2v2 split in two of three samples.

Other evidence:
- In the top-5 rosters of 12 ranking pages there are 31 Discipline priests: 54/17/0 14, 57/14/0 8, 60/11/0 5, other 4.
- The very top US 3v3 priests (Lichard 2940, Bilian, Perfectionz) ran 60/11/0. That build is the main alternative (§3.3).

### 3.2 The exact points (verified against Talent.dbc)

**String** (Armory digits, Talent.dbc order Discipline 28 / Holy 27 / Shadow 27):

`5033003130220512331013231151` `204051030020000000000000000` `000000000000000000000000000`

- **Source.** One of three unattributed armory talent-calculator URLs captured on 13–17 Feb 2010.
  - All three share the Discipline pattern Enlightenment 3 / Divine Aegis 3 / Renewed Hope 1 / Grace 1 and the standard Holy 17.
  - This is variant A (Silent Resolve 3, Mental Agility 2).
- **Checks.** `decode_talents.py` decodes it to 54/17/0: 71 points, no rank above its maximum, 5 points per tier respected, prerequisites met. The research sub-agent decoded it independently with the same result.
- **Holy 17.** Identical in every 54/17/0 source:
  - the AJ curated page by Arterian (Jan 2010): "Smite spec, almost entirely offensive talents… Searing Light+Smite Glyphs are pretty much mandatory";
  - Proletariat on MMO-Champion (Jan 2010);
  - the three Feb 2010 captures.

| Tree / tier | Talent | Rank | Effect (3.3.5a DBC) |
|---|---|---|---|
| Disc 1 | Unbreakable Will | 5/5 | Stun, fear and silence durations on the priest −30% |
| Disc 2 | Silent Resolve | 3/3 | Buffs and DoTs 30% harder to dispel or steal (also −threat) |
| Disc 2 | Improved Inner Fire | 3/3 | Inner Fire +45%, +12 charges |
| Disc 3 | Meditation | 3/3 | 50% of Spirit regen while casting |
| Disc 3 | Inner Focus | 1/1 | Next spell free, +25% crit |
| Disc 3 | Improved Power Word: Shield | 3/3 | PW:S +15% |
| Disc 4 | Mental Agility | 2/3 | Instant spells −7% mana |
| Disc 4 | Improved Mana Burn | 2/2 | Mana Burn cast −1 s (2 s) |
| Disc 5 | Mental Strength | 5/5 | Intellect +15% |
| Disc 5 | Soul Warding | 1/1 | PW:S cooldown −4 s (none left), cost −15% |
| Disc 6 | Focused Power | 2/2 | Damage and healing +4%; Mass Dispel cast −1 s |
| Disc 6 | Enlightenment | 3/3 | Spirit +6%, spell haste +6% |
| Disc 7 | Focused Will | 3/3 | Spell crit +3%; crit taken: −4% damage taken / +5% healing taken per stack (3) |
| Disc 7 | Power Infusion | 1/1 | +20% haste, −20% mana cost on a friend, 15 s |
| Disc 8 | Renewed Hope | 1/2 | +2% crit for Greater Heal/Penance on Weakened Soul targets; PW:S: 50% chance of party −3% damage taken for 60 s (15 s internal cooldown) |
| Disc 8 | Rapture | 3/3 | Shield fully absorbed/dispelled/stolen: 2.5% mana, target resource |
| Disc 8 | Aspiration | 2/2 | Cooldowns of Inner Focus, PI, Pain Suppression, Penance −20% |
| Disc 9 | Divine Aegis | 3/3 | 30% of crit heals as an absorb |
| Disc 9 | Pain Suppression | 1/1 | −40% damage taken, +65% dispel resistance, 8 s |
| Disc 9 | Grace | 1/2 | 50% chance: +3% healing from this priest per stack (3) |
| Disc 10 | Borrowed Time | 5/5 | PW:S +40% of SP; next spell +25% haste |
| Disc 11 | Penance | 1/1 | — |
| Holy 1 | Healing Focus | 2/2 | Pushback on heals −70% |
| Holy 1 | Holy Specialization | 4/5 | Holy crit +4% |
| Holy 2 | Divine Fury | 5/5 | Smite, Holy Fire, Heal, Greater Heal cast −0.5 s |
| Holy 3 | Desperate Prayer | 1/1 | Instant self-heal, 2 min |
| Holy 3 | Inspiration | 3/3 | Crit heal: target −10% physical damage taken 15 s |
| Holy 4 | Searing Light | 2/2 | Smite, Holy Fire, Holy Nova, Penance damage +10% |

**Points in every 2010 PvP string decoded.** These are not in doubt:
- Discipline: Unbreakable Will 5, Improved Inner Fire 3, Meditation 3, Inner Focus 1, Improved PW:S 3, Improved Mana Burn 2, Mental Strength 5, Soul Warding 1, Focused Power 2, Focused Will 3, Power Infusion 1, Rapture 3, Aspiration 2, Pain Suppression 1, Borrowed Time 5, Penance 1.
- Holy: Healing Focus 2, Desperate Prayer 1.
- **Twin Disciplines and Improved Flash Heal are 0 in all of them;** Unbreakable Will takes the tier-1 points.

### 3.3 Alternatives

| Build | String | Difference from the default | Where it was used |
|---|---|---|---|
| 54/17/0 B / C | `5023003130320512331013231151204051030020` / `5003203130320512331013231151204051030020` | B: Silent Resolve 2, Mental Agility 3. C: Silent Resolve 0, Improved PW:Fortitude 2, Mental Agility 3 | Feb 2010 captures |
| 54/17/0 AJ curated (Arterian) | `503302313032251203101321115120405103002` | Martyrdom 2, Reflective Shield 2, Enlightenment 0, Divine Aegis 1, Mental Agility 3 | AJ talents page, ~9 Jan 2010 |
| 54/17/0 Proletariat | `503320313132051203102320125120405103002` | Improved PW:F 2, Absolution 1, Mental Agility 3, Renewed Hope 2, Grace 2, no Enlightenment, no Divine Aegis | MMO-C t=690329, 23 Jan 2010 |
| 57/14/0 | `5033003130322512331013231151203051030000` | +Reflective Shield 2, Mental Agility 3; Holy: Healing Focus 2, Holy Specialization 3, Divine Fury 5, Desperate Prayer 1, Inspiration 3 (no Searing Light). Other Holy-14 variants used Spell Warding 3 or Improved Renew 3 | most common in 3v3/5v5 in Feb 2010 |
| 60/11/0 defensive | `5033203133320512331013231151203051` | +Improved PW:F 2, Absolution 3, Mental Agility 3; Holy: Healing Focus 2, Holy Specialization 3, Divine Fury 5, Desperate Prayer 1 | AJ curated (Arterian): "more defense oriented"; the top US 3v3 priests |

Every string in this table decodes to a valid 71-point build. The flexible Discipline points were described in 2010 as follows:
- "Silent Resolve: Some drop this talent for 3s" and "Reflective Shield: Great in BG/2s, mediocre to weak in 3s" (Proletariat).
- "I would never consider dropping a point from BT. dropping a point in grace/DA is far more advisable" (Bullwark, AJ, Feb 2010).

## 4. Glyphs

| Slot | Glyph | Effect (3.3.5a) | Source / consensus | Conf. |
|---|---|---|---|---|
| Major | **Glyph of Penance** 63235 | Penance cooldown −2 s (8 s with Aspiration) | "Penance and PS are must haves" (Proletariat, MMO-C, Jan 2010); also Dumsnut and Taxidermy (same thread) and the TwistedPower guide | high |
| Major | **Glyph of Pain Suppression** 63248 | Castable while stunned (AzerothCore checks the glyph, `Spell.cpp:7156-7159`) | as above; "now favorable to use" (WoW Insider, 4 Apr 2010) | high |
| Major | **Glyph of Smite** 55692 | Smite +20% on targets with the priest's Holy Fire (`Unit.cpp:8417-8423`) | Third major of the offensive 54/17/0: "Searing Light+Smite Glyphs are pretty much mandatory" (Arterian); "Smite is usually taken for the third in the offensive build" (Proletariat); "glyph of smite for 2v2 or glyph of inner fire for 3v3" (Dumsnut) | med |
| Minor | Glyph of Fortitude 58009 | Fortitude cost −50% | Mudpile's decoded 54/17/0 link (MMO-C, Jan 2010) | med |
| Minor | Glyph of Shadowfiend 58228 | +5% max mana if the Shadowfiend dies from damage | Mudpile | med |
| Minor | Glyph of Levitate 57987 | No reagent | Mudpile | med |

**Alternatives for the third major.**
- **Glyph of Power Word: Shield** (heals for 20% of the absorb). It appears in Impurath's and Mudpile's decoded links and in "Penance/PW:S/Pain supression" (Taxidermy).
- **Glyph of Inner Fire** (+50% armor), the defensive 3v3 choice.
- **Glyph of Dispel Magic**, from the TwistedPower starter guide.

The TwistedPower guide also suggests Fortitude and Shadow Protection as minors.

## 5. Gear: Season 8 pure-PvP, haste off-pieces

**What the 2010 sources say:**
- "mooncloth (spirit) main set and haste offsets is what most priests use (with 6% hit and 130 spell pene)" (Abaddonna, AJ t=196377, Aug 2010).
- "you're going mooncloth/haste offset, pretty standard" (Calx, AJ t=192190, Jul 2010). Calx on gems: "red: sp / yellow: sp/haste / blue: sp/pen".
- Stat priority: "haste in 3s mp5/spirit in 2s" (Arterianz); "crit sucks" (Napsilan).
- Resilience: "1200 is going to be the best" (Ascend, Jan 2010).

| Slot | Item (id, ilvl) | Stats | Gems | Enchant |
|---|---|---|---|---|
| head | Wrathful Gladiator's Mooncloth Hood (51484, 270) | 182 SP, 195 Sta, 87 Int, 98 Spi, 98 res | Insightful Earthsiege + Runed Cardinal Ruby | Arcanum of Dominance (+29 SP, +20 res) |
| neck | Wrathful Gladiator's Pendant of Ascendancy (51335, 264) | 106 SP, 103 Sta, 46 Int, 60 hit, 60 res | — | — |
| shoulder | Wrathful Gladiator's Mooncloth Mantle (51486, 270) | 140 SP, 145 Sta, 64 Int, 77 Spi, 85 res | Reckless Ametrine | Inscription of Dominance (+23 SP, +15 res) |
| back | Wrathful Gladiator's Cloak of Subjugation (51332, 264) | 106 SP, 103 Sta, 46 Int, 60 haste, 60 res | — | Greater Speed (+23 haste) |
| chest | Wrathful Gladiator's Mooncloth Robe (51482, 270) | 182 SP, 195 Sta, 87 Int, 98 Spi, 114 res | Runed Cardinal Ruby + Reckless Ametrine | Exceptional Resilience (+20 res) |
| wrist | Wrathful Gladiator's Cuffs of Alacrity (51339, 264) | 106 SP, 103 Sta, 46 Int, 60 haste, 60 res | — | Major Stamina (+40 Sta) |
| hands | Wrathful Gladiator's Mooncloth Gloves (51483, 270) | 140 SP, 145 Sta, 64 Int, 77 Spi, 85 res; Psychic Scream −3 s | Mysterious Dreadstone | Exceptional Spellpower (+28 SP) |
| waist | Wrathful Gladiator's Cord of Alacrity (51337, 264) | 132 SP, 137 Sta, 61 Int, 72 haste, 80 res | Mysterious Dreadstone + Runed Cardinal Ruby | Eternal Belt Buckle |
| legs | Wrathful Gladiator's Mooncloth Leggings (51485, 270) | 182 SP, 195 Sta, 87 Int, 98 Spi, 114 res | Runed Cardinal Ruby + Mysterious Dreadstone | Sapphire Spellthread (+50 SP, +30 Sta) |
| feet | Wrathful Gladiator's Treads of Alacrity (51338, 264) | 132 SP, 137 Sta, 61 Int, 72 haste, 80 res | Reckless Ametrine | Tuskarr's Vitality (+15 Sta, run speed) |
| finger | Ashen Band of Endless Destruction (50398, 277) | 101 SP, 73 Sta, 73 Int, 64 haste, 51 hit | Reckless Ametrine | — |
| finger | Relentless Gladiator's Band of Ascendancy (42118, 245) | 89 SP, 86 Sta, 38 Int, 50 hit, 50 res | — | — |
| trinket | Medallion of the Horde (51378, 264) | 153 res; PvP trinket 42292 | — | — |
| trinket | Battlemaster's Ruination (42137, 245) | 150 SP; on use +4608 max health 15 s | — | — |
| main hand | Wrathful Gladiator's Blade of Alacrity (51406, 264) | 738 SP, 88 Sta, 59 Int, 51 haste, 51 res | Mysterious Dreadstone | Mighty Spellpower (+63 SP) |
| off hand | Wrathful Gladiator's Compendium (51407, 270) | 111 SP, 109 Sta, 48 Int, 63 haste, 63 res | — | — |
| wand | Wrathful Gladiator's Wand of Alacrity (51451, 264) | 60 SP, 58 Sta, 26 Int, 34 haste, 34 res | — | — |

**Why each choice.**
- **Main set.** All five Mooncloth (Investiture, itemset 777) pieces. Set bonuses:
  - 2 pieces: +100 resilience (56450) and +29 SP (71851);
  - 4 pieces: Weakened Soul −2 s (33333) and +88 SP (71853).
  - The gloves also carry Psychic Scream −3 s (44297).
- **Off-pieces.** Haste (Alacrity cuffs, cord and treads; Subjugation cloak), "haste offsets".
- **6% hit.** Neck of Ascendancy (60 hit), the Relentless hit ring (50) and the Ashen Verdict ring (51) give 161 hit = 6.14%.
  - The ring pair follows Moridinn (AJ t=150563, Feb 2010): "Ashen Verdict ring + the Relentless hit ring".
- **Meta.** Insightful Earthsiege: "the mana restore meta is probably the best right now" (Hexn, AJ t=180763, May 2010). Its condition (1 red, 1 yellow and 1 blue gem) is met.
- **Enchants.** As in the TwistedPower guide: head and shoulders SP + resilience, chest resilience, bracers stamina, gloves SP, legs SP + stamina, boots stamina + speed, cloak haste, weapon SP.
- **Trinkets.** Medallion of the Horde plus Battlemaster's. "Battlemaster is infinitely more useful" (Arterian, Dec 2009). It is the same item the mage loadout uses.
- **Weapon, off-hand and wand.** Haste: Blade of Alacrity, Compendium, Wand of Alacrity. "the majority of other priests use the haste offhand and gem their spellpen" (Napsilan, Jul 2010).

**Difference from the local 3D model.** The model wears the Mooncloth hood 51484, the mantle 51486 and Blade of Alacrity 51406, all of which match. Its off-hand is **Endgame 51396** (crit), where the evidence points to the haste Compendium 51407.
- The swap changes 63 haste into 63 crit; the other stats are identical.
- The rules use the Compendium. The visual model may keep Endgame.

**Not reproduced.**
- The "130 spell penetration" of the 2010 posts: the default has 52, from four Mysterious Dreadstones. The simulator does not model resistances; the Grimoire off-hand or more pen gems would add it.
- Engineering's Hyperspeed Accelerators ("engineering (for priest) is basically a must", Calx) are listed as an optional profession perk.

**Medium/low confidence.** Enchants and Spellthread choice, and the second trinket. The sources also mention Purified Lunar Dust, Solace of the Defeated/Fallen and Bauble of True Blood for the second trinket slot.

## 6. Pre-buffs (cast before the gates)

| Buff | Effect (default build) | In the paperdoll |
|---|---|---|
| Inner Fire 48168 | +3538 armor, +174 spell power (Improved Inner Fire 3/3), 32 charges; dispel type None, so it cannot be purged or stolen | yes (self_buffed) |
| Power Word: Fortitude / Prayer of Fortitude 48161 / 48162 | +165 Stamina on the whole team (Improved PW:F is not in the default build; 214 with it) | yes |
| Divine Spirit / Prayer of Spirit 48073 / 48074 | +80 Spirit; baseline in 3.3.5a | variant `self_buffed_divine_spirit` |
| Shadow Protection | +130 shadow resistance | no (resistances are not modelled) |

At the gate opening AzerothCore gives full mana and removes buffs with 30 s or less left (§11). All of these last 10–60 min, so they survive.

## 7. Final paperdoll (Blood Elf, default gear)

AzerothCore stat rules (`paperdoll_priest.py`; formulas in §2.1). Default sheet = Inner Fire (Improved Inner Fire 3/3) + Power Word: Fortitude. The 2010 reference points are Grombringal's 60/11 sheet (Feb 2010: 27,310 HP, 22,588 mana, 3,301 SP, 14.83% Holy crit, 6.13% hit, 436 haste, 1,304 resilience) and Lazyhealer's (Jul 2010: about 3,400 SP, 600 haste, 1,212 resilience). Spell power and haste land between them; resilience is higher (1,352) because every off-piece is PvP gear, and Holy crit is 1% higher than a 60/11 sheet (Holy Specialization 4/5 instead of 3/5).

| Stat | Unbuffed | Inner Fire + Fortitude (default) | + Divine Spirit |
|---|---|---|---|
| Health | 27020 | 28670 | 28670 |
| Mana | 22393 | 22393 | 22393 |
| Stamina | 2024 | 2189 | 2189 |
| Intellect | 1254 | 1254 | 1254 |
| Spirit | 681 | 681 | 766 |
| Spell power | 3177 | 3351 | 3351 |
|   of which Inner Fire | 0 | 174 | 174 |
| Crit rating | 0 | 0 | 0 |
| Spell crit % (Shadow) | 11.76 | 11.76 | 11.76 |
| Spell crit % (Holy: heals, Penance) | 15.76 | 15.76 | 15.76 |
| Haste rating | 539 | 539 | 539 |
| Spell haste % (rating + Enlightenment) | 23.42 | 23.42 | 23.42 |
| GCD ms | 1215 | 1215 | 1215 |
| Flash Heal cast ms | 1215 | 1215 | 1215 |
| Penance channel ms | 1620 | 1620 | 1620 |
| Hit rating | 161 | 161 | 161 |
| Spell hit % | 6.14 | 6.14 | 6.14 |
| Resilience rating | 1352 | 1352 | 1352 |
|   crit chance taken −% | 14.34 | 14.34 | 14.34 |
|   crit damage taken −% | 31.55 | 31.55 | 31.55 |
|   player damage taken −% | 28.68 | 28.68 | 28.68 |
| Armor | 2346 | 5884 | 5884 |
|   of which Inner Fire | 0 | 3538 | 3538 |
| Dodge % | 4.3 | 4.3 | 4.3 |
| MP5 (gear) | 0 | 0 | 0 |
| Spirit regen mana/s | 80.67 | 80.67 | 90.73 |
| Regen mana/s, not casting | 80.67 | 80.67 | 90.73 |
| Regen mana/s, casting (Meditation 50%) | 40.33 | 40.33 | 45.37 |

Other races with the same gear (self-buffed sheet):

| Race | Health | Mana | Intellect | Spirit | Holy crit % | Regen mana/s (not casting) | Regen mana/s (casting) |
|---|---|---|---|---|---|---|---|
| Blood Elf (default) | 28670 | 22393 | 1254 | 681 | 15.76 | 80.67 | 40.33 |
| Undead | 28670 | 22303 | 1248 | 689 | 15.73 | 81.42 | 40.71 |
| Troll | 28670 | 22273 | 1246 | 684 | 15.71 | 80.76 | 40.38 |
| Human | 28670 | 22348 | 1251 | 703 | 15.74 | 83.17 | 41.59 |

Not in the sheet: the Insightful Earthsiege mana proc (2% per cast, 300 mana), the Ashen Verdict ring's spell power proc, the Battlemaster's on-use health, and team buffs (Arcane Intellect from a mage partner adds 60 Intellect).

## 8. Spell data (max rank at level 80)

Full rows (decoded DBC fields, AzerothCore rows, talent modifiers, default-build values and notes) are in `priest_spells.json`: 138 entries, one per spell, aura, talent, glyph, racial, item spell and arena rule. This section lists what the simulator needs. Costs, cooldowns and cast times include the default build's talents and glyphs; amounts use the default Blood Elf paperdoll (§7). "Arena" amounts include the flat −10% healing reduction (74410).

**Kit verdict.** "Model" means the first priest version; "later" means after the core works; "skip" gives the reason.

| Group | Model now | Later | Skip (reason) |
|---|---|---|---|
| Heals and absorbs | PW:S (+ Weakened Soul, Borrowed Time, Rapture, Soul Warding), Penance (heal and damage), Flash Heal, Renew, Desperate Prayer, Divine Aegis, Grace | Prayer of Mending, Binding Heal, Greater Heal, Holy Nova, the Glyph of PW:S heal (alternative glyph) | Prayer of Healing and Divine Hymn (group/raid tools; an 8 s channel is a free kill in arena) |
| Cooldowns | Pain Suppression, Power Infusion, Inner Focus, Fear Ward, Shadowfiend | Hymn of Hope | — |
| Control and utility | Psychic Scream, Dispel Magic (friendly and offensive), Mass Dispel (incl. Ice Block), Arcane Torrent | — | Shackle Undead (no Undead creatures), Mind Control (needs unit control; rare trick), Fade (threat only), Levitate, Mind Soothe, Abolish/Cure Disease (no diseases in the kits) |
| Damage | SW:P, SW:D (with backlash), **Smite and Holy Fire** (the default 54/17/0 is the 2010 "Smite spec": Divine Fury, Searing Light and Glyph of Smite) | Mind Blast, Mana Burn (2 s cast with Improved Mana Burn, taken by every 2010 build), Devouring Plague | Mind Sear; Mind Flay (a Shadow talent: not available to disc) |
| Passives and procs (default build) | Unbreakable Will, Silent Resolve, Improved Inner Fire, Meditation, Improved PW:S, Mental Agility, Mental Strength, Soul Warding, Focused Power, Enlightenment, Focused Will, Renewed Hope, Rapture, Aspiration, Divine Aegis, Grace, Borrowed Time; Healing Focus, Holy Specialization, Divine Fury, Inspiration, Searing Light | Improved Mana Burn (with Mana Burn) | Talents outside the build (Twin Disciplines, Improved Flash Heal, Absolution, Martyrdom, Reflective Shield, Spell Warding ...) stay in the JSON as `not_in_build` |
| Racial (Blood Elf) | Arcane Torrent (mana), Magic Resistance | — | Arcane Affinity |
| Pre-buffs | Inner Fire, Fortitude (folded into the paperdoll) | Divine Spirit | Shadow Protection (resistances are not modelled) |

### 8.1 Heals and absorbs (generated from priest_spells.json)

| Spell (id) | Cast | Cooldown | GCD | Mana | Range | School / aura dispel type |
|---|---|---|---|---|---|---|
| Power Word: Shield (48066) | instant | 0 s (base 4) | yes | 692 (23%, base 888) | 40 yd | Holy / Magic |
| Penance (53007) | instant + 2 s channel (1620 ms hasted, 1296 ms with Borrowed Time) | 8 s (base 12) | yes | 618 (16%) | 40 friend / 30 enemy | Holy / — |
| Flash Heal (48071) | 1.5 s (1215 ms hasted) | — | yes | 695 (18%) | 40 yd | Holy / — |
| Renew (48068) | instant | — | yes | 610 (17%, base 656) | 40 yd | Holy / Magic |
| Prayer of Mending (48113) | instant | 10 s | yes | 538 (15%, base 579) | 40 yd | Holy / — |
| Binding Heal (48120) | 1.5 s (1215 ms hasted) | — | yes | 1043 (27%) | 40 yd | Holy / — |
| Greater Heal (48063) | 2.5 s (2026 ms hasted) | — | yes | 1236 (32%) | 40 yd | Holy / — |
| Desperate Prayer (48173) | instant | 120 s | yes | 754 (21%, base 811) | self | Holy / — |
| Holy Nova (48078) | instant | — | yes | 717 (20%, base 772) | self | Holy / — |

### 8.2 Cooldowns (generated from priest_spells.json)

| Spell (id) | Cast | Cooldown | GCD | Mana | Range | School / aura dispel type |
|---|---|---|---|---|---|---|
| Pain Suppression (33206) | instant | 144 s (base 180) | yes | 287 (8%, base 309) | 40 yd | Holy / Magic |
| Power Infusion (10060) | instant | 96 s (base 120) | no | 574 (16%, base 618) | 30 yd | Holy / Magic |
| Inner Focus (14751) | instant | 144 s (base 180) | no | 0 | self | Physical / Magic |
| Fear Ward (6346) | instant | 180 s | yes | 106 (3%, base 115) | 30 yd | Holy / Magic |
| Shadowfiend (34433) | instant | 300 s | yes | 0 | 30 yd | Shadow / — |
| Hymn of Hope (64901) | channel 8 s | 360 s | yes | 0 | 40 yd | Holy / None |

### 8.3 Control and utility (generated from priest_spells.json)

| Spell (id) | Cast | Cooldown | GCD | Mana | Range | School / aura dispel type |
|---|---|---|---|---|---|---|
| Psychic Scream (10890) | instant | 27 s (base 30) | yes | 538 (15%, base 579) | self | Shadow / Magic |
| Dispel Magic (988) | instant | — | yes | 502 (14%, base 540) | 40 friend / 30 enemy | Holy / — |
| Mass Dispel (32375) | 0.5 s (405 ms hasted) | — | yes | 1274 (33%) | 30 yd | Holy / — |
| Arcane Torrent (28730) | instant | 120 s | no | 0 | self | Arcane / Magic |

### 8.4 Damage (generated from priest_spells.json)

| Spell (id) | Cast | Cooldown | GCD | Mana | Range | School / aura dispel type |
|---|---|---|---|---|---|---|
| Shadow Word: Pain (48125) | instant | — | yes | 789 (22%, base 849) | 30 yd | Shadow / Magic |
| Shadow Word: Death (48158) | instant | 12 s | yes | 430 (12%, base 463) | 30 yd | Shadow / — |
| Mind Blast (48127) | 1.5 s (1215 ms hasted) | 8 s | yes | 656 (17%) | 30 yd | Shadow / — |
| Smite (48123) | 2 s (1620 ms hasted) | — | yes | 579 (15%) | 30 yd | Holy / — |
| Holy Fire (48135) | 1.5 s (1215 ms hasted) | 10 s | yes | 424 (11%) | 30 yd | Holy / Magic |
| Mana Burn (8129) | 2 s (1620 ms hasted) | — | yes | 540 (14%) | 30 yd | Shadow / — |
| Devouring Plague (48300) | instant | — | yes | 897 (25%, base 965) | 30 yd | Shadow / Disease |

### 8.5 Amounts at the default paperdoll (generated from priest_spells.json)

| Spell | Amount (default paperdoll, non-crit) | Notes |
|---|---|---|
| Power Word: Shield | absorb 7502 (6752 in arena) | Weakened Soul 13 s; with Glyph of PW:S (alternative) +20% of the absorb as a heal |
| Penance (heal), per bolt | 3412–3611, avg 3511 (3160 arena); 3 bolts = 10533 (9480) | crit 15.8% (17.8% on a Weakened Soul target); Divine Aegis per crit bolt 1580 |
| Penance (damage), per bolt | avg 1159 before resilience, 826 vs 28.68% resilience reduction | crit 15.8% before resilience |
| Flash Heal | 4779–5097, avg 4938 (4444 arena) | crit 15.8%; Divine Aegis per crit 2222 |
| Binding Heal (each) | 4845–5423, avg 5134 (4620 arena) | crit 15.8%; Divine Aegis per crit 2310 |
| Greater Heal | 9753–10419, avg 10086 (9077 arena) | crit 15.8%; Divine Aegis per crit 4538 |
| Desperate Prayer | 6672–7367, avg 7019 (6317 arena) | crit 15.8%; Divine Aegis per crit 3158 |
| Renew | tick 1600 (1440 arena) x 5 = 8000 (7200) | no crit; SP part snapshotted when cast |
| Prayer of Mending | per charge 3892 (3503 arena), 5 charges | crit 15.8% |
| Shadow Word: Pain, per tick | avg 878 (626 after resilience) |  |
| Shadow Word: Death | avg 2336 (1666 after resilience) | backlash to self ~2336 (the pre-resilience hit) |
| Mind Blast | avg 2559 (1825 after resilience) |  |
| Smite | avg 3602 (2568 after resilience) | vs a Holy Fire target (Glyph of Smite): 4322 (3081 after resilience) |
| Holy Fire (direct) | avg 3355 (2393 after resilience) | DoT 259 x 7 |
| Devouring Plague, per tick | avg 806 (574 after resilience) |  |
| Holy Nova (damage) | avg 1109 (791 after resilience) | party heal avg 1856 |
| Shadowfiend | 1119 mana per hit, up to 11190 in 15 s | glyph: +1119 if it dies |
| Inner Fire | +3538 armor, +174 SP, 32 charges |  |
| Rapture | 559 mana (2.5%) per payout | 12 s internal cooldown |

### 8.6 Mechanics per spell (what the tables do not show)

**Power Word: Shield 48066.**
- The absorb formula is in §9. Soul Warding removes the 4 s cooldown, so a shield is limited only by the GCD and by Weakened Soul (13 s with the 4-piece set) on each target.
- ExcludeTargetAuraSpell 6788: no priest can shield a target that has Weakened Soul.
- A stronger existing shield cannot be overwritten (SPELL_FAILED_AURA_BOUNCED).
- On application: Borrowed Time buff on the priest and a 50% chance of the Renewed Hope proc (party −3% damage taken, 15 s ICD); with the alternative Glyph of PW:S, also a heal for 20% of the absorb.
- When the shield is fully absorbed, dispelled or stolen, Rapture fires.
- Hits that the shield absorbs completely cause no pushback and do not trigger Prayer of Mending, Focused Will or Martyrdom (no "hit" in the proc mask).

**Penance 53007.**
- 51-point talent. Instant cast on the GCD.
- Then a 2 s channel: 3 bolts, one at 0 s and then one per second, all hasted.
- On a friend it is the heal channel 52988 (bolts 52985). On an enemy it is the damage channel 53003 (bolts 53000), which needs facing and 30 yd.
- Movement cancels the channel. Damage shortens it (DelayedChannel). Interrupts and silences stop it.
- Each heal bolt rolls its own crit. Crit bolts proc Divine Aegis and Inspiration; bolts also proc Grace (50% chance at Grace 1/2).
- Cooldown: 12 s, minus 2 s from the glyph, then −20% from Aspiration = 8 s.

**Flash Heal 48071.**
- 1.5 s cast with pushback; the main throughput heal.
- Borrowed Time (25%), Power Infusion (20%), Enlightenment (6%) and haste rating multiply its cast speed.
- Mind-numbing Poison makes it ×1.30 slower.

**Renew 48068.** Instant HoT: 5 ticks × 3 s. The SP part (and Twin Disciplines, if a build takes it) is snapshotted when it is cast; Focused Power, the arena −10% and all taken modifiers apply per tick. It cannot crit. It is Magic, so it can be dispelled or stolen.

**Prayer of Mending 48113.**
- 5 charges, 30 s per jump. One active per priest.
- Heals the holder on the next damaging hit that is not fully absorbed.
- Then jumps to the party member with the lowest health % within 20 yd of the holder.
- SP is added at every heal, so each jump uses the priest's current spell power.

**Divine Aegis 47753 (talent proc).**
- 30% of every crit heal (overheal included), added to the existing Aegis on the target, capped at 10000, 12 s.
- Triggered heals without ATTR3_NOT_A_PROC do not proc it in AzerothCore: PoM, the Holy Nova heal and the glyph heal.

**Grace 47930.** +3% healing received from this priest, per stack (3 stacks, 15 s). It sits on one target at a time and is applied by Flash Heal, Greater Heal and Penance heals, with a 50% chance at Grace 1/2 (default build).

**Pain Suppression 33206.**
- On the GCD; 144 s cooldown with Aspiration.
- −40% damage taken and +65% resistance against dispels and steals on the target, 8 s.
- Castable while stunned only with the glyph (`Spell.cpp:7156-7159`).

**Power Infusion 10060.** Off the GCD, 96 s cooldown. +20% haste and −20% mana cost for 15 s. It does not stack with Bloodlust, Heroism or Arcane Power, but does stack with Icy Veins.

**Inner Focus 14751.** Off the GCD, 144 s cooldown (it starts when the buff is used). The next spell is free and gets +25% crit if it can crit.

**Fear Ward 6346.** On the GCD, 3 min cooldown. The next fear on the target fails, then the ward is gone. Blind and Sap are not fears.

**Shadowfiend 34433.** On the GCD, 5 min cooldown. A 15 s pet that swings every 1.5 s for Shadow damage (SP-scaled, spell_bonus_data 0.65). Each hit gives the priest 5% of his maximum mana. Enemies can kill or control it.

**Psychic Scream 10890.**
- Up to 5 enemies within 8 yd flee for 8 s (+25% run speed on them).
- Each fear has a 2652 damage pool; the fear ends when it is used up.
- Fear DR group (with Intimidating Shout and Blind). Hits stealthed units in range.
- 27 s cooldown with the Wrathful gloves.

**Dispel Magic 988.** 2 random Magic auras, each rolled against dispel resistance (Arcane Subtlety 30%, Pain Suppression 65%). Range 40 yd on a friend, 30 yd on an enemy. Glyph: the friendly target is healed for 3% of maximum health.

**Mass Dispel 32375.**
- 0.5 s cast (with Focused Power). 15 yd circle within 30 yd.
- Removes 1 Magic aura from each of up to 10 friends and 10 enemies.
- 39897 removes Ice Block and Divine Shield through school immunity: 70% against the default mage.

**Shadow Word: Death 48158.**
- Instant, 12 s cooldown.
- Backlash 32409: the non-crit hit, before resilience, as a 1 s self DoT. A killing blow cancels it.
- Cast just before an enemy Polymorph or Blind lands, the backlash tick breaks that CC on the priest.

**Smite 48123 and Holy Fire 48135 (the Smite spec).**
- Divine Fury 5/5 makes Smite a 2.0 s and Holy Fire a 1.5 s cast (before haste); Searing Light 2/2 adds +10% to both and to Penance's damage bolts.
- Glyph of Smite adds +20% to Smite on a target carrying the priest's own Holy Fire DoT (`Unit.cpp:8417-8423`).
- The glyph rewards casting Holy Fire first and then Smites; the Holy Fire DoT also keeps rogues out of stealth.

**Shadow Word: Pain 48125, Holy Fire 48135, Devouring Plague 48300.** Their periodic damage breaks stealth and Vanish. Devouring Plague is a Disease, which none of the current kits can remove.

**Mana Burn 8129.** 2 s cast with Improved Mana Burn 2/2 (3 s base). Burns up to 10% of the target's maximum mana, capped at 20% of the priest's maximum mana, and deals half the burned amount as damage. The AzerothCore script also removes Fear and Polymorph from the target.

**Arcane Torrent 28730.** See §2.2: an 8 yd, 2 s AoE silence (it interrupts casts), plus 6% of maximum mana; off the GCD, 2 min cooldown.

## 9. Combat rules used (AzerothCore 3.3.5a implementation)

All rows high unless tagged. Paths are relative to AzerothCore `src/server/`.

| Rule | AzerothCore behaviour | Source |
|---|---|---|
| **Direct heal** | `heal = (base + SP × coef × levelPenalty) × DoneTotalMod`, then SPELLMOD_DAMAGE (Twin Disciplines on instants if a build takes it; Searing Light on Smite/Holy Fire/Holy Nova/Penance damage), then the taken side. coef = `spell_bonus_data` if a row exists, else the DBC EffectBonusMultiplier. Level penalty is 1 for every level-80 rank used here | `[CODE] game/Entities/Unit/Unit.cpp:9325-9443` |
| DoneTotalMod | Product of every MOD_HEALING_DONE_PERCENT on the healer: Focused Power +4%, **Arena - Dampening 74410 −10%**, the warrior's Unrelenting Assault −50% | `[CODE] Unit.cpp:9239-9324` |
| **Taken side** | `× (1 + strongest negative MOD_HEALING_PCT) × (1 + strongest positive MOD_HEALING_PCT)`, each applied once. MS and Wound Poison (−50% each) never stack; Focused Will +5%/stack and Divine Hymn +10% are positive. Then `× MOD_HEALING_RECEIVED` auras from that caster (Grace +3%/stack), HoTs also `× MOD_HOT_PCT` | `[CODE] Unit.cpp:9445-9573` |
| **Heal crit** | Rolled when the spell launches (cast completion), with the caster's spell crit (Intellect, rating, Focused Will +3%, Holy Specialization +4% for Holy spells in the default build, spellmods such as Inner Focus +25%) plus OVERRIDE_CLASS_SCRIPTS on the target (Renewed Hope +2% per rank for Greater Heal / Penance on Weakened Soul). Resilience does **not** reduce crits of helpful spells. Crit heal = ×1.5 × (1 + MOD_CRITICAL_HEALING_AMOUNT); the 3% crit-damage meta gem is a damage effect and does not apply | `[CODE] Unit.cpp:8953-9159, 9200-9237` |
| **HoT** | The tick amount is computed when the aura is applied: the SP coefficient and SPELLMOD_DOT (Twin Disciplines, if taken) are snapshotted. MOD_HEALING_DONE_PERCENT (Focused Power, arena −10%) and every taken modifier are applied at each tick with their current values. Disc HoTs and DoTs never crit (needs SPELL_AURA_ABILITY_PERIODIC_CRIT) | `[CODE] game/Spells/Auras/SpellAuraEffects.cpp:452-582, 1073-1098, 6581-6660` |
| **Absorb** | PW:S: `int(2230 × 1.15) + int((0.8068 + 0.40) × SP × 1.15)`, then +1%/rank Twin Disciplines (0 in the default build), +4% Focused Power (largest positive healing-done % only), −10% arena dampening; truncated after each step. Negative healing-done modifiers other than the arena aura (Unrelenting Assault) are ignored by the script. Divine Aegis: 30% of the final crit heal (overheal included), added to the target's existing Aegis, capped at 125 × level = 10000. Absorbs are not heals: no healing-taken modifiers | `[CODE] scripts/Spells/spell_priest.cpp:201-237, 660-699` |
| Absorb order | AzerothCore absorbs with SCHOOL_ABSORB auras in application order; several absorbs on one unit are consumed one after another. [INFER] the existing engine rule (`absorb_damage`) already does this | `[CODE] Unit.cpp CalcAbsorbResist` |
| **Pushback** | Only damage that remains after absorbs, and never a DoT tick, pushes a cast back. A shielded priest casts without pushback as long as the shield holds. Channels lose a quarter of the channel per hit | `[CODE] Unit.cpp:1303-1333`, Spell.cpp DelayedChannel |
| **Mana cost** | `int(3863 × pct)`, then SPELLMOD_COST: flat mods add, pct mods add up (default build: Mental Agility −7 on instants, Soul Warding −15 on PW:S; possible: Absolution, Improved Flash Heal, glyphs), then `× (1 − 20%)` under Power Infusion (MOD_POWER_COST_SCHOOL_PCT). Inner Focus −100% on the next spell | `[CODE] game/Entities/Player/Player.cpp:10021-10100`, SpellInfo::CalcPowerCost |
| **Haste** | Every source multiplies UNIT_MOD_CAST_SPEED: rating `(1 + r/3279)`, Enlightenment 6%, Power Infusion 20%, Borrowed Time 25% (next spell), Berserking 20%. MOD_CASTING_SPEED_NOT_STACK only matters inside a spell_group: PI is exclusive with Bloodlust/Heroism (group 1122) and Arcane Power (1123). Channels with ATTR5_SPELL_HASTE_AFFECTS_PERIODIC (Penance, Hymn of Hope) shrink both duration and tick period. GCD = 1500 × UNIT_MOD_CAST_SPEED clamped to [1000, 1500] | `[CODE] SpellAuraEffects.cpp:4751-4773`, Spell::TriggerGlobalCooldown |
| **Mana regen** | Spirit part per second = `0.003345 × √Int × Spirit`. Meditation 3/3 keeps 50% of it inside the five-second rule. MP5 from gear always applies | `[CODE] Player.cpp:5415-5432`, `StatSystem.cpp:939-971` |
| **Dispel** | Uniform random pick among the target's visible, non-passive auras of the right type and polarity. Each attempt rolls `100 − caster's RESIST_DISPEL_CHANCE − target's MOD_DISPEL_RESIST (offensive only)`. A failed roll uses the attempt; 0% auras are skipped. No priority order | `[CODE] game/Spells/SpellEffects.cpp:2704-2830`, `Unit.cpp:5648-5703`, `SpellAuras.cpp:1221-1240` |
| **Breakable fear** | Psychic Scream's fear has a damage pool = level-80 warrior creature base health / 4.75 = **2652**. Each damaging hit that gets through absorbs subtracts its damage; the fear ends at 0 | `[CODE] SpellAuraEffects.cpp:489-520, 6908-6916` |
| **Fear DR** | Psychic Scream, Intimidating Shout, Fear/Howl of Terror, Seduction and Blind share one DR group (100% / 50% / 25% / immune, 18 s reset); Blind is in the fear group in AzerothCore | `[CODE] game/Spells/SpellMgr.cpp:196-210` |
| **Procs from triggered spells** | A triggered spell can proc auras only if it carries ATTR3_NOT_A_PROC (Penance bolts do), or the proc row has TRIGGERED_CAN_PROC (Grace, Inspiration, PoM), or the aura has CAN_PROC_FROM_PROCS. Triggered spells never fire CAST-phase procs | `[CODE] SpellAuras.cpp:2228+`, `Spell.cpp:4088-4123` |
| **"Next spell" buffs** | Borrowed Time: consumed at the CAST phase of the next non-triggered MAGIC-damage-class spell (spell_proc -59887). Inner Focus: consumed by the first spell its spellmods touch (charge) | `[SQL] spell_proc`, [DBC] |
| **Spell hit** | Helpful spells always hit. Harmful ones (Psychic Scream, offensive Dispel Magic and Mass Dispel, SW:P, SW:D, Mana Burn, Penance bolts on an enemy, Arcane Torrent) roll spell hit: 96% vs a level-80 player plus hit rating (26.232 per 1%), minus the target's Magic Resistance 2% if a Blood Elf. The default gear has 161 hit rating (6.14%), which caps hit against players (96 + 6.14 ≥ 100, also against the Blood Elf −2%) | `[CODE] Unit::MagicSpellHitResult` |
| **Resilience** | Helpful spells ignore it. Harmful priest spells: crit chance −R/94.27, crit damage −min(2.2 × R%, 33%), all player damage −min(2 × R%, 100%). Mana Burn's burn is reduced like crit damage | `[CODE] Unit.cpp:14815` |
| **AoE vs stealth** | Area spells ignore stealth when they pick targets (`CanSeeOrDetect(target, ignoreStealth = IsAffectingArea)`): Holy Nova, Psychic Scream and Arcane Torrent hit stealthed rogues within reach, and any hostile, non-positive, non-triggered hit removes the target's stealth auras (Vanish included). Mass Dispel is flagged DONT_BREAK_STEALTH | `[CODE] Unit.cpp:10518`, `Spell.cpp:3218-3219` |

## 10. Interactions and the dispel audit

### 10.1 Interactions asked for

| Interaction | AzerothCore result | Conf. |
|---|---|---|
| Mortal Strike + Wound Poison on the priest's target | −50% healing in total (only the strongest negative MOD_HEALING_PCT). Shields are unaffected; Divine Aegis is halved because it is 30% of the reduced heal | high |
| Spellsteal on priest buffs | See `healer_counters.md` §1.3. PW:S, Renew, PoM, Divine Aegis, Fear Ward, PI and Pain Suppression are stealable; Inner Fire, Inner Focus and Borrowed Time are not. Each attempt on the default priest's auras succeeds 70% (Silent Resolve 3/3), and only 5% on a target under Pain Suppression (35% for auras of other casters). Stealing a PW:S triggers Rapture for the priest | high |
| Psychic Scream vs Bladestorm | Immune (MECHANIC_IMMUNITY_MASK 1733: fear, stun, snare and the rest; `game/Spells/SpellInfo.cpp:2382-2404`) | high |
| Psychic Scream vs Berserker Rage | Immune to fear for 10 s; using it while feared removes the fear | high |
| Psychic Scream vs Will of the Forsaken | The existing frost mage is Undead: WotF removes fear/charm/sleep and grants 5 s immunity, so the mage can break the scream or pre-empt it. WotF shares a 45 s cooldown with the PvP trinket | high |
| Enemy fears on the Blood Elf priest | No racial fear break (Arcane Torrent only silences). The answers are Fear Ward (on himself or the partner), the PvP trinket, or a Magic dispel by a partner who has one. Intimidating Shout's fear (20511) has dispel type None and cannot be dispelled; an enemy priest's Psychic Scream is Magic and can | high |
| Polymorph on the partner | Magic: the priest can Dispel Magic it (random pick among the partner's Magic debuffs, see 10.2) or Mass Dispel it | high |
| Deep Freeze on the partner | Magic (stun): dispellable like Polymorph | high |
| Blind on the partner | Dispel type **None**: the priest cannot remove it. It shares the fear DR with Psychic Scream | high |
| Ice Block | Dispel Magic cannot reach an Ice-Blocked mage (school immunity). Mass Dispel's 39897 (ATTR0_NO_IMMUNITIES, DISPEL_MECHANIC IMMUNE_SHIELD) removes it with a CalcDispelChance roll: 70% vs the default mage (Arcane Subtlety 2/2) | high |
| Pain Suppression while stunned | Only with Glyph of Pain Suppression in AzerothCore (`game/Spells/Spell.cpp:7156-7159`), and only if every stun on the priest has mechanic STUN, FREEZE or HORROR | high |
| Fear Ward vs Blind | No effect (Blind is DISORIENTED); vs Intimidating Shout and Psychic Scream yes | high |
| SW:D backlash and CC | The backlash is a 1 s self DoT; cast just before an enemy Polymorph or Blind lands, its tick breaks it ("SW:D poly break") | high (mechanism), med (2010 usage) |

### 10.2 What a priest can dispel off a partner (current kits)

| From | Dispellable (Magic) | Not dispellable |
|---|---|---|
| Frost mage | Polymorph, Deep Freeze, Frost Nova, Frostbite, Freeze (Water Elemental), Shattered Barrier root, Improved Counterspell silence, Frostbolt / Cone of Cold / Frostfire / Ice Armor chills, Winter's Chill | — |
| Subtlety rogue | Arcane Torrent silence (Blood Elf, 25046) | Blind, Sap, Gouge, Cheap Shot, Kidney Shot, Garrote silence, Crippling / Wound / Mind-numbing / Deadly poisons (Poison type), Deadly Throw slow, Hemorrhage, bleeds |
| Arms warrior | — | Charge/Intercept stuns, Hamstring, Improved Hamstring root, Piercing Howl, Intimidating Shout, Mortal Strike, Disarm, Demoralizing Shout, Thunder Clap, bleeds |
| Enemy disc priest | Psychic Scream fear, Shadow Word: Pain, Holy Fire DoT (Mana Burn and SW:D leave no aura) | Devouring Plague (Disease: Abolish Disease removes it) |

Offensively the priest can purge from the frost mage: Ice Barrier, Mana Shield, Icy Veins, Fingers of Frost and Brain Freeze procs, Frost Ward / Fire Ward. Nothing on the warrior or rogue is Magic.

### 10.3 Rules files that disagree with the DBC

`data/rules/wotlk335/*.json` `dispel` fields compared with Spell.dbc `Dispel` (script `dispel_audit.py`, 2026-10-09):

| Aura key | Spell id | Rules file | DBC | Effect of the mismatch once a priest exists |
|---|---|---|---|---|
| `charge_stun` | 7922 | magic | None | **Wrong:** the priest could dispel the warrior's Charge stun |
| `intercept_stun` | 20253 | magic | None | **Wrong:** dispellable Intercept stun |
| `piercing_howl_daze` | 12323 | magic | None | **Wrong:** dispellable daze |
| `demoralizing_shout_debuff` | 47437 | magic | None | **Wrong:** dispellable |
| `fireball_dot` | 42833 | magic | None | **Wrong:** the Fireball DoT could be dispelled |
| `fof_buff` | 44544 | none | Magic | **Wrong the other way:** the priest's offensive Dispel Magic (and Spellsteal) should be able to remove Fingers of Frost |
| `brain_freeze_buff` | 57761 | none | Magic | Same: purgeable "Fireball!" proc |
| `ice_block_aura` | 45438 | none | Magic | Only Mass Dispel's mechanic dispel can reach it; keep it out of the normal Magic dispel but give Mass Dispel a path (§13) |
| `stealth_aura`, `vanish_stealth` | 1784, 26888 | none | Stealth | Harmless (no Stealth dispeller in the kits) |
| `vanish_purge` | 18461 | — | not in the client DBC | Server-side spell; nothing to compare |

All other dispel fields in the mage, warrior, rogue and common files match the DBC.

## 11. Arena rules for healers (3.3.5a)

| Rule | 3.3.5a / AzerothCore | Source | Conf. |
|---|---|---|---|
| Healing reduction | **Yes, a flat −10%** since patch 3.3.2. Zarhym (blue post, 2 Feb 2010): "We have applied a debuff to all players in these zones which will decrease the effectiveness of all forms of healing by 10%… it will not affect defensive shields or auras." Bornakk, 4 Feb 2010: the debuff "now also lowers the effectiveness of Power Word: Shield and Sacred Shield by 10%." Data: "Arena - Dampening" 74410 (MOD_HEALING_DONE_PERCENT −10) on every player in the arena areas (`spell_area`); AzerothCore applies it to heals through DoneTotalMod and to PW:S / Sacred Shield by script. It never grows | blue posts via MMO-C (Wayback: blue.mmo-champion.com/11/22748761863-pvp-healing-change.html), [DBC], [SQL] `spell_area`, `[CODE] spell_priest.cpp:687-696`, `spell_paladin.cpp:299-305` | high |
| Growing dampening | Not in 3.3.5a. The stacking Dampening debuff that rises with time dates from Mists of Pandaria (2013–14). The plan's dampening config is therefore a deliberate deviation; it should either replace the flat 10% or start from it (decision in §12) | community report; warcraft.wiki.gg | high |
| Time limit | 45 minutes of play, then both teams lose: "les deux équipes perdront 16 points de cote" (Jan 2009 hotfix, JudgeHype). AzerothCore matches it exactly: the match is ended as a draw 46 min after the start (1 min preparation + 45 min) and both teams get −16 (ARENA_TIMELIMIT_POINTS_LOSS). Patch 5.1.0 later cut it to 25 minutes | `[CODE] game/Battlegrounds/Battleground.cpp:305-309`, `Arena.cpp:307-323`, `Battleground.h:286`; warcraft.wiki.gg/wiki/Arena | med-high |
| Preparation and gate opening | 60 s behind the gates with Arena Preparation 32727 (−100% spell cost, invisibility). When the gates open, AzerothCore resets every player's powers (`ResetAllPowers`: full mana, so pre-buff mana is free) and removes positive, non-permanent auras with 30 s or less left (invisibility excepted) | `[CODE] game/Battlegrounds/Battleground.cpp:590-615, 1216-1233`, [DBC] 32727 | high |
| Drinking | Out of combat only, seated; only conjured food/drink is usable in arenas (community report). Patch 2.4.0: "The benefits of drinking out of combat have been delayed while in the Arena. It will now take four seconds before the full benefit of the mana regeneration will come into effect." AzerothCore `spell_gen_arena_drink`: 0% at the first tick, 166% at the second, 133% at the third, then 100%. No 3.0–3.3 change found. After the gates open a priest can drink only when combat drops (behind a pillar); any damage or action stands him up | `[CODE] scripts/Spells/spell_generic.cpp:72-150`, [DBC] 43183, patch 2.4.0 notes | high |

## 12. Open questions and low-confidence items

| # | Item | What AzerothCore does | Why it is open | Conf. |
|---|---|---|---|---|
| 1 | **Dampening** | A flat −10% healing done in arenas (74410), on heals and PW:S/Sacred Shield absorbs, since patch 3.3.2 (Feb 2010) | The plan wants a growing dampening and calls it "not a 3.3.5 rule". A flat 10% *is* a 3.3.5a rule; only the growth is invented. Decide whether the config replaces the 10% or starts from it | high (data), decision needed |
| 2 | Improved Flash Heal crit | Not implemented (DUMMY 7997 with a Greater Heal/Penance mask, never read) | Retail: +4/7/10% Flash Heal crit on targets at or below 50% HP. Model AC (cost only) or retail on purpose | high (AC) |
| 3 | Renewed Hope crit spells | Greater Heal and Penance heals only (class mask 0x1000 / 0x10000) | The tooltip also names Flash Heal | high (AC) |
| 4 | Borrowed Time and Penance | Penance is hasted by the buff but does not consume it (dmg class NONE; the bolts are triggered and skip CAST-phase procs), so the next MAGIC spell also gets the haste | On retail Penance consumed it. [INFER] from code, not tested in a running server | med |
| 5 | Mass Dispel vs Ice Block | 39897 removes IMMUNE_SHIELD auras with a CalcDispelChance roll: 70% against Arcane Subtlety 2/2 | Retail 3.3.5 behaviour of Arcane Subtlety against Mass Dispel's mechanic dispel is not documented in the sources found | med |
| 6 | SW:D backlash basis | The non-crit hit damage after %-taken mods, before crit, resilience and absorbs | Retail text: "damage equal to the damage inflicted"; whether crits and resilience count was not found | med |
| 7 | PoM and absorbed hits | A fully absorbed hit does not trigger PoM (taken procs default to NORMAL/CRITICAL hit masks) | Retail behaviour not confirmed | med |
| 8 | Divine Aegis from triggered heals | PoM, Holy Nova and Glyph of PW:S heals never proc it (no NOT_A_PROC, no TRIGGERED_CAN_PROC on its row) | Retail behaviour not confirmed by the sources found | med |
| 9 | Glyph of PW:S heal | Focused Power and the arena −10% are applied a second time to the 20% heal (the absorb already had them) | [INFER] from SpellHealingBonusDone; small effect | med |
| 10 | Unrelenting Assault vs PW:S | The PW:S script ignores negative healing-done modifiers except the arena aura, so a priest under Unrelenting Assault shields at full strength | [INFER]; retail unknown | med |
| 11 | AoE vs stealth | Area spells ignore stealth when choosing targets (Holy Nova, Psychic Scream hit stealthed rogues) | A 2010 forum claim (MMO-C t=739157) that Arcane Torrent pulls rogues out of Vanish agrees with it; check that the engine's area targeting does the same | high (AC) |
| 12 | Pain Suppression on the GCD | DBC StartRecoveryTime 1500: on the GCD, so it cannot be used inside another spell's GCD | Worth a note because Inner Focus and Power Infusion are off the GCD and a bot may expect the same | high (DBC) |
| 13 | Arena drink ramp | 0% / 166% / 133% / 100% per tick in arenas | Taken from the AzerothCore script; retail numbers not cross-checked | med |
| 14 | Taste for Blood vs PW:S | A Rend tick fully absorbed by a shield still procs Taste for Blood (done procs default to NORMAL / CRITICAL / ABSORB hit masks) | A 2010 player claim ("when you have shield up his rend ticks cant proc tfb", AJ Feb 2010) says the opposite; pick one rule for the engine | med |
| 15 | Discipline flex points | The default uses the Feb 2010 armory pattern (Enlightenment 3, Divine Aegis 3, Renewed Hope 1, Grace 1, Silent Resolve 3, Mental Agility 2) | The captures are unattributed; the AJ curated 54/17/0 (Arterian) and Proletariat's differ by 5–6 points (§3.3). The split and the Holy 17 are certain | med |
| 16 | Race pick | Blood Elf (user decision) | Forum opinion favoured Blood Elf; the ladder sample of 31 top-5 disc priests was 14 Undead, 4 Blood Elf | med |
| 17 | Healing Focus | AzerothCore reduces each 500 ms pushback by 70% (Spell::Delayed, `Spell.cpp:8104+`); 100% (Focused Casting) removes it | The engine's AE_PUSHBACK_IMMUNE is a *chance* to ignore pushback, not a reduction of its length | high (AC) |
| 18 | Gear details | Enchants, Spellthread, the second trinket and the exact hit/haste split | Poorly sourced in 2010 posts; medium/low confidence | low |

## 13. Engine features needed

Engine state checked in `src/duelcore.h`, `src/combat.cpp`, `src/engine.cpp` (ABI 8) and `python/duelgym/stats.py` on 2026-10-09. "Exists" means the mechanic can be expressed with today's effect/aura types; "extend" means an existing type needs a new field or rule; "new" means a new effect, aura type or subsystem. Phase numbers refer to `docs/plan_priest_arena.md`.

### 13.1 Units, targeting and observation (phase 1)

| Mechanic | Needed for | Engine today | Work |
|---|---|---|---|
| 6 units per env | 3v3 RMP mirror | `DUEL_MAX_UNITS 4` | **new**: raise to 6 (arrays, snapshots, spawns 3 per gate) |
| Friendly target | every heal, PW:S, Pain Suppression, PI, Fear Ward, friendly Dispel Magic, Penance on a friend | targets are TGT_ENEMY / TGT_SELF / TGT_ENEMY_AOE only | **new**: TGT_FRIEND (ally or self) and TGT_ANY (Penance, Dispel Magic pick the effect by the target's side) |
| Action space: enemies 1–3, self, allies 1–2 | the plan's target head | 2 enemy targets | **new** (plan phase 1) |
| Party AoE heal | Holy Nova heal (10 yd), Prayer of Fortitude/Spirit (pre-buff) | TGT_ENEMY_AOE around the caster | **new**: TGT_ALLY_AOE around the caster |
| Ground-targeted AoE | Mass Dispel (30 yd range, 15 yd radius, up to 10 friends and 10 enemies) | AoE centred on the caster only | **new**: destination point (or approximate it on a chosen unit) |
| Max targets per AoE | Psychic Scream (5), Mass Dispel (10 + 10), Hymn of Hope (3 lowest mana) | every enemy in reach | **extend**: per-effect target cap and a "lowest mana %" selector |
| Weakened Soul on the target blocks PW:S | PW:S | `excl_aura` checks the caster only (Hypothermia) | **extend**: `excl_target_aura` (ExcludeTargetAuraSpell) |
| Observation for a healer | all comps | per-unit HP, auras, cooldowns | **extend**: ally HP/mana, ally debuff lists (Magic-dispellable count, MS/Wound flag), Weakened Soul timers, PoM holder and charges, Grace stacks, own absorbs per ally, dampening value |

### 13.2 Healing framework (phase 2)

| Mechanic | Needed for | Engine today | Work |
|---|---|---|---|
| Direct heal with base range + SP coefficient | Flash Heal, Penance bolts, Binding Heal (target + self), Greater Heal, Desperate Prayer, PoM, Holy Nova heal | EFF_HEAL_PCT (% of max HP only) | **new** EFF_HEAL with `base_min/max`, `coef` and crit |
| Heal crit | every heal | spell crit exists for damage | **extend**: heal crit ×1.5 (no resilience), Holy Specialization per school, Inner Focus +25%, Renewed Hope +2% per rank (Greater Heal/Penance on Weakened Soul targets) |
| Healing done % | Focused Power +4%, arena −10% (74410), the warrior's Unrelenting Assault −50% (64850, 6 s), the plan's dampening | — | **new**: per-unit `heal_done_pct` (product of all modifiers; the PW:S absorb uses only the largest positive one plus the arena aura, as in AC) |
| Healing taken, both signs | MS / Wound Poison −50% (strongest negative), Focused Will +5%/stack and Divine Hymn +10% (strongest positive) | `heal_taken_pct` keeps only the most negative modifier | **extend**: track the strongest positive too and multiply both |
| Caster-specific healing received | Grace (+3%/stack from that priest only) | — | **new** aura AE_MOD_HEAL_RECEIVED_FROM_CASTER |
| HoT with SP snapshot | Renew (5 ticks of 280 + 0.376 SP; the SP part snapshotted; Focused Power, the arena −10% and taken mods per tick), Hymn of Hope ticks (mana) | AE_PERIODIC_HEAL_PCT (% of max HP) | **new** AE_PERIODIC_HEAL with snapshot rules |
| Absorb with the AC PW:S formula | PW:S (`int(2230×1.15) + int(1.2068×SP×1.15)`, +4% Focused Power, −10% arena; +1%/rank Twin Disciplines if taken) | AE_ABSORB = value + coef × SP | **extend**: absorb-amount multipliers applied at cast (Focused Power, dampening; Unrelenting Assault ignored, as in AC) |
| Absorb from a proc amount | Divine Aegis (30% of each crit heal, adds to the existing one, cap 10000) | absorb amount fixed at apply | **new**: proc action "absorb = % of the triggering heal", stacking with a cap |
| Heal on shield cast | Glyph of PW:S (20% of the absorb) | — | **new** (PA_ heal from absorb amount) |
| Pushback immunity while shielded | PW:S | pushback only when damage after absorb > 0, never on DoT ticks (already matches AC) | exists |
| Channel on a friend or an enemy, hasted ticks | Penance (3 bolts, one at 0 s, period and duration × cast-speed; moves cancel; damage shortens by DelayedChannel) | AF_CHANNEL / SF_CHANNEL (Evocation), DelayedChannel already modelled | **extend**: channel target on either side, ticks triggering a heal or damage spell, initial tick |
| Charge-jump heal | Prayer of Mending (5 charges; heals the holder on a hit that is not fully absorbed; jumps to the lowest-HP% party member within 20 yd) | — | **new** |
| Mana: Spirit regen and Meditation | all mana use | `mp5_casting` / `mp5_not_casting` constants per class | exists (feed the priest numbers from the paperdoll); Hymn of Hope's +20% max mana is **new** (AE_MOD_MAX_POWER_PCT) |
| Mana cost modifiers at runtime | Power Infusion −20%, Inner Focus −100% next spell | costs are absolute numbers after static talents | **new**: AE_MOD_POWER_COST_PCT and a next-spell cost aura (AF_CONSUME_ON_ABILITY exists for the "next spell" part) |
| Energize % of max mana | Rapture (2.5% / 2%), Shadowfiend (5% per hit), Arcane Torrent mana (6%), Hymn of Hope (3%), Glyph of Shadowfiend (5%) | EFF_ENERGIZE with flat points | **extend**: percent-of-max mode |
| Drinking | mana between fights, out of combat only | — | **new** (low priority): seated, out of combat, AC arena ramp 0% / 166% / 133% / 100% |

### 13.3 Procs and talents (phase 2)

| Mechanic | Needed for | Engine today | Work |
|---|---|---|---|
| Proc on own heal crit | Divine Aegis, Inspiration | PE_DEAL_CRIT on damage | **extend**: heal events (PE_HEAL, PE_HEAL_CRIT), with the "triggered spell may proc only with NOT_A_PROC or TRIGGERED_CAN_PROC" rule |
| Proc on own heal (any) | Grace (Flash Heal, Greater Heal, Penance heal; one target at a time) | — | **extend**: PE_HEAL + AF_UNIQUE_TARGET (exists) |
| Proc on shield cast | Borrowed Time (+25% haste on the next MAGIC-class non-triggered spell; Penance hasted but not consuming it in AC) | AE_MOD_CAST_SPEED_PCT + AF_CONSUME_ON_ABILITY | exists, plus a "consumed by" filter (damage class MAGIC, not Penance) |
| Proc when a shield breaks, is dispelled or stolen | Rapture (12 s ICD with a 0.5 s window for several shields) | PE_ABSORB_BREAK (Shattered Barrier) | **extend**: also fire on dispel/steal removal; ICD window rule |
| Proc on shield hit with team buff | Renewed Hope (50% chance at 1/2: 63944 → 68066 −3% damage taken for the team, 15 s ICD) | PA_APPLY_AURA_SELF/TARGET | **extend**: apply to every ally |
| Proc on crit taken | Focused Will (−4% damage taken, +5% healing taken, 3 stacks, 8 s), Martyrdom (Focused Casting: no pushback, −20% interrupt duration) | PE_TAKE_DAMAGE | **extend**: "taken crit" condition; fully absorbed crits must not count |
| Static talents (default build) | Unbreakable Will (−30% stun/fear/silence duration), Silent Resolve (−30% dispel/steal chance on the priest's auras), Searing Light (+10% Smite/Holy Fire/Holy Nova/Penance damage), Divine Fury (casts −0.5 s), Healing Focus (−70% pushback on heals), Holy Specialization (+4% Holy crit), Mental Strength, Enlightenment, Meditation | AE_MECHANIC_DURATION_PCT, AE_MOD_SPELL_CRIT_PCT, static `dmg_mult` / `cast_ms`; AE_PUSHBACK_IMMUNE | exists, except two things: the caster-side dispel resistance (part of the new dispel roll), and Healing Focus, which in AC shortens each 500 ms pushback by 70% (`Spell.cpp:8104+`) while AE_PUSHBACK_IMMUNE is a chance to ignore it (**extend** with an amount mode) |

### 13.4 Cooldowns, control and dispels (phase 2)

| Mechanic | Needed for | Engine today | Work |
|---|---|---|---|
| Pain Suppression | −40% damage taken, +65% dispel resistance on the target, usable while stunned with the glyph | AE_MOD_DMG_TAKEN_ALL_PCT, SF_USABLE_STUNNED | **extend**: dispel resistance (AE_DISPEL_RESIST) |
| Power Infusion on an ally | +20% haste, −20% cost; exclusive with Bloodlust/Heroism/Arcane Power only | AE_MOD_CAST_SPEED_PCT | exists + the cost mod above + a friendly target |
| Fear Ward | next fear fails, 1 charge | AE_MECHANIC_IMMUNITY, charges field | **extend**: consume a charge when the immunity blocks something |
| Psychic Scream | 8 yd, 5 targets, 8 s fear, 2652 damage pool, fear DR (with Blind and Intimidating Shout), +25% run speed on the feared targets (second aura effect), hits stealthed units in range | AE_FEAR, AF_BREAK_ON_DAMAGE + break_threshold, DR_FEAR, TGT_ENEMY_AOE | exists + the target cap; check that AoE targeting ignores stealth as in AC |
| **Random dispel with a chance roll** | Dispel Magic (2 attempts), Mass Dispel (1 per unit), Spellsteal | EFF_DISPEL removes the first matching auras in aura order, no roll | **change**: uniform random pick; chance = 100 − caster's dispel-resist mods (Arcane Subtlety 30, Silent Resolve) − target's dispel resist (Pain Suppression 65); a failed roll uses the attempt; Glyph of Dispel Magic 3% heal |
| Mass Dispel vs Ice Block / Divine Shield | Mass Dispel | EFF_REMOVE_INVULN (Shattering Throw) | **extend**: reuse with the CalcDispelChance roll (70% vs Arcane Subtlety) and NO_IMMUNITIES reach |
| Shadowfiend | 15 s pet, 1.5 s shadow swings, 5% max mana per hit, can be killed / CC'd; glyph +5% if it dies | pets as AE_PERIODIC_TRIGGER auras (Water Elemental) | exists (as an aura); energize-on-hit **extend** |
| SW:D backlash | 1 s self DoT of the non-crit hit damage, cancelled by a killing blow; can break the priest's own Polymorph/Blind | — | **new** |
| Mana Burn | 2 s cast (Improved Mana Burn 2/2), burns min(10% target max mana, 20% own max mana), 0.5 damage per mana, removes fear/polymorph from the target (AC script) | — | **new** EFF_POWER_BURN |
| Inner Focus | off the GCD, next spell free and +25% crit | AF_CONSUME_ON_ABILITY | **extend** (cost and crit on the consuming spell) |
| Hymn of Hope / Divine Hymn | channels on the party | AF_CHANNEL | later |

### 13.5 Counters and arena rules (phases 1–2)

| Mechanic | Needed for | Engine today | Work |
|---|---|---|---|
| Spellsteal | Frost mage | — | **new** EFF_STEAL (random pick, chance roll, transfer with remaining amount/duration ≤ 120 s, caster change, Rapture hook); see `healer_counters.md` §1.6 |
| Wound Poison | Subtlety rogue | AE_MOD_HEAL_TAKEN_PCT (Mortal Strike), weapon-poison procs (Instant/Crippling) | exists (data: 21.43 PPM, −50% 15 s, Poison) |
| Arena −10% healing (74410) | every heal and PW:S/Divine Aegis amount in arena | — | **new** config (a fixed 10% that the plan's growing dampening can replace or add to) |
| Arena time limit | draws | hard time limit exists | exists (AC: 45 min of play, −16 rating each) |
| Gate opening | full mana, ≤ 30 s buffs purged | `arena_gates_open` (`engine.cpp:212-233`) | check the ≤ 30 s purge and the power reset |
| Arcane Torrent (mana) | the Blood Elf priest | the rogue's 25046 (8 yd silence 2 s, SILENCE DR, 120 s, off the GCD) | exists; the priest version needs the 6%-of-max-mana energize |
| Magic Resistance | the Blood Elf priest | AE_MOD_SPELL_HIT_TAKEN_PCT −2 (rogue `racial_magic_resistance`) | exists |

### 13.6 Data, class plumbing and fixes

- `CLASS_PRIEST` (5) in the enum, `BOT_PRIEST`, a rules file `data/rules/wotlk335/priest_disc.json` built from `priest_spells.json`, and a loadout block from `priest_loadout.json`.
- `python/duelgym/stats.py` `CLASS["priest"]`: melee_crit_base 3.1765, agi_per_crit 52.08 (0.0192% per Agi), spell_crit_base 1.2375, int_per_crit 166.67, dodge_base 3.4178, crit_to_dodge 1.00/1.15, dodge_cap 150.375940, parry_cap 0, k 0.9830, base_parry 0, regen_mp_per_spt 0.003345, crit_ratio_agi 0.000192.
- Give `unrelenting_assault_debuff` (warrior rules) its real second effect, MOD_HEALING_DONE_PERCENT −50, in place of the `MOD_HEAL_TAKEN_PCT 0` placeholder.
- Fix the rules-file `dispel` fields listed in §10.3 before the first dispel happens in training (four warrior debuffs and the Fireball DoT are wrongly Magic; Fingers of Frost and Brain Freeze are wrongly None).
- Tests: one exact-number test per mechanic (PW:S absorb with and without arena, Penance bolt, Renew tick snapshot, Divine Aegis stacking cap, dispel random pick + 70%/35% rolls, Spellsteal transfer, Wound Poison + MS not stacking, SW:D backlash cancelled by a kill).

## Sources

**Game data and server code (high confidence).**
- 3.3.5a client DBCs, build 12340, decoded with AzerothCore `DBCStructure.h`. Derived numbers only; no DBC file is in the repo.
- AzerothCore `azerothcore-wotlk`, HEAD 93927ec9477f (read only). Files cited inline: `scripts/Spells/spell_priest.cpp`, `spell_generic.cpp`, `spell_paladin.cpp`; `game/Spells/{Spell,SpellEffects,SpellInfo,SpellMgr,SpellInfoCorrections}.cpp`; `game/Spells/Auras/{SpellAuras,SpellAuraEffects}.cpp`; `game/Entities/{Unit/Unit,Unit/StatSystem,Player/Player}.cpp`; `game/Battlegrounds/{Battleground,Arena}.cpp`; and world-DB tables (effective rows after all SQL updates).

**2010 community sources.** Collected by a research sub-agent through Wayback captures and fetches. MMO-Champion threads were read through a summarizing fetch tool, so their quotes are paraphrase-safe but not byte-exact. No WotLK Classic (3.4.x) material was used.
- **ArenaJunkies rankings** (top-100 team spec tables; the 9 captures are listed in §3.1):
  - https://web.archive.org/web/20100210204902/http://www.arenajunkies.com:80/rankings/3v3/Priest
  - https://web.archive.org/web/20100526021538/http://www.arenajunkies.com:80/rankings/3v3/Rogue/Mage/Priest
  - https://web.archive.org/web/20100921083025/http://www.arenajunkies.com:80/rankings/3v3/Mage/Rogue/Priest
  - and the 2v2 / 5v5 / EU / US / Horde pages (Feb–Jul 2010).
- **AJ curated talent pages** (Arterian):
  - 54/17/0, https://web.archive.org/web/20100112112840/http://www.arenajunkies.com:80/talents/priest/54_17_0
  - 60/11/0, https://web.archive.org/web/20100523022501/http://www.arenajunkies.com:80/talents/priest/60_11_0/
- **AJ threads:**
  - t=150692 p3 (Grombringal's 60/11 paperdoll, Feb 2010): https://web.archive.org/web/20100209113319/http://www.arenajunkies.com:80/showthread.php?t=150692&page=3
  - t=150902 (Borrowed Time vs Grace): https://web.archive.org/web/20100220152420/http://www.arenajunkies.com:80/showthread.php?t=150902
  - t=150563 (off-pieces, rings): https://web.archive.org/web/20100208110206/http://www.arenajunkies.com:80/showthread.php?t=150563
  - t=149448 (resilience): https://web.archive.org/web/20100204094644/http://www.arenajunkies.com:80/showthread.php?t=149448
  - t=180763 (meta gem): https://web.archive.org/web/20100911081948/http://www.arenajunkies.com:80/showthread.php?t=180763
  - t=196377 p2 and t=192190 p2 (Mooncloth + haste off-pieces, gems): https://web.archive.org/web/20100918235911/http://www.arenajunkies.com:80/showthread.php?s=71b7854e496eecf3aeabba584edf6c1b&t=196377&page=2 , https://web.archive.org/web/20100918235823/http://www.arenajunkies.com:80/showthread.php?s=71b7854e496eecf3aeabba584edf6c1b&t=192190&page=2
  - t=199364 (stat priority): https://web.archive.org/web/20100827014621/http://www.arenajunkies.com:80/showthread.php?t=199364
  - t=152990 p2 (Arcane Torrent): https://web.archive.org/web/20100219215603/http://www.arenajunkies.com:80/showthread.php?t=152990&page=2
  - t=193963 p2: https://web.archive.org/web/20100918233524/http://www.arenajunkies.com:80/showthread.php?s=71b7854e496eecf3aeabba584edf6c1b&t=193963&page=2
- **MMO-Champion:**
  - t=690329 "Disc priest pvp talents" (Jan 2010): https://www.mmo-champion.com/threads/690329-Disc-priest-pvp-talents
  - TwistedPower starter guide t=660682 (updated May 2010): https://web.archive.org/web/20100826074048/http://www.mmo-champion.com:80/threads/660682-Priest-Guide-Starting-to-play-Disc-in-Arena
  - t=739157 (Arcane Torrent, Jul 2010): https://www.mmo-champion.com/threads/739157
  - t=702629 (Mar 2010): https://www.mmo-champion.com/threads/702629
- **Blue posts** (Zarhym 2 Feb 2010, Bornakk 4 Feb 2010, PvP healing change): https://web.archive.org/web/20100316154334/http://blue.mmo-champion.com:80/11/22748761863-pvp-healing-change.html
- **WoW Insider:**
  - "Spiritual Guidance: priest PvP 101" (4 Apr 2010): https://www.engadget.com/2010-04-04-spiritual-guidance-priest-pvp-101.html
  - "Blood Sport: Horde racials" (2 Mar 2010): https://www.engadget.com/2010-03-02-blood-sport-horde-racials.html
- **warcraft.wiki.gg:** Season 8, Patch 3.3.3, Arena (time limit history).
