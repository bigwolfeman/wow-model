"""Ruleset compiler: data/rules/<set>/*.json -> core.Ruleset (ctypes).

The data files hold *base* 3.3.5a values (spell ranks, aura durations, proc
chances) plus a class build (talents as declarative modifiers, loadout stats).
Static talent effects are baked here, once:

    spells/auras  --talent mods-->  effective defs  --pack-->  Ruleset

Runtime-conditional effects (procs, frozen checks, DR ...) stay in the C core.

Talent modifier syntax. Spell/aura mods are grouped per field and combined the way
Player::ApplySpellMod does: flat mods add up; percent mods ("mul") add up as 1 + sum(mul - 1),
except damage (dmg_mult), which multiplies; cast time, duration and cost are (base + flat) * mul,
everything else base * mul + flat. "set" applies immediately; class_stat mods apply in file order:
    {"spell": "frostbolt", "field": "cast_ms", "add": -300}
    {"spells": ["frostbolt", "ice_lance"], "field": "dmg_mult", "mul": 1.06}
    {"school": "frost", "field": "crit_dmg_bonus_pct", "add": 100}
    {"aura": "frostbolt_chill", "field": "effects.0.value", "add": -10}
    {"class_stat": "spell_crit_vs_frozen", "add": 50}
Fields address the JSON entry; "effects.N.base" adds to both ends of [min, max].

Shared entries (PvP trinket, arena Shadow Sight, racials) live in the optional "common" file of
ruleset.json; classes refer to them as "common:<key>".

Named values in the data (ABI 5):
  spell "target": "enemy" | "friendly" | "any" (ABI 9)  -> flags2 FRIENDLY / ANY_TARGET (which target slots it takes)
  spell "stances": ["battle", "defensive", "berserker"]   -> stance_mask
  spell "cd_groups": ["frost"], "cd_category": "pvp_trinket", "cd_category_ms": 120000
  effect "dispel": ["magic", "poison"], "groups": ["frost"], "stance": "battle", "spell": "<key>"
  aura effect "schools": ["frost", ...] (empty = all), "stance", "hands": ["main", "off"], "spell"
  aura "dispel": "magic" | "poison" ...
  ABI 10 (healing framework): spell "excl_target_aura" (ExcludeTargetAuraSpell), "range_enemy" (range at a foe when it
  differs), "pushback_red_pct" (Healing Focus), "tgt_aura" + "tgt_aura_own" / "tgt_aura_crit" / "tgt_aura_dmg_pct"
  (a bonus against a target carrying that aura: Glyph of Smite, Renewed Hope); effect "side": "friend" | "enemy"
  (Penance's two channels); aura "absorb_prio" (absorb order, higher first). A "coef" talent mod is (base + add) * mul
  like AzerothCore's Power Word: Shield bonus ((0.8068 + Borrowed Time 0.40) * Improved PW:S 1.15).
  ABI 11 (control, dispels, counters): spell "max_targets" (MaxAffectedTargets); aura "dmg_class" ("magic" | "melee" |
  "ranged" | "none": the DBC DmgClass of its spell, read by Cloak of Shadows) and "dispel_resist" (the % its class's
  talents take off a dispel or steal of it: Silent Resolve, Arcane Subtlety; it counts while a unit of that class is
  the caster); class "healer": true and "vs_healer": {"from": <passive>, "to": <aura>} (the passive swapped against an
  enemy team with a healer, decided at reset: the rogue's Wound Poison); effect target "ENEMY_AOE_OTHER" (an area
  effect that skips the explicit target).
  ABI 17 (vanilla 1.12.1 rules, docs/research/vanilla1121-shadow-arms-spec.md): globals "rule_flags": ["MELEE_SKILL",
  ...] (RF_* names), the server grid (server_tick_ms, map_update_ms, session_latency_ms, input_delay_ms) and the
  eval bots' cadence (bot_period_ms, bot_reaction_ms); spell "stances_not" (forms it cannot be cast in: Shadowform)
  and "binary" (true / false overrides the IsBinarySpell rule,
  which is computed when RF_SPELL_RESIST is on); aura "break_chance_div" (fear: break chance = damage / div); aura
  effects MECHANIC_RESIST_PCT ("misc_mechanics"), HEAL_CASTER_ON_DMG / MOD_SCHOOL_DMG_DONE_PCT / MOD_DMG_DONE_FLAT
  ("schools"), LEECH_PCT, MOD_ARMOR_FLAT; the class sheet's weapon_skill, defense_skill, resist, spell_hit_school and
  spell_power_school come from stats.compute_stats (the vanilla branch). compile_ruleset(globals_override={...}) changes
  globals for one compile (the trainer's knobs: latency, server grid).
  ABI 18: effect "POWER_BURN" ("power": the power type it burns, "base": the burn, "value": damage per point burned:
  Mana Burn); spell "hit_bonus" (% less miss chance for that spell: a talent's class mask, Shadow Focus).
"""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from . import core
from .stats import compute_stats

