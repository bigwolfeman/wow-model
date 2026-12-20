"""ABI 17-18: the vanilla 1.12.1 ruleset (data/rules/vanilla1121) on its real data: Undead Shadow Priest 18/0/33 vs Orc
Arms Warrior 31/20/0 in Rank 10 PvP gear, level 60 (docs/research/vanilla1121-shadow-arms-spec.md).

Every expected number is worked out here by hand from the CMaNGOS classic source the comment names, not read from the
engine. The duels run at the vanilla decision rate: 50 ms ticks, a decision per tick (20 Hz), with the 30 ms input
delay on the 50 ms world loop. "Average" rolls use DBG_ROLL_AVG: base = (min + max) / 2.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from duelgym import core, ruleset  # noqa: E402

E = core.enums()
R, MAN, ROWS = ruleset.compile_ruleset("vanilla1121")
FAIL = {v: k for k, v in E.items() if k.startswith("FAIL_")}
AVG = E["DBG_FORCE_HIT"] | E["DBG_FORCE_NOCRIT"] | E["DBG_ROLL_AVG"] | E["DBG_FORCE_NOPROC"]
WARRIOR, PRIEST = MAN.class_index("warrior"), MAN.class_index("priest")
VANILLA = {"tick_ms": 50, "frame_skip": 1}


class VDuel:
    """Unit 0 at the origin facing +x, unit 1 at (d, 0) facing unit 0; no countdown, no flag."""

    def __init__(self, a="priest", b="warrior", d=20.0, debug=AVG, seed=1, bots=(0, 0)):
        self.cls = (MAN.class_index(a), MAN.class_index(b))
        self.sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0, **VANILLA)
        self.sim.set_matchups(np.array([self.cls], np.int32))
        self.sim.set_bots(np.array([bots], np.int32))
        self.sim.env_reset(0, seed)
        self.sim.env_place(0, 0, 0.0, 0.0, 0.0)
        self.sim.env_place(0, 1, d, 0.0, math.pi)
        self.sim.env_set_debug(0, debug)
        self.sim.env_events(0)

    def slot(self, unit, key):
        slots = MAN.classes[self.cls[unit]]["slots"]
        return slots.index(next(s for s in slots if s == key or s.endswith(":" + key))) + 1

    def press(self, unit, key):
        a = [0, 0, 1, 0, 0, 1]
        a[unit * 3] = self.slot(unit, key)
        self.sim.env_tick(0, np.array(a, np.int32), True)
        return self.sim.env_events(0, 4096)

    def tick(self, n=1):
        evs = []
        for _ in range(n):
            self.sim.env_tick(0, np.array([0, 0, 1, 0, 0, 1], np.int32), True)
            evs += self.sim.env_events(0, 4096)
        return evs

    def snap(self):
        return self.sim.env_snapshot(0)

    def spell_index(self, key):
        return next(i for i, s in enumerate(MAN.spells) if s["key"] == key)

    def close(self):
        self.sim.close()


def damage(evs, src, spell_key=None, periodic=False):
    out = []
    for e in evs:
        if e.type != E["EV_DAMAGE"] or e.src != src or bool(e.flags & 1) != periodic:
            continue
        if spell_key is not None and (e.spell < 0 or MAN.spells[e.spell]["key"] != spell_key):
            continue
        out.append(e.amount)
    return out


# ---- the ruleset itself -------------------------------------------------------------------------------------------

def test_stat_sheet_matches_spec():
    """spec §2.5: the Rank 10 sheets (Player::UpdateAttackPowerAndDamage / UpdateArmor / UpdateMaxHealth, StatSystem.cpp)"""
    w, p = R.classes[WARRIOR], R.classes[PRIEST]
    # ABI 18: Battle Shout is an aura (battle_shout_buff +202), so the sheet holds 1030 - 202 = 828
    assert w.max_hp == pytest.approx(4469) and w.attack_power == pytest.approx(828)
    assert w.melee_crit == pytest.approx(26.2, abs=0.01) and w.armor == pytest.approx(4251)
    assert w.weapon_skill == 305 and w.phys_dmg_mult == pytest.approx(1.03)
    assert p.max_hp == pytest.approx(3977) and p.max_power == pytest.approx(4861)
    assert p.spell_power == pytest.approx(262) and p.spell_power_school[5] == pytest.approx(53)
    assert p.spell_crit == pytest.approx(7.14, abs=0.01) and p.armor == pytest.approx(903)
    assert p.resist[5] == pytest.approx(70)   # Undead 10 + Shadow Protection 60
    # ABI 18: Shadow Focus 3/5 is +6 % hit on its class mask (hit_bonus), not on the whole shadow school
    assert p.spell_hit == pytest.approx(1) and p.spell_hit_school[5] == pytest.approx(0)
    assert p.attack_power == pytest.approx(24)   # spec §2.5 errata: priest AP = Str 34 - 10
    hb = {k: R.spells[MAN.spell_index(k)].hit_bonus for k in ("mind_blast", "shadow_word_pain", "mind_flay",
                                                               "psychic_scream", "mana_burn", "blackout_spell")}
    assert hb == {"mind_blast": 0.0, "shadow_word_pain": 6.0, "mind_flay": 6.0, "psychic_scream": 6.0,
                  "mana_burn": 0.0, "blackout_spell": 0.0}


def test_globals_are_the_stock_server():
    g = R.g
    assert g.rage_conversion == pytest.approx(230.6, abs=1e-3) and g.armor_cap_pct == pytest.approx(75)
    assert (g.server_tick_ms, g.map_update_ms, g.session_latency_ms, g.input_delay_ms) == (50, 50, 60, 30)
    assert (g.bot_period_ms, g.bot_reaction_ms) == (100, 0)
    names = {k[3:]: v for k, v in E.items() if k.startswith("RF_")}
    assert g.rule_flags == sum(names.values())
    w, _, _ = ruleset.compile_ruleset()
    assert w.g.rule_flags == 0 and w.g.bot_period_ms == 0 and w.g.input_delay_ms == 0 and w.g.session_latency_ms == 0


def test_globals_override_is_the_trainer_knob():
    R2, _, _ = ruleset.compile_ruleset("vanilla1121", globals_override={"session_latency_ms": 120, "input_delay_ms": 60})
    assert R2.g.session_latency_ms == 120 and R2.g.input_delay_ms == 60
    with pytest.raises(KeyError):
        ruleset.compile_ruleset("vanilla1121", globals_override={"no_such_global": 1})


# ---- hits ---------------------------------------------------------------------------------------------------------

def test_mind_blast_hit_size():
    """Mind Blast R9 10947: 508-536 (avg 522) + int(0.429 x (262 + 53 shadow)) = 522 + 135 = 657, x 1.1 Darkness x 1.15
    Shadowform = 831 (Unit::SpellDamageBonusDone, Unit.cpp); the warrior has no shadow resistance: no partials"""
    d = VDuel("priest", "warrior", d=20.0)
    try:
        evs = d.press(0, "mind_blast")
        evs += d.tick(40)
        hits = damage(evs, 0, "mind_blast")
        assert len(hits) == 1 and abs(hits[0] - 831) <= 1, hits
    finally:
        d.close()


def test_mortal_strike_hit_size_and_gcd_latency():
    """Mortal Strike R4 21553 (Spell::EffectWeaponDmg, SpellEffects.cpp; Unit::MeleeDamageBonusTaken; Unit::
    CalcArmorReducedDamage, Unit.cpp:2370-2394), each step truncated like the core's uint32 damage:
    weapon 153-256 + 1030 AP / 14 x 3.3 (normalized 2H) = +242.79, x 1.03 Two-Handed Weapon Specialization (TOTAL_PCT):
    floor(407.66) = 407 .. floor(513.75) = 513, average 460; + floor(160 x 1.03) = 164 -> 624;
    taken: x 0.85 Shadowform -> floor(530.4) = 530; armor 903 + 1813 Inner Fire = 2716: x = 0.1 x 2716 / (8.5 x 60 + 40)
    = 0.4938, x / (1 + x) = 33.06 % -> floor(354.8) = 354. GCD: 1500 - 60 latency - 50 map diff = 1390
    (Player::AddGCD, Player.cpp:21079-21088)."""
    d = VDuel("priest", "warrior", d=15.0)
    try:
        d.press(1, "charge")
        d.tick(20)
        d.press(1, "bloodrage")
        for _ in range(400):
            if d.snap().u[1].power >= 30.0 and d.snap().u[1].gcd_ms == 0:
                break
            d.tick()
        evs = d.press(1, "mortal_strike")
        evs += d.tick(2)
        hits = damage(evs, 1, "mortal_strike")
        assert hits == [354], hits
        gcd = d.snap().u[1].gcd_ms
        assert 1390 - 3 * 50 <= gcd < 1390, gcd   # the cast landed within the last ticks, from 1390
    finally:
        d.close()


def test_gcd_is_1390_on_a_stock_server():
    d = VDuel("priest", "warrior", d=20.0)
    try:
        d.press(0, "shadow_word_pain")
        seen = []
        for _ in range(40):
            d.tick()
            seen.append(d.snap().u[0].gcd_ms)
        nz = [g for g in seen if g > 0]
        # applied at the 50 ms world tick after the 30 ms input delay; each tick takes 50 ms off 1390
        assert nz[0] == 1390 - 50 and len(nz) == 1390 // 50 - (1 if 1390 % 50 == 0 else 0), (nz[0], len(nz))
    finally:
        d.close()


def test_execute_spends_all_rage():
    """WarriorExecute (Warrior.cpp:33-51): 600 + (rage after the 15 cost) x 10 x 1.5; a hit leaves 0 rage"""
    d = VDuel("priest", "warrior", d=15.0, debug=AVG)
    try:
        d.press(1, "charge")
        d.tick(20)
        d.press(1, "bloodrage")
        evs = d.tick(200)   # white hits until the priest is low enough
        snap = d.snap()
        while snap.u[0].hp > 0.2 * snap.u[0].max_hp:
            evs = d.tick()
            snap = d.snap()
        while d.snap().u[1].gcd_ms > 0:
            d.tick()
        rage = d.snap().u[1].power
        evs = d.press(1, "execute") + d.tick(2)
        hits = damage(evs, 1, "execute")
        assert len(hits) == 1, hits
        assert d.snap().u[1].power < rage and d.snap().u[1].power <= 1.0 + 0.5   # 0 + a tick of Bloodrage / white
    finally:
        d.close()


def test_wand_auto_repeat():
    """Shoot 5019 (SPELL_ATTR_EX2_AUTOREPEAT_FLAG): 0.5 s wind-up, then a shot each 1.8 s weapon speed until another
    cast; pressing it again while it runs fails (SPELL_FAILED_..., Spell::CheckCast)"""
    d = VDuel("priest", "warrior", d=20.0)
    try:
        evs = d.press(0, "shoot")
        evs += d.tick(5)
        again = d.press(0, "shoot") + d.tick(1)   # the request is handled at the next 50 ms world tick
        assert any(e.type == E["EV_CAST_FAIL"] and FAIL[e.extra] == "FAIL_STATE" for e in again)
        evs += again + d.tick(200)
        shots = damage(evs, 0, "shoot")
        assert 5 <= len(shots) <= 6, len(shots)   # 10.3 s: shots at 0.5 + 1.8 k s
        d.press(0, "shadow_word_pain")
        d.tick(24)                          # a shot already in flight (speed 20, 20 yd = 1 s) still lands
        evs = d.tick(80)
        assert not damage(evs, 0, "shoot"), "another cast stops the wand"
    finally:
        d.close()


def test_loss_of_control_stops_the_wand_at_once():
    """Unit::SetFeared / SetStunned call CastStop (Entities/Unit.cpp:1479-1484, 10134-10143): the wand ends when the
    fear lands; the trinket that breaks it in the same 50 ms world tick does not bring the wand back (the cast of
    the trinket would stop it too: Unit::SetCurrentCastedSpell). tests/test_engine.cpp holds the stun-only case."""
    d = VDuel("priest", "priest", d=6.0)
    try:
        d.press(1, "shoot")
        d.tick(20)
        assert d.snap().u[1].wand_spell == d.spell_index("shoot")
        a = [d.slot(0, "psychic_scream"), 0, 1, d.slot(1, "pvp_trinket_priest"), 0, 1]
        d.sim.env_tick(0, np.array(a, np.int32), True)
        evs = d.sim.env_events(0, 4096) + d.tick(2)
        fear = [e for e in evs if e.type == E["EV_AURA_APPLY"] and e.dst == 1 and e.src == 0]
        trinket = casts(evs, 1, "pvp_trinket_priest")
        assert fear and trinket and not d.snap().u[1].state & E["US_FEARED"]
        stop = [e for e in evs if e.type == E["EV_CAST_INTERRUPT"] and e.src == 1]
        assert d.snap().u[1].wand_spell == -1 and len(stop) == 1 and MAN.spells[stop[0].spell]["key"] == "shoot"
    finally:
        d.close()


def test_vampiric_embrace_heals_from_shadow_damage():
    """VE 15286 (UnitAuraProcHandler.cpp:1024-1037): 30 % of the shadow damage heals the priest (int(30 x dmg / 100))"""
    d = VDuel("priest", "warrior", d=20.0)
    try:
        d.press(0, "vampiric_embrace")
        d.tick(30)
        # the priest must be hurt for the heal to show in full: a few warrior swings first
        d.sim.env_place(0, 1, 3.0, 0.0, math.pi)
        d.tick(80)
        d.sim.env_place(0, 1, 20.0, 0.0, math.pi)
        hp0 = d.snap().u[0].hp
        evs = d.press(0, "mind_blast") + d.tick(40)
        hit = damage(evs, 0, "mind_blast")
        heals = [e.amount for e in evs if e.type == E["EV_HEAL"] and e.dst == 0 and e.src == 0]
        assert len(hit) == 1 and heals and heals[0] == int(30 * hit[0] / 100), (hit, heals, hp0)
    finally:
        d.close()


# ---- ABI 18: the added abilities -------------------------------------------------------------------------------------
# The warrior hits from the sheets (spec §2.5): AP 828 + 202 Battle Shout = 1030; Felstriker-class 2H 153-256 at 3.8 s
# with Two-Handed Weapon Specialization x 1.03 as TOTAL_PCT (Player::CalculateMinMaxDamage, StatSystem.cpp), rolled
# as urand(uint32(min), uint32(max)): white avg (445 + 551) / 2 = 498. Armor 4251 at level 60:
# x = 0.1 x 4251 / 550 = 0.77291, x / (1 + x) = 43.594 % (Unit::CalcArmorReducedDamage, Unit.cpp:2370-2394):
# 498 -> floor(280.9) = 280.

def wait_ready(d, unit, rage=0.0, limit=4000):
    """tick until the unit has the rage and no GCD (white hits feed rage at 3 yd)"""
    for _ in range(limit):
        u = d.snap().u[unit]
        if u.power >= rage and u.gcd_ms == 0:
            return
        d.tick()
    raise AssertionError(f"unit {unit} never reached {rage} rage")


def auras_of(d, unit):
    u = d.snap().u[unit]
    return {MAN.auras[u.auras[i].def_]["key"]: u.auras[i] for i in range(u.n_auras) if u.auras[i].def_ >= 0}


def casts(evs, unit, key):
    return [e for e in evs if e.type == E["EV_CAST_SUCCESS"] and e.src == unit and e.spell >= 0
            and MAN.spells[e.spell]["key"] == key]


def test_mana_burn_burns_mana_and_hits_for_half():
    """Mana Burn R5 10876 (Spell::EffectPowerBurn, SpellEffects.cpp:1807-1832): avg (746 + 788) / 2 = 767 mana burned,
    int(767 x 0.5) = 383, then the % done of CalculateSpellDamage: x 1.15 Shadowform = floor(440.45) = 440 (no spell
    power, no crit, not in the Darkness mask). Binary: no partial resist against the priest's 70 shadow resistance."""
    assert MAN.spells[MAN.spell_index("mana_burn")].get("binary", True)
    assert R.spells[MAN.spell_index("mana_burn")].flags2 & E["SF2_BINARY"]
    for seed in range(1, 5):
        d = VDuel("priest", "priest", d=20.0, seed=seed)
        try:
            evs = d.press(0, "mana_burn") + d.tick(80)
            burn = [e.amount for e in evs if e.type == E["EV_ENERGIZE"] and e.src == 0 and e.dst == 1]
            assert burn == [-767] and damage(evs, 0, "mana_burn") == [440], (burn, damage(evs, 0, "mana_burn"))
        finally:
            d.close()


