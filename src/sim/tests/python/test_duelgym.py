"""Python-side tests: binding/ABI, ruleset compilation vs the researched paperdolls,
vectorized stepping, recorder round-trip. Run: python -m pytest tests/python -q"""
from __future__ import annotations

import ctypes as C
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))

from duelgym import core, recorder, ruleset  # noqa: E402

try:
    core.load_library()
    HAVE_DLL = True
except OSError:
    HAVE_DLL = False
needs_dll = pytest.mark.skipif(not HAVE_DLL, reason="duelcore library not built")


@pytest.fixture(scope="module")
def compiled():
    return ruleset.compile_ruleset()


@needs_dll
def test_abi_and_struct_sizes():
    lib = core.load_library()
    assert lib.duel_abi_version() == core.ABI_VERSION
    for which, st in core._SIZEOF_CHECKS:
        assert lib.duel_sizeof(which) == C.sizeof(st), st.__name__


@needs_dll
def test_enums_exported():
    E = core.enums()
    for name in ("SCHOOL_FROST", "SF_REQ_FACING", "AE_FOF", "PE_CAST", "DR_CTRL_ROOT", "BOT_MAGE", "EV_HEAL"):
        assert name in E


@needs_dll
def test_mage_sheet_matches_researched_paperdoll(compiled):
    """docs/research/mage.md paperdoll (Undead; Arcane Intellect + Ice Armor), AzerothCore stat code."""
    _, man, _ = compiled
    st = man.classes[man.class_index("mage")]["stats"]
    assert st["max_hp"] == 27103
    assert st["max_power"] == 19668
    assert st["spell_power"] == 3298
    assert st["spell_crit"] == pytest.approx(19.10, abs=0.01)
    assert st["spell_hit"] == pytest.approx(4.19, abs=0.01)
    assert st["spell_haste"] == pytest.approx(12.66, abs=0.01)
    assert st["armor"] == 5385
    assert st["dodge"] == pytest.approx(4.36, abs=0.01)
    assert st["mp5_not_casting"] / 5 == pytest.approx(19.97, abs=0.01)
    assert st["resilience"] == 1421


@needs_dll
def test_warrior_sheet_matches_researched_paperdoll(compiled):
    """docs/research/warrior.md paperdoll (Orc; both shouts, Battle Stance)."""
    R, man, _ = compiled
    i = man.class_index("warrior")
    st = man.classes[i]["stats"]
    assert st["max_hp"] == 38986
    assert st["attack_power"] == 5542
    assert st["melee_crit"] == pytest.approx(35.11, abs=0.01)
    assert st["melee_hit"] == pytest.approx(5.18, abs=0.01)
    assert st["expertise_pct"] == pytest.approx(2.25)
    assert st["armor_pen_pct"] == pytest.approx(14.29, abs=0.01)   # +10% in Battle Stance (stance aura)
    assert st["armor"] == 15944
    assert st["dodge"] == pytest.approx(5.49, abs=0.01)
    assert st["parry"] == pytest.approx(8.0)
    assert st["melee_crit_mult"] == pytest.approx(2.0 * 1.03 * 1.05, abs=1e-4)
    assert R.classes[i].dodge_red_pct == pytest.approx(2.0)
    assert st["resilience"] == 1444
    assert st["stun_dur_mult"] == pytest.approx(0.65)


@needs_dll
def test_compiled_spell_values(compiled):
    R, man, report = compiled
    rows = {r["spell"]: r for r in report}
    assert rows["Frostbolt"]["cast_ms"] == 2300 and rows["Frostbolt"]["range"] == "0-36"
    assert rows["Frostbolt"]["crit_mult"] == pytest.approx(2.09, abs=1e-3)
    assert rows["Frost Nova"]["cd_ms"] == 20000
    assert rows["Blink"]["cost"] == 665
    assert rows["Charge"]["cd_ms"] == 20000 and rows["Charge"]["range"] == "8-30"
    assert rows["Mortal Strike"]["dmg_mult"] == pytest.approx(1.21, abs=1e-4)
    assert rows["Mortal Strike"]["crit_mult"] == pytest.approx(2.392, abs=1e-3)
    assert rows["Overpower"]["cd_ms"] == 1000 and rows["Overpower"]["gcd_ms"] == 1000
    assert rows["Hamstring"]["cost"] == 7


