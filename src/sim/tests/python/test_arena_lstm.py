"""The recurrent arena trainer (python/train_arena_lstm.py): the LSTM core over a chunk equals stepping it, states
reset where an episode starts, the heads mask exactly as train_arena's ArenaPolicy, the league opponents keep their
own states, and a tiny CPU run trains, saves and resumes."""
from __future__ import annotations

import csv
import json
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
import train_arena_lstm as tl  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from trainer_overrides import EVERY_ITER, common, merge  # noqa: E402
from trainkit.tracking import Tracker  # noqa: E402

TN, MD = core.N_TARGETS, core.MASK_DIM
C3 = ("rogue", "mage", "warrior", "warrior", "mage", "rogue")


def _sim(n=8, comp=("rogue", "mage", "rogue", "mage")):
    U = len(comp)
    sim = core.DuelCore(R, num_envs=n, num_threads=2, mode=E["MODE_ARENA"], team_size=U // 2, arena_radius=40.0,
                        arena_start_dist=66.0, flag_out_radius=0.0, countdown_ms=0)
    c = np.array([[MAN.class_index(k) for k in comp]] * n, np.int32)
    sim.set_matchups(c)
    return sim, c


def _rollout(sim, cl, steps, seed=1):
    """Real observations, masks and episode starts of a short random rollout (bots drive every unit)."""
    n, U = cl.shape
    sim.set_bots(np.full((n, U), E["BOT_RANDOM"], np.int32))
    obs, masks = sim.reset(seed)
    O, M, F_ = [], [], []
    first = np.ones(n, np.float32)
    for _ in range(steps):
        O.append(torch.as_tensor(obs.copy()).view(n * U, -1))
        M.append(torch.as_tensor(masks.copy()).bool().view(n * U, TN, MD))
        F_.append(torch.as_tensor(np.repeat(first, U)))
        obs, masks, _, done, *_ = sim.step(None)
        first = done.astype(np.float32)
    return torch.stack(O), torch.stack(M), torch.stack(F_)


def _rand_state(pol, n, seed=0):
    g = torch.Generator().manual_seed(seed)
    L = pol.lstm_hidden
    return (torch.randn(n, L, generator=g) * 0.5, torch.randn(n, L, generator=g) * 0.5)


# ---------------------------------------------------------------------------------------------------------------------
# the core
# ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("skip", [True, False])
def test_a_chunk_in_one_call_equals_stepping_it(skip):
    """act_seq over T steps (with episode starts inside the chunk) == T calls of act with the state carried and
    zeroed at the starts; the log-probs, entropies, values and the final state agree."""
    torch.manual_seed(0)
    sim, cl = _sim(6, C3)
    try:
        names = sim.obs_names()
        pol = tl.make_policy_for(names, R, 48, "cpu", lstm_hidden=40, skip=skip)
        T, n, U = 12, 6, 6
        O, M, _ = _rollout(sim, cl, T)
        B = n * U
        cls = torch.as_tensor(cl).long().view(-1).expand(T, B)
        first = torch.zeros(T, B)
        first[5, :12] = 1.0                       # two envs start a new episode at step 5, one more at step 9
        first[9, 30:] = 1.0
        h0 = _rand_state(pol, B)
        with torch.no_grad():
            act = torch.stack([pol.act(O[t], cls[t], M[t], h0)[0] for t in range(T)])   # any valid actions
            lp_seq, en_seq, v_seq = pol.act_seq(O, cls, M, h0, first, act)
            z_seq, st_seq = pol.features(O, h0, first)
            st = h0
            lps, ens, vs = [], [], []
            for t in range(T):
                keep = (1.0 - first[t]).unsqueeze(1)
                st = (st[0] * keep, st[1] * keep)
                _, lp, en, v, st = pol.act(O[t], cls[t], M[t], st, action=act[t])
                lps.append(lp), ens.append(en), vs.append(v)
        assert torch.allclose(lp_seq, torch.cat(lps), atol=1e-5)
        assert torch.allclose(en_seq, torch.cat(ens), atol=1e-5)
        assert torch.allclose(v_seq, torch.cat(vs), atol=1e-5)
        assert torch.allclose(st_seq[0], st[0], atol=1e-6) and torch.allclose(st_seq[1], st[1], atol=1e-6)
        assert z_seq.shape == (T * B, pol.zdim) and pol.zdim == (40 + 48 if skip else 40)
    finally:
        sim.close()


