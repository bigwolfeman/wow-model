"use strict";
/* Duel replay viewer: reads "duel-replay/1" JSONL (see python/duelgym/recorder.py).
 * Unit frame fields: [x, y, facing, hp, power, cast_spell, cast_rem, cast_total, state, gcd,
 *                     speed_mult, move_dir, face_mode, queued_spell, oob_ms,
 *                     combo, stance, visible, next_swing, locks]   (the last five since ABI 5)
 * Frames may carry "o": [[x, y, active, timer_ms] x2], the arena Shadow Sight orbs.
 * Arena replays (header.mode "arena") have 4 (2v2) or 6 (3v3) units; their rows add [team, target] and, since ABI 9,
 * [victim]: the target may be the unit itself or an ally (heals, buffs), the victim is the enemy its auto attack and pets
 * go for. ABI 9 headers add team_size, teams, target_slots and healing; frames of an arena with the growing dampening
 * add "dp" (dampening %). Teams come from the replay (unit "team", else header "teams"), never from slot numbers.
 * Pets (Water Elemental, Mirror Image) are auras on their owner; the map draws them as markers beside it (pets). */
const $ = (id) => document.getElementById(id);
const U = { X: 0, Y: 1, F: 2, HP: 3, POW: 4, CAST: 5, CREM: 6, CTOT: 7, ST: 8, GCD: 9, SPD: 10, MV: 11, FC: 12, Q: 13, OOB: 14,
            CP: 15, STANCE: 16, VIS: 17, NEXT: 18, LOCKS: 19, TEAM: 20, TGT: 21, VIC: 22 };
const TEAM_COLORS = [PALETTE.teamA, PALETTE.teamB];   // palette.js: safe for red-green colour blindness
const FRIEND_COLOR = PALETTE.friend, BUFF_COLOR = PALETTE.buffBeam, HEAL_COLOR = PALETTE.heal;   // a friend selected; a buff / a heal cast on a friend
const SHIELD_COLOR = { frost: "#a8e4ff", arcane: "#c9a2ff", holy: "#ffe9a0", fire: "#ffb070", nature: "#a6ffa0", shadow: "#b48cff" };
let NU = 2, ARENA = false, COMPACT = false;
let TEAM = [0, 1], TEAMS = [[0], [1]];   // each unit's team; each team's units in slot order
/* each unit's team: its own "team" (arena replays), else the header's "teams" lists, else halves by slot (a duel: k) */
function teamsOf(h) {
  const n = h.units.length, arena = h.mode === "arena" || n > 2;
  return h.units.map((u, k) => {
    if (u.team === 0 || u.team === 1) return u.team;
    const t = (h.teams || []).findIndex((m) => Array.isArray(m) && m.includes(k));
    return t >= 0 ? t : arena ? (k < n / 2 ? 0 : 1) : k;
  });
}
const teamOf = (k) => (TEAM[k] ?? k);
const unitTag = (k) => (ARENA ? "AB"[teamOf(k)] + (TEAMS[teamOf(k)].indexOf(k) + 1) : "AB"[k]);
/* how unit k relates to unit t: "self", "ally", "enemy" (null: nobody) */
const relation = (k, t) => (t < 0 || t >= NU ? null : t === k ? "self" : teamOf(t) === teamOf(k) ? "ally" : "enemy");
/* a spell cast on a friend (its data says it heals, shields or buffs a friend, or may be cast on either side) */
const spellSide = (sp) => (sp >= 0 && KeyAuras.spellSide ? KeyAuras.spellSide(sp) : null);
const friendlyCast = (sp, src, dst) => relation(src, dst) === "ally" && !!spellSide(sp);
const isAbsorbAura = (def) => (KeyAuras.isAbsorb ? KeyAuras.isAbsorb(def) : false);
const shieldColor = (def) => SHIELD_COLOR[KeyAuras.auraSchool ? KeyAuras.auraSchool(def) : ""] || "#dff0ff";
/* stance names per index (unit row field 16): the replay header's "stances" (ABI 18: the aura that sets each one,
 * e.g. Shadowform); older replays have none and show the three warrior stances */
let STANCES = ["Battle Stance", "Defensive Stance", "Berserker Stance", "Shadowform"];
const stanceName = (i) => (i >= 0 ? STANCES[i] || `stance ${i}` : "");
const SCHOOLS = ["Physical", "Holy", "Fire", "Nature", "Frost", "Shadow", "Arcane"];
let R = null, H = null, E = {}, frames = [];
let cur = 0, playing = false, lastNow = 0, accum = 0;
let names = { spells: [], auras: [] }, rev = {};
let logRows = [], logPast = -1, cumDmg = [], hpSeries = [];
let cumHeal = [], cumHealed = [], cumAbs = [];   // per frame and unit: healing done, healing taken, damage absorbed so far
let castTgt = [];   // per unit and frame: whom its cast in progress is aimed at (EV_CAST_START's target), -1 none
let bdOpen = [];    // compact panels (3v3): which units' damage breakdown is unfolded
let camX = 0, camY = 0, camHalf = 30, camInit = false, camTick = -1;
let REVIEW = false;   // the headless review renderer drives the page (window.Review, at the end of this file)

function revMap(prefix) {
  const m = {};
  for (const [k, v] of Object.entries(E)) if (k.startsWith(prefix)) m[v] = k.slice(prefix.length);
  return m;
}
const fmtS = (ms) => (ms / 1000).toFixed(1) + "s";
const spellName = (i) => (i >= 0 && i < names.spells.length ? names.spells[i].name : "Melee");
/* an aura's name; two visible auras of one class that share a name (Mind Flay's DoT and its snare) carry a "tag" in
 * the header (ABI 18) that tells them apart: "Mind Flay (snare)" */
const auraName = (i) => (i >= 0 && i < names.auras.length
  ? names.auras[i].name + (names.auras[i].tag ? ` (${names.auras[i].tag})` : "") : "");
const isAutoRepeat = (sp) => sp >= 0 && sp < names.spells.length && !!names.spells[sp].auto_repeat;
/* a unit's running wand at frame f (ABI 18 frame key "w"): [spell, target, next shot ms] or null */
const wandOf = (f, k) => (f.w && f.w[k] && f.w[k][0] >= 0 ? f.w[k] : null);
// icon (when the local icons/ folder has it, see icons.js) + name
const spellLabel = (i) => (i >= 0 && i < names.spells.length ? Icons.img(names.spells[i].icon) : "") + spellName(i);
const auraLabel = (i) => (i >= 0 && i < names.auras.length ? Icons.img(names.auras[i].icon) : "") + auraName(i);

function parseReplay(text) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim().length);
  return { header: JSON.parse(lines[0]), frames: lines.slice(1, -1).map((l) => JSON.parse(l)),
           trailer: JSON.parse(lines[lines.length - 1]) };
}

function load(rec, label) {
  R = rec; H = rec.header; frames = rec.frames; E = H.enums;
  names.spells = H.spells; names.auras = H.auras;
  STANCES = Array.isArray(H.stances) ? H.stances : ["Battle Stance", "Defensive Stance", "Berserker Stance", "Shadowform"];
  rev = { ev: revMap("EV_"), out: revMap("OUT_"), fail: revMap("FAIL_") };
  NU = H.units.length; ARENA = H.mode === "arena" || NU > 2;
  TEAM = teamsOf(H);
  TEAMS = [0, 1].map((t) => H.units.map((_, k) => k).filter((k) => TEAM[k] === t));
  COMPACT = ARENA && Math.max(TEAMS[0].length, TEAMS[1].length) > 2;   // 3v3: three compact panels a side
  bdOpen = H.units.map(() => false);
  H.units.forEach((u, k) => document.documentElement.style.setProperty("--c" + k, u.color));
  // panels: one per unit; in the arena team A on the left, team B on the right
  const left = $("panel0"), right = $("panel1");
  for (const el of [left, right]) { el.classList.toggle("arena", ARENA); el.classList.toggle("compact", COMPACT); }
  const subs = (t) => TEAMS[t].map((k) => `<div class="sub-panel" id="p${k}"></div>`).join("");
  left.innerHTML = ARENA ? subs(0) : `<div id="p0"></div>`;
  right.innerHTML = ARENA ? subs(1) : `<div id="p1"></div>`;
  // the 3v3 title names classes and tags (full names would not fit)
  const short = (k) => (COMPACT ? `${H.units[k].class[0].toUpperCase()}${H.units[k].class.slice(1)} ${unitTag(k)}` : H.units[k].name);
  const vs = ARENA ? TEAMS.map((m) => m.map(short).join(" + ")).join(" vs ") : `${H.units[0].name} vs ${H.units[1].name}`;
  $("title").textContent = `${(label || "").split("/").pop()}  ${vs} · seed ${H.seed} · ${H.ruleset}`;   // (a run's replay: its file name)
  $("title").title = $("title").textContent;
  const t = rec.trailer;
  const w = t.winner;
  const winner = ARENA ? `Team ${"AB"[w]}` : (H.units[w] || {}).name;
  $("result").innerHTML = w === 0 || w === 1
    ? `<span class="badge win">${winner} wins</span> <span class="muted">${t.end_reason} · ${t.seconds.toFixed(1)} s</span>`
    : `<span class="badge">${t.end_reason}</span> <span class="muted">${t.seconds.toFixed(1)} s</span>`;
  $("scrub").max = frames.length - 1;
  precompute();
  buildLog();
  camInit = false;
  petSet = null;
  // key auras next to the units, and which spells a pet casts (keyauras.js); the log then names the pets.
  // rec.ready settles once both the ruleset data and the icons are in (the review renderer waits for it)
  const auras = KeyAuras.prepare(H).then(() => { if (rec === R) { petSet = null; buildLog(); render(); } });
  seek(0);
  rec.ready = Promise.all([auras, loadIcons(rec)]);
}

