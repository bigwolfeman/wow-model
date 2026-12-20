"""Pieces of the PPO loop shared by the three trainers: GAE, the phase clock, the update runner (sync or async)
and the review hook.

Async rollout/update (rollout=async). Pseudocode, one iteration `it` (update `it` trains on rollout `it`):

    prologue: collect rollout 1 with theta_0
    for it in 1, 2, ...:
        start update(it) on rollout it            # worker thread, lowest-priority stream: theta_{it-1} -> theta_it
        collect rollout it+1 with actor weights    # main thread, highest-priority stream: env threads + small
                                                   # forward passes that must not queue behind the update
        join update(it)
        actor <- theta_it                          # used for rollout it+2: the policy lag is one iteration
        eval / record / checkpoint with theta_it

Rollout it+1 is sampled by theta_{it-1} and trained from theta_it. PPO's ratio exp(logp_new - logp_behaviour)
uses the stored behaviour log-probs, so the lag shows up as a ratio away from 1 in the first epoch (a larger
clip fraction), not as a bias. Decision record: .agents/notes/implemented/architecture/2026-12-20-async-rollout-update.md
"""
from __future__ import annotations

import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch


def gae(rew: torch.Tensor, val: torch.Tensor, done: torch.Tensor, last_v: torch.Tensor, gamma: float, lam: float):
    """Advantages and returns. rew/val [T, N, U], done [T, N] (1 where step t ended the episode), last_v [N, U].
    The upstream recursion, op for op: delta = r + gamma * v' * (1 - d) - v; A = delta + gamma * lam * (1 - d) * A'."""
    T = rew.shape[0]
    adv = torch.zeros_like(rew)
    g = torch.zeros_like(last_v)
    for t in reversed(range(T)):
        nv = last_v if t == T - 1 else val[t + 1]
        nonterm = (1.0 - done[t]).unsqueeze(-1)
        delta = rew[t] + gamma * nv * nonterm - val[t]
        g = delta + gamma * lam * nonterm * g
        adv[t] = g
    return adv, adv + val


class PhaseClock:
    """Wall-clock phase times of one iteration, in seconds. Each phase ends at a point where the GPU work it
    launched has finished (an action copy back to the host, a stream sync), so the times are measured, not
    estimated."""

    def __init__(self):
        self.t = {}

    def add(self, name: str, dt: float):
        self.t[name] = self.t.get(name, 0.0) + dt

    def reset(self) -> dict:
        out, self.t = self.t, {}
        return out


class StatSum:
    """PPO minibatch statistics kept on the GPU (no sync per minibatch); total() syncs once. The sum runs in
    float64 in the order of the minibatches, as the upstream `stats[k] += x.item()` did."""

    def __init__(self):
        self.v: dict[str, list[torch.Tensor]] = {}

    def add(self, **kw):
        for k, x in kw.items():
            self.v.setdefault(k, []).append(x.detach().float().reshape(()))

    def total(self) -> dict:
        out = {}
        for k, xs in self.v.items():
            vals = torch.stack(xs).double().cpu().tolist()
            s = 0.0
            for x in vals:
                s += x
            out[k] = s
        out["n"] = max((len(x) for x in self.v.values()), default=0)
        return out