def test_states_reset_where_an_episode_starts():
    """A zeroed state forgets the past: after an episode start the outputs equal a run from a zero state, and the
    trainer's reset touches exactly the units of the done envs."""
    torch.manual_seed(1)
    sim, cl = _sim(4, C3)
    try:
        pol = tl.make_policy_for(sim.obs_names(), R, 32, "cpu")
        O, M, _ = _rollout(sim, cl, 8, seed=3)
        B = O.shape[1]
        h0 = _rand_state(pol, B, seed=5)
        first = torch.zeros(8, B)
        first[3] = 1.0                                    # every agent starts an episode at step 3
        with torch.no_grad():
            z_all, _ = pol.features(O, h0, first)
            z_tail, _ = pol.features(O[3:], pol.initial_state(B))
            z_keep, _ = pol.features(O, h0)               # no reset: the past matters
        assert torch.allclose(z_all.view(8, B, -1)[3:], z_tail.view(5, B, -1), atol=1e-6)
        assert not torch.allclose(z_all.view(8, B, -1)[3:], z_keep.view(8, B, -1)[3:], atol=1e-3)
        # the trainer's per-env reset: units of env 1 and 3 only (6 units per env)
        st = _rand_state(pol, B, seed=7)
        done = torch.tensor([0.0, 1.0, 0.0, 1.0])
        h, c = tl._reset_rows(st, done, 6)
        rows = torch.arange(B) // 6
        gone = (rows == 1) | (rows == 3)
        assert (h[gone] == 0).all() and (c[gone] == 0).all()
        assert torch.equal(h[~gone], st[0][~gone]) and torch.equal(c[~gone], st[1][~gone])
    finally:
        sim.close()


def test_the_rollout_state_matches_the_training_replay():
    """What the trainer stores (the state at a chunk start, the episode starts) reproduces the rollout's log-probs
    and values when the chunk is replayed for the update, with a real sim whose envs finish inside the chunk."""
    torch.manual_seed(2)
    n, U, T = 8, 4, 16
    sim = core.DuelCore(R, num_envs=n, num_threads=2, mode=E["MODE_ARENA"], team_size=2, arena_radius=40.0,
                        arena_start_dist=20.0, flag_out_radius=0.0, countdown_ms=0, max_ticks=24)  # 12 decisions
    cl = np.array([[MAN.class_index(k) for k in ("rogue", "mage", "warrior", "mage")]] * n, np.int32)
    sim.set_matchups(cl)
    try:
        pol = tl.make_policy_for(sim.obs_names(), R, 32, "cpu")
        obs, masks = sim.reset(9)
        B = n * U
        cls = torch.as_tensor(cl).long().view(-1)
        state = pol.initial_state(B)
        first = torch.ones(n)
        O, M, A, LP, V, FI = [], [], [], [], [], []
        h_start = None
        n_done = 0
        for t in range(T):
            o = torch.as_tensor(obs.copy()).view(B, -1)
            m = torch.as_tensor(masks.copy()).bool().view(B, TN, MD)
            if t == 4:
                h_start = (state[0].clone(), state[1].clone())   # a chunk starts at step 4
            with torch.no_grad():
                a, lp, _, v, state = pol.act(o, cls, m, state)
            O.append(o), M.append(m), A.append(a), LP.append(lp), V.append(v), FI.append(first.repeat_interleave(U))
            obs, masks, _, done, *_ = sim.step(ta.env_action(a).view(n, U, 4).numpy().astype(np.int32))
            first = torch.as_tensor(done).float()
            n_done += int(done.sum())
            state = tl._reset_rows(state, first, U)
        assert n_done >= n                                    # every env finished an episode during the rollout
        with torch.no_grad():
            lp2, _, v2 = pol.act_seq(torch.stack(O[4:]), cls.expand(T - 4, B), torch.stack(M[4:]), h_start,
                                     torch.stack(FI[4:]), torch.stack(A[4:]))
        assert torch.allclose(lp2, torch.cat(LP[4:]), atol=1e-5)
        assert torch.allclose(v2, torch.cat(V[4:]), atol=1e-5)
    finally:
        sim.close()


