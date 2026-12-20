"""The arena policy (python/train_arena.py): a target slot first (ABI 9: the unit's frame of six slots, enemies 0-2,
itself, allies 0-1; only slots whose mask row allows a selection), then an ability allowed by THAT slot's mask row,
log-probabilities that score the sampled action again, and the engine's action order. Also the --teams pool, the
comp names and the per-team statistics for 3v3."""
from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kits import E, MAN, R, core  # noqa: E402
import train_arena as ta  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from trainer_overrides import common  # noqa: E402


def _sim(n=32, comp=("rogue", "mage", "rogue", "mage")):
    U = len(comp)
    sim = core.DuelCore(R, num_envs=n, num_threads=2, mode=E["MODE_ARENA"], team_size=U // 2, arena_radius=40.0,
                        arena_start_dist=66.0, flag_out_radius=0.0, countdown_ms=0)
    c = np.array([[MAN.class_index(k) for k in comp]] * n, np.int32)
    sim.set_matchups(c)
    return sim, c


@pytest.mark.parametrize("comp", [("rogue", "mage", "rogue", "mage"),
                                  ("rogue", "mage", "warrior", "warrior", "mage", "rogue")])
def test_targets_masks_and_log_probs(comp):
    torch.manual_seed(0)
    sim, cl = _sim(16, comp)
    U = len(comp)
    try:
        names = sim.obs_names()
        pol = ta.make_policy_for(names, R, 64, "cpu")
        obs, masks = sim.reset(1)
        n = cl.shape[0]
        for _ in range(40):
            o = torch.as_tensor(obs).view(n * U, -1)
            m = torch.as_tensor(masks).bool().view(n * U, core.N_TARGETS, -1)
            c = torch.as_tensor(cl).long().view(-1)
            with torch.no_grad():
                act, logp, _, _ = pol.act(o, c, m)
                _, logp2, _, _ = pol.act(o, c, m, action=act)
            assert torch.allclose(logp, logp2, atol=1e-5)
            tg, ab = act[:, 0], act[:, 1]
            assert m[torch.arange(n * U), tg, 0].all()          # only selectable slots
            row = m[torch.arange(n * U), tg]
            real = ab < core.MASK_DIM                          # STOP is the policy-only extra action
            assert row[torch.arange(n * U)[real], ab[real]].all()
            ea = ta.env_action(act)
            assert (ea[:, 3] == tg).all() and (ea[:, 2] == act[:, 3]).all()
            obs, masks, *_ = sim.step(ea.view(n, U, 4).numpy().astype(np.int32))
    finally:
        sim.close()


def test_unselectable_slots_are_never_chosen():
    sim, cl = _sim(4)
    try:
        names = sim.obs_names()
        pol = ta.make_policy_for(names, R, 32, "cpu")
        obs, masks = sim.reset(2)
        o = torch.as_tensor(obs).view(16, -1)
        m = torch.as_tensor(masks).bool().view(16, core.N_TARGETS, -1).clone()
        m[:, 0, :] = False                                     # enemy 0 dead (or unseen) for everyone
        c = torch.as_tensor(cl).long().view(-1)
        for _ in range(20):
            act, _, _, _ = pol.act(o, c, m)
            assert (act[:, 0] != 0).all()
            assert (act[:, 0] != 2).all() and (act[:, 0] != 5).all()   # a 2v2's empty slots
    finally:
        sim.close()


def test_the_chosen_slots_class_reaches_the_ability_head():
    """The ability head sees the class of the unit in the chosen slot (mixed comps put different classes there)."""
    sim, _ = _sim(1)
    try:
        names = sim.obs_names()
        idx = ta.slot_class_indices(names, int(R.n_classes))
        assert len(idx) == core.N_TARGETS * int(R.n_classes)
        assert names[idx[0]] == "enemy0.class[0]" and names[idx[3 * int(R.n_classes)]] == "self.class[0]"
        assert names[idx[-1]] == f"ally1.class[{int(R.n_classes) - 1}]"
        pol = ta.make_policy_for(names, R, 32, "cpu")
        assert pol.use_slot_cls and pol.tg_cls.weight.shape == (32, int(R.n_classes))
    finally:
        sim.close()


