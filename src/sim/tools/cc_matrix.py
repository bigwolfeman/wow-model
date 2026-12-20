"""Crowd-control matrix from the real engine: what each class can do in every restricting state the rules produce.

For every class and every action slot, and every state below, the unit is put into the state with the real spells
(cast by an opponent through the normal decision path, or by the unit itself for Ice Block, Bladestorm and
Evocation), and three things are recorded per cell:

  (a) mask   the action-mask bit: what the policy may pick;
  (b) cast   the result of pressing the slot through the normal decision path: "ok" or the FAIL_* code;
  (c) queue  the fate of the same request made in the spell-queue window just before the state began
             (the request is queued, the state lands, the request fires): "ok", the FAIL_* code, or why the
             request could not be set up ("n/a: ...").

Each cast result is compared with
  * a baseline: the identical setup without the crowd control, so that an unrelated prerequisite (rage, stance,
    range, combo points, a cooldown used by the setup) is not mistaken for crowd control, and
  * the expected verdict: AzerothCore's rules (Spell::CheckCasterAuras, the ALLOW_ONLY_ABILITY check, school
    lockouts, weapon checks, the root check of CHARGE effects, casting through a channel) applied to the decoded
    3.3.5a Spell.dbc values of the slot's spell and of the CC aura (FACTS and STATES below).

Usage:
  python tools/cc_matrix.py                         # everything -> build/cc_matrix.json, build/cc_matrix.md
  python tools/cc_matrix.py --classes mage --states kidney_shot,sap --no-queue
  python tools/cc_matrix.py --list                  # the states and their setups

docs/cc_audit.md explains the result. tests/python/test_cc_rules.py pins it.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402

E = core.enums()
R, MAN, _ = ruleset.compile_ruleset()
FAIL = {v: k for k, v in E.items() if k.startswith("FAIL_")}
HIT = E["DBG_FORCE_HIT"] | E["DBG_FORCE_NOCRIT"] | E["DBG_FORCE_NOPROC"]   # deterministic setups
FC_TARGET = E["FC_TARGET"]
CLASSES = ("mage", "warrior", "rogue", "priest")
D_ATTEMPT = 5.5   # inside the 6.0 yd melee-ability reach, outside the 5.0 yd auto-attack reach (no swings)


class Unreachable(Exception):
    """The state cannot be produced for this class (or the setup failed: the reason says which)."""


# ---- harness ---------------------------------------------------------------------------------------------------
class Fight:
    """Unit 0 (the victim) at the origin facing +x, unit 1 (the source of the CC) at (d, 0) facing it."""

    def __init__(self, victim: str, attacker: str, d: float = D_ATTEMPT, seed: int = 1, debug: int = HIT):
        self.cls = (MAN.class_index(victim), MAN.class_index(attacker))
        self.keys = (victim, attacker)
        self.sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0, orb_spawn_ms=0)
        self.sim.set_matchups(np.array([self.cls], np.int32))
        self.sim.set_bots(np.zeros((1, 2), np.int32))
        self.sim.env_reset(0, seed)
        self.place(0, 0.0, 0.0, 0.0)
        self.place(1, d, 0.0, math.pi)
        self.debug = debug
        self.sim.env_set_debug(0, debug)
        self.tick_ms = self.sim.cfg.tick_ms
        self.sim.env_events(0, 1024)
        self.events = []          # every event of the fight, in order
        self.slot_key = None      # the slot about to be tested: the preparation keeps its cooldown and stance ready

    def ticks(self, ms: float) -> int:
        """Engine ticks covering `ms` of game time (the setup waits are times, not tick counts)."""
        return max(1, int(math.ceil(ms / self.tick_ms)))

    def pass_ms(self, ms: float) -> list:
        """Let `ms` of game time pass (no decisions)."""
        return self.tick(self.ticks(ms))

    # -- inputs
    def slot(self, unit: int, key: str) -> int:
        """1-based action index of `key` ("pvp_trinket" finds "common:pvp_trinket")."""
        slots = MAN.classes[self.cls[unit]]["slots"]
        k = next(s for s in slots if s == key or s.endswith(":" + key))
        return slots.index(k) + 1

    def spell(self, unit: int, key: str) -> int:
        return R.classes[self.cls[unit]].slots[self.slot(unit, key) - 1]

    def act(self, a0=(0, 0, FC_TARGET), a1=(0, 0, FC_TARGET)) -> list:
        """One decision tick with explicit (ability slot, move, face) per unit; returns its events."""
        self.sim.env_tick(0, np.array([*a0, *a1], np.int32), True)
        return self._drain()

    def press(self, unit: int, key: str, move: int = 0, face: int = FC_TARGET) -> list:
        a = [(0, 0, FC_TARGET), (0, 0, FC_TARGET)]
        a[unit] = (self.slot(unit, key), move, face)
        return self.act(*a)

    def tick(self, n: int = 1) -> list:
        out = []
        for _ in range(n):
            self.sim.env_tick(0, None, False)
            out += self._drain()
        return out

    def _drain(self) -> list:
        evs = self.sim.env_events(0, 256)
        self.events += evs
        return evs

    def set_debug(self, flags: int):
        self.debug = flags
        self.sim.env_set_debug(0, flags)

    def place(self, unit: int, x: float, y: float, facing: float):
        self.sim.env_place(0, unit, x, y, facing)

    def attempt_geometry(self, d: float = D_ATTEMPT):
        self.place(0, 0.0, 0.0, 0.0)
        self.place(1, d, 0.0, math.pi)

    # -- state
    def snap(self):
        return self.sim.env_snapshot(0)

    def unit(self, k: int):
        return self.sim.env_snapshot(0).u[k]

    def auras(self, unit: int) -> dict:
        s = self.sim.env_snapshot(0).u[unit]
        return {MAN.auras[s.auras[i].def_]["key"]: s.auras[i] for i in range(s.n_auras)}

    def mask(self, unit: int = 0):
        _, masks = self.sim.env_obs(0)
        return masks[unit]

    def wait(self, cond, max_ms: float, what: str):
        """Tick until cond(self) holds; Unreachable after max_ms of game time."""
        for _ in range(self.ticks(max_ms)):
            if cond(self):
                return
            self.tick()
        if not cond(self):
            raise Unreachable(f"setup: {what} did not happen")

    def close(self):
        self.sim.close()


def fail_of(evs, unit: int, spell: int):
    for e in evs:
        if e.type == E["EV_CAST_FAIL"] and e.src == unit and e.spell == spell:
            return FAIL[e.extra]
    return None


def outcome(f: Fight, evs, unit: int, spell: int) -> str:
    """'ok' (cast, cast bar or channel started, on-next-swing queued, own aura cancelled), 'queued' (spell queue),
    the FAIL_* name, or 'none' (no reaction)."""
    for e in evs:
        if e.src != unit or e.spell != spell:
            continue
        if e.type == E["EV_CAST_FAIL"]:
            return FAIL[e.extra]
        if e.type in (E["EV_CAST_SUCCESS"], E["EV_CAST_START"]):
            return "ok"
        if e.type == E["EV_QUEUE"]:
            return "ok" if e.extra == -1 else "queued"
    for e in evs:   # SF2_CANCEL_AURA: pressing Ice Block inside Ice Block cancels it (no cast event)
        if e.type == E["EV_AURA_REMOVE"] and e.dst == unit and e.spell == spell and e.extra == 0 and e.flags == 1:
            return "ok"
    return "none"


# ---- preparation helpers -----------------------------------------------------------------------------------------
def settle_gcd(f: Fight, unit: int = 0, max_ms: float = 2000):
    f.wait(lambda g: g.unit(unit).gcd_ms == 0 and g.unit(unit).cast_spell < 0, max_ms, f"unit {unit} GCD end")


# the stance a warrior slot needs (it starts in Battle Stance); Battle Stance itself is tested from Defensive Stance
WARRIOR_STANCE = {"intercept": "berserker_stance", "whirlwind": "berserker_stance", "pummel": "berserker_stance",
                  "recklessness": "berserker_stance", "disarm": "defensive_stance", "battle_stance": "defensive_stance"}


def victim_prep(f: Fight, combat_ok: bool, pet_ok: bool = True):
    """Resources for the victim's own abilities, so that the baseline lets the slot under test (f.slot_key) succeed
    when it can: mage: the Water Elemental (Freeze needs it; not when Summon itself is tested); warrior: rage
    (Bloodrage, and a Charge first when combat is allowed; neither when that slot is tested) and the slot's stance;
    rogue: two combo points (Hemorrhage) when combat is allowed."""
    v = f.keys[0]
    slot = f.slot_key
    if v == "mage" and (pet_ok or slot == "freeze") and slot != "summon_water_elemental":
        if fail_of(f.press(0, "summon_water_elemental", face=0), 0, f.spell(0, "summon_water_elemental")):
            raise Unreachable("setup: summon")
        settle_gcd(f)
    elif v == "warrior":
        if combat_ok and slot != "charge":
            f.place(1, 12.0, 0.0, math.pi)
            f.press(0, "charge")
            f.wait(lambda g: not g.unit(0).state & E["US_CHARGING"], 1500, "victim charge")
            f.pass_ms(2000)                                  # the charge stun on the attacker wears off
        if slot != "bloodrage":
            f.press(0, "bloodrage")
        if slot in WARRIOR_STANCE:
            stance(f, 0, WARRIOR_STANCE[slot])
        if slot and slot.endswith("_stance"):                # the 1 s stance cooldown (category 47)
            f.wait(lambda g: g.unit(0).cd_ms[g.slot(0, slot) - 1] == 0, 2000, "stance cooldown")
    elif v == "rogue" and combat_ok:
        for _ in range(2):
            f.press(0, "hemorrhage")
            settle_gcd(f)
        f.pass_ms(2000)                                      # energy back
    f.attempt_geometry()


def warrior_rage(f: Fight, unit: int = 1):
    """The attacking warrior charges in from 12 yd and pops Bloodrage: 35+ rage (as tests/python/test_kits.rage_up)."""
    f.place(unit, 12.0, 0.0, math.pi)
    f.press(unit, "charge")
    f.wait(lambda g: not g.unit(unit).state & E["US_CHARGING"], 1500, "attacker charge")
    f.press(unit, "bloodrage")
    f.pass_ms(2000)                                          # the victim's charge stun wears off
    f.attempt_geometry()


def stance(f: Fight, unit: int, key: str):
    f.wait(lambda g: g.unit(unit).cd_ms[g.slot(unit, key) - 1] == 0, 2000, "stance cooldown")
    if fail_of(f.press(unit, key), unit, f.spell(unit, key)) is not None:
        raise Unreachable(f"setup: {key}")


def stealth(f: Fight, unit: int = 1):
    if fail_of(f.press(unit, "stealth"), unit, f.spell(unit, "stealth")) is not None:
        raise Unreachable("setup: stealth")
    f.tick(1)


def unstealth(f: Fight, unit: int = 1):
    """An opener breaks the rogue's stealth: the baseline of an opener state does the same with Evasion (no target,
    off the GCD), so that the baseline's targets are as visible as the state's."""
    _fire(f, unit, "evasion", face=0)


# ---- the states ------------------------------------------------------------------------------------------------------
@dataclass
class State:
    key: str
    label: str
    kind: str                  # stun / incap / confuse / root / silence / lockout / disarm / own
    source: str | None         # class applying it (None: the unit's own spell)
    aura: str | None           # the aura on the victim that marks the state (lockouts: None)
    victims: tuple = CLASSES
    unreachable: dict = field(default_factory=dict)   # victim -> why the state cannot happen
    note: str = ""

    # hooks, filled in below
    def prep(self, f: Fight):            # before the CC: resources, stealth, positions; victim GCD 0 at the end
        raise NotImplementedError

    def fire(self, f: Fight):            # the action that applies the CC (one decision)
        raise NotImplementedError

    def active(self, f: Fight) -> bool:
        if self.kind == "lockout":
            return f.unit(0).lock_ms[E["SCHOOL_" + LOCK_CAST[f.keys[0]][1].upper()]] > 0
        return self.aura in f.auras(0)

    def landed(self, f: Fight) -> bool:  # the CC is on (a hook may restore the debug flags here)
        return self.active(f)

    def baseline(self, f: Fight):        # the baseline instead of fire(): side effects of the CC that are not CC
        pass

    def settle(self, f: Fight):          # after landing, before the attempt
        pass


STATES: list[State] = []


def state(cls):
    STATES.append(cls())
    return cls


def _fire(f: Fight, unit: int, key: str, face: int = FC_TARGET):
    evs = f.press(unit, key, face=face)
    fl = fail_of(evs, unit, f.spell(unit, key))
    if fl is not None:
        raise Unreachable(f"setup: {key} failed with {fl}")
    return evs


# stuns ---------------------------------------------------------------------------------------------------------------
@state
class KidneyShot(State):
    def __init__(self):
        super().__init__("kidney_shot", "Kidney Shot", "stun", "rogue", "kidney_stun")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        for _ in range(3):                                   # three combo points: a 4 s stun
            _fire(f, 1, "hemorrhage")
            settle_gcd(f, 1)
        f.pass_ms(1000)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "kidney_shot")


@state
class CheapShot(State):
    def __init__(self):
        super().__init__("cheap_shot", "Cheap Shot", "stun", "rogue", "cheap_shot_stun")

    def prep(self, f):
        stealth(f)                                           # 5.5 yd in front: beyond the 4.5 yd detection
        victim_prep(f, combat_ok=False)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "cheap_shot")

    def baseline(self, f):
        unstealth(f)


@state
class DeepFreeze(State):
    def __init__(self):
        super().__init__("deep_freeze", "Deep Freeze", "stun", "mage", "deep_freeze_stun",
                         note="needs a frozen target: the victim also carries the Frost Nova root")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        _fire(f, 1, "frost_nova", face=0)
        settle_gcd(f, 1)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "deep_freeze")


@state
class ChargeStun(State):
    def __init__(self):
        super().__init__("charge_stun", "Charge stun", "stun", "warrior", "charge_stun")

    def prep(self, f):
        victim_prep(f, combat_ok=False)
        f.place(1, 12.0, 0.0, math.pi)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "charge")

    def settle(self, f):
        f.wait(lambda g: not g.unit(1).state & E["US_CHARGING"], 1500, "charge arrival")


@state
class InterceptStun(State):
    def __init__(self):
        super().__init__("intercept_stun", "Intercept stun", "stun", "warrior", "intercept_stun")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        f.press(1, "bloodrage")
        stance(f, 1, "berserker_stance")
        f.place(1, 12.0, 0.0, math.pi)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "intercept")

    def settle(self, f):
        f.wait(lambda g: not g.unit(1).state & E["US_CHARGING"], 1500, "intercept arrival")


# incapacitates (MOD_STUN auras whose mechanic is not STUN) -------------------------------------------------------------
@state
class Sap(State):
    def __init__(self):
        super().__init__("sap", "Sap", "incap", "rogue", "sap_aura")

    def prep(self, f):
        stealth(f)
        victim_prep(f, combat_ok=False)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "sap")


@state
class Gouge(State):
    def __init__(self):
        super().__init__("gouge", "Gouge", "incap", "rogue", "gouge_aura")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "gouge")


@state
class Cower(State):
    def __init__(self):
        super().__init__("cower", "Intimidating Shout cower", "incap", "warrior", "intimidating_shout_cower",
                         note="the explicit target's 20511: MOD_STUN with mechanic FEAR")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        warrior_rage(f, 1)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "intimidating_shout")


# confuse -------------------------------------------------------------------------------------------------------------
@state
class Polymorph(State):
    def __init__(self):
        super().__init__("polymorph", "Polymorph", "confuse", "mage", "polymorph_aura")

    def prep(self, f):
        victim_prep(f, combat_ok=True, pet_ok=False)         # no Waterbolt pushing the Polymorph back
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "polymorph")

    def settle(self, f):
        f.attempt_geometry()


@state
class Blind(State):
    def __init__(self):
        super().__init__("blind", "Blind", "confuse", "rogue", "blind_aura")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "blind")

    def settle(self, f):
        f.attempt_geometry()


# fear (ABI 11: the priest's Psychic Scream; the warrior's area fear needs a third unit) ------------------------------
@state
class PsychicScream(State):
    def __init__(self):
        super().__init__("psychic_scream", "Psychic Scream", "fear", "priest", "psychic_scream_fear",
                         note="MOD_FEAR with +25 % speed, mechanic FEAR; the unit flees (FleeingMovementGenerator)")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "psychic_scream", face=0)


# roots ---------------------------------------------------------------------------------------------------------------
@state
class FrostNova(State):
    def __init__(self):
        super().__init__("frost_nova", "Frost Nova", "root", "mage", "frost_nova_root")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "frost_nova", face=0)


@state
class Freeze(State):
    def __init__(self):
        super().__init__("freeze", "Freeze (Water Elemental)", "root", "mage", "freeze_root")

    def prep(self, f):
        _fire(f, 1, "summon_water_elemental", face=0)
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 1)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "freeze")


@state
class Frostbite(State):
    def __init__(self):
        super().__init__("frostbite", "Frostbite", "root", "mage", "frostbite_root",
                         note="a Frostbolt with procs forced on: the victim also has the Frostbolt chill")

    def prep(self, f):
        victim_prep(f, combat_ok=True, pet_ok=False)         # no Waterbolt pushing the Frostbolt back
        settle_gcd(f, 0)

    def fire(self, f):
        f.set_debug(E["DBG_FORCE_HIT"] | E["DBG_FORCE_NOCRIT"] | E["DBG_FORCE_PROC"])
        _fire(f, 1, "frostbolt")

    def landed(self, f):
        if self.aura in f.auras(0):
            f.set_debug(HIT)
            return True
        return False


@state
class HamstringRoot(State):
    def __init__(self):
        super().__init__("hamstring_root", "Improved/Glyph of Hamstring", "root", "warrior", "improved_hamstring_root",
                         note="a Hamstring with procs forced on: both roots (the glyph's at half duration by DR)")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        warrior_rage(f, 1)
        settle_gcd(f, 1)
        settle_gcd(f, 0)

    def fire(self, f):
        f.set_debug(E["DBG_FORCE_HIT"] | E["DBG_FORCE_NOCRIT"] | E["DBG_FORCE_PROC"])
        _fire(f, 1, "hamstring")

    def landed(self, f):
        if self.aura in f.auras(0):
            f.set_debug(HIT)
            return True
        return False


# silences --------------------------------------------------------------------------------------------------------------
@state
class ImprovedCounterspell(State):
    def __init__(self):
        super().__init__("improved_counterspell", "Improved Counterspell silence", "silence", "mage",
                         "improved_counterspell_silence", note="Counterspell on a unit that is not casting: silence only")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "counterspell")


@state
class GarroteSilence(State):
    def __init__(self):
        super().__init__("garrote", "Garrote silence", "silence", "rogue", "garrote_silence")

    def prep(self, f):
        stealth(f)
        victim_prep(f, combat_ok=False)
        f.place(1, -2.5, 0.0, 0.0)                           # behind the victim, facing it
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "garrote")

    def baseline(self, f):
        unstealth(f)

    def settle(self, f):
        f.attempt_geometry()


@state
class ArcaneTorrent(State):
    def __init__(self):
        super().__init__("arcane_torrent", "Arcane Torrent silence", "silence", "rogue", "arcane_torrent_silence")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "arcane_torrent", face=0)


# school lockouts: only a cast of PreventionType SILENCE can be interrupted (the mage's); warriors and rogues have none
_NO_LOCK = {"warrior": "no PreventionType SILENCE cast to interrupt (Slam is PACIFY, Shattering Throw NONE)",
            "rogue": "no cast-time spells"}
# the cast each victim starts for the interrupt and the school it locks (ABI 11: the priest's Flash Heal, Holy)
LOCK_CAST = {"mage": ("frostbolt", "frost"), "priest": ("flash_heal", "holy")}


class Lockout(State):
    kicker = ""

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        self.source_prep(f)
        settle_gcd(f, 0)

    def source_prep(self, f):
        pass

    def fire(self, f):
        _fire(f, 1, self.kicker)

    def start_cast(self, f):
        """The victim's cast that the interrupt will lock out: a mage's Frostbolt (Frost), a priest's Flash Heal (Holy)."""
        key = LOCK_CAST[f.keys[0]][0]
        if fail_of(f.press(0, key), 0, f.spell(0, key)) is not None:
            raise Unreachable(f"setup: {key}")
        f.pass_ms(200)


