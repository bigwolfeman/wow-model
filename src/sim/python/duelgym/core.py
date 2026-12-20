"""ctypes binding for duelcore (src/duelcore.h).

Design rules (same as RL_Surf's surfgym.core):
  * importing this module never touches the DLL; it loads in DuelCore.__init__;
  * every export gets explicit argtypes/restype and the ABI version is checked;
  * struct mirrors are asserted against the C sizeof() at load time;
  * enum values come from duel_describe_enums(), never hard-coded here;
  * step() returns views into buffers owned by this object, valid until the
    next call (copy if you keep them).
"""
from __future__ import annotations

import ctypes as C
import os
import sys
from pathlib import Path

import numpy as np

ABI_VERSION = 18   # ABI 18: POWER_BURN (Mana Burn), the wand state in the unit snapshot (src/duelcore.h)
REPO = Path(__file__).resolve().parents[2]

MAX_SPELLS, MAX_AURAS, MAX_PROCS, MAX_CLASSES = 192, 256, 96, 8
MAX_SLOTS, MAX_EFFECTS, MAX_PASSIVES = 32, 4, 32
MAX_UNIT_AURAS, N_DR, N_ACT, N_MOVE, N_FACE = 48, 12, 3, 9, 3
MAX_UNITS, N_ACT_ARENA, N_TARGETS, MAX_PILLARS = 6, 4, 6, 4
# arena target slots of a unit (ABI 9): enemies 0-2, itself, allies 0-1, each group in class order
MAX_TEAM, N_ENEMY_SLOTS, SLOT_SELF, SLOT_ALLY0, N_ALLY_SLOTS = 3, 3, 3, 4, 2
N_SCHOOLS, N_ORBS, SPELL_WORDS, AURA_WORDS = 7, 2, 3, 4
MASK_DIM = 1 + MAX_SLOTS


class EffectDef(C.Structure):
    _fields_ = [("type", C.c_int32), ("target", C.c_int32), ("base_min", C.c_int32), ("base_max", C.c_int32),
                ("coef", C.c_float), ("value", C.c_float), ("radius", C.c_float), ("aura", C.c_int32),
                ("misc", C.c_int32), ("per_cp", C.c_float), ("cp_coef", C.c_float), ("dur_base_ms", C.c_int32),
                ("dur_per_cp_ms", C.c_int32), ("side", C.c_int32)]   # side: ABI 10 (was padding)


class SpellDef(C.Structure):
    _fields_ = [("wow_id", C.c_int32), ("school", C.c_int32), ("defense", C.c_int32), ("cast_ms", C.c_int32),
                ("cooldown_ms", C.c_int32), ("gcd_ms", C.c_int32), ("power_type", C.c_int32), ("cost", C.c_int32),
                ("range_min", C.c_float), ("range_max", C.c_float), ("flags", C.c_uint32),
                ("crit_bonus", C.c_float), ("crit_mult", C.c_float), ("dmg_mult", C.c_float),
                ("req_aura", C.c_int32), ("n_effects", C.c_int32), ("effects", EffectDef * MAX_EFFECTS),
                ("speed", C.c_float), ("category", C.c_int32), ("stance_mask", C.c_int32),
                ("cd_groups", C.c_uint32), ("cd_category", C.c_int32), ("cd_category_ms", C.c_int32),
                ("flags2", C.c_uint32), ("excl_aura", C.c_int32), ("school_mask", C.c_uint32),
                # ABI 10: target-side exclude aura, range against a foe, pushback reduction, target-aura bonus
                ("excl_target_aura", C.c_int32), ("range_enemy", C.c_float), ("pushback_red_pct", C.c_float),
                ("tgt_aura", C.c_int32), ("tgt_aura_own", C.c_int32), ("tgt_aura_crit", C.c_float),
                ("tgt_aura_dmg_pct", C.c_float),
                ("max_targets", C.c_int32),   # ABI 11: MaxAffectedTargets of its area effects (0 = no cap)
                ("stance_not_mask", C.c_int32),   # ABI 17: stances it cannot be cast in (Shadowform)
                ("hit_bonus", C.c_float)]   # ABI 18: SPELLMOD_RESIST_MISS_CHANCE on this spell (Shadow Focus)


class AuraEffectDef(C.Structure):
    _fields_ = [("type", C.c_int32), ("value", C.c_float), ("misc", C.c_int32), ("coef", C.c_float)]


