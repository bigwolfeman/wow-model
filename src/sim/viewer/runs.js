"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* chart groups: [title, subtitle, [[chart title, [columns], {range}]...]]; a column may be a RegExp that
 * matches every CSV column of that shape (one series per class or pairing) */
/* one class: play/<class>/<metric>; a team comp's class: play/<comp>/<class>/<metric> (arena runs) */
const perClass = (m) => new RegExp(`^play/[^/]+/${m}$`);
const perComp = (m) => new RegExp(`^play/[^/]+/[^/]+/${m}$`);
const GROUPS = [
  ["Evaluation", "greedy policy vs the scripted bots", [
    ["win rate vs bots", ["eval/win_vs_bots", /^eval\/win_.+_vs_bot$/], [0, 1]],
    ["per pairing (policy vs bot)", [/^eval\/.+_vs_.+_bot$/], [0, 1]],
    ["arena: per comp (policy team vs bot team)", [/^eval\/.+\+.+_vs_.+\+.+$/], [0, 1]],
    ["arena: per team (the policy's team vs every bot team)", [/^eval\/team\/.+$/], [0, 1]],
  ]],
  ["Play style", "crowd control and interrupts per class in self-play (little control = a bad sign)", [
    ["CC landed per minute", [perClass("cc_per_min")]],
    ["enemy time under loss of control (%)", [perClass("enemy_loc_pct")]],
    ["enemy time rooted (%)", [perClass("enemy_root_pct")]],
    ["interrupts per minute", [perClass("interrupts_per_min")]],
    ["healing per minute", [perClass("heal_per_min")]],
  ]],
  ["Team play (arena)", "each unit's share of its team's damage and healing, its time engaged (in combat or within 30 yd of a living enemy) and in stealth while a teammate fights; \"while ahead\": while its team has more units alive. A partner who leaves the fighting to the other shows here", [
    ["damage share per class (%)", [perClass("dmg_share")], [0, 100]],
    ["healing share per class (%)", [perClass("heal_share")], [0, 100]],
    ["engaged per class (%)", [perClass("engaged_pct")], [0, 100]],
    ["stealth while a teammate fights, per class (%)", [perClass("stealth_pct")], [0, 100]],
    ["engaged while ahead, per class (%)", [perClass("ahead_engaged_pct")], [0, 100]],
    ["stealth while ahead, per class (%)", [perClass("ahead_stealth_pct")], [0, 100]],
    ["damage share per comp (%)", [perComp("dmg_share")], [0, 100]],
    ["healing share per comp (%)", [perComp("heal_share")], [0, 100]],
    ["engaged per comp (%)", [perComp("engaged_pct")], [0, 100]],
    ["stealth while a teammate fights, per comp (%)", [perComp("stealth_pct")], [0, 100]],
    ["engaged while ahead, per comp (%)", [perComp("ahead_engaged_pct")], [0, 100]],
    ["stealth while ahead, per comp (%)", [perComp("ahead_stealth_pct")], [0, 100]],
  ]],
  ["Self-play", "the learner against itself and the opponent pool", [
    ["cross-class win rate (first class wins)", ["rollout/mage_win_vs_warrior", /^rollout\/win_.+_vs_.+$/], [0, 1]],
    ["arena: per comp pair (the share of A-vs-B matches A won)", [/^rollout\/pair\/.+$/], [0, 1]],
    ["episode length (s)", ["rollout/ep_len_mean"]],
    ["slot-0 win rate / timeouts", ["rollout/win_rate_selfplay_slot0", "rollout/timeout_rate"], [0, 1]],
    ["arena: team-0 win rate / draws", ["rollout/win_rate_team0", "rollout/draw_rate"], [0, 1]],
    ["arena: dampening at the end of a match (%)", ["rollout/damp_end"]],
    ["league: learner win rate vs the hardest / the current opponents", ["league/min_win", "league/opponent_win"], [0, 1]],
  ]],
  ["PPO losses", "total = policy + vf·value − ent·entropy", [
    ["total loss", ["train/loss"]],
    ["policy loss (clipped surrogate)", ["train/pg_loss"]],
    ["value loss", ["train/value_loss"]],
  ]],
  ["PPO diagnostics", "", [
    ["entropy (ability + move + face)", ["train/entropy"]],
    ["approx KL", ["train/approx_kl"]],
    ["clip fraction", ["train/clip_frac"]],
    ["explained variance", ["train/explained_var"]],
    ["ability floor (--ab-floor: nats below it, mean over castable abilities)", ["train/ab_floor"]],
  ]],
  ["System", "", [
    ["throughput (agent-steps/s)", ["time/fps"]],
    ["opponent pool / league size", ["pool/size", "league/size"]],
  ]],
];
const COLORS = PALETTE.series;   // palette.js: Okabe-Ito, no red-green pair
/* a class's series in its WoW class colour; a team comp's in its class colour with one dash pattern per comp */
const CLASS_COLORS = { mage: "#69ccf0", warrior: "#c79c6e", rogue: "#fff569", priest: "#f2f2f2" };
const DASHES = [null, [7, 4], [2, 3], [10, 3, 2, 3], [4, 4, 1, 4], [12, 6]];
let selected = new URLSearchParams(location.search).get("run");
let runs = [];
const plots = new Map();          // chart key -> uPlot
let lastCols = null;