/* Icon names come from the header (older replays: from the ruleset data). The page re-renders once images
 * are found; without any, it stays text-only. */
async function loadIcons(rec) {
  const h = rec.header;
  await Icons.fillFromRuleset(h).catch(() => {});
  if (await Icons.want([...h.units, ...h.spells, ...h.auras].map((x) => x.icon)) && rec === R) { buildLog(); render(); }
}

function precompute() {
  cumDmg = []; hpSeries = H.units.map(() => []);
  cumHeal = []; cumHealed = []; cumAbs = [];
  castTgt = H.units.map(() => new Int8Array(frames.length).fill(-1));
  const d = H.units.map(() => 0), hd = H.units.map(() => 0), ht = H.units.map(() => 0), ab = H.units.map(() => 0);
  const aim = H.units.map(() => -1);
  frames.forEach((f, i) => {
    for (const e of f.e) {
      if (e[0] === E.EV_DAMAGE && e[1] >= 0 && e[1] < NU) d[e[1]] += e[5];
      else if (e[0] === E.EV_HEAL) {   // healing done and taken (the sheep's regeneration, a debuff's, is taken only)
        if (e[1] >= 0 && e[1] < NU && !(e[4] >= 0 && (names.auras[e[4]] || {}).debuff)) hd[e[1]] += e[5];
        if (e[2] >= 0 && e[2] < NU) ht[e[2]] += e[5];
      } else if (e[0] === E.EV_ABSORB && e[2] >= 0 && e[2] < NU) ab[e[2]] += e[5];
      else if (e[0] === E.EV_CAST_START && e[1] >= 0 && e[1] < NU) aim[e[1]] = e[2];
    }
    cumDmg.push(d.slice()); cumHeal.push(hd.slice()); cumHealed.push(ht.slice()); cumAbs.push(ab.slice());
    for (let k = 0; k < NU; k++) {
      hpSeries[k].push(f.u[k][U.HP] / H.units[k].max_hp);
      castTgt[k][i] = f.u[k][U.CAST] >= 0 ? aim[k] : -1;
    }
  });
}

function formatEvent(e) {
  const [type, src, dst, spell, aura, amount, outcome, flags, extra] = e;
  const kind = rev.ev[type];
  const who = (i) => (i >= 0 && i < NU ? H.units[i].name : "?");
  switch (kind) {
    case "DAMAGE": {
      const what = flags & 1 ? auraLabel(aura) : spellLabel(spell);
      const out = rev.out[outcome];
      return { u: src, crit: out === "CRIT", text: `${what} → ${who(dst)} ${out === "HIT" || out === "CRIT" ? amount : ""}${out !== "HIT" ? " " + out : ""}${flags & 1 ? " (tick)" : ""}` };
    }
    case "AURA_APPLY": case "AURA_REFRESH": {
      const tail = ` (${(amount / 1000).toFixed(1)}s)${flags & 4 ? " [proc]" : ""}${kind === "AURA_REFRESH" ? " refresh" : ""}`;
      return src === dst ? { u: dst, text: `gains ${auraLabel(aura)}${tail}` }
                         : { u: src, text: `${auraLabel(aura)} → ${who(dst)}${tail}` };
    }
    case "AURA_REMOVE": return { u: dst, text: `loses ${auraLabel(aura)}${flags & 1 ? " (removed early)" : ""}` };
    case "CAST_START": return isAutoRepeat(spell)   // a wand: an ongoing state, the first shot after the wind-up
      ? { u: src, text: `starts ${spellLabel(spell)} (first shot in ${amount} ms)` }
      : { u: src, text: `begins ${spellLabel(spell)} (${amount} ms)` };
    case "CAST_SUCCESS": {   // a pet's spell (Freeze): its pet casts it; a spell on a friend names the friend
      const pa = petAuraOf(spell);
      const on = friendlyCast(spell, src, dst) ? ` → ${who(dst)}` : "";
      if (isAutoRepeat(spell)) return { u: src, dim: true, text: `${spellLabel(spell)} fires` };   // each wand shot
      return { u: src, text: pa >= 0 ? `${auraLabel(pa)} casts ${spellLabel(spell)}` : `casts ${spellLabel(spell)}${on}` };
    }
    case "CAST_FAIL": return { u: src, dim: true, text: `${spellLabel(spell)} failed: ${rev.fail[extra] || extra}` };
    case "CAST_INTERRUPT": return isAutoRepeat(spell)   // a wand ends: another cast, moving, a lost target
      ? { u: src, dim: true, text: `stops ${spellLabel(spell)}` }
      : { u: src, text: `${spellLabel(spell)} interrupted (${rev.fail[extra] || extra})` };
    case "PUSHBACK": {   // a cast bar is pushed back (+ms), a channel loses time (-ms)
      const sign = amount > 0 ? "+" : amount < 0 ? "\u2212" : "";
      return { u: dst, text: `${spellLabel(spell)} pushed back ${sign}${Math.abs(amount)} ms (#${extra})` };
    }
    case "ENERGIZE": return { u: src, dim: flags & 1, text: `+${amount} power (${spell >= 0 ? spellLabel(spell) : auraLabel(aura)})` };
    case "PROC": {   // procs without an aura (Ruthlessness, Blackout, Retaliation, poisons): the proc's own name
      const pr = H.procs && H.procs[extra] ? H.procs[extra] : null;
      const pk = pr ? pr.key.replace(/_/g, " ") : `#${extra}`;
      const cast = pr && pr.spell >= 0 ? ` → ${spellLabel(pr.spell)}` : "";   // ABI 18: the spell a proc casts
      return { u: src, dim: aura < 0, text: aura >= 0 ? `proc → ${auraLabel(aura)}` : `proc: ${pk}${cast}` };
    }
    case "HEAL": {   // a heal over time (aura) or a direct heal (spell); a friend's heal names the healer
      const what = aura >= 0 ? auraLabel(aura) : spellLabel(spell), crit = rev.out[outcome] === "CRIT" ? " (crit)" : "";
      return src >= 0 && src < NU && src !== dst ? { u: src, text: `${what} heals ${who(dst)} ${amount}${crit}` }
                                                 : { u: dst, text: `heals ${amount} (${what})${crit}` };
    }
    case "IMMUNE": return { u: dst, text: `immune to ${auraLabel(aura)} (${extra === 1 ? "mechanic immunity" : "DR"})` };
    case "CHARGE_END": return { u: src, text: `charge arrives` };
    case "LEAP": return { u: src, text: `blinks ${(amount / 100).toFixed(1)} yd` };
    case "DEATH": return { u: dst, crit: true, text: `${who(dst)} ${ARENA ? "dies" : "is defeated (duel over)"}` };
    case "FLED": return { u: src, crit: true, text: `${who(src)} fled the duel area` };
    case "QUEUE": return { u: src, dim: true, text: `queues ${spellLabel(spell)}` };
    case "TIMEOUT": return { u: -1, crit: true, text: `TIMEOUT` };
    case "ABSORB": return { u: dst, text: `absorbs ${amount} (${flags & 1 ? auraLabel(aura) : spellLabel(spell)})` };
    case "INTERRUPT": return { u: src, crit: true, text: `interrupts ${who(dst)}'s ${spellLabel(spell)}: ${SCHOOLS[extra] || extra} locked ${(amount / 1000).toFixed(1)}s` };
    case "STEALTH": return { u: src, text: amount ? "enters stealth" : "leaves stealth" };
    case "ORB": return amount ? { u: -1, text: `Shadow Sight orb ${extra + 1} appears` } : { u: src, text: `takes Shadow Sight orb ${extra + 1}` };
    case "COMBO": return { u: src, dim: true, text: `combo points ${amount}${extra < 0 ? " (spent " + (-extra) + ")" : ""}` };
    case "DISPEL": return relation(src, dst) === "ally" && spell >= 0   // a friend's dispel (the priest) names the friend
      ? { u: src, text: `${spellLabel(spell)} removes ${auraLabel(aura)} from ${who(dst)}` }
      : { u: dst, text: `${auraLabel(aura)} dispelled` };
    case "RESET_CD": return { u: src, text: `cooldown reset: ${spellLabel(spell)}` };
    case "REFLECT": return { u: dst, text: `reflects ${spellLabel(spell)}` };
    default: return { u: src, text: `${kind}` };
  }
}

function buildLog() {
  const log = $("log");
  log.innerHTML = "";
  logRows = [];
  const frag = document.createDocumentFragment();
  frames.forEach((f, i) => {
    for (const e of f.e) {
      const ev = formatEvent(e);
      if (ev.dim && rev.ev[e[0]] === "CAST_FAIL") continue;   // failed presses: noise
      const row = document.createElement("div");
      row.className = `row u${ev.u}${ev.crit ? " crit" : ""}`;
      const name = ev.u >= 0 && ev.u < NU ? H.units[ev.u].name.split(" (")[0] + (ARENA ? " " + unitTag(ev.u) : "") : "";
      row.innerHTML = `<span class="tt">${(f.t * H.config.tick_ms / 1000).toFixed(2).padStart(6)}</span> <span class="who">${name}</span> ${ev.text}`;
      row.onclick = () => seek(i);
      frag.appendChild(row);
      logRows.push({ i, el: row });
    }
  });
  log.appendChild(frag);
  logPast = -1;
}

