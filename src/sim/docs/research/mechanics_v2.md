# AzerothCore 3.3.5a mechanics v2: stealth, crowd control, interrupts, absorbs, immunities and the full Frost Mage / Arms Warrior / Subtlety Rogue kits

**Scope:** the engine mechanics that RL_Duel still lacks for the complete Frost Mage, Arms Warrior and Subtlety Rogue kits, at level 80 vs 80. Covered:
- stealth and Shadow Sight;
- loss of control and interrupts;
- absorbs, immunities and dispels;
- warrior stances and swing abilities;
- mage cooldown tools and pets;
- rogue energy, combo points, dual wield and poisons;
- the complete DR table;
- racials and race/class base stats.

It does **not** repeat what the earlier documents already cover. Read those first:
- `mechanics_time_move_auras.md`: GCD, casting, pushback, movement, auras, the DR mechanics;
- `mechanics_damage_stats.md`: hit tables, damage pipeline, stats, rage;
- `mechanics_classes.md`: Frost/Arms spell scripts and procs.

Short names used below: the **time doc** is `mechanics_time_move_auras.md`, the **damage doc** is `mechanics_damage_stats.md`, and the **classes doc** is `mechanics_classes.md`. When this document contradicts one of them, it says so and gives the code citation. The list of corrections is in Appendix A. The rogue's per-spell table (ranks, damage, talents) belongs to the separate rogue research.

**Source and method:** `azerothcore-wotlk`, commit `93927ec` (2026-10-07). I read and grepped the code and nothing was built or run.
- DBC values were decoded from the 3.3.5a (12340) client `Spell.dbc` with a small local reader (not part of this repository).
- World-DB values are the effective rows: the base dump plus every later update replayed in file order.
- Sections 1, 2, 5, 7, 9, 10 and 11 were researched in parallel by sub-agents with the same sources and conventions, then reviewed and merged.

**Tags**

| Tag | Meaning |
|---|---|
| `[CODE] X:n` | Verified in the C++ source (abbreviation and line numbers below). |
| `[SQL] table` | Verified in the effective world-DB table. |
| `[DBC] id` | Decoded from client `Spell.dbc` (or SpellDuration/CastTimes/Range/Radius). Effect value = `BasePoints + DieSides` (DieSides 1), plus `int(RealPointsPerLevel × (level − SpellLevel))` with level clamped to `[BaseLevel, MaxLevel]` (`SI:409-449`). |
| `[INFER]` | Not verified: memory, tooltip or reasoning. The reason is given. Treat as a hint only. |

**Path abbreviations.** Paths are relative to `src/server/game/` unless noted.

| Abbr | File | Abbr | File |
|---|---|---|---|
| `U` / `U.h` | `Entities/Unit/Unit.cpp` / `.h` | `S` / `S.h` | `Spells/Spell.cpp` / `.h` |
| `UD` | `Entities/Unit/UnitDefines.h` | `SE` | `Spells/SpellEffects.cpp` |
| `O` / `O.h` | `Entities/Object/Object.cpp` / `.h` | `SI` | `Spells/SpellInfo.cpp` |
| `P` / `P.h` | `Entities/Player/Player.cpp` / `.h` | `SM` / `SM.h` | `Spells/SpellMgr.cpp` / `.h` |
| `PU` | `Entities/Player/PlayerUpdates.cpp` | `SIC` | `Spells/SpellInfoCorrections.cpp` |
| `PS` | `Entities/Player/PlayerStorage.cpp` | `SA` | `Spells/Auras/SpellAuras.cpp` |
| `SS` | `Entities/Unit/StatSystem.cpp` | `SAE` / `SAE.h` | `Spells/Auras/SpellAuraEffects.cpp` / `.h` |
| `OM` | `Globals/ObjectMgr.cpp` | `SH` | `Handlers/SpellHandler.cpp` |
| `BG` / `BGZ/` | `Battlegrounds/Battleground.cpp` / `Battlegrounds/Zones/` | `MG/` | `Movement/MovementGenerators/` |
| `SD` | `src/server/shared/SharedDefines.h` | `DB/` | `data/sql/base/db_world/` |
| `SMg` / `SWr` / `SRo` | `src/server/scripts/Spells/spell_mage.cpp` / `spell_warrior.cpp` / `spell_rogue.cpp` | `SGn` / `SIt` | `src/server/scripts/Spells/spell_generic.cpp` / `spell_item.cpp` |
| `UPD/` | `data/sql/updates/db_world/` | `Util.h` | `src/common/Utilities/Util.h` |

---

## 0. Quick reference (level 80 vs 80; details and citations in the sections)

| Topic | Value | § |
|---|---|---|
| Stealth detection range, observer's front 180° | `(30 + 5·79 + detect − stealth) × 0.3 + 1.5`, cap 30 yd → **9.0 yd** vs plain Stealth (400). Master of Deception 1/2/3: 7.5 / 6.0 / 4.5 yd | 1.2 |
| Stealth detection behind the observer | never, beyond 1.5 yd (also with Shadow Sight) | 1.2 |
| Vanish improved stealth 26888 | +460 for 10 s → undetectable beyond 1.5 yd | 1.2, 1.7 |
| Visibility re-evaluation | ≈ every 300 ms while a unit moves ≥ 1 yd; immediately on stealth/invisibility aura changes | 1.8 |
| Stealth | out of combat only; −30 % speed (strongest-slow rule); 10 s cooldown from stealth **end** | 1.6 |
| Shadow Sight orbs | spawn 90 s after the gates; pickup ≈ 4.5 yd; respawn 90 s after pickup; buff 34709: 15 s, detects stealth (front) and invisibility, +5 % damage taken, not removed by damage | 2 |
| Damage break, TAKE_DAMAGE CC (Polymorph, Sap, Gouge, Blind, cower) | any damage event, incl. DoT ticks and fully absorbed hits, except the CC's own spell | 3.5 |
| Damage break, capped CC (Frost Nova, Frostbite, Freeze, Shattered Barrier, area fear) | 2652 accumulated post-absorb damage | 3.5 |
| Polymorph regeneration | `int(MaxHP/3)` every 2 s, first tick 1 s after it lands | 3.7 |
| Fear movement | legs ≤ 30 yd at run speed (+25 % from Intimidating Shout), 0.8–1.5 s pause between legs | 3.3 |
| Confuse movement | walk speed 2.5 yd/s × slows (Blind 1.0), 4×4 yd box, 0.6–1.2 s pauses | 3.4 |
| Lockouts | Counterspell 8 s · Shield Bash 6 s · Kick 5 s · Pummel 4 s; only spells with PreventionType SILENCE in the interrupted school(s) | 4 |
| Interrupt silences | Improved Counterspell 2/4 s, Improved Kick 2 s (50/100 %), Arcane Torrent 2 s (8 yd); trigger on hit, not on interrupt | 4.4-4.5 |
| Absorb order | after crit and resilience, before the duel clamp; partial resist → wards → Ice Barrier → other school absorbs → Mana Shield | 5.1-5.3 |
| Ice Barrier (glyphed) | `int(3300 × 1.3) + int(0.8068 × SP × 1.3)` = 7749 at 3298 SP; Shattered Barrier only when emptied by damage | 5.5 |
| Mana Shield | `1330 + int(0.8053 × SP)`, 1.5 mana per point | 5.6 |
| Cheat Death | lethal hit → 10 % HP, 60 s internal cooldown, then 3 s of resilience-scaled reduction (max 90 %); acts before the duel clamp | 5.8 |
| Ice Block | 10 s school immunity + self-stun; castable through **any** CC server-side; purges hostile auras; Hypothermia 30 s; only Shattering Throw removes it early | 6.2 |
| Cloak of Shadows | −90 % hit for magic-table spells (5 s); removes MAGIC-class / dispellable harmful auras, stopping at the first bleed (spell-ID order) | 6.3 |
| PvP trinket 42292 | removes CHARM, DISORIENTED, FEAR, ROOT, SLEEP, SNARE, STUN, FREEZE, KNOCKOUT, POLYMORPH, BANISH, SHACKLE, TURN, HORROR, DAZE, SAPPED. **Not** silence or disarm | 6.8 |
| Bladestorm immunity | all stuns, roots, snares, fears, confuses (mask 1733), plus the MOD_STUN/MOD_CONFUSE/MOD_FEAR/MOD_ROOT/snare aura types; not disarm | 6.5 |
| Berserker Rage | FEAR, KNOCKOUT (Gouge), SAPPED immunity and purge | 6.6 |
| Stances | off GCD, 1 s shared cooldown; leaving a stance keeps ≤ 25 rage (Stance Mastery 10 + Tactical Mastery 15). Battle +10 % ArP; Defensive −10 % taken, −5 % done; Berserker +3 % crit, +5 % taken | 7.1 |
| Heroic Strike / Cleave | queued off GCD (rage checked), paid at the swing; not enough rage → white swing; survives stuns; cancelled by AttackStop, cast-time spells, disarm or a weapon swap | 7.3 |
| Slam | 1.5 s, unhasted; freezes the swing timer, no reset; no pushback; cannot be kicked; can only miss | 7.4 |
| Intimidating Shout in 1v1 | the target gets the 8 s "cower" stun (mechanic FEAR), broken by any damage; the real fear only hits other targets (pets) | 3.7, 7.9 |
| Bladestorm | 7 hits over 6 s (t = 0..6), 8 yd (+2.66); only Heroic Strike/Cleave usable (no trinket); auto-attack continues; ended by disarm | 7.11 |
| Spell Reflection | shield needed; the reflect roll precedes the hit roll at the enemy's launch; it hits the caster at 1.5× flight time; the charge is spent at the original arrival | 7.12 |
| Weapon swap (2H ↔ 1H+shield) | one action in combat (equipment set): 1.5 s GCD (restarts the GCD) + 1.5 s re-swap lock, no swing reset; blocked while stunned, casting or disarmed | 7.13 |
| Shared warrior cooldowns | Pummel ↔ Shield Bash (category 88); Recklessness / Retaliation / Shield Wall 12 s cross-lockout; Charge and Intercept do **not** share | 7.2 |
| Cold Snap | off GCD; resets Frost Nova, Cone of Cold, Ice Barrier, Frost Ward, Ice Block, Icy Veins, Deep Freeze, Water Elemental; Hypothermia stays; it is itself locked by a Frost lockout | 8.2 |
| Cone of Cold | 104° arc, 10 yd (+2.66 leeway quirk) | 8.5 |
| Energy | 10/s continuous (× regen % auras), max 100 (+10 Vigor); avoided ability refund 75–100 % | 9.1-9.2 |
| Combo points | on the rogue, one target, max 5, no decay, gained in the finish phase, kept if the finisher misses | 9.3 |
| Dual wield | white miss +19 % (cap 60); off-hand ×0.5 (0.75 with Dual Wield Spec 5/5); hands ≥ 200 ms apart | 9.4 |
| Poisons | chance = `unhastedSpeed_ms × PPM / 600` (Instant 8.53, Wound 21.43) or flat (Deadly 30 %, Crippling/Mind-numbing 50 %); one shared Deadly Poison aura, 5 stacks; at 5 stacks the other weapon's poison is applied too | 9.5 |
| DR | 10 groups needed (§10.4); 100/50/25 %/immune; 10 s PvP cap before DR; Hardiness after DR | 10 |
| Base stats (Str/Agi/Sta/Int/Spi, HP base) | Orc Warrior 177/110/160/33/61, 8121 · Undead Mage 35/41/59/179/179, 6963 (+3268 mana) · Blood Elf Rogue 110/191/105/46/65, 7604 | 11.5 |

---

## 1. Stealth and detection

Paths not in the abbreviation table are given relative to `src/server/game/` (for example `Maps/Map.cpp`, `Grids/Notifiers/GridNotifiers.cpp`, `Entities/GameObject/GameObject.cpp`, `Misc/DynamicVisibility.h`, `Handlers/CombatHandler.cpp`).

### 1.1 The visibility pipeline

Every "can A see B" question goes through `WorldObject::CanSeeOrDetect(obj, ignoreStealth = false, distanceCheck = false, checkAlert = false)` `[CODE] O:1815-1956, O.h:621`:

```
if obj == self: true
if CanNeverSee(obj) (different map/phase): false                         O:1958-1969
if obj.IsAlwaysVisibleFor(self) or self.CanAlwaysSee(obj): true          (own pets, farsight target)
if distanceCheck: obj must be within self.GetSightRange()                 O:1858-1912  (arena/BG: 250 yd, see 2.1)
GM / ghost / despawn checks                                               O:1914-1943
return CanDetect(obj, ignoreStealth, checkClient = !distanceCheck)        O:1950
```

`CanDetect` `[CODE] O:1971-2004`:

```
seer = self, or self's charmer/owner (pets use their master's detection)  O:1975-1978
if obj.IsAlwaysDetectableFor(seer): true                                  O:1980
if not ignoreStealth:
    if not seer.CanDetectInvisibilityOf(obj): false                       O:1985-1988   (no client fallback)
    if not seer.CanDetectStealthOf(obj):
        if checkClient and self is a player and self.HaveAtClient(obj): pass   O:1993-1997
        else: false
true
```

`HaveAtClient(obj)` means "obj is currently in this player's client object list", that is, the result of the last visibility update (1.8). Two consequences:

- **Visibility updates** (who appears on whose client) call `CanSeeOrDetect(obj, false, true)`: distance check on, `checkClient = false`, so the stealth test is applied strictly `[CODE] PU:1708-1731, PU:1744-1771`.
- **Targeting checks** (spell targets, attack targets) call it with `distanceCheck = false`, so `checkClient = true`: a stealthed unit that **failed** detection is still a legal target **as long as it is still on the player's client**, i.e. until the next visibility update removes it. This fallback applies to stealth only, never to invisibility.

**Always-detectable exceptions** `[CODE] U:10840-10856, P:11647-11666, P:2325-2336`:

