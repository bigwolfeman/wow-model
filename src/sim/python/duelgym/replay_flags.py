""""Something stupid" detectors: cheap per-replay play signals from a "duel-replay/1" JSONL replay (recorder.py).

They are monitoring signals for the review videos and wandb, not pass/fail thresholds. Each one is computed for
the watched units: the policy's units (header unit "bot" == "none"), or every unit when a replay has no policy unit
(a scripted duel). Keys are "<tag>/<flag>" with tag "A"/"B" in a duel and "A1".."B3" in an arena, plus match keys
without a tag.

Time base: one replay frame per engine tick (header config tick_ms). A unit's "live ticks" are the ticks after the
countdown (config countdown_ms) while it is alive. "In control" = not stunned, feared, incapacitated (US_CONFUSED) or
charging. "Rooted" = US_ROOTED or US_FROZEN.

    idle_frac              live in-control ticks with no movement, no cast or channel, no running wand, no GCD and no
                           cast/queue event of its own, over live in-control ticks
    still_under_cast_frac  ticks an enemy casts at the unit while it stands still, over the ticks an enemy casts at it
                           (only in-control, unrooted ticks: those where moving was possible)
    reversals_per_s        movement direction reversals (consecutive decision-step displacements more than 120 deg
                           apart, both longer than 0.05 yd) per live second: jitter
    cast/<spell key>       successful casts of each kit ability; unused_abilities, unused_frac: kit slots never cast
    ability_entropy        Shannon entropy (bits) of the cast distribution over the kit; ability_entropy_norm divides
                           by log2(kit size) (0 = one ability only, 1 = uniform)
    fails_per_min          failed casts per live minute; fail_<reason>_per_min for range, los, facing, power, other
    out_of_range_frac      live ticks with every living enemy beyond the unit's longest kit range (melee range for a
                           kit without ranged abilities)
    mean_enemy_dist        mean distance (yd) to the nearest living enemy over live ticks
    enemy_loc_frac         share of live ticks the enemies spend under loss of control (PlayStats' enemy_loc_pct / 100)
    interrupts_per_min     EV_INTERRUPT events by the unit per live minute (as PlayStats)
    won                    1 when the unit's side won, else 0
    priests: heal_done, overheal_frac (heal above the missing health, replayed event by event inside each tick) and
             mana_left_at_death (power / max power on the tick it died; only when it died)
    match:   seconds, timeout (1 when the match ended at the time limit)

Anomaly ranking (AnomalyRanker) picks the replay to put on video when nothing else would: see its docstring.
Agent Note: .agents/notes/implemented/process/2026-12-20-match-review-videos.md
"""
from __future__ import annotations

import io
import json
import math
import tarfile
from collections import deque
from pathlib import Path

# unit frame fields (recorder.py)
X, Y, HP, POW, CAST, ST, GCD, MV = 0, 1, 3, 4, 5, 8, 9, 11
FAIL_GROUPS = {"RANGE": "range", "LOS": "los", "FACING": "facing", "POWER": "power"}
MOVE_EPS = 0.01        # yd per tick: below this the unit stood still
STEP_EPS = 0.05        # yd per decision step: shorter steps carry no direction
REVERSAL_COS = -0.5    # cos(120 deg)


def parse_replay(text: str) -> dict:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 3:
        raise ValueError(f"a replay needs a header, frames and a trailer; got {len(lines)} lines")
    return {"header": json.loads(lines[0]), "frames": [json.loads(ln) for ln in lines[1:-1]],
            "trailer": json.loads(lines[-1])}


def read_replay_text(path: str | Path, member: str | None = None) -> str:
    """A replay's JSONL text from a .jsonl file, or from a member of a review archive (.tar.xz)."""
    path = Path(path)
    if member is None:
        return path.read_text(encoding="utf-8")
    with tarfile.open(path, "r:*") as tf:
        f = tf.extractfile(member)
        if f is None:
            raise FileNotFoundError(f"{member} not in {path}")
        return io.TextIOWrapper(f, encoding="utf-8").read()


def unit_tags(h: dict) -> list[str]:
    n = len(h["units"])
    teams = team_of(h)
    if n == 2 and h.get("mode") != "arena":
        return ["AB"[t] for t in teams]
    seen = [0, 0]
    tags = []
    for t in teams:
        seen[t] += 1
        tags.append(f"{'AB'[t]}{seen[t]}")
    return tags


