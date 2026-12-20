# AzerothCore 3.3.5a: time, casting, movement, auras and diminishing returns

**Source:** `refs/azerothcore-wotlk`, commit `93927ec` (2026-10-07). This document was produced by reading and grepping the code only. Nothing was built or run.
**Scope:** time, casting, movement, auras and diminishing returns (DR). Damage and stat formulas, and class spell scripts, are covered in separate documents.
**Paths:** paths are relative to `src/server/game/` unless they start with `src/`, `data/` or `conf`.

**Tags:**
- `[CODE]` means verified in the source.
- `[DBC]` means the value lives in client DBC files (`Spell.dbc`, `SpellRange.dbc`, `SpellDuration.dbc`, `SpellCastTimes.dbc`, `SpellRadius.dbc`). These files are not in the repo. `data/sql/base/db_world/spell_dbc.sql` only holds about 4.5k server-custom rows. I checked: it has no rows for 42842, 42917, 12494, 1953, 11578, 7922, 118, 2139 or 44572. The `spellrange_dbc` and `spellduration_dbc` tables are empty.
- `[INFER]` means my inference or memory, not verified in the code or data.

---

## 0. Constants cheat-sheet

| Item | Value | Source |
|---|---|---|
| GCD clamp | 1000 to 1500 ms | `Spells/Spell.cpp:9206-9211` |
| "Standard" GCD category | `StartRecoveryCategory == 133` | `Spell.cpp:9258` |
| Cast pushback per hit | 500 ms × (1 − reduction%) | `Spell.cpp:8124-8131` |
| Channel pushback per hit | 25% of the channel duration | `Spell.cpp:8166` |
| Max pushbacks per cast or channel | 2 | `Spells/Spell.h:651-659` |
| Range tolerance at cast completion (non-melee) | `+min(3 yd, 10% of max range)` | `Spell.cpp:7362-7363` |
| Player combat reach (CR) | `1.5 × scale`. Player scale is 1.0, so **1.5** | `Entities/Player/Player.h:1100-1105`, `Entities/Object/ObjectDefines.h:45` |
| Player bounding radius | `0.389 × scale` | `Player.h:1103`, `ObjectDefines.h:44` |
| `MIN_MELEE_REACH` / `NOMINAL_MELEE_RANGE` | 2.0 / 5.0 | `ObjectDefines.h:46-47` |
| `LEEWAY_BONUS_RANGE` / `LEEWAY_MIN_MOVE_SPEED` | 2.66 yd / 4.97 yd/s | `ObjectDefines.h:50-51` |
| Player speeds: walk, run, backpedal, swim, swim back, turn | 2.5, 7.0, 4.5, 4.722, 2.5, π rad/s | `Entities/Unit/Unit.cpp:93-104` |
| `SPEED_CHARGE` (used when DBC `Speed` = 0) | 42 yd/s | `Movement/MotionMaster.h:136` |
| Linear spline velocity cap | `min(v, max(28, 4 × runSpeed))` | `Movement/Spline/MoveSplineInit.cpp:105-106` |
| Melee swing retry when out of range or facing | 100 ms | `Entities/Player/PlayerUpdates.cpp:175,185` |
| PvP combat timeout | 5000 ms | `Combat/CombatManager.h:90` |
| 5-second rule | 5000 ms after the last mana spend | `Unit.cpp:13264-13267` |
| DR reset | more than 15000 ms after the last aura of the group is removed | `Unit.cpp:11366-11370` |
| DR multipliers | 1.0, 0.5, 0.25, then 0 (immune) | `Unit.cpp:11440-11463` |
| PvP CC duration cap | 10 s (some exceptions) | `Spells/SpellMgr.cpp:324-376` |
| Breakable-CC damage threshold, caster level 80 | `int(12600 / 4.75) = 2652` | `Spells/Auras/SpellAuraEffects.cpp:507`, `data/sql/base/db_world/creature_classlevelstats.sql` (lvl 80, class 1, `basehp2` = 12600) |
| Spell queue | enabled, 400 ms window | `World/WorldConfig.cpp:700-702`, `src/server/apps/worldserver/worldserver.conf.dist:2280,2287` |
| `MapUpdateInterval` / `MinWorldUpdateTime` | 10 ms / 1 ms | `worldserver.conf.dist:1325,1053` |
| Duel countdown | 3 s | `Handlers/DuelHandler.cpp:42-46` |
| Duel bounds | more than 50 yd from the flag starts a 10 s timer; back within 40 yd cancels it; expiry = fled | `Entities/Player/Player.cpp:6565-6604` |

---

## 1. Global cooldown (GCD)

### When the GCD starts
- `Spell::prepare` (`Spell.cpp:3556`) runs the strict checks and computes the cast time. Then:
  - An **instant** spell is executed right away with `cast(true)` (`Spell.cpp:3797-3798`).
  - After that, `TriggerGlobalCooldown()` runs (`3800-3801`), unless the cast has the `TRIGGERED_IGNORE_GCD` flag (triggered or proc spells).
- So for **cast-time spells the GCD starts at cast start**. For instants it starts in the same server tick, right after the spell resolves.
- **Check:** only `CheckCast(strict=true)` checks the GCD, so only at cast start (`Spell.cpp:5900`). Each GCD is stored per `StartRecoveryCategory` "bucket" (`Entities/Unit/CharmInfo.cpp:397-427`):
  `HasGCD(spell) = bucket[spell.StartRecoveryCategory].dur > 0 && (now - start) < dur`. Here `now` is the world-tick game time in ms.

### Duration (`Spell.cpp:9228-9275`)
```
gcd = DBC.StartRecoveryTime
if gcd == 0: return                        # off-GCD (charmed-pet special case ignored)
if 1000 <= DBC.StartRecoveryTime <= 1500:
    gcd = ApplySpellMod(SPELLMOD_GLOBAL_COOLDOWN, gcd)        # player own mods, before haste
    if DBC.StartRecoveryCategory == 133 and DBC.StartRecoveryTime == 1500
       and DmgClass not in {MELEE, RANGED}
       and not ATTR0_USES_RANGED_SLOT and not ATTR0_IS_ABILITY:
        gcd = int(gcd * UNIT_MOD_CAST_SPEED)                  # spell haste
    gcd = clamp(gcd, 1000, 1500)
bucket[StartRecoveryCategory] = {start: now, dur: gcd}
```
- **`UNIT_MOD_CAST_SPEED`** (`Unit.cpp:13087-13097`, `Unit.cpp:13063-13066`):
  - It starts at 1.0.
  - Each positive haste source h% multiplies it by `100/(100+h)`.
  - Each casting slow s% multiplies it by `(100+|s|)/100`.
  - Rating haste goes through `Player.cpp:5455-5458`. The rating-to-% conversion is covered in the stats document.
  - Example: 10% haste gives `int(1500/1.1) = 1363 ms`. At 50% haste or more, the GCD is 1000 ms.
- **Mage spells** (DmgClass MAGIC or NONE, no IS_ABILITY) on a 1.5 s GCD are **hasted, with a floor of 1.0 s**.
- **Warrior abilities** are DmgClass MELEE and/or `ATTR0_IS_ABILITY`, so their GCD is **not hasted**. It stays at the fixed DBC value (1.5 s) `[DBC]`.
- **Off-GCD spells** have `StartRecoveryTime == 0` `[DBC]`. Examples are next-swing abilities and some interrupts and cooldowns; read each spell's own row.
- **Bucket quirk** `[CODE]`: the bucket is keyed by `StartRecoveryCategory` even for spells with no GCD. A spell with category 0 and a non-zero `StartRecoveryTime` would lock every other category-0 spell. With normal DBC data, all real GCDs use category 133.

### Refund rules
- If a cast is **cancelled or interrupted while the cast bar is running** (movement, kick, stun, silence, fear, manual cancel), `Spell::cancel` calls `CancelGlobalCooldown()`. **The GCD is removed immediately** (`Spell.cpp:3821-3822`, `9277-9295`).
- If the cast completes but fails its **final** check (out of range, not facing, and so on), the code calls `finish(false)` only. **The GCD is not refunded** (`Spell.cpp:3968-3980`). By that point it has normally run out anyway.

---

## 2. Cooldowns

- **Start time:** `Spell::_cast` calls `SendSpellCooldown()` at `Spell.cpp:4061`. This runs after the final `CheckCast(false)` and after `TakePower()` (`4051`). So the cooldown starts:
  - at **cast completion** for cast-time spells,
  - **immediately** for instants,
  - at **channel start** for channels (the channel begins in `handle_immediate` after `_cast`).

  A cast that fails or is cancelled starts no cooldown.
