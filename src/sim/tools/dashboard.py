"""Local dashboard for RL_Duel (stdlib only, like RL_Surf's tools/dashboard.py).

  python tools/dashboard.py            # -> http://127.0.0.1:8100

Pages: /viewer/index.html (simulate, batch stats, replays, ruleset) and
/viewer/duel.html?file=<replay> (2D replay viewer).

API:
  GET /api/ruleset[?reload=1]                       compiled spell table, class sheets, globals
  GET /api/icons                                    icon names found in the local, gitignored icons/ folder
  GET /api/simulate?a=mage&b=warrior[&bot_a=&bot_b=&seed=]   record one scripted duel -> {"file", "trailer"}
  GET /api/batch?a=&b=&bot_a=&bot_b=&envs=&episodes=&seed=  batch statistics (CPU, <= 8 threads)
  GET /api/replays                                  saved replays (header/trailer summaries)
  GET /api/replay?file=<name>                       raw JSONL
  GET /api/runs, /api/metrics?run=                  training runs (runs/<name>/progress.csv) when they exist
  GET /api/rollouts?run=[&iters=N]                  a run's eval rollouts (runs/<name>/replays/*.jsonl), the N newest
                                                    iterations' when N is given
  GET /api/record?run=&mode=greedy|stoch            record the eval set from the run's ckpt_latest.pt (background)
  GET /api/play?run=                                last play-style record (CC, interrupts, ability usage)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import batch, recorder, ruleset  # noqa: E402

REPLAYS = REPO / "replays"
RUNS = REPO / "runs"
BOTS = {"mage", "warrior", "rogue", "idle", "random"}

_lock = threading.Lock()
_compiled = {}


def compiled(reload: bool = False):
    with _lock:
        if reload or "R" not in _compiled:
            R, man, report = ruleset.compile_ruleset()
            _compiled.update(R=R, man=man, report=report, globals=ruleset.load_rule_set()["_globals"])
        return _compiled


def _tail(path: Path, n: int) -> str:
    """The last n bytes of a file, decoded, without reading the rest (replays are ~1.3 MB, a long run's progress.csv
    and play.jsonl tens of MB)."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - n))
        return f.read().decode("utf-8", "ignore")


def _summary(path: Path) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            first = f.readline()
        last = _tail(path, 4096).strip().splitlines()[-1]
        h, t = json.loads(first), json.loads(last)
        return {"file": path.name, "created": h.get("created"), "seed": h.get("seed"),
                "units": [{"name": u["name"], "class": u["class"], "bot": u.get("bot"), "team": u.get("team")}
                          for u in h["units"]], "fight": h.get("mode"),
                "winner": t.get("winner"), "end_reason": t.get("end_reason"), "seconds": t.get("seconds"),
                "size_kb": round(path.stat().st_size / 1024, 1), "mtime": path.stat().st_mtime}
    except Exception:
        return None


_SAFE = re.compile(r"^[A-Za-z0-9_.+\-]+$")
_ROLLOUT = re.compile(r"^it(\d+)_([a-z]+)-([a-z]+)_vs_([a-z]+)-([a-z]+)_s(\d+)_([a-z_]+)$")
# 2v2 (train_arena.record_matches): it06800_rogue-mage_vs_rogue-mage_bots / _policy, greedy
_ROLLOUT_ARENA = re.compile(r"^it(\d+)_([a-z]+(?:-[a-z]+)*)_vs_([a-z]+(?:-[a-z]+)*)_(policy|bots)$")
_REC_JOBS: dict[str, subprocess.Popen] = {}
CFG_KEYS = ["mode", "envs", "rollout", "epochs", "minibatches", "lr", "gamma", "gae", "clip", "ent", "vf", "hidden",
            "matchups", "pool_frac", "bot_frac", "shaping", "eval_every", "record_every", "seed", "cast_idx"]


def _run_dir(name: str) -> Path | None:
    if not name or not _SAFE.match(name):
        return None
    d = RUNS / name
    return d if d.is_dir() else None