class AuraDef(C.Structure):
    _fields_ = [("wow_id", C.c_int32), ("duration_ms", C.c_int32), ("period_ms", C.c_int32),
                ("max_stacks", C.c_int32), ("charges", C.c_int32), ("dr_group", C.c_int32),
                ("mechanic", C.c_int32), ("flags", C.c_uint32), ("school", C.c_int32), ("pvp_cap_ms", C.c_int32),
                ("n_effects", C.c_int32), ("effects", AuraEffectDef * MAX_EFFECTS), ("break_threshold", C.c_float),
                ("dispel", C.c_int32), ("absorb_prio", C.c_int32),   # absorb_prio: ABI 10
                # ABI 11: the DBC damage class of its spell (Cloak of Shadows), the dispel resistance its caster's
                # talents give it (Silent Resolve, Arcane Subtlety) and the class they belong to
                ("dmg_class", C.c_int32), ("dispel_resist", C.c_int32), ("owner_class", C.c_int32),
                ("break_chance_div", C.c_float)]   # ABI 17: damage / div breaks it (vanilla fear)


class ProcDef(C.Structure):
    _fields_ = [("events", C.c_uint32), ("require", C.c_uint32), ("spell_mask", C.c_uint64 * SPELL_WORDS),
                ("aura_mask", C.c_uint64 * AURA_WORDS), ("aura_flags", C.c_uint32), ("chance", C.c_float),
                ("icd_ms", C.c_int32), ("action", C.c_int32), ("aura", C.c_int32), ("script", C.c_int32),
                ("value", C.c_float), ("cond", C.c_uint32), ("ppm", C.c_float), ("spell", C.c_int32)]


CLASS_FLOAT_FIELDS = [
    "max_hp", "max_power", "start_power", "base_mana", "attack_power", "spell_power", "melee_crit", "spell_crit",
    "melee_hit", "spell_hit", "expertise_pct", "armor_pen_pct", "melee_haste", "spell_haste", "resilience", "armor",
    "dodge", "parry", "block", "weapon_min", "weapon_max", "weapon_speed", "normalized_speed", "mp5_casting",
    "mp5_not_casting", "phys_dmg_mult", "magic_dmg_mult", "melee_hit_taken_red", "crit_taken_red",
    "melee_crit_mult", "rage_gain_mult", "speed", "spell_crit_vs_frozen", "dmg_vs_snared_pct",
]


# ABI 5 class fields (stat-sheet keys of the same name)
CLASS_FLOAT_FIELDS_5A = ["oh_min", "oh_max", "oh_speed", "oh_dmg_mult", "dw_miss_pct"]
CLASS_FLOAT_FIELDS_5B = ["energy_regen", "stealth_level", "detect_level", "stun_dur_mult", "stance_rage_keep",
                         "oh_normalized_speed"]


class ClassDef(C.Structure):
    _fields_ = ([("class_id", C.c_int32), ("power_type", C.c_int32)]
                + [(n, C.c_float) for n in CLASS_FLOAT_FIELDS]
                + [("n_slots", C.c_int32), ("slots", C.c_int32 * MAX_SLOTS), ("n_passives", C.c_int32),
                   ("passives", C.c_int32 * MAX_PASSIVES), ("autoattack", C.c_int32), ("dodge_red_pct", C.c_float)]
                + [(n, C.c_float) for n in CLASS_FLOAT_FIELDS_5A]
                + [("mh_type", C.c_int32), ("oh_type", C.c_int32)]
                + [(n, C.c_float) for n in CLASS_FLOAT_FIELDS_5B]
                + [("pad5", C.c_int32)]
                # ABI 11: the loadout rule against a team with a healer (passive aura def swapped at reset)
                + [("healer", C.c_int32), ("vs_healer_from", C.c_int32), ("vs_healer_to", C.c_int32)]
                # ABI 17: weapon / defense skill and school resistances (vanilla rules)
                + [("weapon_skill", C.c_float), ("defense_skill", C.c_float), ("resist", C.c_float * N_SCHOOLS),
                   ("spell_hit_school", C.c_float * N_SCHOOLS), ("spell_power_school", C.c_float * N_SCHOOLS)])