class Updater:
    """Runs a PPO update function. sync: in the calling thread. async: in one worker thread on a side CUDA stream,
    overlapping the caller's next rollout. The update function returns plain Python values (no CUDA tensors cross
    the stream boundary)."""

    def __init__(self, mode: str, dev: torch.device, rollout_priority: bool = True):
        if mode not in ("sync", "async"):
            raise ValueError(f"rollout.mode must be sync or async, got {mode!r}")
        self.mode, self.dev = mode, dev
        self.cuda = dev.type == "cuda"
        on = mode == "async" and self.cuda
        self.stream = torch.cuda.Stream(dev, priority=0) if on else None   # the update: the lowest priority
        # the overlapped rollout's small forward kernels: the highest priority, so they do not queue behind the
        # update's large ones (the rollout is latency bound: one forward pass per decision)
        lo, hi = torch.cuda.Stream.priority_range() if on else (0, 0)
        self.roll_stream = torch.cuda.Stream(dev, priority=hi) if (on and rollout_priority) else None
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="ppo-update") if mode == "async" else None
        self.fut = None
        self.result = None

    @property
    def is_async(self) -> bool:
        return self.mode == "async"

    def _timed(self, fn, args, kw):
        t0 = time.perf_counter()
        if self.stream is not None:
            with torch.cuda.stream(self.stream):
                out = fn(*args, **kw)
            self.stream.synchronize()
        else:
            out = fn(*args, **kw)
            if self.cuda:
                torch.cuda.synchronize(self.dev)
        return out, time.perf_counter() - t0

    def rollout(self):
        """Context for a rollout that overlaps an update: the high-priority stream (after the current stream's
        work, such as the actor weight copy), or no change."""
        import contextlib
        if self.roll_stream is None:
            return contextlib.nullcontext()
        self.roll_stream.wait_stream(torch.cuda.current_stream(self.dev))
        return torch.cuda.stream(self.roll_stream)

    def start(self, fn, *args, **kw):
        if self.fut is not None or self.result is not None:
            raise RuntimeError("Updater.start: the previous update was not joined")
        if self.pool is None:
            self.result = self._timed(fn, args, kw)
            return
        if self.stream is not None:   # the side stream sees every buffer write the rollout queued so far
            self.stream.wait_stream(torch.cuda.current_stream(self.dev))
        self.fut = self.pool.submit(self._timed, fn, args, kw)

    def join(self):
        """(update result, update wall seconds, seconds the caller waited here)."""
        t0 = time.perf_counter()
        if self.fut is not None:
            out, dt = self.fut.result()
            self.fut = None
            if self.stream is not None:   # later reads of the weights (actor copy, eval) wait for the update
                torch.cuda.current_stream(self.dev).wait_stream(self.stream)
        else:
            out, dt = self.result
            self.result = None
        return out, dt, time.perf_counter() - t0

    def close(self):
        if self.fut is not None:
            self.fut.result()
            self.fut = None
        if self.pool is not None:
            self.pool.shutdown(wait=True)


