# Frost Mage, WoW 3.3.5a (build 12340): research for the 1v1 duel simulator

The target is a level-80 **Human** Frost mage at the end of Arena Season 8 (Wrathful Gladiator, ICC era). Most numbers were read directly from 3.3.5a game data, and every value carries a confidence tag and a source. Two companion files hold the same data in machine-readable form (kept locally, not published: see `README.md`):
- `mage_loadout.json`: talents, glyphs, gear, buffs, paperdoll.
- `mage_spells.json`: 38 spells and auras, with the raw DBC fields plus rules.

**Confidence legend.**
- **high**: read from 3.3.5a client data (DBC) or AzerothCore code/DB.
- **med**: an AzerothCore approximation of a hidden retail value, or community consensus from 2010.
- **low**: a single source, or unverified.

## 0. TL;DR

| Topic | Choice | Conf. |
|---|---|---|
| Race | Human (The Human Spirit +3 % Spirit; Every Man for Himself = PvP trinket on a 2 min cooldown shared with the Medallion) | high |
| Talents | **20/0/51 "S8 standard"**: Arcane Subtlety 2, Arcane Focus 3, Arcane Fortitude 3, Magic Absorption 2, Magic Attunement 2, Spell Impact 2, Focus Magic 1, Improved Counterspell 2, Torment the Weak 3, plus deep Frost with Shattered Barrier, Cold as Ice, Brain Freeze 3, Piercing Ice 2 and Chilled to the Bone 5. No Precision. | high (AJ 2010) |
| Glyphs | Major: **Ice Barrier, Polymorph, Evocation**. Minor: **Slow Fall, Fire Ward, Frost Ward** | high (AJ 2010) |
| Armor | **Ice Armor vs the warrior** (melee); Mage Armor in the mage mirror; Molten Armor not used | med-high |
| Gear | Full Wrathful set, haste off-pieces with an Ascendancy (hit) neck, Relentless hit ring, Blade of Celerity + Compendium, Piercing Touch wand. Chaotic Skyflare meta, Runed / Reckless / Mysterious gems | high (items), med (exact BiS choices) |
| Paperdoll, buffed (AI + Ice Armor) | 27,103 HP, 19,698 mana, 3298 SP, 19.12 % crit, 4.19 % hit (110), 12.66 % haste (415), 1421 resilience (15.07 % / 33 % / 30.15 %), 5392 armor, 4.39 % dodge | high |
| Frost Nova and damage | Breaks once cumulative damage taken reaches a threshold: **2652 at caster level 80** in AzerothCore (+20 % with the glyph). The exact retail value is hidden | med |
| Blink | 20 yd forward, on the GCD (hasted), 15 s cooldown; removes stun- and root-mechanic effects and grants 1 s immunity to them; usable while stunned | high |

## 1. Sources and method

1. **3.3.5a client DBCs.** I pulled `Spell.dbc`, `SpellRange`, `SpellDuration`, `SpellCastTimes`, `SpellRadius`, `Talent`, `TalentTab`, `SpellItemEnchantment`, `SpellItemEnchantmentCondition`, `GemProperties`, `ItemSet` and `GlyphProperties`.
   - Decoding used AzerothCore's `DBCStructure.h` / `DBCfmt.h` layouts.
   - This is the authority for every base value, cast time, cooldown, mana %, range, radius, duration, mechanic, proc flag and DBC spell-power coefficient.
2. **AzerothCore** (`azerothcore-wotlk`, read only). The 3.3.5a server rules:
   - World DB tables: `player_class_stats`, `player_race_stats`, `gtCombatRatings`, `gtChanceToSpellCrit(Base)`, `gtRegenMPPerSpt`, `item_template`, `spell_bonus_data`, `spell_proc`, `pet_levelstats`, `creature_classlevelstats`.
   - Code: `StatSystem.cpp`, `Player.cpp`, `Unit.cpp`, `Spell.cpp`, `SpellInfo.cpp`, `SpellMgr.cpp`, `SpellAuras.cpp`, `SpellAuraEffects.cpp`, `SpellInfoCorrections.cpp`, `scripts/Spells/spell_mage.cpp`, `scripts/Pet/pet_mage.cpp`.
   - I grepped the post-dump SQL updates (June–October 2026) for every spell and item ID used here. There are no relevant changes.
3. **2010-era community sources** (via a research sub-agent, Wayback snapshots): ArenaJunkies (AJ) talent threads, the official AJ Standard Frost page, the AJ Mage FAQ, the hit-cap thread, and threads on armor and race. The agent decoded the Armory and Wowhead talent strings, and I verified the S8 build string against `Talent.dbc` myself (exact match).
4. **Later 3.3.5a guides:** legacy-wow.com ?p=15669.
5. **Wiki and DB cross-checks:**
   - warcraft.wiki.gg patch histories (Fingers of Frost, Resilience, Ice Block, Frostbite).
   - wotlkdb.com (3.3.5a aowow) tooltips.
   - wowhead.com/wotlk tooltips. This is WotLK **Classic** data, used only as a cross-check and flagged where relevant.
6. **Gear cross-check.** A gear sub-agent cross-checked items against wotlkdb 3.3.5a tooltips. I recomputed all totals independently with `paperdoll_mage.py` and they match exactly.

WotLK Classic (3.4.x) material is flagged wherever it is used. The warcrafttavern Classic PvP builds (Precision / Improved Blizzard / Enduring Winter 3) **do not** match any 2010 source.

## 2. Race and level-80 base stats (Human)

| Item | Value | Source | Conf. |
|---|---|---|---|
| Naked base stats (Human mage, L80) | Str **36**, Agi **43**, Sta **59**, Int **181**, Spi **174** (179 after The Human Spirit +3 %) | AzerothCore `player_class_stats` row (8,80,…) plus `player_race_stats` Human offsets (0,0,0,0,0) | high |
| Base health / base mana | **6963 / 3268** | `player_class_stats` | high |
| Stamina → HP | First 20 Sta give 1 HP each, every further point gives 10: `HP = 6963 + item HP + min(Sta,20) + 10·max(Sta−20,0)` | `Player::GetHealthBonusFromStamina` | high |
| Intellect → mana | First 20 Int give 1 mana each, every further point gives 15: `mana = 3268 + min(Int,20) + 15·max(Int−20,0)` | `Player::GetManaBonusFromIntellect` | high |
| Intellect → spell crit | 0.006 % per Int (**166.67 Int per 1 %**). Base spell crit **0.9075 %** | gtChanceToSpellCrit[779] = 0.00006; gtChanceToSpellCritBase[7] = 0.009075 | high |
| Rating per 1 % at L80 | Spell hit **26.232**, spell crit **45.906**, spell haste **32.79**, resilience **94.2712**, dodge 45.25, defense 4.92 per skill point, ArPen 13.996. The class scalar is 1.0 for every one except ArPen (1.1) | gtCombatRatings.dbc row 80 / gtOCTClassCombatRatingScalar | high |
| Resilience | Crit chance taken −R/94.27 %. A crit's damage −min(2.2 × that, **33 %**). All damage from players and pets −min(**2.0** × that, 100 %) | `Unit.h` GetSpellCritDamageReduction(2.2,33) / GetSpellDamageReduction(2.0,100). Wiki history: 3.0.3 set 2.2×/33 %; 3.2.0 added the damage component at 1× and +15 % rating cost; the 2010-01-20 hotfix doubled it to 2× | high |
| Spell hit vs players | 96 % base at equal level (4 % miss). Cap = 4 % = 105 rating. The default gear has 110; with Precision 3/3 the cap would drop to 27 rating | `WorldObject::MagicSpellHitResult` | high |
| Agility → dodge / armor | Dodge = 3.6587 % + 0.01704 % per Agi (diminishing applies only to bonus agility). Armor +2 per Agi | `Player::GetDodgeFromAgility` (mage constants) / `UpdateArmor` | high |
| Racials | **The Human Spirit** (20598): Spirit +3 %. **Every Man for Himself** (59752): removes all stuns, roots, snares, fears and polymorphs; 2 min cooldown shared with PvP trinkets. Weapon specs, Diplomacy and Perception are irrelevant | Spell.dbc | high |

## 3. Talent build: 20/0/51 "S8 standard"

**What it is and how confident I am.**
- It is the build Marlo posted on 3 Jan 2010 (Armory `tal=23032022010203000000000000000000000000000000000000000000003533203210203100232102231151`). Raystigz re-posted it on 7 May 2010, during Season 8, as "the one that is being used by everyone" (Wowhead `#ofcbrzMcZZAIbGobu0fdMfkt:jhmVzc`). I decoded the Armory string against `Talent.dbc` order (Arcane 30, Fire 28, Frost 28 talents) and it matches this table exactly. Tier and prerequisite rules also pass.
- In AJ mage-forum signatures from Jan–Apr 2010, 17 of 19 deep-frost posters ran 20/0/51, and 2 ran 19/0/52. I found **no** 17/0/54 or 18/0/53 sources.
- Confidence: high.

**Never taken in 2010 PvP:** Precision (hit came from gear), Frost Channeling, Improved Blizzard, Frozen Core.

**1v1 relevance flags.** CORE = the Shatter / Frozen / Deep Freeze engine. HIGH = matters a lot in a duel.