- **`ATTR0_COOLDOWN_ON_EVENT` (0x02000000)**, or the category flag "starts on event" (`SpellInfo.cpp:1257-1260`): while the aura is up, the cooldown is effectively infinite. The real cooldown starts when the aura is removed (`Spells/Auras/SpellAuras.cpp:446-455, 482-488`).
- **Calculation** (`Player.cpp:11097-11251`):
```
rec    = DBC.RecoveryTime ; catrec = DBC.CategoryRecoveryTime ; cat = DBC.Category
rec    = ApplySpellMod(SPELLMOD_COOLDOWN, rec)       if rec > 0
catrec = ApplySpellMod(SPELLMOD_COOLDOWN, catrec)    if catrec > 0 and not ATTR6_NO_CATEGORY_COOLDOWN_MODS
rec   += 1000 * Σ SPELL_AURA_MOD_COOLDOWN(196)       # flat seconds, own spells only, NOT category cd
clamp both >= 0 ; if both == 0: no cooldown
cast spell gets cd = rec>0 ? rec : catrec
if cat != 0 and catrec > 0: every other spell with the same DBC Category AND same SpellFamilyName gets cd = catrec
```
- **Spell-mod arithmetic** (`Player.cpp:10021-10100`):
  - For `CASTING_TIME`, `DURATION` and `COST`: `v = (base + Σflat) × (1 + Σpct/100)`.
  - For every other op (`COOLDOWN`, `RANGE`, `GLOBAL_COOLDOWN`, `RADIUS`…): `v = base × (1 + Σpct/100) + Σflat`.
  - Pct mods add together, except `DAMAGE` and `DOT`, which multiply.
- **Ready check:** `HasSpellCooldown` is true while `end > now` (`Player.cpp:16734-16738`). It is checked at cast start **and at cast completion** (`Spell.cpp:5868-5883`, with no `strict` guard).
- Interrupt lockouts are implemented as per-spell cooldowns (§3.7).

---

## 3. Casting

### 3.1 Cast-time formula
Sources: `SpellInfo.cpp:2778-2792` and `Entities/Object/Object.cpp:3495-3530`.
```
t = DBC SpellCastTimes[CastingTimeIndex].CastTime
if ATTR0_USES_RANGED_SLOT and not auto-repeat: t += 500
t = ApplySpellMod(SPELLMOD_CASTING_TIME, t)      # (t+Σflat)*(1+Σpct); pct -100 => 0 (instant procs)
switch DmgClass:
  MAGIC : t = CanInstantCast() ? 0 : int(t * UNIT_MOD_CAST_SPEED)   # haste aura amount >= 1000 sets instant-cast flag (SpellAuraEffects.cpp:4758-4763)
  NONE  : t = int(t * UNIT_MOD_CAST_SPEED) only if ATTR5_SPELL_HASTE_AFFECTS_PERIODIC
  MELEE : unchanged (e.g. Slam is not hasted)
  RANGED: t = int(t * m_modAttackSpeedPct[RANGED])
t = max(t, 0)
```

### 3.2 Cast timer and tick semantics `[CODE]`
- `m_timer` holds the **remaining** time. It is set to `m_casttime` at prepare (`Spell.cpp:3740`).
- The spell's `SpellEvent` is queued 1 ms after prepare (`3607-3608`). It re-queues itself every update (`8550`), so `Spell::update(diff)` runs once per update of the caster.
- Cast packets are handled in the session update, which runs before `Player::Update` in the same tick (`Maps/Map.cpp:450-454, 489`). **So the first timer decrement happens in the same tick the cast starts**, and it subtracts that tick's full `diff`.
- When `m_timer` reaches 0, the spell calls `cast(false)`, which runs the final `CheckCast(false)` and then executes.

### 3.3 Movement and casting
- **Starting a cast:** `SPELL_FAILED_MOVING` if all of these hold: the caster is a player, `isMoving()` is true, the spell has a cast time or is channeled, `InterruptFlags & SPELL_INTERRUPT_FLAG_MOVEMENT (0x01)` `[DBC]` is set, and the spell is not triggered (`Spell.cpp:3668-3678`). Channels with `ATTR5_ALLOW_ACTION_DURING_CHANNEL` and a zero cast time are exempt.
- **During the cast bar** (`Spell.cpp:4543-4553`), every update checks:
  `if player && m_timer != 0 && isMoving() && (InterruptFlags & 0x01) && state == PREPARING`.
  If true, the spell calls `cancel(true)`, so the cast is lost and the GCD is refunded. Next-swing, auto-repeat and triggered spells are exempt.
  This check runs before the timer decrement in the same update. If the player starts moving in the tick where the cast would finish, the cast is cancelled. Slide-casting only "exists" through network delay.
- **`isMoving()`** (`Entities/Unit/Unit.h:1717`, `Entities/Unit/UnitDefines.h:405-408`): true for any of `FORWARD`, `BACKWARD`, `STRAFE_LEFT`, `STRAFE_RIGHT`, `PITCH_UP`, `PITCH_DOWN`, `FALLING`, `FALLING_FAR`, `ASCENDING`, `DESCENDING`, `SPLINE_ELEVATION`.
  - **Jumping counts as moving** (it sets `FALLING`).
  - **Turning (`LEFT`/`RIGHT`) does not count as moving.**
- **Instants can be cast freely while moving.** The only movement checks in `CheckCast` are for auto-repeat spells and `AuraInterruptFlags & NOT_SEATED` spells such as food (`Spell.cpp:6006-6015`).
- **Channels after start:** they are interrupted only through `ChannelInterruptFlags` `[DBC]`. These use AuraInterruptFlags bits: 0x08 MOVE, 0x10 TURNING. The trigger is `Unit::UpdatePosition`, which calls `RemoveAurasWithInterruptFlags(MOVE|TURNING)` when the position or orientation changes (`Unit.cpp:15621-15640`). That call interrupts a current channel whose flags match (`Unit.cpp:5234-5246`).
- **Turning during a cast never cancels a cast-bar spell.** But facing is checked again at completion (§3.8). If the target is not in the front 180° arc at that moment, the cast fails with `SPELL_FAILED_UNIT_NOT_INFRONT` (no cost, no cooldown).
- **Casting while rooted is allowed.** Roots never block casting. The only exception is spells with CHARGE, JUMP or LEAP_BACK effects, which return `SPELL_FAILED_ROOTED` (`Spell.cpp:6426-6432, 6825-6844`). Blink (LEAP) has no root check (§5.5).

### 3.4 Cast pushback
Damage causes pushback when it reaches `Unit::DealDamage` (`Unit.cpp:1303-1334`) and all of these hold:
```
damagetype != NODAMAGE and damage_after_absorb > 0
and not (spellProto has ATTR3_TREAT_AS_PERIODIC or ATTR7_DONT_CAUSE_SPELL_PUSHBACK)
and victim != attacker and victim is a Player
and damagetype != DOT and not (damaging spell is a channeled-dest AoE)
if victim generic spell is PREPARING:
    if InterruptFlags & ABORT_ON_DMG (0x10): interrupt the cast (full)
    elif InterruptFlags & PUSH_BACK (0x02): Spell::Delayed()
if victim channel is CASTING and ChannelInterruptFlags & CHANNEL_FLAG_DELAY (0x4000): DelayedChannel()
```
`Spell::Delayed` (`Spell.cpp:8104-8148`):
```
if delayCount >= 2: return ; delayCount++          # counter increments even if the delay below is 0
if ATTR6_NO_PUSHBACK: return
red = 100; red = ApplySpellMod(SPELLMOD_NOT_LOSE_CASTING_TIME, red)   # pct mods: 100*(1+p/100)
red += Σ SPELL_AURA_REDUCE_PUSHBACK(149) - 100      # => total reduction %
if red >= 100: return
delay = 500 * (1 - red/100)
m_timer = min(m_timer + delay, m_casttime)          # never above the full cast time
```
- Pushback events:
  - Melee auto-attacks (`DIRECT_DAMAGE`) and direct spell damage push back.
  - **DoT ticks never push back.**
  - Fully absorbed hits (for example Ice Barrier or Mana Shield) do not push back, because damage after absorb is 0.
  - Spells with `ABORT_ON_DMG` are also interrupted by **fully absorbed** direct damage (`Unit.cpp:1045-1062`).
- The worst case is +1.0 s on a cast: 2 × 500 ms, capped at the full cast time.
- No Frost tree talent reduces pushback `[INFER]`. Generic sources are `SPELLMOD_NOT_LOSE_CASTING_TIME` talents and aura 149 (for example Concentration Aura).

