"""train_arena.py init_from: a fresh run (here 3v3) starts from another run's policy (here 2v2) with a fresh
optimizer, pool and league; it records where it came from; a checkpoint of another model.hidden or an LSTM one is
refused; a resume ignores it."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_arena as ta  # noqa: E402
from trainer_overrides import EVERY_ITER, common, merge  # noqa: E402

BASE = ["envs=12", "ppo.rollout=8", "model.hidden=32", "eval.every=100", "eval.envs=8", "record.every=0",
        "league=pfsp", "league.slots=2", EVERY_ITER, "ckpt.latest_every=1", "ckpt.milestone_every=0",
        "ppo.minibatches=2", "ppo.epochs=1", "engine.max_s=10"]


def _run(tmp_path, *args):
    ta.main(merge(common(tmp_path), BASE, list(args)))


def test_a_3v3_run_starts_from_a_2v2_policy(tmp_path):
    _run(tmp_path, "run=duo", "teams=[rogue+mage,mage+priest]", "max_iters=2")
    src = torch.load(tmp_path / "duo" / "ckpt_latest.pt", weights_only=False)
    assert src["config"]["team_size"] == 2
    # lr 0: the 3v3 run's weights stay the 2v2 policy's through its first iteration
    _run(tmp_path, "run=trio", "comps=[rogue+mage+priest:rogue+mage+priest]", "max_iters=1", "ppo.lr=0",
         f"init_from={tmp_path / 'duo' / 'ckpt_latest.pt'}")
    ck = torch.load(tmp_path / "trio" / "ckpt_latest.pt", weights_only=False)
    assert ck["config"]["team_size"] == 3 and ck["iter"] == 1
    assert all(torch.equal(ck["policy"][k], v) for k, v in src["policy"].items())
    meta = json.loads((tmp_path / "trio" / "run.json").read_text())
    assert meta["init_from"]["iter"] == src["iter"] and meta["init_from"]["team_size"] == 2
    assert len(ck["pool"]) <= 2      # a fresh pool: the start policy (and this run's own snapshots), not the 2v2 pool
    # a resume ignores init_from (it continues the run's own checkpoint)
    _run(tmp_path, "run=trio", "comps=[rogue+mage+priest:rogue+mage+priest]", "max_iters=2", "resume=true",
         "init_from=does-not-exist.pt")
    assert torch.load(tmp_path / "trio" / "ckpt_latest.pt", weights_only=False)["iter"] == 2


def test_init_from_refuses_another_network(tmp_path):
    _run(tmp_path, "run=duo", "teams=[rogue+mage,mage+priest]", "max_iters=1")
    src = tmp_path / "duo" / "ckpt_latest.pt"
    with pytest.raises(SystemExit):     # another model.hidden
        _run(tmp_path, "run=wide", "comps=[rogue+mage:rogue+mage]", "max_iters=1", f"init_from={src}",
             "model.hidden=48")
    ck = torch.load(src, weights_only=False)
    ck["config"]["arch"] = "lstm"
    torch.save(ck, tmp_path / "lstm.pt")
    with pytest.raises(SystemExit):     # an LSTM checkpoint
        _run(tmp_path, "run=rec", "comps=[rogue+mage:rogue+mage]", "max_iters=1", f"init_from={tmp_path / 'lstm.pt'}")