def test_mana_burn_needs_a_mana_target():
    """a rage target: SPELL_FAILED_BAD_TARGETS (Spell::CheckCast, Spells/Spell.cpp:5534-5541); no cast bar, no mana"""
    d = VDuel("priest", "warrior", d=20.0)
    try:
        mana = d.snap().u[0].power
        evs = d.press(0, "mana_burn") + d.tick(2)
        fails = [FAIL[e.extra] for e in evs if e.type == E["EV_CAST_FAIL"] and e.src == 0]
        assert fails == ["FAIL_BAD_TARGET"] and d.snap().u[0].cast_spell < 0 and d.snap().u[0].power >= mana
        assert not d.sim.env_snapshot(0).u[0].cast_total_ms
    finally:
        d.close()


def test_shadow_focus_is_on_its_class_mask_only():
    """Shadow Focus 3/5 (15328, EffectItemType 0x68B8000): +6 % hit on SW:P, Psychic Scream, Mind Flay, Devouring Plague,
    Silence, VE, Touch of Weakness; not on Mind Blast (0x2000) or Mana Burn (0x10). Vanilla spell hit vs a level 60
    player: 96 % base (Unit::MagicSpellHitResult, 1 % floor): Mind Blast misses max(1, 4 - 1 gear) = 3 %, SW:P
    max(1, 4 - 1 - 6) = 1 %."""
    for key, want in (("mind_blast", 0.0), ("mana_burn", 0.0), ("shadow_word_pain", 6.0), ("mind_flay", 6.0),
                      ("silence", 6.0), ("devouring_plague", 6.0), ("vampiric_embrace", 6.0)):
        assert R.spells[MAN.spell_index(key)].hit_bonus == pytest.approx(want), key