| Tree / tier | Talent | Rank | Spell ID (taken rank) | 1v1 relevance (vs warrior / mirror) |
|---|---|---|---|---|
| Arcane T1 | **Arcane Subtlety** | 2/2 | 12592 | mirror: 30% chance to resist enemy Spellsteal/dispels on your Ice Barrier, Icy Veins, Mana Shield, Arcane Intellect (AzerothCore CalcDispelChance); none vs warrior |
| Arcane T1 | **Arcane Focus** | 3/3 | 12840 | med: +3% hit for Counterspell/Polymorph (arcane) and -3% arcane mana cost |
| Arcane T2 | **Arcane Fortitude** | 3/3 | 54659 | HIGH vs warrior: +150% of Intellect as armor (~1671 armor buffed) |
| Arcane T2 | **Magic Absorption** | 2/2 | 29444 | mirror: +79 resistance to Fire/Nature/Frost/Shadow/Arcane at L80 (AzerothCore per-level formula; the tooltip says 1 per level), which helps partial resists vs an enemy mage; 2% mana on full resists. Useless vs physical warrior damage |
| Arcane T3 | **Magic Attunement** | 2/2 | 12606 | med: +6 yd range on Counterspell and Polymorph (36 yd) |
| Arcane T3 | **Spell Impact** | 2/3 | 12467 | med: +4% Ice Lance / Cone of Cold / Fire Blast / Arcane Explosion damage |
| Arcane T3 | **Focus Magic** | 1/1 | 54646 | none in 1v1 (cannot be cast on self); filler to reach tier 4 |
| Arcane T4 | **Improved Counterspell** | 2/2 | 12598 | mirror HIGH (4 s silence + 8 s lockout); vs warrior the silence does not stop PreventionType=PACIFY abilities |
| Arcane T4 | **Torment the Weak** | 3/3 | 55340 | HIGH: +12% Frostbolt/FFB/Fireball vs snared targets (Frostbolt keeps the target snared) |
| Frost T1 | **Frostbite** | 3/3 | 12497 | HIGH: 15% freeze on chill (incl. Ice Armor chill on every melee hit) -> Frozen -> Shatter/Ice Lance x3/Deep Freeze; also linked FoF proc |
| Frost T1 | **Improved Frostbolt** | 5/5 | 16766 | HIGH: -0.5 s Frostbolt cast |
| Frost T1 | **Ice Floes** | 3/3 | 55094 | HIGH: -20% CD Frost Nova (20 s), CoC (8 s), Ice Block (4 min), Icy Veins (2:24) |
| Frost T2 | **Ice Shards** | 3/3 | 15047 | HIGH: frost crits x2.0 (x2.09 with Chaotic meta) |
| Frost T2 | **Frost Warding** | 2/2 | 28332 | HIGH vs warrior with Ice Armor: Ice Armor 930 -> 1395 armor; ward reflect (mirror) |
| Frost T2 | **Permafrost** | 3/3 | 12571 | HIGH: chills +3 s, +10% slow, -20% healing taken (Frostbolt 60%/12 s with CttB) |
| Frost T3 | **Piercing Ice** | 2/3 | 12952 | HIGH: +4% Frost damage (aura multiplier) |
| Frost T3 | **Icy Veins** | 1/1 | 12472 | HIGH: +20% cast speed, pushback immunity 20 s (off GCD) |
| Frost T4 | **Arctic Reach** | 2/2 | 16758 | HIGH: Frostbolt/Ice Lance/Deep Freeze 36 yd, Frost Nova/CoC 12 yd radius (kiting a warrior) |
| Frost T4 | **Shatter** | 3/3 | 12983 | CORE: +50% crit vs Frozen / with FoF (applied after resilience) |
| Frost T5 | **Cold Snap** | 1/1 | 11958 | HIGH: resets Nova/Block/Barrier/Deep Freeze/IV/pet |
| Frost T6 | **Cold as Ice** | 2/2 | 55092 | HIGH: Ice Barrier 24 s, Cold Snap 6:24, Water Elemental 2:24 |
| Frost T6 | **Winter's Chill** | 3/3 | 28593 | med: +3% Frostbolt crit, up to +5% crit debuff on the target |
| Frost T7 | **Shattered Barrier** | 2/2 | 54787 | HIGH vs warrior: barrier break = 8 s AoE freeze -> Deep Freeze/shatter setup (separate root DR from Frost Nova) |
| Frost T7 | **Ice Barrier** | 1/1 | 11426 | HIGH: 3300 + 0.8068 SP absorb (x1.3 glyph), no pushback |
| Frost T8 | **Empowered Frostbolt** | 2/2 | 31683 | HIGH: +10% SP coefficient, -0.2 s cast |
| Frost T8 | **Fingers of Frost** | 2/2 | 44545 | CORE: 15% on chill casts -> 2 charges of 'target is Frozen' |
| Frost T9 | **Brain Freeze** | 3/3 | 44549 | low-med: 15% instant free Fireball/FFB (fire nuke vs frost-resist targets; mobile damage) |
| Frost T9 | **Summon Water Elemental** | 1/1 | 31687 | HIGH: Freeze (8 s root, shared DR with Frost Nova) + Waterbolt damage |
| Frost T9 | **Enduring Winter** | 1/3 | 44557 | low: +5 s pet duration (50 s); Replenishment proc |
| Frost T10 | **Chilled to the Bone** | 5/5 | 44571 | HIGH: +5% Frostbolt/Ice Lance/FFB, +10% slow |
| Frost T11 | **Deep Freeze** | 1/1 | 44572 | CORE: 5 s stun on Frozen/FoF target (controlled-stun DR, not broken by damage) |

Point check: Arcane 20 (T1 5, T2 5, T3 5, T4 5) and Frost 51. Tier gates pass: Deep Freeze needs 50 points in Frost above it, and the build has 50.

**How the build changes the numbers** (all computed in §8):
- Frostbolt casts in 2.3 s before haste, uses a 0.957 SP coefficient, and has 36 yd range. Its snare is 60 % for 12 s and reduces healing taken by 20 %.
- Damage multipliers on Frostbolt: Piercing Ice ×1.04, Chilled to the Bone ×1.05, and Torment the Weak ×1.12 against snared targets.
- Ice Lance gets ×1.04 from Piercing Ice, ×1.04 from Spell Impact, ×1.05 from Chilled to the Bone, and ×3 vs a Frozen target.
- Cooldowns: Frost Nova 20 s, Cone of Cold 8 s, Ice Block 4 min, Icy Veins 2:24, Ice Barrier 24 s, Cold Snap 6:24, Water Elemental 2:24 (the pet lasts 50 s).
- Mana: Arcane Focus cuts Arcane spell costs by 3 %; no other cost reductions apply.
- Shatter adds +50 % crit against Frozen targets. Fingers of Frost procs at 15 %, rising to about 27.75 % with the linked Frostbite proc.

### Alternatives (brief)

| Build | Difference from the default | Source / confidence |
|---|---|---|
| **Arcane Concentration variant** 20/0/51 | Arcane Concentration 3 replaces Arcane Fortitude 3. Frost Warding 1 and Piercing Ice 3. String `tal=23002322010203000000000000000000000000000000000000000000003533103310203100232102231151` | Morgasaurus, 5 Jan 2010. Identical to the legacy-wow 3.3.5a guide. AJ, June 2010: "most high rated mages use Concentration but … fort is better especially vs hunter teams." Med-high |
| AJ official "Standard Frost (2v2/3v3)" page | Arcane: Subtlety 2, Focus 3, Magic Absorption 2, Arcane Concentration 3, Magic Attunement 1, Spell Impact 3, Focus Magic 1, Improved Counterspell 2, Torment the Weak 3. Frost: core + Frost Warding 2, Piercing Ice 3, Enduring Winter 2, Chilled to the Bone 3 | mcjagger1, Jan–Apr 2010. Med (the author said he did not use it himself) |
| RMP variant | Piercing Ice 2, Improved Cone of Cold 2, Enduring Winter 2, Chilled to the Bone 4; no Frost Warding | Spiderr, Jan 2010. Med-low |
| Arctic Winds "damage" builds | Arctic Winds 5/5 (+5 % Frost damage, −5 % chance to be hit by melee and ranged) in place of Shattered Barrier (a 2016 guide) or Ice Floes (Thufirlol, Jan 2010) | Low. **Worth testing for a pure 1v1 vs warrior.** |
| WotLK Classic guide builds (warcrafttavern) | Precision 3, Improved Blizzard 1, Brain Freeze 1, Enduring Winter 3; no Piercing Ice or Cold as Ice | Classic 3.4 only; not 3.3.5a practice |

**Reasons the 2010 sources gave for the flex points:**
- Magic Attunement over a third point of Spell Impact: "an extra 3 yards on CS/poly".
- One point of Enduring Winter is enough. Glyph of Eternal Water was never used, because the pet loses Freeze.
- Frost Warding is "one of our best talents" with Ice Armor against melee.
- Precision was skipped because of gear hit. The AJ FAQ says to aim for 4 % minimum and 6 % preferred.

## 4. Glyphs (3 major, 3 minor)

The default set comes from the glyph part of Raystigz's May-2010 AJ link, and Morgasaurus's January-2010 post lists the same majors. Glyph effects and IDs below are from `GlyphProperties.dbc` and `Spell.dbc`.