GLOBAL_FIELDS = [
    ("melee_range", C.c_float), ("melee_leeway", C.c_float), ("combat_reach", C.c_float), ("run_speed", C.c_float),
    ("back_speed", C.c_float), ("charge_speed", C.c_float), ("gcd_min_ms", C.c_int32), ("pushback_ms", C.c_int32),
    ("max_pushbacks", C.c_int32), ("dr_reset_ms", C.c_int32), ("dr_mult", C.c_float * 4),
    ("spell_miss_base", C.c_float), ("spell_miss_min", C.c_float), ("melee_miss_base", C.c_float),
    ("melee_miss_min", C.c_float), ("spell_crit_mult", C.c_float), ("resil_per_pct", C.c_float),
    ("resil_crit_dmg_factor", C.c_float), ("resil_crit_dmg_cap", C.c_float), ("resil_dmg_factor", C.c_float),
    ("resil_dmg_cap", C.c_float), ("armor_k", C.c_float), ("armor_cap_pct", C.c_float),
    ("rage_conversion", C.c_float), ("rage_hit_factor", C.c_float), ("rage_crit_factor", C.c_float),
    ("rage_taken_factor", C.c_float), ("combat_timeout_ms", C.c_int32), ("regen_tick_ms", C.c_int32),
    ("fsr_ms", C.c_int32), ("ooc_rage_decay_per_s", C.c_float), ("max_rage", C.c_float),
    ("melee_swing_arc", C.c_float), ("melee_ability_range", C.c_float), ("cast_leeway_max", C.c_float),
    ("cast_leeway_pct", C.c_float), ("facing_exempt_dist", C.c_float), ("queue_window_ms", C.c_int32),
    ("aoe_leeway", C.c_float), ("leeway_min_speed", C.c_float), ("charge_cap_min", C.c_float),
    ("charge_cap_run_mult", C.c_float),
    ("orb_aura", C.c_int32), ("unarmed_min", C.c_float), ("unarmed_max", C.c_float), ("unarmed_speed", C.c_float),
    ("stealth_base_range", C.c_float), ("stealth_per_level", C.c_float), ("stealth_behind_mult", C.c_float),
    ("stealth_min_range", C.c_float), ("fear_speed_mult", C.c_float), ("confuse_speed", C.c_float),
    ("fear_turn_ms", C.c_int32), ("energy_tick_ms", C.c_int32), ("max_energy", C.c_float), ("max_combo", C.c_int32),
    ("orb_radius", C.c_float), ("stealth_max_range", C.c_float),
    # ABI 17: the vanilla 1.12.1 engine rules (0 everywhere in wotlk335)
    ("rule_flags", C.c_uint32), ("skill_factor", C.c_float), ("resist_skill", C.c_float), ("resist_cap_pct", C.c_float),
    ("pushback_step_ms", C.c_int32), ("pushback_min_ms", C.c_int32), ("server_tick_ms", C.c_int32),
    ("map_update_ms", C.c_int32), ("session_latency_ms", C.c_int32), ("obs_hp_norm", C.c_float),
    ("input_delay_ms", C.c_int32), ("bot_period_ms", C.c_int32), ("bot_reaction_ms", C.c_int32),
]


class Globals(C.Structure):
    _fields_ = GLOBAL_FIELDS


class Ruleset(C.Structure):
    _fields_ = [("n_spells", C.c_int32), ("n_auras", C.c_int32), ("n_procs", C.c_int32), ("n_classes", C.c_int32),
                ("g", Globals), ("spells", SpellDef * MAX_SPELLS), ("auras", AuraDef * MAX_AURAS),
                ("procs", ProcDef * MAX_PROCS), ("classes", ClassDef * MAX_CLASSES)]