def test_a_1024_policy_builds_and_acts():
    sim, cl = _sim(2, ("rogue", "mage", "warrior", "warrior", "mage", "rogue"))
    try:
        pol = ta.make_policy_for(sim.obs_names(), R, 1024, "cpu")
        obs, masks = sim.reset(3)
        act, logp, ent, v = pol.act(torch.as_tensor(obs).view(12, -1), torch.as_tensor(cl).long().view(-1),
                                    torch.as_tensor(masks).bool().view(12, core.N_TARGETS, -1))
        assert act.shape == (12, 4) and torch.isfinite(logp).all() and torch.isfinite(v).all()
        assert sum(p.numel() for p in pol.parameters()) > 4_000_000
    finally:
        sim.close()


def test_league_opponents_act_through_the_stacked_path():
    """OpponentSlots / StackedActors evaluate several opponent models in one vmap call: the 6-slot policy (with its
    slot-class gather) must work there and only pick what the masks allow."""
    from duelgym.league import OpponentSlots
    from duelgym.sampling import StackedActors
    comp = ("rogue", "mage", "warrior", "warrior", "mage", "rogue")
    sim, cl = _sim(8, comp)
    try:
        names = sim.obs_names()
        slots = OpponentSlots(lambda: ta.make_policy_for(names, R, 32, "cpu"), 2, 8, np.arange(4, 8), [3, 4, 5], 6, "cpu")
        torch.manual_seed(1)
        for j in range(2):
            slots.load(j, f"o{j}", ta.make_policy_for(names, R, 32, "cpu").state_dict())
        assert slots.stack.ok and StackedActors.STACK
        obs, masks = sim.reset(4)
        o = torch.as_tensor(obs).view(48, -1)
        m = torch.as_tensor(masks).bool().view(48, core.N_TARGETS, -1)
        c = torch.as_tensor(cl).long().view(-1)
        act = torch.zeros((48, 4), dtype=torch.long)
        out = slots.act(act, o, c, m).view(8, 6, 4)
        assert (out[:4] == 0).all() and (out[4:, :3] == 0).all()       # the learner rows untouched
        rows = out[4:, 3:].reshape(-1, 4)
        mm = m.view(8, 6, core.N_TARGETS, -1)[4:, 3:].reshape(-1, core.N_TARGETS, m.shape[-1])
        assert mm[torch.arange(len(rows)), rows[:, 0], 0].all()
        real = rows[:, 1] < core.MASK_DIM
        assert mm[torch.arange(len(rows))[real], rows[real, 0], rows[real, 1]].all()
        assert slots.stack.ok                                            # no fallback to the loop
    finally:
        sim.close()


def test_comps_teams_and_names():
    rm = ta.parse_comps("rogue+mage:warrior+mage", MAN)
    assert rm == [(MAN.class_index("rogue"), MAN.class_index("mage"), MAN.class_index("warrior"), MAN.class_index("mage"))]
    three = ta.parse_comps("rogue+mage+warrior:rogue+mage+warrior", MAN)
    assert len(three[0]) == 6 and ta.comp_name(MAN, three[0]) == "rogue+mage+warrior_vs_rogue+mage+warrior"
    with pytest.raises(SystemExit):
        ta.parse_comps("rogue+mage:rogue+mage+warrior", MAN)
    with pytest.raises(SystemExit):
        ta.parse_comps("rogue+mage:rogue+mage,rogue+mage+warrior:rogue+mage+warrior", MAN)
    teams = ta.parse_teams("rogue+mage,warrior+mage,warrior+rogue", MAN)
    assert len(teams) == 3 and ta.team_name(MAN, teams[1]) == "warrior+mage"


