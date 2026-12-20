"""Carry a trained run over to a ruleset with more classes (the priest) and to the current build's observation layout
(feed-forward and LSTM arena runs, duel runs).

Every per-class part of the policy gains a block for each new class:
- head rows: target, ability and value;
- embedding rows;
- the chosen-slot class input.
The new class starts from the trainer's own initialisation (near-uniform action choices), except its value head, which
starts as the mean of the old classes' value heads. The first layer maps its inputs by name: new features get zero
weights. The class-dependent buffers (stop_cast, slot_cls_idx) are rebuilt the trainer's way. Units of the old
classes therefore act exactly as before; `--check` measures this on real observations of the new build. The Adam
state, the opponent-pool snapshots inside the checkpoint and every milestone file of the run (the league loads them)
are converted the same way, and so is ckpt_latest.pt.pre_revive (tools/revive_abilities.py's backup, the rollback
point of the dead-ability guard).

  python tools/migrate_class.py runs/arena3 --check          # dry run: convert in memory and compare the policies
  python tools/migrate_class.py runs/arena3                  # convert; originals moved to runs/arena3/pre_class/
  python tools/migrate_class.py runs/arena5l --backup pre_abi14   # ABI 14's new features, an LSTM run
  python tools/migrate_class.py runs/duel5

The class order of the old run must be a prefix of the new ruleset's (classes are only appended).
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, ruleset  # noqa: E402
from trainkit.ckpt import ruleset_of  # noqa: E402

FIRST = "torso.0.weight"
FIXED_BUFFERS = ("stop_cast", "slot_cls_idx")


def per_class_layout(arena: bool, n_ab: int, t_n: int) -> dict[str, tuple[int, int]]:
    """parameter name -> (class axis, block size per class)"""
    out = {"ability.weight": (0, n_ab), "ability.bias": (0, n_ab), "ab_emb.weight": (0, n_ab),
           "value.weight": (0, 1), "value.bias": (0, 1)}
    if arena:
        out.update({"target.weight": (0, t_n), "target.bias": (0, t_n), "tg_emb.weight": (0, t_n),
                    "tg_cls.weight": (1, 1), "rel_ab": (0, 1)})
    return out


def grow(old: torch.Tensor, tmpl: torch.Tensor, axis: int, block: int, old_nc: int, value: bool,
         zero_new: bool = False) -> torch.Tensor:
    """The template tensor with the old classes' blocks copied in along `axis`."""
    new = torch.zeros_like(tmpl) if zero_new else tmpl.detach().clone()
    n_old = old_nc * block
    if old.shape[axis] != n_old:
        raise SystemExit(f"class axis mismatch: {tuple(old.shape)} axis {axis} != {old_nc} x {block}")
    idx = [slice(None)] * new.dim()
    idx[axis] = slice(0, n_old)
    new[tuple(idx)] = old
    if value and not zero_new:   # a new class's value head starts at the mean of the old ones
        mean = old.mean(dim=axis, keepdim=True)
        for c in range(old_nc, new.shape[axis] // block):
            idx[axis] = slice(c * block, (c + 1) * block)
            new[tuple(idx)] = mean
    return new


def expand_cols(w: torch.Tensor, src_of: list[int]) -> torch.Tensor:
    out = torch.zeros(w.shape[0], len(src_of), dtype=w.dtype, device=w.device)
    for j, k in enumerate(src_of):
        if k >= 0:
            out[:, j] = w[:, k]
    return out


class Migrator:
    def __init__(self, ck: dict):
        cfg = ck["config"]
        self.cfg = cfg
        self.arena = cfg.get("mode") == "arena"
        self.R, self.man, _ = ruleset.compile_ruleset(ruleset_of(cfg))
        old_classes = list(cfg["classes"])
        new_classes = [c["key"] for c in self.man.classes]
        if new_classes[:len(old_classes)] != old_classes:
            raise SystemExit(f"class order changed: {old_classes} -> {new_classes} (classes may only be appended)")
        self.old_nc, self.new_nc = len(old_classes), len(new_classes)
        self.new_classes = new_classes
        self.old_names = list(cfg["obs_names"])
        self.lstm = cfg.get("arch") == "lstm"
        if self.arena:
            import train_arena as ta
            self.ta = ta
            if self.lstm:
                import train_arena_lstm as tl
                self.tl = tl
            args = SimpleNamespace(**{**cfg, "threads": 1})
            self.sim = ta.make_sim(self.R, args, 1)
        else:
            import train_selfplay as ts
            self.ts = ts
            self.sim = core.DuelCore(self.R, num_envs=1, num_threads=1)
        self.new_names = self.sim.obs_names()
        pos = {n: i for i, n in enumerate(self.old_names)}
        self.src_of = [pos.get(n, -1) for n in self.new_names]
        self.missing = [n for n in self.old_names if n not in set(self.new_names)]
        self.added = [n for n in self.new_names if n not in pos]
        self.tmpl_model = self.new_model()
        self.tmpl = self.tmpl_model.state_dict()
        n_ab = self.tmpl_model.n_ab
        t_n = self.ta.T_N if self.arena else 1
        self.layout = per_class_layout(self.arena, n_ab, t_n)

    def new_model(self):
        hidden = int(self.cfg["hidden"])
        if self.arena and self.lstm:
            return self.tl.make_policy_for(self.new_names, self.R, hidden, torch.device("cpu"), self.cfg["lstm_hidden"],
                                           self.cfg.get("lstm_skip", True))
        if self.arena:
            return self.ta.make_policy_for(self.new_names, self.R, hidden, torch.device("cpu"))
        ts = self.ts
        cast_idx = -1 if self.cfg.get("no_stop_action") else self.new_names.index("self.casting")
        m = ts.Policy(len(self.new_names), self.new_nc, hidden, cast_idx=cast_idx)
        if not self.cfg.get("no_stop_cast", False):
            m.stop_cast.copy_(ts.stop_cast_table(self.R, m.n_ab))
        return m

    def old_model(self, sd: dict):
        """The old policy, built like the trainer of the old run did (old layout, old class count)."""
        hidden = int(self.cfg["hidden"])
        if self.arena and self.lstm:
            ta = self.ta
            m = self.tl.ArenaLSTMPolicy(len(self.old_names), self.old_nc, hidden, self.cfg["lstm_hidden"],
                                        cast_idx=self.old_names.index("self.casting"),
                                        slot_cls_idx=ta.slot_class_indices(self.old_names, self.old_nc),
                                        skip=self.cfg.get("lstm_skip", True))
        elif self.arena:
            ta = self.ta
            m = ta.ArenaPolicy(len(self.old_names), self.old_nc, hidden, cast_idx=self.old_names.index("self.casting"),
                               slot_cls_idx=ta.slot_class_indices(self.old_names, self.old_nc))
        else:
            cast_idx = -1 if self.cfg.get("no_stop_action") else self.old_names.index("self.casting")
            m = self.ts.Policy(len(self.old_names), self.old_nc, hidden, cast_idx=cast_idx)
        m.load_state_dict(sd)
        return m.eval()

    def policy_sd(self, old: dict) -> dict:
        new = {}
        for k, t in self.tmpl.items():
            if k in FIXED_BUFFERS:
                new[k] = t.clone()
            elif k == "rel_ab" and k not in old:   # checkpoints before 2026-10-11 (the loaders fill it in the same way)
                new[k] = torch.zeros_like(t)
            elif k == FIRST:
                new[k] = expand_cols(old[k], self.src_of)
            elif k in self.layout:
                axis, block = self.layout[k]
                new[k] = grow(old[k], t, axis, block, self.old_nc, value=k.startswith("value."))
            else:
                if tuple(old[k].shape) != tuple(t.shape):
                    raise SystemExit(f"{k}: shape {tuple(old[k].shape)} -> {tuple(t.shape)} not handled")
                new[k] = old[k].clone()
        return new

    def optimizer_sd(self, opt: dict) -> dict:
        names = [n for n, _ in self.tmpl_model.named_parameters()]
        out = {"param_groups": opt["param_groups"], "state": {}}
        for idx, st in opt["state"].items():
            name = names[int(idx)]
            ns = {}
            for key, v in st.items():
                if not torch.is_tensor(v) or v.dim() == 0:
                    ns[key] = v
                elif name == FIRST:
                    ns[key] = expand_cols(v, self.src_of)
                elif name in self.layout:
                    axis, block = self.layout[name]
                    ns[key] = grow(v, self.tmpl[name], axis, block, self.old_nc, value=False, zero_new=True)
                else:
                    ns[key] = v
            out["state"][idx] = ns
        return out

    def new_config(self) -> dict:
        cfg = dict(self.cfg)
        cfg.update(obs_dim=len(self.new_names), obs_names=self.new_names, n_classes=self.new_nc,
                   classes=self.new_classes, class_names=[c["class"] for c in self.man.classes])
        if self.arena:
            cfg["cast_idx"] = self.new_names.index("self.casting")
        elif not cfg.get("no_stop_action"):
            cfg["cast_idx"] = self.new_names.index("self.casting")
        return cfg

    # ---- check: the old classes act exactly as before -------------------------------------------------------------
    def check(self, old_sd: dict, new_sd: dict, steps: int = 60, envs: int = 64) -> dict:
        old_m = self.old_model(old_sd)
        new_m = self.new_model()
        new_m.load_state_dict(new_sd)
        new_m.eval()
        pos_new = {n: i for i, n in enumerate(self.new_names)}
        take = torch.as_tensor([pos_new[n] for n in self.old_names], dtype=torch.long)
        rng = np.random.default_rng(7)
        if self.arena:
            ta = self.ta
            ts_ = int(self.cfg.get("team_size") or (self.cfg.get("sim") or {}).get("team_size") or 2)
            args = SimpleNamespace(**{**self.cfg, "threads": 4, "team_size": ts_})
            sim = ta.make_sim(self.R, args, envs)
            comp = np.array([[rng.integers(self.old_nc) for _ in range(2 * ts_)] for _ in range(envs)], np.int32)
            sim.set_matchups(comp)
            act_fn = ta.env_action
        else:
            import train_selfplay as ts
            sim = core.DuelCore(self.R, num_envs=envs, num_threads=4)
            comp = np.array([[rng.integers(self.old_nc) for _ in range(2)] for _ in range(envs)], np.int32)
            sim.set_matchups(comp)
            act_fn = ts.env_action
        obs, masks = sim.reset(11)
        if obs.shape[1] != comp.shape[1]:
            raise SystemExit(f"units per env {obs.shape[1]} != comp width {comp.shape[1]}")
        worst = {"logp": 0.0, "ent": 0.0, "value": 0.0}
        n = 0
        U = obs.shape[1]
        if self.lstm:   # each policy carries its own state, zeroed when a match ends
            st_n, st_o = new_m.initial_state(envs * U), old_m.initial_state(envs * U)
        for _ in range(steps):
            o = torch.as_tensor(obs).float().view(envs * U, -1)
            cls = torch.as_tensor(comp).long().view(envs * U)
            if self.arena:
                m = torch.as_tensor(masks).bool().view(envs * U, ta.T_N, -1)
            else:
                m = torch.as_tensor(masks).bool().view(envs * U, -1)
            with torch.no_grad():
                if self.lstm:
                    act, lp_n, en_n, v_n, st_n = new_m.act(o, cls, m, st_n)
                    _, lp_o, en_o, v_o, st_o = old_m.act(o.index_select(1, take), cls, m, st_o, action=act)
                else:
                    act, lp_n, en_n, v_n = new_m.act(o, cls, m)
                    _, lp_o, en_o, v_o = old_m.act(o.index_select(1, take), cls, m, action=act)
            for key, a, b in (("logp", lp_n, lp_o), ("ent", en_n, en_o), ("value", v_n, v_o)):
                worst[key] = max(worst[key], float((a - b).abs().max()))
            n += o.shape[0]
            eng = act_fn(act).view(envs, U, -1).numpy().astype(np.int32)
            obs, masks, _, done, *_ = sim.step(eng)
            if self.lstm:
                keep = torch.as_tensor(~np.repeat(done.astype(bool), U)).float().unsqueeze(1)
                st_n = tuple(x * keep for x in st_n)
                st_o = tuple(x * keep for x in st_o)
        sim.close()
        worst["decisions"] = n
        return worst


def convert_file(mig: Migrator, path: Path, dry: bool, backup_dir: Path) -> None:
    ck = torch.load(path, map_location="cpu", weights_only=False)
    ck["policy"] = mig.policy_sd(ck["policy"])
    if "optimizer" in ck and ck["optimizer"]:
        ck["optimizer"] = mig.optimizer_sd(ck["optimizer"])
    if ck.get("pool"):
        ck["pool"] = [mig.policy_sd(p) for p in ck["pool"]]
    if "config" in ck:
        ck["config"] = {**mig.new_config(), **{k: v for k, v in ck["config"].items()
                                              if k not in ("obs_dim", "obs_names", "n_classes", "classes",
                                                           "class_names", "cast_idx")}}
    if dry:
        return
    backup_dir.mkdir(exist_ok=True)
    shutil.move(str(path), str(backup_dir / path.name))
    tmp = path.with_suffix(".pt.tmp")
    torch.save(ck, tmp)
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--check", action="store_true", help="dry run: convert in memory and compare old vs new policy")
    ap.add_argument("--steps", type=int, default=60)
    ap.add_argument("--backup", default="pre_class", help="the folder in the run that keeps the original files")
    a = ap.parse_args()
    run = Path(a.run_dir)
    latest = run / "ckpt_latest.pt"
    ck = torch.load(latest, map_location="cpu", weights_only=False)
    mig = Migrator(ck)
    print(f"{run.name}: {'arena' if mig.arena else 'duel'}, iter {ck['iter']}, classes {mig.old_nc} -> {mig.new_nc} "
          f"({mig.new_classes}), obs {len(mig.old_names)} -> {len(mig.new_names)}: {len(mig.added)} new features, "
          f"{len(mig.missing)} old features missing")
    if mig.missing:
        print("  missing (their weights are dropped):", mig.missing[:40], "..." if len(mig.missing) > 40 else "")
    new_sd = mig.policy_sd(ck["policy"])
    res = mig.check(ck["policy"], new_sd, steps=a.steps)
    print(f"  check over {res['decisions']} decisions of the old classes: max |d logp| {res['logp']:.2e}, "
          f"|d entropy| {res['ent']:.2e}, |d value| {res['value']:.2e}")
    ok = res["logp"] < 1e-3 and res["value"] < 1e-3 and not mig.missing
    if a.check:
        print("  OK" if ok else "  NOT identical: inspect before converting")
        return 0 if ok else 1
    if not ok:
        print("refusing to convert: the old classes would not act as before")
        return 1
    backup = run / a.backup
    files = [latest] + sorted(run.glob("ckpt_it*.pt"))
    if (run / "ckpt_latest.pt.pre_revive").exists():
        files.append(run / "ckpt_latest.pt.pre_revive")
    for p in files:
        convert_file(mig, p, dry=False, backup_dir=backup)
    print(f"  converted {len(files)} files; originals in {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