### 3.5 Channel pushback (`Spell.cpp:8150-8195`)
- Applies only to player victims whose channel is in the CASTING state.
- It uses the same counter as cast pushback (max 2) and the same reduction mods.
- `delay = 25%` of the channel's modded and hasted duration (`m_channeledDuration`), reduced by the mods. Then `remaining = max(0, remaining − delay)`.
- The channel's auras on targets (`DelayOwnedAuras`) and its dynamic objects are shortened by the same amount.

### 3.6 Interrupt-type restrictions
- **Stun** (`SetStunned` → `CastStop()`, `Unit.cpp:14035-14052`), **fear** and **confuse** (`SetControlled` → `CastStop`, `Unit.cpp:13934-13954`) interrupt the generic cast, the channel and auto-repeat. They use `withDelayed=false` (`Unit.cpp:1365-1370, 3975-3981`), so **projectiles already in flight are not cancelled**.
- **Silence** interrupts only current spells with `PreventionType == SILENCE` `[DBC]` (`SpellAuraEffects.cpp:3157-3166`).
- **Root** interrupts nothing.

### 3.7 Kicks and school lockout (`Spells/SpellEffects.cpp:3920-3952`)
- The effect runs at `SPELL_EFFECT_HANDLE_LAUNCH_TARGET`, meaning when the kick is cast and its hit roll succeeds.
- For the target's generic spell (`PREPARING` with cast time > 0) or channel (`CASTING`), the kick applies if all of these hold:
  - `PreventionType == SILENCE` (`[DBC]`, typical for magic spells);
  - for a generic spell, `InterruptFlags & 0x08`; for a channel, `ChannelInterruptFlags & 0x08`.
- When it applies:
```
lock = ModSpellDuration(kickSpell, target, CalcSpellDuration(kickSpell))   # DBC duration of the KICK spell;
                                                                            # target mechanic-duration reductions only, no caster SPELLMOD_DURATION
ProhibitSpellSchool(schoolMask(interrupted spell), lock)                   # Player.cpp:10726-10756
target.InterruptSpell(...)                                                 # -> cancel -> GCD refunded
```
- `ProhibitSpellSchool` gives every spell in the target's spellbook a cooldown of `lock` if its school intersects the interrupted spell's school, its `PreventionType == SILENCE`, it is not `COOLDOWN_ON_EVENT`, and its current cooldown is shorter than `lock`.
- Instants and projectiles already in flight cannot be kicked.
- Lockouts have **no DR**. The silence from Improved Counterspell is a separate aura in its own DR group (§7).

### 3.8 Range, line of sight (LoS) and facing: when they are checked and how
- **When:**
  - `CheckCast(true)` runs at prepare (`Spell.cpp:3635`).
  - For cast-time spells, `CheckCast(false)` runs again at completion (`Spell.cpp:3970`).
  - Instants are checked only once.
  - Nothing is checked between start and completion. The target can leave range or LoS and come back.
  - LoS is checked in both passes for unit targets (`Spell.cpp:6100-6128`), unless `ATTR2_IGNORE_LINE_OF_SIGHT` is set. On a flat arena it always passes.
- **If the completion check fails** (`OUT_OF_RANGE`, `LINE_OF_SIGHT`, `UNIT_NOT_INFRONT`, target dead): no power is spent, no cooldown starts, and the GCD stays (§1).
- **After launch:** projectiles (`DBC Speed > 0`) are never checked again for range, LoS or facing.
  - The hit, miss or resist roll happens at target selection, at launch (`Spell.cpp:2459-2468`).
  - Damage is calculated at launch (`HandleLaunchPhase`, `Spell.cpp:8582-8657`) and applied at impact.
  - Immunity is checked again at impact (`Spell.cpp:3095-3098`), so an Ice Block cast after launch still makes the target immune.
  - Travel time (`Spell.cpp:2474-2489`):
    `delay_ms = floor(max(5, D3 - CR_caster) / Speed * 1000)`.
    `D3` is the 3D center-to-center distance at launch. This uses `GetDistance` to a point, which subtracts only the caster's object size. The projectile homes on the target; moving does not dodge it.
- **`CheckRange`** (`Spell.cpp:7331-7426`, `Unit.cpp:774-845`):
```
if RangeEntry.ID == 1: OK (self)
max = DBC RangeMax[hostile?0:1] ; min = DBC RangeMin[...]      # [DBC]
max = ApplySpellMod(SPELLMOD_RANGE, max)
if not melee-range-type and at completion (strict=false): max += min(3, 0.1*max)
d = 3D center-to-center distance
if RangeEntry.Flags == SPELL_RANGE_MELEE (1):
    lee  = Leeway(caster,target)                     # 2.66 or 0, see below
    real = max(max - (lee>0 ? 2.0 : 4.0), 0)
    OK iff d < real + MeleeRange(caster,target) + lee
else:
    OK iff d < max + CR_caster + CR_target           # IsWithinCombatRange, = max + 3.0 for two players
facing (both passes): if caster is player and DBC FacingCasterFlags & 1:
    fail UNIT_NOT_INFRONT if !HasInArc(pi, target) and !(d < max(target.boundingRadius, 2.0))
min range: if Flags == SPELL_RANGE_RANGED (2): TOO_CLOSE iff d <= min + MeleeRange(...)
           elif min > 0:                       TOO_CLOSE iff d < min + CR_caster + CR_target
dest-targeted spells: OK iff |caster - dst| < max + caster.objectSize + LeewayRadius(caster)
```
- **`MeleeRange(a,b)`** is `max(CR_a + CR_b + 4/3, 5.0)`. For two players this is `max(4.333, 5.0) = 5.0` (`Unit.cpp:807-811`).
- **`Leeway(a,b)`** is 2.66 only if both are players or player-vs-unit, and each one has `FORWARD|STRAFE_LEFT|STRAFE_RIGHT|FALLING` set and is not walking. **`BACKWARD` does not qualify** (`Object.cpp:1765-1789`).
- **`HasInArc(arc, t)`** (`Entities/Object/Position.cpp:148-180`) is true when `|normalize(angle(self→t) − orientation)| ≤ arc/2`. With arc = π that means the front ±90°.
- **Worked values for two players** (CR = 1.5):

| Spell | At start | At completion |
|---|---|---|
| 30 yd spell (e.g. Frostbolt) | d < 33.0 | d < 36.0 |
| Charge, 8–25 yd `[DBC]`, Flags=0 | usable at 11.0 ≤ d < 28.0 | (instant, single check) |
| Charge, if its range Flags = RANGED | too close when d ≤ 13.0 | (instant, single check) |
| Melee-range abilities (RangeIndex 2 "Melee Range"; RangeMax assumed 5.0 `[DBC]`) | d < 1.0 + 5.0 = **6.0**; when both are running/strafing: d < 3.0 + 5.0 + 2.66 = **10.66** | (instant, single check) |

  The melee-ability reach is longer than the auto-attack reach in §4.2. TrinityCore master uses 5.0 / 7.66 for both. This is an AzerothCore-specific detail.

### 3.9 State restrictions on casting (`Spell::CheckCasterAuras`, `Spell.cpp:7122-7280`)

| State | Effect on casting |
|---|---|
| Stunned (`UNIT_FLAG_STUNNED`) | `SPELL_FAILED_STUNNED`. Exception: the spell has `ATTR5_ALLOW_WHILE_STUNNED` (0x08) **and** every active stun aura has a mechanic in {STUN, FREEZE, HORROR}. A stun aura with mechanic FEAR, such as the Intimidating Shout cower, still blocks. |
| Confused (polymorph) | `SPELL_FAILED_CONFUSED`, unless `ATTR5_ALLOW_WHILE_CONFUSED` |
| Fleeing | `SPELL_FAILED_FLEEING`, unless `ATTR5_ALLOW_WHILE_FLEEING` |
| Silenced | blocks spells with `PreventionType == SILENCE` |
| Pacified | blocks spells with `PreventionType == PACIFY` (physical abilities) |
| Rooted | allowed (except CHARGE/JUMP effects) |

- Spells with `ATTR1_IMMUNITY_PURGES_EFFECT` that would grant immunity to the blocking state can still be cast. Examples are the PvP trinket and Every Man for Himself, which are hard-coded IDs at `Spell.cpp:7150`.
- **Charge** fails with `SPELL_FAILED_AFFECTING_COMBAT` when the caster is in combat, because of `ATTR0_NOT_IN_COMBAT_ONLY_PEACEFUL` `[DBC]` (`Spell.cpp:5946-5986`). Talents bypass this with `SPELL_AURA_ABILITY_IGNORE_AURASTATE(262)` and `MiscValue == 1` (Juggernaut, Warbringer `[DBC]`).
- **Warbringer** (script override 6953) removes all roots and snares at strict `CheckCast`, before the root check (`Spell.cpp:6420-6432`).

