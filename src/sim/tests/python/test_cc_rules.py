"""Crowd-control rules on the real wotlk335 data (docs/cc_audit.md).

Part 1 pins the CC matrix of tools/cc_matrix.py: for every class, every action slot and every restricting state the
rules can produce, the engine's verdict (what the unit can still use), the policy's action mask, and the spell
queue must agree with each other and with the table below, which follows AzerothCore (Spell::CheckCasterAuras and
the other cast checks) on the decoded 3.3.5a Spell.dbc values.
Part 2 checks the dynamics: interrupts, swings, movement, damage breaks, Ice Block, pets, Bladestorm, 2v2.
Run: python -m pytest tests/python -q"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(REPO / "tools"))
from duelgym import core  # noqa: E402

try:
    core.load_library()
except OSError:
    pytest.skip("duelcore library not built", allow_module_level=True)

import cc_matrix as cm  # noqa: E402

E, MAN, R = cm.E, cm.MAN, cm.R
FC = E["FC_TARGET"]

# ---- part 1: the matrix ------------------------------------------------------------------------------------------------
# the priest (ABI 11): Pain Suppression is ALLOW_WHILE_STUNNED, which AzerothCore honours with the Glyph of Pain
# Suppression (the build has it) and only in STUN / FREEZE / HORROR stuns (Spell.cpp:7156-7159, 7175)
STUN_USABLE = {"mage": {"blink", "ice_block", "freeze", "pvp_trinket"}, "warrior": {"pvp_trinket"},
               "rogue": {"pvp_trinket"}, "priest": {"pain_suppression", "pvp_trinket"}}
INCAP_USABLE = {"mage": {"ice_block", "freeze", "pvp_trinket"}, "warrior": {"berserker_rage", "pvp_trinket"},
                "rogue": {"pvp_trinket"}, "priest": {"pvp_trinket"}}
CONFUSE_USABLE = {"mage": {"ice_block", "freeze", "pvp_trinket"}, "warrior": {"pvp_trinket"}, "rogue": {"pvp_trinket"},
                  "priest": {"pvp_trinket"}}
# hard states: the slots that stay usable (everything else is blocked)
USABLE = {
    "kidney_shot": STUN_USABLE, "cheap_shot": STUN_USABLE, "deep_freeze": STUN_USABLE, "charge_stun": STUN_USABLE,
    "intercept_stun": STUN_USABLE,
    "sap": INCAP_USABLE, "gouge": INCAP_USABLE,
    "cower": {"mage": {"ice_block", "will_of_the_forsaken", "freeze", "pvp_trinket"},
              "warrior": {"berserker_rage", "pvp_trinket"}, "rogue": {"pvp_trinket"}, "priest": {"pvp_trinket"}},
    # ABI 11: the priest's fear (MOD_FEAR, mechanic FEAR): the escapes whose immunity covers FEAR, and Ice Block
    "psychic_scream": {"mage": {"ice_block", "will_of_the_forsaken", "freeze", "pvp_trinket"},
                       "warrior": {"berserker_rage", "pvp_trinket"}, "rogue": {"pvp_trinket"}, "priest": {"pvp_trinket"}},
    "polymorph": CONFUSE_USABLE, "blind": CONFUSE_USABLE,
    "own_ice_block": {"mage": {"ice_block", "freeze"}},          # pressing Ice Block cancels it; Freeze is the pet's
    "own_bladestorm": {"warrior": {"heroic_strike"}},
}
MAGE_SILENCE = {k for k, f in cm.FACTS["mage"].items() if f.get("prev") == "S"}   # incl. Ice Block (contested)
FROST_LOCK = {"frostbolt", "ice_lance", "frost_nova", "cone_of_cold", "deep_freeze", "ice_block", "cold_snap",
              "icy_veins", "ice_barrier", "summon_water_elemental", "frostfire_bolt", "frost_ward"}
WARRIOR_WEAPON = {"mortal_strike", "overpower", "rend", "hamstring", "heroic_strike", "slam", "execute", "whirlwind",
                  "bladestorm", "shattering_throw", "heroic_throw"}
ROGUE_WEAPON = {"sinister_strike", "backstab", "hemorrhage", "ambush", "cheap_shot", "sap", "gouge", "kidney_shot",
                "eviscerate", "rupture", "expose_armor", "deadly_throw", "fan_of_knives", "shiv"}
ROOT_BLOCKED = {"mage": set(), "warrior": {"charge", "intercept"}, "rogue": set(), "priest": set()}
PRIEST_SILENCE = {k for k, f in cm.FACTS["priest"].items() if f.get("prev") == "S"}   # all but the trinkets
SILENCE_BLOCKED = {"mage": MAGE_SILENCE, "rogue": {"arcane_torrent"},
                   "warrior": {"piercing_howl", "intimidating_shout", "thunder_clap", "demoralizing_shout"},
                   "priest": PRIEST_SILENCE}
# a Holy lockout (the priest's Flash Heal kicked): the Shadow spells, Arcane Torrent and Inner Focus (Physical) stay
HOLY_LOCK = {"power_word_shield", "penance", "flash_heal", "renew", "desperate_prayer", "pain_suppression",
             "power_infusion", "smite", "holy_fire", "fear_ward", "dispel_magic", "mass_dispel"}
# soft states: the slots that are blocked (everything else stays usable)
BLOCKED = {
    "frost_nova": ROOT_BLOCKED, "freeze": ROOT_BLOCKED, "frostbite": ROOT_BLOCKED, "hamstring_root": ROOT_BLOCKED,
    "improved_counterspell": SILENCE_BLOCKED, "garrote": SILENCE_BLOCKED, "arcane_torrent": SILENCE_BLOCKED,
    "lock_counterspell": {"mage": FROST_LOCK, "priest": HOLY_LOCK}, "lock_kick": {"mage": FROST_LOCK, "priest": HOLY_LOCK},
    "lock_pummel": {"mage": FROST_LOCK, "priest": HOLY_LOCK},
    "disarm": {"mage": set(), "warrior": WARRIOR_WEAPON, "rogue": {"deadly_throw"}, "priest": set()},
    "dismantle": {"mage": set(), "warrior": WARRIOR_WEAPON, "rogue": ROGUE_WEAPON, "priest": set()},
    "own_evocation": {"mage": set()},                             # a new cast interrupts the channel
    "own_penance": {"priest": set()},                             # the same for the priest's Penance
}
# AzerothCore lets the server cast Ice Block through a silence (its school immunity skips the silence aura in the
# CheckCasterAuras escape path); the engine follows the 3.3.5a client, which greys PreventionType-SILENCE spells out
# while silenced. Contested: docs/cc_audit.md lists the evidence. Changing it means editing this set.
CONTESTED = {("mage", "improved_counterspell", "ice_block"), ("mage", "garrote", "ice_block"),
             ("mage", "arcane_torrent", "ice_block")}
# states a class cannot be put in (a school lockout needs a PreventionType-SILENCE cast to interrupt)
UNREACHABLE = {("warrior", "lock_counterspell"), ("warrior", "lock_kick"), ("warrior", "lock_pummel"),
               ("rogue", "lock_counterspell"), ("rogue", "lock_kick"), ("rogue", "lock_pummel")}
# cells the setup cannot decide: the openers need stealth, which any hostile aura removes; Overpower needs a dodge;
# Evocation inside its own channel is on its own cooldown
UNDECIDABLE_SLOTS = {"rogue": {"ambush", "garrote", "cheap_shot", "sap", "premeditation"},
                     "warrior": {"overpower"}}
UNDECIDABLE_CELLS = {("mage", "own_evocation", "evocation"), ("priest", "own_penance", "penance")}


def pinned(cls: str, state: str, slot: str) -> str:
    if state in USABLE:
        return "allow" if slot in USABLE[state].get(cls, set()) else "block"
    return "block" if slot in BLOCKED[state][cls] else "allow"


@pytest.fixture(scope="module")
def matrix():
    return cm.run(log=lambda *a: None)


def cells(matrix):
    for cls, c in matrix["classes"].items():
        for sk, row in c["cells"].items():
            if "unreachable" in row:
                continue
            for slot, x in row.items():
                yield cls, sk, slot, x


def test_every_class_slot_and_state_is_covered(matrix):
    assert {s.key for s in cm.STATES} == set(USABLE) | set(BLOCKED)
    for cls in cm.CLASSES:
        assert len(matrix["classes"][cls]["slots"]) == {"mage": 27, "warrior": 30, "rogue": 32, "priest": 20}[cls]
        for st in cm.STATES:
            row = matrix["classes"][cls]["cells"][st.key]
            reach = "unreachable" not in row
            own_other = st.kind == "own" and cls not in st.victims
            assert reach == ((cls, st.key) not in UNREACHABLE and not own_other), (cls, st.key)


def test_the_engine_follows_the_pinned_matrix(matrix):
    bad, undecided = [], []
    for cls, sk, slot, x in cells(matrix):
        want = pinned(cls, sk, slot)
        if x["engine"] == "?":
            undecided.append((cls, sk, slot))
        elif x["engine"] != want:
            bad.append((cls, sk, slot, x["cast"], x["base"], want))
    assert not bad
    assert [c for c in undecided if c[2] not in UNDECIDABLE_SLOTS.get(c[0], ()) and c not in UNDECIDABLE_CELLS] == []


def test_the_pinned_matrix_is_azerothcores_except_the_contested_cells(matrix):
    diff = {(cls, sk, slot) for cls, sk, slot, x in cells(matrix) if pinned(cls, sk, slot) != x["expected"]}
    assert diff == CONTESTED


def test_the_mask_and_the_engine_agree(matrix):
    """The policy never sees a legal action hidden, nor a failing one offered; only a spell that would do nothing
    now (a CC breaker with nothing to break, a reset with nothing to reset) is hidden although castable."""
    for cls, sk, slot, x in cells(matrix):
        if x["cast"] == "unreached":
            continue
        ok = x["cast"] in ("ok", "queued")
        if x["mask"] == 1:
            assert ok, (cls, sk, slot, x["cast"])
        elif ok:
            assert x["hidden_noop"], (cls, sk, slot)


def test_a_queued_request_meets_the_same_rules(matrix):
    """A request queued in the 400 ms window just before the state lands fires during it and passes or fails
    exactly as a fresh press would (it is not held back until the state is over)."""
    tested = 0
    for cls, sk, slot, x in cells(matrix):
        q = x["queue"]
        if q.startswith("n/a"):
            continue
        assert not q.startswith(("after:", "before:")) and q != "never fired", (cls, sk, slot, q)
        qv = cm.queue_verdict(cm.STATE_BY_KEY[sk], q, x["base"])
        if qv == "?":       # the carrier itself spent a prerequisite (Slam's rage), or the slot is undecidable
            continue
        tested += 1
        if x["engine"] in ("allow", "block") and sk != "lock_counterspell":
            assert qv == x["engine"], (cls, sk, slot, q, x["cast"])
        if sk == "lock_counterspell" and cm.FACTS[cls][slot].get("prev") == "S":
            assert qv == "block"                                # the queued request meets the 4 s silence too
    assert tested > 1300


_TRINKET = {"kidney_shot", "cheap_shot", "deep_freeze", "charge_stun", "intercept_stun", "sap", "gouge", "cower",
            "polymorph", "blind", "psychic_scream"}
ESCAPES = {   # docs/research/mechanics_v2.md §3.6: the states each escape works in (and no others)
    ("mage", "pvp_trinket"): _TRINKET, ("warrior", "pvp_trinket"): _TRINKET, ("rogue", "pvp_trinket"): _TRINKET,
    ("priest", "pvp_trinket"): _TRINKET,
    ("mage", "blink"): {"kidney_shot", "cheap_shot", "deep_freeze", "charge_stun", "intercept_stun"},
    ("mage", "ice_block"): {"kidney_shot", "cheap_shot", "deep_freeze", "charge_stun", "intercept_stun", "sap",
                            "gouge", "cower", "polymorph", "blind", "psychic_scream", "own_ice_block"},   # inside it: the cancel
    ("mage", "will_of_the_forsaken"): {"cower", "psychic_scream"},
    ("warrior", "berserker_rage"): {"sap", "gouge", "cower", "psychic_scream"},
    # Pain Suppression (not an escape: no immunity) is castable in the STUN-mechanic stuns only, with its glyph
    ("priest", "pain_suppression"): {"kidney_shot", "cheap_shot", "deep_freeze", "charge_stun", "intercept_stun"},
}
HARD = ("kidney_shot", "cheap_shot", "deep_freeze", "charge_stun", "intercept_stun", "sap", "gouge", "cower",
        "polymorph", "blind", "psychic_scream", "own_ice_block")


def test_escapes_work_in_exactly_their_states(matrix):
    for (cls, slot), states in ESCAPES.items():
        row = matrix["classes"][cls]["cells"]
        works = {sk for sk in HARD if sk in row and "unreachable" not in row[sk] and row[sk][slot]["engine"] == "allow"}
        assert works == states, (cls, slot, works ^ states)
        for sk in states:   # and it really gets the unit out
            assert row[sk][slot]["cast"] == "ok", (cls, slot, sk)


@pytest.mark.parametrize("cls,state,slot", [("mage", "kidney_shot", "blink"), ("mage", "sap", "pvp_trinket"),
                                            ("mage", "cower", "will_of_the_forsaken"), ("mage", "blind", "ice_block"),
                                            ("warrior", "gouge", "berserker_rage"), ("rogue", "polymorph", "pvp_trinket"),
                                            ("priest", "psychic_scream", "pvp_trinket"),
                                            ("warrior", "psychic_scream", "berserker_rage"),
                                            ("mage", "psychic_scream", "will_of_the_forsaken")])
def test_an_escape_removes_the_state(cls, state, slot):
    st = cm.STATE_BY_KEY[state]
    f = cm.establish(cls, st, slot=slot)
    try:
        assert st.active(f)
        _, r = cm.attempt(f, slot)
        assert r == "ok" and not st.active(f)
        assert not f.unit(0).state & (E["US_STUNNED"] | E["US_CONFUSED"]) or slot == "ice_block"
    finally:
        f.close()


# ---- part 2: dynamics ------------------------------------------------------------------------------------------------
def interrupts(evs, unit):
    return [(MAN.spells[e.spell]["key"], cm.FAIL[e.extra]) for e in evs
            if e.type == E["EV_CAST_INTERRUPT"] and e.src == unit]


def white(evs, unit):
    return [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == unit and e.spell == -1 and e.aura == -1]


def cast_ok(f, evs, unit, key):
    return cm.outcome(f, evs, unit, f.spell(unit, key)) == "ok"


def fight(victim, state_key, slot=None):
    """The victim prepared for the state, the CC not cast yet (the state's own preparation)."""
    f = cm.Fight(victim, cm.STATE_BY_KEY[state_key].source or cm.OWN_OPPONENT[victim])
    f.slot_key = slot
    cm.STATE_BY_KEY[state_key].prep(f)
    return f


def test_stun_and_confuse_interrupt_a_cast_bar_and_refund_its_gcd():
    """SetStunned / SetConfused -> CastStop (U:13917-14079); Spell::cancel refunds the GCD of a cast bar (S:3809)."""
    f = fight("mage", "kidney_shot")
    assert cast_ok(f, f.press(0, "frostbolt"), 0, "frostbolt")
    f.tick(6)
    assert f.unit(0).gcd_ms > 0
    evs = f.press(1, "kidney_shot")
    assert interrupts(evs, 0) == [("frostbolt", "FAIL_STUNNED")]
    assert f.unit(0).cast_spell < 0 and f.unit(0).gcd_ms == 0
    f.close()
    f = fight("mage", "polymorph")                              # a sheep landing mid-Frostbolt
    assert cast_ok(f, f.press(1, "polymorph"), 1, "polymorph")
    f.tick(4)
    assert cast_ok(f, f.press(0, "frostbolt"), 0, "frostbolt")
    evs = []
    for _ in range(40):
        evs += f.tick()
        if "polymorph_aura" in f.auras(0):
            break
    assert [k for k, _ in interrupts(evs, 0)] == ["frostbolt"]
    assert f.unit(0).cast_spell < 0 and f.unit(0).gcd_ms == 0
    f.close()


def test_a_stun_ends_a_channel_and_keeps_its_gcd():
    """A channel is in SPELL_STATE_CASTING: Spell::cancel removes its auras but refunds no GCD."""
    f = fight("mage", "kidney_shot")
    assert cast_ok(f, f.press(0, "evocation", face=0), 0, "evocation")
    f.tick(10)
    gcd = f.unit(0).gcd_ms
    assert f.unit(0).state & E["US_CHANNELING"] and gcd > 0
    evs = f.press(1, "kidney_shot")
    assert [k for k, _ in interrupts(evs, 0)] == ["evocation"]
    assert "evocation_aura" not in f.auras(0) and f.unit(0).gcd_ms == gcd - 50
    f.close()


def test_a_silence_interrupts_only_silence_type_casts():
    """HandleAuraModSilence (SAE:3149-3166): only current spells with PreventionType SILENCE are stopped."""
    f = fight("mage", "arcane_torrent")
    assert cast_ok(f, f.press(0, "frostbolt"), 0, "frostbolt")
    f.tick(4)
    evs = f.press(1, "arcane_torrent", face=0)
    assert "arcane_torrent_silence" in f.auras(0)
    assert interrupts(evs, 0) == [("frostbolt", "FAIL_SILENCED")] and f.unit(0).gcd_ms == 0
    f.close()
    f = fight("warrior", "arcane_torrent")
    assert cast_ok(f, f.press(0, "slam"), 0, "slam")              # Slam: PreventionType PACIFY
    f.tick(4)
    evs = f.press(1, "arcane_torrent", face=0)
    assert "arcane_torrent_silence" in f.auras(0) and not interrupts(evs, 0) and f.unit(0).cast_spell >= 0
    evs = f.tick(40)
    assert any(e.type == E["EV_CAST_SUCCESS"] and e.src == 0 and e.spell == f.spell(0, "slam") for e in evs)
    f.close()


def test_a_lockout_locks_only_the_school_it_interrupted():
    """EffectInterruptCast + ProhibitSpellSchool (SE:3921-3952, P:10726-10756)."""
    f = fight("mage", "lock_kick")
    assert cast_ok(f, f.press(0, "polymorph"), 0, "polymorph")
    f.tick(2)
    evs = f.press(1, "kick")
    assert interrupts(evs, 0) == [("polymorph", "FAIL_INTERRUPTED")] and f.unit(0).gcd_ms == 0
    lock = list(f.unit(0).lock_ms)
    assert lock[E["SCHOOL_ARCANE"]] > 0 and lock[E["SCHOOL_FROST"]] == 0 and lock[E["SCHOOL_FIRE"]] == 0
    for key in ("polymorph", "counterspell", "blink", "evocation"):
        assert cm.fail_of(f.press(0, key, face=0), 0, f.spell(0, key)) == "FAIL_LOCKED", key
    assert cast_ok(f, f.press(0, "frostbolt"), 0, "frostbolt")   # a Frost cast runs through the Arcane lock
    evs = f.tick(45)
    assert any(e.type == E["EV_CAST_SUCCESS"] and e.src == 0 and e.spell == f.spell(0, "frostbolt") for e in evs)
    f.close()
    f = fight("mage", "lock_kick")                                # Frostfire Bolt locks both of its schools
    assert cast_ok(f, f.press(0, "frostfire_bolt"), 0, "frostfire_bolt")
    f.tick(2)
    f.press(1, "kick")
    lock = list(f.unit(0).lock_ms)
    assert lock[E["SCHOOL_FIRE"]] > 0 and lock[E["SCHOOL_FROST"]] > 0 and lock[E["SCHOOL_ARCANE"]] == 0
    assert cm.fail_of(f.press(0, "fire_blast"), 0, f.spell(0, "fire_blast")) == "FAIL_LOCKED"
    assert cast_ok(f, f.press(0, "polymorph"), 0, "polymorph")
    f.close()
    f = fight("mage", "lock_pummel")                              # a channel: kicked, locked, its GCD kept
    assert cast_ok(f, f.press(0, "evocation", face=0), 0, "evocation")
    f.tick(4)
    gcd = f.unit(0).gcd_ms
    evs = f.press(1, "pummel")
    assert interrupts(evs, 0) == [("evocation", "FAIL_INTERRUPTED")]
    assert f.unit(0).lock_ms[E["SCHOOL_ARCANE"]] > 0 and f.unit(0).gcd_ms == gcd - 50
    f.close()


NO_SWING = ["kidney_shot", "cheap_shot", "deep_freeze", "charge_stun", "intercept_stun", "sap", "gouge", "cower",
            "polymorph", "blind"]


@pytest.mark.parametrize("victim", ["warrior", "rogue"])
@pytest.mark.parametrize("state", NO_SWING)
def test_no_white_swings_under_loss_of_control(victim, state):
    """AttackerStateUpdate returns on UNIT_STATE_LOST_CONTROL (U:2769); confuse and fear also stop the attack."""
    st = cm.STATE_BY_KEY[state]
    for apply in (False, True):            # the control run proves the victim swings in this geometry
        f = cm.establish(victim, st, apply=apply)
        try:
            f.place(0, 0.0, 0.0, 0.0)
            f.place(1, 2.0, 0.0, 0.0)      # in reach; the source faces away so that it cannot break the CC itself
            evs, on = [], 0
            for _ in range(80):            # one full swing (the warrior's 3.3 s)
                if apply and not st.active(f):
                    break
                on += 1
                evs += f.act(a0=(0, 0, FC), a1=(0, 0, 0))
                if not apply and white(evs, 0):
                    break
            if apply:
                assert on >= 10 and not white(evs, 0), (victim, state, on)
            else:
                assert white(evs, 0), (victim, state)
        finally:
            f.close()


def test_retaliation_never_counterattacks_while_its_owner_is_stunned():
    """spell_warr_retaliation::CheckProc (SWr:899-904)."""
    f = fight("warrior", "kidney_shot")
    assert cast_ok(f, f.press(0, "retaliation", face=0), 0, "retaliation")
    cm.settle_gcd(f, 0)
    assert cast_ok(f, f.press(1, "kidney_shot"), 1, "kidney_shot")
    f.set_debug(E["DBG_FORCE_HIT"] | E["DBG_FORCE_NOCRIT"])     # procs on (Retaliation procs at 100 %)
    f.place(0, 0.0, 0.0, 0.0)
    f.place(1, 2.0, 0.0, math.pi)          # the rogue swings at the warrior's front
    counter = MAN.spell_index("retaliation_strike")
    during, after = [], []
    for _ in range(140):
        stunned = bool(f.unit(0).state & E["US_STUNNED"])
        evs = f.act()
        (during if stunned else after).extend(e for e in evs if e.src == 0 and e.spell == counter)
    assert not during and after and white(f.events, 1)
    f.close()


@pytest.mark.parametrize("state", ["kidney_shot", "cheap_shot", "deep_freeze", "sap", "gouge", "cower", "frost_nova",
                                   "hamstring_root"])
def test_no_movement_while_stunned_incapacitated_or_rooted(state):
    st = cm.STATE_BY_KEY[state]
    f = cm.establish("warrior", st)
    try:
        s0 = f.unit(0)
        for _ in range(8):
            f.act(a0=(0, E["MV_FWD"], E["FC_AWAY"]))
            assert st.active(f)
        s = f.unit(0)
        assert (s.x, s.y) == (s0.x, s0.y)
        turned = abs(abs(s.facing) - math.pi) < 1e-3              # the target is at +x: away = facing pi
        assert turned == (st.kind == "root")                        # a rooted unit turns, a stunned one does not
    finally:
        f.close()


def test_blind_wanders_at_walk_speed_with_its_snare_inside_the_box():
    """ConfusedMovementGenerator: 2.5 yd/s walk x slows (Blind -60 %: 1.0 yd/s), +-2 yd around the start."""
    st = cm.STATE_BY_KEY["blind"]
    f = cm.establish("warrior", st)
    try:
        u = f.unit(0)
        x0, y0, prev, far, top = u.x, u.y, (u.x, u.y), 0.0, 0.0
        for _ in range(100):
            if not st.active(f):
                break
            f.act(a0=(0, E["MV_FWD"], FC))
            u = f.unit(0)
            top = max(top, math.hypot(u.x - prev[0], u.y - prev[1]) / 0.05)
            far = max(far, max(abs(u.x - x0), abs(u.y - y0)))
            prev = (u.x, u.y)
        assert 0.0 < top <= 1.0 + 1e-3 and far <= 2.0 + 1e-3
    finally:
        f.close()


def test_take_damage_cc_breaks_on_dot_ticks_and_absorbed_hits_but_stuns_do_not():
    """AURA_INTERRUPT_FLAG_TAKE_DAMAGE: any damage event, DoT ticks and fully absorbed hits included (U:1031-1043)."""
    rupture = MAN.aura_index("rupture_bleed")
    f = cm.Fight("warrior", "rogue")                              # Gouge, then the Rupture tick breaks it
    f.place(1, 5.5, 0.0, math.pi)
    assert cast_ok(f, f.press(1, "hemorrhage"), 1, "hemorrhage")
    cm.settle_gcd(f, 1)
    assert cast_ok(f, f.press(1, "rupture"), 1, "rupture")
    cm.settle_gcd(f, 1)
    assert cast_ok(f, f.press(1, "gouge"), 1, "gouge") and "gouge_aura" in f.auras(0)
    evs = []
    for _ in range(60):
        evs = f.tick()
        if "gouge_aura" not in f.auras(0):
            break
    assert "gouge_aura" not in f.auras(0)
    assert any(e.type == E["EV_DAMAGE"] and e.aura == rupture and e.flags & 1 for e in evs)
    f.close()
    f = cm.Fight("mage", "rogue")                                 # Blind, then a hit Ice Barrier absorbs whole
    assert cast_ok(f, f.press(0, "ice_barrier", face=0), 0, "ice_barrier")
    cm.settle_gcd(f, 0)
    assert cast_ok(f, f.press(1, "blind"), 1, "blind")
    cm.settle_gcd(f, 1)
    evs = f.press(1, "sinister_strike")
    assert any(e.type == E["EV_ABSORB"] and e.dst == 0 for e in evs)
    assert not any(e.type == E["EV_DAMAGE"] and e.dst == 0 and e.amount > 0 for e in evs)
    assert "blind_aura" not in f.auras(0) and "ice_barrier_aura" in f.auras(0)
    f.close()
    f = fight("mage", "kidney_shot")                              # a stun ignores damage
    f.press(1, "kidney_shot")
    f.tick(20)
    f.press(1, "hemorrhage")
    assert "kidney_stun" in f.auras(0) and any(e.type == E["EV_DAMAGE"] and e.dst == 0 and e.amount > 0
                                                 for e in f.events[-20:])
    f.close()


def test_a_disarm_interrupts_a_slam_and_refunds_its_gcd():
    """Player::RemoveItemDependentAurasAndCasts (P:12928-12932): the casts that need the weapon are interrupted."""
    f = fight("warrior", "dismantle")
    assert cast_ok(f, f.press(0, "slam"), 0, "slam") and f.unit(0).gcd_ms > 0
    f.tick(4)
    evs = f.press(1, "dismantle")
    assert "dismantle_debuff" in f.auras(0)
    assert interrupts(evs, 0) == [("slam", "FAIL_DISARMED")] and f.unit(0).gcd_ms == 0
    assert not any(e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == f.spell(0, "slam") for e in f.tick(40))
    f.close()


def test_will_of_the_forsaken_queued_at_the_end_of_a_gcd_breaks_the_cower():
    """WotF has no GCD but StartRecoveryCategory 133: the queue holds it for the running GCD (CharmInfo.cpp:397) and
    fires it when the GCD ends, also while the mage cowers."""
    f = fight("mage", "cower")
    assert cast_ok(f, f.press(0, "mana_shield", face=0), 0, "mana_shield")
    while f.unit(0).gcd_ms > 300:
        f.tick()
    evs = f.press(0, "will_of_the_forsaken", face=0)
    assert cm.outcome(f, evs, 0, f.spell(0, "will_of_the_forsaken")) == "queued"
    assert cast_ok(f, f.press(1, "intimidating_shout"), 1, "intimidating_shout")
    assert "intimidating_shout_cower" in f.auras(0)
    evs = []
    for _ in range(10):
        evs += f.tick()
    assert any(e.type == E["EV_CAST_SUCCESS"] and e.src == 0 and e.spell == f.spell(0, "will_of_the_forsaken")
               for e in evs)
    assert "intimidating_shout_cower" not in f.auras(0)
    f.close()


def test_the_capped_roots_break_after_2652_damage():
    st = cm.STATE_BY_KEY["frost_nova"]
    f = cm.establish("rogue", st)
    try:
        taken = 0
        for _ in range(400):
            if not st.active(f):
                break
            before = f.unit(0).hp
            f.tick()
            taken += max(0.0, before - f.unit(0).hp)
            if f.unit(1).gcd_ms == 0 and f.unit(1).cast_spell < 0:
                f.press(1, "ice_lance")
        assert not st.active(f) and taken >= 2652
    finally:
        f.close()


def test_pets_keep_acting_while_the_mage_is_controlled():
    """Pets are separate units in WoW (and abstract auras here): the Water Elemental keeps bolting and takes the
    Freeze command whatever the mage's state (stunned, Sapped, polymorphed, in Ice Block)."""
    bolt = MAN.spell_index("waterbolt")
    for state in ("kidney_shot", "sap", "polymorph", "own_ice_block"):
        st = cm.STATE_BY_KEY[state]
        f = cm.establish("mage", st, slot="freeze")
        try:
            f.place(1, 4.0, 0.0, math.pi)                       # where the elemental can see a stealthed rogue
            evs = []
            for _ in range(70):
                if not st.active(f):
                    break
                evs += f.act()
            assert any(e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == bolt for e in evs), state
            if st.active(f):
                assert cm.attempt(f, "freeze")[1] == "ok", state
        finally:
            f.close()
    f = fight("mage", "kidney_shot")                              # Mirror Image too
    assert cast_ok(f, f.press(0, "mirror_image", face=0), 0, "mirror_image")
    f.press(1, "kidney_shot")
    image = MAN.spell_index("mirror_image_bolt")
    evs = []
    for _ in range(70):
        if "kidney_stun" not in f.auras(0):
            break
        evs += f.act()
    assert any(e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == image for e in evs)
    f.close()


def test_ice_block_allows_nothing_but_its_cancel():
    st = cm.STATE_BY_KEY["own_ice_block"]
    f = cm.establish("mage", st)
    try:
        for key in ("pvp_trinket", "blink", "will_of_the_forsaken", "frostbolt", "cold_snap", "counterspell"):
            assert cm.fail_of(f.press(0, key, face=0), 0, f.spell(0, key)) == "FAIL_STUNNED", key
        f.place(1, 2.0, 0.0, math.pi)
        evs = f.tick(80)
        swings = white(evs, 1)
        assert swings and all(e.outcome == E["OUT_IMMUNE"] for e in swings)
        assert cm.attempt(f, "ice_block")[1] == "ok"
        au = f.auras(0)
        assert "ice_block_aura" not in au and "hypothermia" in au
    finally:
        f.close()


def test_bladestorm_allows_only_on_next_swing_strikes():
    st = cm.STATE_BY_KEY["own_bladestorm"]
    f = cm.establish("warrior", st)
    try:
        for key in ("mortal_strike", "pvp_trinket", "berserker_rage", "battle_stance", "intercept"):
            assert cm.fail_of(f.press(0, key), 0, f.spell(0, key)) == "FAIL_STATE", key
        assert cm.attempt(f, "heroic_strike")[1] == "ok"
        f.place(1, 2.0, 0.0, math.pi)
        hs = f.spell(0, "heroic_strike")
        landed = False
        for _ in range(80):
            if not st.active(f):
                break
            evs = f.act()
            landed = landed or any(e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == hs for e in evs)
        assert landed                                             # it replaced a swing while Bladestorm was up
    finally:
        f.close()


def test_2v2_uses_the_same_rules_for_both_targets_and_the_bots():
    """Arena: rogue 0 and mage 1 against warrior 2 and mage 3. The masks of a controlled unit are the same for either
    target choice and match the duel matrix; the scripted bots only pick what the engine allows."""
    sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0, orb_spawn_ms=0,
                        mode=E["MODE_ARENA"], arena_radius=40.0)
    try:
        cls = [MAN.class_index(k) for k in ("rogue", "mage", "warrior", "mage")]
        sim.set_matchups(np.array([cls], np.int32))
        sim.set_bots(np.zeros((1, 4), np.int32))
        sim.env_reset(0, 5)
        sim.env_set_debug(0, cm.HIT)
        # the warrior turned away from the rogue (it would swing at it), the casters out of melee reach
        for i, (x, y, fc) in enumerate([(-2.0, 0.0, 0.0), (-12.0, 4.0, 0.0), (0.0, 0.0, 0.0),
                                        (4.0, 6.0, math.pi)]):
            sim.env_place(0, i, x, y, fc)
        slot = {i: (lambda k, i=i: MAN.classes[cls[i]]["slots"].index(
            next(s for s in MAN.classes[cls[i]]["slots"] if s.split(":")[-1] == k)) + 1) for i in range(4)}

        def act(acts):
            a = np.zeros((4, 4), np.int32)                      # the others keep their facing
            for u, (k, tg) in acts.items():
                a[u] = [slot[u](k), 0, FC, tg]
            sim.env_tick(0, a.reshape(-1), True)

        s0 = sim.env_snapshot(0)
        ts = {u: list(s0.u[u].tslot) for u in range(4)}         # target slots (ABI 9: the unit's frame, by class)
        act({0: ("stealth", ts[0].index(2))})
        sim.env_place(0, 0, -2.0, 0.0, 0.0)
        act({0: ("cheap_shot", ts[0].index(2))})                 # the rogue's target: the warrior (slot 2)
        for _ in range(3):
            act({1: ("polymorph", ts[1].index(3))})              # the mage's target: the mage (slot 3)
        for _ in range(30):
            sim.env_tick(0, None, False)
        s = sim.env_snapshot(0)
        keys = {u: {MAN.auras[s.u[u].auras[i].def_]["key"] for i in range(s.u[u].n_auras)} for u in (2, 3)}
        assert "cheap_shot_stun" in keys[2] and "polymorph_aura" in keys[3]
        _, masks = sim.env_obs(0)
        for u, want in ((2, STUN_USABLE["warrior"]), (3, CONFUSE_USABLE["mage"] - {"freeze"})):   # no elemental
            names = MAN.classes[cls[u]]["slots"]
            # the enemy slots (0, 1), its own (3) and its ally's (4): ABI 9 target slots of friends and foes
            rows = [{names[j - 1].split(":")[-1] for j in range(1, len(names) + 1) if masks[u][t][j]} for t in (0, 1, 3, 4)]
            assert rows[0] == rows[1], u
            assert rows[0] <= want, (u, rows[0])
            assert rows[2] == rows[3] and rows[2] <= want, (u, rows[2], rows[3])   # (spells without a target only)
            for bot in (E["BOT_WARRIOR"] if u == 2 else E["BOT_MAGE"], E["BOT_RANDOM"]):
                for _ in range(5):
                    a = sim.env_bot_action(0, u, bot)
                    assert a[0] == 0 or names[a[0] - 1].split(":")[-1] in want, (u, bot, a)
                    assert masks[u][a[3]][0] == 1 and (a[0] == 0 or masks[u][a[3]][a[0]] == 1), (u, bot, a)
    finally:
        sim.close()