CONFIG_FIELDS = [
    ("num_envs", C.c_int32), ("num_threads", C.c_int32), ("tick_ms", C.c_int32), ("frame_skip", C.c_int32),
    ("max_ticks", C.c_int32), ("arena_shape", C.c_int32), ("arena_radius", C.c_float),
    ("spawn_dist_min", C.c_float), ("spawn_dist_max", C.c_float), ("spawn_facing", C.c_int32),
    ("reward_win", C.c_float), ("reward_loss", C.c_float), ("reward_timeout", C.c_float),
    ("shaping_hp_coef", C.c_float), ("record_events", C.c_int32), ("countdown_ms", C.c_int32),
    ("flag_out_radius", C.c_float), ("flag_in_radius", C.c_float), ("flag_timeout_ms", C.c_int32), ("mode", C.c_int32),
    ("orb_spawn_ms", C.c_int32), ("orb_respawn_ms", C.c_int32), ("orb_dist", C.c_float), ("arena_start_dist", C.c_float),
    ("arena_pillars", C.c_int32), ("pillar_radius", C.c_float), ("pillar_dist", C.c_float),
    # ABI 8: training randomization and end-of-fight reward bonuses (all off by default)
    ("rand_cd_prob", C.c_float), ("rand_stat_pct", C.c_float), ("reward_win_hp", C.c_float),
    ("reward_win_fast", C.c_float),
    # ABI 9: 3v3, the arena's healing rules (the 3.3.5a -10 % and the growing dampening)
    ("team_size", C.c_int32), ("arena_heal_done_pct", C.c_float), ("dampening", C.c_int32),
    ("damp_start_pct", C.c_float), ("damp_rate_pct", C.c_float), ("damp_step_s", C.c_float),
    ("damp_max_pct", C.c_float),
    # ABI 12: retail-style schedules: a delay before the rise, another start when a healer is in the match
    ("damp_delay_s", C.c_float), ("damp_start_healer_pct", C.c_float),
    # ABI 13: an arena match ends at the first death (the retail Solo Shuffle round)
    ("arena_first_death", C.c_int32),
    # ABI 14: training randomization: a healer immune to damage for the match, a max-health bonus
    ("rand_healer_immune_prob", C.c_float), ("rand_hp_bonus_pct", C.c_float),
    # ABI 15: the healers' healing done in an arena (a balance knob; not a 3.3.5a rule)
    ("healer_heal_done_pct", C.c_float),
]


class Config(C.Structure):
    _fields_ = CONFIG_FIELDS


class AuraSnap(C.Structure):
    _fields_ = [("def_", C.c_int16), ("caster", C.c_int8), ("stacks", C.c_int8), ("remaining_ms", C.c_int32),
                ("duration_ms", C.c_int32), ("charges", C.c_int32), ("amount", C.c_float)]


class UnitSnap(C.Structure):
    _fields_ = [("cls", C.c_int32), ("state", C.c_int32), ("x", C.c_float), ("y", C.c_float), ("facing", C.c_float),
                ("hp", C.c_float), ("max_hp", C.c_float), ("power", C.c_float), ("max_power", C.c_float),
                ("cast_spell", C.c_int32), ("cast_remaining_ms", C.c_int32), ("cast_total_ms", C.c_int32),
                ("gcd_ms", C.c_int32), ("swing_ms", C.c_int32), ("speed_mult", C.c_float), ("move_dir", C.c_int32),
                ("face_mode", C.c_int32), ("cd_ms", C.c_int32 * MAX_SLOTS), ("n_auras", C.c_int32),
                ("auras", AuraSnap * MAX_UNIT_AURAS), ("dr_level", C.c_int32 * N_DR),
                ("dr_reset_ms", C.c_int32 * N_DR), ("dmg_done", C.c_float), ("dmg_taken", C.c_float),
                ("vx", C.c_float), ("vy", C.c_float), ("combo", C.c_int32), ("stance", C.c_int32),
                ("oh_swing_ms", C.c_int32), ("next_swing", C.c_int32), ("lock_ms", C.c_int32 * N_SCHOOLS),
                ("visible", C.c_int32), ("team", C.c_int32), ("target", C.c_int32),
                ("victim", C.c_int32), ("frame", C.c_int32), ("tslot", C.c_int32 * N_TARGETS),
                ("wand_spell", C.c_int32), ("wand_target", C.c_int32), ("wand_ms", C.c_int32)]   # ABI 18


class ProjSnap(C.Structure):
    _fields_ = [("spell", C.c_int16), ("src", C.c_int8), ("dst", C.c_int8), ("land_ms", C.c_int32),
                ("total_ms", C.c_int32)]


class OrbSnap(C.Structure):
    _fields_ = [("x", C.c_float), ("y", C.c_float), ("active", C.c_int32), ("timer_ms", C.c_int32)]


class Snapshot(C.Structure):
    _fields_ = [("tick", C.c_int32), ("done", C.c_int32), ("winner", C.c_int32), ("end_reason", C.c_int32),
                ("u", UnitSnap * MAX_UNITS), ("n_proj", C.c_int32), ("queued", C.c_int32 * MAX_UNITS),
                ("oob_ms", C.c_int32 * MAX_UNITS), ("flag_x", C.c_float), ("flag_y", C.c_float),
                ("proj", ProjSnap * 8), ("orbs", OrbSnap * N_ORBS), ("n_units", C.c_int32),
                ("n_pillars", C.c_int32), ("pillars", (C.c_float * 3) * MAX_PILLARS), ("dampening", C.c_float)]