def test_play_stats_use_the_other_team_in_3v3():
    ps = ta.PlayStats(MAN, 50)
    st = np.zeros(1, core.EP_STATS_DTYPE)
    st["ticks"][0] = 1200                                       # 60 s
    st["n_units"][0] = 6
    st["cls"][0][:6] = [0, 1, 2, 0, 1, 2]
    st["loc_ms"][0][:6] = [0, 0, 0, 3000, 6000, 9000]           # team 1 controlled 6 s on average
    st["heal_done"][0][:6] = [600, 0, 0, 0, 0, 0]
    st["dmg_done"][0][:6] = [600, 300, 100, 0, 0, 0]               # team 1 dealt nothing: no share there
    st["alive_ms"][0][:6] = [55000] * 3 + [20000] * 3
    st["engaged_ms"][0][:6] = [55000, 27500, 11000, 20000, 20000, 0]
    st["stealth_ms"][0][:6] = [0, 0, 22000, 0, 0, 10000]
    st["ahead_ms"][0][:6] = [35000, 35000, 35000, 0, 0, 0]          # team 0 ahead after team 1's first death
    st["ahead_engaged_ms"][0][:6] = [35000, 7000, 0, 0, 0, 0]
    st["ahead_stealth_ms"][0][:6] = [0, 0, 14000, 0, 0, 0]
    ps.add(st, [0])
    s = ps.summary()
    key = MAN.classes[0]["key"]
    assert s[f"play/{key}/enemy_loc_pct"] == pytest.approx(100.0 * (6.0 + 0.0) / 2 / 60.0, abs=0.01)
    assert s[f"play/{key}/heal_per_min"] == pytest.approx(300.0, abs=0.1)   # 600 over the two mages' 2 minutes
    k1, k2 = MAN.classes[1]["key"], MAN.classes[2]["key"]
    assert s[f"play/{key}/dmg_share"] == 60.0 and s[f"play/{k1}/dmg_share"] == 30.0 and s[f"play/{k2}/dmg_share"] == 10.0
    assert s[f"play/{key}/engaged_pct"] == 100.0                     # (55 + 20) / (55 + 20) s
    assert s[f"play/{k1}/engaged_pct"] == pytest.approx(100.0 * 47.5 / 75.0, abs=0.01)
    assert s[f"play/{k2}/stealth_pct"] == pytest.approx(100.0 * 32.0 / 75.0, abs=0.01)   # the lazy rogue
    assert s[f"play/{k1}/ahead_engaged_pct"] == 20.0 and s[f"play/{k2}/ahead_stealth_pct"] == 40.0
    team0 = ta.team_name(MAN, (0, 1, 2))                          # (a mirror: both teams share the comp's rows)
    assert s[f"play/{team0}/{k2}/stealth_pct"] == pytest.approx(100.0 * 32.0 / 75.0, abs=0.01)
    assert s[f"play/{team0}/{k2}/dmg_share"] == 10.0
    pairs = ps.pairs()
    assert pairs[f"{team0}_vs_{team0}"][k2]["ahead_stealth_pct"] == 40.0
    assert "dmg_share" not in ta.lazy_summary([(float("nan"), float("nan"), 0, 0, 0, 0, 0, 0)])


def test_the_pool_draws_both_teams_per_episode(tmp_path):
    """--teams: every episode of every env draws both teams from the pool; the engine plays the drawn classes and
    the statistics report them (st["cls"])."""
    teams = ta.parse_teams("rogue+mage,warrior+mage,warrior+rogue", MAN)
    rng = np.random.default_rng(0)
    n = 24
    sim = core.DuelCore(R, num_envs=n, num_threads=2, mode=E["MODE_ARENA"], team_size=2, arena_radius=40.0,
                        arena_start_dist=66.0, flag_out_radius=0.0, countdown_ms=0, max_ticks=200)

    def draw(k):
        return np.array([teams[a] + teams[b] for a, b in rng.integers(len(teams), size=(k, 2))], np.int32)
    try:
        cur = draw(n)
        sim.set_matchups(cur)
        sim.set_bots(np.full((n, 4), E["BOT_RANDOM"], np.int32))
        sim.reset(5)
        nxt = draw(n)
        sim.set_matchups(nxt)
        seen = set()
        for _ in range(600):
            *_, done, _, _, st = sim.step(None)
            for e in np.flatnonzero(done):
                assert tuple(st["cls"][e][:4]) == tuple(cur[e])   # the finished episode's classes
                cur[e] = nxt[e]
                seen.add(tuple(cur[e]))
            if done.any():
                f = np.flatnonzero(done)
                nxt[f] = draw(len(f))
                sim.set_matchups(nxt)
            for e in range(n):
                assert tuple(sim.env_snapshot(e).u[k].cls for k in range(4)) == tuple(cur[e])
        assert len(seen) >= 6                                  # mixed and mirror pairs both appear
    finally:
        sim.close()


