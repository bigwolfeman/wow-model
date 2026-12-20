# Extending the ruleset

Everything class-specific lives in `data/rules/wotlk335/<class>.json`. The C++ core only knows generic
**effects**, **aura effects**, **procs** and a couple of named scripts. Most additions are pure data.
`python tools/validate.py` and `python -m pytest tests/python` tell you if something broke. The
dashboard's "Compiled spells" table shows the effective numbers after talents are applied.

## Add an ability

1. Look up the spell's 3.3.5a data (`docs/research/<class>.md` covers the existing kits). Record the values
   at level 80: base points, die sides, coefficient, cast time, cooldown, cost, range, duration, and the
   SpellCategory id (`Category` column). The spell queue holds one pending request per category, so
   spells that share a category, including the default 0, can't be queued together.
2. Add a spell entry:
   ```json
   {"key": "cone_of_cold", "name": "Cone of Cold", "wow_id": 42931, "category": 50, "school": "frost", "defense": "magic",
    "cooldown_ms": 10000, "gcd_ms": 1500, "power": "mana", "cost_pct_base": 25, "range": [0, 0],
    "flags": ["HASTE_GCD", "NO_TARGET", "FOF_CONSUMER"],
    "effects": [
      {"type": "SCHOOL_DAMAGE", "target": "ENEMY_AOE", "radius": 10, "base": [707, 773], "coef": 0.2036},
      {"type": "APPLY_AURA", "target": "ENEMY_AOE", "radius": 10, "aura": "coc_chill"}]}
   ```
   Effect types: `SCHOOL_DAMAGE`, `WEAPON_DAMAGE` (normalized weapon damage × `value` + `base`),
   `APPLY_AURA`, `CHARGE`, `LEAP`, `ENERGIZE`, `REMOVE_MECHANIC`. Targets: `ENEMY`, `SELF`, `ENEMY_AOE`.
   Cone abilities can start as `ENEMY_AOE`; a facing-cone target type is a small engine addition.
3. Add any auras it applies (see below), and add its key to `"slots"` (16 per class at most) so agents
   can press it.
4. Spell flags you will need:

   | Flag | Use |
   |---|---|
   | `REQ_FACING` | needs the target in the front 180° |
   | `MELEE_RANGE` | uses AzerothCore's melee-ability reach |
   | `HASTE_GCD` | hasted GCD (spells, not warrior abilities) |
   | `NO_TARGET` | self-centred |
   | `USABLE_STUNNED` | castable while stunned |
   | `REQ_OUT_OF_COMBAT` | out of combat only |
   | `NOT_WHILE_ROOTED` | fails while rooted |
   | `REQ_ENABLED` | needs an `ENABLE_SPELL` aura, e.g. the Overpower window |
   | `NO_AVOID` | can't be dodged or parried |
   | `TRIPLE_VS_FROZEN` | ×3 damage vs a frozen target |
   | `FOF_CONSUMER` | benefits from and spends Fingers of Frost |
   | `TORMENT` | Torment the Weak bonus vs a target with a `SNARE`-mechanic aura (checked at launch) |
   | `REQ_TARGET_FROZEN` | target must be frozen, e.g. Deep Freeze |

## Add an aura

```json
{"key": "coc_chill", "name": "Cone of Cold", "wow_id": 42931, "duration_ms": 8000, "school": "frost",
 "mechanic": ["SNARE"], "flags": ["DEBUFF", "CHILL"], "dr": null, "pvp_cap_ms": 0,
 "effects": [{"type": "MOD_SPEED_PCT", "value": -50}]}
```