### 3.10 One cast at a time
- A client cast fails with `SPELL_FAILED_SPELL_IN_PROGRESS` while a generic spell is PREPARING. **This applies to instants and off-GCD spells too** (`Spell.cpp:3617-3623`). The client must cancel first.
- Channels and auto-repeat spells do not block a new cast. A new generic cast interrupts the channel (`Unit.cpp:3868-3972`).
- `UNIT_STATE_CASTING` is set only for generic spells with cast time > 0 and for channels (`Unit.cpp:3914-3915, 3933`).
- The spell queue (§10) can hold the next cast.

---

## 4. Melee

### 4.1 Auto-attack loop
Per player tick. Order: `Unit::Update` (`Unit.cpp:510-646`), then `Player::Update` (`PlayerUpdates.cpp:159-235`).
```
# Unit::Update (Unit.cpp:592-631)
suspend = player && CASTING && some current spell has ATTR2_DO_NOT_RESET_COMBAT_TIMERS
if !suspend: for t in {MH, OH}: if timer[t] != 0: timer[t] = timer[t] > 0 ? timer[t] - dt : 0
# (a timer may go negative for one tick; next tick it is clamped to 0)

# Player::Update, after Unit::Update
if MELEE_ATTACKING and !CASTING and !CHARGING and victim:
  if timer[MH] <= 0:
     if !WithinMeleeRange(victim):                          timer[MH] = 100  (error once)
     elif d >= 2.0 and !HasInArc(2*pi/3, victim):            timer[MH] = 100  (bad facing, front +-60 deg)
     else:
        AttackerStateUpdate(victim, MH)   # no-op if LOST_CONTROL (stun/fear/confuse/charge/jump) or pacified
        timer[MH] = AttackTime(MH)        # full reset, no carry-over (resetAttackTimer, Unit.cpp:769-772)
        timer[RANGED] = full
  (off-hand analogous; at least 200 ms apart from MH)
```
- **Effective swing period:** `ceil(T/dt) × dt`, because the timer is reset with no carry-over.
- **Haste changes mid-swing** rescale the remaining time proportionally (`Unit.cpp:13068-13085`).
- **Starting auto-attack** (`Unit::Attack`, `Unit.cpp:7074+`) does not reset the timer. An idle timer sits at 0, so **the first swing happens on the next tick** once the target is in range and in the facing arc.
- **Stunned (and in-range):** the swing timer keeps **cycling with no damage** (the swing is "wasted"), because `AttackerStateUpdate` returns early but the timer is still reset (`PlayerUpdates.cpp:203-204`, `Unit.cpp:2769-2772`).
- **Fear or polymorph** clears `UNIT_STATE_MELEE_ATTACKING` (`Unit.cpp:13934-13954`). Auto-attack must be turned back on afterwards.

### 4.2 Auto-attack range (`Unit.cpp:790-811`)
`OK iff d3 < MeleeRange(a,b) + Leeway(a,b)`. For two players that is **5.0 yd** center-to-center, or **7.66 yd** when both are running or strafing (§3.8 defines leeway). Melee abilities reach further (§3.8).

### 4.3 Facing and "behind"
- **Auto-attack:** the target must be within the attacker's front **120°** (±60°), unless it is within 2.0 yd (`IsWithinBoundaryRadius`, `Unit.cpp:828-835`).
- **Melee abilities:** 180° via `FacingCasterFlags` `[DBC]`.
- **"Behind"** means the attacker is outside the victim's front 180° (`!victim.HasInArc(pi, attacker)`). This is used by `ATTR0_CU_REQ_CASTER_BEHIND_TARGET` (`Spell.cpp:6094`). Behind a player: **no dodge, parry or block** (`Unit.cpp:3030-3033, 3065-3068, 3403-3418`).

### 4.4 Casting and auto-attack
- **Cast-time spells and channels pause swings:** no swing happens while `UNIT_STATE_CASTING` is set. The timer keeps counting down, unless the spell has `ATTR2_DO_NOT_RESET_COMBAT_TIMERS`, in which case the timers are suspended.
- **At cast completion** (`Spell.cpp:4074-4087, 4158-4175`), the swing timers are reset to full if `IsAutoActionResetSpell()` (`Spell.cpp:8418-8431`) holds:
  - the spell is not triggered,
  - its DBC `InterruptFlags & 0x08` is set,
  - it is not (instant and `ATTR6_DOESNT_RESET_SWING_TIMER_IF_INSTANT`),
  - it does not have `ATTR2_DO_NOT_RESET_COMBAT_TIMERS`,
  - no `SPELL_AURA_IGNORE_MELEE_RESET` affects it,
  - **it is not a normally-cast spell made instant** (`m_casttime == 0 && base cast time > 0` means no reset).
- If the timer is not reset and it already reached 0 during the cast, the swing fires on the first tick after the cast ends.
- Whether a given instant warrior ability resets the swing timer depends entirely on its DBC `InterruptFlags` and attributes `[DBC]`.

### 4.5 Parry haste (`Unit.cpp:2040-2070`)
When the victim parries, let `r` be the victim's remaining swing time and `T` its full swing time:
- if `0.2T < r ≤ 0.6T`, `r = 0.2T`;
- if `r > 0.6T`, `r = r − 0.4T`.

This applies to the off-hand instead if the off-hand timer is lower.

### 4.6 Avoidance state rules
A victim that is casting or channeling (`IsNonMeleeSpellCast`), or is stunned, confused or feared (`UNIT_STATE_CONTROLLED`), **cannot dodge, parry or block** (`Unit.cpp:3050-3052, 3082-3084`). The avoidance chances themselves are covered in the damage document.

---

## 5. Movement

### 5.1 Base speeds
- Players run at **7.0** yd/s, backpedal at **4.5**, walk at 2.5 and turn at π rad/s (`Unit.cpp:93-104`).
- `GetSpeed = rate × base` (`Unit.cpp:11051-11054`).
- **Strafing** is decided by the client and is not in the server code `[INFER]`: pure strafe moves at run speed, and back+strafe at backpedal speed.
- Player positions are trusted from the client (`Handlers/MovementHandler.cpp:428-434`).

### 5.2 Combining speed modifiers (`Unit::UpdateSpeed`, `Unit.cpp:10876-11049`)
For `MOVE_RUN` (not mounted):
```
ns   = 1 + maxPositive(MOD_SPEED_NOT_STACK 171)/100          # only the single largest
al   = Π (1 + MOD_SPEED_ALWAYS 129 /100)                     # multiplicative (same-effect spell groups: highest only)
rate = max(ns, al)                                           # these two do NOT combine with each other
inc  = maxPositive(MOD_INCREASE_SPEED 31)                    # only the largest (e.g. Sprint)
if inc: rate *= 1 + inc/100
cap: SPELL_AURA_USE_NORMAL_MOVEMENT_SPEED (191) if present
slow = maxNegative(MOD_DECREASE_SPEED 33)                    # ONLY the strongest slow; slows do not stack
if slow: rate *= 1 + slow/100
if MOD_MINIMUM_SPEED (305): rate = max(rate, value/100)
rate = max(rate, 0)
```
- `MOVE_RUN_BACK`, `MOVE_WALK` and the swim-back type get **only** the slow and minimum-speed steps. Speed buffs never affect backpedal (`Unit.cpp:10882-10889`).
- A slow aura updates all movement types (`SpellAuraEffects.cpp:3898-3917`).
- Example: Hamstring 50% plus Frostbolt 40% gives 7.0 × 0.5 = 3.5 yd/s, not 2.1.

### 5.3 Root, stun, fear and confuse on players (`Unit.cpp:13917-14200`)
- **Root:** `UNIT_STATE_ROOT`, plus a `SMSG_FORCE_MOVE_ROOT` sent to the client. Packets with moving flags are rejected while rooted (`MovementHandler.cpp:606-609`). The player **can turn and can cast**.
- **Stun:** the player is also rooted, gets `UNIT_FLAG_STUNNED`, its target field is cleared and `CastStop()` runs. The player cannot move, cast (§3.9) or swing (§4.1), and cannot dodge, parry or block. Turning is blocked by the client `[INFER]`.
- **Fear:** server-controlled movement via `FleeingMovementGenerator` (`Movement/MovementGenerators/FleeingMovementGenerator.cpp:30-216`):
  - Each leg is a path of at most 30 yd at the current run speed.
  - The flee point is chosen as follows. If the distance to the caster is under 28 yd, the point is `rand(0.4–1.3) × (28 − d)` away from the caster, within ±22.5°. If it is over 43 yd, the point is `rand(0.4–1.0) × 15` back toward the caster's direction. Otherwise the direction is random.
  - After each leg the unit pauses for 800–1500 ms.
