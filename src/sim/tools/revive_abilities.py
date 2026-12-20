"""Reset the abilities an arena policy no longer tries (2026-10-11), before resuming it with --ab-floor.

An arena checkpoint (train_arena.py or train_arena_lstm.py) plays itself with sampled actions, as in training, over its
own matchups. Every (class, ability) whose mean probability where castable (given the sampled target) is below --dead
is reset: its flag in the policy's rel_ab buffer is set (train_arena.ability_logits: the head's output for it becomes an
offset on the log-sum-exp of the other castable abilities), its weights are zeroed and its bias is logit(--eps). Its
probability is then --eps in every state. A second self-play pass measures it before the checkpoint is written. The
reset rows' Adam moments are seeded from the live rows' (seed_optimizer).

Why: PPO moves only the logits of sampled actions, so an ability that looked bad in early random play sinks to
p ~ 1e-16 and is never tried again (Polymorph, Kidney Shot, Hamstring and more in arena3). The --ab-floor hinge alone
lifts a dead row's large weights as a block: the states it starts lowest in reach the floor last, by which time the
highest ones are near 1 (a CPU test from arena3: Polymorph at 5% on average and 100% in some states after 30
iterations). A plain logit row cannot start flat either: these policies are so sure of themselves that the normaliser
spans ~70 nats between states (one bias gives 1e-15 .. 1; a least-squares fit of it still left 4 nats of spread).

  python tools/revive_abilities.py runs/arena3/ckpt_latest.pt              # in place, keeps a .pre_revive copy
  python tools/revive_abilities.py runs/arena5l/ckpt_latest.pt --dry-run   # report only
"""
from __future__ import annotations

import argparse
import math
import shutil
import sys
from pathlib import Path

import numpy as np
import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(REPO / "tools"))
from duelgym import core, ruleset  # noqa: E402
import eval_arena as ea  # noqa: E402
import train_arena as ta  # noqa: E402
import train_arena_lstm as tl  # noqa: E402
from trainkit.ckpt import arch_kw, ruleset_of_file, sim_timing  # noqa: E402

LP_LO, LP_NB = -20.0, 200   # log10 p histogram of the tracked abilities: 0.1 decade bins from 1e-20 to 1


def load(path: Path, R, dev):
    ck = torch.load(path, map_location=dev, weights_only=False)
    cfg = ck["config"]
    lstm = cfg.get("arch") == tl.ARCH
    if lstm:
        pol = tl.make_policy_for(cfg["obs_names"], R, cfg["hidden"], dev, cfg["lstm_hidden"], cfg.get("lstm_skip", True),
                                 stop_cast=False, **arch_kw(cfg, arena=True))
    else:
        pol = ta.make_policy_for(cfg["obs_names"], R, cfg["hidden"], dev, stop_cast=False, **arch_kw(cfg, arena=True))
    pol.load_state_dict(ck["policy"])
    pol.eval()
    return pol, ck, lstm


def head_input(pol, h, o, cls, m, a_tg):
    """The ability head's input [B, in] and legal mask [B, n_ab] for the sampled target slots a_tg, as
    ArenaPolicy.act / ArenaLSTMPolicy.heads build them from the features h."""
    B, T = h.shape[0], ta.T_N
    e_tg = pol.tg_emb(cls * T + a_tg)
    if pol.use_slot_cls:
        nc = pol.n_classes
        sc = o.index_select(1, pol.slot_cls_idx).view(B, T, nc)
        e_tg = e_tg + pol.tg_cls(sc.gather(1, a_tg.view(B, 1, 1).expand(B, 1, nc)).squeeze(1).to(e_tg.dtype))
    mask = m.gather(1, a_tg.view(B, 1, 1).expand(B, 1, m.shape[-1])).squeeze(1)
    mask = torch.cat([mask, (o[:, pol.cast_idx] > 0.5).unsqueeze(1)], 1)
    return torch.cat([h, e_tg.to(h.dtype)], -1).float(), mask


