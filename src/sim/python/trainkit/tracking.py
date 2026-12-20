"""Run logging: wandb (the record of a run) plus progress.csv and play.jsonl (read by tools/dashboard.py and the
viewer).

wandb gets the FULL resolved Hydra config plus the derived timing, the engine's actual config struct and code
hashes, so a run can be rebuilt from wandb alone. Rows are logged against wandb's own step; the x-axis metric is
`time/iter`, so a resume that re-trains a few iterations after its checkpoint shows them twice instead of losing
them to wandb's monotonic step rule.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

from omegaconf import DictConfig, OmegaConf


def _numeric(v):
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return v if not (isinstance(v, float) and math.isnan(v)) else None
    if isinstance(v, str) and v != "":
        try:
            return float(v)
        except ValueError:
            return None
    return None


def flatten(d: dict, prefix: str) -> dict:
    """{"a": {"b": 1}} -> {"<prefix>/a/b": 1}, numeric leaves only."""
    out = {}
    for k, v in d.items():
        key = f"{prefix}/{k}"
        if isinstance(v, dict):
            out.update(flatten(v, key))
        else:
            n = _numeric(v)
            if n is not None:
                out[key] = n
    return out


class Tracker:
    def __init__(self, cfg: DictConfig, run_dir: Path, columns: list[str], extra_config: dict, resume_iter: int | None):
        """columns: progress.csv header. resume_iter: the checkpoint iteration of a resume (rows after it are
        dropped from progress.csv and play.jsonl, they are trained again), None for a fresh run."""
        self.run_dir = Path(run_dir)
        self.cols = list(columns)
        self.csv_path = self.run_dir / "progress.csv"
        self.play_path = self.run_dir / "play.jsonl"
        exists = resume_iter is not None and self._trim(resume_iter)
        self.csv_f = open(self.csv_path, "a" if exists else "w", newline="", encoding="utf-8")
        self.wr = csv.DictWriter(self.csv_f, fieldnames=self.cols, extrasaction="ignore")
        if not exists:
            self.wr.writeheader()
        self.run = None
        w = cfg.wandb
        if w.mode == "disabled":
            return
        import wandb
        id_file = self.run_dir / "wandb_id.txt"
        run_id = id_file.read_text().strip() if (resume_iter is not None and id_file.exists()) else None
        Path(cfg.paths.wandb_dir).mkdir(parents=True, exist_ok=True)
        full = OmegaConf.to_container(cfg, resolve=True)
        full.update(extra_config)
        self.run = wandb.init(project=w.project, entity=w.entity, group=w.group, name=str(cfg.run),
                              job_type=str(cfg.trainer), tags=list(w.tags), config=full, dir=str(cfg.paths.wandb_dir),
                              mode=w.mode, id=run_id, resume="allow" if run_id else None)
        id_file.write_text(self.run.id)
        # Training metrics are plotted against the iteration; review results arrive late (rendering runs behind
        # training), so they have their own step, the record step they show. No catch-all glob: the two sets of
        # prefixes never overlap, so no metric depends on wandb's glob precedence.
        wandb.define_metric("time/iter")
        prefixes = {c.split("/")[0] for c in columns if "/" in c} | {"usage", "pairs"}
        for p in sorted(prefixes - {"review"}):
            wandb.define_metric(f"{p}/*", step_metric="time/iter")
        wandb.define_metric("review/it")
        wandb.define_metric("review/*", step_metric="review/it")

    @property
    def name(self) -> str | None:
        return None if self.run is None else self.run.name

    def _trim(self, it: int) -> bool:
        if not self.csv_path.exists():
            return False
        with open(self.csv_path, encoding="utf-8", newline="") as f:
            old = list(csv.DictReader(f))

        def it_of(r):
            try:
                return int(float(r.get("time/iter") or 0))
            except ValueError:
                return 0
        keep = [r for r in old if it_of(r) <= it]
        if len(keep) != len(old) or (old and list(old[0].keys()) != self.cols):
            with open(self.csv_path, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=self.cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(keep)
        if self.play_path.exists():
            lines = self.play_path.read_text(encoding="utf-8").splitlines()
            kept = []
            for ln in lines:
                try:
                    if int(json.loads(ln).get("iter", 0)) > it:
                        continue
                except (ValueError, json.JSONDecodeError):
                    pass
                kept.append(ln)
            if len(kept) != len(lines):
                self.play_path.write_text("".join(x + "\n" for x in kept), encoding="utf-8")
        return True

    def log(self, row: dict, extra: dict | None = None):
        """One progress.csv row (its columns) and the same numbers plus `extra` (not in the CSV) to wandb."""
        self.wr.writerow(row)
        self.csv_f.flush()
        if self.run is not None:
            data = {k: n for k, v in row.items() if (n := _numeric(v)) is not None}
            data.update({k: n for k, v in (extra or {}).items() if (n := _numeric(v)) is not None})
            self.run.log(data)

    def log_play(self, rec: dict):
        """A play.jsonl record; wandb gets its numbers: usage/<class>/<spell>, pairs/<pair>/<class>/<metric>."""
        with open(self.play_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        if self.run is not None:
            data = {"time/iter": rec["iter"]}
            for k in ("usage", "pairs"):
                if k in rec:
                    data.update(flatten(rec[k], k))
            self.run.log(data)

    def log_review(self, rows: list[dict]):
        """Review results (trainkit.loop.ReviewHook.poll / close): one wandb row each, on the review/it step."""
        if self.run is not None:
            for r in rows:
                self.run.log(r)

    def summary(self, d: dict):
        if self.run is not None:
            for k, v in d.items():
                self.run.summary[k] = v

    def close(self):
        self.csv_f.close()
        if self.run is not None:
            self.run.finish()
            self.run = None