def test_disarm_puts_the_warrior_on_his_fists():
    """Disarm 676 (Aura::HandleAuraModDisarm, SpellAuras.cpp:2492-2517): 10 s, BASE_ATTACK_TIME 2.0 s, fists 1-2:
    1030 / 14 x 2.0 = 147.14; x 1.03: lo floor(152.59) = 152, hi floor(153.62) = 153, avg uint32(152.5) = 152; the
    disarmer is in Defensive Stance (-10 % taken): floor(136.8) = 136; armor: floor(76.7) = 76. Before it: 498 x 0.9 =
    448, floor(252.7) = 252. Defensive Stance only, 20 rage."""
    d = VDuel("warrior", "warrior", d=3.0, debug=AVG)
    try:
        wait_ready(d, 0, 45.0)
        fail = d.press(0, "disarm") + d.tick(1)
        assert any(e.type == E["EV_CAST_FAIL"] and FAIL[e.extra] == "FAIL_STANCE" for e in fail)
        d.press(0, "defensive_stance")
        d.tick(1)
        assert MAN.stances[d.snap().u[0].stance] == "Defensive Stance"
        before = damage(d.tick(80), 1)
        assert before and set(before) == {252}, before
        wait_ready(d, 0, 20.0)
        rage = d.snap().u[0].power
        evs = d.press(0, "disarm") + d.tick(1)
        assert casts(evs, 0, "disarm") and d.snap().u[0].power == pytest.approx(rage - 20.0, abs=1.0)
        assert auras_of(d, 1)["disarm_debuff"].remaining_ms > 9800
        during = damage(d.tick(190), 1)
        assert during and set(during) == {76}, during
    finally:
        d.close()