class Event(C.Structure):
    _fields_ = [("tick", C.c_int32), ("type", C.c_int16), ("src", C.c_int8), ("dst", C.c_int8),
                ("spell", C.c_int16), ("aura", C.c_int16), ("amount", C.c_int32), ("outcome", C.c_int16),
                ("flags", C.c_int16), ("extra", C.c_int32)]


U4 = MAX_UNITS   # (named when it was 4; 6 since ABI 9)


class EpStats(C.Structure):
    _fields_ = [("ticks", C.c_int32), ("winner", C.c_int32), ("cls", C.c_int32 * U4), ("dmg_done", C.c_float * U4),
                ("hp_frac", C.c_float * U4), ("end_reason", C.c_int32), ("n_units", C.c_int32),
                ("cc_landed", C.c_int32 * U4), ("cc_ms", C.c_int32 * U4), ("loc_ms", C.c_int32 * U4),
                ("root_ms", C.c_int32 * U4), ("interrupts", C.c_int32 * U4), ("casts", (C.c_int16 * MAX_SLOTS) * U4),
                ("heal_done", C.c_float * U4), ("damp_pct", C.c_float)]
    _fields_ += [(n, C.c_int32 * U4) for n in ("alive_ms", "engaged_ms", "stealth_ms", "ahead_ms", "ahead_engaged_ms",
                                               "ahead_stealth_ms")]


# per-unit fields have MAX_UNITS entries; a duel fills the first two, a 2v2 the first four
EP_STATS_DTYPE = np.dtype([("ticks", "<i4"), ("winner", "<i4"), ("cls", "<i4", (U4,)), ("dmg_done", "<f4", (U4,)),
                           ("hp_frac", "<f4", (U4,)), ("end_reason", "<i4"), ("n_units", "<i4"),
                           ("cc_landed", "<i4", (U4,)), ("cc_ms", "<i4", (U4,)), ("loc_ms", "<i4", (U4,)),
                           ("root_ms", "<i4", (U4,)), ("interrupts", "<i4", (U4,)), ("casts", "<i2", (U4, MAX_SLOTS)),
                           ("heal_done", "<f4", (U4,)), ("damp_pct", "<f4")]
                          # arena play time after the gates (ms per unit, 0 in a duel): the "lazy partner" statistics
                          + [(n, "<i4", (U4,)) for n in ("alive_ms", "engaged_ms", "stealth_ms", "ahead_ms",
                                                         "ahead_engaged_ms", "ahead_stealth_ms")])
assert EP_STATS_DTYPE.itemsize == C.sizeof(EpStats)

_SIZEOF_CHECKS = [(0, Ruleset), (1, Config), (2, Snapshot), (3, Event), (4, EpStats), (5, SpellDef), (6, AuraDef),
                  (7, ProcDef), (8, ClassDef), (9, Globals)]


def _dll_candidates(dll_path=None):
    names = {"win32": ["duelcore.dll"], "darwin": ["libduelcore.dylib"]}.get(sys.platform, ["libduelcore.so"])
    dirs = []
    if dll_path:
        p = Path(dll_path)
        if p.is_file():
            return [p]
        dirs.append(p)
    if os.environ.get("DUELCORE_DLL"):
        return [Path(os.environ["DUELCORE_DLL"])]
    dirs += [REPO / "build", REPO]
    return [d / n for d in dirs for n in names]


_LIB = None
_ENUMS = None


def load_library(dll_path=None):
    """Load (once) and bind the shared library; returns the ctypes handle."""
    global _LIB, _ENUMS
    if _LIB is not None:
        return _LIB
    last = None
    for cand in _dll_candidates(dll_path):
        if not cand.exists():
            continue
        try:
            if sys.platform == "win32":
                os.add_dll_directory(str(cand.parent))
                # Windows locks a loaded DLL: load a content-addressed shadow copy so the
                # dashboard (or a trainer) never blocks build.ps1 from relinking duelcore.dll.
                import hashlib
                import shutil
                data = cand.read_bytes()
                shadow = cand.parent / ".shadow" / f"duelcore-{hashlib.sha1(data).hexdigest()[:12]}.dll"
                if not shadow.exists():
                    shadow.parent.mkdir(exist_ok=True)
                    tmp = shadow.with_suffix(f".{os.getpid()}.tmp")
                    shutil.copyfile(cand, tmp)
                    os.replace(tmp, shadow)
                cand = shadow
            lib = C.CDLL(str(cand))
            break
        except OSError as e:  # pragma: no cover - platform specific
            last = e
    else:
        raise OSError(f"duelcore library not found (looked in {[str(c) for c in _dll_candidates(dll_path)]}); "
                      f"build it with build.ps1 / build.sh. Last error: {last}")
    _bind(lib)
    if lib.duel_abi_version() != ABI_VERSION:
        raise RuntimeError(f"duelcore ABI {lib.duel_abi_version()} != binding ABI {ABI_VERSION}: rebuild")
    for which, st in _SIZEOF_CHECKS:
        if lib.duel_sizeof(which) != C.sizeof(st):
            raise RuntimeError(f"struct {st.__name__}: C sizeof {lib.duel_sizeof(which)} != ctypes {C.sizeof(st)}")
    _check_layout(lib)
    n = lib.duel_describe_enums(None, 0)
    buf = C.create_string_buffer(n)
    lib.duel_describe_enums(buf, n)
    _ENUMS = {}
    for line in buf.value.decode().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            _ENUMS[k] = int(v)
    _LIB = lib
    return lib