@state
class CounterspellLock(Lockout):
    kicker = "counterspell"

    def __init__(self):
        super().__init__("lock_counterspell", "Counterspell lockout (Frost / Holy)", "lockout", "mage", None,
                         victims=("mage", "priest"), unreachable=dict(_NO_LOCK),
                         note="attempted after the 4 s Improved Counterspell silence ended (the lock lasts 8 s)")

    def settle(self, f):
        f.wait(lambda g: "improved_counterspell_silence" not in g.auras(0), 5000, "silence end")


@state
class KickLock(Lockout):
    kicker = "kick"

    def __init__(self):
        super().__init__("lock_kick", "Kick lockout (Frost / Holy)", "lockout", "rogue", None, victims=("mage", "priest"),
                         unreachable=dict(_NO_LOCK))


@state
class PummelLock(Lockout):
    kicker = "pummel"

    def __init__(self):
        super().__init__("lock_pummel", "Pummel lockout (Frost / Holy)", "lockout", "warrior", None, victims=("mage", "priest"),
                         unreachable=dict(_NO_LOCK))

    def source_prep(self, f):
        warrior_rage(f, 1)
        stance(f, 1, "berserker_stance")


# disarms ---------------------------------------------------------------------------------------------------------------
@state
class Disarm(State):
    def __init__(self):
        super().__init__("disarm", "Disarm (main hand + ranged)", "disarm", "warrior", "disarm_debuff")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        warrior_rage(f, 1)
        stance(f, 1, "defensive_stance")
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "disarm")