def test_disarm_leaves_the_wand():
    """Disarm takes the main hand only (MOD_DISARM): a disarmed priest still shoots her wand"""
    d = VDuel("priest", "warrior", d=3.0)
    try:
        wait_ready(d, 1, 45.0)
        d.press(1, "defensive_stance")
        d.tick(1)
        wait_ready(d, 1, 20.0)
        evs = d.press(1, "disarm") + d.tick(1)
        assert casts(evs, 1, "disarm") and "disarm_debuff" in auras_of(d, 0)
        d.sim.env_place(0, 1, 20.0, 0.0, math.pi)
        shots = damage(d.press(0, "shoot") + d.tick(60), 0, "shoot")
        assert shots and all(x > 0 for x in shots)
    finally:
        d.close()


def test_thunder_clap_hit_crit_and_slow():
    """Thunder Clap R6 11581: 103 physical, DmgClass magic, so Unit::CalculateSpellDamage (Unit.cpp:1833-1872) takes
    SpellDamageBonusDone, which skips the item-bound Two-Handed Weapon Specialization (Unit.cpp:7157-7168), then the
    x 1.5 spell crit, then armor: hit floor(103 x 0.56406) = 58, crit floor(154 x 0.56406) = 86. The debuff: attack
    time x 1.1 (MOD_ATTACK_SPEED_PCT -10, ApplyAttackTimePercentMod): 3.8 s -> 4.18 s, 30 s. Battle Stance, 20 rage."""
    for debug, want in ((AVG, 58), (E["DBG_FORCE_HIT"] | E["DBG_FORCE_CRIT"] | E["DBG_ROLL_AVG"] | E["DBG_FORCE_NOPROC"], 86)):
        d = VDuel("warrior", "warrior", d=3.0, debug=debug)
        try:
            wait_ready(d, 0, 20.0)
            evs = d.press(0, "thunder_clap") + d.tick(1)
            assert damage(evs, 0, "thunder_clap") == [want], damage(evs, 0, "thunder_clap")
            tc = auras_of(d, 1)["thunder_clap_debuff"]
            assert tc.amount == pytest.approx(-10) and 29800 <= tc.remaining_ms <= 30000
            peak = 0
            for _ in range(200):
                d.tick()
                peak = max(peak, d.snap().u[1].swing_ms)
            assert 4180 - 50 < peak <= 4180, peak
        finally:
            d.close()


