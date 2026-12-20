"""Phase 2a (ABI 10): the Discipline Priest and the healing framework, on the real wotlk335 data.

Every expected number is computed here from AzerothCore's formulas (docs/research/priest.md §8-9) at the default
paperdoll (3351 spell power, 22393 mana, 15.76 % Holy crit, 23.42 % haste), with the engine's float32 arithmetic:
- heals: float(base + int32(SP * coef)) * healing done (Focused Power 1.04, arena 0.9, Unrelenting Assault 0.5), then
  the target's taken side, then a crit adds heal / 2;
- Power Word: Shield: int(2230 * 1.15) + int((0.8068 + 0.40) * SP * 1.15), + int(4 %), + int(-10 %) in an arena;
- damage: the existing pipeline (Searing Light 1.10, Focused Power 1.04 on magic damage, then resilience).
"Average" rolls use DBG_ROLL_AVG: base = (min + max) / 2. priest.md §8.5 averages the min and max results and keeps
the fractional spell-power part, so a few of its averages are 1 point above AzerothCore's truncation (noted inline).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kits import E, FAIL, HIT, MAN, R, Duel, core  # noqa: E402
from test_arena3v3 import Arena3  # noqa: E402

F = np.float32
SPW = 3351
PRIEST = MAN.class_index("priest")
AVG = HIT | E["DBG_ROLL_AVG"] | E["DBG_FORCE_NOPROC"]          # hit, no crit, average rolls, no procs
CRIT = E["DBG_FORCE_HIT"] | E["DBG_FORCE_CRIT"] | E["DBG_ROLL_AVG"]
EV = {k: v for k, v in E.items() if k.startswith("EV_")}


def heal_done(lo, hi, coef, mult):
    """the healer's side of a direct heal at the average roll (float32 like the engine)"""
    base = F(0.5) * F(lo + hi)
    bonus = np.floor(F(coef) * F(SPW))
    return int(np.floor((base + bonus) * F(mult)))


FP = F(1.04)                      # Focused Power
ARENA = F(1.04) * F(0.9)          # Focused Power x the arena's -10 % (74410)


def heals(evs, src=None, dst=None, spell=None):
    out = []
    for e in evs:
        if e.type != E["EV_HEAL"]:
            continue
        if src is not None and e.src != src or dst is not None and e.dst != dst:
            continue
        if spell is not None and (e.spell < 0 or MAN.spells[e.spell]["key"] != spell):
            continue
        out.append(e)
    return out


def team(debug=AVG, classes=("priest", "mage", "warrior", "rogue"), **kw):
    """priest (0) and an ally (1) at the west side, the enemies (2, 3) 20 yd east; nobody acts unless told."""
    a = Arena3(classes, debug=debug, **kw)
    a.place(0, 0.0, 0.0, 0.0)
    a.place(1, 5.0, 0.0, math.pi)
    a.place(2, 20.0, 0.0, math.pi)
    a.place(3, 20.0, 4.0, math.pi)
    return a


def snap_aura(a, unit, key):
    return a.auras(unit).get(key)


# ---- the class sheet --------------------------------------------------------------------------------------------
def test_the_blood_elf_priest_sheet_is_the_researched_paperdoll():
    st = MAN.classes[PRIEST]["stats"]
    k = R.classes[PRIEST]
    assert k.class_id == E["CLASS_PRIEST"] and PRIEST == 3   # appended: mage 0, warrior 1, rogue 2 keep their index
    assert st["max_hp"] == 28670 and st["max_power"] == 22393 and st["spell_power"] == 3351
    assert st["spell_crit"] == pytest.approx(11.76, abs=0.01) and st["spell_hit"] == pytest.approx(6.14, abs=0.01)
    assert st["spell_haste"] == pytest.approx(23.42, abs=0.01) and st["resilience"] == 1352
    assert st["armor"] == 5884 and st["dodge"] == pytest.approx(4.30, abs=0.01)
    # Spirit regen 0.003345 * sqrt(1254) * 681 = 80.67 mana/s, Meditation keeps half inside the five-second rule
    assert st["mp5_not_casting"] / 5 == pytest.approx(80.67, abs=0.01)
    assert st["mp5_casting"] / 5 == pytest.approx(40.33, abs=0.01)
    sp = {s["key"]: R.spells[i] for i, s in enumerate(MAN.spells) if s["class"] == "priest"}
    # Holy crit 15.76 % = 11.76 + Holy Specialization 4 (per spell); Shadow Word: Pain keeps 11.76
    assert sp["flash_heal"].crit_bonus == 4 and sp["shadow_word_pain"].crit_bonus == 0
    # mana costs, priest.md §8.1-8.4 (int(3863 * pct), then Mental Agility -7 % / Soul Warding -15 % added up)
    costs = {"power_word_shield": 692, "penance": 618, "flash_heal": 695, "renew": 610, "desperate_prayer": 754,
             "pain_suppression": 287, "power_infusion": 574, "inner_focus": 0, "smite": 579, "holy_fire": 424,
             "shadow_word_pain": 789, "arcane_torrent": 0}
    assert {k2: sp[k2].cost for k2 in costs} == costs
    # cooldowns: Soul Warding, Aspiration -20 %; Penance 12 s with Glyph of Penance -2 s flat and Aspiration -20 %:
    # AzerothCore's ApplySpellMod gives base * 0.8 - 2000 = 7600 ms (priest.md §8.6 says (12 - 2) * 0.8 = 8 s)
    assert sp["power_word_shield"].cooldown_ms == 0 and sp["penance"].cooldown_ms == 7600
    assert sp["pain_suppression"].cooldown_ms == 144000 and sp["power_infusion"].cooldown_ms == 96000
    assert sp["inner_focus"].cooldown_ms == 144000 and sp["holy_fire"].cooldown_ms == 10000
    assert sp["smite"].cast_ms == 2000 and sp["holy_fire"].cast_ms == 1500   # Divine Fury
    assert sp["pain_suppression"].gcd_ms == 1500 and sp["power_infusion"].gcd_ms == 0 and sp["inner_focus"].gcd_ms == 0
    assert sp["pain_suppression"].flags & E["SF_USABLE_STUNNED"]             # Glyph of Pain Suppression
    assert R.auras[MAN.aura_index("weakened_soul")].duration_ms == 13000   # Gladiator's 4-piece


