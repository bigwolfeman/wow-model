"""Validation battery for the compiled ruleset -> docs/validation.md

Each check runs a controlled scenario through the real engine (single env, scripted
inputs) and compares a measured rate or mean against the value the AzerothCore
formulas predict for the *compiled* stat sheets (tolerance: 3 standard errors).

  python tools/validate.py                 # writes docs/validation.md, exits 1 on any failure
  python tools/validate.py --ruleset vanilla1121   # the vanilla duel -> docs/validation_vanilla1121.md

The vanilla battery (ABI 17) checks the white table, Mind Blast and Mortal Strike against the CMaNGOS classic
formulas (cites inline) for the compiled sheets, and reports the scripted matchups at 20 Hz (tick 50, frame skip 1).
"""
from __future__ import annotations

import argparse
import ctypes as C
import math
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import batch, core, ruleset  # noqa: E402

RESULTS: list[dict] = []


def record(name, measured, expected, tol, unit="", note=""):
    ok = abs(measured - expected) <= tol
    RESULTS.append(dict(name=name, measured=measured, expected=expected, tol=tol, ok=ok, unit=unit, note=note))
    print(f"{'OK  ' if ok else 'FAIL'} {name}: measured {measured:.4f} expected {expected:.4f} ± {tol:.4f} {unit} {note}")


def binom_tol(p, n):
    return 3.0 * math.sqrt(max(p * (1 - p), 1e-9) / n) + 1e-4


class Scenario:
    """One env, both units under manual control, huge HP/mana so nothing ends early."""

    def __init__(self, R0, man, a="mage", b="warrior", dist=20.0, seed=1, debug=0, **cfg):
        self.man = man
        self.E = core.enums()
        R = core.Ruleset()
        C.memmove(C.byref(R), C.byref(R0), C.sizeof(R))
        self.ia, self.ib = man.class_index(a), man.class_index(b)
        for i in (self.ia, self.ib):
            R.classes[i].max_hp = 1e9
            if R.classes[i].power_type == 0:
                R.classes[i].max_power = 1e9
                R.classes[i].start_power = 1e9
        self.R = R
        self.sim = core.DuelCore(R, num_envs=1, record_events=1, countdown_ms=0, flag_out_radius=0.0,
                                 max_ticks=2_000_000_000, **cfg)
        self.sim.set_matchups(np.array([[self.ia, self.ib]], np.int32))
        self.sim.set_bots(np.zeros((1, 2), np.int32))
        self.sim.env_reset(0, seed)
        self.sim.env_place(0, 0, 0.0, 0.0, 0.0)
        self.sim.env_place(0, 1, dist, 0.0, math.pi)
        if debug:
            self.sim.env_set_debug(0, debug)
        self.sim.env_events(0)

    def slot(self, unit, key):
        cls = self.man.classes[self.ia if unit == 0 else self.ib]
        return cls["slots"].index(key) + 1

    def run(self, ticks, act0=(0, 0, 1), act1=(0, 0, 1), every=2):
        evs = []
        for t in range(ticks):
            decide = t % every == 0
            a = np.array([*act0, *act1], np.int32) if decide else None
            self.sim.env_tick(0, a, decide)
            evs.extend(self.sim.env_events(0))
        return evs

    def close(self):
        self.sim.close()


def resil_pct(stats):
    return stats["resilience"] / 94.2712


def check_white_table(R, man):
    sc = Scenario(R, man, "warrior", "mage", dist=2.0)
    st_w, st_m = man.classes[sc.ia]["stats"], man.classes[sc.ib]["stats"]
    E = sc.E
    # warrior slot 0 / mage idle; both face each other; the warrior only auto-attacks
    evs = sc.run(200000, act0=(0, 0, 1), act1=(0, 0, 1))
    sc.close()
    white = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == -1 and not (e.flags & 1)]
    n = len(white)
    cnt = {k: sum(1 for e in white if e.outcome == E[k]) for k in ("OUT_MISS", "OUT_DODGE", "OUT_PARRY", "OUT_CRIT", "OUT_HIT")}
    miss = max(0.0, min(60.0, 5.0 + st_m["melee_hit_taken_red"] - st_w["melee_hit"]))
    dodge = max(0.0, st_m["dodge"] - st_w["expertise_pct"] - R.classes[sc.ia].dodge_red_pct)   # + Weapon Mastery
    crit = max(0.0, st_w["melee_crit"] - resil_pct(st_m) - st_m["crit_taken_red"])
    # integer thresholds in hundredths over urand(0,10000) (10001 outcomes)
    tm, td, tc = int(miss * 100), int(dodge * 100), int(crit * 100)
    p = {"OUT_MISS": tm / 10001, "OUT_DODGE": td / 10001, "OUT_PARRY": 0.0, "OUT_CRIT": tc / 10001}
    p["OUT_HIT"] = 1 - sum(p.values())
    for k, pk in p.items():
        record(f"white table warrior->mage {k[4:].lower()}", cnt[k] / n, pk, binom_tol(pk, n), note=f"n={n}")