def test_demoralizing_shout_takes_146_attack_power():
    """Demoralizing Shout R5 11556: -146 AP (Booming Voice changes only the radius), 45 s: AP 1030 - 146 = 884:
    884 / 14 x 3.8 = 239.94; lo floor(392.94 x 1.03) = 404, hi floor(495.94 x 1.03) = 510, avg 457; armor:
    floor(257.8) = 257 (was 280)"""
    d = VDuel("warrior", "warrior", d=3.0, debug=AVG)
    try:
        wait_ready(d, 0, 10.0)
        evs = d.press(0, "demoralizing_shout") + d.tick(1)
        assert casts(evs, 0, "demoralizing_shout")
        demo = auras_of(d, 1)["demoralizing_shout_debuff"]
        assert demo.amount == pytest.approx(-146) and demo.remaining_ms > 44800
        hits = damage(d.tick(160), 1)
        assert hits and set(hits) == {257}, hits
    finally:
        d.close()


def test_retaliation_strikes_back_and_locks_recklessness():
    """Retaliation 20230 (15 s, 30 charges, proc 20240): each melee hit taken from the front is answered with a
    weapon strike: 498 -> 280 after armor, a charge spent per answer. It shares the 30 min category 132 with
    Recklessness (SpellCategory 132: both start it)."""
    d = VDuel("warrior", "warrior", d=3.0, debug=E["DBG_FORCE_HIT"] | E["DBG_FORCE_NOCRIT"] | E["DBG_ROLL_AVG"])
    try:
        wait_ready(d, 1)
        evs = d.press(1, "retaliation") + d.tick(1)
        assert casts(evs, 1, "retaliation")
        assert auras_of(d, 1)["retaliation_buff"].charges == 30
        reck = d.slot(1, "recklessness") - 1
        assert d.snap().u[1].cd_ms[reck] > 1_799_000
        evs = d.tick(200)
        strikes = damage(evs, 1, "retaliation_strike")
        taken = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.dst == 1 and not e.flags & 1
                 and (e.spell < 0 or MAN.spells[e.spell]["defense"] == "melee")]
        assert strikes and set(strikes) == {280} and len(strikes) == len(taken), (strikes, len(taken))
        assert auras_of(d, 1)["retaliation_buff"].charges == 30 - len(strikes)
    finally:
        d.close()


