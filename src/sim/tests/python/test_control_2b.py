"""Phase 2b (ABI 11): the priest's control kit, the dispel rework, Spellsteal, Wound Poison, Cloak of Shadows, the
Intimidating Shout fear, fear movement and the scripted priest, on the real wotlk335 data.

Expected numbers come from AzerothCore's rules (docs/research/priest.md §8.6-10, healer_counters.md §1-2):
- Aura::CalcDispelChance: 100 - the aura caster's dispel resistance (Silent Resolve 30 on the priest's buffs and DoTs,
  Arcane Subtlety 30 on the frost mage's buffs) - the target's MOD_DISPEL_RESIST on an offensive dispel (Pain
  Suppression 65): 70 %, 5 %, and 35 % for an aura whose caster has no such talent (a stolen copy);
- Spellsteal moves the aura with its current amounts, min(time left, 2 min), and a stolen Power Word: Shield pays Rapture;
- Shadow Word: Death's backlash is the hit before crit and resilience (2335 at the average roll), then the priest's own
  resilience (1666);
- Cloak of Shadows removes harmful auras of DmgClass MAGIC or of a Magic/Curse/Disease/Poison dispel type, in spell id
  order up to the first bleed.
The dispel rolls are read from the EV_DISPEL_FAIL events, which carry the chance, with DBG_DISPEL_FAIL forcing a failure.
"""
from __future__ import annotations

import ctypes as C
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kits import E, FAIL, HIT, MAN, R, Duel, core  # noqa: E402
from test_arena3v3 import Arena3  # noqa: E402

F = np.float32
AVG = HIT | E["DBG_ROLL_AVG"] | E["DBG_FORCE_NOPROC"]
PASS = E["DBG_DISPEL_PASS"]
FAILROLL = E["DBG_DISPEL_FAIL"]


def ak(i):
    return MAN.auras[i]["key"] if i >= 0 else None


def sk(i):
    return MAN.spells[i]["key"] if i >= 0 else None


def of(evs, kind, **kw):
    out = []
    for e in evs:
        if e.type != E["EV_" + kind]:
            continue
        if any(getattr(e, k) != v for k, v in kw.items()):
            continue
        out.append(e)
    return out


def arena(classes, debug=AVG, seed=1, **kw):
    """team 0 = units [0, n/2), team 1 the rest; team 0 near the origin, team 1 15 yd east"""
    a = Arena3(classes, debug=debug, seed=seed, **kw)
    n = len(classes) // 2
    for i in range(n):
        a.place(i, 0.0 - 3.0 * i, 0.0, 0.0)
        a.place(n + i, 15.0, 4.0 * i, math.pi)
    return a


def rage_up(a, w, target, need=35.0):
    a.act({w: (0, 0, 1, target)})
    for _ in range(600):
        if a.snap().u[w].power >= need:
            return
        a.tick(1)
    raise AssertionError("no rage")


# ---- data -------------------------------------------------------------------------------------------------------------
def test_the_new_spells_costs_cooldowns_slots_and_the_dispel_type_fixes():
    sp = {s["key"]: R.spells[i] for i, s in enumerate(MAN.spells) if s["class"] == "priest"}
    costs = {"fear_ward": 106, "psychic_scream": 538, "dispel_magic": 502, "mass_dispel": 1274, "shadowfiend": 0,
             "shadow_word_death": 430}
    assert {k: sp[k].cost for k in costs} == costs                       # int(3863 * pct), Mental Agility -7 %
    assert sp["psychic_scream"].cooldown_ms == 27000                      # 30 s category, Wrathful gloves -3 s
    assert sp["fear_ward"].cooldown_ms == 180000 and sp["shadowfiend"].cooldown_ms == 300000
    assert sp["shadow_word_death"].cooldown_ms == 12000 and sp["mass_dispel"].cast_ms == 500   # Focused Power -1 s
    assert sp["psychic_scream"].max_targets == 5 and sp["mass_dispel"].max_targets == 10
    assert sp["dispel_magic"].range_max == 40 and sp["dispel_magic"].range_enemy == 30
    mage = MAN.classes[MAN.class_index("mage")]["slots"]
    assert len(mage) == 27 and mage[-1] == "spellsteal"                   # appended: the older slots keep their index
    ss = R.spells[MAN.spell_index("spellsteal")]
    assert ss.cost == 633 and ss.gcd_ms == 1500 and ss.range_max == 30   # 20 % of 3268 = 653, Arcane Focus -3 %
    dis = {}
    for i, a in enumerate(MAN.auras):
        dis.setdefault(a["key"], R.auras[i].dispel)
    for k in ("charge_stun", "intercept_stun", "piercing_howl_daze", "demoralizing_shout_debuff", "fireball_dot",
              "ice_block_aura", "intimidating_shout_fear"):
        assert dis[k] == E["DISPEL_NONE"], k                              # priest.md §10.3
    for k in ("fof_buff", "brain_freeze_buff", "psychic_scream_fear", "fear_ward_aura"):
        assert dis[k] == E["DISPEL_MAGIC"], k
    res = {a["key"]: R.auras[i].dispel_resist for i, a in enumerate(MAN.auras)}
    assert res["pws_aura"] == 30 and res["ice_barrier_aura"] == 30 and res["psychic_scream_fear"] == 0
    assert res["polymorph_aura"] == 0 and res["inspiration_buff"] == 0    # outside the talents' class masks
    k = R.auras[MAN.aura_index("borrowed_time_buff")]
    assert k.flags & E["AF_NO_STEAL"] and R.auras[MAN.aura_index("inner_focus_buff")].flags & E["AF_NO_STEAL"]