| Field | Values |
|---|---|
| Aura effects | `MOD_SPEED_PCT`, `ROOT`, `STUN`, `FROZEN` (state used by Shatter / Ice Lance / Deep Freeze), `SILENCE`, `PERIODIC_DAMAGE` (`value` = base over the whole duration, `coef` = spell power / AP coefficient), `PERIODIC_HEAL_PCT`, `PERIODIC_ENERGIZE`, `MOD_DMG_DONE_PCT`, `MOD_MAGIC_DMG_DONE_PCT`, `MOD_DMG_TAKEN_PCT` (physical, non-stacking), `MOD_BLEED_TAKEN_PCT`, `MOD_HEAL_TAKEN_PCT`, `MOD_SPELL_CRIT_PCT` (per spell; spent if the aura has charges), `MOD_SPELL_CRIT_TAKEN_PCT` (per stack), `MOD_ATTACK_SPEED_PCT`, `MECHANIC_IMMUNITY`, `ENABLE_SPELL`, `FOF`, `PROC` |
| Flags | `DEBUFF`, `HIDDEN` (talent holders; not in observations), `BREAK_ON_DAMAGE` (with `break_threshold`; 2652 is AzerothCore's level-80 value), `CHILL` (triggers Frostbite), `BLEED` (ignores armor; Trauma), `ROLLING` (Deep Wounds style), `IGNORE_DMG_MODS` (DBC `SPELL_ATTR6_IGNORE_CASTER_DAMAGE_MODIFIERS`: ticks skip mechanic damage-taken mods such as Trauma) |
| Mechanics | `SNARE`, `ROOT`, `STUN`, `BLEED`, `FREEZE`, ... Use the DBC spell or effect mechanic: Torment the Weak looks for `SNARE` and Second Wind for `ROOT`/`STUN` |
| DR groups | `CTRL_STUN`, `CTRL_ROOT`, `RAND_ROOT`, `CHARGE`, `RAND_STUN`, `INCAP`, `FEAR`, `SILENCE` |

Use `pvp_cap_ms: 10000` for the groups AzerothCore caps (docs/research/mechanics_time_move_auras.md §7).

## Add a talent

Static talents are **baked** at compile time with modifiers:

```json
{"name": "Ice Floes", "rank": "3/3", "mods": [{"spell": "frost_nova", "field": "cooldown_ms", "mul": 0.8}]}
```

Mods on the same field are combined the way `Player::ApplySpellMod` does (Player.cpp:10021-10100), so
the order of talents in the file doesn't matter:

- flat mods (`add`) sum; percent mods (`mul`) add up as `1 + Σ(mul − 1)`, except `dmg_mult`
  (SPELLMOD_DAMAGE/DOT), where they multiply;
- `cast_ms`, `duration_ms`, `cost` and `cost_pct_base` become `(base + flat) × mul` (never below 0);
  every other field becomes `base × mul + flat`;
- `set` replaces the value immediately, and `class_stat` mods apply in file order.

For example, Juggernaut (+5 s) with a −7% cooldown glyph on Charge gives 15 × 0.93 + 5 = 18.95 s.

| Key | Values |
|---|---|
| Selectors | `spell`, `spells`, `school` (every class spell of that school), `aura`, `auras`, `proc`, `class_stat` |
| Fields | any JSON path of the entry, e.g. `cast_ms`, `cooldown_ms`, `cost`, `cost_pct_base`, `gcd_ms`, `range.1`, `dmg_mult`, `crit_bonus`, `crit_dmg_bonus_pct`, `effects.0.coef`, `effects.0.base` (adds to both ends), `effects.1.radius`, `duration_ms`, `flags` (`set`) |

Conditional or random talents become **procs** on a hidden passive aura listed in `"passives"`:

```json
{"key": "wrecking_crew", "events": ["WHITE", "YELLOW"], "require": ["DEAL_CRIT"], "chance": 100,
 "icd_ms": 0, "action": "APPLY_AURA_SELF", "aura": "wrecking_crew_enrage"}
```

| Key | Values |
|---|---|
| Events | `DEAL_HIT`, `DEAL_CRIT`, `WHITE`, `YELLOW`, `SPELL`, `PERIODIC_TICK`, `APPLY_AURA`, `DODGED`, `TAKE_DAMAGE`, `CAST`, `CC_TAKEN` (a hostile aura with a root or stun mechanic landed, triggered ones included) |
| Filters | `spells`, `auras`, `aura_flags`, `cond` (`TARGET_CASTING`, `NOT_FROM_PROC`: use it for auras without DBC `SPELL_ATTR3_CAN_PROC_FROM_PROCS`) |
| Actions | `APPLY_AURA_SELF`, `APPLY_AURA_TARGET`, `SCRIPT` (`DEEP_WOUNDS`) |

## Change gear

Edit the class `"loadout"`: base stats, item stat totals (or a list of items), buffs, `stat_pct`,
`talent_stats`, `crit_dmg_bonus_pcts`, weapon, `speed_mult`. `python/duelgym/stats.py` applies the
AzerothCore formulas. Pin the expected sheet in `tests/python/test_duelgym.py`.

## When the engine needs something new

Add the enum to `DUEL_ENUM_LIST` in `src/duelcore.h`; Python picks it up by name. Implement it in
`src/combat.cpp` and add a C test in `tests/test_engine.cpp`. If a struct changes:

1. bump `DUEL_ABI_VERSION` (`src/duelcore.h` and `python/duelgym/core.py`);
2. mirror the struct in `core.py`;
3. add the field to `DUEL_LAYOUT_LIST` in `src/engine.cpp`.

On load, `core.py` compares every field offset with the C `offsetof`, so a missed or reordered field
fails immediately instead of reading garbage.