| Slot | Glyph | Aura spell (GlyphProperties ID) | 3.3.5a effect | Notes | Conf. |
|---|---|---|---|---|---|
| Major | **Glyph of Ice Barrier** | 63095 (700) | Ice Barrier absorbs 30 % more. AzerothCore applies it to both the base and the SP part: 5960 → **7749** at 3298 SP | "Mandatory" in every 2010 source | high |
| Major | **Glyph of Polymorph** | 56375 (329) | Polymorph also removes all damage-over-time effects from the target | Stops your own or allied DoTs from breaking the sheep. Near-useless in a pure 1v1 unless Frostfire Bolt's DoT is on the target | high |
| Major | **Glyph of Evocation** | 56380 (315) | Evocation also restores 15 % of max health per 2 s tick, 60 % in total | The usual third major | high |
| Minor | Glyph of Slow Fall | 57925 (451) | Slow Fall needs no reagent | – | high |
| Minor | Glyph of Fire Ward | 57926 (446) | +5 % chance to reflect Fire spells while Fire Ward is up | Mirror / caster utility | high |
| Minor | Glyph of Frost Ward | 57927 (447) | +5 % chance to reflect Frost spells while Frost Ward is up | Pairs with Frost Warding (30 % negate) in the mage mirror | high |

**Situational majors.**
- **Icy Veins (56374)** removes all movement-slowing and cast-slowing effects on use. The AJ 3.2 FAQ calls it "top tier" for duels and for comps without a dispeller. It is the best swap against a warrior, because it removes Hamstring and Piercing Howl.
- Mana Gem (56367): +40 % mana from gems.
- Water Elemental (56373): −30 s on the summon's cooldown.
- Blink (56365): +5 yd.
- Frost Nova (56376): +20 % damage threshold before the root breaks.
- Ice Block (56372): Ice Block resets Frost Nova.

**Not used in PvP.**
- Frostbolt (56370) removes the snare.
- Eternal Water (70937) costs the pet its Freeze.
- Ice Lance (56377) gives ×4 only against higher-level targets.
- Deep Freeze (63090) (+10 yd): no 2010 source used it.

## 5. Gear: Season 8 pure-PvP best in slot

The default is the **all-Wrathful haste set** with 1H + off-hand. The neck is the Ascendancy (hit) version: the S8 build has no Precision, so the 4 % hit cap has to come from gear (60 + 50 = 110 rating = 4.19 %). Every item, gem, enchant and socket bonus below was verified in AzerothCore `item_template.sql` and the 3.3.5a `SpellItemEnchantment`/`GemProperties` DBCs. A grep of the post-dump SQL updates found no changes to these rows. Stat totals were computed twice (gear sub-agent script and my own `paperdoll_mage.py`) and match exactly.

| Slot | Item ID | Name | ilvl | Stats | Sockets → bonus | Gems | Enchant (enchant ID) |
|---|---|---|---|---|---|---|---|
| Head | 51465 | Wrathful Gladiator's Silk Cowl | 270 | 182 SP, 195 Sta, 87 Int, 98 crit, 98 res, 293 armor | meta + red → +8 res (3821) ✓ | Chaotic Skyflare Diamond + Runed Cardinal Ruby | Arcanum of Dominance (3797): +29 SP, +20 res |
| Neck | 51335 | Wrathful Gladiator's Pendant of **Ascendancy** | 264 | 106 SP, 103 Sta, 46 Int, **60 hit**, 60 res | – | – | – |
| Shoulder | 51467 | Wrathful Gladiator's Silk Amice | 270 | 140 SP, 145 Sta, 64 Int, 77 crit, 85 res, 271 armor | yellow → +6 Sta (2868) ✓ | Reckless Ametrine | Inscription of Dominance (3794): +23 SP, +15 res |
| Back | 51332 | Wrathful Gladiator's Cloak of Subjugation | 264 | 106 SP, 103 Sta, 46 Int, 60 haste, 60 res, 177 armor | – | – | Spell Piercing (3243): +35 pen |
| Chest | 51463 | Wrathful Gladiator's Silk Raiment | 270 | 182 SP, 195 Sta, 87 Int, 98 crit, 114 res, 361 armor | red + yellow → +9 Sta (3307) ✓ | Runed Cardinal Ruby + Reckless Ametrine | Exceptional Resilience (3245): +20 res |
| Wrist | 51339 | Wrathful Gladiator's Cuffs of Alacrity | 264 | 106 SP, 103 Sta, 46 Int, 60 haste, 60 res, 155 armor | – | – | Superior Spellpower (2332): +30 SP |
| Hands | 51464 | Wrathful Gladiator's Silk Handguards | 270 | 140 SP, 145 Sta, 64 Int, 77 crit, 85 res, 225 armor; Polymorph pushback −50 % (44301) | blue → +5 SP (2872) ✓ | Mysterious Dreadstone | Exceptional Spellpower (3246): +28 SP |
| Waist | 51337 | Wrathful Gladiator's Cord of Alacrity | 264 | 132 SP, 137 Sta, 61 Int, 72 haste, 80 res, 199 armor | blue (+ buckle) → +5 SP (2872) ✓ | Mysterious Dreadstone + Runed Cardinal Ruby (buckle) | Eternal Belt Buckle (3729) |
| Legs | 51466 | Wrathful Gladiator's Silk Trousers | 270 | 182 SP, 195 Sta, 87 Int, 98 crit, 114 res, 316 armor | red + blue → +7 SP (2770) ✓ | Runed Cardinal Ruby + Mysterious Dreadstone | Sapphire Spellthread (3721): +50 SP, +30 Sta |
| Feet | 51338 | Wrathful Gladiator's Treads of Alacrity | 264 | 132 SP, 137 Sta, 61 Int, 72 haste, 80 res, 243 armor | yellow → +4 res (2878) ✓ | Reckless Ametrine | Tuskarr's Vitality (3232): +15 Sta, +8 % run speed |
| Ring 1 | 51336 | Wrathful Gladiator's Band of Dominance (Unique) | 264 | 106 SP, 103 Sta, 46 Int, 60 crit, 60 res | – | – | – |
| Ring 2 | 42118 | Relentless Gladiator's Band of Ascendancy (Unique) | 245 | 89 SP, 86 Sta, 38 Int, **50 hit**, 50 res | – | – | – |
| Trinket 1 | 51377 | Medallion of the Alliance | 264 | 153 res; use PvP trinket 42292, 2 min, category 1182 (shared with EMFH) | – | – | – |
| Trinket 2 | 42137 | Battlemaster's Ruination | 245 | 150 SP; use +4608 max HP for 15 s (67596), 3 min | – | – | – |
| Main hand | 51398 | Wrathful Gladiator's Blade of Celerity | 277 | 836 SP, 99 Sta, 66 Int, 58 haste, 58 res | blue → +5 SP (3596) ✓ | Mysterious Dreadstone | Mighty Spellpower (3834): +63 SP |
| Off hand | 51407 | Wrathful Gladiator's Compendium | 270 | 111 SP, 109 Sta, 48 Int, 63 haste, 63 res | – | – | none: held-in-off-hand items cannot be enchanted in 3.3.5a |
| Wand | 51531 | Wrathful Gladiator's Piercing Touch | 264 | 60 SP, 58 Sta, 26 Int, 34 res, 43 pen | – | – | – |

**Gems.**
- Meta: **Chaotic Skyflare Diamond** 41285, +21 crit and +3 % crit damage. It needs at least 2 blue gems (condition 142); the 4 purple Mysterious Dreadstones count.
- Red: **Runed Cardinal Ruby** 40113, +23 SP.
- Orange: **Reckless Ametrine** 40155, +12 SP, +10 haste.
- Purple: **Mysterious Dreadstone** 40135, +12 SP, +13 spell pen.

All socket bonuses are active. Spell pen = 35 (cloak) + 43 (wand) + 4 × 13 = **130**, which cancels a Frost resistance aura or totem plus Mark of the Wild.

**Set bonus.** Wrathful Gladiator's Regalia, itemset 779 "Gladiator's Regalia" (5/5):
- 2 pieces: +100 resilience (56509) and +29 SP (71852).
- 4 pieces: Polymorph cast −0.15 s (44302) and +88 SP (71860).

**Gear totals.** Gear + gems + enchants + socket bonuses + set bonus: 3298 SP, 1973 Sta, 873 Int, 1421 resilience, 529 crit, **415 haste, 110 hit**, 130 spell pen, 2240 armor.

**Where sources disagree.**
- Haste vs crit off-pieces: 3.3-era guides (mmo-champion S7, Warcraft Tavern for Classic) favour haste. The crit variant is listed below.
- Spell-pen Grimoire vs haste off-hand.
- Earthen Leg Armor vs Sapphire Spellthread.
- Many "BiS" lists mix in ICC PvE pieces.

**Alternatives** (all IDs verified):

| Variant | Swap | Net effect |
|---|---|---|
| Haste neck (only with Precision 3/3) | Pendant of Subjugation 51333 (60 haste) | +60 haste, −60 hit |
| 6 % hit (the 2010 'preferred' level) | Cloak of Ascendancy 51334 instead of Subjugation | 170 hit = 6.48 %, −60 haste |
| Crit off-set | Pendant/Cloak/Cuffs/Cord/Treads **of Dominance** (51331/51330/51329/51327/51328), Mageblade 51399, Endgame 51396, Touch of Defeat 51410 | Same SP/Sta/Int/res; crit 1008, haste 30, pen 87 |
| Staff | Wrathful Gladiator's Combat Staff 51401 (277) + Greater Spellpower (3854, +81 SP) | −66 SP, +57 Sta, +18 haste, +18 res |
| Spell-pen off-hand | Grimoire 51408 (79 pen) + Wand of Alacrity 51451 | pen 140, haste 446 |
| Human trinket choice | 2× Battlemaster's Ruination instead of the Medallion (EMFH already provides the trinket effect) | +150 SP, −153 res |
| PvE pieces in some S8 lists | Ashen Band of Endless Destruction 50398, Charred Twilight Scale 54588/54572, Dislodged Foreign Object 50348/50353 | not default |