def team_of(h: dict) -> list[int]:
    n = len(h["units"])
    arena = h.get("mode") == "arena" or n > 2
    out = []
    for k, u in enumerate(h["units"]):
        if u.get("team") in (0, 1):
            out.append(int(u["team"]))
            continue
        t = next((i for i, m in enumerate(h.get("teams") or []) if isinstance(m, list) and k in m), -1)
        out.append(t if t >= 0 else (0 if k < n / 2 else 1) if arena else k)
    return out


def matchup_key(h: dict) -> str:
    """"warrior-policy_vs_mage-bot" (a duel), "warrior-mage-policy_vs_mage-priest-bot" (an arena)."""
    teams = team_of(h)
    side = []
    for t in (0, 1):
        us = [u for u, tt in zip(h["units"], teams) if tt == t]
        ctrl = "policy" if all(u.get("bot") == "none" for u in us) else "bot" if all(u.get("bot") != "none" for u in us) else "mixed"
        side.append("-".join(u["class_key"] for u in us) + "-" + ctrl)
    return "_vs_".join(side)


def watched_units(h: dict) -> list[int]:
    agents = [k for k, u in enumerate(h["units"]) if u.get("bot") == "none"]
    return agents or list(range(len(h["units"])))


def _entropy_bits(counts: list[int]) -> float:
    tot = sum(counts)
    if tot <= 0:
        return 0.0
    return -sum(c / tot * math.log2(c / tot) for c in counts if c > 0)


