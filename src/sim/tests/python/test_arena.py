"""2v2 arena mode (MODE_ARENA): four units in two teams, explicit targets, area spells on every enemy,
team elimination, team rewards. The duel (MODE_DUEL) is covered by the other files and by
tools/fingerprint.py, which must not change when arena code changes. 3v3 and the ABI 9 target frames:
test_arena3v3.py.

Target actions are slots of the acting unit's frame (ABI 9: enemies 0-2 by class, itself, allies 0-1); `Arena.ts`
maps an env slot to that index."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kits import E, HIT, MAN, R, core  # noqa: E402

FAIL = {v: k for k, v in E.items() if k.startswith("FAIL_")}


class Arena:
    """Team 0 = slots 0, 1 at x < 0; team 1 = slots 2, 3 at x > 0 (placed explicitly)."""

    def __init__(self, classes=("mage", "rogue", "warrior", "mage"), debug=HIT, seed=1):
        self.cls = [MAN.class_index(c) for c in classes]
        self.sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0,
                                 orb_spawn_ms=0, mode=E["MODE_ARENA"], arena_radius=40.0)
        self.sim.set_matchups(np.array([self.cls], np.int32))
        self.sim.set_bots(np.zeros((1, 4), np.int32))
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
        """The target slot (unit's frame) that holds env slot `env_slot`."""
        return list(self.sim.env_snapshot(0).u[unit].tslot).index(env_slot)

    def act(self, acts: dict):
        """acts: {unit: (ability key or 0, move, face, target slot)}; returns the events."""
        a = np.zeros((4, 4), np.int32)
        for u, (ab, mv, fc, tg) in acts.items():
            a[u] = [self.slot(u, ab) if ab else 0, mv, fc, tg]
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
        s = self.sim.env_snapshot(0).u[unit]
        return {MAN.auras[s.auras[i].def_]["key"] for i in range(s.n_auras)}

    def close(self):
        self.sim.close()


def test_layout_teams_and_targets():
    a = Arena()
    s = a.snap()
    assert s.n_units == 4
    assert [s.u[i].team for i in range(4)] == [0, 0, 1, 1]
    assert s.u[0].target in (2, 3) and s.u[2].target in (0, 1)
    assert a.sim.units == 4 and a.sim.act_width == 4 and a.sim.masks.shape[1:] == (4, 6, core.MASK_DIM)
    names = a.sim.obs_names()
    for n in ("self.alive", "ally0.hp", "enemy0.hp", "enemy1.visible", "self.target[1]", "geo.enemy1.dist",
              "enemy2.present", "ally1.present", "self.target[5]", "arena.dampening", "arena.heal_done"):
        assert n in names
    a.close()


def test_target_choice_switches_single_target_spells():
    a = Arena(("mage", "rogue", "warrior", "rogue"))
    a.place(0, -10.0, 0.0, 0.0)
    a.place(1, -12.0, 3.0, 0.0)
    a.place(2, 10.0, 6.0, math.pi)
    a.place(3, 10.0, -6.0, math.pi)
    evs = a.act({0: ("fire_blast", 0, 1, a.ts(0, 3))})   # target = the rogue (slot 3)
    assert a.snap().u[0].target == 3
    hits = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.amount > 0]
    assert hits and all(e.dst == 3 for e in hits)
    a.close()


def test_frost_nova_roots_both_enemies_but_not_the_ally():
    a = Arena(("mage", "rogue", "warrior", "rogue"))
    a.place(0, 0.0, 0.0, 0.0)
    a.place(1, -3.0, 0.0, 0.0)
    a.place(2, 4.0, 2.0, math.pi)
    a.place(3, 4.0, -2.0, math.pi)
    a.act({0: ("frost_nova", 0, 0, 0)})
    assert "frost_nova_root" in a.auras(2) and "frost_nova_root" in a.auras(3)
    assert "frost_nova_root" not in a.auras(1)
    a.close()


def test_a_team_loses_when_both_members_are_dead():
    a = Arena(("warrior", "warrior", "mage", "mage"), debug=HIT | E["DBG_FORCE_CRIT"])
    a.place(0, 0.0, 0.0, 0.0)
    a.place(1, 0.0, 1.0, 0.0)
    a.place(2, 2.0, 0.0, math.pi)
    a.place(3, 30.0, 0.0, math.pi)                   # out of reach
    dead2 = None
    t2, t3 = (a.ts(0, 2), a.ts(1, 2)), (a.ts(0, 3), a.ts(1, 3))
    for t in range(4000):
        a.act({0: (0, 0, 1, t2[0]), 1: (0, 0, 1, t2[1])})    # both warriors auto-attack slot 2
        s = a.snap()
        if dead2 is None and s.u[2].state & E["US_DEAD"]:
            dead2 = t
            assert not s.done                          # one mage down: the match goes on
            assert s.u[2].n_auras == 0                 # a dead unit drops its auras
        if dead2 is not None:
            a.place(3, 2.0, 0.5, math.pi)              # the second mage walks in
            a.act({0: (0, 0, 1, t3[0]), 1: (0, 0, 1, t3[1])})
        if s.done:
            break
    s = a.snap()
    assert dead2 is not None and s.done and s.winner == 0 and s.end_reason == 1
    a.close()