@state
class Dismantle(State):
    def __init__(self):
        super().__init__("dismantle", "Dismantle (every weapon)", "disarm", "rogue", "dismantle_debuff")

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 1, "dismantle")


# the unit's own states ---------------------------------------------------------------------------------------------------
class Own(State):
    own_key = ""

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        settle_gcd(f, 0)

    def fire(self, f):
        _fire(f, 0, self.own_key, face=0)

    def settle(self, f):
        settle_gcd_only(f)


def settle_gcd_only(f: Fight):
    f.wait(lambda g: g.unit(0).gcd_ms == 0, 2000, "own GCD end")


@state
class OwnIceBlock(Own):
    own_key = "ice_block"

    def __init__(self):
        super().__init__("own_ice_block", "own Ice Block", "own", None, "ice_block_aura", victims=("mage",))


@state
class OwnBladestorm(Own):
    own_key = "bladestorm"

    def __init__(self):
        super().__init__("own_bladestorm", "own Bladestorm", "own", None, "bladestorm_aura", victims=("warrior",))

    def prep(self, f):
        victim_prep(f, combat_ok=True)
        for _ in range(400):                                 # rage for a Slam (queue carrier) and the Bladestorm:
            if f.unit(0).power >= 45.0:                      # the opponent's white swings if needed
                break
            f.place(1, 3.0, 0.0, math.pi)
            f.tick()
        f.attempt_geometry()
        settle_gcd(f, 0)