class ReviewHook:
    """Rendered replays to wandb through duelgym/review.py (owned by the review tooling; this side only calls
    its interface): submit() the replays of a record step, poll() every iteration, close() at the end.

    The worker owns the replay files of every step it was given (it packs them into review/replays/ and deletes
    the JSONL), so `owned` lists those iterations and the trainer's replay pruning leaves them alone. Steps given to
    an earlier process of the same run and not yet packed come from review/manifest.json."""

    WORKER_KW = ("milestone_every", "workers", "nice", "keep_raw_steps", "width", "height", "crf")   # + the four above

    def __init__(self, rcfg, run_dir: Path, record_every: int):
        self.worker = None
        self.every = int(rcfg.every)
        self.owned: set[int] = set()
        self.ordinal: dict[int, int] = {}      # submitted iteration -> its index among this process's submissions
        self.n_submitted = 0
        self.videos_missing = 0
        self.video_every = int(rcfg.video_every)
        if self.video_every < 1:
            raise ValueError(f"review.video_every must be >= 1, got {self.video_every}")
        if not rcfg.enabled:
            return
        if record_every <= 0:
            raise ValueError("review.enabled=true needs record.every > 0 (it renders the recorded replays)")
        if self.every <= 0 or self.every % record_every:
            raise ValueError(f"review.every {self.every} must be a positive multiple of record.every {record_every}")
        try:
            from duelgym.review import ReviewWorker
        except ImportError as ex:
            raise RuntimeError(
                "review.enabled=true but duelgym/review.py (ReviewWorker) cannot be imported: "
                f"{type(ex).__name__}: {ex}. Install the review tooling or run with review.enabled=false.") from ex
        out = Path(run_dir) / "review"
        man = out / "manifest.json"
        if man.exists():
            import json
            self.owned = {int(st["it"]) for st in json.loads(man.read_text()).get("steps", [])
                          if st.get("archive") is None}
        self.worker = ReviewWorker(out_dir=out, max_videos_kept=int(rcfg.max_videos_kept), fps=int(rcfg.fps),
                                   speed=float(rcfg.speed), **{k: rcfg[k] for k in self.WORKER_KW})

    def due(self, it: int) -> bool:
        """Submit at iteration 1 (an early look for a broken run) and every `review.every` iterations."""
        return self.worker is not None and (it == 1 or it % self.every == 0)

    def submit(self, paths: list[Path], it: int):
        if self.worker is not None and paths:
            self.worker.submit([Path(p) for p in paths], it)
            self.owned.add(int(it))
            self.ordinal[int(it)] = self.n_submitted
            self.n_submitted += 1

    def _rows(self, results) -> list[dict]:
        """One wandb row per result: review/it (the record step it shows), the flags as review/<name>/<flag>, and
        the video as review/<name>/video on every video_every-th submitted step (videos are about 21 MB a step)."""
        import wandb
        out = []
        for r in results:
            row = {"review/it": int(r.it), **{f"review/{r.name}/{k}": float(v) for k, v in r.flags.items()}}
            if self.ordinal.get(int(r.it), 0) % self.video_every == 0:
                if Path(r.video_path).is_file():
                    row[f"review/{r.name}/video"] = wandb.Video(str(r.video_path), caption=r.caption or None,
                                                                format="mp4")
                else:   # the worker pruned it (max_videos_kept) before this poll: the flags still count
                    self.videos_missing += 1
                    row["review/videos_missing"] = self.videos_missing
                    warnings.warn(f"review: {r.video_path} was pruned before it reached wandb; raise "
                                  f"review.max_videos_kept above the videos of one record step", stacklevel=2)
            out.append(row)
        return out

    def poll(self) -> list[dict]:
        """The finished renders since the last call as wandb rows (Tracker.log_review). Never blocks."""
        return self._rows(self.worker.poll()) if self.worker is not None else []

    def close(self) -> list[dict]:
        """Finish the queued steps (waits for their renders); returns their rows, like poll()."""
        if self.worker is None:
            return []
        self.worker.close()
        out = self._rows(self.worker.poll())
        self.worker = None
        return out


def drive(updater: Updater, bufs: list, actor, learner, collect, update, batch: int, it: int, total: int,
          keep_going, before, policy_lag: int):
    """The rollout/update schedule (sync, or async as in the module docstring). Yields once per update:
    (it, total, stats, update_s, wait_s, lag, last). collect(buf, model) fills a buffer; update(buf, *before(it))
    trains on it; keep_going(it, total) is the loop condition; total counts collected decisions."""
    if not updater.is_async:
        while keep_going(it, total):
            it += 1
            args = before(it)
            collect(bufs[0], learner)
            total += batch
            updater.start(update, bufs[0], *args)
            stats, t_upd, t_wait = updater.join()
            yield it, total, stats, t_upd, t_wait, 0, not keep_going(it, total)
        return
    if not keep_going(it, total):
        return
    collect(bufs[0], actor)            # prologue: the first rollout, nothing to overlap with yet
    # (collect ends with a host sync of its stream, so the update and the default stream see its buffers)
    total += batch
    cur, first = 0, True
    while True:
        it += 1
        args = before(it)
        updater.start(update, bufs[cur], *args)
        more = keep_going(it, total)
        if more:
            with updater.rollout():
                collect(bufs[1 - cur], actor)
            total += batch
        stats, t_upd, t_wait = updater.join()
        actor.load_state_dict(learner.state_dict())
        cur = 1 - cur
        yield it, total, stats, t_upd, t_wait, 0 if first else policy_lag, not more
        first = False
        if not more:
            return
