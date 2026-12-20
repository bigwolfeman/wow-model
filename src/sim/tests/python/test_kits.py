"""Full-kit interactions on the real wotlk335 ruleset (docs/research/mechanics_v2.md): casting through
crowd control, immunities, Bladestorm, Hypothermia, Cold Snap, stances, silences, Polymorph, Hardiness.
Run: python -m pytest tests/python -q"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402

try:
    core.load_library()
except OSError:
    pytest.skip("duelcore library not built", allow_module_level=True)

E = core.enums()
R, MAN, _ = ruleset.compile_ruleset()
FAIL = {v: k for k, v in E.items() if k.startswith("FAIL_")}
HIT = E["DBG_FORCE_HIT"] | E["DBG_FORCE_NOCRIT"]


class Duel:
    """Unit 0 at the origin facing +x, unit 1 at (d, 0) facing unit 0."""

    def __init__(self, a="mage", b="warrior", d=3.0, debug=HIT, seed=1, countdown_ms=0, orb_spawn_ms=0):
        self.cls = (MAN.class_index(a), MAN.class_index(b))
        self.sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=countdown_ms, flag_out_radius=0.0,
                                 orb_spawn_ms=orb_spawn_ms)
        self.sim.set_matchups(np.array([self.cls], np.int32))
        self.sim.set_bots(np.zeros((1, 2), np.int32))
        self.sim.env_reset(0, seed)
        self.sim.env_place(0, 0, 0.0, 0.0, 0.0)
        self.sim.env_place(0, 1, d, 0.0, math.pi)
        self.sim.env_set_debug(0, debug)
        self.sim.env_events(0)

    def slot(self, unit, key):
        slots = MAN.classes[self.cls[unit]]["slots"]
        k = next(s for s in slots if s == key or s.endswith(":" + key))
        return slots.index(k) + 1

    def press(self, unit, key, face=1, other_face=1):
        """One decision: `unit` presses the ability; returns (fail name or None, events)."""
        a = [0, 0, other_face, 0, 0, other_face]
        a[unit * 3] = self.slot(unit, key)
        a[unit * 3 + 2] = face
        self.sim.env_tick(0, np.array(a, np.int32), True)
        evs = self.sim.env_events(0, 1024)
        fails = [FAIL[e.extra] for e in evs if e.type == E["EV_CAST_FAIL"] and e.src == unit]
        return (fails[0] if fails else None), evs

    def act(self, a0=(0, 0, 0), a1=(0, 0, 0)):
        """One decision with explicit [ability slot, move, face] for both units; returns the events."""
        self.sim.env_tick(0, np.array(list(a0) + list(a1), np.int32), True)
        return self.sim.env_events(0, 1024)

    def tick(self, n=1):
        evs = []
        for _ in range(n):
            self.sim.env_tick(0, None, False)
            evs += self.sim.env_events(0, 1024)
        return evs

    def snap(self):
        return self.sim.env_snapshot(0)

    def auras(self, unit):
        s = self.sim.env_snapshot(0).u[unit]
        return {MAN.auras[s.auras[i].def_]["key"]: s.auras[i] for i in range(s.n_auras)}

    def cd(self, unit, key):
        return self.snap().u[unit].cd_ms[self.slot(unit, key) - 1]

    def close(self):
        self.sim.close()


def rage_up(d):
    """Warrior (unit 1) charges in from >= 8 yd and pops Bloodrage: 35+ rage, the charge stun worn off."""
    d.press(1, "charge")
    d.tick(20)
    d.press(1, "bloodrage")
    d.tick(31)
    return d


def test_ice_block_through_a_stun_then_cancel_and_hypothermia():
    d = Duel("mage", "warrior", d=20.0)
    assert d.press(1, "charge")[0] is None
    assert "charge_stun" in d.auras(0)
    fail, _ = d.press(0, "ice_block")              # the immunity escape path (S:7122-7280)
    assert fail is None
    au = d.auras(0)
    assert "ice_block_aura" in au and "hypothermia" in au and "charge_stun" not in au   # purged on apply
    assert d.press(0, "pvp_trinket")[0] == "FAIL_STUNNED"       # Ice Block's stun is "not a stun"
    d.tick(32)                                                   # past the 1.5 s GCD
    assert d.press(0, "ice_block")[0] is None                   # pressing again cancels it
    assert "ice_block_aura" not in d.auras(0) and "hypothermia" in d.auras(0)
    assert d.press(0, "cold_snap")[0] is None
    assert d.cd(0, "ice_block") == 0                             # Cold Snap finished the cooldown ...
    assert d.press(0, "ice_block")[0] == "FAIL_STATE"           # ... but Hypothermia blocks the recast
    d.close()


def test_blink_escapes_a_stun_but_not_the_cower():
    d = Duel("mage", "warrior", d=20.0)
    d.press(1, "charge")
    assert d.press(0, "blink")[0] is None and "charge_stun" not in d.auras(0)
    d.close()
    d = rage_up(Duel("mage", "warrior", d=12.0))
    assert d.press(1, "intimidating_shout")[0] is None
    assert "intimidating_shout_cower" in d.auras(0)
    assert d.press(0, "blink")[0] == "FAIL_STUNNED"            # the cower's mechanic is FEAR
    assert d.press(0, "will_of_the_forsaken")[0] is None        # WotF's FEAR immunity covers it
    assert "intimidating_shout_cower" not in d.auras(0)
    # WotF -> trinket 45 s: only the client enforces it in AC, but a real client greys the medallion out
    assert 44900 <= d.cd(0, "pvp_trinket") <= 45000
    d.close()


def test_pvp_trinket_breaks_the_cower_and_locks_wotf_45s():
    d = rage_up(Duel("mage", "warrior", d=12.0))
    d.press(1, "intimidating_shout")
    assert d.press(0, "pvp_trinket")[0] is None
    assert "intimidating_shout_cower" not in d.auras(0)
    assert d.cd(0, "pvp_trinket") >= 119900 and 44900 <= d.cd(0, "will_of_the_forsaken") <= 45000
    d.close()


def test_bladestorm_lockout_ticks_and_disarm():
    d = Duel("warrior", "warrior", d=3.0)
    d.press(0, "bloodrage")
    d.tick(31)
    fail, first = d.press(0, "bladestorm")
    assert fail is None
    assert d.press(0, "mortal_strike")[0] == "FAIL_STATE"
    assert d.press(0, "pvp_trinket")[0] == "FAIL_STATE"
    evs = first + d.tick(130)
    hits = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and MAN.spells[e.spell]["key"] == "bladestorm_whirlwind"]
    assert len(hits) == 7                                       # t = 0, 1, ..., 6 s
    d.close()
    d = Duel("warrior", "warrior", d=3.0)
    d.press(0, "bloodrage")
    d.press(1, "bloodrage")
    d.tick(31)
    d.press(0, "bladestorm")
    d.press(1, "defensive_stance")
    d.tick(31)
    assert d.press(1, "disarm")[0] is None
    assert "bladestorm_aura" not in d.auras(0)                  # a disarm ends Bladestorm
    d.close()


def test_stance_dance_keeps_25_rage_and_gates_abilities():
    d = Duel("warrior", "mage", d=20.0)
    d.press(0, "charge")
    d.tick(20)                                                  # charge flight
    d.press(0, "bloodrage")
    assert d.snap().u[0].power >= 35.0 - 0.5
    assert d.press(0, "pummel")[0] == "FAIL_STANCE"
    assert d.press(0, "berserker_stance")[0] is None
    assert d.snap().u[0].power <= 25.0 + 1e-3
    assert d.press(0, "berserker_stance")[0] == "FAIL_COOLDOWN"   # 1 s shared category
    assert d.press(0, "overpower")[0] == "FAIL_STANCE"
    d.close()


def test_improved_counterspell_silences_shouts_not_strikes():
    d = Duel("mage", "warrior", d=3.0)
    d.press(1, "bloodrage")
    assert d.press(0, "counterspell")[0] is None
    assert "improved_counterspell_silence" in d.auras(1)
    assert d.press(1, "intimidating_shout")[0] == "FAIL_SILENCED"   # PreventionType SILENCE
    d.tick(31)
    assert d.press(1, "hamstring")[0] is None                        # PreventionType PACIFY
    d.close()


def test_polymorph_heals_a_third_and_breaks_on_damage():
    d = Duel("mage", "warrior", d=15.0)
    d.press(0, "fire_blast")
    hp_hit = d.snap().u[1].hp
    assert hp_hit < d.snap().u[1].max_hp
    d.tick(31)
    assert d.press(0, "polymorph")[0] is None
    d.tick(40)
    assert "polymorph_aura" in d.auras(1)
    d.tick(21)                                                  # first heal 1 s after it lands
    s = d.snap().u[1]
    assert s.hp == pytest.approx(min(s.max_hp, hp_hit + math.floor(s.max_hp / 3)), abs=2)
    d.tick(31)
    d.press(0, "ice_lance")
    d.tick(10)
    assert "polymorph_aura" not in d.auras(1)
    d.close()


def test_hardiness_and_iron_will_shorten_deep_freeze_after_dr():
    d = Duel("mage", "warrior", d=5.0)
    d.press(0, "frost_nova")
    d.tick(31)
    assert d.press(0, "deep_freeze")[0] is None
    a = d.auras(1)["deep_freeze_stun"]
    assert a.duration_ms == 3250                                # 5000 + int(5000 * -0.35)
    d.close()


def test_shattering_throw_removes_ice_block_without_damage():
    d = Duel("mage", "warrior", d=20.0)
    d.press(1, "charge")
    d.press(0, "ice_block")
    d.tick(20)
    d.press(1, "bloodrage")
    d.tick(31)
    assert d.press(1, "shattering_throw")[0] is None
    evs = d.tick(60)
    assert "ice_block_aura" not in d.auras(0)
    assert "shattering_throw_debuff" not in d.auras(0)          # only the triggered 64380 pierces Ice Block
    dmg = [e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 1
           and MAN.spells[e.spell]["key"] == "shattering_throw"]
    assert dmg and max(dmg) == 0
    d.close()


def test_cone_of_cold_needs_the_target_in_front():
    d = Duel("mage", "warrior", d=6.0)
    _, evs = d.press(0, "cone_of_cold", face=2)                 # facing away
    assert not [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0]
    d.close()
    d = Duel("mage", "warrior", d=6.0)
    _, evs = d.press(0, "cone_of_cold", face=1)
    assert [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.amount > 0]
    assert "cone_of_cold_chill" in d.auras(1)
    d.close()


def test_polymorph_wanders_inside_a_4yd_box():
    d = Duel("mage", "warrior", d=15.0)
    assert d.press(0, "polymorph")[0] is None
    d.tick(40)
    assert "polymorph_aura" in d.auras(1)
    s = d.snap().u[1]
    x0, y0, far = s.x, s.y, 0.0
    for _ in range(150):
        d.tick(1)
        if "polymorph_aura" not in d.auras(1):
            break
        s = d.snap().u[1]
        far = max(far, math.hypot(s.x - x0, s.y - y0))
    assert 0.2 < far <= 2 * math.sqrt(8) + 0.1               # moves, but stays in the box (ConfusedMovementGenerator)
    d.close()


def test_water_elemental_bolts_and_freeze_shares_frost_nova_dr():
    d = Duel("mage", "warrior", d=20.0)
    assert d.press(0, "freeze")[0] == "FAIL_NOT_ENABLED"        # no elemental yet
    assert d.press(0, "summon_water_elemental")[0] is None
    evs = d.tick(80)                                            # first Waterbolt after 2.5 s, 16 yd/s flight
    bolts = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and MAN.spells[e.spell]["key"] == "waterbolt"]
    assert bolts and bolts[0].amount > 300
    assert d.press(0, "freeze")[0] is None and "freeze_root" in d.auras(1)
    assert d.auras(1)["freeze_root"].duration_ms == 8000
    d.close()
    d = Duel("mage", "warrior", d=5.0)
    d.press(0, "summon_water_elemental")
    d.tick(31)
    d.press(0, "frost_nova")
    assert d.auras(1)["frost_nova_root"].duration_ms == 8000
    d.press(0, "freeze")
    assert d.auras(1)["freeze_root"].duration_ms == 4000          # controlled-root DR level 2
    d.close()


def test_pet_spells_get_no_mage_talents():
    i = next(i for i, s in enumerate(MAN.spells) if s["key"] == "waterbolt")
    assert R.spells[i].dmg_mult == pytest.approx(1.0)


def test_freeze_works_while_the_mage_is_stunned():
    d = Duel("mage", "warrior", d=20.0)
    d.press(0, "summon_water_elemental")
    d.tick(31)
    d.press(1, "charge")
    assert "charge_stun" in d.auras(0)
    assert d.press(0, "freeze")[0] is None                       # a pet command
    d.close()


def test_feint_halves_area_damage():
    hits = []
    for feint in (False, True):
        d = Duel("mage", "rogue", d=5.0, debug=HIT | E["DBG_ROLL_AVG"])
        if feint:
            assert d.press(1, "feint")[0] is None
        _, evs = d.press(0, "cone_of_cold")
        hits.append(sum(e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0))
        d.close()
    assert hits[1] == pytest.approx(hits[0] * 0.5, abs=2)


def _heroic_strike_damage(daze):
    d = rage_up(Duel("mage", "warrior", d=12.0, debug=HIT | E["DBG_ROLL_AVG"]))
    if daze:
        assert d.press(1, "piercing_howl")[0] is None
        assert "piercing_howl_daze" in d.auras(0)
    assert d.press(1, "heroic_strike")[0] is None
    for _ in range(60):
        evs = d.tick(1)
        hs = [e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 1 and e.spell >= 0
              and MAN.spells[e.spell]["key"] == "heroic_strike"]
        if hs:
            d.close()
            return hs[0]
    raise AssertionError("no Heroic Strike swing")


def test_heroic_strike_hits_dazed_targets_35pct_harder():
    plain, dazed = _heroic_strike_damage(False), _heroic_strike_damage(True)
    assert dazed == pytest.approx(plain * 1.35, rel=2e-3)


def test_weapon_mastery_halves_disarms_on_the_warrior():
    d = Duel("rogue", "warrior", d=2.0)
    assert d.press(0, "dismantle")[0] is None
    assert d.auras(1)["dismantle_debuff"].duration_ms == 5000    # 10 s, -50% after DR (Weapon Mastery 2/2)
    d.close()
    d = rage_up(Duel("rogue", "warrior", d=12.0))
    d.press(1, "defensive_stance")
    d.tick(11)
    assert d.press(1, "disarm")[0] is None
    assert d.auras(0)["disarm_debuff"].duration_ms == 10000      # the rogue has no reduction
    d.close()


def test_evocation_is_delayed_twice_at_most_and_loses_the_lost_ticks():
    d = Duel("mage", "rogue", d=2.0)                         # the rogue's white swings hit the channel
    assert d.press(0, "evocation")[0] is None
    t0 = d.snap().tick
    ticks = []
    for _ in range(200):
        evs = d.tick(1)
        ticks += [e for e in evs if e.type in (E["EV_ENERGIZE"], E["EV_HEAL"]) and e.src == 0
                  and e.aura >= 0 and MAN.auras[e.aura]["key"] == "evocation_aura"]
        if not d.snap().u[0].state & E["US_CHANNELING"]:
            break
    took = (d.snap().tick - t0) * 50
    assert 3900 <= took <= 4100                              # 8 s - 2 x 2 s: only two delays count
    assert "evocation_aura" not in d.auras(0)                # its aura loses the same time
    assert len({e.tick for e in ticks}) == 2                 # ticks at 2 s and 4 s, not 4 of them
    d.close()


def test_kick_needs_a_silence_type_cast_and_locks_every_school_of_it():
    d = rage_up(Duel("rogue", "warrior", d=12.0))
    assert d.press(1, "slam")[0] is None and d.snap().u[1].cast_spell >= 0
    _, evs = d.press(0, "kick")
    assert not any(e.type == E["EV_INTERRUPT"] for e in evs)   # Slam is PreventionType PACIFY
    assert d.snap().u[1].cast_spell >= 0
    d.close()
    d = Duel("mage", "rogue", d=2.0)
    d.sim.env_place(0, 1, 2.0, 0.0, 0.0)                     # rogue facing away: no white swings
    assert d.press(0, "frostfire_bolt", other_face=0)[0] is None
    d.sim.env_place(0, 1, 2.0, 0.0, math.pi)
    _, evs = d.press(1, "kick")
    assert any(e.type == E["EV_INTERRUPT"] for e in evs)
    lock = list(d.snap().u[0].lock_ms)
    assert lock[E["SCHOOL_FIRE"]] > 0 and lock[E["SCHOOL_FROST"]] > 0 and lock[E["SCHOOL_ARCANE"]] == 0
    d.tick(31)
    assert d.press(0, "fire_blast")[0] == "FAIL_LOCKED"
    assert d.press(0, "counterspell")[0] != "FAIL_LOCKED"
    d.close()


def test_pets_and_premeditation_wait_for_the_duel_to_start():
    d = Duel("mage", "rogue", d=5.0, countdown_ms=3000)
    assert d.press(0, "summon_water_elemental")[0] is None   # summoning before the flag is fine
    early = d.tick(58)                                       # first Waterbolt would be at 2.5 s
    assert not any(e.type == E["EV_DAMAGE"] and e.src == 0 for e in early)
    later = d.tick(100)
    assert any(e.type == E["EV_DAMAGE"] and e.src == 0 for e in later)
    d.close()


def test_brain_freeze_fireball_is_cast_on_the_move():
    d = Duel("mage", "warrior", d=20.0, debug=HIT | E["DBG_FORCE_PROC"])
    assert d.press(0, "frostbolt")[0] is None
    for _ in range(80):
        d.tick(1)
        if "brain_freeze_buff" in d.auras(0):
            break
    assert "brain_freeze_buff" in d.auras(0)
    d.tick(31)
    evs = d.act((d.slot(0, "fireball"), E["MV_FWD"], 1), (0, 0, 1))
    fails = [e for e in evs if e.type == E["EV_CAST_FAIL"] and e.src == 0]
    assert not fails and "brain_freeze_buff" not in d.auras(0)
    d.close()


def test_an_unseen_enemy_is_faced_where_it_was_last_seen():
    d = Duel("mage", "rogue", d=10.0)
    d.tick(1)
    assert d.press(1, "stealth")[0] is None
    d.sim.env_place(0, 1, 0.0, 12.0, 0.0)                    # the rogue sneaks off to the side, unseen
    d.tick(1)
    assert d.snap().u[1].visible == 0
    d.act((0, 0, E["FC_AWAY"]))
    assert abs(abs(d.snap().u[0].facing) - math.pi) < 1e-3   # away from (10, 0), not from the rogue
    d.act((0, 0, E["FC_TARGET"]))
    assert abs(d.snap().u[0].facing) < 1e-3
    d.close()


def test_thunder_clap_needs_no_target_and_hits_within_8_yd():
    d = rage_up(Duel("mage", "warrior", d=12.0))
    d.sim.env_place(0, 1, 6.5, 0.0, 0.0)                     # 6.5 yd, facing away from the mage
    fail, evs = d.press(1, "thunder_clap", face=0)
    assert fail is None
    assert any(e.type == E["EV_DAMAGE"] and e.src == 1 and e.amount > 0 for e in evs)
    assert "thunder_clap_debuff" in d.auras(0)
    d.close()


def test_slam_takes_no_pushback():
    d = rage_up(Duel("rogue", "warrior", d=12.0))
    assert d.press(1, "slam")[0] is None
    left = d.snap().u[1].cast_remaining_ms
    _, evs = d.press(0, "hemorrhage")                        # a hit during the cast bar
    assert any(e.type == E["EV_DAMAGE"] and e.src == 0 and e.amount > 0 for e in evs)
    assert not any(e.type == E["EV_PUSHBACK"] for e in evs)
    assert d.snap().u[1].cast_remaining_ms == left - 50
    d.close()


def test_the_policy_mask_hides_spells_that_would_do_nothing():
    """A CC breaker with nothing to remove and a cooldown reset with nothing to reset are hidden from the
    agents' mask; the engine still casts them when asked (AzerothCore does)."""
    d = Duel("mage", "rogue", d=5.0)

    def ok(unit, key):
        return bool(d.sim.env_obs(0)[1][unit][d.slot(unit, key)])

    assert not ok(0, "pvp_trinket") and not ok(0, "will_of_the_forsaken") and not ok(0, "cold_snap")
    assert not ok(1, "pvp_trinket") and not ok(1, "preparation")
    assert ok(0, "frost_nova") and ok(1, "vanish")
    assert d.press(0, "frost_nova")[0] is None
    assert ok(0, "cold_snap")                                  # Frost Nova is cooling down
    assert "frost_nova_root" in d.auras(1) and ok(1, "pvp_trinket")   # the root can be broken
    assert not ok(0, "pvp_trinket")                            # the mage has nothing on it
    assert d.press(1, "vanish")[0] is None
    d.tick(2)
    assert ok(1, "preparation")                                # Vanish is cooling down
    assert d.press(0, "pvp_trinket")[0] is None                # still castable through the API
    assert d.cd(0, "pvp_trinket") >= 119000
    d.close()