def replay_flags(rec: dict) -> dict[str, float]:
    """All flags of one replay (see the module docstring)."""
    h, frames, tr = rec["header"], rec["frames"], rec["trailer"]
    E = h["enums"]
    cfg = h["config"]
    tick_ms = float(cfg["tick_ms"])
    fs = max(1, int(cfg.get("frame_skip", 1)))
    countdown_ticks = int(math.ceil(float(cfg.get("countdown_ms", 0)) / tick_ms))
    n = len(h["units"])
    teams = team_of(h)
    tags = unit_tags(h)
    watch = watched_units(h)
    spells = h["spells"]
    melee = float(h.get("melee_range", 5.0))
    DEAD = E["US_DEAD"]
    LOC = E["US_STUNNED"] | E["US_FEARED"] | E["US_CONFUSED"] | E["US_CHARGING"]
    ROOT = E["US_ROOTED"] | E["US_FROZEN"]
    ev_cs, ev_ok, ev_fail, ev_q = E["EV_CAST_START"], E["EV_CAST_SUCCESS"], E["EV_CAST_FAIL"], E["EV_QUEUE"]
    ev_dmg, ev_heal, ev_int = E["EV_DAMAGE"], E["EV_HEAL"], E["EV_INTERRUPT"]
    # ABI 18: a wand (auto-repeat Shoot) is a running state. Its start counts as one cast of it, its shots are no
    # casts, and its end (EV_CAST_INTERRUPT when another cast starts or the unit moves) is no interrupt or failure.
    auto_rep = {i for i, s in enumerate(spells) if s.get("auto_repeat")}
    hit_out = {E["OUT_HIT"], E["OUT_CRIT"]}
    fail_name = {v: k[5:] for k, v in E.items() if k.startswith("FAIL_")}
    max_hp = [float(u["max_hp"]) for u in h["units"]]
    max_pow = [float(u["max_power"]) for u in h["units"]]

    reach = []
    for u in h["units"]:
        rs = [float(spells[s]["range"][1]) for s in u["slots"] if s < len(spells) and spells[s].get("range")]
        reach.append(max([melee] + rs))
    # whom each unit's cast in progress aims at (EV_CAST_START's target); a duel without the event: the other unit
    aim = [(1 - k) if n == 2 else -1 for k in range(n)]

    W = {k: dict(live=0, ctrl=0, idle=0, under=0, still_under=0, oor=0, dist=0.0, dist_n=0, rev=0, fails=0,
                 fail_g={g: 0 for g in list(FAIL_GROUPS.values()) + ["other"]}, ints=0, casts={}, heal=0.0, over=0.0,
                 enemy_loc=0, enemy_n=0, died_pow=None, step_prev=None, last_dir=None) for k in watch}

    prev = frames[0]
    hp_now = [float(x[HP]) for x in prev["u"]]
    for i in range(1, len(frames)):
        f = frames[i]
        U = f["u"]
        pu = prev["u"]
        started = f["t"] >= countdown_ticks
        acted = [False] * n
        # events in log order: own cast/queue activity, failures, interrupts, and the health replay for overheal
        hp_now = [float(x[HP]) for x in pu]
        for e in f["e"]:
            typ, src, dst = e[0], e[1], e[2]
            if typ == ev_cs and 0 <= src < n:
                aim[src] = dst
            if typ in (ev_cs, ev_ok, ev_q) and 0 <= src < n:
                acted[src] = True
            if src in W:
                w = W[src]
                if (typ == ev_ok and e[3] >= 0 and e[3] not in auto_rep) or (typ == ev_cs and e[3] in auto_rep):
                    w["casts"][e[3]] = w["casts"].get(e[3], 0) + 1
                elif typ == ev_fail and started:
                    w["fails"] += 1
                    w["fail_g"][FAIL_GROUPS.get(fail_name.get(e[8], ""), "other")] += 1
                elif typ == ev_int:
                    w["ints"] += 1
            if typ == ev_dmg and 0 <= dst < n and e[6] in hit_out:
                hp_now[dst] = max(0.0, hp_now[dst] - e[5])
            elif typ == ev_heal and 0 <= dst < n:
                eff = min(float(e[5]), max(0.0, max_hp[dst] - hp_now[dst]))
                hp_now[dst] += eff
                if src in W:
                    W[src]["heal"] += e[5]
                    W[src]["over"] += e[5] - eff
        for k in watch:
            w = W[k]
            u, p = U[k], pu[k]
            st = u[ST]
            if st & DEAD:
                if not (p[ST] & DEAD) and w["died_pow"] is None and max_pow[k] > 0:
                    w["died_pow"] = float(u[POW]) / max_pow[k]
                continue
            if not started:
                continue
            w["live"] += 1
            moved = math.hypot(u[X] - p[X], u[Y] - p[Y]) > MOVE_EPS
            in_ctrl = not (st & LOC)
            enemies = [j for j in range(n) if teams[j] != teams[k] and not (U[j][ST] & DEAD)]
            if in_ctrl:
                w["ctrl"] += 1
                wand = "w" in f and f["w"][k][0] >= 0   # a running wand shoots: not idle
                busy = u[CAST] >= 0 or u[GCD] > 0 or acted[k] or wand
                if not moved and not busy:
                    w["idle"] += 1
                if not (st & ROOT) and any(U[j][CAST] >= 0 and aim[j] == k for j in enemies):
                    w["under"] += 1
                    w["still_under"] += 0 if moved else 1
            if enemies:
                d = min(math.hypot(U[j][X] - u[X], U[j][Y] - u[Y]) for j in enemies)
                w["dist"] += d
                w["dist_n"] += 1
                w["oor"] += d > reach[k]
                w["enemy_loc"] += sum(1 for j in enemies if U[j][ST] & LOC)
                w["enemy_n"] += len(enemies)
            # direction reversals, one displacement per decision step (in control only: a fear moves the unit)
            if f["t"] % fs == 0:
                if w["step_prev"] is not None and in_ctrl:
                    dx, dy = u[X] - w["step_prev"][0], u[Y] - w["step_prev"][1]
                    ln = math.hypot(dx, dy)
                    if ln > STEP_EPS:
                        d = (dx / ln, dy / ln)
                        if w["last_dir"] is not None and d[0] * w["last_dir"][0] + d[1] * w["last_dir"][1] < REVERSAL_COS:
                            w["rev"] += 1
                        w["last_dir"] = d
                w["step_prev"] = (u[X], u[Y])
        prev = f

    out: dict[str, float] = {"seconds": float(tr.get("seconds", (len(frames) - 1) * tick_ms / 1000.0)),
                             "timeout": 1.0 if tr.get("end_reason") == "timeout" else 0.0}
    winner = tr.get("winner", -1)
    for k in watch:
        w = W[k]
        tag = tags[k]
        unit = h["units"][k]
        live_s = max(w["live"] * tick_ms / 1000.0, 1e-9)
        live_min = live_s / 60.0
        kit = list(unit["slots"])
        counts = [w["casts"].get(s, 0) for s in kit]
        o = {
            "idle_frac": w["idle"] / w["ctrl"] if w["ctrl"] else 0.0,
            "still_under_cast_frac": w["still_under"] / w["under"] if w["under"] else 0.0,
            "reversals_per_s": w["rev"] / live_s,
            "unused_abilities": float(sum(1 for c in counts if c == 0)),
            "unused_frac": sum(1 for c in counts if c == 0) / len(kit) if kit else 0.0,
            "ability_entropy": _entropy_bits(counts),
            "ability_entropy_norm": _entropy_bits(counts) / math.log2(len(kit)) if len(kit) > 1 else 0.0,
            "fails_per_min": w["fails"] / live_min,
            "out_of_range_frac": w["oor"] / w["dist_n"] if w["dist_n"] else 0.0,
            "mean_enemy_dist": w["dist"] / w["dist_n"] if w["dist_n"] else 0.0,
            "enemy_loc_frac": w["enemy_loc"] / w["enemy_n"] if w["enemy_n"] else 0.0,
            "interrupts_per_min": w["ints"] / live_min,
            "won": 1.0 if winner == teams[k] else 0.0,
        }
        for g, c in w["fail_g"].items():
            o[f"fail_{g}_per_min"] = c / live_min
        for s, c in zip(kit, counts):
            o[f"cast/{spells[s]['key']}"] = float(c)
        if unit.get("class") == "priest":
            o["heal_done"] = w["heal"]
            o["overheal_frac"] = w["over"] / w["heal"] if w["heal"] > 0 else 0.0
            if w["died_pow"] is not None:
                o["mana_left_at_death"] = w["died_pow"]
        out.update({f"{tag}/{key}": float(v) for key, v in o.items()})
    return out