def test_battle_shout_is_an_aura_and_recasts():
    """Battle Shout R6 11551 (aura 99): BP 184 + (60 - 52) x 1 + 1 = 193, x 1.05 Improved Battle Shout 1/5 =
    int(202.65) = 202 AP; 2 min x 1.5 Booming Voice 5/5 = 180 s. The duel opens with it (the prebuff), and a recast
    for 10 rage refreshes it to 180 s."""
    d = VDuel("priest", "warrior", d=3.0)
    try:
        bs = auras_of(d, 1)["battle_shout_buff"]
        assert bs.amount == pytest.approx(202) and bs.remaining_ms > 179_000
        d.tick(600)                                       # 30 s of the duel
        assert auras_of(d, 1)["battle_shout_buff"].remaining_ms < 151_000
        wait_ready(d, 1, 10.0)
        rage = d.snap().u[1].power
        evs = d.press(1, "battle_shout") + d.tick(1)
        assert casts(evs, 1, "battle_shout") and d.snap().u[1].power <= rage - 10.0 + 6.0
        assert auras_of(d, 1)["battle_shout_buff"].remaining_ms > 179_800
    finally:
        d.close()


def test_blood_fury_is_a_quarter_of_the_total_attack_power():
    """Blood Fury 20572 (SpellEffects.cpp:764-773): uint32(25 x GetTotalAttackPowerValue / 100) = uint32(257.5) = 257
    with Battle Shout up"""
    d = VDuel("priest", "warrior", d=3.0)
    try:
        wait_ready(d, 1)
        evs = d.press(1, "blood_fury") + d.tick(1)
        assert casts(evs, 1, "blood_fury")
        assert auras_of(d, 1)["blood_fury_buff"].amount == pytest.approx(257)
    finally:
        d.close()