_LAYOUT_STRUCTS = [EffectDef, SpellDef, AuraEffectDef, AuraDef, ProcDef, ClassDef, Globals, Ruleset, Config,
                   AuraSnap, UnitSnap, ProjSnap, OrbSnap, Snapshot, Event, EpStats]


def _check_layout(lib):
    """Every field offset of every mirror must equal the C offsetof (catches reordered fields)."""
    n = lib.duel_describe_layout(None, 0)
    buf = C.create_string_buffer(n)
    lib.duel_describe_layout(buf, n)
    c_off = {}
    for line in buf.value.decode().splitlines():
        k, v = line.split("=", 1)
        c_off[k] = int(v)
    seen = set()
    for st in _LAYOUT_STRUCTS:
        for fname, *_ in st._fields_:
            key = f"{st.__name__}.{fname.rstrip('_')}"
            seen.add(key)
            if key not in c_off:
                raise RuntimeError(f"field {key} missing from duel_describe_layout (C side)")
            if getattr(st, fname).offset != c_off[key]:
                raise RuntimeError(f"field {key}: C offset {c_off[key]} != ctypes {getattr(st, fname).offset}")
    extra = set(c_off) - seen
    if extra:
        raise RuntimeError(f"C fields without a ctypes mirror: {sorted(extra)}")


def enums():
    """Name -> value mapping exported by the library (SCHOOL_FROST, SF_REQ_FACING, ...)."""
    load_library()
    return dict(_ENUMS)


def _bind(lib):
    P = C.c_void_p
    sigs = {
        "duel_abi_version": ([], C.c_int32),
        "duel_sizeof": ([C.c_int32], C.c_int32),
        "duel_describe_enums": ([C.c_char_p, C.c_int32], C.c_int32),
        "duel_describe_layout": ([C.c_char_p, C.c_int32], C.c_int32),
        "duel_create": ([C.POINTER(Ruleset), C.POINTER(Config), C.c_char_p, C.c_int32], P),
        "duel_destroy": ([P], None),
        "duel_obs_dim": ([P], C.c_int32),
        "duel_obs_layout": ([P, C.c_char_p, C.c_int32], C.c_int32),
        "duel_units": ([P], C.c_int32),
        "duel_act_width": ([P], C.c_int32),
        "duel_mask_rows": ([P], C.c_int32),
        "duel_set_matchups": ([P, P], None),
        "duel_set_bots": ([P, P], None),
        "duel_reset_all": ([P, C.c_uint64, P, P], None),
        "duel_step": ([P, P, P, P, P, P, P, P, P], None),
        "duel_env_reset": ([P, C.c_int32, C.c_uint64], None),
        "duel_env_tick": ([P, C.c_int32, P, C.c_int32], None),
        "duel_env_snapshot": ([P, C.c_int32, C.POINTER(Snapshot)], None),
        "duel_env_drain_events": ([P, C.c_int32, C.POINTER(Event), C.c_int32], C.c_int32),
        "duel_env_obs": ([P, C.c_int32, P, P], None),
        "duel_env_bot_action": ([P, C.c_int32, C.c_int32, C.c_int32, P], None),
        "duel_env_place": ([P, C.c_int32, C.c_int32, C.c_float, C.c_float, C.c_float], None),
        "duel_env_set_debug": ([P, C.c_int32, C.c_uint32], None),
    }
    for name, (args, res) in sigs.items():
        fn = getattr(lib, name)
        fn.argtypes = args
        fn.restype = res