# ---- the dispel rework -----------------------------------------------------------------------------------------------
def test_dispel_rolls_silent_resolve_arcane_subtlety_and_pain_suppression():
    a = arena(("priest", "mage", "priest", "mage"))
    try:
        a.act({2: ("power_word_shield", 0, 0, 3)})                       # the enemy priest shields its mage
        a.tick(30)
        a.sim.env_set_debug(0, AVG | FAILROLL)
        ev = a.act({0: ("dispel_magic", 0, 1, 3)})
        fails = [(ak(e.aura), e.amount) for e in of(ev, "DISPEL_FAIL", src=0, dst=3)]
        assert fails == [("pws_aura", 70), ("pws_aura", 70)]             # 2 attempts, each failed roll uses one
        assert "pws_aura" in a.auras(3)
        a.tick(30)
        a.act({2: ("pain_suppression", 0, 0, 3)})
        a.tick(30)
        a.act({3: ("ice_barrier", 0, 0, None)})
        a.tick(30)
        seen = set()
        for _ in range(4):
            ev = a.act({0: ("dispel_magic", 0, 1, 3)})
            seen |= {(ak(e.aura), e.amount) for e in of(ev, "DISPEL_FAIL", src=0, dst=3)}
            a.tick(30)
        # under Pain Suppression: 100 - 30 - 65 = 5 % for the priest's and the mage's own buffs
        assert {x[1] for x in seen} == {5} and {x[0] for x in seen} <= {"pws_aura", "pain_suppression_aura", "ice_barrier_aura"}
    finally:
        a.close()


def test_a_stolen_aura_has_the_thiefs_resistance_35_percent_under_pain_suppression():
    a = arena(("priest", "mage", "priest", "mage"))
    try:
        a.act({0: ("power_infusion", 0, 0, 1)})                          # PI on our mage
        a.sim.env_set_debug(0, AVG | PASS)
        ev = a.act({3: ("spellsteal", 0, 1, 1)})                          # the enemy mage steals it
        assert of(ev, "STEAL", src=3, dst=1) and "power_infusion_aura" in a.auras(3)
        assert a.auras(3)["power_infusion_aura"].caster == 3              # cast by the thief now
        a.tick(30)
        a.act({2: ("pain_suppression", 0, 0, 3)})
        a.tick(30)
        a.sim.env_set_debug(0, AVG | FAILROLL)
        got = {}
        for _ in range(4):
            for e in of(a.act({0: ("dispel_magic", 0, 1, 3)}), "DISPEL_FAIL", src=0, dst=3):
                got[ak(e.aura)] = e.amount
            a.tick(30)
        assert got.get("power_infusion_aura") == 35 and got.get("pain_suppression_aura") == 5, got
    finally:
        a.close()


def test_the_pick_is_uniform_among_the_candidates():
    left = {}
    for seed in range(1, 46):
        a = arena(("priest", "mage", "priest", "mage"), seed=seed)
        try:
            a.act({2: ("power_word_shield", 0, 0, 3)})
            a.tick(30)
            a.act({2: ("pain_suppression", 0, 0, 3)})
            a.tick(30)
            a.act({2: ("power_infusion", 0, 0, 3)})
            a.sim.env_set_debug(0, AVG | PASS)
            ev = a.act({0: ("dispel_magic", 0, 1, 3)})
            assert len(of(ev, "DISPEL", src=0, dst=3)) == 2               # 2 attempts, 2 removals
            rest = [k for k in ("pws_aura", "pain_suppression_aura", "power_infusion_aura") if k in a.auras(3)]
            assert len(rest) == 1
            left[rest[0]] = left.get(rest[0], 0) + 1
        finally:
            a.close()
    assert len(left) == 3 and min(left.values()) >= 6, left               # about 15 each of 45