def test_sim_kw_and_rules_from_flags():
    ns = argparse.Namespace(threads=2, arena_radius=40.0, start_dist=66.0, countdown_ms=5000, pillars=4, team_size=3,
                            arena_heal_done=-10.0, damp=True, damp_start=5.0, damp_rate=2.0, damp_step=20.0,
                            damp_max=50.0)
    kw = ta.sim_kw_of(ns)
    assert kw["team_size"] == 3 and kw["dampening"] == 1 and kw["damp_rate_pct"] == 2.0 and kw["damp_max_pct"] == 50.0
    sim = ta.make_sim(R, ns, 2)
    try:
        assert sim.units == 6 and sim.cfg.arena_heal_done_pct == -10.0 and sim.cfg.dampening == 1
        assert sim.cfg.damp_step_s == 20.0 and sim.masks.shape == (2, 6, 6, core.MASK_DIM)
    finally:
        sim.close()


def test_the_ability_floor_lifts_only_reset_abilities_below_it():
    """--ab-floor: max(0, log eps - log p) averaged over the castable reset abilities, "no ability" and STOP aside. A
    reset ability's log p is its offset minus log(1 + the reset offsets' summed exp) (ability_logits), so one at
    p ~ 1e-13 gets a constant push of 1 / (floored abilities) on its offset, where an entropy bonus would push ~p; the
    ordinary abilities' logits feel nothing, however low (ability 1 here), and neither do illegal ones or STOP."""
    n_ab = core.MASK_DIM + 1
    mask = torch.zeros(2, n_ab, dtype=torch.bool)
    mask[:, [0, 1, 2, 3, core.MASK_DIM]] = True          # no ability, three abilities, STOP
    rel = torch.zeros(2, n_ab, dtype=torch.bool)
    rel[:, [2, 3]] = True                                 # abilities 2 and 3 were reset
    raw = torch.zeros(2, n_ab)
    raw[:, 1] = -80.0                                     # an ordinary ability far below the floor: not floored
    raw[:, 2] = math.log(1e-2)                            # reset ability 2 is above the floor
    raw[0, 3] = -30.0                                     # row 0: reset ability 3 is below it
    raw[1, 3] = math.log(1e-2)
    raw[:, 5] = -80.0                                     # an illegal ability
    raw.requires_grad_(True)
    f = ta.ability_floor(ta.ability_logits(raw, rel, mask), mask & rel, 1e-3)
    z = 1 + 1e-2 + math.exp(-30.0)
    lp3 = -30.0 - math.log(z)
    assert f[0].item() == pytest.approx((math.log(1e-3) - lp3) / 2, rel=1e-5) and f[1].item() == 0.0
    f.sum().backward()
    g = raw.grad
    assert g[0, 3].item() == pytest.approx(-0.5, rel=1e-5)          # gradient descent raises the low offset
    assert g[0, 2].item() == pytest.approx(0.5 * 1e-2 / z, rel=1e-3)  # the other reset one shares its normaliser
    assert g[0, [0, 1, 5, core.MASK_DIM]].abs().max() < 1e-6 and g[1].abs().max() < 1e-6   # nothing else moves