@state
class OwnEvocation(Own):
    own_key = "evocation"

    def __init__(self):
        super().__init__("own_evocation", "own channel (Evocation)", "own", None, "evocation_aura", victims=("mage",))


@state
class OwnPenance(Own):
    own_key = "penance"

    def __init__(self):
        super().__init__("own_penance", "own channel (Penance)", "own", None, "penance_damage_channel",
                         victims=("priest",), note="the damage channel at the opponent (a duel has no friendly target)")


STATE_BY_KEY = {s.key: s for s in STATES}
# the source of each state as an opponent of the victim (own states: any idle opponent at the attempt distance)
OWN_OPPONENT = {"mage": "warrior", "warrior": "rogue", "rogue": "warrior", "priest": "warrior"}


# ---- running a cell -----------------------------------------------------------------------------------------------------
def establish(victim: str, st: State, seed: int = 1, apply: bool = True, slot: str | None = None,
              hook: bool = True) -> Fight:
    """A fight in which the victim (unit 0) is in state `st` (apply=False: the identical setup without it), at the
    attempt geometry, with no GCD running (own states: after their own GCD). `slot`: the slot about to be tested
    (the preparation leaves its cooldown and stance ready). hook=False skips the baseline hook (queue probes)."""
    if victim in st.unreachable:
        raise Unreachable(st.unreachable[victim])
    if victim not in st.victims:
        raise Unreachable("another class's own state")
    f = Fight(victim, st.source or OWN_OPPONENT[victim], seed=seed)
    f.slot_key = slot
    try:
        st.prep(f)
        if apply:
            if isinstance(st, Lockout):
                st.start_cast(f)
            f.fire_tick = f.snap().tick
            st.fire(f)
            f.wait(st.landed, 6000, f"{st.label} landing")
            f.land_tick = f.snap().tick
        elif hook:
            st.baseline(f)
        st.settle(f)
        f.attempt_geometry()
        if apply and not st.active(f):
            raise Unreachable("setup: the state ended before the attempt")
    except BaseException:
        f.close()
        raise
    return f


def attempt(f: Fight, key: str) -> tuple[int, str]:
    """The victim presses `key` (facing its target, standing still): (mask bit before, result)."""
    j = f.slot(0, key)
    m = int(f.mask(0)[j])
    evs = f.act(a0=(j, 0, FC_TARGET))
    return m, outcome(f, evs, 0, f.spell(0, key))


def does_nothing(f: Fight, key: str) -> bool:
    """The policy mask hides a CC breaker with nothing to remove and a reset with nothing to reset (obs.cpp
    does_nothing_now). This mirrors that rule to tell such a hidden-but-castable cell from a real mismatch."""
    sp = R.spells[f.spell(0, key)]
    s = f.unit(0)
    k_cls = R.classes[f.cls[0]]
    for k in range(sp.n_effects):
        ef = sp.effects[k]
        if ef.type == E["EFF_RESET_COOLDOWNS"]:
            return not any((R.spells[i].cd_groups & ef.misc) and s.cd_ms[j] > 0
                           for j, i in enumerate(list(k_cls.slots)[:k_cls.n_slots]))
        if ef.type == E["EFF_APPLY_AURA"] and ef.target == E["TGT_SELF"] and ef.aura >= 0:
            ad = R.auras[ef.aura]
            if not (ad.flags & E["AF_PURGE_ON_APPLY"]) or not (0 < ad.duration_ms <= 1000):
                return False
            im = 0
            for q in range(ad.n_effects):
                if ad.effects[q].type != E["AE_MECHANIC_IMMUNITY"]:
                    return False
                im |= ad.effects[q].misc
            return not any(s.auras[i].caster != 0 and (R.auras[s.auras[i].def_].mechanic & im)
                           for i in range(s.n_auras))
        return False
    return False


# the spell queue: a request made in the last 400 ms of a cast bar (or of a GCD), the state landing before it ends
CAST_CARRIER = {"mage": "frostbolt", "warrior": "slam", "rogue": None, "priest": "flash_heal"}
GCD_CARRIER = {"mage": ("mana_shield", "frost_ward"), "warrior": ("retaliation", "demoralizing_shout"),
               "rogue": ("preparation", "feint"), "priest": ("renew", "shadow_word_pain")}
_PROBE: dict = {}


def slot_spell(victim: str, key: str) -> int:
    ci = MAN.class_index(victim)
    slots = MAN.classes[ci]["slots"]
    k = next(s for s in slots if s == key or s.endswith(":" + key))
    return R.classes[ci].slots[slots.index(k)]


def _carrier_len(victim: str, st: State, carrier: str, seed: int, slot: str) -> int | None:
    """Ticks from the carrier's decision until a request queued behind it may fire (None: it can't be pressed)."""
    k = (victim, st.key, carrier, seed, slot)
    if k not in _PROBE:
        f = establish(victim, st, seed, apply=False, slot=slot, hook=False)
        try:
            r = outcome(f, f.press(0, carrier), 0, f.spell(0, carrier))
            u = f.unit(0)
            ms = u.cast_remaining_ms if u.cast_spell >= 0 else u.gcd_ms
            _PROBE[k] = f.ticks(ms) if r == "ok" and ms > 0 else None
        finally:
            f.close()
    return _PROBE[k]


def _delay(victim: str, st: State, seed: int, slot: str) -> int:
    """Ticks from the source's decision until the state is on (instant CC: 1)."""
    k = (victim, st.key, "delay", seed, slot)
    if k not in _PROBE:
        f = establish(victim, st, seed, slot=slot)
        try:
            _PROBE[k] = f.land_tick - f.fire_tick
        finally:
            f.close()
    return _PROBE[k]