def _replay_path(spec: str) -> Path | None:
    """A saved replay (replays/<name>) or a run's eval rollout (runs/<run>/replays/<name>)."""
    parts = spec.replace("\\", "/").split("/")
    if len(parts) == 1 and _SAFE.match(parts[0]):
        p = REPLAYS / parts[0]
    elif (len(parts) == 4 and parts[0] == "runs" and parts[2] == "replays"
          and _SAFE.match(parts[1]) and _SAFE.match(parts[3])):
        p = RUNS / parts[1] / "replays" / parts[3]
    else:
        return None
    return p if p.suffix == ".jsonl" and p.is_file() else None


_ROLLOUT_CACHE: dict[Path, tuple[tuple[int, float], dict | None]] = {}   # replay -> ((size, mtime), its entry)


def _rollouts(d: Path) -> list[dict]:
    """Every eval rollout of a run, newest iteration first. An entry is built once per file version: a long run
    has thousands of replays, and the page asks every 10 s."""
    out, seen = [], set()
    for p in (d / "replays").glob("*.jsonl") if (d / "replays").is_dir() else []:
        st = p.stat()
        hit = _ROLLOUT_CACHE.get(p)
        if hit is None or hit[0] != (st.st_size, st.st_mtime):
            hit = ((st.st_size, st.st_mtime), _rollout_entry(d, p))
            _ROLLOUT_CACHE[p] = hit
        seen.add(p)
        if hit[1]:
            out.append(hit[1])
    for p in [k for k in _ROLLOUT_CACHE if k.parent == d / "replays" and k not in seen]:
        _ROLLOUT_CACHE.pop(p, None)
    out.sort(key=lambda s: (s.get("iter", -1), s["mtime"]), reverse=True)
    return out


def _rollout_entry(d: Path, p: Path) -> dict | None:
    s = _summary(p)
    if s:
        s["path"] = f"runs/{d.name}/replays/{p.name}"
        m = _ROLLOUT.match(p.stem)
        if m:
            s.update(iter=int(m.group(1)), a=m.group(2), a_ctrl=m.group(3), b=m.group(4), b_ctrl=m.group(5),
                     mode=m.group(7))
        elif (m := _ROLLOUT_ARENA.match(p.stem)):
            def ctrl(team):   # a team is the policy's when none of its units is a scripted bot
                us = [u for u in s["units"] if u.get("team") == team]
                return "policy" if us and all(u.get("bot") in (None, "none", 0) for u in us) else "bot"
            s.update(iter=int(m.group(1)), a=m.group(2).replace("-", "+"), b=m.group(3).replace("-", "+"),
                     a_ctrl=ctrl(0), b_ctrl=ctrl(1), mode="greedy", arena=True)
    return s


def _last_row(p: Path) -> dict:
    """header + last data row of a progress.csv, without reading the whole file"""
    with open(p, newline="", encoding="utf-8") as f:
        header = f.readline()
    tail = _tail(p, 8192).strip().splitlines()
    if len(tail) < 1 or tail[-1].startswith(header.split(",")[0]):
        return {}
    row = next(csv.DictReader([header, tail[-1]]))
    return {k: v for k, v in row.items() if v not in ("", None)}


_obs_dim_cache: list[int] = []


def _engine_obs_dim() -> int:
    if not _obs_dim_cache:
        from duelgym import core
        sim = core.DuelCore(compiled()["R"], num_envs=1)
        _obs_dim_cache.append(sim.obs_dim)
        sim.close()
    return _obs_dim_cache[0]


def _recording(run: str) -> bool:
    job = _REC_JOBS.get(run)
    return job is not None and job.poll() is None