def test_team_rewards_and_episode_stats():
    n = 64
    sim = core.DuelCore(R, num_envs=n, num_threads=4, mode=E["MODE_ARENA"], arena_radius=30.0,
                        flag_out_radius=0.0, shaping_hp_coef=0.5)
    try:
        ri, mi = MAN.class_index("rogue"), MAN.class_index("mage")
        sim.set_matchups(np.array([[ri, mi, ri, mi]] * n, np.int32))
        sim.set_bots(np.array([[E["BOT_ROGUE"], E["BOT_MAGE"], E["BOT_ROGUE"], E["BOT_MAGE"]]] * n, np.int32))
        sim.reset(3)
        total = np.zeros((n, 4))
        seen = 0
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            obs, masks, rew, done, trunc, tobs, st = sim.step(None)
            total += rew
            for e in np.flatnonzero(done):
                w = int(st["winner"][e])
                assert st["n_units"][e] == 4
                want = {0: [1, 1, -1, -1], 1: [-1, -1, 1, 1]}.get(w)
                if want is not None:
                    assert total[e] == pytest.approx(want, abs=1e-4)   # team outcome, shaping sums to 0
                seen += 1
                total[e] = 0.0
        assert seen >= n
    finally:
        sim.close()


class PillarArena(Arena):
    def __init__(self, classes=("mage", "rogue", "warrior", "mage"), debug=HIT, seed=1):
        self.cls = [MAN.class_index(c) for c in classes]
        self.sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0,
                                 orb_spawn_ms=0, mode=E["MODE_ARENA"], arena_radius=40.0, arena_pillars=4)
        self.sim.set_matchups(np.array([self.cls], np.int32))
        self.sim.set_bots(np.zeros((1, 4), np.int32))
        self.sim.env_reset(0, seed)
        self.sim.env_set_debug(0, debug)
        self.sim.env_events(0)
        s = self.snap()
        self.pillars = [tuple(s.pillars[k]) for k in range(s.n_pillars)]

    def behind_pillar(self, a, b, k=0, gap=6.0):
        """Unit a and b on opposite sides of pillar k, facing it."""
        px, py, _ = self.pillars[k]
        d = math.hypot(px, py)
        ux, uy = px / d, py / d
        self.place(a, px - ux * gap, py - uy * gap, math.atan2(uy, ux))
        self.place(b, px + ux * gap, py + uy * gap, math.atan2(-uy, -ux))


def test_pillars_block_line_of_sight_for_casts_and_area_spells():
    a = PillarArena()
    assert len(a.pillars) == 4
    a.behind_pillar(0, 2)
    a.place(1, -30.0, -30.0, 0.0)
    a.place(3, 30.0, 30.0, 0.0)
    k = a.ts(0, 2)                                     # the warrior's slot in the mage's frame
    evs = a.act({0: ("fire_blast", 0, 1, k)})
    fails = [FAIL[e.extra] for e in evs if e.type == E["EV_CAST_FAIL"] and e.src == 0]
    assert fails == ["FAIL_LOS"]
    obs, masks = a.sim.env_obs(0)
    names = a.sim.obs_names()
    assert obs[0][names.index(f"geo.enemy{k}.los")] == 0.0
    assert masks[0][k][a.slot(0, "fire_blast")] == 0             # the mask knows it too
    # Frost Nova reaches 8 yd around the mage but not through the stone
    a.behind_pillar(0, 2, gap=3.5)
    a.act({0: ("frost_nova", 0, 0, k)})
    assert "frost_nova_root" not in a.auras(2)
    a.close()


def test_units_walk_around_not_through_pillars():
    a = PillarArena()
    px, py, pr = a.pillars[0]
    d = math.hypot(px, py)
    ux, uy = px / d, py / d
    a.place(2, px + ux * 4.0, py + uy * 4.0, math.atan2(-uy, -ux))   # facing the pillar centre
    for _ in range(30):
        a.act({2: (0, E["MV_FWD"], 0, 0)})
    s = a.snap()
    assert math.hypot(s.u[2].x - px, s.u[2].y - py) >= pr + 0.5 - 1e-3
    a.close()


