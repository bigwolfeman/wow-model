"""Render replays to MP4 on demand (headless, the 2D viewer's picture) and print their "something stupid" flags.

  python tools/render_replay.py replays/duel_final_warrior_vs_mage_s887.jsonl            # -> <same name>.mp4
  python tools/render_replay.py runs/r/review/replays/it00300.tar.xz                     # every replay in a packed step
  python tools/render_replay.py runs/r/review/replays/it00300.tar.xz --member it00300_priest-policy_vs_warrior-bot_s300_greedy.jsonl
  python tools/render_replay.py --scripted --a priest --b warrior --seed 3 -o /tmp/out   # record a scripted duel first
  python tools/render_replay.py --scripted --ruleset vanilla1121 --episodes 2 -o ignored/review-samples/vanilla-v2
  python tools/render_replay.py --ckpt runs/r/ckpt_final.pt --a priest --b warrior --bot-b warrior -o /tmp/out
  python tools/render_replay.py --ckpt runs/r/ckpt_final.pt --eval-set -o /tmp/out       # the trainer's eval pairings

-o is a file for one replay, else a folder. --fps / --speed / --width / --height set the video (defaults: 30 fps,
2x, 1280x720). --flags-only prints the flags without rendering. Needs Playwright's Chromium and ffmpeg (render.py).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym.replay_flags import matchup_key, parse_replay, read_replay_text, replay_flags  # noqa: E402


def collect(args) -> list[tuple[str, str]]:
    """(name, JSONL text) of every replay to render."""
    if args.scripted or args.ckpt:
        return record(args)
    if not args.replay:
        raise SystemExit("give a replay (.jsonl or .tar.xz), --scripted or --ckpt")
    p = Path(args.replay)
    if p.name.endswith((".tar.xz", ".tar.gz", ".tar")):
        with tarfile.open(p, "r:*") as tf:
            names = [args.member] if args.member else sorted(m.name for m in tf.getmembers() if m.name.endswith(".jsonl"))
        return [(Path(n).stem, read_replay_text(p, n)) for n in names]
    return [(p.stem, read_replay_text(p))]


def record(args) -> list[tuple[str, str]]:
    from duelgym import recorder, ruleset
    ck = None
    if args.ckpt:   # a checkpoint plays under its own rules, server globals and decision rate (trainkit.ckpt)
        import torch
        from trainkit.ckpt import arch_kw, compile_rules_of, ruleset_of, sim_timing
        ck = torch.load(args.ckpt, map_location="cpu", weights_only=False)
        rules, tm = ruleset_of(ck["config"]), sim_timing(ck["config"])
        R, man, _ = compile_rules_of(ck["config"])
    else:   # a scripted duel: the ruleset's own decision timing (vanilla1121: 20 Hz)
        rules, tm = args.ruleset, ruleset.default_timing(args.ruleset)
        R, man, _ = ruleset.compile_ruleset(rules)
    tmp = Path(tempfile.mkdtemp(prefix="render_replay_"))
    out = []
    if args.scripted:
        bots = (args.bot_a or man.classes[man.class_index(args.a)]["class"],
                args.bot_b or man.classes[man.class_index(args.b)]["class"])
        for ep in range(args.episodes):
            name = f"scripted_{args.a}-{bots[0]}_vs_{args.b}-{bots[1]}_s{args.seed + ep}"
            recorder.record_duel(R, man, (args.a, args.b), bots, seed=args.seed + ep, path=tmp / f"{name}.jsonl",
                                 ruleset_name=rules, **tm)
            out.append((name, (tmp / f"{name}.jsonl").read_text()))
        return out
    from train_selfplay import Policy, env_action, record_eval_set  # the duel trainer's network and eval pairings
    cfg = ck["config"]
    pol = Policy(cfg["obs_dim"], cfg["n_classes"], cfg["hidden"], cast_idx=cfg.get("cast_idx", -1), **arch_kw(cfg))
    pol.load_state_dict(ck["policy"])
    pol.eval()
    tag = Path(args.ckpt).parent.name
    if args.eval_set:
        paths = record_eval_set(pol, R, man, tmp, int(ck.get("iter") or 0), torch.device("cpu"),
                                mode="stoch" if args.stochastic else "greedy", seed=args.seed,
                                sim_kw=tm, ruleset_name=rules)
        return [(f"{tag}_{p.stem}", p.read_text()) for p in paths]
    ci = torch.as_tensor([man.class_index(args.a), man.class_index(args.b)]).long()

    def policy(obs, masks):
        with torch.no_grad():
            act, _, _, _ = pol.act(torch.as_tensor(obs), ci, torch.as_tensor(masks).bool(), greedy=not args.stochastic)
        return env_action(act).numpy()

    bots = (args.bot_a or "none", args.bot_b or "none")
    for ep in range(args.episodes):
        name = f"{tag}_{args.a}-{bots[0]}_vs_{args.b}-{bots[1]}_s{args.seed + ep}{'_stoch' if args.stochastic else ''}"
        recorder.record_duel(R, man, (args.a, args.b), bots, seed=args.seed + ep, policy=policy, path=tmp / f"{name}.jsonl",
                             ruleset_name=rules, **tm)
        out.append((name, (tmp / f"{name}.jsonl").read_text()))
    return out


async def render_all(items, args) -> None:
    from duelgym.render import Renderer
    out = Path(args.out) if args.out else None
    if out is None:
        base = Path(args.replay).parent if args.replay else REPO / "replays"
    else:
        base = out if (len(items) > 1 or out.suffix != ".mp4") else out.parent
    sem = asyncio.Semaphore(args.workers)
    async with Renderer(width=args.width, height=args.height) as r:
        async def one(name, text):
            dst = out if (out is not None and out.suffix == ".mp4" and len(items) == 1) else base / f"{name}.mp4"
            async with sem:
                st = await r.render(text, dst, label=name, fps=args.fps, speed=args.speed)
            print(f"{dst}: {st.match_s:.1f} s match -> {st.duration_s:.1f} s video, {st.frames} frames "
                  f"({st.captures} captures), {st.wall_s:.1f} s wall, {st.bytes / 1e6:.2f} MB", flush=True)
        await asyncio.gather(*(one(n, t) for n, t in items))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("replay", nargs="?", help="a .jsonl replay or a packed record step (.tar.xz)")
    ap.add_argument("--member", default=None, help="one replay inside the archive")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--scripted", action="store_true", help="record a scripted-bot duel (--a, --b, --bot-a, --bot-b)")
    ap.add_argument("--ruleset", default="wotlk335", help="--scripted: data/rules/<ruleset> (a checkpoint names its own)")
    ap.add_argument("--ckpt", default=None, help="record from a duel checkpoint (train_selfplay.py)")
    ap.add_argument("--eval-set", action="store_true", help="with --ckpt: the trainer's eval pairings")
    ap.add_argument("--a", default="priest")
    ap.add_argument("--b", default="warrior")
    ap.add_argument("--bot-a", default=None, help="scripted: default the class bot; --ckpt: default the policy")
    ap.add_argument("--bot-b", default=None)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--episodes", type=int, default=1)
    ap.add_argument("--stochastic", action="store_true")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--speed", type=float, default=2.0)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--flags-only", action="store_true")
    args = ap.parse_args()
    items = collect(args)
    for name, text in items:
        rec = parse_replay(text)
        print(json.dumps({"replay": name, "matchup": matchup_key(rec["header"]), "flags": replay_flags(rec)}))
    if not args.flags_only:
        asyncio.run(render_all(items, args))


if __name__ == "__main__":
    main()