- **Confuse (polymorph):** `ConfusedMovementGenerator` makes the unit **walk** (2.5 yd/s) between random points within ±2 yd of where it was polymorphed. It pauses 600–1200 ms between moves (`Movement/MovementGenerators/ConfusedMovementGenerator.cpp:28-150`).
- While any server spline drives a player (charge, fear, confuse), client movement packets are dropped (`MovementHandler.cpp:543-547`).

### 5.4 Charge
- **Checks at cast** (`Spell.cpp:6413-6522`):
  - fails if the caster is already charging, is rooted, or the target is dead;
  - the pathfinding (mmaps) path must be complete and no longer than `1.5 × maxRange + CR_target`;
  - the path is shortened so it ends `CR_target` (1.5 yd) from the target's center **as of cast time**.
- **Movement starts at launch** (`EffectCharge` in `LAUNCH_TARGET` mode, `SpellEffects.cpp:5148-5189`). It runs only if the charge's own hit roll succeeded.
  - Speed is `DBC Speed` if it is above 0 `[DBC]`, otherwise 42. The spline then caps it at **`max(28, 4 × runSpeed)` = 28 yd/s** for an unbuffed caster (`MoveSplineInit.cpp:105-106`).
  - The path is **fixed**. The charger goes to where the target was and does not track it.
  - The charger gets `UNIT_STATE_CHARGING`: no swings and no client movement control.
- **Arrival** (`PointMovementGenerator::DoFinalize`, `Movement/MovementGenerators/PointMovementGenerator.cpp:257-271`): `CHARGING` is cleared. If the charge target is still the selected target, the charger starts auto-attack (`Attack(target, true)`). Since the timer is usually 0, that is a swing on the next tick when in range.
- **Stun timing** `[CODE + DBC]`: the stun spell is normally cast by a `SPELL_EFFECT_TRIGGER_SPELL` effect of Charge (expected 7922; Intercept triggers 20253) `[DBC]`. `EffectTriggerSpell` runs in **LAUNCH / LAUNCH_TARGET** mode (`SpellEffects.cpp:808-812`). **So the stun is applied the moment Charge is cast, before the charger arrives.** The target therefore cannot move away during the travel. The exception is a trigger whose DBC `Speed > 0`, which would delay its own impact.
- The Charge spell's own delayed hit, if Charge has `Speed > 0`, is timed from the **cast-time** distance with the **uncapped** DBC Speed (`Spell.cpp:2474-2486`). It can land before the capped spline arrives.
- **Rage and Juggernaut:** the rage gain comes from the script `spell_warr_charge` (`src/server/scripts/Spells/spell_warrior.cpp:286-315`), on the hit of effect 1. The class document covers the details.

### 5.5 Blink (SPELL_EFFECT_LEAP)
- **Destination** (`Spell.cpp:1504-1712`):
  - Distance = effect radius (`[DBC]` SpellRadius, 20 yd), modified by `SPELLMOD_RADIUS` (for example Glyph of Blink).
  - **Direction = the caster's current server orientation** (facing), **not** the movement direction.
  - The path is stepped every 2 yd (`ceil(dist/2)` steps), with a ground-height ray on each step. On a collision it backs off 0.6 yd. It never moves the caster backwards.
  - On flat open ground the result is the full distance.
  - Quirk: if float rounding makes the summed 3D path exceed the distance by a tiny amount, the "overdistance" branch fires on the last step and stops at the previous step, about 18 yd (`Spell.cpp:1646-1662`). Treat Blink as 20 yd.
- **Execution:** `EffectLeap` calls `NearTeleportTo(..., casting=true)` (`SpellEffects.cpp:4926-4939`, `Player.cpp:1463-1546`). This is an instant teleport that clears the player's movement flags. Stuns and roots are not removed by the teleport itself (that only happens for jumps over 100 yd).
- **Freeing from stuns and roots** comes from Blink's DBC data `[DBC]`:
  - `ATTR5_ALLOW_WHILE_STUNNED` lets it be cast through MECHANIC_STUN, FREEZE and HORROR stuns (§3.9).
  - A mechanic-immunity aura effect with `ATTR1_IMMUNITY_PURGES_EFFECT` removes existing auras of that mechanic (`SpellInfo.cpp:2559-2564`).
  - The LEAP effect has no root check, so **Blink is usable while rooted**.

---

## 6. Auras

### 6.1 Update order and lifecycle (`Unit::_UpdateSpells`, `Unit.cpp:3729-3765`)
Each tick the unit runs these steps in order:
1. **Duration:** `Aura::Update` reduces the duration by `dt`, clamped at 0 (`SpellAuras.cpp:833-877`).
2. **Periodic effects:** `AuraEffect::Update` runs the periodic ticks (§6.4).
3. **Removal:** auras with `duration == 0` are removed (`IsExpired`, `SpellAuras.h:139`).

Auras applied earlier in the same tick also lose `dt` in that same tick, because spells are processed before `_UpdateSpells` (`Unit.cpp:513-548`).

### 6.2 Apply, refresh and stack
Sources: `SpellAuras.cpp:270-294`, `Unit.cpp:4386-4443`, `SpellAuras.cpp:1056-1092`.
- **Same spell ID from the same caster** (or any caster if `ATTR0_CU_SINGLE_AURA_STACK`): the existing aura is reused and `ModStackAmount(+1)` runs.
  - Stacks go up to `DBC StackAmount`. If it is 0, the aura stays at 1 stack.
  - The aura is **refreshed** (max duration recomputed, duration reset, charges reset, tick counter reset) if it is stackable or lacks `ATTR1_AURA_UNIQUE`.
  - New base points replace the old ones.
- **Periodic timer on refresh:** `DoSpellHitOnUnit` passes `periodicReset = (StackAmount < 2)` (`Spell.cpp:3245`).
  - For **non-stacking DoTs**, the periodic timer restarts at a full amplitude.
  - For stacking auras, `PERIODIC_DAMAGE` and `PERIODIC_DAMAGE_PERCENT` keep the current tick phase (`SpellAuraEffects.cpp:668-688`).
- **Other spells or other casters:** stacking follows `Aura::CanStackWith` (`SpellAuras.cpp:2027-2180`):
  - different ranks of the same spell chain do not stack;
  - DoTs and HoTs from different casters stack;
  - otherwise `spell_group` and stack rules and spell-specific rules apply.
- For effects such as speed, only the strongest applies anyway (§5.2).

### 6.3 Duration pipeline for a hostile aura on a player (`Spell.cpp:3197-3325`)
```
base   = CalcSpellDuration (DBC DurationIndex; combo-point scaling n/a)            # Object.cpp:3376-3393
d      = ApplySpellMod(SPELLMOD_DURATION, base)  (caster talents/glyphs)           # Aura::CalcMaxDuration SpellAuras.cpp:879-901
d      = min(d, PvPLimit(group))   if target is player and caster(owner) is player # §7
d      = int(d * DRmult(level))                                                   # §7 ; if 0 -> aura removed, SPELL_MISS_IMMUNE
d      = ModSpellDuration(target): AddPct(d, strongest target MECHANIC_DURATION_MOD(232/234) for the spell's mechanics),
         then AddPct(d, AURA_DURATION_BY_DISPEL mods)                             # Object.cpp:3395-3460; skipped for ATTR7_NO_TARGET_DURATION_MOD
d      = int(d * UNIT_MOD_CAST_SPEED)  if periodic-haste (aura 316 / ATTR5_SPELL_HASTE_AFFECTS_PERIODIC)
```
All values are integer milliseconds, truncated at each step.

### 6.4 Periodic ticks
Sources: `SpellAuraEffects.cpp:599-688, 926-954, 7077-7091`.
- `amplitude` is the `DBC Amplitude` after `SPELLMOD_ACTIVATION_TIME`, then multiplied by haste if periodic-haste applies. A value of 0 or less becomes 1000.
- **The first tick comes one amplitude after application**, because the timer starts at the amplitude.
- With `ATTR5_EXTRA_INITIAL_PERIOD` (0x200), the timer starts at 0. That means a tick on the next update after application, plus one extra tick.
- `totalTicks = maxDuration / amplitude` (+1 with that attribute).
- Each update: `timer -= dt; while timer <= 0 and ticks < totalTicks: ticks++, timer += amplitude, tick()`. Missed ticks are caught up and the phase does not drift.
- The last tick fires in the same update where the duration reaches 0, before the aura is removed.