REPO = Path(__file__).resolve().parents[2]
RULES_DIR = REPO / "data" / "rules"

SCHOOLS = {"physical": 0, "holy": 1, "fire": 2, "nature": 3, "frost": 4, "shadow": 5, "arcane": 6}
POWERS = {"mana": 0, "rage": 1, "energy": 3, "none": 15}
DEFENSES = {"magic": 0, "melee": 1, "none": 2}
STANCES = {"battle": 0, "defensive": 1, "berserker": 2, "shadowform": 3}   # ABI 17: Shadowform (form 28)
DISPELS = {"none": 0, "magic": 1, "curse": 2, "disease": 3, "poison": 4, "enrage": 9}
DMG_CLASSES = {"none": 0, "magic": 1, "melee": 2, "ranged": 3}   # Spell.dbc DmgClass (ABI 11)
WEAPONS = {"none": 0, "dagger": 1, "sword": 2, "axe": 3, "mace": 4, "fist": 5, "polearm": 6, "staff": 7}
HANDS = {"main": 1, "off": 2, "ranged": 4}


@dataclass
class Manifest:
    """Index <-> key maps of a compiled ruleset (for bots, viewer, reports)."""
    spells: list[dict] = field(default_factory=list)
    auras: list[dict] = field(default_factory=list)
    procs: list[dict] = field(default_factory=list)
    classes: list[dict] = field(default_factory=list)
    stances: list[str] = field(default_factory=list)   # display name per STANCES index (the aura that sets it)

    def spell_index(self, key: str) -> int:
        return next(i for i, s in enumerate(self.spells) if s["key"] == key)

    def aura_index(self, key: str) -> int:
        return next(i for i, a in enumerate(self.auras) if a["key"] == key)

    def class_index(self, key: str) -> int:
        return next(i for i, c in enumerate(self.classes) if c["key"] == key)

    def to_json(self) -> dict:
        return {"spells": self.spells, "auras": self.auras, "procs": self.procs, "classes": self.classes}


def _flags(names, prefix, E):
    v = 0
    for n in names or []:
        v |= E[f"{prefix}_{n}"]
    return v


def _school_mask(names):
    m = 0
    for n in names or []:
        m |= 1 << SCHOOLS[n]
    return m


def _get(obj, path):
    for p in path.split("."):
        obj = obj[int(p)] if isinstance(obj, list) else obj[p]
    return obj


def _set(obj, path, value):
    parts = path.split(".")
    for p in parts[:-1]:
        obj = obj[int(p)] if isinstance(obj, list) else obj.setdefault(p, {})
    last = parts[-1]
    if isinstance(obj, list):
        obj[int(last)] = value
    else:
        obj[last] = value


# ApplySpellMod: (base + flat) * mul for these ops, base * mul + flat for the rest
_FLAT_FIRST = {"cast_ms", "duration_ms", "cost", "cost_pct_base", "coef"}
# SPELLMOD_DAMAGE / SPELLMOD_DOT percent mods multiply with each other
_MULTIPLICATIVE = {"dmg_mult"}


def _combine_mods(cur, field, mods):
    flat = sum(m.get("add", 0) for m in mods)
    if field.split(".")[-1] in _MULTIPLICATIVE:
        mul = math.prod(m.get("mul", 1) for m in mods)
    else:
        mul = 1 + sum(m.get("mul", 1) - 1 for m in mods)
    first = field.split(".")[-1] in _FLAT_FIRST

    def one(x):
        if first:
            return (x + flat) * mul if x + flat > 0 else 0
        return x * mul + flat
    if isinstance(cur, list):
        return [one(x) for x in cur]
    return one(cur)


def _apply_op(cur, mod):
    if "set" in mod:
        return copy.deepcopy(mod["set"])

    def one(x):
        x = x + mod.get("add", 0)
        return x * mod.get("mul", 1)
    if isinstance(cur, list):
        return [one(x) for x in cur]
    return one(cur)


SPELL_DEFAULTS = dict(cooldown_ms=0, cast_ms=0, gcd_ms=1500, range=[0, 0], speed=0.0, flags=[], dmg_mult=1.0, category=0,
                      crit_bonus=0.0, crit_dmg_bonus_pct=0.0, cost=0, cost_pct_base=0.0, defense="magic",
                      school="physical", power="none", effects=[], stances=[], cd_groups=[], cd_category=None,
                      cd_category_ms=0, flags2=[], prevention=None, excl_aura=None, req_aura=None, schools=None,
                      target="enemy", excl_target_aura=None, range_enemy=0.0, pushback_red_pct=0.0, tgt_aura=None,
                      tgt_aura_own=False, tgt_aura_crit=0.0, tgt_aura_dmg_pct=0.0, max_targets=0, stances_not=[],
                      binary=None, hit_bonus=0.0)