DEFAULT_CONFIG = dict(
    num_envs=1, num_threads=0, tick_ms=50, frame_skip=2, max_ticks=3600, arena_shape=0, arena_radius=60.0,
    spawn_dist_min=3.0, spawn_dist_max=40.0, spawn_facing=1, reward_win=1.0, reward_loss=-1.0,
    reward_timeout=-1.25, shaping_hp_coef=0.0, record_events=0, countdown_ms=3000, flag_out_radius=50.0,
    flag_in_radius=40.0, flag_timeout_ms=10000, mode=0,
    orb_spawn_ms=90000, orb_respawn_ms=0, orb_dist=15.0, arena_start_dist=40.0,
    arena_pillars=0, pillar_radius=2.5, pillar_dist=10.0,
    rand_cd_prob=0.0, rand_stat_pct=0.0, reward_win_hp=0.0, reward_win_fast=0.0,
    # ABI 9 (arena only; a duel ignores them): 2v2 or 3v3; the 3.3.5a arena healing-done -10 % ("Arena - Dampening"
    # 74410) is on by default, the growing dampening (not a 3.3.5a rule) is off until a run turns it on
    team_size=2, arena_heal_done_pct=-10.0, dampening=0, damp_start_pct=0.0, damp_rate_pct=1.0, damp_step_s=10.0,
    damp_max_pct=100.0,
    # ABI 12: no delay; 0 = the same start with or without a healer
    damp_delay_s=0.0, damp_start_healer_pct=0.0,
    # ABI 13: a team is out when all of its members are dead
    arena_first_death=0,
    # ABI 14: off (training turns them on)
    rand_healer_immune_prob=0.0, rand_hp_bonus_pct=0.0,
    # ABI 15: off
    healer_heal_done_pct=0.0,
)


def make_config(**overrides) -> Config:
    unknown = set(overrides) - set(DEFAULT_CONFIG)
    if unknown:
        raise TypeError(f"unknown config keys: {sorted(unknown)}")
    vals = {**DEFAULT_CONFIG, **overrides}
    cfg = Config()
    for k, v in vals.items():
        setattr(cfg, k, v)
    return cfg


def config_to_dict(cfg: Config) -> dict:
    return {k: getattr(cfg, k) for k, _ in CONFIG_FIELDS if not k.startswith("pad")}


def _ptr(a: np.ndarray):
    return a.ctypes.data_as(C.c_void_p)


