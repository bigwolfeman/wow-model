"""Match review: record steps -> MP4 videos + "something stupid" flags, rendered in the background.

    trainer process                              review process (python -m duelgym.review, nice + idle I/O)
    ---------------                              ----------------------------------------------------------
    rw = ReviewWorker(run_dir / "review", ...)   one headless Chromium for the whole run (render.py)
    each record step: rw.submit(paths, it)  ---> job {it, paths} on its stdin (a JSON line; never blocks)
                                                 flags for every replay (replay_flags.py) -> flags.jsonl
                                                 pick: the first replay of each matchup + the most anomalous one
                                                 render the picks, `workers` at a time -> videos/<stem>.mp4
    every iteration: rw.poll()             <---  one JSON line per finished video, or the error's traceback
                                                 prune videos (last max_videos_kept + every Nth step's), pack the
                                                 older steps' JSONL into replays/it<it>.tar.xz, delete the JSONL
    end: rw.close() then a last rw.poll()

Storage under out_dir (a run dir on the HDD): manifest.json (steps, videos, archives), flags.jsonl (every replay's
flags, one line each), worker.log (the process's stderr: Chromium, ffmpeg), videos/, replays/. The latest
`keep_raw_steps` record steps keep their raw JSONL so the dashboard (tools/dashboard.py) still lists them.

Back-pressure: when a job starts while more jobs wait, that job's videos are skipped (flags, logs and archives still
happen) unless it is a milestone; poll() warns about each skipped step. Training never waits on rendering.
Errors fail loud: poll() raises ReviewError with the review process's traceback.
Agent Note: .agents/notes/implemented/process/2026-12-20-match-review-videos.md
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import queue
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import traceback
import warnings
from dataclasses import dataclass
from pathlib import Path

PY_DIR = Path(__file__).resolve().parents[1]


@dataclass
class ReviewResult:
    it: int
    name: str            # the matchup ("warrior-policy_vs_mage-bot"), or "anomaly" for the extra pick
    video_path: Path
    replay_path: Path    # the JSONL as submitted; once the step is packed it lives in replays/it<it>.tar.xz
    flags: dict[str, float]
    caption: str = ""    # one line for wandb.Video(caption=...): step, matchup, result, the anomaly's reason


class ReviewError(RuntimeError):
    """A render or a review step failed in the review process; the message carries its traceback."""


class ReviewWorker:
    """Non-blocking match review for a trainer. See the module docstring for the pipeline.

    out_dir:         where videos, archives and logs go (the run dir on the HDD, e.g. runs/<run>/review)
    max_videos_kept: the newest videos kept; older ones are deleted unless their step is a milestone
    fps, speed:      video frame rate and game seconds per video second (1 to 2 reads well)
    milestone_every: every Nth record step (the 1st, the N+1th, ...) keeps its videos for good
    workers:         renders at once (one Chromium page + one ffmpeg each)
    nice:            CPU niceness of the review process (Chromium and ffmpeg inherit it)
    keep_raw_steps:  record steps whose raw JSONL stays unpacked (the newest ones)
    """

    def __init__(self, out_dir: Path, max_videos_kept: int, fps: int, speed: float, *, milestone_every: int = 10,
                 workers: int = 2, nice: int = 15, keep_raw_steps: int = 1, width: int = 1280, height: int = 720,
                 crf: int = 26):
        if max_videos_kept < 1 or fps < 1 or speed <= 0 or milestone_every < 1 or workers < 1 or keep_raw_steps < 0:
            raise ValueError(f"bad ReviewWorker config: max_videos_kept={max_videos_kept} fps={fps} speed={speed} "
                             f"milestone_every={milestone_every} workers={workers} keep_raw_steps={keep_raw_steps}")
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.config = dict(out_dir=str(self.out_dir), max_videos_kept=max_videos_kept, fps=fps, speed=speed,
                           milestone_every=milestone_every, workers=workers, nice=nice, keep_raw_steps=keep_raw_steps,
                           width=width, height=height, crf=crf)
        cmd = [sys.executable, "-m", "duelgym.review", "--serve", json.dumps(self.config)]
        if shutil.which("ionice"):   # idle I/O class: checkpoint writes on the same disk go first
            cmd = [shutil.which("ionice"), "-c", "3", *cmd]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(PY_DIR), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep))
        self._log = open(self.out_dir / "worker.log", "ab")
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log, env=env,
                                      start_new_session=True)
        self._msgs: queue.Queue = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True, name="review-reader")
        self._reader.start()
        self._closing = False
        self._submitted = 0

    def _read(self) -> None:
        for line in self._proc.stdout:
            line = line.strip()
            if line:
                self._msgs.put(json.loads(line))
        self._msgs.put({"type": "eof"})

    def _check_alive(self) -> None:
        if self._proc.poll() is not None and not self._closing:
            raise ReviewError(f"the review process exited with code {self._proc.returncode}; "
                              f"see {self.out_dir / 'worker.log'}:\n{_tail(self.out_dir / 'worker.log')}")

    def submit(self, replay_paths: list[Path], it: int) -> None:
        """Queue one record step. Never blocks on rendering."""
        if self._closing:
            raise ReviewError("submit() after close()")
        self._check_alive()
        job = {"type": "job", "it": int(it), "paths": [str(Path(p).resolve()) for p in replay_paths]}
        self._proc.stdin.write((json.dumps(job) + "\n").encode())
        self._proc.stdin.flush()
        self._submitted += 1

    def poll(self) -> list[ReviewResult]:
        """Videos finished since the last call. Never blocks. Raises ReviewError on any review failure."""
        out: list[ReviewResult] = []
        eof = False
        while True:
            try:
                m = self._msgs.get_nowait()
            except queue.Empty:
                break
            t = m["type"]
            if t == "result":
                out.append(ReviewResult(it=m["it"], name=m["name"], video_path=Path(m["video_path"]),
                                        replay_path=Path(m["replay_path"]), flags=m["flags"], caption=m["caption"]))
            elif t == "error":
                raise ReviewError(f"review of record step {m.get('it')} failed in the review process:\n{m['traceback']}")
            elif t == "skipped":
                warnings.warn(f"review: record step {m['it']} rendered no video ({m['reason']})", stacklevel=2)
            elif t == "eof":
                eof = True
        if eof and not self._closing:
            self._proc.wait()
            self._check_alive()
            raise ReviewError("the review process closed its output unexpectedly")
        if not eof:
            self._check_alive()
        return out

    def close(self, timeout: float | None = None) -> None:
        """Finish the queued steps and stop the review process; a last poll() returns their videos."""
        if self._closing:
            return
        self._closing = True
        try:
            self._proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()
            raise ReviewError(f"the review process did not finish within {timeout} s; killed it")
        finally:
            self._reader.join(timeout=10)
            self._log.close()
        if self._proc.returncode != 0:
            raise ReviewError(f"the review process exited with code {self._proc.returncode}:\n"
                              f"{_tail(self.out_dir / 'worker.log')}")


def _tail(path: Path, n: int = 4000) -> str:
    try:
        b = path.read_bytes()
    except OSError:
        return ""
    return b[-n:].decode(errors="replace")


# ---------------------------------------------------------------------------------------------------------------
# the review process


class Store:
    """manifest.json: the record steps, their videos and archives; video pruning and JSONL packing."""

    def __init__(self, out_dir: Path, max_videos_kept: int, milestone_every: int, keep_raw_steps: int):
        self.dir, self.max_videos, self.every, self.keep_raw = out_dir, max_videos_kept, milestone_every, keep_raw_steps
        self.videos_dir, self.replays_dir = out_dir / "videos", out_dir / "replays"
        self.videos_dir.mkdir(parents=True, exist_ok=True)
        self.replays_dir.mkdir(parents=True, exist_ok=True)
        self.path = out_dir / "manifest.json"
        self.m = json.loads(self.path.read_text()) if self.path.exists() else {"steps": []}

    def new_step(self, it: int, paths: list[str]) -> dict:
        ordinal = len(self.m["steps"])
        step = {"it": it, "ordinal": ordinal, "milestone": ordinal % self.every == 0, "replays": paths,
                "archive": None, "videos": []}
        self.m["steps"].append(step)
        self.save()
        return step

    def save(self) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.m, indent=1))
        tmp.replace(self.path)

    def prune_videos(self) -> list[str]:
        """Delete videos beyond the newest max_videos_kept, except milestone steps'. Returns the deleted paths."""
        live = [(s, v) for s in self.m["steps"] for v in s["videos"] if v.get("kept", True)]
        newest = {id(v) for _, v in live[-self.max_videos:]}
        gone = []
        for s, v in live:
            if s["milestone"] or id(v) in newest:
                continue
            Path(v["path"]).unlink(missing_ok=True)
            v["kept"] = False
            gone.append(v["path"])
        self.save()
        return gone

    def pack_old_replays(self) -> list[str]:
        """Pack every step older than the newest keep_raw_steps into replays/it<it>.tar.xz, then delete its JSONL."""
        done = []
        steps = self.m["steps"]
        for s in steps[:max(0, len(steps) - self.keep_raw)]:
            if s["archive"] is not None:
                continue
            arc = self.replays_dir / f"it{s['it']:05d}.tar.xz"
            tmp = arc.with_name(arc.name + ".part")
            files = [Path(p) for p in s["replays"]]
            missing = [str(p) for p in files if not p.is_file()]
            if missing:
                raise FileNotFoundError(f"record step {s['it']}: replays to pack are gone: {missing}")
            with tarfile.open(tmp, "w:xz", preset=6) as tf:
                for p in files:
                    tf.add(p, arcname=p.name)
            with tarfile.open(tmp, "r:xz") as tf:   # read back before deleting anything
                names = set(tf.getnames())
            if names != {p.name for p in files}:
                raise RuntimeError(f"archive {tmp} holds {sorted(names)}, expected {[p.name for p in files]}")
            tmp.replace(arc)
            for p in files:
                p.unlink()
            s["archive"] = str(arc)
            done.append(str(arc))
            self.save()
        return done