def queue_test(victim: str, st: State, key: str, seed: int = 1) -> str:
    """Queue `key` in the window of a carrier, let the state land before the carrier ends, and report the request's
    fate: 'ok' / FAIL_* (it fired while the state was on), 'after: ...' (it fired only once the state was over),
    'before: ...' (the schedule missed), or 'n/a: why'."""
    if victim in st.unreachable or victim not in st.victims:
        return "n/a: unreachable state"
    sp_x = slot_spell(victim, key)
    x_gcd = R.spells[sp_x].gcd_ms > 0
    if R.spells[sp_x].flags & E["SF_NEXT_SWING"]:
        return "n/a: on-next-swing requests are never queued"
    own = st.kind == "own"
    if own and key == st.own_key:
        return "n/a: the state's own spell"
    if st.kind == "lockout":
        carriers = [LOCK_CAST[victim][0]]
    else:
        carriers = [CAST_CARRIER[victim]] if CAST_CARRIER[victim] else []
        if x_gcd and not own:
            carriers += list(GCD_CARRIER[victim])
    carriers = [c for c in carriers if c != key]
    carrier = glen = None
    for c in carriers:
        glen = _carrier_len(victim, st, c, seed, key)
        if glen:
            carrier = c
            break
    if carrier is None:
        return "n/a: no carrier (cast bar or GCD) to queue behind"
    delay = 0 if own else _delay(victim, st, seed, key)
    # decisions counted from the carrier press (0): the request with 300 ms of the carrier left; the state lands two
    # ticks later. Own states: the unit presses its own spell right after the carrier ends (two requests of
    # SpellCategory 0 cannot both wait in the queue, PlayerUpdates.cpp:2390), so the request fires inside the state.
    i_x = glen - 5
    plan: dict[int, list] = {0: [("v", carrier)]}
    plan.setdefault(i_x, []).append(("v", key))
    if own:
        plan.setdefault(glen + 1, []).append(("v", st.own_key))
    else:
        i_f = i_x + 3 - delay
        while i_f in plan:                                   # never in the same decision as a victim input
            i_f += 1
        plan[i_f] = [("a", None)]
    f = Fight(victim, st.source or OWN_OPPONENT[victim], seed=seed)
    f.slot_key = key
    try:
        st.prep(f)
        mark = None                                          # index into f.events where the request was made
        for i in range(min(plan), max(plan) + 1):
            vic = [k for who, k in plan.get(i, []) if who == "v"]
            fire = any(who == "a" for who, _ in plan.get(i, []))
            if len(vic) > 1 or (fire and vic):
                return "n/a: schedule clash"
            if fire:
                st.fire(f)                                   # the source's decision (one tick)
                continue
            n0 = len(f.events)
            evs = f.act(a0=(f.slot(0, vic[0]), 0, FC_TARGET) if vic else (0, 0, FC_TARGET))
            if vic and vic[0] == key:
                r = outcome(f, evs, 0, sp_x)
                if r != "queued":
                    return f"n/a: not queued ({r})"
                mark = n0
            elif vic and vic[0] == carrier and outcome(f, evs, 0, f.spell(0, carrier)) != "ok":
                return "n/a: carrier failed"
            elif own and vic and vic[0] == st.own_key:
                r = outcome(f, evs, 0, f.spell(0, st.own_key))
                if r != "ok":
                    return f"n/a: the state's spell failed ({r})"
        if mark is None:
            return "n/a: request not made"
        return _resolve(f, st, sp_x, mark)
    except Unreachable as ex:
        return f"n/a: {ex}"
    finally:
        f.close()


def _fate(evs, st: State, sp: int, on: bool, seen: bool = False):
    """Scan events in order: (result or None, state on, state seen on). A channel interrupted by the request itself
    (EV_CAST_INTERRUPT of the channel, then its aura) still counts as on for that request."""
    aura_def = MAN.aura_index(st.aura) if st.aura else -1
    broken_by_cast = False
    for e in evs:
        if e.type == E["EV_CAST_INTERRUPT"] and e.src == 0 and st.kind == "own" and e.extra == E["FAIL_INTERRUPTED"]:
            broken_by_cast = True
        if aura_def >= 0 and e.dst == 0 and e.aura == aura_def:
            if e.type in (E["EV_AURA_APPLY"], E["EV_AURA_REFRESH"]):
                on = seen = True
            elif e.type == E["EV_AURA_REMOVE"] and not broken_by_cast:
                on = False
        if st.kind == "lockout" and e.type == E["EV_INTERRUPT"] and e.dst == 0:
            on = seen = True
        if (st.kind == "own" and st.aura and MAN.auras[aura_def]["hidden"] and e.src == 0 and
                e.type == E["EV_CAST_START"] and 0 <= e.spell < len(MAN.spells) and MAN.spells[e.spell]["key"] == st.own_key):
            on = seen = True                                 # a hidden channel aura (Penance) logs no aura events
        if e.src == 0 and e.spell == sp and e.type in (E["EV_CAST_FAIL"], E["EV_CAST_SUCCESS"], E["EV_CAST_START"]):
            r = FAIL[e.extra] if e.type == E["EV_CAST_FAIL"] else "ok"
            return (r if on else ("after: " if seen else "before: ") + r), on, seen
    return None, on, seen


def _resolve(f: Fight, st: State, sp: int, mark: int, max_ms: float = 20000) -> str:
    """The request's fate, from the events since it was made (mark) and as many more ticks as it takes."""
    r, on, seen = _fate(f.events[mark:], st, sp, False)
    for _ in range(f.ticks(max_ms)):
        if r is not None:
            return r
        hidden = bool(st.aura) and MAN.auras[MAN.aura_index(st.aura)]["hidden"]   # no aura events (Penance's channel)
        if st.kind != "own" or on or hidden:                # resync at the tick boundary
            on = st.active(f)
            seen = seen or on
        r, on, seen = _fate(f.tick(), st, sp, on, seen)
    return r if r is not None else "never fired"


# ---- the expected verdicts: AzerothCore's rules on decoded 3.3.5a Spell.dbc facts ----------------------------------------
# Per action slot, the fields the cast checks read, as decoded from the 3.3.5a (12340) Spell.dbc (docs/cc_audit.md
# cites the ones the open questions turn on):
#   prev   PreventionType: S silence, P pacify, N none            (Spell::CheckCasterAuras S:7204-7210)
#   a5     ATTR5_ALLOW_WHILE_STUNNED / FLEEING / CONFUSED: letters s f c
#   imm    ATTR1_IMMUNITY_PURGES_EFFECT + the spell's own immunity effects (the escape path, S:7137-7152, 7212-7274):
#          a set of mechanics, or "schools" (SCHOOL_IMMUNITY 1 + 126 = every school)
#   wpn    EquippedItemClass weapon: "any" melee weapon in any usable hand, "dagger", "thrown" (ranged slot),
#          "oh" (ATTR3_REQUIRES_OFF_HAND_WEAPON)                    (Spell::CheckItems S:7584, P.h:1270)
#   charge a CHARGE effect: SPELL_FAILED_ROOTED                     (S:6413-6433)
#   swing  ATTR0_ON_NEXT_SWING: the only spells Bladestorm allows   (S:5874-5875)
#   school the school mask a lockout tests                          (Player::ProhibitSpellSchool P:10726-10756)
#   pet    the spell is the pet's: it is checked against the pet, not the owner (PetHandler.cpp:330-420, 1011-1083)
#   cancel pressing it while its own aura is up cancels the aura   (CMSG_CANCEL_AURA, SH:568-602)
LOC_MASK = {"CHARM", "DISORIENTED", "FEAR", "ROOT", "SLEEP", "SNARE", "STUN", "FREEZE", "KNOCKOUT", "POLYMORPH",
            "BANISH", "SHACKLE", "TURN", "HORROR", "DAZE", "SAPPED"}     # IMMUNE_TO_MOVEMENT_IMPAIRMENT_AND_LOSS_CONTROL
