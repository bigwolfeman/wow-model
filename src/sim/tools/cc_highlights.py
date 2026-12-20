"""Find replays with the most crowd control: per replay and unit, the hostile CC auras landed (stuns, roots,
Polymorph, Sap, Blind, silences, disarms, fears ...), the longest chain of back-to-back CC on one target and
the big cooldowns used. Works on duel and 2v2 replays.

  python tools/cc_highlights.py runs/duel4/matrix            # the eval_matrix sample replays
  python tools/cc_highlights.py runs/arena1/replays --top 10
  python tools/cc_highlights.py runs/duel4/matrix --timeline <replay.jsonl>   # one replay's CC and cooldowns
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import core, recorder, ruleset  # noqa: E402

CC_MECHS = ("ROOT", "STUN", "POLYMORPH", "SILENCE", "DISARM", "FEAR", "DISORIENT", "SAPPED", "KNOCKOUT", "HORROR",
            "SLEEP", "CHARM", "FREEZE")
BIG_COOLDOWNS = {"ice_block", "cold_snap", "icy_veins", "evocation", "deep_freeze", "polymorph", "mirror_image",
                 "summon_water_elemental", "vanish", "cloak_of_shadows", "evasion", "shadow_dance", "preparation",
                 "blind", "kidney_shot", "cheap_shot", "bladestorm", "recklessness", "retaliation", "disarm",
                 "intimidating_shout", "shattering_throw", "enraged_regeneration", "pvp_trinket"}


def analyse(path: Path, R, man, E) -> dict:
    rec = recorder.read_replay(path)
    H = rec["header"]
    n = len(H["units"])
    mask = 0
    for m in CC_MECHS:
        mask |= E.get("MECH_" + m, 0)
    cc_aura = {i for i in range(R.n_auras) if R.auras[i].mechanic & mask}
    tick_s = H["config"]["tick_ms"] / 1000.0
    cc = [0] * n
    cds = [dict() for _ in range(n)]
    last_end = {}        # target -> (end time of the CC on it, chain start)
    best_chain = [0.0] * n
    for fr in rec["frames"]:
        t = fr["t"] * tick_s
        for e in fr["e"]:
            typ, src, dst, spell, aura, amount = e[:6]
            if typ == E["EV_AURA_APPLY"] and src != dst and 0 <= src < n and aura in cc_aura:
                cc[src] += 1
                end = t + amount / 1000.0
                prev = last_end.get(dst)
                start = prev[1] if prev and prev[0] >= t - 1.0 else t
                last_end[dst] = (max(end, prev[0] if prev else 0.0), start)
                best_chain[src] = max(best_chain[src], last_end[dst][0] - start)
            elif typ == E["EV_CAST_SUCCESS"] and 0 <= src < n and spell >= 0:
                key = man.spells[spell]["key"]
                if key in BIG_COOLDOWNS:
                    cds[src][key] = cds[src].get(key, 0) + 1
    tr = rec["trailer"]
    return {"file": path.name, "seconds": tr.get("seconds", 0.0), "winner": tr.get("winner"),
            "units": [u["name"] for u in H["units"]], "cc": cc, "chain": best_chain, "cds": cds}


def timeline(path: Path, R, man, E) -> list[str]:
    """Time-stamped crowd control landed and big cooldowns used in one replay."""
    rec = recorder.read_replay(path)
    H = rec["header"]
    n = len(H["units"])
    mask = 0
    for m in CC_MECHS:
        mask |= E.get("MECH_" + m, 0)
    tick_s = H["config"]["tick_ms"] / 1000.0
    names = [u["name"] for u in H["units"]]
    out = []
    for fr in rec["frames"]:
        t = fr["t"] * tick_s
        for e in fr["e"]:
            typ, src, dst, spell, aura, amount = e[:6]
            if not (0 <= src < n):
                continue
            if typ == E["EV_AURA_APPLY"] and src != dst and 0 <= aura < R.n_auras and R.auras[aura].mechanic & mask:
                out.append(f"{t:6.1f}s  {names[src]:24s} {man.auras[aura]['key']} on {names[dst]} ({amount / 1000:.1f} s)")
            elif typ == E["EV_CAST_SUCCESS"] and spell >= 0 and man.spells[spell]["key"] in BIG_COOLDOWNS:
                out.append(f"{t:6.1f}s  {names[src]:24s} {man.spells[spell]['key']}")
    tr = rec["trailer"]
    out.append(f"end {tr.get('seconds', 0.0):.1f}s, winner {tr.get('winner')}")
    return out


def countdown_usage(folder: Path, R, man, E) -> list[str]:
    """How many casts of each spell came before the fight started (legal: buffs, stealth, pets)."""
    from collections import Counter
    pre, total, units = Counter(), Counter(), Counter()
    for p in sorted(folder.glob("*.jsonl")):
        rec = recorder.read_replay(p)
        H = rec["header"]
        cd_s = H["config"]["countdown_ms"] / 1000.0
        tick_s = H["config"]["tick_ms"] / 1000.0
        cls = [u.get("class_key", u["name"]) for u in H["units"]]
        for c in cls:
            units[c] += 1
        for fr in rec["frames"]:
            t = fr["t"] * tick_s
            for e in fr["e"]:
                if e[0] == E["EV_CAST_SUCCESS"] and 0 <= e[1] < len(cls) and e[3] >= 0:
                    k = (cls[e[1]], man.spells[e[3]]["key"])
                    total[k] += 1
                    if t < cd_s:
                        pre[k] += 1
    out = [f"{'class':10s} {'spell':28s} countdown casts / all casts (per fighter: {dict(units)})"]
    for (c, k), v in sorted(pre.items(), key=lambda x: (x[0][0], -x[1])):
        out.append(f"{c:10s} {k:28s} {v:4d} / {total[(c, k)]:4d}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--timeline", help="print one replay's timeline (a file in the folder, or a path)")
    ap.add_argument("--countdown", action="store_true",
                    help="per class: the self buffs and cooldowns cast before the fight starts (the countdown)")
    a = ap.parse_args()
    R, man, _ = ruleset.compile_ruleset()
    E = core.enums()
    if a.timeline:
        f = Path(a.timeline) if Path(a.timeline).exists() else Path(a.folder) / a.timeline
        print("\n".join(timeline(f, R, man, E)))
        return
    if a.countdown:
        print("\n".join(countdown_usage(Path(a.folder), R, man, E)))
        return
    rows = []
    for p in sorted(Path(a.folder).glob("*.jsonl")):
        try:
            rows.append(analyse(p, R, man, E))
        except Exception as ex:  # noqa: BLE001 - a broken or older replay is skipped
            print(f"skip {p.name}: {ex}")
    rows.sort(key=lambda r: -sum(r["cc"]))
    for r in rows[:a.top]:
        print(f"{r['file']}  ({r['seconds']:.0f} s, winner {r['winner']})")
        for k, name in enumerate(r["units"]):
            cd = ", ".join(f"{s} x{c}" if c > 1 else s for s, c in sorted(r["cds"][k].items()))
            print(f"   {name:28s} CC landed {r['cc'][k]:3d}  longest chain {r['chain'][k]:4.1f} s  {cd}")


if __name__ == "__main__":
    main()
