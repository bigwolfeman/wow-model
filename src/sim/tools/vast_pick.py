"""Rank vast.ai offers for an RL_Duel training box (needs the `vastai` CLI, logged in).

  python tools/vast_pick.py                          # RTX 5090 offers under the price cap
  python tools/vast_pick.py --gpu RTX_3090 -n 20
  python tools/vast_pick.py --gpu RTX_4090 --min-cores 32 --blocklist C:/path/to/bad_hosts.json

The trainer runs the C++ engine on CPU threads and the policy on one GPU (tools/profile_train.py shows the
split), so offers are filtered by GPU type, effective CPU threads and price, and sorted by price. Hosts
listed in a blocklist file ({"blocked": [{"machine_id": ..., "host_id": ..., "ip": ...}, ...]}) are
skipped; pass several --blocklist files to share one with other projects.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

# $/h caps (dph_total) per GPU type: offers above the cap are not shown unless --max-price overrides
MAX_DPH = {"RTX_3090": 0.22, "RTX_4090": 0.45, "RTX_5090": 0.60}
DEFAULT_BLOCKLIST = Path(__file__).with_name("vast_bad_hosts.json")


def vast(*args):
    out = subprocess.run(["vastai", *args, "--raw"], capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"vastai {' '.join(args)} failed:\n{out.stderr[-500:]}")
    return json.loads(out.stdout)


def blocked(paths: list[Path]):
    mids, hids, ips = set(), set(), set()
    for p in paths:
        if not p.exists():
            continue
        for e in json.loads(p.read_text(encoding="utf-8")).get("blocked", []):
            if e.get("machine_id"):
                mids.add(e["machine_id"])
            if e.get("host_id"):
                hids.add(e["host_id"])
            if e.get("ip"):
                ips.add(e["ip"])
    return mids, hids, ips


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--gpu", default="RTX_5090")
    ap.add_argument("-n", type=int, default=15)
    ap.add_argument("--max-price", type=float, default=None, help="$/h; default: the cap for the GPU type")
    ap.add_argument("--min-cores", type=float, default=16, help="effective CPU threads")
    ap.add_argument("--min-ghz", type=float, default=0.0)
    ap.add_argument("--min-down", type=float, default=300, help="download Mbit/s")
    ap.add_argument("--blocklist", action="append", default=[], help="extra blocklist JSON files (read only)")
    args = ap.parse_args()

    q = (f"gpu_name={args.gpu} num_gpus=1 cuda_vers>=12.8 reliability>0.98 inet_down>{args.min_down:g} "
         f"rentable=true disk_space>40")
    offers = vast("search", "offers", q, "-o", "dph+")
    mids, hids, ips = blocked([DEFAULT_BLOCKLIST] + [Path(p) for p in args.blocklist])
    cap = args.max_price if args.max_price is not None else MAX_DPH.get(args.gpu)
    rows, skipped, pricey = [], 0, 0
    for o in offers:
        if o.get("machine_id") in mids or o.get("host_id") in hids or o.get("public_ipaddr") in ips:
            skipped += 1
            continue
        if cap is not None and float(o.get("dph_total") or 0) > cap:
            pricey += 1
            continue
        if (o.get("cpu_cores_effective") or 0) < args.min_cores or (o.get("cpu_ghz") or 0) < args.min_ghz:
            continue
        rows.append(o)
    print(f"{len(offers)} offers, {skipped} blocklisted, {pricey} above the {args.gpu} cap "
          f"({cap if cap is not None else 'none'} $/h), {len(rows)} with >= {args.min_cores:g} threads\n")
    print(f"{'offer':>10} {'$/h':>6} {'thr':>4} {'GHz':>5} {'RAM':>5} {'up':>6} {'down':>6} {'rel':>6}  cpu / location")
    for o in rows[:args.n]:
        print(f"{o['id']:>10} {o['dph_total']:>6.3f} {o.get('cpu_cores_effective', 0):>4.0f} "
              f"{o.get('cpu_ghz') or 0:>5.2f} {(o.get('cpu_ram') or 0) / 1024:>4.0f}G {o.get('inet_up', 0):>6.0f} "
              f"{o.get('inet_down', 0):>6.0f} {o.get('reliability2', 0):>6.3f}  {(o.get('cpu_name') or '')[:34]} / "
              f"{o.get('geolocation', '')}")
    if rows:
        print(f"\nvastai create instance {rows[0]['id']} --image pytorch/pytorch:2.7.1-cuda12.8-cudnn9-runtime "
              f"--disk 50 --ssh --direct\nthen: bash tools/vast_deploy.sh <port> <host>")


if __name__ == "__main__":
    main()