def test_a_dispelled_shield_pays_rapture_and_a_friendly_dispel_takes_polymorph():
    a = arena(("priest", "mage", "priest", "mage"))
    try:
        a.act({2: ("power_word_shield", 0, 0, 3)})
        a.tick(30)
        a.sim.env_set_debug(0, HIT | E["DBG_ROLL_AVG"] | PASS)            # procs on: Rapture is one
        ev = a.act({0: ("dispel_magic", 0, 1, 3)})
        assert [ak(e.aura) for e in of(ev, "DISPEL", src=0, dst=3)] == ["pws_aura"]
        rap = [e.amount for e in of(ev, "ENERGIZE", src=2, dst=2) if e.flags & 4]
        mage_mana = a.snap().u[3].max_power
        assert rap == [559] and [e.amount for e in of(ev, "ENERGIZE", src=2, dst=3)] == [int(mage_mana * 2 // 100)]
        a.tick(30)
        a.act({3: ("polymorph", 0, 1, 1)})                               # their mage sheeps ours
        a.tick(40)
        assert "polymorph_aura" in a.auras(1)
        ev = a.act({0: ("dispel_magic", 0, 1, 1)})                       # a friendly dispel: Polymorph is 100 %
        assert "polymorph_aura" not in a.auras(1) and of(ev, "DISPEL", src=0, dst=1)
    finally:
        a.close()


def test_spellsteal_takes_the_shield_left_with_its_time_and_pays_rapture():
    a = arena(("priest", "warrior", "mage", "rogue"))
    try:
        a.act({0: ("power_word_shield", 0, 0, 1)})
        a.tick(5)
        a.act({2: ("ice_lance", 0, 1, 1)})                               # partly used up
        a.tick(30)
        sh = a.auras(1)["pws_aura"]
        left, rem = sh.amount, sh.remaining_ms
        assert 0 < left < 6752
        a.sim.env_set_debug(0, HIT | E["DBG_ROLL_AVG"] | PASS)            # procs on: Rapture is one
        ev = a.act({2: ("spellsteal", 0, 1, 1)})
        st = a.auras(2)["pws_aura"]
        assert st.amount == left and st.caster == 2 and st.remaining_ms == rem - 50
        assert "pws_aura" not in a.auras(1) and "weakened_soul" in a.auras(1)
        assert [e.amount for e in of(ev, "STEAL", src=2, dst=1)] == [rem]
        assert [e.amount for e in of(ev, "ENERGIZE", src=0, dst=0) if e.flags & 4] == [559]   # Rapture
        assert [e.amount for e in of(ev, "ENERGIZE", src=0, dst=1)] == [8]                   # 8 rage to the warrior
    finally:
        a.close()


def test_spellsteal_misses_nothing_it_cannot_take():
    d = Duel("mage", "priest", d=20.0, debug=AVG | PASS)
    try:
        d.press(1, "inner_focus")
        f, ev = d.press(0, "spellsteal")
        assert f is None and not of(ev, "STEAL") and "inner_focus_buff" in d.auras(1)   # ATTR4_CANNOT_BE_STOLEN
    finally:
        d.close()


# ---- Wound Poison -------------------------------------------------------------------------------------------------------
def test_wound_poison_is_the_main_hand_against_a_healer_only():
    for foe, poison in (("priest", "weapon_wound_poison"), ("mage", "weapon_instant_poison")):
        d = Duel("rogue", foe)
        try:
            au = d.auras(0)
            assert poison in au and "weapon_crippling_poison" in au
            assert ("weapon_wound_poison" in au) == (foe == "priest") and ("weapon_instant_poison" in au) == (foe != "priest")
        finally:
            d.close()


def test_wound_poison_and_mortal_strike_do_not_stack():
    a = Arena3(("priest", "mage", "warrior", "rogue"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, 10.0, 0.0, 0.0)
        a.place(2, 12.0, 0.0, math.pi)
        a.place(3, 12.0, 1.0, math.pi)
        rage_up(a, 2, 1)
        a.act({2: ("mortal_strike", 0, 1, 1)})
        a.sim.env_set_debug(0, AVG & ~E["DBG_FORCE_NOPROC"] | E["DBG_FORCE_PROC"])
        a.act({3: ("hemorrhage", 0, 1, 1)})
        au = a.auras(1)
        assert "mortal_strike_debuff" in au and "wound_poison_aura" in au
        a.place(2, 30.0, 0.0, math.pi)
        a.place(3, 30.0, 3.0, math.pi)
        a.sim.env_set_debug(0, AVG)
        a.tick(30)
        a.act({0: ("flash_heal", 0, 0, 1)})
        evs = a.tick(1215 // 50 + 1)
        fh = [e.amount for e in of(evs, "HEAL", src=0, dst=1)]
        assert fh == [int(np.floor(F(4444) * F(0.5)))]                    # -50 %, not -75 %
    finally:
        a.close()


# ---- Shadow Word: Death -------------------------------------------------------------------------------------------------
def _resil(dmg, rating):
    r = F(rating) / F(94.2712)
    p = r * F(2.0)
    return int(F(dmg) - np.floor(F(dmg) * p / F(100.0)))


def test_shadow_word_death_backlash_is_the_hit_before_crit_and_resilience():
    hit = int(np.floor(F(810 + int(np.floor(F(0.4286) * F(3351)))) * F(1.04)))
    assert hit == 2335
    a = arena(("priest", "mage", "mage", "warrior"))
    try:
        hp0 = a.snap().u[0].hp
        ev = a.act({0: ("shadow_word_death", 0, 1, 2)})
        bk = a.auras(0)["swd_backlash"]
        assert bk.amount == hit
        evs = a.tick(20)
        self_hits = [e.amount for e in of(evs, "DAMAGE", src=0, dst=0) if e.flags & 1]
        assert self_hits == [_resil(hit, 1352)] == [1666]                 # the priest's own resilience
        assert a.snap().u[0].hp == hp0 - 1666
    finally:
        a.close()


# ---- Psychic Scream --------------------------------------------------------------------------------------------------------
def test_psychic_scream_fears_everyone_in_reach_faster_and_pulls_stealth():
    a = Arena3(("priest", "mage", "warrior", "rogue"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, -20.0, 0.0, 0.0)
        a.place(2, 5.0, 0.0, math.pi)
        a.place(3, 0.0, 6.0, -math.pi / 2)
        a.act({3: ("stealth", 0, 0, None)})
        assert a.snap().u[3].state & E["US_STEALTHED"]
        a.tick(2)
        ev = a.act({0: ("psychic_scream", 0, 0, None)})
        au2, au3 = a.auras(2), a.auras(3)
        assert "psychic_scream_fear" in au2 and "psychic_scream_fear" in au3
        assert au2["psychic_scream_fear"].duration_ms == 8000
        s = a.snap()
        assert s.u[2].state & E["US_FEARED"] and not s.u[3].state & E["US_STEALTHED"]
        assert abs(s.u[2].speed_mult - 1.25) < 1e-6
    finally:
        a.close()


def test_psychic_scream_cap_drops_extra_targets_at_random():
    R2 = type(R).from_buffer_copy(R)
    R2.spells[MAN.spell_index("psychic_scream")].max_targets = 1
    hit = set()
    for seed in range(1, 13):
        sim = core.DuelCore(R2, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0, orb_spawn_ms=0,
                            mode=E["MODE_ARENA"], team_size=2, arena_radius=40.0)
        try:
            cls = [MAN.class_index(k) for k in ("priest", "mage", "warrior", "rogue")]
            sim.set_matchups(np.array([cls], np.int32))
            sim.set_bots(np.zeros((1, 4), np.int32))
            sim.env_reset(0, seed)
            sim.env_set_debug(0, AVG)
            for i, (x, y) in enumerate(((0, 0), (-20, 0), (5, 0), (-2, 5))):
                sim.env_place(0, i, float(x), float(y), 0.0)
            sim.env_events(0)
            s = sim.env_snapshot(0)
            act = np.zeros((4, 4), np.int32)
            for u in range(4):
                act[u, 3] = list(s.u[u].tslot).index(s.u[u].target)
            act[0, 0] = MAN.classes[cls[0]]["slots"].index("psychic_scream") + 1
            sim.env_tick(0, act.reshape(-1), True)
            s = sim.env_snapshot(0)
            feared = [u for u in (2, 3) if s.u[u].state & E["US_FEARED"]]
            assert len(feared) == 1
            hit.add(feared[0])
        finally:
            sim.close()
    assert hit == {2, 3}


def test_psychic_scream_breaks_after_2652_damage():
    a = Arena3(("priest", "mage", "warrior", "rogue"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, 6.0, -6.0, 0.0)
        a.place(2, 4.0, 0.0, math.pi)
        a.place(3, -30.0, 0.0, 0.0)
        a.act({0: ("psychic_scream", 0, 0, None)})
        assert "psychic_scream_fear" in a.auras(2)
        dealt, broke_at = [], None
        for _ in range(20):
            evs = a.act({1: ("ice_lance", 0, 1, 2)})
            evs += a.tick(30)
            for e in evs:
                if e.type == E["EV_DAMAGE"] and e.dst == 2 and e.amount > 0:
                    dealt.append(e.amount)
                if e.type == E["EV_AURA_REMOVE"] and e.dst == 2 and ak(e.aura) == "psychic_scream_fear":
                    broke_at = len(dealt)
            if broke_at is not None:
                break
        assert broke_at is not None and sum(dealt[:broke_at - 1]) < 2652 <= sum(dealt[:broke_at]), (dealt, broke_at)
    finally:
        a.close()


def test_fear_dr_is_shared_with_blind():
    a = Arena3(("priest", "rogue", "mage", "warrior"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, 2.0, 2.0, 0.0)
        a.place(2, 5.0, 0.0, math.pi)
        a.place(3, -35.0, 0.0, 0.0)
        a.act({1: ("blind", 0, 1, 2)})
        assert a.auras(2)["blind_aura"].duration_ms == 10000
        a.tick(30)
        a.act({0: ("shadow_word_death", 0, 1, 2)})                       # damage breaks the Blind
        assert "blind_aura" not in a.auras(2)
        a.tick(30)
        a.act({0: ("psychic_scream", 0, 0, None)})
        assert a.auras(2)["psychic_scream_fear"].duration_ms == 4000      # DR_FEAR: 50 %
    finally:
        a.close()


def test_psychic_scream_against_bladestorm_and_berserker_rage():
    """priest.md §10.1: Bladestorm's MECHANIC_IMMUNITY_MASK 1733 and Berserker Rage's fear immunity make the warrior
    immune; the PvP trinket, Berserker Rage and Will of the Forsaken break the fear (tests/python/test_cc_rules.py)"""
    for key in ("bladestorm", "berserker_rage"):
        a = Arena3(("priest", "mage", "warrior", "rogue"), debug=AVG)
        try:
            a.place(0, 0.0, 0.0, 0.0)
            a.place(1, -20.0, 0.0, 0.0)
            a.place(2, 4.0, 0.0, math.pi)
            a.place(3, -30.0, 10.0, 0.0)
            rage_up(a, 2, 0, 30.0)
            a.place(2, 4.0, 0.0, math.pi)
            a.act({2: (key, 0, 1, 0)})
            ev = a.act({0: ("psychic_scream", 0, 0, None)})
            assert of(ev, "IMMUNE", dst=2) and "psychic_scream_fear" not in a.auras(2), key
            assert not a.snap().u[2].state & E["US_FEARED"]
        finally:
            a.close()


def test_shadow_word_death_backlash_breaks_the_priests_own_polymorph():
    """the SW:D poly break: cast just before an enemy Polymorph lands, the backlash tick 1 s later breaks the sheep"""
    a = Arena3(("priest", "warrior", "mage", "rogue"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, -25.0, 0.0, 0.0)
        a.place(2, 20.0, 0.0, math.pi)
        a.place(3, 15.0, 8.0, math.pi)
        a.act({2: ("polymorph", 0, 1, 0)})
        for _ in range(40):
            if a.snap().u[2].cast_remaining_ms <= 700:
                break
            a.tick(1)
        a.act({0: ("shadow_word_death", 0, 1, 3)})                       # at the rogue: no pushback on the mage
        evs = a.tick(25)
        poly = MAN.aura_index("polymorph_aura")
        on = [e.tick for e in evs if e.type == E["EV_AURA_APPLY"] and e.dst == 0 and e.aura == poly]
        off = [e.tick for e in evs if e.type == E["EV_AURA_REMOVE"] and e.dst == 0 and e.aura == poly]
        tick = [e.tick for e in of(evs, "DAMAGE", src=0, dst=0) if e.flags & 1]
        assert on and off and tick and off[0] == tick[0] > on[0]           # broken by the backlash tick
        assert "polymorph_aura" not in a.auras(0)
    finally:
        a.close()


def test_cloak_of_shadows_removes_the_priests_dots():
    a = arena(("priest", "mage", "rogue", "warrior"))
    try:
        a.act({0: ("shadow_word_pain", 0, 1, 2)})
        a.tick(30)
        a.act({0: ("holy_fire", 0, 1, 2)})
        a.tick(30)
        assert {"swp_dot", "holy_fire_dot"} <= set(a.auras(2))
        a.act({2: ("cloak_of_shadows", 0, 0, None)})
        assert not ({"swp_dot", "holy_fire_dot"} & set(a.auras(2)))     # MAGIC damage class (and Magic type)
    finally:
        a.close()


def test_spellsteal_chances_on_the_priests_buffs():
    """healer_counters.md §1.3: 70 % on the default priest's buffs (Silent Resolve 3/3), 100 % on Inspiration (outside
    its mask); under Pain Suppression 5 % and 35 %"""
    a = Arena3(("priest", "mage", "mage", "rogue"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, 3.0, 0.0, 0.0)
        a.place(2, 20.0, 0.0, math.pi)
        a.place(3, 30.0, 10.0, math.pi)
        for key in ("power_word_shield", "renew", "fear_ward"):
            a.act({0: (key, 0, 0, 1)})
            a.tick(30)
        a.act({0: ("power_infusion", 0, 0, 1)})
        a.sim.env_set_debug(0, HIT | E["DBG_ROLL_AVG"] | E["DBG_FORCE_CRIT"] | E["DBG_FORCE_PROC"])
        a.act({0: ("flash_heal", 0, 0, 1)})                              # a crit: Divine Aegis, Inspiration, Grace
        a.tick(30)
        have = set(a.auras(1))
        assert {"pws_aura", "renew_aura", "fear_ward_aura", "power_infusion_aura", "divine_aegis_aura",
                "inspiration_buff", "grace_buff"} <= have, have
        a.sim.env_set_debug(0, AVG | FAILROLL)
        seen = {}
        for _ in range(14):
            for e in of(a.act({2: ("spellsteal", 0, 1, 1)}), "DISPEL_FAIL", src=2, dst=1):
                seen[ak(e.aura)] = e.amount
            a.tick(30)
        assert seen and all(v == (100 if k == "inspiration_buff" else 70) for k, v in seen.items()), seen
        assert len(seen) >= 5
        a.act({0: ("pain_suppression", 0, 0, 1)})
        a.tick(30)
        seen = {}
        for _ in range(4):                                                # within Pain Suppression's 8 s
            for e in of(a.act({2: ("spellsteal", 0, 1, 1)}), "DISPEL_FAIL", src=2, dst=1):
                seen[ak(e.aura)] = e.amount
            a.tick(30)
        assert seen and all(v == (35 if k == "inspiration_buff" else 5) for k, v in seen.items()), seen
    finally:
        a.close()


# ---- Fear Ward ---------------------------------------------------------------------------------------------------------------
def test_fear_ward_spends_itself_on_the_next_fear_but_not_on_blind():
    a = Arena3(("priest", "mage", "warrior", "rogue"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, 6.0, 0.0, 0.0)
        a.place(2, 8.0, 0.0, math.pi)
        a.place(3, 9.0, 3.0, math.pi)
        a.act({0: ("fear_ward", 0, 0, 1)})
        assert a.auras(1)["fear_ward_aura"].charges == 1
        a.act({3: ("blind", 0, 1, 1)})                                   # Blind is DISORIENTED, not a fear
        assert "blind_aura" in a.auras(1) and "fear_ward_aura" in a.auras(1)
    finally:
        a.close()
    b = Arena3(("priest", "mage", "warrior", "rogue"), debug=AVG)
    try:
        b.place(0, 0.0, 0.0, 0.0)
        b.place(1, 6.0, 0.0, 0.0)
        b.place(2, 8.0, 0.0, math.pi)
        b.place(3, 9.0, 3.0, math.pi)
        b.act({0: ("fear_ward", 0, 0, 1)})
        rage_up(b, 2, 1)
        b.place(2, 8.0, 0.0, math.pi)
        ev = b.act({2: ("intimidating_shout", 0, 1, 1)})                 # the cower is a FEAR-mechanic stun
        assert of(ev, "IMMUNE", dst=1) and "intimidating_shout_cower" not in b.auras(1)
        assert "fear_ward_aura" not in b.auras(1)                         # the ward is spent
    finally:
        b.close()


# ---- Mass Dispel ---------------------------------------------------------------------------------------------------------------
def test_mass_dispel_removes_ice_block_70_percent_and_a_friends_polymorph():
    for flag, removed in ((FAILROLL, False), (PASS, True)):
        a = Arena3(("priest", "warrior", "mage", "rogue"), debug=AVG | flag)
        try:
            a.place(0, 0.0, 0.0, 0.0)
            a.place(1, 10.0, 0.0, 0.0)
            a.place(2, 18.0, 0.0, math.pi)
            a.place(3, 25.0, 6.0, math.pi)
            a.act({2: ("polymorph", 0, 1, 1)})
            a.tick(40)
            assert "polymorph_aura" in a.auras(1)
            a.act({2: ("ice_block", 0, 0, None)})
            a.tick(2)
            assert "ice_block_aura" in a.auras(2)
            ev = a.act({0: ("mass_dispel", 0, 1, 2)})
            ev += a.tick(12)
            fails = {(ak(e.aura), e.amount) for e in of(ev, "DISPEL_FAIL", src=0)}
            if not removed:
                assert fails == {("ice_block_aura", 70), ("polymorph_aura", 100)}   # Arcane Subtlety: 70 %
                assert "ice_block_aura" in a.auras(2) and "polymorph_aura" in a.auras(1)
            else:
                assert "ice_block_aura" not in a.auras(2) and "polymorph_aura" not in a.auras(1)
        finally:
            a.close()


# ---- Cloak of Shadows --------------------------------------------------------------------------------------------------------------
def test_cloak_of_shadows_goes_by_the_damage_class_and_stops_at_a_bleed():
    a = Arena3(("mage", "warrior", "rogue", "priest"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, 3.0, 0.0, 0.0)
        a.place(2, 5.0, 0.0, math.pi)
        a.place(3, 35.0, 10.0, math.pi)
        rage_up(a, 1, 2, 30.0)
        a.act({1: ("hamstring", 0, 1, 2)})
        a.tick(30)
        a.act({1: ("piercing_howl", 0, 1, 2)})
        a.act({0: ("frost_nova", 0, 0, None)})
        au = a.auras(2)
        assert {"hamstring_snare", "piercing_howl_daze", "frost_nova_root"} <= set(au)
        ev = a.act({2: ("cloak_of_shadows", 0, 0, None)})
        au = a.auras(2)
        # MAGIC class (Piercing Howl: dispel None) and Magic type go; Hamstring (MELEE) stays
        assert "piercing_howl_daze" not in au and "frost_nova_root" not in au and "hamstring_snare" in au
    finally:
        a.close()
    b = Arena3(("mage", "warrior", "rogue", "priest"), debug=AVG)
    try:
        b.place(0, 0.0, 0.0, 0.0)
        b.place(1, 3.0, 0.0, 0.0)
        b.place(2, 5.0, 0.0, math.pi)
        b.place(3, 35.0, 10.0, math.pi)
        rage_up(b, 1, 2, 15.0)
        b.act({1: ("rend", 0, 1, 2)})                                    # 47465, a bleed
        b.act({0: ("frostbolt", 0, 1, 2)})
        b.tick(60)
        b.act({0: ("frostfire_bolt", 0, 1, 2)})
        b.tick(80)
        au = b.auras(2)
        assert {"rend_bleed", "frostbolt_chill", "frostfire_bolt_chill"} <= set(au), set(au)
        b.act({2: ("cloak_of_shadows", 0, 0, None)})
        au = b.auras(2)
        # spell id order: Frostbolt's chill 42842 goes, the walk stops at Rend 47465, Frostfire Bolt's 47610 stays
        assert "frostbolt_chill" not in au and "rend_bleed" in au and "frostfire_bolt_chill" in au
    finally:
        b.close()


# ---- Shadowfiend --------------------------------------------------------------------------------------------------------------
def test_shadowfiend_swings_at_once_and_every_1_5_s_for_5_percent_mana():
    a = arena(("priest", "mage", "warrior", "rogue"), debug=HIT | E["DBG_ROLL_AVG"])   # procs on: Mana Leech
    try:
        ev = a.act({0: ("shadowfiend", 0, 1, 2)})
        ev += a.tick(16000 // 50)
        fiend = MAN.spell_index("shadowfiend_attack")
        hits = [e for e in ev if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == fiend]
        mana = [e.amount for e in of(ev, "ENERGIZE", src=0, dst=0) if e.flags & 4]
        assert len(hits) == 11 and all(h.dst == 2 for h in hits)          # at once, then every 1.5 s for 15 s
        assert mana == [int(22393 * 5 // 100)] * 11 == [1119] * 11       # Mana Leech: 5 % per hit
    finally:
        a.close()


# ---- fear movement ------------------------------------------------------------------------------------------------------------
def test_feared_units_flee_in_legs_with_pauses_inside_the_arena_and_around_pillars():
    pauses = legs_away = 0
    for seed in range(1, 9):
        a = Arena3(("priest", "mage", "warrior", "rogue"), debug=AVG, seed=seed, arena_pillars=4)
        try:
            s = a.snap()
            pil = [tuple(s.pillars[k]) for k in range(s.n_pillars)]
            a.place(0, 0.0, 0.0, 0.0)
            a.place(1, -25.0, 0.0, 0.0)
            a.place(2, 4.0, 1.0, math.pi)
            a.place(3, -4.0, 30.0, 0.0)
            a.act({0: ("psychic_scream", 0, 0, None)})
            assert a.snap().u[2].state & E["US_FEARED"]
            pos, still = [], 0
            for _ in range(7900 // 50):
                a.tick(1)
                u = a.snap().u[2]
                if not u.state & E["US_FEARED"]:
                    break
                pos.append((u.x, u.y))
            p = np.array(pos)
            assert (np.hypot(p[:, 0], p[:, 1]) <= 40.0 + 1e-3).all()          # the arena wall
            for (px, py, pr) in pil:
                assert (np.hypot(p[:, 0] - px, p[:, 1] - py) >= pr + 0.5 - 1e-3).all()
            step = np.hypot(np.diff(p[:, 0]), np.diff(p[:, 1]))
            run_speed = MAN.classes[MAN.class_index("warrior")]["stats"]["speed"]
            assert step.max() <= run_speed * 1.25 * 0.05 + 1e-3              # run speed + 25 %
            run = 0
            for st in step:                                                  # a stop of 0.8 s or more between legs
                run = run + 1 if st < 1e-6 else 0
                if run == 16:
                    pauses += 1
            d0 = math.hypot(4.0, 1.0)
            if math.hypot(*pos[min(10, len(pos) - 1)]) > d0:
                legs_away += 1
        finally:
            a.close()
    assert pauses >= 4 and legs_away >= 7, (pauses, legs_away)


# ---- Intimidating Shout ----------------------------------------------------------------------------------------------------------
def test_intimidating_shout_fears_the_other_enemies_within_8_yards():
    a = Arena3(("warrior", "priest", "mage", "mage", "rogue", "priest"), debug=AVG)
    try:
        a.place(0, 0.0, 0.0, 0.0)
        a.place(1, -10.0, 0.0, 0.0)
        a.place(2, -12.0, 3.0, 0.0)
        a.place(3, 4.0, 0.0, math.pi)                                      # the target
        a.place(4, 2.0, 5.0, math.pi)                                      # 5.4 yd from the warrior
        a.place(5, 14.0, 0.0, math.pi)                                     # beyond 8 yd
        rage_up(a, 0, 3, 30.0)
        a.place(3, 4.0, 0.0, math.pi)
        a.place(4, 2.0, 5.0, math.pi)
        a.act({0: ("intimidating_shout", 0, 1, 3)})
        au3, au4, au5 = a.auras(3), a.auras(4), a.auras(5)
        assert "intimidating_shout_cower" in au3 and "intimidating_shout_fear" not in au3
        assert "intimidating_shout_fear" in au4 and au4["intimidating_shout_fear"].duration_ms == 8000
        assert not ({"intimidating_shout_fear", "intimidating_shout_cower"} & set(au5))
        s = a.snap()
        assert s.u[4].state & E["US_FEARED"] and abs(s.u[4].speed_mult - 1.25) < 1e-6
    finally:
        a.close()


# ---- the scripted priest ------------------------------------------------------------------------------------------------------------
def _bot_games(team_size, comps, n, seed=5, **kw):
    rows = [(x, y) for x in comps for y in comps]
    K = {"R": "rogue", "M": "mage", "W": "warrior", "P": "priest"}
    mu = np.array([[MAN.class_index(K[c]) for c in x + y] for x, y in rows for _ in range(n)], np.int32)
    bots = np.array([[E["BOT_" + MAN.classes[c]["class"].upper()] for c in r] for r in mu], np.int32)
    sim = core.DuelCore(R, num_envs=len(mu), num_threads=4, mode=E["MODE_ARENA"], team_size=team_size, arena_radius=40.0,
                        arena_start_dist=66.0, arena_pillars=4, flag_out_radius=0.0, countdown_ms=5000, **kw)
    try:
        sim.set_matchups(mu)
        sim.set_bots(bots)
        sim.reset(seed)
        fin = np.zeros(len(mu), bool)
        win = np.full(len(mu), -1)
        casts = np.zeros((len(mu), 2 * team_size, core.MAX_SLOTS))
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            *_, done, _, _, st = sim.step(None)
            for e in np.flatnonzero(done.astype(bool) & ~fin):
                win[e] = st["winner"][e]
                casts[e] = st["casts"][e][:2 * team_size]
            fin |= done.astype(bool)
            if fin.all():
                break
        return fin, win, casts, mu
    finally:
        sim.close()


def test_scripted_priest_teams_finish_2v2_and_3v3_games_and_use_the_kit():
    fin, win, casts, mu = _bot_games(2, ["MP", "WP", "RP", "RM"], 3)
    assert fin.all() and (win == 0).sum() > 0.2 * len(win) and (win == 1).sum() > 0.2 * len(win)
    assert (win == 2).mean() < 0.5
    pi = MAN.class_index("priest")
    slots = MAN.classes[pi]["slots"]
    used = casts[mu == pi].sum(0)
    for k in ("power_word_shield", "penance", "flash_heal", "renew", "dispel_magic", "psychic_scream", "fear_ward"):
        assert used[slots.index(k)] > 0, k
    fin, win, casts, mu = _bot_games(3, ["RMP"], 12, dampening=1, damp_rate_pct=1.0)
    # games get decided and most do not time out; which side wins 12 mirror games depends on floating-point details
    # that differ between MSVC and GCC (the Linux box saw 0/7 for team A), so side balance is measured over many
    # games by tools/side_balance.py instead of asserted here
    assert fin.all() and (win != 2).sum() > 0 and (win == 2).mean() < 0.5