**Profession-only perks** (optional, not in the default):
- Enchanting: 2 × Ring – Greater Spellpower (3840), +23 SP each.
- Inscription: Master's Inscription of the Storm (3838), +70 SP, +15 crit.
- Tailoring: Lightweave Embroidery (3722), 35 % chance on spell hit for +295 SP for 15 s, 45 s internal cooldown.
- Leatherworking: Fur Lining – Spell Power (3758), +76 SP.
- Blacksmithing: bracer and glove sockets (3717/3723).
- Jewelcrafting: 3 Dragon's Eyes (+39 SP / +34 haste / +34 res / +43 pen).
- Engineering: Hyperspeed Accelerators (3604), +340 haste for 12 s, 1 min cooldown; Nitro Boosts; Springy Arachnoweave.
- Mining: Toughness. Skinning: Master of Anatomy.

## 6. Self-buffs used in a duel

| Buff | Spell | Effect (3.3.5a) | Mana (base / talented) | Used when |
|---|---|---|---|---|
| **Arcane Intellect** (or Arcane Brilliance 43002) | 42995 | +60 Intellect, which is +900 mana and +0.36 % crit. Lasts 30 min | 1013 / 982 | Always |
| **Ice Armor** (default vs warrior) | 43008 | +930 armor, raised to **1395** by Frost Warding 2/2. +40 Frost resistance, raised to 60. Every melee hit taken (white or special) applies Chilled (7321) to the attacker; the DBC proc chance is 100 %. Chilled: −30 % run speed, +25 % swing time, 5 s. With talents it becomes −50 % run speed, +25 % swing time, −20 % healing taken, 8 s. Chilled counts as a chill effect, so it can trigger Frostbite (15 %) and Fingers of Frost (15 %) | 784 / 784 | Against melee. 2010 advice: "mage armor against casters, ice armor against melee" (AJ advice to switch to Ice/Frost Armor when trained by melee). Med-high |
| **Mage Armor** (default in the mirror) | 43024 | +40 resistance to all magic schools. 50 % of mana regen continues while casting. Harmful **Magic** effects last 50 % shorter: Polymorph, Frost Nova, Frostbolt snare, Deep Freeze, silences | 849 / 823 | Against casters and in the mage mirror. The default arena armor in S7/S8 |
| Molten Armor (not used) | 43046 | −5 % chance to be crit by melee and spells. Crit rating equal to 35 % of Spirit (+62 here). 170 Fire damage to melee attackers, which AzerothCore applies on white swings only | 915 / 915 | Rejected by 2010 PvP mages: its damage-on-hit breaks your own Polymorph on a melee who is hitting you |
| Frost Ward / Fire Ward (optional, situational) | 43012 / 43010 | Absorb 1950 (+0.8068 × SP in AzerothCore) Frost or Fire damage. 30 % negate chance with Frost Warding 2/2, plus 5 % reflect with the glyph. 30 s shared cooldown | 457 / 522 | Mirror only (Frost Ward) |

Armor spells are mutually exclusive.

## 7. Final paperdoll

Computed with AzerothCore's stat code (`StatSystem.cpp`) for the §5 loadout and the §3 talents. Only Arcane Fortitude 3/3 and Frost Warding 2/2 touch the sheet; Precision is not in the build. The buffed columns include Arcane Intellect (+60 Int).