async function api(p) { const r = await fetch(p, { cache: "no-store" }); if (!r.ok) throw new Error(r.status); return r.json(); }

/* compact numbers for axes and labels: 730k, 1.2M, 3.5B, 2e-3 */
function fmt(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e9) return (v / 1e9).toFixed(a >= 1e10 ? 0 : 1) + "B";
  if (a >= 1e6) return (v / 1e6).toFixed(a >= 1e7 ? 0 : 1) + "M";
  if (a >= 1e4) return (v / 1e3).toFixed(0) + "k";
  if (a >= 1e3) return (v / 1e3).toFixed(1) + "k";
  if (a === 0) return "0";
  if (a < 1e-2) return v.toExponential(1).replace("e-", "e-");
  return String(+v.toPrecision(3));
}

/* axis ticks: as many decimals as the tick spacing needs, so neighbouring ticks never read the same (a run
 * resumed at 3.51B agent-steps spans 3.51B-3.6B, where fmt alone prints 3.5B on every tick) */
function fmtTicks(splits, incr) {
  const vals = splits.filter((v) => v != null).map(Math.abs);
  const a = vals.length ? Math.max(...vals) : 0;
  if (a < 1e5 && incr >= 1) return splits.map((v) => (v == null ? "" : String(Math.round(v))));
  const [div, suf] = a >= 1e9 ? [1e9, "B"] : a >= 1e6 ? [1e6, "M"] : a >= 1e3 ? [1e3, "k"] : [0, ""];
  if (!div || !(incr > 0)) return splits.map(fmt);
  const d = Math.min(4, Math.max(0, Math.ceil(-Math.log10(incr / div) - 1e-9)));
  return splits.map((v) => (v == null ? "" : (v / div).toFixed(d) + suf));
}

/* the x value under the cursor: agent-steps to 1M, iterations exactly */
function fmtX(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e9) return (v / 1e9).toFixed(3) + "B";
  if (a >= 1e6) return (v / 1e6).toFixed(1) + "M";
  return String(Math.round(v));
}

function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return Math.round(s) + " s ago";
  if (s < 5400) return Math.round(s / 60) + " min ago";
  if (s < 129600) return (s / 3600).toFixed(1) + " h ago";
  return Math.round(s / 86400) + " d ago";
}