# Spell.dbc PreventionType: what silence (and school lockouts) or pacify block. Default: silence for
# non-physical spells, pacify for physical abilities; "prevention": "none" for e.g. the PvP trinket.
PREVENTIONS = {"none": [], "silence": ["PREV_SILENCE"], "pacify": ["PREV_PACIFY"]}
# ABI 9: which explicit targets a targeted spell takes (SpellInfo::CheckExplicitTarget): "enemy" (the default),
# "friendly" (the caster or an ally: heals, Power Word: Shield), "any" (Penance, Dispel Magic). Spells with
# NO_TARGET take any target slot. Effects aimed at the target use "target": "ENEMY" or "FRIEND".
TARGET_SIDES = {"enemy": [], "friendly": ["FRIENDLY"], "any": ["ANY_TARGET"]}
AURA_DEFAULTS = dict(duration_ms=0, period_ms=0, max_stacks=1, charges=0, dr=None, mechanic=[], flags=[],
                     school="physical", pvp_cap_ms=0, effects=[], break_threshold=0.0, dispel="none", absorb_prio=0,
                     dmg_class="none", dispel_resist=0, break_chance_div=0.0)
# globals that are compiled from names rather than copied
_GLOBAL_REFS = {"orb_aura"}


# A short tag per aura effect type, to tell apart two visible auras of one class that share a name (Mind Flay's DoT and
# its snare, Intimidating Shout's cower and its fear): the viewer shows "Mind Flay (snare)".
_EFFECT_TAGS = {"STUN": "stun", "FEAR": "fear", "ROOT": "root", "SILENCE": "silence", "CONFUSE": "confuse",
                "DISARM": "disarm", "PERIODIC_DAMAGE": "DoT", "PERIODIC_HEAL": "HoT", "MOD_HEAL_TAKEN_PCT": "healing taken",
                "MOD_ATTACK_POWER": "attack power", "MOD_DMG_DONE_FLAT": "damage done", "ABSORB": "shield",
                "PROC": "proc", "ENABLE_SPELL": "window", "MOD_ATTACK_SPEED_PCT": "attack speed"}


def _aura_tag(a: dict) -> str:
    for ef in a.get("effects", []):
        t = ef["type"]
        if t == "STUN" and "FEAR" in a.get("mechanic", []):
            return "cower"   # Intimidating Shout's main target (20511: a stun aura with mechanic fear)
        if t == "MOD_SPEED_PCT":
            return "snare" if float(ef.get("value", 0)) < 0 else "speed"
        if t in _EFFECT_TAGS:
            return _EFFECT_TAGS[t]
    if a.get("mechanic"):
        return str(a["mechanic"][0]).lower()
    return (a["effects"][0]["type"].lower().replace("_", " ") if a.get("effects") else a["key"])


def _tag_twin_auras(entries: list[dict], auras: list[dict]) -> None:
    """Adds "tag" to each visible aura whose class has another visible aura of the same name (see _EFFECT_TAGS)."""
    groups: dict[tuple, list[int]] = {}
    for i, m in enumerate(entries):
        if not m["hidden"]:
            groups.setdefault((m["class"], m["name"]), []).append(i)
    for idx in groups.values():
        if len(idx) < 2:
            continue
        tags = [_aura_tag(auras[i]) for i in idx]
        for i, t in zip(idx, tags):
            entries[i]["tag"] = t if tags.count(t) == 1 else entries[i]["key"].replace("_", " ")


# The server and bot timing globals a training run may change per run (Hydra sim.globals_override; ABI 17). Every one
# is 0 or a no-op in wotlk335. A run's override goes into its checkpoint config and its replays' header.
TRAINER_GLOBALS = ("session_latency_ms", "input_delay_ms", "server_tick_ms", "map_update_ms", "bot_period_ms",
                   "bot_reaction_ms", "obs_hp_norm")


def check_trainer_globals(override) -> dict:
    """A plain dict copy of a run's sim.globals_override; raises KeyError on a key outside TRAINER_GLOBALS."""
    d = {str(k): v for k, v in dict(override or {}).items()}
    bad = sorted(set(d) - set(TRAINER_GLOBALS))
    if bad:
        raise KeyError(f"sim.globals_override: unknown keys {bad}; known: {list(TRAINER_GLOBALS)}")
    return d


def default_timing(name: str) -> dict:
    """The decision timing a ruleset runs at unless a caller says otherwise (ruleset.json "timing": tick_ms,
    frame_skip); {} = the DuelCore defaults (upstream: 50 ms ticks, frame skip 2). vanilla1121: 50 ms, frame skip 1."""
    rs = json.loads((RULES_DIR / name / "ruleset.json").read_text(encoding="utf-8"))
    return {k: int(v) for k, v in (rs.get("timing") or {}).items() if not k.startswith("_")}


def load_rule_set(name: str = "wotlk335") -> dict:
    d = RULES_DIR / name
    rs = json.loads((d / "ruleset.json").read_text(encoding="utf-8"))
    rs["_dir"] = d
    rs["_globals"] = json.loads((d / rs.get("globals", "globals.json")).read_text(encoding="utf-8"))
    rs["_common"] = None
    if rs.get("common"):
        cm = json.loads((d / rs["common"]).read_text(encoding="utf-8"))
        cm["key"] = "common"
        rs["_common"] = cm
    rs["_classes"] = []
    for cf in rs["classes"]:
        cd = json.loads((d / cf).read_text(encoding="utf-8"))
        cd["_file"] = cf
        rs["_classes"].append(cd)
    return rs