@needs_dll
def test_vectorized_step_shapes_and_names(compiled):
    R, man, _ = compiled
    with core.DuelCore(R, num_envs=8, num_threads=2) as sim:
        names = sim.obs_names()
        assert len(names) == sim.obs_dim and len(set(names)) == len(names)
        obs, masks = sim.reset(3)
        assert obs.shape == (8, 2, sim.obs_dim) and masks.shape == (8, 2, core.MASK_DIM)
        assert np.all(masks[:, :, 0] == 1)
        rng = np.random.default_rng(0)
        for _ in range(200):
            acts = np.zeros((8, 2, 3), np.int32)
            for e in range(8):
                for a in range(2):
                    valid = np.flatnonzero(masks[e, a])
                    acts[e, a] = [rng.choice(valid), rng.integers(0, 9), rng.integers(0, 3)]
            obs, masks, rew, done, trunc, term, st = sim.step(acts)
            assert np.isfinite(obs).all() and np.isfinite(rew).all()


@needs_dll
def test_rewards_zero_sum_with_bots(compiled):
    R, man, _ = compiled
    E = core.enums()
    with core.DuelCore(R, num_envs=64, num_threads=4) as sim:
        sim.set_matchups(np.tile([man.class_index("mage"), man.class_index("warrior")], (64, 1)))
        sim.set_bots(np.tile([E["BOT_MAGE"], E["BOT_WARRIOR"]], (64, 1)))
        sim.reset(1)
        finished = 0
        for _ in range(3000):
            _, _, rew, done, _, _, st = sim.step(None)
            if done.any():
                d = done.astype(bool)
                w = st["winner"][d]
                r = rew[d]
                assert np.all((w == 0) == (r[:, 0] > 0)) and np.all((w == 1) == (r[:, 1] > 0))
                finished += int(d.sum())
        assert finished > 64


@needs_dll
def test_recorder_roundtrip(tmp_path, compiled):
    R, man, _ = compiled
    rec = recorder.record_duel(R, man, ("mage", "warrior"), seed=5, path=tmp_path / "r.jsonl")
    back = recorder.read_replay(tmp_path / "r.jsonl")
    assert back["header"]["format"] == "duel-replay/1"
    assert len(back["frames"]) == len(rec["frames"]) == back["trailer"]["ticks"] + 1
    assert back["trailer"]["winner"] in (0, 1, 2, 3)
    json.dumps(back["trailer"]["breakdown"])


@needs_dll
def test_icon_names_reach_manifest_and_replay_header(compiled):
    """Icon names are identifiers like spell ids (the images stay in the gitignored icons/ folder): every
    spell, visible aura and class has one, and the compiler and the recorder pass them through."""
    R, man, report = compiled
    for e in man.spells + [a for a in man.auras if not a["hidden"]] + man.classes:
        assert re.fullmatch(r"[a-z0-9_]+", e["icon"]), e
    assert man.spells[man.spell_index("frostbolt")]["icon"] == "spell_frost_frostbolt02"
    assert [r["icon"] for r in report] == [s["icon"] for s in man.spells]
    h = recorder.record_duel(R, man, ("mage", "warrior"), seed=5)["header"]
    assert [u["icon"] for u in h["units"]] == ["classicon_mage", "classicon_warrior"]
    assert [s["icon"] for s in h["spells"]] == [s["icon"] for s in man.spells]
    assert [a["icon"] for a in h["auras"]] == [a["icon"] for a in man.auras]


def test_spell_mods_follow_apply_spell_mod():
    """Player::ApplySpellMod: flat sums, percents add (damage multiplies), cast/duration/cost flat first."""
    from duelgym.ruleset import _combine_mods
    assert _combine_mods(15000, "cooldown_ms", [{"add": 5000}, {"mul": 0.93}]) == pytest.approx(18950)
    assert _combine_mods(3000, "cast_ms", [{"add": -500}, {"mul": 0.9}]) == pytest.approx(2250)
    assert _combine_mods(1.0, "dmg_mult", [{"mul": 1.1}, {"mul": 1.1}]) == pytest.approx(1.21)
    assert _combine_mods(100.0, "effects.1.radius", [{"mul": 1.1}, {"mul": 1.2}]) == pytest.approx(130.0)
    assert _combine_mods(500, "cost", [{"add": -600}]) == 0
    assert _combine_mods([10, 20], "effects.0.base", [{"add": 5}]) == [15, 25]


