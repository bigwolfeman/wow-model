"""Head-to-head arena matches between two checkpoints of the same observation layout: feed-forward (train_arena.py)
or recurrent (train_arena_lstm.py), in any mix, e.g. the LSTM run against its feed-forward twin.

  python tools/h2h_arena.py runs/arena3l/ckpt_latest.pt runs/arena3/ckpt_latest.pt --matches 16
  python tools/h2h_arena.py runs/arena4l/ckpt_latest.pt runs/arena4/ckpt_latest.pt --matches 128 --greedy

Every comp pair of A's run (its comps_idx: for a --teams run every ordered pair of teams) is played `--matches` times
with A as team 0 and as many times with A as team 1, so side and comp effects cancel out. A's score: win 1, loss 0,
timeout or draw 0.5; 0.5 = equal strength. Sampled actions unless --greedy (the training plays sampled). The first
match of every env counts; the LSTM states start at zero and are reset with the env. Rules (time limit, dampening,
arena layout) come from A's checkpoint. Writes <A's dir>/h2h_<A stem>_vs_<B run>_<B stem>.json.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(REPO / "tools"))
from duelgym import core, ruleset  # noqa: E402
import train_arena as ta  # noqa: E402
import train_arena_lstm as tal  # noqa: E402
import eval_arena as ea  # noqa: E402
from trainkit.ckpt import arch_kw, ruleset_of_file  # noqa: E402


def load_any(path, R, dev):
    """(policy, checkpoint, recurrent?) for a train_arena or train_arena_lstm checkpoint."""
    ck = torch.load(path, map_location=dev, weights_only=False)
    cfg = ck["config"]
    if cfg.get("arch") == tal.ARCH:
        pol = tal.make_policy_for(cfg["obs_names"], R, cfg["hidden"], dev, cfg["lstm_hidden"],
                                  cfg.get("lstm_skip", True), stop_cast=False, **arch_kw(cfg, arena=True))
        pol.load_state_dict(ck["policy"])
        pol.eval()
        return pol, ck, True
    if cfg.get("n_targets", 2) != core.N_TARGETS:
        raise SystemExit(f"{path}: a checkpoint from before ABI 9; it cannot play this engine")
    pol = ta.make_policy_for(cfg["obs_names"], R, cfg["hidden"], dev, stop_cast=False, **arch_kw(cfg, arena=True))
    pol.load_state_dict(ck["policy"])
    pol.eval()
    return pol, ck, False


class Player:
    """One checkpoint driving fixed rows of the flat [envs * units] batch (with its own LSTM states, if any)."""

    def __init__(self, pol, recurrent: bool, rows: torch.Tensor, dev):
        self.pol, self.recurrent, self.rows = pol, recurrent, rows
        if recurrent:
            self.h, self.c = pol.initial_state(len(rows), dev)

    @torch.no_grad()
    def act(self, o, cls, m, live: torch.Tensor, greedy: bool):
        """Actions for its rows whose env still plays its first match (live [envs * units] bool): (rows, actions)."""
        sel = live[self.rows].nonzero().squeeze(1)
        r = self.rows[sel]
        if not len(r):
            return r, None
        if self.recurrent:
            a, _, _, _, (h, c) = self.pol.act(o[r], cls[r], m[r], (self.h[sel], self.c[sel]), greedy=greedy)
            self.h[sel], self.c[sel] = h.float(), c.float()
        else:
            a = self.pol.act(o[r], cls[r], m[r], greedy=greedy)[0]
        return r, a


def play(A, B, R, man, comps, per, cfg, dev, greedy, seed, threads):
    """A vs B in every comp, A as team 0 in the first `per` envs of each comp and as team 1 in the next `per`;
    A and B are (policy, recurrent?). Returns per env: the comp index, A's team, A's result (1 / 0 / 0.5), the match
    length in seconds and the damage dealt by all units."""
    ns = ea.run_args(cfg)
    ns.threads = threads
    U = len(comps[0])
    ts = U // 2
    ns.team_size = ts
    mu = np.array([c for c in comps for _ in range(2 * per)], np.int32)
    comp_of = np.array([ci for ci in range(len(comps)) for _ in range(2 * per)])
    a_team = np.array([s for _ in comps for s in [0] * per + [1] * per])
    n = len(mu)
    is_a = (np.arange(U)[None, :] // ts) == a_team[:, None]
    rows_a = torch.as_tensor(np.flatnonzero(is_a.reshape(-1)), device=dev)
    rows_b = torch.as_tensor(np.flatnonzero(~is_a.reshape(-1)), device=dev)
    pa, pb = Player(A[0], A[1], rows_a, dev), Player(B[0], B[1], rows_b, dev)
    sim = ta.make_sim(R, ns, n)
    res = np.full(n, np.nan)
    secs = np.zeros(n)
    dmg = np.zeros(n)
    try:
        sim.set_matchups(mu)
        sim.set_bots(np.zeros((n, U), np.int32))
        obs, masks = sim.reset(seed)
        fin = np.zeros(n, bool)
        cls = torch.as_tensor(mu, device=dev).long().view(-1)
        for _ in range(sim.cfg.max_ticks // sim.cfg.frame_skip + 2):
            o = torch.as_tensor(obs, device=dev).view(n * U, -1)
            m = torch.as_tensor(masks, device=dev).bool().view(n * U, core.N_TARGETS, -1)
            live = torch.as_tensor(np.repeat(~fin, U), device=dev)
            act = torch.zeros(n * U, 4, dtype=torch.long, device=dev)
            for p in (pa, pb):
                r, a = p.act(o, cls, m, live, greedy)
                if a is not None:
                    act[r] = a
            obs, masks, _, done, _, _, st = sim.step(ta.env_action(act).view(n, U, 4).cpu().numpy().astype(np.int32))
            done = done.astype(bool)
            for e in np.flatnonzero(done & ~fin):
                w = int(st["winner"][e])
                res[e] = 1.0 if w == a_team[e] else 0.0 if w in (0, 1) else 0.5
                secs[e] = float(st["ticks"][e]) * sim.cfg.tick_ms / 1000.0
                dmg[e] = float(np.sum(st["dmg_done"][e][:U]))
            fin |= done
            if fin.all():
                break
    finally:
        sim.close()
    return {"comp": comp_of, "a_team": a_team, "res": res, "secs": secs, "dmg": dmg}


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    s = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - s) / d, (c + s) / d)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--matches", type=int, default=16, help="matches per comp pair and side")
    ap.add_argument("--greedy", action="store_true", help="argmax actions (default: sampled, as in training)")
    ap.add_argument("--comps", default=None, help='only these pairs, e.g. "rogue+mage:mage+priest" (default: A\'s)')
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--threads", type=int, default=8, help="engine threads")
    ap.add_argument("--torch-threads", type=int, default=0, help="torch CPU threads (0: torch's default)")
    ap.add_argument("--device", default="cpu")
    a = ap.parse_args()
    if a.torch_threads:
        torch.set_num_threads(a.torch_threads)
    dev = torch.device(a.device)
    R, man, _ = ruleset.compile_ruleset(ruleset_of_file(a.a))
    A = load_any(a.a, R, dev)
    B = load_any(a.b, R, dev)
    ca, cb = A[1]["config"], B[1]["config"]
    if ca["obs_names"] != cb["obs_names"]:
        raise SystemExit("the checkpoints have different observation layouts")
    comps = ta.parse_comps(a.comps, man) if a.comps else [tuple(c) for c in ca["comps_idx"]]
    if len({len(c) for c in comps}) != 1:
        raise SystemExit("the comps must all have one team size")
    if len(comps[0]) // 2 != ca.get("team_size", 2):   # e.g. two 2v2 networks at 3v3: same observation, other size
        print(f"note: {len(comps[0]) // 2}v{len(comps[0]) // 2} comps; A was trained at team size {ca.get('team_size', 2)}")
    for k in ("max_s", "damp", "damp_rate", "damp_step", "damp_delay", "damp_start_healer", "arena_heal_done",
              "first_death"):
        if ca.get(k) != cb.get(k):
            print(f"note: {k} differs (A {ca.get(k)}, B {cb.get(k)}); A's rules are used")
    t0 = time.time()
    r = play((A[0], A[2]), (B[0], B[2]), R, man, comps, a.matches, ca, dev, a.greedy, a.seed, a.threads)
    comp_of, a_team, res, secs = r["comp"], r["a_team"], r["res"], r["secs"]
    ts = len(comps[0]) // 2
    name = lambda ck, p: f"{Path(p).parent.name}@{ck.get('iter')}" + ("(lstm)" if ck["config"].get("arch") else "")
    na, nb = name(A[1], a.a), name(B[1], a.b)
    n = len(res)
    score = float(np.nanmean(res))
    wins = float((res == 1).sum())
    lo, hi = wilson(wins + 0.5 * float((res == 0.5).sum()), n)
    out = {"a": str(a.a), "b": str(a.b), "a_iter": A[1].get("iter"), "b_iter": B[1].get("iter"),
           "greedy": a.greedy, "matches": n, "score": round(score, 4), "ci95": [round(lo, 3), round(hi, 3)],
           "win": round(wins / n, 4), "loss": round(float((res == 0).sum()) / n, 4),
           "timeouts": round(float((res == 0.5).sum()) / n, 4),
           "seconds_mean": round(float(secs.mean()), 1), "by_side": {}, "by_team": {}, "by_pair": {}}
    for s in (0, 1):
        out["by_side"][f"A_as_team{s}"] = round(float(np.nanmean(res[a_team == s])), 4)
    teams: dict[str, list] = {}
    for ci, c in enumerate(comps):
        sel = comp_of == ci
        # A's own team: c[:ts] where A is team 0, c[ts:] where A is team 1
        for s in (0, 1):
            mine = ta.team_name(man, c[:ts] if s == 0 else c[ts:])
            theirs = ta.team_name(man, c[ts:] if s == 0 else c[:ts])
            r = res[sel & (a_team == s)]
            teams.setdefault(mine, []).extend(r.tolist())
            out["by_pair"].setdefault(f"{mine}_vs_{theirs}", []).extend(r.tolist())
    out["by_team"] = {k: round(float(np.mean(v)), 3) for k, v in sorted(teams.items())}
    out["by_pair"] = {k: round(float(np.mean(v)), 3) for k, v in sorted(out["by_pair"].items())}
    print(f"{na} vs {nb}: score {score:.3f} (95% {lo:.3f}-{hi:.3f}), win {out['win']:.3f} loss {out['loss']:.3f} "
          f"timeouts {out['timeouts']:.3f}, {n} matches, mean {out['seconds_mean']:.0f} s, "
          f"{'greedy' if a.greedy else 'sampled'}, {time.time() - t0:.0f} s wall")
    print("  by side:", out["by_side"])
    print("  A's score by its team:", out["by_team"])
    dst = Path(a.a).parent / f"h2h_{Path(a.a).stem}_vs_{Path(a.b).parent.name}_{Path(a.b).stem}.json"
    dst.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("wrote", dst)


if __name__ == "__main__":
    main()