def _caption(it: int, rec: dict, matchup: str, why: str, score: float) -> str:
    tr = rec["trailer"]
    h = rec["header"]
    w = tr.get("winner", -1)
    if h.get("mode") == "arena" or len(h["units"]) > 2:
        res = f"team {'AB'[w]} won" if w in (0, 1) else "no winner"
    else:
        res = f"{h['units'][w]['name']} won" if w in (0, 1) else "no winner"
    cfg = h.get("config") or {}   # the rules and decision rate the replay was recorded under (trainkit.ckpt)
    hz = 1000.0 / max(1, int(cfg.get("tick_ms", 50)) * int(cfg.get("frame_skip", 2)))
    s = (f"it {it} · {h.get('ruleset', 'wotlk335')} {hz:g} Hz · {matchup.replace('_vs_', ' vs ')} · {res} "
         f"({tr.get('end_reason')}, {tr.get('seconds', 0):.0f} s)")
    return s + (f" · weird: {why} (score {score:.1f})" if why else "")


async def _serve(cfg: dict) -> None:
    from .render import Renderer
    from .replay_flags import AnomalyRanker, matchup_key, parse_replay, replay_flags

    out_dir = Path(cfg["out_dir"])
    msg_fd = os.dup(1)   # results go to the original stdout; anything else written to fd 1 lands in worker.log
    os.dup2(2, 1)
    msg = os.fdopen(msg_fd, "w", buffering=1)

    def emit(d: dict) -> None:
        msg.write(json.dumps(d) + "\n")
        msg.flush()

    loop = asyncio.get_running_loop()
    jobs: asyncio.Queue = asyncio.Queue()
    closing = threading.Event()   # the trainer closed our stdin: finish every queued step, skip none

    def read_stdin() -> None:
        for line in sys.stdin:
            if line.strip():
                loop.call_soon_threadsafe(jobs.put_nowait, json.loads(line))
        closing.set()
        loop.call_soon_threadsafe(jobs.put_nowait, None)

    threading.Thread(target=read_stdin, daemon=True).start()
    store = Store(out_dir, cfg["max_videos_kept"], cfg["milestone_every"], cfg["keep_raw_steps"])
    ranker = AnomalyRanker()
    sem = asyncio.Semaphore(cfg["workers"])
    flags_log = open(out_dir / "flags.jsonl", "a", buffering=1)

    async with Renderer(width=cfg["width"], height=cfg["height"], crf=cfg["crf"]) as rnd:

        async def one(it, step, path, text, rec, name, fl, cap, label):
            async with sem:
                video = store.videos_dir / f"{Path(path).stem}{'_anomaly' if name == 'anomaly' else ''}.mp4"
                st = await rnd.render(text, video, label=label, fps=cfg["fps"], speed=cfg["speed"])
            step["videos"].append({"path": str(video), "name": name, "replay": path, "bytes": st.bytes,
                                   "wall_s": round(st.wall_s, 2), "match_s": round(st.match_s, 2)})
            print(f"[review] it {it} {video.name}: {st.match_s:.1f} s match, {st.frames} frames, {st.captures} captures, "
                  f"{st.wall_s:.1f} s wall, {st.bytes / 1e6:.2f} MB", file=sys.stderr, flush=True)
            emit({"type": "result", "it": it, "name": name, "video_path": str(video), "replay_path": path,
                  "flags": fl, "caption": cap})

        while (job := await jobs.get()) is not None:
            it = job["it"]
            try:
                t0 = time.perf_counter()
                step = store.new_step(it, job["paths"])
                recs = []
                for p in job["paths"]:
                    text = Path(p).read_text(encoding="utf-8")
                    rec = parse_replay(text)
                    recs.append((p, text, rec, matchup_key(rec["header"]), replay_flags(rec)))
                scores = ranker.score_batch([r[4] for r in recs])
                for (p, _, _, mk, fl), (sc, why) in zip(recs, scores):
                    fl["anomaly_score"] = float(sc)
                    flags_log.write(json.dumps({"it": it, "replay": Path(p).name, "matchup": mk, "anomaly": why,
                                                "flags": fl}) + "\n")
                picks, seen = [], set()
                for j, r in enumerate(recs):
                    if r[3] not in seen:
                        seen.add(r[3])
                        picks.append((j, r[3], "", 0.0))
                a = max(range(len(recs)), key=lambda j: scores[j][0]) if recs else -1
                if a >= 0 and all(j != a for j, *_ in picks):
                    picks.append((a, "anomaly", scores[a][1], scores[a][0]))
                elif a >= 0:   # the weird one is already on video: say so in its caption
                    picks = [(j, n, scores[a][1] if j == a else "", scores[a][0] if j == a else 0.0)
                             for j, n, _, _ in picks]
                backlog = 0 if closing.is_set() else jobs.qsize()
                if backlog > 0 and not step["milestone"]:
                    emit({"type": "skipped", "it": it, "reason": f"{backlog} newer record steps waiting"})
                else:
                    tasks = []
                    for j, name, why, sc in picks:
                        p, text, rec, mk, fl = recs[j]
                        cap = _caption(it, rec, mk, why, sc)
                        label = f"it {it}" + (f" · weird: {why}" if why else "")
                        tasks.append(asyncio.create_task(one(it, step, p, text, rec, name, fl, cap, label)))
                    res = await asyncio.gather(*tasks, return_exceptions=True)
                    errs = [e for e in res if isinstance(e, BaseException)]
                    if errs:
                        raise errs[0]
                store.save()
                store.prune_videos()
                await loop.run_in_executor(None, store.pack_old_replays)
                print(f"[review] it {it}: step done in {time.perf_counter() - t0:.1f} s", file=sys.stderr, flush=True)
            except Exception as e:  # noqa: BLE001 - sent to the trainer, which raises it
                tb = "".join(traceback.format_exception(e))
                print(tb, file=sys.stderr, flush=True)
                emit({"type": "error", "it": it, "traceback": tb})
    flags_log.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="the review process (started by ReviewWorker)")
    ap.add_argument("--serve", required=True, help="the ReviewWorker config as JSON")
    cfg = json.loads(ap.parse_args().serve)
    if cfg.get("nice"):
        os.nice(int(cfg["nice"]))
    try:
        asyncio.run(_serve(cfg))
    except Exception as e:  # noqa: BLE001 - startup failure (no Chromium, no ffmpeg): report, exit non-zero
        print("".join(traceback.format_exception(e)), file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