# ---------------------------------------------------------------------------------------------------------------------
# the heads: train_arena's masking and STOP logic
# ---------------------------------------------------------------------------------------------------------------------
def _graft(ff, lp):
    """train_arena_lstm.graft_feedforward: the ArenaPolicy's weights in the ArenaLSTMPolicy, zero weights on the LSTM
    part of the heads' input; the recurrent policy must then score and pick exactly as the feed-forward one."""
    mine = {k for k in lp.state_dict() if not k.startswith("core.")}
    assert mine == set(ff.state_dict()), ("train_arena.ArenaPolicy changed its parameters "
                                          f"({sorted(set(ff.state_dict()) ^ mine)}): port the change to ArenaLSTMPolicy")
    tl.graft_feedforward(lp, ff.state_dict())
    for k in tl.HEAD_INPUT_WEIGHTS:
        assert (lp.state_dict()[k][:, :lp.lstm_hidden] == 0).all()


@pytest.mark.parametrize("comp", [("rogue", "mage", "rogue", "mage"), C3])
def test_the_masked_heads_match_train_arena(comp):
    torch.manual_seed(3)
    sim, cl = _sim(8, comp)
    U = len(comp)
    try:
        names = sim.obs_names()
        ff = ta.make_policy_for(names, R, 64, "cpu")
        lp = tl.make_policy_for(names, R, 64, "cpu", lstm_hidden=24)
        _graft(ff, lp)
        assert torch.equal(lp.stop_cast, ff.stop_cast) and torch.equal(lp.slot_cls_idx, ff.slot_cls_idx)
        assert lp.stop_cast.any()                           # cast-time spells stand
        obs, masks = sim.reset(4)
        n = cl.shape[0]
        c = torch.as_tensor(cl).long().view(-1)
        state = _rand_state(lp, n * U, seed=11)             # any state: its head weights are zero
        for _ in range(30):
            o = torch.as_tensor(obs).view(n * U, -1)
            m = torch.as_tensor(masks).bool().view(n * U, TN, -1)
            with torch.no_grad():
                act, logp, ent, v = ff.act(o, c, m)
                act2, logp2, ent2, v2, state = lp.act(o, c, m, state, action=act)
                g1 = ff.act(o, c, m, greedy=True)[0]
                g2 = lp.act(o, c, m, state, greedy=True)[0]
                s2 = lp.act(o, c, m, state)[0]              # the LSTM policy's own samples obey the masks
            assert torch.equal(act2, act) and torch.equal(g1, g2)
            assert torch.allclose(logp, logp2, atol=1e-5) and torch.allclose(ent, ent2, atol=1e-5)
            assert torch.allclose(v, v2, atol=1e-5)
            tg, ab = s2[:, 0], s2[:, 1]
            assert m[torch.arange(n * U), tg, 0].all()
            row = m[torch.arange(n * U), tg]
            real = ab < MD
            assert row[torch.arange(n * U)[real], ab[real]].all()
            casting = o[:, lp.cast_idx] > 0.5
            assert (ab[~casting] < MD).all()                 # STOP only while casting
            stand = lp.stop_cast[c, ab] & ~casting
            assert (s2[stand, 2] == 0).all()                 # a cast-time spell is cast standing
            obs, masks, *_ = sim.step(ta.env_action(s2).view(n, U, 4).numpy().astype(np.int32))
    finally:
        sim.close()


def test_any_number_of_classes():
    """Nothing assumes three classes: a synthetic 5-class layout builds, acts within the masks and replays a chunk."""
    torch.manual_seed(4)
    nc, D, B, T = 5, 70, 10, 6
    pol = tl.ArenaLSTMPolicy(D, nc, 32, 16, cast_idx=0, slot_cls_idx=list(range(1, 1 + TN * nc)))
    obs = torch.zeros(T, B, D)
    cls = torch.randint(0, nc, (B,))
    for k in range(TN):
        obs[:, :, 1 + k * nc + int(torch.randint(0, nc, ()))] = 1.0
    masks = torch.rand(T, B, TN, MD) < 0.5
    masks[..., 3, 0] = True                                # the unit's own slot is always allowed
    with torch.no_grad():
        st = pol.initial_state(B)
        acts = []
        for t in range(T):
            a, _, _, _, st = pol.act(obs[t], cls, masks[t], st)
            acts.append(a)
            assert masks[t][torch.arange(B), a[:, 0], 0].all()
        lp, en, v = pol.act_seq(obs, cls.expand(T, B), masks, pol.initial_state(B), torch.zeros(T, B),
                                torch.stack(acts))
    assert lp.shape == (T * B,) and torch.isfinite(lp).all() and torch.isfinite(v).all()
    assert pol.target.out_features == nc * TN and pol.value.out_features == nc