def test_a_reset_ability_never_pushes_the_other_logits():
    """2026-10-11's collapse: with the reset abilities' normaliser detached, every try of a reset ability gave the
    other abilities' logits a gradient as large as an ordinary action's, all in the direction that raises them
    together, which changes no probability. PPO pushed the torso that way on each try, never satisfied, and three of
    four runs fell to 0 wins against the bots. Exact gradients: a log-probability's gradient sums to zero over the
    ordinary logits, and a reset ability's log-probability (and the entropy's reset part) does not depend on them."""
    torch.manual_seed(0)
    n_ab, B = core.MASK_DIM + 1, 512
    mask = torch.rand(B, n_ab) < 0.6
    mask[:, 0] = True                                     # "no ability" is always castable
    rel = torch.zeros(B, n_ab, dtype=torch.bool)
    rel[:, [3, 7, 9]] = True
    raw = torch.randn(B, n_ab) * 8                        # policies this sure of themselves (logits ~±20)
    raw[:, [3, 7, 9]] = math.log(1e-3 / (1 - 1e-3))
    raw.requires_grad_(True)
    lp = torch.log_softmax(ta.ability_logits(raw, rel, mask), -1)
    ordinary = mask & ~rel
    a = torch.where(ordinary, lp, torch.full_like(lp, -1e30)).argmax(-1)   # the favoured ordinary ability
    has_r = (mask & rel).any(-1)
    r = torch.where(mask & rel, torch.rand_like(lp), torch.full_like(lp, -1.0)).argmax(-1)
    g_a, = torch.autograd.grad(lp.gather(1, a.view(-1, 1)).sum(), raw, retain_graph=True)
    g_r, = torch.autograd.grad(lp.gather(1, r.view(-1, 1))[has_r].sum(), raw, retain_graph=True)
    p = lp.exp()
    g_h, = torch.autograd.grad(-(p * lp.clamp(min=-1e4)).sum(), raw)
    assert (g_a * ordinary).sum(-1).abs().max() < 1e-5 and (g_a * ordinary).abs().sum(-1).mean() > 0.01
    assert (g_r * ordinary).abs().max() < 1e-5 and (g_r * (mask & rel)).abs().sum() > 1.0
    assert (g_h * ordinary).sum(-1).abs().max() < 1e-5


def test_the_floor_trains_the_ability_head_only():
    """The floor term (on reset abilities) reaches the ability head's own weights and nothing else (the torso and the
    target embeddings are detached), and a call without it returns the usual four values."""
    torch.manual_seed(0)
    sim, cl = _sim(8)
    try:
        pol = ta.make_policy_for(sim.obs_names(), R, 64, "cpu")
        with torch.no_grad():   # every ability reset and far below the floor, "no ability" and STOP as they were
            pol.rel_ab[:, 1:core.MASK_DIM] = True
            pol.ability.bias.view(pol.n_classes, pol.n_ab)[:, 1:core.MASK_DIM] = -50.0
        obs, masks = sim.reset(3)
        o = torch.as_tensor(obs).view(32, -1)
        m = torch.as_tensor(masks).bool().view(32, core.N_TARGETS, -1)
        cls = torch.as_tensor(cl).long().view(-1)
        act, _, _, _ = pol.act(o, cls, m)
        assert len(pol.act(o, cls, m, action=act)) == 4
        out = pol.act(o, cls, m, action=act, floor=1e-3)
        assert len(out) == 5 and out[4].shape == (32,) and float(out[4].detach().max()) > 40.0
        out[4].sum().backward()
        assert float(pol.ability.weight.grad.abs().sum()) > 0 and float(pol.ability.bias.grad.abs().sum()) > 0
        for name, p in pol.named_parameters():
            if not name.startswith("ability."):
                assert p.grad is None or float(p.grad.abs().sum()) == 0.0, name
    finally:
        sim.close()


