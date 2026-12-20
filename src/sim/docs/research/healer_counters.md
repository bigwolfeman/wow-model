# Healer counters in the existing kits, WoW 3.3.5a (build 12340)

What the three existing classes (Frost mage, Subtlety rogue, Arms warrior) already have, or still lack, for playing against a Discipline priest. The priest kit itself is in `priest.md`, `priest_spells.json` and `priest_loadout.json`.

**Tags.**
- **Confidence:**
  - **high**: read from 3.3.5a client data (DBC) or AzerothCore code/DB.
  - **med**: an AzerothCore approximation or a 2010 community consensus.
  - **low**: a single source, or unverified.
- **[INFER]**: my own reading of the code that has no test behind it.
- **Code references:**
  - `[CODE] path:line` points into AzerothCore `src/server/` (HEAD 93927ec9477f, read only).
  - `[SQL]` is the AzerothCore world DB; `[DBC]` is the 3.3.5a client Spell.dbc.
- **[S8]**: 2010 community sources (Season 8). They are listed at the end.
- No WotLK Classic (3.4.x) material was used.

## 0. TL;DR

| Kit | Already in the kit vs a healer | Should be added | Conf. |
|---|---|---|---|
| Frost mage | Counterspell (school lockout; Improved Counterspell 4 s silence), Polymorph, Deep Freeze, Frost Nova, Ice Lance shatter burst | **Spellsteal** 30449. It steals PW:S (remaining absorb), Renew, PoM, Fear Ward, Power Infusion, Pain Suppression, Divine Aegis and Grace; Inner Fire and Borrowed Time cannot be stolen. 1 steal per cast, the stolen aura capped at 2 min. The default priest's Silent Resolve 3/3 makes each attempt on his auras 70% (5% on a Pain Suppression target) | high |
| Subtlety rogue | Kick, Garrote silence, Cheap Shot / Kidney Shot, Blind (the priest cannot dispel it), Gouge, Sap, Shadowstep, Instant + Crippling poisons | **Wound Poison VII** 57975: −50% healing taken for 15 s, does not stack with itself or Mortal Strike, Poison type, so a priest cannot cleanse it. **Mind-numbing Poison** 5760: +30% cast time for 10 s, as an option | high (data), see §2.4 for S8 use |
| Arms warrior | Mortal Strike −50% healing taken; **Unrelenting Assault** (Overpower on a casting player: −50% healing *done* and magic damage for 6 s; the rules file carries the healing part as a 0-value placeholder); Pummel, Intercept / Charge stuns, Intimidating Shout, Hamstring, Piercing Howl, Berserker Rage / Bladestorm (fear immunity) | Fill in Unrelenting Assault's −50% healing done once healing exists. **Spell Reflection** (shield swap), **Shield Bash** (6 s lockout, needs a shield) and Intervene. A disc priest has few reflectable spells, so these matter less than Spellsteal and Wound Poison | high (data), med (priority) |

Two engine facts underlie everything here:
- **Absorbs are not healing.** PW:S and Divine Aegis amounts never pass through the healing-taken modifiers, so Mortal Strike and Wound Poison do not shrink a shield. Divine Aegis, though, is 30% of the heal *after* the taken modifiers, so it shrinks with them.
- **Only the strongest negative MOD_HEALING_PCT counts** (`Unit::SpellHealingBonusTaken`, `[CODE] game/Entities/Unit/Unit.cpp:9445-9460`). Mortal Strike, Wound Poison and the frost mage's Permafrost healing reduction therefore never stack with each other.
- **Healing *done* reductions are a separate multiplier.** Unrelenting Assault (−50% healing done, on the priest) and the arena's −10% (74410) multiply every MOD_HEALING_DONE_PERCENT together, then the taken side applies. Unrelenting Assault on the priest plus Mortal Strike on his target leaves 0.5 × 0.9 × 0.5 = 22.5% of a heal. The PW:S script reads only the largest *positive* healing-done modifier and the arena aura, so in AzerothCore Unrelenting Assault does **not** shrink a Power Word: Shield (`[CODE] scripts/Spells/spell_priest.cpp:660-699`) [INFER].

---

## 1. Frost mage: Spellsteal

### 1.1 Spell data (30449, 3.3.5a)