# ---------------------------------------------------------------------------------------------------------------------
# opponents
# ---------------------------------------------------------------------------------------------------------------------
def test_league_opponents_keep_their_own_states():
    """RecurrentOpponentSlots: each slot's model drives its rows with its own states (vmap path == loop path), the
    learner rows stay untouched, states reset on done and when a slot loads another opponent."""
    torch.manual_seed(5)
    sim, cl = _sim(8, C3)
    try:
        names = sim.obs_names()
        make = lambda: tl.make_policy_for(names, R, 32, "cpu", lstm_hidden=16)  # noqa: E731
        pool_envs = np.arange(4, 8)
        slots = tl.RecurrentOpponentSlots(make, 2, 8, pool_envs, [3, 4, 5], 6, "cpu")
        loop = tl.RecurrentOpponentSlots(make, 2, 8, pool_envs, [3, 4, 5], 6, "cpu")
        loop.stack.ok = False                                            # the one-call-per-model path
        sds = [make().state_dict() for _ in range(2)]
        for j in range(2):
            slots.load(j, f"o{j}", sds[j])
            loop.load(j, f"o{j}", sds[j])
        slots.start()
        assert slots.stack.ok and slots.stack.params is not None
        obs, masks = sim.reset(6)
        c = torch.as_tensor(cl).long().view(-1)
        for step in range(5):
            o = torch.as_tensor(obs).view(48, -1)
            m = torch.as_tensor(masks).bool().view(48, TN, -1)
            act = torch.zeros((48, 4), dtype=torch.long)
            out = slots.act(act, o, c, m).view(8, 6, 4)
            loop.act(torch.zeros((48, 4), dtype=torch.long), o, c, m)
            assert slots.stack.ok                                        # no fallback to the loop
            assert (out[:4] == 0).all() and (out[4:, :3] == 0).all()     # the learner rows untouched
            rows = out[4:, 3:].reshape(-1, 4)
            mm = m.view(8, 6, TN, -1)[4:, 3:].reshape(-1, TN, m.shape[-1])
            assert mm[torch.arange(len(rows)), rows[:, 0], 0].all()
            real = rows[:, 1] < MD
            assert mm[torch.arange(len(rows))[real], rows[real, 0], rows[real, 1]].all()
            for j in range(2):                                           # states: same model, same inputs
                k = len(slots.rows[j])
                assert torch.allclose(slots.stack.h[j, :k], loop.stack.h[j, :k], atol=1e-5)
                assert torch.allclose(slots.stack.c[j, :k], loop.stack.c[j, :k], atol=1e-5)
            obs, masks, *_ = sim.step(ta.env_action(out.view(48, 4)).view(8, 6, 4).numpy().astype(np.int32))
        st = slots.stack
        assert st.h.abs().sum() > 0
        # env 5 finishes: exactly its three opponent units forget
        before = st.h.clone()
        done = torch.zeros(8)
        done[5] = 1.0
        slots.reset_envs(done)
        hit = st.env_of == 5
        assert hit.sum() >= 3 and (st.h[hit] == 0).all()
        valid = torch.zeros_like(hit)
        for j in range(2):
            valid[j, :len(slots.rows[j])] = True
        assert torch.equal(st.h[~hit & valid], before[~hit & valid])
        # slot 1 loads another opponent: its states restart, slot 0 keeps its own
        h0 = st.h[0].clone()
        slots.load(1, "o2", make().state_dict())
        assert (st.h[1] == 0).all() and (st.c[1] == 0).all() and torch.equal(st.h[0], h0)
        assert slots.names == ["o0", "o2"] and slots.ver.tolist() == [1, 2]
    finally:
        sim.close()


def test_the_league_takes_only_lstm_milestones(tmp_path):
    arch = ("lstm", 10, 3, 32, 32, True)
    cfg = {"arch": "lstm", "obs_dim": 10, "n_classes": 3, "hidden": 32, "lstm_hidden": 32, "lstm_skip": True}
    torch.save({"policy": {"w": torch.ones(1)}, "iter": 100, "config": cfg}, tmp_path / "ckpt_it00100.pt")
    torch.save({"policy": {"w": torch.ones(1)}, "iter": 200, "config": {"obs_dim": 10, "hidden": 32}},
               tmp_path / "ckpt_it00200.pt")                              # a train_arena (feed-forward) one
    torch.save({"policy": {"w": torch.ones(1)}, "iter": 300, "config": {**cfg, "lstm_hidden": 64}},
               tmp_path / "ckpt_it00300.pt")                              # another LSTM size
    lg = tl.LSTMLeague(tmp_path, 10, np.random.default_rng(0), arch)
    lg.refresh_milestones()
    assert list(lg.milestones) == ["milestone_it00100"]
    assert tl.arch_of(cfg) == arch