async function loadRuns() {
  runs = await api("/api/runs");
  if (!runs.length) { $("side").innerHTML = '<div class="empty">no runs yet (runs/&lt;name&gt;/progress.csv)</div>'; return; }
  if (!selected || !runs.some((r) => r.name === selected)) selected = runs[0].name;
  $("side").innerHTML = runs.map((r) => `<div class="runcard${r.name === selected ? " sel" : ""}" data-run="${esc(r.name)}">
      <div class="name">${esc(r.name)} ${r.live ? '<span class="badge live">live</span>' : r.finished ? '<span class="badge done">finished</span>' : '<span class="badge done">stopped</span>'}</div>
      <div class="meta">${fmt(r.steps)} steps · it ${r.iters} · ${fmt(r.fps)}/s</div>
      <div class="meta">started ${ago(r.started)} · ${r.n_rollouts} rollouts</div></div>`).join("");
  document.querySelectorAll(".runcard").forEach((el) => el.onclick = () => {
    selected = el.dataset.run;
    rollIters = ROLL_STEP;
    history.replaceState(null, "", "?run=" + encodeURIComponent(selected));
    for (const p of plots.values()) p.destroy();
    plots.clear();
    $("groups").innerHTML = "";
    refresh();
  });
  const r = runs.find((x) => x.name === selected);
  const cfg = r.config || {};
  $("runhead").innerHTML = `<h2>${esc(r.name)} ${r.live ? '<span class="badge live">live</span>' : ""}</h2>
    <div class="meta">${esc(r.algo)} · ${fmt(r.steps)} agent-steps · ${r.iters} iterations · ${fmt(r.fps)} steps/s · started ${esc(r.started || "?")}${r.finished ? " · finished " + esc(r.finished) : ""}</div>
    <div id="cfg">${Object.entries(cfg).map(([k, v]) => `<span>${esc(k)} <b>${esc(v)}</b></span>`).join("")}</div>`;
  $("ckpts").innerHTML = (r.ckpts || []).map(esc).join("<br>") || "none yet";
  $("status").textContent = selected;
}

/* exponential moving average with TensorBoard-style debiasing; nulls stay null */
function smooth(arr, a) {
  if (!a) return arr;
  const out = new Array(arr.length);
  let m = 0, w = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v === null || v === undefined) { out[i] = null; continue; }
    m = a * m + (1 - a) * v;
    w = a * w + (1 - a);
    out[i] = m / w;
  }
  return out;
}

function lastVal(arr) { for (let i = arr.length - 1; i >= 0; i--) if (arr[i] !== null) return arr[i]; return null; }

/* expand RegExp column specs against the CSV header */
function expand(keys, cols) {
  const out = [];
  for (const k of keys) {
    if (k instanceof RegExp) { for (const c of Object.keys(cols)) if (k.test(c) && !out.includes(c)) out.push(c); }
    else if (!out.includes(k)) out.push(k);
  }
  return out;
}

/* series label: play/<class>/<metric> -> the class; play/<comp>/<class>/<metric> -> "class in comp";
 * rollout/pair/A_vs_B and eval/A_vs_B -> "A vs B"; eval/team/<comp> -> the comp; else the name after the group */
function label(k) {
  const p = k.split("/");
  if (p[0] === "play") return p.length > 3 ? `${p[p.length - 2]} in ${p.slice(1, -2).join("/")}` : p[1];
  if (p[0] === "rollout" && p[1] === "pair") return p.slice(2).join("/").replace("_vs_", " vs ");
  if (p[0] === "eval" && p[1] === "team") return p.slice(2).join("/");
  if (p[0] === "eval" && p.length === 2 && p[1].includes("+")) return p[1].replace("_vs_", " vs ");
  return p.slice(1).join("/");
}
/* a series' colour and dash: per class or per comp (see CLASS_COLORS), else the next colour */
function seriesStyle(keys, i) {
  const p = keys[i].split("/");
  if (p[0] === "play" && CLASS_COLORS[p[p.length - 2]]) {
    const comps = [...new Set(keys.map((k) => k.split("/")).filter((q) => q.length > 3).map((q) => q.slice(1, -2).join("/")))];
    const comp = p.length > 3 ? comps.indexOf(p.slice(1, -2).join("/")) : 0;
    return { stroke: CLASS_COLORS[p[p.length - 2]], dash: DASHES[comp % DASHES.length] };
  }
  return { stroke: COLORS[i % COLORS.length], dash: null };
}