| Field | Value | Source |
|---|---|---|
| Cast | instant, on the GCD (1.5 s hasted, 1.0 s floor), 30 yd, Arcane, prevention SILENCE (a Holy- or Frost-school lockout does not block it) | [DBC] high |
| Cost | 20% of base mana = **653** mana for a level-80 mage (base 3268). No talent in the frost build lowers it | [DBC] high |
| Effect | STEAL_BENEFICIAL_BUFF, 1 aura, Magic only | [DBC] high |
| Stolen aura | lasts min(remaining, **2 min**) on the mage | [DBC] tooltip, [CODE] |

### 1.2 How AzerothCore resolves it

`Spell::EffectStealBeneficialBuff`, `[CODE] game/Spells/SpellEffects.cpp:5885-5992`; `Unit::RemoveAurasDueToSpellBySteal`, `[CODE] game/Entities/Unit/Unit.cpp:5033-5110`.

1. **Candidate list.**
   - Every aura owned by the target that is positive, not passive and Magic.
   - Excluded: auras with ATTR4_CANNOT_BE_STOLEN.
   - Each candidate is weighted once. Stacks count as charges only for the steal, not for the weight.
2. **Pick.**
   - One candidate is chosen uniformly at random.
   - Its success chance is `Aura::CalcDispelChance` (`[CODE] game/Spells/Auras/SpellAuras.cpp:1221-1240`):
     - 100,
     - minus the aura caster's SPELLMOD_RESIST_DISPEL_CHANCE (Silent Resolve 10/20/30% for a priest: **3/3 in the default build**, covering his buffs and DoTs with family flag 0x400 in the third mask -- PW:S, Renew, PoM, Divine Aegis, Pain Suppression, Power Infusion, Fear Ward, Grace, Focused Will, Fortitude, SW:P, Holy Fire; not Inspiration or the Hymn buffs),
     - minus the target's MOD_DISPEL_RESIST (Pain Suppression **65**).
   - A candidate with 0% is removed from the list and the pick is repeated.
   - A failed roll **uses up the steal**: the mana and the GCD are spent, and the client shows "failed".
3. **Transfer.**
   - The mage gets a new aura with the same spell id, cast by the mage, holding the stolen effects' *current* amounts: the remaining PW:S absorb, Renew's per-tick heal.
   - Duration is min(remaining, 120 s). The mage gets 1 stack; charges carry over unless the spell has ATTR7_DISPEL_REMOVES_CHARGES.
   - Periodic timers restart.
   - If the mage already has that aura from the same caster, it gains a stack/charge and its duration is reset instead.
4. **Removal on the victim.**
   - One stack or charge is removed with mode AURA_REMOVE_BY_ENEMY_SPELL.
   - For Power Word: Shield that mode **triggers Rapture** for the priest, as a full absorb or a dispel would: 2.5% of the priest's mana, and 2% mana / 8 rage / 16 energy for the target, on Rapture's 12 s internal cooldown (`[CODE] game/Spells/Auras/SpellAuras.cpp:1740-1790`).

### 1.3 What a mage can take from a disc priest team

All rows: [DBC] dispel type + ATTR4_CANNOT_BE_STOLEN, AzerothCore transfer rules. high. Unless noted, each attempt on one of the default priest's auras succeeds 70% (Silent Resolve 3/3).

| Priest aura (on priest or partner) | Stealable | What the mage gets |
|---|---|---|
| Power Word: Shield 48066 | yes | The remaining absorb for up to 30 s. The victim keeps Weakened Soul, so the priest cannot re-shield for 13–15 s; Rapture fires for the priest |
| Renew 48068 | yes | The rest of the HoT on the mage. Its ticks use the snapshotted amount |
| Prayer of Mending 48111 | yes | PoM with its charges. Jumps then heal the mage's team |
| Divine Aegis 47753 | yes | The remaining absorb |
| Pain Suppression 33206 | yes, **5%** per attempt (100 − 30 Silent Resolve − 65 Pain Suppression; 35% without Silent Resolve) | −40% damage taken for the mage. While it is up, every steal or offensive dispel on that unit loses 65 points: 5% for the priest's auras, 35% for anything else |
| Power Infusion 10060 | yes | +20% haste and −20% mana cost. It stacks with Icy Veins (no shared spell_group), which is a strong swing |
| Fear Ward 6346 | yes | The mage becomes immune to the next fear, e.g. the priest's Psychic Scream |
| Grace 47930 | yes (1 stack) | Almost nothing: the stolen copy raises healing received only from its caster, now the mage |
| Inspiration 15359, Focused Will 45242, Focused Casting 27828 | yes | Small defensive buffs |
| Power Word: Fortitude / Prayer of Fortitude / Divine Spirit / Shadow Protection | yes, capped at 2 min | +165 Stamina, +80 Spirit |
| Hymn of Hope max-mana buff 64904, Divine Hymn 64844 | yes | Minor |
| Inner Fire 48168 | **no** (dispel type None) | — |
| Inner Focus 14751, Borrowed Time 59891 | **no** (ATTR4_CANNOT_BE_STOLEN) | — |
| Renewed Hope 63944 / 68066, Weakened Soul 6788 | **no** (no dispel type; Weakened Soul is a debuff) | — |