def test_unrelenting_assault_is_a_healing_done_modifier_now():
    a = R.auras[MAN.aura_index("unrelenting_assault_debuff")]
    types = {a.effects[k].type: a.effects[k].value for k in range(a.n_effects)}
    assert types[E["AE_MOD_HEAL_DONE_PCT"]] == -50.0 and E["AE_MOD_HEAL_TAKEN_PCT"] not in types


# ---- Power Word: Shield -------------------------------------------------------------------------------------------
def pws_expected(arena):
    amount = int(F(2564.5)) + int(F(F(1.3878200054168701) * F(SPW)))   # int(2230 * 1.15) + int(1.2068 * 1.15 * SP)
    amount += int(F(amount) * F(4.0) / F(100.0))                          # Focused Power (largest positive only)
    if arena:
        amount += int(F(amount) * F(-10.0) / F(100.0))                    # Arena - Dampening 74410
    return amount


def test_power_word_shield_size_weakened_soul_and_no_weaker_overwrite():
    assert pws_expected(False) == 7502 and pws_expected(True) == 6752        # priest.md §8.5
    a = team()
    try:
        ev = a.act({0: ("power_word_shield", 0, 0, 1)})                      # on the mage ally
        sh = snap_aura(a, 1, "pws_aura")
        assert sh is not None and sh.amount == 6752 and sh.remaining_ms == 30000 - 50   # (one 50 ms tick after the cast)
        assert snap_aura(a, 1, "weakened_soul").remaining_ms == 13000 - 50
        a.tick(30)                                                            # past the GCD
        ev = a.act({0: ("power_word_shield", 0, 0, 1)})
        fails = [FAIL[e.extra] for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0]
        assert fails == ["FAIL_TARGET_STATE"]                                 # Weakened Soul blocks it (any caster)
        ev = a.act({0: ("power_word_shield", 0, 0, 0)})                       # on itself: fine
        assert snap_aura(a, 0, "pws_aura").amount == 6752
        obs, masks = a.sim.env_obs(0)
        names = a.sim.obs_names()
        slot = a.slot(0, "power_word_shield")
        ally_row = a.ts(0, 1)
        assert masks[0][ally_row][slot] == 0                                  # the mask knows Weakened Soul
    finally:
        a.close()
    # outside an arena: 7502 (the duel's auto self-cast puts it on the priest)
    d = Duel("priest", "mage", d=20.0, debug=AVG)
    try:
        f, ev = d.press(0, "power_word_shield")
        assert f is None
        s = d.sim.env_snapshot(0).u[0]
        amounts = {MAN.auras[s.auras[i].def_]["key"]: s.auras[i].amount for i in range(s.n_auras)}
        assert amounts["pws_aura"] == 7502
    finally:
        d.close()