# ---- ABI 18: the replay, the viewer data and the trainer knob ---------------------------------------------------------

def test_manifest_names_the_stances_and_tags_twin_auras():
    """the viewer reads the stance names and the twin-aura tags from the header, not from a hard-coded list"""
    assert MAN.stances == ["Battle Stance", "Defensive Stance", "Berserker Stance", "Shadowform"]
    tags = {a["key"]: a.get("tag") for a in MAN.auras}
    assert (tags["mind_flay_dot"], tags["mind_flay_snare"]) == ("DoT", "snare")
    assert (tags["blood_fury_buff"], tags["blood_fury_debuff"]) == ("attack power", "healing taken")
    assert (tags["touch_of_weakness_buff"], tags["tow_debuff"]) == ("proc", "damage done")
    assert sum(t is not None for t in tags.values()) == 8   # only same-name visible auras of one class get a tag
    assert MAN.spells[MAN.spell_index("shoot")]["auto_repeat"] is True
    assert "auto_repeat" not in MAN.spells[MAN.spell_index("mind_blast")]
    ret = next(p for p in MAN.procs if p["key"] == "retaliation")
    assert MAN.spells[ret["spell"]]["key"] == "retaliation_strike"


def test_default_timing_and_the_trainer_globals_check():
    assert ruleset.default_timing("vanilla1121") == VANILLA
    assert ruleset.default_timing("wotlk335") == {}
    assert ruleset.check_trainer_globals(None) == {}
    assert ruleset.check_trainer_globals({"bot_period_ms": 200}) == {"bot_period_ms": 200}
    with pytest.raises(KeyError, match="armor_cap_pct"):
        ruleset.check_trainer_globals({"armor_cap_pct": 50})


def test_a_checkpoint_config_compiles_its_own_rules():
    """trainkit.ckpt.compile_rules_of: the checkpoint's ruleset and its globals override (config or Hydra copy)"""
    from trainkit.ckpt import compile_rules_of, globals_override_of
    cfg = {"ruleset": "vanilla1121", "globals_override": {"session_latency_ms": 120}}
    R2, man2, _ = compile_rules_of(cfg)
    assert R2.g.session_latency_ms == 120 and R2.g.rule_flags == R.g.rule_flags and man2.stances == MAN.stances
    assert globals_override_of({"hydra": {"sim": {"globals_override": {"input_delay_ms": 0}}}}) == {"input_delay_ms": 0}
    assert globals_override_of({}) == {}
    R3, _, _ = compile_rules_of({"ruleset": "vanilla1121"})
    assert R3.g.session_latency_ms == 60