def test_the_arena_observation_does_not_reveal_the_team():
    """Point-mirror team 1 onto team 0 (rogue on rogue, mage on mage): the mirrored agents' observations may
    differ only in absolute positions. A fixed listing order of orbs or pillars would tell an agent its team."""
    a = PillarArena(("rogue", "mage", "rogue", "mage"))
    pts = {0: (-14.0, 3.0, 0.3), 1: (-12.0, -4.0, -0.4)}
    for k, (x, y, f) in pts.items():
        a.place(k, x, y, f)
        a.place(k + 2, -x, -y, f + math.pi)   # 180 degree rotation about the centre
    a.tick(1)
    names = a.sim.obs_names()
    obs, masks = a.sim.env_obs(0)
    absolute = {n for n in names if n.endswith((".x", ".y", "_x", "_y", "edge"))}
    for k in (0, 1):
        diff = {n for i, n in enumerate(names) if abs(obs[k][i] - obs[k + 2][i]) > 1e-3}
        assert diff <= absolute, sorted(diff - absolute)
        assert (masks[k] == masks[k + 2]).all()
    a.close()


def test_a_mage_keeps_only_one_target_polymorphed():
    a = Arena(("mage", "rogue", "warrior", "rogue"))
    a.place(0, 0.0, 0.0, 0.0)
    a.place(1, -20.0, 0.0, 0.0)
    a.place(2, 15.0, 3.0, math.pi)
    a.place(3, 15.0, -3.0, math.pi)
    a.act({0: ("polymorph", 0, 1, a.ts(0, 2))})        # the warrior (slot 2)
    a.tick(40)
    assert "polymorph_aura" in a.auras(2)
    a.act({0: ("polymorph", 0, 1, a.ts(0, 3))})        # now the rogue (slot 3)
    a.tick(40)
    assert "polymorph_aura" in a.auras(3) and "polymorph_aura" not in a.auras(2)
    a.close()


def test_the_gates_hold_during_the_preparation():
    sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=5000, flag_out_radius=0.0, orb_spawn_ms=0,
                        mode=E["MODE_ARENA"], arena_radius=30.0, arena_start_dist=40.0)
    try:
        ri, mi = MAN.class_index("rogue"), MAN.class_index("mage")
        sim.set_matchups(np.array([[ri, mi, ri, mi]], np.int32))
        sim.set_bots(np.zeros((1, 4), np.int32))
        sim.env_reset(0, 3)
        s0 = sim.env_snapshot(0)
        start = [(s0.u[k].x, s0.u[k].y) for k in range(4)]
        act = np.zeros((4, 4), np.int32)
        act[:, 1] = E["MV_FWD"]
        act[:, 2] = E["FC_TARGET"]
        for t in range(96):                                   # 4.8 s of running at the enemy gate
            sim.env_tick(0, act.reshape(-1), t % 2 == 0)
        s = sim.env_snapshot(0)
        assert all(math.hypot(s.u[k].x - start[k][0], s.u[k].y - start[k][1]) <= 4.0 + 1e-3 for k in range(4))
        for t in range(60):                                   # the gates open at 5 s
            sim.env_tick(0, act.reshape(-1), t % 2 == 0)
        s = sim.env_snapshot(0)
        assert max(math.hypot(s.u[k].x - start[k][0], s.u[k].y - start[k][1]) for k in range(4)) > 8.0
    finally:
        sim.close()


def test_honor_among_thieves_counts_the_partners_crits():
    a = Arena(("rogue", "mage", "warrior", "warrior"), debug=HIT | E["DBG_FORCE_CRIT"])
    a.place(0, -25.0, 10.0, 0.0)                         # the rogue far away, not attacking
    a.place(1, 0.0, 0.0, 0.0)
    a.place(2, 15.0, 0.0, math.pi)
    a.place(3, 25.0, -20.0, math.pi)
    assert a.snap().u[0].combo == 0
    a.act({0: (0, 0, 0, a.ts(0, 2)), 1: ("fire_blast", 0, 1, a.ts(1, 2))})   # the mage crits slot 2
    s = a.snap()
    assert s.u[0].combo == 1 and s.u[0].target == 2      # +1 on the rogue's current target
    a.close()


def test_honor_among_thieves_needs_a_hostile_selection():
    """The combo point goes on the rogue's current target (51699); with a friend selected nothing is added."""
    a = Arena(("rogue", "mage", "warrior", "warrior"), debug=HIT | E["DBG_FORCE_CRIT"])
    a.place(0, -25.0, 10.0, 0.0)
    a.place(1, 0.0, 0.0, 0.0)
    a.place(2, 15.0, 0.0, math.pi)
    a.place(3, 25.0, -20.0, math.pi)
    a.act({0: (0, 0, 0, a.ts(0, 1)), 1: ("fire_blast", 0, 1, a.ts(1, 2))})   # the rogue selects its mage
    s = a.snap()
    assert s.u[0].target == 1 and s.u[0].combo == 0
    a.close()