function updateLog() {
  let last = -1;
  for (let j = 0; j < logRows.length; j++) {
    const past = logRows[j].i <= cur;
    logRows[j].el.classList.toggle("past", past);
    logRows[j].el.classList.toggle("now", logRows[j].i === cur);
    if (past) last = j;
  }
  if (last !== logPast && last >= 0) {
    const el = logRows[last].el, box = $("log");
    if (el.offsetTop < box.scrollTop || el.offsetTop > box.scrollTop + box.clientHeight - 20)
      box.scrollTop = el.offsetTop - box.clientHeight / 2;
  }
  logPast = last;
}

function hasState(st, name) { return (st & E["US_" + name]) !== 0; }
/* a cast bar shows the unit's own cast, never one under loss of control (stunned, incl. Ice Block, sap, gouge and
 * cower; polymorphed or blinded; feared: the engine cancels those casts) and never a pet's */
const castShown = (u) => u[U.CAST] >= 0 && petAuraOf(u[U.CAST]) === -1
  && !["STUNNED", "CONFUSED", "FEARED"].some((s) => E["US_" + s] !== undefined && hasState(u[U.ST], s));

/* ---- pets ---- */
/* The simulation's pets (the Water Elemental, Mirror Image) are auras on their owner that cast at the owner's target,
 * so their spells' projectiles and events name the owner as the source; keyauras.js tells which spells are a pet's
 * (ruleset data). The map draws a pet as a small marker beside its owner while its aura is up: its bolts start there
 * and its casts pop up there. Spots as in the 3D view: [yards toward the owner's target, yards to the right]. */
const PET_SPOTS = [["water_elemental", [[-1.2, 2.4]]], ["mirror_image", [[0.6, -1.8], [-1.2, -2.0], [0.9, 1.7]]]];
let petSet = null;   // header aura indices that stand for a pet (from the spells they cast)
const petAuraOf = (sp) => (sp >= 0 && KeyAuras.petAura ? KeyAuras.petAura(sp) : -1);
function petAuras() {
  if (!petSet) { petSet = new Set(); names.spells.forEach((_, sp) => { const a = petAuraOf(sp); if (a >= 0) petSet.add(a); }); }
  return petSet;
}
/* unit k's pets at frame f: [{a: aura index, elem: the Water Elemental, pts: [[x, y], ...] (sim yards)}] */
function petSpots(f, k) {
  const set = petAuras();
  if (!set.size) return [];
  const u = f.u[k], out = [];
  // the arena: the victim (ABI 9: pets go for the last enemy targeted, whoever is selected now), else the target
  let t = ARENA ? (u.length > U.VIC && relation(k, u[U.VIC]) === "enemy" ? u[U.VIC] : u.length > U.TGT ? u[U.TGT] : -1) : 1 - k;
  if (t < 0 || t >= NU || teamOf(t) === teamOf(k) || hasState(f.u[t][U.ST], "DEAD")) {   // else its nearest living enemy
    let bd = Infinity;
    t = -1;
    f.u.forEach((v, j) => {
      const d = Math.hypot(v[U.X] - u[U.X], v[U.Y] - u[U.Y]);
      if (teamOf(j) !== teamOf(k) && !hasState(v[U.ST], "DEAD") && d < bd) { bd = d; t = j; }
    });
  }
  const v = t >= 0 ? f.u[t] : null;
  const th = v && Math.hypot(v[U.X] - u[U.X], v[U.Y] - u[U.Y]) > 0.5 ? Math.atan2(v[U.Y] - u[U.Y], v[U.X] - u[U.X]) : u[U.F];
  const c = Math.cos(th), s = Math.sin(th);   // toward the target (c, s), its right (s, -c)
  for (const a of f.a[k]) {
    if (!set.has(a[0]) || out.some((p) => p.a === a[0])) continue;
    const key = (names.auras[a[0]] || {}).key || "", spec = PET_SPOTS.find(([p]) => key === p || key.startsWith(p + "_"));
    out.push({ a: a[0], elem: !!spec && spec[0] === "water_elemental",
               pts: (spec ? spec[1] : [[-1.0, 1.3]]).map(([fw, rt]) => [u[U.X] + c * fw + s * rt, u[U.Y] + s * fw - c * rt]) });
  }
  return out;
}
/* the nearest living enemy of unit k at frame f (the nearest dead one when all are dead; -1 without enemies) */
function nearestFoe(f, k) {
  let best = -1, bd = Infinity;
  for (let j = 0; j < NU; j++) {
    if (teamOf(j) === teamOf(k)) continue;
    const v = f.u[j], d = Math.hypot(v[U.X] - f.u[k][U.X], v[U.Y] - f.u[k][U.Y]) + (hasState(v[U.ST], "DEAD") ? 1e6 : 0);
    if (d < bd) { bd = d; best = j; }
  }
  return best;
}
/* the markers: the elemental a water-blue disc (its icon when the icons are there), each image a faint copy of the
 * owner's class icon (a lilac dot without icons) */
function drawPets(g, f, sx, sy, s) {
  for (let k = 0; k < NU; k++) {
    if (hasState(f.u[k][U.ST], "DEAD")) continue;
    for (const p of petSpots(f, k)) {
      const im = Icons.image(p.elem ? (names.auras[p.a] || {}).icon : H.units[k].icon);
      for (const [x, y] of p.pts) {
        const X = sx(x), Y = sy(y), r = p.elem ? Math.max(6, 0.8 * s) : Math.max(4.5, 0.55 * s);
        g.globalAlpha = p.elem ? 0.95 : 0.55;
        g.beginPath(); g.arc(X, Y, r, 0, 2 * Math.PI);
        if (im) { g.save(); g.clip(); g.drawImage(im, X - r, Y - r, 2 * r, 2 * r); g.restore(); }
        else { g.fillStyle = p.elem ? "#2f7fd0" : "#a99cf0"; g.fill(); }
        g.lineWidth = 1.5; g.strokeStyle = p.elem ? "#bfe6ff" : "#d6ccff";
        g.beginPath(); g.arc(X, Y, r, 0, 2 * Math.PI); g.stroke();
      }
      g.globalAlpha = 1;
    }
  }
}

/* the arena tag beside a unit's name: its team and whom it has selected (a friend in bold, itself as "self") */
function teamTag(k, u) {
  if (!ARENA) return "";
  const t = u.length > U.TGT ? u[U.TGT] : -1, rel = relation(k, t);
  const tgt = rel === "self" ? ` · target <b class="tgt-ally">self</b>` : rel === "ally" ? ` · target <b class="tgt-ally">${unitTag(t)}</b>`
    : rel === "enemy" ? " · target " + unitTag(t) : "";
  return `<span class="team-tag t${teamOf(k)}">team ${"AB"[teamOf(k)]}${tgt}</span>`;
}
/* healing and absorbs so far (shown when there are any): done by the unit, taken, damage its shields absorbed */
function healLine(k) {
  const hd = cumHeal[cur][k], ht = cumHealed[cur][k], ab = cumAbs[cur][k], b = (v) => `<b style="color:var(--text)">${v}</b>`;
  return [hd ? `healing done ${b(hd)}` : "", ht && ht !== hd ? `taken ${b(ht)}` : "", ab ? `absorbed ${b(ab)}` : ""].filter(Boolean).join(" · ");
}
const hasShield = (f, k) => f.a[k].some((a) => isAbsorbAura(a[0]));

/* the cast bar: the cast in progress, else a running wand (striped, PALETTE.wand: the time to its next shot of the
 * 1.8 s cycle), else idle */
function castBar(f, k, u, casting, castPct, on, digits) {
  const w = casting ? null : wandOf(f, k);
  if (w) {
    const cyc = Math.max(1, (names.spells[w[0]] || {}).cooldown_ms || 1800), pct = Math.max(0, 1 - w[2] / cyc) * 100;
    return `<div class="bar cast wand"><div class="fill" style="width:${pct}%"></div>
      <div class="label">${spellName(w[0])} ⟳ ${(w[2] / 1000).toFixed(digits)}s</div></div>`;
  }
  return `<div class="bar cast${casting ? "" : " idle"}"><div class="fill" style="width:${castPct}%"></div>
      <div class="label">${casting ? `${spellName(u[U.CAST])}${on} ${(u[U.CREM] / 1000).toFixed(digits)}s` : "—"}</div></div>`;
}