def check_spell_rates(R, man):
    sc = Scenario(R, man, "mage", "warrior", dist=20.0)
    E = sc.E
    st_m, st_w = man.classes[sc.ia]["stats"], man.classes[sc.ib]["stats"]
    lance = sc.slot(0, "ice_lance")
    evs = sc.run(120000, act0=(lance, 0, 1), act1=(0, 0, 0))
    sp = man.spell_index("ice_lance")
    dmg = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == sp]
    n = len(dmg)
    hit = 9600 + int(st_m["spell_hit"] * 100)
    tmp = 10000 - min(10000, max(100, hit))
    p_miss = max(0, tmp - 1) / 10000
    record("ice lance miss rate", sum(e.outcome == E["OUT_MISS"] for e in dmg) / n, p_miss, binom_tol(p_miss, n), note=f"n={n}")
    landed = [e for e in dmg if e.outcome != E["OUT_MISS"]]
    # Fingers of Frost / Frostbite never trigger from Ice Lance; the warrior is never frozen here.
    # Winter's Chill (+1% spell crit taken per stack) sits at 5 stacks after the first five hits.
    wc = 5.0 if any(a["key"] == "winters_chill" for a in man.auras) else 0.0
    p_crit = max(0.0, st_m["spell_crit"] - resil_pct(st_w) + wc) / 100
    record("ice lance crit rate (not frozen, Winter's Chill x5)", sum(e.outcome == E["OUT_CRIT"] for e in landed) / len(landed),
           p_crit, binom_tol(p_crit, len(landed)))
    # mean non-crit damage: (avg base + floor(coef*SP)) * dmg_mult, then resilience (2x, truncated)
    rep = next(r for r in ruleset.compile_ruleset()[2] if r["spell"] == "Ice Lance")
    base = rep["effects"][0]["base"]
    raw = (base[0] + base[1]) / 2 + math.floor(rep["effects"][0]["coef"] * st_m["spell_power"])
    exp = raw * rep["dmg_mult"] * (1 - min(2 * resil_pct(st_w), 100) / 100)
    hits = np.array([e.amount for e in landed if e.outcome == E["OUT_HIT"]], float)
    record("ice lance mean non-crit damage", hits.mean(), exp, 0.01 * exp + 2, note=f"n={len(hits)}")
    sc.close()


def check_frostbolt_procs(R, man):
    sc = Scenario(R, man, "mage", "warrior", dist=25.0)
    E = sc.E
    fb = sc.slot(0, "frostbolt")
    evs = sc.run(200000, act0=(fb, 0, 1), act1=(0, 0, 0))
    sc.close()
    sp = man.spell_index("frostbolt")
    casts = sum(1 for e in evs if e.type == E["EV_CAST_SUCCESS"] and e.src == 0 and e.spell == sp)
    fof_aura = man.aura_index("fof_buff")
    fb_root = man.aura_index("frostbite_root")
    chill = man.aura_index("frostbolt_chill")
    procs = [e for e in evs if e.type == E["EV_PROC"] and e.src == 0]
    chills = sum(1 for e in evs if e.type in (E["EV_AURA_APPLY"], E["EV_AURA_REFRESH"]) and e.aura == chill)
    fof_cast = sum(1 for e in procs if e.aura == fof_aura and e.spell == sp)
    frostbite = sum(1 for e in procs if e.aura == fb_root)
    record("fingers of frost per frostbolt cast", fof_cast / casts, 0.15, binom_tol(0.15, casts), note=f"casts={casts}")
    record("frostbite per chill application", frostbite / chills, 0.15, binom_tol(0.15, chills), note=f"chills={chills}")