| Case | Effect |
|---|---|
| Target carries a `SPELL_AURA_MOD_STALKED` (68) aura cast by the seer (Hunter's Mark type) | Seer always detects it. None of the three kits has one. |
| Same group/raid (`Visibility.GroupMode = 1` → raid, `src/server/apps/worldserver/worldserver.conf.dist:1280`) | Always detectable (checked in `Unit::IsAlwaysDetectableFor`, `U:10848-10853`). |
| Duel opponent | `Player::IsAlwaysDetectableFor` returns false for the duel opponent (`P:11652-11655`), but only **after** `Unit::IsAlwaysDetectableFor` already returned true for a same-raid opponent. Quirk: grouped duelists always see each other's stealth. Ungrouped duelists and arena opponents: no exception. |
| Dead player | Can never detect stealth (`O:2078-2081`). |

There is no "in combat with each other" exception for visibility. There is one for **attack validity** only, see 1.4.

### 1.2 Stealth detection formula (`WorldObject::CanDetectStealthOf`) `[CODE] O:2069-2146`

```
if target has no stealth flag: detected                                   O:2075-2076
d   = 3D exact centre-to-centre distance (GetExactDist, no sizes removed) O:2083
cr  = observer.GetCombatReach()  (1.5 for a player)                       O:2084-2087
if d < cr: detected                                     # any direction   O:2089-2090
if not observer.HasInArc(pi, target): NOT detected      # rear half-plane O:2092-2093
for each stealth type t set on the target (rogues: STEALTH_GENERAL = 0):
    if observer has SPELL_AURA_DETECT_STEALTH (228) with MiscValue t: detected   O:2100-2102
    det = 30 + (observerLevel - 1) * 5                                    O:2105-2110
        + observer.m_stealthDetect[t]                                     O:2113
        - target.m_stealth[t]                                             O:2121
    R   = det * 0.3 + cr                                                  O:2124
    if observer is a player: R = min(R, 30.0)  (MAX_PLAYER_STEALTH_DETECT_RANGE, U.h:642)   O:2129-2130
    if d > R: NOT detected                                                O:2141-2142
detected
```

- `HasInArc(pi, target)` is the strict front half-plane: `|normalize(angle(observer→target) − observer.orientation)| ≤ π/2`, boundaries inclusive, no target-size widening `[CODE] Entities/Object/Position.cpp:148-180`.
- **There is no reduced "behind" range in AzerothCore: a stealthed unit outside the observer's front 180° is undetectable at any distance beyond 1.5 yd.** The rear test also comes before the Shadow Sight test, so Shadow Sight does not reveal a rogue behind you either.
- `observerLevel` is `Unit::getLevelForTarget` = the observer's own level `[CODE] U.h:1112`.

**Where the numbers come from:**

| Term | Source | Value at level 80 |
|---|---|---|
| Rogue Stealth 1784 | `[DBC] 1784` e1 `MOD_STEALTH` misc 0, BasePoints 4, DieSides 1, RealPointsPerLevel 5.0, BaseLevel 1, SpellLevel 1, MaxLevel 0. `CalcValue`: `4 + int(5.0 × (80 − max(1,1))) + 1` `[CODE] SI:409-448` | **400** |
| `SPELL_AURA_MOD_STEALTH` (16) | adds its amount to `m_stealth[misc]` and sets the flag `[CODE] SAE:1770-1817` | |
| `SPELL_AURA_MOD_STEALTH_LEVEL` (154) | adds to `m_stealth[misc]` without setting the flag `[CODE] SAE:1819-1834` | Master of Deception 13958/13970/13971 (Subtlety tier 1): **+5/+10/+15** `[DBC]` |
| `SPELL_AURA_MOD_STEALTH_DETECT` (17) | adds to `m_stealthDetect[misc]` `[CODE] SAE:1745-1768` | Heightened Senses 30894/30895 (rogue Subtlety): **+3/+6** `[DBC]`. `[DBC scan]`: no mage, warrior or rogue family spell has aura 17 or 228; the only detection aura (19) is mage Invisibility 32612's own. No Orc, Undead or Blood Elf racial has one either. Items not checked `[INFER]`: none expected. |
| `SPELL_AURA_DETECT_STEALTH` (228) | presence test only; handler is `HandleNoImmediateEffect` `[CODE] SAE:293` | Shadow Sight 34709 e0, misc 0 (section 2) |
| Vanish improved stealth 26888 | `[DBC] 26888` e1 `MOD_STEALTH` BP 369 + DieSides 1, RealPointsPerLevel 5, Base/Spell level 62, MaxLevel 81 → `369 + 5 × (80 − 62) + 1` | **+460**, stacks additively with Stealth 1784 |

**Level-80 player observer vs level-80 rogue** (base detection 425, `cr` = 1.5):

| Rogue state | `det` | R (front 180°) | Behind |
|---|---|---|---|
| Stealth, no talent | 425 − 400 = 25 | 25 × 0.3 + 1.5 = **9.0 yd** | only d < 1.5 |
| Stealth + Master of Deception 1/2/3 | 20 / 15 / 10 | **7.5 / 6.0 / 4.5 yd** | only d < 1.5 |
| Stealth + Vanish 26888 (first 10 s), with or without MoD | ≤ 425 − 860 = −435 | negative, so **only d < 1.5** | only d < 1.5 |
| Observer is a rogue with Heightened Senses 2/2 (mirror match) | +6 | +1.8 yd to the rows above | — |
| Observer has Shadow Sight 34709 | n/a | **detected at any distance in front** (up to the 250 yd sight range) | only d < 1.5 |

Detection holds when `d ≤ R` (the code rejects only `d > R`). All distances are centre-to-centre. An untalented stealthed rogue is therefore seen at 9.0 yd in front, before he is in melee reach (5.0 yd auto-attack, 6.0 yd abilities, earlier docs). With Master of Deception 3/3 the 4.5 yd range is already inside melee reach.

### 1.3 Invisibility detection (mage Invisibility 66 → 32612) `[CODE] O:2006-2067`

Mage-side timing (fade, Sanctuary, combat drop) is in §8. Detection rules only:

- `m_invisibility[type]` comes from `SPELL_AURA_MOD_INVISIBILITY` (18) and `m_invisibilityDetect[type]` from `SPELL_AURA_MOD_INVISIBILITY_DETECT` (19) `[CODE] SAE:1653-1743`.
- `32612` `[DBC]`: e1 `MOD_INVISIBILITY` misc 0 (`INVISIBILITY_GENERAL`), `339 + 5 × (80 − 68) + 1` = **400**; e2 `MOD_INVISIBILITY_DETECT` misc 0, **1000**.
- Seer S, target T:
  1. Every invisibility type flagged on T must be in S's detect flags, or S must itself be invisible with that type (`O:2008-2014`).
  2. **Reverse rule.** If T is a unit, every invisibility type flagged on S must be detectable by T, or T must be invisible with the same type (`O:2019-2047`). **So an invisible mage cannot see a warrior or rogue who lacks GENERAL invisibility detection.** Both are blind to each other.
  3. For each type: two units that are both invisible with that type see each other. Otherwise S needs `detect[type] ≥ T.invis[type]` (`O:2049-2064`).
- There is **no distance, facing or level term** for invisibility. An invisible mage is undetectable even at 0 yd. The `HaveAtClient` fallback does not apply (1.1).
- Shadow Sight e1 gives `MOD_INVISIBILITY_DETECT` misc 0 **9999** `[DBC] 34709`, so its holder sees an invisible mage in every direction (no arc test for invisibility).

### 1.4 What a player can do against a unit it does not detect

| Action | Rule | Source |
|---|---|---|
| Select it | The client cannot (the unit is destroyed on the client). The server does not validate selection. | `Handlers/MiscHandler.cpp:534-539` `[INFER client]` |
| Start auto-attack | `CMSG_ATTACKSWING` requires `IsValidAttackTarget`, which requires `CanSeeOrDetect(target, ignoreStealth, distanceCheck = false)` (so `HaveAtClient` saves a stealthed target that is still on the client). | `Handlers/CombatHandler.cpp:44-49`, `U:10516-10519` |
| Attack-validity exception | Stealth is ignored if the target is a player with a stealth aura, the target `IsInCombat()`, **and** the attacker is in combat with it. After Vanish the rogue's PvP combat is suppressed, so this does not apply. | `U:10518` |
| Ongoing auto-attack | The swing loop has **no visibility check** (only range and facing). The client drops its target when the unit is destroyed `[INFER]`. Vanish explicitly stops all attackers (1.7). | `PU:159-241` |
| Single-target spell (explicit target), at cast start **and** at cast completion | `SpellInfo::CheckTarget(caster, target, implicit = false)`, i.e. the full stealth and invisibility test with the client fallback. It fails with `SPELL_FAILED_BAD_TARGETS`. At completion that means no cost and no cooldown, and the GCD stays (earlier doc §3.8). | `SI:1682-1684`, `S:6085-6089` (inside `CheckCast`), `S:2406-2411` |
| Cast already in progress | `Spell::update` only cancels if the target object no longer exists (`S:4536-4541`). The cast continues and is re-checked at completion (row above). Vanish/Sanctuary interrupts it at once (1.7). | |
| AoE (any spell with an area effect) | Stealth **and** invisibility are ignored: `CheckTarget(…, implicit = true)` passes `ignoreStealth = true`, and `IsValidAttackTarget(target, bySpell)` ignores stealth when `bySpell->IsAffectingArea()`. Frost Nova, Cone of Cold, Blizzard, Thunder Clap, Whirlwind, Bladestorm ticks, Demoralizing Shout, Fan of Knives and Arcane Torrent all hit undetected units in their radius. | `SI:1683`, `U:10518`, `S:9356-9379` |
| Projectile already in flight | Impact has no visibility check. The spell lands and breaks stealth (1.5), **unless** the target used a Sanctuary effect (Vanish, 32612) at or after the launch (1.7). | `S:2627-2706`, `S:3141-3157` |
| Spell attributes that allow targeting unseen units | `SPELL_ATTR6_IGNORE_PHASE_SHIFT` (0x2000, "can target invisible") skips the visibility test. **No player spell of the mage, warrior or rogue families has it** `[DBC scan]`. | `SI:1683`, `U:10518` |

### 1.5 What breaks stealth

Stealth 1784 `[DBC]`: `AuraInterruptFlags 0x23C04` = CAST | TALK | USE | MELEE_ATTACK | SPELL_ATTACK | MOUNT. `ProcFlags 0xA22A8` = taken melee auto, melee-class spell, ranged auto, ranged-class spell, NONE-class negative spell, MAGIC-class negative spell, and **TAKEN_PERIODIC**. `ProcChance` 100, `ProcCharges` 1. `Dispel` = Stealth. Duration infinite.

Vanish aura 26888 `[DBC]`: `AuraInterruptFlags 0x13C00` = TALK | USE | MELEE_ATTACK | SPELL_ATTACK | 0x10000. **No CAST flag and no ProcFlags.** Duration 10 s.

| # | Trigger | Removes | Source |
|---|---|---|---|
| 1 | **The rogue casts any spell that lacks `SPELL_ATTR1_ALLOW_WHILE_STEALTHED` (0x20).** This happens at `Spell::prepare`, after the strict `CheckCast` has passed and before an instant resolves. A cast that fails its checks does not break stealth. Triggered casts with `TRIGGERED_IGNORE_AURA_INTERRUPT_FLAGS` are exempt. Item uses count, so the PvP trinket 42292 breaks it. | Auras with CAST (1784) and SPELL_ATTACK (1784 and 26888) | `S:3755-3768`, `SI:1316-1319` |
| 2 | **The rogue's first actual melee swing** (`AttackerStateUpdate`). Starting auto-attack (`Unit::Attack`) does not break stealth, but the first swing that fires in range and facing does. | MELEE_ATTACK (1784, 26888) | `U:2760-2784`, `U:7074-7166` |
| 3 | **Hit by a hostile, non-positive spell** that actually lands (`SPELL_MISS_NONE`), is not triggered by an aura (`m_triggeredByAuraSpell`), and lacks `SPELL_ATTR0_CU_DONT_BREAK_STEALTH`. Damage is not required: a pure debuff counts. A hit fully immune is skipped (`S:3095-3126`). | **All** `MOD_STEALTH` auras (1784 and 26888) | `S:3218-3219`, `S:2709-2745` |
| 4 | **Proc path on Stealth 1784.** Any taken event in its ProcFlags with a NORMAL or CRITICAL hit mask removes it (one charge, 100 %). That covers DoT ticks, aura-triggered spells (the generated entry has `TRIGGERED_CAN_PROC`) and landed white swings. Exempt: positive spells, events from non-hostile actors, and `CU_DONT_BREAK_STEALTH` spells. Misses, dodges, full resists and **fully absorbed white swings** do not proc. A fully absorbed spell still carries NORMAL, so it procs (and #3 applies anyway). | 1784 only. **26888 survives DoT ticks**, see the note below. | `SM:1960, SM:1994-1996, SM:2165-2289, SM:923-942`, `SA:2246-2266`, `U:126-181`, `U:195-255` |
| 5 | Rogue casts Stealth again, cancels it (right-click; it is a positive, cancellable aura), mounts, talks to an NPC or uses an object. | 1784 | `[DBC]` flags |

- **Rogue abilities that do not break stealth** (`ALLOW_WHILE_STEALTHED`) `[DBC scan]`: Sap, Premeditation, Distract, Vanish, Sprint, Shadowstep, Cold Blood, Preparation, Cloak of Shadows, Slice and Dice, Tricks of the Trade, Hunger for Blood, Pick Pocket, Disarm Trap and all poison applications. Killing Spree removes stealth itself when it picks its targets (`SRo:394-404`). Openers (Ambush, Garrote, Cheap Shot) and Shadow Dance **do** break it: at `prepare`, after their `ONLY_STEALTHED` check has passed.
- **Racials and trinket** `[DBC]`: Blood Fury 20572 does not break stealth. Arcane Torrent 25046/28730, PvP trinket 42292, Every Man for Himself 59752 and Will of the Forsaken 7744 do.
- **`CU_DONT_BREAK_STEALTH` spells relevant here** `[SQL] spell_custom_attr`: Piercing Howl 23600 (and other ranks), Distract 1725, Premeditation 14183, Mirror Image 58831-58834, Intervene 59667. Piercing Howl therefore snares a stealthed rogue without revealing him.
- **Vanish quirk** `[CODE+DBC]`: while 26888 is up (10 s), a DoT tick removes 1784 (#4) but not 26888, so the rogue stays stealthed. 26888 alone gives `det` = 425 − 460 < 0, i.e. undetectable beyond 1.5 yd. Only #1, #2, #3 or expiry end it.
- **Reveal timing**: removing the last `MOD_STEALTH` aura forces an immediate visibility update for every nearby player (`SAE:1815-1816`), so the rogue reappears in the same server tick.
- **Stealth itself stops auto-attack**: Stealth, Vanish, Sap and Invisibility have `SPELL_ATTR0_CANCELS_AUTO_ATTACK_COMBAT`, which calls `AttackStop()` on the caster at a successful `Spell::finish` (`S:4699-4701`).

### 1.6 Using Stealth: cooldown, combat, openers, speed

| Rule | Value | Source |
|---|---|---|
| Combat | `SPELL_ATTR0_NOT_IN_COMBAT_ONLY_PEACEFUL` → `SPELL_FAILED_AFFECTING_COMBAT` while `IsInCombat()`. PvP combat lasts 5 s after the last direct hostile action; DoT ticks do not refresh it (earlier doc §8). | `S:5984-5985` |
| Other cast checks | `CasterAuraStateNot = 12` (Faerie Fire) `[DBC]`. Instant, castable while moving, cost 0, off the GCD (`StartRecoveryTime 0`, category 1178). | `[DBC] 1784` |
| Cooldown | Category 38, `CategoryRecoveryTime` **10 000 ms**, `ATTR0_COOLDOWN_ON_EVENT`: infinite while the aura is up, the 10 s start when Stealth is removed. Camouflage 13975/14062/14063 gives `SPELLMOD_COOLDOWN` −2000/−4000/−6000 → **8/6/4 s**. | `SA:445-456, SA:481-488` `[DBC]` |
| Stealth-only abilities | Two independent checks, both only at the strict (start) `CheckCast` and both skipped by an affecting `SPELL_AURA_MOD_IGNORE_SHAPESHIFT`: (a) `Stances` mask `0x20000000` (form 30, `FORM_STEALTH`): `CheckShapeshift` returns OK if `1 << (form − 1)` is in `Stances`, else `ONLY_SHAPESHIFT`; (b) `SPELL_ATTR0_ONLY_STEALTHED` → `SPELL_FAILED_ONLY_STEALTHED` unless `HasStealthAura()`. Ambush 48691, Cheap Shot 1833, Garrote 48676 and Sap 51724 have both; Premeditation 14183 has only (a). | `S:5920-5944`, `SI:1468-1509` `[DBC]` |
| Shadow Dance 51713 | 6 s, 60 s cooldown, off the GCD `[DBC]`. e0 `MOD_IGNORE_SHAPESHIFT` with class mask [0x80000780, 0x2020, 0]: Sap, Garrote, Ambush, Cheap Shot, Premeditation, Pick Pocket, Disarm Trap. These skip both checks above **without stealth**. e2 `MOD_SHAPESHIFT` form 13 (`FORM_SHADOW_DANCE`). Casting it breaks Stealth (no `ALLOW_WHILE_STEALTHED`). It grants no stealth and no detection change. | `S:5924-5933` |
| Movement speed | e2 `MOD_DECREASE_SPEED` (mechanic NONE): `−31 + 1` = **−30 %**. Camouflage adds `SPELLMOD_EFFECT3` +5/+10/+15 → −25/−20/−15 %. | `[DBC] 1784, 13975-14063` |
| Speed combination | Only the **strongest** `MOD_DECREASE_SPEED` applies (`U:11036`) and only the **largest** `MOD_INCREASE_SPEED` (`U:10900`): `run = 7.0 × (1 + maxInc) × (1 + strongestSlow)`. Stealth alone: **4.9 yd/s** (5.95 with Camouflage 3/3). Stealth + Sprint 11305 (+70 %, 15 s): 7.0 × 1.7 × 0.7 = **8.33 yd/s**. Stealth + Hamstring: 50 % beats 30 %, so 3.5 yd/s. Backpedal gets only the slow: 4.5 × 0.7 = 3.15 yd/s. Fleet Footed 31208/31209 is `MOD_INCREASE_SPEED` +8/+15 and does not stack with Sprint or Shadowstep (+70 %, 3 s). | earlier doc §5.2 |
| Mechanic | The stealth slow has mechanic NONE, so Vanish, the PvP trinket or Cloak never remove it. | `[DBC]` |

### 1.7 Vanish (26889, rank 3) and the Sanctuary effect

`[DBC] 26889`: Category 39, `CategoryRecoveryTime` 180 000 ms, off the GCD, cost 0, `PreventionType` PACIFY. It has no `ALLOW_WHILE_STUNNED`, so it cannot be used while stunned. `ALLOW_WHILE_STEALTHED`. Effects:

| Effect | What it does |
|---|---|
| e0 `TRIGGER_SPELL` 26888 | Improved stealth +460 for 10 s, flags as in 1.5. Also an e2 `MOD_INCREASE_SPEED` of +0 (BP −1, DieSides 1). |
| e1 `TRIGGER_SPELL` 18461 "Vanish Purge" | Server-side spell `[SQL] spell_dbc 18461`: two `MECHANIC_IMMUNITY` auras (ROOT, SNARE), duration index 36 = **1000 ms**. The script removes every aura whose mechanic mask contains ROOT or SNARE (`SRo:726-754`, `U:5287-5302`, `SI:1926-1935`). That covers Frost Nova, Freeze, Shattered Barrier (effect mechanic ROOT), Frostbite and Improved Hamstring (spell mechanic ROOT), and Frostbolt, Cone of Cold and Hamstring (effect mechanic SNARE) `[DBC]`. |
| e2 `SANCTUARY` + script `spell_rog_vanish` | The script removes `MOD_STALKED` and, if the rogue is not already stealthed, clears the Stealth cooldown and casts Stealth 1784 (triggered, so the combat check is skipped) (`SRo:756-790`). |

`Spell::EffectSanctuary` `[CODE] SE:4203-4261`:

1. `CombatStop(false, false)` for a player outside a dungeon (`SE:4213-4217`). This means `AttackStop()` for the rogue, `RemoveAllAttackers()` (every unit auto-attacking the rogue calls `AttackStop()`, which also clears its target and **interrupts its queued on-next-swing spell**), and `SuppressPvPCombat()`, so the rogue is out of combat and others' references are suppressed (`U:7273-7291, U:7371-7382, U:7240-7270`).
2. Every unfriendly unit within its visibility range that is casting a spell whose unit target is the rogue has that spell **interrupted** (`SE:4225-4257`).
3. `m_lastSanctuaryTime = now` (`SE:4260`). At impact, `DoAllEffectOnTarget` then **silently drops** (no miss result) every non-positive delayed projectile launched at or before that time (`now − flightTime ≤ m_lastSanctuaryTime`). It also drops every non-delayed hostile spell that lands within **400 ms** after the Sanctuary (`S:2670-2679`).

### 1.8 How often visibility updates

| Trigger | Latency | Source |
|---|---|---|
| A player relocates (any movement packet that changes x/y/z) | `AddToNotify(NOTIFY_VISIBILITY_CHANGED)` arms a timer `D = 300 ms` (arena and continent maps with fewer than 500 sessions), set to `D/2 = 150 ms` if the last notify was at least 150 ms ago, else `D − elapsed`. When it expires, the unit is queued and processed at the end of `Map::Update`. | `Maps/Map.cpp:804-824`, `O:3079-3103`, `U:523-546`, `Maps/Map.cpp:522, 698-705`, `Misc/DynamicVisibility.h:34-44` |
| Processing that notify | Skipped unless the player has moved **at least 1 yd** (`requiredMoveDistanceSq = 1.0`) since its last processed notify position. Otherwise `PlayerRelocationNotifier` re-evaluates **both directions** for every player in sight range: what the mover sees and who sees the mover. | `U:16009-16030`, `Grids/Notifiers/GridNotifiers.cpp:147-155` |
| Turning in place | **No update** (`UpdatePosition` with turn only, unless far-sight). The facing that matters for the rear test is read at the next relocation-driven update. | `U:15648-15654` |
| Stealth or invisibility applied or removed | Immediate forced update for all nearby players, same tick. | `SAE:1734-1742, SAE:1808-1816` |
| Detection auras (17, 19, e.g. Shadow Sight pickup), Stealth Level aura | Forced update deferred to the end of that player's next `Player::Update` (`bRequestForcedVisibilityUpdate`), at most one tick later. | `SAE:1675, SAE:1767, SAE:1833`, `PU:1645-1663, PU:424-430` |

Net effect: while either duelist keeps moving, the pair is re-evaluated about every **300 ms** (the first time 150 ms after movement starts). If both stand still, or one only turns, the last result stays. Positions themselves only change on client packets (earlier doc §10).

### 1.9 Simulator model (proposal)

- Per unit: `stealth[STEALTH_GENERAL]` = Σ `MOD_STEALTH` + Σ `MOD_STEALTH_LEVEL`, `stealth_flag` = any `MOD_STEALTH` aura, `stealth_detect`, `detect_stealth_aura` (Shadow Sight), `invis_value/invis_flag`, `invis_detect`.
- Per ordered pair (observer, target): a boolean `seen`, recomputed with the 1.2/1.3 rules
  - immediately when any stealth or invisibility aura is applied or removed on either unit, or a detection aura changes (next tick);
  - otherwise on a 300 ms visibility clock, only if one of the two moved at least 1 yd since the pair's last evaluation. A simpler acceptable option is every 300 ms unconditionally `[INFER]`.
- Observation: hide the target's position, auras and cast bar when `seen` is false (use the last known value or a mask).
- Action masks:
  - single-target spells and starting auto-attack at an unseen target are invalid (`seen` already includes the 300 ms lag, which reproduces the `HaveAtClient` fallback);
  - re-check `seen` at cast completion;
  - drop the observer's auto-attack when `seen` becomes false `[INFER client]`.
- AoE effects ignore `seen`.
- Breaking: rules 1.5 #1–#4, with Vanish handled per 1.7. Then reveal at once (`seen` = true for everyone on that tick if no stealth aura remains).

---

## 2. Arena Shadow Sight orbs

### 2.1 Objects, positions and timing

All five 3.3.5a arenas use the same two game objects, **184663** and **184664** "Shadow Sight" `[SQL] gameobject_template`: type 6 (`GAMEOBJECT_TYPE_TRAP`), Data2 diameter = **5**, Data3 spell = **34709**, Data4 trap type = **1** (despawn after cast), Data5 cooldown = 3 s, displayId 5932.

| Arena (map) | Orb 1 (x, y, z) | Orb 2 (x, y, z) | Spawn | Source |
|---|---|---|---|---|
| Nagrand (559) | 4009.19, 2895.25, 13.05 | 4103.33, 2946.35, 13.05 | `SpawnBGObject(buff, 90)` at doors open. The orbs are not despawned at close-doors, but nobody can reach them before the gates open. | `BGZ/BattlegroundNA.cpp:28-42, 82-83` |
| Blade's Edge (562) | 6249.04, 275.32, 11.22 | 6228.26, 249.57, 11.22 | close-doors: `RESPAWN_ONE_DAY` (hidden); open: 90 | `BGZ/BattlegroundBE.cpp:30-46, 106-107` |
| Ruins of Lordaeron (572) | 1328.72, 1632.72, 36.73 | 1243.30, 1699.17, 34.87 | open: 90 (like Nagrand, live but out of reach before the gates) | `BGZ/BattlegroundRL.cpp:29-42, 107-108` |
| Dalaran Sewers (617) | 1291.70, 813.42, 7.11 | 1291.70, 768.91, 7.11 | open: 90 (as above) | `BGZ/BattlegroundDS.cpp:96-109, 193-194` |
| Ring of Valor (618) | 735.55, −284.79, 28.28 | 791.22, −284.79, 28.28 | open: 90 (as above; no close-doors override) | `BGZ/BattlegroundRV.cpp:161-168, 226-227` |

Geometry relative to the midpoint of the two team start points (`[SQL] battleground_template` + `game_graveyard`; computed with `mech_agent/arena_geom.py`). `u` is the axis from team 1 to team 2, `v` is perpendicular to it.

| Arena | Start separation | Orbs (u, v), distance from centre |
|---|---|---|
| Nagrand | 120.7 yd | (−1.1, −53.3) and (−0.9, +53.8): on the perpendicular axis, **~53.5 yd** |
| Blade's Edge | 119.8 yd | (−14.9, −7.2) and (+15.1, +6.8): on the bridge, **~16.5 yd**, 6 yd above the starts |
| Ruins of Lordaeron | 159.4 yd | (+37.3, +38.4) and (−38.0, −39.3): diagonal, **~54 yd** |
| Dalaran Sewers | 153.1 yd | (+9.4, +20.4) and (−5.9, −21.4): beside the central waterfall, **~22 yd** |
| Ring of Valor | 21.0 yd (elevators) | (−0.2, −28.2) and (+0.8, +27.5): perpendicular, **~28 yd** |

**Timeline** `[CODE] BG:480-667, Arena.cpp:67-70`:

1. Players join with status `WAIT_JOIN`. Each gets **Arena Preparation 32727** (`BG:1224-1228`). `[DBC]`: −100 % power cost for all schools, `MOD_INVISIBILITY` type 4 = 100, and `UNIT_FLAG_PREPARATION`. Every player has the same type-4 invisibility, so everyone in the arena still sees each other (1.3 rule 3). During preparation the map visibility range is 30 yd (`BG:591-593`), and every 5 s all health and powers are reset (`BG:487-492`).
2. The preparation lasts `Arena.PrepTime` = **60 s** (`src/server/apps/worldserver/worldserver.conf.dist:4078`, `World/WorldConfig.cpp:469`). Announcements come at 60/30/15 s.
3. At 0 s (`BG:575-620`):
   - `StartingEventOpenDoors()` runs and the status becomes `IN_PROGRESS`;
   - map visibility becomes 250 yd (`Visibility.Distance.BGArenas`, `worldserver.conf.dist:1297`);
   - 32727 is removed and `ResetAllPowers()` runs (full HP and mana, rage 0, full energy, `P:2076-2092`);
   - every **positive, non-permanent** aura with **≤ 30 s** left is removed, except invisibility auras;
   - a forced visibility update runs.
   - **Stealth 1784 is permanent, so a rogue may stealth during preparation and is still stealthed at the gate.** Nothing in 32727 blocks Stealth. Short buffs such as Sprint, Vanish's 26888 or Shadow Dance are removed.
4. **Orbs appear 90 s after the gates open.** `SpawnBGObject(i, 90)` sets `GO_JUST_DEACTIVATED` and a 90 s respawn delay (`BG:1566-1584`). On the next object update the game object computes `m_respawnTime = now + 90` on the whole-second game clock, hides itself, and re-adds itself when the time is reached (`Entities/GameObject/GameObject.cpp:822-899, 602-673`). The effective delay is 89–90 s.

### 2.2 Pickup

Trap logic in `GameObject::Update` `[CODE] Entities/GameObject/GameObject.cpp:676-733, 788-815`:

```
every object update (map update, about 10 ms), while spawned and now >= m_cooldownTime:
    radius = diameter * 0.5 = 2.5                                         :694
    owner = none -> "environmental trap": first player p found with       :718-727
        AnyPlayerInObjectRangeCheck(radius 2.5, reqAlive = true, disallowGM = true)
    if p: state = GO_ACTIVATED (target p)                                 :729-731
next object update, GO_ACTIVATED:
    GameObject::CastSpell(p, 34709)                                       :797-800
    m_cooldownTime = now + 3 s ; trap type 1 -> GO_JUST_DEACTIVATED       :802-805
```

- **Range test.** `IsWithinDistInMap` → the game-object override of `_IsWithinDist`: `dist += player.GetObjectSize()` (= the player's combat reach, **1.5**) → `GameObject::IsInRange3d(p, 4.0)`. That is a test against the model's `GameObjectDisplayInfo` bounding box for display 5932, expanded by 4.0 yd on every axis and rotated by the orb's orientation (`Entities/GameObject/GameObject.h:422-427`, `GameObject.cpp:2197-2222`, `O:2897-2900`, `Grids/Notifiers/GridNotifiers.h:1379-1395`). The box is client DBC data and is not in the repo (`gameobjectdisplayinfo_dbc` is empty). **Effective pickup radius: about 4.0 yd plus the orb's half-size, roughly 4.3–4.6 yd** `[INFER]`, checked in 3D, so height matters on Blade's Edge, Dalaran and Ring of Valor.
- **Who can pick it up.** Any alive, non-GM, non-spectator player of either team. There is **no visibility or faction check**, so stealthed and invisible players can take it. If several players are in range on the same update, the first one the searcher finds gets it. Area triggers 4536/4537 (NA), 4538/4539 (BE) and 4696/4697 (RL) are empty no-ops (`BGZ/BattlegroundNA.cpp:56-58`, `BGZ/BattlegroundBE.cpp:62-67`, `BGZ/BattlegroundRL.cpp:57-59`), and `Battleground::HandleTriggerBuff` is only for diameter-0 buff objects, so it is not used (`GameObject.cpp:809-813`, `BG:1718-1766`).
- **The cast.** 34709 targets `TARGET_UNIT_TARGET_ANY`, so a world-trigger creature at the orb casts it, with the player as original caster. Its faction is 114, from `[SQL] gameobject_template_addon` (the code falls back to 14 when there is none) (`GameObject.cpp:2099-2162`). 34709 is a **positive** spell (none of its effects is negative and its target type is positive, `SI:3057-3262, SI:3274-3295`). **Picking up the orb therefore does not break stealth** (1.5 #3 and #4 require a non-positive spell) and does not start combat.
- **Respawn.** After the pickup the object goes to `GO_JUST_DEACTIVATED`, takes the 90 s respawn delay stored by `SpawnBGObject`, hides, and reappears **90 s** (whole-second clock) after the pickup. Each orb has its own timer. It is not single-use (`GameObject.cpp:882-899, 1288-1301`). Untaken orbs stay until picked up.

### 2.3 Shadow Sight 34709 `[DBC]`

| Field | Value |
|---|---|
| Duration | **15 000 ms** |
| e0 | `SPELL_AURA_DETECT_STEALTH` (228) misc 0: detects all general stealth **in the holder's front 180°**, at any distance up to the 250 yd sight range. A rogue behind the holder beyond 1.5 yd stays hidden (1.2). |
| e1 | `SPELL_AURA_MOD_INVISIBILITY_DETECT` misc 0, **9999**: sees mage Invisibility in every direction (1.3). |
| e2 | `SPELL_AURA_MOD_DAMAGE_PERCENT_TAKEN` misc 127 (all schools), **+5 %** |
| AuraInterruptFlags / ProcFlags | 0 / 0. No source file references 34709. **Not removed by damage, casting or attacking**: it only expires or ends at death. |
| Dispel type | None, so it cannot be dispelled or Spellstolen `[INFER]` (Spellsteal needs dispel type Magic). Cloak of Shadows does not remove it (it is positive). |
| School / attributes | Shadow; `SPELL_ATTR4_DO_NOT_LOG_CASTER` only. |

The +5 % damage taken applies to whoever holds the orb. A rogue can also take it to deny it, at the cost of +5 % damage taken.

### 2.4 Simulator model (proposal)

| Item | Proposal |
|---|---|
| Positions | Two orbs, mirror-symmetric about the arena centre on the axis **perpendicular** to the spawn axis (as in Nagrand, Ring of Valor and Dalaran). Default distance 25 yd from the centre (Ring of Valor/Dalaran scale; Nagrand/Ruins put them at ~53 yd, Blade's Edge at 16.5 yd). Keep it a config parameter. |
| Spawn | 90 s after the duel/arena start (the gate time). With the sim's 3 s countdown, use `countdown_ms + 90 000`. |
| Pickup | A living unit whose centre comes within **4.5 yd** (2D on a flat arena) of an orb `[INFER, 4.0 + box]`. Test once per tick. Ties go to a random unit, or to the one whose update runs first, matching the update order. Allowed while stealthed or invisible. Does not break stealth or start combat. |
| Respawn | 90 s after each pickup, per orb. |
| Buff | Aura "Shadow Sight": 15 s; `detect_stealth_aura` (front 180° only); `invis_detect` 9999; +5 % damage taken (all schools, applied as a `MOD_DAMAGE_PERCENT_TAKEN` multiplier). Not broken by damage. Triggers a visibility re-evaluation on apply and on expire. |
| Duel mode | Real duels have no orbs. Expose an `orbs_enabled` flag (off for duels, on for "arena" episodes). |

---

## 3. Loss of control

The previous docs already cover the cast/swing consequences of stun/root/fear/confuse in outline (`mechanics_time_move_auras.md` §3.6, §3.9, §4.1, §5.3) and the two damage-break mechanisms (§6.5 there). This section gives the exact state machine, the movement generators, every CC aura of the three kits, and the "who can act through what" rules.

### 3.1 State machine: `Unit::SetControlled` `[CODE] U:13917-14033`

The aura handlers only call `SetControlled`: MOD_CONFUSE(5) → `UNIT_STATE_CONFUSED`, MOD_FEAR(7) → `UNIT_STATE_FLEEING` (flee source = the aura's caster), MOD_STUN(12) → `UNIT_STATE_STUNNED`, MOD_ROOT(26) → `UNIT_STATE_ROOT` `[CODE] SAE:3617-3659`.

```
apply(state):
  if already in state: return
  AddUnitState(state)                       # the flag is always recorded (U:13924) ...
  STUNNED : SetStunned(true)
  ROOT    : if !STUNNED: SetRooted(true)
  CONFUSED: if !STUNNED: clear MELEE_ATTACKING, SendMeleeAttackStop, SetConfused(true), CastStop(0, withInstant=false)
  FLEEING : if !(STUNNED|CONFUSED): clear MELEE_ATTACKING, SendMeleeAttackStop, SetFeared(true, caster), CastStop(0, false)
remove(state):
  if another aura of the same type is still on the unit: return (HasStunAura/HasRootAura/HasConfuseAura/HasFearAura)
  ClearUnitState(state); undo it
  then re-apply the strongest remaining one: STUNNED > (ROOT, then CONFUSED > FLEEING)   # U:14006-14031
```

- "Strongest wins" with hidden layers: a Polymorph that lands during a stun records CONFUSED but does not move the unit; when the stun ends, `SetConfused(true)` starts the wander. Same for fear under confuse.
- **Stun** (`SetStunned`, U:14035-14079): clears `UNIT_FIELD_TARGET`, sets `UNIT_FLAG_STUNNED`, roots (`SetRooted(true, stun=true)` → `SMSG_FORCE_MOVE_ROOT`), `CastStop()` with `withInstant=true`. **It does not clear `UNIT_STATE_MELEE_ATTACKING`**: auto-attack resumes by itself when the stun ends; during the stun the swing timer cycles without hitting (`mechanics_time_move_auras.md` §4.1).
- **Confuse / fear** (`SetConfused` U:14192-14220, `SetFeared` U:14160-14190): clear the target field, start a server-side movement generator, and `SetClientControl(false)` so the player can neither move nor turn. They **clear `MELEE_ATTACKING`**: the player has to restart auto-attack after the CC ends (in the sim: the agent must re-issue attack).
- **`CastStop`** (U:1365-1370) loops from `CURRENT_FIRST_NON_MELEE_SPELL`, i.e. generic, channeled and autorepeat spells, each with `InterruptSpell(type, withDelayed=false, withInstant)` (U:3975-4006). So: a projectile already in flight (`SPELL_STATE_DELAYED`) is never cancelled; a **queued on-next-swing ability (Heroic Strike/Cleave, `CURRENT_MELEE_SPELL`) is not cancelled** by stun, fear or confuse. Fear and confuse only clear the `MELEE_ATTACKING` state and keep `m_attacking`. Re-enabling the attack on the same victim keeps the queued strike, while `AttackStop()` cancels it (U:7240-7255: target switch U:7150, Vanish/Invisibility `CombatStop`, `CANCELS_AUTO_ATTACK_COMBAT` spells). An interrupted cast-bar spell refunds the GCD (`Spell::cancel`, S:3809-3832).
- State masks `[CODE] UD:218-225`: `CONTROLLED = CONFUSED|STUNNED|FLEEING`; `LOST_CONTROL = CONTROLLED|JUMPING|CHARGING`; `CANNOT_AUTOATTACK = LOST_CONTROL|CASTING`; `NOT_MOVE = ROOT|STUNNED|DIED|DISTRACTED`.

### 3.2 What each CC blocks

| CC (aura type) | Move | Turn | Cast (CheckCasterAuras, S:7122-7280) | Auto-attack | Victim can dodge/parry/block | Effect on a cast in progress |
|---|---|---|---|---|---|---|
| Stun (MOD_STUN): Charge/Intercept stun, Deep Freeze, Cheap Shot, Kidney Shot, Gouge, Sap, Intimidating Shout cower, Ice Block (self) | no (rooted) | no `[INFER]` client-side | `SPELL_FAILED_STUNNED`, except the exceptions in §3.6 | timer cycles, no swing (`AttackerStateUpdate` returns early on `LOST_CONTROL`, U:2769-2772) | no (`UNIT_STATE_CONTROLLED`, U:3051/3083/3100/3304/3471/3490/3503) | cast and channel interrupted, GCD refunded, no lockout |
| Confuse (MOD_CONFUSE): Polymorph, Blind | server wander (§3.4) | no (server control) | `SPELL_FAILED_CONFUSED` unless `ATTR5_ALLOW_WHILE_CONFUSED` or §3.6 | stopped (`MELEE_ATTACKING` cleared) | no | interrupted (cast-time and channels only) |
| Fear (MOD_FEAR): Intimidating Shout area fear | server flee (§3.3) | no | `SPELL_FAILED_FLEEING` unless `ATTR5_ALLOW_WHILE_FLEEING` or §3.6 | stopped | no | interrupted |
| Root (MOD_ROOT): Frost Nova, Frostbite, Freeze, Shattered Barrier, Improved/Glyph of Hamstring | no | yes | allowed (except CHARGE/JUMP effects, `SPELL_FAILED_ROOTED`) | yes, if in reach | yes | none |
| Silence (MOD_SILENCE): Improved Counterspell, Improved Kick, Garrote, Arcane Torrent | yes | yes | only spells with `PreventionType == SILENCE` fail (S:7206-7207) | yes | yes | interrupts current spells with `PreventionType == SILENCE` (SAE:3149-3166) |
| Pacify (none in these kits) | yes | yes | `PreventionType == PACIFY` fails (S:7208-7209) | no (`UNIT_FLAG_PACIFIED`, U:2762-2765) | yes | none |
| Disarm (MOD_DISARM): Disarm, Dismantle | yes | yes | weapon-requiring spells fail (see §7) | unarmed damage (SAE:3080-3147) | yes | none |

Which spells silence/pacify actually stops, `PreventionType` `[DBC]`:
- **Mage:** every mage spell is SILENCE (incl. Blink, Ice Block, Cold Snap, Counterspell, Evocation, Invisibility).
- **Warrior:** SILENCE only for the shouts and howls (Intimidating Shout 5246, Demoralizing Shout 47437, Battle Shout 47436, Commanding Shout 47440, Piercing Howl 12323) and Thunder Clap 47502. Everything else is PACIFY (stances, Charge, Intercept, Pummel, MS, Overpower, Execute, Bloodrage, Recklessness, Retaliation, Bladestorm, Spell Reflection, Heroic Strike/Throw, Shield Bash, Disarm), or NONE (Defensive Stance 71, Berserker Rage 18499, Enraged Regeneration 55694, Shattering Throw 64382).
- **Rogue:** PACIFY or NONE for every ability (Stealth, Shadow Dance and Preparation are NONE). A silence never stops a rogue.

### 3.3 Fear movement (`FleeingMovementGenerator<Player>`) `[CODE] MG/FleeingMovementGenerator.cpp`

`SetFeared` → `MotionMaster::MoveFleeing(caster, 0)` → `FleeingMovementGenerator<Player>(casterGUID)` (MotionMaster.cpp:901-923, U:14165).

```
DoUpdate(diff):                                              # :77-101
  if NOT_MOVE (root/stun) or movement prevented by casting: StopMoving, wait   # a rooted feared unit stands still
  timer -= diff; if timer passed and spline finished: SetTargetLocation()
SetTargetLocation():                                         # :104-171
  dest = GetPoint()
  if dest not in LOS: timer = 200 ms; return
  path = PathGenerator(limit 30 yd, slope check for players)
  if no valid path (NOPATH|SHORTCUT|FARFROMPOLY|NOT_USING_PATH) or length < 2 yd: timer = 100 ms; return
  spline = MoveByPath(path), SetWalk(false)                  # run speed
  timer = travelTime + urand(800, 1500)                      # a 0.8-1.5 s standstill after every leg
GetPoint():                                                  # :174-223 ; constants :26-28
  src = flee source if invalidPaths < 5 else none
  d = dist(src, me) (0 without source) ; a = angle(src -> me) (random if d <= 0.2 or no source)
  if d < 28:  dist = frand(0.4, 1.3) * (28 - d) ; ang = a + frand(-pi/8, +pi/8)      # away from the source
  elif d > 43: dist = frand(0.4, 1.0) * 15     ; ang = -a + frand(-pi/4, +pi/4)      # NOTE: -a (mirrored), not a+pi
  else:        dist = frand(0.6, 1.2) * 15     ; ang = frand(0, 2pi)                 # random
  dest = first collision along (dist, ang)
```
- Speed = `GetSpeed(MOVE_RUN)` at leg launch, capped at `max(28, 4 × run)` (`Movement/Spline/MoveSplineInit.cpp:92-106`). Slows apply. Intimidating Shout's area fear also carries **MOD_INCREASE_SPEED +25 %** on the same targets (5246 effect 2, `[DBC]`), so an unslowed feared player runs 8.75 yd/s, then pauses 0.8–1.5 s every leg.
- Correction to `mechanics_time_move_auras.md` §5.3: the "> 43 yd" branch uses the **negated** angle (`-casterAngle`), a mirror image across the x axis, not "back toward the caster".
- A fear's duration is the aura's. The 10 s PvP cap and DR are in §10. Damage break: §3.5.

### 3.4 Confuse movement (Polymorph, Blind) `[CODE] MG/ConfusedMovementGenerator.cpp`

```
DoInitialize:                                 # :25-92
  origin = current position; 25 waypoints (MAX_CONF_WAYPOINTS 24 + 1, ConfusedMovementGenerator.h:24)
  each waypoint = origin + (4*rand_norm() - 2, 4*rand_norm() - 2)   # uniform in a 4x4 yd square centred on the origin
  (falls back to the previous waypoint if ground height differs > 3 yd or no LOS)
  next = urand(1, 24); move immediately
DoUpdate:                                     # :115-155
  if NOT_MOVE or casting: StopMoving
  after arriving: next = urand(1, 24); wait urand(600, 1200) ms; then MoveTo(waypoint[next]) at WALK speed
```
- Speed = `GetSpeed(MOVE_WALK)` = 2.5 yd/s × slows (walk speed takes slows, `mechanics_time_move_auras.md` §5.2). **Blind** also applies −60 % (2094 effect 0), so a blinded player wanders at 1.0 yd/s. The unit never leaves the ±2 yd box around where it was confused.

### 3.5 Breaking on damage: every CC of the three kits

Mechanisms (`mechanics_time_move_auras.md` §6.5): **(T) AuraInterruptFlags TAKE_DAMAGE**, removed by any non-NODAMAGE damage event, including DoT ticks and fully absorbed hits, except damage from the aura's own spell ID (U:1036-1043). **(C) damage cap**, for root/stun/fear/confuse/transform effects whose spell has DBC `ProcFlags` and no PROC_TRIGGER_SPELL aura: `amount = int(12600 / 4.75) = 2652` for a level-80 caster, reduced by each damage proc that is > 0 after absorb; the CC's own damage at application is ignored (SAE:489-523, SAE:1205-1224, SAE:6908-6916).

| Spell `[DBC]` | Aura | Mechanic (spell / effect) | Base duration | Breaks |
|---|---|---|---|---|
| Polymorph 12826 (also 28271/28272/61305/61721/61780) | MOD_CONFUSE + TRANSFORM | POLYMORPH / – | 50 s | **T** (any damage) |
| Frost Nova 42917 | MOD_ROOT | – / ROOT | 8 s | **C** 2652 |
| Frostbite 12494 | MOD_ROOT | ROOT / – | 5 s | **C** 2652 |
| Freeze 33395 (pet) | MOD_ROOT | – / ROOT | 8 s | **C** 2652 |
| Shattered Barrier 55080 | MOD_ROOT | – / ROOT | 8 s | **C** 2652 |
| Deep Freeze 44572 | MOD_STUN | – / STUN | 5 s | never |
| Charge Stun 7922 | MOD_STUN | STUN / – | 1.5 s | never |
| Intercept 20253 | MOD_STUN | – / STUN | 3 s | never |
| Intimidating Shout cower 20511 (primary target) | MOD_STUN | FEAR / – | 8 s | **T** |
| Intimidating Shout fear 5246 (other targets in 8 yd, max 5) | MOD_FEAR + MOD_INCREASE_SPEED 25 % | FEAR / – | 8 s | **C** 2652 |
| Improved Hamstring 23694, Glyph of Hamstring 58373 | MOD_ROOT | ROOT / – | 5 s | never |
| Blind 2094 | MOD_CONFUSE + −60 % speed | DISORIENTED / – | 10 s | **T** |
| Sap 51724 | MOD_STUN | SAPPED / – | 60 s | **T** |
| Gouge 1776 | MOD_STUN | – / KNOCKOUT | 4 s | **T** (its own damage excepted) |
| Cheap Shot 1833 | MOD_STUN | STUN / – | 4 s | never |
| Kidney Shot 8643 | MOD_STUN | STUN / – | 1 s + 1 s per CP, max 6 s (`CalcSpellDuration`, O:3375-3393) | never |
| Silences: 18469 (2 s), 55021 (4 s), 18425 (2 s), 1330 (3 s), 28730/25046 (2 s) | MOD_SILENCE | SILENCE | as listed | never |
| Disarm 676, Dismantle 51722 | MOD_DISARM (+off-hand/ranged) | DISARM | 10 s | never |

- **T breaks also come from the CC's own caster** and from DoTs already on the target. A Polymorph on a target with Rend, Deep Wounds or Deadly Poison breaks on the next tick (that is what Glyph of Polymorph exists for: it removes the target's DoTs, `mechanics_classes.md` §2.14).
- Duration caps and DR (10 s in PvP for the capped groups, applied before DR) are in §10. Every duration above is before those.

### 3.6 Acting through CC: who can cast what `[CODE] S:7122-7280`

```
prevented = NONE
if STUNNED:
    if spell has ATTR5_ALLOW_WHILE_STUNNED:
        prevented = STUNNED if any MOD_STUN aura has a mechanic mask that is non-zero and not inside {STUN, FREEZE, HORROR}
                                 # (Sap SAPPED, Gouge KNOCKOUT, cower FEAR, Ice Block IMMUNE_SHIELD all count as "not stun")
    else prevented = STUNNED
elif CONFUSED and !ATTR5_ALLOW_WHILE_CONFUSED: prevented = CONFUSED
elif FLEEING  and !ATTR5_ALLOW_WHILE_FLEEING : prevented = FLEEING
if prevented == NONE: SILENCED + PreventionType SILENCE -> SILENCED ; PACIFIED + PreventionType PACIFY -> PACIFIED
if prevented and the spell has ATTR1_IMMUNITY_PURGES_EFFECT:            # "escape" path, S:7137-7152, 7212-7274
    school_immune / mechanic_immune / dispel_immune = what the spell's own aura effects grant
    (42292, 59752, 65547, 53490, 19574, 34471, 46227 -> mechanic_immune = full LoC mask, SD:1354-1370)
    for every aura on the caster:
        skip it if its mechanic mask & mechanic_immune, or its school & school_immune, or its dispel & dispel_immune
        else: MOD_STUN  -> fail STUNNED unless (ALLOW_WHILE_STUNNED and its mechanic is STUN)
              MOD_CONFUSE -> fail unless ALLOW_WHILE_CONFUSED ; MOD_FEAR -> fail unless ALLOW_WHILE_FLEEING
              SILENCE/PACIFY auras -> fail if PreventionType matches
    otherwise CAST OK
elif prevented: fail
```

Escape spells in these kits `[DBC]` + `[CODE]`:

| Spell | Grants (purges on apply) | Usable while |
|---|---|---|
| PvP trinket 42292, Every Man for Himself 59752 | full LoC + snare mask (§6.8) | any stun/confuse/fear in that mask (ALLOW_WHILE_STUNNED/FLEEING/CONFUSED); silenced (PreventionType NONE). **Not** in Ice Block |
| Will of the Forsaken 7744 | CHARM, FEAR, SLEEP | feared, cowering (20511 is mechanic FEAR). Not stunned (other), not polymorphed |
| Berserker Rage 18499 | FEAR, KNOCKOUT, SAPPED | feared, cowering, Sapped, Gouged. Not Kidney/Cheap Shot/Deep Freeze/Charge stun, not Blind/Polymorph |
| Blink 1953 | STUN, ROOT (MECHANIC_IMMUNITY 12 and 7) | stunned by STUN-mechanic stuns (Kidney, Cheap Shot, Deep Freeze, Charge/Intercept stun); rooted. **Not** Sapped, Gouged, cowering, polymorphed, silenced. (Blink has no ATTR5 flag: it gets out purely through this path; correction to `mechanics_time_move_auras.md` §5.5) |
| Ice Block 45438 | SCHOOL_IMMUNITY 1 + 126 = all schools | **everything**: every aura has a school, so every preventing aura is skipped. Stunned, Sapped, Gouged, polymorphed, feared and even silenced. Server-side this is allowed. The 3.3.5a client sends the request while stunned/fleeing/confused (`ATTR7_NO_CLIENT_FAIL_WHILE_STUNNED_FLEEING_CONFUSED`); whether it sends it while silenced is client behaviour `[INFER: the client greys out PreventionType SILENCE spells while silenced]` |
| Bladestorm 46924 | LoC mask 1733 | cannot be cast while stunned/feared/confused. Its immunity is aura 147 (`MECHANIC_IMMUNITY_MASK`), and the escape path only reads aura 77/39/41 (`MECHANIC_IMMUNITY`, `SCHOOL_IMMUNITY`, `DISPEL_IMMUNITY`, S:7139-7147). It purges roots/snares when cast while rooted/snared |

### 3.7 Specific CCs

**Intimidating Shout 5246** `[DBC]` + `[CODE] SWr:543-561`: instant, 25 rage, 2 min, 1.5 s GCD, DmgClass MAGIC, `PreventionType SILENCE` (a silenced warrior cannot shout), range 8 yd, MaxAffectedTargets 5.
- Effect 0 TRIGGER_SPELL 20511 on the explicit target. Effects 1 (MOD_FEAR) and 2 (MOD_INCREASE_SPEED +25 %) on enemies within 8 yd; the script removes the explicit target from effects 1 and 2 and keeps at most 5 others.
- **In a 1v1 the opponent is the explicit target, so it only ever gets 20511 "cower": an 8 s MOD_STUN with spell mechanic FEAR**, broken by any damage (TAKE_DAMAGE), no fleeing. Being a stun, it blocks movement, casting, swinging and avoidance. Because its mechanic is FEAR, it counts as "not a stun" for ALLOW_WHILE_STUNNED (§3.6), is removed by WotF/Berserker Rage/PvP trinket, and sits in the FEAR DR group (§10).
- The opponent only gets the real fear (flee, 2652 cap, +25 % speed) when the warrior's explicit target is something else, e.g. a Water Elemental or a Mirror Image (§8.10).
- The hit roll that matters is 5246's own (MAGIC table, so Cloak of Shadows applies, §6.3). 20511 is family WARRIOR with DmgClass NONE, so it cannot miss (O:3798-3816). The trigger runs only if 5246 hit that target (`DoAllEffectOnLaunchTarget`, S:8660-8673).

**Polymorph 12826** `[DBC]`: 1.5 s cast (hasted), 30 yd, 7 % base mana, MAGIC (hit roll, reflectable, Cloak), 50 s, `ATTR5_LIMIT_N` (one per caster).
- **Regeneration** `[CODE]`: when TRANSFORM applies from a player caster, the target's regen counter is set to 1000 ms (SAE:2864-2875). Then every 2000 ms regen tick (P:1833-1848), even in combat, `RegenerateHealth` adds **`int(MaxHP / 3)`** while `IsPolymorphed()` (P:2041-2043; `IsPolymorphed` = the transform spell is `SPELL_SPECIFIC_MAGE_POLYMORPH`, U:12750-12760). That is a heal at +1 s, +3 s, +5 s, +7 s and +9 s: a full heal well within the 10 s PvP cap. No `RATE_HEALTH` factor.
- Breaks on any damage (T). The caster's own auto-attack is stopped (`ATTR0_CANCELS_AUTO_ATTACK_COMBAT` → `AttackStop()` in `Spell::finish`, S:4699-4701; also on Blind, Gouge, Sap, Stealth, Vanish, Invisibility).
- A unit immune to MOD_CONFUSE (Bladestorm) is immune to the whole spell (`IsImmunedToSpell`: immune to one effect of a TRANSFORM spell = immune to all, U:9824-9830).

**Sap 51724** `[DBC]`: requires Stealth (`Stances 0x20000000` = FORM_STEALTH, `ATTR0_ONLY_STEALTHED`), `ATTR1_ONLY_PEACEFUL_TARGETS` (the target must not be in combat: SI:1694-1695), 65 energy, melee range, `NO_ACTIVE_DEFENSE`, MOD_STUN 60 s, mechanic SAPPED, T-break. It is a stun in every respect except that ALLOW_WHILE_STUNNED spells cannot be used through it.

**Gouge 1776** `[DBC]` + `[SQL] spell_custom_attr 1776 = 0x10000` (`REQ_TARGET_FACING_CASTER`, the target must face the rogue: S:6098-6099): 45 energy, damage + 1 CP + MOD_STUN 4 s with effect mechanic KNOCKOUT, T-break (Gouge's own damage excepted), stops the rogue's auto-attack.

**Blind 2094** `[DBC]`: DmgClass RANGED (melee-style hit table, previous docs), 10 yd, 30 energy, 3 min, MOD_CONFUSE + −60 % speed, 10 s, mechanic DISORIENTED, T-break. Its DR group is **FEAR** (rogue family rule), shared with Intimidating Shout's cower (§10.4). Being DISORIENTED it is not stopped by Berserker Rage or WotF.

**Horror**: none of the three kits applies MECHANIC_HORROR. Engine rule only: HORROR auras are MOD_STUN or MOD_FEAR and behave like those; ALLOW_WHILE_STUNNED spells work through a HORROR stun (S:7175); its own DR group (§10).

---

## 4. Interrupts and school lockout

### 4.1 The interrupt effect `[CODE] SE:3921-3952`

```
EffectInterruptCast (runs at LAUNCH_TARGET, and only on a target the spell HIT: S:8660-8673)
for slot in {GENERIC, CHANNELED}:
    s = target.current[slot]
    if (s.state == CASTING  or  (s.state == PREPARING and s.castTime > 0))
       and s.PreventionType == SILENCE
       and (slot == GENERIC   and s.InterruptFlags        & 0x08
         or slot == CHANNELED and s.ChannelInterruptFlags & 0x08):
        lock = ModSpellDuration(kick, target, CalcSpellDuration(kick), negative, 1 << effIndex)
        target.ProhibitSpellSchool(s.SchoolMask, lock)
        target.InterruptSpell(slot, withDelayed=false)   # cancel: GCD refunded for a cast bar; channel auras removed
```

- **`lock`** is the kicking spell's own DBC duration. `CalcSpellDuration` (O:3375-3393) would scale it by the caster's combo points only if min ≠ max duration (never for kicks). `ModSpellDuration` (O:3395-3440) then applies only the **target's** `MECHANIC_DURATION_MOD(_NOT_STACK)` for the kick effect's mechanic (INTERRUPT) and dispel-type duration mods. There is no caster `SPELLMOD_DURATION` and no DR.
- **`ProhibitSpellSchool`** (P:10726-10756): every known spell with `PreventionType == SILENCE`, not `COOLDOWN_ON_EVENT`, whose school mask intersects the interrupted spell's school mask, and whose current cooldown is shorter than `lock`, gets cooldown = `lock`. It is a plain cooldown: visible, not an aura, not dispellable, not removed by the PvP trinket.
- Instants and spells made instant (cast time 0) cannot be interrupted. Projectiles already launched keep flying.
- The interrupted generic spell goes through `Spell::cancel`: GCD removed, "interrupted" (S:3809-3832). A channel: its auras are removed from its targets (S:3834-3848). The channel's cooldown, started at channel start, stays.
- A **multi-school** cast locks every school in its mask: interrupting Frostfire Bolt 47610 (Fire+Frost) locks both, including Fire Blast.

### 4.2 What can be interrupted in these kits `[DBC]`

| Spell | Cast | InterruptFlags / ChannelInterruptFlags | PreventionType | Kickable | Lockout school |
|---|---|---|---|---|---|
| Frostbolt 42842 | 3.0 s | 0x0F | SILENCE | yes | Frost |
| Frostfire Bolt 47610 | 3.0 s | 0x0F | SILENCE | yes | Fire + Frost |
| Fireball 42833 (Brain Freeze instant: no) | 3.5 s | 0x0F | SILENCE | yes (if not instant) | Fire |
| Polymorph 12826 | 1.5 s | 0x0F | SILENCE | yes | Arcane |
| Evocation 12051 (channel 8 s) | channel | chan 0x7C0C | SILENCE | yes | Arcane |
| Blizzard 42940 (channel) | channel | chan 0x7C2C | SILENCE | yes | Frost |
| Water Elemental Waterbolt 31707 | 2.5 s | 0x0F | SILENCE | yes (pet) | Frost (the pet's) |
| Mirror Image Frostbolt 59638 | 3.0 s | 0x0F | SILENCE | yes (image) | – |
| Slam 47475 | 1.5 s | 0x0D | **PACIFY** | **no** (stun, movement and fear still stop it) | – |
| Shattering Throw 64382 | 1.5 s | 0x09 | **NONE** | **no** | – |
| Rogue | no cast-time abilities | – | – | – | – |

`ChannelInterruptFlags` reuse the AuraInterruptFlags bit values; bit 0x08 is both "kickable" and MOVE, so every kickable channel also breaks on movement (and these two also have 0x4000 = pushback, `SpellDefines.h:43-47`).

What a lockout covers (all spells with PreventionType SILENCE in that school):
- **Frost lockout:** Frostbolt, Ice Lance, Frost Nova, Cone of Cold, Ice Barrier, Ice Block, Deep Freeze, Icy Veins, Cold Snap, Frost Ward, Summon Water Elemental, Ice Armor, Frostfire Bolt.
- **Not locked by a Frost lockout:** Fire Blast, Blink, Counterspell, Polymorph, Mana Shield, Evocation, Invisibility, Mirror Image, Spellsteal.
- **Warrior shouts** (physical school, PreventionType SILENCE) could only be locked by interrupting a physical PreventionType-SILENCE cast, and the warrior has none.

### 4.3 Interrupt spells `[DBC]`

| Spell | Class | Hit table | Range | Cost | GCD | Cooldown (Category 88) | Lockout | Requirements / notes |
|---|---|---|---|---|---|---|---|---|
| Counterspell 2139 | Mage | MAGIC (`O:3534-3672`): can miss 4 % − spell hit; Cloak of Shadows −90 %; **reflectable** by Spell Reflection (DmgClass MAGIC, not IS_ABILITY: S:720-722) | 30 yd | 9 % base mana | **off** | 24 s | 8 s | `PreventionType SILENCE` (unusable while silenced); spell mechanic INTERRUPT |
| Pummel 6552 | Warrior | melee special (2-roll; a casting target cannot dodge/parry/block in AC) | melee | 10 rage | off | 10 s | 4 s | Berserker Stance (`Stances 0x40000`), facing |
| Shield Bash 72 | Warrior | melee special | melee | 10 rage | off | 12 s | 6 s | Battle/Defensive (`0x30000`), **shield** (`EquippedItemClass 4`, subclass mask 0x40), facing; also Dazed 29703 (−50 % speed 6 s, SNARE) |
| Kick 1766 | Rogue | melee special | melee | 25 energy | off | 10 s | 5 s | facing; `ATTR3_COMPLETELY_BLOCKED` |

- Kick, Pummel and Shield Bash have effect mechanic INTERRUPT; Counterspell has spell mechanic INTERRUPT.
- Category 88 is shared only within one SpellFamilyName (P:11197-11225): **Pummel and Shield Bash share a cooldown.** Using one puts the other on the used spell's `CategoryRecoveryTime` (10 or 12 s).
- "Off GCD" does not mean "while casting": a caster in a cast bar still gets `SPELL_FAILED_SPELL_IN_PROGRESS` for Counterspell (`mechanics_time_move_auras.md` §3.10).

### 4.4 Interrupt-linked silences `[SQL] spell_proc` + `[DBC]`

| Talent | Proc row | Trigger | Silence |
|---|---|---|---|
| Improved Counterspell 11255 / **12598** | `spell_proc -11255`: family MAGE, mask0 0x4000 (Counterspell), phase HIT, other fields from DBC (ProcFlags 0x15550, chance 100) | 18469 / **55021** | 2 s / **4 s** MOD_SILENCE, school Arcane, Dispel Magic, mechanic SILENCE |
| Improved Kick 13754 / 13867 | `spell_proc -13754`: family ROGUE, mask0 0x10 (Kick), phase HIT; DBC chance **50 % / 100 %** | 18425 | 2 s MOD_SILENCE, Dispel Magic |

- The proc needs a HIT of Counterspell/Kick (the default done-hit mask), **not an actual interrupt**. A Counterspell on a target that is not casting still silences for 4 s. A missed, resisted or immune kick does not.
- The silence interrupts any PreventionType-SILENCE cast in progress (SAE:3149-3166) but adds no lockout of its own. DR group SILENCE (§10). The PvP trinket does not remove it (§6.8). Cloak of Shadows does (Dispel Magic, §6.3).

### 4.5 Arcane Torrent (Blood Elf) `[DBC]`

| Id | User | Silence | Restores | Cooldown | Notes |
|---|---|---|---|---|---|
| 25046 | **rogue (the only Blood Elf in these kits)** | 2 s (MOD_SILENCE) on enemies within 8 yd of the caster (10.66 yd with the AoE leeway quirk, §11.3) | 15 energy | 2 min, off GCD | DmgClass MAGIC (hit roll, Cloak), `NO_REFLECTION`, `PreventionType SILENCE`: unusable while silenced |
| 28730 | mana classes (a Blood Elf mage; not these kits) | same | 6 % of max mana (ENERGIZE_PCT) | same | same |

- It has no INTERRUPT_CAST effect. `ATTR7_CAN_CAUSE_INTERRUPT` casts the interrupt 32747 only when the explicit unit target is a **creature** (S:4196-4201): the Water Elemental, never a player.
- Against a player its silence still stops a PreventionType-SILENCE cast in progress through the silence handler, with no school lockout. It also breaks the rogue's own Stealth (§1.5).

---

## 5. Absorbs

Absorbs are `SPELL_AURA_SCHOOL_ABSORB` (69) and `SPELL_AURA_MANA_SHIELD` (97) aura effects. They are consumed only inside `Unit::CalcAbsorbResist` `[CODE] U:2340-2695`. In the three kits:

| Class | Absorbs |
|---|---|
| Frost Mage | Ice Barrier (SCHOOL_ABSORB, all schools), Mana Shield (MANA_SHIELD, all schools), Frost Ward (SCHOOL_ABSORB, frost only) |
| Subtlety Rogue | Cheat Death (an "infinite" SCHOOL_ABSORB that acts only on a lethal hit, §5.8) |
| Arms Warrior | none |

Ice Block is an immunity, not an absorb (§6). Spell Reflection is a hit-roll result (§7).

### 5.1 Where absorbs sit in each damage path

The full step lists are in `mechanics_damage_stats.md` §7. Only the absorb position is repeated here.

| Path | Before the absorb | Absorb call | After the absorb |
|---|---|---|---|
| White melee (`CalculateMeleeDamage`) | weapon roll, done/taken mods, armor, outcome, crit/block, resilience `[CODE] U:1954-1970` | per damage slot, only if damage > 0: `U:1972-1994` | `DealDamageMods` `U:2830-2833` → `DealMeleeDamage` → `DealDamage` `U:2075-2085` → procs `U:2845-2847` → weapon enchants/poisons `U:2133-2137` |
| Yellow melee and direct spells (`DoSpellHitOnUnit` → `CalculateSpellDamageTaken`), at impact | armor (physical), block, crit bonus, resilience `U:1525-1636` | `U:1641-1649` | `DealDamageMods` `S:2923` → `DealSpellDamage` → `DealDamage` `S:2956` → HIT procs `S:2961-2967` → poisons `S:2969-2971` |
| DoT tick (`HandlePeriodicDamageAurasTick`) | taken mods, armor (bleeds skip it), crit (rare), resilience `SAE:6356-6405` | `SAE:6407-6412` | `DealDamageMods`, `DealDamage(DOT)`, procs `SAE:6416-6439` |

Consequences:
- Absorbs come **after crit and resilience**. A crit eats roughly twice as much shield.
- The duel clamp (`damage >= hp − 1` from the opponent ends the duel at 1 HP) is applied later, in `DealDamage`, to the **post-absorb** damage `[CODE] U:1158-1172`.
- Inside `CalcAbsorbResist` the order is: partial resist → school absorbs → mana shields → split damage.

### 5.2 `Unit::CalcAbsorbResist` step by step `[CODE] U:2340-2695`

```text
if victim dead or damage == 0: return                                          # U:2348-2349
# 1. partial resist (U:2351-2410)
#    only if the school has no PHYSICAL bit, it is not HOLY vs a player, and the spell is
#    neither CU_BINARY_SPELL nor ATTR4_NO_CAST_LOG; formula in mechanics_damage_stats.md §3.2
# 2. attacker "ignore absorb" % (U:2412-2428):
#    mod = max(MOD_TARGET_ABSORB_SCHOOL(194), MOD_TARGET_ABILITY_ABSORB_SCHOOL(195)), clamped to [0, 100]
#    no spell of the three kits has aura 194/195 [DBC scan] -> mod = 0
# 3. school absorbs (U:2430-2482)
list = copy(victim SCHOOL_ABSORB effects); std::sort(list, AbsorbAuraOrderPred)    # §5.3
for e in list while damage > 0:
    skip if e's aura was removed during the loop, or !(e.MiscValue & schoolMask)
    cur = max(e.amount, 0)                     # amount < 0 means "infinite": the script decides (Cheat Death)
    OnEffectAbsorb(e, dmgInfo, &cur, &prevent) # U:2456  (Frost Warding, Cheat Death)
    if prevent: continue                       # U:2459-2460
    cur = clamp(cur, 0, damage)                # U:2463
    cur = AddPct(cur, -mod)                    # U:2466
    damage -= cur; absorbed += cur             # U:2468
    AfterEffectAbsorb(e, cur)                  # U:2471  (only Incanter's Absorption uses it)
    if e.amount >= 0:
        e.amount -= cur
        if e.amount <= 0: remove aura with AURA_REMOVE_BY_ENEMY_SPELL   # U:2474-2481
# 4. mana shields (U:2484-2542), unsorted
for e in victim MANA_SHIELD effects while damage > 0:
    same skip rules and hooks (OnEffectManaShield U:2507)
    cur  = AddPct(clamp(max(e.amount,0), 0, damage), -mod)
    cost = int32(cur * EffectValueMultiplier)  # Mana Shield 1.5; SPELLMOD_VALUE_MULTIPLIER could change it (none in the kits)
    paid = -ModifyPower(MANA, -cost)           # mana the victim actually had
    cur  = cur ? int32(cur * paid / cost) : 0  # U:2528
    damage -= cur; absorbed += cur; AfterEffectManaShield; e.amount -= cur; remove at <= 0 (ENEMY_SPELL)
# 5. split damage (U:2544-2694): SPLIT_DAMAGE_FLAT / _PCT. Not used by the three kits.
```

Notes:
- Everything is integer. Amounts are fixed when the aura is created: `SCHOOL_ABSORB` and `MANA_SHIELD` set `m_canBeRecalculated = false` `[CODE] SAE:524-527`.
- `AURA_REMOVE_BY_ENEMY_SPELL` is also the remove mode of dispels. Scripts tell the two apart by checking `amount <= 0` (§5.5).
- Mana drained by Mana Shield does **not** start the five-second rule. Only `Spell::TakePower` calls `SetLastManaUse` `[CODE] S:5543-5547`.
- No spell attribute in AzerothCore bypasses absorbs. The only bypass is the attacker-side aura 194/195 `[CODE]` (grep of `src/`).

### 5.3 Absorb order

`Acore::AbsorbAuraOrderPred` `[CODE] SAE.h:351-404` puts A before B when A is, in this priority:
1. a mage or warlock spell with Category 56 (Fire Ward, Frost Ward);
2. Sacred Shield 58597;
3. Fel Blossom 28527;
4. Divine Aegis 47753;
5. Category 471 (Ice Barrier);
6. a warlock spell with icon 693 (Sacrifice).

Any other pair compares as "not before", so its order is unspecified. Mana shields run in a separate, later loop.
- **Mage:** Frost Ward (Category 56, frost damage only) → Ice Barrier (Category 471) `[DBC] 43012, 43039` → Mana Shield.
- **Rogue:** Cheat Death is the only absorb.

The comparator is not a strict weak ordering (two wards both compare "true"). That is harmless here, because there is at most one ward.

### 5.4 What a fully absorbed hit still does

"Fully absorbed" means 0 damage remains after the absorb. For a **partial** absorb, every rule below uses the post-absorb damage, except rage, which counts damage + absorbed (DoT ticks excepted).

| Effect | White melee | Yellow melee / direct spell | DoT tick | Source |
|---|---|---|---|---|
| Cast pushback / channel delay | no | no | never (DoTs) | needs damage > 0: `U:1303-1335` |
| Interrupt of a cast with `ABORT_ON_DMG` (0x10) | yes | yes | no | `U:1045-1062`. No spell in the three kits has 0x10 `[DBC]` (Frostbolt/Polymorph 0x0F, Slam 0x0D, Shattering Throw 0x09) |
| Auras with `AuraInterruptFlags TAKE_DAMAGE` are removed: Polymorph, Sap, Gouge, Blind, Intimidating Shout cower 20511 `[DBC]` | **yes** | **yes**, except the damaging spell's own aura | **yes** | runs before the `!damage` return: `U:1031-1043` |
| Auras with `DIRECT_DAMAGE` (0x01000000) | no | no | no | `U:1262-1263`, after the return |
| 2652-damage CC threshold: Frost Nova, Frostbite, Freeze, Shattered Barrier 55080, Intimidating Shout fear 5246 `[DBC ProcFlags 0xA22A8]` | not reduced | not reduced | not reduced | `CheckEffectProc` needs damage > 0: `SAE:1196-1224` |
| Victim procs with the default taken HitMask (NORMAL\|CRIT) | **no**: the hit mask is ABSORB only (`damageNullified`) | **yes**: NORMAL/CRIT kept, ABSORB added | no: NORMAL/CRIT only if damage > 0 | `U:126-181`, `U:195-255`, `SAE:6419-6428`, defaults `SM:929-939` |
| Victim procs whose HitMask includes ABSORB, e.g. the Ice Armor chill (`spell_proc −7302`, HitMask 0x403) | yes | yes | n/a (TAKEN_PERIODIC is not in Ice Armor's ProcFlags 0x28) | `[SQL]`, `[DBC] 43008` |
| Attacker procs with the default done HitMask (NORMAL\|CRIT\|ABSORB) | yes, but CRIT-gated procs (Deep Wounds, Seal Fate, HaT) do not fire, because the CRIT bit is dropped | yes, including CRIT-gated procs | yes (ABSORB) | same lines |
| Poisons / weapon enchants | **yes**: `TAKEN_DAMAGE` is set from the pre-absorb damage | **yes** | n/a | `U:1973-1975`, `S:2954`, `P:7528-7534` |
| Rage | victim and attacker both gain (absorbed counted, plus the AzerothCore double count) | victim gains; the attacker gains `RewardRage(absorbed, 0, true)`, unlike an unabsorbed ability | **none**: the tick's `CleanDamage` carries absorbed = 0 | `U:995`, `U:1138-1151`, `SAE:6336`; `mechanics_damage_stats.md` §10 |
| Ends the duel / kills | never | never | never | returns before the duel check: `U:1138-1151` |
| Stealth of the victim | not broken by the hit: the Stealth proc needs NORMAL/CRIT | broken at spell hit anyway, for any hostile non-positive spell not triggered by an aura | not broken by the tick's proc | `[DBC] 1784` ProcFlags 0xA22A8, charges 1, generated proc entry `SM:2159-2289`; `S:3218-3219` |

### 5.5 Ice Barrier (max rank 43039; talent chain 11426) and Shattered Barrier

**DBC data** `[DBC] 43039`:
- Frost school, DmgClass MAGIC, Dispel Magic (can be dispelled or Spellstolen).
- Instant. GCD 1500 ms in category 133 (hasted, since it is a spell).
- Cost: 21% of base mana. For a level-80 mage that is `int(3268 × 0.21) = 686`.
- Cooldown: Category 471 with `CategoryRecoveryTime` 30000. Cold as Ice 2/2 (−20%) gives 24 s.
- Duration 60 s.
- Effect 0: SCHOOL_ABSORB, misc 127 (all schools). BasePoints 3299 with DieSides 1, so 3300. `RealPointsPerLevel` is 15, but Base level = Spell level = 80, so the per-level term is +0 at level 80 (`SI:419-430`).
- Cold Snap resets it: frost school and recovery > 0 `[CODE] SMg:484-518`.

**Amount** `[CODE] SI:409-523` (CalcValue, then `ApplyEffectModifiers`) and `SMg:627-662` (script):

```text
base   = int32( 3300.0f * (1 + 0.30) )                          # Glyph of Ice Barrier 63095: ADD_PCT_MODIFIER SPELLMOD_ALL_EFFECTS +30 % [DBC]
bonus  = int32( 0.8068f * SpellBaseDamageBonusDone(frost) * (1 + 0.30) * CalculateLevelPenalty )   # penalty = 1.0 (spell level 80; U:3230-3249)
amount = base + bonus             # SP 3298: 4290 + 3459 = 7749;  without the glyph: 3300 + 2660 = 5960
```

**Behaviour:**
- **Recast = refresh.** The duration resets to 60 s and the amount is recomputed in full from the current SP (`SetStackAmount` → `CalculateAmount`, `[CODE] SA:1030-1054, 1076-1088`).
- The cast fails with `SPELL_FAILED_AURA_BOUNCED` only if the remaining absorb is greater than the new amount `[CODE] SMg:686-700`. In practice that never happens unless SP dropped.
- **"Spellcasting will not be delayed while the shield holds."** No aura implements this. It falls out of the pushback rule (damage after absorb must be > 0, `U:1303`). The hit that breaks the barrier pushes back with its remainder.

**Shattered Barrier** (talent 44745, rank 1, DBC ProcChance 50; talent 54787, rank 2, DBC ProcChance 100; both are DUMMY auras with icon 2945) `[CODE] SA:1686-1695`:

```text
on Ice Barrier removal:
  if removeMode == AURA_REMOVE_BY_ENEMY_SPELL and (FamilyFlags[1] & 0x1)
     and effect0.amount <= 0              # emptied by damage; a dispel or Spellsteal also uses ENEMY_SPELL but leaves amount > 0
     and caster has dummy(icon 2945) and roll_chance_i(talent.ProcChance):
        caster casts 55080 on itself (triggered)
```

- It does **not** fire on expiry, cancel, refresh or dispel.
- Both ranks cast the same 55080. The rank only changes the chance.

**55080** `[DBC]`:
- MOD_ROOT, mechanic ROOT, frost school, so it sets AURA_STATE_FROZEN (Shatter, Ice Lance ×3, Deep Freeze).
- Targets: SRC_CASTER + UNIT_SRC_AREA_ENEMY, radius 10 yd. The +2.66 yd AoE leeway quirk applies (`mechanics_time_move_auras.md` §6.8).
- Duration 8 s.
- ProcFlags 0xA22A8: it breaks after 2652 accumulated post-absorb damage, DoT ticks included (time doc §6.5b).
- DR group ROOT, shared with Frostbite and Improved Hamstring (`mechanics_classes.md` §1.8).
- `spell_group` 1097 is EXCLUSIVE with Frost Nova and Freeze (`mechanics_classes.md` §6).

### 5.6 Mana Shield (max rank 43020)

**DBC data** `[DBC] 43020`:
- Arcane school, instant, GCD 1500.
- Cost: 7% of base mana = 228. Arcane Focus 3/3 lowers it by 3%.
- No cooldown. Duration 60 s.
- MANA_SHIELD, misc 127. BasePoints 1329 + DieSides 1 = 1330. `EffectMultipleValue` = **1.5** mana per point absorbed.

**Amount** `[CODE] SMg:791-816`: `1330 + int32(0.8053 × SpellBaseDamageBonusDone(arcane) × penalty)`. The penalty is 1.0 (spell level 79, max level 83, so `(79+6)/80 ≥ 1`). Example at SP 3298: `1330 + 2655 = 3985` absorb, costing up to 5977 mana.

**Running out of mana** (`U:2519-2541`):
- The absorb scales down with the mana actually paid.
- At 0 mana the aura stays up, keeps its remaining amount, and absorbs nothing until mana returns.
- The drain does not trigger the five-second rule (§5.2).

**Talents:** none in the S8 frost build. Incanter's Absorption needs a 21st Arcane point.

### 5.7 Frost Ward (max rank 43012) and Frost Warding

**DBC data** `[DBC] 43012`:
- Frost school.
- Category 56, a 30 s category cooldown shared with Fire Ward.
- GCD 1.5 s. Cost: 14% of base mana = 457. Duration 30 s.
- Effect 0: SCHOOL_ABSORB, misc 16 (frost only), 1950.
- Effect 1: REFLECT_SPELLS_SCHOOL, misc 16, value 0. Glyph of Frost Ward 57927 adds a flat +5 to EFFECT2, giving 5%.

**Amount** `[CODE] SMg:520-544`: `1950 + int32(0.8068 × SP × penalty)`.

**Frost Warding** 11189 / 28332 (EFFECT_1 DUMMY 15 / 30), script `spell_mage_fire_frost_ward::Absorb` `[CODE] SMg:546-570`. For every frost-school damage event that reaches the ward:

```text
if roll_chance_i(30):
    absorb the ENTIRE remaining damage (even above the ward's amount; Chaos Bolt icon 3178 excepted)
    the ward's amount is NOT reduced (PreventDefaultAction)
    mage casts 57776 = ENERGIZE mana by that damage
```

**Ward reflect** is rolled at spell hit, with chance Σ REFLECT_SPELLS + Σ REFLECT_SPELLS_SCHOOL(frost): 5% with the glyph, 0% without `[CODE] O:3705-3717`.

Frost Ward matters only in the mage mirror. Warriors and rogues deal no frost damage.

### 5.8 Cheat Death (rogue talent 31228 / 31229 / 31230)

**DBC data** `[DBC]`: a passive SCHOOL_ABSORB, misc 127. BasePoints 32/65/99 + DieSides 1 give a chance of **33 / 66 / 100%**.

**Script** `spell_rog_cheat_death` `[CODE] SRo:166-215`:

```text
amount = -1                               # infinite: never reduced, never removed (SRo:184-188, U:2449-2450, U:2474)
OnEffectAbsorb(dmg):                      # SRo:190-208
   if dmg.damage < rogue.health: return   # only a hit that would kill
   if rogue.HasSpellCooldown(31231): return
   if !roll_chance_i(33|66|100): return
   cast 31231 (dummy) and 45182 "Cheating Death" on self; AddSpellCooldown(31231, 60000 ms)   # 1 min internal cooldown
   h10 = CountPctFromMaxHealth(10)
   absorb = (health > h10) ? dmg.damage - health + h10 : dmg.damage    # leaves exactly 10 % max HP, or absorbs everything
```

- `dmg.damage` is the value after partial resists and after any earlier absorb in the loop.
- It works for white hits, abilities, spells and DoT ticks, since all of them reach `CalcAbsorbResist`.

**Order with the duel clamp.** `CalcAbsorbResist` runs before `DealDamage`, so Cheat Death acts first.
- After a proc, the rogue is left at 10% HP. `damage >= health − 1` is then false, so **the duel goes on** (`U:1158-1172`).
- Edge case: a hit for exactly `health − 1` does not trigger Cheat Death (damage < health) but still ends the duel, with the rogue at 1 HP.

**45182 "Cheating Death"** `[DBC]`: a 3 s DUMMY aura, amount −90, misc 127. It is implemented in `Unit::processDummyAuras` `[CODE] U:8783-8816` and applied to every taken-damage multiplier: `MeleeDamageBonusTaken` (`U:10162`, white and yellow melee) and `SpellDamageBonusTaken` (`U:8693`, direct spells and DoT ticks).

```text
red = uint32( 400 * min(2.2 * resilienceCritReductionPct, 33) / 100 )    # GetMeleeCritDamageReduction(400): U.h:1281, U:15050-15054
TakenTotalMod *= 1 + max(-red, -90) / 100                                # = 1 - min(red, 90)/100
```

- The reduction reaches 90% only at a melee-crit resilience reduction of 10.23% or more (about 964 resilience at level 80).
- Below that it is proportionally less, and it is 0% with no resilience.
- Spell taken-damage mods are computed at **launch** (`mechanics_damage_stats.md` §7.3). A projectile launched before the proc is therefore not reduced.

---

## 6. Immunities and dispels

### 6.1 Engine rules used below `[CODE]`

- **Immunity at hit** (`IsImmunedToSpell`, U:9777-9846):
  1. Spell-ID immunity.
  2. `ATTR0_NO_IMMUNITIES` bypasses everything below.
  3. Dispel-type immunity.
  4. **Spell-level mechanic** immune → immune to the whole spell.
  5. Per effect (`IsImmunedToSpellEffect`, U:9859-9920): effect type, effect mechanic, aura-type ("state") immunity, harmful-aura-by-school immunity. Immune to every effect → immune; a TRANSFORM spell immune to one effect is immune to all.
  6. School immunity (unless `ATTR2_NO_SCHOOL_IMMUNITIES`).
- **Order inside `SpellHitResult`** (O:3743-3790): immune → positive → reflect roll → hit table. Immune effects are stripped from the target's effect mask when the target is added (S:2413-2416).
- **White swings** against a school immunity come out IMMUNE with 0 damage (U:1722-1745).
- **Purge on apply.** With `ATTR1_IMMUNITY_PURGES_EFFECT`, applying the immunity removes existing auras (SI:2515-2603):
  - **School:** every non-passive aura of that school, without `ATTR0_NO_IMMUNITIES`, whose caster is not friendly.
  - **Mechanic:** every aura whose spell mechanic or any effect mechanic is in the mask, removing the whole aura (`RemoveAurasWithMechanic`, U:5287-5301).
  - **Aura type:** every aura that has an effect of that type.
- **`MECHANIC_IMMUNITY_MASK` (aura 147) misc values** (SI:2277-2442). 96/1615 (amount ≠ 0), 1557, 1630 and 477/1733 (amount = 0) give:
  - mechanics: SNARE, ROOT, FEAR, STUN, SLEEP, CHARM, SAPPED, HORROR, POLYMORPH, DISORIENTED, FREEZE, TURN;
  - aura types: MOD_STUN, MOD_DECREASE_SPEED, MOD_ROOT, MOD_CONFUSE, MOD_FEAR;
  - 477/1733 also KNOCK_BACK effects.
  - Not KNOCKOUT, SILENCE, DISARM or BLEED. KNOCKOUT CC (Gouge) is still blocked through the MOD_STUN aura type.

### 6.2 Ice Block 45438 + Hypothermia 41425 `[DBC]` + `[CODE]`

| Field | Value |
|---|---|
| Cost / GCD | 15 mana: a flat `ManaCost` of 15 with `ManaCostPercentage` 0, the same as `mage_spells.json` / 1.5 s |
| Cooldown | Category 37, `CategoryRecoveryTime` 300 s (Ice Floes −20 % → 240 s, `mage.md` §3) |
| Duration | 10 s |
| Effects | e0 MOD_STUN (self), e1 SCHOOL_IMMUNITY 1 (physical), e2 SCHOOL_IMMUNITY 126 (all magic); spell mechanic IMMUNE_SHIELD; `ATTR1_IMMUNITY_PURGES_EFFECT`; `ExcludeCasterAuraSpell 41425`; `PreventionType SILENCE` |

- **What it blocks:** every hostile spell and white swing (§6.1). Hostile auras on the mage are purged when it is applied (school purge of all 7 schools: stuns, roots, snares, silences, DoTs, bleeds, poisons, Mortal Strike's healing debuff…). New ones cannot be applied.
- **The mage cannot act:** the self MOD_STUN has mechanic IMMUNE_SHIELD, which is "not a stun" for ALLOW_WHILE_STUNNED, so even the PvP trinket fails (§3.6). The mage cannot move, cast or swing, and the swing timer just cycles.
- **Castable while stunned, Sapped, polymorphed, feared or silenced**, server-side (§3.6). Not castable while Hypothermia is up (`SPELL_FAILED_CASTER_AURASTATE`).
- **Cancel:** the aura is positive (spell mechanic IMMUNE_SHIELD forces positive, SI:3063-3068) and not `NO_AURA_CANCEL`, so `CMSG_CANCEL_AURA` removes it at any time (SH:568-602). Cancelling is the only "action" available inside.
- **Hypothermia 41425** is cast on the mage by the script after the hit (SMg:1525-1544): a 30 s DUMMY debuff with `ATTR0_NO_IMMUNITIES`, so Ice Block's own purge does not remove it and nothing else does either. Cold Snap resets Ice Block's cooldown but not Hypothermia, so a second Ice Block is possible only once Hypothermia has expired (30 s).
- **Removed early by** Shattering Throw (§6.7), by cancel, or by expiry. Glyph of Ice Block resets Frost Nova (SMg:1170-1212).
- **Side effect:** frost school + MOD_STUN gives the mage AURA_STATE_FROZEN while in the block (irrelevant: immune).

### 6.3 Cloak of Shadows 31224 `[DBC]` + `[CODE] SE:881-918`

| Field | Value |
|---|---|
| Cast | instant, 1 s GCD, 90 s cooldown, no cost, `PreventionType PACIFY` (usable while silenced), `ATTR1_ALLOW_WHILE_STEALTHED` |
| Restrictions | no ATTR5 flags and no immunity purge, so **not usable while stunned, feared or confused** |
| Effects | e0 MOD_ATTACKER_SPELL_HIT_CHANCE −90 (schools 126, 5 s); e1 TRIGGER_SPELL 35729 (server-side spell in `DB/spell_dbc.sql`); e2 MOD_DAMAGE_PERCENT_TAKEN 0 |

**Resist part** (`MagicSpellHitResult`, O:3593-3594):
- `modHitChance += −90` for magic-school spells that use the magic table: DmgClass MAGIC, plus family-0 DmgClass NONE spells that only deal damage (O:3798-3820). Hit chance becomes `6 % + caster spell hit %`, floor 1 % (O:3618-3621). Against the Blood Elf rogue it is `4 % + spell hit %`, because Magic Resistance 822 adds another −2 (§11.3).
- **Affected:** every mage spell (Frostbolt, Ice Lance, Frost Nova, Cone of Cold, Polymorph, Deep Freeze, Counterspell, Fire Blast…), Arcane Torrent, and the warrior's MAGIC-class spells: **Charge Stun 7922 and Intercept stun 20253 (both DmgClass MAGIC)**, Intimidating Shout 5246, Piercing Howl 12323, Demoralizing Shout 47437.
- **Not affected:** MELEE/RANGED abilities (Hamstring, Mortal Strike, Disarm, Shattering Throw, Heroic Throw, Thunder Clap is RANGED), white hits, and DmgClass NONE spells of a class family (they cannot miss).
- Note that the triggered stuns roll their own hit when cast.

**Dispel part (35729, at cast, on the rogue)**, iterating the rogue's auras in **ascending spell ID** (`AuraApplicationMap` is a `flat_multimap<uint32,…>`, U.h:676):
```
for aura in rogue.appliedAuras (by spell id):
    if aura.spell has any BLEED mechanic: return          # aborts the WHOLE removal (AC quirk, SE:894-896)
    removable = (DmgClass == MAGIC) or (Dispel in {Magic, Curse, Disease, Poison}) or
                (DmgClass == NONE and family GENERIC and every applied effect is PERIODIC_DAMAGE/PERIODIC_TRIGGER_SPELL/DUMMY)
    if removable and the application is negative and not passive and not (NO_IMMUNITIES and family GENERIC): remove
```
- **Removed:** Frostbolt/Cone of Cold/Chilled slows, Frost Nova, Frostbite, Freeze, Shattered Barrier, Deep Freeze, Polymorph, Improved Counterspell silence (Dispel Magic), Arcane Torrent silence, Piercing Howl, Demoralizing Shout, the Charge/Intercept stuns, poisons (Dispel Poison).
- **Not removed:** Hamstring and Mortal Strike (MELEE, no dispel type), Improved Hamstring 23694 and Glyph of Hamstring 58373 (family 0, DmgClass NONE, a MOD_ROOT effect), Dazed 29703 (family WARRIOR, DmgClass NONE), Thunder Clap (RANGED), Disarm.
- **The bleed abort:** an Arms warrior's Deep Wounds 12721 or Rend 47465 on the rogue stops the loop at that ID. With Deep Wounds up, Demoralizing Shout (47437 > 12721) stays; Piercing Howl (12323 < 12721) still goes.
- The three warrior stuns can never actually be removed this way, because Cloak cannot be cast while stunned.

### 6.4 Evasion 26669 `[DBC]`

- 15 s, Category 66 with a 180 s category cooldown, off GCD, no cost, `PreventionType PACIFY`. Not usable while stunned.
- MOD_DODGE_PERCENT **+50** and MOD_ATTACKER_RANGED_HIT_CHANCE −25.
- The +50 goes into the non-diminished dodge part (`mechanics_damage_stats.md` §9.6). The AC "no dodge while casting, controlled or attacked from behind" rules still apply.

### 6.5 Bladestorm 46924: immunity part `[DBC]` + `[CODE]`

- e1 MECHANIC_IMMUNITY_MASK misc **1733** with amount 0, so it is the full mask of §6.1: immune to stuns (all, including KNOCKOUT and SAPPED via the MOD_STUN aura type), roots, snares, fears, confuses (Polymorph, Blind), horror, charm, knockbacks.
- `ATTR1_IMMUNITY_PURGES_EFFECT` removes all of those when it starts.
- **Not immune:** silence (irrelevant), **disarm** (Disarm/Dismantle work; tick behaviour while disarmed is in §7), damage of any kind, Mortal Strike-type debuffs, bleeds, poisons other than Crippling (a snare).
- e2 ALLOW_ONLY_ABILITY sets `PLAYER_ALLOW_ONLY_ABILITY`. While it is up, every non-triggered cast that is not an on-next-swing spell fails with `SPELL_FAILED_SPELL_IN_PROGRESS` (S:5874-5875). That includes the PvP trinket, stances, Berserker Rage and Intercept. Heroic Strike/Cleave can still be queued.
- Tick and damage details are in §7.

### 6.6 Berserker Rage 18499 `[DBC]`

- 10 s, 30 s cooldown, 1.5 s GCD, no cost, any stance, Dispel ENRAGE, mechanic ENRAGED.
- MECHANIC_IMMUNITY **FEAR(5), KNOCKOUT(14), SAPPED(30)** with purge. So it removes and prevents:
  - Intimidating Shout fear and cower;
  - Sap;
  - Gouge (effect mechanic KNOCKOUT).
- It does nothing against Blind (DISORIENTED), Polymorph, stuns (Kidney, Cheap Shot, Deep Freeze), roots, snares or silences.
- Usable while Sapped, Gouged, feared or cowering (§3.6).
- The ×3 rage-from-damage-taken is in `mechanics_damage_stats.md` §10 (U:15698-15700). Its DBC ProcFlags 0x222A8 feed nothing else in the core `[INFER]`.
- Related: **Recklessness 1719** e2 is MECHANIC_IMMUNITY FEAR for its 12 s, **without** `IMMUNITY_PURGES_EFFECT`. It blocks new fears and cowers but neither removes one nor can be cast while feared (§7.10). In these matchups only the warrior applies FEAR-mechanic CC (Blind is DISORIENTED), so this matters only in a warrior mirror.

### 6.7 Shattering Throw 64382 → 64380 `[DBC]` + `[CODE]` + `[SQL]`

**64382:**
- 1.5 s cast: DmgClass MELEE, so not hasted; InterruptFlags 0x09, so movement cancels it; PreventionType NONE, so it **cannot be kicked or silenced**.
- 30 yd range, projectile speed 50 yd/s, facing required, Battle Stance only (`Stances 0x10000`), main-hand weapon required.
- 25 rage, 5 min cooldown, 1.5 s GCD.
- Damage 12 + 0.5 × AP (`spell_bonus_data`) and −20 % armor (MOD_RESISTANCE_PCT, physical) for 10 s. `NO_ATTACK_DODGE|PARRY`.

**64380** (`spell_linked_spell` 64382 → 64380, cast at the end of 64382's `_cast`, S:4183-4195):
- `NO_IMMUNITIES`, `NO_SCHOOL_IMMUNITIES`, `ALWAYS_HIT`, same speed.
- Script: `RemoveAurasWithMechanic(IMMUNE_SHIELD, BY_ENEMY_SPELL)` on hit (SWr:604-622). That removes Ice Block (and Divine Shield or Hand of Protection).

**Against an Ice-Blocked mage:**
- 64382's hit result is rolled at launch while Ice Block is still up, so it is IMMUNE: no damage and no armor debuff. 64380 lands at the same time (same distance and speed) and removes Ice Block.
- Net: **Ice Block gone, no damage** ("will still display immune to damage part", SWr:613).
- Against a target without an immunity both land: damage plus armor debuff.

### 6.8 PvP trinket 42292 (Medallion of the Horde) `[DBC]` + `[CODE]`

- Instant, off GCD, no cost, `PreventionType NONE`. `ATTR5_ALLOW_WHILE_STUNNED|FLEEING|CONFUSED`, `ATTR1_IMMUNITY_PURGES_EFFECT`.
- e0 MECHANIC_IMMUNITY, special-cased by ID (SI:2446-2460) to the mask (SD:1354-1370): **CHARM, DISORIENTED, FEAR, ROOT, SLEEP, SNARE, STUN, FREEZE, KNOCKOUT, POLYMORPH, BANISH, SHACKLE, TURN, HORROR, DAZE, SAPPED**.
- On apply it removes every aura that has any of these mechanics (the whole aura), then gives 100 ms of immunity to them (DBC duration 100 ms).
- **It does not remove SILENCE** (Improved Counterspell/Kick, Garrote, Arcane Torrent silences), **DISARM** (Disarm, Dismantle), interrupt school lockouts (cooldowns), Hypothermia, Mortal Strike/Wound Poison healing debuffs, Mind-numbing Poison, bleeds, DoTs, or Ice Block.
- It does remove: Frostbolt/Cone of Cold/Chilled/Hamstring/Piercing Howl/Crippling Poison/Deadly Throw slows; Dazed; Frost Nova, Frostbite, Freeze, Shattered Barrier, Improved Hamstring roots; Deep Freeze, Charge/Intercept, Kidney/Cheap Shot stuns; Gouge; Sap; Blind; Polymorph; the cower and fears.
- Usable inside every CC above (§3.6), but not inside Ice Block.
- Cooldown: none on spell 42292 itself. The medallion item 51378 carries 120 s with item category 1182 (`[SQL] item_template`). The 45 s cooldown shared with Will of the Forsaken comes from `spell_linked_spell` plus a script; details in §11.4.

### 6.9 Every Man for Himself 59752 / Will of the Forsaken 7744 `[DBC]`

| Racial | Cooldown | Effect | Usable while |
|---|---|---|---|
| EMFH (Human, not in these kits) | Category 1182, 120 s | identical to the trinket (ID special-case) | same as the trinket |
| WotF 7744 (Undead) | 120 s recovery, Category 1166 with 45 s category cooldown, 1.5 s GCD category 133 (GCD time 0) | MECHANIC_IMMUNITY FEAR, SLEEP, CHARM with purge, 100 ms | feared/cowering (§3.6) |

- WotF removes Intimidating Shout's cower/fear. It does nothing against Sap, Gouge, Blind, Polymorph, stuns, roots or snares.
- Because its `StartRecoveryCategory` is 133, AzerothCore refuses it with `NOT_READY` while any normal GCD is running, even though it starts no GCD itself (§11.2).
- The shared trinket/racial cooldown rules (spell_linked_spell/scripts) are in §11.4.

### 6.10 Removal matrix (who clears what)

Mechanics from §3.5. ✔ = removed and immune while it lasts; ✖ = not; – = n/a.

| Aura (mechanic) | PvP trinket / EMFH | WotF | Berserker Rage | Bladestorm | Blink | Ice Block (purge) | Cloak dispel | Vanish (purge, §1.7) |
|---|---|---|---|---|---|---|---|---|
| Polymorph (POLYMORPH) | ✔ | ✖ | ✖ | ✔ | ✖ (cannot cast) | ✔ | ✔ (cannot cast) | (cannot cast) |
| Blind (DISORIENTED) | ✔ | ✖ | ✖ | ✔ | ✖ | ✔ | ✖ (RANGED) | (cannot cast) |
| Sap (SAPPED) | ✔ | ✖ | ✔ | ✔ | ✖ | ✔ | ✖ | (cannot cast) |
| Gouge (KNOCKOUT) | ✔ | ✖ | ✔ | ✔ (MOD_STUN type) | ✖ | ✔ | ✖ | (cannot cast) |
| Cower 20511 / fear 5246 (FEAR) | ✔ | ✔ | ✔ | ✔ | ✖ | ✔ | (cannot cast) | (cannot cast) |
| Kidney/Cheap Shot, Deep Freeze, Charge/Intercept stun (STUN) | ✔ | ✖ | ✖ | ✔ | ✔ | ✔ | (cannot cast) | (cannot cast) |
| Roots (ROOT) | ✔ | ✖ | ✖ | ✔ | ✔ | ✔ | mage roots ✔, warrior roots ✖ | ✔ |
| Snares (SNARE), Dazed | ✔ | ✖ | ✖ | ✔ | ✖ | ✔ | mage/Piercing Howl ✔, Hamstring/Dazed ✖ | ✔ (not the stealth slow: mechanic NONE) |
| Silences (SILENCE) | ✖ | ✖ | ✖ | ✖ | ✖ | ✔ | Dispel-Magic ones ✔, Garrote ✖ | ✖ (usable while silenced) |
| Disarm/Dismantle (DISARM) | ✖ | ✖ | ✖ | ✖ | ✖ | ✔ | ✖ | ✖ |
| Healing debuffs (MS, Wound Poison), bleeds | ✖ | ✖ | ✖ | ✖ | ✖ | ✔ | Wound Poison ✔ (Poison), MS ✖, bleed aborts | ✖ |

---

## 7. Warrior systems

Scope: engine rules for the Arms warrior kit that the simulator does not model yet (stances, next-swing attacks, Slam, the CC and cooldown buttons, Bladestorm, Spell Reflection and weapon swaps). Already specified elsewhere and only referenced here: Charge, Mortal Strike, Rend, Overpower, Taste for Blood, Deep Wounds, Sudden Death proc chain and the Execute script (`mechanics_classes.md` §3), rage formulas (`mechanics_damage_stats.md` §10), GCD, cooldown, cast, range and swing-timer engine (`mechanics_time_move_auras.md` §1-§4). Immunity masks of Bladestorm, Berserker Rage, Recklessness and what Shattering Throw dispels are in §6; interrupt and school-lockout mechanics in §4; DR groups in §10.

Notation: rage values are given in rage points; the server stores rage × 10 (`[CODE] U:15675-15706`), so "cost 150" in DBC is 15 rage. "B", "D", "Z" = Battle, Defensive, Berserker stance. All DBC values are `[DBC]` decoded with `mech_agent/sp.py` (Spell.dbc 3.3.5a, 12340) unless tagged otherwise. Level-80 values apply the value rule of the conventions file (`[CODE] SI:409-450`).

### 7.1 Stances

**Forms and spells.** A stance is a permanent `SPELL_AURA_MOD_SHAPESHIFT` aura whose MiscValue is the form; its passive is cast by `HandleShapeshiftBoosts` (`[CODE] SAE:1350-1390, 1428-1437`). Stance bit in a spell's `Stances` mask = `1 << (form - 1)` (`[CODE] SI:1476`).

| Stance | Spell | Form (`UD:89-91`) | `Stances` bit | Effects at 80 `[DBC]` |
|---|---|---|---|---|
| Battle | 2457 | 17 (0x11) | 0x10000 | 2457 e1 `MOD_ARMOR_PENETRATION_PCT` **+10 %** (all physical attacks, EquippedItemClass −1); passive 21156: threat −20 % |
| Defensive | 71 | 18 (0x12) | 0x20000 | passive 7376: `MOD_DAMAGE_PERCENT_TAKEN` **−10 %** (all schools), `MOD_DAMAGE_PERCENT_DONE` **−5 %** (all schools), threat +45 % |
| Berserker | 2458 | 19 (0x13) | 0x40000 | passive 7381: `MOD_WEAPON_CRIT_PERCENT` **+3 %** (no item requirement), `MOD_DAMAGE_PERCENT_TAKEN` **+5 %** (all schools), threat −20 % |

- The Battle Stance ArP adds to the same percentage as ArP rating inside `CalcArmorReducedDamage` (`[CODE] U:2248-2272`; formula in the damage doc §6). Berserker crit goes into the weapon crit fields (`[CODE] P:7255`, `U:3643`). Threat is irrelevant in a 1v1.
- All three stance spells: `Category 47`, `CategoryRecoveryTime 1000`, `RecoveryTime 0`, `StartRecoveryTime 0` (off-GCD), cost 0, cast 0, no `InterruptFlags` (no swing reset). Casting one puts **all three on a 1.0 s cooldown** (category propagation, `[CODE] P:11185-11221`). Usable during the GCD (bucket 0 is never set by warrior spells, `[CODE] Entities/Unit/CharmInfo.cpp:397-401`).

**Switch order and rage** (`[CODE] SAE:2081-2084, 2185-2226`):
```
cast new stance:
    new aura applies -> RemoveAurasByType(MOD_SHAPESHIFT)        # old stance removed first
    old stance's remove handler:
        keep = 0
        if old form == DEFENSIVE: keep += Defensive Tactics (override script 831) amount * 10
        keep += 10 * EffectValue0 of every WARRIOR-family spell with SpellIconID 139 in the spell map   # Stance Mastery 12678
        keep += 10 * EffectValue0 of every WARRIOR-family talent with SpellIconID 139                     # Tactical Mastery
        if rage > keep: rage = keep
    old passives / stance-bound auras removed, new passives cast (see below)
```
- Stance Mastery 12678 (`[DBC]` icon 139, e0 = 10) is a trainer spell at level 20 (`[SQL] trainer_spell` TrainerId 1 = warrior trainer, `DB/trainer_spell.sql:112`), so every level-80 warrior has it. Tactical Mastery 12295/12676/12677: e0 = 5/10/15 (`[DBC]`). Talents live only in the talent map, so nothing is counted twice (`[CODE] P:3124-3139`).
- **Arms build (TM 3/3): rage after any stance change = min(rage, 25).** Defensive Tactics (Prot) is not in the build.

**What else happens on a switch.**
- Removed: every aura the warrior cast on himself whose spell has a `Stances` mask that excludes the new stance, unless it has `ATTR0_NOT_SHAPESHIFTED` or `ATTR2_ALLOW_WHILE_NOT_SHAPESHIFTED`; also every passive (re-added if valid) (`[CODE] SA:1131-1134`, `SAE:1612-1636`). All stance-locked warrior buttons carry `ATTR0_NOT_SHAPESHIFTED` (0x10000) `[DBC]`, so **Recklessness, Retaliation, Spell Reflection, Shield Wall, Sweeping Strikes, Berserker Rage and Bloodrage survive a stance change.**
- Talent and glyph passives whose `Stances` mask matches the new form are re-cast (`[CODE] SAE:1446-1498`). Tactical Mastery's own aura has `Stances` = Defensive (its threat part); its rage part is read from the talent map regardless.
- A queued Heroic Strike/Cleave is cancelled only if it fails `CheckShapeshift` for the new form (`[CODE] SAE:1638-1641`); both have `Stances` 0, so they survive.

**When a switch is possible** (`[CODE] S:3617-3623, 5868-5901, 7122-7280`):

| State | Stance switch |
|---|---|
| On GCD | allowed (off-GCD) |
| Another stance cast < 1 s ago | `NOT_READY` (category cooldown) |
| Stunned / feared / polymorphed (confused) | blocked (`SPELL_FAILED_STUNNED/FLEEING/CONFUSED`; no `ATTR5_ALLOW_WHILE_*`) |
| Silenced | allowed (PreventionType PACIFY / NONE) |
| Pacified | Battle and Berserker blocked (PreventionType PACIFY), Defensive allowed |
| Cast bar running (Slam, Shattering Throw) | `SPELL_IN_PROGRESS` unless the cast is cancelled first |
| Bladestorm active | blocked (`ALLOW_ONLY_ABILITY`, §7.11) |
| Rooted, disarmed | allowed |

**Stance requirement of abilities.** Checked only in the strict (cast-start) `CheckCast` (`[CODE] S:5920-5944`) by `SpellInfo::CheckShapeshift` (`[CODE] SI:1468-1521`): `StancesNot` hit → `NOT_SHAPESHIFT`; `Stances` hit → OK; warrior stances carry `SHAPESHIFT_FLAG_STANCE`, so a spell with `Stances != 0` and no matching bit fails with `SPELL_FAILED_ONLY_SHAPESHIFT`; `Stances == 0` → usable in any stance. An aura of type `SPELL_AURA_MOD_IGNORE_SHAPESHIFT` whose class mask covers the spell skips the check (`[CODE] S:5925-5933`). Only Warbringer 57499 (Prot) has one for this class: Charge, Intercept, Intervene in any stance and in combat, plus override script 6953 (snare/root removal at cast, `[CODE] S:6420-6425`). Not in the Arms build.

### 7.2 Ability table (max rank, level 80)

Rage = cost in rage points. CD = `RecoveryTime`, or `CategoryRecoveryTime` with its category (shared with every same-family spell of that category, `[CODE] P:11185-11221`). GCD 1.5 = `StartRecoveryTime 1500`, category 133; **no warrior GCD is hasted** (DmgClass MELEE/RANGED or `ATTR0_IS_ABILITY`, time doc §1). "Melee" = SpellRange 2 (0-5 yd; reach rules in time doc §3.8). Table rolls (§7.3 and damage doc §2): MELEE = `MeleeSpellHitResult` two-roll; RANGED = miss/resist/deflect only (`[CODE] U:3350-3353, 3387-3401`); MAGIC = `MagicSpellHitResult` (`[CODE] O:3534-3672`). "NAD" = `ATTR0_NO_ACTIVE_DEFENSE`: miss roll only, no dodge/parry/block (`[CODE] U:3378-3379`, `U:3290`).

| Ability (id) | Stances | Rage | CD (category) | GCD | Range / radius | Cast | Duration | Key values `[DBC]` | Class / prevention / notes |
|---|---|---|---|---|---|---|---|---|---|
| Battle/Def/Berserker Stance (2457/71/2458) | — | 0 | 1 s (47) | — | self | 0 | perm. | §7.1 | |
| Charge 11578 | B | **+15 gained** | 15 s (1219); Juggernaut +5 s | — | 8-25 | 0 | stun 7922 1.5 s | rage = e1 150 (classes doc §3.1) | stun spell is MAGIC (§7.6) |
| Intercept 20252 → 20253 | Z | 10 | 30 s (1158) | — | 8-25 | 0 | stun 3 s | 20253: stun + `1 + 0.12 AP` physical (`[SQL] spell_bonus_data 20253`) | stun spell MAGIC; fails while rooted (§7.6) |
| Pummel 6552 | Z | 10 | 10 s (88, shared with Shield Bash) | — | melee | 0 | lockout 4 s | INTERRUPT_CAST | MELEE, `ATTR3_COMPLETELY_BLOCKED`; mechanics §4 |
| Shield Bash 72 | B, D (+shield) | 10 | 12 s (88) | — | melee | 0 | lockout 6 s; Dazed 29703 −50 % speed 6 s | INTERRUPT_CAST + TRIGGER 29703 | MELEE; Gag Order n/a |
| Disarm 676 | D | 15 | 60 s (109) | 1.5 | melee | 0 | 10 s | MOD_DISARM + MOD_DISARM_RANGED + dmg-taken 0 % (Improved Disarm: +5/10 %, CD −10/−20 s) | MELEE, mechanic DISARM; §7.8 |
| Overpower 7384 | B | 5 | 5 s (65); UA −4 s | 1.5 (UA 1.0) | melee | 0 | — | 100 % normalized weapon | MELEE NAD (classes doc §3.5) |
| Execute 47471 | B, Z | 15 (+≤15 extra) | — | 1.5 | melee | 0 | — | 1456 + 38/rage + 0.2 AP | MELEE; target < 20 % HP or Sudden Death (§7.5) |
| Mortal Strike 47486 | any | 30 | 6 s (971); Imp. MS −1 s | 1.5 | melee | 0 | heal −50 % 10 s | normalized weapon + 380 | MELEE |
| Rend 47465 | B, D | 10 | — | 1.5 | melee | 0 | 15 s (+6 s glyph) | 76/3 s + weapon part | MELEE (classes doc §3.3) |
| Hamstring 1715 | B, Z | 10 | — | 1.5 | melee | 0 | 15 s (10 s vs players) | −50 % speed | MELEE, `COMPLETELY_BLOCKED` |
| Slam 47475 → 50783 | any | 15 | — | 1.5 | melee | **1.5 s** (Imp. Slam −0.5/−1.0 s) | — | weapon + 250 | MELEE **NAD**, no pushback (§7.4) |
| Heroic Strike 47450 | any | 15 (Imp. HS −1/−2/−3) | — | — | melee | next swing | — | weapon + 495; +35 % vs dazed | MELEE (§7.3) |
| Cleave 47520 | any | 20 | — | — | melee | next swing | — | weapon + 222, 2 targets | MELEE (§7.3) |
| Whirlwind 1680 (+44949 OH) | Z | 25 | 10 s (891) | 1.5 | 8 yd, ≤ 4 targets | 0 | — | 100 % normalized MH (+OH if dual wield) | MELEE |
| Bladestorm 46924 → 50622 | any | 25 | 90 s | 1.5 | 8 yd, ≤ 4 targets | 0 | 6 s, 7 hits | 100 % normalized MH per hit | §7.11 |
| Thunder Clap 47502 | B, D | 20 (Imp. TC −1/−2/−4) | 6 s (49) | 1.5 | 8 yd | 0 | slow 30 s | 300 + 0.12 AP (`[SQL]`); attack speed −10 % | **RANGED**, PreventionType **SILENCE**, NO_REFLECTION |
| Piercing Howl 12323 | any | 10 | — | 1.5 | 10 yd | 0 | 6 s | −50 % speed | **MAGIC**, SILENCE |
| Intimidating Shout 5246 → 20511 | any | 25 | 120 s | 1.5 | target ≤ 8 yd; AoE 8 yd, ≤ 5 | 0 | 8 s | target: stun "cower"; others: fear +25 % speed | **MAGIC**, SILENCE (§7.9) |
| Demoralizing Shout 47437 | any | 10 | — | 1.5 | 10 yd (Booming Voice 15) | 0 | 30 s (45) | **−411 AP** | MAGIC, SILENCE |
| Battle Shout 47436 | any | 10 | — | 1.5 | 30 yd (45) | 0 | 120 s (180) | **+550 AP** (547+2+1) | SILENCE; spell_group 1003 alone |
| Commanding Shout 47440 | any | 10 | — | 1.5 | 30 yd (45) | 0 | 120 s (180) | **+2255 max HP** (aura 230) | SILENCE; spell_group 1091 alone |
| Bloodrage 2687 → 29131 | any | costs 16 % of base HP | 60 s | — | self | 0 | 10 s | +20 rage now, +1 rage/s for 10 s | §7.10 |
| Berserker Rage 18499 | any | 0 | 30 s | 1.5 | self | 0 | 10 s | rage taken ×3; immunities §6 | §7.10 |
| Recklessness 1719 | Z | 0 | 300 s (132: 12 s on Reta/SW) | 1.5 | self | 0 | 12 s, 3 charges | +100 % crit, +20 % dmg taken | §7.10 |
| Retaliation 20230 → 20240 | B | 0 | 300 s (132) | 1.5 | self | 0 | 12 s, 20 charges | counterattack = 100 % weapon | §7.10 |
| Shield Wall 871 | D (+shield) | 0 | 300 s (132) | — | self | 0 | 12 s | −60 % damage taken | |
| Spell Reflection 23920 | B, D (+shield) | 15 | 10 s | — | self | 0 | 5 s, 1 charge | reflect 100 % | §7.12 |
| Enraged Regeneration 55694 | any (needs Enrage) | 15 | 180 s | 1.5 | self | 0 | 10 s | 3 % max HP per 1 s = 30 % | §7.10 |
| Heroic Throw 57755 | any | 0 | 60 s | 1.5 | 0-30, speed 50 | 0 | — | 12 + 0.5 AP (`[SQL] spell_bonus_data 57755`) | MELEE **NAD**; resets swing (§7.15) |
| Shattering Throw 64382 → 64380 | B | 25 | 300 s | 1.5 | 0-30, speed 50 | **1.5 s** | armor −20 % 10 s | 12 + 0.5 AP; removes invulnerability (§6) | MELEE, no dodge/parry, PreventionType **NONE** (§7.15) |
| Sweeping Strikes 12328 | B, Z | 30 | 30 s | — | self | 0 | 30 s, 5 charges | no effect in 1v1 (classes doc §3.15) | |
| Victory Rush 34428 | B, Z | 0 | — | 1.5 | melee | 0 | — | needs `AURA_STATE_WARRIOR_VICTORY_RUSH` from Victorious 32216 (kill) | **never usable in a duel** (nobody dies) `[CODE] SI:2021-2023` |

Notes:
- **Shouts, Thunder Clap, Piercing Howl and Intimidating Shout have PreventionType SILENCE** `[DBC]`: a silenced warrior cannot use them (`[CODE] S:7204-7207`). They are instants, so they are never school-locked by kicks (§4).
- **No warrior cast can be kicked:** Slam is PreventionType PACIFY, Shattering Throw NONE `[DBC]`; kicks need PreventionType SILENCE (time doc §3.7).
- The DmgClass MAGIC spells (Piercing Howl, Demoralizing Shout, Intimidating Shout, the Charge/Intercept stuns) use the **spell** hit roll: 96 % base vs a same-level player + the warrior's spell hit %, clamped to [1 %, 100 %] hit (`[CODE] O:3576-3628`). Item hit rating also feeds `CR_HIT_SPELL`, at 26.232 rating per 1 % (`[CODE] P:6937-6941`; damage doc §8). With the usual 164 melee hit rating (6.25 % spell hit) they never miss; with < 4 % spell hit they can.
- Category 88 (Pummel 10 s / Shield Bash 12 s) and 132 (Recklessness / Retaliation / Shield Wall: 12 s cross-lockout; SIC adds `NO_CATEGORY_COOLDOWN_MODS`, `[CODE] SIC:1184-1192`) are the only shared cooldowns. **Charge (1219) and Intercept (1158) do not share a cooldown** `[DBC]`; no `spell_linked_spell` / `spell_cooldown_overrides` row links them `[SQL]`.

### 7.3 Heroic Strike and Cleave (on next swing)

- **Classification.** `ATTR0_ON_NEXT_SWING_NO_DAMAGE` (0x4) `[DBC]` → `IsNextMeleeSwingSpell()` → container `CURRENT_MELEE_SPELL` (`[CODE] S:8253-8263, 8408-8411`). Off-GCD (`StartRecoveryTime 0`), no cooldown, `EquippedItemClass` weapon + `ATTR3_REQUIRES_MAIN_HAND_WEAPON`.
- **Queueing** (client cast → `Spell::prepare`):
  1. Full strict `CheckCast`, **including `CheckPower`**: the rage must be there at queue time (`[CODE] S:6240-6245`). Out of range is tolerated for next-swing spells (`[CODE] S:3648-3655`). Fails while stunned/feared/confused (no `ATTR5_ALLOW_WHILE_*`) and with `SPELL_IN_PROGRESS` while a cast bar runs (`[CODE] S:3617-3623`).
  2. `SetCurrentCastedSpell` puts it in the melee slot (`[CODE] S:3770-3771`). It is not executed (`cast()` only for the generic container, `[CODE] S:3797-3798`) and never times out (`[CODE] S:4566`). No GCD. No rage is spent yet.
  3. Re-queuing the same spell replaces the queued one (`InterruptSpell` of the same container, `[CODE] U:3874-3880`).
- **Resolution** — at the main-hand swing in `Player::Update` (in range, facing within ±60°, not casting, timer ≤ 0; `[CODE] PU:159-209`), inside `Unit::AttackerStateUpdate` (`[CODE] U:2760-2821`):
```
if pacified or (LOST_CONTROL or casting): return                 # no swing at all (timer still reset by Player::Update)
AtTargetAttacked; remove auras with MELEE_ATTACK interrupt flag    # e.g. stealth
if melee spell queued (main hand only):
    r = queued.CheckCast(strict=false)                             # power, range, facing, target, items; no GCD/stance check
    if r != OK:
        finish(false)                                              # the queued strike is consumed
        white = (r == SPELL_FAILED_NO_POWER)                       # only "not enough rage" falls back to a white swing
    else:
        queued.cast(skipCheck=true); white = false                 # rage paid now (TakePower in _cast)
if white: normal white attack (CalculateMeleeDamage, DealMeleeDamage, RewardRage, procs)
Player::Update then: resetAttackTimer(MH), resetAttackTimer(RANGED)   # normal full reset
```
  - The strike replaces the white hit: **no attacker white-swing rage** (rage only from `DIRECT_DAMAGE`, damage doc §10). Yellow two-roll table (miss/dodge/parry, then crit). Neither spell has `COMPLETELY_BLOCKED`, so only a partial block is possible. Miss/dodge/parry → `irand(0, cost/4)` charged (`[CODE] S:5496-5541`). HS has no `InterruptFlags`, so no extra swing reset.
  - **Any failure other than NO_POWER loses the swing entirely** (no white hit). Example: the warrior got disarmed (needs a weapon). That case is moot in practice: the disarm already dequeues the strike (next bullet).
  - Damage: `WEAPON_DAMAGE` (non-normalized weapon roll with AP/14 × weapon speed) + 495 (HS) / + 222 (Cleave, chain 2). HS +35 % if the target has a snare from warrior [1] 0x20/0x200000 (Piercing Howl, Dazed 29703), an icon-15 daze/snare, Aftermath, Blast Wave or Avenger's Shield (`[CODE] SWr:922-988`). Frostbolt's chill does **not** qualify.
- **Dequeue / cancel:**
  - `CMSG_CANCEL_CAST` (/stopcasting; the client's second press) → `InterruptSpell(CURRENT_MELEE_SPELL)`. This also clears the spell queue and cancels a running cast bar (`[CODE] SH:554-566`).
  - Starting any generic spell with cast time > 0 (Slam, Shattering Throw) cancels it (`[CODE] U:3905-3913`).
  - `AttackStop()` cancels it (`[CODE] U:7240-7255`), and so does a target switch (`[CODE] U:7150-7151`).
  - Removing the item it needs (disarm, weapon swap) cancels it (`[CODE] P:12928-12932`).
  - Stun does **not** cancel it: `CastStop` skips the melee slot (`[CODE] U:1365-1370`). Swings are wasted while stunned and the strike fires on the first swing afterwards.
  - Fear/polymorph only clear `UNIT_STATE_MELEE_ATTACKING` (`[CODE] U:13934-13953`). The strike stays queued and fires once auto-attack is re-enabled.
  - Silence does not touch it (PreventionType PACIFY, `[CODE] SAE:3161-3166`).
- Usable during Bladestorm (the `ALLOW_ONLY_ABILITY` check exempts next-swing spells, `[CODE] S:5874`).

### 7.4 Slam (47475 → 50783)

- Cast 1500 ms base; Improved Slam 12862/12330: `SPELLMOD_CASTING_TIME` flat −500/−1000 ms `[DBC]` (not in the Arms build). DmgClass MELEE → **not hasted** (time doc §3.1). GCD 1.5 s starts at cast start (time doc §1).
- `InterruptFlags 0x0D` = MOVEMENT | 0x4 | INTERRUPT, **no PUSH_BACK** `[DBC]`. So: can't start while moving, movement cancels it (GCD refunded), damage does not push it back, kicks can't interrupt it (PreventionType PACIFY). Stun, fear and polymorph interrupt it (`CastStop`).
- **Swing timer:** `ATTR2_DO_NOT_RESET_COMBAT_TIMERS` `[DBC]`. While the cast bar runs, both melee timers are **frozen** (not decremented, `[CODE] U:592-625`). No swing happens during any cast (`[CODE] PU:159`). At completion the timers are **not reset** (`[CODE] S:4074`). Net effect: Slam delays the next white swing by exactly its cast time.
- Rage 15, taken at cast completion (`TakePower` in `_cast`). Starting Slam cancels a queued Heroic Strike (§7.3). HS can't be queued during the cast (`SPELL_IN_PROGRESS`).
- **Hit roll:** the dummy 47475 rolls `MeleeSpellHitResult` but has `ATTR0_NO_ACTIVE_DEFENSE` `[DBC]`, so **Slam can only miss** (no dodge/parry/block, `[CODE] U:3365-3379`). On a hit the script casts 50783 (`WEAPON_DAMAGE`, bp = 47475's effect value = 250) triggered (`[CODE] SWr:318-353`). 50783 gets `ATTR3_ALWAYS_HIT` (`[CODE] SIC:43-58`), so its own roll is crit only. 50783 has `ATTR3_NOT_A_PROC`, so its hits trigger procs (Deep Wounds, Trauma, Sudden Death…) despite being triggered (`[CODE] SA:2246-2253`).

### 7.5 Execute and Sudden Death

- 47471: stances B, Z; 15 rage; GCD; melee range; `TargetAuraState 2` (HEALTHLESS_20) `[DBC]`. The aura state is refreshed every `Unit::Update` (classes doc §1.6).
- Script (`[CODE] SWr:380-435`; formula in classes doc §3.10), at level 80:
```
# runs at hit, i.e. after the 15-rage cost was already paid at cast (internal units: rage x 10)
rageUsed   = min(300 - 150, rage_left)                     # at most 15 extra rage, 30 in total with the cost
rage_after = max(0, rage_left - rageUsed)
if Sudden Death talent learned: rage_after = max(rage_after, keep * 10)
SetPower(rage_after)
bp = 1456 + int(rageUsed * 3.8 + 0.2 * AP)                 # 38 damage per extra rage point
cast 20647 (SCHOOL_DAMAGE physical, MELEE, ALWAYS_HIT via SIC:43-58) with bp; a miss can only come from 47471 itself
```
  Glyph of Execution 58367 adds 10 rage to `rageUsed` for the damage only (classes doc §3.10).
- Sudden Death 29723/29725/29724: proc chance **3/6/9 %** (DBC `ProcChance`) on `DONE_MELEE_AUTO_ATTACK | DONE_SPELL_MELEE_DMG_CLASS` hits. It triggers 52437: 10 s, 1 charge, `ABILITY_IGNORE_AURASTATE` for Execute (mask [0] 0x20000000), spent at Execute's FINISH (`[SQL] spell_proc 52437` phase 4). **Rage kept 3/7/10.** That value is read from effect 1, which has effect type 0 but BasePoints 2/6/9 and DieSides 1 `[DBC raw]`; `CalcValue` ignores the type (`[CODE] SI:409-445`). The keep applies to **every** Execute while the talent is learned, not only buff-enabled ones.

### 7.6 Charge, Intercept and their stuns

- Charge movement, arrival auto-attack, Juggernaut and rage are in time doc §5.4 and classes doc §3.1. Both Charge and Intercept use `SPELL_EFFECT_CHARGE` → **fail while rooted** (`SPELL_FAILED_ROOTED`) and while already charging (`[CODE] S:6413-6433`). Intercept is usable in combat (no `NOT_IN_COMBAT_ONLY_PEACEFUL`); Charge needs Juggernaut `[DBC]`.
- Intercept 20252: SIC strips `IS_ABILITY`, `NOT_SHAPESHIFTED`, `DO_NOT_SHEATH` and adds `ALLOW_ITEM_SPELL_IN_PVP` (`[CODE] SIC:4978-4983`). Effect 1 triggers 20253 at launch: `MOD_STUN` 3 s (mechanic STUN → DR CONTROLLED_STUN, not CHARGE: 20253 has family 0 and no 0x01000000 flag `[DBC]`; §10) + `SCHOOL_DAMAGE` physical `1 + 0.12 AP`. SIC adds `NO_ATTACK_DODGE | NO_ATTACK_PARRY` (`[CODE] SIC:4985-4992`). Improved Intercept 29888/29889: CD −5/−10 s (Fury; not in the build).
- **Both stuns (7922 and 20253) are DmgClass MAGIC** `[DBC]`. Triggered spells roll their own hit (`skipCheck` defaults to false, `[CODE] S:606-614, 2461-2468`), so each stun is rolled with `MagicSpellHitResult` (§7.2 note) after the Charge/Intercept itself hit. A missed stun still leaves the charge movement (time doc §5.4). 7922 additionally gets `NO_ACTIVE_DEFENSE` (`[CODE] SIC:4941-4944`), which is irrelevant for a MAGIC roll.

### 7.7 Pummel and Shield Bash

- Pummel 6552: Z, 10 rage, off-GCD, melee, CD 10 s (category 88), **lockout 4 s** (`DurationIndex` 4000), `ATTR1_DISCOUNT_POWER_ON_MISS`, `ATTR3_COMPLETELY_BLOCKED` (a block negates it).
- Shield Bash 72: B or D, shield required (`EquippedItemClass 4`, subclass mask 0x40), 10 rage, off-GCD, CD 12 s (category 88), **lockout 6 s**, also triggers Dazed 29703 (−50 % speed 6 s, mechanic SNARE; counts for the Heroic Strike daze bonus).
- Using either puts the other on that spell's category recovery (10 or 12 s). Interrupt and lockout rules: §4.

### 7.8 Disarm and the disarmed state

- 676: D, 15 rage, GCD, melee, CD 60 s (category 109), 10 s. Effects: `MOD_DISARM` (main hand), `MOD_DISARM_RANGED`, `MOD_DAMAGE_PERCENT_TAKEN` 0 (Improved Disarm 12313/12804 adds +5/+10 % through `SPELLMOD_EFFECT2` and cuts the CD by 10/20 s; Prot, not in the build). Mechanic DISARM (DR group DISARM, no PvP cap, §10). Weapon Mastery 20505 (Arms 2/2) shortens disarms **on the warrior** by 50 % (`MECHANIC_DURATION_MOD_NOT_STACK` −50, mechanic 3) `[DBC]`.
- **What a disarm does to a player** (`[CODE] SAE:3080-3147`):
  1. Item-dependent auras of that weapon are removed (`ApplyItemDependentAuras(item, false)` → `RemoveItemDependentAurasAndCasts`, `[CODE] P:7276-7312, 12903-12933`). Examples: Two-Handed Weapon Specialization, Poleaxe Specialization, Mace/Sword specs (`EquippedItemClass`-gated passives). Current spells that need the weapon are interrupted, including a queued Heroic Strike.
  2. Weapon damage is reset to unarmed **1-2** and base attack time to **2000 ms** (`BASE_MINDAMAGE/MAXDAMAGE/BASE_ATTACK_TIME`, `[CODE] U.h:40-42`, `P:7152-7175`).
  3. `UNIT_FLAG_DISARMED` is set, so `CanUseAttackType(BASE_ATTACK)` = false (`[CODE] U.h:1000-1013`). On removal the order is reversed and the weapon damage is re-applied.
- **Disarmed melee damage**: `min/max = ((1|2 + AP/14 × attackTime_s) × BASE_PCT + TOTAL_VALUE) × TOTAL_PCT` with `attackTime` = the hasted 2.0 s base (`[CODE] SS:544-610`, disarm branch `SS:596-605`; `U:13239-13242`). The warrior keeps auto-attacking. Weapon enchant and item procs of the disarmed hand don't fire (`[CODE] P:7423`).
- **Abilities lost while disarmed:** every spell with `EquippedItemClass` = weapon fails with `SPELL_FAILED_EQUIPPED_ITEM_CLASS`. The reason: `HasItemFitToSpellRequirements` uses `GetUseableItemByPos`, which hides a disarmed slot (`[CODE] P.h:1270-1275`, `P:12811-12846`, `S:7584-7585`). That covers Mortal Strike, Overpower, Slam, Execute, Rend, Hamstring, Heroic Strike, Cleave, Whirlwind, Bladestorm, Heroic Throw and Shattering Throw `[DBC EquippedItemClass 2]`.
  Still usable: Charge, Intercept, Pummel, Thunder Clap, Intimidating Shout, Piercing Howl, shouts, Berserker Rage, Bloodrage, Recklessness, Retaliation, Disarm, Spell Reflection and Shield Bash (shield, if one is worn).
  - A running Bladestorm survives the disarm itself (non-passive aura exception, `[CODE] P:12827-12843`), but its next tick 50622 fails `CheckItems` and the aura is ended (`SetDuration(0)` for a periodic trigger whose cast fails, `[CODE] S:3638-3646`). So **a disarm ends Bladestorm within ≤ 1 s**. Disarm is not in Bladestorm's immunity mask (§6).
- A disarmed slot can't be equipped or unequipped (`EQUIP_ERR_NOT_WHILE_DISARMED`, `[CODE] PS:1944-1946, 2100-2102`): **no weapon swap while disarmed.**

### 7.9 Intimidating Shout (5246, cower 20511)

- 5246: any stance, 25 rage, GCD, CD 120 s, explicit enemy target within 8 yd (SpellRange 137; start check `d < 8 + 1.5 + 1.5`), DmgClass MAGIC (spell hit roll), PreventionType SILENCE, `MaxAffectedTargets 5`, `ATTR1_NO_REFLECTION` `[DBC]`.
  - e0 `TRIGGER_SPELL` 20511 on the explicit target.
  - e1 `MOD_FEAR` and e2 `MOD_INCREASE_SPEED` +25 % on enemies within 8 yd of the caster. The script removes the explicit target from e1/e2 and trims to 5 (`[CODE] SWr:543-561`).
  - Duration 8 s. Proc flags 0xA22A8 / 100 % on 5246, so the fear on secondary targets breaks after the accumulated-damage threshold (2652 at caster level 80, classes doc §1.7).
- **Primary target: 20511 "cower"** = `MOD_STUN` 8 s. Spell-level mechanic FEAR (DR FEAR, §10). `AuraInterruptFlags` = `TAKE_DAMAGE` | CHANGE_MAP | TELEPORTED, no proc flags `[DBC]`. So the cower is **broken by the first damage event of any kind**, including DoT ticks and fully absorbed hits, except damage from 20511 itself (time doc §6.5).
  - The victim is stunned (no move, cast or swing). Spells that rely on `ATTR5_ALLOW_WHILE_STUNNED` still fail, because that exception only accepts stun auras whose mechanic is STUN, FREEZE or HORROR, and this one's is FEAR (`[CODE] S:7172-7193`). Blink fails too: its STUN/ROOT immunity escape does not cover a FEAR-mechanic stun (§3.6). Immunity-granting breakers whose immunity covers FEAR take the separate `IMMUNITY_PURGES_EFFECT` path (`[CODE] S:7135-7152, 7212-7228`; §3.6, §6): the PvP trinket, Every Man for Himself, Berserker Rage and Will of the Forsaken.
  - Berserker Rage is usable during the cower and removes it. Its `IMMUNITY_PURGES_EFFECT` mechanic immunity covers FEAR, so `CheckCasterAuras` skips the cower (`[CODE] S:7135-7152, 7212-7228`). On apply, `RemoveAurasWithMechanic(FEAR|KNOCKOUT|SAPPED)` removes any aura whose spell-level or effect mechanic matches (`[CODE] SI:2556-2563, 1926-1935`, `U:5287-5302`; §6).
  - In a 1v1 the only secondary targets are pets (Water Elemental, Mirror Images): they are feared.
- 20511 is cast at 5246's launch on targets 5246 hit (`EffectTriggerSpell`, LAUNCH_TARGET, `[CODE] SE:808-812, 937-943`). It has DmgClass NONE and a family, so its own roll always hits (`[CODE] O:3803-3808`).

### 7.10 Rage and defensive cooldowns

- **Bloodrage 2687**: any stance, off-GCD, CD 60 s.
  - Cost **16 % of base health** (`ManaCostPercentage` 16, power HEALTH; `CalculatePct(CreateHealth, 16)`, `[CODE] SI:2856-2858`). The warrior's CreateHealth is the class-row BaseHP, 8121 at 80 (damage doc §9.2), so the cost is 1299 HP. The cast fails if HP ≤ cost (`[CODE] S:7447-7453`). Glyph of Bloodrage 58096: cost −100 % `[DBC]`. The health cost is not damage: it gives no rage and doesn't break CC.
  - e0 `ENERGIZE` +20 rage at once. 29131: `PERIODIC_ENERGIZE` +1 rage every 1000 ms for 10 s (first tick after 1 s, 10 ticks).
  - 29131 also has `INTERRUPT_REGEN`, which **stops the out-of-combat rage decay for 10 s** (`[CODE] P:1930-1936`). It does **not** start combat (no code path).
  - Improved Bloodrage 12301/12818: +25/50 % to both effects via `SPELLMOD_EFFECT1` (not in the build).
  - Dispel type Enrage, mechanic ENRAGED (see Enraged Regeneration below).
- **Berserker Rage 18499**: any stance, GCD, CD 30 s, 10 s.
  - While the aura is up, rage from damage **taken** is ×3 (`[CODE] U:15697-15700`). Rage from damage dealt is not affected.
  - Mechanic immunities FEAR, KNOCKOUT and SAPPED with `IMMUNITY_PURGES_EFFECT`: usable while feared, sapped or cowering, and removes those effects (§6).
  - Improved Berserker Rage 20500/20501: +10/+20 rage on use (`[SQL] spell_proc -20500` → 23690/23691; Fury, not reachable with Bladestorm).
  - Dispel Enrage, mechanic ENRAGED.
- **Recklessness 1719**: Z only, GCD, CD 300 s (category 132: Retaliation and Shield Wall get a 12 s lockout), 12 s.
  - e0 `SPELLMOD_CRITICAL_CHANCE` +100 for warrior mask [0x2E600444, 0x00404745]: MS, OP, Slam, Execute, HS, Cleave, Revenge, Heroic Throw, Whirlwind/Bladestorm hits, Victory Rush, Shattering Throw. Not Rend, Hamstring or Thunder Clap.
  - e1 damage taken +20 % (all schools).
  - e2 `MECHANIC_IMMUNITY` FEAR (no `IMMUNITY_PURGES_EFFECT`, so it doesn't remove an existing fear and can't be cast while feared).
  - 3 charges, consumed only by casts that actually used the crit mod (`[SQL] spell_proc 1719` AttributesMask 0x8 REQ_SPELLMOD).
  - Survives stance changes. Dispel Enrage, mechanic ENRAGED.
- **Retaliation 20230**: B only, GCD, CD 300 s (category 132), 12 s, 20 charges. It is a DUMMY aura with DBC proc flags `TAKEN_MELEE_AUTO_ATTACK | TAKEN_SPELL_MELEE_DMG_CLASS`, 100 % (default proc entry: DUMMY is a trigger aura, `[CODE] SM:1953, 2159-2215`).
  - Counterattack: 20240 (100 % weapon damage, MELEE two-roll, triggered, free).
  - Conditions (`[CODE] SWr:889-920`):
    - the attacker is in the warrior's front 180° and the warrior is **not stunned**;
    - the attack **hit or crit** (the default taken hit mask is NORMAL | CRIT, `[CODE] SM:923-938`), so misses, dodges and parries don't count;
    - triggered attacks don't count unless the triggering spell has `ATTR3_NOT_A_PROC` (`[CODE] SA:2246-2253`); white swings always count.
  - Each counterattack uses one charge. Survives stance changes.
- **Enraged Regeneration 55694**: any stance, 15 rage, GCD, CD 180 s, 10 s.
  - Requires `CasterAuraState 17` = `AURA_STATE_ENRAGE`. That state is set by any aura whose spell has Dispel type Enrage (`[CODE] SI:2033-2035`): Bloodrage 29131, Berserker Rage, **Recklessness**, Wrecking Crew 57522 (Arms 5/5), Death Wish, Fury Enrage `[DBC]`.
  - e0 `OBS_MOD_HEALTH` 3 % of max HP every 1000 ms (10 ticks = 30 %). Each tick is `CountPctFromMaxHealth(3) × (1 + strongest negative MOD_HEALING_PCT % + strongest positive + HOT_PCT terms + negative MOD_HEALING_DONE_PERCENT)` (`[CODE] SAE:6603-6644`). Mortal Strike / Wound Poison (−50 % and similar) cut it.
  - e1 `MECHANIC_IMMUNITY` ENRAGED with `IMMUNITY_PURGES_EFFECT`: casting it **removes every aura with mechanic ENRAGED** (Bloodrage's regen, Berserker Rage, Recklessness, Wrecking Crew). For 10 s it also blocks self-cast spells whose Mechanic is ENRAGED (`SPELL_FAILED_DAMAGE_IMMUNE`, `[CODE] S:6259-6266`): Berserker Rage, Recklessness, Bloodrage. Wrecking Crew procs are blocked by the immunity.

### 7.11 Bladestorm (46924)

- Any stance, 25 rage, GCD 1.5 s, CD 90 s, needs a main-hand weapon. 6 s aura with:
  - e0 `PERIODIC_TRIGGER_SPELL` 50622 every 1000 ms with `ATTR5_EXTRA_INITIAL_PERIOD`. The first whirlwind fires on the first update after the cast, then every 1 s: **7 hits at t ≈ 0, 1, …, 6 s** (time doc §6.4).
  - e1 `MECHANIC_IMMUNITY_MASK` 1733: snare/root/stun/fear/sleep/charm/sapped/horror/polymorph/disorient/freeze/turn and knockbacks, purged on apply (`[CODE] SI:2382-2405`; details §6). **Not** disarm, silence or damage.
  - e2 `ALLOW_ONLY_ABILITY`.
- **Each hit (50622):** `NORMALIZED_WEAPON_DMG` +0 → 100 % normalized main-hand weapon damage (2H: AP/14 × 3.3). Plus 44949 (off hand, only with an off-hand weapon). Up to 4 enemies within 8 yd of the caster, with the AzerothCore caster leeway: **10.66 yd while the caster's run speed > 4.97 yd/s** (time doc §6.8). Yellow two-roll per target, no facing requirement. `ATTR3_NOT_A_PROC`, so the hits proc Deep Wounds, Trauma, Sudden Death, Wrecking Crew…
- **Lockout:** `PLAYER_ALLOW_ONLY_ABILITY` makes every non-triggered cast fail with `SPELL_FAILED_SPELL_IN_PROGRESS`, except next-swing spells (`[CODE] SAE:3216-3235`, `S:5874-5875`). The server ignores the aura's class mask. So during Bladestorm the warrior **can queue Heroic Strike/Cleave and keeps auto-attacking** (no cast state is set), but can't use stances, Pummel, Intercept, Hamstring, potions or the **PvP trinket / racials** (item and racial casts are not triggered either).
- **Movement:** allowed at full speed. Snares are purged and immune (aura types `MOD_DECREASE_SPEED/ROOT/STUN/CONFUSE/FEAR`), so the warrior moves at 7.0 yd/s even if he was hamstrung or frozen. Charge/Intercept are blocked by the lockout.
- **Ending early:**
  - The player may cancel it (positive, no `NO_AURA_CANCEL`, `[CODE] SH:568-602`).
  - Disarm ends it at the next tick (§7.8).
  - If a tick's cast fails for any other reason (e.g. no weapon), the aura is ended (`[CODE] S:3638-3646`).

### 7.12 Spell Reflection (23920)

- B or D, **shield required** (`EquippedItemClass 4`, subclass mask 0x40 checked on the off-hand slot, `[CODE] P:12847-12863`). 15 rage, off-GCD, CD 10 s (`RecoveryTime`), 5 s, 1 charge. `REFLECT_SPELLS` 100 %. `[SQL] spell_proc 23920`: HitMask 0x800 (REFLECT), so only a real reflect spends the charge.
  - Unequipping the shield removes the aura (`RemoveItemDependentAurasAndCasts`, `[CODE] P:12903-12926`).
  - Improved Spell Reflection 59088/59089 (Prot): −2/−4 % chance to be hit by spells, party reflect; not in the build.
- **What can be reflected** (`m_canReflect`, `[CODE] S:720-722`): DmgClass MAGIC, not `ATTR0_IS_ABILITY`, not `ATTR1_NO_REFLECTION`, not `ATTR0_NO_IMMUNITIES`, not passive, and negative (or a dispel effect). Evaluated per target, so AoE spells qualify too if their flags allow.
  - **Reflectable** in these kits `[DBC]`: Frostbolt, Ice Lance, Fire Blast, Frostfire Bolt, Fireball, Deep Freeze, Polymorph, Counterspell, Spellsteal, Waterbolt, Mirror Image Frostbolt/Fire Blast.
  - **Not reflectable** (NO_REFLECTION): Frost Nova, Cone of Cold, Frostbite, Freeze, Arcane Torrent, all poisons. Rogue abilities and warrior abilities are not MAGIC.
- **Roll** (`[CODE] O:3743-3796`):
  - Order: immunity checks first. Then, if `canReflect`, `chance = Σ REFLECT_SPELLS + Σ REFLECT_SPELLS_SCHOOL(matching school)` and `roll_chance_i(chance)` → `SPELL_MISS_REFLECT`. Only after that comes the hit/resist roll, so **a spell that would have missed is still reflected**.
  - The roll happens when the target is added, i.e. at the mage's **cast completion / launch** (`[CODE] S:2460-2468`).
- **Reflected spell** (`[CODE] S:2491-2505, 2705-2744, 8660-8672`):
  - New target = the original caster. The caster's own roll against himself is always `SPELL_MISS_NONE` unless he is immune, e.g. Ice Block (`[CODE] O:3747-3775`). It can't be re-reflected.
  - Damage is computed at launch **against the caster** (his own taken modifiers, armor/resist, resilience).
  - Hit time = **1.5 × the original flight time** (instants: immediately).
  - DR: the caster's own DR is read and incremented (the `SPELL_FLAG_REFLECTED` clause bypasses the `target != caster` exemption, `[CODE] S:3196-3216`). The PvP duration cap applies. Example: a reflected Polymorph polymorphs the mage for min(50 s, 10 s) × DR.
  - The aura's caster is still the mage. Procs evaluate with the mage as both actor and victim `[INFER]`.
- **Charge consumption is delayed** (`[CODE] S:2502, 8566-8572`): `ReflectEvent` is queued on the mage's event clock at the original flight time. Only when it fires does it raise the `TAKEN_SPELL_MAGIC_DMG_CLASS_NEG` + REFLECT proc that spends the charge and removes the aura. Until then the aura stays: **every reflectable spell launched in that window is also reflected** (e.g. Ice Lance cast while a reflected Frostbolt is still flying). After the roll, the aura expiring doesn't undo the reflect.
- Off-GCD and instant, so it can be cast in reaction to a Polymorph/Frostbolt cast bar, provided a shield is already equipped (§7.13).

### 7.13 Weapon swap in combat (2H ↔ 1H + shield)

- **Allowed in combat:** items whose `CanChangeEquipStateInCombat()` is true, i.e. class WEAPON or PROJECTILE, or inventory type SHIELD, HOLDABLE or RELIC (`[CODE] Entities/Item/ItemTemplate.h:705-723`, `PS:1910-1921, 2087-2098`). Other gear fails with `EQUIP_ERR_NOT_IN_COMBAT`. **An Arms warrior can swap to a 1H + shield in combat.**
- **Blocked** (`[CODE] PS:1902-1933, 1944-1946, 2100-2102`):
  - while stunned (`EQUIP_ERR_YOU_ARE_STUNNED`);
  - while a non-melee spell is being cast or channeled (`IsNonMeleeSpellCast(false)`);
  - on a disarmed slot;
  - a **second weapon** change in combat while `m_weaponChangeTimer ≠ 0` and ≠ 1500 (`EQUIP_ERR_CANT_DO_RIGHT_NOW`), i.e. for 1.5 s after a weapon swap. Several items changed in the same tick pass this check (equipment sets).
  - Fear, polymorph, root and silence are **not** checked: swapping is allowed under them.
- **Cost** (`[CODE] PS:2861-2878`, `PU:264-270`):
  - Equipping an item of class **WEAPON** (or a relic) in combat while `m_weaponChangeTimer == 0` sets the timer to 6119's `StartRecoveryTime` (**1500 ms**; rogues use 6123, 1000 ms `[DBC]`).
  - It also calls `AddGlobalCooldown(6119, 1500)` on GCD category **133**. That **overwrites** the current GCD bucket with a fresh 1.5 s (`[CODE] Entities/Unit/CharmInfo.cpp:419-422`), so a swap mid-GCD restarts the GCD.
  - A shield alone (class ARMOR) triggers neither.
  - Off-GCD abilities (Spell Reflection, Shield Bash, Pummel, stances, Bloodrage, Shield Wall, Heroic Strike, Charge, Intercept) remain usable right after a swap.
- **Swing timer:** not reset by an equip. `_ApplyWeaponDamage` only rewrites weapon damage and `UNIT_FIELD_BASEATTACKTIME` (`SetAttackTime`, `[CODE] P:7088-7183`, `U.h:928`); no equip path calls `resetAttackTimer` (grep). The running timer continues; the swing after it uses the new weapon's speed.
- **Side effects of the swap:**
  - Item-dependent passives are re-evaluated (`[CODE] P:7276-7312, 12903-12933`): 2H Weapon Spec off with a 1H, Poleaxe Spec off unless the 1H is an axe.
  - A queued Heroic Strike is cancelled when the old weapon leaves (it needs a weapon at that moment).
  - Spell Reflection, Shield Wall and Shield Bash need the shield; Spell Reflection is removed when the shield is unequipped.
  - Block chance and shield armor exist only with the shield (damage doc §1.3, §9.7).
- **Packets:** equipping a 1H into the main hand replaces the 2H; the shield then goes into the off hand. Equipping a 2H auto-unequips the off hand into the bags (`AutoUnequipOffhandIfNeed`, `[CODE] Handlers/ItemHandler.cpp:205-209`, `P:12756-12776`). An equipment set (`CMSG_EQUIPMENT_SET_USE`) swaps main hand, off hand and ranged in one packet while in combat; other slots are skipped (`[CODE] Handlers/CharacterHandler.cpp:1854, 1874-1876`). **2H → 1H+shield and back are therefore one action each; each costs one 1.5 s GCD and a 1.5 s weapon-swap lock.**
- Minimal reflect cycle from a 2H in Battle stance: equipment set (1H+shield) → Spell Reflection (same tick allowed) → ≥ 1.5 s later swap back to the 2H (another 1.5 s GCD). The GCD spells lost are those that would have been cast in the two GCD windows.

### 7.14 AoE abilities and shouts

- **Whirlwind 1680** (Z): 25 rage, CD 10 s, GCD. Main hand 100 % normalized weapon. e1 triggers 44949 (off hand, `REQUIRES_OFF_HAND_WEAPON`), which fails its item check for a 2H user (no off-hand hit). Up to 4 targets within 8 yd (+ caster leeway).
- **Thunder Clap 47502** (B, D): 20 rage, CD 6 s, GCD, 8 yd (+ leeway). 300 + 0.12 AP physical (armor applies). Attack speed −10 % for 30 s (`MOD_MELEE_HASTE` −10, mechanic SLOW_ATTACK; in spell group 1059 "attack speed debuffs" EXCLUSIVE_SAME_EFFECT with Frost/Ice Armor chill, `[SQL]`).
  - DmgClass **RANGED**: it can only miss/resist/deflect, never be dodged or parried (`[CODE] U:3350-3401`).
  - PreventionType SILENCE.
  - Improved Thunder Clap 12287/12665/12666: −1/−2/−4 rage, +10/20/30 % damage, slow −4/−7/−10 % extra (r3: +100 % on effect 2) `[DBC]`; Prot, not in the build.
- **Piercing Howl 12323** (Fury talent, in the Arms build): 10 rage, GCD, −50 % speed 6 s on enemies within 10 yd (+ leeway). DmgClass MAGIC: rolls the spell hit, and **can miss** with < 4 % spell hit. Mechanic SNARE (no DR). Satisfies the HS daze bonus ([1] 0x20).
- **Shouts:**
  - Battle Shout 47436: +550 AP (`MOD_ATTACK_POWER` and `MOD_RANGED_ATTACK_POWER`), 2 min.
  - Commanding Shout 47440: +2255 max HP, 2 min.
  - Demoralizing Shout 47437: −411 melee AP on enemies within 10 yd, 30 s; MAGIC hit roll.
  - All cost 10 rage and trigger the GCD. Booming Voice 12321/12835 (in the build, 2/2): +50 % duration and radius (`SPELLMOD_DURATION` and `SPELLMOD_RADIUS`, mask BS | Demo | CS) → 3 min / 45 yd and 45 s / 15 yd. Commanding Presence (+5 %/rank AP for Battle Shout, Commanding Shout HP) is not in the build.
  - **Battle Shout and Commanding Shout stack** (separate spell groups 1003 and 1091, `[SQL] spell_group`). Demoralizing Shout is in group 1062 "AP debuffs" (EXCLUSIVE_HIGHEST).
  - In a duel these are pre-fight buffs: the sim can bake Battle Shout (and optionally Commanding Shout) into the stat sheet. Recasting them mid-fight costs a GCD and rage.

### 7.15 Heroic Throw and Shattering Throw

- **Heroic Throw 57755**: any stance, **0 rage**, CD 60 s, GCD, range 0-30 yd (start `d < 33`), projectile 50 yd/s (flight = `max(5, d - 1.5)/50` s, time doc §3.8). Damage `12 + 0.5 × AP` (`[SQL] spell_bonus_data 57755`), physical (armor applies).
  - DmgClass MELEE + **NAD**: only the miss roll. No interrupt (needs Gag Order, Prot: 3 s silence 18498).
  - `InterruptFlags 0x8` and instant, so `IsAutoActionResetSpell` → **resets the main-hand and ranged swing timers** (`[CODE] S:4158-4176, 8418-8432`).
- **Shattering Throw 64382**: B only, 25 rage, CD 300 s, GCD 1.5 s. **Cast 1.5 s** (MELEE, not hasted). Range 0-30 yd (start `d < 33`, completion `d < 36`), projectile 50 yd/s.
  - Damage `12 + 0.5 × AP` (`[SQL] spell_bonus_data 64382`). Armor −20 % for 10 s (`MOD_RESISTANCE_PCT` −20, armor). `NO_ATTACK_DODGE | NO_ATTACK_PARRY` (can still miss).
  - `InterruptFlags 0x9` = MOVEMENT | INTERRUPT, no PUSH_BACK: damage doesn't delay it, moving cancels it. Swings pause during the cast; the swing timer **resets at completion**.
  - PreventionType **NONE**: silence and pacify can't stop it, and it can't be kicked.
  - SIC strips `IS_ABILITY`, `NOT_SHAPESHIFTED`, `DO_NOT_SHEATH` and adds `ALLOW_ITEM_SPELL_IN_PVP` (`[CODE] SIC:5098-5103`).
  - On cast, `spell_linked_spell` 64382 → 64380 (`[SQL]`). 64380 has `ALWAYS_HIT`, `NO_IMMUNITIES` and `NO_SCHOOL_IMMUNITIES`; its SCRIPT_EFFECT removes auras with mechanic IMMUNE_SHIELD (`[CODE] SWr:604-622`; what that covers: §6).
  - Starting the cast cancels a queued Heroic Strike (cast time > 0).

### 7.16 Swing-timer effects of warrior actions (summary)

| Action | Effect on the white swing timer |
|---|---|
| Instant abilities with `InterruptFlags 0` (MS, OP, Rend, Hamstring, Execute, Charge, Intercept, Pummel, Shield Bash, Disarm, shouts, IS, TC, WW, Bladestorm, stances, cooldowns) | none `[DBC]` (verified for the current sim) |
| Heroic Throw | full reset at cast (instant, INTERRUPT flag) |
| Shattering Throw | swings blocked during the 1.5 s cast, timer keeps running; full reset at completion |
| Slam | timers frozen during the cast; no reset |
| Heroic Strike / Cleave | consume the main-hand swing; normal reset after it |
| Weapon swap | none (base attack time changes, running timer kept) |
| Disarm on the warrior | base attack time → 2000 ms × haste for the next reset; running timer kept |
| Charge arrival | starts auto-attack; an idle timer (0) swings on the next tick (time doc §5.4) |

---

## 8. Mage systems

Spell data not repeated here is in `mage_spells.json` and `mage.md`. Absorbs (Ice Barrier, Mana Shield, Frost Ward, Shattered Barrier) are in §5.

### 8.1 Polymorph, Counterspell, Ice Block

- **Polymorph:** §3.7. Its regeneration (MaxHP/3 every 2 s) is the reason not to Polymorph a low-HP opponent for long.
- **Counterspell + Improved Counterspell:** §4.3 and §4.4.
- **Ice Block + Hypothermia:** §6.2.

### 8.2 Cold Snap 11958 `[CODE] SMg:484-518` + `[DBC]`

- Instant, **off GCD** (StartRecoveryTime 0), 8 min (Cold as Ice −20 % → 6:24, `mage.md` §3), no cost, PreventionType SILENCE.
- It clears the cooldown of every spell in the mage's spell map with family MAGE, a Frost school bit and `max(RecoveryTime, CategoryRecoveryTime) > 0` (SI:2824-2827), except itself.
- In this kit `[DBC]` that is:
  - Frost Nova (cat 35, 25 s);
  - Cone of Cold (cat 50, 10 s);
  - Ice Barrier (cat 471, 30 s);
  - Frost Ward (cat 56, 30 s);
  - Ice Block (cat 37, 300 s), but Hypothermia still blocks a recast;
  - Icy Veins (180 s);
  - Deep Freeze (cat 1221, 30 s);
  - Summon Water Elemental (180 s).
- Not reset: Fire Blast, Blink, Counterspell, Evocation, Invisibility, Mirror Image (fire or arcane), interrupt lockouts on non-frost schools, and the pet's Freeze.
- **Cold Snap does not get the mage out of a Frost lockout.** Cold Snap is itself Frost with PreventionType SILENCE, so a Frost interrupt locks it too (unless its own 8 min cooldown is already longer). And it would only clear the lockout entries of the spells it resets. Spells without their own cooldown (Frostbolt, Ice Lance, Frostfire Bolt, Ice Armor) are skipped by the `GetRecoveryTime() > 0` test.

### 8.3 Deep Freeze 44572 `[DBC]` + `[CODE] SMg:1619-1635`

- 5 s MOD_STUN (effect mechanic STUN, DR CONTROLLED_STUN, never breaks), 30 s (cat 1221), 30 yd, 9 % base mana.
- `TargetAuraState` FROZEN (4), satisfied by Fingers of Frost (`mechanics_classes.md` §2.12).
- The damage spell 71757 is cast only through 71761, whose proc check requires a **creature** target with stun template immunity. **Against players it never deals damage**, even against a stun-immune player (Bladestorm), where it simply misses as IMMUNE.

### 8.4 Icy Veins 12472 `[DBC]`

- Instant, off GCD, 3 % base mana, 3 min (Ice Floes → 2:24), 20 s.
- e0 MOD_CASTING_SPEED_NOT_STACK +20 %, so `UNIT_MOD_CAST_SPEED *= 1/1.2`: cast times, hasted GCD and periodic haste where applicable.
- e1 ADD_PCT_MODIFIER +100 % on SPELLMOD_NOT_LOSE_CASTING_TIME (op 9) for its class mask, so the pushback reduction reaches 100 % and **no pushback** (the push counter still increments, `mechanics_time_move_auras.md` §3.4).
- Glyph of Icy Veins removes snares and cast-slows when cast (`mechanics_classes.md` §2.14).

### 8.5 Cone of Cold 42931 `[DBC]` + `[CODE] S:1272-1310, S:9516-9535`

- Instant, 1.5 s GCD, 25 % base mana, 10 s (cat 50; Ice Floes → 8 s).
- Targets `UNIT_CONE_ENEMY_104` and there is no `spell_cone` row (checked after the 2026-06 table reload), so the **arc is 104° in total (±52° of facing)**.
- Radius 10 yd **+ 2.66 leeway whenever the mage's run speed is > 4.97** (`GetLeewayBonusRadius` quirk), so 12.66 yd unslowed. A target within the boundary radius (≈2 yd) is hit regardless of angle.
- Effects: −50 % snare 8 s (SNARE effect mechanic), damage 707–773 + `int(2.9 × (80 − 79)) = 2` → 709–775, + SP × `spell_bonus_data` 0.2036 (`mechanics_classes.md` §4), and a MOD_HEALING_PCT 0 slot (talents fill it).

### 8.6 Fire Blast 42873 `[DBC]`

- Instant, 1.5 s GCD, 21 % base mana, **8 s** (cat 19), **20 yd**, facing required, Fire school.
- Damage 925–1095 (SpellLevel 80, so no per-level part) + 0.4286 × SP (`spell_bonus_data`).
- Usable during a Frost lockout. Locked by a Fire lockout (e.g. after an interrupted Frostfire Bolt or Fireball).

### 8.7 Evocation 12051 `[DBC]` + `[CODE] SAE:6793-6820`

- Self channel of 8 s: 1.5 s GCD, 4 min, no cost.
- Cannot start while moving (InterruptFlags 0x01). ChannelInterruptFlags 0x7C0C: movement or casting ends it, kickable (Arcane lockout), pushback.
- Ticks every 2000 ms: **4 ticks**, each `+uint32(15 × MaxMana / 100)` mana (OBS_MOD_POWER). Glyph of Evocation adds 15 % max HP per tick on effect 1 (`mage.md` §4).
- Not hasted (no `ATTR5_SPELL_HASTE_AFFECTS_PERIODIC`).
- Each pushback removes 25 % of 8 s = 2 s of remaining channel (max 2): one tick lost per hit.
- The cooldown starts at channel start.

### 8.8 Invisibility 66 → 32612 (3.3.5a behaviour) `[DBC]` + `[CODE] SA:1663-1667, SE:4203-4261, S:2670-2679`

**66 "Fading":**
- Instant, 1.5 s GCD, 16 % base mana, 3 min (cat 1162), 3 s aura with PERIODIC_TRIGGER_SPELL 35009 (threat reduction) every 1 s.
- The fade is cancelled by CAST, TALK, MELEE_ATTACK, MOUNT and CHANGE_MAP. **Damage does not cancel the fade.** The mage is fully visible and targetable during the 3 s.
- `CasterAuraStateNot` 12 (Faerie Fire).

**On fade expiry** (removeMode EXPIRE only), the mage casts **32612** on itself and `CombatStop()`. 32612 lasts 20 s:
- MOD_INVISIBILITY, value 339 + 1 + `int(5 × (80 − 68))` = 400;
- MOD_INVISIBILITY_DETECT 1000;
- **SANCTUARY**.

**SANCTUARY** (SE:4203-4261):
- `CombatStop(false, false)` for a player outside dungeons, which drops PvP combat.
- Every unfriendly unit currently casting a unit-targeted spell at the mage is interrupted (no lockout).
- It stamps `m_lastSanctuaryTime`. Afterwards (S:2670-2679), hostile **projectiles already in flight that were launched at or before that moment are dropped silently**, and hostile non-delayed spells landing within 400 ms after it are dropped.

**32612 is removed by** HITBYSPELL, TAKE_DAMAGE (any damage including **DoT ticks** and absorbed hits), CAST, TALK, USE, MELEE_ATTACK and SPELL_ATTACK. A mage with Rend, Deep Wounds or poison on it becomes visible again at the next tick.

What the opponent can see or target while the mage is invisible is the detection rule in §1.

### 8.9 Spellsteal 30449 `[CODE] SE:5885-5991, U:5033-5100` + `[DBC]`

- Steals 1 random aura (uniform over candidates) from the target that is positive, not passive, Dispel **Magic**, and not `ATTR4_CANNOT_BE_STOLEN`. The dispel-chance roll applies (`CalcDispelChance`).
- The stolen copy lasts `min(2 min, remaining)` (U:5065).
- **A warrior or rogue in these kits has nothing to steal**. No warrior or rogue buff has Dispel Magic: Battle/Commanding Shout, Retaliation, Bladestorm, Spell Reflection, Enraged Regeneration, Shield Wall, Sweeping Strikes, Blood Fury, Sprint, Evasion, Cloak, Shadow Dance, Cold Blood, Shadowstep, Slice and Dice, Master of Subtlety, Cheat Death, Tricks of the Trade are Dispel None. Berserker Rage, Recklessness and Bloodrage are Dispel ENRAGE. Vanish's stealth is Dispel Stealth; Envenom's buff is Dispel Poison.
- Only relevant in a mage mirror: Ice Barrier, Mana Shield, Frost Ward, Icy Veins, Fireball!, Fingers of Frost 44544, Presence of Mind and Focus Magic are Dispel Magic.

### 8.10 Pets: what a simplified sim needs `[DBC]` + `[SQL]` + `[CODE] scripts/Pet/pet_mage.cpp:59-247`

**Water Elemental:**
- Cast: 31687 (instant, 1.5 s GCD, 16 % base mana, 3 min; Cold as Ice → 2:24) → 70907, which lasts **45 s** (70908 permanent with Glyph of Eternal Water).
- Creature 510. `[SQL] pet_levelstats 510/80`: HP 7561, mana 2908, armor 7782, Str 203, Agi 159, Sta 118, Int 369, Spi 240.
- Plus owner scaling: 30 % Sta and Int, 33 % frost SP, 35 % armor, 40 % resistances (`mechanics_classes.md` §2.14).
- `[SQL] creature_template_spell 510`: Waterbolt 31707, Freeze 33395.

| Pet spell | Values `[DBC]` |
|---|---|
| Waterbolt 31707 | 2.5 s cast, 45 yd, projectile 16 yd/s, 1 % mana, Frost; 256–328 + `int(11.5 × (80 − 50)) = 345` → 601–673, + 0.833 × pet SP |
| Freeze 33395 | **25 s** cooldown, off GCD, 25 % mana, ground-targeted (45 yd), 8 yd radius; damage 74–86 + `2 × 30 = 60`, + 0.029 × pet SP; MOD_ROOT 8 s (effect mechanic ROOT, 2652 damage cap) |

- Freeze shares DR CONTROLLED_ROOT and the exclusive spell group 1097 with Frost Nova (`mechanics_classes.md` §2.14). The pet's Freeze cooldown is independent of the mage's Frost Nova (category cooldowns are per caster).
- Sim proposal: a second, AI-driven unit that casts Waterbolt at the mage's target whenever it is not casting; Freeze as a mage-issued pet action.

**Mirror Image 55342:**
- Instant, 1.5 s GCD, 10 % base mana, 3 min, 30 s. The mage's threat is dropped (MOD_TOTAL_THREAT).
- **3 images** (4 with the glyph), creature 31216. They copy the mage's visible auras, wait 1.2 s, then attack the mage's selected unit if they can see it. They die at 29.5 s.
- They cast Frostbolt 59638 back to back: 3 s cast, 40 yd, 24 yd/s, 163–169 + 0.3 SP, −50 % snare 4 s.
- They cast Fire Blast 59637 every 6.5 s: 88–98 + 0.15 SP, 20 yd.
- They never start a cast on a target under a TAKE_DAMAGE-breakable CC, and they cancel a Frostbolt in progress if the target becomes polymorphed.
- Images are valid explicit targets (e.g. for Intimidating Shout, §3.7).
- Sim proposal: model them as 3 untargetable damage sources with their own cast timers, or skip them (low value in 1v1).

---

## 9. Rogue engine-level systems

### 9.1 Energy

- **Maximum:** `GetCreatePowers(ENERGY) = 100` `[CODE] U:12122-12147`, plus Σ `MOD_INCREASE_ENERGY` (35). Vigor 14983 adds +10 `[DBC]`.
- **At spawn:** full energy. `InitStatsForLevel` sets it `[CODE] P:2762-2766`; during the arena/BG preparation phase `ResetAllPowers` runs every 5 s (full HP, mana and energy, rage 0) `P:2076-2092`, `BG:487-492`.
- **Rate** `[CODE] SS:973-981`:

  ```text
  energyPerSec = 10 * Π(1 + MOD_POWER_REGEN_PERCENT(misc 3)/100) + Σ MOD_POWER_REGEN(misc 3) / 5000
  ```

  The `/5000` is an AzerothCore quirk ("per 5 s" treated as per 5000 s). No rogue spell uses aura 85 for energy `[DBC scan]`.
  - Vitality 31122 / 31123 / 61329: +8 / 16 / 25%.
  - Adrenaline Rush 13750: +100%. Overkill 58427: +30%.
  - The multipliers multiply each other.
  - Haste rating has no effect: there is no code path.
- **Application** `[CODE] PU:316-320 → P:1801-1809 → P:1939-1948, 1991-2018`. It runs every player update, so energy regenerates continuously, not in 2 s ticks:

  ```text
  add = energyPerSec * dt_ms/1000 * Rate.Energy(1.0) + fraction
  energy += int(add); fraction = add - int(add)
  at max: energy = max, fraction = 0, and no accumulation while at max (P:1983-1987)
  ```

  Regeneration ignores combat state and continues while stunned, feared or stealthed.

### 9.2 Cost and refunds (energy, rage)

- **When:** at execution `[CODE] S:5496-5548`.
- **On a failed result:** if the explicit target's result is not NONE, BLOCK, ABSORB or REFLECT (that is, miss, dodge, parry, immune, resist, evade or deflect), the cost charged is `irand(0, cost/4)`, using integer division and applied after `SPELLMOD_SPELL_COST_REFUND_ON_FAIL`. That is a 75–100% refund. Example: a dodged 40-energy ability costs 0–10.
- Combo points are kept in the same case (§9.3).

### 9.3 Combo points

**Storage** `[CODE] U.h:1022-1028, U:12847-12888`. Combo points are stored on the rogue: `m_comboTarget` and `m_comboPoints` ∈ [0, 5].
- `AddComboPoints(t, n)`: if `t` is not the current combo target, the old target's points are lost and the count becomes `n`. Otherwise the count is clamped to [0, 5].
- `GetComboPoints(who)` returns 0 for any other target.
- There is **no time decay** in AzerothCore.
- Points are cleared by:
  - a finisher;
  - the death of the target holding them (`U:11131-11133`);
  - the rogue's own death (`P:1090-1097`);
  - the end of the duel (`P:6721-6739`).

**Gains:**
- **`SPELL_EFFECT_ADD_COMBO_POINTS` (80)** runs only in `HIT_TARGET` mode `[CODE] SE:4263-4276`, so a miss or dodge gives no points. The points are summed per spell in `AddComboPointGain` (`S.h:545-556`) and **added in the finish phase**, after the spell hit (`S:4406-4416`).
- **Hard-coded:** Hemorrhage +1, because the DBC row has no CP effect `[CODE] SE:3597-3605`.
- **Seal Fate** (`spell_proc −14186`): HIT phase, HitMask CRIT, internal cooldown 500 ms, `TRIGGERED_CAN_PROC`. Chance 20% per rank; rank 5 (14195) is 100%. On a crit with a CP-building ability (family mask0 0x4200000E, mask1 0x2) it casts 14189 (+1).
- **Ruthlessness** (`spell_proc −14156`): **FINISH** phase of a finisher (mask0 0x3E0000, mask1 0x9). Chance 20/40/60% (rank 3 = 14161). It casts 14157 (+1). Because it runs after the finisher cleared the points, the rogue ends with 1.
- **Honor Among Thieves** (51698 / 51700 / 51701): `spell_proc` FINISH phase, HitMask CRIT, chance 33/66/100, internal cooldown 1000 ms, plus a 1 s marker aura 51699 that also blocks a re-proc (`SRo:967-974`).
  - The aura is a party area aura, which **includes its owner** `[CODE] SA:2928-2935`.
  - So in a 1v1 the rogue's **own** crits with abilities and spells, including poisons (`ATTR3_CAN_PROC_FROM_PROCS`), give +1 CP (51699) on the rogue's selected target (`S:787-806`).
  - White crits do not count: DBC ProcFlags 0x55510 has no DONE_MELEE_AUTO_ATTACK.
  - DoT crits do not count: DoT procs are HIT phase, and phase is checked for DONE_PERIODIC (`SM.h:184`).
- **Premeditation** 14183 `[DBC]`: +2 CP, plus a RETAIN_COMBO_POINTS(2) aura for 20 s; cooldown 20 s.
  - If the aura expires by time, the 2 points are subtracted again (`SAE:5152-5166`).
  - Any other CP gain removes the retain aura without losing points (`S:4409-4415`).

**Spending:**
- **Finisher** means `ATTR1_FINISHING_MOVE_DAMAGE` or `FINISHING_MOVE_DURATION` `[CODE] SI:1311-1314`. `CheckCast` needs at least 1 CP on the explicit target (`S:7057-7074`).
- **Points are read live** while the finisher resolves:
  - `CalcValue` adds `PointsPerComboPoint × CP` (`SI:455-459`).
  - When `max ≠ min`, the aura duration is `min + int((max−min) × CP / 5)` (`O:3376-3393`). Examples:
    - Kidney Shot 8643: 1000/6000 → 1 + CP s.
    - Rupture 48672: 6000/16000 → 6 + 2×CP s, with tick value 127 + 18×CP before the script.
    - Slice and Dice: 6000/21000 → 6 + 3×CP s.
  - The chance of `ADD_TARGET_TRIGGER` effects is recomputed with CP at cast (`S:9178-9203`). Relentless Strikes 14179…58425 is 4% × rank per CP; at rank 5 it is 20% × CP for 25 energy (14181).
  - Extra code: Eviscerate adds `int(AP × CP × 0.07)` (`SE:564-579`); Envenom is described in §9.5.
- **Consumed** in the finish phase (`S:4401-4404`), but **kept** if the explicit target's result was not NONE (miss, dodge, parry, immune, …) (`S:2761-2769`). An item cast or `TRIGGERED_IGNORE_COMBO_POINTS` skips the requirement (`S:3632-3633`).
- **Order inside one finisher:** effects use the points → finish phase clears them → the spell's own gain is added → FINISH procs (Ruthlessness, HaT).

### 9.4 Dual wield

**Swing timers** `[CODE] U:592-631` (decrement), `PU:159-231` (swing loop):
- The two hands have independent timers.
- When one hand swings, the other hand's timer is raised to at least 200 ms (`ATTACK_DISPLAY_DELAY`, `U.h:641`; `PU:196-200, 219-222`). So the first off-hand swing comes 200 ms after the first main-hand swing.
- Quirk: if the off-hand is ready but facing is bad, AzerothCore resets the **main-hand** timer to 100 ms, not the off-hand one (`PU:215-216`).

**Haste:** each hand has its own `m_modAttackSpeedPct`. MOD_MELEE_HASTE (138) and aura 192 affect both hands; MOD_ATTACKSPEED (9) affects the main hand only (`mechanics_damage_stats.md` §11).

**White miss** `[CODE] U:14876-14924, U:3576-3589`:

```text
miss = 5 (+ victim defense part) + (19 if a usable off-hand weapon is equipped and no next-swing spell is queued) - hit%
miss = clamp(miss, 0, 60)
```

- The +19 applies to white swings of **both** hands (`spellId == 0`, `U:14887-14891`).
- Yellow attacks never get it.

**Off-hand damage** `[CODE] U:400, U:11743-11779`:

```text
UNIT_MOD_DAMAGE_OFFHAND TOTAL_PCT = 0.5 * Π(1 + MOD_DAMAGE_PERCENT_DONE(phys)) * Π(1 + MOD_OFFHAND_DAMAGE_PCT)
```

- It multiplies the whole `(weapon + AP/14 × speed)` term (`SS:544-623`).
- Dual Wield Specialization 13715 / 13848 / 13849 / 13851 / 13852 is MOD_OFFHAND_DAMAGE_PCT +10…+50 `[DBC]`, giving an off-hand factor of 0.55…0.75.

**Per-hand values:** crit uses `PLAYER_OFFHAND_CRIT_PERCENTAGE` (`U:8909-8936`); expertise uses `UpdateExpertise(BASE/OFF)` (`SAE:4409-4421`); the unhasted speed feeds PPM; parry haste on the victim is per hand.

**Which hand an ability uses** `[CODE] S:628-647`: DmgClass MELEE with `ATTR3_REQUIRES_OFF_HAND_WEAPON` uses OFF_ATTACK; everything else uses BASE_ATTACK.
- Sinister Strike, Backstab, Hemorrhage, Ambush, Ghostly Strike, Eviscerate and Envenom use the main hand.
- Shiv 5938 uses the off-hand `[DBC]`.

**Disarm:** the main hand needs `!UNIT_FLAG_DISARMED`; the off-hand needs `!UNIT_FLAG2_DISARM_OFFHAND` (`U.h:1000-1008`). A disarmed hand neither swings nor procs its enchants (`P:7423-7424`).

### 9.5 Poisons (weapon-enchant procs), Deadly Poison, Envenom

**When the roll happens** `[CODE] P:7416-7592`:
- **White hit:** after `DealMeleeDamage` (`U:2133-2137`).
- **Melee/ranged abilities** without `ATTR0_CANCELS_AUTO_ATTACK_COMBAT` or `ATTR4_SUPPRESS_WEAPON_PROCS`: after the damage (`S:2969-2971`). Non-damaging abilities that hit (for example Cheap Shot) roll too (`S:2990-2994`).
- Only the weapon in the slot of the attack type rolls (`P:7433-7455`).

**Requirement:** `procVictim & TAKEN_DAMAGE` (`P:7528-7534`). It is set when damage was > 0 **before** absorbs (`U:1973-1975`, `S:2954`, `S:2994`). So there is no poison on a miss, dodge, parry or full block, but there **is** one on an absorbed hit.

**Chance** `[CODE] P:7556-7571`:

```text
chance = SpellItemEnchantment.amount                              # [DBC]
if spell_enchant_proc_data row: chance = PPM row ? unhastedWeaponSpeed_ms * PPM' / 600 : customChance   # U:10249-10261, U.h:917-921
       where PPM' = PPM after SPELLMOD_PROC_PER_MINUTE
chance = ApplySpellMod(SPELLMOD_CHANCE_OF_SUCCESS, chance)       # flat/pct talent mods on the poison spell
Shiv (5938 being cast) -> 100 % for the temporary-enchant slot
```

- The weapon speed used is the **unhasted** speed, so haste gives more procs per minute only through more swings.
- **Delivery:** the poison spell is cast triggered, with the item, on the target.
  - It rolls its own hit as a **MAGIC** spell: spell hit table and nature resistance. Binary poisons also get the resistance-based full-resist chance (`O:3654-3655`); non-binary ones get partial resists (§5.2).
  - It crits with **spell** crit ×1.5 (`U:8880-8907`).
  - Note: a Frost mage with Magic Absorption has Nature resistance.

| Coating spell | Enchant | Applied spell | Chance | Effect (max rank) |
|---|---|---|---|---|
| Instant Poison IX 57968 | 3769 | 57965 | **PPM 8.53** `[SQL]` | 300–400 Nature + 0.10 AP `[SQL spell_bonus_data]`; not binary |
| Deadly Poison IX 57973 | 3771 | 57970 | **30%** (enchant amount; no SQL row) | 74 every 3 s for 12 s **per stack**, up to 5 stacks, + 0.03 AP per tick per stack `[SQL]`; not binary |
| Wound Poison VII 57978 | 3773 | 57975 | **PPM 21.43** | 231 Nature + 0.04 AP; healing −50% for 15 s. Binary. `spell_group` 1061 is EXCLUSIVE_HIGHEST with Mortal Strike, so only the strongest healing debuff applies |
| Crippling Poison 3408 | 22 | 3409 | 50% | −70% run speed for 12 s, mechanic SNARE; only the strongest slow applies |
| Mind-numbing Poison 5761 | 35 | 5760 | 50% | HASTE_SPELLS −30, so +30% cast time, for 10 s; `spell_group` 1096 EXCLUSIVE_HIGHEST |
| Anesthetic Poison II 57982 | 3774 | 57981 | 50% | 218–280 Nature, and dispels 1 Enrage effect |

Poison chance modifiers `[DBC]`:
- **Improved Poisons** 14113–14117: CHANCE_OF_SUCCESS +4…+20 (flat) on Deadly Poison (mask0 0x10000); PROC_PER_MINUTE +10…+50% on Instant Poison (mask0 0x2000).
- **Envenom buff:** +75% Instant Poison PPM and +15 Deadly Poison chance, for `1000 + 1000 × CP` ms.

PPM example: Instant Poison on a 1.8 s weapon gives `1800 × 8.53 / 600 = 25.6%` per hit.

**Deadly Poison stacking:**
- Each application adds one stack (max 5), refreshes the duration, and re-snapshots the amount (`SA:1030-1092`).
- Applications from either weapon go to the **same** aura, because the cast item is ignored for non-passive auras without `CU_ENCHANT_PROC` (`U:4400-4404`). Only Enchanting-profession procs get that attribute (`SM:3366-3392`).
- Per tick: `(74 + 0.03 × AP) × done mods × stacks` (`SAE:452-582`; ×stacks at `SAE:580`).
- **Five-stack rule** (script `spell_rog_deadly_poison` `[CODE] SRo:217-303`): if the rogue's Deadly Poison already had 5 stacks **before** this application, then after the hit the rogue casts, with no chance roll, every rogue poison enchant (rogue family, Dispel Poison, not Deadly Poison) on the **other** weapon.

**Envenom 57993** `[CODE] SE:516-563`:

```text
doses  = min(rogue's Deadly Poison stacks on target, CP)
remove `doses` stacks         # Master Poisoner's "don't consume" chance reads EFFECT_2 of 58410, which does not exist [DBC] -> never saves
damage = 216 * doses + int32(0.09 * AP * CP)    # 216 = BasePoints 215 + DieSides 1; the tooltip shows 215
no Deadly Poison on the target -> 216 flat, no AP part
```

Other Envenom data `[DBC]`:
- DmgClass MELEE, Nature school: melee hit table, ×2 crit, no armor. `ATTR4_NO_CAST_LOG` and the binary flag mean no partial resist.
- The self buff (EFFECT_1/2) lasts 1 + CP s.

### 9.6 Not engine-level

Combat Potency, Riposte and similar talents are ordinary procs or spells. They belong in the separate rogue spell research (`rogue.md` / `rogue_spells.json`).

---

## 10. Diminishing returns

This section completes `mechanics_time_move_auras.md` §7, which already covers the levels (1.0 / 0.5 / 0.25 / immune), the 15 s reset after the last aura of a group fades, and "cap before DR". It adds the complete group function for every class, the type and cap functions, application details §7 does not cover, and a per-spell table for every CC in the three kits. It also corrects two rows of §7.2: Improved Hamstring and Intercept (§10.1, last two notes).

### 10.1 Group assignment: `GetDiminishingReturnsGroupForSpell` (complete, in source order) `[CODE] SM:107-292`

```text
if spell.IsPositive():                       return NONE              # SM:109-110
if any effect aura == MOD_TAUNT:             return TAUNT             # SM:112-116
switch spell.SpellFamilyName:                                         # SM:119-263, first match wins
  GENERIC(0):  SpellVisual[0]==2816 && SpellIconID==15  -> CONTROLLED_STUN   # "pet charge" (Infernal Awakening, Demon Charge) SM:124-125
               Id 47481 (Gnaw)                          -> CONTROLLED_STUN   # SM:127-128
               Id 7074 (Screams of the Past)            -> NONE              # SM:130-131
  UNK1 (event spells)                                   -> NONE              # SM:135-136
  MAGE(3):     Id 12494 Frostbite                       -> ROOT              # SM:140-141
               Id 55080 Shattered Barrier               -> ROOT              # SM:143-144
               IconID 2939 && Visual 9963 (Deep Freeze) -> CONTROLLED_STUN   # SM:146-147
               IconID 193 (Frost Nova, Freeze)          -> CONTROLLED_ROOT   # SM:149-150
               FamilyFlags[0] & 0x800000 (Dragon's Br.) -> DRAGONS_BREATH    # SM:152-153
  WARRIOR(4):  FamilyFlags[0] & 0x2 (Hamstring)         -> LIMITONLY         # SM:159-160
               Id 23694 (Improved Hamstring)            -> ROOT              # SM:162-163  (dead code, see below)
               FamilyFlags[0] & 0x01000000 (Charge Stun)-> CHARGE            # SM:165-166
  WARLOCK(5):  FF[0] & 0x80000000 || FF[1] & 0x200      -> LIMITONLY (curses)  SM:172-173
               FF[1] & 0x10000000 (Seduction)           -> FEAR                SM:175-176
  DRUID(7):    FF[0] & 0x20000 (Pounce)                 -> OPENING_STUN        SM:182-183
               FF[1] & 0x20 (Cyclone)                   -> CYCLONE             SM:185-186
               FF[0] & 0x200 (Entangling Roots, N.Grasp)-> CONTROLLED_ROOT     SM:189-190
               FF[0] & 0x400 (Faerie Fire)              -> LIMITONLY           SM:192-193
               Id 45334 (Feral Charge root)             -> NONE                SM:195-196
  ROGUE(8):    FF[0] & 0x8 (Gouge)                      -> DISORIENT           SM:202-203
               FF[0] & 0x1000000 (Blind)                -> FEAR                SM:205-206
               FF[0] & 0x400 (Cheap Shot)               -> OPENING_STUN        SM:208-209
               SpellIconID 163 (Crippling Poison)       -> LIMITONLY           SM:211-212
  HUNTER(9):   FF[0]&0x400 && icon 538 (Hunter's Mark)  -> LIMITONLY           SM:218-219
               FF[0]&0x40000 && icon 132 (Scatter Shot) -> SCATTER_SHOT        SM:221-222
               Visual 7484 && icon 20 (Entrapment)      -> ENTRAPMENT          SM:224-225
               FF[1]&0x1000 && icon 1721 (Wyvern Sting) -> DISORIENT           SM:227-228
               FF[0] & 0x8 (Freezing Arrow)             -> DISORIENT           SM:230-231
  PALADIN(10): FF[0] & 0x100000 (Judgement of Justice)  -> LIMITONLY           SM:237-238
               FF[1]&0x804000 && icon 309 (Turn Evil)   -> FEAR                SM:240-241
  SHAMAN(11):  FF[2] & 0x4000 (Earthgrab)               -> CONTROLLED_ROOT     SM:247-248
  DK(15):      SpellIconID 2797 (Hungering Cold)        -> DISORIENT           SM:254-255
               FF[0]&0x10000000 && icon 2285 (Mark of Blood) -> LIMITONLY      SM:257-258
# mechanic fallback, m = GetAllEffectsMechanicMask() = bit(spell.Mechanic) | bit(Effects[i].Mechanic) for every effect   SI:1926-1935
if m & CHARM:                                return MIND_CONTROL      # SM:267-268
if m & SILENCE:                              return SILENCE           # SM:269-270
if m & SLEEP:                                return SLEEP             # SM:271-272
if m & (SAPPED | POLYMORPH | SHACKLE):       return DISORIENT         # SM:273-274
if m & KNOCKOUT and SpellIconID != 292:      return DISORIENT         # SM:276-277 (292 = Blast Wave)
if m & DISARM:                               return DISARM            # SM:278-279
if m & FEAR:                                 return FEAR              # SM:280-281
if m & STUN:                                 return triggered ? STUN : CONTROLLED_STUN    # SM:282-283
if m & BANISH:                               return BANISH            # SM:284-285
if m & ROOT:                                 return triggered ? ROOT : CONTROLLED_ROOT    # SM:286-287
if m & HORROR:                               return HORROR            # SM:288-289
return NONE                                                           # SM:291  (SNARE, FREEZE, DISORIENTED, SLOW_ATTACK, BLEED, INTERRUPT ... never diminish)
```

Notes:
- The group is computed at every hit on the hitting `SpellInfo` (after `SIC` fixes), from the whole spell. One STUN-mechanic effect puts the whole spell in a stun group. A SNARE effect inside a CC spell changes nothing `[CODE] S:3197`.
- **`triggered` means `m_triggeredByAuraSpell` is set.** That happens only for casts made by an aura effect, such as procs (`S:3601-3604`; the proc handler passes the aura effect, `SAE:6927`). A spell cast by another spell's `TRIGGER_SPELL` effect (Charge → 7922, Intercept → 20253, Garrote → 1330, Intimidating Shout → 20511) is **not** "triggered" here. Only the STUN and ROOT fallbacks read the flag.
- **The family switch keys on the DBC `SpellFamilyName`.** A class spell whose DBC family is GENERIC (0) never reaches its class branch. Two cases matter in these kits:
  - **Improved Hamstring 23694** has family 0 `[DBC]`, so the WARRIOR rule `Id == 23694` (`SM:162-163`) is dead code. 23694 gets ROOT from the fallback (`SM:286-287`) only because it is always cast by the 12289/12668/23695 proc aura. Cast directly, it would be CONTROLLED_ROOT. **This corrects time doc §7.1/§7.2, which list it under WARRIOR.**
  - **Intercept's stun 20253** has family 0, `SpellIconID` 15 and `SpellVisual[0]` 2816 `[DBC]`. That matches the GENERIC "pet charge" rule (`SM:124-125`), so it is **CONTROLLED_STUN**, not CHARGE. `SIC:4986-4992` changes only its attributes and `SpellLevel`. **This settles time doc §7.2 row "Intercept stun" and classes doc A-table row "Intercept stun 20253".**
  - Charge Stun 7922 has the same icon (15) and visual (2816), but its family is WARRIOR. It reaches the WARRIOR branch and gets CHARGE.

### 10.2 Type, PvP cap, max level `[CODE] SM:294-401`

| Group (enum value, `SD:3489-3512`) | DR type (`SM:294-311`) | 10 s PvP cap (`SM:379-401`) |
|---|---|---|
| CONTROLLED_STUN (4), STUN (14), OPENING_STUN (3), CYCLONE (6) | ALL | yes |
| CHARGE (2), TAUNT (18) | ALL | **no** |
| CONTROLLED_ROOT (5), ROOT (13), DISORIENT (8), FEAR (10), HORROR (11), MIND_CONTROL (12), SLEEP (17), BANISH (1), ENTRAPMENT (9) | PLAYER | yes |
| SILENCE (16), DISARM (7), DRAGONS_BREATH (20), SCATTER_SHOT (15) | PLAYER | **no** |
| LIMITONLY (19) | NONE (never diminished) | **yes** (cap only) |
| NONE (0) | NONE | no |

- **Cap value** `GetDiminishingReturnsLimitDuration` (`SM:324-377`): 10000 ms unless a family exception applies. None of the exceptions belongs to these kits: Faerie Fire 40 s, Wyvern Sting 6 s, Hunter's Mark 120 s, Repentance 6 s, Banish 6 s, Curse of Tongues 12 s, Curse of Elements 120 s, Curse of Exhaustion 12 s.
- **Max level** (`SM:313-322`): IMMUNE (hitCount 3) for every group, and TAUNT_IMMUNE (4) for TAUNT. Level enum: L1 = 0, L2 = 1, L3 = 2, IMMUNE = 3 (`U.h:270-278`).

### 10.3 Application details (extends time doc §7.3)

**Where.** DR is handled in `Spell::DoSpellHitOnUnit` (`S:3195-3216`). That function first returns on evade, immunity and resist (`S:3095-3126`), so **a miss, resist or immune result never touches DR**. For projectiles this happens at impact.

**Increment condition** (`S:3199-3215`). The target's DR changes when either of these holds:
- **(a) the spell was reflected** (`SPELL_FLAG_REFLECTED`) and the unit now being hit has no reflect aura of its own; or
- **(b) all of these hold:** at least one unit-aura effect hits the unit, the group is not NONE, the unit is not the caster (**self-casts never diminish**), and the caster is not a world boss.

When it applies:

```text
level = unit.GetDiminishing(group)                 # read BEFORE incrementing (S:3201)
if (type == PLAYER and unit.IsCharmedOwnedByPlayerOrPlayer()) or type == ALL:     # pets of players count (S:3207-3208)
    if caster.IsCharmedOwnedByPlayerOrPlayer(): unit.IncrDiminishing(group)       # S:3211-3214
IncrDiminishing: existing entry -> hitCount = min(hitCount + 1, 3); new entry -> {hitCount: 1 (=L2), hitTime: now, stack: 0}   # U:11379-11391
```

**Duration steps for a CC aura on a player** (`S:3264-3315`), in this order:
1. `d = aura.GetMaxDuration()`. This already includes combo-point scaling, `d = min + (max - min) * CP / 5` when min ≠ max (`O:3376-3393`, used by Kidney Shot), and the caster's `SPELLMOD_DURATION`.
2. **PvP cap** (`U:11403-11413`): `if limit > 0 and d > limit and (target or its owner) is a player and (caster or its owner) is a player: d = limit`. It is skipped for permanent auras (`d == -1`) and group NONE (`U:11396-11397`).
3. **DR** (`U:11444-11468`): `d = int32(d * {1.0, 0.5, 0.25, 0}[level])`. It applies for type ALL, and for type PLAYER when the target or its owner is a player.
4. **If the multiplier is 0** (`S:3275-3287`): the aura is removed, and if every hitting effect was `APPLY_AURA` the result is `SPELL_MISS_IMMUNE`.
   - `Aura::TryRefreshStackOrCreate` (`S:3246`) has already handed back the **existing** aura when the caster re-applies the same spell. **Re-casting a CC on a DR-immune target therefore removes that caster's running CC.**
   - `hitCount` stays at 3 (`U:11386-11387`) and `hitTime` is not touched, so **a DR-immune attempt does not extend the 15 s reset window**. The exception is the re-cast case above: removing that caster's running CC can empty the group's `stack`, and then `hitTime = now`.
5. `SetDiminishGroup(group)` (`S:3290`). The aura then counts in the group's `stack` (+1 on apply, −1 on removal). When `stack` reaches 0, `hitTime = now` (`SA:2883-2899`, `U:11472-11491`). The reset is checked as `stack == 0 && now - hitTime > 15000` (`U:11367`).
6. **Target mechanic-duration mods** (`ModSpellDuration`, `O:3395-3456`, called at `S:3296`). This step comes **after** the cap and after DR:
   ```text
   mech  = bit(spell.Mechanic) | bit(Mechanic of each applied effect)     # GetSpellMechanicMaskByEffectMask, SI:1947-1956
   for each mechanic i in mech (SNARE skipped if DISORIENTED is also present):
       always_i   = SUM  of target MECHANIC_DURATION_MOD(232) with misc i            # O:3425
       notstack_i = MOST NEGATIVE target MECHANIC_DURATION_MOD_NOT_STACK(234) misc i  # O:3427
   mod = min(min_i always_i, min_i notstack_i)                            # O:3429-3439
   if mod: d += int32(d * mod / 100.0f)       # AddPct, float math then truncation toward 0 (Util.h:51-61)
   then the same with MOD_AURA_DURATION_BY_DISPEL(_NOT_STACK) keyed on spell.Dispel   # O:3445-3455
   ```
   Not applied when the spell has `ATTR7_NO_TARGET_DURATION_MOD` (`O:3402-3403`).
7. Multiply by `UNIT_MOD_CAST_SPEED` if periodic haste applies (`S:3299-3300`).

**Other rules**
- **Pets.** PLAYER-type groups also diminish on player pets, through `IsCharmedOwnedByPlayerOrPlayer` and the owner test at `U:11444-11446`. The 10 s cap also applies to them, because the owner is a player (`U:11406-11412`). Example: a Water Elemental hit by the secondary fear of Intimidating Shout.
- **Reflected CC** (Spell Reflection, Frost Warding and other reflect effects):
  - The effects land on the original caster (`S:2711-2720`), with `SPELL_FLAG_REFLECTED` set at target selection (`S:2492-2505`).
  - The DR level is read from, and incremented on, **the original caster** (clause (a) above).
  - The cap and type test uses the original explicit target (`S:3270-3271`). Both units are players in a duel, so this makes no difference.
  - The reflected spell carries its own group. A reflected Polymorph increments the mage's own DISORIENT.
- **Scope.** DR is tracked per target and per group, and shared across casters. `ClearDiminishings` runs only on death (`U:11143-11147`). A duel ends at 1 HP with no death, so DR state survives into the next duel if it starts within 15 s.

### 10.4 Every CC in the three kits

The key DBC fields come from `sp.py`. Durations are in ms vs a player, assuming no caster duration talents and no target duration mods. A dash means the cell does not apply. The "Shares with" column lists the other kit spells in the same DR group. Sharing only matters when both land on the same target; see the summary after the tables.

**Frost Mage (targets: warrior, rogue)**

| Spell | Key DBC fields `[DBC]` | Group (rule) | Type | Cap | Base | L1 / L2 / L3 | Shares with |
|---|---|---|---|---|---|---|---|
| Polymorph r4 12826 (r1 118: 20 s). Variants 28271 Turtle, 28272 Pig, 61305 Black Cat, 61721 Rabbit, 61780 Turkey are identical | fam 3, FF0 0x01000000, icon 82, Mechanic POLYMORPH; e0 MOD_CONFUSE, e1 TRANSFORM | DISORIENT (fallback `SM:273-274`) | player | yes | 50000 | 10000 / 5000 / 2500 | Sap, Gouge |
| Frost Nova r6 42917 | fam 3, icon 193; e1 MOD_ROOT mech ROOT | CONTROLLED_ROOT (`SM:149-150`) | player | yes (no effect) | 8000 | 8000 / 4000 / 2000 | Freeze |
| Freeze 33395 (Water Elemental) | fam 3, icon 193 | CONTROLLED_ROOT | player | yes | 8000 | 8000 / 4000 / 2000 | Frost Nova |
| Frostbite 12494 (talent proc) | fam 3, Mechanic ROOT | ROOT (Id, `SM:140-141`) | player | yes | 5000 | 5000 / 2500 / 1250 | Shattered Barrier |
| Shattered Barrier 55080 | fam 3, icon 193, e0 mech ROOT | ROOT (Id, `SM:143-144`; tested before icon 193) | player | yes | 8000 | 8000 / 4000 / 2000 | Frostbite |
| Deep Freeze 44572 | fam 3, icon 2939, visual 9963, e0 MOD_STUN mech STUN | CONTROLLED_STUN (`SM:146-147`) | all | yes | 5000 | 5000 / 2500 / 1250 | — (Kidney Shot, Intercept if they could ever hit the same target) |
| Improved Counterspell silence 18469 (r1) / 55021 (r2) | fam 3, icon 17, Mechanic SILENCE | SILENCE (fallback `SM:269-270`) | player | **no** | 2000 / 4000 | r2: 4000 / 2000 / 1000 | — |
| Counterspell 2139 | e0 INTERRUPT_CAST only, no aura | no DR (aura_effmask 0, `S:3199`) | — | — | 8000 lockout | always 8000 | — |
| Frostbolt 42842 (−40 %, 9 s), Cone of Cold 42931 (−50 %, 8 s), Ice/Frost Armor Chilled 7321/6136 (−30 % move, −25 % attack speed, 5 s), Imp. Blizzard Chilled 12486 (−50 %, 1.5 s), Slow 31589 (Arcane, n/a) | Mechanic SNARE / SLOW_ATTACK | NONE | none | no | — | full every time | — |
| Dragon's Breath 42950 (Fire, n/a) | FF0 0x800000 | DRAGONS_BREATH | player | no | 5000 | 5000 / 2500 / 1250 | — |

**Arms Warrior (targets: mage, rogue)**

| Spell | Key DBC fields `[DBC]` | Group (rule) | Type | Cap | Base | L1 / L2 / L3 | Shares with |
|---|---|---|---|---|---|---|---|
| Charge Stun 7922 | fam 4, FF0 0x01000000, icon 15, visual 2816, Mechanic STUN | CHARGE (`SM:165-166`) | all | **no** | 1500 | 1500 / 750 / 375 | — |
| Intercept stun 20253 (from 20252 e1 TRIGGER_SPELL) | **fam 0**, FF 0, icon 15, visual 2816, e0 mech STUN | CONTROLLED_STUN (GENERIC pet-charge rule `SM:124-125`) | all | yes | 3000 | 3000 / 1500 / 750 | Deep Freeze / Kidney Shot group |
| Intimidating Shout, primary target: "cower" 20511 (from 5246 e0 TRIGGER_SPELL) | fam 4, FF0 0x40000, Mechanic FEAR, e0 MOD_STUN, AuraInterrupt TAKE_DAMAGE | FEAR (fallback; FEAR is tested before STUN, `SM:280-283`) | player | yes | 8000 | 8000 / 4000 / 2000 | Blind |
| Intimidating Shout, other targets (≤ 5 within 8 yd; in 1v1 only a pet) | 5246 e1 MOD_FEAR, e2 MOD_INCREASE_SPEED +25 %, Mechanic FEAR | FEAR | player | yes | 8000 | same | Blind |
| Improved Hamstring 23694 (proc of 12289/12668/23695 on Hamstring) | **fam 0**, Mechanic ROOT | ROOT (fallback, aura-triggered `SM:286-287`) | player | yes | 5000 | 5000 / 2500 / 1250 | Glyph of Hamstring root |
| Glyph of Hamstring root 58373 (58372 proc, `ProcChance` 10) | fam 0, Mechanic ROOT | ROOT (aura-triggered) | player | yes | 5000 | 5000 / 2500 / 1250 | Improved Hamstring |
| Hamstring 1715 (−50 %) | fam 4, FF0 0x2 | LIMITONLY (`SM:159-160`) | none | yes | 15000 | **10000 every time** | — |
| Disarm 676 | fam 4, FF0 0x200, Mechanic DISARM | DISARM (fallback `SM:278-279`) | player | **no** | 10000 | 10000 / 5000 / 2500 | Dismantle |
| Piercing Howl 12323 (−50 %, 6 s), Thunder Clap 47502 (−10 % attack speed, 30 s) | SNARE / SLOW_ATTACK | NONE | none | no | — | full | — |
| Concussion Blow 12809 (5 s), Shockwave 46968 (4 s): Protection, n/a for Arms | e0 mech STUN | CONTROLLED_STUN | all | yes | — | — | — |
| Gag Order silence 18498 (Protection, n/a) | **fam 8 (rogue family)**, Mechanic SILENCE | SILENCE | player | no | 3000 | — | — |

**Subtlety Rogue (targets: mage, warrior)**

| Spell | Key DBC fields `[DBC]` | Group (rule) | Type | Cap | Base | L1 / L2 / L3 | Shares with |
|---|---|---|---|---|---|---|---|
| Sap r4 51724 (ranks 6770 / 2070 / 11297; `[SQL] spell_ranks`) | fam 8, FF0 0x80, Mechanic SAPPED, e0 **MOD_STUN**, AuraInterrupt TAKE_DAMAGE | DISORIENT (fallback; 0x80 & 0x8 = 0, so not the Gouge rule) | player | yes | 60000 | 10000 / 5000 / 2500 | Gouge, Polymorph |
| Gouge 1776 (single rank) | fam 8, FF0 0x8; e2 MOD_STUN mech KNOCKOUT; AuraInterrupt TAKE_DAMAGE | DISORIENT (`SM:202-203`) | player | yes | 4000 (Improved Gouge +0.5 s/rank `[INFER]`) | 4000 / 2000 / 1000 | Sap, Polymorph |
| Blind 2094 | fam 8, FF0 0x01000000, Mechanic DISORIENTED; e0 −60 % speed, e1 MOD_CONFUSE; AuraInterrupt TAKE_DAMAGE | FEAR (`SM:205-206`) | player | yes | 10000 | 10000 / 5000 / 2500 | Intimidating Shout |
| Cheap Shot 1833 | fam 8, FF0 0x400, Mechanic STUN | OPENING_STUN (`SM:208-209`) | all | yes | 4000 | 4000 / 2000 / 1000 | — (**not** shared with Kidney Shot) |
| Kidney Shot r2 8643 (r1 408) | fam 8, FF0 0x200000, Mechanic STUN; duration (1000, max 6000) | CONTROLLED_STUN (fallback) | all | yes | 1000 + 1000 × CP (`O:3387-3388`) | 5 CP: 6000 / 3000 / 1500 | Intercept stun, Deep Freeze |
| Garrote - Silence 1330 (from Garrote 48676 e2 TRIGGER_SPELL) | fam 0, Mechanic SILENCE | SILENCE | player | **no** | 3000 | 3000 / 1500 / 750 | Improved Kick, Arcane Torrent |
| Improved Kick silence 18425 | fam 8, icon 246, Mechanic SILENCE | SILENCE | player | **no** | 2000 | 2000 / 1000 / 500 | Garrote, Arcane Torrent |
| Kick 1766 (5 s lockout), Throwing Specialization interrupt 51680 (3 s lockout) | INTERRUPT_CAST only | no DR | — | — | — | always full | — |
| Dismantle 51722 | fam 8, FF1 0x100000, Mechanic DISARM | DISARM | player | **no** | 10000 | 10000 / 5000 / 2500 | Disarm |
| Crippling Poison 3409 (−70 %) | fam 8, icon 163, Mechanic SNARE | LIMITONLY (`SM:211-212`) | none | yes | 12000 | **10000 every time** | — |
| Mind-numbing Poison 5760 (+30 % cast time, 10 s), Deadly Throw r3 48674 (−50 %, 6 s), Waylay 51693 (−50 % move, −20 % attack speed, 8 s), Riposte 14251 (−20 % attack speed, 30 s; in 3.3.5a it does not disarm) | no mechanic / SNARE / SLOW_ATTACK | NONE | none | no | — | full | — |

**Racial**

| Spell | Key DBC fields `[DBC]` | Group | Type | Cap | Base | L1 / L2 / L3 |
|---|---|---|---|---|---|---|
| Arcane Torrent 25046 (rogue) / 28730 (mana classes) / 50613 (DK) | fam 0, Mechanic SILENCE | SILENCE | player | no | 2000 | 2000 / 1000 / 500 |

**Group sharing per target**

| Group | Members |
|---|---|
| CONTROLLED_STUN | Deep Freeze, Kidney Shot, Intercept stun (+ Concussion Blow, Shockwave) |
| OPENING_STUN | Cheap Shot alone |
| CHARGE | Charge Stun alone |
| CONTROLLED_ROOT | Frost Nova, Freeze |
| ROOT | Frostbite, Shattered Barrier, Improved Hamstring, Glyph of Hamstring |
| DISORIENT | Polymorph, Sap, Gouge |
| FEAR | Intimidating Shout (cower and fear), Blind |
| SILENCE | Improved Counterspell, Garrote silence, Improved Kick silence, Arcane Torrent |
| DISARM | Disarm, Dismantle |
| No DR (cap only) | Hamstring, Crippling Poison |
| No DR, no cap | All other snares, attack-speed and cast-speed slows, and all school lockouts |

In a 1v1, a unit only receives CC from one opponent (plus that opponent's pet). Sharing therefore matters only inside one kit:
- **Rogue on mage:** Sap → Gouge share DISORIENT; Cheap Shot → Kidney Shot do not share; Garrote → Kick → Arcane Torrent share SILENCE.
- **Warrior on a target:** Charge → Intercept do not share (CHARGE vs CONTROLLED_STUN); Improved Hamstring and Glyph of Hamstring share ROOT.
- **Mage on a target:** Frost Nova → Freeze share CONTROLLED_ROOT, and Frostbite → Shattered Barrier share ROOT.

**Orc target (warrior)**
- Hardiness 20573 is `MECHANIC_DURATION_MOD` −15 % for misc 12 (STUN). It applies **after** cap and DR (step 6).
- Kidney Shot at 5 CP: 6000 → **5100 / 2550 / 1275**. Cheap Shot: 4000 → **3400 / 1700 / 850**. Deep Freeze: 5000 → **4250 / 2125 / 1063** (1250 + int(−187.5) = 1063).
- Not reduced: Sap (SAPPED), Gouge (KNOCKOUT), Polymorph, Blind, roots, and Intimidating Shout's cower (mechanic FEAR).
- With Iron Will 3/3 (12960: `MECHANIC_DURATION_MOD` −20 % for STUN and for CHARM), the two "always" auras **sum** to −35 % (`O:3425`). Kidney Shot at 5 CP then gives 3900 / 1950 / 975.

---

## 11. Racials and level-80 base stats

The races follow the 3D models: Orc warrior, Undead mage, Blood Elf rogue. Racial-to-class assignment comes from `SkillLineAbility.dbc` (scratch reader `mech_agent/sla.py`). Effect values use `SpellEffectInfo::CalcValue` (`SI:409-449`):

```text
value = BasePoints + (DieSides == 1 ? 1 : irand(1, DieSides))
      + int32((min(max(L, BaseLevel), MaxLevel>0 ? MaxLevel : L) - max(BaseLevel, SpellLevel)) * RealPointsPerLevel)
```

The per-level term is added only when `RealPointsPerLevel ≠ 0`, with caster level L = 80.

### 11.1 Orc (Arms Warrior)

| Spell | DBC values `[DBC]` | Mechanics in AzerothCore |
|---|---|---|
| **Blood Fury 20572.** `SkillLineAbility`: Orc War/Hun/Rog/DK. 33697 = shaman (AP + spell damage), 33702 = warlock (spell damage); 3.3.5a has no healing debuff | e0 `MOD_ATTACK_POWER`, e1 `MOD_RANGED_ATTACK_POWER`, both BP 5 / DieSides 1 / 4.0 per level, Base/Spell level 1 → **+322 AP and +322 RAP** at level 80 (5 + int(79 × 4.0) + 1). Duration 15000 ms. `RecoveryTime` 120000, no category. `StartRecoveryTime` 0 and `StartRecoveryCategory` 0, so **off the GCD and not blocked by it**. Instant, self, no cost. PreventionType PACIFY. No `ATTR5_ALLOW_WHILE_STUNNED`, so not usable while stunned. `ATTR1_ALLOW_WHILE_STEALTHED`, `ATTR2_DO_NOT_RESET_COMBAT_TIMERS` | `HandleStatFlatModifier(UNIT_MOD_ATTACK_POWER, TOTAL_VALUE, +322)` `[CODE] SAE:4903-4911`. It enters the `AP_mods` term, so the AP % multiplier applies to it (`U:11904-11926`; damage doc §9.4). No script and no `spell_*` rows `[SQL]`. |
| **Hardiness 20573** (passive) | e0 `MECHANIC_DURATION_MOD`, misc 12 (STUN), BP −16 + 1 = **−15 %** | Applied in `ModSpellDuration` after cap and DR (§10.3 step 6, `O:3415-3442`). Affects every aura whose spell or applied-effect mechanic includes STUN: Kidney Shot, Cheap Shot, Deep Freeze, Charge Stun, Intercept. Not Sap, Gouge or the cower. |
| **Axe Specialization 20574** (passive) | e0 `MOD_EXPERTISE` BP 4 + 1 = **+5 expertise**. `EquippedItemClass` 2 (weapon), subclass mask 0x2003: 1H axe, 2H axe, fist | `UpdateExpertise` adds it only while the attack's weapon fits the requirement (`SS:895-926`): `expertise = rating/8.1975 + 5`. That is −1.25 % target dodge and parry (damage doc §1.3). The default warrior wields a **two-hand axe** (`warrior_loadout.json gear[14]`), so it applies. |
| Command (pet damage) | — | n/a |

### 11.2 Undead (Frost Mage)

| Spell | DBC values `[DBC]` | Mechanics in AzerothCore |
|---|---|---|
| **Will of the Forsaken 7744** | e0/e1/e2 `MECHANIC_IMMUNITY` misc **5 (FEAR), 10 (SLEEP), 1 (CHARM)**. `ATTR1_IMMUNITY_PURGES_EFFECT`, `ATTR3_ALWAYS_HIT`. Duration 100 ms. `RecoveryTime` **120000**, Category **1166**, `CategoryRecoveryTime` 45000. `StartRecoveryTime` 0 but **`StartRecoveryCategory` 133**. PreventionType NONE (usable while silenced) | **What it removes.** Applying the immunity removes every aura whose spell or any effect has mechanic CHARM, FEAR or SLEEP (`SI:2556-2563`, `U:5287-5302`, mask from the default branch `SI:2464-2469`). That includes **Intimidating Shout's cower 20511** (spell mechanic FEAR) and all fears. It does **not** remove **Blind** (DISORIENTED), Polymorph, Sap, Gouge or stuns. The 100 ms immunity blocks re-application inside that window. |
| | | **Castable while feared or cowering.** The fleeing or stunned state sets `prevented_reason`. Because the spell grants immunity, `CheckCasterAuras` then walks the caster's auras and skips those whose mechanic is in its immunity mask (`S:7137-7152`, `S:7167-7201`, `S:7213-7277`). It still fails if another blocking aura is present: `SPELL_FAILED_STUNNED` under Kidney Shot or Deep Freeze, and `SPELL_FAILED_CONFUSED` under Blind or Polymorph. |
| | | **Blocked by the GCD (AzerothCore).** `HasGlobalCooldown` looks up the spell's `StartRecoveryCategory` bucket (`S:5900-5901`, `S:9213-9226`, `CharmInfo.cpp:397-401`). WotF's bucket is 133, so it fails `NOT_READY` while any normal GCD is running. It does not start a GCD itself, because `StartRecoveryTime` is 0. The trinket, Every Man for Himself, Blood Fury and Arcane Torrent all use category 0 and are usable during the GCD. |
| **Shadow Resistance 20579** (Undead; 59221/59535/59541 … are the Draenei versions) | e0 `MOD_ATTACKER_SPELL_HIT_CHANCE` −2 for school mask 32 (Shadow) | `modHitChance += −2` for Shadow spells against the undead (`O:3593-3594`). Neither kit has Shadow spells, so it is **irrelevant** in these matchups. |
| Cannibalize, Underwater Breathing | — | n/a (a duel has no corpses) |

### 11.3 Blood Elf (Subtlety Rogue)

| Spell | DBC values `[DBC]` | Mechanics in AzerothCore |
|---|---|---|
| **Arcane Torrent 25046** (rogue. 28730 = Pal/Hun/Pri/Mag/Wlk: +6 % mana from `ENERGIZE_PCT` 5 + 1. 50613 = DK: +15 runic power) | e0 `MOD_SILENCE` on `SRC_CASTER` / `UNIT_SRC_AREA_ENEMY`, radius **8 yd**, duration **2000**. e1 `ENERGIZE` energy BP 14 + 1 = **+15 energy**. School Arcane, DmgClass MAGIC, PreventionType SILENCE, Dispel Magic, spell Mechanic SILENCE. `RecoveryTime` **120000**, no category. **Off the GCD** (`StartRecoveryTime` and category 0). `ATTR1_NO_REFLECTION`, `ATTR7_CAN_CAUSE_INTERRUPT` | Area selection: `d ≤ 8 + LeewayRadius`. That is **10.66 yd** whenever the rogue's run speed is above 4.97 yd/s, an AC quirk (time doc §6.8). MAGIC DmgClass means a normal spell hit roll per target (`O:3534-3628`). DR group SILENCE, no cap. `CAN_CAUSE_INTERRUPT` casts the 32747 interrupt **only on creature targets** (`S:4199-4202`). Against a player, the only interrupt comes from the silence aura itself: it interrupts a current SILENCE-prevention cast with **no school lockout** (time doc §3.6). No script and no `spell_*` rows `[SQL]`. Casting it breaks Stealth, because it lacks `ATTR1_ALLOW_WHILE_STEALTHED` (`S:3755-3768`, `SI:1316-1319`; see §1). |
| **Magic Resistance 822** (passive) | e0 `MOD_ATTACKER_SPELL_HIT_CHANCE` −3 + 1 = **−2**, school mask 126 (all magic schools) | `modHitChance −= 2` for every magic spell aimed at the blood elf, before the attacker's hit-rating term. The total is clamped to [1 %, 100 %] (`O:3577-3621`). A mage at or above 6 % spell hit still reaches 100 % (96 + 6 − 2 = 100). |
| Arcane Affinity | — | n/a |

### 11.4 PvP trinket, Will of the Forsaken, Every Man for Himself: shared cooldowns

The data involved:

| Item | Value |
|---|---|
| Medallion 51378 ("Medallion of the Horde", ilvl 264) | uses spell 42292. `spellcooldown_1` 120000, `spellcategory_1` **1182**, `spellcategorycooldown_1` 120000 `[SQL] item_template`. Every medallion and Titan-Forged rune with 42292 has the same 120 s values; the old Insignias use 300 s. |
| Spell 42292 itself | Category 0, no cooldown `[DBC]` |
| `spell_linked_spell` (type 0 = on cast) `[SQL]` | **42292 → 72752**, **59752 → 72752**, **7744 → 72757** |
| 72752 | Category 1166, catrec 45000 `[DBC]` |
| 72757 | Category 1182, catrec 45000 `[DBC]` |
| Script on both 72752 and 72757 | `spell_pvp_trinket_wotf_shared_cd` (`SGn:2050-2108`) |

Linked spells are cast as triggered spells without the item (`S:4183-4195`). The script therefore calls `AddSpellAndCategoryCooldowns(itemId 0)` itself (`SGn:2074`).

`AddSpellAndCategoryCooldowns` (`P:11097-11250`) works like this:
- It uses the item's cooldown fields if `itemId` is set (`P:11108-11122`), else the DBC fields (`P:11125-11131`).
- It sets the spell's own cooldown, then gives `catrec` to every spell in `sSpellsByCategoryStore[cat]` (`P:11184-11228`). It skips:
  - entries whose origin does not match. The store is filled from Spell.dbc as `(false, id)` (`DBCStores.cpp:431-433`) and from items as `(true, id)` (`ObjectMgr.cpp:3876-3887`). Item casts only touch item entries, and spell casts only touch DBC entries (`P:11208`);
  - entries of another `SpellFamilyName` (`P:11213-11218`).
- `_AddSpellCooldown` **overwrites** any existing entry (`P:11272`).

| Event | Server-side effect `[CODE]` | Client-only effect `[CODE]` packets (Horde only, `SGn:2076-2101`) |
|---|---|---|
| Medallion use (42292) | Trinket cooldown 120 s. Linked 72752 sets **WotF 7744 to 45 s from now, overwriting even a longer remaining WotF cooldown** (a quirk: it can shorten WotF). | WotF cooldown packet, 45 s. |
| Will of the Forsaken (7744) | WotF cooldown 120 s. Linked 72757 gives the DBC members of category 1182 45 s; that is only EMFH 59752, which an undead does not have. **The server never puts the trinket on cooldown**, because 42292 is in category 1182 only as an item entry. | Fake `SMSG_INITIAL_SPELLS` entry plus `SMSG_SPELL_COOLDOWN` for 42292, 45 s. The client then shows the trinket on cooldown and a normal client will not send the use request `[INFER]`. |
| Every Man for Himself (59752, Human: not in these races) | EMFH cooldown 120 s (category 1182 DBC). Linked 72752 → WotF 45 s. Trinket untouched server-side (item vs DBC split). | WotF packet only for Horde, so none for a human. |

**What the trinket and EMFH remove.** Both are `MECHANIC_IMMUNITY` and are special-cased by ID to `IMMUNE_TO_MOVEMENT_IMPAIRMENT_AND_LOSS_CONTROL_MASK` (`SI:2444-2460`, `S:7149-7151`). The mask is CHARM, DISORIENTED, FEAR, ROOT, SLEEP, SNARE, STUN, FREEZE, KNOCKOUT, POLYMORPH, BANISH, SHACKLE, TURN, HORROR, DAZE, SAPPED (`SD:1353-1370`). **It contains neither SILENCE nor DISARM.** Both spells are usable while stunned, fleeing or confused (`ATTR5`), and `SIC:5215-5223` adds `ATTR2_NO_SCHOOL_IMMUNITIES`. The full trinket behaviour belongs to §6.

**Recommendation for the simulator.** Model the undead mage as: trinket → WotF cooldown = 45 s, and WotF → trinket cooldown = 45 s, each in addition to its own 120 s cooldown. This is what a player experiences, because the client enforces the second rule. Decide explicitly whether the trinket may *shorten* a longer WotF cooldown (AC: yes) or only extend it (`max`, `[INFER]` retail).

### 11.5 Level-80 base stats

**Sources** `[CODE] OM:4765-4850`. AzerothCore uses `player_class_stats` plus `player_race_stats`; `player_levelstats` is not used.
- `levelInfo.stats[i] = class_row[i] + race_offset[i]` (`OM:4831-4832`).
- BaseHP and BaseMana come from the class row only (`OM:4846-4847`).
- I replayed the updates with `mech_agent/sq.py`. No update after the base dump touches these rows.

| `[SQL]` | BaseHP | BaseMana | Str | Agi | Sta | Int | Spi |
|---|---|---|---|---|---|---|---|
| Warrior (class 1, level 80) | 8121 | 0 | 174 | 113 | 159 | 36 | 59 |
| Mage (class 8, level 80) | 6963 | 3268 | 36 | 43 | 59 | 181 | 174 |
| Rogue (class 4, level 80) | 7604 | 0 | 113 | 189 | 105 | 43 | 67 |
| Orc offsets (race 2) | | | +3 | −3 | **+1** | −3 | +2 |
| Undead offsets (race 5) | | | −1 | −2 | 0 | −2 | +5 |
| Blood Elf offsets (race 10) | | | −3 | +2 | 0 | +3 | −2 |
| **Orc Warrior** | **8121** | **0** | **177** | **110** | **160** | **33** | **61** |
| **Undead Mage** | **6963** | **3268** | **35** | **41** | **59** | **179** | **179** |
| **Blood Elf Rogue** | **7604** | **0** | **110** | **191** | **105** | **46** | **65** |

**Naked derived values.** These assume level 80, no gear, talents, buffs or racial auras. They are computed with `mech_agent/base80.py`.
- The gt values come from `[SQL] gtchancetomeleecrit(base)_dbc`, `gtchancetospellcrit(base)_dbc` and `gtregenmpperspt_dbc`. Index = `(class−1)·100 + 79`; base index = `class−1`.

| Quantity (formula, cite) | Orc Warrior | Undead Mage | Blood Elf Rogue |
|---|---|---|---|
| Max HP = BaseHP + min(Sta,20) + 10·(Sta−20) (`SS:293-324`) | 8121 + 20 + 1400 = **9541** | 6963 + 20 + 390 = **7373** | 7604 + 20 + 850 = **8474** |
| Max mana = BaseMana + min(Int,20) + 15·(Int−20), only if BaseMana > 0 (`SS:303-339`) | 0 | 3268 + 20 + 2385 = **5673** | 0 (energy 100) |
| Melee AP base. Warrior `3L + 2Str − 20` (`SS:395-398`); rogue `2L + Str + Agi − 20` (`SS:399-402`); mage `Str − 10` (`SS:484-487`) | 240 + 354 − 20 = **574** | **25** | 160 + 110 + 191 − 20 = **441** |
| Ranged AP base. Warrior and rogue `L + Agi − 10` (`SS:370-373`); others `Agi − 10` (`SS:388-391`) | **180** | 31 | **261** |
| Melee crit = (base + Agi·ratio)·100 (`P:5270-5285`), + rating + (weaponSkill − 400)·0.04 (`SS:685-687`) | 3.1891 + 110·0.016 = **4.949 %** | 3.454 + 41·0.0196 = 4.258 % | −0.295 + 191·0.012 = **1.997 %** (83.33 Agi per 1 %) |
| Spell crit = (base + Int·ratio)·100 (`P:5340-5355`, `SS:840-863`) | 0 | 0.9075 + 179·0.006 = **1.982 %** | 0 |
| Dodge (white part) = 100·(dodge_base + Agi·ratio·crit_to_dodge) (`P:5287-5338`, `SS:799-838`). Constants: warrior 0.036640 and 0.85/1.15; mage 0.036587 and 1.00/1.15; **rogue 0.020957 and 2.00/1.15** | **4.965 %** | 4.358 % | **6.082 %** |
| Diminishing constants. k: warrior 0.956, mage 0.983, **rogue 0.988** (`SS:711-724`). Dodge cap: warrior 88.129021, mage 150.375940, **rogue 145.560408** (`SS:801-814`). Parry cap: warrior 47.003525, **rogue 145.560408** (`SS:755-768`) | — | — | — |
| Parry: 5 % base if `CanParry` and the class parry cap > 0 (`SS:753-797`) | 5 % | 0 | 5 % |
| Armor = 2·Agi (`SS:269-291`) | 220 | 82 | 382 |
| Spirit mana regen per second = √Int · Spi · 0.003345 (`SS:939-971`, `P:5415-5432`) | 0 | √179 · 179 · 0.003345 = **8.01/s** (40.05 per 5 s) | 0 |

Compared with the Human rows of damage doc §9.10:
- Orc Warrior: +10 HP (Sta +1), +6 AP, −0.048 % crit, plus the racials above.
- Undead Mage: −30 mana (Int −2), +0.18 mana/s regen (Spi +5), −0.012 % spell crit.

---

## 12. Prioritised engine features

What the simulator (ABI 4, `src/duelcore.h`) still needs, in the order I would implement it. Each item points to the section that specifies it. "Must-have" means a kit ability or a core interaction is wrong or missing without it; "nice-to-have" means fidelity, edge cases or low-impact kit pieces.

### 12.1 Must-have

| # | Feature | Key rules (details in §) |
|---|---|---|
| M1 | **Data model / capacity bump** (ABI 5) | Aura effect types: MOD_CONFUSE, MOD_FEAR, MOD_STUN with mechanics, MOD_DISARM (main/off-hand/ranged), SCHOOL_IMMUNITY, MECHANIC_IMMUNITY, MECHANIC_IMMUNITY_MASK + aura-type immunity, SCHOOL_ABSORB, MANA_SHIELD, MOD_STEALTH, STEALTH_DETECT / DETECT_STEALTH, INVISIBILITY / INVISIBILITY_DETECT, REFLECT_SPELLS, ALLOW_ONLY_ABILITY, stance (shapeshift), MOD_DODGE_PERCENT, MOD_ATTACKER_SPELL_HIT_CHANCE, MECHANIC_DURATION_MOD. Per spell: `PreventionType`, `InterruptFlags`/`ChannelInterruptFlags`, `Stances`, `EquippedItemClass` (weapon/shield), DmgClass (hit table), Category + family for shared cooldowns, `ATTR5_ALLOW_WHILE_*`, `ATTR1_IMMUNITY_PURGES_EFFECT`, `CANCELS_AUTO_ATTACK_COMBAT`, `ALLOW_WHILE_STEALTHED`, `ONLY_STEALTHED`, `ON_NEXT_SWING`, `NO_REFLECTION`, `NO_IMMUNITIES`. Per aura: mechanic mask (spell + effect), dispel type, break mode (TAKE_DAMAGE / 2652 cap / none), DR group, PvP cap, LIMITONLY flag |
| M2 | **Control states** | Layered stun > root, confuse > fear, with hidden states taking over on removal. `CastStop` (cast-bar and channel only, projectiles keep flying, HS queue kept). Stun keeps auto-attack on; fear/confuse turn it off. No avoidance while controlled. Fear flee legs and confuse wander as server movement (§3.1-3.4) |
| M3 | **Cast-permission check** | Stunned/confused/fleeing blocks, with `ALLOW_WHILE_*` exceptions (stun mechanics must be STUN/FREEZE/HORROR). Silence/pacify by `PreventionType`. The immunity-escape path for the trinket, EMFH, WotF, Berserker Rage, Blink and Ice Block (§3.6) |
| M4 | **Damage-break model** | T = any damage event incl. DoT ticks and fully absorbed hits, own spell excepted. C = 2652 cap, post-absorb damage > 0, own application damage excepted. Per-CC table in §3.5 |
| M5 | **Immunity framework** | School / mechanic / mask / aura-type immunities → `IMMUNE` result, also for white swings. Re-check at projectile impact. Purge on apply. Per-spell data for Ice Block, the PvP trinket, EMFH, WotF, Berserker Rage, Recklessness (fear, no purge), Bladestorm, Blink, Evasion, Cloak of Shadows (−90 % hit + dispel) (§6) |
| M6 | **Interrupts and lockouts** | Interrupt only kickable casts (PreventionType SILENCE + flag 0x08; channels too). Lockout = cooldown on every PreventionType-SILENCE spell sharing a school bit. Improved Counterspell / Improved Kick silences on hit. Category cooldowns shared within a family (Pummel ↔ Shield Bash; Recklessness/Retaliation/Shield Wall). Counterspell is reflectable and Cloak-resistible (§4) |
| M7 | **DR v2** | 10 groups (adds OPENING_STUN and DISARM). LIMITONLY cap-only auras (Hamstring, Crippling Poison). Order: cap, then DR, then target mechanic-duration mods (Hardiness −15 % stuns). A DR-immune re-cast removes the caster's running CC; an immune attempt does not restart the 15 s window. A reflected CC uses the caster's DR (§10) |
| M8 | **Absorbs** | Position after crit and resilience, before the duel clamp. Order: wards → Ice Barrier → others → Mana Shield (1.5 mana/point, absorbs nothing at 0 mana). Ice Barrier with glyph. Shattered Barrier only when emptied by damage. Cheat Death as a lethal-hit absorb with a 60 s internal cooldown and 3 s reduction. Behaviour of fully absorbed hits (§5) |
| M9 | **Stealth and visibility** | Stealth value 400 vs detection 425; front-180° range formula; never from behind beyond 1.5 yd. Per-pair `seen` on a 300 ms clock with immediate update on aura changes. Hide unseen enemies in the observation; mask single-target casts and attack starts; AoE ignores stealth. Break rules: cast without `ALLOW_WHILE_STEALTHED`, first swing, hostile spell landing, damage procs. Stealth usage: out of combat, cooldown from stealth end, −30 % speed. Vanish (+460, root/snare purge, Sanctuary drops projectiles). Shadow Dance (openers without stealth). Invisibility detection is binary (§1) |
| M10 | **Warrior** | Stances (1 s shared cooldown, off GCD; rage kept ≤ 25 with Tactical Mastery 3/3; stance passives). Stance and weapon/shield requirements at cast start. Heroic Strike/Cleave next-swing slot (paid at the swing; NO_POWER → white). Slam (unhasted, freezes swing, miss-only). Intercept, Pummel, Disarm (+ disarmed state), Intimidating Shout cower, Bloodrage, Berserker Rage, Recklessness, Bladestorm (7 hits, only HS usable, immunities), Spell Reflection (+ the reflect pipeline), weapon swap as one action (1.5 s GCD + 1.5 s lock, no swing reset), Shattering Throw / Heroic Throw, Execute + Sudden Death (§7) |
| M11 | **Mage** | Polymorph (MaxHP/3 regen every 2 s), Counterspell + Improved Counterspell, Ice Block + Hypothermia (castable through any CC), Cold Snap (resets only spells with their own cooldown; itself locked by a Frost lockout), Ice Barrier, Mana Shield, Deep Freeze (stun only vs players), Icy Veins (+20 % haste, no pushback), Cone of Cold (104°), Fire Blast (fire school, escapes Frost lockouts), Evocation (4 × 15 % channel, kickable) (§8) |
| M12 | **Rogue** | Energy 10/s continuous with refunds on avoidance. Combo points on one target, finish-phase gains, Seal Fate / Ruthlessness / HaT / Relentless Strikes. Dual wield (+19 % white miss, off-hand ×0.5 × DWS, 200 ms gap). Poisons (PPM/flat, magic hit roll, one shared Deadly Poison aura with 5-stack overflow, Envenom doses). Openers, Sap/Gouge/Blind/Kidney/Cheap Shot, Kick (+Improved Kick), Cloak, Evasion, Vanish, Cheat Death (§1, §5, §9) |
| M13 | **Races** | Base stat rows (§11.5). Blood Fury +322 AP. Hardiness. Axe Specialization +5 expertise. WotF (charm/fear/sleep; blocked by the GCD). Arcane Torrent (rogue: 8 yd + leeway silence, +15 energy). Magic Resistance −2 % spell hit. PvP trinket mask and the 45 s trinket ↔ WotF cross cooldown (§11) |
| M14 | **Arena Shadow Sight orbs** | Arena-mode flag. Two orbs, spawn 90 s after start, pickup ≈ 4.5 yd (stealth allowed, does not break it), 90 s respawn per orb, 15 s buff with stealth detection (front only), invisibility detection and +5 % damage taken (§2) |

### 12.2 Nice-to-have

- **Pets:** Water Elemental (45 s; Waterbolt; Freeze 8 yd root with a 25 s cooldown, CONTROLLED_ROOT DR) and Mirror Image (3 images, Frostbolt + Fire Blast AI) (§8.10). Intimidating Shout on a pet target (real fear on the mage).
- **Invisibility** (fade 3 s → 20 s invisible, Sanctuary, breaks on DoT ticks) and the binary invisibility visibility rule (§8.8, §1.3). Cheap once M9 exists.
- **Warrior extras:** Whirlwind, Thunder Clap (RANGED roll, silenceable), Piercing Howl, Demoralizing Shout, shout recasts (or bake Battle/Commanding Shout into the sheet), Retaliation, Enraged Regeneration (purges every ENRAGED aura), Shield Wall (§7.10, §7.14).
- **Mage extras:** Frost Ward / Frost Warding (mirror only), Spellsteal (nothing to steal from warrior or rogue; mirror only), the Glyph of Polymorph DoT purge, the Glyph of Ice Block Frost Nova reset.
- **Rogue extras:** Mind-numbing and Anesthetic poisons, Premeditation's expiry refund, Envenom without Deadly Poison (§9).
- **Fidelity details:**
  - fear pathing (LOS/path retries; the mirrored-angle branch beyond 43 yd);
  - the visibility grace while a unit is still "on the client";
  - turn-only detection lag;
  - arena preparation phase (−100 % costs, power reset every 5 s, short buffs removed at the gate; stealth allowed);
  - per-arena orb layouts;
  - DR carry-over between back-to-back duels (cleared only on death).
- **AzerothCore quirks to keep or deliberately fix** (each listed in §13):
  - Cloak's bleed abort;
  - the Spell Reflection multi-reflect window;
  - Ice Block while silenced;
  - the WotF GCD block;
  - the trinket shortening a longer WotF cooldown;
  - Vanish stealth surviving DoT ticks;
  - Honor Among Thieves self-procs;
  - Mana Shield drain not starting the five-second rule;
  - Envenom 216 per dose;
  - Bladestorm blocking the PvP trinket;
  - no swing reset on a weapon swap.

---

## 13. Ambiguities and open questions

Each item states what AzerothCore does (as read) and what needs a decision.

| # | Topic | AzerothCore behaviour | Decision needed |
|---|---|---|---|
| Q1 | Ice Block while silenced | The server allows it: the school-immunity escape path skips the silence aura (§3.6). The client sends the request while stunned, fleeing or confused (ATTR7 flag); probably not while silenced `[INFER]` | Allow Ice Block only through stun/fear/confuse/polymorph, or also through silence |
| Q2 | Polymorph regeneration | `int(MaxHP/3)` per 2 s regen tick, even in combat, first tick at +1 s (§3.7) | Keep (AzerothCore behaviour; retail magnitude not verified `[INFER]`) |
| Q3 | Fear beyond 43 yd | Flees at the mirrored angle `-casterAngle` (§3.3) | Keep or use "toward the caster". Rare in a 40–60 yd duel arena |
| Q4 | Turning while stunned, feared or confused | Not checked server-side. Feared/confused players lose client control; turning while stunned is blocked client-side `[INFER]` | Model stun as "no turn" |
| Q5 | Reflected Counterspell with Improved Counterspell | The interrupt runs on the mage himself. Who receives the 4 s silence proc is unclear `[INFER]` | Probably silence the mage; verify or ignore |
| Q6 | Shattering Throw vs Ice Block | 64382 is IMMUNE (rolled at launch) and 64380 removes the block, so the block is gone with no damage. Both land in the same server update (§6.7) | Keep |
| Q7 | Cloak of Shadows bleed abort | The removal loop **returns** at the first bleed aura in spell-ID order (Rend/Deep Wounds) (§6.3) | Keep the quirk or remove all eligible auras |
| Q8 | Stealth from behind | Never detected beyond 1.5 yd, even with Shadow Sight (§1.2) | Keep (AC) or add a reduced rear range |
| Q9 | Vanish stealth vs DoTs | 26888 has no proc flags, so a DoT tick does not reveal a vanished rogue for 10 s (§1.5) | Keep or reveal |
| Q10 | Auto-attack on an unseen target | The server never stops a running swing loop. The client drops the target `[INFER]` | Drop auto-attack when `seen` becomes false |
| Q11 | Visibility cadence | Relocation-driven ≈ 300 ms, ≥ 1 yd moved; turning alone does not update (§1.8) | Fixed 300 ms clock, or movement-gated |
| Q12 | Orb pickup radius | `4.0 + model half-size` in 3D; the model box is not in the repo, ≈ 4.3–4.6 yd `[INFER]` (§2.2) | Use 4.5 yd |
| Q13 | Orb respawn | 90 s after each pickup, not single-use (§2.2). Retail not checked | Keep |
| Q14 | Grouped duelists | Same-group players always see each other's stealth (§1.1) | Ensure the sim never groups the duelists |
| Q15 | Trinket → WotF cooldown | AC **overwrites** WotF's cooldown with 45 s, even when longer is left (can shorten it). WotF → trinket is enforced client-side only (§11.4) | Model 45 s both ways; choose overwrite or `max` |
| Q16 | WotF and the GCD | Refused while any normal GCD is running (`StartRecoveryCategory` 133) (§11.2) | Keep (AC) or treat as fully off-GCD |
| Q17 | Intercept stun DR | CONTROLLED_STUN through the generic pet-charge rule (§10.1) | Keep |
| Q18 | Improved Hamstring / Glyph of Hamstring DR | ROOT only because they are aura-triggered (family 0) (§10.1) | If the sim casts them directly, force group ROOT |
| Q19 | Heartbeat resist | `ATTR0_HEARTBEAT_RESIST` (Polymorph, Blind, Frost Nova, Freeze…) is not implemented in AC (no code reads it) | Ignore |
| Q20 | Unverified talent ranks | Improved Gouge (+0.5 s per rank), Iron Will ranks and other build talents not decoded here | Rogue/warrior build research |
| Q21 | Envenom damage | 216 per dose in AC (BasePoints 215 + DieSides 1); the tooltip says 215 (§9.5) | Keep 216 |
| Q22 | Master Poisoner Envenom save | Reads a missing effect, so it never triggers (§9.5) | Keep (no effect) |
| Q23 | Energy "per 5 s" auras | AC divides by 5000; no spell in these kits uses one (§9.1) | Ignore |
| Q24 | Honor Among Thieves in 1v1 | The party aura includes its owner, so the rogue's own ability crits generate CP (§9.3) | Keep (matches solo 3.3.5a) or disable |
| Q25 | Cheating Death vs projectiles in flight | The reduction is a taken-damage modifier computed at **launch** (§5.8) | Keep |
| Q26 | Absorb order comparator | Not a strict weak ordering; harmless with one ward (§5.3) | Fixed order: ward, then Ice Barrier, then Mana Shield |
| Q27 | Charge/Intercept stun hit rolls | DmgClass MAGIC: they roll the spell table and Cloak's −90 % (§6.3, §7.6) | Keep (exact) or auto-hit (S8 gear has ≥ 6 % spell hit, but Cloak still matters) |
| Q28 | Spell Reflection charge timing | Spent when the original projectile would land, so several spells can be reflected meanwhile (§7.12) | Keep or spend on the first reflect |
| Q29 | Weapon swap and swing timer | No reset on equip in AC (§7.13); retail may reset `[INFER]` | Keep |
| Q30 | Bladestorm vs trinket/racials | Blocked (`ALLOW_ONLY_ABILITY` ignores the class mask) (§7.11) | Keep (immune anyway) |
| Q31 | Slam and Heroic Throw hit rolls | Miss-only (`NO_ACTIVE_DEFENSE`) (§7.4, §7.15) | Keep |
| Q32 | Recklessness fear immunity and Enraged Regeneration purge | DBC effects applied as-is (§7.10) | Keep |
| Q33 | Sudden Death rage keep | Applies to every Execute while the talent is learned (§7.5) | Keep |
| Q34 | Heroic Strike failure at swing | Only NO_POWER falls back to a white swing; other failures eat the swing (§7.3) | Keep |
| Q35 | Stance Mastery 12678 | Assumed known (trainer spell). Without it the kept rage is 15, not 25 (§7.1) | Ensure the warrior "knows" it |
| Q36 | Mirror Image / Water Elemental as Intimidating Shout targets | They are valid explicit targets, so the mage can be truly feared (§3.7) | Only if pets are modelled |

---

## Appendix A. Corrections to the earlier research documents

| # | Earlier statement | Correction (this document) |
|---|---|---|
| A1 | `mechanics_time_move_auras.md` §5.3: a feared unit more than 43 yd away runs "back toward the caster's direction" | It runs at the **negated** bearing `-casterAngle ± 45°`, a mirror image across the x axis (`MG/FleeingMovementGenerator.cpp:207-210`), §3.3. The legs also have a 0.8–1.5 s standstill each. |
| A2 | `mechanics_time_move_auras.md` §5.5: Blink frees from stuns via `ATTR5_ALLOW_WHILE_STUNNED` | Blink 1953 has **no** ATTR5 flag. It escapes STUN/ROOT-mechanic auras through `ATTR1_IMMUNITY_PURGES_EFFECT` and its MECHANIC_IMMUNITY (STUN, ROOT) effects (`S:7137-7152, 7212-7278`). It therefore cannot be used under Sap, Gouge, the Intimidating Shout cower, Polymorph or silence (§3.6). |
| A3 | `mechanics_time_move_auras.md` §7.1/§7.2, `mechanics_classes.md` §1.8: "WARRIOR: Id 23694 Improved Hamstring → ROOT" | 23694 is DBC family 0, so the warrior rule is dead code. It is ROOT only through the aura-triggered fallback (§10.1). |
| A4 | Same tables: Intercept stun 20253 "CHARGE or CONTROLLED_STUN, [DBC]" | 20253 is family 0, icon 15, visual 2816. The GENERIC "pet charge" rule makes it **CONTROLLED_STUN**, shared with Kidney Shot and Deep Freeze (§10.1). |
| A5 | `mechanics_classes.md` §3.15: "Intimidating Shout: in 1v1 the mage gets only effect 0" | Effect 0 is `TRIGGER_SPELL 20511`: the explicit target gets an 8 s **stun** (mechanic FEAR, breaks on any damage), never the flee (§3.7). |
| A6 | `mechanics_time_move_auras.md` §3.7: interrupt lockouts "silence from Improved Counterspell is a separate aura" | Correct, and it lands on any Counterspell **hit**, whether or not a cast was interrupted (§4.4). |
| A7 | `mage.md` / `mechanics_classes.md`: Ice Block described only as an immunity | AzerothCore also lets Ice Block be **cast through every stun, Sap, Gouge, Polymorph, fear and silence**, server-side (school-immunity escape path), and it purges every hostile aura (§6.2). |
