"""The PFSP opponent league (duelgym/league.py)."""
import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from duelgym.league import League  # noqa: E402


def _ckpt(path, it, obs_dim, w):
    torch.save({"policy": {"w": torch.full((2,), float(w))}, "iter": it, "config": {"obs_dim": obs_dim}}, path)


def test_milestones_filter_and_lazy_load(tmp_path):
    _ckpt(tmp_path / "ckpt_it00250.pt", 250, 10, 1)    # before --league-from
    _ckpt(tmp_path / "ckpt_it00500.pt", 500, 10, 2)
    _ckpt(tmp_path / "ckpt_it00750.pt", 750, 11, 3)    # another observation layout
    _ckpt(tmp_path / "ckpt_latest.pt", 800, 10, 4)     # not a milestone
    lg = League(tmp_path, 10, np.random.default_rng(0), first_iter=500)
    lg.refresh_milestones()
    assert list(lg.milestones) == ["milestone_it00500"]
    assert float(lg.state_dict("milestone_it00500")["w"][0]) == 2.0
    lg.set_recent([{"w": torch.zeros(2)}], [800])
    assert lg.names() == ["milestone_it00500", "recent_it00800"]


def test_pfsp_prefers_the_opponents_it_loses_to(tmp_path):
    lg = League(tmp_path, 10, np.random.default_rng(1))
    lg.set_recent([{"k": 0}, {"k": 1}], [100, 150])
    for _ in range(20):
        lg.record("recent_it00100", 60, 64)     # learner wins almost always
        lg.record("recent_it00150", 10, 64)     # learner loses mostly
    assert lg.p["recent_it00100"] > 0.85 and lg.p["recent_it00150"] < 0.25
    w = lg.weights()
    assert w[1] > 5 * w[0]
    picks = [lg.pick()[0] for _ in range(400)]
    assert picks.count("recent_it00150") > 300
    # a snapshot that left the pool loses its record; the state survives a checkpoint round trip
    lg.set_recent([{"k": 1}], [150])
    assert "recent_it00100" not in lg.p
    lg2 = League(tmp_path, 10, np.random.default_rng(2))
    lg2.load_state(lg.state())
    assert lg2.p == lg.p and lg2.games == lg.games


def test_no_games_no_update(tmp_path):
    lg = League(tmp_path, 10, np.random.default_rng(0))
    lg.record("x", 0, 0)
    assert lg.p == {}


class _Const(torch.nn.Module):
    """A stand-in policy whose every action is its constant."""

    def __init__(self):
        super().__init__()
        self.c = torch.nn.Parameter(torch.zeros(()), requires_grad=False)

    def act(self, obs, cls, mask):
        return (torch.full((obs.shape[0], 4), float(self.c)).long(),)


def test_slots_drive_their_rows_and_count_only_clean_episodes():
    from duelgym.league import OpponentSlots
    n, units = 6, 4
    pool_envs = np.array([2, 3, 4, 5])
    sl = OpponentSlots(_Const, 2, n, pool_envs, [2, 3], units, "cpu")
    sl.load(0, "a", {"c": torch.tensor(7.0)})
    sl.load(1, "b", {"c": torch.tensor(9.0)})
    sl.start()
    act = torch.zeros((n * units, 4), dtype=torch.long)
    out = sl.act(act, torch.zeros((n * units, 3)), torch.zeros(n * units), torch.zeros((n * units, 2))).view(n, units, 4)
    assert (out[:2] == 0).all() and (out[2:, :2] == 0).all()           # learner rows untouched
    assert (out[[2, 4], 2:] == 7).all() and (out[[3, 5], 2:] == 9).all()   # env e uses slot e % 2 of the pool
    sl.episodes_done(np.array([2, 3]), np.array([True, False]))
    sl.load(1, "c", {"c": torch.tensor(1.0)})                          # slot 1 changes mid-episode
    sl.episodes_done(np.array([4, 5]), np.array([False, True]))        # env 5's episode is mixed: not counted
    sl.episodes_done(np.array([5]), np.array([True]))                  # its next episode is clean again
    assert sorted(sl.flush()) == [("a", 1, 2), ("b", 0, 1), ("c", 1, 1)]
    assert sl.flush() == []