_S, _P, _N = "S", "P", "N"
TRINKET = dict(prev=_N, a5="sfc", imm=LOC_MASK)
FACTS = {
    "mage": {
        "frostbolt": dict(prev=_S, school={"frost"}), "ice_lance": dict(prev=_S, school={"frost"}),
        "frost_nova": dict(prev=_S, school={"frost"}),
        "blink": dict(prev=_S, school={"arcane"}, imm={"STUN", "ROOT"}),
        "cone_of_cold": dict(prev=_S, school={"frost"}), "deep_freeze": dict(prev=_S, school={"frost"}),
        "ice_block": dict(prev=_S, school={"frost"}, imm="schools", cancel=True),
        "cold_snap": dict(prev=_S, school={"frost"}), "icy_veins": dict(prev=_S, school={"frost"}),
        "ice_barrier": dict(prev=_S, school={"frost"}), "mana_shield": dict(prev=_S, school={"arcane"}),
        "counterspell": dict(prev=_S, school={"arcane"}), "polymorph": dict(prev=_S, school={"arcane"}),
        "fire_blast": dict(prev=_S, school={"fire"}), "frostfire_bolt": dict(prev=_S, school={"fire", "frost"}),
        "fireball": dict(prev=_S, school={"fire"}), "arcane_explosion": dict(prev=_S, school={"arcane"}),
        "evocation": dict(prev=_S, school={"arcane"}),
        "will_of_the_forsaken": dict(prev=_N, imm={"FEAR", "SLEEP", "CHARM"}),
        "summon_water_elemental": dict(prev=_S, school={"frost"}), "freeze": dict(pet=True),
        "mirror_image": dict(prev=_S, school={"arcane"}), "frost_ward": dict(prev=_S, school={"frost"}),
        "fire_ward": dict(prev=_S, school={"fire"}), "battlemaster": dict(prev=_N), "pvp_trinket": TRINKET,
        "spellsteal": dict(prev=_S, school={"arcane"}),                 # ABI 11 (30449)
    },
    "warrior": {
        "charge": dict(prev=_P, charge=True), "intercept": dict(prev=_P, charge=True),
        "mortal_strike": dict(prev=_P, wpn="any"), "overpower": dict(prev=_P, wpn="any"),
        "rend": dict(prev=_P, wpn="any"), "hamstring": dict(prev=_P, wpn="any"), "piercing_howl": dict(prev=_S),
        "heroic_strike": dict(prev=_P, wpn="any", swing=True), "slam": dict(prev=_P, wpn="any"),
        "execute": dict(prev=_P, wpn="any"), "whirlwind": dict(prev=_P, wpn="any"),
        "bladestorm": dict(prev=_P, wpn="any"),   # its immunity is MECHANIC_IMMUNITY_MASK: not an escape
        "pummel": dict(prev=_P), "disarm": dict(prev=_P), "intimidating_shout": dict(prev=_S),
        "shattering_throw": dict(prev=_N, wpn="any"), "heroic_throw": dict(prev=_P, wpn="any"),
        "thunder_clap": dict(prev=_S), "demoralizing_shout": dict(prev=_S),
        "berserker_rage": dict(prev=_N, imm={"FEAR", "KNOCKOUT", "SAPPED"}),
        "bloodrage": dict(prev=_P), "recklessness": dict(prev=_P), "retaliation": dict(prev=_P),
        "enraged_regeneration": dict(prev=_N, imm={"ENRAGED"}),
        "battle_stance": dict(prev=_P), "defensive_stance": dict(prev=_N), "berserker_stance": dict(prev=_P),
        "blood_fury": dict(prev=_P), "battlemaster": dict(prev=_N), "pvp_trinket": TRINKET,
    },
    "rogue": {
        "stealth": dict(prev=_N), "sinister_strike": dict(prev=_P, wpn="any"), "backstab": dict(prev=_P, wpn="dagger"),
        "hemorrhage": dict(prev=_P, wpn="any"), "ambush": dict(prev=_P, wpn="dagger"), "garrote": dict(prev=_P),
        "cheap_shot": dict(prev=_P, wpn="any"), "sap": dict(prev=_P, wpn="any"), "gouge": dict(prev=_P, wpn="any"),
        "kick": dict(prev=_P), "kidney_shot": dict(prev=_P, wpn="any"), "eviscerate": dict(prev=_P, wpn="any"),
        "rupture": dict(prev=_P, wpn="any"), "slice_and_dice": dict(prev=_P), "expose_armor": dict(prev=_P, wpn="any"),
        "deadly_throw": dict(prev=_P, wpn="thrown"), "fan_of_knives": dict(prev=_P, wpn="any"),
        "shiv": dict(prev=_P, wpn="oh"), "evasion": dict(prev=_P), "sprint": dict(prev=_P), "vanish": dict(prev=_P),
        "blind": dict(prev=_P), "cloak_of_shadows": dict(prev=_P), "dismantle": dict(prev=_P),
        "shadowstep": dict(prev=_P), "preparation": dict(prev=_N), "premeditation": dict(prev=_N),
        "shadow_dance": dict(prev=_N), "arcane_torrent": dict(prev=_S, school={"arcane"}), "feint": dict(prev=_P),
        "battlemaster": dict(prev=_N), "pvp_trinket": TRINKET,
    },
    # ABI 11, the Discipline priest (Spell.dbc 12340): every spell PreventionType SILENCE; only Pain Suppression has
    # ATTR5_ALLOW_WHILE_STUNNED (AzerothCore honours it only with the Glyph of Pain Suppression, which the build has)
    "priest": {
        "power_word_shield": dict(prev=_S, school={"holy"}), "penance": dict(prev=_S, school={"holy"}),
        "flash_heal": dict(prev=_S, school={"holy"}), "renew": dict(prev=_S, school={"holy"}),
        "desperate_prayer": dict(prev=_S, school={"holy"}),
        "pain_suppression": dict(prev=_S, school={"holy"}, a5="s"),
        "power_infusion": dict(prev=_S, school={"holy"}), "inner_focus": dict(prev=_S, school={"physical"}),
        "smite": dict(prev=_S, school={"holy"}), "holy_fire": dict(prev=_S, school={"holy"}),
        "shadow_word_pain": dict(prev=_S, school={"shadow"}), "arcane_torrent": dict(prev=_S, school={"arcane"}),
        "fear_ward": dict(prev=_S, school={"holy"}), "psychic_scream": dict(prev=_S, school={"shadow"}),
        "dispel_magic": dict(prev=_S, school={"holy"}), "mass_dispel": dict(prev=_S, school={"holy"}),
        "shadowfiend": dict(prev=_S, school={"shadow"}), "shadow_word_death": dict(prev=_S, school={"shadow"}),
        "battlemaster": dict(prev=_N), "pvp_trinket": TRINKET,
    },
}
# Per state, the auras on the unit as AzerothCore sees them: aura types, GetAllEffectsMechanicMask (spell mechanic plus
# effect mechanics), school; plus the non-aura parts (a school lockout, the disarmed hands, Bladestorm, a channel).
_A = lambda types, mech, school: dict(types=set(types.split()), mech=set(mech.split()), school=school)   # noqa: E731
EXPECT_STATES = {
    "kidney_shot": [_A("stun", "STUN", "physical")], "cheap_shot": [_A("stun", "STUN", "physical")],
    "deep_freeze": [_A("stun", "STUN", "frost"), _A("root", "ROOT", "frost")],    # + the Frost Nova that froze it
    "charge_stun": [_A("stun", "STUN", "physical")], "intercept_stun": [_A("stun", "STUN", "physical")],
    "sap": [_A("stun", "SAPPED", "physical")], "gouge": [_A("stun", "KNOCKOUT", "physical")],
    "cower": [_A("stun", "FEAR", "physical")],
    "psychic_scream": [_A("fear speed", "FEAR", "shadow")],
    "polymorph": [_A("confuse", "POLYMORPH", "arcane")], "blind": [_A("confuse", "DISORIENTED", "physical")],
    "frost_nova": [_A("root", "ROOT", "frost")], "freeze": [_A("root", "ROOT", "frost")],
    "frostbite": [_A("root", "ROOT", "frost"), _A("snare", "SNARE", "frost")],
    "hamstring_root": [_A("root", "ROOT", "physical"), _A("root", "ROOT", "physical"), _A("snare", "SNARE", "physical")],
    "improved_counterspell": [_A("silence", "SILENCE", "arcane")], "garrote": [_A("silence", "SILENCE", "physical")],
    "arcane_torrent": [_A("silence", "SILENCE", "arcane")],
    "lock_counterspell": dict(lock={"frost"}), "lock_kick": dict(lock={"frost"}), "lock_pummel": dict(lock={"frost"}),
    "disarm": dict(disarm={"main", "ranged"}), "dismantle": dict(disarm={"main", "off", "ranged"}),
    "own_ice_block": [_A("stun", "IMMUNE_SHIELD", "frost")],
    "own_bladestorm": dict(only_next_swing=True), "own_evocation": dict(channel=True), "own_penance": dict(channel=True),
}
STUN_OK = {"STUN", "FREEZE", "HORROR"}
HANDS = {"warrior": {"main"}, "rogue": {"main", "off", "ranged"}, "mage": set(), "priest": set()}   # weapons each kit wields
WPN_HANDS = {"any": {"main", "off"}, "dagger": {"main", "off"}, "thrown": {"ranged"}, "oh": {"off"}}