function renderPanel(k) {
  if (COMPACT) return renderCompactPanel(k);
  const f = frames[cur], u = f.u[k], unit = H.units[k];
  const hpPct = Math.max(0, u[U.HP] / unit.max_hp * 100);
  const powPct = unit.max_power > 0 ? Math.max(0, u[U.POW] / unit.max_power * 100) : 0;
  const casting = castShown(u);   // (not under loss of control, nor a pet's)
  const castPct = casting && u[U.CTOT] > 0 ? (1 - u[U.CREM] / u[U.CTOT]) * 100 : 0;
  const st = u[U.ST];
  const flags = ["STUNNED", "ROOTED", "FROZEN", "SILENCED", "CHARGING", "STEALTHED", "FEARED", "CONFUSED", "DISARMED",
    "INVULN"].filter((s) => E["US_" + s] !== undefined && hasState(st, s));
  const stance = u.length > U.STANCE ? stanceName(u[U.STANCE]) : "";
  const cp = u.length > U.CP && unit.power === "energy"
    ? `<span class="combo">${[0, 1, 2, 3, 4].map((i) => `<i class="${i < u[U.CP] ? "on" : ""}"></i>`).join("")}</span>` : "";
  const locks = u.length > U.LOCKS && Array.isArray(u[U.LOCKS])
    ? u[U.LOCKS].map((ms, sc) => ms > 0 ? `${SCHOOLS[sc]} locked ${fmtS(ms)}` : "").filter(Boolean).join(" · ") : "";
  const queued = u.length > U.NEXT && u[U.NEXT] >= 0 ? ` · next swing: ${spellName(u[U.NEXT])}` : "";
  const slots = unit.slots.map((sp, j) => {
    const cd = f.cd[k][j] || 0, tot = names.spells[sp].cooldown_ms || 1;
    const q = u[U.Q] === sp ? " queued" : "";
    return `<div class="slot${q}"><div class="cd" style="width:${Math.min(100, cd / tot * 100)}%"></div>${Icons.img(names.spells[sp].icon)}
      <span class="nm">${names.spells[sp].name}</span><span class="tm${cd > 0 ? "" : " rdy"}">${cd > 0 ? fmtS(cd) : "ready"}</span></div>`;
  }).join("");
  const auras = f.a[k].filter((a) => !names.auras[a[0]].hidden)
    .sort((a, b) => (names.auras[b[0]].debuff - names.auras[a[0]].debuff))
    .map((a) => `<div class="aura${names.auras[a[0]].debuff ? " debuff" : ""}"><span>${Icons.img(names.auras[a[0]].icon)}${auraName(a[0])}${a[4] > 1 ? " ×" + a[4] : ""}</span>
      <span class="t">${a[2] < 0 ? "∞" : fmtS(a[2])}</span></div>`).join("");
  const bd = (R.trailer.breakdown || {})[String(k)] || {};
  const total = Object.values(bd).reduce((s, v) => s + v.damage, 0) || 1;
  const dmgIcon = {};   // breakdown rows are keyed by spell/aura name ("Melee" has no icon: blank spacer)
  for (const x of [...names.auras, ...names.spells]) if (x.class === unit.class_key && x.icon) dmgIcon[x.name] = x.icon;
  const rowName = (n) => (Icons.any()
    ? `<span class="with-icon">${Icons.img(dmgIcon[n]) || `<span class="icon"></span>`}<span>${n}</span></span>` : n);
  const rows = Object.entries(bd).sort((a, b) => b[1].damage - a[1].damage)
    .map(([n, v]) => `<tr><td>${rowName(n)}</td><td class="num">${v.damage}</td><td class="num">${(v.damage / total * 100).toFixed(0)}%</td>
      <td class="num">${v.hits}/${v.crits}/${v.misses}</td></tr>`).join("");
  const tag = teamTag(k, u), heal = healLine(k);
  $("p" + k).innerHTML = `
    <h2 style="color:${unit.color}">${Icons.img(unit.icon)}${unit.name}${tag}</h2>
    <div class="muted">${unit.race ? unit.race + " " : ""}${unit.class} · ${unit.bot === "none" ? "agent" : "bot: " + unit.bot}${stance ? " · <b>" + stance + "</b>" : ""} ${cp}</div>
    <div class="bar hp${hasShield(f, k) ? " shielded" : ""}"><div class="fill" style="width:${hpPct}%"></div><div class="label">${Math.round(u[U.HP])} / ${unit.max_hp} (${hpPct.toFixed(0)}%)</div></div>
    <div class="bar ${unit.power}"><div class="fill" style="width:${powPct}%"></div><div class="label">${unit.power} ${Math.round(u[U.POW])} / ${unit.max_power}</div></div>
    ${castBar(f, k, u, casting, castPct, "", 2)}
    <div class="state-line">GCD ${u[U.GCD] > 0 ? fmtS(u[U.GCD]) : "ready"} · speed ${(u[U.SPD] * 100).toFixed(0)}%
      ${flags.length ? " · <b>" + flags.join(" ") + "</b>" : ""}${u[U.OOB] > 0 ? ` · <b style="color:var(--bad)">out of bounds ${fmtS(u[U.OOB])}</b>` : ""}${queued}
      ${locks ? `<br><b style="color:var(--bad)">${locks}</b>` : ""}</div>
    <div class="slots">${slots}</div>
    <div class="auras">${auras || '<span class="muted">no auras</span>'}</div>
    <div class="muted" style="margin-top:8px">damage done so far: <b style="color:var(--text)">${cumDmg[cur][k]}</b></div>
    ${heal ? `<div class="muted">${heal}</div>` : ""}
    <table style="margin-top:6px"><tr><th>ability</th><th class="num">dmg</th><th class="num">%</th><th class="num">hit/crit/miss</th></tr>${rows}</table>`;
}

/* 3v3: three units a side, so a compact panel each: name, team and target, health (a shield: glowing border), power,
 * cast bar, state, every ability as a small icon with its cooldown (dark from the top for the part still to go, the
 * seconds left; gold border while it is cast or queued), auras as chips, damage / healing / absorbs so far, and the
 * damage breakdown folded away (it stays open once unfolded) */
function renderCompactPanel(k) {
  const f = frames[cur], u = f.u[k], unit = H.units[k];
  const hpPct = Math.max(0, u[U.HP] / unit.max_hp * 100);
  const powPct = unit.max_power > 0 ? Math.max(0, u[U.POW] / unit.max_power * 100) : 0;
  const casting = castShown(u), castPct = casting && u[U.CTOT] > 0 ? (1 - u[U.CREM] / u[U.CTOT]) * 100 : 0;
  const st = u[U.ST], dead = hasState(st, "DEAD");
  const flags = ["STUNNED", "ROOTED", "FROZEN", "SILENCED", "CHARGING", "STEALTHED", "FEARED", "CONFUSED", "DISARMED", "INVULN"]
    .filter((s) => E["US_" + s] !== undefined && hasState(st, s));
  const stance = u.length > U.STANCE ? stanceName(u[U.STANCE]).replace(/ Stance$/, "") : "";
  const cp = u.length > U.CP && unit.power === "energy"
    ? `<span class="combo">${[0, 1, 2, 3, 4].map((i) => `<i class="${i < u[U.CP] ? "on" : ""}"></i>`).join("")}</span>` : "";
  const ct = casting ? castTgt[k][cur] : -1, on = casting && friendlyCast(u[U.CAST], k, ct) ? ` → ${unitTag(ct)}` : "";
  const cells = unit.slots.map((sp, j) => {
    const d = names.spells[sp] || {}, cd = f.cd[k][j] || 0, tot = d.cooldown_ms || 0;
    const cls = u[U.CAST] === sp || u[U.Q] === sp ? " hot" : "";
    const cover = cd > 0 ? Math.min(100, tot > 0 ? cd / tot * 100 : 100) : 0;
    const sec = cd > 0 ? (cd < 3000 ? (cd / 1000).toFixed(1) : String(Math.ceil(cd / 1000))) : "";
    const face = Icons.img(d.icon) || `<b>${KeyAuras.abbr ? KeyAuras.abbr(d.name) : (d.name || "?").slice(0, 3)}</b>`;
    return `<div class="cdc${cls}${cd > 0 ? " cd" : ""}" title="${d.name || ""}${cd > 0 ? " · " + fmtS(cd) : " · ready"}">${face}<i style="height:${cover}%"></i>${sec ? `<span>${sec}</span>` : ""}</div>`;
  }).join("");
  const chips = f.a[k].filter((a) => !names.auras[a[0]].hidden)
    .sort((a, b) => (names.auras[b[0]].debuff - names.auras[a[0]].debuff))
    .map((a) => `<span class="aura${names.auras[a[0]].debuff ? " debuff" : ""}${isAbsorbAura(a[0]) ? " shield" : ""}">${Icons.img(names.auras[a[0]].icon)}${auraName(a[0])}${a[4] > 1 ? " ×" + a[4] : ""}<span class="t">${a[2] < 0 ? "∞" : fmtS(a[2])}</span></span>`).join("");
  const bd = (R.trailer.breakdown || {})[String(k)] || {};
  const total = Object.values(bd).reduce((s, v) => s + v.damage, 0) || 1;
  const rows = Object.entries(bd).sort((a, b) => b[1].damage - a[1].damage)
    .map(([n, v]) => `<tr><td>${n}</td><td class="num">${v.damage}</td><td class="num">${(v.damage / total * 100).toFixed(0)}%</td><td class="num">${v.hits}/${v.crits}/${v.misses}</td></tr>`).join("");
  const heal = healLine(k);
  $("p" + k).className = "sub-panel" + (dead ? " dead" : "");
  $("p" + k).innerHTML = `
    <h2 style="color:${unit.color}">${Icons.img(unit.icon)}${unit.name}${teamTag(k, u)}</h2>
    <div class="state-line">${unit.bot === "none" ? "agent" : "bot"}${stance ? " · <b>" + stance + "</b>" : ""}${dead ? ' · <b class="dead-tag">dead</b>'
      : ` · GCD ${u[U.GCD] > 0 ? fmtS(u[U.GCD]) : "ready"}${Math.abs(u[U.SPD] - 1) > 0.005 ? ` · speed ${(u[U.SPD] * 100).toFixed(0)}%` : ""}${flags.length ? " · <b>" + flags.join(" ") + "</b>" : ""}`}</div>
    <div class="bar hp${hasShield(f, k) ? " shielded" : ""}"><div class="fill" style="width:${hpPct}%"></div><div class="label">${Math.round(u[U.HP])} / ${unit.max_hp} (${hpPct.toFixed(0)}%)</div></div>
    <div class="bars2"><div class="bar ${unit.power}"><div class="fill" style="width:${powPct}%"></div><div class="label">${unit.power} ${Math.round(u[U.POW])}${cp}</div></div>
      ${castBar(f, k, u, casting, castPct, on, 1)}</div>
    <div class="cdgrid">${cells}</div>
    <div class="auras chips">${chips || '<span class="muted">no auras</span>'}</div>
    <details class="bd" data-k="${k}"${bdOpen[k] ? " open" : ""}><summary>damage <b>${cumDmg[cur][k]}</b>${heal ? " · " + heal : ""}</summary>
      <table><tr><th>ability</th><th class="num">dmg</th><th class="num">%</th><th class="num">h/c/m</th></tr>${rows}</table></details>`;
}