def check_warrior_procs(R, man):
    sc = Scenario(R, man, "warrior", "mage", dist=2.0)
    E = sc.E
    st_w = man.classes[sc.ia]["stats"]
    ham = sc.slot(0, "hamstring")
    evs = sc.run(200000, act0=(ham, 0, 1), act1=(0, 0, 1))
    sc.close()
    landed = sum(1 for e in evs if e.type == E["EV_AURA_APPLY"] or e.type == E["EV_AURA_REFRESH"]
                 if e.aura == man.aura_index("hamstring_snare"))
    roots = sum(1 for e in evs if e.type == E["EV_PROC"] and e.aura == man.aura_index("improved_hamstring_root"))
    record("improved hamstring per landed hamstring", roots / landed, 0.15, binom_tol(0.15, landed), note=f"n={landed}")
    crits = sum(1 for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.outcome == E["OUT_CRIT"] and not (e.flags & 1))
    dw = sum(1 for e in evs if e.type == E["EV_PROC"] and e.aura == man.aura_index("deep_wounds_bleed"))
    record("deep wounds per melee crit", dw / max(crits, 1), 1.0, 1e-9, note=f"crits={crits}")
    _ = st_w


def check_rogue(R, man):
    """Dual-wield white table (+19% miss on both hands), Instant Poison 8.53 PPM on the 1.8 s main hand."""
    sc = Scenario(R, man, "rogue", "warrior", dist=2.0)
    E = sc.E
    st_r, st_w = man.classes[sc.ia]["stats"], man.classes[sc.ib]["stats"]
    evs = sc.run(200000, act0=(0, 0, 1), act1=(0, 0, 1))
    sc.close()
    white = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == -1 and not (e.flags & 1)]
    n = len(white)
    miss = max(0.0, min(60.0, 5.0 + st_r["dw_miss_pct"] - st_r["melee_hit"]))
    dodge = max(0.0, st_w["dodge"] - st_r["expertise_pct"])
    parry = max(0.0, st_w["parry"] - st_r["expertise_pct"])
    crit = max(0.0, st_r["melee_crit"] - resil_pct(st_w))
    tm, td, tp, tc = int(miss * 100), int(dodge * 100), int(parry * 100), int(crit * 100)
    p = {"OUT_MISS": tm / 10001, "OUT_DODGE": td / 10001, "OUT_PARRY": tp / 10001, "OUT_CRIT": tc / 10001}
    for k, pk in p.items():
        got = sum(1 for e in white if e.outcome == E[k]) / n
        record(f"rogue dual-wield white table {k[4:].lower()}", got, pk, binom_tol(pk, n), note=f"n={n}")
    mh_hits = [e for e in white if not (e.flags & 8) and e.outcome in (E["OUT_HIT"], E["OUT_CRIT"])]
    ip = man.spell_index("instant_poison_spell")
    poisons = sum(1 for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == ip)
    p_ip = 8.53 * st_r["weapon_speed"] / 60.0
    record("instant poison per main-hand hit (8.53 PPM, unhasted 1.8 s)", poisons / len(mh_hits), p_ip,
           binom_tol(p_ip, len(mh_hits)), note=f"hits={len(mh_hits)}")


def check_matchups(R, man, envs):
    rows = []
    for a, b, ba, bb in [("mage", "warrior", None, None), ("warrior", "warrior", None, None), ("mage", "mage", None, None),
                         ("mage", "warrior", "mage", "idle"), ("warrior", "mage", "warrior", "idle"),
                         ("mage", "warrior", "random", "random")]:
        r = batch.run_batch(R, man, a, b, ba, bb, n_envs=envs, episodes=2, seed=7, threads=8)
        rows.append(r)
        print(f"  {a}:{r['bot_a']} vs {b}:{r['bot_b']}: A {r['win_a']:.3f} B {r['win_b']:.3f} "
              f"timeout {r['timeout']:.3f} mean {r['duration']['mean']:.1f}s")
    mirror = [r for r in rows if r["a"] == r["b"] and r["bot_a"] == r["bot_b"]]
    for r in mirror:
        record(f"mirror {r['a']} symmetric win rate", r["win_a"], r["win_b"], 3 * math.sqrt(0.25 / r["episodes"]) * 2 + 0.01)
    return rows


def check_determinism(R, man):
    outs = []
    for threads in (1, 8):
        sim = core.DuelCore(R, num_envs=256, num_threads=threads)
        sim.set_bots(np.tile(np.array([core.enums()["BOT_MAGE"], core.enums()["BOT_WARRIOR"]], np.int32), (256, 1)))
        sim.set_matchups(np.tile(np.array([man.class_index("mage"), man.class_index("warrior")], np.int32), (256, 1)))
        sim.reset(123)
        for _ in range(3000):
            sim.step(None)
        outs.append(sim.obs.copy())
        sim.close()
    record("determinism (1 vs 8 threads, max |diff|)", float(np.abs(outs[0] - outs[1]).max()), 0.0, 0.0)


