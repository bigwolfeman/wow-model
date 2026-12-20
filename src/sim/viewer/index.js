"use strict";
const $ = (id) => document.getElementById(id);
const BOTS = ["(class bot)", "mage", "warrior", "random", "idle"];
let RS = null;

async function api(path) {
  const r = await fetch(path);
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.status);
  return j;
}
const pct = (v) => (v * 100).toFixed(1) + "%";
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function fillSelects() {
  const classes = RS.classes.map((c) => c.key);
  for (const [id, def] of [["simA", 0], ["simB", 1], ["batA", 0], ["batB", 1]]) {
    const el = $(id), keep = el.value;
    el.innerHTML = classes.map((c) => `<option>${c}</option>`).join("");
    el.value = keep || classes[Math.min(def, classes.length - 1)];
  }
  for (const id of ["simBotA", "simBotB", "batBotA", "batBotB"]) {
    const el = $(id), keep = el.value;
    el.innerHTML = BOTS.map((b, i) => `<option value="${i ? b : ""}">${b}</option>`).join("");
    el.value = keep || "";
  }
}

// class icon by class key ("warrior") or by WoW class ("warrior" in replay summaries); see icons.js
const classIcon = (cls) => Icons.img((RS.classes.find((c) => c.key === cls) || RS.classes.find((c) => c.class === cls) || {}).icon);

function renderRuleset() {
  const rows = RS.spells.map((s) => `<tr><td>${classIcon(s.class)}${esc(s.class)}</td><td>${Icons.img(s.icon)}${esc(s.spell)}</td>
    <td class="num">${s.cast_ms}</td><td class="num">${s.cd_ms}</td><td class="num">${s.gcd_ms}</td>
    <td class="num">${s.cost}</td><td class="num">${s.range}</td><td class="num">${s.dmg_mult}</td>
    <td class="num">${s.crit_bonus}</td><td class="num">${s.crit_mult}</td>
    <td class="mono">${s.effects.map((e) => esc(e.type) + (e.base ? " " + JSON.stringify(e.base) : "") + (e.coef ? " c=" + e.coef : "")).join("; ")}</td></tr>`).join("");
  $("spells").innerHTML = `<tr><th>class</th><th>spell</th><th class="num">cast ms</th><th class="num">cd ms</th>
    <th class="num">gcd ms</th><th class="num">cost</th><th class="num">range</th><th class="num">dmg ×</th>
    <th class="num">crit +%</th><th class="num">crit ×</th><th>effects</th></tr>` + rows;
  const keys = Object.keys(RS.classes[0].stats);
  $("classes").innerHTML = `<tr><th>stat</th>${RS.classes.map((c) => `<th class="num">${esc(c.name)}</th>`).join("")}</tr>` +
    keys.map((k) => `<tr><td>${k}</td>${RS.classes.map((c) => `<td class="num">${c.stats[k]}</td>`).join("")}</tr>`).join("");
}

async function loadReplays() {
  const items = await api("/api/replays");
  if (!items.length) { $("replays").innerHTML = `<tr><td class="muted">no replays yet — record one above</td></tr>`; return; }
  $("replays").innerHTML = `<tr><th>created</th><th>A</th><th>B</th><th>winner</th><th>end</th>
      <th class="num">seconds</th><th class="num">seed</th><th class="num">KB</th><th></th></tr>` +
    items.map((r) => {
      // the arena (2v2, 3v3): teams from each unit's "team" (else the first half is team A); a duel: unit 0 v unit 1
      const arena = r.units.length > 2;
      const teamOf = (u, k) => (u.team === 0 || u.team === 1 ? u.team : arena ? (k < r.units.length / 2 ? 0 : 1) : k);
      const members = (t) => r.units.map((u, k) => k).filter((k) => teamOf(r.units[k], k) === t);
      const side = (ks) => ks.map((k) => `${classIcon(r.units[k].class)}${esc(r.units[k].name)} <span class="muted">${esc(r.units[k].bot || "")}</span>`).join("<br>");
      const w = r.winner === 0 || r.winner === 1 ? (arena ? "team " + "AB"[r.winner] : r.units[r.winner].name) : "—";
      return `<tr><td>${esc(r.created || "")}</td><td>${side(members(0))}</td>
        <td>${side(members(1))}</td><td>${esc(w)}</td>
        <td>${esc(r.end_reason || "")}</td><td class="num">${(r.seconds || 0).toFixed(1)}</td><td class="num">${r.seed}</td>
        <td class="num">${r.size_kb}</td><td><a href="duel.html?file=${encodeURIComponent(r.file)}">watch ▶</a>
        · <a href="duel3d.html?file=${encodeURIComponent(r.file)}" title="3D view (models from the local assets3d/ folder)">3D</a></td></tr>`;
    }).join("");
}