@needs_dll
def test_random_rollouts_are_training_safe(compiled):
    """Fuzz: random masked actions in every matchup keep observations finite and bounded, masks valid,
    rewards zero-sum at episode ends, and episode stats consistent (pre-training sanity check)."""
    R, man, _ = compiled
    n = 256
    rng = np.random.default_rng(3)
    sim = core.DuelCore(R, num_envs=n, num_threads=4, shaping_hp_coef=0.0)
    try:
        nc = len(man.classes)
        sim.set_matchups(np.array([[i % nc, (i // nc) % nc] for i in range(n)], np.int32))
        obs, masks = sim.reset(11)
        ended = 0
        for _ in range(1500):
            assert masks[:, :, 0].all(), "'no ability' must always be allowed"
            act = np.zeros((n, 2, 3), np.int32)
            for e in range(n):
                for a in range(2):
                    allowed = np.flatnonzero(masks[e, a])
                    act[e, a, 0] = rng.choice(allowed) if rng.random() < 0.5 else 0
            act[:, :, 1] = rng.integers(0, core.N_MOVE, (n, 2))
            act[:, :, 2] = rng.integers(0, core.N_FACE, (n, 2))
            obs, masks, rew, done, trunc, term, st = sim.step(act)
            assert np.isfinite(obs).all() and np.abs(obs).max() < 10.0
            assert np.isfinite(rew).all()
            d = done.astype(bool)
            if d.any():
                ended += int(d.sum())
                assert np.isfinite(term[d]).all()
                win = st["winner"][d]
                assert np.isin(win, [0, 1, 2]).all()
                decided = win < 2
                assert np.allclose(rew[d][decided].sum(axis=1), 0.0), "wins and losses are zero-sum"
        assert ended > 0
    finally:
        sim.close()


@needs_dll
def test_hp_shaping_sums_to_zero_over_an_episode(compiled):
    """phi(terminal) = 0: an episode's rewards add up to the outcome alone, so the shaping cannot make a
    timeout with an HP lead (or a slow loss) better than fighting."""
    R, man, _ = compiled
    n = 64
    E = core.enums()
    sim = core.DuelCore(R, num_envs=n, num_threads=4, shaping_hp_coef=0.5)
    try:
        nc = len(man.classes)
        mu = np.array([[i % nc, (i // nc) % nc] for i in range(n)], np.int32)
        sim.set_matchups(mu)
        sim.set_bots(np.array([[E["BOT_" + man.classes[a]["class"].upper()], E["BOT_" + man.classes[b]["class"].upper()]]
                               for a, b in mu], np.int32))
        sim.reset(5)
        total = np.zeros((n, 2))
        checked = 0
        cfg = sim.cfg
        for _ in range(cfg.max_ticks // cfg.frame_skip + 2):
            obs, masks, rew, done, trunc, term, st = sim.step(None)
            total += rew
            d = done.astype(bool)
            for e in np.flatnonzero(d):
                w = int(st["winner"][e])
                want = {0: (cfg.reward_win, cfg.reward_loss), 1: (cfg.reward_loss, cfg.reward_win),
                        2: (cfg.reward_timeout, cfg.reward_timeout)}.get(w, (cfg.reward_loss, cfg.reward_loss))
                assert total[e] == pytest.approx(want, abs=1e-4)
                checked += 1
            total[d] = 0.0
        assert checked >= n
    finally:
        sim.close()


@needs_dll
def test_the_observation_does_not_reveal_the_slot(compiled):
    """Mirror the two duellists around the duel flag: their observations may differ only in absolute
    positions. Any other difference (such as orbs always listed in the same order) tells the shared
    policy which slot it plays, and self-play then learns slot-specific strategies."""
    import math
    R, man, _ = compiled
    allowed = {"geo.self_x", "geo.self_y", "geo.self_edge", "geo.enemy_x", "geo.enemy_y", "geo.enemy_edge"}
    for cls in range(len(man.classes)):
        sim = core.DuelCore(R, num_envs=1)
        try:
            sim.set_matchups(np.array([[cls, cls]], np.int32))
            sim.set_bots(np.zeros((1, 2), np.int32))
            sim.env_reset(0, 9)
            s = sim.env_snapshot(0)
            fx, fy = s.flag_x, s.flag_y
            ang = math.atan2(s.u[1].y - s.u[0].y, s.u[1].x - s.u[0].x)
            sim.env_place(0, 0, fx - 6 * math.cos(ang), fy - 6 * math.sin(ang), ang)
            sim.env_place(0, 1, fx + 6 * math.cos(ang), fy + 6 * math.sin(ang), ang + math.pi)
            names = sim.obs_names()
            obs, masks = sim.env_obs(0)
            diff = {n for i, n in enumerate(names) if abs(obs[0][i] - obs[1][i]) > 1e-3}
            assert diff <= allowed, sorted(diff - allowed)
            assert (masks[0] == masks[1]).all()
        finally:
            sim.close()
