"""Record duel replays from a trained checkpoint.

  python tools/record_ckpt.py runs/mw01/ckpt_latest.pt --a mage --b warrior            # policy vs policy
  python tools/record_ckpt.py runs/mw01/ckpt_latest.pt --a mage --b warrior --bot-b warrior   # policy vs bot
  python tools/record_ckpt.py ... --stochastic --episodes 3
  python tools/record_ckpt.py runs/mw02/ckpt_latest.pt --eval-set --out runs/mw02/replays   # dashboard rollouts

Single replays land in replays/ and open in the viewer (viewer/duel.html?file=...). --eval-set records the
trainer's eval_set() (one duel per pairing), named like the trainer's own eval rollouts.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import recorder  # noqa: E402
from train_selfplay import Policy, env_action, record_eval_set  # noqa: E402
from trainkit.ckpt import arch_kw, compile_rules_of, ruleset_of, sim_timing  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("--a", default="mage")
    ap.add_argument("--b", default="warrior")
    ap.add_argument("--bot-a", default="none")
    ap.add_argument("--bot-b", default="none")
    ap.add_argument("--episodes", type=int, default=1)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--stochastic", action="store_true")
    ap.add_argument("--eval-set", action="store_true", help="record the trainer's eval pairings")
    ap.add_argument("--out", default=None, help="output folder (default replays/)")
    args = ap.parse_args()

    ck = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    cfg = ck["config"]
    R, man, _ = compile_rules_of(cfg)
    pol = Policy(cfg["obs_dim"], cfg["n_classes"], cfg["hidden"], cast_idx=cfg.get("cast_idx", -1), **arch_kw(cfg))
    tm = sim_timing(cfg)   # record at the decision rate it trained at
    pol.load_state_dict(ck["policy"])
    pol.eval()
    out = Path(args.out) if args.out else REPO / "replays"

    if args.eval_set:
        it = ck.get("iter")
        if it is None:   # older checkpoints: derive the iteration from the step count
            it = int(ck.get("global_step", 0) // max(1, cfg["envs"] * cfg["rollout"] * 2))
        mode = "stoch" if args.stochastic else "greedy"
        for p in record_eval_set(pol, R, man, out, int(it), torch.device("cpu"), mode=mode, seed=args.seed,
                                 sim_kw=tm, ruleset_name=ruleset_of(cfg)):
            print(p.name)
        return

    ci = np.array([man.class_index(args.a), man.class_index(args.b)])

    def policy(obs, masks):
        with torch.no_grad():
            o = torch.as_tensor(obs)
            m = torch.as_tensor(masks).bool()
            act, _, _, _ = pol.act(o, torch.as_tensor(ci).long(), m, greedy=not args.stochastic)
        return env_action(act).numpy()

    tag = Path(args.ckpt).parent.name
    for ep in range(args.episodes):
        seed = args.seed + ep
        name = (f"{time.strftime('%Y%m%d_%H%M%S')}_{tag}_{args.a}-{args.bot_a}_vs_{args.b}-{args.bot_b}"
                f"_s{seed}{'_stoch' if args.stochastic else ''}.jsonl")
        rec = recorder.record_duel(R, man, (args.a, args.b), (args.bot_a, args.bot_b), seed=seed, policy=policy,
                                   path=out / name, ruleset_name=ruleset_of(cfg), **tm)
        t = rec["trailer"]
        print(f"{name}: winner {t['winner']} ({t['end_reason']}, {t['seconds']:.1f}s)")


if __name__ == "__main__":
    main()