def survey(pol, lstm, R, cfg, dev, envs: int, steps: int, seed: int, track=()):
    """Self-play with sampled actions over the checkpoint's matchups. Per (class, ability): the decisions (alive, not
    casting) where it is castable for the sampled target, the sum of its probability there and how often it was
    chosen. track: (class, ability) pairs whose log10 p is histogrammed."""
    comps = [tuple(c) for c in cfg["comps_idx"]]
    U = len(comps[0])
    ns = ea.run_args(cfg)
    ns.team_size = U // 2
    per = max(1, envs // len(comps))
    mu = np.array([c for c in comps for _ in range(per)], np.int32)
    n = len(mu)
    sim = ta.make_sim(R, ns, n)
    C, A, MD = pol.n_classes, pol.n_ab, core.MASK_DIM
    out = {"legal": torch.zeros(C, A, dtype=torch.float64, device=dev),
           "p_sum": torch.zeros(C, A, dtype=torch.float64, device=dev),
           "picked": torch.zeros(C, A, dtype=torch.float64, device=dev),
           "lp_hist": {k: torch.zeros(LP_NB, dtype=torch.float64, device=dev) for k in track}}
    try:
        sim.set_matchups(mu)
        sim.set_bots(np.zeros((n, U), np.int32))
        obs, masks = sim.reset(seed)
        cls = torch.as_tensor(mu, device=dev).long().view(-1)
        ia = sim.obs_names().index("self.alive")
        state = pol.initial_state(n * U, dev) if lstm else None
        for _ in range(steps):
            with torch.no_grad():
                o = torch.as_tensor(obs, device=dev).view(n * U, -1)
                m = torch.as_tensor(masks, device=dev).bool().view(n * U, core.N_TARGETS, -1)
                if lstm:
                    h, _ = pol.features(o.unsqueeze(0), state)
                    act, _, _, _, new_state = pol.act(o, cls, m, state)
                else:
                    h = pol.torso(o)
                    act, _, _, _ = pol.act(o, cls, m)
                x, mask = head_input(pol, h, o, cls, m, act[:, 0])
                rows = (o[:, ia] > 0.5) & ~mask[:, MD]                       # alive, not casting
                x, mask, c, ch = x[rows], mask[rows], cls[rows], act[rows, 1]
                ab = pol.ability(x).view(-1, C, A).gather(1, c.view(-1, 1, 1).expand(-1, 1, A)).squeeze(1)
                ab = ta.ability_logits(ab, pol.rel_ab[c], mask)
                lse = torch.logsumexp(ab, -1)
                p = torch.exp(ab - lse.unsqueeze(1))
                lg = mask.clone()
                lg[:, 0] = False
                lg[:, MD:] = False
                flat = (c.view(-1, 1) * A + torch.arange(A, device=dev).view(1, -1)).expand_as(lg)[lg]
                out["legal"] += torch.bincount(flat, minlength=C * A).double().view(C, A)
                out["p_sum"] += torch.bincount(flat, weights=p[lg].double(), minlength=C * A).view(C, A)
                out["picked"] += torch.bincount(c * A + ch, minlength=C * A).double().view(C, A)
                for (tc, ti), hh in out["lp_hist"].items():
                    sel = (c == tc) & lg[:, ti]
                    if sel.any():
                        b = ((torch.log10(p[sel, ti].clamp(min=1e-30)) - LP_LO) * 10).long().clamp(0, LP_NB - 1)
                        hh += torch.bincount(b, minlength=LP_NB).double()
            obs, masks, _, done, _, _, _ = sim.step(ta.env_action(act).view(n, U, 4).cpu().numpy().astype(np.int32))
            if lstm:
                state = tl._reset_rows(new_state, torch.as_tensor(done, device=dev), U)
    finally:
        sim.close()
    return out


def seed_optimizer(ck: dict, pol, dead: list[tuple[int, int]], n_slots: dict[int, int]) -> dict:
    """Give the reset rows of the ability head (weights, bias) and of the ability embedding Adam moments like their
    live neighbours': the live rows' mean second moment per input and a zero first moment. A dead row has had no
    gradient for thousands of iterations, so its second moment was ~1e-9 against ~5e-5 for live rows (2026-10-11:
    arena3, arena5, arena3l), and Adam's first steps on it would be several times the learning rate on every weight.
    OpenAI Five ran a learning rate of 0 for hours after each surgery for the same reason (arXiv 1912.06680, app. B);
    these rows are slices of live tensors, so they are seeded instead. n_slots: {class: ability slots} of the classes
    the run plays. Returns the median sqrt(second moment) of the reset weight rows before and after."""
    opt = ck.get("optimizer")
    if not opt:
        return {}
    names = [n for n, _ in pol.named_parameters()]
    st = {names[i]: opt["state"].get(pid) for i, pid in enumerate(opt["param_groups"][0]["params"])}
    A = pol.n_ab
    reset = [c * A + i for c, i in dead]
    gone = set(dead)
    live = [c * A + i for c, k in n_slots.items() for i in range(A)
            if (c, i) not in gone and (i == 0 or i >= core.MASK_DIM or i <= k)]
    out = {}
    for name in ("ability.weight", "ability.bias", "ab_emb.weight"):
        s = st.get(name)
        if not s or "exp_avg_sq" not in s:
            continue
        v, m = s["exp_avg_sq"], s["exp_avg"]
        if name == "ability.weight":
            out["before"] = float(v[reset].mean(-1).sqrt().median())
        v[reset] = v[live].mean(0, keepdim=True).expand(len(reset), *v.shape[1:]).to(v.dtype)
        m[reset] = 0.0
        if name == "ability.weight":
            out["after"] = float(v[reset].mean(-1).sqrt().median())
    return out


def lp_quantile(h: torch.Tensor, q: float) -> float:
    cdf = torch.cumsum(h, 0) / h.sum().clamp(min=1)
    k = min(int(torch.searchsorted(cdf, torch.tensor([q], dtype=cdf.dtype, device=cdf.device))[0]), LP_NB - 1)
    return 10 ** (LP_LO + (k + 0.5) / 10)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ckpt", type=Path)
    ap.add_argument("--eps", type=float, default=1e-3, help="the probability a reset ability starts at")
    ap.add_argument("--dead", type=float, default=1e-5, help="reset abilities whose mean probability is below this")
    ap.add_argument("--min-legal", type=int, default=200, help="castable decisions an ability needs to be judged")
    ap.add_argument("--envs", type=int, default=576)
    ap.add_argument("--seconds", type=float, default=60.0,
                    help="game seconds per env (decisions = seconds / the checkpoint's decision period)")
    ap.add_argument("--seed", type=int, default=20261011)
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    torch.set_num_threads(8)
    R, man, _ = ruleset.compile_ruleset(ruleset_of_file(a.ckpt))
    dev = torch.device(a.device)
    pol, ck, lstm = load(a.ckpt, R, dev)
    cfg = ck["config"]
    tm = sim_timing(cfg)
    steps = max(1, round(a.seconds * 1000.0 / (tm["tick_ms"] * tm["frame_skip"])))
    s1 = survey(pol, lstm, R, cfg, dev, a.envs, steps, a.seed)
    mean_p = s1["p_sum"] / s1["legal"].clamp(min=1)
    dead = [(c, 1 + j) for c, k in enumerate(man.classes) for j in range(len(k["slots"]))
            if s1["legal"][c, 1 + j] >= a.min_legal and mean_p[c, 1 + j] < a.dead]
    print(f"{a.ckpt} (iter {ck.get('iter')}, {'lstm' if lstm else 'feed-forward'}): {len(dead)} abilities below "
          f"p {a.dead:g} where castable are reset to p {a.eps:g}")
    if not dead:
        return 0
    logit_eps = math.log(a.eps / (1 - a.eps))
    W = pol.ability.weight.data
    B = pol.ability.bias.data
    rel = pol.rel_ab
    for c, i in dead:
        r = c * pol.n_ab + i
        W[r] = 0.0
        B[r] = logit_eps
        rel[c, i] = True
    s2 = survey(pol, lstm, R, cfg, dev, a.envs // 2, steps // 2, a.seed + 1, track=dead)
    print(f"  after the reset (self-play, {a.envs // 2} envs x {steps // 2} steps):")
    for c, i in dead:
        h = s2["lp_hist"][(c, i)]
        lg = float(s2["legal"][c, i])
        pm = float(s2["p_sum"][c, i]) / max(lg, 1)
        print(f"    {man.classes[c]['key']:8s} {man.classes[c]['slots'][i - 1]:22s} was {float(mean_p[c, i]):.0e}: "
              f"mean p {pm:.1e}, median {lp_quantile(h, 0.5):.0e}, 5-95% {lp_quantile(h, 0.05):.0e}.."
              f"{lp_quantile(h, 0.95):.0e}, picked {int(s2['picked'][c, i])} of {int(lg)} castable")
    if a.dry_run:
        print("  dry run: checkpoint unchanged")
        return len(dead)
    backup = a.ckpt.with_name(a.ckpt.name + ".pre_revive")
    shutil.copy2(a.ckpt, backup)
    sd = ck["policy"]
    sd["ability.weight"].copy_(W.to(sd["ability.weight"].device))
    sd["ability.bias"].copy_(B.to(sd["ability.bias"].device))
    sd["rel_ab"] = rel.to(sd["ability.bias"].device).clone()
    classes = sorted({c for comp in cfg["comps_idx"] for c in comp})
    sv = seed_optimizer(ck, pol, dead, {c: len(man.classes[c]["slots"]) for c in classes})
    if sv:
        print(f"  Adam second moments of the reset rows seeded from the live rows: sqrt, median {sv['before']:.1e} -> "
              f"{sv['after']:.1e}")
    ck.setdefault("revived", []).append({"iter": ck.get("iter"), "eps": a.eps, "dead": a.dead,
                                         "abilities": [[man.classes[c]["key"], man.classes[c]["slots"][i - 1]]
                                                       for c, i in dead]})
    ta.save_atomic(ck, a.ckpt)
    print(f"  wrote {a.ckpt.name}; the original is {backup.name}")
    return len(dead)


if __name__ == "__main__":
    main()