def check_caster_auras(fx: dict, auras: list) -> str | None:
    """Spell::CheckCasterAuras (Spell.cpp:7122-7280, commit 93927ec): None, or why the cast fails."""
    a5 = fx.get("a5", "")
    stunned = any("stun" in a["types"] for a in auras)
    confused = any("confuse" in a["types"] for a in auras)
    fleeing = any("fear" in a["types"] for a in auras)
    silenced = any("silence" in a["types"] for a in auras)
    prevented = None
    if stunned:
        if "s" in a5:
            if any("stun" in a["types"] and a["mech"] and not (a["mech"] & STUN_OK) for a in auras):
                prevented = "stunned"
        else:
            prevented = "stunned"
    elif confused and "c" not in a5:
        prevented = "confused"
    elif fleeing and "f" not in a5:
        prevented = "fleeing"
    if prevented is None and silenced and fx.get("prev") == _S:
        prevented = "silenced"
    imm = fx.get("imm")
    if prevented and imm:
        for a in auras:
            if imm == "schools" or (a["mech"] & imm):
                continue
            if "stun" in a["types"] and not ("s" in a5 and "STUN" in a["mech"]):
                return "stunned"
            if "confuse" in a["types"] and "c" not in a5:
                return "confused"
            if "fear" in a["types"] and "f" not in a5:
                return "fleeing"
            if "silence" in a["types"] and fx.get("prev") in (_S, _P):
                return "silenced"
        return None
    return prevented


def expected(victim: str, key: str, state_key: str) -> tuple[str, str]:
    """('allow' | 'block', why) for the slot `key` of `victim` in the state, by AzerothCore's rules."""
    fx = FACTS[victim][key.split(":")[-1]]
    spec = EXPECT_STATES[state_key]
    if fx.get("pet"):
        return "allow", "the pet casts it: the owner's state is not checked"
    if isinstance(spec, dict):
        if spec.get("only_next_swing"):
            return ("allow", "on-next-swing") if fx.get("swing") else ("block", "ALLOW_ONLY_ABILITY: SPELL_IN_PROGRESS")
        if spec.get("channel"):
            return "allow", "a new cast interrupts the channel (Unit::SetCurrentCastedSpell)"
        if "lock" in spec:
            lock = {LOCK_CAST[victim][1]} if victim in LOCK_CAST else spec["lock"]
            hit = fx.get("prev") == _S and bool(fx.get("school", set()) & lock)
            return ("block", "school lockout") if hit else ("allow", "")
        if "disarm" in spec:
            w = fx.get("wpn")
            if not w:
                return "allow", ""
            usable = (HANDS[victim] - spec["disarm"]) & WPN_HANDS[w]
            return ("allow", "") if usable else ("block", "no usable weapon (EQUIPPED_ITEM_CLASS)")
    auras = spec
    if state_key == "own_ice_block" and fx.get("cancel"):
        return "allow", "cancels its own aura"
    why = check_caster_auras(fx, auras)
    if why:
        return "block", why
    if fx.get("charge") and any("root" in a["types"] for a in auras):
        return "block", "rooted (CHARGE effect)"
    return "allow", ""


# ---- verdicts and the matrix ------------------------------------------------------------------------------------------
CC_CODES = {"stun": {"FAIL_STUNNED"}, "incap": {"FAIL_STUNNED"}, "confuse": {"FAIL_LOC"}, "fear": {"FAIL_LOC"},
            "root": {"FAIL_ROOTED"}, "silence": {"FAIL_SILENCED", "FAIL_PACIFIED"}, "lockout": {"FAIL_LOCKED"},
            "disarm": {"FAIL_DISARMED"}}
OWN_CODES = {"own_ice_block": {"FAIL_STUNNED"}, "own_bladestorm": {"FAIL_STATE"}, "own_evocation": {"FAIL_CASTING"},
             "own_penance": {"FAIL_CASTING"}}
# the engine's check order (combat.cpp try_cast_impl): a baseline failing at an earlier check hides the state's check
LEVEL = {"FAIL_DEAD": 1, "FAIL_TARGET_STATE": 9, "FAIL_COUNTDOWN": 1, "FAIL_STUNNED": 2, "FAIL_LOC": 2,
         "FAIL_SILENCED": 2, "FAIL_PACIFIED": 2, "FAIL_LOCKED": 3, "FAIL_NOT_ENABLED": 5, "FAIL_CASTING": 6,
         "FAIL_COOLDOWN": 6, "FAIL_GCD": 6, "FAIL_POWER": 7, "FAIL_STANCE": 7, "FAIL_NO_COMBO": 7,
         "FAIL_NOT_STEALTHED": 7, "FAIL_STATE": 5, "FAIL_DISARMED": 8, "FAIL_WEAPON": 8, "FAIL_IN_COMBAT": 8,
         "FAIL_ROOTED": 8, "FAIL_NOT_VISIBLE": 9, "FAIL_RANGE": 9, "FAIL_LOS": 9, "FAIL_TARGET_HP": 9,
         "FAIL_FACING": 9, "FAIL_MOVING": 0}
STATE_LEVEL = {"stun": 2, "incap": 2, "confuse": 2, "fear": 2, "silence": 2, "lockout": 3, "disarm": 8, "root": 8,
               "own_ice_block": 2, "own_bladestorm": 4, "own_evocation": 6, "own_penance": 6}


def engine_verdict(st: State, cast: str, base: str, extra_codes=()) -> str:
    """'block' (the state made it fail), 'allow' (the state changed nothing), '?' (the baseline already failed at a
    check that comes before the state's check, so the cell says nothing)."""
    codes = (OWN_CODES.get(st.key) or CC_CODES[st.kind]) | set(extra_codes)
    lvl = STATE_LEVEL.get(st.key) or STATE_LEVEL[st.kind]
    if cast in codes and cast != base:
        return "block"
    if st.key == "own_bladestorm" and cast == "FAIL_STATE":
        return "block"     # the ALLOW_ONLY_ABILITY check precedes every other FAIL_STATE (stance, excluded aura)
    if base.startswith("FAIL") and LEVEL.get(base, 9) < lvl and cast == base:
        return "?"
    if cast == base or cast in ("ok", "queued"):
        return "allow"
    return "?"


