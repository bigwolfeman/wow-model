"""Figures for the report from an eval_matrix result (and optionally a run's play.jsonl):
the class-vs-class win-rate matrix, crowd control per class over training and, for the key crowd control and
cooldowns, the share of duels each class used them in (also printed as a markdown table).

  python tools/report_figures.py runs/duel4/matrix_stoch.json --play runs/duel4/play.jsonl --out docs/img
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

COLORS = {"mage": "#69ccf0", "warrior": "#c79c6e", "rogue": "#fff569"}
# crowd control, interrupts and the big defensive / offensive cooldowns of each class
KEY_ABILITIES = {
    "mage": ["polymorph", "deep_freeze", "frost_nova", "freeze", "counterspell", "ice_block", "cold_snap",
             "icy_veins", "evocation", "summon_water_elemental", "mirror_image", "blink", "common:pvp_trinket"],
    "warrior": ["charge", "intercept", "hamstring", "piercing_howl", "intimidating_shout", "disarm", "pummel",
                "bladestorm", "retaliation", "recklessness", "shattering_throw", "enraged_regeneration",
                "common:pvp_trinket"],
    "rogue": ["cheap_shot", "kidney_shot", "garrote", "sap", "gouge", "blind", "kick", "dismantle", "vanish",
              "cloak_of_shadows", "evasion", "shadow_dance", "preparation", "shadowstep", "common:pvp_trinket"],
}


def matrix_figure(res: dict, out: Path):
    keys = res["classes"]
    m = res["class_vs_class"]
    fig, ax = plt.subplots(figsize=(4.6, 3.9), dpi=150)
    data = [[m[f"{a}_vs_{b}"] if a != b else 0.5 for b in keys] for a in keys]
    im = ax.imshow(data, cmap="RdYlGn", vmin=0, vmax=1)
    ax.set_xticks(range(len(keys)), keys)
    ax.set_yticks(range(len(keys)), keys)
    ax.set_xlabel("against")
    ax.set_ylabel("class")
    for i, a in enumerate(keys):
        for j, b in enumerate(keys):
            ax.text(j, i, "—" if i == j else f"{data[i][j]:.0%}", ha="center", va="center", fontsize=11,
                    color="black")
    ax.set_title(f"P(row beats column), {res['mode']}, iter {res.get('iter')}", fontsize=9)
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    fig.tight_layout()
    fig.savefig(out / "win_matrix.png")
    plt.close(fig)


def play_figure(play_path: Path, out: Path):
    rows = [json.loads(x) for x in play_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    keys = [k for k in COLORS if any(f"play/{k}/cc_per_min" in r for r in rows)]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2), dpi=150)
    for k in keys:
        pts = [(r["steps"] / 1e9, r[f"play/{k}/cc_per_min"], r[f"play/{k}/enemy_loc_pct"]) for r in rows
               if f"play/{k}/cc_per_min" in r]
        axes[0].plot([p[0] for p in pts], [p[1] for p in pts], color=COLORS[k], label=k, lw=1.6)
        axes[1].plot([p[0] for p in pts], [p[2] for p in pts], color=COLORS[k], label=k, lw=1.6)
    axes[0].set_title("crowd control landed per minute", fontsize=9)
    axes[1].set_title("enemy time under loss of control (%)", fontsize=9)
    for ax in axes:
        ax.set_xlabel("agent decisions (billions)")
        ax.set_facecolor("#20242c")
        ax.grid(alpha=0.2)
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "play_style.png")
    plt.close(fig)


def usage(res: dict) -> dict:
    """usage[cls][opp][ability] = (share of duels used in %, casts per duel), policy vs policy, both sides pooled."""
    keys = res["classes"]
    out = {}
    for c in keys:
        slots = res["slots"][c]
        out[c] = {}
        for o in keys:
            sides = [(res["policy_vs_policy"][f"{c}_vs_{o}"], 0), (res["policy_vs_policy"][f"{o}_vs_{c}"], 1)]
            if c == o:
                sides = [(sides[0][0], 0), (sides[0][0], 1)]
            if any("used_pct" not in v for v, _ in sides):
                return {}
            n = sum(v["n"] for v, _ in sides)
            out[c][o] = {}
            for ab in KEY_ABILITIES.get(c, []):
                if ab not in slots:
                    continue
                si = slots.index(ab)
                used = sum(v["used_pct"][k][si] * v["n"] for v, k in sides) / n
                per = sum(v["casts_per_duel"][k][si] * v["n"] for v, k in sides) / n
                out[c][o][ab] = (used, per)
    return out


def usage_figure(res: dict, u: dict, out: Path):
    keys = res["classes"]
    fig, axes = plt.subplots(1, len(keys), figsize=(4.2 * len(keys), 4.4), dpi=150)
    for ax, c in zip(axes, keys):
        abil = [a for a in KEY_ABILITIES[c] if a in u[c][keys[0]]][::-1]
        h = 0.8 / len(keys)
        for k, o in enumerate(keys):
            ys = [i + (k - (len(keys) - 1) / 2) * h for i in range(len(abil))]
            ax.barh(ys, [u[c][o][a][0] for a in abil], height=h, color=COLORS[o], label=f"vs {o}")
        ax.set_yticks(range(len(abil)), [a.replace("common:", "").replace("_", " ") for a in abil], fontsize=7)
        ax.set_xlim(0, 100)
        ax.set_xlabel("% of duels used", fontsize=8)
        ax.set_title(c, fontsize=10, color=COLORS[c])
        ax.set_facecolor("#20242c")
        ax.grid(alpha=0.2, axis="x")
        ax.tick_params(axis="x", labelsize=7)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=len(keys), fontsize=8, frameon=False)
    fig.suptitle(f"crowd control and cooldowns, policy vs policy ({res['mode']}, iter {res.get('iter')})", fontsize=9)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(out / "cooldowns.png")
    plt.close(fig)


def usage_table(res: dict, u: dict) -> str:
    keys = res["classes"]
    lines = []
    for c in keys:
        lines += [f"**{c}** (share of duels used, casts per duel)", "",
                  "| ability | " + " | ".join(f"vs {o}" for o in keys) + " |", "|---|" + "---|" * len(keys)]
        for a in u[c][keys[0]]:
            lines.append(f"| {a.replace('common:', '').replace('_', ' ')} | "
                         + " | ".join(f"{u[c][o][a][0]:.0f}% ({u[c][o][a][1]:.2f})" for o in keys) + " |")
        lines.append("")
    return "\n".join(lines)


def ladder_figure(paths: list[Path], out: Path, name: str):
    """Score of a checkpoint against each older milestone (tools/ladder.py); 0.5 = as strong as that milestone."""
    fig, ax = plt.subplots(figsize=(6.4, 3.2), dpi=150)
    for path in paths:
        lad = json.loads(path.read_text(encoding="utf-8"))
        pts = sorted((v["iter"], v["score"]) for v in lad["results"].values())
        ax.plot([p[0] for p in pts], [p[1] for p in pts], marker="o", lw=1.6, label=lad.get("label", f"iter {lad.get('iter')}"))
    ax.axhline(0.5, color="#888", lw=0.8, ls="--")
    ax.set_ylim(0, 1)
    ax.set_xlabel("opponent: milestone iteration")
    ax.set_ylabel("score (win = 1, timeout = 0.5)")
    ax.set_facecolor("#20242c")
    ax.grid(alpha=0.2)
    ax.legend(fontsize=8)
    ax.set_title("a checkpoint against its own milestones", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / name)
    plt.close(fig)


def matchups_figure(progress: Path, out: Path):
    """Cross-class win rates in self-play over training (progress.csv rollout/win_<a>_vs_<b>), smoothed."""
    import csv
    with open(progress, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    cols = [c for c in rows[0] if c.startswith("rollout/win_") and "_vs_" in c]
    fig, ax = plt.subplots(figsize=(6.4, 3.2), dpi=150)
    for c in cols + ["rollout/timeout_rate"]:
        pts = [(float(r["time/total_timesteps"]) / 1e9, float(r[c])) for r in rows if r.get(c) not in (None, "")]
        if not pts:
            continue
        ys, acc = [], None
        for _, y in pts:   # exponential smoothing
            acc = y if acc is None else 0.97 * acc + 0.03 * y
            ys.append(acc)
        a, b = c.replace("rollout/win_", "").split("_vs_") if "_vs_" in c else ("", "")
        label = f"{a} beats {b}" if a else "timeouts"
        ax.plot([p[0] for p in pts], ys, lw=1.4, label=label, color=COLORS.get(a, "#888"),
                ls="-" if a != "mage" or b != "rogue" else "--")
    ax.axhline(0.5, color="#888", lw=0.6, ls=":")
    ax.set_ylim(0, 1)
    ax.set_xlabel("agent decisions (billions)")
    ax.set_title("cross-class win rate in self-play (first class wins)", fontsize=9)
    ax.set_facecolor("#20242c")
    ax.grid(alpha=0.2)
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "matchups_over_training.png")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("matrix", help="an eval_matrix result, or - for none")
    ap.add_argument("--play")
    ap.add_argument("--out", default="docs/img")
    ap.add_argument("--ladder", nargs="*", default=[], help="tools/ladder.py results to plot in one figure")
    ap.add_argument("--ladder-name", default="ladder.png")
    ap.add_argument("--progress", help="a duel run's progress.csv: cross-class win rates over training")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.ladder:
        ladder_figure([Path(x) for x in a.ladder], out, a.ladder_name)
    if a.progress:
        matchups_figure(Path(a.progress), out)
    if a.matrix == "-":
        print("figures in", out)
        return
    res = json.loads(Path(a.matrix).read_text(encoding="utf-8"))
    matrix_figure(res, out)
    u = usage(res)
    if u:
        usage_figure(res, u, out)
        table = usage_table(res, u)
        (Path(a.matrix).with_name(Path(a.matrix).stem + "_usage.md")).write_text(table, encoding="utf-8")
        print(table)
    if a.play:
        play_figure(Path(a.play), out)
    print("figures in", out)


if __name__ == "__main__":
    main()