def test_a_run_with_the_floor_logs_it(tmp_path, monkeypatch):
    """--ab-floor's term is logged in progress.csv's train/ab_floor (0 here: a fresh policy has no reset abilities,
    and the floor holds only those, however low the others are); without the flag the column stays empty. The term
    reaching the loss with a reset ability is in test_revive_abilities_resets_dead_ones_and_the_run_resumes."""
    base = common(tmp_path) + ["comps=[rogue+mage:warrior+priest]", "envs=8", "ppo.rollout=8", "model.hidden=32",
                               "eval.every=100", "eval.envs=8", "record.every=0", "ckpt.latest_every=100",
                               "ckpt.milestone_every=0", "ppo.minibatches=2", "ppo.epochs=1", "engine.max_s=10",
                               "engine.countdown_ms=0", "max_iters=2"]
    for run, extra in (("on", ["ppo.ab_floor=0.3"]), ("off", [])):
        ta.main(base + [f"run={run}"] + extra)
    rows = {}
    for run in ("on", "off"):
        with open(tmp_path / run / "progress.csv", encoding="utf-8", newline="") as f:
            rows[run] = list(csv.DictReader(f))
    assert len(rows["on"]) == 2 and all(float(r["train/ab_floor"]) == 0.0 for r in rows["on"])
    assert all(r["train/ab_floor"] == "" for r in rows["off"])


def test_a_reset_ability_keeps_its_probability_in_every_state():
    """tools/revive_abilities.py's rows (rel_ab): the head's output is an offset on the other castable abilities'
    log-sum-exp, so the reset ability's probability is sigmoid(output) whether the policy is sure of itself (logits
    ~70 nats apart) or not, the gradient reaches the output, and the other abilities keep their plain logits."""
    n_ab = core.MASK_DIM + 1
    mask = torch.zeros(3, n_ab, dtype=torch.bool)
    mask[:, [0, 1, 2, 4]] = True
    rel = torch.zeros(3, n_ab, dtype=torch.bool)
    rel[:, 2] = True
    raw = torch.zeros(3, n_ab)
    raw[0, [0, 1, 4]] = torch.tensor([70.0, -3.0, 5.0])     # very sure of "no ability"
    raw[1, [0, 1, 4]] = torch.tensor([-10.0, -12.0, -11.0])  # unsure, all logits low
    raw[2, [0, 1, 4]] = torch.tensor([0.0, 0.0, 0.0])
    raw[:, 2] = math.log(1e-3 / (1 - 1e-3))
    raw.requires_grad_(True)
    ab = ta.ability_logits(raw, rel, mask)
    p = torch.softmax(ab, -1)
    assert torch.allclose(p[:, 2], torch.full((3,), 1e-3), rtol=1e-4)
    assert torch.equal(ab[:, [0, 1, 4]], raw.detach()[:, [0, 1, 4]]) and (ab[:, [3, 5]] < -1e8).all()
    torch.log(p[:, 2]).sum().backward()
    assert torch.allclose(raw.grad[:, 2], torch.full((3,), 1 - 1e-3), rtol=1e-4)
    # nothing reset: the plain masked logits, as before the flag existed
    plain = ta.ability_logits(raw.detach(), torch.zeros_like(rel), mask)
    assert torch.equal(plain, raw.detach().masked_fill(~mask, ta.NEG))


def test_checkpoints_from_before_the_flag_load_and_stacked_opponents_carry_it():
    """A state dict without rel_ab (every checkpoint before 2026-10-11, league milestones included) loads with the flag
    off; opponents with and without reset abilities share one vmap call."""
    from duelgym.league import OpponentSlots
    from duelgym.sampling import StackedActors
    comp = ("rogue", "mage", "warrior", "warrior", "mage", "rogue")
    sim, cl = _sim(8, comp)
    try:
        names = sim.obs_names()
        torch.manual_seed(2)
        old = ta.make_policy_for(names, R, 32, "cpu").state_dict()
        del old["rel_ab"]
        pol = ta.make_policy_for(names, R, 32, "cpu")
        pol.load_state_dict(old)
        assert not pol.rel_ab.any()
        new = ta.make_policy_for(names, R, 32, "cpu").state_dict()
        new["rel_ab"][MAN.class_index("mage"), 1:core.MASK_DIM] = True    # every mage ability reset
        slots = OpponentSlots(lambda: ta.make_policy_for(names, R, 32, "cpu"), 2, 8, np.arange(4, 8), [3, 4, 5], 6, "cpu")
        slots.load(0, "old", old)
        slots.load(1, "new", new)
        assert slots.stack.ok and StackedActors.STACK
        obs, masks = sim.reset(4)
        o = torch.as_tensor(obs).view(48, -1)
        m = torch.as_tensor(masks).bool().view(48, core.N_TARGETS, -1)
        out = slots.act(torch.zeros((48, 4), dtype=torch.long), o, torch.as_tensor(cl).long().view(-1), m)
        assert out.shape == (48, 4) and slots.stack.ok
    finally:
        sim.close()