/* ---- arena ---- */
/* A row of icons for a unit's other timed auras (debuffs first; the key auras have their own strip), each
 * with a dark overlay for the elapsed part and its stack/charge count. Returns the y below the row, or 0
 * when nothing was drawn (no icons). */
function drawAuraRow(g, list, x, y) {
  const shown = list.filter((a) => { const ad = names.auras[a[0]]; return ad && !ad.hidden && a[2] >= 0 && Icons.image(ad.icon) && !KeyAuras.isKey(a[0]); })
    .sort((a, b) => (names.auras[b[0]].debuff - names.auras[a[0]].debuff) || (b[2] - a[2])).slice(0, 7);
  if (!shown.length) return 0;
  const sz = 18, gap = 3, w = shown.length * (sz + gap) - gap;
  shown.forEach((a, i) => {
    const ad = names.auras[a[0]], ix = x - w / 2 + i * (sz + gap);
    g.drawImage(Icons.image(ad.icon), ix, y, sz, sz);
    const elapsed = a[3] > 0 ? Math.min(1, Math.max(0, 1 - a[2] / a[3])) : 0;
    if (elapsed > 0) { g.fillStyle = "rgba(0,0,0,0.55)"; g.fillRect(ix, y, sz, sz * elapsed); }
    if (ad.debuff) {   // a debuff: heavy border and a notch in the top-left corner (shape, not only hue)
      g.lineWidth = 2.5; g.strokeStyle = PALETTE.debuff; g.strokeRect(ix + 1, y + 1, sz - 2, sz - 2);
      g.fillStyle = PALETTE.debuff; g.beginPath(); g.moveTo(ix, y); g.lineTo(ix + 7, y); g.lineTo(ix, y + 7); g.fill();
    } else { g.lineWidth = 1; g.strokeStyle = PALETTE.buff; g.strokeRect(ix + 0.5, y + 0.5, sz - 1, sz - 1); }
    if (a[4] > 1) {
      g.font = "bold 10px system-ui"; g.textAlign = "right"; g.fillStyle = "#000"; g.fillText(String(a[4]), ix + sz, y + sz + 1);
      g.fillStyle = "#fff"; g.fillText(String(a[4]), ix + sz - 1, y + sz);
      g.textAlign = "center";
    }
  });
  return y + sz + 4;
}

/* Spells a unit cast in the last second pop up beside it (icon, or the name without icons) and fade; the
 * major instants pop up in the key-aura strip instead. pet: a pet aura, for that pet's casts instead of the unit's own. */
function drawCastPops(g, k, x, y, side, pet = -1) {
  const win = Math.round(1000 / H.config.tick_ms);
  const pops = [];
  for (let i = cur; i >= Math.max(0, cur - win) && pops.length < 3; i--)
    for (const e of frames[i].e) {
      if (e[0] === E.EV_CAST_SUCCESS && e[1] === k && e[3] >= 0 && !KeyAuras.isPop(e[3]) && petAuraOf(e[3]) === pet) pops.push([e[3], (cur - i) / win]);
    }
  const a0 = g.globalAlpha;
  pops.forEach(([sp, age], j) => {
    const im = Icons.image((names.spells[sp] || {}).icon);
    g.globalAlpha = a0 * (1 - age);
    const px = x + side * (j * 30 + age * 10), py = y - 26 - age * 14;
    if (im) {
      g.drawImage(im, px, py, 26, 26);
      g.lineWidth = 1.5; g.strokeStyle = "#f0b232"; g.strokeRect(px + 0.5, py + 0.5, 25, 25);
    } else {
      g.font = "bold 11px system-ui"; g.textAlign = side > 0 ? "left" : "right"; g.fillStyle = "#f0d68a";
      g.fillText(spellName(sp), side > 0 ? px : px + 26, py + 16);
      g.textAlign = "center";
    }
  });
  g.globalAlpha = a0;
}

/* Ice Block: a translucent block of ice around the unit (immune, not stunned) */
function drawIceBlock(g, x, y, r) {
  const b = r * 1.45;
  g.fillStyle = "rgba(160,220,255,0.28)"; g.fillRect(x - b, y - b, 2 * b, 2 * b);
  g.save(); g.shadowColor = "#7fd0ff"; g.shadowBlur = 12;
  g.lineWidth = 2; g.strokeStyle = "#d4f1ff"; g.strokeRect(x - b, y - b, 2 * b, 2 * b);
  g.restore();
  g.strokeStyle = "rgba(255,255,255,0.65)"; g.lineWidth = 1.2; g.beginPath();   // glints
  g.moveTo(x - b * 0.75, y - b * 0.35); g.lineTo(x - b * 0.35, y - b * 0.75);
  g.moveTo(x + b * 0.3, y + b * 0.8); g.lineTo(x + b * 0.8, y + b * 0.3);
  g.stroke();
}

/* spells cast on a friend (heals, shields, buffs; ABI 9): a glowing beam from the caster to the friend while the cast
 * lasts (a bead runs along it with the cast's progress), and a fading one for half a second after it lands; the heal
 * colour for a heal or a shield, yellow for another buff (palette.js). Which spells are a friend's comes from the ruleset data (keyauras.js). */
function drawFriendlyCasts(g, f, sx, sy) {
  if (!ARENA) return;
  const beam = (a, b, color, alpha, width, bead = -1) => {
    g.save(); g.globalAlpha = alpha; g.strokeStyle = color; g.lineWidth = width; g.shadowColor = color; g.shadowBlur = 10;
    g.beginPath(); g.moveTo(sx(a[U.X]), sy(a[U.Y])); g.lineTo(sx(b[U.X]), sy(b[U.Y])); g.stroke();
    if (bead >= 0) {
      g.fillStyle = "#ffffff"; g.beginPath();
      g.arc(sx(a[U.X] + (b[U.X] - a[U.X]) * bead), sy(a[U.Y] + (b[U.Y] - a[U.Y]) * bead), 3, 0, 2 * Math.PI); g.fill();
    }
    g.restore();
  };
  const colorOf = (sp) => (KeyAuras.isHeal && KeyAuras.isHeal(sp) ? HEAL_COLOR : BUFF_COLOR);
  for (let k = 0; k < NU; k++) {   // casts in progress at a friend
    const u = f.u[k], t = castTgt[k][cur];
    if (!castShown(u) || !friendlyCast(u[U.CAST], k, t) || hasState(f.u[t][U.ST], "DEAD")) continue;
    beam(u, f.u[t], colorOf(u[U.CAST]), 0.55, 2, u[U.CTOT] > 0 ? 1 - u[U.CREM] / u[U.CTOT] : -1);
  }
  const win = Math.round(500 / H.config.tick_ms);   // and the ones that landed in the last half second
  for (let i = cur; i >= Math.max(0, cur - win); i--) {
    for (const e of frames[i].e) {
      if (e[0] !== E.EV_CAST_SUCCESS || petAuraOf(e[3]) !== -1 || !friendlyCast(e[3], e[1], e[2])) continue;
      beam(f.u[e[1]], f.u[e[2]], colorOf(e[3]), 0.9 * (1 - (cur - i) / (win + 1)), 3);
    }
  }
}
/* 1 -> 0 over 0.3 s after unit k's shield absorbed a hit */
function absorbFlash(k) {
  const win = Math.round(300 / H.config.tick_ms);
  for (let i = cur; i >= Math.max(0, cur - win); i--) for (const e of frames[i].e) if (e[0] === E.EV_ABSORB && e[2] === k) return 1 - (cur - i) / (win + 1);
  return 0;
}
/* the alive counts per team and, with the growing dampening on, its value (frame field "dp") */
function arenaStatus(f) {
  const up = [0, 1].map((t) => TEAMS[t].filter((k) => !hasState(f.u[k][U.ST], "DEAD")).length);
  const dp = typeof f.dp === "number" ? ` · <b class="damp" title="growing dampening: healing taken and new absorb shields shrink by this much">dampening ${+f.dp.toFixed(1)}%</b>` : "";
  return `team A ${up[0]}/${TEAMS[0].length} · team B ${up[1]}/${TEAMS[1].length} alive${dp}`;
}

/* the camera's goal at frame f: the bounding circle of the living units (all of them once everyone is down) */
function camTarget(f) {
  if ($("optFollow").checked) {
    let live = f.u.filter((u) => !hasState(u[U.ST], "DEAD"));
    if (live.length < 2) live = f.u;
    const xs = live.map((u) => u[U.X]), ys = live.map((u) => u[U.Y]);
    return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2,
            Math.max(16, Math.hypot(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) / 2 + 12)];
  }
  if (H.flag) return [H.flag.x, H.flag.y, (H.flag.out || H.arena.radius) + 6];
  return [0, 0, H.arena.radius + 4];
}
/* Review videos: the camera eases once per tick (the play loop's 0.12 / 0.08 per 60 Hz frame, scaled to the tick), so
 * a video frame depends on its tick only, however many ticks a frame skips. A jump back restarts it 100 ticks early. */