class AnomalyRanker:
    """Which replay is the weird one: each watched unit's flags against the recent history of the same flag.

    For every flag in BAD (the direction that looks stupid: up for idle, standing in casts, jitter, unused abilities,
    failed casts, time out of range, timeouts; down for ability entropy), z is the signed distance to the history mean
    in units of max(history std, FLOOR[flag]). A unit's score is the sum of its positive z (weird in several ways at
    once beats one noisy flag: with n samples a single flag's z cannot pass (n - 1) / sqrt(n)), the match's timeout z
    adds to every unit, and a replay's score is its highest unit's. The reason is that unit's largest z. FLOOR is only
    a scale floor (one "unit of weird" when the history has no spread yet), sized to each flag's natural unit; it is
    not a pass/fail threshold. The history holds the last `window` values of each flag (all matchups); a batch is
    scored against the history from before it, or against itself as well while the history is shorter than
    `min_history`."""

    BAD = {"idle_frac": 1, "still_under_cast_frac": 1, "reversals_per_s": 1, "unused_frac": 1, "fails_per_min": 1,
           "out_of_range_frac": 1, "ability_entropy_norm": -1}
    FLOOR = {"idle_frac": 0.05, "still_under_cast_frac": 0.05, "reversals_per_s": 0.1, "unused_frac": 0.05,
             "fails_per_min": 1.0, "out_of_range_frac": 0.05, "ability_entropy_norm": 0.05, "timeout": 0.25}

    def __init__(self, window: int = 400, min_history: int = 8):
        self.window, self.min_history = window, min_history
        self.hist: dict[str, deque] = {k: deque(maxlen=window) for k in [*self.BAD, "timeout"]}

    @staticmethod
    def _units(flags: dict[str, float]) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for key, v in flags.items():
            tag, _, name = key.rpartition("/")
            if tag and "/" not in tag:
                out.setdefault(tag, {})[name] = v
        return out

    def score_batch(self, batch: list[dict[str, float]]) -> list[tuple[float, str]]:
        """(score, "<tag>/<flag>" that gave it) per replay; then the batch joins the history."""
        samples = {k: list(self.hist[k]) for k in self.hist}
        if min(len(v) for v in samples.values()) < self.min_history:   # too little history: the batch itself
            for fl in batch:
                for _, name, v in self._metrics(fl):
                    samples[name].append(v)
        stats = {}
        for k, xs in samples.items():
            m = sum(xs) / len(xs) if xs else 0.0
            sd = math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs)) if xs else 0.0
            stats[k] = (m, max(sd, self.FLOOR[k]))
        res = []
        for fl in batch:
            per_unit: dict[str, list[tuple[float, str]]] = {}
            for label, name, v in self._metrics(fl):
                m, sd = stats[name]
                z = self.BAD.get(name, 1) * (v - m) / sd
                per_unit.setdefault(label.rpartition("/")[0], []).append((z, label))
            match = per_unit.pop("", [])   # the timeout
            best, why = 0.0, ""
            for zs in per_unit.values():
                zs = zs + match
                score = sum(z for z, _ in zs if z > 0)
                if score > best:
                    best, why = score, max(zs)[1]
            res.append((best, why))
        for fl in batch:
            for _, name, v in self._metrics(fl):
                self.hist[name].append(v)
        return res

    def _metrics(self, fl: dict[str, float]):
        """(label, flag name, value): the units' BAD flags, then the match's timeout"""
        for tag, d in self._units(fl).items():
            for name in self.BAD:
                if name in d:
                    yield f"{tag}/{name}", name, d[name]
        yield "timeout", "timeout", fl.get("timeout", 0.0)
