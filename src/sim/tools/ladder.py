"""Play a checkpoint against older checkpoints (its own milestones) to see whether training still improves
or cycles: self-play can learn to beat its current self and forget how to beat an older strategy.

  python tools/ladder.py runs/duel4/ckpt_latest.pt runs/duel4/ckpt_it0*.pt --games 128
  python tools/ladder.py runs/arena1/ckpt_latest.pt runs/arena1/ckpt_it0*.pt --games 256

Duel: every class pairing, the checkpoint on both sides (so first-mover and class effects cancel out; 50% =
equal strength; a timeout counts half). `by_class` compares the two playing the same class: 0.5 + (A's score
as that class - B's score as that class) / 2. Arena (2v2, 3v3): the checkpoint as team 0 against the other as team 1
in the run's first evaluation pair, two seeds. Checkpoints of another
observation size are skipped. Writes <checkpoint dir>/ladder_<name>.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(REPO / "tools"))
from duelgym import core  # noqa: E402
from trainkit.ckpt import arch_kw, compile_rules_of, globals_override_of, ruleset_of, sim_timing  # noqa: E402


def duel_policy(path, dev):
    from train_selfplay import Policy
    ck = torch.load(path, map_location=dev, weights_only=False)
    c = ck["config"]
    pol = Policy(c["obs_dim"], c["n_classes"], c["hidden"], cast_idx=c.get("cast_idx", -1), **arch_kw(c)).to(dev)
    pol.load_state_dict(ck["policy"])
    pol.eval()
    return pol, ck


def duel_match(A, B, R, man, n, dev, seed, timing: dict):
    """A against B in every class pairing, A in slot 0 for half of the duels and in slot 1 for the rest, at A's
    decision timing (`timing`: trainkit.ckpt.sim_timing)."""
    from train_selfplay import env_action
    nc = len(man.classes)
    pairs = [(i, j) for i in range(nc) for j in range(nc)]
    mu = np.array([p for p in pairs for _ in range(2 * n)], np.int32)
    a_slot = np.array([s for _ in pairs for s in [0] * n + [1] * n], np.int32)
    N = len(mu)
    sim = core.DuelCore(R, num_envs=N, num_threads=8, **timing)
    res = np.full(N, -1.0)       # 1 A won, 0 A lost, 0.5 timeout or draw
    try:
        sim.set_matchups(mu)
        sim.set_bots(np.zeros((N, 2), np.int32))
        obs, masks = sim.reset(seed)
        cls = torch.as_tensor(mu, device=dev).long().view(N * 2)
        is_a = torch.zeros(N, 2, dtype=torch.bool, device=dev)
        is_a[torch.arange(N), torch.as_tensor(a_slot, device=dev).long()] = True
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev).view(N * 2, -1)
                m = torch.as_tensor(masks, device=dev).bool().view(N * 2, -1)
                act = torch.where(is_a.view(N * 2, 1), A.act(o, cls, m)[0], B.act(o, cls, m)[0])
            obs, masks, _, done, _, _, st = sim.step(env_action(act).view(N, 2, 3).cpu().numpy().astype(np.int32))
            for e in np.flatnonzero(done.astype(bool) & (res < 0)):
                w = int(st["winner"][e])
                res[e] = 0.5 if w >= 2 else float(w == a_slot[e])
            if (res >= 0).all():
                break
    finally:
        sim.close()
    a_cls = mu[np.arange(N), a_slot]
    b_cls = mu[np.arange(N), 1 - a_slot]
    keys = [c["key"] for c in man.classes]
    # per class: A playing it against B playing it (each against every class), 0.5 = equally strong
    by = {keys[c]: round(0.5 + (float(res[a_cls == c].mean()) - float(1.0 - res[b_cls == c].mean())) / 2.0, 3)
          for c in range(nc)}
    return {"score": round(float(res.mean()), 3), "timeouts": round(float((res == 0.5).mean()), 3), "n": int(N),
            "by_class": by}


def arena_match(A, B, R, man, n, dev, cfg):
    import eval_arena as ea
    comp = list(cfg["comps_idx"][0])
    w = l = o = 0
    for seed in (11, 1_000_011):   # env i starts from seed + i: the two seeds must be more than n apart
        r = ea.play(A, B, R, man, comp, n, dev, cfg, False, seed)
        w, l, o = w + r["win"], l + r["loss"], o + r["timeout"] + r["draw"]
    t = w + l + o
    return {"score": round((w + 0.5 * o) / t, 3), "win": round(w / t, 3), "loss": round(l / t, 3),
            "timeouts": round(o / t, 3), "n": t}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ckpt")
    ap.add_argument("others", nargs="+")
    ap.add_argument("--games", type=int, default=128, help="duels per pairing and side / arena matches per seed")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    a = ap.parse_args()
    dev = torch.device(a.device)
    ck = torch.load(a.ckpt, map_location=dev, weights_only=False)
    R, man, _ = compile_rules_of(ck["config"])
    arena = ck["config"].get("mode") == "arena"
    if arena:
        import eval_arena as ea
        A = ea.load(a.ckpt, R, dev)[0]
    else:
        A = duel_policy(a.ckpt, dev)[0]
    out = {}
    for other in a.others:
        if Path(other).resolve() == Path(a.ckpt).resolve():
            continue
        oc = torch.load(other, map_location="cpu", weights_only=False)
        if oc["config"].get("obs_dim") != ck["config"]["obs_dim"]:
            print(f"skip {Path(other).name}: another observation size")
            continue
        if ruleset_of(oc["config"]) != ruleset_of(ck["config"]):
            print(f"skip {Path(other).name}: another rule set {ruleset_of(oc['config'])}")
            continue
        if sim_timing(oc["config"]) != sim_timing(ck["config"]):
            print(f"skip {Path(other).name}: another decision timing {sim_timing(oc['config'])}")
            continue
        if globals_override_of(oc["config"]) != globals_override_of(ck["config"]):
            print(f"skip {Path(other).name}: other server-timing globals {globals_override_of(oc['config'])}")
            continue
        if arena:
            r = arena_match(A, ea.load(other, R, dev)[0], R, man, a.games, dev, ck["config"])
        else:
            r = duel_match(A, duel_policy(other, dev)[0], R, man, a.games, dev, 4242, sim_timing(ck["config"]))
        out[Path(other).stem] = {"iter": oc.get("iter"), **r}
        print(f"{Path(a.ckpt).name} (iter {ck.get('iter')}) vs {Path(other).name} (iter {oc.get('iter')}): "
              f"score {r['score']:.3f}  timeouts {r['timeouts']:.3f}  "
              + (f"by class {r['by_class']}" if "by_class" in r else f"win {r['win']:.3f} loss {r['loss']:.3f}"),
              flush=True)
    dst = Path(a.ckpt).parent / f"ladder_{Path(a.ckpt).stem}.json"
    dst.write_text(json.dumps({"ckpt": str(a.ckpt), "iter": ck.get("iter"), "mode": "arena" if arena else "duel",
                               "games": a.games, "results": out}, indent=1), encoding="utf-8")
    print("wrote", dst)


if __name__ == "__main__":
    main()