function drawCharts(cols) {
  const xkey = $("xaxis").value === "iter" ? "time/iter" : "time/total_timesteps";
  const x = cols[xkey] || [];
  const a = parseFloat($("smooth").value);
  const groups = $("groups");
  for (const [gtitle, gsub, charts] of GROUPS) {
    const gid = "g-" + gtitle.replace(/\W+/g, "");
    let box = document.getElementById(gid);
    const avail = charts.map(([t, keys, r]) => [t, expand(keys, cols), r])
      .filter(([, keys]) => keys.some((k) => cols[k] && cols[k].some((v) => v !== null)));
    if (!avail.length) continue;
    if (!box) {
      groups.insertAdjacentHTML("beforeend", `<h3 class="group">${esc(gtitle)} <span>${esc(gsub)}</span></h3><div class="charts" id="${gid}"></div>`);
      box = document.getElementById(gid);
    }
    for (const [title, keys, range] of avail) {
      const present = keys.filter((k) => cols[k] && cols[k].some((v) => v !== null));
      const key = gid + "|" + title + "|" + present.join(",") + "|" + xkey;
      const data = [x, ...present.map((k) => smooth(cols[k], a))];
      const latest = present.map((k) => `${esc(label(k))} <b>${fmt(lastVal(cols[k]))}</b>`).join(" · ");
      let p = plots.get(key);
      if (p) {
        p.setData(data);
        p.root.parentElement.querySelector(".t").innerHTML = `<span>${esc(title)}</span><span>${latest}</span>`;
        continue;
      }
      const div = document.createElement("div");
      div.className = "chart";
      div.innerHTML = `<div class="t"><span>${esc(title)}</span><span>${latest}</span></div>`;
      box.appendChild(div);
      const w = Math.max(280, div.clientWidth - 12);
      const opts = {
        width: w, height: 190,
        scales: { x: { time: false }, y: range ? { range: () => range } : {} },
        axes: [
          { stroke: "#8b93a7", grid: { stroke: "#20242d" }, size: 30, values: (u, v, ai, sp, incr) => fmtTicks(v, incr) },
          { stroke: "#8b93a7", grid: { stroke: "#20242d" }, size: 52, values: (u, v, ai, sp, incr) => fmtTicks(v, incr) },
        ],
        series: [{ value: (u, v) => fmtX(v) }].concat(present.map((k, i) => {
          const { stroke, dash } = seriesStyle(present, i);
          return { label: label(k), stroke, ...(dash ? { dash } : {}), width: 1.6, spanGaps: true, value: (u, v) => fmt(v) };
        })),
        legend: { live: true },
      };
      p = new uPlot(opts, data, div);
      plots.set(key, p);
    }
  }
  const n = x.length;
  if (!n) groups.innerHTML = '<div class="empty">no metrics yet</div>';
}

function rolloutCard(s) {
  const side = (cls, ctrl) => `${esc(cls)} <span class="${ctrl === "policy" ? "pol" : "muted"}">(${ctrl || "?"})</span>`;
  const names = s.units ? s.units.map((u) => u.class) : [s.a, s.b];
  let res = "";
  if (s.arena) {   // 2v2: the winner is a team (A = s.a, B = s.b)
    if (s.winner === 0 || s.winner === 1) {
      const polWon = (s.winner === 0 ? s.a_ctrl : s.b_ctrl) === "policy";
      const tag = s.a_ctrl === "policy" && s.b_ctrl === "policy" ? "" : polWon ? '<span class="w">policy won</span> · ' : '<span class="l">policy lost</span> · ';
      res = `${tag}team ${s.winner === 0 ? "A" : "B"} (${esc(s.winner === 0 ? s.a : s.b)}) won`;
    } else if (s.winner === 2) res = "timeout";
    else if (s.winner === 3) res = "both teams out";
  } else if (s.winner === 0 || s.winner === 1) {
    const wc = names[s.winner];
    const polWon = (s.winner === 0 ? s.a_ctrl : s.b_ctrl) === "policy";
    const tag = s.a_ctrl === "policy" && s.b_ctrl === "policy" ? "" : polWon ? '<span class="w">policy won</span> · ' : '<span class="l">policy lost</span> · ';
    res = `${tag}${esc(wc)} won`;
  } else if (s.winner === 2) res = "timeout";
  return `<div class="art"><div><div class="who">${side(s.a || names[0], s.a_ctrl)} vs ${side(s.b || names[1], s.b_ctrl)}</div>
      <div class="res">${res} · ${s.seconds != null ? s.seconds.toFixed(1) + " s" : ""} · ${esc(s.mode || "")}</div></div>
      <div class="btns"><button class="watch" data-path="${esc(s.path)}">watch ▶</button>
      <button class="watch w3d" data-path="${esc(s.path)}" title="3D view (models from the local assets3d/ folder)">3D</button></div></div>`;
}

