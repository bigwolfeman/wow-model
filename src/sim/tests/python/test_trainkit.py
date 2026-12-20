"""trainkit: the Hydra configs (configs/), the timing derived from them, the bounded checkpoints and the
rollout/update schedule shared by the three trainers."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("hydra")
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core  # noqa: E402
from trainkit import config as tc  # noqa: E402
from trainkit.ckpt import Checkpoints, arch_kw, prune_replays, sim_timing, thin  # noqa: E402
from trainkit.loop import Updater, drive  # noqa: E402


@pytest.mark.parametrize("name", ["train/duel", "train/arena", "train/arena_lstm"])
def test_the_upstream_configs_give_the_upstream_numbers(name):
    """The defaults are the upstream argparse trainers at 50 ms ticks and frame skip 2: gamma 1, GAE lambda 0.95,
    a 180 s limit of 3600 ticks, an opponent change every 10 iterations, upstream's network sizes."""
    cfg = tc.compose(name, ["sim=upstream"])
    tm = tc.timing(cfg)
    assert (tm.tick_ms, tm.frame_skip, tm.decision_hz) == (50, 2, 10.0) and cfg.sim.ruleset == "wotlk335"
    f32 = torch.float32                                 # the GAE tensors are fp32: the same lambda bit for bit
    assert tm.gamma == 1.0 and torch.tensor(tm.gae_lambda, dtype=f32) == torch.tensor(0.95, dtype=f32)
    assert tm.max_ticks == core.DEFAULT_CONFIG["max_ticks"] == 3600 and tm.opp_every == 10
    assert cfg.model.hidden == (1024 if name.endswith("lstm") else 512) and cfg.model.head_hidden == cfg.model.hidden // 2
    kw = tc.eval_sim_kw(cfg, tm)
    assert {k: kw[k] for k in ("tick_ms", "frame_skip", "max_ticks")} == {"tick_ms": 50, "frame_skip": 2,
                                                                          "max_ticks": 3600}
    core.make_config(**tc.train_sim_kw(cfg, tm))       # every engine / reward / rand key is a real config field


def test_the_default_is_20hz_and_keeps_every_time_in_seconds():
    """The default sim=hz20: a decision every 50 ms tick (the stock CMaNGOS world update). The time limit, the GAE
    half-life and the opponent change keep their game-time meaning; only the per-decision numbers change."""
    up = tc.timing(tc.compose("train/duel", ["sim=upstream"]))
    for name in ("train/duel", "train/arena", "train/arena_lstm"):
        hz = tc.timing(tc.compose(name))
        assert (hz.tick_ms, hz.frame_skip, hz.decision_hz) == (50, 1, 20.0)
        assert hz.max_ticks == up.max_ticks == 3600
        assert up.gae_lambda < hz.gae_lambda < 1.0
        assert hz.gae_lambda ** (1 / hz.decision_s) == pytest.approx(up.gae_lambda ** (1 / up.decision_s))
        assert hz.gae_lambda == pytest.approx(0.95 ** 0.5)
        assert hz.opp_every == 20 and hz.rollout_s == pytest.approx(64 * 0.05)
    g = tc.timing(tc.compose("train/duel", ["ppo.gamma_half_life_s=10"]))
    assert g.gamma ** (10.0 / g.decision_s) == pytest.approx(0.5)


def test_the_ruleset_key_reaches_the_rules():
    """sim.ruleset names data/rules/<ruleset>; a name without rules fails loud before any training."""
    import train_selfplay as ts
    with pytest.raises(Exception, match="no_such_rules"):
        ts.main(["sim.ruleset=no_such_rules", "wandb.mode=disabled", "review.enabled=false", "device=cpu"])