The reverse also holds: anything the mage stole is a Magic buff on an enemy, so the priest can Dispel Magic it back off (2 random attempts).

### 1.4 Other mage tools versus the priest (already in the kit)

- **Counterspell** locks a school.
  - A Holy lockout stops every heal, PW:S, Penance, Dispel Magic, Mass Dispel, Fear Ward, Pain Suppression and Power Infusion.
  - The priest can still cast **Shadow** spells: Psychic Scream, SW:D, SW:P, Shadowfiend, Mana Burn.
  - Inner Focus is Physical school, so it is also still usable.
  - Improved Counterspell's 4 s silence (55021) stops everything, and it is Magic, so the priest's partner cannot remove it unless that partner is a dispeller.
- **Polymorph and Deep Freeze are Magic.** The priest can dispel them off the partner. The priest cannot dispel them off himself while stunned or polymorphed, but Mass Dispel cannot be cast then either.
- Frost Nova, Frostbite, Freeze, Shattered Barrier's root, slows and the Improved Counterspell silence are all Magic too. The friendly Dispel Magic picks randomly among them (see `priest.md` §10).

### 1.5 2010 practice

The community search (§Sources) found no 2010 thread that quantifies Spellsteal use against disc priests, so the rules here rest on the data and the code. Two points in it bear on the priest's side:
- The S8 disc builds all took **Silent Resolve** (3/3 in most strings; `priest.md` §3). That cuts every steal or dispel attempt on the priest's buffs by 30%, on top of Pain Suppression's 65% on its target.
- Power Infusion, Pain Suppression and Fear Ward are each a single stealable buff on a cooldown. A steal swings both sides: the mage gains the buff and the priest loses a 2–3 minute cooldown.

[INFER] from the mechanics, not a quoted practice.

### 1.6 Engine work for Spellsteal

New effect EFF_STEAL:
- the random pick and the chance roll as in §1.2;
- transfer with the remaining duration and current amounts, capped at 120 s;
- caster ownership changes to the mage;
- the removal must fire PE_ABSORB_BREAK-style hooks so Rapture triggers.

It needs the same random-pick dispel core as the priest's Dispel Magic (`priest.md` §13).

---

## 2. Subtlety rogue: poisons versus a healer

### 2.1 Wound Poison VII (apply 57978 → enchant 3773 → proc 57975)

| Field | Value | Source |
|---|---|---|
| Effect | MOD_HEALING_PCT **−50** (all schools), 15 s; 231 + 0.04 × AP Nature damage per application | [DBC] high |
| Stacking | Not a stacking aura (stack 0): each proc refreshes the 15 s. Against Mortal Strike (−50%) and other healing reductions only the strongest negative modifier applies, so MS + Wound = −50% | [DBC], [CODE] `game/Entities/Unit/Unit.cpp:9445-9460` high |
| Proc | 21.43 PPM (`spell_enchant_proc_data`): 64.29% per main-hand hit with a 1.8 s dagger, 50.0% per off-hand hit with a 1.4 s dagger | [SQL], `rogue.md` §D.5 high |
| Dispel | **Poison**. A priest has no poison removal (Cure Disease and Abolish Disease only remove Disease; Dispel Magic only Magic), so Wound Poison cannot be removed by a disc priest. Paladin Cleanse, shaman Cleanse Spirit, druid Abolish Poison and Dwarf Stoneform can | [DBC] high |
| Healing it hits | Every direct heal and HoT tick: Flash Heal, Penance, Renew, PoM, Binding Heal, Desperate Prayer, Glyph of PW:S heal, potions, Healthstones. **Not** the PW:S absorb. **Divine Aegis is halved too**, because it is 30% of the heal after taken modifiers | [CODE] high |