/* agent-steps per iteration from the last metrics row (time/total_timesteps / time/iter), 0 when unknown */
function stepsPerIter() {
  const s = lastCols && lastCols["time/total_timesteps"], it = lastCols && lastCols["time/iter"];
  if (!s || !it) return 0;
  for (let i = s.length - 1; i >= 0; i--) if (s[i] > 0 && it[i] > 0) return Math.round(s[i] / it[i]);
  return 0;
}
/* agent-steps at iteration `it` as the metrics logged them (the nearest logged iteration at or before it), 0 unknown */
function stepsAt(it) {
  const s = lastCols && lastCols["time/total_timesteps"], its = lastCols && lastCols["time/iter"];
  if (!s || !its) return 0;
  for (let i = its.length - 1; i >= 0; i--) {
    if (its[i] !== null && its[i] <= it && s[i] > 0) return its[i] > 0 ? s[i] * (it / its[i]) : s[i];
  }
  return 0;
}

/* the newest ROLL_STEP iterations' rollouts at first (a long run has thousands); "show older" adds ROLL_STEP more */
const ROLL_STEP = 30;
let rollIters = ROLL_STEP;

async function loadRollouts() {
  if (!selected) return;
  const d = await api(`/api/rollouts?run=${encodeURIComponent(selected)}&iters=${rollIters}`);
  const items = d.rollouts || [];
  $("recstat").textContent = d.recording ? "recording…" : "";
  if (!items.length) { $("rollouts").innerHTML = '<div class="empty">no rollouts yet — the trainer records them every --record-every iterations, or press record now</div>'; return d; }
  const by = new Map();
  for (const s of items) {
    const k = s.iter !== undefined ? s.iter : -1;
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(s);
  }
  const run = runs.find((x) => x.name === selected) || {};
  // agent-decisions per iteration: from the metrics (any team size: a 3v3 has six agents per env), else from the config
  const perIter = stepsPerIter() || ((run.config && run.config.envs && run.config.rollout)
    ? run.config.envs * run.config.rollout * (run.config.mode === "arena" ? 4 : 2) : 0);
  const label = (it) => {
    if (it < 0) return "iteration ?";
    const steps = stepsAt(it) || it * perIter;
    return `iteration ${it}` + (steps ? ` · ${fmt(steps)} agent-steps` : "");
  };
  const older = (d.iters_total || 0) - by.size;
  $("rollcount").textContent = `newest ${by.size} of ${d.iters_total || by.size} iterations · ${items.length} of ${d.total || items.length} rollouts`;
  $("rollouts").innerHTML = [...by.entries()].map(([it, list]) =>
    `<div class="iter">${label(it)}</div><div class="arts">${list.map(rolloutCard).join("")}</div>`).join("")
    + (older > 0 ? `<button class="rec" id="rollmore">show ${Math.min(ROLL_STEP, older)} older iterations</button>` : "");
  document.querySelectorAll(".watch").forEach((b) => b.onclick = () =>
    window.open((b.classList.contains("w3d") ? "duel3d.html" : "duel.html") + "?file=" + encodeURIComponent(b.dataset.path), "_blank"));
  if ($("rollmore")) $("rollmore").onclick = () => { rollIters += ROLL_STEP; loadRollouts().catch(() => {}); };
  return d;
}