# IsBinarySpell (Spells/SpellMgr.h:696-750): effects that never count (dummy, trigger)
_BINARY_SKIP = {"TRIGGER_SPELL", "DUMMY", "SCRIPT"}
_DIRECT_DAMAGE = {"SCHOOL_DAMAGE", "WEAPON_DAMAGE"}
_DOT_AURAS = {"PERIODIC_DAMAGE", "LEECH_PCT"}


def _is_binary(s: dict, aura_of) -> bool:
    """Pre-WotLK IsBinarySpell (SpellMgr.h:696-750): binary when every counted effect is a non-damage effect, or an
    aura, or every damage effect is a DoT, or a non-damage effect lands on the target of a direct damage effect
    (Frostbolt). Effects at the caster do not count against an enemy spell."""
    valid = [ef for ef in s["effects"] if ef["type"] not in _BINARY_SKIP and ef.get("target", "ENEMY") != "SELF"]
    if not valid:
        return False

    def is_dot(ef):
        if ef["type"] != "APPLY_AURA" or not ef.get("aura"):
            return False
        return any(ae["type"] in _DOT_AURAS for ae in aura_of(ef["aura"])["effects"])
    aura = [ef["type"] == "APPLY_AURA" for ef in valid]
    dmg = [ef["type"] in _DIRECT_DAMAGE or is_dot(ef) for ef in valid]
    if not any(dmg) or all(aura):
        return True
    direct = [ef for ef, d in zip(valid, dmg) if d and ef["type"] in _DIRECT_DAMAGE]
    if not direct:
        return True   # every damage effect is a DoT
    nondmg_targets = {ef.get("target", "ENEMY") for ef, d in zip(valid, dmg) if not d}
    return any(ef.get("target", "ENEMY") in nondmg_targets for ef in direct)