# ---- vanilla 1.12.1 (ABI 17) ----------------------------------------------------------------------------------------
VANILLA_CFG = ruleset.default_timing("vanilla1121")   # 50 ms ticks, a decision each tick


def _chance_u(p):
    """Die chances as the core's uint32 in hundredths (Die<>::set, shared/Util/Util.h: rounded)"""
    return int(round(max(0.0, min(100.0, p)) * 100))


def check_vanilla_white_table(R, man):
    """CMaNGOS one-die white table vs a player (Unit::RollMeleeOutcomeAgainst, Unit.cpp:2745-2795): miss 5 + (300 -
    305) x 0.04 - 3 hit = 1.8 %, dodge 4.9 - 0.2 = 4.7 % (priests cannot parry), no glancing or crushing vs players,
    crit 26.2 % (vs players the max skill for level: no weapon-skill crit, Unit.cpp:3790-3832); urand(1, 10000)."""
    sc = Scenario(R, man, "warrior", "priest", dist=2.0, **VANILLA_CFG)
    E = sc.E
    kw, kp = R.classes[sc.ia], R.classes[sc.ib]
    evs = sc.run(2000000, act0=(0, 0, 1), act1=(0, 0, 1), every=1)
    sc.close()
    white = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == -1 and not (e.flags & 1)]
    n = len(white)
    diff = (kp.defense_skill - kw.weapon_skill) * R.g.skill_factor
    p = {"OUT_MISS": _chance_u(R.g.melee_miss_base + diff - kw.melee_hit) / 10000,
         "OUT_DODGE": _chance_u(kp.dodge + diff) / 10000,
         "OUT_PARRY": (_chance_u(kp.parry + diff) if kp.parry > 0 else 0) / 10000,
         "OUT_CRIT": _chance_u(kw.melee_crit) / 10000}
    for k, pk in p.items():
        got = sum(1 for e in white if e.outcome == E[k]) / n
        record(f"vanilla white table warrior->priest {k[4:].lower()}", got, pk, binom_tol(pk, n), note=f"n={n}")


def _mb_expected(R, man):
    """Mind Blast R9 non-crit: (urand(508, 536) + int(0.429 x (262 + 53))) x 1.1 Darkness x 1.15 Shadowform,
    truncated (Unit::SpellDamageBonusDone); no partials (the warrior has no shadow resistance)"""
    sp = R.spells[man.spell_index("mind_blast")]
    kp = R.classes[man.class_index("priest")]
    ef = sp.effects[0]
    bonus = math.floor(np.float32(ef.coef) * np.float32(kp.spell_power + kp.spell_power_school[5]))
    done = np.float32(sp.dmg_mult) * np.float32(1.15)
    vals = [math.floor(np.float32(b + bonus) * done) for b in range(ef.base_min, ef.base_max + 1)]
    return float(np.mean(vals)), min(vals), max(vals)


def check_vanilla_mind_blast(R, man):
    """MagicSpellHitResult (Unit.cpp:2911-2937): miss 4 - 1 hit = 3 % (Shadow Focus's class mask 0x68B8000 leaves Mind
    Blast 0x2000 out: hit_bonus 0), floor 1 %; one die with the full resists (none: 0 resistance). Procs off (Shadow
    Weaving would stack +15 % shadow taken)."""
    E = core.enums()
    sc = Scenario(R, man, "priest", "warrior", dist=25.0, debug=E["DBG_FORCE_NOPROC"], **VANILLA_CFG)
    mb = sc.slot(0, "mind_blast")
    evs = sc.run(400000, act0=(mb, 0, 1), act1=(0, 0, 1), every=1)
    sc.close()
    sp = man.spell_index("mind_blast")
    dmg = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == sp]
    n = len(dmg)
    kp, spd = R.classes[man.class_index("priest")], R.spells[sp]
    miss = max(R.g.spell_miss_min, R.g.spell_miss_base - kp.spell_hit - kp.spell_hit_school[5] - spd.hit_bonus)
    pm = _chance_u(miss) / 10000
    record("vanilla mind blast resist rate (4 % - 1 % hit, no Shadow Focus)",
           sum(e.outcome == E["OUT_RESIST"] for e in dmg) / n, pm, binom_tol(pm, n), note=f"n={n}")
    hits = np.array([e.amount for e in dmg if e.outcome == E["OUT_HIT"]], float)
    mean, lo, hi = _mb_expected(R, man)
    record("vanilla mind blast mean non-crit", hits.mean(), mean, 3 * (hi - lo) / math.sqrt(12 * len(hits)) + 0.5,
           note=f"n={len(hits)}, range {int(hits.min())}-{int(hits.max())} (want {lo}-{hi})")