def test_revive_abilities_resets_dead_ones_and_the_run_resumes(tmp_path, monkeypatch):
    """tools/revive_abilities.py on a tiny run: an ability pushed to p ~ 1e-22 (Ice Barrier, castable from the start
    of every match) is found dead, flagged, its row zeroed and its bias set to logit(eps); the original is kept; the
    run resumes from the reset checkpoint."""
    sys.path.insert(0, str(REPO / "tools"))
    import revive_abilities as rv
    base = common(tmp_path) + ["run=rv", "comps=[rogue+mage:warrior+priest]", "envs=8", "ppo.rollout=8",
                               "model.hidden=32", "eval.every=100", "eval.envs=8", "record.every=0",
                               "ckpt.latest_every=1", "ckpt.milestone_every=0", "ppo.minibatches=2", "ppo.epochs=1",
                               "engine.max_s=10", "engine.countdown_ms=0", "ppo.lr=0"]
    ta.main(base + ["max_iters=1"])
    path = tmp_path / "rv" / "ckpt_latest.pt"
    ck = torch.load(path, weights_only=False)
    mage = MAN.class_index("mage")
    fb = 1 + MAN.classes[mage]["slots"].index("ice_barrier")
    n_ab = core.MASK_DIM + 1
    ck["policy"]["ability.bias"][mage * n_ab + fb] = -50.0                # kill it
    torch.save(ck, path)
    n = rv.main([str(path), "--envs", "16", "--seconds", "6", "--device", "cpu", "--min-legal", "20"])
    assert n >= 1 and (tmp_path / "rv" / "ckpt_latest.pt.pre_revive").exists()
    ck = torch.load(path, weights_only=False)
    sd = ck["policy"]
    assert sd["rel_ab"][mage, fb] and sd["rel_ab"].sum() == n
    assert float(sd["ability.weight"][mage * n_ab + fb].abs().sum()) == 0.0
    assert float(sd["ability.bias"][mage * n_ab + fb]) == pytest.approx(math.log(1e-3 / (1 - 1e-3)), abs=1e-6)
    assert ["mage", "ice_barrier"] in ck["revived"][0]["abilities"]
    # Adam: the reset row gets the live rows' mean second moment and a zero first moment (seed_optimizer)
    pol, _, _ = rv.load(path, R, "cpu")
    names = [k for k, _ in pol.named_parameters()]
    st = {names[i]: ck["optimizer"]["state"][pid] for i, pid in enumerate(ck["optimizer"]["param_groups"][0]["params"])}
    rows = [c * n_ab + i for c in range(len(MAN.classes)) for i in range(n_ab)
            if not sd["rel_ab"][c, i] and (i == 0 or i >= core.MASK_DIM or i <= len(MAN.classes[c]["slots"]))]
    for name in ("ability.weight", "ability.bias", "ab_emb.weight"):
        v, m = st[name]["exp_avg_sq"], st[name]["exp_avg"]
        assert torch.allclose(v[mage * n_ab + fb], v[rows].mean(0)) and float(v[mage * n_ab + fb].sum()) > 0, name
        assert float(m[mage * n_ab + fb].abs().sum()) == 0.0, name
    ta.main(base + ["max_iters=2", "resume=true", "ppo.ab_floor=0.3"])
    assert torch.load(path, weights_only=False)["policy"]["rel_ab"][mage, fb]
    with open(tmp_path / "rv" / "progress.csv", encoding="utf-8", newline="") as f:
        last = list(csv.DictReader(f))[-1]
    assert last["time/iter"] == "2" and float(last["train/ab_floor"]) > 0   # the reset ability (1e-3) is under 0.3
