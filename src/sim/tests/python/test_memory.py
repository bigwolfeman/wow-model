"""ABI 8: what a player remembers (last sighting, an enemy cooldown tracker, recent health), the spell-queue
mask, the arena gate opening, Blink against pillars, the end-of-fight reward bonuses and the training
randomization."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_arena import Arena, PillarArena  # noqa: E402
from test_kits import E, HIT, MAN, R, Duel, core  # noqa: E402


def obs_of(sim, unit, env=0):
    obs, masks = sim.env_obs(env)
    names = sim.obs_names()
    return {n: float(obs[unit][i]) for i, n in enumerate(names)}, masks[unit]


def test_a_queued_request_needs_everything_but_the_timing():
    d = Duel("rogue", "warrior", d=3.0)
    assert d.press(0, "sinister_strike")[0] is None            # 1 s GCD, the rogue is not stealthed
    d.tick(14)                                                  # 300 ms of GCD left: inside the 400 ms window
    assert 0 < d.snap().u[0].gcd_ms <= 400
    _, mask = obs_of(d.sim, 0)
    for key in ("ambush", "garrote", "cheap_shot"):             # need stealth: never legal here
        assert mask[d.slot(0, key)] == 0, key
    assert mask[d.slot(0, "hemorrhage")] == 1                   # only the GCD is missing: queueable
    d.close()


def test_the_cooldown_tracker_notes_seen_casts_only():
    d = Duel("mage", "warrior", d=10.0)
    assert d.press(1, "retaliation")[0] is None
    o, _ = obs_of(d.sim, 0)
    j = d.slot(1, "retaliation") - 1
    assert o[f"mem.enemy.cd[{j}]"] > 0.99                       # just used: a full cooldown ahead
    rk = d.slot(1, "recklessness") - 1                         # the shared 12 s category is seen too
    assert 0.0 < o[f"mem.enemy.cd[{rk}]"] < 0.05
    assert all(o[f"mem.enemy.cd[{k}]"] == 0.0 for k in range(32) if k not in (j, rk))
    d.tick(200)                                                 # 10 s later the tracker counts down
    o, _ = obs_of(d.sim, 0)
    assert 0.9 < o[f"mem.enemy.cd[{j}]"] < 0.99
    d.close()
    # a rogue's Sprint in stealth, out of sight, stays unknown
    d = Duel("mage", "rogue", d=20.0)
    assert d.press(1, "stealth")[0] is None
    d.tick(4)
    o, _ = obs_of(d.sim, 0)
    assert o["enemy.visible"] == 0.0
    assert d.press(1, "sprint")[0] is None
    o, _ = obs_of(d.sim, 0)
    assert o[f"mem.enemy.cd[{d.slot(1, 'sprint') - 1}]"] == 0.0
    d.close()


def test_the_last_sighting_is_remembered_while_the_enemy_is_hidden():
    d = Duel("warrior", "rogue", d=10.0)
    d.tick(1)                                                   # a tick: the sighting at the placed spot
    o, _ = obs_of(d.sim, 0)
    assert o["mem.enemy.seen"] == 1.0 and o["mem.enemy.seen_ago"] == 0.0
    assert d.press(1, "stealth")[0] is None
    d.tick(40)                                                  # 2 s in stealth, 10 yd away: unseen
    d.sim.env_place(0, 1, -12.0, 5.0, 0.0)                      # it moves; the memory does not
    d.tick(2)
    o, _ = obs_of(d.sim, 0)
    assert o["enemy.visible"] == 0.0 and o["geo.dist"] == 0.0   # the live block is hidden ...
    assert o["mem.enemy.seen"] == 1.0                           # ... the memory is not
    assert 0.05 < o["mem.enemy.seen_ago"] < 0.1                 # about 2 s of 30
    assert abs(o["mem.enemy.last_dist"] - 10.0 / 40.0) < 0.01   # where it vanished
    assert o["mem.enemy.last_cos"] > 0.99
    assert o["mem.enemy.last_hp"] == 1.0
    d.close()


def test_recent_health_changes():
    d = Duel("mage", "warrior", d=10.0)
    for _ in range(12):                                         # 1.2 s of nothing
        d.act()
        d.tick(1)
    o, _ = obs_of(d.sim, 1)
    assert o["mem.self.hp_d1"] == 0.0 and o["mem.self.hp_d3"] == 0.0
    assert d.press(0, "fire_blast")[0] is None                 # instant damage
    d.tick(1)
    o, _ = obs_of(d.sim, 1)
    assert o["mem.self.hp_d1"] < 0.0 and o["mem.self.hp_d3"] < 0.0   # the warrior lost health just now
    o0, _ = obs_of(d.sim, 0)
    assert o0["mem.enemy.hp_d1"] == o["mem.self.hp_d1"]          # and its enemy sees the same change
    for _ in range(15):                                         # 1.5 s later the 1 s window is clean again
        d.act()
        d.tick(1)
    o, _ = obs_of(d.sim, 1)
    assert o["mem.self.hp_d1"] == 0.0 and o["mem.self.hp_d3"] < 0.0
    d.close()


def test_the_gates_strip_short_buffs_and_keep_stealth():
    sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=5000, flag_out_radius=0.0, orb_spawn_ms=0,
                        mode=E["MODE_ARENA"], arena_radius=30.0, arena_start_dist=40.0)
    try:
        ri, mi = MAN.class_index("rogue"), MAN.class_index("mage")
        sim.set_matchups(np.array([[ri, mi, ri, mi]], np.int32))
        sim.set_bots(np.zeros((1, 4), np.int32))
        sim.env_reset(0, 3)
        rs, ms = MAN.classes[ri]["slots"], MAN.classes[mi]["slots"]
        act = np.zeros((4, 4), np.int32)
        act[0, 0] = rs.index("stealth") + 1
        act[1, 0] = ms.index("icy_veins") + 1
        sim.env_tick(0, act.reshape(-1), True)
        act[:] = 0
        sim.env_tick(0, None, False)

        def keys(u):
            s = sim.env_snapshot(0).u[u]
            return {MAN.auras[s.auras[i].def_]["key"] for i in range(s.n_auras)}
        assert any("icy_veins" in k for k in keys(1))
        assert any("stealth" in k for k in keys(0))
        for t in range(110):                                    # past the 5 s preparation
            sim.env_tick(0, act.reshape(-1), t % 2 == 0)
        assert not any("icy_veins" in k for k in keys(1))       # a 20 s buff does not reach the fight
        assert any("stealth" in k for k in keys(0))             # Stealth is permanent: it does
        s = sim.env_snapshot(0)
        assert s.u[1].power == s.u[1].max_power                 # ResetAllPowers
    finally:
        sim.close()


def test_blink_stops_at_a_pillar():
    a = PillarArena(("mage", "rogue", "warrior", "mage"))
    px, py, pr = a.pillars[0]
    d = math.hypot(px, py)
    ux, uy = px / d, py / d
    a.place(0, px - ux * 6.0, py - uy * 6.0, math.atan2(uy, ux))   # 6 yd in front of the pillar, facing it
    a.place(1, -30.0, -30.0, 0.0)
    a.place(2, 30.0, 30.0, 0.0)
    a.place(3, 30.0, -30.0, 0.0)
    a.act({0: ("blink", 0, 0, 0)})
    s = a.snap().u[0]
    gap = math.hypot(s.x - px, s.y - py)
    assert gap >= pr - 1e-3                                     # not inside the stone
    assert (s.x - px) * ux + (s.y - py) * uy < 0                # still on the near side
    a.close()


def test_the_end_of_fight_bonuses():
    n = 4 * len(MAN.classes) ** 2   # every pairing 4 times (ABI 10: 4 classes)
    sim = core.DuelCore(R, num_envs=n, num_threads=2, reward_win_hp=0.2, reward_win_fast=0.3)
    try:
        nc = len(MAN.classes)
        mu = np.array([(a, b) for a in range(nc) for b in range(nc)] * (n // (nc * nc)), np.int32)
        sim.set_matchups(mu)
        bots = np.array([[E["BOT_" + MAN.classes[a]["class"].upper()], E["BOT_" + MAN.classes[b]["class"].upper()]]
                         for a, b in mu], np.int32)
        sim.set_bots(bots)
        sim.reset(11)
        hp = sim.obs_names().index("self.hp")
        checked = 0
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            obs, masks, rew, done, trunc, tobs, st = sim.step(None)
            for e in np.flatnonzero(done):
                w = int(st["winner"][e])
                if w > 1:
                    continue
                left = 1.0 - st["ticks"][e] / sim.cfg.max_ticks
                hw = tobs[e, w, hp]
                assert abs(rew[e, w] - (1.0 + 0.2 * hw + 0.3 * left)) < 1e-4
                assert abs(rew[e, 1 - w] - (-1.0 - 0.2 * hw)) < 1e-4
                checked += 1
            if checked >= 40:
                break
        assert checked >= 40
    finally:
        sim.close()


def test_randomized_starts_only_when_asked():
    def starts(**kw):
        nc = len(MAN.classes)
        sim = core.DuelCore(R, num_envs=4 * nc * nc, num_threads=2, **kw)
        sim.set_matchups(np.array([(a, b) for a in range(nc) for b in range(nc)] * 4, np.int32))
        sim.reset(5)
        snaps = [sim.env_snapshot(i) for i in range(4 * nc * nc)]
        sim.close()
        return snaps
    base = {c: MAN.classes[c] for c in range(len(MAN.classes))}
    plain = starts()
    rand = starts(rand_stat_pct=0.1, rand_cd_prob=1.0)
    hp_plain = [s.u[k].max_hp for s in plain for k in range(2)]
    hp_rand = [s.u[k].max_hp for s in rand for k in range(2)]
    assert len(set(round(h) for h in hp_rand)) > len(set(round(h) for h in hp_plain))
    for s, s0 in zip(rand, plain):
        for k in range(2):
            assert 0.9 - 1e-4 <= s.u[k].max_hp / s0.u[k].max_hp <= 1.1 + 1e-4
            assert all(c == 0 for c in s0.u[k].cd_ms)                # the plain game starts with nothing used
    used = sum(1 for s in rand for k in range(2) for c in s.u[k].cd_ms if c > 0)
    assert used > 0
    assert base                                                       # (class table loaded)


def test_the_health_history_counts_time_not_decisions():
    """ABI 16: hp_d1 / hp_d3 look back 1 s and 3 s of game time at any decision rate: 10 / 30 decisions at 100 ms
    decisions (upstream), 20 / 60 at 50 ms (20 Hz, our default), 30 / 91 at 33 ms. A decision period whose 3 s window
    does not fit the history is refused."""
    import pytest
    for tick_ms, fs, (b1, b3) in ((50, 2, (10, 30)), (50, 1, (20, 60)), (33, 1, (30, 91))):
        sim = core.DuelCore(R, num_envs=1, num_threads=1, tick_ms=tick_ms, frame_skip=fs, max_ticks=100000)
        try:
            sim.set_matchups(np.array([[MAN.class_index("warrior"), MAN.class_index("mage")]], np.int32))
            sim.set_bots(np.array([[E["BOT_WARRIOR"], E["BOT_MAGE"]]], np.int32))
            names = sim.obs_names()
            ih, i1, i3 = names.index("self.hp"), names.index("mem.self.hp_d1"), names.index("mem.self.hp_d3")
            obs, _ = sim.reset(7)
            hp, d1, d3 = [obs[0, :, ih].copy()], [obs[0, :, i1].copy()], [obs[0, :, i3].copy()]
            for _ in range(400):
                obs, _, _, done, _, _, _ = sim.step(np.zeros((1, 2, core.N_ACT), np.int32))
                if done[0]:
                    break
                hp.append(obs[0, :, ih].copy())
                d1.append(obs[0, :, i1].copy())
                d3.append(obs[0, :, i3].copy())
        finally:
            sim.close()
        hp, d1, d3 = np.array(hp), np.array(d1), np.array(d3)
        k = np.arange(b3, len(hp))
        assert len(k) > 20 and (hp[k] != hp[k - b3]).any()           # the fight changed health inside the window
        assert np.array_equal(d1[k], np.clip(hp[k] - hp[k - b1], -1, 1))
        assert np.array_equal(d3[k], np.clip(hp[k] - hp[k - b3], -1, 1))
    with pytest.raises(ValueError, match="health history"):
        core.DuelCore(R, num_envs=1, tick_ms=10, frame_skip=1)