def test_eval_and_recording_carry_the_state(tmp_path):
    """evaluate_vs_bots and record_matches run whole matches with the state carried from decision to decision."""
    import argparse
    ns = argparse.Namespace(threads=2, arena_radius=40.0, start_dist=66.0, countdown_ms=0, pillars=4, team_size=2,
                            eval_envs=8, max_s=40.0)
    torch.manual_seed(6)
    sim, _ = _sim(1)
    names = sim.obs_names()
    sim.close()
    pol = tl.make_policy_for(names, R, 32, "cpu", lstm_hidden=16)
    calls = {"n": 0, "nonzero": 0}
    act0 = pol.act

    def spy(obs, cls, masks, state, action=None, greedy=False):
        calls["n"] += 1
        calls["nonzero"] += int(state[0].abs().sum() > 0)
        return act0(obs, cls, masks, state, action, greedy)
    pol.act = spy
    pairs = ta.parse_comps("rogue+mage:warrior+mage", MAN)
    out = tl.evaluate_vs_bots(pol, R, MAN, E, ns, "cpu", pairs)
    assert set(out) >= {"all", "rogue+mage_vs_warrior+mage"} and 0.0 <= out["all"] <= 1.0
    assert calls["n"] > 10 and calls["nonzero"] >= calls["n"] - 1        # only the first decision starts at zero
    calls.update(n=0, nonzero=0)
    paths = tl.record_matches(pol, R, MAN, ns, "cpu", pairs, tmp_path, 7, vs_bots=True, sampled=True)
    assert [p.name for p in paths] == ["it00007_rogue-mage_vs_warrior-mage_bots_sampled.jsonl"]
    assert paths[0].exists() and calls["n"] > 10 and calls["nonzero"] == calls["n"] - 1


# ---------------------------------------------------------------------------------------------------------------------
# a tiny CPU run: train, save, resume
# ---------------------------------------------------------------------------------------------------------------------
def _iters(run):
    with open(run / "progress.csv", encoding="utf-8", newline="") as f:
        return [int(r["time/iter"]) for r in csv.DictReader(f)]


def test_a_tiny_run_trains_saves_and_resumes(tmp_path, monkeypatch):
    base = common(tmp_path) + ["run=t", "teams=[rogue+mage,warrior+mage]", "envs=12", "ppo.rollout=8", "ppo.bptt=4",
                               "model.hidden=32", "model.lstm_hidden=24", "eval.every=100", "eval.envs=8",
                               "record.every=0", "league=pfsp", "league.slots=2", EVERY_ITER, "ckpt.latest_every=2",
                               "ckpt.milestone_every=1", "ppo.minibatches=2", "ppo.epochs=2", "opponents.pool_every=1",
                               "engine.max_s=20"]
    # the first run dies after logging iteration 3 (before its end-of-run checkpoint): the last ckpt_latest is it 2
    real_log = Tracker.log

    def crash_after_3(self, row, extra=None):
        real_log(self, row, extra)
        if row["time/iter"] == 3:
            raise KeyboardInterrupt
    monkeypatch.setattr(Tracker, "log", crash_after_3)
    with pytest.raises(KeyboardInterrupt):
        tl.main(base + ["max_iters=4"])
    monkeypatch.setattr(Tracker, "log", real_log)
    run = tmp_path / "t"
    assert _iters(run) == [1, 2, 3]
    ck = torch.load(run / "ckpt_latest.pt", weights_only=False)
    assert ck["iter"] == 2 and ck["config"]["arch"] == "lstm" and ck["config"]["lstm_hidden"] == 24
    assert ck["config"]["bptt"] == 4 and ck["config"]["hidden"] == 32 and ck["league"] is not None
    assert {"policy", "optimizer", "global_step", "pool", "pool_iters", "anneal_from"} <= set(ck)
    assert sorted(p.name for p in run.glob("ckpt_it*.pt")) == ["ckpt_it00001.pt", "ckpt_it00002.pt", "ckpt_it00003.pt"]
    pol, cfg = tl.load_policy(run / "ckpt_it00003.pt")
    assert pol.lstm_hidden == 24 and cfg["obs_dim"] == len(cfg["obs_names"])
    w0 = ck["policy"]["core.w_hh"].clone()
    assert not torch.equal(w0, tl.make_policy_for(cfg["obs_names"], R, 32, "cpu", 24).state_dict()["core.w_hh"])
    # resume from the iteration-2 checkpoint: iteration 3's log rows are trained again, not duplicated
    res = tl.main(base + ["max_iters=4", "resume=true"])
    assert _iters(run) == [1, 2, 3, 4]
    assert res["replay_err"] < 1e-4      # each iteration's first minibatch replays its chunks with the rollout weights
    ck = torch.load(run / "ckpt_latest.pt", weights_only=False)
    assert ck["iter"] == 4 and not torch.equal(ck["policy"]["core.w_hh"], w0)
    meta = json.loads((run / "run.json").read_text())
    assert meta["resumed"][0]["iter"] == 2 and meta["config"]["arch"] == "lstm"
    plays = [json.loads(x)["iter"] for x in (run / "play.jsonl").read_text().splitlines()]
    assert plays == [1]
    # another network size refuses to resume
    with pytest.raises(SystemExit):
        tl.main(merge(base, ["model.lstm_hidden=16", "max_iters=5", "resume=true"]))