function reviewCamera() {
  const n = H.config.tick_ms / (1000 / 60), ap = 1 - Math.pow(1 - 0.12, n), az = 1 - Math.pow(1 - 0.08, n);
  if (!camInit || cur < camTick) {
    camTick = Math.max(0, cur - 100);
    [camX, camY, camHalf] = camTarget(frames[camTick]); camInit = true;
  }
  for (; camTick < cur; ) {
    const [tx, ty, th] = camTarget(frames[++camTick]);
    camX += (tx - camX) * ap; camY += (ty - camY) * ap; camHalf += (th - camHalf) * az;
  }
}

function drawArena() {
  const cv = $("arena"), dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth, Hh = cv.clientHeight;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(Hh * dpr)) {
    cv.width = Math.round(W * dpr); cv.height = Math.round(Hh * dpr);
  }
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = "#0a0c10"; g.fillRect(0, 0, W, Hh);
  const f = frames[cur], u0 = f.u[0], u1 = f.u[1];
  if (REVIEW) reviewCamera();
  else {
    const [tx, ty, th] = camTarget(f);
    if (!camInit || !playing) { camX = tx; camY = ty; camHalf = th; camInit = true; }
    else { camX += (tx - camX) * 0.12; camY += (ty - camY) * 0.12; camHalf += (th - camHalf) * 0.08; }
  }
  const s = Math.min(W, Hh) / 2 / camHalf;
  const sx = (x) => W / 2 + (x - camX) * s, sy = (y) => Hh / 2 - (y - camY) * s;
  // grid
  g.lineWidth = 1;
  const step = camHalf > 40 ? 10 : 5;
  const x0 = Math.floor((camX - W / 2 / s) / step) * step, x1 = camX + W / 2 / s;
  const y0 = Math.floor((camY - Hh / 2 / s) / step) * step, y1 = camY + Hh / 2 / s;
  for (let x = x0; x <= x1; x += step) { g.strokeStyle = x % 10 === 0 ? "#171b23" : "#12151b"; g.beginPath(); g.moveTo(sx(x), 0); g.lineTo(sx(x), Hh); g.stroke(); }
  for (let y = y0; y <= y1; y += step) { g.strokeStyle = y % 10 === 0 ? "#171b23" : "#12151b"; g.beginPath(); g.moveTo(0, sy(y)); g.lineTo(W, sy(y)); g.stroke(); }
  // arena wall + duel flag rings
  g.strokeStyle = "#3a3f4b"; g.lineWidth = 2; g.beginPath();
  if (H.arena.shape === "square") g.rect(sx(-H.arena.radius), sy(H.arena.radius), 2 * H.arena.radius * s, 2 * H.arena.radius * s);
  else g.arc(sx(0), sy(0), H.arena.radius * s, 0, 2 * Math.PI);
  g.stroke();
  if (H.flag && H.flag.out > 0) {
    g.setLineDash([6, 6]); g.lineWidth = 1;
    g.strokeStyle = PALETTE.bad + "73"; g.beginPath(); g.arc(sx(H.flag.x), sy(H.flag.y), H.flag.out * s, 0, 2 * Math.PI); g.stroke();
    g.strokeStyle = "rgba(240,178,50,0.25)"; g.beginPath(); g.arc(sx(H.flag.x), sy(H.flag.y), H.flag.in * s, 0, 2 * Math.PI); g.stroke();
    g.setLineDash([]);
    g.fillStyle = "#f0b232"; g.fillRect(sx(H.flag.x) - 1, sy(H.flag.y) - 12, 2, 12);
    g.beginPath(); g.moveTo(sx(H.flag.x) + 1, sy(H.flag.y) - 12); g.lineTo(sx(H.flag.x) + 9, sy(H.flag.y) - 9); g.lineTo(sx(H.flag.x) + 1, sy(H.flag.y) - 6); g.fill();
  }
  // trails
  if ($("optTrails").checked) {
    for (let k = 0; k < NU; k++) {
      g.strokeStyle = H.units[k].color; g.lineWidth = 2;
      for (let i = Math.max(1, cur - 80); i <= cur; i++) {
        const a = frames[i - 1].u[k], b = frames[i].u[k];
        g.globalAlpha = 0.5 * (1 - (cur - i) / 80);
        g.beginPath(); g.moveTo(sx(a[U.X]), sy(a[U.Y])); g.lineTo(sx(b[U.X]), sy(b[U.Y])); g.stroke();
      }
    }
    g.globalAlpha = 1;
  }
  // ranges
  if ($("optRanges").checked) {
    for (let k = 0; k < NU; k++) {
      const u = f.u[k], unit = H.units[k];
      g.lineWidth = 1; g.setLineDash([3, 4]);
      if (unit.class === "warrior") {
        g.strokeStyle = "rgba(199,156,110,0.6)"; g.beginPath(); g.arc(sx(u[U.X]), sy(u[U.Y]), H.melee_range * s, 0, 2 * Math.PI); g.stroke();
      }
      unit.slots.forEach((sp, j) => {
        const nm = names.spells[sp].name;
        if (nm === "Frost Nova" && (f.cd[k][j] || 0) === 0) {
          g.strokeStyle = "rgba(105,204,240,0.45)"; g.beginPath(); g.arc(sx(u[U.X]), sy(u[U.Y]), 12.66 * s, 0, 2 * Math.PI); g.stroke();
        }
        if (nm === "Charge" && (f.cd[k][j] || 0) === 0) {
          g.strokeStyle = "rgba(199,156,110,0.25)";
          g.beginPath(); g.arc(sx(u[U.X]), sy(u[U.Y]), 11 * s, 0, 2 * Math.PI); g.stroke();
          g.beginPath(); g.arc(sx(u[U.X]), sy(u[U.Y]), 28 * s, 0, 2 * Math.PI); g.stroke();
        }
      });
      g.setLineDash([]);
    }
  }
  // arena pillars (line of sight)
  for (const p of H.pillars || []) {
    g.fillStyle = "#2b2f38"; g.strokeStyle = "#555c6b"; g.lineWidth = 2;
    g.beginPath(); g.arc(sx(p[0]), sy(p[1]), p[2] * s, 0, 2 * Math.PI); g.fill(); g.stroke();
  }
  // Shadow Sight orbs ("the eye"): pick-up circle while active, a faint ring while respawning
  if (f.o && H.orbs) {
    for (const o of f.o) {
      const ox = sx(o[0]), oy = sy(o[1]);
      if (o[2]) {
        g.fillStyle = "rgba(170,110,255,0.25)"; g.beginPath(); g.arc(ox, oy, H.orbs.radius * s, 0, 2 * Math.PI); g.fill();
        g.fillStyle = "#b48eff"; g.shadowColor = "#b48eff"; g.shadowBlur = 12;
        g.beginPath(); g.arc(ox, oy, Math.max(4, 0.6 * s), 0, 2 * Math.PI); g.fill(); g.shadowBlur = 0;
      } else if (o[3] >= 0) {
        g.strokeStyle = "rgba(170,110,255,0.25)"; g.setLineDash([2, 4]);
        g.beginPath(); g.arc(ox, oy, H.orbs.radius * s, 0, 2 * Math.PI); g.stroke(); g.setLineDash([]);
        g.fillStyle = "rgba(180,142,255,0.6)"; g.font = "10px sans-serif"; g.textAlign = "center";
        g.fillText(fmtS(o[3]), ox, oy + 3);
      }
    }
  }
  drawPets(g, f, sx, sy, s);   // pets beside their owners
  // projectiles: a pet's from the pet (Mirror Image's projectile is a bolt from each image), any other from its caster
  for (const p of f.p) {
    const a = f.u[p[1]], b = f.u[p[2]], pa = petAuraOf(p[0]);
    const pet = pa >= 0 ? petSpots(f, p[1]).find((q) => q.a === pa) : null;
    const fr = p[4] > 0 ? 1 - p[3] / p[4] : 1;
    for (const [x0, y0] of pet ? pet.pts : [[a[U.X], a[U.Y]]]) {
      const x = x0 + (b[U.X] - x0) * fr, y = y0 + (b[U.Y] - y0) * fr;
      g.fillStyle = "#bfe8ff"; g.shadowColor = "#69ccf0"; g.shadowBlur = 10;
      g.beginPath(); g.arc(sx(x), sy(y), Math.max(pet && pet.pts.length > 1 ? 2.5 : 3, (pet && pet.pts.length > 1 ? 0.35 : 0.5) * s), 0, 2 * Math.PI); g.fill();
      g.shadowBlur = 0;
    }
  }
  // arena: who targets whom (living units only): an enemy dashed in the team's colour (as before), a friend (a heal or a
  // buff on an ally, ABI 9) dotted in the friend colour with a small cross at the friend, itself a dotted ring; when the selection
  // is a friend, the victim its auto attack and pets keep on shows faintly
  if (ARENA) {
    const line = (a, b, color, alpha, dash, width) => {
      g.strokeStyle = color; g.globalAlpha = alpha; g.lineWidth = width; g.setLineDash(dash);
      g.beginPath(); g.moveTo(sx(a[U.X]), sy(a[U.Y])); g.lineTo(sx(b[U.X]), sy(b[U.Y])); g.stroke();
      g.setLineDash([]); g.globalAlpha = 1;
    };
    const bodyR = (k) => Math.max(Icons.image(H.units[k].icon) ? 13 : 7, 1.5 * s);   // as the bodies below
    for (let k = 0; k < NU; k++) {
      const u = f.u[k];
      if (u.length <= U.TGT || hasState(u[U.ST], "DEAD")) continue;
      const t = u[U.TGT], rel = relation(k, t), vic = u.length > U.VIC ? u[U.VIC] : -1;
      if (rel !== "enemy" && relation(k, vic) === "enemy" && !hasState(f.u[vic][U.ST], "DEAD"))
        line(u, f.u[vic], TEAM_COLORS[teamOf(k)], 0.16, [2, 6], 1);
      if (!rel || hasState(f.u[t][U.ST], "DEAD")) continue;
      const v = f.u[t];
      if (rel === "enemy") line(u, v, TEAM_COLORS[teamOf(k)], 0.35, [4, 5], 1);
      else if (rel === "ally") {
        line(u, v, FRIEND_COLOR, 0.6, [1.5, 3.5], 1.5);
        const rr = bodyR(t), X = sx(v[U.X]) + rr + 7, Y = sy(v[U.Y]) - rr - 4;   // a small "+" by the friend
        g.strokeStyle = FRIEND_COLOR; g.lineWidth = 2; g.globalAlpha = 0.8;
        g.beginPath(); g.moveTo(X - 3.5, Y); g.lineTo(X + 3.5, Y); g.moveTo(X, Y - 3.5); g.lineTo(X, Y + 3.5); g.stroke();
        g.globalAlpha = 1;
      } else {
        g.strokeStyle = FRIEND_COLOR; g.globalAlpha = 0.55; g.lineWidth = 1.2; g.setLineDash([1.5, 3]);
        g.beginPath(); g.arc(sx(u[U.X]), sy(u[U.Y]), bodyR(k) + 9, 0, 2 * Math.PI); g.stroke();
        g.setLineDash([]); g.globalAlpha = 1;
      }
    }
  }
  drawFriendlyCasts(g, f, sx, sy);
  // units: the bodies first, then what is written next to them (so no body hides another unit's key auras)
  const bodies = [];
  for (let k = 0; k < NU; k++) {
    const u = f.u[k], unit = H.units[k], x = sx(u[U.X]), y = sy(u[U.Y]);
    const classIcon = Icons.image(unit.icon);
    const r = Math.max(classIcon ? 13 : 7, 1.5 * s), st = u[U.ST];
    const dead = hasState(st, "DEAD");
    const stealthed = E.US_STEALTHED !== undefined && hasState(st, "STEALTHED");
    const invuln = E.US_INVULN !== undefined && hasState(st, "INVULN");   // Ice Block's self-stun is no stun
    const iceBlock = f.a[k].some((a) => (names.auras[a[0]] || {}).key === "ice_block_aura");
    const alpha = dead ? 0.35 : stealthed ? 0.4 : 1;
    bodies.push({ k, u, unit, x, y, r, st, invuln, iceBlock, alpha });
    g.globalAlpha = alpha;
    if (hasState(st, "FROZEN")) { g.fillStyle = "rgba(160,220,255,0.25)"; g.beginPath(); g.arc(x, y, r * 1.7, 0, 2 * Math.PI); g.fill(); }
    const stunned = hasState(st, "STUNNED") && !invuln;
    const ring = iceBlock ? "#bfe9ff" : stunned ? PALETTE.cc : hasState(st, "ROOTED") ? PALETTE.root
      : u[U.CAST] >= 0 ? PALETTE.cd : null;
    if (classIcon) {   // the fighter is its class icon in a ring of its class colour (or its state)
      g.save(); g.beginPath(); g.arc(x, y, r, 0, 2 * Math.PI); g.clip();
      g.drawImage(classIcon, x - r, y - r, 2 * r, 2 * r);
      g.restore();
      g.lineWidth = 3; g.strokeStyle = ring || unit.color; if (stunned) g.setLineDash([4, 3]);   // a stun: dashed
      g.beginPath(); g.arc(x, y, r, 0, 2 * Math.PI); g.stroke(); g.setLineDash([]);
    } else {
      g.fillStyle = unit.color; g.beginPath(); g.arc(x, y, r, 0, 2 * Math.PI); g.fill();
      g.lineWidth = 2; g.strokeStyle = ring || "#0a0c10"; if (stunned) g.setLineDash([4, 3]);
      g.stroke(); g.setLineDash([]);
    }
    {   // side ring (a duel: A / B; an arena: the team)
      g.lineWidth = 2; g.strokeStyle = TEAM_COLORS[teamOf(k)];
      g.beginPath(); g.arc(x, y, r + 3, 0, 2 * Math.PI); g.stroke();
    }
    const shield = dead || iceBlock ? null : f.a[k].find((a) => isAbsorbAura(a[0]));
    if (shield) {   // an absorb shield (Ice Barrier, Mana Shield, a ward, Power Word: Shield): a glow ring in its school's colour
      const hit = absorbFlash(k), c = shieldColor(shield[0]);
      g.save(); g.globalAlpha = alpha * (0.75 + 0.25 * hit); g.strokeStyle = c; g.lineWidth = 2 + 2 * hit;
      g.shadowColor = c; g.shadowBlur = 6 + 10 * hit;
      g.beginPath(); g.arc(x, y, r + (ARENA ? 6.5 : 4.5), 0, 2 * Math.PI); g.stroke(); g.restore();
    }
    const fx = Math.cos(u[U.F]), fy = Math.sin(u[U.F]);
    g.fillStyle = "#ffffff";
    g.beginPath();
    g.moveTo(x + fx * r * 1.9, y - fy * r * 1.9);
    g.lineTo(x + (fx * 0.9 - fy * 0.55) * r, y - (fy * 0.9 + fx * 0.55) * r);
    g.lineTo(x + (fx * 0.9 + fy * 0.55) * r, y - (fy * 0.9 - fx * 0.55) * r);
    g.fill();
    if (iceBlock) drawIceBlock(g, x, y, r);
    g.globalAlpha = 1;
  }
  const labels = [];   // name boxes drawn so far: a name that would overlap one moves up a line
  for (const { k, u, unit, x, y, r, st, invuln, iceBlock, alpha } of bodies) {
    g.globalAlpha = alpha;
    // labels + mini bars
    g.font = "11px system-ui"; g.textAlign = "center"; g.fillStyle = unit.color;
    const name = unit.name.split(" (")[0] + " " + unitTag(k), lw = g.measureText(name).width;
    let ly = y - r - 18;
    while (labels.some((b) => Math.abs(b.x - x) < (b.w + lw) / 2 + 4 && Math.abs(b.y - ly) < 13)) ly -= 13;
    labels.push({ x, y: ly, w: lw });
    g.fillText(name, x, ly);
    const bw = 44, hp = Math.max(0, u[U.HP] / unit.max_hp);
    g.fillStyle = "#000"; g.fillRect(x - bw / 2, y - r - 14, bw, 5);
    g.fillStyle = hp > 0.35 ? PALETTE.hp : PALETTE.hpLow; g.fillRect(x - bw / 2, y - r - 14, bw * hp, 5);
    let below = y + (iceBlock ? r * 1.45 : r) + 6;   // next free line under the unit
    // key auras: loss of control (PALETTE.cc), own major cooldowns (gold), major instants just used (keyauras.js)
    const kh = KeyAuras.draw(g, KeyAuras.items(frames, cur, k), x, below, 26);
    if (kh) below += kh + 6;
    if (castShown(u) && u[U.CTOT] > 0) {
      const cp = 1 - u[U.CREM] / u[U.CTOT];
      const ci = Icons.image((names.spells[u[U.CAST]] || {}).icon);
      if (ci) g.drawImage(ci, x - bw / 2 - 19, below - 6, 16, 16);
      g.fillStyle = "#000"; g.fillRect(x - bw / 2, below, bw, 5);
      g.fillStyle = "#f0b232"; g.fillRect(x - bw / 2, below, bw * cp, 5);
      g.fillStyle = "#f0d68a"; g.fillText(spellName(u[U.CAST]), x, below + 16);
      below += 22;
    } else if (wandOf(f, k)) {   // a running wand: a striped bar that fills to the next shot
      const w = wandOf(f, k), cyc = Math.max(1, (names.spells[w[0]] || {}).cooldown_ms || 1800);
      const cp = Math.max(0, 1 - w[2] / cyc);
      g.fillStyle = "#000"; g.fillRect(x - bw / 2, below, bw, 5);
      g.fillStyle = PALETTE.wand; g.fillRect(x - bw / 2, below, bw * cp, 5);
      g.fillStyle = "#000";
      for (let sx0 = x - bw / 2 + 3; sx0 < x - bw / 2 + bw * cp; sx0 += 6) g.fillRect(sx0, below, 2, 5);   // stripes
      g.fillStyle = PALETTE.wand; g.fillText(spellName(w[0]) + " ⟳", x, below + 16);
      below += 22;
    }
    below = drawAuraRow(g, f.a[k], x, below) || below;
    const tags = ["STUNNED", "ROOTED", "CHARGING"].filter((t) => hasState(st, t) && !(t === "STUNNED" && invuln));
    if (tags.length) { g.fillStyle = "#e6e8ee"; g.font = "11px system-ui"; g.fillText(tags.join(" "), x, below + 10); }
    const foe = ARENA ? (relation(k, u.length > U.TGT ? u[U.TGT] : -1) === "enemy" ? u[U.TGT] : nearestFoe(f, k)) : 1 - k;
    const side = foe < 0 || x >= sx(f.u[foe][U.X]) ? 1 : -1;   // pop-ups go on the side away from the opponent
    drawCastPops(g, k, side > 0 ? x + r + 6 : x - r - 32, y, side);
    for (const p of petSpots(f, k)) {   // a pet's casts (Freeze) pop up beside the pet
      const [px, py] = p.pts[0], X = sx(px), ps = X >= x ? 1 : -1;
      drawCastPops(g, k, ps > 0 ? X + 9 : X - 35, sy(py), ps, p.a);
    }
    g.globalAlpha = 1;
  }
  // floating combat text (last 1.2 s): damage; heals with a "+" in the heal colour (crits bigger); absorbed damage in pale blue
  const win = Math.round(1200 / H.config.tick_ms);
  const stackOff = H.units.map(() => 0);
  for (let i = cur; i >= Math.max(0, cur - win); i--) {
    for (const e of frames[i].e) {
      if (e[0] !== E.EV_DAMAGE && e[0] !== E.EV_HEAL && e[0] !== E.EV_ABSORB) continue;
      const dst = e[2]; if (dst < 0 || dst >= NU) continue;
      const out = rev.out[e[6]];
      if (e[0] === E.EV_DAMAGE && out === "ABSORB") continue;   // a hit absorbed whole: its EV_ABSORB shows the amount
      const age = (cur - i) / win;
      const u = f.u[dst];
      const rr = Math.max(7, 1.5 * s);
      const x = sx(u[U.X]) + (stackOff[dst] % 2 ? 22 : -22), y = sy(u[U.Y]) - rr - 34 - age * 40 - (stackOff[dst] % 3) * 6;
      stackOff[dst]++;
      g.globalAlpha = 1 - age;
      g.textAlign = "center";
      if (e[0] === E.EV_HEAL) {
        const crit = out === "CRIT";
        g.font = crit ? "bold 16px system-ui" : (e[7] & 1 ? "11px system-ui" : "13px system-ui");
        g.fillStyle = HEAL_COLOR;
        g.fillText((crit ? "*+" : "+") + e[5] + (crit ? "*" : ""), x, y);
      } else if (e[0] === E.EV_ABSORB) {
        g.font = "11px system-ui"; g.fillStyle = "#9fd8ff"; g.fillText(`${e[5]} absorbed`, x, y);
      } else if (out === "HIT" || out === "CRIT") {
        g.font = out === "CRIT" ? "bold 17px system-ui" : (e[7] & 1 ? "11px system-ui" : "13px system-ui");
        g.fillStyle = e[7] & 1 ? PALETTE.damageTick : PALETTE.damage;
        g.fillText((out === "CRIT" ? "*" : "") + e[5] + (out === "CRIT" ? "*" : ""), x, y);
      } else {
        g.font = "12px system-ui"; g.fillStyle = "#b0b6c3"; g.fillText(out.toLowerCase(), x, y);
      }
    }
  }
  g.globalAlpha = 1;
  if (ARENA) {
    $("overlay").innerHTML = `${arenaStatus(f)} · view ±${camHalf.toFixed(0)} yd`;
  } else {
    const d = Math.hypot(u0[U.X] - u1[U.X], u0[U.Y] - u1[U.Y]);
    $("overlay").textContent = `distance ${d.toFixed(1)} yd · view ±${camHalf.toFixed(0)} yd`;
  }
}