async function simulate() {
  $("simOut").textContent = "recording…";
  try {
    const q = new URLSearchParams({ a: $("simA").value, b: $("simB").value, bot_a: $("simBotA").value,
                                    bot_b: $("simBotB").value, seed: $("simSeed").value });
    const r = await api("/api/simulate?" + q);
    location.href = "duel.html?file=" + encodeURIComponent(r.file);
  } catch (e) { $("simOut").textContent = "error: " + e.message; }
}

function drawHist(h) {
  const cv = $("batHist"), dpr = window.devicePixelRatio || 1, W = cv.clientWidth, Hh = cv.clientHeight;
  cv.width = W * dpr; cv.height = Hh * dpr;
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
  const max = Math.max(...h.counts, 1), n = h.counts.length, bw = W / n;
  g.fillStyle = "#f0b232";
  h.counts.forEach((c, i) => { const bh = (c / max) * (Hh - 16); g.fillRect(i * bw + 1, Hh - 14 - bh, bw - 2, bh); });
  g.fillStyle = "#8b93a7"; g.font = "10px system-ui"; g.textAlign = "center";
  for (let i = 0; i <= n; i += 4) g.fillText(h.edges[i].toFixed(0) + "s", Math.min(W - 10, Math.max(10, i * bw)), Hh - 2);
}

async function runBatch() {
  $("batOut").innerHTML = `<span class="muted">running…</span>`;
  try {
    const q = new URLSearchParams({ a: $("batA").value, b: $("batB").value, bot_a: $("batBotA").value,
                                    bot_b: $("batBotB").value, envs: $("batEnvs").value, episodes: $("batEps").value });
    const r = await api("/api/batch?" + q);
    $("batOut").innerHTML = `<div class="kv">
      <span class="k">episodes</span><span>${r.episodes} (${r.a}:${r.bot_a} vs ${r.b}:${r.bot_b})</span>
      <span class="k">A wins / B wins</span><span><b>${pct(r.win_a)}</b> / <b>${pct(r.win_b)}</b> · timeout ${pct(r.timeout)} · double KO ${pct(r.double_ko)}</span>
      <span class="k">end reasons</span><span>${Object.entries(r.end_reasons).map(([k, v]) => `${k} ${pct(v)}`).join(" · ")}</span>
      <span class="k">duration</span><span>mean ${r.duration.mean.toFixed(1)} s · p10 ${r.duration.p10.toFixed(1)} · p50 ${r.duration.p50.toFixed(1)} · p90 ${r.duration.p90.toFixed(1)}</span>
      <span class="k">DPS A / B</span><span>${r.dps_a.toFixed(0)} / ${r.dps_b.toFixed(0)}</span>
      <span class="k">winner HP left</span><span>${pct(r.hp_left_winner)}</span>
      <span class="k">throughput</span><span>${(r.throughput_env_steps_s / 1e6).toFixed(2)} M env-steps/s (${r.threads} threads)</span></div>`;
    drawHist(r.hist);
  } catch (e) { $("batOut").textContent = "error: " + e.message; }
}

async function loadRuns() {
  try {
    const runs = await api("/api/runs");
    if (!runs.length) return;
    $("runsCard").style.display = "";
    $("runs").innerHTML = runs.map((r) => `<div><a href="runs.html?run=${encodeURIComponent(r.name)}">${esc(r.name)}</a>
      ${r.live ? '<span class="badge win">live</span>' : ""} <span class="muted">${esc(r.started || "")}</span></div>`).join("");
  } catch (e) { /* optional */ }
}

async function init(reload) {
  RS = await api("/api/ruleset" + (reload ? "?reload=1" : ""));
  fillSelects(); renderRuleset();
  if (await Icons.want([...RS.classes, ...RS.spells].map((x) => x.icon))) renderRuleset();
}
$("simGo").onclick = simulate;
$("batGo").onclick = runBatch;
$("reload").onclick = () => init(true).then(() => ($("simOut").textContent = "ruleset reloaded"));
init(false).then(loadReplays).then(loadRuns).catch((e) => ($("simOut").textContent = "error: " + e.message));