def test_the_update_replays_the_rollout_exactly(tmp_path):
    """End to end through the trainer's own minibatch gather (sequence rows, episode starts, stored chunk states):
    with --lr 0 the weights never change, so every chunk replayed in the PPO update must give back the rollout's
    log-probs: approx_kl ~ 0 and no clipping, although episodes (3 s) end inside the chunks and the pool envs' opponents
    are league models with their own states. replay_err: the first minibatch's largest log-prob difference."""
    res = tl.main(common(tmp_path) + ["run=z", "comps=[rogue+mage:warrior+mage]", "envs=12", "ppo.rollout=32",
                                      "ppo.bptt=8", "model.hidden=32", "model.lstm_hidden=16", "engine.max_s=3",
                                      "engine.countdown_ms=0", "engine.arena_start_dist=20", "ppo.lr=0",
                                      "ppo.epochs=2", "ppo.minibatches=3", "max_iters=2", "eval.envs=8",
                                      "record.every=0", "league=pfsp", "league.slots=2", "ckpt.latest_every=100",
                                      "ckpt.milestone_every=0"])
    with open(tmp_path / "z" / "progress.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2 and int(rows[-1]["rollout/episodes"]) >= 12        # episodes ended inside the chunks
    for r in rows:
        assert abs(float(r["train/approx_kl"])) < 1e-5 and float(r["train/clip_frac"]) == 0.0
    assert res["iter"] == 2 and res["replay_err"] < 1e-4


def test_init_from_a_feed_forward_checkpoint(tmp_path):
    """--init-from a train_arena checkpoint: the run starts from the grafted policy (it acts as the feed-forward one);
    --init-from an LSTM checkpoint of the same network loads it as is; another --hidden is refused."""
    torch.manual_seed(8)
    sim, cl = _sim(4, ("rogue", "mage", "warrior", "mage"))
    try:
        names = sim.obs_names()
        ff = ta.make_policy_for(names, R, 32, "cpu")
        with torch.no_grad():
            for k in ("target.weight", "ability.weight", "move.2.weight", "face.2.weight"):
                ff.state_dict()[k].normal_(0.0, 0.5)              # opinionated heads: greedy actions differ by input
        torch.save({"policy": ff.state_dict(), "iter": 77, "global_step": 1,
                    "config": {"obs_dim": len(names), "n_targets": TN, "hidden": 32, "n_classes": int(R.n_classes)}},
                   tmp_path / "ff.pt")
        base = common(tmp_path) + ["comps=[rogue+mage:warrior+mage]", "envs=8", "ppo.rollout=8", "ppo.bptt=4",
                                   "model.hidden=32", "model.lstm_hidden=16", "engine.max_s=5", "ppo.lr=0",
                                   "max_iters=1", "eval.envs=8", "record.every=0", "ckpt.latest_every=1",
                                   "ckpt.milestone_every=0"]
        tl.main(base + ["run=w", f"init_from={tmp_path / 'ff.pt'}"])
        meta = json.loads((tmp_path / "w" / "run.json").read_text())
        assert meta["init_from"]["iter"] == 77 and meta["init_from"]["arch"] == "feed-forward"
        pol, _ = tl.load_policy(tmp_path / "w" / "ckpt_latest.pt")
        obs, masks = sim.reset(3)
        o = torch.as_tensor(obs).view(16, -1)
        m = torch.as_tensor(masks).bool().view(16, TN, -1)
        c = torch.as_tensor(cl).long().view(-1)
        with torch.no_grad():
            g_ff = ff.act(o, c, m, greedy=True)
            g_l = pol.act(o, c, m, _rand_state(pol, 16), greedy=True)
        assert torch.equal(g_ff[0], g_l[0]) and torch.allclose(g_ff[1], g_l[1], atol=1e-5)
        # an LSTM checkpoint of the same network: loaded as is
        tl.main(base + ["run=w2", f"init_from={tmp_path / 'w' / 'ckpt_latest.pt'}"])
        p2, _ = tl.load_policy(tmp_path / "w2" / "ckpt_latest.pt")
        assert all(torch.equal(a, b) for a, b in zip(pol.state_dict().values(), p2.state_dict().values()))
        with pytest.raises(SystemExit):     # the torso width must match the feed-forward checkpoint
            tl.main(merge(base, ["model.hidden=48", "run=w3", f"init_from={tmp_path / 'ff.pt'}"]))
    finally:
        sim.close()


def test_rollout_must_be_whole_chunks(tmp_path):
    with pytest.raises(SystemExit):
        tl.main(common(tmp_path) + ["run=x", "ppo.rollout=10", "ppo.bptt=4"])


def test_max_s_sets_the_time_limit_everywhere(tmp_path):
    """--max-s: the training / eval sims and the recorder end a match at the limit, time_left counts down to it."""
    import argparse
    ns = argparse.Namespace(threads=2, arena_radius=40.0, start_dist=66.0, countdown_ms=0, pillars=4, team_size=2,
                            eval_envs=8, max_s=2.0)
    assert tl.max_ticks_of(ns) == 40 and tl.max_ticks_of(argparse.Namespace()) == 3600   # 180 s by default
    assert tl.sim_kw_of(ns)["max_ticks"] == 40
    sim = tl.make_sim(R, ns, 2)
    try:
        assert sim.cfg.max_ticks == 40
        sim.set_matchups(np.array([[MAN.class_index(k) for k in ("rogue", "mage", "warrior", "mage")]] * 2, np.int32))
        obs, _ = sim.reset(1)
        names = sim.obs_names()
        tl_idx = names.index("time_left")
        assert obs[0, 0, tl_idx] == pytest.approx(1.0)
        idle = np.zeros((2, 4, 4), np.int32)
        idle[..., 3] = core.SLOT_SELF
        for k in range(1, 21):
            obs, _, _, done, *_, st = sim.step(idle)
            if k < 20:
                assert not done.any() and obs[0, 0, tl_idx] == pytest.approx(1.0 - 2 * k / 40, abs=1e-6)
        assert done.all() and (st["winner"] == 2).all() and (st["ticks"] == 40).all()   # a timeout at 2 s
    finally:
        sim.close()
    pol = tl.make_policy_for(names, R, 32, "cpu", lstm_hidden=16)
    out = tl.evaluate_vs_bots(pol, R, MAN, E, ns, "cpu", ta.parse_comps("rogue+mage:warrior+mage", MAN))
    assert out["all"] == 0.0                                      # nobody wins in 2 s from the gates
    p = tl.record_matches(pol, R, MAN, ns, "cpu", ta.parse_comps("rogue+mage:warrior+mage", MAN), tmp_path, 1,
                          vs_bots=False)[0]
    trailer = json.loads(p.read_text(encoding="utf-8").splitlines()[-1])
    assert trailer["ticks"] == 40 and trailer["winner"] == 2


def test_the_ability_floor_in_the_recurrent_trainer(tmp_path):
    """--ab-floor as in train_arena.py: act_seq returns the term only when asked, it trains the ability head alone
    (the torso, the LSTM and the target embeddings are detached), and a tiny run logs train/ab_floor (0: no ability of
    a fresh policy is reset)."""
    torch.manual_seed(0)
    comp = ("rogue", "mage", "warrior", "priest")
    sim = core.DuelCore(R, num_envs=4, num_threads=2, mode=E["MODE_ARENA"], team_size=2, arena_radius=40.0,
                        arena_start_dist=66.0, flag_out_radius=0.0, countdown_ms=0)
    try:
        cl = np.array([[MAN.class_index(k) for k in comp]] * 4, np.int32)
        sim.set_matchups(cl)
        pol = tl.make_policy_for(sim.obs_names(), R, 32, "cpu", 16)
        with torch.no_grad():   # every ability reset and far below the floor
            pol.rel_ab[:, 1:core.MASK_DIM] = True
            pol.ability.bias.view(pol.n_classes, pol.n_ab)[:, 1:core.MASK_DIM] = -50.0
        obs, masks = sim.reset(5)
        B = 16
        o = torch.as_tensor(obs).view(1, B, -1)
        m = torch.as_tensor(masks).bool().view(1, B, core.N_TARGETS, -1)
        c = torch.as_tensor(cl).long().view(1, B)
        st = pol.initial_state(B, "cpu")
        a, _, _, _, _ = pol.act(o[0], c[0], m[0], st)
        first = torch.ones(1, B)
        assert len(pol.act_seq(o, c, m, st, first, a.view(1, B, 4))) == 3
        out = pol.act_seq(o, c, m, st, first, a.view(1, B, 4), floor=1e-3)
        assert len(out) == 4 and out[3].shape == (B,) and float(out[3].detach().max()) > 40.0
        out[3].sum().backward()
        assert float(pol.ability.weight.grad.abs().sum()) > 0
        for name, p in pol.named_parameters():
            if not name.startswith("ability."):
                assert p.grad is None or float(p.grad.abs().sum()) == 0.0, name
    finally:
        sim.close()
    tl.main(common(tmp_path) + ["run=fl", "comps=[rogue+mage:warrior+priest]", "envs=8", "ppo.rollout=8",
                                "ppo.bptt=4", "model.hidden=32", "model.lstm_hidden=16", "eval.every=100",
                                "eval.envs=8", "record.every=0", "ckpt.latest_every=100", "ckpt.milestone_every=0",
                                "ppo.minibatches=2", "ppo.epochs=1", "engine.max_s=10", "max_iters=2",
                                "ppo.ab_floor=0.3"])
    with open(tmp_path / "fl" / "progress.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2 and all(float(r["train/ab_floor"]) == 0.0 for r in rows)


def test_the_recurrent_policy_takes_the_reset_flag_and_old_checkpoints():
    """rel_ab as in train_arena: a state dict without it loads with the flag off, a feed-forward one without it still
    grafts, and a reset ability's probability is sigmoid(head output) whatever the other logits."""
    torch.manual_seed(3)
    comp = ("rogue", "mage", "warrior", "priest")
    sim = core.DuelCore(R, num_envs=4, num_threads=2, mode=E["MODE_ARENA"], team_size=2, arena_radius=40.0,
                        arena_start_dist=66.0, flag_out_radius=0.0, countdown_ms=0)
    try:
        names = sim.obs_names()
        old = tl.make_policy_for(names, R, 32, "cpu", 16).state_dict()
        del old["rel_ab"]
        pol = tl.make_policy_for(names, R, 32, "cpu", 16)
        pol.load_state_dict(old)
        assert not pol.rel_ab.any()
        ff = ta.make_policy_for(names, R, 32, "cpu").state_dict()
        del ff["rel_ab"]
        tl.graft_feedforward(pol, ff)
        cl = np.array([[MAN.class_index(k) for k in comp]] * 4, np.int32)
        sim.set_matchups(cl)
        obs, masks = sim.reset(5)
        o = torch.as_tensor(obs).view(16, -1)
        m = torch.as_tensor(masks).bool().view(16, core.N_TARGETS, -1)
        c = torch.as_tensor(cl).long().view(-1)
        n_ab = pol.n_ab
        with torch.no_grad():
            pol.rel_ab[:, 1:core.MASK_DIM] = True                        # every ability reset ...
            pol.ability.weight.view(pol.n_classes, n_ab, -1)[:, 1:core.MASK_DIM] = 0.0
            pol.ability.bias.view(pol.n_classes, n_ab)[:, 1:core.MASK_DIM] = math.log(1e-3 / (1 - 1e-3))
            pol.ability.bias.view(pol.n_classes, n_ab)[:, 0] = 40.0     # ... while "no ability" is very sure
            z, _ = pol.features(o.unsqueeze(0), pol.initial_state(16, "cpu"))
            picks = 0
            for _ in range(300):
                ab = pol.heads(z, o, c, m)[0][:, 1]
                picks += int(((ab > 0) & (ab < core.MASK_DIM)).sum())
        # with plain logits (bias -6.9 against 40) not one of the 4,800 decisions would cast; reset, each castable
        # ability keeps ~1e-3, so a few dozen do
        assert 10 <= picks <= 400
    finally:
        sim.close()
