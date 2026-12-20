"""tools/h2h_arena.py: a grafted LSTM plays exactly as its feed-forward source (so the LSTM player, its rows and its
states are wired right), both sides of every comp pair are played, and the eval tools keep a run's time limit."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kits import MAN, R, core  # noqa: E402
import train_arena as ta  # noqa: E402
import train_arena_lstm as tl  # noqa: E402
import eval_arena as ea  # noqa: E402
import h2h_arena as h2h  # noqa: E402

TEAMS = ("rogue+mage", "warrior+mage")


def _cfg(names, hidden, **kw):
    teams = [ta.parse_team(t, MAN) for t in TEAMS]
    comps = [list(a + b) for a in teams for b in teams]
    return {"obs_names": names, "obs_dim": len(names), "n_targets": core.N_TARGETS, "hidden": hidden,
            "n_classes": int(R.n_classes), "comps_idx": comps, "team_size": 2, "mode": "arena", "arena_radius": 40.0,
            "start_dist": 66.0, "countdown_ms": 0, "pillars": 4, "max_s": 20.0, "damp": True, "damp_rate": 1.0,
            "damp_step": 5.0, **kw}


def _names():
    ns = argparse.Namespace(threads=1, arena_radius=40.0, start_dist=66.0, countdown_ms=0, pillars=4, team_size=2)
    sim = ta.make_sim(R, ns, 1)
    try:
        return sim.obs_names()
    finally:
        sim.close()


@pytest.fixture(scope="module")
def ckpts(tmp_path_factory):
    """A feed-forward checkpoint with opinionated heads and the LSTM checkpoint grafted from it."""
    d = tmp_path_factory.mktemp("h2h")
    torch.manual_seed(5)
    names = _names()
    ff = ta.make_policy_for(names, R, 32, "cpu")
    with torch.no_grad():
        for k in ("target.weight", "ability.weight", "move.2.weight", "face.2.weight"):
            ff.state_dict()[k].normal_(0.0, 0.5)              # greedy actions that depend on the input
    torch.save({"policy": ff.state_dict(), "iter": 10, "config": _cfg(names, 32)}, d / "ff.pt")
    lp = tl.make_policy_for(names, R, 32, "cpu", lstm_hidden=16)
    tl.graft_feedforward(lp, ff.state_dict())
    torch.save({"policy": lp.state_dict(), "iter": 3, "config": _cfg(names, 32, arch=tl.ARCH, lstm_hidden=16)},
               d / "lstm.pt")
    return d


def _play(A, B, cfg, greedy=True, per=3, seed=21):
    comps = [tuple(c) for c in cfg["comps_idx"]]
    return h2h.play((A[0], A[2]), (B[0], B[2]), R, MAN, comps, per, cfg, "cpu", greedy, seed, 2)


def test_a_grafted_lstm_plays_exactly_as_its_source(ckpts):
    """Greedy, the grafted LSTM (zero weights on its memory) acts as the feed-forward policy, so LSTM vs FF replays FF vs
    FF match for match, from both sides: the same results, lengths and damage."""
    ff = h2h.load_any(ckpts / "ff.pt", R, "cpu")
    lp = h2h.load_any(ckpts / "lstm.pt", R, "cpu")
    assert not ff[2] and lp[2]
    cfg = ff[1]["config"]
    base = _play(ff, ff, cfg)
    for A, B in ((lp, ff), (ff, lp), (lp, lp)):
        r = _play(A, B, cfg)
        for k in ("res", "secs", "dmg"):
            assert np.array_equal(r[k], base[k]), k
    assert base["dmg"].sum() > 0 and np.isfinite(base["res"]).all()


def test_both_sides_of_every_pair(ckpts):
    ff = h2h.load_any(ckpts / "ff.pt", R, "cpu")
    lp = h2h.load_any(ckpts / "lstm.pt", R, "cpu")
    cfg = ff[1]["config"]
    r = _play(lp, ff, cfg, greedy=False, per=2)
    n_comps = len(cfg["comps_idx"])
    assert len(r["res"]) == n_comps * 4 and np.isin(r["res"], (0.0, 0.5, 1.0)).all()
    for ci in range(n_comps):
        sides = r["a_team"][r["comp"] == ci]
        assert (sides == 0).sum() == 2 and (sides == 1).sum() == 2
    assert (r["secs"] > 0).all() and (r["secs"] <= cfg["max_s"] + 0.05).all()


def test_eval_tools_keep_the_time_limit():
    """eval_arena.run_args (also used by h2h_arena and ladder) carries a run's --max-s; without it, 180 s."""
    ns = ea.run_args({"arena_radius": 40.0, "start_dist": 66.0, "countdown_ms": 0, "max_s": 7.0})
    assert ta.max_ticks_of(ns) == 140
    assert ta.max_ticks_of(ea.run_args({"arena_radius": 40.0})) == 3600