async function record(mode) {
  const r = await fetch(`/api/record?run=${encodeURIComponent(selected)}&mode=${mode}`, { cache: "no-store" })
    .then((x) => x.json()).catch((e) => ({ error: e.message }));
  $("recstat").textContent = r.error ? "error: " + r.error : r.status === "busy" ? "already recording…" : "recording…";
  if (r.error) return;
  const poll = setInterval(async () => {
    const d = await loadRollouts().catch(() => null);
    if (d && !d.recording) { clearInterval(poll); $("recstat").textContent = "done"; }
  }, 3000);
}

/* ability usage (casts per minute in self-play) from runs/<run>/play.jsonl */
async function loadUsage() {
  const d = await api("/api/play?run=" + encodeURIComponent(selected)).catch(() => null);
  const box = $("usage");
  if (!box) return;
  if (!d || !d.usage) { box.innerHTML = '<div class="empty">no play statistics yet</div>'; return; }
  const parts = Object.entries(d.usage).map(([cls, use]) => {
    const rows = Object.entries(use).sort((a, b) => b[1] - a[1])
      .map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${fmt(v)}</td></tr>`).join("");
    return `<div class="usecls"><b>${esc(cls)}</b><table>${rows}</table></div>`;
  });
  box.innerHTML = `<div class="muted">iteration ${d.iter} · casts per minute of fight</div><div class="usegrid">${parts.join("")}</div>`;
  const pb = $("pairs");   // arena runs: the team-play shares per comp pair and class (play.jsonl "pairs")
  if (!pb) return;
  const pairs = Object.entries(d.pairs || {});
  if (!pairs.length) { pb.innerHTML = '<div class="empty">no arena pairs in this run</div>'; return; }
  const M = [["dmg_share", "damage %"], ["heal_share", "healing %"], ["engaged_pct", "engaged %"], ["stealth_pct", "stealth %"],
             ["ahead_engaged_pct", "engaged ahead %"], ["ahead_stealth_pct", "stealth ahead %"]];
  const rows = pairs.sort((a, b) => a[0].localeCompare(b[0])).map(([pair, byCls]) => Object.entries(byCls).map(([cls, m], n) =>
    `<tr${n === 0 ? ' class="first"' : ""}><td>${n === 0 ? esc(pair.replace("_vs_", " vs ")) : ""}</td><td style="color:${CLASS_COLORS[cls] || "inherit"}">${esc(cls)}</td>`
    + M.map(([key]) => `<td class="num">${m[key] === undefined ? "–" : fmt(m[key])}</td>`).join("") + "</tr>").join("")).join("");
  pb.innerHTML = `<div class="muted">iteration ${d.iter} · per comp pair, the first comp's units (training episodes)</div>
    <table class="pairtab"><tr><th>comp pair</th><th>class</th>${M.map(([, t]) => `<th class="num">${t}</th>`).join("")}</tr>${rows}</table>`;
}

/* One refresh at a time: a long run's metrics take seconds, and the 10 s timer used to stack refreshes until the
 * rollouts never arrived. The timer skips a tick while one runs; any other refresh asked for meanwhile (a click on
 * another run) runs right after. The rollouts and the usage load alongside the metrics instead of after them. */
let refreshing = null, refreshAgain = false;
function refresh(queue = true) {
  if (refreshing) { if (queue) refreshAgain = true; return refreshing; }
  refreshing = (async () => {
    try {
      do {
        refreshAgain = false;
        await loadRuns();
        const run = selected;
        await Promise.all([
          api("/api/metrics?run=" + encodeURIComponent(run)).then((cols) => {
            if (run === selected) { lastCols = cols; drawCharts(cols); }
          }),
          loadRollouts(),
          loadUsage(),
        ]);
      } while (refreshAgain);
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

$("recG").onclick = () => record("greedy");
$("recS").onclick = () => record("stoch");
$("smooth").oninput = () => { $("smv").textContent = (+$("smooth").value).toFixed(2); if (lastCols) drawCharts(lastCols); };
$("xaxis").onchange = () => { for (const p of plots.values()) p.destroy(); plots.clear(); $("groups").innerHTML = ""; if (lastCols) drawCharts(lastCols); };
refresh().catch((e) => ($("status").textContent = "error: " + e.message));
setInterval(() => { if ($("auto").checked) refresh(false).catch(() => {}); }, 10000);