def test_a_wand_records_as_one_running_cast():
    """the recorder header holds the stances, the server globals and the procs; a frame holds "w" (spell, target,
    ms to the next shot) while the wand runs; the replay flags count the wand once and never as idle or a failure"""
    from duelgym import recorder
    from duelgym.replay_flags import replay_flags
    shoot = MAN.classes[PRIEST]["slots"].index("shoot") + 1
    n = {"i": 0}

    def policy(obs, masks):   # after the 3 s countdown: walk 0.7 s into wand range, then one press of Shoot
        a = np.zeros((2, 3), np.int32)
        a[:, 2] = 1
        if 60 < n["i"] < 75:
            a[0, 1] = E["MV_FWD"]
        elif n["i"] == 90:
            a[0, 0] = shoot
        n["i"] += 1
        return a

    rec = recorder.record_duel(R, MAN, ("priest", "warrior"), bots=("none", "idle"), policy=policy, seed=3,
                               ruleset_name="vanilla1121", max_ticks=300, **VANILLA)
    h = rec["header"]
    assert h["stances"] == MAN.stances and h["globals"]["session_latency_ms"] == 60
    assert set(h["globals"]) == set(ruleset.TRAINER_GLOBALS) and any(p["key"] == "retaliation" for p in h["procs"])
    w = [f["w"][0] for f in rec["frames"] if "w" in f]
    assert len(w) > 150 and all(x[0] == MAN.spell_index("shoot") and x[1] == 1 and 0 <= x[2] <= 1800 for x in w)
    fl = replay_flags(rec)
    assert fl["A/cast/shoot"] == 1.0 and fl["A/fails_per_min"] == 0.0 and fl["A/interrupts_per_min"] == 0.0
    assert fl["A/idle_frac"] < 0.1


# ---- scripted bots ------------------------------------------------------------------------------------------------

def _bot_batch(frame_skip):
    from duelgym.batch import run_batch
    return run_batch(R, MAN, "warrior", "priest", None, None, n_envs=256, episodes=2, seed=11, threads=4,
                     tick_ms=50, frame_skip=frame_skip)


def test_scripted_duel_smoke_and_tick_free_bots():
    """the vanilla bots end every duel by a kill in a vanilla-like time, and their strength does not follow the
    decision rate (bot_period_ms 100 at 20 Hz and at 10 Hz)"""
    r20, r10 = _bot_batch(1), _bot_batch(2)
    for r in (r20, r10):
        assert r["end_reasons"]["kill"] == pytest.approx(1.0)
        assert 10.0 < r["duration"]["mean"] < 120.0
    assert r20["win_a"] == pytest.approx(r10["win_a"]) and r20["duration"]["mean"] == pytest.approx(r10["duration"]["mean"])


def test_shadow_priest_bot_uses_the_shadow_kit():
    d = VDuel("priest", "warrior", d=25.0, debug=0, bots=(E["BOT_PRIEST"], E["BOT_WARRIOR"]))
    try:
        evs = []
        for _ in range(1200):
            d.sim.env_tick(0, None, True)
            evs += d.sim.env_events(0, 4096)
            if d.snap().done:
                break
        cast = {MAN.spells[e.spell]["key"] for e in evs if e.type == E["EV_CAST_SUCCESS"] and e.src == 0 and e.spell >= 0}
        assert {"shadow_word_pain", "vampiric_embrace", "power_word_shield"} <= cast, cast
        wcast = {MAN.spells[e.spell]["key"] for e in evs if e.type == E["EV_CAST_SUCCESS"] and e.src == 1 and e.spell >= 0}
        assert "mortal_strike" in wcast, wcast
    finally:
        d.close()


def test_vanilla_digest_matches_the_tracked_reference():
    """the vanilla determinism fingerprint (tools/fingerprint.py --ruleset vanilla1121); re-save it on purpose only"""
    sys.path.insert(0, str(ROOT / "tools"))
    import fingerprint
    want = (ROOT / "data" / "rules" / "vanilla1121" / "fingerprint.txt").read_text(encoding="utf-8").strip()
    got, _ = fingerprint.digest(ruleset_name="vanilla1121", threads=3)
    assert got == want