@pytest.mark.parametrize("trainer", ["train_selfplay", "train_arena", "train_arena_lstm"])
def test_a_tiny_default_run_at_20hz_async(tmp_path, trainer):
    """The default config (20 Hz) with rollout=async trains, logs its timing and policy lag, and checkpoints."""
    import csv
    import importlib
    tr = importlib.import_module(trainer)
    ov = [f"paths.runs_root={tmp_path}", "wandb.mode=disabled", "review.enabled=false", "device=cpu", "threads=2",
          "run=t", "envs=8", "ppo.rollout=8", "ppo.minibatches=2", "ppo.epochs=1", "model.hidden=32",
          "eval.envs=8", "record.every=0", "max_iters=3", "rollout=async", "engine.max_s=10"]
    if trainer != "train_selfplay":
        ov += ["comps=[rogue+mage:warrior+priest]"] + (["model.lstm_hidden=16", "ppo.bptt=4"]
                                                         if trainer.endswith("lstm") else [])
    tr.main(ov)
    with open(tmp_path / "t" / "progress.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["time/iter"] for r in rows] == ["1", "2", "3"]
    assert [r["time/policy_lag"] for r in rows] == ["0", "1", "1"]
    assert all(float(r["time/update_s"]) > 0 and float(r["time/rollout_s"]) >= 0 for r in rows)
    ck = torch.load(tmp_path / "t" / "ckpt_latest.pt", weights_only=False)
    assert ck["iter"] == 3 and ck["config"]["sim"]["frame_skip"] == 1 and ck["config"]["ruleset"] == "wotlk335"
    assert sim_timing(ck["config"]) == {"tick_ms": 50, "frame_skip": 1, "max_ticks": 200}


def test_globals_override_reaches_the_rules_and_the_checkpoint(tmp_path):
    """sim.globals_override (ruleset.TRAINER_GLOBALS) compiles into the run's rules and is stored in the checkpoint,
    so every tool that replays it plays the same server; an unknown key fails before any training"""
    import train_selfplay as ts
    from trainkit.ckpt import compile_rules_of
    with pytest.raises(KeyError, match="armor_cap_pct"):
        ts.main([f"paths.runs_root={tmp_path}", "wandb.mode=disabled", "review.enabled=false", "device=cpu",
                 "+sim.globals_override.armor_cap_pct=50"])
    ov = [f"paths.runs_root={tmp_path}", "wandb.mode=disabled", "review.enabled=false", "device=cpu", "amp=none",
          "threads=2", "run=g", "envs=8", "ppo.rollout=8", "ppo.minibatches=2", "ppo.epochs=1", "model.hidden=32",
          "eval.envs=8", "record.every=0", "max_iters=1", "engine.max_s=10", "sim.ruleset=vanilla1121",
          "+sim.globals_override.session_latency_ms=100"]
    ts.main(ov)
    ck = torch.load(tmp_path / "g" / "ckpt_latest.pt", weights_only=False)
    assert ck["config"]["globals_override"] == {"session_latency_ms": 100} and ck["config"]["ruleset"] == "vanilla1121"
    R, _, _ = compile_rules_of(ck["config"])
    assert R.g.session_latency_ms == 100 and R.g.input_delay_ms == 30


def test_milestone_thinning_keeps_the_ends_and_spreads_the_rest():
    its = list(range(250, 250 * 41, 250))               # 40 milestones, keep 20
    drop = thin(its, 20)
    kept = sorted(set(its) - set(drop))
    assert len(kept) == 20 and kept[0] == its[0] and kept[-1] == its[-1]
    gaps = [b - a for a, b in zip(kept, kept[1:])]
    assert max(gaps) <= 2 * min(gaps)                    # spread over the whole run: no hole wider than twice another
    assert thin([1, 2, 3], 1) == [2, 1]


def test_checkpoints_stay_bounded(tmp_path):
    ck = Checkpoints(tmp_path, latest_every=1, milestone_every=1, milestone_keep=3, best_metric="eval/win_vs_bots")
    for it in range(1, 11):
        ck.save_latest({"iter": it})
        ck.maybe_milestone(it, lambda: {"iter": it})
        ck.offer_best(0.1 * (it % 4), lambda: {"iter": it})
    names = sorted(p.name for p in tmp_path.glob("*.pt"))
    assert len([n for n in names if n.startswith("ckpt_it")]) == 3 and "ckpt_it00010.pt" in names
    assert torch.load(tmp_path / "ckpt_best.pt", weights_only=False)["iter"] == 3     # 0.3 first reached at it 3
    assert torch.load(tmp_path / "ckpt_latest.pt", weights_only=False)["ckpt_best"] == pytest.approx(0.3)
    r = tmp_path / "replays"
    r.mkdir()
    for it in (1, 100, 200, 300):
        (r / f"it{it:05d}_a.jsonl").write_text("x")
        (r / f"it{it:05d}_b.jsonl").write_text("x")
    prune_replays(r, 2)
    assert sorted(p.name[:7] for p in r.glob("*.jsonl")) == ["it00200"] * 2 + ["it00300"] * 2


def test_old_checkpoints_read_as_upstream():
    assert sim_timing({}) == {"tick_ms": 50, "frame_skip": 2, "max_ticks": 3600}
    assert sim_timing({"sim": {"tick_ms": 33, "frame_skip": 1, "max_ticks": 5455}})["tick_ms"] == 33
    assert arch_kw({}) == {} and arch_kw({"hydra": {"model": {"torso_layers": 4, "head_hidden": 64,
                                                              "slot_class": False}}}, arena=True) == {
        "torso_layers": 4, "head_hidden": 64, "slot_class": False}


class _Lin(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.w = torch.nn.Parameter(torch.zeros(()))


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_the_schedule_and_its_policy_lag(mode):
    """sync: rollout k is sampled with theta_{k-1}. async: rollout 1 with theta_0, rollout k >= 2 with theta_{k-2}
    (one iteration of lag), and every update trains on the rollout of its own iteration."""
    learner = _Lin()
    actor = _Lin() if mode == "async" else learner
    bufs = [{}, {}]
    sampled, trained = {}, []
    n = {"rollout": 0}

    def collect(buf, model):
        n["rollout"] += 1
        buf["k"], buf["w"] = n["rollout"], float(model.w.detach())

    def update(buf):
        trained.append(buf["k"])
        sampled[buf["k"]] = buf["w"]
        with torch.no_grad():
            learner.w += 1.0           # theta_k = k
        return {"n": 1}

    up = Updater(mode, torch.device("cpu"))
    out = list(drive(up, bufs, actor, learner, collect, update, 10, 0, 0, lambda it, tot: it < 5, lambda it: (),
                     1 if mode == "async" else 0))
    up.close()
    assert [o[0] for o in out] == [1, 2, 3, 4, 5] and trained == [1, 2, 3, 4, 5] and out[-1][6]
    assert [o[1] for o in out][-1] == 50 and n["rollout"] == 5
    if mode == "sync":
        assert sampled == {k: k - 1.0 for k in range(1, 6)} and {o[5] for o in out} == {0}
    else:
        assert sampled == {1: 0.0, **{k: k - 2.0 for k in range(2, 6)}}
        assert [o[5] for o in out] == [0, 1, 1, 1, 1]


def test_review_rows_use_their_own_step_and_survive_a_pruned_video(tmp_path):
    """ReviewHook rows carry review/it (the record step shown), the flags every step, the video every video_every-th
    submitted step, and only the flags when the worker pruned the video before the poll."""
    pytest.importorskip("wandb")
    from types import SimpleNamespace
    from omegaconf import OmegaConf
    from trainkit.loop import ReviewHook
    hook = ReviewHook(OmegaConf.create({"enabled": False, "every": 10, "video_every": 2}), tmp_path, 10)
    vid = tmp_path / "a.mp4"
    vid.write_bytes(b"\x00" * 64)

    class Fake:
        def __init__(self):
            self.out = []

        def submit(self, paths, it):
            pass

        def poll(self):
            out, self.out = self.out, []
            return out
    hook.worker = Fake()
    for it in (10, 20, 30):
        hook.submit([tmp_path / "x.jsonl"], it)
    res = lambda it, p: SimpleNamespace(it=it, name="m", video_path=p, replay_path=None, flags={"idle": 0.5},  # noqa
                                        caption="c")
    hook.worker.out = [res(10, vid), res(20, vid), res(30, tmp_path / "gone.mp4")]
    with pytest.warns(UserWarning, match="pruned"):
        rows = hook.poll()
    assert [r["review/it"] for r in rows] == [10, 20, 30] and all(r["review/m/idle"] == 0.5 for r in rows)
    assert "review/m/video" in rows[0] and "review/m/video" not in rows[1]          # video_every 2: ordinals 0, 2
    assert "review/m/video" not in rows[2] and rows[2]["review/videos_missing"] == 1
    assert hook.owned == {10, 20, 30}