### 6.5 Breaking on damage
There are two separate mechanisms.

**(a) AuraInterruptFlags** `[DBC]`, handled in `Unit::DealDamage` (`Unit.cpp:1036-1044, 1262-1263`):

| Flag | When the aura is removed |
|---|---|
| `TAKE_DAMAGE` (0x2) | on **any** non-NODAMAGE damage event, **including DoT ticks and fully absorbed hits**. The damaging spell's own ID is excepted, as are spells with `ATTR4_DAMAGE_DOESNT_BREAK_AURAS`. |
| `DIRECT_DAMAGE` (0x01000000) | only on direct or melee damage that is greater than 0 after absorb |
| `HITBYSPELL` (0x1) | when hit by any hostile spell (`Spell.cpp:3156`) |
| `MOVE`, `TURNING` | §3.3 |
| `CAST` (0x4) | removed when the unit casts (`Spell.cpp:3765-3767`) |

There is **no caster exemption**: the aura's own caster can break it.

**(b) Damage-threshold CC**, the AzerothCore model for root, stun, fear, confuse and transform auras that have DBC `ProcFlags`:
- **Threshold:** at aura creation, each such effect gets `amount = int(WarriorBaseHP(casterLevel, WotLK) / 4.75)`, which is **2652 at caster level 80**. A matching Glyph (override class script 7801) raises it by a percentage. Spells with a `PROC_TRIGGER_SPELL` aura are skipped (`SpellAuraEffects.cpp:489-523`).
- **Proc entry:** `SpellMgr::LoadSpellProcs` creates a default proc entry from DBC (`SpellMgr.cpp:1944-1999, 2159-2290`). It uses:
  - `ProcFlags` = DBC `ProcFlags`;
  - `SpellTypeMask` = DAMAGE;
  - phase = HIT;
  - `Chance` = DBC `ProcChance`;
  - `TRIGGERED_CAN_PROC`;
  - default taken-hit mask NORMAL | CRITICAL (`SpellMgr.cpp:926-938`). A fully absorbed hit does not count.
  - The "break on any damage" CC mask seen in the tests is `0x000A22A8`: taken melee auto, melee spell, ranged auto, ranged spell, NONE-class negative spell, MAGIC negative spell, and **TAKEN_PERIODIC** (`src/test/server/game/Spells/BreakableCCProcTest.cpp:263-275`). With that mask, **DoT ticks count**.
- **`CheckEffectProc`** (`SpellAuraEffects.cpp:1205-1224`) requires damage after absorb > 0. It excludes **the CC spell's own damage at application** (same spell, and the aura has not ticked down yet), so Frost Nova's own damage does not break its root. Damage from the CC caster otherwise **does** count.
- **`HandleBreakableCCAuraProc`** (`SpellAuraEffects.cpp:6908-6915`):
```
left = amount - damage ; if left <= 0: remove aura ; else amount = left
```
  The threshold is per effect and accumulates over hits.
- Which CC has which flags is all `[DBC]`. Expected from memory `[INFER]`:
  - Frost Nova, Polymorph and Fear-type spells carry proc flags, so they break after about 2652 accumulated damage.
  - Frostbite, Improved Hamstring, Deep Freeze, Charge/Intercept stun and Concussion Blow have none, so they never break on damage.
  - Any CC that also has `AuraInterruptFlags TAKE_DAMAGE` breaks on the first damage.

  **Verify every CC spell's `ProcFlags`, `ProcChance` and `AuraInterruptFlags`.**

### 6.6 AURA_STATE_FROZEN
- **Set by** any aura whose spell has a **Frost** school mask and any `MOD_STUN` or `MOD_ROOT` aura effect (`SpellInfo.cpp:2043-2049`). That covers Frost Nova, Frostbite, Deep Freeze and the Water Elemental's Freeze.
- **Not set by** a physical root such as Improved Hamstring.
- It is a target-wide flag, not per caster (`src/server/shared/SharedDefines.h:1306-1307`). It is set on apply and cleared when no aura with that state remains (`Unit.cpp:4549-4557, 4612+`).
- **Consumers:**
  - Ice Lance does ×3 damage, or ×4 with the glyph when the target's level is higher (`Unit.cpp:8380-8391`).
  - Shatter gives +17/34/50% crit (`Unit.cpp:8991-9002`).
  - Deep Freeze needs DBC `TargetAuraState = FROZEN`, checked in `SpellInfo::CheckTarget` (`SpellInfo.cpp:1850-1854`).
- `HasAuraState(state, spell, caster)` returns **true** if the caster has a `SPELL_AURA_ABILITY_IGNORE_AURASTATE` aura affecting that spell (`Unit.cpp:7434-7441`). This is how Fingers of Frost works.

### 6.7 Immunities (generic mechanism)
- Immunity auras (school, mechanic, mechanic mask, state, effect, dispel) fill `m_spellImmune[type]` (`SpellInfo.cpp:2256-2610`, `SpellAuraEffects.cpp:3940-4070`).
- At hit, effects the target is immune to are stripped. If every effect is stripped, the result is `SPELL_MISS_IMMUNE` (`Spell.cpp:3100-3121`, `Unit.cpp:9772-9900`).
- Projectiles are checked again at impact.
- With `ATTR1_IMMUNITY_PURGES_EFFECT`, applying the immunity also **removes** existing auras of that mechanic, school or aura type (`SpellInfo.cpp:2527-2592`).
- `MECHANIC_IMMUNITY_MASK` misc values 96, 1615, 1557, 1630 and 477/1733 map to the full "loss of control + snare" set (`SpellInfo.cpp:2276-2400`). The exact Bladestorm and Ice Block data is in the class document and `[DBC]`.

### 6.8 AoE target geometry (relevant to Frost Nova, Cone of Cold, Thunder Clap…)
- **Source-area enemy spells** (`TARGET_UNIT_SRC_AREA_ENEMY`): hit if `d3 ≤ radius + LeewayRadius(caster)` (`Spell.cpp:1395-1405, 9461-9478`). Player-vs-player gets no target combat reach.
- **Cone spells:** the radius also gets the caster's leeway. The target must be in front within the cone angle (`spell_cone` DB table, otherwise 24°/54°/104° by target type, default 60°; total arc), or within 2.0 yd (`Spell.cpp:1283-1310, 9516-9534`).
- **AzerothCore quirk:** `GetLeewayBonusRadius` returns **+2.66 whenever the caster's run speed is above 4.97 yd/s or it is jumping**, *whether or not it is actually moving* (`Object.cpp:1791-1813`).
  - An unslowed player's Frost Nova (10 yd `[DBC]`) therefore reaches **12.66 yd**.
  - Under a slow below 4.97 yd/s, which is 29% or more off 7.0, it reaches 10 yd.

---

## 7. Diminishing returns

### 7.1 Group assignment (`GetDiminishingReturnsGroupForSpell`, `SpellMgr.cpp:107-292`)
`triggered` means the spell was triggered **by an aura** (`m_triggeredByAuraSpell`, `Spell.cpp:3197`).
```
positive spell -> NONE ; any MOD_TAUNT effect -> TAUNT
family explicit (first match):
  MAGE:    Id 12494 Frostbite -> ROOT ; Id 55080 Shattered Barrier -> ROOT
           IconID 2939 && Visual 9963 (Deep Freeze) -> CONTROLLED_STUN
           IconID 193 (Frost Nova, Water Elemental Freeze) -> CONTROLLED_ROOT
           FamilyFlags[0] & 0x800000 (Dragon's Breath) -> DRAGONS_BREATH
  WARRIOR: FamilyFlags[0] & 0x2 (Hamstring) -> LIMITONLY
           Id 23694 Improved Hamstring -> ROOT
           FamilyFlags[0] & 0x01000000 (Charge Stun) -> CHARGE
  (other classes: see source)
mechanic fallback, in this order (GetAllEffectsMechanicMask):
  CHARM -> MIND_CONTROL ; SILENCE -> SILENCE ; SLEEP -> SLEEP
  SAPPED|POLYMORPH|SHACKLE -> DISORIENT ; KNOCKOUT (except Blast Wave icon 292) -> DISORIENT
  DISARM -> DISARM ; FEAR -> FEAR
  STUN -> triggered ? STUN : CONTROLLED_STUN
  BANISH -> BANISH
  ROOT -> triggered ? ROOT : CONTROLLED_ROOT
  HORROR -> HORROR
  else NONE          # SNARE, FREEZE, DISORIENTED (unless listed above) are never diminished
```
All groups: NONE, BANISH, CHARGE, OPENING_STUN, CONTROLLED_STUN, CONTROLLED_ROOT, CYCLONE, DISARM, DISORIENT, ENTRAPMENT, FEAR, HORROR, MIND_CONTROL, ROOT, STUN, SCATTER_SHOT, SILENCE, SLEEP, TAUNT, LIMITONLY, DRAGONS_BREATH (`src/server/shared/SharedDefines.h:3489-3512`).