### 2.2 Mind-numbing Poison (5761 → enchant 35 → 5760)

- **Effect.** HASTE_SPELLS −30 for 10 s, Poison type. It multiplies UNIT_MOD_CAST_SPEED by 1.30. [DBC], `rogue.md` §11. high.
- **Effect on the priest:**
  - Flash Heal 1.5 s → 1.95 s before gear haste.
  - Penance channel 2.0 s → 2.6 s (the bolt interval stretches the same way).
  - Mass Dispel 0.5 s → 0.65 s; Mana Burn 2.0 s → 2.6 s (with Improved Mana Burn 2/2); Smite 2.0 s → 2.6 s (with Divine Fury 5/5).
  - The GCD is clamped at 1.5 s, so instants are not slowed.
- **Proc.** 50% per hit (enchant amount), on whichever hand carries it.
- **Stacking.** spell_group 1096, EXCLUSIVE_HIGHEST with Curse of Tongues and Slow.

### 2.3 Deadly Poison IX (57973 → enchant 3771 → 57970)

- 74 + 0.03 × AP per 3 s tick per stack, 5 stacks, 12 s, Poison. `rogue.md` §11.
- At 5 stacks each further Deadly application also casts the other weapon's poison with no roll.
- It does not reduce healing. Its role against a healer is to pressure the priest's mana by forcing heals, and, with Wound or Crippling on the other hand, to guarantee that poison.

### 2.4 How S8 rogues set poisons against healers

Context: most top rogues in S8 played Mutilate (44/2/25). Subtlety rose after the 3.3.3 buffs (23 Mar 2010). The quotes are Mutilate-era, but the poison logic carries over.

| Source | Quote |
|---|---|
| Scoopz, AJ t=151166 p2, 6 Feb 2010 | "1.8 WP/1.4 DP is superior in 2s… in 3s 1.8 DP/1.8 WP is better due to faster DP stacking on switches and… being able to shiv wound/crippling" |
| AJ t=148833 p2, 28 Jan 2010 | "wound/deadly with 1.8/1.4 always"; "no one ever uses dp/dp" |
| Stokkich, same thread | "Ideal setup… 1.8 with WP in main, 1.4 offhand with DP… 1.4 offhand with anaestetic for removing zerker rage" |
| Pregnantteen, same thread | "an OH 1.4 for MN": the only Mind-numbing mention found, and a situational one |
| Holyfierss, AJ, 17 Dec 2009 (priest side) | "Shield is your best ability against a rogue, since it prevents about 6500 damage, when a full penance will heal for about 5000 with wound up" |

Links:
- t=151166 p2: https://web.archive.org/web/20100209091909/http://www.arenajunkies.com:80/showthread.php?t=151166&page=2
- t=148833 p2: https://web.archive.org/web/20100209095006/http://www.arenajunkies.com:80/showthread.php?t=148833&page=2

**Recommendation for the simulator's Subtlety rogue against a team with a healer:**
- Main hand (1.8 s dagger): **Wound Poison VII**, 64.29% per hit, instead of Instant Poison.
- Off hand: keep **Crippling** for the kite/peel role the Sub kit relies on.
- Deadly on the off hand is the Mutilate choice. Mind-numbing on the off hand is a situational alternative against double casters.

Against teams without a healer, keep today's Instant/Crippling. Confidence: med (2010 practice is Mutilate-heavy).

### 2.5 Rogue control on a disc priest (already in the kit)

