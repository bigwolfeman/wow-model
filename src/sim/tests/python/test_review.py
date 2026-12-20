"""Match review pipeline: the flags on crafted replays, the colour-blind palette, storage bounds, the headless MP4
renderer and the background ReviewWorker. Run: python -m pytest tests/python/test_review.py -q

The render tests need Playwright's Chromium (python -m playwright install --only-shell chromium) and ffmpeg/ffprobe;
the recorded-duel tests need the built duelcore library. Each skips with the reason when its tool is missing."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))

from duelgym import replay_flags as rf  # noqa: E402
from duelgym.render import video_frame_ticks  # noqa: E402
from duelgym.review import ReviewError, ReviewWorker, Store  # noqa: E402

try:
    from duelgym import core, recorder, ruleset
    core.load_library()
    HAVE_DLL = True
except OSError:
    HAVE_DLL = False
needs_dll = pytest.mark.skipif(not HAVE_DLL, reason="duelcore library not built")


def _have_chromium() -> bool:
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as p:
            p.chromium.launch(headless=True).close()
        return True
    except Error:
        return False


HAVE_RENDER = bool(shutil.which("ffmpeg") and shutil.which("ffprobe")) and _have_chromium()
needs_render = pytest.mark.skipif(not (HAVE_RENDER and HAVE_DLL),
                                  reason="needs Playwright Chromium, ffmpeg/ffprobe and the duelcore library")

# ---- crafted replays -------------------------------------------------------------------------------------------

ENUMS = {"US_STUNNED": 1, "US_ROOTED": 2, "US_FROZEN": 4, "US_SILENCED": 8, "US_CHARGING": 16, "US_CASTING": 32,
         "US_DEAD": 64, "US_FEARED": 2048, "US_CONFUSED": 4096,
         "EV_CAST_START": 1, "EV_CAST_SUCCESS": 2, "EV_CAST_FAIL": 3, "EV_DAMAGE": 5, "EV_DEATH": 10, "EV_QUEUE": 18,
         "EV_HEAL": 19, "EV_INTERRUPT": 21, "OUT_HIT": 0, "OUT_CRIT": 1, "OUT_MISS": 2,
         "FAIL_NONE": 0, "FAIL_POWER": 3, "FAIL_RANGE": 4, "FAIL_FACING": 5, "FAIL_LOS": 30}
SPELLS = [{"key": "bolt", "name": "Bolt", "class": "x", "range": [0.0, 30.0]},
          {"key": "nova", "name": "Nova", "class": "x", "range": [0.0, 0.0]},
          {"key": "punch", "name": "Punch", "class": "x", "range": [0.0, 0.0]}]


def row(x, y, hp=10000.0, power=1000.0, cast=-1, state=0, gcd=0):
    return [x, y, 0.0, hp, power, cast, 0, 0, state, gcd, 1.0, 0, 0, -1, 0, 0, -1, 1, -1, 0]


def crafted(frames_u, events, end_reason="timeout", winner=-1, classes=("mage", "mage"), slots=([2], [0, 1])):
    h = {"type": "header", "format": "duel-replay/1", "config": {"tick_ms": 50, "frame_skip": 2, "countdown_ms": 0},
         "units": [{"name": f"U{k}", "class_key": c, "class": c, "slots": list(s), "max_hp": 10000.0,
                    "max_power": 1000.0, "bot": "none"} for k, (c, s) in enumerate(zip(classes, slots))],
         "spells": SPELLS, "auras": [], "enums": ENUMS, "melee_range": 5.0}
    frames = [{"t": t, "u": u, "a": [[], []], "cd": [[0], [0, 0]], "p": [], "e": events.get(t, [])}
              for t, u in enumerate(frames_u)]
    return {"header": h, "frames": frames,
            "trailer": {"type": "end", "winner": winner, "end_reason": end_reason, "seconds": (len(frames) - 1) * 0.05}}


def jitter_x(t):   # B steps 0.5 yd a tick, turning every 2 ticks: decision-step positions alternate 10, 11
    return 10.0 + 0.5 * [0, 1, 2, 1][t % 4]


def ev(typ, src, dst, spell=-1, amount=0, outcome=0, extra=0):
    return [ENUMS[typ], src, dst, spell, -1, amount, outcome, 0, extra]


def test_flags_never_moving_policy_is_idle_and_stands_in_casts():
    T = 401                                        # 20 s at 50 ms
    us = []
    for t in range(T):
        b_cast = 0 if 100 <= t < 200 else -1      # B casts Bolt at A from tick 100 to 199
        us.append([row(0.0, 0.0), row(jitter_x(t), 0.0, cast=b_cast)])
    events = {100: [ev("EV_CAST_START", 1, 0, spell=0)], 200: [ev("EV_CAST_SUCCESS", 1, 0, spell=0)],
              250: [ev("EV_CAST_FAIL", 1, 0, spell=0, extra=ENUMS["FAIL_RANGE"])]}
    fl = rf.replay_flags(crafted(us, events))
    assert fl["A/idle_frac"] == 1.0
    assert fl["A/still_under_cast_frac"] == 1.0
    assert fl["A/out_of_range_frac"] == 1.0         # melee-only kit, B 10-11 yd away
    assert fl["A/reversals_per_s"] == 0.0
    # B: 200 decision ticks (t = 2, 4, ..., 400) give 199 displacements, each one reversing the last: 198 in 20 s
    assert fl["B/reversals_per_s"] == pytest.approx(198 / 20.0)
    assert fl["B/idle_frac"] == 0.0
    assert fl["B/out_of_range_frac"] == 0.0         # Bolt reaches 30 yd
    assert fl["B/cast/bolt"] == 1.0 and fl["B/cast/nova"] == 0.0
    assert fl["B/unused_abilities"] == 1.0 and fl["B/unused_frac"] == 0.5
    assert fl["B/ability_entropy"] == 0.0 and fl["B/ability_entropy_norm"] == 0.0
    assert fl["B/fails_per_min"] == pytest.approx(3.0) and fl["B/fail_range_per_min"] == pytest.approx(3.0)
    assert fl["B/fail_los_per_min"] == 0.0
    expect_d = np.mean([jitter_x(t) for t in range(1, T)])
    assert fl["A/mean_enemy_dist"] == pytest.approx(expect_d) and fl["B/mean_enemy_dist"] == pytest.approx(expect_d)
    assert fl["timeout"] == 1.0 and fl["A/won"] == 0.0 and fl["seconds"] == pytest.approx(20.0)


def test_flags_priest_overheal_and_mana_at_death():
    T = 320
    hp = 10000.0
    us, events = [], {}
    for t in range(T):
        if t == 50:
            hp = 8500.0     # 2000 damage, then a 500 heal in the same tick: all of it lands
            events[t] = [ev("EV_DAMAGE", 1, 0, amount=2000), ev("EV_HEAL", 0, 0, amount=500)]
        elif t == 60:
            hp = 9500.0     # a 1000 heal at 8500: all of it lands
            events[t] = [ev("EV_HEAL", 0, 0, amount=1000)]
        elif t == 70:
            hp = 10000.0    # a 1000 heal at 9500: 500 overheal
            events[t] = [ev("EV_HEAL", 0, 0, amount=1000)]
        elif t == 300:
            hp = 0.0
            events[t] = [ev("EV_DAMAGE", 1, 0, amount=10000), ev("EV_DEATH", 1, 0)]
        dead = 64 if t >= 300 else 0
        us.append([row(0.0, 0.0, hp=hp, power=250.0 if t >= 300 else 900.0, state=dead), row(20.0, 0.0)])
    fl = rf.replay_flags(crafted(us, events, end_reason="kill", winner=1, classes=("priest", "warrior")))
    assert fl["A/heal_done"] == 2500.0
    assert fl["A/overheal_frac"] == pytest.approx(500 / 2500)
    assert fl["A/mana_left_at_death"] == pytest.approx(0.25)
    assert fl["B/won"] == 1.0 and fl["timeout"] == 0.0
    assert "B/overheal_frac" not in fl            # not a priest


def test_anomaly_ranker_picks_the_idle_replay():
    T = 201
    normal = crafted([[row(0.0, 0.0, gcd=100), row(jitter_x(t), 0.0)] for t in range(T)], {})
    idle = crafted([[row(0.0, 0.0), row(jitter_x(t), 0.0)] for t in range(T)], {})
    batch = [rf.replay_flags(normal), rf.replay_flags(normal), rf.replay_flags(idle), rf.replay_flags(normal)]
    scores = rf.AnomalyRanker().score_batch(batch)
    best = max(range(len(batch)), key=lambda j: scores[j][0])
    assert best == 2 and scores[2][1] == "A/idle_frac"


def test_video_frame_ticks():
    ticks = video_frame_ticks(n_ticks=201, tick_ms=50, fps=10, speed=2.0, hold_s=1.0)
    # 200 ticks = 10 s of game at 2x = 5 s of video at 10 fps = 51 frames (0..50) + 10 held
    assert len(ticks) == 51 + 10
    assert ticks[0] == 0 and ticks[1] == 4 and ticks[50] == 200 and ticks[-1] == 200
    assert all(b >= a for a, b in zip(ticks, ticks[1:]))
    # 30 Hz ticks (33 ms) at 1x and 30 fps: one tick a frame, near enough
    t30 = video_frame_ticks(n_ticks=91, tick_ms=1000 / 30, fps=30, speed=1.0, hold_s=0)
    assert t30 == list(range(91))


# ---- colour-blind palette ---------------------------------------------------------------------------------------

_MACHADO = {"protanopia": np.array([[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216],
                                    [-0.003882, -0.048116, 1.051998]]),
            "deuteranopia": np.array([[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413],
                                      [-0.011820, 0.042940, 0.968881]])}


def _lab(hexc: str, sim: np.ndarray) -> np.ndarray:
    c = np.array([int(hexc[i:i + 2], 16) for i in (1, 3, 5)]) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lin = np.clip(sim @ lin, 0, 1)
    xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]) @ lin
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def _delta_e(a: str, b: str, sim: np.ndarray) -> float:
    return float(np.linalg.norm(_lab(a, sim) - _lab(b, sim)))


def _palette() -> dict:
    txt = (REPO / "viewer" / "palette.js").read_text()
    return dict(re.findall(r"^\s*(\w+): \"(#[0-9A-Fa-f]{6})\"", txt, re.M))


# pairs a viewer frame shows side by side, so they must stay apart for a red-green colour-blind reader
PAIRS = [("teamA", "teamB"), ("buff", "debuff"), ("hp", "hpLow"), ("hp", "rage"), ("hp", "mana"), ("heal", "damage"),
         ("cc", "cd"), ("cc", "root"), ("friend", "teamA"), ("friend", "teamB"), ("good", "bad"), ("heal", "teamA"),
         ("wand", "cd")]
# CIE76 Delta E. 2.3 is one just-noticeable difference; the old buff/debuff green/red pair measured 14 under a
# simulated deuteranopia and the old heal/damage pair 6. A pair has to clear 25 (about 10 JNDs) for both blindnesses.
MIN_DE = 25.0


def test_palette_safe_for_red_green_blindness():
    pal = _palette()
    for a, b in PAIRS:
        for name, sim in _MACHADO.items():
            d = _delta_e(pal[a], pal[b], sim)
            assert d >= MIN_DE, f"{a} {pal[a]} vs {b} {pal[b]}: Delta E {d:.1f} under {name}"
    # the check has teeth: the old pairs fail it
    assert _delta_e("#3fbf6a", "#e5534b", _MACHADO["deuteranopia"]) < MIN_DE    # old buff / debuff
    assert _delta_e("#5ee38a", "#ff8a80", _MACHADO["deuteranopia"]) < MIN_DE    # old heal / damage on team A


def test_no_old_red_green_literals_left():
    old = ["#3fbf6a", "#e5534b", "#ff6b5e", "#5ee38a", "#ff5a4f", "#ff4a3d", "#2fa84f", "#cf3b32", "#ff8a80", "#7dffa6"]
    hits = []
    for p in list((REPO / "viewer").glob("*.js")) + list((REPO / "viewer").glob("*.css")) + list((REPO / "viewer").glob("*.html")):
        txt = p.read_text().lower()
        hits += [f"{p.name}: {c}" for c in old if c in txt]
    assert not hits, hits
    css = (REPO / "viewer" / "style.css").read_text()
    pal = _palette()
    for var, key in [("good", "good"), ("bad", "bad"), ("buff", "buff"), ("debuff", "debuff"), ("mana", "mana"),
                     ("rage", "rage")]:
        assert re.search(rf"--{var}: {pal[key]};", css, re.I), f"style.css --{var} is not palette.js {key} {pal[key]}"


# ---- storage -----------------------------------------------------------------------------------------------------

def test_store_prunes_videos_and_packs_replays(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    st = Store(tmp_path / "review", max_videos_kept=3, milestone_every=3, keep_raw_steps=1)
    for k in range(5):                              # 5 record steps, 2 videos and 2 replays each
        paths = []
        for j in range(2):
            p = raw / f"it{k:05d}_m{j}.jsonl"
            p.write_text(json.dumps({"k": k, "j": j}) + "\n")
            paths.append(str(p))
        s = st.new_step(k, paths)
        for j in range(2):
            v = st.videos_dir / f"it{k:05d}_m{j}.mp4"
            v.write_bytes(b"x")
            s["videos"].append({"path": str(v), "name": f"m{j}"})
        st.prune_videos()
        st.pack_old_replays()
    kept = sorted(p.name for p in st.videos_dir.glob("*.mp4"))
    # milestones: steps 0 and 3 (ordinal % 3 == 0) keep all; the newest 3 videos are step 4's two and step 3's m1
    assert kept == ["it00000_m0.mp4", "it00000_m1.mp4", "it00003_m0.mp4", "it00003_m1.mp4", "it00004_m0.mp4",
                    "it00004_m1.mp4"]
    arcs = sorted(p.name for p in st.replays_dir.glob("*.tar.xz"))
    assert arcs == [f"it{k:05d}.tar.xz" for k in range(4)]
    assert sorted(p.name for p in raw.glob("*.jsonl")) == ["it00004_m0.jsonl", "it00004_m1.jsonl"]
    with tarfile.open(st.replays_dir / "it00002.tar.xz") as tf:
        assert sorted(tf.getnames()) == ["it00002_m0.jsonl", "it00002_m1.jsonl"]
        assert json.loads(tf.extractfile("it00002_m1.jsonl").read()) == {"k": 2, "j": 1}
    m = json.loads((tmp_path / "review" / "manifest.json").read_text())
    assert [s["milestone"] for s in m["steps"]] == [True, False, False, True, False]


# ---- recorded duels: the idle bot, the renderer, the worker -------------------------------------------------------

@pytest.fixture(scope="module")
def compiled():
    return ruleset.compile_ruleset()


def _short(rec: dict, n: int) -> dict:
    return {"header": rec["header"], "frames": rec["frames"][:n], "trailer": rec["trailer"]}


@needs_dll
def test_flags_idle_bot_is_idle(compiled):
    R, man, _ = compiled
    rec = recorder.record_duel(R, man, ("mage", "mage"), ("idle", "mage"), seed=2)
    fl = rf.replay_flags(rec)
    assert fl["A/idle_frac"] > 0.99
    assert fl["A/still_under_cast_frac"] > 0.99      # it never steps out of a Frostbolt
    assert fl["A/unused_frac"] == 1.0
    assert fl["B/idle_frac"] < fl["A/idle_frac"]


def _ffprobe(path: Path) -> tuple[int, float]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                          "-show_entries", "stream=nb_read_frames,codec_name,width,height:format=duration",
                          "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout
    j = json.loads(out)
    s = j["streams"][0]
    assert s["codec_name"] == "h264" and (s["width"], s["height"]) == (1280, 720)
    return int(s["nb_read_frames"]), float(j["format"]["duration"])


@needs_render
def test_render_scripted_duel_to_mp4(compiled, tmp_path):
    from duelgym.render import render_file
    R, man, _ = compiled
    rec = _short(recorder.record_duel(R, man, ("mage", "warrior"), ("mage", "warrior"), seed=1), 161)   # 8 s
    p = tmp_path / "short.jsonl"
    recorder.write_replay(rec, p)
    st = render_file(p, tmp_path / "short.mp4", label="test", fps=10, speed=2.0)
    want = len(video_frame_ticks(161, 50, 10, 2.0, 1.5))     # 4 s at 10 fps + 1.5 s held = 41 + 15
    assert st.frames == want == 56
    n, dur = _ffprobe(tmp_path / "short.mp4")
    assert n == want
    assert dur == pytest.approx(want / 10, abs=0.11)


@needs_render
def test_review_worker_end_to_end(compiled, tmp_path):
    R, man, _ = compiled
    raw = tmp_path / "replays"
    steps = {}
    for it in (1, 2):
        paths = []
        for a, b, bots in [("mage", "warrior", ("mage", "warrior")), ("mage", "warrior", ("idle", "warrior")),
                           ("warrior", "mage", ("warrior", "mage"))]:
            rec = _short(recorder.record_duel(R, man, (a, b), bots, seed=it), 161)   # 3 s countdown + 5 s
            for u in rec["header"]["units"]:   # policy-controlled for the matchup keys and the watched units
                u["bot"] = "none"
            p = raw / f"it{it:05d}_{a}-{bots[0]}_vs_{b}-{bots[1]}.jsonl"
            recorder.write_replay(rec, p)
            paths.append(p)
        steps[it] = paths
    rw = ReviewWorker(tmp_path / "review", max_videos_kept=2, fps=10, speed=4.0, milestone_every=5, workers=2)
    try:
        rw.submit(steps[1], it=1)
        got = []
        deadline = time.time() + 240
        while len(got) < 3 and time.time() < deadline:
            got += rw.poll()
            time.sleep(0.2)
        rw.submit(steps[2], it=2)
        while len(got) < 6 and time.time() < deadline:
            got += rw.poll()
            time.sleep(0.2)
    finally:
        rw.close(timeout=240)
    got += rw.poll()
    # per step: matchups mage-policy_vs_warrior-policy (twice: the idle copy is the same matchup) and
    # warrior-policy_vs_mage-policy -> 2 videos + the anomaly (the idle mage) = 3
    assert len(got) == 6, [(r.it, r.name) for r in got]
    for it in (1, 2):
        names = sorted(r.name for r in got if r.it == it)
        assert names == ["anomaly", "mage-policy_vs_warrior-policy", "warrior-policy_vs_mage-policy"], names
        an = next(r for r in got if r.it == it and r.name == "anomaly")
        assert "idle" in an.replay_path.name and "weird" in an.caption
        assert an.flags["A/idle_frac"] > 0.9 and math.isfinite(an.flags["anomaly_score"])
    out = tmp_path / "review"
    # step 1 is a milestone (keeps its 3 videos); step 2 keeps the newest 2
    assert len(list((out / "videos").glob("*.mp4"))) == 5
    assert (out / "replays" / "it00001.tar.xz").is_file()
    assert not any(p.exists() for p in steps[1]) and all(p.exists() for p in steps[2])
    assert len((out / "flags.jsonl").read_text().splitlines()) == 6
    for r in got:
        if r.video_path.exists():
            assert _ffprobe(r.video_path)[0] > 0


@needs_render
def test_review_worker_fails_loud(tmp_path):
    rw = ReviewWorker(tmp_path / "review", max_videos_kept=2, fps=10, speed=4.0)
    try:
        rw.submit([tmp_path / "missing.jsonl"], it=7)
        deadline = time.time() + 120
        with pytest.raises(ReviewError, match="FileNotFoundError"):
            while time.time() < deadline:
                rw.poll()
                time.sleep(0.2)
    finally:
        rw.close(timeout=60)