### 7.2 Spells relevant to the duel
Durations are `[INFER]` typical 3.3.5 values.

| Spell | DR group | DR type | 10 s PvP cap? |
|---|---|---|---|
| Frost Nova (`8s`), Freeze | CONTROLLED_ROOT | player-only | yes (no effect at 8 s) |
| Frostbite (`5s`) | ROOT (**shared with Improved Hamstring**, Shattered Barrier) | player-only | yes |
| Deep Freeze (`5s`) | CONTROLLED_STUN (shared with Concussion Blow, Shockwave, …) | **all** | yes |
| Polymorph (`50s`) | DISORIENT | player-only | **yes, so 10 s** |
| Dragon's Breath | DRAGONS_BREATH | player-only | no |
| Charge Stun 7922 (`1.5s`) | CHARGE, if DBC FamilyFlags[0] has 0x01000000 | **all** | no |
| Intercept stun 20253 (`3s`) | CHARGE **if** it has the same family bit, else CONTROLLED_STUN `[DBC]` | all | either way |
| Improved Hamstring 23694 (`5s`) | ROOT | player-only | yes |
| Concussion Blow (`5s`), Shockwave | CONTROLLED_STUN (mechanic STUN, not aura-triggered) | all | yes |
| Intimidating Shout: fear (`8s`) and main-target "cower" stun | FEAR. FEAR is tested before STUN, so the mechanic-FEAR stun lands in FEAR too | player-only | yes |
| Hamstring (`15s`) | LIMITONLY: **no DR**, but **capped at 10 s** in PvP | none | yes |
| Frostbolt, Cone of Cold, Blizzard chill, Piercing Howl snares | NONE: no DR, no cap | none | no |
| Improved Counterspell silence (e.g. 18469 / 55021) | SILENCE | player-only | no |
| Counterspell or Pummel school lockout | not an aura, so no DR | none | n/a |
| Disarm | DISARM | player-only | no |

DR types (`SpellMgr.cpp:294-311`):
- **All units:** TAUNT, CONTROLLED_STUN, STUN, OPENING_STUN, CYCLONE, CHARGE.
- **None:** LIMITONLY, NONE.
- **Player targets only** (`DRTYPE_PLAYER`): every other group. In a 1v1 duel this makes no difference.

### 7.3 Levels, application and reset (`Unit.cpp:11353-11489`, `Spell.cpp:3197-3325`)
```
on spell hit with aura effects, target != caster (Spell.cpp:3197-3216):
    level = target.GetDiminishing(group)        # BEFORE increment
    if (type == ALL or (type == PLAYER and target is player)) and caster is player-controlled:
        target.IncrDiminishing(group)           # hitCount++ up to IMMUNE(3); new entry starts at level 2
GetDiminishing: entry missing -> L1
                if entry.stack == 0 and now - entry.hitTime > 15000: hitCount = 0 -> L1
                else level = hitCount
mult: L1 -> 1.0, L2 -> 0.5, L3 -> 0.25, L4 (IMMUNE) -> 0   ("resisted": SPELL_MISS_IMMUNE)
stack: +1 when an aura of the group is applied, -1 on removal; when it reaches 0, hitTime = now
```
- **The 15 s reset window starts when the last aura of that group is removed** (expires, breaks or is dispelled). It needs more than 15000 ms after that, and nothing in the group may be active.
- DR is tracked per target and per group, and shared across casters. Re-applying or refreshing also increments it.
- **Order** (`Unit.cpp:11393-11470`): first the cap `d = min(d, limit)` (target is a player and the caster or its owner is a player), then `d = int(d × mult)`. Both come after the caster's `SPELLMOD_DURATION` and before the target's mechanic-duration reduction (§6.3).
- **PvP limits** (`SpellMgr.cpp:324-397`):
  - **10 s** for the groups BANISH, CONTROLLED_STUN, CONTROLLED_ROOT, CYCLONE, DISORIENT, ENTRAPMENT, FEAR, HORROR, MIND_CONTROL, OPENING_STUN, ROOT, STUN, SLEEP, LIMITONLY.
  - Exceptions: Faerie Fire 40 s, Wyvern Sting 6 s, Hunter's Mark 120 s, Repentance 6 s, Banish 6 s, Curse of Tongues 12 s, Curse of Elements 120 s, Curse of Exhaustion 12 s.
  - **Not limited:** CHARGE, SILENCE, DISARM, DRAGONS_BREATH, SCATTER_SHOT, TAUNT, NONE.

---

## 8. Combat state

- **PvP reference:** player vs player combat uses a `PvPCombatReference` with a **5000 ms** timer (`Combat/CombatManager.h:88-98`, `CombatManager.cpp:129-140, 214-257`).
  - Every `SetInCombatWith` between the two refreshes it to 5000.
  - The timer counts down in the creator's `CombatManager::Update(dt)` (`CombatManager.cpp:162-176`). When it reaches 0, the reference ends for both players.
  - `UNIT_FLAG_IN_COMBAT` is cleared at once when no unsuppressed reference remains (`CombatManager.cpp:409-440`).
- **What refreshes or starts combat:**
  - **Hostile spell launch:** the **caster** enters combat, and the target is "suppressed", meaning not yet in combat (`Spell.cpp:8645-8652`).
  - **Spell impact** on the target: the target enters combat, which matters for projectiles (`Spell.cpp:2697-2698`).
  - `AtTargetAttacked`, called on every melee swing (including misses) and on spell hits (`Unit.cpp:2783`, `Spell.cpp:3038-3044`, `Unit.cpp:11213-11228`).
  - Spells with `ATTR1_NO_THREAT` or `ATTR3_SUPPRESS_TARGET_PROCS` do not start combat (`SpellInfo.cpp:1333-1336`).
- **DoT and HoT ticks do NOT refresh combat** `[CODE]`. There is no combat call in the periodic tick path or in `DealDamage` for player victims.
- **Charge window:** a mage's Frostbolt puts the warrior in combat only at impact. Until then, the warrior can still Charge.
- **Out of combat only** (`Player.cpp:1801-1848`):
  - Health regenerates every 2 s (in combat only with special auras, or while polymorphed).
  - **Rage decays by 1/s**, or 2 per 2 s tick (`Player.cpp:1928-1935`).
- **The 5-second rule is not tied to combat.**
  - `SetLastManaUse(now)` is called in `TakePower` whenever mana cost > 0, which is at **cast execution**, not cast start (`Spell.cpp:5543-5547`).
  - While `now − lastManaUse < 5000` (`Unit.cpp:13264-13267`), mana regenerates at `POWER_REGEN_INTERRUPTED_FLAT_MODIFIER` (MP5 plus the interrupt-% share of spirit regen); otherwise at the full rate (`Entities/Unit/StatSystem.cpp:939-971`).
  - Mana regenerates continuously, scaled by elapsed ms (`Player.cpp:1913-1923`). The rates themselves are in the stats document.

---

## 9. End of the duel

- **Lethal hit** (`Unit.cpp:1158-1172, 1337-1354`): if the victim is a duelist and `damage ≥ health − 1`, and the attacker is the duel opponent or something the opponent controls:
  - `damage = health − 1` (applied), then health is set to **1**;
  - both players get `CombatStopWithPets(true)`, which interrupts casts and stops attacking;
  - the loser casts emote spell 7267;
  - `DuelComplete(DUEL_WON)` runs immediately, inside the same `DealDamage` call.
- A hit fully absorbed (damage 0) never ends a duel, because `DealDamage` returns early. DoT ticks go through the same path.
- **`DuelComplete`** (`Player.cpp:6606-6712`):
  - state becomes COMPLETED;
  - the winner casts emote spell 52852;
  - the flag is removed;
  - each side's **negative** auras that the opponent applied after the duel started are removed;
  - `AttackStop` runs if the target is no longer valid.