| Stat | Unbuffed | Self-buffed default vs warrior (Arcane Intellect + **Ice Armor**) | Mirror: AI + Mage Armor | Alt: AI + Molten Armor |
|---|---|---|---|---|
| Strength / Agility / Stamina | 36 / 43 / 2032 | 36 / 43 / 2032 | same | same |
| Intellect / Spirit | 1054 / 179 | **1114** / 179 | 1114 / 179 | 1114 / 179 |
| Health | **27,103** | 27,103 | 27,103 | 27,103 |
| Mana | **18,798** | **19,698** | 19,698 | 19,698 |
| Spell power | **3298** | 3298 | 3298 | 3298 |
| Spell crit | 529 rating → **18.76 %** | **19.12 %** (Frostbolt 22.12 % with Winter's Chill) | 19.12 % | 591 rating (+62 from Spirit) → **20.47 %**; you are crit 5 % less |
| Spell hit | 110 rating → **4.19 %**, so 0 % miss vs L80 players (Arcane spells get +3 % from Arcane Focus) | same | same | same |
| Haste | 415 rating → **12.66 %**: Frostbolt 2.041 s, GCD 1.331 s | same | same | same |
| Resilience | **1421** → 15.07 % crit-chance reduction, **33.0 %** (capped) crit-damage reduction, **30.15 %** player-damage reduction | same | same | same |
| Spell penetration | 130 | 130 | 130 | 130 |
| Armor | **3907** (items 2240 + Agi 86 + Arcane Fortitude 1581) | **5392** (+60 Int → AF 1671; Ice Armor 930 × 1.5 = 1395) | 3997, plus +40 to all magic resistances | 3997 |
| Dodge | **4.39 %** (sheet = effective) | 4.39 % | 4.39 % | 4.39 % |
| Mana regen (outside 5 s rule / while casting) | 19.4 / 0 per s | 20.0 / 0 per s | 20.0 / **10.0** per s | 20.0 / 0 per s |

## 8. Spell data (max rank at level 80)

Every number in this section was read from the 3.3.5a client `Spell.dbc` (12340) and scaled to a level-80 caster with AzerothCore's `SpellEffectInfo::CalcValue` rule. Coefficients come from the DBC `EffectBonusMultiplier` and are cross-checked against AzerothCore `spell_bonus_data`. "Talented" values use the default build from §3 plus the §7 gear: 3298 SP, 12.66 % haste. The only cost reduction is Arcane Focus 3/3 (−3 % on Arcane spells). Mana costs are `int(3268 × pct)` and are then reduced by talents. The machine-readable copy is `mage_spells.json`, which also carries raw attributes, flags and per-effect data.

### 8.1 MVP spells (exact)

**Frostbolt (Rank 16, spell 42842).** Confidence: high.

| Field | Value |
|---|---|
| School / damage class | Frost / Magic |
| Cast time | 3.0 s base. Improved Frostbolt 5/5 (−0.5) and Empowered Frostbolt 2/2 (−0.2) bring it to **2.3 s**. With 415 haste (12.66 %): **2.041 s**. With Icy Veins as well: **1.701 s**. |
| GCD | Yes, 1.5 s, hasted: 1.331 s with gear, 1.109 s with Icy Veins (floor 1.0 s). GCD category 133. |
| Cooldown | none |
| Mana | 11 % of base mana = **359**. No cost talent in the build. |
| Range | 0–30 yd. Arctic Reach 2/2 → **36 yd**. |
| Projectile speed | 28 yd/s |
| Damage at L80 | **803–865** Frost. The DBC row is 799–861 at spell level 79, with RealPointsPerLevel 4.8 and MaxLevel 83, so a level-80 caster gets +4. |
| SP coefficient | **0.857** direct (DBC = AzerothCore). Empowered Frostbolt 2/2 adds +0.10 → **0.957**. No DoT. |
| Secondary effects | Snare −40 % for 9 s (effect 0, mechanic SNARE, Magic). Effect 2 is a healing-taken modifier at 0 %, which Permafrost raises to −20 %. Talented: **−60 % for 12 s**, healing taken −20 %. |
| Damage modifiers (default build) | Piercing Ice 2/2 +4 % (aura), Chilled to the Bone +5 % (spell-mod), Torment the Weak +12 % vs snared/slowed targets, Winter's Chill +3 % crit. |
| Example vs a snared target with 0 resilience | Average hit **4880**, average crit **10,200** (crit multiplier ×2.09 from Ice Shards and the Chaotic meta). |
| Facing | Required: target within a 180° frontal arc. |
| Castable while moving | No. InterruptFlags include MOVEMENT. |
| Pushback | +0.5 s per damaging hit, at most 2 per cast. Icy Veins removes it, and hits fully absorbed by Ice Barrier cause none. |
| Interruptible | Yes. A kick locks out the Frost school. |
| Reflectable | Yes (Spell Reflection). |
| DR / PvP cap | The snare has no DR category and no 10 s cap. |
| Chill effect | Yes. It can proc Fingers of Frost (15 %), Frostbite (15 %), Brain Freeze (15 % at 3/3, on hit) and Winter's Chill (100 %, on hit). |
| Glyph | Glyph of Frostbolt (56370) gives +5 % damage but removes the slow. Not used in PvP. |

**Ice Lance (Rank 3, spell 42914).** Confidence: high.

| Field | Value |
|---|---|
| School | Frost |
| Cast / GCD / cooldown | Instant. Triggers the 1.5 s GCD (hasted). No cooldown. |
| Mana | 6 % = **196**. No cost talent. |
| Range | 30 yd. Talented **36 yd**. Projectile 38 yd/s, so it overtakes a Frostbolt in flight. |
| Damage at L80 | **223–257** (DBC 221–255 at level 78, +1.3 per level). |
| SP coefficient | **0.1429** (DBC 0.143) |
| Frozen bonus | **×3** if the target is Frozen or the mage has Fingers of Frost. Glyph of Ice Lance makes it ×4 only against higher-level targets, so it does nothing at 80 vs 80. |
| Modifiers | Piercing Ice 2/2 +4 % (aura), Spell Impact 2/2 +4 % and Chilled to the Bone +5 % (multiplicative spell-mods). Shatter +50 % crit vs Frozen. Ice Shards crit ×2.0 (×2.09 with meta). Torment the Weak does **not** apply. |
| Examples (no resilience) | 808 unfrozen, **2423** frozen, **5065** frozen crit. Crit chance vs a frozen target = sheet crit + 50 − target resilience %. |
| Facing / moving | Facing required. Usable while moving. |
| Other | Not a chill effect. It consumes a Fingers of Frost charge. Reflectable. |

**Frost Nova (Rank 6, spell 42917).** Confidence: high for the data, medium for the break threshold.

| Field | Value |
|---|---|
| School | Frost |
| Cast / GCD | Instant. On the GCD. |
| Cooldown | 25 s category cooldown (category 35). Ice Floes 3/3 → **20 s**. Glyph of Ice Block resets it whenever Ice Block is used. Cold Snap resets it. |
| Mana | 7 % = **228**. |
| Area | Self-centred, 10 yd radius. Arctic Reach 2/2 → **12 yd**. No target, no facing, usable while moving. |
| Damage at L80 | **368–418**. MaxLevel 79 caps the per-level scaling: DBC 365–415 at level 75 +0.8/level, capped at 79. |
| SP coefficient | **0.193** (DBC = AzerothCore). Average ≈ 1071 with 3298 SP and Piercing Ice 2/2. |
| Root | MOD_ROOT for 8 s, mechanic ROOT. Frost school, so the target counts as **Frozen** (Shatter, Ice Lance ×3, Deep Freeze usable). |
| DR | DIMINISHING_CONTROLLED_ROOT, **shared with the Water Elemental's Freeze**. Capped at 10 s vs players; 8 s is already below that. |
| Does damage break it? | **Yes, by threshold.** The aura has DBC ProcFlags 0xA22A8 (taken melee/ranged/spell/periodic damage). It breaks once the target has taken cumulative damage ≥ threshold. AzerothCore's threshold is `creature base HP(caster level 80, warrior) / 4.75 = 12600/4.75 = **2652**`. Glyph of Frost Nova raises it by 20 % to **3182**. Frost Nova's own damage does not count. White hits, specials, DoT ticks and pet damage all count. The hit that crosses the threshold still lands with the Frozen bonus. Retail's exact hidden value is unknown; the tooltip says "Damage caused may interrupt the effect." |
| Removal | Blink (root immunity), Every Man for Himself or PvP trinket. Magic dispel. |
| Other | Not a chill (no Frostbite or FoF proc). It consumes a FoF charge if one is up. AoE, so it cannot be reflected. |

**Blink (spell 1953).** Confidence: high.

| Field | Value |
|---|---|
| School | Arcane |
| Cast / GCD | Instant. **Triggers the GCD** (1.5 s, hasted). |
| Cooldown | 15 s category cooldown (category 44). |
| Mana | 21 % = **686**. Arcane Focus 3/3 (−3 % on Arcane) → **665**. Improved Blink would add −50 %, but it is not in the default build. |
| Distance | **20 yd straight ahead** along the facing direction. Effect 0 is LEAP to DEST_CASTER_FRONT_LEAP, with radius index = 20 yd. It stops short at walls or terrain ("unless something is in the way"). Glyph of Blink makes it **25 yd**. |
| Stuns and roots | Effects 1 and 2 grant MECHANIC_IMMUNITY to STUN and ROOT for 1 s. The spell has SPELL_ATTR1_IMMUNITY_PURGES_EFFECT, so it **removes existing stun- and root-mechanic auras**. It is **castable while stunned or rooted** by them: Charge, Intercept, Concussion Blow, Shockwave and Throwdown stuns, Improved Hamstring, Frost Nova. |
| Not usable while | Feared, polymorphed/incapacitated, silenced, or in a fear-mechanic "stun" (the Intimidating Shout primary target). It does not remove snares such as Hamstring or Piercing Howl. |
| Talent / glyph | Improved Blink 2/2 (not taken): −50 % cost and −30 % chance to be hit by everything for 4 s (aura 46989). Glyph of Blink: +5 yd. |

### 8.2 Fingers of Frost and Shatter, in detail

**Fingers of Frost.** The talent is 44543 (rank 1, 7 %) / **44545 (rank 2, 15 %)**. Confidence: high for rates and charges, medium for the Frostbite linkage.

*What can proc it.* A chill effect cast by the mage: spell-family flags 0x100220 / 0x1000. That means:
- Frostbolt
- Cone of Cold
- Frostfire Bolt
- Blizzard's chill from Improved Blizzard (12484-12486)
- The Frost Armor / Ice Armor "Chilled" procs (6136 / 7321). Patch 3.0.8 notes "can now trigger properly from Frost Armor".

These do **not** proc it: Frost Nova, Freeze, Ice Lance, Deep Freeze, Waterbolt, Mirror Image bolts.

*When it rolls.* On **cast** (patch 3.3.0: "triggers immediately on casting a spell rather than being delayed until the spell strikes the target"). Triggered spells (the armor chills) can roll it. AzerothCore `spell_proc` 44545: phase CAST, `TRIGGERED_CAN_PROC`, chance 15.

*Frostbite linkage.* In AzerothCore (`SpellAuras.cpp`, case 12494), every Frostbite freeze that lands also grants FoF with chance `ceil(FoF_rank × Frostbite_rank × 16.6) %`. At 2/2 FoF and 3/3 Frostbite that is 100 %. The net FoF chance per chill cast is ≈ 1 − 0.85 × 0.85 = **27.75 %**, while the target is not root-DR immune. Players reported the same linkage in 3.x / WotLK Classic.

*The buff.*
- 44544 (15 s, ABILITY_IGNORE_AURASTATE) makes matching spells treat the target as Frozen.
- 74396 (15 s, **2 charges**) is the counter shown on the buff icon (3.3.3).
- A new proc while the buff is active resets it to 2 charges and refreshes the duration. It never exceeds 2.

*Charge consumption.* **One charge per eligible spell cast**, consumed at the moment of the cast. This happens even if the target is already frozen, and even if the spell later misses or is reflected.
- Eligible: non-channeled, damaging Fire, Frost or Arcane mage spells matching mask 0x28E212F7 / 0x119048 — Frostbolt, Ice Lance, Frost Nova, Cone of Cold, Frostfire Bolt, Fireball, Fire Blast, Deep Freeze, Arcane Explosion, Scorch, Pyroblast.
- Not eligible: Arcane Missiles and Blizzard (channels); non-damage spells such as Counterspell, Polymorph, Blink and Ice Barrier.
- Molten Armor damage stopped consuming charges in 3.3.3.

*Benefit timing.* AzerothCore computes damage and crit at **launch**, before the charge is removed. So both charges give the full benefit even to spells still in flight. The classic two-charge sequences therefore work: Frostbolt → Ice Lance, Deep Freeze → Frostbolt/Ice Lance, and Fire Blast → Ice Lance.

*What it does while up.*
- Shatter +50 % crit on every eligible spell.
- Ice Lance ×3.
- Deep Freeze can be cast on a target that is not frozen.

*Interaction with Deep Freeze.* Deep Freeze uses one charge. Its 5 s Frost-school stun then makes the target genuinely Frozen. The second charge is still consumed by the next eligible cast, so it is effectively redundant during the Deep Freeze window.

**Shatter.** Ranks are 11170 / 12982 / **12983** (+17 / +34 / +50 %). Confidence: high.
- Implementation: OVERRIDE_CLASS_SCRIPTS 849 / 910 / 911, added in `Unit::SpellTakenCritChance` **after** resilience is subtracted.
- Crit chance vs a Frozen target = caster spell crit + Winter's Chill stacks − target resilience crit reduction + 50.
- It applies to every mage spell in mask 0x20EA1277 / 0x119048 / 0x20: Frostbolt, Ice Lance, Frost Nova, Cone of Cold, Frostfire Bolt, Fireball, Fire Blast, Scorch, Pyroblast, Arcane Explosion, Deep Freeze. It does not apply to Arcane Missiles or the pet's Waterbolt.
- *Frozen* = the target has a Frost-school aura applying MOD_ROOT or MOD_STUN (Frost Nova 42917, Freeze 33395, Frostbite 12494, Shattered Barrier 55080, Deep Freeze 44572), **or** the caster has FoF (44544).
- Example: Frostbolt vs a frozen warrior with 1400 resilience (14.85 %): 19.12 + 3 (Winter's Chill talent) − 14.85 + 50 = **57.3 %**, plus up to 5 % from Winter's Chill debuff stacks.

**Frostbite (proc 12494).** The talent is 11071 / 12496 / **12497** (5 / 10 / 15 %), via ADD_TARGET_TRIGGER on the same chill spells.
- Effect: MOD_ROOT for 5 s, Frost school, so the target is Frozen. Magic dispel.
- DR: DIMINISHING_ROOT, shared with Shattered Barrier and the warrior's Improved Hamstring root. Capped at 10 s vs players.
- It breaks on the same cumulative damage threshold as Frost Nova (ProcFlags 0xA22A8).

### 8.3 Secondary spells

Columns: CD = cooldown, Base/Tal. mana = untalented / talented cost, Brk = breaks on damage. "thr" means the damage threshold from §9.

| Spell (ID) | School | Cast | GCD | CD (talented) | Mana base/tal. | Range / area | L80 values, coefficient | Duration, mechanic, DR | Facing / moving / Brk | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| Cone of Cold R8 (42931) | Frost | instant | yes | 10 s (8 s) | 817 / 817 | 104° cone, 10 yd (12 yd) | 709–775. Coef 0.214 (DBC) or **0.2036** (AzerothCore). Spell Impact +4 %, Piercing Ice +4 % (average ≈ 1566 / 1529) | Snare 50 %, 8 s (talented 70 %, 11 s). No DR | no / yes / no | Chill effect. Improved Cone of Cold (+35 %) not taken |
| Ice Block (45438) | Frost | instant | yes | 300 s (240 s) | 15 flat | self | Self-stun plus immunity to all schools | 10 s. Hypothermia 41425 for 30 s blocks recasting | – / – / – | Purges debuffs on cast. Castable while stunned (AzerothCore; also the WotLK consensus). Cancelable. Removed by Shattering Throw. Glyph of Ice Block resets Frost Nova |
| Cold Snap (11958) | Frost | instant | **no** | 480 s (384 s) | 0 | self | Resets every Frost-school mage cooldown: Nova, CoC, Ice Block (not Hypothermia), Icy Veins, Ice Barrier, Deep Freeze, Water Elemental | – | – | |
| Icy Veins (12472) | Frost | instant | **no** | 180 s (144 s) | 98 / 98 | self | +20 % cast speed (multiplies with haste), 100 % pushback protection | 20 s | – | Glyph of Icy Veins removes snares and cast slows on use |
| Deep Freeze (44572) | Frost | instant | yes | 30 s | 294 / 294 | 30 yd (36; 46 with glyph) | Stun only vs players. 71757 damage applies only to permanently stun-immune NPCs | Stun 5 s, mechanic STUN. **Controlled-stun DR**. Not broken by damage | no facing (DBC) / yes / no | Requires Frozen or FoF. Consumes a FoF charge. Keeps the target Frozen. Reflectable |
| Counterspell (2139) | Arcane | instant | **no** | 24 s | 294 / 285 | 30 yd (36 with Magic Attunement 2/2) | Interrupt plus 8 s school lockout. Improved Counterspell 2/2: **4 s silence** (55021) even if the target is not casting | Silence DR | no / yes / – | +3 % hit from Arcane Focus. Warrior abilities (PreventionType PACIFY) are not silenced |
| Polymorph R4 (12826) | Arcane | 1.5 s (1.35 s with 4pc; 1.20 s hasted) | yes | – | 228 / 221 | 30 yd (36) | Incapacitate (confuse + transform) | 50 s, **10 s vs players**. DR "disorient" (polymorph / incapacitate) | no / no / **any damage** | Target regenerates max HP/3 every 2 s (AzerothCore). Glyph of Polymorph removes the target's DoTs |
| Ice Barrier R8 (43039) | Frost | instant | yes | 30 s (24 s) | 686 / 686 | self | Absorbs **3300 + 0.8068 × SP = 5960** (7749 with glyph), all schools | 60 s | – | No pushback while absorbing. Shattered Barrier 2/2: when **destroyed**, 8 s freeze (55080) on enemies within 10 yd; root DR; breaks on thr |
| Mana Shield R9 (43020) | Arcane | instant | yes | – | 228 / 221 | self | Absorbs 1330 + 0.8053 × SP; 1.5 mana per damage absorbed | 60 s | – | Coefficient is hardcoded in AzerothCore |
| Fire Blast R11 (42873) | Fire | instant | yes | 8 s | 686 / 686 | 20 yd | 925–1095, coef 0.4286, Spell Impact +4 % (average ≈ 2520) | – | yes / yes / – | Shatters. Consumes FoF. Glyph: +50 % crit vs stunned |
| Frostfire Bolt R2 (47610) | Frost+Fire | 3.0 s | yes | – | 457 / 457 | 40 yd, 28 yd/s | 722–838, coef 0.857, plus 3 ticks × 30 over 9 s | Snare 40 %, 9 s | yes / no / no | Chill effect. Uses the lower of Fire/Frost resistance. Brain Freeze makes it instant |
| Fireball R16 (42833) | Fire | 3.5 s | yes | – | 620 / 620 | 35 yd, 24 yd/s | 898–1142, coef 1.0, plus 29 every 2 s for 8 s | – | yes / no | Only relevant with Brain Freeze ("Fireball!" 57761) |
| Summon Water Elemental (31687) | Frost | instant | yes | 180 s (144 s) | 522 / 522 | – | Pet at L80: 7561 HP, 2908 mana, plus 30 % of mage Sta/Int; **SP = 33 % of mage frost SP (1088)** | 45 s (50 s with Enduring Winter 1/3); permanent with Glyph of Eternal Water (no Freeze) | – | Cold Snap resets it |
| Waterbolt (31707, pet) | Frost | 2.5 s | pet | – | 1 % of pet base mana | 45 yd, 16 yd/s | 601–673 + 0.833 × petSP (average ≈ 1543) | – | – / no | Autocast. No Shatter |
| Freeze (33395, pet) | Frost | instant | – | 25 s | 25 % of pet base mana | 45 yd, ground AoE 8 yd | 134–146 + 0.029 × petSP; root 8 s; Frozen | **Controlled-root DR, shared with Frost Nova** | – / – / thr | Player-triggered pet action |
| Evocation (12051) | Arcane | channel 8 s | yes | 240 s | 0 | self | 15 % max mana per 2 s (60 %). Glyph of Evocation adds 15 % max HP per tick | – | – / **no** (movement cancels) / pushback shortens | |
| Mirror Image (55342) | Arcane | instant | yes | 180 s | 326 / 316 | – | 3 images (4 with glyph), SP 33 % of mage's. Frostbolt 163–169 + 0.3 × SP_img; Fire Blast 88–98 + 0.15 × SP_img | 30 s | – | Threat drop only matters vs NPCs |
| Arcane Explosion R10 (42921) | Arcane | instant | yes | – | 718 / 696 | 10 yd self AoE | 538–582, coef 0.214, Spell Impact +4 % | – | – / yes | Shatters. Consumes FoF. Breaks Polymorph |
| Ice Armor R6 (43008) | Frost | instant | yes | – | 784 / 784 | self | +930 armor (×1.5 Frost Warding = 1395; ×1.5 glyph = 2092), +40 Frost resistance | 30 min | – | Every melee hit taken applies Chilled 7321 to the attacker (DBC 100 %): −30 % run speed (talented −50 %), +25 % swing time, 5 s (talented 8 s), −20 % healing taken (talented). It is a chill, so it can trigger Frostbite and FoF |
| Molten Armor R3 (43046) | Fire | instant | yes | – | 915 / 915 | self | −5 % chance to be crit (melee and spell); crit rating = 35 % of Spirit (55 % with glyph); 170 Fire damage per melee swing taken | 30 min | – | |
| Mage Armor R6 (43024) | Arcane | instant | yes | – | 849 / 823 | self | +40 resistance to all magic schools; 50 % mana regen while casting; Magic debuff duration −50 % | 30 min | – | Weak vs warriors (physical debuffs) |
| Arcane Intellect R7 (42995) | Arcane | instant | yes | – | 1013 / 982 | 30 yd | +60 Int | 30 min | – | Arcane Brilliance (43002) gives the same +60 |

### 8.4 Auras and racials referenced by the sim

| ID | Name | Data |
|---|---|---|
| 44544 / 74396 | Fingers of Frost buff / charges | 15 s, 2 charges (§8.2) |
| 12494 | Frostbite freeze | Root 5 s, root DR, breaks on thr |
| 55080 | Shattered Barrier freeze | Root 8 s, 10 yd, root DR, breaks on thr |
| 55021 | Improved Counterspell silence | 4 s, silence DR |
| 41425 | Hypothermia | 30 s, blocks Ice Block |
| 12579 | Winter's Chill debuff | +1 % spell crit taken per stack, 5 stacks, 15 s |
| 46989 | Improved Blink buff | −30 % to be hit, 4 s (talent not in the default build) |
| 57761 | Fireball! (Brain Freeze) | Next Fireball or Frostfire Bolt is instant and free, 15 s |
| 59752 | Every Man for Himself | Removes all stun, fear, root, snare, polymorph and other loss-of-control effects. 2 min cooldown, shared with the Medallion (category 1182). Off the GCD |
| 20598 | The Human Spirit | Spirit +3 % |

## 9. Combat rules used (AzerothCore 3.3.5a implementation)

| Rule | Implementation | Confidence |
|---|---|---|
| Damage pipeline (spells) | `(base_roll + coef × SP) × DoneTotalMod` (aura % multipliers such as Piercing Ice and Arctic Winds, plus scripted ones such as Torment the Weak and Ice Lance ×3), then × spell-mod DAMAGE (Chilled to the Bone, Spell Impact: multiplicative with each other), then × crit multiplier, then resilience (crit-damage reduction, then general reduction), then absorbs and resists. | high |
| Crit and hit snapshot | Hit, crit and damage are rolled at **launch** (cast completion), not at impact (`Spell::DoAllEffectOnLaunchTarget`). Immunity is still checked at impact. | high (AzerothCore) / med (retail) |
| Spell crit damage | Base ×1.5. The Chaotic meta (MOD_CRIT_DAMAGE_BONUS +3 %) gives ×1.545. Ice Shards (+100 % of the bonus) gives **×2.09** on Frost spells (Ice Lance, Frostbolt, Frost Nova, CoC, FFB, Deep Freeze damage). Fire Blast stays at ×1.545. | high |
| Spell hit vs players | 96 % base at equal level. Each point of hit adds 1 %, up to 100 %. The default gear's 110 rating = 4.19 % → **0 % miss** (+3 % more for Arcane spells via Arcane Focus). | high |
| Resilience | Crit chance −R/94.27 %. A crit's damage −min(2.2 × R%, 33 %). All player damage −min(2 × R%, 100 %), applied after the crit reduction. | high |
| Breakable CC threshold | Roots, stuns, fears and transforms with non-zero DBC ProcFlags lose `damage` from a pool of 2652 (caster level 80) and break at ≤ 0. The applying spell's own damage is ignored. Frost Nova, Freeze, Frostbite and Shattered Barrier use this. Polymorph instead breaks on **any** damage (AuraInterruptFlags TAKE_DAMAGE). Deep Freeze never breaks. | med (value) |
| Diminishing returns | Each category goes 100 % → 50 % → 25 % → immune. It resets 15 s after the last aura of that category ended. A 10 s duration cap applies to players for root, stun, disorient, fear and similar categories. Mage categories: Frost Nova and Freeze = controlled root; Frostbite and Shattered Barrier = root (also the warrior's Improved Hamstring); Deep Freeze = controlled stun; Polymorph = disorient; Improved Counterspell = silence. Snares have no DR. | high |
| Cast pushback | +0.5 s per damaging hit, max 2 per cast. Icy Veins and Arcane Stability (Arcane spells only) reduce it. | high |
| GCD | 1.5 s × cast-speed multiplier, clamped to [1.0, 1.5] s. Counterspell, Cold Snap and Icy Veins are off the GCD. | high |
| Facing | Spells with FacingCasterFlags & 1 need the target inside the caster's 180° front arc. Frostbolt, Ice Lance, Fire Blast, FFB and Fireball do. Deep Freeze, Counterspell and Polymorph do not. | high |
| Spell Reflection | Any single-target hostile MAGIC damage-class mage spell can be reflected: Frostbolt, Ice Lance, Fire Blast, FFB, Fireball, Polymorph, Counterspell, Deep Freeze. AoE spells cannot. | high |
| Mana regen | `sqrt(Int) × Spirit × 0.003345` mana/s outside the 5-second rule (≈ 20 mana/s for this character). While casting, only the share allowed by Arcane Meditation or Mage Armor (none in the default build). | high |

## 10. Open questions / low-confidence items

| # | Item | What we use | Why it is uncertain | Conf. |
|---|---|---|---|---|
| 1 | Damage needed to break Frost Nova, Freeze, Frostbite and Shattered Barrier | Cumulative-damage threshold, **2652** at caster level 80 (AzerothCore: creature warrior base HP / 4.75). Glyph of Frost Nova ×1.2 | The mechanism (threshold, driven by DBC ProcFlags) fits the 3.3.5a data and the glyph text. The number is an emulator estimate; retail never published it | med |
| 2 | Fingers of Frost linked to Frostbite | Independent 15 % roll per chill cast, plus FoF on every Frostbite freeze when talented 2/2 + 3/3 (AzerothCore `ceil(r×r×16.6) %`) | Player reports from 3.x and WotLK Classic agree the procs are linked; the exact retail rule is unknown | med |
| 3 | When hit, crit and Frozen are evaluated for projectiles | At **launch** (cast completion), as AzerothCore does. The FoF charge-consuming spell still benefits, and in-flight bolts keep their snapshot | Retail may have evaluated some of this at impact. The sim should pick one model and keep it consistent | med |
| 4 | Cone of Cold SP coefficient | DBC 0.214 (AzerothCore overrides to 0.2036) | `spell_bonus_data` override vs client data | med |
| 5 | Ice Barrier / Mana Shield / Ward SP coefficients | 0.8068 / 0.8053 / 0.8068 (AzerothCore hardcodes) | Not stored in the DBC; these match commonly cited 3.x values | med |
| 6 | Ice Block while stunned or silenced | Usable while stunned (AzerothCore immunity bypass; WotLK consensus) | AzerothCore's school-immunity bypass would also allow casting while **silenced**, which is likely an emulator artifact (Ice Block has PreventionType SILENCE). Recommend: allowed while stunned, not while silenced | med |
| 7 | Ice Armor chill proc chance | 100 % per melee hit taken (DBC ProcChance 100; AzerothCore `spell_proc` -7302) | The tooltip says "may" | med |
| 8 | Pet and Mirror Image stat inheritance | Spell power = 33 % of the mage's Frost SP; 30 % of Sta/Int; 35 % of armor; 40 % of resistances (AzerothCore `spell_mage_pet_scaling`) | Emulator estimates of retail values | med |
| 9 | Health regeneration while polymorphed | max HP / 3 every 2 s (AzerothCore) | Tooltip only says "regenerate very quickly" | low-med |
| 10 | Hit cap vs players | 4 % (96 % base; AzerothCore). Default gear: 4.19 % | 2010 AJ advice was "4 % minimum, 6 % preferred". Some players believed the cap was higher | med |
| 11 | Molten Armor fire damage | Only on white melee swings without Molten Shields (AzerothCore script) | Retail proc rules unclear; Molten Armor is not in the default anyway | low |
| 12 | Gear choices | Haste off-set, Relentless hit ring, Battlemaster's Ruination, Medallion (EMFH shares its cooldown) | Period lists vary (crit vs haste, PvE trinkets and rings). All item stats are high confidence | med |
| 13 | Arena rating requirements | From wotlkdb 3.3.5a vendor data | Not cross-checked elsewhere | med |
| 14 | Spell Reflection of Deep Freeze / Polymorph / Counterspell | Reflectable: single-target hostile magic spells (AzerothCore `m_canReflect`) | Retail behaviour of a reflected Deep Freeze (which needs a Frozen target) is untested here | med |
| 15 | Partial resists | AzerothCore `CalcAbsorbResist`. Against a warrior with no Frost resistance (equal level), resists are effectively 0 | Not modelled in detail; 130 spell pen cancels typical buff resistances | med |
| 16 | Counterspell vs a warrior's casts | Interrupt plus school lockout (Shattering Throw is the warrior's only cast). Lockout only blocks PreventionType=SILENCE spells | Depends on how the warrior model implements its abilities | med |
| 17 | Talent consensus | 20/0/51 (Fortitude version) | The Concentration version was equally common among high-rated mages. Arctic Winds builds may be better in a pure 1v1 vs warrior | med-high |

## Sources

- **AzerothCore 3.3.5a emulator** (local read-only checkout of https://github.com/azerothcore/azerothcore-wotlk):
  - Data: `data/sql/base/db_world/{player_class_stats, player_race_stats, gtcombatratings_dbc, gtchancetospellcrit(base)_dbc, gtoctclasscombatratingscalar_dbc, gtregenmpperspt_dbc, item_template, spell_bonus_data, spell_proc, pet_levelstats, creature_classlevelstats, spell_cone}.sql`
  - Code: `src/server/game/{Entities/Unit/StatSystem.cpp, Entities/Unit/Unit.cpp, Entities/Player/Player.cpp, Entities/Object/Object.cpp, Spells/Spell.cpp, Spells/SpellInfo.cpp, Spells/SpellMgr.cpp, Spells/SpellEffects.cpp, Spells/SpellInfoCorrections.cpp, Spells/Auras/SpellAuras.cpp, Spells/Auras/SpellAuraEffects.cpp, Entities/Pet/Pet.cpp}`, `src/server/scripts/Spells/spell_mage.cpp`, `src/server/scripts/Pet/pet_mage.cpp`
- **3.3.5a client DBCs** (build 12340), decoded with AzerothCore's `DBCStructure.h` layouts
- **wotlkdb.com** (3.3.5a aowow): https://wotlkdb.com/?spell=42842 and item pages such as https://wotlkdb.com/?item=51465
- **Wowhead WotLK Classic** (cross-check only): https://www.wowhead.com/wotlk/spell=42842/frostbolt
- **warcraft.wiki.gg:**
  - https://warcraft.wiki.gg/wiki/Fingers_of_Frost
  - https://warcraft.wiki.gg/wiki/Resilience
  - https://warcraft.wiki.gg/wiki/Ice_Block
  - https://warcraft.wiki.gg/wiki/Frostbite
- **ArenaJunkies 2010** (Wayback):
  - https://web.archive.org/web/20160103023500/http://www.arenajunkies.com/topic/117919-talent-revamp-mages/
  - https://web.archive.org/web/20121225134739/http://www.arenajunkies.com/topic/144531-talents-standard-frost/
  - https://web.archive.org/web/20100428030639/http://www.arenajunkies.com/talents/mage/20_0_51_1/
  - https://web.archive.org/web/20100209113046/http://www.arenajunkies.com/showthread.php?t=107426
  - https://web.archive.org/web/20100210052102/http://www.arenajunkies.com/showthread.php?t=150521
  - https://web.archive.org/web/20151225104929/http://www.arenajunkies.com/topic/149501-mage-arcane-concentration-or-arcane-fortitude/
  - https://web.archive.org/web/20110819082610/http://www.arenajunkies.com/topic/150036-mage-alliance-mage-race-poll/
  - https://web.archive.org/web/20151223151422/http://www.arenajunkies.com/topic/152338-mage-arthess-2900-frost-mage-2v2/
  - https://web.archive.org/web/20110822201804/http://www.arenajunkies.com/topic/114681-mage-mage-armor-post/
  - https://web.archive.org/web/20110831043134/http://www.arenajunkies.com/topic/128669-new-mage-build/
- **WoW Insider:**
  - https://www.engadget.com/2009-05-23-arcane-brilliance-pvping-as-a-frost-mage-after-3-1.html
  - https://www.engadget.com/2010-03-14-arcane-brilliance-frost-101.html
- **Later 3.3.5a guides:**
  - https://legacy-wow.com/?p=15669
  - https://esqueciarotacao.blogspot.com/2018/12/pvp-mage-frost-335.html
- **WotLK Classic** (flagged, for contrast):
  - https://www.warcrafttavern.com/wotlk/guides/frost-mage-pvp-talents-builds/
  - https://eu.forums.blizzard.com/en/wow/t/frostbite-and-figners-of-frost-bugged/424567

---

## Race change: Orc / Undead + PvP medallion

*Added 2026-10-08.* The mage becomes **Undead** (Forsaken). The Alliance medallion is swapped for its Horde twin, the **Medallion of the Horde**. Talents, glyphs and all other gear stay the same.

Machine-readable data (kept locally, not published):
- `mage_loadout_undead.json`: same schema as `mage_loadout.json`, plus `pvp_trinket` and `changes_vs_human`.
- `loadout_blocks_v2.json`: the ready-to-paste `loadout` block and the stat sheet it compiles to.

The Orc warrior is covered at the end of `warrior.md`, including full details of the medallion (vendor, mechanics removed). **[INFER]** marks inferred values.

### Undead base stats (mage, level 80)

| | Str | Agi | Sta | Int | Spi | Base HP / mana |
|---|---|---|---|---|---|---|
| Human | 36 | 43 | 59 | 181 | 174 (×1.03 = 179) | 6,963 / 3,268 |
| **Undead** | **35** | **41** | 59 | **179** | **179** | 6,963 / 3,268 |

- **Source:** `player_class_stats` (8,80) plus the `player_race_stats` Undead offsets −1/−2/0/−2/+5 (`ObjectMgr.cpp:4823-4833`). No SQL update touches either table.
- The Undead has no %-stat racial, but its base Spirit already equals the Human's 179 after The Human Spirit, so Spirit is unchanged.
- Conf.: high.

### Undead racials (3.3.5a)

| Racial | Spell | Effect (DBC) | AC behaviour and duel relevance | Conf. |
|---|---|---|---|---|
| **Will of the Forsaken** | 7744 | Removes Charm, Fear and Sleep: three aura-77 mechanic immunities (fear 5, sleep 10, charm 1) lasting **100 ms**, with IMMUNITY_PURGES_EFFECT. **2 min cooldown, off the GCD.** Category 1166 with a 45 s category cooldown. Tooltip: "…shares a 45 sec cooldown with other similar effects." | Usable while feared, charmed or asleep, including under Intimidating Shout's cower (20511, a stun aura with FEAR mechanic): `Spell.cpp:7213-7279` ignores states that the spell's own immunity covers. **Not** usable while truly stunned (Deep Freeze, Charge) or polymorphed. It does nothing against Frost Nova, Deep Freeze, Polymorph or snares. Against the warrior it only answers Intimidating Shout, which is not modelled yet. | high |
| **Shadow Resistance** | 20579 | **No resistance value in 3.3.5a.** Instead, the chance to be hit by Shadow spells is −2% (aura 186, school mask 32). Patch 3.0.2 replaced the old +10 resistance with this. | `MagicSpellHitResult` (`Object.cpp:3593-3594`): a Shadow caster at the 4% hit cap hits only 98%. No effect in this duel (neither class deals Shadow damage). | high |
| Touch of the Grave | — | **Does not exist in 3.3.5a.** No Spell.dbc record has that name. The Undead racial skill line (SkillLineAbility 220) is exactly 5227, 7744, 20577 and 20579. It was added in 5.0.4 and replaced Underwater Breathing. | — | high |
| Cannibalize | 20577 | Heals from a corpse within 5 yd; 2 min cooldown, on the GCD | none (no corpse) | high |
| Underwater Breathing | 5227 | Breath lasts 233% longer | none | high |

Removed Human racials: The Human Spirit and Every Man for Himself.

### PvP trinket and the Will of the Forsaken cooldown

- **Medallion of the Horde 51378 replaces the Medallion of the Alliance 51377.** The Alliance version is Alliance-only (AllowableRace 1101).
  - Identical stats: +153 resilience; use PvP Trinket 42292, 120 s cooldown, category 1182.
  - **Stat change: none.** Battlemaster's Ruination (+150 SP) stays.
  - No "Wrathful Gladiator's Medallion" exists in 3.3.5a.
- **The medallion is no longer a stat stick.** For a Human, Every Man for Himself shared the whole 2 min category 1182 with it. Will of the Forsaken only covers charm, fear and sleep, so the medallion is now the mage's only answer to stuns, roots, snares and polymorph, apart from Blink (stuns and roots only).
- **Shared cooldown: 45 s in each direction, not 2 min** (patch 3.3.0). AC builds it from `spell_linked_spell` (42292 → 72752 with category 1166, 45 s; 7744 → 72757 with category 1182, 45 s) and the script `spell_pvp_trinket_wotf_shared_cd` (`spell_generic.cpp:2043-2108`).
  - **Medallion first:** WotF goes on a 45 s cooldown on the server. AC overwrites the timer, so this can *shorten* a longer WotF cooldown that is already running [AC quirk].
  - **WotF first:** the medallion is locked for 45 s only through a packet to the client. `Player::AddSpellAndCategoryCooldowns` (`Player.cpp:11097-11251`) does not pass a category cooldown from a non-item spell to an item spell.
  - **Suggested sim rule:** using either one sets the other's remaining cooldown to max(remaining, 45 s) [INFER].

### Paperdoll, Undead (AC stat code; Arcane Intellect + Ice Armor)

| Stat | Human | **Undead** | Δ |
|---|---|---|---|
| Str / Agi / Sta / Int / Spi | 36 / 43 / 2,032 / 1,114 / 179 | 35 / 41 / 2,032 / 1,112 / 179 | −1 / −2 / 0 / −2 / 0 |
| Health | 27,103 | **27,103** | 0 |
| Mana (unbuffed) | 19,698 (18,798) | **19,668** (18,768) | −30 |
| Spell power | 3,298 | 3,298 | — |
| Spell crit (unbuffed) | 19.12% (18.76%); Frostbolt 22.12% | **19.10%** (18.74%); Frostbolt 22.10% | −0.012 |
| Spell hit | 4.19% (110 rating, capped) | 4.19% | — |
| Haste | 12.66% (415 rating) | 12.66% | — |
| Resilience | 1,421 (−15.07% / −33% / −30.15%) | 1,421 | — |
| Spell penetration | 130 | 130 | — |
| Armor (unbuffed) | 5,392 (3,907) | **5,385** (3,900) | −7 (Agi −4, Arcane Fortitude −3) |
| Dodge | 4.39% | **4.36%** | −0.03 |
| Mana/s, not casting / casting | 19.98 / 0 | **19.97** / 0 | −0.01 |
| Mirror (Mage Armor): armor; mana/s | 3,997; 19.98 / 9.99 | 3,990; 19.97 / 9.98 | |
| Alternative (Molten Armor): spell crit | 20.47% | 20.45% | |

### Loadout block and regression values

Changes to `mage_frost.json` → `loadout`:
- `race`: `"undead"`.
- `base`: `{hp 6963, mana 3268, str 35, agi 41, sta 59, int 179, spi 179}`.
- `stat_pct`: `{}` (no The Human Spirit).
- Item totals: unchanged.

The ready-to-paste block is in `loadout_blocks_v2.json`. Both `stats.py` and the real compiler (run in memory) produce:
- max_hp 27103, max_power **19668**, spell_power 3298, spell_crit **19.1029**, spell_hit 4.1934, spell_haste 12.6563
- resilience 1421, armor **5385**, dodge **4.3575**, mp5_not_casting **99.8324** (19.97 per second)

Update `test_mage_sheet_matches_researched_paperdoll` to these numbers.

### Sources (race change)

- 3.3.5a `Spell.dbc`: 7744, 72752, 72757, 42292, 59752, 20579, 20577, 5227, 20511, 118. A name search for "Touch of the Grave" finds no record. `SkillLineAbility.dbc` skill 220.
- AzerothCore data (checked with `sqlstate.py`, no updates touch these rows): `player_class_stats`, `player_race_stats`, `item_template` 51378 / 51377, `spell_linked_spell`, `spell_script_names`.
- AzerothCore code: `scripts/Spells/spell_generic.cpp:2043-2108`, `game/Entities/Player/Player.cpp:11097-11278`, `game/Spells/Spell.cpp:7137-7280`, `game/Entities/Object/Object.cpp:3576-3621`, `game/Spells/SpellInfo.cpp:2444-2459`, `game/Globals/ObjectMgr.cpp:4755-4850`.
- warcraft.wiki.gg: https://warcraft.wiki.gg/wiki/Will_of_the_Forsaken, https://warcraft.wiki.gg/wiki/Shadow_Resistance_(racial), https://warcraft.wiki.gg/wiki/Touch_of_the_Grave
- Scratch scripts (outside the repo): `loadout_agent/paperdoll_mage_v2.py`, which is `mage_agent/paperdoll_mage.py` with race inputs and reproduces every published Human value; also `blocks_v2.py`, `compile_check_v2.py`, `build_research_v2.py`.