class DuelCore:
    """Owns one DuelSim and its numpy buffers.

    Shapes (U = 2 units in a duel, 4 or 6 in the arena): obs [N, U, D] f32, masks [N, U, MASK_DIM] u8
    (arena: [N, U, N_TARGETS, MASK_DIM], one ability mask per target slot of the unit's frame, enemies 0-2, itself,
    allies 0-1; entry 0 of a row = the slot can be selected), rewards [N, U] f32, done/trunc [N] u8,
    terminal_obs [N, U, D] f32, ep_stats [N] (EP_STATS_DTYPE), actions [N, U, A] int32 (ability, move, face;
    arena: + the target slot).
    """

    def __init__(self, ruleset: Ruleset, cfg: Config | None = None, dll_path=None, pin_memory: bool = False,
                 **cfg_overrides):
        """pin_memory: allocate obs, masks, rewards and done in page-locked memory (needs torch), so a
        trainer can copy them to the GPU with non_blocking=True."""
        self.lib = load_library(dll_path)
        self.enums = enums()
        self.cfg = cfg if cfg is not None else make_config(**cfg_overrides)
        self.ruleset = ruleset
        err = C.create_string_buffer(512)
        h = self.lib.duel_create(C.byref(ruleset), C.byref(self.cfg), err, 512)
        if not h:
            raise ValueError(f"duel_create failed: {err.value.decode()}")
        self.h = C.c_void_p(h)
        self.n = self.cfg.num_envs
        self.obs_dim = self.lib.duel_obs_dim(self.h)
        self.units = self.lib.duel_units(self.h)
        self.act_width = self.lib.duel_act_width(self.h)
        self.mask_rows = self.lib.duel_mask_rows(self.h)
        self.arena = self.units > 2
        N, D, U = self.n, self.obs_dim, self.units
        mshape = (N, U, self.mask_rows, MASK_DIM) if self.arena else (N, U, MASK_DIM)
        if pin_memory:
            import torch

            def zeros(shape, dt):
                return torch.zeros(shape, dtype=dt, pin_memory=True).numpy()
            self.obs = zeros((N, U, D), torch.float32)
            self.masks = zeros(mshape, torch.uint8)
            self.rewards = zeros((N, U), torch.float32)
            self.done = zeros((N,), torch.uint8)
        else:
            self.obs = np.zeros((N, U, D), np.float32)
            self.masks = np.zeros(mshape, np.uint8)
            self.rewards = np.zeros((N, U), np.float32)
            self.done = np.zeros(N, np.uint8)
        self.trunc = np.zeros(N, np.uint8)
        self.terminal_obs = np.zeros((N, U, D), np.float32)
        self.ep_stats = np.zeros(N, EP_STATS_DTYPE)
        self._ptrs = [_ptr(a) for a in (self.obs, self.masks, self.rewards, self.done, self.trunc,
                                       self.terminal_obs, self.ep_stats)]

    # ---- layout ----
    def obs_names(self) -> list[str]:
        n = self.lib.duel_obs_layout(self.h, None, 0)
        buf = C.create_string_buffer(n)
        self.lib.duel_obs_layout(self.h, buf, n)
        return buf.value.decode().splitlines()

    # ---- vectorized ----
    def set_matchups(self, cls: np.ndarray):
        a = np.ascontiguousarray(cls, dtype=np.int32).reshape(self.n, self.units)
        self.lib.duel_set_matchups(self.h, _ptr(a))

    def set_bots(self, bots: np.ndarray):
        a = np.ascontiguousarray(bots, dtype=np.int32).reshape(self.n, self.units)
        self.lib.duel_set_bots(self.h, _ptr(a))

    def reset(self, seed: int = 0):
        self.lib.duel_reset_all(self.h, C.c_uint64(seed), self._ptrs[0], self._ptrs[1])
        return self.obs, self.masks

    def step(self, actions: np.ndarray | None):
        if actions is not None:
            actions = np.ascontiguousarray(actions, dtype=np.int32)
            if actions.shape != (self.n, self.units, self.act_width):
                raise ValueError(f"actions must be int32 [{self.n}, {self.units}, {self.act_width}], got {actions.shape}")
            ap = _ptr(actions)
        else:
            ap = None
        self.lib.duel_step(self.h, ap, *self._ptrs)
        return self.obs, self.masks, self.rewards, self.done, self.trunc, self.terminal_obs, self.ep_stats

    # ---- single env ----
    def env_reset(self, env: int, seed: int):
        self.lib.duel_env_reset(self.h, env, C.c_uint64(seed))

    def env_tick(self, env: int, actions6=None, decide: bool = False):
        """One tick; `actions6` holds every unit's action ([U * A] ints, 6 in a duel)."""
        if actions6 is not None:
            a = np.ascontiguousarray(actions6, dtype=np.int32).reshape(self.units * self.act_width)
            self.lib.duel_env_tick(self.h, env, _ptr(a), 1 if decide else 0)
        else:
            self.lib.duel_env_tick(self.h, env, None, 1 if decide else 0)

    def env_snapshot(self, env: int) -> Snapshot:
        s = Snapshot()
        self.lib.duel_env_snapshot(self.h, env, C.byref(s))
        return s

    def env_events(self, env: int, max_events: int = 4096) -> list[Event]:
        buf = (Event * max_events)()
        n = self.lib.duel_env_drain_events(self.h, env, buf, max_events)
        return [buf[i] for i in range(n)]

    def env_obs(self, env: int):
        obs = np.zeros((self.units, self.obs_dim), np.float32)
        masks = np.zeros(self.masks.shape[1:], np.uint8)
        self.lib.duel_env_obs(self.h, env, _ptr(obs), _ptr(masks))
        return obs, masks

    def env_bot_action(self, env: int, agent: int, bot: int) -> np.ndarray:
        out = np.zeros(self.act_width, np.int32)
        self.lib.duel_env_bot_action(self.h, env, agent, bot, _ptr(out))
        return out

    def env_place(self, env: int, agent: int, x: float, y: float, facing: float):
        self.lib.duel_env_place(self.h, env, agent, x, y, facing)

    def env_set_debug(self, env: int, flags: int):
        self.lib.duel_env_set_debug(self.h, env, flags)

    def close(self):
        if getattr(self, "h", None):
            self.lib.duel_destroy(self.h)
            self.h = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):  # pragma: no cover
        try:
            self.close()
        except Exception:
            pass
