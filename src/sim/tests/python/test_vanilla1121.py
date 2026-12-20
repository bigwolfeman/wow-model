"""ABI 17: the vanilla 1.12.1 ruleset (data/rules/vanilla1121) on its real data: Undead Shadow Priest 18/0/33 vs Orc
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
    assert w.max_hp == pytest.approx(4469) and w.attack_power == pytest.approx(1030)
    assert w.melee_crit == pytest.approx(26.2, abs=0.01) and w.armor == pytest.approx(4251)
    assert w.weapon_skill == 305 and w.phys_dmg_mult == pytest.approx(1.03)
    assert p.max_hp == pytest.approx(3977) and p.max_power == pytest.approx(4861)
    assert p.spell_power == pytest.approx(262) and p.spell_power_school[5] == pytest.approx(53)
    assert p.spell_crit == pytest.approx(7.14, abs=0.01) and p.armor == pytest.approx(903)
    assert p.resist[5] == pytest.approx(70)   # Undead 10 + Shadow Protection 60
    assert p.spell_hit == pytest.approx(1) and p.spell_hit_school[5] == pytest.approx(6)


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