function drawChart() {
  const cv = $("hpchart"), dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth, Hh = cv.clientHeight;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(Hh * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(Hh * dpr); }
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, Hh);
  const n = frames.length - 1 || 1;
  g.strokeStyle = "#2a2f3a"; g.lineWidth = 1;
  for (const v of [0.25, 0.5, 0.75]) { g.beginPath(); g.moveTo(0, Hh * (1 - v)); g.lineTo(W, Hh * (1 - v)); g.stroke(); }
  for (let k = 0; k < NU; k++) {
    g.strokeStyle = H.units[k].color; g.lineWidth = 1.6; g.beginPath();
    hpSeries[k].forEach((v, i) => { const x = i / n * W, y = (1 - v) * (Hh - 4) + 2; i ? g.lineTo(x, y) : g.moveTo(x, y); });
    g.stroke();
  }
  // cast markers (thin ticks along the bottom)
  frames.forEach((f, i) => {
    for (const e of f.e) if (e[0] === E.EV_CAST_SUCCESS && e[1] >= 0 && e[1] < NU) {
      g.fillStyle = H.units[e[1]].color; g.globalAlpha = 0.5; g.fillRect(i / n * W, Hh - 4 * (NU - e[1]), 1, 4);
    }
  });
  g.globalAlpha = 1;
  g.strokeStyle = "#f0b232"; g.beginPath(); g.moveTo(cur / n * W, 0); g.lineTo(cur / n * W, Hh); g.stroke();
}