def test_a_stronger_shield_is_not_overwritten_aura_bounced():
    a = team(arena_heal_done_pct=0.0)
    try:
        a.act({0: ("power_word_shield", 0, 0, 0)})
        assert snap_aura(a, 0, "pws_aura").amount == 7502
        a.tick(13000 // 50 + 2)                                               # Weakened Soul is gone, the shield is not
        assert snap_aura(a, 0, "weakened_soul") is None and snap_aura(a, 0, "pws_aura") is not None
        a.sim.close()
    finally:
        pass
    # the same check, with a dampened new shield that would be smaller: the old full one bounces it
    b = team(arena_heal_done_pct=0.0, dampening=1, damp_start_pct=0.0, damp_rate_pct=50.0, damp_step_s=10.0)
    try:
        b.act({0: ("power_word_shield", 0, 0, 0)})
        assert snap_aura(b, 0, "pws_aura").amount == 7502                     # cast at 0 s: no dampening yet
        b.tick(13500 // 50)                                                    # 13.5 s: 50 % dampening, Weakened Soul gone
        ev = b.act({0: ("power_word_shield", 0, 0, 0)})
        fails = [FAIL[e.extra] for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0]
        assert fails == ["FAIL_AURA_BOUNCED"] and snap_aura(b, 0, "pws_aura").amount == 7502
    finally:
        b.close()


# ---- direct heals ---------------------------------------------------------------------------------------------------
def test_flash_heal_amounts_cast_time_and_cost():
    fh = (1896, 2202, 0.8057)
    assert heal_done(*fh, FP) == 4937 and heal_done(*fh, ARENA) == 4444      # §8.5: 4938 (see the module doc) / 4444
    assert int(np.floor((F(1896) + np.floor(F(0.8057) * F(SPW))) * FP)) == 4778   # min (§8.5: 4779)
    assert int(np.floor((F(2202) + np.floor(F(0.8057) * F(SPW))) * FP)) == 5097   # max
    a = team()
    try:
        ev = a.act({0: ("flash_heal", 0, 0, 1)})
        start = [e for e in ev if e.type == E["EV_CAST_START"] and e.src == 0]
        assert start and start[0].amount == 1215                              # 1500 / 1.2342 (haste rating x Enlightenment)
        assert a.snap().u[0].gcd_ms == 1215 - 50
        p0 = a.snap().u[0].power
        evs = a.tick(1215 // 50 + 1)
        h = heals(evs, src=0, dst=1, spell="flash_heal")
        assert len(h) == 1 and h[0].amount == 4444 and h[0].outcome == E["OUT_HIT"]
        assert a.snap().u[0].power <= p0 - 695 + 60                           # paid 695 (plus a little regen)
    finally:
        a.close()


def test_desperate_prayer_and_the_crit_rule():
    dp = (3716, 4384, 0.8057)
    assert heal_done(*dp, FP) == 7018 and heal_done(*dp, ARENA) == 6317      # §8.5: 7019 (avg of min/max) / 6317
    a = team(debug=CRIT | E["DBG_FORCE_NOPROC"])
    try:
        a.snap()
        ev = a.act({0: ("desperate_prayer", 0, 0, None)})
        h = heals(ev, src=0, dst=0, spell="desperate_prayer")
        base = heal_done(*dp, ARENA)
        assert len(h) == 1 and h[0].outcome == E["OUT_CRIT"] and h[0].amount == base + base // 2   # crit: + heal / 2
    finally:
        a.close()


# ---- Renew: the snapshot and the per-tick modifiers ---------------------------------------------------------------
def rage_up(a, w, target, need=35.0):
    """the warrior swings at `target` until it has `need` rage (it starts a fight with none)"""
    a.act({w: (0, 0, 1, target)})
    for _ in range(400):
        if a.snap().u[w].power >= need:
            return
        a.tick(1)
    raise AssertionError("no rage")


def test_renew_ticks_and_mortal_strike():
    tick_amount = 280 + int(np.floor(F(0.376) * F(SPW)))                     # 1539, snapshotted at the cast
    assert int(np.floor(F(tick_amount) * FP)) == 1600 and int(np.floor(F(tick_amount) * ARENA)) == 1440
    a = team()
    try:
        a.act({0: ("renew", 0, 0, 1)})
        assert snap_aura(a, 1, "renew_aura").amount == 1539                   # the stored amount: SP part only
        evs = a.tick(15000 // 50 + 1)
        t = [e.amount for e in heals(evs, src=0, dst=1) if e.flags & 1]
        assert t == [1440] * 5                                                # every 3 s, Focused Power + arena per tick
    finally:
        a.close()
    # Mortal Strike on the target halves every tick (taken side, applied per tick)
    b = team(classes=("priest", "mage", "warrior", "rogue"))
    try:
        b.place(2, 3.0, 0.0, math.pi)                                         # the warrior next to the priest
        rage_up(b, 2, 0)
        b.act({2: ("mortal_strike", 0, 1, 0)})
        assert snap_aura(b, 0, "mortal_strike_debuff") is not None
        b.act({0: ("renew", 0, 0, 0)})                                        # Renew on itself
        evs = b.tick(3100 // 50)
        t = [e.amount for e in heals(evs, src=0, dst=0) if e.flags & 1]
        assert t and t[0] == int(np.floor(F(1440) * F(0.5)))                 # 720, the taken side per tick
        # a Flash Heal under Mortal Strike: half of 4444
        b.tick(20)
        b.act({0: ("flash_heal", 0, 0, 0)})
        evs = b.tick(1215 // 50 + 1)
        fh = heals(evs, src=0, dst=0, spell="flash_heal")
        assert fh and fh[0].amount == int(np.floor(F(4444) * F(0.5)))        # 2222
    finally:
        b.close()


# ---- Penance ----------------------------------------------------------------------------------------------------------
def test_penance_heal_channel_three_hasted_bolts_and_its_cooldown():
    bolt = heal_done(1484, 1676, 0.5362, FP)
    assert bolt == 3511 and heal_done(1484, 1676, 0.5362, ARENA) == 3159    # §8.5: 3511 / 3160 (rounded there)
    a = team()
    try:
        ev = a.act({0: ("penance", 0, 0, 1)})                                 # on the ally
        start = [e for e in ev if e.type == E["EV_CAST_START"] and e.src == 0]
        assert start and start[0].amount == 1620                              # int(2000 * UNIT_MOD_CAST_SPEED)
        times = []
        evs = ev + a.tick(1)
        for t in range(40):
            for e in heals(evs, src=0, dst=1, spell="penance_heal_bolt"):
                times.append((e.tick, e.amount))
            evs = a.tick(1)
        ticks = [t for t, _ in times]
        assert [amt for _, amt in times] == [3159] * 3
        assert ticks[1] - ticks[0] in (16, 17) and ticks[2] - ticks[0] in (32, 33)   # 0, 810, 1620 ms (50 ms ticks)
        assert a.snap().u[0].cd_ms[a.slot(0, "penance") - 1] > 0
        assert R.spells[MAN.spell_index("penance")].cooldown_ms == 7600
    finally:
        a.close()


def test_penance_on_an_enemy_needs_facing_and_30_yards_and_moving_cancels_it():
    a = team()
    try:
        a.place(2, 35.0, 0.0, math.pi)
        ev = a.act({0: ("penance", 0, 0, 2)})                                 # 35 yd at a foe: out of range (30 + 3)
        assert [FAIL[e.extra] for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0] == ["FAIL_RANGE"]
        a.place(1, 35.0, 3.0, math.pi)
        ev = a.act({0: ("penance", 0, 0, 1)})                                 # 35 yd at a friend: fine (40)
        assert not [e for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0]
        a.act({0: (0, E["MV_FWD"], 0, None)})                                 # moving cancels the channel
        assert a.snap().u[0].cast_spell < 0
    finally:
        a.close()
    b = team(debug=AVG)
    try:
        b.place(2, 10.0, 0.0, math.pi)
        b.place(0, 0.0, 0.0, math.pi)                                          # facing away from the foe
        ev = b.act({0: ("penance", 0, 0, 2)})
        assert [FAIL[e.extra] for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0] == ["FAIL_FACING"]
        ev = b.act({0: ("penance", 0, 1, 2)})                                  # turn to it: the damage channel
        evs = ev + b.tick(40)
        dmg = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.dst == 2 and e.amount > 0]
        assert len(dmg) == 3
        wres = MAN.classes[2 - 1]["stats"]["resilience"] if False else MAN.classes[MAN.class_index("warrior")]["stats"]["resilience"]
        raw = int(np.floor((F(375) + np.floor(F(0.1905) * F(SPW))) * (F(1.1) * F(1.04))))
        assert raw == 1158                                                     # before resilience (priest.md: 1159)
        p = min(F(wres) / F(94.2712) * F(2.0), F(100.0))
        assert dmg[0].amount == raw - int(np.floor(F(raw) * p / F(100.0)))
    finally:
        b.close()


def test_penance_pushback_is_shortened_by_healing_focus():
    a = team(classes=("priest", "warrior", "mage", "rogue"))
    try:
        a.place(2, 15.0, 0.0, math.pi)
        a.act({0: ("penance", 0, 0, 1)})
        ev = a.act({2: ("fire_blast", 0, 1, 0)})
        pb = [e for e in ev if e.type == E["EV_PUSHBACK"] and e.dst == 0]
        assert pb and pb[0].amount == -122                                     # 405 - int(405 * 0.7) (DelayedChannel)
    finally:
        a.close()


# ---- Divine Aegis -------------------------------------------------------------------------------------------------------
def test_divine_aegis_is_30_percent_of_a_crit_heal_stacks_and_caps():
    a = team(debug=CRIT)
    try:
        aegis = 0
        for _ in range(12):
            a.tick(40)
            for u in (0,):
                a.snap()
            ev = a.act({0: ("flash_heal", 0, 0, 1)})
            evs = ev + a.tick(1215 // 50 + 1)
            h = heals(evs, src=0, dst=1, spell="flash_heal")
            assert len(h) == 1 and h[0].outcome == E["OUT_CRIT"]
            aegis = min(10000, aegis + int(F(h[0].amount) * F(30.0) / F(100.0)))
            da = snap_aura(a, 1, "divine_aegis_aura")
            assert da is not None and da.amount == aegis and 12000 - 1300 <= da.remaining_ms <= 12000
        assert aegis == 10000                                                  # capped at 125 * level
    finally:
        a.close()
    # the first crit Flash Heal in an arena: 4444 + 2222 = 6666 -> 1999 (priest.md: 2000 from 4444 * 1.5 * 0.3)
    assert int(F(4444 + 4444 // 2) * F(30.0) / F(100.0)) == 1999


# ---- damage spells --------------------------------------------------------------------------------------------------
def _after_resilience(raw, res):
    p = min(F(res) / F(94.2712) * F(2.0), F(100.0))
    return raw - int(np.floor(F(raw) * p / F(100.0)))


def test_smite_holy_fire_and_the_glyph_of_smite():
    mult = F(1.1) * F(1.04)
    smite = int(np.floor((F(756) + np.floor(F(0.714) * F(SPW))) * mult))
    hf = int(np.floor((F(1020) + np.floor(F(0.571) * F(SPW))) * mult))
    assert smite == 3601 and hf == 3355                                         # §8.5: 3602 (avg of min/max) / 3355
    glyph = int(np.floor((F(756) + np.floor(F(0.714) * F(SPW))) * (mult * F(1.2))))
    assert glyph == 4321                                                         # §8.5: 4322
    res = MAN.classes[MAN.class_index("warrior")]["stats"]["resilience"]
    a = team()
    try:
        a.place(2, 20.0, 0.0, math.pi)
        a.act({0: ("smite", 0, 1, 2)})
        evs = a.tick(1620 // 50 + 1)
        d = [e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.dst == 2]
        assert d == [_after_resilience(smite, res)]
        a.tick(30)
        a.act({0: ("holy_fire", 0, 1, 2)})
        evs = a.tick(1215 // 50 + 1)
        d = [e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.dst == 2 and not e.flags & 1]
        assert d == [_after_resilience(hf, res)]
        evs = a.tick(30)
        a.act({0: ("smite", 0, 1, 2)})
        evs = a.tick(1620 // 50 + 1)
        d = [e.amount for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.dst == 2 and not e.flags & 1]
        assert d == [_after_resilience(glyph, res)]                             # +20 % on its own Holy Fire
        dot = [e.amount for e in a.tick(160) if e.type == E["EV_DAMAGE"] and e.src == 0 and e.flags & 1]
        tick = int(np.floor(F((F(350) + F(0.3703) * F(SPW)) * mult) / F(7)))
        assert tick == 259 and dot and set(dot) == {_after_resilience(tick, res)}
    finally:
        a.close()


def test_shadow_word_pain_tick():
    tick = int(np.floor(F((F(1380) + F(1.0998) * F(SPW)) * F(1.04)) / F(6)))
    assert tick == 878
    res = MAN.classes[MAN.class_index("warrior")]["stats"]["resilience"]
    a = team()
    try:
        a.act({0: ("shadow_word_pain", 0, 1, 2)})
        dot = [e.amount for e in a.tick(18100 // 50) if e.type == E["EV_DAMAGE"] and e.src == 0 and e.flags & 1]
        assert dot == [_after_resilience(878, res)] * 6
    finally:
        a.close()


# ---- Rapture ---------------------------------------------------------------------------------------------------------------
def test_rapture_pays_559_mana_with_a_12_second_cooldown_and_a_half_second_window():
    assert int(F(22393) * F(2.5) / F(100.0)) == 559
    a = team(debug=HIT | E["DBG_ROLL_MAX"], classes=("priest", "priest", "mage", "rogue"), arena_heal_done_pct=0.0)
    try:
        a.place(1, 1.0, 1.0, 0.0)
        a.place(2, 4.0, 0.5, math.pi)                                            # the mage within Arcane Explosion's 10 yd
        a.act({0: ("power_word_shield", 0, 0, 0)})
        a.tick(26)
        a.act({0: ("power_word_shield", 0, 0, 1)})                               # both shields by priest 0
        pays = []
        for _ in range(40):
            a.tick(27)
            ev = a.act({2: ("arcane_explosion", 0, 1, None)})
            pays += [e for e in ev if e.type == E["EV_ENERGIZE"] and e.src == 0 and e.flags & 4]
            if snap_aura(a, 0, "pws_aura") is None and snap_aura(a, 1, "pws_aura") is None:
                break
        assert snap_aura(a, 0, "pws_aura") is None and snap_aura(a, 1, "pws_aura") is None
        # the same Arcane Explosion broke both: the second inside the 500 ms window pays again; each pays the priest
        # 559 and the shielded priest 2 % of its mana (447)
        assert sorted(e.amount for e in pays if e.dst == 0) == [447, 559, 559]
        assert [e.amount for e in pays if e.dst == 1] == [447]
        assert len({e.tick for e in pays}) == 1
    finally:
        a.close()
    # one shield broken, a second one 0.5-12 s later: the 12 s cooldown holds the second payout back
    b = team(debug=HIT | E["DBG_ROLL_MAX"] | E["DBG_FORCE_CRIT"], classes=("priest", "priest", "mage", "rogue"),
             arena_heal_done_pct=0.0)
    try:
        b.place(1, 0.0, 15.0, 0.0)                                               # out of Arcane Explosion's reach
        b.place(2, 4.0, 0.5, math.pi)
        b.act({0: ("power_word_shield", 0, 0, 0)})
        b.tick(26)
        b.act({0: ("power_word_shield", 0, 0, 1)})
        first = []
        for _ in range(40):
            b.tick(27)
            ev = b.act({2: ("arcane_explosion", 0, 1, None)})
            first += [e for e in ev if e.type == E["EV_ENERGIZE"] and e.src == 0 and e.flags & 4]
            if snap_aura(b, 0, "pws_aura") is None:
                break
        assert snap_aura(b, 0, "pws_aura") is None and snap_aura(b, 1, "pws_aura") is not None
        assert sorted(e.amount for e in first) == [447, 559]
        t_first = first[0].tick
        broke, later = None, []
        for _ in range(12):
            ev = b.act({2: ("frostbolt", 0, 1, 1)})
            ev += b.tick(3000 // 50)
            later += [e for e in ev if e.type == E["EV_ENERGIZE"] and e.src == 0 and e.flags & 4]
            if snap_aura(b, 1, "pws_aura") is None:
                broke = b.snap().tick
                break
        assert broke is not None and 10 < broke - t_first < 12000 // 50
        assert later == []
    finally:
        b.close()


# ---- Borrowed Time, Inner Focus, Power Infusion: casts, costs and the GCD ---------------------------------------------
def test_borrowed_time_hastes_the_next_spell_and_penance_without_being_spent():
    a = team(debug=AVG & ~E["DBG_FORCE_NOPROC"] | E["DBG_FORCE_PROC"])
    try:
        a.act({0: ("power_word_shield", 0, 0, 1)})
        assert snap_aura(a, 0, "borrowed_time_buff") is not None
        a.tick(26)
        ev = a.act({0: ("penance", 0, 0, 0)})                                   # hasted, not spent
        start = [e for e in ev if e.type == E["EV_CAST_START"] and e.src == 0]
        assert start[0].amount == 1296 and snap_aura(a, 0, "borrowed_time_buff") is not None
        a.tick(1296 // 50 + 2)
        ev = a.act({0: ("flash_heal", 0, 0, 1)})
        start = [e for e in ev if e.type == E["EV_CAST_START"] and e.src == 0]
        assert start[0].amount == 972 and a.snap().u[0].gcd_ms == 1000 - 50      # 1215 / 1.25; GCD clamped to 1 s
        a.tick(972 // 50 + 1)
        assert snap_aura(a, 0, "borrowed_time_buff") is None                    # spent at the cast
    finally:
        a.close()


def test_inner_focus_makes_the_next_spell_free_and_starts_its_cooldown_then():
    a = team()
    try:
        a.act({0: ("inner_focus", 0, 0, None)})
        assert snap_aura(a, 0, "inner_focus_buff") is not None
        assert a.snap().u[0].cd_ms[a.slot(0, "inner_focus") - 1] == 0          # ATTR0_COOLDOWN_ON_EVENT
        ev = a.act({0: ("inner_focus", 0, 0, None)})
        assert [FAIL[e.extra] for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0] == ["FAIL_STATE"]
        p0 = a.snap().u[0].power
        a.act({0: ("power_word_shield", 0, 0, 1)})
        assert a.snap().u[0].power >= p0                                        # free
        assert snap_aura(a, 0, "inner_focus_buff") is None
        assert a.snap().u[0].cd_ms[a.slot(0, "inner_focus") - 1] == 144000 - 50   # started when it was spent
    finally:
        a.close()


def test_power_infusion_on_the_mage_hastes_and_cheapens_its_casts():
    a = team()
    try:
        a.act({0: ("power_infusion", 0, 0, 1)})
        assert snap_aura(a, 1, "power_infusion_aura") is not None
        ev = a.act({1: ("frostbolt", 0, 1, 2)})
        start = [e for e in ev if e.type == E["EV_CAST_START"] and e.src == 1]
        fb = R.spells[MAN.spell_index("frostbolt")]
        haste = MAN.classes[MAN.class_index("mage")]["stats"]["spell_haste"]
        assert start[0].amount == int(F(fb.cast_ms) / (F(1) + F(haste) / F(100)) * (F(1) / F(1.2)))
        # and a priest under its own Power Infusion: Flash Heal costs int(695 * 0.8) = 556, GCD and cast 1012 ms
    finally:
        a.close()
    b = team()
    try:
        b.act({0: ("power_infusion", 0, 0, 0)})
        p0 = b.snap().u[0].power
        ev = b.act({0: ("flash_heal", 0, 0, 1)})
        start = [e for e in ev if e.type == E["EV_CAST_START"] and e.src == 0]
        assert start[0].amount == 1012 and b.snap().u[0].gcd_ms == 1012 - 50
        b.tick(1012 // 50 + 1)
        assert p0 - b.snap().u[0].power == pytest.approx(556, abs=60)          # minus the regen meanwhile
    finally:
        b.close()


def test_pain_suppression_cuts_damage_and_is_usable_while_stunned():
    a = team()
    try:
        a.place(3, 3.0, 0.0, math.pi)
        a.act({3: ("stealth", 0, 0, None)})
        a.act({3: ("cheap_shot", 0, 1, 0)})
        assert a.snap().u[0].state & E["US_STUNNED"]
        ev = a.act({0: ("pain_suppression", 0, 0, 0)})                          # Glyph of Pain Suppression
        assert not [e for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0]
        assert snap_aura(a, 0, "pain_suppression_aura") is not None
    finally:
        a.close()


def test_arcane_torrent_restores_6_percent_mana_and_silences():
    a = team()
    try:
        a.place(2, 5.0, 0.0, math.pi)
        ev = a.act({0: ("arcane_torrent", 0, 0, None)})
        en = [e for e in ev if e.type == E["EV_ENERGIZE"] and e.src == 0]
        assert en and en[0].amount == int(F(22393) * F(6) / F(100))            # 1343
        assert snap_aura(a, 2, "arcane_torrent_silence") is not None
    finally:
        a.close()


# ---- procs: Grace, Inspiration, Renewed Hope, Focused Will --------------------------------------------------------
def test_grace_stacks_on_one_target_and_raises_only_this_priests_heals():
    a = team(debug=AVG & ~E["DBG_FORCE_NOPROC"] | E["DBG_FORCE_PROC"])
    try:
        amounts = []
        for _ in range(4):
            a.tick(30)
            a.act({0: ("flash_heal", 0, 0, 1)})
            evs = a.tick(1215 // 50 + 1)
            amounts.append(heals(evs, src=0, dst=1, spell="flash_heal")[0].amount)
        g = snap_aura(a, 1, "grace_buff")
        assert g is not None and g.stacks == 3
        # 4444, then x1.03, x1.06, x1.09 on the taken side
        exp = [4444] + [int(np.floor(F(4444) * F(1.0 + 0.03 * k))) for k in (1, 2, 3)]
        assert amounts == exp
        a.tick(30)
        a.act({0: ("flash_heal", 0, 0, 0)})                                      # healing itself moves Grace
        a.tick(1215 // 50 + 1)
        assert snap_aura(a, 1, "grace_buff") is None and snap_aura(a, 0, "grace_buff") is not None
    finally:
        a.close()


def test_inspiration_renewed_hope_and_focused_will():
    a = team(debug=CRIT | E["DBG_FORCE_PROC"], classes=("priest", "warrior", "mage", "rogue"))
    try:
        a.act({0: ("power_word_shield", 0, 0, 1)})                               # Renewed Hope on the team
        assert snap_aura(a, 0, "renewed_hope_buff") is not None and snap_aura(a, 1, "renewed_hope_buff") is not None
        assert snap_aura(a, 2, "renewed_hope_buff") is None
        a.tick(26)
        a.act({0: ("flash_heal", 0, 0, 1)})
        a.tick(1215 // 50 + 1)
        assert snap_aura(a, 1, "inspiration_buff") is not None                    # a crit heal on the warrior
        assert snap_aura(a, 1, "divine_aegis_aura") is not None
        a.act({2: ("fire_blast", 0, 1, 0)})                                        # a crit that gets through
        fw = snap_aura(a, 0, "focused_will_buff")
        assert fw is not None and fw.stacks == 1
    finally:
        a.close()


# ---- targeting, the preparation and the gate -------------------------------------------------------------------------
def test_helpful_spells_in_the_preparation_and_the_gate_purge():
    a = team(countdown_ms=5000)
    try:
        ev = a.act({0: ("penance", 0, 0, 1)})                                     # Penance on a friend: a heal, allowed
        assert not [e for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0]
        assert a.snap().u[0].state & E["US_IN_COMBAT"] == 0                       # no combat from a heal
        a.tick(25)
        ev = a.act({0: ("smite", 0, 1, 2)})
        assert [FAIL[e.extra] for e in ev if e.type == E["EV_CAST_FAIL"] and e.src == 0] == ["FAIL_COUNTDOWN"]
        a.act({0: ("power_word_shield", 0, 0, 0)})
        a.tick(25)
        a.act({0: ("renew", 0, 0, 1)})
        a.act({0: ("inner_focus", 0, 0, None)})                                    # tick 53 of the 100
        assert snap_aura(a, 0, "pws_aura") and snap_aura(a, 1, "renew_aura") and snap_aura(a, 0, "weakened_soul")
        mana_before = a.snap().u[0].power
        assert mana_before < 22393
        a.tick(5000 // 50)                                                          # the gates open
        assert snap_aura(a, 0, "pws_aura") is None and snap_aura(a, 1, "renew_aura") is None   # positive, <= 30 s
        assert snap_aura(a, 0, "weakened_soul") is not None                         # a debuff stays
        assert snap_aura(a, 0, "inner_focus_buff") is not None                      # permanent until used: stays
        assert a.snap().u[0].power == 22393                                          # ResetAllPowers
    finally:
        a.close()


def test_masks_take_friendly_spells_on_friends_and_penance_on_both():
    a = team()
    try:
        obs, masks = a.sim.env_obs(0)
        m = masks[0]
        for key in ("flash_heal", "renew", "power_word_shield", "pain_suppression", "power_infusion"):
            s = a.slot(0, key)
            assert m[3][s] == 1 and m[a.ts(0, 1)][s] == 1 and m[a.ts(0, 2)][s] == 0, key
        s = a.slot(0, "penance")
        assert m[3][s] == 1 and m[a.ts(0, 1)][s] == 1 and m[a.ts(0, 2)][s] == 1
        s = a.slot(0, "smite")
        assert m[3][s] == 0 and m[a.ts(0, 2)][s] == 1
    finally:
        a.close()


def test_the_healer_features_of_the_unit_blocks():
    a = team()
    try:
        names = a.sim.obs_names()
        for blk in ("self", "ally0", "enemy0"):
            for f in ("absorb", "absorb_mine", "hot_mine", "magic_debuffs", "magic_buffs", "heal_taken", "heal_done"):
                assert f"{blk}.{f}" in names
        a.act({0: ("power_word_shield", 0, 0, 1)})
        a.tick(26)
        a.act({0: ("renew", 0, 0, 1)})
        obs, _ = a.sim.env_obs(0)
        i = names.index
        mhp = a.snap().u[1].max_hp
        # the priest's frame: ally0 is the mage
        assert obs[0][i("ally0.absorb")] == pytest.approx(6752 / mhp, rel=1e-5)
        assert obs[0][i("ally0.absorb_mine")] == pytest.approx(6752 / mhp, rel=1e-5)
        assert obs[0][i("ally0.hot_mine")] == pytest.approx(15000 / 15000, abs=0.01)
        assert obs[0][i("ally0.magic_buffs")] == pytest.approx(2 / 4)          # Power Word: Shield, Renew
        assert obs[0][i("ally0.heal_taken")] == 1.0 and obs[0][i("self.heal_done")] == pytest.approx(1.04)
        # the mage sees the shield on itself, not as its own
        assert obs[1][i("self.absorb")] == pytest.approx(6752 / mhp, rel=1e-5) and obs[1][i("self.absorb_mine")] == 0
    finally:
        a.close()


def test_the_random_bot_plays_the_priest_through_the_masks_in_2v2_and_3v3():
    for classes in (("priest", "mage", "warrior", "rogue"), ("rogue", "mage", "priest", "rogue", "mage", "priest")):
        U = len(classes)
        sim = core.DuelCore(R, num_envs=8, mode=E["MODE_ARENA"], team_size=U // 2, arena_radius=40.0,
                            arena_start_dist=66.0, arena_pillars=4, countdown_ms=5000)
        try:
            sim.set_matchups(np.array([[MAN.class_index(c) for c in classes]] * 8, np.int32))
            sim.set_bots(np.full((8, U), E["BOT_PRIEST"], np.int32))
            sim.reset(3)
            heal = 0.0
            for _ in range(800):
                obs, masks, rew, done, *_ , st = sim.step(None)
                assert np.isfinite(obs).all()
                if done.any():
                    heal += float(st["heal_done"][done.astype(bool)].sum())
            assert heal >= 0.0
        finally:
            sim.close()


def test_penance_bolts_proc_divine_aegis_although_triggered():
    """ATTR3_NOT_A_PROC: the triggered Penance bolts raise heal events every heal proc sees (Divine Aegis has no
    TRIGGERED_CAN_PROC); each critical bolt adds 30 % of itself to the Aegis"""
    a = team(debug=CRIT)
    try:
        ev = a.act({0: ("penance", 0, 0, 1)})
        evs = ev + a.tick(1700 // 50)
        bolts = heals(evs, src=0, dst=1, spell="penance_heal_bolt")
        assert len(bolts) == 3 and all(b.outcome == E["OUT_CRIT"] for b in bolts)
        aegis = 0
        for b in bolts:
            aegis = min(10000, aegis + int(F(b.amount) * F(30.0) / F(100.0)))
        assert snap_aura(a, 1, "divine_aegis_aura").amount == aegis
        assert snap_aura(a, 1, "inspiration_buff") is not None
    finally:
        a.close()


def _crit_rate(with_inner_focus, n=600, seed=7):
    E_ = E
    sim = core.DuelCore(R, num_envs=n, mode=E_["MODE_ARENA"], team_size=2, countdown_ms=0, arena_radius=40.0,
                        arena_start_dist=40.0, flag_out_radius=0.0, orb_spawn_ms=0, record_events=1)
    try:
        cls = [MAN.class_index(c) for c in ("priest", "mage", "warrior", "rogue")]
        sim.set_matchups(np.array([cls] * n, np.int32))
        sim.set_bots(np.zeros((n, 4), np.int32))
        sim.reset(seed)
        slots = MAN.classes[PRIEST]["slots"]
        act = np.zeros((n, 4, 4), np.int32)
        act[:, :, 3] = 3                                          # everyone selects itself
        for e in range(n):
            sim.env_events(e)
        if with_inner_focus:
            act[:, 0, 0] = slots.index("inner_focus") + 1
            sim.step(act)
        act[:, 0, 0] = slots.index("flash_heal") + 1
        sim.step(act)
        act[:, 0, 0] = 0
        for _ in range(15):                                        # 1.5 s: the 1215 ms cast lands
            sim.step(act)
        crits = casts = 0
        for e in range(n):
            for ev in sim.env_events(e, 4096):
                if ev.type == E_["EV_HEAL"] and ev.src == 0 and ev.spell >= 0 and MAN.spells[ev.spell]["key"] == "flash_heal":
                    casts += 1
                    crits += ev.outcome == E_["OUT_CRIT"]
        assert casts == n
        return crits / casts
    finally:
        sim.close()


def test_inner_focus_adds_25_percent_crit_to_the_heal_that_spends_it():
    base, focused = _crit_rate(False), _crit_rate(True)
    assert abs(base - 0.1576) < 0.05                               # 11.76 + Holy Specialization 4
    assert abs(focused - 0.4076) < 0.065                            # + Inner Focus 25


def test_healing_focus_makes_a_flash_heal_pushback_150_ms_and_a_shield_prevents_it():
    a = team(classes=("priest", "warrior", "mage", "rogue"))
    try:
        a.place(2, 15.0, 0.0, math.pi)
        a.act({0: ("flash_heal", 0, 0, 1)})
        ev = a.act({2: ("fire_blast", 0, 1, 0)})
        pb = [e for e in ev if e.type == E["EV_PUSHBACK"] and e.dst == 0]
        assert pb and pb[0].amount == 150                                    # 500 + int(500 * -0.7) (Spell::Delayed)
        a.tick(60)
        a.act({0: ("power_word_shield", 0, 0, 0)})                           # a hit fully absorbed: no pushback
        a.tick(26)
        a.act({0: ("flash_heal", 0, 0, 1)})
        a.tick(170)                                                            # (Fire Blast's 8 s cooldown)
        a.act({0: ("flash_heal", 0, 0, 1)})
        ev = a.act({2: ("fire_blast", 0, 1, 0)})
        assert not [e for e in ev if e.type == E["EV_PUSHBACK"] and e.dst == 0]
        assert [e for e in ev if e.type == E["EV_ABSORB"] and e.dst == 0]
    finally:
        a.close()


# ---- ABI 15: the healer buff (2026-10-13: healers died too fast; not a 3.3.5a rule) -------------------------
BUFF = ARENA * F(1.1)             # Focused Power x the arena's -10 % x the buff's +10 %, in heal_done_total's order


def test_the_healer_buff_adds_10_percent_to_heals_hots_and_shields_in_an_arena_only(monkeypatch):
    """healer_heal_done_pct 10 (train_arena --healer-heal 10): the priest's Flash Heal, Renew ticks and Power Word: Shield
    are 10 % larger in an arena, on top of Focused Power and the arena's -10 %; a duel has no arena rules, so no buff."""
    fh = (1896, 2202, 0.8057)
    tick_amount = 280 + int(np.floor(F(0.376) * F(SPW)))
    pws = pws_expected(True)
    pws_buff = pws + int(F(pws) * F(10.0) / F(100.0))                     # the script's int step, after the arena's
    assert (heal_done(*fh, BUFF), int(np.floor(F(tick_amount) * BUFF)), pws_buff) == (4888, 1584, 7427)
    a = team(healer_heal_done_pct=10.0)
    try:
        a.act({0: ("power_word_shield", 0, 0, 1)})
        assert snap_aura(a, 1, "pws_aura").amount == pws_buff                 # 6752 without the buff
        a.tick(30)
        a.act({0: ("flash_heal", 0, 0, 1)})
        h = heals(a.tick(1215 // 50 + 1), src=0, dst=1, spell="flash_heal")
        assert len(h) == 1 and h[0].amount == 4888                            # 4444 without
        a.tick(30)
        a.act({0: ("renew", 0, 0, 1)})
        t = [e.amount for e in heals(a.tick(15000 // 50 + 1), src=0, dst=1) if e.flags & 1]
        assert t == [1584] * 5                                                # 1440 without
    finally:
        a.close()
    real = core.DuelCore
    monkeypatch.setattr(core, "DuelCore", lambda *args, **kw: real(*args, **{**kw, "healer_heal_done_pct": 10.0}))
    d = Duel("priest", "mage", d=20.0, debug=AVG)
    try:
        assert d.sim.cfg.healer_heal_done_pct == 10.0
        f, ev = d.press(0, "power_word_shield")
        assert f is None
        s = d.sim.env_snapshot(0).u[0]
        amounts = {MAN.auras[s.auras[i].def_]["key"]: s.auras[i].amount for i in range(s.n_auras)}
        assert amounts["pws_aura"] == 7502                                     # as without the buff
    finally:
        d.close()