def queue_verdict(st: State, q: str, base: str) -> str | None:
    """The queued request's fate in the same terms as engine_verdict (None: no queue test)."""
    if q.startswith("n/a") or q in ("never fired",) or q.startswith("before:"):
        return None
    if q.startswith("after:"):
        return "after"
    extra = ("FAIL_SILENCED",) if st.key == "lock_counterspell" else ()   # it fires during the 4 s silence too
    return engine_verdict(st, q, base, extra)


def run(classes=CLASSES, states=None, queue=True, seed=1, log=print) -> dict:
    states = [STATE_BY_KEY[k] for k in states] if states else STATES
    out = {"classes": {}, "states": [dict(key=s.key, label=s.label, kind=s.kind, source=s.source, aura=s.aura,
                                          note=s.note) for s in states]}
    for victim in classes:
        slots = MAN.classes[MAN.class_index(victim)]["slots"]
        cls_out = out["classes"].setdefault(victim, {"slots": slots, "cells": {}})
        for st in states:
            t0 = time.time()
            row = {}
            try:
                fb = establish(victim, st, seed, apply=False)
                fb.close()
                fs = establish(victim, st, seed)
                fs.close()
            except Unreachable as ex:
                cls_out["cells"][st.key] = {"unreachable": str(ex)}
                log(f"  {victim:8s} {st.key:22s} unreachable: {ex}")
                continue
            for key in slots:
                short = key.split(":")[-1]
                try:
                    fb = establish(victim, st, seed, apply=False, slot=short)
                    try:
                        bmask, base = attempt(fb, short)
                    finally:
                        fb.close()
                    f = establish(victim, st, seed, slot=short)
                    try:
                        mask, cast = attempt(f, short)
                        nothing = does_nothing(f, short) if mask == 0 and cast == "ok" else False
                    finally:
                        f.close()
                except Unreachable as ex:     # a slot-specific preparation can fail
                    row[short] = dict(mask=None, cast="unreached", base="unreached", base_mask=None,
                                      queue=f"n/a: {ex}", engine="?", expected=expected(victim, short, st.key)[0],
                                      why=str(ex), hidden_noop=False)
                    continue
                q = queue_test(victim, st, short, seed) if queue else "n/a: not run"
                ev = engine_verdict(st, cast, base)
                xv, why = expected(victim, short, st.key)
                row[short] = dict(mask=mask, cast=cast, base=base, base_mask=bmask, queue=q, engine=ev,
                                  expected=xv, why=why, hidden_noop=nothing)
            cls_out["cells"][st.key] = row
            log(f"  {victim:8s} {st.key:22s} {time.time() - t0:5.1f} s")
    out["findings"] = findings(out)
    return out


def findings(out: dict) -> list[dict]:
    """Every disagreement: mask vs engine, queue vs direct, engine vs expected."""
    res = []
    for victim, c in out["classes"].items():
        for sk, row in c["cells"].items():
            if "unreachable" in row:
                continue
            st = STATE_BY_KEY[sk]
            for key, x in row.items():
                where = dict(cls=victim, state=sk, slot=key, cast=x["cast"], base=x["base"], mask=x["mask"],
                             queue=x["queue"], expected=x["expected"], why=x["why"])
                ok_cast = x["cast"] in ("ok", "queued")
                if x["mask"] == 1 and not ok_cast:
                    res.append(dict(where, kind="mask allows, engine fails"))
                if x["mask"] == 0 and ok_cast and not x["hidden_noop"]:
                    res.append(dict(where, kind="engine allows, mask hides"))
                if x["engine"] in ("allow", "block") and x["engine"] != x["expected"]:
                    res.append(dict(where, kind=f"engine {x['engine']}s, AzerothCore {x['expected']}s"))
                qv = queue_verdict(st, x["queue"], x["base"])
                qexp = x["engine"]
                if st.key == "lock_counterspell":   # the request fires during the 4 s silence too
                    sx, _ = expected(victim, key, "improved_counterspell")
                    qexp = "block" if (sx == "block" or x["engine"] == "block") else x["engine"]
                if qv == "after":
                    res.append(dict(where, kind="queued request waited for the state to end"))
                elif qv in ("allow", "block") and qexp in ("allow", "block") and qv != qexp:
                    res.append(dict(where, kind=f"queued request {qv}ed, direct press {qexp}ed"))
    return res


def markdown(out: dict) -> str:
    """Per state: what each class can use (engine), and the mismatches."""
    lines = ["# CC matrix (generated by tools/cc_matrix.py)", ""]
    lines.append("Cell legend: the slots the engine lets the unit use in the state (the CC changed nothing for them); "
                 "`!` marks a disagreement listed under Findings. `?` slots: the setup could not show the state's "
                 "check (an earlier prerequisite already failed).")
    lines.append("")
    for s in out["states"]:
        lines.append(f"## {s['label']} (`{s['key']}`, {s['kind']})")
        if s["note"]:
            lines.append(f"_{s['note']}_")
        lines.append("")
        for victim, c in out["classes"].items():
            row = c["cells"].get(s["key"])
            if row is None:
                continue
            if "unreachable" in row:
                lines.append(f"- **{victim}**: not reachable ({row['unreachable']})")
                continue
            allow = [k for k, x in row.items() if x["engine"] == "allow"]
            unk = [k for k, x in row.items() if x["engine"] == "?"]
            bad = {k for k, x in row.items() if x["engine"] in ("allow", "block") and x["engine"] != x["expected"]}
            txt = ", ".join(k + ("!" if k in bad else "") for k in allow) or "nothing"
            lines.append(f"- **{victim}** can use: {txt}" + (f" — blocked but expected usable: "
                                                             f"{', '.join(k + '!' for k in sorted(bad - set(allow)))}"
                                                             if bad - set(allow) else ""))
            if unk:
                lines.append(f"  - undetermined: {', '.join(unk)}")
        lines.append("")
    lines.append("## Findings")
    lines.append("")
    for x in out["findings"]:
        lines.append(f"- {x['cls']} / {x['state']} / {x['slot']}: {x['kind']} (cast {x['cast']}, baseline {x['base']}, "
                     f"mask {x['mask']}, queue {x['queue']}; expected {x['expected']} {x['why']})")
    if not out["findings"]:
        lines.append("none")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--classes", default=",".join(CLASSES))
    ap.add_argument("--states", default="")
    ap.add_argument("--no-queue", action="store_true")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--json", default=str(REPO / "build" / "cc_matrix.json"))
    ap.add_argument("--md", default=str(REPO / "build" / "cc_matrix.md"))
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if a.list:
        for s in STATES:
            print(f"{s.key:22s} {s.kind:8s} {s.source or 'own':8s} {s.label}  {s.note}")
        return 0
    t0 = time.time()
    out = run(a.classes.split(","), [k for k in a.states.split(",") if k] or None, queue=not a.no_queue, seed=a.seed)
    Path(a.json).parent.mkdir(parents=True, exist_ok=True)
    Path(a.json).write_text(json.dumps(out, indent=1), encoding="utf-8")
    Path(a.md).write_text(markdown(out), encoding="utf-8")
    print(f"{len(out['findings'])} findings, {time.time() - t0:.0f} s -> {a.json}, {a.md}")
    for x in out["findings"]:
        print(f"  {x['cls']:8s} {x['state']:22s} {x['slot']:24s} {x['kind']}: cast {x['cast']} base {x['base']} "
              f"mask {x['mask']} queue {x['queue']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