function render() {
  if (!R) return;
  drawArena(); drawChart(); for (let k = 0; k < NU; k++) renderPanel(k); updateLog();
  const t = frames[cur].t * H.config.tick_ms / 1000;
  $("time").textContent = `${t.toFixed(2)} / ${(frames[frames.length - 1].t * H.config.tick_ms / 1000).toFixed(2)} s`;
  $("scrub").value = cur;
}
function seek(i) { cur = Math.max(0, Math.min(frames.length - 1, i)); render(); }
function setPlaying(p) { playing = p; $("btnPlay").textContent = p ? "❚❚ Pause" : "▶ Play"; lastNow = performance.now(); accum = 0; if (p) requestAnimationFrame(loop); }
function loop(now) {
  if (!playing) return;
  accum += (now - lastNow) * parseFloat($("speed").value); lastNow = now;
  const dt = H.config.tick_ms;
  if (accum >= dt) {
    const n = Math.floor(accum / dt); accum -= n * dt;
    if (cur + n >= frames.length - 1) { seek(frames.length - 1); setPlaying(false); return; }
    cur += n; render();
  } else drawArena();
  requestAnimationFrame(loop);
}

$("btnPlay").onclick = () => { if (cur >= frames.length - 1) seek(0); setPlaying(!playing); };
$("btnBack").onclick = () => seek(cur - 1);
$("btnFwd").onclick = () => seek(cur + 1);
$("btnStart").onclick = () => seek(0);
$("scrub").oninput = (e) => seek(parseInt(e.target.value, 10));
["optFollow", "optRanges", "optTrails"].forEach((id) => ($(id).onchange = render));
// compact panels (3v3): a damage breakdown once unfolded stays unfolded through the re-renders
for (const id of ["panel0", "panel1"]) {
  $(id).addEventListener("toggle", (e) => { const k = e.target.dataset ? +e.target.dataset.k : NaN; if (k >= 0) bdOpen[k] = e.target.open; }, true);
}
const chart = $("hpchart");
const chartSeek = (e) => { const r = chart.getBoundingClientRect(); seek(Math.round((e.clientX - r.left) / r.width * (frames.length - 1))); };
chart.onmousedown = (e) => { chartSeek(e); chart.onmousemove = chartSeek; };
window.addEventListener("mouseup", () => (chart.onmousemove = null));
window.addEventListener("resize", render);
window.addEventListener("keydown", (e) => {
  if (!R || e.target.tagName === "INPUT" && e.target.type !== "range") return;
  const big = e.shiftKey ? Math.round(1000 / H.config.tick_ms) : 1;
  if (e.key === " ") { e.preventDefault(); $("btnPlay").click(); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); seek(cur - big); }
  else if (e.key === "ArrowRight") { e.preventDefault(); seek(cur + big); }
  else if (e.key === "Home") seek(0);
  else if (e.key === "End") seek(frames.length - 1);
});
// file open / drag & drop
function readFile(file) { $("link3d").style.display = "none"; file.text().then((t) => load(parseReplay(t), file.name)); }
$("file").onchange = (e) => e.target.files[0] && readFile(e.target.files[0]);
window.addEventListener("dragover", (e) => { e.preventDefault(); $("drop").classList.add("on"); });
window.addEventListener("dragleave", (e) => { if (e.target === $("drop")) $("drop").classList.remove("on"); });
window.addEventListener("drop", (e) => { e.preventDefault(); $("drop").classList.remove("on"); if (e.dataTransfer.files[0]) readFile(e.dataTransfer.files[0]); });
// ?file=<name in replays/>
const qp = new URLSearchParams(location.search).get("file");
if (qp) {
  fetch("/api/replay?file=" + encodeURIComponent(qp)).then((r) => { if (!r.ok) throw new Error(r.status); return r.text(); })
    .then((t) => {
      load(parseReplay(t), qp);
      $("link3d").style.display = "";
      $("link3d").onclick = () => {   // open the 3D view at the current moment
        $("link3d").href = `duel3d.html?file=${encodeURIComponent(qp)}&t=${(cur * H.config.tick_ms / 1000).toFixed(2)}`;
      };
      const ts = parseFloat(new URLSearchParams(location.search).get("t"));   // ?t=<seconds> deep link
      if (ts > 0) seek(Math.round(ts * 1000 / H.config.tick_ms));
    }).catch((err) => ($("title").textContent = "could not load " + qp + ": " + err));
} else {
  $("title").textContent = "no replay selected — open a file or pick one on the dashboard";
}

/* ---- headless review (python/duelgym/render.py) ----
 * The renderer opens duel.html with no ?file, calls Review.load(jsonl text, title) once, then Review.show(tick index)
 * per video frame in rising order and screenshots the page. body.review hides the controls (style.css). */
window.Review = {
  async load(text, label) {
    REVIEW = true; camInit = false; camTick = -1;
    document.body.classList.add("review");
    const rec = parseReplay(text);
    load(rec, label);
    await rec.ready;
    seek(0);
    return { frames: frames.length, tick_ms: H.config.tick_ms };
  },
  show(i) { seek(i); return cur; },
};
