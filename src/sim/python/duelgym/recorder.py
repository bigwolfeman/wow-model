"""Duel replay recorder: one JSONL file per duel (header, one line per tick, trailer).

Format "duel-replay/1":
  {"type":"header", ...rules/units/spell+aura names/enums...}
  {"t":tick, "u":[[x,y,facing,hp,power,cast_spell,cast_rem_ms,cast_total_ms,state,gcd_ms,speed_mult,
                   move_dir,face_mode,queued_spell,oob_ms,combo,stance,visible,next_swing,locks] x2],
             (combo..locks since ABI 5: visible = seen by the other unit, locks = [ms per school] or 0)
             "o":[[x,y,active,timer_ms] x2]  (Shadow Sight orbs; only when the ruleset has them),
             "a":[[[aura_def,caster,remaining_ms,duration_ms,count],...] x2],
             "cd":[[slot cooldown ms...] x2], "p":[[spell,src,dst,land_ms,total_ms],...],
             "e":[[type,src,dst,spell,aura,amount,outcome,flags,extra],...],
             "w":[[wand_spell,wand_target,next_shot_ms] x2]  (ABI 18; only while a unit's wand Shoot runs)}
  {"type":"end", "winner":..., "end_reason":..., "breakdown":{...}}

A tick line is written for every engine tick (cfg.tick_ms, 50 ms by default), so the viewer can
scrub exactly. Header spells, auras and units carry an optional "icon" (Blizzard icon file name, e.g.
"spell_frost_frostbolt02"); older replays have none and the viewer falls back to text.

Arena replays (header "mode": "arena") have 4 or 6 units; each unit row adds [team, target] (target = env slot,
since ABI 9 possibly itself or an ally) and, since ABI 9, [victim] (the enemy its auto attack and pets go for).
ABI 9 header fields, all additive: "team_size", "teams" (env slots per team), "target_slots" (per unit, the env slot
in each of its 6 target slots: enemies 0-2, itself, allies 0-1, -1 = none), "healing" (the arena's healing rules:
the 3.3.5a healing-done % and the growing dampening config). Frames of an arena with the growing dampening on add
"dp": the dampening % at that tick.
Header fields since ABI 18: "stances" (display name per stance index, unit row field 16), "globals" (the server timing
globals the duel ran under: ruleset.TRAINER_GLOBALS); spells carry "auto_repeat" (wand Shoot), auras that share a
visible name within a class carry "tag" ("snare", "DoT"), procs that cast a spell carry "spell".
"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Callable

import numpy as np

from . import core
from .ruleset import TRAINER_GLOBALS, Manifest

POWER_NAMES = {0: "mana", 1: "rage", 3: "energy", 15: "none"}
CLASS_COLORS = {"mage": "#69ccf0", "warrior": "#c79c6e", "rogue": "#fff569"}
END_REASONS = {0: "running", 1: "kill", 2: "fled", 3: "timeout", 4: "double KO"}


def _r(x, n=2):
    return round(float(x), n)


def _frame(snap: core.Snapshot, events: list, n_slots: tuple, orbs: bool = False, damp: bool = False) -> dict:
    units, auras, cds = [], [], []
    for k in range(len(n_slots)):
        u = snap.u[k]
        locks = [int(x) for x in u.lock_ms]
        row = [_r(u.x), _r(u.y), _r(u.facing, 3), _r(u.hp, 0), _r(u.power, 1), u.cast_spell,
               u.cast_remaining_ms, u.cast_total_ms, u.state, u.gcd_ms, _r(u.speed_mult, 3),
               u.move_dir, u.face_mode, snap.queued[k], snap.oob_ms[k], int(u.combo), int(u.stance),
               int(u.visible), int(u.next_swing), locks if any(locks) else 0]
        if len(n_slots) > 2:
            row += [int(u.team), int(u.target), int(u.victim)]   # arena: team, current target, melee victim
        units.append(row)
        al = []
        for j in range(u.n_auras):
            a = u.auras[j]
            count = a.charges if a.charges > 0 else a.stacks
            al.append([int(a.def_), int(a.caster), int(a.remaining_ms), int(a.duration_ms), int(count)])
        auras.append(al)
        cds.append([int(u.cd_ms[j]) for j in range(n_slots[k])])
    proj = [[int(p.spell), int(p.src), int(p.dst), int(p.land_ms), int(p.total_ms)]
            for p in snap.proj[:snap.n_proj]]
    evs = [[int(e.type), int(e.src), int(e.dst), int(e.spell), int(e.aura), int(e.amount), int(e.outcome),
            int(e.flags), int(e.extra)] for e in events]
    fr = {"t": int(snap.tick), "u": units, "a": auras, "cd": cds, "p": proj, "e": evs}
    wand = [[int(snap.u[k].wand_spell), int(snap.u[k].wand_target), int(snap.u[k].wand_ms)] for k in range(len(n_slots))]
    if any(w[0] >= 0 for w in wand):   # ABI 18: a running wand (auto-repeat Shoot) per unit
        fr["w"] = wand
    if orbs:
        fr["o"] = [[_r(o.x), _r(o.y), int(o.active), int(o.timer_ms)] for o in snap.orbs]
    if damp:
        fr["dp"] = _r(snap.dampening, 1)
    return fr


def breakdown(frames: list[dict], enums: dict, man: Manifest) -> dict:
    """Damage per source unit and spell/aura name, plus hit/crit/miss counts."""
    ev_damage = enums["EV_DAMAGE"]
    out = {}
    for f in frames:
        for e in f["e"]:
            if e[0] != ev_damage:
                continue
            typ, src, dst, spell, aura, amount, outcome, flags, _ = e
            if flags & 1 and 0 <= aura < len(man.auras):
                name = man.auras[aura]["name"]
            elif 0 <= spell < len(man.spells):
                name = man.spells[spell]["name"]
            else:
                name = "Melee"
            d = out.setdefault(str(src), {}).setdefault(name, {"damage": 0, "hits": 0, "crits": 0, "misses": 0})
            d["damage"] += amount
            if outcome == enums["OUT_CRIT"]:
                d["crits"] += 1
            elif outcome == enums["OUT_HIT"]:
                d["hits"] += 1
            else:
                d["misses"] += 1
    return out


def record_duel(R: core.Ruleset, man: Manifest, classes: tuple[str, str], bots: tuple[str, str] | None = None,
                seed: int = 1, policy: Callable | None = None, path: str | Path | None = None,
                ruleset_name: str = "wotlk335", **cfg_overrides) -> dict:
    """Record one duel tick by tick. `bots` are BOT_* names ("mage", "warrior", "idle", "random", "none");
    `policy(obs[2,D], masks[2,M]) -> actions[2,3]` drives slots whose bot is "none"."""
    E = core.enums()
    ci = (man.class_index(classes[0]), man.class_index(classes[1]))
    bots = bots or (man.classes[ci[0]]["class"], man.classes[ci[1]]["class"])
    bot_ids = [E["BOT_" + b.upper()] for b in bots]
    sim = core.DuelCore(R, num_envs=1, record_events=1, **cfg_overrides)
    try:
        sim.set_matchups(np.array([ci], np.int32))
        sim.set_bots(np.array([bot_ids], np.int32))
        sim.env_reset(0, seed)
        cfg = core.config_to_dict(sim.cfg)
        fs = sim.cfg.frame_skip
        n_slots = (len(man.classes[ci[0]]["slots"]), len(man.classes[ci[1]]["slots"]))
        snap0 = sim.env_snapshot(0)
        orbs = int(R.g.orb_aura) >= 0 and sim.cfg.orb_spawn_ms >= 0
        frames = [_frame(snap0, sim.env_events(0), n_slots, orbs)]
        tick = 0
        while True:
            decide = tick % fs == 0
            actions = None
            if decide and policy is not None:
                obs, masks = sim.env_obs(0)
                actions = np.asarray(policy(obs, masks), np.int32).reshape(2, 3)
            sim.env_tick(0, actions, decide)
            tick += 1
            snap = sim.env_snapshot(0)
            frames.append(_frame(snap, sim.env_events(0), n_slots, orbs))
            if snap.done:
                break
        units = []
        for k in range(2):
            u = snap0.u[k]
            mc = man.classes[ci[k]]
            units.append({"name": f"{mc['name']} ({'AB'[k]})", "class_key": mc["key"], "class": mc["class"],
                          "icon": mc.get("icon", ""), "slots": [_slot_index(man, mc, key) for key in mc["slots"]],
                          "max_hp": _r(u.max_hp, 0), "max_power": _r(u.max_power, 0),
                          "power": POWER_NAMES.get(int(R.classes[ci[k]].power_type), "none"),
                          "color": CLASS_COLORS.get(mc["class"], "#cccccc"), "bot": bots[k],
                          "race": mc.get("race", ""), "stats": mc["stats"]})
        header = {
            "type": "header", "format": "duel-replay/1", "ruleset": ruleset_name,
            "created": _dt.datetime.now().isoformat(timespec="seconds"), "seed": seed, "config": cfg,
            "arena": {"shape": "square" if cfg["arena_shape"] == 1 else "circle", "radius": cfg["arena_radius"]},
            "flag": {"x": _r(snap0.flag_x), "y": _r(snap0.flag_y), "out": cfg["flag_out_radius"],
                     "in": cfg["flag_in_radius"], "timeout_ms": cfg["flag_timeout_ms"]},
            "units": units,
            "spells": [{**s, "school": int(R.spells[i].school), "cast_ms": int(R.spells[i].cast_ms),
                        "cooldown_ms": int(R.spells[i].cooldown_ms), "range": [R.spells[i].range_min,
                                                                               R.spells[i].range_max]}
                       for i, s in enumerate(man.spells)],
            "auras": [{**a, "duration_ms": int(R.auras[i].duration_ms),
                       "debuff": bool(R.auras[i].flags & E["AF_DEBUFF"])} for i, a in enumerate(man.auras)],
            "procs": [dict(x) for x in man.procs],   # key, class; "spell" = the spell a TRIGGER_SPELL proc casts
            "stances": list(man.stances),   # display name per stance index (unit row field 16)
            "globals": {k: _r(getattr(R.g, k), 3) for k in TRAINER_GLOBALS},   # the server timing it ran under
            "enums": {k: v for k, v in E.items() if k.split("_")[0] in ("EV", "OUT", "FAIL", "US", "MV", "FC")},
            "melee_range": R.g.melee_range,
            "orbs": {"radius": _r(R.g.orb_radius), "aura": int(R.g.orb_aura)} if orbs else None,
        }
        bd = breakdown(frames, E, man)
        last = frames[-1]["u"]
        trailer = {"type": "end", "winner": int(snap.winner), "end_reason": END_REASONS.get(int(snap.end_reason)),
                   "ticks": int(snap.tick), "seconds": snap.tick * sim.cfg.tick_ms / 1000.0,
                   "hp_end": [last[0][3], last[1][3]],
                   "dmg_done": [_r(snap.u[0].dmg_done, 0), _r(snap.u[1].dmg_done, 0)], "breakdown": bd}
    finally:
        sim.close()
    rec = {"header": header, "frames": frames, "trailer": trailer}
    if path is not None:
        write_replay(rec, path)
    return rec


def record_arena(R: core.Ruleset, man: Manifest, comp, bots=None, seed: int = 1,
                 policy: Callable | None = None, path: str | Path | None = None, ruleset_name: str = "wotlk335",
                 sim_kw: dict | None = None) -> dict:
    """Record one arena match (MODE_ARENA, 2v2 or 3v3: len(comp) = 4 or 6) tick by tick. `comp` = class indices
    per slot (team 0 first), `bots` = BOT_* ids per slot (0 = driven by `policy(obs[U, D], masks[U, 6, M]) ->
    [U, 4]`; None = all policy). sim_kw: the arena layout and rules (train_arena.sim_kw_of)."""
    E = core.enums()
    U = len(comp)
    ts = U // 2
    if U not in (4, 6):
        raise ValueError("an arena comp has 4 or 6 classes")
    bots = list(bots) if bots is not None else [0] * U
    kw = dict(arena_radius=40.0, arena_start_dist=66.0, countdown_ms=5000)
    kw.update(sim_kw or {})
    kw["team_size"] = ts
    sim = core.DuelCore(R, num_envs=1, record_events=1, mode=E["MODE_ARENA"], flag_out_radius=0.0, **kw)
    try:
        sim.set_matchups(np.array([list(comp)], np.int32))
        sim.set_bots(np.array([bots], np.int32))
        sim.env_reset(0, seed)
        cfg = core.config_to_dict(sim.cfg)
        fs = sim.cfg.frame_skip
        n_slots = tuple(len(man.classes[c]["slots"]) for c in comp)
        snap0 = sim.env_snapshot(0)
        orbs = int(R.g.orb_aura) >= 0 and sim.cfg.orb_spawn_ms >= 0
        damp = bool(sim.cfg.dampening)
        frames = [_frame(snap0, sim.env_events(0), n_slots, orbs, damp)]
        tick = 0
        while True:
            decide = tick % fs == 0
            actions = None
            if decide and policy is not None:
                obs, masks = sim.env_obs(0)
                actions = np.asarray(policy(obs, masks), np.int32).reshape(U, 4)
            sim.env_tick(0, actions, decide)
            tick += 1
            snap = sim.env_snapshot(0)
            frames.append(_frame(snap, sim.env_events(0), n_slots, orbs, damp))
            if snap.done:
                break
        bot_names = {v: k[4:].lower() for k, v in E.items() if k.startswith("BOT_")}
        units = []
        for k, c in enumerate(comp):
            u = snap0.u[k]
            mc = man.classes[c]
            units.append({"name": f"{mc['name']} ({'AB'[k // ts]}{k % ts + 1})", "class_key": mc["key"],
                          "class": mc["class"],
                          "icon": mc.get("icon", ""), "slots": [_slot_index(man, mc, key) for key in mc["slots"]],
                          "max_hp": _r(u.max_hp, 0), "max_power": _r(u.max_power, 0),
                          "power": POWER_NAMES.get(int(R.classes[c].power_type), "none"),
                          "color": CLASS_COLORS.get(mc["class"], "#cccccc"), "team": k // ts,
                          "bot": bot_names.get(int(bots[k]), "none"), "race": mc.get("race", ""), "stats": mc["stats"]})
        header = {
            "type": "header", "format": "duel-replay/1", "mode": "arena", "ruleset": ruleset_name,
            "created": _dt.datetime.now().isoformat(timespec="seconds"), "seed": seed, "config": cfg,
            "arena": {"shape": "square" if cfg["arena_shape"] == 1 else "circle", "radius": cfg["arena_radius"]},
            "flag": None, "team_size": ts, "teams": [list(range(ts)), list(range(ts, U))], "units": units,
            "target_slots": [[int(x) for x in snap0.u[k].tslot] for k in range(U)],
            "healing": {"arena_heal_done_pct": _r(cfg["arena_heal_done_pct"], 2),
                        "dampening": {"on": bool(cfg["dampening"]), "start_pct": _r(cfg["damp_start_pct"], 2),
                                      "rate_pct": _r(cfg["damp_rate_pct"], 2), "step_s": _r(cfg["damp_step_s"], 2),
                                      "max_pct": _r(cfg["damp_max_pct"], 2),
                                      "delay_s": _r(cfg["damp_delay_s"], 2),                 # ABI 12
                                      "start_healer_pct": _r(cfg["damp_start_healer_pct"], 2)},
                        "healer_heal_done_pct": _r(cfg["healer_heal_done_pct"], 2)},              # ABI 15
            "first_death": bool(cfg["arena_first_death"]),                           # ABI 13
            "pillars": [[_r(snap0.pillars[k][0]), _r(snap0.pillars[k][1]), _r(snap0.pillars[k][2])]
                        for k in range(int(snap0.n_pillars))],
            "spells": [{**s, "school": int(R.spells[i].school), "cast_ms": int(R.spells[i].cast_ms),
                        "cooldown_ms": int(R.spells[i].cooldown_ms), "range": [R.spells[i].range_min,
                                                                               R.spells[i].range_max]}
                       for i, s in enumerate(man.spells)],
            "auras": [{**a, "duration_ms": int(R.auras[i].duration_ms),
                       "debuff": bool(R.auras[i].flags & E["AF_DEBUFF"])} for i, a in enumerate(man.auras)],
            "procs": [dict(x) for x in man.procs],   # key, class; "spell" = the spell a TRIGGER_SPELL proc casts
            "stances": list(man.stances),   # display name per stance index (unit row field 16)
            "globals": {k: _r(getattr(R.g, k), 3) for k in TRAINER_GLOBALS},   # the server timing it ran under
            "enums": {k: v for k, v in E.items() if k.split("_")[0] in ("EV", "OUT", "FAIL", "US", "MV", "FC")},
            "melee_range": R.g.melee_range,
            "orbs": {"radius": _r(R.g.orb_radius), "aura": int(R.g.orb_aura)} if orbs else None,
        }
        bd = breakdown(frames, E, man)
        last = frames[-1]["u"]
        trailer = {"type": "end", "winner": int(snap.winner), "end_reason": END_REASONS.get(int(snap.end_reason)),
                   "ticks": int(snap.tick), "seconds": snap.tick * sim.cfg.tick_ms / 1000.0,
                   "hp_end": [x[3] for x in last], "dmg_done": [_r(snap.u[k].dmg_done, 0) for k in range(U)],
                   "dampening_end": _r(snap.dampening, 1), "breakdown": bd}
    finally:
        sim.close()
    rec = {"header": header, "frames": frames, "trailer": trailer}
    if path is not None:
        write_replay(rec, path)
    return rec


def _slot_index(man: Manifest, mc: dict, key: str) -> int:
    ck, _, k = key.rpartition(":")
    ck = ck or mc["key"]
    for i, s in enumerate(man.spells):
        if s["key"] == k and s["class"] == ck:
            return i
    raise KeyError(key)


def write_replay(rec: dict, path: str | Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(rec["header"], separators=(",", ":")) + "\n")
        for fr in rec["frames"]:
            f.write(json.dumps(fr, separators=(",", ":")) + "\n")
        f.write(json.dumps(rec["trailer"], separators=(",", ":")) + "\n")


def read_replay(path: str | Path) -> dict:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    trailer = json.loads(lines[-1])
    frames = [json.loads(x) for x in lines[1:-1]]
    return {"header": header, "frames": frames, "trailer": trailer}