def compile_ruleset(name: str = "wotlk335", data: dict | None = None, globals_override: dict | None = None):
    """Returns (core.Ruleset, Manifest, report_rows). globals_override replaces globals by name for this compile
    (ABI 17: the trainer's latency / server-grid knobs); unknown names raise."""
    E = core.enums()
    data = data or load_rule_set(name)
    if globals_override:
        known = {f for f, _ in core.GLOBAL_FIELDS} | set(data["_globals"])
        bad = sorted(set(globals_override) - known)
        if bad:
            raise KeyError(f"globals_override: unknown globals {bad}")
        data = {**data, "_globals": {**data["_globals"], **copy.deepcopy(globals_override)}}
    classes = data["_classes"]
    sources = ([data["_common"]] if data.get("_common") else []) + classes

    # ---- global registries (prefix keys by class / "common") ----
    spells, auras, procs = [], [], []
    for cd in sources:
        ck = cd["key"]
        for s in cd.get("spells", []):
            e = {**copy.deepcopy(SPELL_DEFAULTS), **copy.deepcopy(s)}
            e["_class"] = ck
            e["_gkey"] = f"{ck}:{s['key']}"
            spells.append(e)
        for a in cd.get("auras", []):
            e = {**copy.deepcopy(AURA_DEFAULTS), **copy.deepcopy(a)}
            e["_class"] = ck
            e["_gkey"] = f"{ck}:{a['key']}"
            auras.append(e)
        for p in cd.get("procs", []):
            e = copy.deepcopy(p)
            e["_class"] = ck
            e["_gkey"] = f"{ck}:{p['key']}"
            procs.append(e)
    if len(spells) > core.MAX_SPELLS or len(auras) > core.MAX_AURAS or len(procs) > core.MAX_PROCS:
        raise ValueError(f"ruleset exceeds core capacities: {len(spells)} spells, {len(auras)} auras, {len(procs)} procs")
    sidx = {e["_gkey"]: i for i, e in enumerate(spells)}
    aidx = {e["_gkey"]: i for i, e in enumerate(auras)}
    pidx = {e["_gkey"]: i for i, e in enumerate(procs)}

    def ref(table, ck, key, what):
        if key is None:
            return -1
        g = key if ":" in key else f"{ck}:{key}"
        if g not in table:
            raise KeyError(f"unknown {what} '{key}' (class {ck})")
        return table[g]

    # named cooldown groups (bits) and categories (ids), shared by the whole ruleset
    cd_group_bits: dict[str, int] = {}
    cd_category_ids: dict[str, int] = {}

    def group_bits(names):
        b = 0
        for n in names or []:
            if n not in cd_group_bits:
                if len(cd_group_bits) >= 32:
                    raise ValueError("more than 32 cooldown groups")
                cd_group_bits[n] = 1 << len(cd_group_bits)
            b |= cd_group_bits[n]
        return b

    # ---- stats + talents per class ----
    class_stats = {}
    for cd in classes:
        ck = cd["key"]
        st = compute_stats(cd, data["_globals"])
        pending = {}   # (id(target), field) -> (target, field, [mods]) in first-seen order
        for t in cd.get("talents", []):
            for m in t.get("mods", []):
                if "class_stat" in m:
                    st[m["class_stat"]] = _apply_op(st.get(m["class_stat"], 0.0), m)
                    continue
                targets = []
                if "spell" in m:
                    targets = [spells[ref(sidx, ck, m["spell"], "spell")]]
                elif "spells" in m:
                    targets = [spells[ref(sidx, ck, k, "spell")] for k in m["spells"]]
                elif "school" in m:   # a school-wide talent; pet spells (Waterbolt ...) are not the mage's
                    targets = [s for s in spells if s["_class"] == ck and s["school"] == m["school"] and not s.get("pet")]
                elif "aura" in m:
                    targets = [auras[ref(aidx, ck, m["aura"], "aura")]]
                elif "auras" in m:
                    targets = [auras[ref(aidx, ck, k, "aura")] for k in m["auras"]]
                elif "proc" in m:
                    targets = [procs[ref(pidx, ck, m["proc"], "proc")]]
                for tgt in targets:
                    if "set" in m:
                        _set(tgt, m["field"], _apply_op(_get(tgt, m["field"]), m))
                    else:
                        pending.setdefault((id(tgt), m["field"]), (tgt, m["field"], []))[2].append(m)
        for tgt, fld, mods in pending.values():
            _set(tgt, fld, _combine_mods(_get(tgt, fld), fld, mods))
        class_stats[ck] = st

    # ---- pack ----
    R = core.Ruleset()
    R.n_spells, R.n_auras, R.n_procs, R.n_classes = len(spells), len(auras), len(procs), len(classes)
    g = data["_globals"]
    for fname, ftype in core.GLOBAL_FIELDS:
        if fname.startswith("pad"):
            continue
        if fname in _GLOBAL_REFS:
            key = g.get(fname)
            setattr(R.g, fname, ref(aidx, "common", key, "aura") if key else -1)
            continue
        v = g.get(fname, 0)
        if fname == "rule_flags" and isinstance(v, list):   # ABI 17: names of RF_* switches
            v = _flags(v, "RF", E)
        if fname == "dr_mult":
            for i in range(4):
                R.g.dr_mult[i] = float(v[i])
        else:
            setattr(R.g, fname, v)

    rule_flags = int(R.g.rule_flags)
    man = Manifest()
    report = []
    for i, s in enumerate(spells):
        ck = s["_class"]
        st = class_stats.get(ck, {"base_mana": 0.0})
        sd = R.spells[i]
        sd.wow_id = int(s.get("wow_id", 0))
        sd.school = SCHOOLS[s["school"]]
        sd.defense = DEFENSES[s["defense"]]
        sd.cast_ms = max(0, int(round(s["cast_ms"])))
        sd.cooldown_ms = max(0, int(round(s["cooldown_ms"])))
        sd.gcd_ms = max(0, int(round(s["gcd_ms"])))
        sd.power_type = POWERS[s["power"]]
        cost = s["cost"]
        if s.get("cost_pct_base"):
            cost = math.floor(st["base_mana"] * s["cost_pct_base"] / 100.0)
        sd.cost = max(0, int(cost))
        sd.range_min, sd.range_max = float(s["range"][0]), float(s["range"][1])
        flags = list(s["flags"])
        if (any(ef.get("target", "ENEMY") in ("ENEMY", "ENEMY_AOE", "ENEMY_AOE_OTHER") for ef in s["effects"])
                and "HOSTILE" not in flags):
            flags.append("HOSTILE")
        sd.flags = _flags(flags, "SF", E)
        prev = s["prevention"] or ("pacify" if s["school"] == "physical" else "silence")
        if s["target"] not in TARGET_SIDES:
            raise ValueError(f"spell {s['_gkey']}: target must be one of {sorted(TARGET_SIDES)}")
        flags2 = list(s["flags2"]) + PREVENTIONS[prev] + TARGET_SIDES[s["target"]]
        if rule_flags & E["RF_SPELL_RESIST"]:   # ABI 17: binary spells (only computed under the vanilla resist rule)
            binary = s["binary"] if s["binary"] is not None else (
                "HOSTILE" in flags and _is_binary(s, lambda key, ck=ck: auras[ref(aidx, ck, key, "aura")]))
            if binary and "BINARY" not in flags2:
                flags2.append("BINARY")
        sd.flags2 = _flags(flags2, "SF2", E)
        sd.crit_bonus = float(s["crit_bonus"])
        sd.dmg_mult = float(s["dmg_mult"])
        sd.speed = float(s["speed"])
        sd.category = int(s["category"])
        sd.req_aura = ref(aidx, ck, s["req_aura"], "aura") if s["req_aura"] else -1   # needed, not consumed
        sd.excl_aura = ref(aidx, ck, s["excl_aura"], "aura") if s["excl_aura"] else -1
        # ABI 10
        sd.excl_target_aura = ref(aidx, ck, s["excl_target_aura"], "aura") if s["excl_target_aura"] else -1
        sd.range_enemy = float(s["range_enemy"])
        sd.pushback_red_pct = float(s["pushback_red_pct"])
        sd.tgt_aura = ref(aidx, ck, s["tgt_aura"], "aura") if s["tgt_aura"] else -1
        sd.tgt_aura_own = 1 if s["tgt_aura_own"] else 0
        sd.tgt_aura_crit = float(s["tgt_aura_crit"])
        sd.tgt_aura_dmg_pct = float(s["tgt_aura_dmg_pct"])
        sd.max_targets = int(s["max_targets"])   # ABI 11
        sd.school_mask = sum(1 << SCHOOLS[n] for n in s["schools"]) if s["schools"] else 0   # lockouts
        sd.stance_mask = sum(1 << STANCES[n] for n in s["stances"])
        sd.stance_not_mask = sum(1 << STANCES[n] for n in s["stances_not"])   # ABI 17
        sd.hit_bonus = float(s["hit_bonus"])   # ABI 18: SPELLMOD_RESIST_MISS_CHANCE (Shadow Focus's class mask)
        sd.cd_groups = group_bits(s["cd_groups"])
        cat = s["cd_category"]
        if cat:
            cd_category_ids.setdefault(cat, len(cd_category_ids) + 1)
            sd.cd_category = cd_category_ids[cat]
            sd.cd_category_ms = int(s["cd_category_ms"])
        # crit multiplier (SpellCriticalDamageBonus / CalculateSpellDamageTaken):
        #   base (1.5 magic, 2.0 melee) * (1 + meta%) -> extra part * (1 + talent%) -> + 1
        base = 2.0 if (s["defense"] == "melee" or s["school"] == "physical") else g["spell_crit_mult"]
        if g.get("stat_model") == "vanilla1121" and s["defense"] == "magic" and s["school"] == "physical":
            base = g["spell_crit_mult"]   # DmgClass magic (Thunder Clap): x1.5 (Unit::GetCritMultiplier, U:3609-3622)
        bonus = 0.0 if s.get("pet") else sum(st.get("crit_dmg_bonus_pcts", [])) / 100.0   # pets: no meta gem
        sd.crit_mult = (base * (1.0 + bonus) - 1.0) * (1.0 + s["crit_dmg_bonus_pct"] / 100.0) + 1.0
        if len(s["effects"]) > core.MAX_EFFECTS:
            raise ValueError(f"spell {s['_gkey']}: too many effects")
        sd.n_effects = len(s["effects"])
        for k, ef in enumerate(s["effects"]):
            d = sd.effects[k]
            d.type = E["EFF_" + ef["type"]]
            d.target = E["TGT_" + ef.get("target", "ENEMY")]
            b = ef.get("base", [0, 0])
            d.base_min, d.base_max = int(b[0]), int(b[1])
            d.coef = float(ef.get("coef", 0.0))
            d.value = float(ef.get("value", 1.0 if ef["type"] == "WEAPON_DAMAGE" else 0.0))
            d.radius = float(ef.get("radius", 0.0))
            d.aura = ref(aidx, ck, ef.get("aura"), "aura")
            d.per_cp = float(ef.get("per_cp", 0.0))
            d.cp_coef = float(ef.get("cp_coef", 0.0))
            d.dur_base_ms = int(ef.get("dur_base_ms", 0))
            d.dur_per_cp_ms = int(ef.get("dur_per_cp_ms", 0))
            d.side = {None: 0, "friend": 1, "enemy": 2}[ef.get("side")]   # ABI 10
            misc = ef.get("misc", 0)
            if "mechanics" in ef:
                misc = _flags(ef["mechanics"], "MECH", E)
            if "power" in ef:
                misc = POWERS[ef["power"]]
            if "dispel" in ef:
                misc = sum(1 << DISPELS[n] for n in ef["dispel"])
            if "groups" in ef:
                misc = group_bits(ef["groups"])
            if "stance" in ef:
                misc = STANCES[ef["stance"]]
            if ef["type"] == "TRIGGER_SPELL":
                misc = ref(sidx, ck, ef["spell"], "spell")
            if ef["type"] == "WEAPON_DAMAGE" and ef.get("normalized") is False:
                misc = int(misc) | 1          # the weapon's own speed instead of the normalized one
            d.misc = int(misc)
        man.spells.append({"key": s["key"], "class": ck, "name": s.get("name", s["key"]), "wow_id": sd.wow_id,
                           "icon": s.get("icon", "")})
        if "AUTO_REPEAT" in flags2:   # ABI 17: the viewer shows a wand as a running state, not as casts
            man.spells[-1]["auto_repeat"] = True
        report.append({
            "class": ck, "spell": s.get("name", s["key"]), "icon": s.get("icon", ""),
            "cast_ms": sd.cast_ms, "cd_ms": sd.cooldown_ms,
            "gcd_ms": sd.gcd_ms, "cost": sd.cost, "range": f"{sd.range_min:g}-{sd.range_max:g}",
            "dmg_mult": round(sd.dmg_mult, 4), "crit_bonus": sd.crit_bonus, "crit_mult": round(sd.crit_mult, 4),
            "effects": [{"type": ef["type"], "base": ef.get("base"), "coef": ef.get("coef")} for ef in s["effects"]],
        })

    class_idx = {cd["key"]: i for i, cd in enumerate(classes)}   # ABI 11: the class whose talents own an aura's resist
    stance_names: dict[int, str] = {}
    for i, a in enumerate(auras):
        ck = a["_class"]
        ad = R.auras[i]
        ad.wow_id = int(a.get("wow_id", 0))
        ad.duration_ms = max(0, int(round(a["duration_ms"])))
        ad.period_ms = max(0, int(round(a["period_ms"])))
        ad.max_stacks = int(a["max_stacks"])
        ad.charges = int(a["charges"])
        ad.dr_group = E["DR_" + a["dr"]] if a["dr"] else -1
        ad.mechanic = _flags(a["mechanic"], "MECH", E)
        ad.flags = _flags(a["flags"], "AF", E)
        ad.school = SCHOOLS[a["school"]]
        ad.pvp_cap_ms = int(a["pvp_cap_ms"])
        ad.break_threshold = float(a["break_threshold"])
        ad.dispel = DISPELS[a["dispel"]]
        ad.absorb_prio = int(a["absorb_prio"])   # ABI 10
        ad.dmg_class = DMG_CLASSES[a["dmg_class"]]   # ABI 11
        ad.dispel_resist = int(round(a["dispel_resist"]))
        ad.break_chance_div = float(a["break_chance_div"])   # ABI 17
        ad.owner_class = class_idx.get(ck, -1)
        if len(a["effects"]) > core.MAX_EFFECTS:
            raise ValueError(f"aura {a['_gkey']}: too many effects")
        ad.n_effects = len(a["effects"])
        for k, ef in enumerate(a["effects"]):
            d = ad.effects[k]
            t = ef["type"]
            d.type = E["AE_" + t]
            d.value = float(ef.get("value", 0.0))
            d.coef = float(ef.get("coef", 0.0))
            misc = ef.get("misc", 0)
            if t == "PROC":
                misc = ref(pidx, ck, ef["proc"], "proc")
            elif t in ("ENABLE_SPELL", "MOD_SPELL_CRIT_PCT", "MOD_MELEE_CRIT_PCT", "MOD_DMG_DONE_PCT", "INSTANT_SPELL"):
                misc = ref(sidx, ck, ef["spell"], "spell") if "spell" in ef else -1
            elif t == "PERIODIC_TRIGGER":
                misc = ref(sidx, ck, ef["spell"], "spell")
            elif t == "MOD_DMG_TAKEN_PCT":
                misc = 1 << SCHOOLS[ef.get("school", "physical")]
            elif t in ("ABSORB", "IMMUNE_DAMAGE", "IMMUNE_SPELLS", "SPELL_RESIST_PCT", "MOD_DMG_TAKEN_ALL_PCT",
                       "HEAL_CASTER_ON_DMG", "MOD_SCHOOL_DMG_DONE_PCT", "MOD_DMG_DONE_FLAT"):   # ABI 17: the last three
                misc = _school_mask(ef.get("schools"))
            elif t == "PERIODIC_DAMAGE" and "script" in ef:
                misc = E["SCR_" + ef["script"]]
            elif t == "PERIODIC_ENERGIZE":
                misc = POWERS[ef.get("power", "rage")]
            elif t in ("MECHANIC_IMMUNITY", "MECHANIC_DURATION_PCT", "MECHANIC_RESIST_PCT"):
                misc = _flags(ef.get("misc_mechanics"), "MECH", E)
            elif t == "MOD_DMG_VS_LOW_HP_PCT":
                misc = int(ef.get("below_hp_pct", 35))
            elif t == "STANCE":
                misc = STANCES[ef["stance"]]
            elif t == "DISARM":
                misc = sum(HANDS[h] for h in ef.get("hands", ["main"]))
            elif t == "MANA_SHIELD":
                misc = int(round(float(ef.get("mana_per_point", 2)) * 10))   # tenths of mana per point
            elif t == "CHEAT_DEATH":
                misc = ref(aidx, ck, ef.get("aura"), "aura")
            d.misc = int(misc)
        man.auras.append({"key": a["key"], "class": ck, "name": a.get("name", a["key"]), "wow_id": ad.wow_id,
                          "icon": a.get("icon", ""), "hidden": "HIDDEN" in a["flags"]})
        for ef in a["effects"]:   # the stance's display name: the first aura that sets it
            if ef["type"] == "STANCE" and not stance_names.get(STANCES[ef["stance"]]):
                stance_names[STANCES[ef["stance"]]] = a.get("name", a["key"])
    man.stances = [stance_names.get(i) or n.title() for n, i in sorted(STANCES.items(), key=lambda kv: kv[1])]
    _tag_twin_auras(man.auras, auras)

    for i, p in enumerate(procs):
        ck = p["_class"]
        pd = R.procs[i]
        pd.events = _flags(p.get("events"), "PE", E)
        pd.require = _flags(p.get("require"), "PE", E)
        for k in p.get("spells", []):
            j = ref(sidx, ck, k, "spell")
            pd.spell_mask[j // 64] |= 1 << (j % 64)
        for k in p.get("auras", []):
            j = ref(aidx, ck, k, "aura")
            pd.aura_mask[j // 64] |= 1 << (j % 64)
        pd.aura_flags = _flags(p.get("aura_flags"), "AF", E)
        pd.chance = float(p.get("chance", 100.0))
        pd.icd_ms = int(p.get("icd_ms", 0))
        pd.action = E["PA_" + p.get("action", "NONE")]
        pd.aura = ref(aidx, ck, p.get("aura"), "aura")
        pd.script = E["SCR_" + p.get("script", "NONE")]
        pd.value = float(p.get("value", 0.0))
        pd.cond = _flags(p.get("cond"), "PC", E)
        pd.ppm = float(p.get("ppm", 0.0))
        pd.spell = ref(sidx, ck, p.get("spell"), "spell")
        man.procs.append({"key": p["key"], "class": ck})
        if pd.action == E["PA_TRIGGER_SPELL"] and pd.spell >= 0:   # the viewer names the spell a proc casts
            man.procs[-1]["spell"] = int(pd.spell)

    for i, cd in enumerate(classes):
        ck = cd["key"]
        st = class_stats[ck]
        k = R.classes[i]
        k.class_id = E["CLASS_" + cd["class"].upper()]
        k.power_type = POWERS[cd["power"]]
        for fname in core.CLASS_FLOAT_FIELDS + core.CLASS_FLOAT_FIELDS_5A + core.CLASS_FLOAT_FIELDS_5B:
            setattr(k, fname, float(st.get(fname, 0.0)))
        k.mh_type = WEAPONS[st.get("mh_type", "none")]
        k.oh_type = WEAPONS[st.get("oh_type", "none")]
        slots = cd.get("slots", [])
        if len(slots) > core.MAX_SLOTS:
            raise ValueError(f"class {ck}: too many slots")
        k.n_slots = len(slots)
        for j, key in enumerate(slots):
            k.slots[j] = ref(sidx, ck, key, "spell")
        passives = cd.get("passives", [])
        if len(passives) > core.MAX_PASSIVES:
            raise ValueError(f"class {ck}: too many passives")
        k.n_passives = len(passives)
        for j, key in enumerate(passives):
            k.passives[j] = ref(aidx, ck, key, "aura")
        k.autoattack = 1 if cd.get("autoattack", False) else 0
        k.healer = 1 if cd.get("healer", False) else 0   # ABI 11: the loadout rule against a healer
        vh = cd.get("vs_healer") or {}
        k.vs_healer_from = ref(aidx, ck, vh.get("from"), "aura")
        k.vs_healer_to = ref(aidx, ck, vh.get("to"), "aura")
        k.dodge_red_pct = float(st.get("dodge_red_pct", 0.0))
        # ABI 17 (vanilla sheet; 0 under the 3.3.5a sheet)
        k.weapon_skill = float(st.get("weapon_skill", 0.0))
        k.defense_skill = float(st.get("defense_skill", 0.0))
        for arr in ("resist", "spell_hit_school", "spell_power_school"):
            vals = st.get(arr, {})
            for sname, sv in vals.items():
                getattr(k, arr)[SCHOOLS[sname]] = float(sv)
        man.classes.append({"key": ck, "class": cd["class"], "name": cd.get("name", ck), "icon": cd.get("icon", ""),
                            "race": cd.get("loadout", {}).get("race", ""),
                            "slots": slots,
                            "stats": {f: round(float(st.get(f, 0.0)), 4) for f in core.CLASS_FLOAT_FIELDS
                                      + core.CLASS_FLOAT_FIELDS_5A + core.CLASS_FLOAT_FIELDS_5B}})
    return R, man, report


def tooltip_markdown(report: list[dict]) -> str:
    """Human-readable table of compiled spell values for eyeballing."""
    lines = ["| class | spell | cast ms | cd ms | gcd ms | cost | range | dmg mult | crit+ | crit x | effects |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in report:
        eff = "; ".join(f"{e['type']}{' ' + str(e['base']) if e['base'] else ''}"
                        f"{' c=' + str(e['coef']) if e['coef'] else ''}" for e in r["effects"])
        lines.append(f"| {r['class']} | {r['spell']} | {r['cast_ms']} | {r['cd_ms']} | {r['gcd_ms']} | {r['cost']} | "
                     f"{r['range']} | {r['dmg_mult']} | {r['crit_bonus']} | {r['crit_mult']} | {eff} |")
    return "\n".join(lines)