def _metrics(run: str) -> dict:
    p = RUNS / run / "progress.csv"
    cols: dict[str, list] = {}
    with open(p, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for k, v in row.items():
                try:
                    val = float(v) if v not in ("", None) else None
                except ValueError:
                    val = None
                cols.setdefault(k, []).append(val)
    return cols


_METRICS_CACHE: dict[str, tuple[tuple[int, float], bytes]] = {}   # run -> ((size, mtime), JSON body)
_metrics_lock = threading.Lock()


def _metrics_body(run: str) -> bytes:
    """/api/metrics as encoded JSON, rebuilt only when progress.csv changes: a long run's columns are ~70 MB of JSON
    (~9 s to build), and on this PC the file only changes when tools/vast_sync.py copies it."""
    st = (RUNS / run / "progress.csv").stat()
    with _metrics_lock:
        hit = _METRICS_CACHE.get(run)
        if hit is None or hit[0] != (st.st_size, st.st_mtime):
            hit = ((st.st_size, st.st_mtime), json.dumps(_metrics(run), allow_nan=False).encode())
            _METRICS_CACHE[run] = hit
        return hit[1]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(REPO), **kw)

    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "application/javascript",
                      ".jsonl": "application/x-ndjson", ".css": "text/css"}

    def log_message(self, fmt, *args):  # quiet
        pass

    def _json(self, obj, code=200):
        self._body(json.dumps(obj, allow_nan=False).encode(), code)

    def _body(self, body: bytes, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                self.send_response(302)
                self.send_header("Location", "/viewer/index.html")
                self.end_headers()
                return
            if u.path == "/api/ruleset":
                c = compiled(reload=q.get("reload") == "1")
                return self._json({"spells": c["report"], "classes": c["man"].classes,
                                   "globals": {k: v for k, v in c["globals"].items() if not k.startswith("_")}})
            if u.path == "/api/icons":  # optional local images: gitignored icons/, filled by tools/import_icons.py
                d = REPO / "icons"
                return self._json(sorted({p.stem for p in d.iterdir() if p.is_file()
                                          and p.suffix.lower() in (".jpg", ".png", ".webp")}) if d.is_dir() else [])
            if u.path == "/api/simulate":
                c = compiled()
                a, b = q.get("a", "mage"), q.get("b", "warrior")
                bot_a, bot_b = q.get("bot_a") or None, q.get("bot_b") or None
                for bt in (bot_a, bot_b):
                    if bt and bt not in BOTS:
                        return self._json({"error": f"unknown bot {bt}"}, 400)
                seed = int(q.get("seed", int(time.time()) % 100000))
                bots = (bot_a or c["man"].classes[c["man"].class_index(a)]["class"],
                        bot_b or c["man"].classes[c["man"].class_index(b)]["class"])
                name = f"{time.strftime('%Y%m%d_%H%M%S')}_{a}-{bots[0]}_vs_{b}-{bots[1]}_s{seed}.jsonl"
                rec = recorder.record_duel(c["R"], c["man"], (a, b), bots, seed=seed, path=REPLAYS / name)
                return self._json({"file": name, "trailer": rec["trailer"]})
            if u.path == "/api/batch":
                c = compiled()
                res = batch.run_batch(c["R"], c["man"], q.get("a", "mage"), q.get("b", "warrior"),
                                      q.get("bot_a") or None, q.get("bot_b") or None,
                                      n_envs=min(int(q.get("envs", 2048)), 16384),
                                      episodes=min(int(q.get("episodes", 2)), 16),
                                      seed=int(q.get("seed", 1)), threads=min(int(q.get("threads", 8)), 16))
                return self._json(res)
            if u.path == "/api/replays":
                REPLAYS.mkdir(exist_ok=True)
                items = [s for s in (_summary(p) for p in REPLAYS.glob("*.jsonl")) if s]
                items.sort(key=lambda s: s["mtime"], reverse=True)
                return self._json(items)
            if u.path == "/api/replay":
                p = _replay_path(q.get("file", ""))
                if p is None:
                    return self._json({"error": "not found"}, 404)
                body = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if u.path == "/api/runs":
                runs = []
                if RUNS.exists():
                    for d in sorted(RUNS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                        if not (d / "progress.csv").exists():
                            continue
                        meta = json.loads((d / "run.json").read_text()) if (d / "run.json").exists() else {}
                        cfg = meta.get("config", {})
                        last = _last_row(d / "progress.csv")
                        age = time.time() - (d / "progress.csv").stat().st_mtime
                        runs.append({
                            "name": d.name, "started": meta.get("started"), "finished": meta.get("finished"),
                            "live": age < 60 and not meta.get("finished"),
                            "algo": "PPO self-play (clipped surrogate, GAE)" if "clip" in cfg else "?",
                            "steps": float(last.get("time/total_timesteps", 0) or 0),
                            "iters": int(float(last.get("time/iter", 0) or 0)),
                            "fps": float(last.get("time/fps", 0) or 0),
                            "config": {k: cfg[k] for k in CFG_KEYS if k in cfg},
                            "ckpts": sorted(p.name for p in d.glob("ckpt_*.pt")),
                            "n_rollouts": len(list((d / "replays").glob("*.jsonl"))) if (d / "replays").is_dir() else 0,
                            "recording": _recording(d.name)})
                return self._json(runs)
            if u.path == "/api/rollouts":
                d = _run_dir(q.get("run", ""))
                if d is None:
                    return self._json({"error": "no such run"}, 404)
                items = _rollouts(d)
                its = sorted({s.get("iter", -1) for s in items}, reverse=True)
                n = int(q.get("iters", 0) or 0)
                if 0 < n < len(its):
                    keep = set(its[:n])
                    items_shown = [s for s in items if s.get("iter", -1) in keep]
                else:
                    items_shown = items
                return self._json({"rollouts": items_shown, "total": len(items), "iters_total": len(its),
                                   "recording": _recording(d.name)})
            if u.path == "/api/record":
                d = _run_dir(q.get("run", ""))
                mode = q.get("mode", "greedy")
                if d is None or mode not in ("greedy", "stoch"):
                    return self._json({"error": "bad run or mode"}, 400)
                ck = d / "ckpt_latest.pt"
                if not ck.exists():
                    return self._json({"error": "no ckpt_latest.pt yet"}, 400)
                meta = json.loads((d / "run.json").read_text()) if (d / "run.json").exists() else {}
                want = meta.get("config", {}).get("obs_dim")
                if want is not None and want != _engine_obs_dim():
                    return self._json({"error": f"this run's policy expects {want} observations but the current "
                                                f"engine has {_engine_obs_dim()}: it was trained on an older "
                                                "observation layout, so only its saved rollouts can be watched"}, 400)
                if _recording(d.name):
                    return self._json({"status": "busy"})
                cmd = [sys.executable, str(REPO / "tools" / "record_ckpt.py"), str(ck), "--eval-set",
                       "--out", str(d / "replays"), "--seed", str(int(time.time()) % 100000)]
                if mode == "stoch":
                    cmd.append("--stochastic")
                _REC_JOBS[d.name] = subprocess.Popen(cmd, cwd=str(REPO), stdout=subprocess.DEVNULL,
                                                     stderr=subprocess.DEVNULL)
                return self._json({"status": "recording"})
            if u.path == "/api/metrics":
                return self._body(_metrics_body(Path(q.get("run", "")).name))
            if u.path == "/api/play":   # last play-style record of a run (runs/<name>/play.jsonl)
                d = _run_dir(Path(q.get("run", "")).name)
                f = d / "play.jsonl" if d else None
                if not f or not f.exists():
                    return self._json({})
                lines = _tail(f, 1 << 20).strip().splitlines()   # one record is ~10-20 KB
                return self._json(json.loads(lines[-1]) if lines else {})
        except Exception as e:  # report, don't kill the server
            traceback.print_exc()
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        return super().do_GET()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    compiled()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"RL_Duel dashboard: http://{args.host}:{args.port}/  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