- **Afterwards** the players are friendly. Hostile projectiles still in flight **evade** at impact (`Spell.cpp:3162-3163`).
- **Start:** the countdown lasts 3 s (`DuelHandler.cpp:42-46`, `PlayerMisc.cpp:416-427`).
- **Fleeing:** being more than 50 yd from the flag (placed at the midpoint between the players, `SpellEffects.cpp:4318-4322`) for 10 s counts as a loss (`DUEL_FLED`).

---

## 10. Server granularity and choosing a sim tick

### Server loop
- The world loop runs as fast as `MinWorldUpdateTime = 1 ms` allows.
- **Players are updated on every world tick** with that tick's diff (`Maps/MapMgr.cpp:251-299`, `Map.cpp:436-506`).
- Non-player objects (creatures, dynamic objects) get "full" map updates in steps, at most every `MapUpdateInterval = 10 ms`, using the accumulated diff.
- On a lightly loaded server, players see ticks of 10 ms or less.

### Per-tick order for one player
Sources: `Map.cpp:441-506`, `PlayerUpdates.cpp:53-330`, `Unit.cpp:510-646`.
```
WorldSession::Update        -> handle packets: CMSG_CAST_SPELL (prepare; instants resolve now), movement (UpdatePosition:
                               MOVE/TURNING-interrupt auras & channels), attack-swing on/off
Player::Update(dt):
  ProcessSpellQueue()        -> fire queued casts whose GCD/cast blocker is gone
  Unit::Update(dt):
    WorldObject::Update      -> EventProcessor: Spell::update(dt) (move-cancel check, cast timer, completion),
                                delayed projectile hits due by time, other events
    _UpdateSpells(dt)        -> auras: duration -= dt, periodic ticks, expiry removal
    combat timers; CombatManager::Update (PvP 5 s)
    swing timers -= dt (unless suspended)
    health-% aura states (20/35/75%)  -> Execute-type usability updates once per tick
    spline movement (charge/fear/confuse) & motion master
  melee swing block (§4.1)
  regen (mana continuous; HP and rage every 2000 ms)
```
- Players on the map are processed **one after another**: one player's damage changes the other's state before the other updates.
- If a map step has `t_diff == 0`, each player's packets and update are interleaved (`Map.cpp:442-455`).

### Timing model
- GCD, cooldowns and DR use **timestamps** (game time in ms).
- Cast bars, auras, periodic effects and swing timers are **countdowns by `dt`**.
- A cast started in tick N is already decremented in tick N, so it finishes within about one `dt` before the nominal time (§3.2).

### Movement
- Player positions come **only from client packets** (`MovementHandler.cpp:362-434`). The server never extrapolates them.
- The client sends packets on start, stop, turn, jump and strafe, plus heartbeats about every 0.5 s while moving `[INFER, client-side]`.
- Server-driven splines are evaluated **every** `Unit::Update` (`Unit.cpp:702-760`, comment: "update always! not every 400ms").
- The leeway rules in §3.8 and §4.2 exist to soften this network staleness.

### Spell queue (`Handlers/SpellHandler.cpp:410-438`, `PlayerUpdates.cpp:2365-2460`)
Enabled by default with a 400 ms window. When a cast request arrives:
- **Executable now** = no GCD active, the spell's cooldown has ≤ 400 ms left, and no generic spell is being cast (channels don't block). It is prepared immediately.
- **Not executable, but queueable** = GCD ≤ 400 ms left, cooldown ≤ 400 ms left, the current cast has ≤ 400 ms left, and no other queued request in the same spell category. It is queued and fired at the start of the first `Player::Update` where it becomes executable.
- **Neither** = it goes through the normal prepare path and fails.
- Quirk: a request queued with up to 400 ms of **spell cooldown** left can fire and then fail with `NOT_READY`.

There is **no spell batching** anywhere in AzerothCore (a grep finds no batching code).

### Sim tick recommendation
- **20 ms** matches the server closely.
- **50 ms is acceptable.** Expected error: swing periods round up to multiples of 50 ms (for example a 3.272 s hasted swing becomes 3.30 s). Casts, GCDs and ticks shift by at most 50 ms.
- To mirror the code exactly at any `dt`:
  - process actions at the start of the tick, then decrement cast, aura and swing timers by `dt` in that same tick;
  - store GCDs and cooldowns as timestamps;
  - run actions queued during the last 400 ms of a GCD or cast at the first tick where it ends;
  - re-check melee every 100 ms when the swing is ready but out of range or facing.

---

## Appendix A: DBC fields to extract for each spell used (Spell.dbc, 3.3.5a build 12340)
- `CastingTimeIndex` (gives SpellCastTimes `CastTime`), `DurationIndex` (SpellDuration `[0]` base and `[2]` max), `RangeIndex` (SpellRange `RangeMin` and `RangeMax` for hostile and friendly, and `Flags`), and `EffectRadiusIndex[i]` (SpellRadius).
- `RecoveryTime`, `CategoryRecoveryTime`, `Category`, `StartRecoveryCategory`, `StartRecoveryTime`.
- `InterruptFlags`, `AuraInterruptFlags`, `ChannelInterruptFlags`, `FacingCasterFlags`, `PreventionType`, `DmgClass`, `SchoolMask`, `Mechanic` and `EffectMechanic[i]`, `Dispel`.
- `Attributes` through `AttributesEx7`, especially: `ATTR0_IS_ABILITY`, `ATTR0_NOT_IN_COMBAT_ONLY_PEACEFUL`, `ATTR0_COOLDOWN_ON_EVENT`, `ATTR1_IMMUNITY_PURGES_EFFECT`, `ATTR1_AURA_UNIQUE`, `ATTR2_DO_NOT_RESET_COMBAT_TIMERS`, `ATTR5_ALLOW_WHILE_STUNNED`, `ATTR5_EXTRA_INITIAL_PERIOD`, `ATTR6_NO_PUSHBACK`, `ATTR6_DOESNT_RESET_SWING_TIMER_IF_INSTANT`.
- `Speed` (projectile and charge), `StackAmount`, `ProcFlags`, `ProcChance`, `ProcCharges`.
- `Effect[i]`, `EffectApplyAuraName[i]`, `EffectAmplitude[i]`, `EffectMiscValue[i]`, `EffectTriggerSpell[i]`, `ImplicitTargetA/B[i]`.
- `SpellFamilyName`, `SpellFamilyFlags[3]`, `SpellIconID` and `SpellVisual[0]` (used by the DR mapping), `CasterAuraState`, `TargetAuraState`.
- AzerothCore also applies overrides from `Spells/SpellInfoCorrections.cpp` (for example 7922 gets `ATTR0_NO_ACTIVE_DEFENSE`; 20252 and 20253 attribute fixes; non-family charge spells with `Speed = 0` get 42), and from these DB tables: `spell_proc`, `spell_custom_attr`, `spell_group(_stack_rules)`, `spell_cone`, `spell_bonus_data`.

## Appendix B: Ambiguities and AzerothCore quirks to decide on
1. **Melee-ability range** = 6.0 yd, or 10.66 yd when both are moving. This assumes SpellRange ID 2 has `RangeMax = 5`. It is 1 yd more than auto-attack (5.0 / 7.66). It is AzerothCore-specific: TrinityCore and retail-like behavior give 5.0 / 7.66 for both.
2. **Charge:** the stun is applied **at cast** (TRIGGER_SPELL runs at launch). This assumes Charge's effect is TRIGGER_SPELL 7922 with stun `Speed = 0` `[DBC]`. The travel speed is the DBC Speed capped at 28 yd/s.
3. **Breakable CC** uses an accumulated **2652**-damage threshold for every CC that has DBC `ProcFlags`, including Polymorph if it has proc flags. Behavior per spell depends on `ProcFlags`, `ProcChance` and `AuraInterruptFlags`. Verify each CC spell.
4. **AoE and dest-range leeway (+2.66)** applies whenever the caster's run speed is above 4.97 yd/s, even when it is standing still (§6.8).
5. **DoT ticks do not keep PvP combat alive**, so combat drops 5 s after the last direct hostile action.
6. **Intercept stun DR group** depends on its `SpellFamilyFlags[0] & 0x01000000` `[DBC]`.
7. **Blink** can stop about 2 yd short through the float "overdistance" quirk.
8. **GCD bucket:** the bucket is keyed by `StartRecoveryCategory`, including 0 (§1).
9. **Spell queue:** a request can fire with up to 400 ms of cooldown left and then fail.
10. **Strafe and backpedal combinations and the client heartbeat cadence** are client-side behavior and are not verifiable in this repo.