| Tool | Notes vs a disc priest |
|---|---|
| Blind 2094 | **Dispel type None**: a priest cannot dispel Blind off his partner or himself. AzerothCore puts Blind in the **fear** DR group (`[CODE] game/Spells/SpellMgr.cpp:204-205`), so a Psychic Scream and a Blind on the same target DR each other |
| Sap 51724, Gouge 1776, Cheap Shot, Kidney Shot | None type: not dispellable. Sap and Gouge break on damage |
| Kick | 5 s school lockout (Holy). The Shadow-school spells stay usable, as with Counterspell |
| Garrote silence | Physical, None type: not dispellable |
| Shadowstep, Shadow Dance, Cloak of Shadows | Cloak (None) cannot be dispelled. Mass Dispel does not remove it in 3.3.5 |
| Vanish / Stealth | Dispel type "Stealth". **Any priest DoT (SW:P, Holy Fire, Devouring Plague) breaks stealth.** AoE spells (Holy Nova, Psychic Scream, the Blood Elf's Arcane Torrent) ignore stealth when picking targets (`[CODE] game/Entities/Unit/Unit.cpp:10518`). Any hostile, non-positive hit then removes the target's stealth auras, Vanish included (`[CODE] game/Spells/Spell.cpp:3218-3219`). A rogue within 8 yd of the priest is pulled out by Psychic Scream or Arcane Torrent if the spell hits. Mass Dispel is flagged DONT_BREAK_STEALTH |

---

## 3. Arms warrior: tools against a healer

### 3.1 Already in the kit

| Tool | Notes vs a disc priest |
|---|---|
| Mortal Strike 47486 | −50% healing 10 s (does not stack with Wound Poison). Shields are untouched |
| Unrelenting Assault 46860 → 64850 | Overpower that lands on a player who is casting: MOD_DAMAGE_PERCENT_DONE −50 (magic schools) and **MOD_HEALING_DONE_PERCENT −50** on him for 6 s, dispel type None. Against a priest this halves every heal he casts for 6 s, on top of Mortal Strike on his partner. The current rules entry (`unrelenting_assault_debuff`) has the magic-damage part and a `MOD_HEAL_TAKEN_PCT 0` placeholder; it needs a healing-done modifier (`priest.md` §13) |
| Pummel 6552 | 4 s school lockout, 10 s cooldown, off the GCD; Shadow spells stay usable after a Holy lockout |
| Intercept 20252, Charge | Stuns of 3 s and 1.5 s; Pain Suppression with its glyph is still castable inside them |
| Intimidating Shout 5246 | Fear (main target 20511), fear DR with Psychic Scream and Blind. Fear Ward on the priest or partner absorbs it. Its prevention type is SILENCE (Spell.dbc), as for Piercing Howl and the shouts: a Blood Elf priest's Arcane Torrent stops the warrior from using it for 2 s |
| Berserker Rage 18499 | Removes fear, sap and incapacitate effects and grants immunity to them for 10 s (MECHANIC_IMMUNITY fear/knockout/sapped). Psychic Scream fails on the warrior |
| Bladestorm 46924 | MECHANIC_IMMUNITY_MASK 1733 means immunity to snare, root, fear, stun, sleep, charm, sap, horror, polymorph, disorient, freeze, turn and knockback (`[CODE] game/Spells/SpellInfo.cpp:2382-2404`). Not silence |
| Hamstring / Improved Hamstring / Piercing Howl | Snares and root to stay on the priest. None of them can be dispelled by the priest: Hamstring and Piercing Howl both have dispel type None in the DBC (the rules file marks the Piercing Howl daze as Magic; see `priest.md` §10) |
| Shattering Throw, Disarm | Not relevant against a priest. Shattering Throw removes Ice Block / Divine Shield; Disarm does nothing to a caster |

### 3.2 Missing standard tools

| Tool | Data | Use vs a priest team | Priority |
|---|---|---|---|
| **Spell Reflection** 23920 | 5 s, 10 s cooldown, 15 rage, off the GCD, needs a shield, Battle/Defensive stance. Reflects the next single-target harmful spell | Reflects the priest's SW:P, SW:D, Mind Blast, Smite, Holy Fire, Mana Burn, Devouring Plague and an offensive Dispel Magic (purging the warrior). The default 54/17/0 is a Smite spec, so Smite and Holy Fire are real damage worth reflecting. Not reflectable: Psychic Scream (area), Penance (ATTR1_NO_REFLECTION on the channel), Holy Nova, Mass Dispel. Much more valuable against the frost mage: Polymorph, Frostbolt, Ice Lance, Counterspell and Deep Freeze are all reflectable (`mage.md` §9) | med |
| **Shield Bash** 72 | 6 s lockout, 12 s cooldown (shares category 88 with Pummel), 10 rage, needs a shield, Battle/Defensive stance | A longer interrupt than Pummel on a Flash Heal / Mass Dispel cast | med |
| **Intervene** 3411 | Defensive stance, 25 yd, 30 s cooldown; the partner's next melee/ranged hit is redirected | Peel for a partner; no direct anti-healer value | low |
| Victory Rush, Sweeping Strikes, Cleave | — | Not anti-healer; Sweeping Strikes adds pressure on a second target | low |

Engine needs for the first two: a weapon-set swap (1H + shield) with its global/swing costs, and the reflect aura already exists (AE_SPELL_REFLECT).

### 3.3 2010 practice

| Source | Quote / content |
|---|---|
| AJ t=198660, 14 Aug 2010 (priest side) | "if there's a warrior on you just pump heals unless you see him switch to a shield or go zerker stance. if he does just fake 1 heal" |
| TonyGrey, MMO-C, 9 Jul 2010 | Macro `/cast [equipped:Shields, stance:1/2] Shield Bash; [noequipped:Shields, stance:1/2] Berserker Stance; [stance: 3] Pummel`, plus a weapon/shield swap macro for Spell Reflection |
| Tritum, AJ t=152364 p2, Feb 2010 | "if you can avoid the -75% Healing debuff": Mortal Strike's −50% taken × Unrelenting Assault's −50% done |
| Seu, same thread | "if u get ua on you you are dead. when you have shield up his rend ticks cant proc tfb" |
| AJ Warrior FAQ, 7 Dec 2009 | Majors: "Mortal Strike is a must have and Hamstring, Rending, Sweeping Strikes and Bladestorm are the most popular contenders"; minor Bloodrage "essential" |

Links:
- t=198660: https://web.archive.org/web/20100820080234/http://www.arenajunkies.com:80/showthread.php?t=198660
- t=152364 p2: https://web.archive.org/web/20100216041237/http://www.arenajunkies.com:80/showthread.php?s=8311014a94a7e970ba3147993e51a882&t=152364&page=2
- Warrior FAQ: https://web.archive.org/web/20091213171114/http://www.arenajunkies.com:80/showthread.php?t=136739

What this means for the kits:
- **Unrelenting Assault is the warrior's real anti-healer tool,** and it is already in the kit: Overpower lands on a casting priest.
  - Its healing part must be filled in (§3.1).
  - The priest's counterplay ("fake" casts when the warrior can Overpower) is a learnable behaviour, so the engine must expose the Overpower window.
- **Shield-swap interrupts and reflects** are the standard extras: Shield Bash 6 s, Spell Reflection.
- **Taste for Blood vs PW:S.** The 2010 claim is that a shield stops Rend ticks from enabling Overpower. In AzerothCore it does not:
  - Taste for Blood's proc row (-56636) has no hit mask, and done procs default to NORMAL | CRITICAL | ABSORB (`[CODE] game/Spells/SpellMgr.cpp:925-942`).
  - So a fully absorbed Rend tick still procs it. [INFER] from code.
  - The engine decides this on its own. Note the difference and pick one rule.

---

## Sources

- **3.3.5a client DBCs** (build 12340): Spell.dbc rows 30449, 57978/57975, 5761/5760, 57973/57970, 23920, 72, 6552, 20252, 3411, 18499, 46924, 676, 2094 and the priest auras listed in §1.3.
- **AzerothCore** (`azerothcore-wotlk`, HEAD 93927ec9477f):
  - `game/Spells/SpellEffects.cpp` (EffectStealBeneficialBuff 5885-5992, EffectDispel 2704-2830);
  - `game/Entities/Unit/Unit.cpp` (RemoveAurasDueToSpellBySteal 5033+, SpellHealingBonusTaken 9445+, `_IsValidAttackTarget` 10518);
  - `game/Spells/Auras/SpellAuras.cpp` (CalcDispelChance 1221-1240, Rapture 1740-1790);
  - `game/Spells/SpellMgr.cpp` (DR groups 196-210);
  - `game/Spells/SpellInfo.cpp` (immunity masks 2270-2404);
  - world DB `spell_enchant_proc_data`, `spell_group`, `spell_group_stack_rules`.
- Existing research: `rogue.md` §D.5 and §11 (poison proc rates and rules), `mage.md`, `warrior.md`, `priest.md` (default priest build).
- **2010 community sources** (via a research sub-agent; Wayback captures, MMO-Champion threads read through a summarizing fetch):
  - ArenaJunkies t=151166 p2 (Scoopz, rogue poisons, 6 Feb 2010) and t=148833 p2 (poison setups, Jan 2010): links in §2.4.
  - ArenaJunkies t=198660 (Aug 2010), t=152364 p2 (Unrelenting Assault / Taste for Blood, Feb 2010) and the Warrior FAQ t=136739 (Dec 2009): links in §3.3.
  - MMO-Champion, TonyGrey's Shield Bash / Spell Reflection swap macros (9 Jul 2010).
  - ArenaJunkies, Holyfierss on PW:S vs Wound Poison (17 Dec 2009, S7).
