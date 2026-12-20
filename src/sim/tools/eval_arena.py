"""Evaluate an arena checkpoint (python/train_arena.py, 2v2 or 3v3): its team against the scripted bot team and,
optionally, against an older checkpoint; win rates, match lengths and crowd control per class.

  python tools/eval_arena.py runs/arena3/ckpt_latest.pt --matches 512
  python tools/eval_arena.py runs/arena3/ckpt_latest.pt --vs runs/arena3/ckpt_it00250.pt
  python tools/eval_arena.py runs/arena3/ckpt_latest.pt --comps "rogue+mage:warrior+mage"   # chosen pairs only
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
from duelgym import core  # noqa: E402
import train_arena as ta  # noqa: E402
from trainkit.ckpt import arch_kw, compile_rules_of_file, sim_timing  # noqa: E402


def load(path, R, dev):
    ck = torch.load(path, map_location=dev, weights_only=False)
    cfg = ck["config"]
    if cfg.get("n_targets", 2) != core.N_TARGETS:
        raise SystemExit(f"{path}: a checkpoint from before ABI 9 (2 enemy targets); it cannot play this engine")
    pol = ta.make_policy_for(cfg["obs_names"], R, cfg["hidden"], dev, stop_cast=False, **arch_kw(cfg, arena=True))
    pol.load_state_dict(ck["policy"])
    pol.eval()
    return pol, ck


def run_args(cfg) -> argparse.Namespace:
    """The checkpoint's arena layout, rules and decision timing as the trainer's argument namespace (a Hydra-trained
    checkpoint carries the full engine config in "engine"; tick_ms / frame_skip come from the sim it trained in)."""
    keys = ("arena_radius", "start_dist", "countdown_ms", "pillars", "team_size", "arena_heal_done", "damp",
            "damp_start", "damp_rate", "damp_step", "damp_max", "max_s", "damp_delay", "damp_start_healer",
            "first_death", "engine")
    ns = argparse.Namespace(**{k: cfg[k] for k in keys if k in cfg})
    tm = sim_timing(cfg)
    ns.tick_ms, ns.frame_skip = tm["tick_ms"], tm["frame_skip"]
    ns.ruleset = cfg.get("ruleset", "wotlk335")
    ns.threads = 8
    return ns


def play(pol, opp, R, man, comp, n, dev, cfg, greedy, seed):
    """Team 0 = `pol`, team 1 = `opp` (a policy) or the class bots (opp None)."""
    E = core.enums()
    U = len(comp)
    ts = U // 2
    ns = run_args(cfg)
    ns.team_size = ts
    sim = ta.make_sim(R, ns, n)
    out = {"win": 0, "loss": 0, "timeout": 0, "draw": 0, "seconds": [], "cc": np.zeros(U), "loc_ms": np.zeros(U),
           "casts": np.zeros((U, core.MAX_SLOTS)), "used": np.zeros((U, core.MAX_SLOTS)), "first_death": np.zeros(U),
           "heal": np.zeros(U), "damp_end": []}
    try:
        mu = np.array([comp] * n, np.int32)
        sim.set_matchups(mu)
        bots = np.zeros((n, U), np.int32)
        if opp is None:
            for k in range(ts, U):
                bots[:, k] = E["BOT_" + man.classes[comp[k]]["class"].upper()]
        sim.set_bots(bots)
        obs, masks = sim.reset(seed)
        fin = np.zeros(n, bool)
        ia = sim.obs_names().index("self.alive")
        first = np.full(n, -1)   # the first unit to die in each match
        cls = torch.as_tensor(mu, device=dev).long().view(-1)
        team1 = torch.zeros(n, U, dtype=torch.bool, device=dev)
        team1[:, ts:] = True
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev).view(n * U, -1)
                m = torch.as_tensor(masks, device=dev).bool().view(n * U, core.N_TARGETS, -1)
                act, _, _, _ = pol.act(o, cls, m, greedy=greedy)
                if opp is not None:
                    oact, _, _, _ = opp.act(o, cls, m, greedy=greedy)
                    act = torch.where(team1.view(n * U, 1), oact, act)
            obs, masks, _, done, _, _, st = sim.step(ta.env_action(act).view(n, U, 4).cpu().numpy().astype(np.int32))
            dead = obs[..., ia] < 0.5
            for e in np.flatnonzero(~done.astype(bool) & ~fin & (first < 0) & dead.any(1)):
                first[e] = int(np.argmax(dead[e]))
            for e in np.flatnonzero(done.astype(bool) & ~fin & (first < 0)):   # the obs of a finished match is reset
                gone = st["hp_frac"][e][:U] <= 0.0
                if gone.any():
                    first[e] = int(np.argmax(gone))
            for e in np.flatnonzero(done.astype(bool) & ~fin):
                if first[e] >= 0:
                    out["first_death"][first[e]] += 1
                w = int(st["winner"][e])
                out["win" if w == 0 else "loss" if w == 1 else "timeout" if w == 2 else "draw"] += 1
                out["seconds"].append(float(st["ticks"][e]) * sim.cfg.tick_ms / 1000.0)
                out["cc"] += st["cc_landed"][e][:U]
                out["loc_ms"] += st["loc_ms"][e][:U]
                out["casts"] += st["casts"][e][:U]
                out["used"] += st["casts"][e][:U] > 0
                out["heal"] += st["heal_done"][e][:U]
                out["damp_end"].append(float(st["damp_pct"][e]))
            fin |= done.astype(bool)
            if fin.all():
                break
    finally:
        sim.close()
    return out


def record(a, pol, opp, ck, R, man, dev, comps):
    """Sample matches like the evaluation (team 0 = the checkpoint, team 1 = --vs or the bots) as replays."""
    from duelgym import recorder
    E = core.enums()
    cfg = ck["config"]
    out_dir = Path(a.ckpt).parent / "arena_replays"
    out_dir.mkdir(exist_ok=True)
    tag = f"vs-{Path(a.vs).stem}" if a.vs else "vs-bots"
    for comp in comps:
        ci = torch.as_tensor(list(comp), device=dev).long()
        U = len(comp)
        ts = U // 2

        def policy(obs, masks):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev)
                m = torch.as_tensor(masks, device=dev).bool()
                act = pol.act(o, ci, m, greedy=a.greedy)[0]
                if opp is not None:
                    act = torch.cat([act[:ts], opp.act(o, ci, m, greedy=a.greedy)[0][ts:]])
            return ta.env_action(act).cpu().numpy()

        bots = [0] * ts + ([E["BOT_" + man.classes[comp[k]]["class"].upper()] for k in range(ts, U)]
                           if opp is None else [0] * ts)
        ns = run_args(cfg)
        ns.team_size = ts
        for r in range(a.replays):
            seed = 5000 + r
            p = out_dir / f"it{ck.get('iter', 0):05d}_{ta.comp_name(man, comp).replace('+', '-')}_{tag}_s{seed}.jsonl"
            recorder.record_arena(R, man, list(comp), bots, seed=seed, policy=policy, path=p, sim_kw=ta.sim_kw_of(ns),
                                  ruleset_name=ns.ruleset)
    print("replays in", out_dir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("--vs", help="an older checkpoint as team 1 (default: the scripted bots)")
    ap.add_argument("--matches", type=int, default=512)
    ap.add_argument("--comps", default=None, help="evaluate these matchups (default: the run's evaluation pairs)")
    ap.add_argument("--greedy", action="store_true")
    ap.add_argument("--replays", type=int, default=0,
                    help="also record this many matches per comp to <checkpoint dir>/arena_replays/ for the viewers")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    a = ap.parse_args()
    dev = torch.device(a.device)
    R, man, _ = compile_rules_of_file(a.ckpt)
    pol, ck = load(a.ckpt, R, dev)
    opp = load(a.vs, R, dev)[0] if a.vs else None
    cfg = ck["config"]
    comps = ta.parse_comps(a.comps, man) if a.comps else [tuple(c) for c in cfg["comps_idx"]]
    res = {}
    for comp in comps:
        name = ta.comp_name(man, comp)
        U = len(comp)
        o = play(pol, opp, R, man, list(comp), a.matches, dev, cfg, a.greedy, 1234)
        n = a.matches
        mins = sum(o["seconds"]) / 60.0
        tag = [f"slot{k} {man.classes[comp[k]]['key']}" for k in range(U)]
        res[name] = {"team0_win": round(o["win"] / n, 3), "team1_win": round(o["loss"] / n, 3),
                     "timeout": round(o["timeout"] / n, 3), "draw": round(o["draw"] / n, 3),
                     "mean_s": round(float(np.mean(o["seconds"])), 1),
                     "damp_end": round(float(np.mean(o["damp_end"])), 2),
                     "cc_per_min": {tag[k]: round(float(o["cc"][k]) / mins, 2) for k in range(U)},
                     "heal_per_min": {tag[k]: round(float(o["heal"][k]) / mins, 1) for k in range(U)},
                     "died_first": {tag[k]: round(float(o["first_death"][k]) / n, 3) for k in range(U)},
                     # per slot and ability: casts per match and the share of matches it was used in (team 0 = the
                     # evaluated checkpoint)
                     "abilities": {tag[k]: {
                         sk: {"per_match": round(float(o["casts"][k][si]) / n, 3),
                              "used_pct": round(float(o["used"][k][si]) / n * 100, 1)}
                         for si, sk in enumerate(man.classes[comp[k]]["slots"])} for k in range(U)}}
        short = {k: v for k, v in res[name].items() if k != "abilities"}
        print(f"{name} vs {'checkpoint ' + Path(a.vs).name if a.vs else 'bots'}: {json.dumps(short)}")
    if a.replays:
        record(a, pol, opp, ck, R, man, dev, comps)
    out = Path(a.ckpt).parent / f"eval_arena_{'vs_' + Path(a.vs).stem if a.vs else 'bots'}.json"
    out.write_text(json.dumps({"ckpt": str(a.ckpt), "iter": ck.get("iter"), "vs": a.vs, "results": res}, indent=2))
    print("wrote", out)


if __name__ == "__main__":
    main()