def _ms_expected(R, man):
    """Mortal Strike R4 vs the priest without Inner Fire (903 armor), each step truncated like the core: weapon
    urand(floor((153 + AP/14 x 3.3) x 1.03), floor((256 + ...) x 1.03)) + floor(160 x 1.03); x 0.85 Shadowform taken;
    armor x = 0.1 x 903 / 550, reduction x / (1 + x) (Unit::CalcArmorReducedDamage, Unit.cpp:2370-2394)"""
    kw, kp = R.classes[man.class_index("warrior")], R.classes[man.class_index("priest")]
    f32 = np.float32
    bonus = f32(kw.attack_power) / f32(14.0) * f32(kw.normalized_speed)
    lo = math.floor((f32(kw.weapon_min) + bonus) * f32(kw.phys_dmg_mult))
    hi = math.floor((f32(kw.weapon_max) + bonus) * f32(kw.phys_dmg_mult))
    fixed = math.floor(f32(160) * f32(kw.phys_dmg_mult))
    x = f32(0.1) * f32(kp.armor) / f32(R.g.armor_k)
    x = x / (f32(1) + x)
    vals = []
    for w in range(lo, hi + 1):
        d = math.floor(f32(math.floor(f32(w + fixed) * f32(1.0))) * f32(0.85))
        vals.append(math.floor(f32(d) - f32(d) * x))
    return float(np.mean(vals)), min(vals), max(vals)


def check_vanilla_mortal_strike(R, man):
    E = core.enums()
    sc = Scenario(R, man, "warrior", "priest", dist=2.0, debug=E["DBG_FORCE_NOPROC"], **VANILLA_CFG)
    ms = sc.slot(0, "mortal_strike")
    evs = sc.run(400000, act0=(ms, 0, 1), act1=(0, 0, 1), every=1)
    sc.close()
    sp = man.spell_index("mortal_strike")
    # Inner Fire's 20 charges are gone well before 120 s of white hits and strikes; the pre-duel Battle Shout
    # (battle_shout_buff, 3 min) runs out at 180 s and this warrior never recasts it: the sheet attack power after that
    t_if = max(120.0, R.auras[man.aura_index("battle_shout_buff")].duration_ms / 1000.0) / 0.05
    dmg = [e for e in evs if e.type == E["EV_DAMAGE"] and e.src == 0 and e.spell == sp and e.tick > t_if]
    hits = np.array([e.amount for e in dmg if e.outcome == E["OUT_HIT"]], float)
    mean, lo, hi = _ms_expected(R, man)
    record("vanilla mortal strike mean non-crit (no Inner Fire, no Battle Shout)", hits.mean(), mean,
           3 * (hi - lo) / math.sqrt(12 * len(hits)) + 0.5,
           note=f"n={len(hits)}, range {int(hits.min())}-{int(hits.max())} (want {lo}-{hi})")


def check_vanilla_matchups(R, man, envs):
    rows = []
    for a, b, ba, bb in [("warrior", "priest", None, None), ("priest", "priest", None, None),
                         ("warrior", "warrior", None, None), ("warrior", "priest", "random", "random")]:
        r = batch.run_batch(R, man, a, b, ba, bb, n_envs=envs, episodes=2, seed=7, threads=8, **VANILLA_CFG)
        rows.append(r)
        print(f"  {a}:{r['bot_a']} vs {b}:{r['bot_b']}: A {r['win_a']:.3f} B {r['win_b']:.3f} "
              f"timeout {r['timeout']:.3f} mean {r['duration']['mean']:.1f}s dps {r['dps_a']:.0f}/{r['dps_b']:.0f}")
    for r in rows:
        if r["a"] == r["b"] and r["bot_a"] == r["bot_b"]:
            record(f"vanilla mirror {r['a']} symmetric win rate", r["win_a"], r["win_b"],
                   3 * math.sqrt(0.25 / r["episodes"]) * 2 + 0.01)
    # bot strength must not follow the policy's decision rate (bot_period_ms): the same duel at 10 Hz
    r10 = batch.run_batch(R, man, "warrior", "priest", None, None, n_envs=envs, episodes=2, seed=7, threads=8,
                          tick_ms=50, frame_skip=2)
    record("vanilla bots: warrior win rate at 10 Hz minus 20 Hz", r10["win_a"] - rows[0]["win_a"], 0.0, 1e-9)
    return rows


