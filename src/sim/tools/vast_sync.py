"""Bring training runs home from a remote box, incrementally, for the local dashboard.

  python tools/vast_sync.py <port> <host> duel5 arena2            # once
  python tools/vast_sync.py <port> <host> duel5 arena2 --loop 300  # every 5 minutes until Ctrl+C
  python tools/vast_sync.py <port> <host> duel5 --no-milestones    # skip ckpt_it*.pt
  python tools/vast_sync.py <port> <host> duel5 --no-ckpt          # no checkpoints at all (curves, replays)
  python tools/vast_sync.py <port> <host> duel5 --loop 600 --ckpt-every 3600   # checkpoints at most hourly

Checkpoints are most of the traffic (0.2-0.5 GB each, rewritten every few minutes), and rented boxes bill their
upload by the GB: --ckpt-every keeps the curves and replays fresh and the local backup an hour old at most.

Copies the files under the box's runs/<run>/ that are new or changed since the last sync (size or
modification time; the remote times are remembered in runs/<run>/.sync.json) with ssh + tar, so it works
without rsync. The trainers write checkpoints atomically (a temporary file renamed into place), so a copy
never reads a half-written checkpoint; files still named *.tmp are skipped.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tarfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REMOTE = "/root/RL_Duel"


STALL_S = 300   # a copy that delivers no data for this long is killed and retried on the next round
MAX_CMD = 8000   # characters of file names per tar command


def ssh_cmd(port: str, host: str) -> list[str]:
    return ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20",
            "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=4", "-p", str(port), f"root@{host}"]


def _watchdog(proc: subprocess.Popen, last: list[float], done: threading.Event):
    """Kill the tar stream when it stalls: a dead connection can keep ssh open without data for hours."""
    while not done.wait(10):
        if time.time() - last[0] > STALL_S:
            print(f"{time.strftime('%H:%M:%S')} copy stalled for {STALL_S}s, killed", flush=True)
            proc.kill()
            return


def remote_listing(ssh: list[str], runs: list[str]) -> dict[str, tuple[int, float]]:
    cmd = f"cd {REMOTE}/runs && find {' '.join(runs)} -type f -printf '%p\\t%s\\t%T@\\n' 2>/dev/null"
    out = subprocess.run(ssh + [cmd], capture_output=True, text=True, timeout=120)
    files = {}
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and not parts[0].endswith(".tmp"):
            files[parts[0]] = (int(parts[1]), float(parts[2]))
    return files


def sync_once(ssh: list[str], runs: list[str], milestones: bool, ckpts: bool = True, ckpt_every: float = 0.0) -> int:
    """ckpt_every > 0: a changed checkpoint whose local copy is younger than this many seconds waits."""
    files = remote_listing(ssh, runs)
    seen = {}
    for r in runs:
        p = REPO / "runs" / r / ".sync.json"
        seen[r] = json.loads(p.read_text()) if p.exists() else {}
    want = []
    now = time.time()
    for rel, (size, mtime) in sorted(files.items()):
        run = rel.split("/", 1)[0]
        name = rel.rsplit("/", 1)[-1]
        if (not milestones and name.startswith("ckpt_it")) or (not ckpts and name.endswith(".pt")):
            continue
        local = REPO / "runs" / rel
        if local.exists() and local.stat().st_size == size and seen[run].get(rel) == mtime:
            continue
        if ckpt_every > 0 and name.endswith(".pt") and local.exists() and now - local.stat().st_mtime < ckpt_every:
            continue
        want.append(rel)
    # tar streams of the changed files (paths relative to runs/), in batches: Windows caps a command line at
    # 32k characters, and a long backlog of replays would exceed it
    batches, cur, n = [], [], 0
    for w in want:
        if cur and n + len(w) + 3 > MAX_CMD:
            batches.append(cur)
            cur, n = [], 0
        cur.append(w)
        n += len(w) + 3
    if cur:
        batches.append(cur)
    try:
        for batch in batches:
            copy_batch(ssh, batch, files, seen)
    finally:   # remember what did arrive, also when a later batch fails
        for r in runs:
            (REPO / "runs" / r).mkdir(parents=True, exist_ok=True)
            (REPO / "runs" / r / ".sync.json").write_text(json.dumps(seen[r]))
    return len(want)


def copy_batch(ssh: list[str], batch: list[str], files: dict, seen: dict):
    proc = subprocess.Popen(ssh + [f"cd {REMOTE}/runs && tar cf - " + " ".join(f"'{w}'" for w in batch)],
                            stdout=subprocess.PIPE)
    last, done = [time.time()], threading.Event()
    threading.Thread(target=_watchdog, args=(proc, last, done), daemon=True).start()
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            for m in tf:
                last[0] = time.time()
                if not m.isfile() or m.name not in files:
                    continue
                dst = REPO / "runs" / m.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_suffix(dst.suffix + ".part")
                with tf.extractfile(m) as src, open(tmp, "wb") as f:
                    while True:
                        b = src.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                        last[0] = time.time()
                tmp.replace(dst)
                seen[m.name.split("/", 1)[0]][m.name] = files[m.name][1]
    finally:   # the archive's end marker is read: don't wait on ssh, which can block on tar's trailing padding
        done.set()
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("port")
    ap.add_argument("host")
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--loop", type=float, default=0, help="seconds between syncs (0: once)")
    ap.add_argument("--no-milestones", dest="milestones", action="store_false")
    ap.add_argument("--no-ckpt", dest="ckpts", action="store_false", help="skip every checkpoint")
    ap.add_argument("--ckpt-every", type=float, default=0.0,
                    help="seconds: copy a changed checkpoint only when the local copy is older (0: every sync)")
    args = ap.parse_args()
    ssh = ssh_cmd(args.port, args.host)
    while True:
        t0 = time.time()
        try:
            n = sync_once(ssh, args.runs, args.milestones, args.ckpts, args.ckpt_every)
            print(f"{time.strftime('%H:%M:%S')} synced {n} files in {time.time() - t0:.0f}s", flush=True)
        except Exception as ex:   # a dropped connection must not end a --loop
            print(f"{time.strftime('%H:%M:%S')} sync failed: {type(ex).__name__}: {ex}", flush=True)
        if not args.loop:
            break
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
