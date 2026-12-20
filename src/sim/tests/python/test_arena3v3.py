"""ABI 9: the arena for 3v3 and healers, on the real wotlk335 data.

- 2v2 and 3v3 share one observation layout; ally and enemy blocks have presence flags.
- Target slots are the acting unit's own frame (enemies 0-2, itself, allies 0-1, by class, then the gate formation):
  permuting the env slots or swapping the teams gives every unit the same observation and masks.
- Hostile spells only on enemy slots, spells without a target on every slot; the auto attack and the pets follow the
  victim (the last enemy targeted), not a selected friend.
- Healing in an arena: the 3.3.5a "Arena - Dampening" (74410, -10 % healing done; heal-like shields only) and the
  growing dampening (healing taken and every new shield), with exact numbers.
- Scripted 3v3 bot teams, the random bot through the masks, 3v3 replays.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kits import E, HIT, MAN, R, core  # noqa: E402

f32 = np.float32
DET = HIT | E["DBG_ROLL_AVG"] | E["DBG_FORCE_NOPROC"]     # hit, no crit, average rolls, no procs: no randomness


class Arena3:
    """One arena env (2v2 or 3v3 by the number of classes), units placed by the test."""

    def __init__(self, classes, debug=HIT, seed=1, **kw):
        self.cls = [MAN.class_index(c) for c in classes]
        self.U = len(classes)
        args = dict(num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0, orb_spawn_ms=0,
                    mode=E["MODE_ARENA"], team_size=self.U // 2, arena_radius=40.0)
        args.update(kw)
        self.sim = core.DuelCore(R, **args)
        self.sim.set_matchups(np.array([self.cls], np.int32))
        self.sim.set_bots(np.zeros((1, self.U), np.int32))
        self.sim.env_reset(0, seed)
        self.sim.env_set_debug(0, debug)
        self.sim.env_events(0)

    def place(self, i, x, y, facing):
        self.sim.env_place(0, i, x, y, facing)

    def slot(self, unit, key):
        slots = MAN.classes[self.cls[unit]]["slots"]
        k = next(s for s in slots if s == key or s.endswith(":" + key))
        return slots.index(k) + 1

    def ts(self, unit, env_slot):
        return list(self.snap().u[unit].tslot).index(env_slot)

    def act(self, acts: dict):
        """acts: {unit: (ability key or 0, move, face, target env slot or None = keep)}; returns the events."""
        s = self.snap()
        a = np.zeros((self.U, 4), np.int32)
        for u in range(self.U):
            a[u, 3] = list(s.u[u].tslot).index(s.u[u].target)
        for u, (ab, mv, fc, tg) in acts.items():
            a[u, :3] = [self.slot(u, ab) if ab else 0, mv, fc]
            if tg is not None:
                a[u, 3] = list(s.u[u].tslot).index(tg)
        self.sim.env_tick(0, a.reshape(-1), True)
        return self.sim.env_events(0, 4096)

    def tick(self, n=1):
        evs = []
        for _ in range(n):
            self.sim.env_tick(0, None, False)
            evs += self.sim.env_events(0, 4096)
        return evs

    def snap(self):
        return self.sim.env_snapshot(0)

    def auras(self, unit):
        s = self.snap().u[unit]
        return {MAN.auras[s.auras[i].def_]["key"]: s.auras[i] for i in range(s.n_auras)}

    def close(self):
        self.sim.close()


# ---- layout -------------------------------------------------------------------------------------------------
def test_2v2_and_3v3_share_one_layout_and_the_duel_is_unchanged():
    a2 = Arena3(("rogue", "mage", "rogue", "mage"))
    a3 = Arena3(("rogue", "mage", "warrior", "rogue", "mage", "warrior"))
    try:
        n2, n3 = a2.sim.obs_names(), a3.sim.obs_names()
        assert n2 == n3 and a2.sim.obs_dim == a3.sim.obs_dim
        for n in ("ally0.present", "ally1.present", "enemy2.present", "enemy2.class[0]", "ally1.target[5]",
                  "geo.ally1.dist", "geo.enemy2.los", "geo.ally1.incoming_n", "mem.enemy2.cd[0]", "mem.ally1.hp_d3",
                  "arena.heal_done", "arena.dampening", "self.target[5]", "self.combo_on[2]"):
            assert n in n3, n
        assert a3.sim.units == 6 and a3.sim.masks.shape == (1, 6, 6, core.MASK_DIM)
        assert a2.sim.units == 4 and a2.sim.masks.shape == (1, 4, 6, core.MASK_DIM)
        obs, masks = a2.sim.env_obs(0)
        i = n2.index
        for u in range(4):   # a 2v2 leaves ally1 and enemy2 empty: presence 0, every feature of those blocks 0
            assert obs[u][i("ally1.present")] == 0 and obs[u][i("enemy2.present")] == 0
            assert obs[u][i("ally0.present")] == 1 and obs[u][i("enemy1.present")] == 1
            empty = [k for k, n in enumerate(n2) if n.startswith(("ally1.", "enemy2.", "geo.ally1.", "geo.enemy2.",
                                                                     "mem.ally1.", "mem.enemy2."))]
            assert not obs[u][empty].any()
            assert masks[u][2].sum() == 0 and masks[u][5].sum() == 0
    finally:
        a2.close()
        a3.close()
    # a duel ignores the arena options: same layout (1029 features since ABI 11's new auras), two units, one mask row
    d = core.DuelCore(R, num_envs=1, team_size=3, dampening=1, damp_start_pct=50.0, arena_heal_done_pct=-10.0)
    try:
        assert d.obs_dim == 1029 and d.units == 2 and d.masks.shape == (1, 2, core.MASK_DIM)
    finally:
        d.close()


# ---- slot and team independence --------------------------------------------------------------------------------
ROLES = ("rogue", "mage", "warrior", "warrior", "rogue", "mage")   # A's slots: team 0 = 0-2, team 1 = 3-5
SPOTS = [(-12.0, -3.0, 0.2), (-16.0, -2.0, 0.1), (-10.0, -6.0, -0.3), (11.0, 2.0, math.pi), (13.0, -4.0, 3.0),
         (18.0, 6.0, -2.9)]   # (with seed 11's pillars: the charge from role 3 at role 0 has line of sight)


def _scenario(perm, seed=11):
    """Env B holds A's unit r in slot perm[r] (same class, place and facing). Unit roles act the same way; returns
    (obs, masks) per role after a few ticks."""
    comp = [None] * 6
    for r, b in enumerate(perm):
        comp[b] = ROLES[r]
    a = Arena3(comp, debug=DET, seed=seed, arena_pillars=4)
    try:
        for r, b in enumerate(perm):
            a.place(b, *SPOTS[r])
        a.tick(1)
        # role 1 (team 0's mage) casts Frostbolt at role 5 (team 1's mage); role 3 (team 1's warrior) charges role 0
        a.act({perm[1]: ("frostbolt", 0, 1, perm[5]), perm[3]: ("charge", 0, 1, perm[0]),
               perm[2]: ("bloodrage", 0, 0, perm[1])})      # role 2 selects its ally, the mage
        a.tick(12)
        a.act({perm[4]: (0, E["MV_FWD"], 1, perm[2])})
        a.tick(3)
        obs, masks = a.sim.env_obs(0)
        return [obs[perm[r]].copy() for r in range(6)], [masks[perm[r]].copy() for r in range(6)], a.sim.obs_names()
    finally:
        a.close()


@pytest.mark.parametrize("perm", [(3, 4, 5, 0, 1, 2),          # the teams swapped
                                  (1, 2, 0, 5, 3, 4),          # slots permuted inside the teams
                                  (5, 3, 4, 1, 2, 0)])         # both
def test_permuting_slots_or_swapping_teams_changes_no_observation(perm):
    """Every unit sees the same thing whichever env slot it holds and whichever team is team 0: enemies and allies are
    listed by class (then by the gate formation, unused here: no class repeats inside a team)."""
    base_o, base_m, names = _scenario((0, 1, 2, 3, 4, 5))
    o, m, _ = _scenario(perm)
    for r in range(6):
        diff = [names[k] for k in np.flatnonzero(base_o[r] != o[r])]
        assert not diff, (r, diff[:10])
        assert np.array_equal(base_m[r], m[r]), r
    assert base_o[1][names.index("self.casting")] == 1.0             # the scenario does something
    assert base_o[0][names.index("self.stunned")] == 1.0


def test_a_point_mirrored_3v3_reveals_no_team():
    a = Arena3(("rogue", "mage", "warrior", "rogue", "mage", "warrior"), arena_pillars=4)
    try:
        pts = {0: (-14.0, 3.0, 0.3), 1: (-12.0, -4.0, -0.4), 2: (-18.0, 1.0, 0.1)}
        for k, (x, y, f) in pts.items():
            a.place(k, x, y, f)
            a.place(k + 3, -x, -y, f + math.pi)
        a.tick(1)
        names = a.sim.obs_names()
        obs, masks = a.sim.env_obs(0)
        absolute = {n for n in names if n.endswith((".x", ".y", "_x", "_y", "edge"))}
        for k in range(3):
            diff = {n for i, n in enumerate(names) if abs(obs[k][i] - obs[k + 3][i]) > 1e-3}
            assert diff <= absolute, sorted(diff - absolute)
            assert (masks[k] == masks[k + 3]).all()
    finally:
        a.close()


def test_units_of_one_class_keep_their_order_for_the_match_and_no_slot_comes_first():
    sim = core.DuelCore(R, num_envs=1, mode=E["MODE_ARENA"], team_size=3, arena_radius=40.0, arena_start_dist=66.0,
                        flag_out_radius=0.0)
    try:
        w, m = MAN.class_index("warrior"), MAN.class_index("mage")
        sim.set_matchups(np.array([[w, w, m, m, w, w]], np.int32))
        sim.set_bots(np.full((1, 6), E["BOT_RANDOM"], np.int32))
        first = 0
        for seed in range(200):
            sim.env_reset(0, seed)
            s = sim.env_snapshot(0)
            frame = list(s.u[2].tslot)
            first += frame[core.SLOT_ALLY0] == 0
            for _ in range(20):                                   # fixed while the match runs
                sim.env_tick(0, None, True)
            assert list(sim.env_snapshot(0).u[2].tslot) == frame
        assert 70 < first < 130, first
    finally:
        sim.close()


# ---- target rules on the real kits ----------------------------------------------------------------------------
def test_hostile_spells_take_enemy_slots_and_selfless_spells_every_slot():
    a = Arena3(("mage", "warrior", "rogue", "rogue", "mage", "warrior"))
    try:
        for k, (x, y, f) in enumerate([(0.0, 0.0, 0.0), (-4.0, 2.0, 0.0), (-4.0, -2.0, 0.0),
                                       (20.0, 0.0, math.pi), (22.0, 5.0, math.pi), (21.0, -5.0, math.pi)]):
            a.place(k, x, y, f)
        a.tick(1)
        _, masks = a.sim.env_obs(0)
        m = masks[0]
        fb, ib, blink, nova = (a.slot(0, k) for k in ("frostbolt", "ice_barrier", "blink", "frost_nova"))
        assert all(m[t][0] == 1 for t in range(6))
        assert [m[t][fb] for t in range(6)] == [1, 1, 1, 0, 0, 0]
        assert all(m[t][ib] == 1 and m[t][blink] == 1 for t in range(6))
        assert all(m[t][nova] == m[0][nova] for t in range(6))           # the same under every slot
        evs = a.act({0: ("frostbolt", 0, 1, 1)})                         # at the ally (warrior, slot 1)
        fails = [e.extra for e in evs if e.type == E["EV_CAST_FAIL"] and e.src == 0]
        assert fails == [E["FAIL_BAD_TARGET"]]
        assert a.snap().u[0].target == 1 and a.snap().u[0].cast_spell < 0
        # facing toward a selected ally: FC_TARGET turns to it
        a.act({0: (0, 0, E["FC_TARGET"], 2)})
        s = a.snap()
        assert abs(math.atan2(s.u[2].y - s.u[0].y, s.u[2].x - s.u[0].x) - s.u[0].facing) < 1e-4
    finally:
        a.close()


def test_the_auto_attack_and_the_water_elemental_keep_on_the_victim_when_a_friend_is_selected():
    a = Arena3(("warrior", "mage", "mage", "warrior"), debug=HIT)
    try:
        a.place(0, 0.0, 0.0, 0.0)       # the warrior, in melee with the enemy mage
        a.place(1, -6.0, 0.0, 0.0)      # its mage
        a.place(2, 2.0, 0.0, math.pi)   # the enemy mage
        a.place(3, 30.0, 15.0, math.pi)
        a.act({1: ("summon_water_elemental", 0, 1, 2)})
        a.tick(40)
        a.act({0: (0, 0, E["FC_TARGET"], 2), 1: (0, 0, E["FC_TARGET"], 2)})
        a.act({0: (0, 0, E["FC_KEEP"], 1), 1: (0, 0, E["FC_KEEP"], 0)})   # both select their partner
        s = a.snap()
        assert s.u[0].target == 1 and s.u[0].victim == 2 and s.u[1].target == 0 and s.u[1].victim == 2
        wb = MAN.spell_index("waterbolt")
        evs = a.tick(200)
        swings = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell < 0]
        bolts = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 1 and e.spell == wb]
        assert swings and all(e.dst == 2 for e in swings)
        assert bolts and all(e.dst == 2 for e in bolts)
    finally:
        a.close()


# ---- healing in an arena: the 3.3.5a -10 % and the growing dampening --------------------------------------------
def _er_ticks(classes=("warrior", "mage", "mage", "mage"), at_tick=700, mode_arena=True, **kw):
    """Enraged Regeneration ticks (tick, amount) of a warrior who starts it at `at_tick` (Bloodrage first: it enrages
    and pays the rage)."""
    if mode_arena:
        a = Arena3(classes, debug=HIT, **kw)
    else:
        a = None
    sim = a.sim if a else core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0, **kw)
    try:
        if not a:
            sim.set_matchups(np.array([[MAN.class_index("warrior"), MAN.class_index("mage")]], np.int32))
            sim.set_bots(np.zeros((1, 2), np.int32))
            sim.env_reset(0, 1)
        U = sim.units
        far = [(0.0, 0.0), (-5.0, 0.0), (35.0, 10.0), (35.0, -10.0)] if U == 4 else [(0.0, 0.0), (35.0, 0.0)]
        for k in range(U):
            sim.env_place(0, k, far[k][0], far[k][1], 0.0)
        while sim.env_snapshot(0).tick < at_tick:
            sim.env_tick(0, None, False)
        sim.env_events(0)
        slots = MAN.classes[MAN.class_index("warrior")]["slots"]
        A = sim.act_width

        def press(key):
            act = np.zeros((U, A), np.int32)
            act[0, 0] = slots.index(key) + 1
            if A == 4:
                act[:, 3] = 0
            sim.env_tick(0, act.reshape(-1), True)
        press("bloodrage")
        sim.env_tick(0, None, False)
        press("enraged_regeneration")
        er = MAN.aura_index("enraged_regeneration_hot")
        out = []
        for _ in range(240):
            sim.env_tick(0, None, False)
            out += [(e.tick, e.amount) for e in sim.env_events(0) if e.type == E["EV_HEAL"] and e.aura == er]
        return out, float(sim.env_snapshot(0).u[0].max_hp)
    finally:
        sim.close()


def _er_expected(max_hp, tick, arena_pct, damp_on, start=0.0, rate=1.0, step=10.0):
    """The engine's arithmetic: floor(max_hp * 3 / 100 * (1 + healing taken) * arena * dampening), float32."""
    x = f32(max_hp) * f32(3.0) / f32(100.0) * f32(1.0)
    m = f32(1.0)
    if arena_pct:
        m = f32(1.0) + f32(arena_pct) / f32(100.0)
    d = 0.0
    if damp_on:
        d = start + rate * ((tick * 50) // int(step * 1000 + 0.5))
    if d > 0:
        m = m * (f32(1.0) - f32(d) / f32(100.0))
    if m != f32(1.0):
        x = x * m
    return int(np.floor(x)), d


def test_enraged_regeneration_with_the_arena_rule_and_the_growing_dampening():
    # a duel: neither layer (the 3 % tick of the duel since ABI 1)
    ticks, hp = _er_ticks(mode_arena=False)
    assert len(ticks) == 10 and all(a == int(np.floor(f32(hp) * f32(3.0) / f32(100.0))) for _, a in ticks), ticks
    # the default arena: the 3.3.5a -10 % (74410) only
    ticks, hp = _er_ticks()
    assert len(ticks) == 10
    for t, a in ticks:
        assert a == _er_expected(hp, t, -10.0, False)[0], (t, a)
    assert hp == 38986.0 and ticks[0][1] == 1052                     # 38986 x 3 % = 1169.58 -> x 0.9 = 1052
    # dampening on: started at 35.1 s, its ticks run from 36.05 s at 3 % to 45.05 s at 4 %
    ticks, hp = _er_ticks(dampening=1, damp_start_pct=0.0, damp_rate_pct=1.0, damp_step_s=10.0)
    ds = []
    for t, a in ticks:
        want, d = _er_expected(hp, t, -10.0, True)
        assert a == want, (t, a, want, d)
        ds.append(d)
    assert ds[0] == 3 and ds[-1] == 4                                 # both sides of a step
    assert ticks[0][1] == 1021 and ticks[-1][1] == 1010               # 1169.58 x 0.9 x 0.97, x 0.9 x 0.96


def _barrier(**kw):
    """Ice Barrier and Mana Shield amounts right after they are cast at 30 s, and the barrier at 50 s."""
    a = Arena3(("mage", "warrior", "rogue", "mage"), debug=HIT, **kw)
    try:
        for k, p in enumerate([(0.0, 0.0), (-5.0, 0.0), (35.0, 10.0), (35.0, -10.0)]):
            a.place(k, p[0], p[1], 0.0)
        a.tick(600)
        a.act({0: ("ice_barrier", 0, 0, None)})
        a.tick(32)
        a.act({0: ("mana_shield", 0, 0, None)})
        au = a.auras(0)
        ib, ms = au["ice_barrier_aura"].amount, au["mana_shield_aura"].amount
        a.tick(400)
        return ib, ms, a.auras(0)["ice_barrier_aura"].amount, a.snap().dampening
    finally:
        a.close()


def test_shields_the_arena_rule_spares_and_the_dampening_shrinks_when_cast():
    mage = MAN.class_index("mage")
    sp = f32(R.classes[mage].spell_power)
    ibd = R.auras[MAN.aura_index("ice_barrier_aura")].effects[0]
    msd = R.auras[MAN.aura_index("mana_shield_aura")].effects[0]
    ib_mult = f32(R.spells[MAN.spell_index("ice_barrier")].dmg_mult)
    ms_mult = f32(R.spells[MAN.spell_index("mana_shield")].dmg_mult)
    ib0 = f32(np.floor(f32(ibd.value) + f32(ibd.coef) * sp)) * ib_mult
    ms0 = f32(np.floor(f32(msd.value) + f32(msd.coef) * sp)) * ms_mult
    # the default arena (the 3.3.5a rule): "it will not affect defensive shields or auras"
    ib, ms, ib_later, d = _barrier()
    assert ib == ib0 and ms == ms0 and d == 0.0
    # the growing dampening: 3 % at 30 s and 31.6 s; the barrier keeps its size at 51.6 s (5 %)
    ib, ms, ib_later, d = _barrier(dampening=1, damp_start_pct=0.0, damp_rate_pct=1.0, damp_step_s=10.0)
    assert ib == np.floor(ib0 * (f32(1.0) - f32(3.0) / f32(100.0)))
    assert ms == np.floor(ms0 * (f32(1.0) - f32(3.0) / f32(100.0)))
    assert ib_later == ib and d == 5.0
    assert int(ib) == 7515 and int(ms) == 3865                       # int(5960 x 1.3 x 0.97), int(3985 x 0.97)


def test_the_dampening_reaches_the_observation_the_stats_and_the_replay(tmp_path):
    from duelgym import recorder
    n = 8
    sim = core.DuelCore(R, num_envs=n, num_threads=2, mode=E["MODE_ARENA"], team_size=3, arena_radius=40.0,
                        arena_start_dist=66.0, flag_out_radius=0.0, countdown_ms=5000, dampening=1,
                        damp_start_pct=10.0, damp_rate_pct=2.0, damp_step_s=5.0, damp_max_pct=60.0)
    try:
        cls = [MAN.class_index(k) for k in ("rogue", "mage", "warrior")] * 2
        sim.set_matchups(np.array([cls] * n, np.int32))
        sim.set_bots(np.array([[E["BOT_" + MAN.classes[c]["class"].upper()] for c in cls]] * n, np.int32))
        obs, _ = sim.reset(3)
        names = sim.obs_names()
        di, hi = names.index("arena.dampening"), names.index("arena.heal_done")
        assert (obs[..., di] == 0).all() and np.allclose(obs[..., hi], -0.1)
        seen = 0
        first = np.ones(n, bool)   # envs still in their first episode (the clock is the step count there)
        checked = set()
        for step in range(sim.cfg.max_ticks // 2):
            obs, masks, rew, done, trunc, tobs, st = sim.step(None)
            first &= ~done.astype(bool)
            t_ms = (step + 1) * 2 * 50
            want = 0.0 if t_ms < 5000 else min(60.0, 10.0 + 2.0 * ((t_ms - 5000) // 5000))
            if first.any():
                assert np.allclose(obs[first][..., di], want / 100.0), (step, want)
                checked.add(want)
            for e in np.flatnonzero(done):
                end = int(st["ticks"][e]) * 50
                assert st["damp_pct"][e] == pytest.approx(min(60.0, 10.0 + 2.0 * ((end - 5000) // 5000)))
                seen += 1
            if seen >= 4 and len(checked) >= 4:
                break
        assert seen >= 4 and {0.0, 10.0, 12.0, 14.0} <= checked, (seen, sorted(checked))
    finally:
        sim.close()
    p = tmp_path / "r3v3.jsonl"
    rec = recorder.record_arena(R, MAN, cls, [E["BOT_" + MAN.classes[c]["class"].upper()] for c in cls], seed=2,
                                path=p, sim_kw=dict(arena_pillars=4, dampening=1, damp_rate_pct=1.0, damp_step_s=10.0))
    h, fr = rec["header"], rec["frames"]
    assert h["team_size"] == 3 and h["teams"] == [[0, 1, 2], [3, 4, 5]] and len(h["units"]) == 6
    assert len(h["target_slots"]) == 6 and all(len(t) == 6 for t in h["target_slots"])
    assert h["healing"]["arena_heal_done_pct"] == -10.0 and h["healing"]["dampening"]["on"]
    assert all(len(u) == 23 for u in fr[-1]["u"]) and "dp" in fr[-1]
    assert fr[0]["dp"] == 0.0 and fr[-1]["dp"] == rec["trailer"]["dampening_end"]
    assert [u["team"] for u in h["units"]] == [0, 0, 0, 1, 1, 1] and h["units"][5]["name"].endswith("(B3)")
    back = recorder.read_replay(p)
    assert back["header"]["team_size"] == 3 and len(back["frames"]) == len(fr)


def test_retail_dampening_schedules_from_the_trainer_flags(tmp_path):
    """ABI 12: the trainers' --damp-delay / --damp-start-healer reach the engine. Retail 2v2 (30 % with a healer in the
    match, 10 % without, +6 %/min) and Solo Shuffle (10 %, +25 %/min from 1:00) on the real data; the eval tools and
    the replay header carry them."""
    import argparse
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import train_arena as ta
    import eval_arena as ea
    from duelgym import recorder
    base = dict(threads=2, arena_radius=40.0, start_dist=66.0, countdown_ms=5000, pillars=4, damp=True)
    duo = argparse.Namespace(**base, team_size=2, damp_start=10.0, damp_start_healer=30.0, damp_rate=1.0,
                             damp_step=10.0, damp_max=100.0, damp_delay=0.0, max_s=360.0)
    kw = ta.arena_rules_kw(duo)
    assert kw["damp_start_healer_pct"] == 30.0 and kw["damp_delay_s"] == 0.0
    comps = [("rogue", "mage", "warrior", "rogue"), ("mage", "priest", "rogue", "mage"),
             ("warrior", "rogue", "warrior", "priest")]
    n = len(comps)
    sim = ta.make_sim(R, duo, n)
    try:
        sim.set_matchups(np.array([[MAN.class_index(k) for k in c] for c in comps], np.int32))
        sim.set_bots(np.zeros((n, 4), np.int32))
        obs, _ = sim.reset(1)
        di = sim.obs_names().index("arena.dampening")
        seen = {}
        for step in range(400):   # 0.1 s a decision; the gates open at 5 s
            obs, *_ = sim.step(None)
            t = (step + 1) * 0.1
            if abs(t - 5.0) < 1e-6 or abs(t - 30.0) < 1e-6:
                seen[round(t)] = [round(float(x), 4) for x in obs[:, 0, di]]
        # no healer: 10 %, a priest on either team: 30 %; +1 % every 10 s
        assert seen[5] == [0.1, 0.3, 0.3] and seen[30] == [0.12, 0.32, 0.32], seen
    finally:
        sim.close()
    trio = argparse.Namespace(**base, team_size=3, damp_start=10.0, damp_start_healer=0.0, damp_rate=1.0,
                              damp_step=2.4, damp_max=100.0, damp_delay=60.0, max_s=360.0)
    sim = ta.make_sim(R, trio, 1)
    try:
        cls = [MAN.class_index(k) for k in ("rogue", "mage", "priest")] * 2
        sim.set_matchups(np.array([cls], np.int32))
        sim.set_bots(np.zeros((1, 6), np.int32))
        obs, _ = sim.reset(2)
        di = sim.obs_names().index("arena.dampening")
        at = {}
        for step in range(1300):
            obs, _, _, done, *_ = sim.step(None)
            assert not done[0]          # nobody acts: the match runs on
            t = round((step + 1) * 0.1, 1)
            if t in (6.0, 64.9, 67.5, 125.0):
                at[t] = round(float(obs[0, 0, di]) * 100, 2)
        # 10 % from the gate (5 s) to 65 s, the first step at 67.4 s, 35 % at 2:00 after the gate
        assert at == {6.0: 10.0, 64.9: 10.0, 67.5: 11.0, 125.0: 35.0}, at
    finally:
        sim.close()
    ns = ea.run_args({**vars(trio), "arena_radius": 40.0})
    assert ns.damp_delay == 60.0 and ns.damp_step == 2.4
    rec = recorder.record_arena(R, MAN, cls, [E["BOT_" + MAN.classes[c]["class"].upper()] for c in cls], seed=3,
                                path=tmp_path / "ss.jsonl", sim_kw=ta.sim_kw_of(trio))
    d = rec["header"]["healing"]["dampening"]
    assert d["delay_s"] == 60.0 and d["start_healer_pct"] == 0.0 and d["step_s"] == 2.4


def test_first_death_ends_the_match_from_the_trainer_flag(tmp_path):
    """ABI 13: --first-death (the retail Solo Shuffle round): scripted 3v3 RMP and 2v2 teams end at the first death,
    which loses the match for that team: the winners all stand, the losers have one down (or more, in one tick), and
    the rewards are a win's and a loss's (--win-fast 0.5). The same matches without the flag go on after a death.
    The eval tools and the replay header carry the flag."""
    import argparse
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import train_arena as ta
    import eval_arena as ea
    from duelgym import recorder
    base = dict(threads=4, arena_radius=40.0, start_dist=66.0, countdown_ms=5000, pillars=4, damp=True,
                damp_start=10.0, damp_rate=1.0, damp_step=2.4, damp_max=100.0, damp_delay=60.0, max_s=240.0)
    comps = {3: ("rogue", "mage", "priest") * 2, 2: ("warrior", "priest", "rogue", "mage")}
    lens = {}
    for ts, comp in comps.items():
        for first in (True, False):
            ns = argparse.Namespace(**base, team_size=ts, first_death=first)
            assert ta.arena_rules_kw(ns)["arena_first_death"] == int(first)
            n, U = 24, 2 * ts
            sim = ta.make_sim(R, ns, n, reward_win_fast=0.5)
            try:
                cls = [MAN.class_index(k) for k in comp]
                sim.set_matchups(np.array([cls] * n, np.int32))
                sim.set_bots(np.array([[E["BOT_" + MAN.classes[c]["class"].upper()] for c in cls]] * n, np.int32))
                sim.reset(31)
                total = np.zeros((n, U))
                fin = np.zeros(n, bool)
                ends, kills = [], 0
                for _ in range(sim.cfg.max_ticks // 2 + 2):
                    _, _, rew, done, _, _, st = sim.step(None)
                    total += np.where(fin[:, None], 0.0, rew)
                    for e in np.flatnonzero(done.astype(bool) & ~fin):
                        w = int(st["winner"][e])
                        dead = st["hp_frac"][e][:U] <= 0.0
                        ends.append(int(st["ticks"][e]))
                        kills += w in (0, 1)
                        if first and w in (0, 1):
                            assert not dead[w * ts:(w + 1) * ts].any(), (ts, w, st["hp_frac"][e][:U])
                            assert dead[(1 - w) * ts:(2 - w) * ts].any()
                            left = 1.0 - st["ticks"][e] / sim.cfg.max_ticks
                            want = [1.0 + 0.5 * left if k // ts == w else -1.0 for k in range(U)]
                            assert total[e] == pytest.approx(want, abs=1e-4), (w, total[e], want)
                        elif w in (0, 1):   # without the flag the losers are all down
                            assert dead[(1 - w) * ts:(2 - w) * ts].all()
                    fin |= done.astype(bool)
                    if fin.all():
                        break
                lens[ts, first] = float(np.mean(ends)) if ends else float("inf")
                assert len(ends) == n and kills >= 3 * n // 4, (ts, first, len(ends), kills)   # decided by kills
            finally:
                sim.close()
        assert lens[ts, True] < lens[ts, False], lens   # the first death comes before the last
    ns3 = argparse.Namespace(**base, team_size=3, first_death=True)
    assert ea.run_args({**vars(ns3)}).first_death is True
    cls = [MAN.class_index(k) for k in comps[3]]
    rec = recorder.record_arena(R, MAN, cls, [E["BOT_" + MAN.classes[c]["class"].upper()] for c in cls], seed=5,
                                path=tmp_path / "fd.jsonl", sim_kw=ta.sim_kw_of(ns3))
    assert rec["header"]["first_death"] is True


def test_a_healer_immune_for_the_match_and_the_health_bonus(tmp_path, monkeypatch):
    """ABI 14 (2026-10-11, to break near-deterministic symmetric self-play). rand_healer_immune_prob: each
    team's healer is immune to all damage for the match with that probability, independently per team, and every unit
    sees it (self.match_immune, ally*/enemy*.match_immune). Scripted RMP teams then never kill such a priest but still
    crowd-control it: with both immune, every decided match is lost by a rogue's or a mage's death. rand_hp_bonus_pct:
    max health + U(0, 50 %) per unit, in *.max_hp. --healer-immune / --hp-bonus reach the training sim only (both
    trainers): the bot evaluation keeps the standard game."""
    import argparse
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
    import train_arena as ta
    import train_arena_lstm as tl
    base = dict(threads=4, arena_radius=40.0, start_dist=66.0, countdown_ms=5000, pillars=4, damp=True,
                damp_start=10.0, damp_rate=1.0, damp_step=2.4, damp_max=100.0, damp_delay=60.0, max_s=240.0,
                first_death=True, team_size=3)
    ns = argparse.Namespace(**base)
    comp = ("rogue", "mage", "priest") * 2
    cls = [MAN.class_index(k) for k in comp]
    n, U = 24, 6
    pri = [k for k in range(U) if comp[k] == "priest"]

    def run(**kw):
        sim = ta.make_sim(R, ns, n, **kw)
        try:
            names = sim.obs_names()
            sim.set_matchups(np.array([cls] * n, np.int32))
            sim.set_bots(np.array([[E["BOT_" + MAN.classes[c]["class"].upper()] for c in cls]] * n, np.int32))
            obs, _ = sim.reset(17)
            first = obs.copy()
            out = []
            fin = np.zeros(n, bool)
            for _ in range(sim.cfg.max_ticks // 2 + 2):
                _, _, _, done, _, _, st = sim.step(None)
                for e in np.flatnonzero(done.astype(bool) & ~fin):
                    out.append((int(st["winner"][e]), st["hp_frac"][e][:U].copy(), st["loc_ms"][e][:U].copy()))
                fin |= done.astype(bool)
                if fin.all():
                    break
            return names, first, out
        finally:
            sim.close()

    names, first, plain = run()
    imm = [names.index(k) for k in ["self.match_immune"] + [f"{w}.match_immune" for w in
                                                           ("enemy0", "enemy1", "enemy2", "ally0", "ally1")]]
    assert first[:, :, imm].sum() == 0.0
    names, first, both = run(rand_healer_immune_prob=1.0)
    seen = first[:, :, imm].sum(-1)                       # [env, unit]: immune units in each unit's frame
    assert (seen == 2).all() and (first[:, pri, imm[0]] == 1.0).all() and first[:, [0, 1, 3, 4], imm[0]].sum() == 0
    decided = [(w, hp, loc) for w, hp, loc in both if w in (0, 1)]
    assert len(both) == n and len(decided) >= n // 2, len(decided)
    for w, hp, loc in decided:                            # the priests stand; a rogue or a mage fell
        assert (hp[pri] > 0).all() and (hp[[0, 1, 3, 4]] <= 0).any(), hp
    assert sum(float(loc[pri].sum()) for _, _, loc in both) > 0   # crowd control still lands on them
    names, first, half = run(rand_healer_immune_prob=0.5)
    per = first[:, pri, imm[0]]                           # [env, team]
    assert 0 < per.sum() < 2 * n and (per[:, 0] != per[:, 1]).any()   # drawn per team
    mh = names.index("self.max_hp")
    _, f0, _ = run()
    _, f1, _ = run(rand_hp_bonus_pct=50.0)
    r = f1[:, :, mh] / f0[:, :, mh]
    assert r.min() >= 1.0 - 1e-6 and r.max() <= 1.5 + 1e-5 and r.min() < 1.1 and r.max() > 1.4

    calls = []
    real = ta.make_sim

    def spy(R_, args, n_, **kw):
        calls.append((kw.get("rand_healer_immune_prob", 0.0), kw.get("rand_hp_bonus_pct", 0.0)))
        return real(R_, args, n_, **kw)
    monkeypatch.setattr(ta, "make_sim", spy)
    from trainer_overrides import common
    tiny = common(tmp_path) + ["comps=[rogue+priest:warrior+priest]", "envs=8", "ppo.rollout=8", "model.hidden=32",
                               "eval.every=1", "eval.envs=8", "record.every=0", "ckpt.latest_every=100",
                               "ckpt.milestone_every=0", "ppo.minibatches=2", "ppo.epochs=1", "engine.max_s=10",
                               "engine.countdown_ms=0", "max_iters=1", "rand.rand_healer_immune_prob=0.1",
                               "rand.rand_hp_bonus_pct=50"]
    ta.main(["run=ff"] + tiny)
    lstm = ["model.lstm_hidden=16", "ppo.bptt=4"]
    tl.main(["run=lstm"] + tiny + lstm)
    assert (0.1, 50.0) in calls and calls.count((0.1, 50.0)) == 2, calls     # one training sim per trainer
    assert calls.count((0.0, 0.0)) >= 2, calls                               # the evaluations: the standard game


def test_the_recommended_rewards_in_3v3_keep_a_timeout_the_worst_result():
    """--win-hp 0 --win-fast 0.5 (the ABI 9 runs): a win is worth 1 + 0.5 x the share of the time left, a loss -1, a
    timeout -1.25 for every unit, both teams out -1; the team-HP shaping sums to zero over each episode."""
    n = 48
    sim = core.DuelCore(R, num_envs=n, num_threads=4, mode=E["MODE_ARENA"], team_size=3, arena_radius=40.0,
                        arena_start_dist=66.0, arena_pillars=4, flag_out_radius=0.0, countdown_ms=5000,
                        shaping_hp_coef=0.5, reward_win_hp=0.0, reward_win_fast=0.5, max_ticks=1600)
    try:
        comps = [("rogue", "mage", "warrior", "rogue", "mage", "warrior"), ("mage", "mage", "rogue", "warrior",
                                                                               "warrior", "mage")]
        mu = np.array([[MAN.class_index(k) for k in comps[e % 2]] for e in range(n)], np.int32)
        sim.set_matchups(mu)
        sim.set_bots(np.array([[E["BOT_" + MAN.classes[c]["class"].upper()] for c in row] for row in mu], np.int32))
        sim.reset(21)
        total = np.zeros((n, 6))
        seen = {"win": 0, "timeout": 0}
        for _ in range(3 * sim.cfg.max_ticks // 2):
            obs, masks, rew, done, trunc, tobs, st = sim.step(None)
            total += rew
            for e in np.flatnonzero(done):
                w = int(st["winner"][e])
                left = 1.0 - st["ticks"][e] / sim.cfg.max_ticks
                if w in (0, 1):
                    want = [1.0 + 0.5 * left if k // 3 == w else -1.0 for k in range(6)]
                    seen["win"] += 1
                else:
                    want = [-1.25 if w == 2 else -1.0] * 6
                    seen["timeout"] += w == 2
                assert total[e] == pytest.approx(want, abs=1e-4), (w, total[e], want)
                total[e] = 0.0
        assert seen["win"] > 10 and seen["timeout"] > 0, seen
        assert -1.25 < -1.0 < 1.0                                     # timeout < loss < any win
    finally:
        sim.close()


def test_the_play_time_statistics_are_consistent():
    """EpStats alive / engaged / stealth / ahead times (ABI 9, arena only): within the fight after the gates, engaged
    and stealth parts of the time alive, the 'ahead' times part of it, stealth only for rogues; all zero in a duel."""
    n = 32
    sim = core.DuelCore(R, num_envs=n, num_threads=4, mode=E["MODE_ARENA"], team_size=3, arena_radius=40.0,
                        arena_start_dist=66.0, arena_pillars=4, flag_out_radius=0.0, countdown_ms=5000)
    try:
        comp = [MAN.class_index(k) for k in ("rogue", "mage", "warrior", "warrior", "rogue", "mage")]
        sim.set_matchups(np.array([comp] * n, np.int32))
        sim.set_bots(np.array([[E["BOT_" + MAN.classes[c]["class"].upper()] for c in comp]] * n, np.int32))
        sim.reset(8)
        eps = ahead = 0
        rogue = MAN.class_index("rogue")
        for _ in range(sim.cfg.max_ticks // 2 + 2):
            *_, done, _, _, st = sim.step(None)
            for e in np.flatnonzero(done):
                fight = int(st["ticks"][e]) * 50 - 5000
                for k in range(6):
                    al, en, sl = (int(st[f][e][k]) for f in ("alive_ms", "engaged_ms", "stealth_ms"))
                    ah, ae, as_ = (int(st[f][e][k]) for f in ("ahead_ms", "ahead_engaged_ms", "ahead_stealth_ms"))
                    assert 0 <= en <= al <= fight + 50 and 0 <= sl <= al and 0 <= ae <= ah <= al and as_ <= ah
                    assert sl == 0 or st["cls"][e][k] == rogue
                    assert (st["hp_frac"][e][k] > 0) == (al >= fight - 50) or st["hp_frac"][e][k] == 0
                    ahead += ah > 0
                eps += 1
            if eps >= n:
                break
        assert eps >= n and ahead > 0                                 # someone died first in some matches
    finally:
        sim.close()
    d = core.DuelCore(R, num_envs=4, num_threads=1)
    try:
        d.set_bots(np.full((4, 2), E["BOT_RANDOM"], np.int32))
        d.reset(1)
        for _ in range(2000):
            *_, done, _, _, st = d.step(None)
            if done.any():
                e = int(np.flatnonzero(done)[0])
                assert not any(st[f][e].any() for f in ("alive_ms", "engaged_ms", "stealth_ms", "ahead_ms"))
                break
    finally:
        d.close()


def test_3v3_results_do_not_depend_on_the_thread_count():
    def run(threads):
        n = 12
        sim = core.DuelCore(R, num_envs=n, num_threads=threads, mode=E["MODE_ARENA"], team_size=3, arena_radius=40.0,
                            arena_start_dist=66.0, arena_pillars=4, flag_out_radius=0.0, dampening=1)
        try:
            comp = [MAN.class_index(k) for k in ("rogue", "mage", "warrior", "warrior", "rogue", "mage")]
            sim.set_matchups(np.array([comp] * n, np.int32))
            sim.set_bots(np.array([[E["BOT_RANDOM"] if (e + k) % 3 == 0 else
                                    E["BOT_" + MAN.classes[comp[k]]["class"].upper()] for k in range(6)]
                                   for e in range(n)], np.int32))
            sim.reset(9)
            for _ in range(400):
                obs, masks, rew, *_ = sim.step(None)
            return obs.copy(), masks.copy(), rew.copy()
        finally:
            sim.close()
    a, b = run(1), run(4)
    assert all(np.array_equal(x, y) for x, y in zip(a, b))


# ---- bots -----------------------------------------------------------------------------------------------------
def test_scripted_3v3_teams_finish_their_fights_focus_and_control_off_targets():
    n = 64
    comp = [MAN.class_index(k) for k in ("rogue", "mage", "warrior")] * 2
    sim = core.DuelCore(R, num_envs=n, num_threads=4, mode=E["MODE_ARENA"], team_size=3, arena_radius=40.0,
                        arena_start_dist=66.0, arena_pillars=4, flag_out_radius=0.0, countdown_ms=5000)
    try:
        sim.set_matchups(np.array([comp] * n, np.int32))
        sim.set_bots(np.array([[E["BOT_" + MAN.classes[c]["class"].upper()] for c in comp]] * n, np.int32))
        sim.reset(17)
        win = np.zeros(4)
        casts = np.zeros((6, core.MAX_SLOTS))
        fin = np.zeros(n, bool)
        same = tot = 0
        for _ in range(sim.cfg.max_ticks // 2 + 2):
            *_, done, _, _, st = sim.step(None)
            for e in range(0, n, 8):   # how often a team's living members share their target
                s = sim.env_snapshot(e)
                for t in (0, 1):
                    tg = [s.u[k].target for k in range(3 * t, 3 * t + 3) if not s.u[k].state & E["US_DEAD"]]
                    if len(tg) >= 2 and s.tick * 50 > 8000:
                        tot += 1
                        same += max(tg.count(x) for x in tg) >= 2
            for e in np.flatnonzero(done.astype(bool) & ~fin):
                win[int(st["winner"][e])] += 1
                casts += st["casts"][e][:6]
            fin |= done.astype(bool)
            if fin.all():
                break
        assert fin.all()
        assert win[2] <= 0.2 * n and win[0] > 0.2 * n and win[1] > 0.2 * n, win      # fights end; both teams win
        mage, rogue, warrior = (MAN.classes[MAN.class_index(k)]["slots"] for k in ("mage", "rogue", "warrior"))
        poly = casts[1][mage.index("polymorph")] + casts[4][mage.index("polymorph")]
        kick = casts[0][rogue.index("kick")] + casts[3][rogue.index("kick")]
        cs = casts[1][mage.index("counterspell")] + casts[4][mage.index("counterspell")]
        assert poly > 0.5 * n and cs > 0 and kick > 0, (poly, cs, kick)            # off-target CC, interrupts
        assert same / tot > 0.7, (same, tot)                                        # one kill target per team
    finally:
        sim.close()


def test_bots_choose_only_what_the_masks_allow_in_3v3():
    comp = ("rogue", "mage", "warrior", "warrior", "mage", "rogue")
    a = Arena3(comp, debug=0, seed=4, countdown_ms=0, arena_pillars=4, arena_start_dist=30.0)
    try:
        cls = [MAN.class_index(k) for k in comp]
        bots = [E["BOT_" + MAN.classes[c]["class"].upper()] for c in cls]
        # the mask also hides what would do nothing now (a trinket with nothing to break, ...); a scripted bot may
        # press those through try_cast, as AzerothCore lets a player
        idle_ok = {"pvp_trinket", "will_of_the_forsaken", "cold_snap", "preparation"}
        bad = picks = 0
        for _ in range(500):
            _, masks = a.sim.env_obs(0)
            for u in range(6):
                if a.snap().u[u].state & E["US_DEAD"]:
                    continue
                slots = MAN.classes[cls[u]]["slots"]
                for bot in (bots[u], E["BOT_RANDOM"]):
                    out = a.sim.env_bot_action(0, u, bot)
                    picks += 1
                    row = masks[u][out[3]]
                    if row[0] != 1:
                        bad += 1
                    elif out[0] > 0 and row[out[0]] != 1 and not (
                            bot != E["BOT_RANDOM"] and slots[out[0] - 1].split(":")[-1] in idle_ok):
                        bad += 1
            a.sim.set_bots(np.array([bots], np.int32))
            a.sim.env_tick(0, None, True)
            a.sim.env_tick(0, None, False)
            if a.snap().done:
                break
        assert picks > 1000 and bad == 0, (bad, picks)
    finally:
        a.close()