def write_report(path, matchups, elapsed, compiled,
                 referee="the AzerothCore formulas (docs/research/mechanics_*.md)", title="Validation report"):
    R, man, rep = compiled
    ok = sum(r["ok"] for r in RESULTS)
    lines = [
        f"# {title}", "",
        f"Generated by `tools/validate.py` on {time.strftime('%Y-%m-%d %H:%M')} ({elapsed:.0f} s). "
        f"**{ok}/{len(RESULTS)} checks passed.**", "",
        "Each check runs the real engine on a controlled scenario and compares the measured value with the "
        f"value predicted by {referee} for the compiled stat "
        "sheets. Tolerance = 3 standard errors for rates.", "",
        "| check | measured | expected | tolerance | result | note |", "|---|---|---|---|---|---|",
    ]
    for r in RESULTS:
        lines.append(f"| {r['name']} | {r['measured']:.4f} | {r['expected']:.4f} | ±{r['tol']:.4f} | "
                     f"{'✅' if r['ok'] else '❌'} | {r['note']} |")
    lines += ["", "## Scripted matchups", "",
              "| A (bot) | B (bot) | A wins | B wins | timeout | fled | mean s | p50 s | DPS A | DPS B | winner HP left |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in matchups:
        lines.append(f"| {r['a']} ({r['bot_a']}) | {r['b']} ({r['bot_b']}) | {r['win_a']:.3f} | {r['win_b']:.3f} | "
                     f"{r['timeout']:.3f} | {r['end_reasons']['fled']:.3f} | {r['duration']['mean']:.1f} | "
                     f"{r['duration']['p50']:.1f} | {r['dps_a']:.0f} | {r['dps_b']:.0f} | {r['hp_left_winner']:.2f} |")
    if matchups:
        lines += ["", f"Throughput (8 threads, shared machine): "
                      f"{matchups[0]['throughput_env_steps_s'] / 1e6:.2f} M env-steps/s "
                      f"({matchups[0]['ticks_per_s'] / 1e6:.2f} M ticks/s)."]
    lines += ["", "## Compiled spells", "", ruleset.tooltip_markdown(rep), "", "## Class stat sheets", "",
              "| stat | " + " | ".join(c["name"] for c in man.classes) + " |",
              "|---|" + "---|" * len(man.classes)]
    for k in man.classes[0]["stats"]:
        lines.append(f"| {k} | " + " | ".join(f"{c['stats'][k]:g}" for c in man.classes) + " |")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--envs", type=int, default=4096)
    ap.add_argument("--out", default=None, help="default: docs/validation.md (docs/validation_<ruleset>.md)")
    ap.add_argument("--ruleset", default="wotlk335")
    args = ap.parse_args()
    t0 = time.time()
    if args.ruleset != "wotlk335":
        compiled = ruleset.compile_ruleset(args.ruleset)
        R, man, _ = compiled
        check_vanilla_white_table(R, man)
        check_vanilla_mind_blast(R, man)
        check_vanilla_mortal_strike(R, man)
        matchups = check_vanilla_matchups(R, man, args.envs)
        out = args.out or str(REPO / "docs" / f"validation_{args.ruleset}.md")
        write_report(out, matchups, time.time() - t0, compiled,
                     referee="the CMaNGOS classic formulas (docs/research/vanilla1121-shadow-arms-spec.md)",
                     title=f"Validation report: {args.ruleset} (20 Hz: 50 ms ticks, frame skip 1)")
        bad = [r for r in RESULTS if not r["ok"]]
        print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed -> {out}")
        sys.exit(1 if bad else 0)
    args.out = args.out or str(REPO / "docs" / "validation.md")
    compiled = ruleset.compile_ruleset()
    R, man, _ = compiled
    check_white_table(R, man)
    check_spell_rates(R, man)
    check_frostbolt_procs(R, man)
    check_warrior_procs(R, man)
    check_rogue(R, man)
    check_determinism(R, man)
    matchups = check_matchups(R, man, args.envs)
    write_report(args.out, matchups, time.time() - t0, compiled)
    bad = [r for r in RESULTS if not r["ok"]]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed -> {args.out}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
