"""Where does a training iteration's time go? Runs the trainers' rollout and PPO update for a few
iterations and times each phase: the engine step, host-to-device copies, the policy forward pass (learner
and pool opponents), device-to-host actions, GAE and the PPO update.

  python tools/profile_train.py --mode duel --envs 8192 --threads 16 --ckpt runs/duel4/ckpt_latest.pt
  python tools/profile_train.py --mode arena --envs 2048 --threads 12 --opp-slots 4 --ckpt runs/arena1/ckpt_latest.pt
  python tools/profile_train.py --mode duel --threads 1,2,4,8,16,32 --rollout-only   # engine thread scaling
  python tools/profile_train.py --mode duel --envs 4096,8192,16384 --json out.json   # batch-size sweep

Each configuration prints ms per iteration and the share of every phase, and the decisions per second
of the whole loop and of the engine alone. GPU phases are timed with torch.cuda.synchronize(), which the
real loop also pays once per step when it copies the actions back.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402
from duelgym.sampling import StackedActors  # noqa: E402

import train_arena  # noqa: E402
import train_selfplay  # noqa: E402


class Timer:
    def __init__(self, dev):
        self.cuda = dev.type == "cuda"
        self.t = {}

    def sync(self):
        if self.cuda:
            torch.cuda.synchronize()

    def __call__(self, name):
        timer = self

        class _Ctx:
            def __enter__(self):
                timer.sync()
                self.t0 = time.perf_counter()

            def __exit__(self, *a):
                timer.sync()
                timer.t[name] = timer.t.get(name, 0.0) + time.perf_counter() - self.t0
        return _Ctx()


def build(args, n_envs, threads, dev):
    R, man, _ = ruleset.compile_ruleset()
    E = core.enums()
    arena = args.mode == "arena"
    if arena:   # the live arena: radius 40, gates 66 yd apart, 4 pillars; 2v2 or 3v3 (--team-size)
        ts = args.team_size
        ns = argparse.Namespace(threads=threads, arena_radius=40.0, start_dist=66.0, countdown_ms=5000, pillars=4,
                                team_size=ts, damp=args.damp)
        sim = train_arena.make_sim(R, ns, n_envs, shaping_hp_coef=0.5, pin_memory=args.pin and dev.type == "cuda")
        spec = args.comps or ("rogue+mage+warrior:rogue+mage+warrior" if ts == 3 else "rogue+mage:rogue+mage")
        comps = train_arena.parse_comps(spec, man)
        if len(comps[0]) != 2 * ts:
            raise SystemExit("--comps must match --team-size")
        mu = np.array([comps[i % len(comps)] for i in range(n_envs)], np.int32)
    else:
        sim = core.DuelCore(R, num_envs=n_envs, num_threads=threads, shaping_hp_coef=0.5,
                            pin_memory=args.pin and dev.type == "cuda")
        mus = train_selfplay.parse_matchups("all", man)
        mu = np.array([mus[i % len(mus)] for i in range(n_envs)], np.int32)
    sim.set_matchups(mu)
    U = sim.units
    n_pool, n_bot = int(n_envs * args.pool_frac), int(n_envs * args.bot_frac)
    kind = np.zeros(n_envs, np.int32)
    kind[n_envs - n_pool - n_bot:n_envs - n_bot] = 1
    kind[n_envs - n_bot:] = 2
    bots = np.zeros((n_envs, U), np.int32)
    opp_agents = list(range(U // 2, U)) if arena else [1]
    for k in opp_agents:
        bots[kind == 2, k] = [E["BOT_" + man.classes[c]["class"].upper()] for c in mu[kind == 2, k]]
    sim.set_bots(bots)
    names = sim.obs_names()
    D = sim.obs_dim
    cast_idx = names.index("self.casting")
    if arena:
        make = lambda: train_arena.make_policy_for(names, R, args.hidden, dev)  # noqa: E731
    else:
        make = lambda: train_selfplay.Policy(D, R.n_classes, args.hidden, cast_idx=cast_idx).to(dev)  # noqa: E731
    pol = make()
    if args.ckpt:
        ck = torch.load(args.ckpt, map_location=dev, weights_only=False)
        if ck["config"].get("obs_dim") == D and ck["config"].get("hidden", args.hidden) == args.hidden:
            pol.load_state_dict(ck["policy"])
        else:
            print(f"   (--ckpt skipped: obs_dim/hidden differ from this build)", flush=True)
    k = max(1, args.opp_slots)
    opps = [make() for _ in range(k)]
    for o in opps:
        o.load_state_dict(pol.state_dict())
        o.eval()
    pool_envs = np.flatnonzero(kind == 1)
    rows = []
    for j in range(k):
        es = pool_envs[np.arange(len(pool_envs)) % k == j]
        rows.append(torch.as_tensor((es[:, None] * U + np.asarray(opp_agents)[None, :]).ravel(), device=dev))
    StackedActors.STACK = not args.no_stack
    stack = StackedActors(opps, rows)
    stack.refresh()
    learn = np.ones((n_envs, U), bool)
    learn[kind != 0, opp_agents[0]:] = False
    return dict(sim=sim, R=R, U=U, D=D, mu=mu, pol=pol, opps=opps, rows=rows, learn=learn, arena=arena,
                n_pool=n_pool, stack=stack)


def profile(args, n_envs, threads, dev):
    S = build(args, n_envs, threads, dev)
    sim, U, D, pol, arena = S["sim"], S["U"], S["D"], S["pol"], S["arena"]
    N, T = n_envs, args.rollout
    MD = core.MASK_DIM
    TN = core.N_TARGETS
    A = 4 if arena else 3
    env_action = train_arena.env_action if arena else train_selfplay.env_action
    cls_t = torch.as_tensor(S["mu"], device=dev).long()
    learn_t = torch.as_tensor(S["learn"], device=dev)
    opt = torch.optim.Adam(pol.parameters(), lr=1e-5, eps=1e-5,     # tiny lr: keep the policy realistic
                           fused=dev.type == "cuda" and not args.no_fused)
    amp = args.amp == "bf16" and dev.type == "cuda"

    def autocast():
        return torch.autocast("cuda", dtype=torch.bfloat16, enabled=amp)
    mshape = (T, N, U, TN, MD) if arena else (T, N, U, MD)
    buf_obs = torch.zeros((T, N, U, D), device=dev)
    buf_mask = torch.zeros(mshape, dtype=torch.bool, device=dev)
    buf_act = torch.zeros((T, N, U, A), dtype=torch.long, device=dev)
    buf_logp = torch.zeros((T, N, U), device=dev)
    buf_val = torch.zeros((T, N, U), device=dev)
    buf_rew = torch.zeros((T, N, U), device=dev)
    buf_done = torch.zeros((T, N), device=dev)
    obs, masks = sim.reset(7)
    tm = Timer(dev)
    if dev.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    per_iter = []
    for it in range(args.warmup + args.iters):
        tm.t = {}
        t_it = time.perf_counter()
        pol.eval()
        for t in range(T):
            with tm("h2d"):
                o = torch.from_numpy(obs).to(dev, non_blocking=True)
                m = torch.from_numpy(masks).to(dev, non_blocking=True).bool()
            with torch.no_grad(), autocast():
                fo = o.view(N * U, D)
                fm = m.view(N * U, TN, MD) if arena else m.view(N * U, MD)
                fc = cls_t.view(N * U)
                with tm("fwd_learner"):
                    act, logp, _, v = pol.act(fo, fc, fm)
                if S["n_pool"]:
                    with tm("fwd_opponents"):
                        act = S["stack"].act(act, fo, fc, fm)
            with tm("store"):
                buf_obs[t] = o
                buf_mask[t] = m
                buf_act[t] = act.view(N, U, A)
                buf_logp[t] = logp.view(N, U)
                buf_val[t] = v.view(N, U)
            with tm("d2h"):
                a_np = env_action(act).view(N, U, A).cpu().numpy().astype(np.int32)
            with tm("env_step"):
                obs, masks, rew, done, _, _, st = sim.step(a_np)
            with tm("store"):
                buf_rew[t] = torch.from_numpy(rew).to(dev, non_blocking=True)
                buf_done[t] = torch.from_numpy(done).to(dev, non_blocking=True).float()
        if args.rollout_only:
            per_iter.append((time.perf_counter() - t_it, dict(tm.t)))
            continue
        with tm("gae"), torch.no_grad():
            o = torch.as_tensor(obs, device=dev).view(N * U, D)
            last_v = pol.value_of(o, cls_t.view(N * U)).view(N, U)
            adv = torch.zeros_like(buf_rew)
            gae = torch.zeros(N, U, device=dev)
            for t in reversed(range(T)):
                nv = last_v if t == T - 1 else buf_val[t + 1]
                nonterm = (1.0 - buf_done[t]).unsqueeze(-1)
                delta = buf_rew[t] + nv * nonterm - buf_val[t]
                gae = delta + 0.95 * nonterm * gae
                adv[t] = gae
            ret = adv + buf_val
        with tm("ppo_update"):
            pol.train()
            lm = learn_t.unsqueeze(0).expand(T, N, U).reshape(-1)
            b_obs = buf_obs.view(-1, D)[lm]
            b_mask = (buf_mask.view(-1, TN, MD) if arena else buf_mask.view(-1, MD))[lm]
            b_act = buf_act.view(-1, A)[lm]
            b_logp = buf_logp.view(-1)[lm]
            b_adv = adv.view(-1)[lm]
            b_ret = ret.view(-1)[lm]
            b_cls = cls_t.unsqueeze(0).expand(T, N, U).reshape(-1)[lm]
            nb = b_obs.shape[0]
            mb = max(1, nb // args.minibatches)
            for _ in range(args.epochs):
                perm = torch.randperm(nb, device=dev)
                for s in range(0, nb, mb):
                    idx = perm[s:s + mb]
                    with autocast():
                        _, lp, ent, vv = pol.act(b_obs[idx], b_cls[idx], b_mask[idx], action=b_act[idx])
                    vv = vv.float()
                    a = b_adv[idx]
                    a = (a - a.mean()) / (a.std() + 1e-8)
                    ratio = torch.exp(lp - b_logp[idx])
                    pg = -torch.min(ratio * a, torch.clamp(ratio, 0.8, 1.2) * a).mean()
                    loss = pg + 0.5 * 0.5 * F.mse_loss(vv, b_ret[idx]) - 0.01 * ent.mean()
                    opt.zero_grad(set_to_none=True)
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(pol.parameters(), 0.5)
                    opt.step()
        per_iter.append((time.perf_counter() - t_it, dict(tm.t)))
    sim.close()
    runs = per_iter[args.warmup:]
    wall = float(np.median([r[0] for r in runs]))
    phases = {}
    for k in runs[0][1]:
        phases[k] = float(np.median([r[1].get(k, 0.0) for r in runs]))
    decisions = T * N * U
    out = {"mode": args.mode, "envs": N, "threads": threads, "rollout": T, "hidden": args.hidden,
           "amp": args.amp, "pin": args.pin, "stack": not args.no_stack, "fused": not args.no_fused,
           "ms_per_iter": round(wall * 1000, 1),
           "decisions_per_s": round(decisions / wall),
           "env_only_decisions_per_s": round(decisions / phases["env_step"]),
           "phases_ms": {k: round(v * 1000, 1) for k, v in phases.items()},
           "phases_pct": {k: round(100 * v / wall, 1) for k, v in phases.items()},
           "spread_pct": round(100 * (max(r[0] for r in runs) - min(r[0] for r in runs)) / wall, 1)}
    if dev.type == "cuda":
        out["gpu_peak_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
        out["gpu"] = torch.cuda.get_device_name()
    return out


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--mode", choices=["duel", "arena"], default="duel")
    ap.add_argument("--team-size", type=int, default=2, choices=[2, 3], help="arena: 2v2 or 3v3")
    ap.add_argument("--comps", default="", help='arena matchups (default: rogue+mage[+warrior] mirrors)')
    ap.add_argument("--damp", action="store_true", help="arena: the growing dampening on")
    ap.add_argument("--envs", default="8192", help="comma list to sweep")
    ap.add_argument("--threads", default="16", help="comma list to sweep")
    ap.add_argument("--rollout", type=int, default=64)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--minibatches", type=int, default=8)
    ap.add_argument("--hidden", type=int, default=512)
    ap.add_argument("--pool-frac", type=float, default=0.25)
    ap.add_argument("--bot-frac", type=float, default=0.15)
    ap.add_argument("--opp-slots", type=int, default=1, help="pool opponent models (the 2v2 league uses 4)")
    ap.add_argument("--ckpt", default="")
    ap.add_argument("--iters", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--rollout-only", action="store_true", help="skip GAE and the update (engine scaling sweeps)")
    ap.add_argument("--amp", choices=["none", "bf16"], default="none")
    ap.add_argument("--no-pin", dest="pin", action="store_false", help="pageable host buffers (the old loop)")
    ap.add_argument("--no-stack", action="store_true", help="one forward call per opponent model (the old loop)")
    ap.add_argument("--no-fused", action="store_true", help="the plain Adam step")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    dev = torch.device(args.device)
    results = []
    print(f"cpu: {os.cpu_count()} logical cores; device {dev}"
          + (f" ({torch.cuda.get_device_name()})" if dev.type == "cuda" else ""), flush=True)
    for n in [int(x) for x in args.envs.split(",")]:
        for th in [int(x) for x in args.threads.split(",")]:
            r = profile(args, n, th, dev)
            results.append(r)
            ph = "  ".join(f"{k} {v:.0f}ms ({r['phases_pct'][k]:.0f}%)" for k, v in r["phases_ms"].items())
            print(f"{args.mode} envs {n} threads {th}: {r['ms_per_iter']:.0f} ms/iter, "
                  f"{r['decisions_per_s']:,} decisions/s (engine alone {r['env_only_decisions_per_s']:,}/s), "
                  f"spread {r['spread_pct']}%" + (f", GPU peak {r['gpu_peak_gb']} GB" if "gpu_peak_gb" in r else ""),
                  flush=True)
            print(f"   {ph}", flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
