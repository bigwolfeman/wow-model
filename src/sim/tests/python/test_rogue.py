"""Subtlety Rogue on the real wotlk335 ruleset (docs/research/rogue.md, mechanics_v2.md §1, §9)."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kits import E, HIT, MAN, R, Duel, core  # noqa: E402


def test_paperdoll_matches_research():
    st = MAN.classes[MAN.class_index("rogue")]["stats"]
    assert st["max_hp"] == 30244 and st["max_power"] == 130 and st["attack_power"] == 5228
    assert st["melee_crit"] == pytest.approx(41.47, abs=0.01)
    assert st["spell_crit"] == pytest.approx(20.30, abs=0.01)
    assert st["armor"] == 7299 and st["resilience"] == 1402
    assert st["dodge"] == pytest.approx(31.11, abs=0.01)
    assert st["oh_dmg_mult"] == pytest.approx(0.5) and st["dw_miss_pct"] == pytest.approx(19.0)
    assert st["phys_dmg_mult"] == pytest.approx(1.05) and st["magic_dmg_mult"] == pytest.approx(1.05)


def stealthed(d, unit=0):
    return bool(d.snap().u[unit].state & E["US_STEALTHED"])


def test_stealth_is_seen_at_4_5_yd_in_front_and_never_from_behind():
    d = Duel("rogue", "mage", d=6.0)
    assert d.press(0, "stealth")[0] is None and stealthed(d)
    assert d.snap().u[0].visible == 0                       # u[i].visible: unit i seen by the other one (6 yd)
    d.sim.env_place(0, 0, 4.4, 0.0, math.pi)                # 4.4 yd in front of the mage
    d.tick(1)
    assert d.snap().u[0].visible == 1
    d.sim.env_place(0, 0, 0.0, 0.0, 0.0)
    d.sim.env_place(0, 1, 2.0, 0.0, 0.0)                     # mage at 2 yd, facing away from the rogue
    d.tick(1)                                                # (it cannot "face target" an unseen rogue)
    assert d.snap().u[0].visible == 0
    d.close()


def test_opener_combo_and_kidney_by_combo_points():
    d = Duel("rogue", "mage", d=2.0)
    d.press(0, "stealth")
    d.sim.env_place(0, 0, 0.0, 0.0, 0.0)
    d.sim.env_place(0, 1, 2.0, 0.0, 0.0)                     # behind the mage
    assert d.press(0, "cheap_shot")[0] is None
    s = d.snap()
    assert s.u[0].combo == 2 and not stealthed(d)
    assert "cheap_shot_stun" in d.auras(1)
    d.tick(21)
    assert d.press(0, "kidney_shot")[0] is None              # 2 CP: 1 + 2 s
    assert d.auras(1)["kidney_stun"].duration_ms == 3000
    assert d.snap().u[0].combo in (0, 1)                     # Ruthlessness may leave one
    d.close()


def test_sap_needs_an_out_of_combat_target_and_does_not_start_combat():
    d = Duel("rogue", "warrior", d=8.0)
    d.press(0, "stealth")
    assert d.press(0, "sap")[0] == "FAIL_RANGE"            # melee range (SpellRange 2): 6 yd standing
    d.sim.env_place(0, 0, 3.0, 0.0, 0.0)
    assert d.press(0, "sap")[0] is None
    assert "sap_aura" in d.auras(1) and stealthed(d)
    s = d.snap()
    assert not (s.u[0].state & E["US_IN_COMBAT"]) and not (s.u[1].state & E["US_IN_COMBAT"])
    d.close()


def test_vanish_drops_the_frostbolt_in_flight_and_restealths():
    d = Duel("rogue", "mage", d=25.0)
    d.press(1, "frostbolt")
    d.tick(44)                                               # 2.04 s cast completes, bolt in flight (28 yd/s)
    assert d.snap().n_proj == 1
    assert d.press(0, "vanish")[0] is None
    assert d.snap().n_proj == 0 and stealthed(d)
    assert "vanish_stealth" in d.auras(0) and "stealth_aura" in d.auras(0)
    d.close()


def test_cheat_death_saves_the_rogue_in_a_duel():
    d = Duel("warrior", "rogue", d=2.0, debug=HIT | E["DBG_FORCE_CRIT"])
    saved = False
    for _ in range(2400):                                    # white crits until a lethal hit
        d.tick(1)
        if "cheating_death" in d.auras(1):
            saved = True
            break
        if d.snap().done:
            break
    assert saved and not d.snap().done
    s = d.snap().u[1]
    # spell_rog_cheat_death: lands at 10% max health, or absorbs the whole hit when already below it
    assert s.hp > 0
    d.close()


def test_gouge_needs_the_target_facing_the_rogue():
    d = Duel("rogue", "warrior", d=2.0)
    d.sim.env_place(0, 1, 2.0, 0.0, 0.0)                     # warrior facing away
    assert d.press(0, "gouge", other_face=0)[0] == "FAIL_FACING"
    d.sim.env_place(0, 1, 2.0, 0.0, math.pi)
    assert d.press(0, "gouge")[0] is None
    assert "gouge_aura" in d.auras(1)
    d.tick(4)
    assert "gouge_aura" in d.auras(1)                         # auto attack stopped: no swing breaks it
    d.close()


def test_cloak_purges_magic_and_resists_spells():
    d = Duel("mage", "rogue", d=5.0, debug=0)
    d.press(0, "frost_nova")
    assert "frost_nova_root" in d.auras(1)
    assert d.press(1, "cloak_of_shadows")[0] is None
    assert "frost_nova_root" not in d.auras(1)
    d.tick(31)
    d.close()
    # many duels: Fire Blast (instant, no projectile) right after Cloak; hit chance 96 + 4.19 - 90 - 2 - 4 %
    hits = 0
    for seed in range(40):
        d = Duel("mage", "rogue", d=5.0, debug=0, seed=seed)
        d.press(1, "cloak_of_shadows")
        _, evs = d.press(0, "fire_blast")
        hits += sum(1 for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.amount > 0)
        d.close()
    assert hits <= 8                                           # expected ~1.7 of 40
    d.close()


def test_instant_poison_procs_from_the_main_hand():
    d = Duel("rogue", "warrior", d=2.0, debug=HIT | E["DBG_FORCE_PROC"])
    evs = d.tick(80)
    names = {MAN.spells[e.spell]["key"] for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell >= 0}
    assert "instant_poison_spell" in names
    assert "crippling_poison_aura" in d.auras(1)
    d.close()


def _hemorrhage_damage(low):
    d = Duel("rogue", "mage", d=2.0, debug=HIT | E["DBG_FORCE_NOCRIT"] | E["DBG_ROLL_AVG"] | E["DBG_FORCE_NOPROC"])
    if low:
        for _ in range(3000):                                # white swings until the mage is under 35%
            d.tick(1)
            s = d.snap().u[1]
            if s.hp < 0.33 * s.max_hp:
                break
        d.tick(25)                                           # full energy again
    _, evs = d.press(0, "hemorrhage")
    hit = [e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell >= 0
           and MAN.spells[e.spell]["key"] == "hemorrhage"]
    d.close()
    return hit[0]


def test_dirty_deeds_adds_20pct_under_35pct_health():
    full, low = _hemorrhage_damage(False), _hemorrhage_damage(True)
    assert low == pytest.approx(full * 1.2, rel=2e-3)


def test_premeditation_targets_the_enemy_within_30_yd_without_combat():
    d = Duel("rogue", "mage", d=35.0, countdown_ms=3000)
    assert d.press(0, "stealth")[0] is None                  # stealth before the flag drops is fine
    assert d.press(0, "premeditation")[0] == "FAIL_COUNTDOWN"
    d.tick(60)
    assert d.press(0, "premeditation")[0] == "FAIL_RANGE"
    d.sim.env_place(0, 0, 15.0, 0.0, 0.0)
    assert d.press(0, "premeditation")[0] is None
    s = d.snap()
    assert s.u[0].combo == 2 and stealthed(d)
    assert not s.u[0].state & E["US_IN_COMBAT"] and not s.u[1].state & E["US_IN_COMBAT"]
    d.close()


def test_hemorrhage_adds_its_bonus_to_white_swings():
    def white(evs):
        return [e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell < 0 and e.aura < 0]
    d = Duel("rogue", "warrior", d=2.0, debug=HIT | E["DBG_FORCE_NOCRIT"] | E["DBG_ROLL_AVG"] | E["DBG_FORCE_NOPROC"])
    before = white(d.tick(60))
    assert d.press(0, "hemorrhage")[0] is None
    after = white(d.tick(40))
    assert before and after and max(after) > max(before) and min(after) > min(before)
    d.close()


def test_shadow_sight_sees_stealth_in_front_up_to_30_yd():
    d = Duel("warrior", "rogue", d=40.0, orb_spawn_ms=100)
    d.press(1, "stealth")
    d.tick(3)
    o = d.snap().orbs[0]
    assert o.active
    d.sim.env_place(0, 0, o.x, o.y, 0.0)
    d.tick(2)
    assert "shadow_sight" in d.auras(0)
    d.sim.env_place(0, 1, o.x + 25.0, o.y, math.pi)          # 25 yd in front: seen
    d.tick(1)
    assert d.snap().u[1].visible == 1
    d.sim.env_place(0, 1, o.x + 35.0, o.y, math.pi)          # 35 yd: beyond MAX_PLAYER_STEALTH_DETECT_RANGE
    d.tick(1)
    assert d.snap().u[1].visible == 0
    d.close()


def test_the_victim_does_not_see_the_rogues_combo_points():
    d = Duel("rogue", "mage", d=2.0)
    assert d.press(0, "hemorrhage")[0] is None
    names = d.sim.obs_names()
    obs, _ = d.sim.env_obs(0)
    assert obs[0][names.index("self.combo")] > 0
    assert obs[1][names.index("enemy.combo")] == 0
    d.close()


def test_disarm_leaves_the_off_hand_but_dismantle_takes_every_weapon():
    d = rage_up_rogue = None
    from test_kits import rage_up
    d = rage_up(Duel("rogue", "warrior", d=12.0))
    d.press(1, "defensive_stance")
    d.tick(11)
    assert d.press(1, "disarm")[0] is None
    d.tick(21)
    assert d.press(0, "hemorrhage")[0] is None                # the off-hand dagger still fits
    d.close()
    d = Duel("rogue", "rogue", d=2.0)
    assert d.press(0, "dismantle")[0] is None
    d.tick(21)
    assert d.press(1, "hemorrhage")[0] == "FAIL_DISARMED"
    assert d.press(1, "kidney_shot")[0] in ("FAIL_DISARMED", "FAIL_NO_COMBO")
    assert d.press(1, "cheap_shot")[0] in ("FAIL_DISARMED", "FAIL_NOT_STEALTHED")
    d.close()


def test_energy_is_mostly_refunded_when_the_strike_is_avoided():
    seen = 0
    for seed in range(60):
        d = Duel("rogue", "warrior", d=2.0, debug=0, seed=seed)
        before = d.snap().u[0].power
        _, evs = d.press(0, "hemorrhage")
        avoided = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell >= 0
                   and MAN.spells[e.spell]["key"] == "hemorrhage" and e.outcome in (E["OUT_DODGE"], E["OUT_PARRY"], E["OUT_MISS"])]
        if avoided:
            spent = before - d.snap().u[0].power
            assert 0 <= spent <= 35 // 4 + 1e-3              # irand(0, cost / 4)
            seen += 1
        d.close()
    assert seen > 0


def test_sprint_does_not_speed_up_backpedalling():
    d = Duel("rogue", "mage", d=30.0)
    assert d.press(0, "sprint")[0] is None
    x0 = d.snap().u[0].x
    d.act((0, E["MV_BACK"], 0))
    d.tick(19)
    moved = abs(d.snap().u[0].x - x0)
    assert moved == pytest.approx(4.5 * 1.0, abs=0.1)        # 1 s at the backpedal speed, slows only
    d.close()
