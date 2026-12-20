/* duel3d.js — 3D replay renderer for RL_Duel replays (presentation only; training never uses it).
 *
 * Plays the same duel-replay/1 JSONL as duel.html. Character models and an optional arena come from the
 * local, gitignored assets3d/ folder (assets3d/manifest.json, see docs/3d.md); without it the page draws
 * simple stand-in figures in a built-in arena. World units are yards: sim (x, y) -> three (x, 0, -y), and
 * facing θ -> rotation.y = θ + the model's yaw (glTF models face +Z, hence yaw_deg 90). The simulation's pets (Water
 * Elemental, Mirror Image) are auras on the mage; the view gives them bodies and their spells start from them (pets).
 * URL: duel3d.html?file=<replay>[&t=<s>][&until=<s>][&autoplay=1][&cam=cinematic|side|follow0|follow1|free]
 *      [&abilities=1] (every ability under the unit frames, as the "all abilities" toggle) */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import * as SkeletonUtils from "three/addons/utils/SkeletonUtils.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

/* ------------------------------------------------------------------ key cooldowns (edit here)
 * The broadcast-style row under each unit frame, as on the Arena World Championship streams: per class (the
 * unit's class_key, else its class), the cooldowns shown, from the portrait side outward: the PvP trinket (and
 * racials that share its role) first, then defensives, then offensives. Spell and aura keys are the class kit's
 * (data/rules/<ruleset>/<class>.json; "common:" for the shared ones); spells the unit does not have are skipped.
 *   "spell"            the icon flashes when the spell is used, then shows its cooldown
 *   ["spell", "aura"]  while that aura is on the unit the spell is active: the icon glows and counts it down
 * A class missing here shows its PvP trinket, then every spell with a cooldown of 60 s or more (glowing while an
 * aura of the same name is on the unit). */
const KEY_COOLDOWNS = {
  mage: {
    trinket: ["common:pvp_trinket", "will_of_the_forsaken"],
    defensive: [["ice_block", "ice_block_aura"], "cold_snap", "blink", ["ice_barrier", "ice_barrier_aura"]],
    offensive: [["icy_veins", "icy_veins_buff"], ["summon_water_elemental", "water_elemental"],
                ["mirror_image", "mirror_image_aura"], "deep_freeze"],
  },
  warrior: {
    trinket: ["common:pvp_trinket"],
    defensive: [["retaliation", "retaliation_buff"], ["berserker_rage", "berserker_rage_buff"],
                ["enraged_regeneration", "enraged_regeneration_hot"]],
    offensive: ["intimidating_shout", ["recklessness", "recklessness_buff"], ["bladestorm", "bladestorm_aura"],
                ["blood_fury", "blood_fury_buff"], "shattering_throw"],
  },
  rogue: {
    trinket: ["common:pvp_trinket"],
    defensive: [["evasion", "evasion_buff"], ["cloak_of_shadows", "cloak_aura"], ["vanish", "vanish_stealth"],
                ["sprint", "sprint_buff"]],
    offensive: [["shadow_dance", "shadow_dance_buff"], "preparation", "blind", "shadowstep", "arcane_torrent"],
  },
  // Discipline priest (Phase 2): an aura name not in the kit falls back to the spell's own key, then <key>_aura / _buff;
  // an aura the priest puts on a friend (Pain Suppression) counts as active too
  priest: {
    trinket: ["common:pvp_trinket"],
    defensive: [["pain_suppression", "pain_suppression"], "psychic_scream", ["fear_ward", "fear_ward"], "mass_dispel"],
    offensive: [["power_infusion", "power_infusion"], ["inner_focus", "inner_focus"], ["shadowfiend", "shadowfiend"], "arcane_torrent"],
  },
};
const KEY_CD_ROLES = ["trinket", "defensive", "offensive"];
const KEY_CD_FALLBACK_MS = 60000;   // a class missing from KEY_COOLDOWNS: spells with at least this cooldown,
const KEY_CD_FALLBACK_MAX = 10;     // and at most this many icons (the longest cooldowns)

const $ = (id) => document.getElementById(id);
const Q = new URLSearchParams(location.search);
const ASSETS = "/assets3d/";
const U = { X: 0, Y: 1, F: 2, HP: 3, POW: 4, CAST: 5, CREM: 6, CTOT: 7, ST: 8, GCD: 9 };
const TAU = Math.PI * 2;
const wrap = (a) => ((((a + Math.PI) % TAU) + TAU) % TAU) - Math.PI;
const angLerp = (a, b, t) => a + wrap(b - a) * t;
const lerp = (a, b, t) => a + (b - a) * t;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const ease = (dts, rate) => 1 - Math.exp(-dts * rate);   // frame-rate independent smoothing factor
const rand = (a, b) => a + Math.random() * (b - a);
const v3 = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
const _Y = new THREE.Vector3(0, 1, 0);
const W3 = (x, y, h = 0) => new THREE.Vector3(x, h, -y);
const hdr = (hex, k = 1) => new THREE.Color(hex).multiplyScalar(k);   // > 1: bright enough to bloom
const sanitize = (n) => THREE.PropertyBinding.sanitizeNodeName(n);   // GLTFLoader drops "." etc. from names
const byName = (root, n) => (n ? root.getObjectByName(n) || root.getObjectByName(sanitize(n)) : null);
const fmtN = (n) => Math.round(n).toLocaleString("en-US");

/* ------------------------------------------------------------------ replay and playback state */
let H, FR, TR, E, dt, tickMs;
const EV = {}, OUT = {};
let tPlay = 0, playing = false, speed = 1, lastEv = -1, endHold = 0, victoryFired = false;
let untilT = parseFloat(Q.get("until") || "NaN"), recording = null, caption = "";
let gcdTot = [[], []];   // per unit and frame: length of the global cooldown in progress (for its sweep)
let lastCast = [new Map(), new Map()];   // per unit: spell -> duel time of its last successful cast
let deathStart = [];     // arena, per unit and frame: the frame it died in (-1 alive); duels end at 1 HP, nobody dies
let keyCds = [];         // per unit: its key-cooldown row (KEY_COOLDOWNS resolved against its slots, buildKeyCooldowns)
let showAll = /^(1|all|true|yes)$/i.test(Q.get("abilities") || "");   // "all abilities": every ability under the frames
let NU = 2, ARENA = false;   // arena replays (header.mode "arena"): 4 (2v2) or 6 (3v3) units in two teams
let TEAM = [0, 1], TEAMS = [[0], [1]];   // each unit's team (from the replay: unit "team", else header "teams"); each team's units
let castTgt = [];        // per unit and frame: whom its cast in progress is aimed at (EV_CAST_START's target), -1 none
const pillarMeshes = [];      // arena pillars, faded while they stand between the camera and the fight
function fadePillars(real) {
  const a = camera.position;
  const blocks = (m, b) => {   // the column's axis near the camera -> b line (ground plane)
    const dx = b.x - a.x, dz = b.z - a.z, px = m.position.x - a.x, pz = m.position.z - a.z;
    const L2 = dx * dx + dz * dz, t = L2 > 1e-6 ? Math.min(1, Math.max(0, (px * dx + pz * dz) / L2)) : 0;
    return Math.hypot(a.x + t * dx - m.position.x, a.z + t * dz - m.position.z) < m.userData.r + 0.8;
  };
  const targets = [cam.look, ...fighters.filter((f) => !f.lost && f.deadFor < 0).map((f) => f.root.position)];
  for (const m of pillarMeshes) {
    const hide = targets.some((b) => blocks(m, b));
    const want = hide ? 0.22 : 1;
    m.material.opacity += (want - m.material.opacity) * Math.min(1, real * 8);
    m.material.depthWrite = m.material.opacity > 0.95;
  }
}
const teamOf = (k) => (TEAM[k] ?? k);
const TEAM_COLORS = [PALETTE.teamA, PALETTE.teamB];   // palette.js: safe for red-green colour blindness
const FRIEND_COLOR = PALETTE.friend;
/* each unit's team: its own "team" (arena replays), else the header's "teams" lists, else halves by slot (a duel: k) */
function teamsOf(h) {
  const n = h.units.length, arena = h.mode === "arena" || n > 2;
  return h.units.map((u, k) => {
    if (u.team === 0 || u.team === 1) return u.team;
    const t = (h.teams || []).findIndex((m) => Array.isArray(m) && m.includes(k));
    return t >= 0 ? t : arena ? (k < n / 2 ? 0 : 1) : k;
  });
}
const unitTag = (k) => (ARENA ? "AB"[teamOf(k)] + (TEAMS[teamOf(k)].indexOf(k) + 1) : "AB"[k]);
/* how unit k relates to unit t: "self", "ally", "enemy" (null: nobody) */
const relation = (k, t) => (t < 0 || t >= NU ? null : t === k ? "self" : teamOf(t) === teamOf(k) ? "ally" : "enemy");
/* a spell cast on a friend (the ruleset data says it heals, shields or buffs a friend, or may be cast on either side) */
const friendlyCast = (sp, src, dst) => relation(src, dst) === "ally" && !!(KA && KA.spellSide && sp >= 0 && KA.spellSide(sp));
const healSpell = (sp) => !!(KA && KA.isHeal && sp >= 0 && KA.isHeal(sp));
const absorbAura = (def) => !!(KA && KA.isAbsorb && KA.isAbsorb(def));
const hotAura = (def) => !!(KA && KA.isHot && KA.isHot(def));
/* the glow of a cast, by its spell's school: holy gold, nature green, shadow violet; everything else the frost blue it
 * always had (so the mage's casts look as before) */
const CAST_TINT = { 1: [0xffe08a, 0xfff0b8], 3: [0x7dff8a, 0xb0ffb8], 5: [0xa070ff, 0xc8a0ff] };
const castTint = (sp) => CAST_TINT[(H.spells[sp] || {}).school] || [0x7fd0ff, 0x8fd8ff];   // [light, particles]
const SHIELD_TINT = { holy: 0xffe6a0, frost: 0xa8e4ff, arcane: 0xc9a2ff, fire: 0xffa860, nature: 0xa6ffa0, shadow: 0xb48cff };
const has = (st, n) => (st & E["US_" + n]) !== 0;
const spellKey = (i) => (H.spells[i] && H.spells[i].key) || "";
const auraKey = (i) => (H.auras[i] && H.auras[i].key) || "";
const duration = () => (FR.length - 1) * dt;
const CHILL = new Set(["frostbolt_chill", "ice_armor_chill"]);
const isPolyAura = (i) => auraKey(i).startsWith("polymorph");   // the mage kit's polymorph_aura (and any variant)
const isBarrierAura = (i) => auraKey(i).startsWith("ice_barrier");      // ice_barrier_aura (and any rank)
const isManaShieldAura = (i) => auraKey(i).startsWith("mana_shield");   // mana_shield_aura
/* hard loss of control: stunned (sap, gouge, cower and Ice Block are stuns too), polymorphed or blinded (confused),
 * feared. Such a unit casts nothing but escapes, which break it (CAST_SUCCESS in fireEvents); its pets act on. */
const ccState = (st) => has(st, "STUNNED") || has(st, "CONFUSED") || has(st, "FEARED");
const ccAt = (k, j) => ccState(FR[clamp(j, 0, FR.length - 1)].u[k][U.ST]);
/* the spells of the simulation's body-less pets (keyauras.js: marked "pet" in the ruleset): -> the header index of the
 * aura that stands for the pet, -1 for the unit's own spells (also with a cached older keyauras.js: no pets) */
const petAuraOf = (sp) => (KA && KA.petAura && sp >= 0 ? KA.petAura(sp) : -1);
const isEscape = (sp) => (KA && KA.isEscape ? KA.isEscape(sp) : true);
/* a cast bar and cast pose show the unit's own cast, never one under loss of control (the engine cancels those
 * when the control lands: EV_CAST_INTERRUPT) and never a pet's */
const castShown = (s) => s.cast >= 0 && !s.cc && petAuraOf(s.cast) === -1;
/* ?animlog=1: every successful cast's animation (clip, full body or upper body, standing or moving) and how much of
 * it played at weight, for checking that each ability shows a motion: duel3d.animLog() */
const ANIM_LOG = Q.get("animlog") === "1" ? [] : null;
let sheepAsset = null;   // {gltf, def}: assets3d/manifest.json's optional "polymorph" model; null: the built-in sheep
/* assets3d/manifest.json's optional "effects": key -> its parts [{def, gltf, tpl (the model with its material rules
 * applied)}], shown while an aura of that name is up instead of the built-in effect (Fighter.modelEffect) */
let effectAssets = {};
const effectScroll = new Map();   // texture -> [u, v] per second: the effects' uv_scroll rules (advanced in tick)
const BUILTIN_FX = new Set(["ice_block", "ice_barrier", "mana_shield"]);   // drawn procedurally without a model
const fxMatch = (aura, key) => aura === key || aura.startsWith(key + "_");   // effects.ice_barrier -> ice_barrier_aura
let iceEnd = [];         // per unit and frame: the frame its Ice Block ends in (-1 outside one), for the cracks

function parseReplay(text) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim().length);
  return { header: JSON.parse(lines[0]), frames: lines.slice(1, -1).map((l) => JSON.parse(l)),
           trailer: JSON.parse(lines[lines.length - 1]) };
}

/* the two units at frame i + a (0..1 toward frame i + 1); teleports (Blink) snap instead of sliding */
function stateAt(i, a) {
  const f0 = FR[i], f1 = FR[Math.min(FR.length - 1, i + 1)];
  return Array.from({ length: NU }, (_, k) => k).map((k) => {
    const u = f0.u[k], v = f1.u[k];
    const jump = Math.hypot(v[U.X] - u[U.X], v[U.Y] - u[U.Y]) > 3 && !has(u[U.ST] | v[U.ST], "CHARGING");
    const t = jump ? 0 : a;
    return {
      x: lerp(u[U.X], v[U.X], t), y: lerp(u[U.Y], v[U.Y], t), f: angLerp(u[U.F], v[U.F], t),
      vx: jump ? 0 : (v[U.X] - u[U.X]) / dt, vy: jump ? 0 : (v[U.Y] - u[U.Y]) / dt,
      hp: lerp(u[U.HP], v[U.HP], t), pow: lerp(u[U.POW], v[U.POW], t),
      cast: u[U.CAST], crem: Math.max(0, u[U.CREM] - a * tickMs), ctot: u[U.CTOT], st: u[U.ST], cc: ccState(u[U.ST]),
      gcd: Math.max(0, u[U.GCD] - a * tickMs), cds: f0.cd[k].map((c) => Math.max(0, c - a * tickMs)),
      auras: f0.a[k], chilled: f0.a[k].some((x) => CHILL.has(auraKey(x[0]))),
      armor: f0.a[k].some((x) => auraKey(x[0]) === "ice_armor"),
      iceMs: iceBlockMs(f0.a[k], a),   // ms inside Ice Block, -1 outside
      iceLeft: iceEnd[k] && iceEnd[k][i] >= 0 ? Math.max(0, (iceEnd[k][i] - i - a) * tickMs) : -1,   // ms until it breaks
      fear: !!KA && f0.a[k].some((x) => KA.hasMechanic(x[0], "FEAR")),   // a fear-type stun (Intimidating Shout's cower)
      poly: f0.a[k].some((x) => isPolyAura(x[0])),                          // a sheep (Fighter.updateSheep)
      retal: f0.a[k].some((x) => auraKey(x[0]) === "retaliation_buff"),     // blades around the warrior
      blade: f0.a[k].some((x) => auraKey(x[0]) === "bladestorm_aura"),      // spinning (the "spin" base slot)
      barrier: f0.a[k].some((x) => isBarrierAura(x[0])),   // absorb shields (Fighter.updateShields)
      manaShield: f0.a[k].some((x) => isManaShieldAura(x[0])),
      shield: genericShieldOf(f0.a[k]),                    // another absorb shield (PW:S, a ward): its aura, -1 none
      hot: f0.a[k].find((x) => hotAura(x[0])) || null,     // a heal over time (Renew, Enraged Regeneration)
      ctgt: castTgt[k] ? castTgt[k][i] : -1,                // whom its cast in progress is aimed at
    };
  });
}
/* an absorb shield without a built-in effect or a manifest model of its own (Power Word: Shield, the wards): its aura */
function genericShieldOf(auras) {
  for (const x of auras) {
    if (!absorbAura(x[0]) || isBarrierAura(x[0]) || isManaShieldAura(x[0])) continue;
    const key = auraKey(x[0]);
    if (!Object.keys(effectAssets).some((m) => fxMatch(key, m))) return x[0];
  }
  return -1;
}
function iceBlockMs(auras, a) {
  const ib = auras.find((x) => auraKey(x[0]) === "ice_block_aura");
  return ib ? Math.max(0, ib[3] - ib[2]) + a * tickMs : -1;
}

/* ------------------------------------------------------------------ renderer */
const glCanvas = $("gl"), ui = $("ui"), g2 = ui.getContext("2d");
const renderer = new THREE.WebGLRenderer({ canvas: glCanvas, antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene();
scene.fog = new THREE.FogExp2(0x2a2131, 0.0075);
const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 900);
const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
composer.addPass(new UnrealBloomPass(new THREE.Vector2(256, 256), 0.6, 0.5, 0.9));
composer.addPass(new OutputPass());
const controls = new OrbitControls(camera, glCanvas);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.49;
controls.enabled = false;

/* ------------------------------------------------------------------ procedural textures */
function rng(seed) { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
function canvasTex(w, h, draw, rx = 1, ry = rx, srgb = true) {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  draw(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(rx, ry);
  t.anisotropy = 8;
  return t;
}
function stoneBlocks(g, w, h, rows, seed, hue = 30, light = 34) {
  const r = rng(seed);
  g.fillStyle = "#1b1815"; g.fillRect(0, 0, w, h);   // mortar
  const rh = h / rows;
  for (let y = 0; y < rows; y++) {
    let x = -r() * 140;
    while (x < w) {
      const bw = 100 + r() * 120, l = light * (0.8 + r() * 0.4);
      g.fillStyle = `hsl(${hue + r() * 12}, ${8 + r() * 8}%, ${l}%)`;
      g.fillRect(x + 3, y * rh + 3, bw - 6, rh - 6);
      for (let k = 0; k < 160; k++) {   // weathering
        g.fillStyle = `rgba(${r() < 0.55 ? "0,0,0" : "255,240,220"},${0.03 + r() * 0.07})`;
        g.fillRect(x + 3 + r() * (bw - 6), y * rh + 3 + r() * (rh - 6), 2 + r() * 6, 2 + r() * 6);
      }
      g.fillStyle = "rgba(255,255,255,0.06)"; g.fillRect(x + 3, y * rh + 3, bw - 6, 3);   // lit top edge
      x += bw;
    }
  }
}
const sandTex = () => canvasTex(512, 512, (g, w, h) => {
  const r = rng(11);
  g.fillStyle = "#8a7150"; g.fillRect(0, 0, w, h);
  for (let k = 0; k < 12000; k++) {
    g.fillStyle = `rgba(${r() < 0.5 ? "55,38,20" : "235,215,175"},${0.04 + r() * 0.08})`;
    g.fillRect(r() * w, r() * h, 1 + r() * 3, 1 + r() * 3);
  }
  for (let k = 0; k < 40; k++) {   // scuffs
    g.fillStyle = `rgba(60,42,24,${0.05 + r() * 0.06})`;
    g.beginPath(); g.ellipse(r() * w, r() * h, 6 + r() * 20, 3 + r() * 8, r() * 3, 0, TAU); g.fill();
  }
}, 22);
const glowTex = canvasTex(64, 64, (g, w, h) => {
  const gr = g.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, w / 2);
  gr.addColorStop(0, "rgba(255,255,255,1)"); gr.addColorStop(0.3, "rgba(255,255,255,0.5)"); gr.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = gr; g.fillRect(0, 0, w, h);
}, 1, 1, false);
const bannerTex = (color, emblem) => canvasTex(256, 512, (g, w, h) => {   // hanging wall banner
  g.fillStyle = color; g.fillRect(0, 0, w, h);
  g.fillStyle = "rgba(0,0,0,0.25)"; g.fillRect(0, 0, 16, h); g.fillRect(w - 16, 0, 16, h);
  g.strokeStyle = "#d9b25f"; g.lineWidth = 10; g.strokeRect(18, 18, w - 36, h - 130);
  g.fillStyle = "#d9b25f"; g.font = "bold 140px serif"; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(emblem, w / 2, h / 2 - 50);
  g.globalCompositeOperation = "destination-out";   // swallow-tail cut
  g.beginPath(); g.moveTo(0, h); g.lineTo(w / 2, h - 80); g.lineTo(w, h); g.fill();
});
const flagTex = () => canvasTex(512, 320, (g, w, h) => {   // the duel flag, pole on the left
  g.fillStyle = "#8e1111"; g.fillRect(0, 0, w, h);
  g.strokeStyle = "#d9b25f"; g.lineWidth = 12; g.strokeRect(14, 14, w - 120, h - 28);
  g.fillStyle = "#d9b25f"; g.font = "bold 170px serif"; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText("⚔", (w - 90) / 2, h / 2 + 8);
  g.globalCompositeOperation = "destination-out";
  g.beginPath(); g.moveTo(w, 0); g.lineTo(w - 90, h / 2); g.lineTo(w, h); g.fill();
});

/* ------------------------------------------------------------------ particles (one draw call per system) */
function makeParticles(max) {
  const geo = new THREE.BufferGeometry();
  const pos = new Float32Array(max * 3), col = new Float32Array(max * 3), size = new Float32Array(max), alpha = new Float32Array(max);
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
  geo.setAttribute("size", new THREE.BufferAttribute(size, 1));
  geo.setAttribute("alpha", new THREE.BufferAttribute(alpha, 1));
  const material = new THREE.ShaderMaterial({
    uniforms: { scale: { value: 600 }, map: { value: glowTex } },
    vertexShader: `attribute float size; attribute float alpha; attribute vec3 color; varying vec3 vC; varying float vA;
      uniform float scale;
      void main() { vC = color; vA = alpha; vec4 mv = modelViewMatrix * vec4(position, 1.0);
        gl_PointSize = size * scale / max(0.1, -mv.z); gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `uniform sampler2D map; varying vec3 vC; varying float vA;
      void main() { float a = texture2D(map, gl_PointCoord).a * vA; if (a < 0.003) discard;
        gl_FragColor = vec4(vC, a);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
    blending: THREE.AdditiveBlending, depthWrite: false, transparent: true });
  const pts = new THREE.Points(geo, material);
  pts.frustumCulled = false;
  pts.renderOrder = 10;
  scene.add(pts);
  const life = new Float32Array(max), age = new Float32Array(max), vel = new Float32Array(max * 3);
  const base = new Float32Array(max * 2), grav = new Float32Array(max), drag = new Float32Array(max);
  let head = 0;
  function emit(p, v, color, sz, lf, { g = 0, dr = 0, a = 1 } = {}) {
    const i = head; head = (head + 1) % max;
    pos[i * 3] = p.x; pos[i * 3 + 1] = p.y; pos[i * 3 + 2] = p.z;
    vel[i * 3] = v.x; vel[i * 3 + 1] = v.y; vel[i * 3 + 2] = v.z;
    col[i * 3] = color.r; col[i * 3 + 1] = color.g; col[i * 3 + 2] = color.b;
    life[i] = lf; age[i] = 0; base[i * 2] = sz; base[i * 2 + 1] = a; grav[i] = g; drag[i] = dr;
  }
  const _d = v3();
  function burst(p, color, n, spd, sz, lf, opt = {}) {
    for (let k = 0; k < n; k++) {
      _d.set(Math.random() - 0.5, (Math.random() - 0.25) * (opt.up ?? 1), Math.random() - 0.5).normalize();
      emit(p, _d.clone().multiplyScalar(spd * rand(0.35, 1)), color, sz * rand(0.6, 1.4), lf * rand(0.6, 1.2), opt);
    }
  }
  function update(dts) {
    if (dts <= 0) return;
    for (let i = 0; i < max; i++) {
      if (life[i] <= 0) { if (alpha[i] !== 0) { alpha[i] = 0; size[i] = 0; } continue; }
      age[i] += dts;
      const f = age[i] / life[i];
      if (f >= 1) { life[i] = 0; alpha[i] = 0; size[i] = 0; continue; }
      const k = Math.max(0, 1 - drag[i] * dts);
      vel[i * 3] *= k; vel[i * 3 + 1] = vel[i * 3 + 1] * k - grav[i] * dts; vel[i * 3 + 2] *= k;
      pos[i * 3] += vel[i * 3] * dts; pos[i * 3 + 1] += vel[i * 3 + 1] * dts; pos[i * 3 + 2] += vel[i * 3 + 2] * dts;
      if (pos[i * 3 + 1] < 0.02) { pos[i * 3 + 1] = 0.02; vel[i * 3 + 1] = 0; }
      alpha[i] = base[i * 2 + 1] * (1 - f) * Math.min(1, f * 10 + 0.3);
      size[i] = base[i * 2] * (1 + f * 0.5);
    }
    for (const n of ["position", "color", "size", "alpha"]) geo.attributes[n].needsUpdate = true;
  }
  function clear() {
    life.fill(0); alpha.fill(0); size.fill(0);
    geo.attributes.alpha.needsUpdate = true; geo.attributes.size.needsUpdate = true;
  }
  return { emit, burst, update, clear, material };
}
const fxp = makeParticles(6000);   // combat effects: run on duel time (freeze when paused)
const amb = makeParticles(1500);   // torch fire: runs on real time

/* ice shards (Ice Block and Ice Barrier shattering): splinters of ice in one instanced mesh, on duel time. They fly,
 * tumble, skid to a stop on the floor and shrink away at the end of their life. */
function makeShards(max) {
  const mat = new THREE.MeshStandardMaterial({ color: 0xdff4ff, emissive: 0x4aa8e8, emissiveIntensity: 0.6, roughness: 0.1,
    metalness: 0.1, flatShading: true, transparent: true, opacity: 0.88 });
  const mesh = new THREE.InstancedMesh(new THREE.OctahedronGeometry(1, 0), mat, max);
  mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  mesh.frustumCulled = false; mesh.renderOrder = 9; mesh.visible = false;
  scene.add(mesh);
  const P = new Float32Array(max * 3), V = new Float32Array(max * 3), R = new Float32Array(max * 3), W = new Float32Array(max * 3);
  const S = new Float32Array(max * 3), life = new Float32Array(max), age = new Float32Array(max);
  const ZERO = new THREE.Matrix4().makeScale(0, 0, 0), m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), eu = new THREE.Euler();
  const p = v3(), s = v3();
  let head = 0, live = 0;
  for (let i = 0; i < max; i++) mesh.setMatrixAt(i, ZERO);
  function emit(pos, vel, size, lf) {   // size: yards (a splinter about that long)
    const i = head; head = (head + 1) % max;
    P[i * 3] = pos.x; P[i * 3 + 1] = pos.y; P[i * 3 + 2] = pos.z;
    V[i * 3] = vel.x; V[i * 3 + 1] = vel.y; V[i * 3 + 2] = vel.z;
    for (let c = 0; c < 3; c++) { R[i * 3 + c] = rand(0, TAU); W[i * 3 + c] = rand(-10, 10); }
    S[i * 3] = size * rand(0.18, 0.3); S[i * 3 + 1] = size * rand(0.45, 0.6); S[i * 3 + 2] = size * rand(0.1, 0.2);
    life[i] = lf; age[i] = 0; live++;
  }
  function update(dts) {
    if (dts <= 0 || !live) return;
    live = 0;
    for (let i = 0; i < max; i++) {
      if (life[i] <= 0) continue;
      age[i] += dts;
      const f = age[i] / life[i];
      if (f >= 1) { life[i] = 0; mesh.setMatrixAt(i, ZERO); continue; }
      live++;
      const j = i * 3;
      V[j + 1] -= 11 * dts;
      P[j] += V[j] * dts; P[j + 1] += V[j + 1] * dts; P[j + 2] += V[j + 2] * dts;
      const floor = S[j + 1] * 0.35;
      if (P[j + 1] < floor) {   // lands: a small bounce, then it skids and stops tumbling
        P[j + 1] = floor; V[j + 1] = Math.abs(V[j + 1]) > 1.5 ? -V[j + 1] * 0.25 : 0;
        const k = Math.max(0, 1 - 6 * dts); V[j] *= k; V[j + 2] *= k;
        for (let c = 0; c < 3; c++) W[j + c] *= k;
      }
      for (let c = 0; c < 3; c++) R[j + c] += W[j + c] * dts;
      const k = f < 0.65 ? 1 : 1 - (f - 0.65) / 0.35;
      eu.set(R[j], R[j + 1], R[j + 2]); q.setFromEuler(eu);
      m4.compose(p.set(P[j], P[j + 1], P[j + 2]), q, s.set(S[j] * k, S[j + 1] * k, S[j + 2] * k));
      mesh.setMatrixAt(i, m4);
    }
    mesh.instanceMatrix.needsUpdate = true;
    mesh.visible = live > 0;
  }
  function clear() {
    life.fill(0); live = 0;
    for (let i = 0; i < max; i++) mesh.setMatrixAt(i, ZERO);
    mesh.instanceMatrix.needsUpdate = true; mesh.visible = false;
  }
  return { emit, update, clear };
}
const shards = makeShards(240);

/* ------------------------------------------------------------------ short-lived meshes (rings, flashes, slashes) */
const fxList = [];
function addFx(mesh, lifeS, upd) { scene.add(mesh); fxList.push({ mesh, life: lifeS, age: 0, upd }); upd(mesh, 0); }
function updateFx(dts) {
  for (let i = fxList.length - 1; i >= 0; i--) {
    const f = fxList[i];
    f.age += dts;
    const t = f.age / f.life;
    if (t >= 1) { scene.remove(f.mesh); f.mesh.material.dispose(); fxList.splice(i, 1); continue; }
    f.upd(f.mesh, t);
  }
}
function clearFx() { for (const f of fxList) { scene.remove(f.mesh); f.mesh.material.dispose(); } fxList.length = 0; }
const addMat = (color, opacity = 1) => new THREE.MeshBasicMaterial({ color, transparent: true, opacity,
  blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide, fog: false });
const GEO = {
  ring: new THREE.RingGeometry(0.82, 1, 72), sphere: new THREE.SphereGeometry(1, 20, 14),
  slash: new THREE.TorusGeometry(1.25, 0.05, 6, 32, Math.PI * 0.85), shard: new THREE.OctahedronGeometry(0.2, 0),
  bolt: new THREE.SphereGeometry(0.2, 16, 12), halo: new THREE.SphereGeometry(0.45, 16, 12),
};
function ringFx(center, color, radius, lifeS, y = 0.08, upward = false) {
  const m = new THREE.Mesh(GEO.ring, addMat(color, 0.95));
  m.rotation.x = -Math.PI / 2; m.position.set(center.x, y, center.z);
  addFx(m, lifeS, (mm, t) => {
    const s = 0.4 + radius * Math.pow(t, 0.55); mm.scale.set(s, s, s);
    if (upward) mm.position.y = y + t * 1.2;
    mm.material.opacity = 0.95 * (1 - t);
  });
}
function flashFx(p, color, size, lifeS) {
  const m = new THREE.Mesh(GEO.sphere, addMat(color, 0.85));
  m.position.copy(p);
  addFx(m, lifeS, (mm, t) => { const s = size * (0.25 + t); mm.scale.set(s, s, s); mm.material.opacity = 0.85 * (1 - t) * (1 - t); });
}
function slashFx(from, to, color, big) {
  const dir = v3(to.x - from.x, 0, to.z - from.z);
  if (dir.lengthSq() < 1e-6) dir.set(1, 0, 0);
  dir.normalize();
  const m = new THREE.Mesh(GEO.slash, addMat(color, 1));
  const c = to.clone().addScaledVector(dir, -0.6); c.y = 1.25;
  m.position.copy(c);
  m.lookAt(c.clone().add(v3(-dir.z, 0, dir.x)));   // arc plane faces sideways
  m.rotateZ(rand(-0.9, 0.9));
  const s = big ? 1.35 : 1;
  addFx(m, 0.24, (mm, t) => { mm.scale.setScalar(s * (0.8 + t * 0.4)); mm.material.opacity = 1 - t; });
}

/* ------------------------------------------------------------------ arena */
const torches = [];
let arenaR = 60, flagCloth = null;
function buildSky() {
  const sky = new THREE.Mesh(new THREE.SphereGeometry(700, 32, 16), new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false,
    uniforms: { top: { value: new THREE.Color(0x0a0c1d) }, mid: { value: new THREE.Color(0x3a2342) },
                low: { value: new THREE.Color(0xc56b3c) } },
    vertexShader: "varying vec3 vP; void main() { vP = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: `uniform vec3 top; uniform vec3 mid; uniform vec3 low; varying vec3 vP;
      float h21(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
      void main() { float h = vP.y;
        vec3 c = h > 0.06 ? mix(mid, top, smoothstep(0.06, 0.55, h)) : mix(low, mid, smoothstep(-0.04, 0.06, h));
        vec2 g = floor(vec2(atan(vP.z, vP.x) * 260.0, h * 260.0));
        float s = step(0.9965, h21(g)) * smoothstep(0.15, 0.5, h);
        gl_FragColor = vec4(c + vec3(s * 0.9), 1.0);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }` }));
  sky.renderOrder = -1;
  scene.add(sky);
}
function buildArena() {
  const R = arenaR;
  const stoneMap = (rx, ry, rows, seed, light) => canvasTex(1024, 1024, (g, w, h) => stoneBlocks(g, w, h, rows, seed, 30, light), rx, ry);
  // floor: flagstones, a sand fighting pit and a stone curb between them
  const outer = new THREE.Mesh(new THREE.CircleGeometry(R + 6, 128), new THREE.MeshStandardMaterial({ map: stoneMap(10, 10, 8, 3, 30), roughness: 0.95 }));
  outer.rotation.x = -Math.PI / 2; outer.receiveShadow = true; scene.add(outer);
  const sand = new THREE.Mesh(new THREE.CircleGeometry(R - 5, 128), new THREE.MeshStandardMaterial({ map: sandTex(), roughness: 1 }));
  sand.rotation.x = -Math.PI / 2; sand.position.y = 0.012; sand.receiveShadow = true; scene.add(sand);
  const curb = new THREE.Mesh(new THREE.RingGeometry(R - 5, R - 4, 128), new THREE.MeshStandardMaterial({ color: 0x4d443b, roughness: 0.9 }));
  curb.rotation.x = -Math.PI / 2; curb.position.y = 0.02; curb.receiveShadow = true; scene.add(curb);
  // wall with pillars, torches and banners, then stepped stands
  const wall = new THREE.Mesh(new THREE.CylinderGeometry(R + 1.5, R + 1.5, 6, 160, 1, true),
    new THREE.MeshStandardMaterial({ map: stoneMap(48, 1.2, 6, 5, 33), roughness: 0.9, side: THREE.BackSide }));
  wall.position.y = 3; wall.receiveShadow = true; scene.add(wall);
  const cap = new THREE.Mesh(new THREE.TorusGeometry(R + 1.6, 0.45, 8, 160), new THREE.MeshStandardMaterial({ color: 0x5a4f45, roughness: 0.85 }));
  cap.rotation.x = Math.PI / 2; cap.position.y = 6.1; scene.add(cap);
  const standMat = new THREE.MeshStandardMaterial({ map: stoneMap(60, 1, 4, 9, 26), roughness: 0.95, side: THREE.DoubleSide });
  for (let t = 0; t < 6; t++) {
    const r0 = R + 1.6 + t * 3.2, y0 = 6 + t * 1.7;
    const face = new THREE.Mesh(new THREE.CylinderGeometry(r0, r0, 1.7, 160, 1, true), standMat);
    face.position.y = y0 + 0.85; scene.add(face);
    const step = new THREE.Mesh(new THREE.RingGeometry(r0, r0 + 3.2, 160, 1), standMat);
    step.rotation.x = -Math.PI / 2; step.position.y = y0 + 1.7; scene.add(step);
  }
  const pillarMat = new THREE.MeshStandardMaterial({ map: stoneMap(1, 3, 6, 7, 36), roughness: 0.85 });
  const ironMat = new THREE.MeshStandardMaterial({ color: 0x2b2622, metalness: 0.6, roughness: 0.5 });
  const flameMat = new THREE.MeshBasicMaterial({ color: hdr(0xffa040, 6), fog: false });
  const banners = [bannerTex("#7d1212", "⚔"), bannerTex("#1a2a5a", "❄")];
  const N = 16;
  for (let i = 0; i < N; i++) {
    const a = (i / N) * TAU, cx = Math.cos(a), cz = Math.sin(a);
    const p = new THREE.Mesh(new THREE.BoxGeometry(2.4, 11, 2.4), pillarMat);
    p.position.set(cx * (R + 0.8), 5.5, cz * (R + 0.8)); p.lookAt(0, 5.5, 0); p.castShadow = p.receiveShadow = true; scene.add(p);
    const top = new THREE.Mesh(new THREE.BoxGeometry(3, 0.6, 3), pillarMat);
    top.position.set(cx * (R + 0.8), 11.2, cz * (R + 0.8)); top.lookAt(0, 11.2, 0); scene.add(top);
    const fx = cx * (R - 1.2), fz = cz * (R - 1.2);
    const bracket = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.14, 1.0), ironMat);
    bracket.position.set(cx * (R - 0.75), 7.45, cz * (R - 0.75)); bracket.lookAt(0, 7.45, 0); scene.add(bracket);
    const bowl = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.2, 0.5, 12), ironMat);
    bowl.position.set(fx, 7.6, fz); scene.add(bowl);
    const flame = new THREE.Mesh(new THREE.SphereGeometry(0.28, 10, 8), flameMat);
    flame.position.set(fx, 8.0, fz); scene.add(flame);
    const t = { pos: v3(fx, 8.0, fz), flame, ph: i * 1.7, light: null };
    if (i % 2 === 0) {   // half the torches cast light, the rest only glow
      t.light = new THREE.PointLight(0xff8a3a, 90, 38, 2);
      t.light.position.set(fx, 8.6, fz); scene.add(t.light);
    }
    torches.push(t);
    const b = new THREE.Mesh(new THREE.PlaneGeometry(3.2, 6.4), new THREE.MeshStandardMaterial({ map: banners[i % 2], side: THREE.DoubleSide,
      roughness: 0.9, transparent: true, alphaTest: 0.5 }));
    const ba = a + Math.PI / N;
    b.position.set(Math.cos(ba) * (R + 1.35), 3.5, Math.sin(ba) * (R + 1.35)); b.lookAt(0, 3.5, 0); scene.add(b);
  }
}
function buildFlag() {   // the duel flag between the duellists, and the edge of the duel area
  const flag = new THREE.Group();
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.08, 4.6, 8), new THREE.MeshStandardMaterial({ color: 0x3b2a1a, roughness: 0.8 }));
  pole.position.y = 2.3; flag.add(pole);
  const knob = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), new THREE.MeshStandardMaterial({ color: 0xd9b25f, metalness: 0.8, roughness: 0.3 }));
  knob.position.y = 4.65; flag.add(knob);
  flagCloth = new THREE.Mesh(new THREE.PlaneGeometry(1.8, 1.1, 14, 4), new THREE.MeshStandardMaterial({ map: flagTex(),
    side: THREE.DoubleSide, roughness: 0.9, transparent: true, alphaTest: 0.5 }));
  flagCloth.position.set(0.95, 3.95, 0); flag.add(flagCloth);
  flag.position.copy(W3(H.flag.x, H.flag.y));
  flag.traverse((o) => { if (o.isMesh) o.castShadow = true; });
  scene.add(flag);
  if (H.flag.out > 0) {
    const ring = new THREE.Mesh(new THREE.RingGeometry(H.flag.out - 0.12, H.flag.out + 0.12, 220),
      new THREE.MeshBasicMaterial({ color: 0xff4a2a, transparent: true, opacity: 0.16, depthWrite: false }));
    ring.rotation.x = -Math.PI / 2; ring.position.copy(W3(H.flag.x, H.flag.y, 0.03)); scene.add(ring);
  }
}
function waveFlag(now) {
  if (!flagCloth) return;
  const p = flagCloth.geometry.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const s = (p.getX(i) + 0.9) / 1.8;   // 0 at the pole, 1 at the free end
    p.setZ(i, Math.sin(now / 260 - s * 5) * 0.13 * s);
  }
  p.needsUpdate = true;
  flagCloth.geometry.computeVertexNormals();
}
function buildLights() {
  scene.add(new THREE.HemisphereLight(0x8a9ad6, 0x3b2a1c, 1.0));
  const sun = new THREE.DirectionalLight(0xffcf9a, 2.4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  const sc = sun.shadow.camera; sc.left = -30; sc.right = 30; sc.top = 30; sc.bottom = -30; sc.near = 1; sc.far = 160;
  sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.03;
  scene.add(sun); scene.add(sun.target);
  fill = new THREE.DirectionalLight(0xfff0e0, 0.7);   // from the camera: faces toward the viewer stay readable
  scene.add(fill); scene.add(fill.target);
  return sun;
}
let fill = null;

/* ------------------------------------------------------------------ fighters */
const gltfLoader = new GLTFLoader();
const gltfCache = new Map();
const loadGltf = (url) => { if (!gltfCache.has(url)) gltfCache.set(url, gltfLoader.loadAsync(url)); return gltfCache.get(url); };
const FALLBACK = { stand: "idle", charge: "run", back: "run", strafe_left: "run", strafe_right: "run", stun: "hit", defeat: "death", cast: "idle",
                   frozen: "idle" };   // frozen: Ice Block, the idle pose held still. No death clip: Fighter.update kneels
const HELD = new Set(["defeat", "death", "stun", "frozen", "spin"]);   // base slots that cut one-shots short and block new ones
const MIN_ONESHOT_S = 0.6;   // a shorter one-shot clip repeats up to this (Whirlwind's spin lasts 0.27 s)
const loopsOf = (a) => { const d = a.getClip().duration; return d > 0 && d < MIN_ONESHOT_S ? Math.ceil(MIN_ONESHOT_S / d) : 1; };
const LOCO = new Set(["stand", "idle", "run", "back", "strafe_left", "strafe_right", "stealth_idle", "stealth_walk", "stealth_run"]);
/* Casts and swings while moving play on the upper body only (Fighter.overlayOnce): the clip's tracks for the spine and
 * everything above it, the first of UPPER_BODY_BONES a model has (WoW's skeletons hang the legs off bone_Root beside
 * the spine; a manifest's "upper_body_bone" comes first). */
const MOVE_SLOTS = new Set(["run", "back", "strafe_left", "strafe_right", "charge", "stealth_run", "stealth_walk"]);
const UPPER_BODY_BONES = ["bone_SpineLow_p", "bone_SpineLow", "spine", "Spine", "mixamorigSpine", "Spine1", "spine_01", "chest", "Chest"];
const LAYER_W = 12;        // an upper-body one-shot outweighs the base's upper half 12:1 (92 %); the legs keep the base
const MIN_SPELL_S = 0.7;   // a cast's motion plays this long (or to its end): swings meanwhile are skipped, casts wait
/* Casts the manifest maps no clip to (clips.spells) get a default motion by kind (castMotion), so every successful cast
 * shows one: MOTION_CLIPS lists the clip names looked for (WoW's names, then common alternatives; a manifest's
 * clips.motions.<kind> first); "melee" is the unit's own attack swing. Stance changes show none, as in the game;
 * stealth and the charges have their own poses (base slots). */
const NO_CAST_MOTION = /_stance$|^stealth$|^charge$|^intercept$/;
const MOTION_CLIPS = {
  directed: ["SpellCastDirected", "Spellcast_Shoot", "Spellcasting"],
  omni: ["SpellCastOmni", "Spellcast_Raise", "Spellcast_Summon", "Spellcasting"],
  roar: ["BattleRoar", "EmoteRoar", "Cheer"],
  throw: ["AttackThrown", "CombatThrow", "Throw"],
  spin: ["Whirlwind", "CombatWhirlwind", "2H_Melee_Attack_Spinning", "2H_Melee_Attack_Spin"],
  stomp: ["CombatStompLeft", "DragonStomp", "BattleRoar", "Cheer"],
};
/* the motion kind of a cast without a clip: a caster's spell at an enemy -> directed, on itself or around it -> omni;
 * (a heal or a shield on a friend -> directed too); trinkets -> omni; a melee class's shout -> roar, throw -> throw,
 * whirlwind -> spin, other area hit -> stomp, self buff
 * -> roar (warrior) or omni (rogue), anything else -> its weapon swing. What a spell reaches comes from the ruleset data
 * (keyauras.js); without it, a caster's spell with a range counts as targeted and a melee class swings. */
function castMotion(unit, sp) {
  const s = H.spells[sp] || {}, key = s.key || "";
  if (NO_CAST_MOTION.test(key)) return null;
  const tgt = KA && KA.spellTarget ? KA.spellTarget(sp) : null;
  if (s.class === "common") return "omni";
  if (unit.power === "mana") return tgt === "enemy" || tgt === "friend" || (!tgt && (s.range || [0, 0])[1] > 0) ? "directed" : "omni";
  if (/shout|howl|roar/.test(key)) return "roar";
  if (/throw/.test(key)) return "throw";
  if (/whirlwind|bladestorm/.test(key) || (tgt === "area" && KA.spellWeapon(sp))) return "spin";
  if (tgt === "area") return "stomp";
  if (tgt === "self") return unit.class === "warrior" ? "roar" : "omni";
  return "melee";
}

function makeIce() {
  const g = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color: 0xcdeeff, emissive: 0x3a8fc4, emissiveIntensity: 0.7, roughness: 0.08,
    metalness: 0.05, transparent: true, opacity: 0.68 });
  for (let i = 0; i < 10; i++) {
    const a = (i / 10) * TAU + rand(-0.2, 0.2);
    const c = new THREE.Mesh(new THREE.OctahedronGeometry(rand(0.3, 0.5), 0), mat);
    c.position.set(Math.cos(a) * 0.6, rand(0.25, 0.6), Math.sin(a) * 0.6);
    c.scale.y = rand(1.8, 3.0);
    c.rotation.set(Math.cos(a) * 0.4, rand(0, 3), -Math.sin(a) * 0.4);
    g.add(c);
  }
  g.visible = false;
  return g;
}
/* GLSL for the ice and arcane shaders: hashes, value noise and fbm, the borders of a Voronoi cell pattern (cracks),
 * and edgeLine: 1 on a facet's edges, from the "bary" edge coordinates the procedural geometries carry (an edge left
 * out of a facet has its coordinate pushed past 1 and never lights) */
const GLSL_NOISE = `
  float h13(vec3 p) { p = fract(p * 0.1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
  vec3 h33(vec3 p) { p = fract(p * vec3(0.1031, 0.1030, 0.0973)); p += dot(p, p.yxz + 33.33); return fract((p.xxy + p.yxx) * p.zyx); }
  float vn3(vec3 p) {
    vec3 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(h13(i), h13(i + vec3(1.0, 0.0, 0.0)), f.x), mix(h13(i + vec3(0.0, 1.0, 0.0)), h13(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
               mix(mix(h13(i + vec3(0.0, 0.0, 1.0)), h13(i + vec3(1.0, 0.0, 1.0)), f.x), mix(h13(i + vec3(0.0, 1.0, 1.0)), h13(i + 1.0), f.x), f.y), f.z);
  }
  float fbm3(vec3 p) { float s = 0.0, a = 0.5; for (int k = 0; k < 4; k++) { s += a * vn3(p); p = p * 2.03 + vec3(7.1, 3.7, 5.3); a *= 0.5; } return s / 0.9375; }
  float cellEdge(vec3 p) {   // about 0 on the borders between Voronoi cells
    vec3 i = floor(p), f = fract(p); float d1 = 9.0, d2 = 9.0;
    for (int z = -1; z <= 1; z++) for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
      vec3 g = vec3(float(x), float(y), float(z)), r = g + h33(i + g) - f; float d = dot(r, r);
      if (d < d1) { d2 = d1; d1 = d; } else if (d < d2) d2 = d;
    }
    return sqrt(d2) - sqrt(d1);
  }
  float edgeLine(vec3 b, float px) { vec3 d = fwidth(b); vec3 e = smoothstep(vec3(0.0), d * px, b); return 1.0 - min(min(e.x, e.y), e.z); }
`;
/* triangle soup with flat facets for the procedural crystals: tri() turns each triangle to face away from `inside`
 * and records its edge coordinates ("bary"; skip: [AB, BC, CA] edges left dark, e.g. a quad's diagonal) and a random
 * value per facet ("facet": its own shimmer) */
function facetBuilder(r) {
  const pos = [], bary = [], facet = [], n = v3(), c = v3(), ab = v3(), ac = v3();
  const tri = (a, b, cc, skip, inside, f = r()) => {
    n.crossVectors(ab.subVectors(b, a), ac.subVectors(cc, a));
    c.copy(a).add(b).add(cc).multiplyScalar(1 / 3).sub(inside);
    if (n.dot(c) < 0) { [b, cc] = [cc, b]; skip = [skip[2], skip[1], skip[0]]; }
    const [sab, sbc, sca] = skip.map(Number);
    pos.push(a.x, a.y, a.z, b.x, b.y, b.z, cc.x, cc.y, cc.z);
    bary.push(1 + sbc, sca, sab, sbc, 1 + sca, sab, sbc, sca, 1 + sab);
    facet.push(f, f, f);
  };
  const quad = (a, b, cc, d, inside) => { const f = r(); tri(a, b, cc, [0, 0, 1], inside, f); tri(a, cc, d, [1, 0, 0], inside, f); };
  const build = () => {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute("bary", new THREE.Float32BufferAttribute(bary, 3));
    geo.setAttribute("facet", new THREE.Float32BufferAttribute(facet, 1));
    geo.computeVertexNormals();   // non-indexed: each facet keeps its own flat normal
    return geo;
  };
  return { tri, quad, build };
}
/* Ice Block's crystal, in yards around the unit's feet (H tall, about R in radius): a rough-hewn six-sided chunk with
 * a low, slanted roof, and hexagonal crystals with pointed tips breaking out of it, the low ones spreading over the
 * ground (each unit's seed gives it its own) */
function crystalGeometry(H, R, seed) {
  const r = rng(seed), { tri, quad, build } = facetBuilder(r), N = 6, a0 = r() * TAU;
  const ang = Array.from({ length: N }, (_, i) => a0 + ((i + (r() - 0.5) * 0.5) / N) * TAU);
  const rings = [[0, 1.0], [0.1, 1.06], [0.5, 1.02], [0.84, 0.92]].map(([t, k], j) => ang.map((a) => {
    const rr = R * k * (0.86 + r() * 0.24);
    return v3(Math.cos(a) * rr, j ? H * (t + (r() - 0.5) * 0.08) : 0, Math.sin(a) * rr);
  }));
  for (let j = 0; j + 1 < rings.length; j++) for (let i = 0; i < N; i++) {
    const p = rings[j][i], q = rings[j + 1][(i + 1) % N];
    quad(p, rings[j][(i + 1) % N], q, rings[j + 1][i], v3(0, (p.y + q.y) / 2, 0));
  }
  const top = rings[rings.length - 1], apex = v3((r() - 0.5) * R * 0.7, H * (0.97 + r() * 0.05), (r() - 0.5) * R * 0.7);
  for (let i = 0; i < N; i++) tri(top[i], top[(i + 1) % N], apex, [0, 0, 0], v3(0, H * 0.6, 0));
  const spike = (base, dir, len, rad) => {   // a hexagonal prism from base along dir, its last third a pointed tip
    const u = v3().crossVectors(dir, Math.abs(dir.y) < 0.9 ? v3(0, 1, 0) : v3(1, 0, 0)).normalize(), w = v3().crossVectors(dir, u);
    const rot = r() * TAU, sh = len * (0.6 + r() * 0.14), at = (d) => base.clone().addScaledVector(dir, d);
    const ring = (d, k) => Array.from({ length: 6 }, (_, i) => {
      const a = rot + (i / 6) * TAU;
      return at(d).addScaledVector(u, Math.cos(a) * rad * k).addScaledVector(w, Math.sin(a) * rad * k);
    });
    const r0 = ring(0, 1), r1 = ring(sh, 0.9 + r() * 0.15), tip = at(len).addScaledVector(u, (r() - 0.5) * rad * 0.5);
    for (let i = 0; i < 6; i++) {
      quad(r0[i], r0[(i + 1) % 6], r1[(i + 1) % 6], r1[i], at(sh * 0.5));
      tri(r1[i], r1[(i + 1) % 6], tip, [0, 0, 0], at(sh));
    }
  };
  const s = H / 2.4, K = 8;
  for (let k = 0; k < K; k++) {
    const a = a0 + ((k + 0.5) / K) * TAU + (r() - 0.5) * 0.5, out = v3(Math.cos(a), 0, Math.sin(a)), low = k % 2 === 0;
    const el = low ? 0.1 + r() * 0.25 : 0.35 + r() * 0.6;   // elevation from the ground, radians
    const dir = out.clone().multiplyScalar(Math.cos(el)).add(v3(0, Math.sin(el), 0)).normalize();
    spike(out.clone().multiplyScalar(R * 0.72).setY(H * (low ? 0.03 + r() * 0.06 : 0.12 + r() * 0.55)), dir,
      R * 0.28 + (low ? 0.45 + r() * 0.3 : 0.3 + r() * 0.35) * s, (0.08 + r() * 0.07) * s);
  }
  for (let k = 0; k < 2; k++) {   // two more out of the top
    const a = a0 + r() * TAU, out = v3(Math.cos(a), 0, Math.sin(a)), el = 0.9 + r() * 0.4;
    spike(out.clone().multiplyScalar(R * 0.4).setY(H * 0.78), out.clone().multiplyScalar(Math.cos(el)).add(v3(0, Math.sin(el), 0)).normalize(),
      (0.38 + r() * 0.25) * s, (0.09 + r() * 0.04) * s);
  }
  return build();
}
const frostTex = canvasTex(256, 256, (g, w, h) => {   // rime on the ground at the foot of the Ice Block
  const r = rng(29), gr = g.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, w / 2);
  gr.addColorStop(0, "rgba(225,245,255,0.85)"); gr.addColorStop(0.45, "rgba(200,232,255,0.55)"); gr.addColorStop(1, "rgba(200,232,255,0)");
  g.fillStyle = gr; g.fillRect(0, 0, w, h);
  g.strokeStyle = "rgba(255,255,255,0.5)"; g.lineCap = "round";
  for (let k = 0; k < 70; k++) {   // frost feathers growing outward
    const a = r() * TAU, r0 = w * (0.12 + r() * 0.2), len = w * (0.06 + r() * 0.22);
    let x = w / 2 + Math.cos(a) * r0, y = h / 2 + Math.sin(a) * r0;
    g.lineWidth = 0.6 + r() * 1.4;
    g.beginPath(); g.moveTo(x, y);
    for (let s = 0; s < 3; s++) { const b = a + (r() - 0.5) * 0.9; x += Math.cos(b) * len / 3; y += Math.sin(b) * len / 3; g.lineTo(x, y); }
    g.stroke();
  }
}, 1, 1);
/* Ice Block: the crystal drawn as glass. What is behind it and inside it (the mage) shows through blurred and tinted
 * blue: the scene is captured without the ice at half resolution (iceView, one extra render while a block is on
 * screen and quality is high; mip levels blur it where the ice is frosted) and each facet samples it a little
 * displaced, as glass refracts. "quality: low" draws plain see-through ice instead. On top: frosted patches, faint
 * cracks that spread as it is about to break (uIceCrack), bright facet edges, a fresnel rim, a cold glow and a slow
 * shimmer running up it; rime and mist on the ground at its foot. Grown, cracked and shattered by
 * Fighter.updateIceBlock and the AURA_REMOVE event. */
const iceView = { rt: null, size: new THREE.Vector2() };
function captureIceView() {   // before the frame is drawn: the scene behind the visible Ice Blocks, for their glass
  const blocks = fighters.filter((f) => f.block && f.block.g.visible && !f.block.mat.transparent);
  if (!blocks.length) return;
  renderer.getDrawingBufferSize(iceView.size);
  const w = Math.max(1, Math.round(iceView.size.x / 2)), h = Math.max(1, Math.round(iceView.size.y / 2));
  if (!iceView.rt) iceView.rt = new THREE.WebGLRenderTarget(w, h, { type: THREE.HalfFloatType, generateMipmaps: true,
    minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter, depthBuffer: true });
  else if (iceView.rt.width !== w || iceView.rt.height !== h) iceView.rt.setSize(w, h);
  for (const f of blocks) f.block.g.visible = false;
  const auto = renderer.shadowMap.autoUpdate;
  renderer.shadowMap.autoUpdate = false;   // this frame's shadow map is drawn by the main render
  renderer.setRenderTarget(iceView.rt);
  renderer.render(scene, camera);
  renderer.setRenderTarget(null);
  renderer.shadowMap.autoUpdate = auto;
  for (const f of blocks) {
    f.block.g.visible = true;
    f.block.u.uIceView.value = iceView.rt.texture; f.block.u.uIceScreen.value.copy(iceView.size);
  }
}
const iceBlockSize = (height) => ({ H: height + 0.25, R: 0.95 });   // yards: a little taller than the unit, ~2 wide
function makeIceBlock(height, seed) {
  const { H, R } = iceBlockSize(height), g = new THREE.Group();
  const u = { uIceTime: { value: 0 }, uIceCrack: { value: 0 }, uIceView: { value: null }, uIceScreen: { value: new THREE.Vector2(1, 1) } };
  const mat = new THREE.MeshStandardMaterial({ color: 0xcfeaff, roughness: 0.12, metalness: 0 });
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u);
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nattribute vec3 bary; attribute float facet; varying vec3 vBary; varying float vFacet; varying vec3 vObj;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvBary = bary; vFacet = facet; vObj = position;");
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", `#include <common>
        uniform float uIceTime; uniform float uIceCrack; uniform sampler2D uIceView; uniform vec2 uIceScreen;
        varying vec3 vBary; varying float vFacet; varying vec3 vObj;
        ${GLSL_NOISE}`)
      .replace("#include <roughnessmap_fragment>", `#include <roughnessmap_fragment>
        float iceFrost = smoothstep(0.42, 0.8, fbm3(vObj * vec3(2.3, 1.4, 2.3) + vFacet * 3.0));   // frosted patches
        roughnessFactor = clamp(roughnessFactor + iceFrost * 0.3, 0.0, 1.0);`)
      .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
        float iceNV = abs(dot(normal, normalize(vViewPosition)));
        float iceRim = pow(1.0 - iceNV, 3.0);
        float iceEdge = edgeLine(vBary, 1.2);
        float iceCrkAt = max(smoothstep(0.55, 0.75, fbm3(vObj * 1.2 + 4.0)), uIceCrack * 1.2);   // a few cracks; all over at the end
        vec3 iceCrkP = vObj * 2.6 + vec3(vn3(vObj * 5.0), vn3(vObj * 5.0 + 9.0), 0.0) * 0.5;   // jagged, not cells
        float iceCrk = (1.0 - smoothstep(0.0, 0.016 + 0.022 * uIceCrack, cellEdge(iceCrkP))) * min(1.0, iceCrkAt) * (0.35 + 0.65 * uIceCrack);
        float iceBand = smoothstep(0.86, 1.0, sin(vObj.y * 1.7 - vObj.x * 0.7 + vObj.z * 0.5 - uIceTime * 1.4));
        float iceTw = pow(0.5 + 0.5 * sin(uIceTime * (0.8 + vFacet * 1.4) + vFacet * 37.0), 18.0);
        vec3 iceExtra = vec3(0.2, 0.5, 0.95) * (0.05 + 0.07 * iceNV) + vec3(0.45, 0.8, 1.0) * iceRim * 1.1
          + vec3(0.75, 0.93, 1.0) * (iceEdge * 0.75 + iceCrk * (0.6 + 1.8 * uIceCrack) + iceFrost * 0.05 + iceBand * 0.22 + iceTw * 0.45);`)
      .replace("#include <opaque_fragment>", `#ifdef OPAQUE
          // glass: the scene behind, displaced by the facet's tilt, blurred where frosted, tinted blue by the ice
          vec2 iceUv = gl_FragCoord.xy / uIceScreen - normal.xy * (0.028 + 0.03 * iceFrost);
          vec3 iceBehind = textureLod(uIceView, iceUv, 0.6 + 2.6 * iceFrost).rgb * vec3(0.5, 0.76, 1.0) * (0.78 + 0.22 * iceNV);
          float iceMilk = clamp(0.12 + 0.24 * iceFrost + 0.3 * iceRim, 0.0, 1.0);   // frost and rim: milky
          outgoingLight = mix(iceBehind, totalDiffuse, iceMilk) + totalSpecular + iceExtra;
        #else
          diffuseColor.a *= clamp(0.42 + 0.3 * iceFrost + 0.45 * iceRim + 0.5 * iceEdge, 0.0, 1.0);
          outgoingLight += iceExtra + vec3(0.1, 0.3, 0.6) * (1.0 - iceFrost) * 0.35;   // bluer, as there is no tint
        #endif
        #include <opaque_fragment>`);
  };
  mat.customProgramCacheKey = () => "duel3d-iceblock";
  const mesh = new THREE.Mesh(crystalGeometry(H, R, seed), mat);
  mesh.renderOrder = 8;
  g.add(mesh);
  const rime = new THREE.Mesh(new THREE.CircleGeometry(R * 2.1, 40), new THREE.MeshBasicMaterial({ map: frostTex, transparent: true,
    depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }));
  rime.rotation.x = -Math.PI / 2; rime.position.y = 0.035; rime.renderOrder = 1;
  g.add(rime);
  g.visible = false;
  return { g, mat, u, rime, H, R };
}
function makeStars() {
  const g = new THREE.Group(), mat = new THREE.MeshBasicMaterial({ color: hdr(0xffe36b, 3) });
  for (let i = 0; i < 4; i++) {
    const s = new THREE.Mesh(new THREE.OctahedronGeometry(0.11, 0), mat);
    s.position.set(Math.cos((i * TAU) / 4) * 0.42, Math.sin(i * 1.7) * 0.05, Math.sin((i * TAU) / 4) * 0.42);
    g.add(s);
  }
  g.visible = false;
  return g;
}

/* Polymorph's sheep, built from primitives and facing +X: a woolly body of icosahedra, a dark head with ears, four
 * legs hanging from hip pivots (the trot swings them) and a tail. The legs hang from the root, so the body can bob
 * without lifting the hooves. Returns {root, body, head, legs, top (height of its back, yards)}. The manifest's
 * optional "polymorph" model replaces it (Fighter.ensureSheep). */
function makeSheep() {
  const root = new THREE.Group(), body = new THREE.Group(), head = new THREE.Group();
  root.add(body);
  const wool = new THREE.MeshStandardMaterial({ color: 0xf2eee3, roughness: 1, flatShading: true });
  const skin = new THREE.MeshStandardMaterial({ color: 0x2f2825, roughness: 0.8, flatShading: true });
  const eyeMat = new THREE.MeshStandardMaterial({ color: 0xf4efe0, roughness: 0.4 });
  const add = (parent, geo, mat, x, y, z, sx = 1, sy = sx, sz = sx) => {
    const m = new THREE.Mesh(geo, mat);
    m.position.set(x, y, z); m.scale.set(sx, sy, sz); m.castShadow = true;
    parent.add(m);
    return m;
  };
  const tuft = (r) => new THREE.IcosahedronGeometry(r, 1);
  add(body, tuft(0.4), wool, 0, 0.74, 0, 1.4, 1, 1.05);   // the fleece, and tufts around it
  for (const [x, y, z, r] of [[0.3, 0.94, 0.14, 0.24], [0.28, 0.92, -0.15, 0.23], [-0.04, 1.0, 0.04, 0.25], [-0.36, 0.9, 0.13, 0.22],
    [-0.38, 0.88, -0.14, 0.22], [0.12, 0.6, 0.24, 0.22], [-0.2, 0.6, -0.24, 0.22], [0.12, 0.62, -0.22, 0.2], [-0.22, 0.64, 0.22, 0.2]])
    add(body, tuft(r), wool, x, y, z);
  add(body, tuft(0.12), wool, -0.6, 0.8, 0);   // tail
  head.position.set(0.6, 0.94, 0);
  body.add(head);
  add(head, new THREE.IcosahedronGeometry(0.17, 1), skin, 0.1, -0.05, 0, 1.45, 0.95, 0.85);   // the face, muzzle forward
  add(head, tuft(0.13), wool, -0.03, 0.1, 0);   // a tuft on the forehead
  for (const z of [-1, 1]) {
    const ear = add(head, new THREE.ConeGeometry(0.055, 0.22, 5), skin, -0.02, 0.03, z * 0.17);
    ear.rotation.set(z * 1.75, 0, -0.35);   // sticking out sideways, drooping a little
    add(head, new THREE.SphereGeometry(0.026, 8, 6), eyeMat, 0.14, 0.03, z * 0.1);
  }
  const legGeo = new THREE.CylinderGeometry(0.068, 0.05, 0.48, 6).translate(0, -0.24, 0);   // hangs from its top
  const legs = [[0.3, 0.17], [0.3, -0.17], [-0.3, -0.17], [-0.3, 0.17]].map(([x, z]) => {   // diagonal pairs: 0+2, 1+3
    const hip = new THREE.Group();
    hip.position.set(x, 0.48, z);
    root.add(hip);
    add(hip, legGeo, skin, 0, 0, 0);
    return hip;
  });
  return { root, body, head, legs, top: 1.24 };
}

/* Retaliation: n thin steel blades circling the warrior at waist height, each with a faint additive streak behind
 * it (the bloom catches it). Spun and faded by Fighter.updateBlades; the materials are this warrior's own, so a
 * counterattack flares only its blades. */
function makeBlades(n = 3) {
  const g = new THREE.Group(), R = 1.1, items = [];
  const steel = new THREE.MeshStandardMaterial({ color: 0xdde4ec, metalness: 1, roughness: 0.22, emissive: 0x7fa6ff, emissiveIntensity: 0.25 });
  const grip = new THREE.MeshStandardMaterial({ color: 0x3b2c1f, metalness: 0.4, roughness: 0.6 });
  const streak = addMat(hdr(0xa9c8ff, 1.4), 0.3);
  const bladeGeo = new THREE.OctahedronGeometry(1, 0), guardGeo = new THREE.BoxGeometry(0.2, 0.035, 0.035);
  const streakGeo = new THREE.TorusGeometry(R, 0.016, 4, 20, 1.1);
  for (let i = 0; i < n; i++) {
    const arm = new THREE.Group();   // turns the blade around the circle
    arm.rotation.y = (i / n) * TAU;
    g.add(arm);
    const holder = new THREE.Group();   // the blade, tangent to the circle, tip leading (toward -Z as the circle spins)
    holder.position.set(R, 0, 0);
    holder.rotation.x = (i % 2 ? 1 : -1) * 0.45;   // tilted, alternately
    arm.add(holder);
    const blade = new THREE.Mesh(bladeGeo, steel);
    blade.scale.set(0.07, 0.014, 0.5); blade.position.z = -0.1; blade.castShadow = true;
    holder.add(blade);
    const guard = new THREE.Mesh(guardGeo, grip);
    guard.position.z = 0.42;
    holder.add(guard);
    const trail = new THREE.Mesh(streakGeo, streak);   // the arc it just swept (from +X toward +Z)
    trail.rotation.x = Math.PI / 2;
    arm.add(trail);
    items.push(holder);
  }
  g.visible = false;
  scene.add(g);
  return { g, steel, streak, items, spin: 0 };
}

/* Absorb shields: unit spheres stretched around the body by Fighter.updateShields, which also flares them when they
 * absorb a hit (`pulse`, and a ripple running out from where the hit came from: `hitDir`, `hitT`) */
const BARRIER_VERT = `attribute vec3 bary; attribute float facet; attribute vec3 sn;
  varying vec3 vBary; varying float vFacet; varying vec3 vObj; varying vec3 vNs; varying vec3 vNf; varying vec3 vView;
  void main() {
    vBary = bary; vFacet = facet; vObj = sn;   // sn: the direction on the sphere (noise, the ripple, the rim)
    vNs = normalize(normalMatrix * sn); vNf = normalize(normalMatrix * normal);
    vec4 mv = modelViewMatrix * vec4(position, 1.0); vView = -mv.xyz; gl_Position = projectionMatrix * mv;
  }`;
/* Ice Barrier's dome: a geodesic sphere whose corners are jittered so its facets are uneven, with some of the edges
 * left out so neighbouring facets join into larger plates (each plate shimmers as one) */
let plateSphere = null;
function plateSphereGeometry() {
  if (plateSphere) return plateSphere;
  const src = new THREE.IcosahedronGeometry(1, 3).attributes.position, r = rng(41), at = new Map(), verts = [], tris = [];
  for (let i = 0; i < src.count; i++) {   // the shared corners
    const k = [src.getX(i), src.getY(i), src.getZ(i)].map((x) => Math.round(x * 1e4)).join();
    if (!at.has(k)) { at.set(k, verts.length); verts.push(v3(src.getX(i), src.getY(i), src.getZ(i))); }
    tris.push(at.get(k));
  }
  const moved = verts.map((p) => p.clone().add(v3(r() - 0.5, r() - 0.5, r() - 0.5).multiplyScalar(0.09)).normalize()
    .multiplyScalar(1 + (r() - 0.5) * 0.05));
  const nT = tris.length / 3, up = Array.from({ length: nT }, (_, i) => i), edges = new Map();
  const find = (i) => (up[i] === i ? i : (up[i] = find(up[i])));
  for (let t = 0; t < nT; t++) for (let e = 0; e < 3; e++) {
    const a = tris[t * 3 + e], b = tris[t * 3 + ((e + 1) % 3)], k = Math.min(a, b) * 100000 + Math.max(a, b);
    if (!edges.has(k)) edges.set(k, { faces: [], drop: r() < 0.5 });
    edges.get(k).faces.push(t);
  }
  for (const e of edges.values()) if (e.drop && e.faces.length === 2) up[find(e.faces[0])] = find(e.faces[1]);
  const plateRand = new Map(), drop = (a, b) => (edges.get(Math.min(a, b) * 100000 + Math.max(a, b)).drop ? 1 : 0);
  const pos = [], bary = [], facet = [], sn = [];
  for (let t = 0; t < nT; t++) {
    const [a, b, c] = [tris[t * 3], tris[t * 3 + 1], tris[t * 3 + 2]], sab = drop(a, b), sbc = drop(b, c), sca = drop(c, a);
    const p = find(t);
    if (!plateRand.has(p)) plateRand.set(p, r());
    for (const v of [a, b, c]) { pos.push(moved[v].x, moved[v].y, moved[v].z); sn.push(verts[v].x, verts[v].y, verts[v].z); facet.push(plateRand.get(p)); }
    bary.push(1 + sbc, sca, sab, sbc, 1 + sca, sab, sbc, sca, 1 + sab);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute("bary", new THREE.Float32BufferAttribute(bary, 3));
  geo.setAttribute("facet", new THREE.Float32BufferAttribute(facet, 1));
  geo.setAttribute("sn", new THREE.Float32BufferAttribute(sn, 3));
  geo.computeVertexNormals();   // flat, per facet
  return (plateSphere = geo);
}
/* Ice Barrier: a shimmering dome of pale ice plates, nearly clear in the middle (the mage stays in plain view), with a
 * frosty fresnel rim, bright plate edges, plates glinting as it turns and frost drifting over it. A hit flares it and
 * cracks it around the point of impact, with a ripple running out from there. */
function makeIceShell() {
  const u = { time: { value: 0 }, alpha: { value: 0 }, pulse: { value: 0 }, hitT: { value: 9 }, hitDir: { value: v3(0, 0, 1) } };
  const mat = new THREE.ShaderMaterial({ uniforms: u, vertexShader: BARRIER_VERT,
    fragmentShader: `uniform float time; uniform float alpha; uniform float pulse; uniform float hitT; uniform vec3 hitDir;
      varying vec3 vBary; varying float vFacet; varying vec3 vObj; varying vec3 vNs; varying vec3 vNf; varying vec3 vView;
      ${GLSL_NOISE}
      void main() {
        vec3 V = normalize(vView), Ns = normalize(vNs), Nf = normalize(vNf);
        if (!gl_FrontFacing) { Ns = -Ns; Nf = -Nf; }
        float rim = pow(1.0 - abs(dot(Ns, V)), 2.4);
        float edge = edgeLine(vBary, 1.1);
        float frost = smoothstep(0.5, 0.85, fbm3(vObj * 3.2 + vec3(0.0, time * 0.06, 0.0)));
        float glint = pow(max(dot(reflect(-normalize(vec3(0.3, 0.75, 0.6)), Nf), V), 0.0), 40.0);   // plates catching the light
        float tw = pow(0.5 + 0.5 * sin(time * (0.6 + vFacet * 1.6) + vFacet * 53.0), 14.0);         // and twinkling
        float ang = acos(clamp(dot(normalize(vObj), hitDir), -1.0, 1.0));
        float ripple = exp(-pow((ang - hitT * 6.0) / 0.2, 2.0)) * max(0.0, 1.0 - hitT * 2.0);
        float spot = exp(-ang * ang * 5.0) * pulse, near = exp(-ang * ang * 1.5);   // the side the hit came from
        float crack = 0.0;
        if (pulse > 0.02) crack = (1.0 - smoothstep(0.0, 0.07, cellEdge(vObj * 4.5))) * smoothstep(1.0, 0.15, ang) * pulse;
        vec3 col = vec3(0.62, 0.84, 1.0) * (0.6 + 0.4 * frost) + vec3(0.34, 0.66, 1.0) * rim * 1.2
          + vec3(0.78, 0.92, 1.0) * edge * (0.7 + 0.6 * rim + 1.6 * pulse * near) + vec3(0.9, 0.97, 1.0) * (glint * 1.0 + tw * 0.5)
          + vec3(0.9, 0.97, 1.0) * edge * (glint + tw) * 2.0
          + vec3(0.7, 0.93, 1.0) * (ripple * 2.4 + spot * 1.6 + crack * 2.5);
        float a = 0.02 + 0.045 * frost + 0.32 * rim + edge * (0.07 + 0.3 * rim) + 0.1 * glint + 0.05 * tw
          + pulse * (0.04 + 0.32 * edge) * (0.15 + 0.85 * near) + 0.5 * ripple + 0.3 * spot + 0.6 * crack;
        if (!gl_FrontFacing) a *= 0.25;   // the far side, seen through the near one
        gl_FragColor = vec4(col, clamp(a * alpha, 0.0, 1.0));
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
    transparent: true, depthWrite: false, side: THREE.DoubleSide });
  const g = new THREE.Mesh(plateSphereGeometry(), mat);
  g.renderOrder = 11;
  g.visible = false;
  return { g, mat, u, k: 0 };
}
const runeTex = canvasTex(1024, 64, (g, w, h) => {   // a strip of arcane glyphs for the Mana Shield
  const r = rng(73), n = 16, cw = w / n;
  g.strokeStyle = "#fff"; g.lineWidth = 3.2; g.lineCap = "round"; g.lineJoin = "round";
  g.shadowColor = "#fff"; g.shadowBlur = 6;
  for (let i = 0; i < n; i++) {
    const x0 = i * cw + cw / 2, top = 12, bot = h - 12, mid = h / 2;
    g.beginPath();
    g.moveTo(x0, top); g.lineTo(x0, bot);   // the stave
    for (let k = 0, m = 1 + Math.floor(r() * 3); k < m; k++) {   // branches off it
      const y = top + r() * (bot - top), dx = (r() < 0.5 ? -1 : 1) * cw * (0.18 + r() * 0.18);
      g.moveTo(x0, y); g.lineTo(x0 + dx, y + (r() - 0.5) * 22);
    }
    g.stroke();
    if (r() < 0.45) { g.beginPath(); g.arc(x0 + (r() - 0.5) * 10, mid + (r() - 0.5) * 18, 5 + r() * 5, 0, TAU); g.stroke(); }
    if (r() < 0.35) { g.beginPath(); g.moveTo(x0 - cw * 0.3, bot - 4); g.lineTo(x0 + cw * 0.3, bot - 4); g.stroke(); }
  }
}, 1, 1, false);
const MANA_COMMON = `uniform float time; uniform float alpha; uniform float pulse; uniform float hitT; uniform vec3 hitDir;
  uniform sampler2D runes;
  const vec3 VIOLET = vec3(0.62, 0.28, 1.0), BLUE = vec3(0.28, 0.48, 1.0), PINK = vec3(1.0, 0.6, 1.0);
  float runeAt(vec2 uv) {   // the glyph strip (repeating along u; 0 outside 0 < v < 1), mip level taken across atan's seam
    vec2 dx = dFdx(uv), dy = dFdy(uv);
    dx.x -= floor(dx.x + 0.5); dy.x -= floor(dy.x + 0.5);
    return textureGrad(runes, vec2(uv.x, clamp(uv.y, 0.0, 1.0)), dx, dy).a * step(0.0, uv.y) * step(uv.y, 1.0);
  }`;
/* Mana Shield: a sphere of swirling arcane energy, violet into blue, twisting as it flows around the body, with a
 * ring of glyphs turning around the waist and a brighter fresnel rim; a circle of glyphs turns on the ground. */
function makeManaShell() {
  const u = { time: { value: 0 }, alpha: { value: 0 }, pulse: { value: 0 }, hitT: { value: 9 }, hitDir: { value: v3(0, 0, 1) },
              runes: { value: runeTex } };
  const mat = new THREE.ShaderMaterial({ uniforms: u,
    vertexShader: `varying vec3 vObj; varying vec3 vN; varying vec3 vView;
      void main() { vObj = position; vN = normalize(normalMatrix * normal); vec4 mv = modelViewMatrix * vec4(position, 1.0);
        vView = -mv.xyz; gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `${MANA_COMMON} varying vec3 vObj; varying vec3 vN; varying vec3 vView;
      ${GLSL_NOISE}
      void main() {
        vec3 N = normalize(vN), V = normalize(vView), p = normalize(vObj);
        float rim = pow(1.0 - abs(dot(N, V)), 2.0);
        float th = atan(p.z, p.x);
        float tw = th + time * 0.8 + p.y * 2.4;   // the flow turns around the body, twisting with height
        vec3 q = vec3(cos(tw), p.y * 1.4, sin(tw)) * 1.7;
        float n1 = fbm3(q + vec3(0.0, -time * 0.3, 0.0));
        float n2 = fbm3(q * 2.2 + vec3(n1 * 2.0, time * 0.45, -n1 * 1.5));
        float wisps = smoothstep(0.5, 0.92, n2);
        float arms = smoothstep(0.72, 1.0, 0.5 + 0.5 * sin(th * 3.0 + p.y * 5.5 - time * 2.6 + n1 * 4.0));
        float rune = runeAt(vec2(th / 6.2832 * 2.0 - time * 0.05, (p.y + 0.12) / 0.2 + 0.5)) * (0.55 + 0.45 * sin(time * 2.0 + th * 2.0));
        float ang = acos(clamp(dot(p, hitDir), -1.0, 1.0));
        float ripple = exp(-pow((ang - hitT * 6.0) / 0.25, 2.0)) * max(0.0, 1.0 - hitT * 2.0) + exp(-ang * ang * 4.0) * pulse;
        vec3 col = mix(VIOLET, BLUE, smoothstep(0.3, 0.7, n1)) * (0.2 + 1.1 * rim + 1.0 * wisps + 0.6 * arms)
          + PINK * (rune * 1.4 + ripple * 1.6);
        float a = 0.04 + 0.42 * rim + 0.36 * wisps + 0.18 * arms + 0.55 * rune + 0.6 * ripple;
        if (!gl_FrontFacing) a *= 0.35;
        gl_FragColor = vec4(col * (1.0 + 0.7 * pulse), clamp(a * alpha * (1.0 + 0.4 * pulse), 0.0, 1.0));
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide });
  const g = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 32), mat);
  g.renderOrder = 14;
  g.visible = false;
  const ringMat = new THREE.ShaderMaterial({ uniforms: u,
    vertexShader: "varying vec2 vUv; void main() { vUv = uv * 2.0 - 1.0; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: `${MANA_COMMON} varying vec2 vUv;
      void main() {
        float r = length(vUv), th = atan(vUv.y, vUv.x);
        float circles = exp(-pow((r - 0.93) / 0.025, 2.0)) + 0.7 * exp(-pow((r - 0.62) / 0.02, 2.0));
        float rune = runeAt(vec2(th / 6.2832 * 3.0 + time * 0.04, (r - 0.66) / 0.24));
        float glow = smoothstep(1.0, 0.0, r) * 0.25;
        vec3 col = mix(VIOLET, PINK, 0.35) * (circles * 1.6 + rune * 1.3) + VIOLET * glow;
        float a = (circles * 0.8 + rune * 0.75 + glow) * alpha * (1.0 + pulse) * smoothstep(1.0, 0.96, r);
        gl_FragColor = vec4(col, clamp(a, 0.0, 1.0));
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide });
  const ring = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 2.6), ringMat);
  ring.rotation.x = -Math.PI / 2; ring.position.y = 0.05; ring.renderOrder = 2; ring.visible = false;
  return { g, mat, u, ring, k: 0 };
}
/* Any other absorb shield (Power Word: Shield, Frost Ward, Fire Ward; the ruleset data says which auras absorb): a
 * bubble in its school's colour (holy gold, frost blue, fire orange, ...), clear in the middle, a bright fresnel rim,
 * bands of light rising over it and a slow shimmer; a hit flares it with a ripple from where it came from. */
let genShellGeo = null;
function makeGenericShell() {
  const u = { time: { value: 0 }, alpha: { value: 0 }, pulse: { value: 0 }, hitT: { value: 9 }, hitDir: { value: v3(0, 0, 1) },
              tint: { value: new THREE.Color(0xffe6a0) } };
  const mat = new THREE.ShaderMaterial({ uniforms: u,
    vertexShader: `varying vec3 vObj; varying vec3 vN; varying vec3 vView;
      void main() { vObj = position; vN = normalize(normalMatrix * normal); vec4 mv = modelViewMatrix * vec4(position, 1.0);
        vView = -mv.xyz; gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `uniform float time; uniform float alpha; uniform float pulse; uniform float hitT; uniform vec3 hitDir; uniform vec3 tint;
      varying vec3 vObj; varying vec3 vN; varying vec3 vView;
      ${GLSL_NOISE}
      void main() {
        vec3 N = normalize(vN), V = normalize(vView), p = normalize(vObj);
        float rim = pow(1.0 - abs(dot(N, V)), 2.2);
        float bands = pow(0.5 + 0.5 * sin(p.y * 11.0 - time * 2.2 + sin(atan(p.z, p.x) * 3.0 + time * 0.7) * 0.6), 8.0);
        float sh = smoothstep(0.45, 0.85, fbm3(p * 2.6 + vec3(0.0, -time * 0.35, time * 0.2)));
        float ang = acos(clamp(dot(p, hitDir), -1.0, 1.0));
        float ripple = exp(-pow((ang - hitT * 6.0) / 0.22, 2.0)) * max(0.0, 1.0 - hitT * 2.0) + exp(-ang * ang * 4.0) * pulse;
        vec3 col = tint * (0.25 + 1.1 * rim + 0.45 * bands + 0.3 * sh) + tint * ripple * 0.9;
        float a = 0.015 + 0.3 * rim + 0.07 * bands * (0.3 + rim) + 0.04 * sh + 0.35 * ripple;
        if (!gl_FrontFacing) a *= 0.3;
        gl_FragColor = vec4(col * (1.0 + 0.3 * pulse), clamp(a * alpha * (1.0 + 0.25 * pulse), 0.0, 1.0));
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide });
  const g = new THREE.Mesh(genShellGeo || (genShellGeo = new THREE.SphereGeometry(1, 40, 28)), mat);
  g.renderOrder = 13;
  g.visible = false;
  return { g, mat, u, k: 0 };
}

/* wow.export writes rigid gear (helm, shoulders, weapons) as loose meshes in their attachment point's own
 * space; hang each on its attachment bone so it follows the animation. bones: {slot: bone name} from the
 * manifest (HD skeletons have a dedicated bone per attachment point); offsets: {slot: [x, y, z]} yards. */
const ITEM_BONES = { "Head": ["bone_Head"], "Shoulder (L)": ["bone_ShoulderL"], "Shoulder (R)": ["bone_ShoulderR"],
  "Main-hand": ["bone_WeaponR", "bone_HandR"], "Off-hand": ["bone_WeaponL", "bone_HandL"] };
function rigItems(model, bones, offsets) {
  const items = [];
  model.traverse((o) => {
    const m = o.isMesh && !o.isSkinnedMesh && /^(.+)_Item\d+_\d+$/.exec(o.name);
    if (m) items.push([o, m[1].replace(/_/g, " ")]);   // GLTFLoader turned the slot name's spaces into "_"
  });
  for (const [o, slot] of items) {
    const bone = [bones[slot], ...(ITEM_BONES[slot] || [])].filter(Boolean).map((n) => byName(model, n)).find(Boolean);
    if (!bone) continue;
    bone.add(o);
    o.position.fromArray(offsets[slot] || [0, 0, 0]);
    o.quaternion.identity();
    o.scale.set(1, 1, 1);
  }
}
/* material rules [{match, submesh, blend: "add" | "alpha" | "cutout", opacity, hide, texture, emissive_texture,
 * emissive, uv_scroll}], matched against material and mesh names (case-insensitive substring; submesh: the mesh
 * name's trailing _<n>), first match wins. ambient > 0 adds the texture as a flat glow, standing in for the
 * strong ambient light WoW's artwork is painted for. Returns the materials whose texture scrolls. */
const norm = (n) => String(n || "").toLowerCase().replace(/\s+/g, "_");
async function applyMaterials(model, rules, ambient) {
  const made = new Map(), scrolling = [], texCache = new Map();
  const tex = (path) => {
    if (!texCache.has(path)) texCache.set(path, new THREE.TextureLoader().loadAsync(ASSETS + path).then((t) => {
      t.flipY = false; t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8;
      return t;
    }));
    return texCache.get(path);
  };
  const ruleFor = (m, o) => rules.find((r) => {
    if (r.submesh !== undefined && !norm(o.name).endsWith("_" + r.submesh)) return false;
    return [m.name, o.name].some((n) => norm(n).includes(norm(r.match)));
  });
  const meshes = [];
  model.traverse((o) => { if (o.isMesh) meshes.push(o); });
  for (const o of meshes) {
    const conv = async (m) => {
      const r = ruleFor(m, o);
      if (r && r.hide) { o.visible = false; return m; }
      const key = m.uuid + (r ? JSON.stringify(r) : "");
      if (made.has(key)) return made.get(key);
      const c = m.clone();
      made.set(key, c);
      if (r && r.texture) c.map = (await tex(r.texture)).clone();
      if (r && r.blend === "add") { c.transparent = true; c.blending = THREE.AdditiveBlending; c.depthWrite = false; c.opacity = r.opacity ?? 1; o.castShadow = false; }
      else if (r && r.blend === "alpha") { c.transparent = true; c.depthWrite = false; c.opacity = r.opacity ?? 1; }
      else if (r && r.blend === "cutout") { c.alphaTest = r.alpha_test ?? 0.5; }
      if (r && r.emissive_texture && c.emissive) {
        c.emissive = new THREE.Color(0xffffff); c.emissiveMap = await tex(r.emissive_texture); c.emissiveIntensity = r.emissive ?? 1;
      } else if (ambient > 0 && c.map && c.emissive && !(r && r.blend === "add")) {
        c.emissive = new THREE.Color(0xffffff); c.emissiveMap = c.map; c.emissiveIntensity = ambient;
      }
      if (r && r.uv_scroll && c.map) scrolling.push([c.map, r.uv_scroll]);
      c.needsUpdate = true;
      return c;
    };
    o.material = Array.isArray(o.material) ? await Promise.all(o.material.map(conv)) : await conv(o.material);
  }
  return scrolling;
}

/* depth-only copies of a model's opaque and cutout meshes, for the see-through stealth rendering: drawn just
 * before the model's see-through pass, they leave the nearest surface in the depth buffer, so the inner layers
 * (the body under the armour, the head under a helm) fail the depth test instead of showing through. Each copy
 * is a child of the mesh it copies (a skinned copy shares its skeleton), so it follows the animation; polygon
 * offset puts it a hair behind its mesh, so the nearest surface itself still passes. Hidden until stealth. */
const DEPTH_NONE = new THREE.MeshBasicMaterial({ visible: false });   // for multi-material meshes: parts that stay out
function depthCopies(model) {
  const meshes = [];
  model.traverse((o) => { if (o.isMesh && o.visible && o.material && !o.userData.depthOnly) meshes.push(o); });
  const out = [];
  for (const o of meshes) {
    const mats = [].concat(o.material).map((m) => {
      const transparent = m.userData.baseTransparent ?? m.transparent;   // stealth makes every material transparent
      if (transparent || !m.visible || !m.depthWrite || m.blending === THREE.AdditiveBlending) return null;
      const cut = m.alphaTest > 0;   // cutouts (hair, eyes) keep their holes
      return new THREE.MeshBasicMaterial({ colorWrite: false, transparent: true, side: m.side, fog: false,
        map: cut ? m.map : null, alphaMap: cut ? m.alphaMap : null, alphaTest: m.alphaTest,
        polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    });
    if (!mats.some(Boolean)) continue;
    const mat = Array.isArray(o.material) ? mats.map((m) => m || DEPTH_NONE) : mats[0];
    const d = o.isSkinnedMesh ? new THREE.SkinnedMesh(o.geometry, mat) : new THREE.Mesh(o.geometry, mat);
    if (o.isSkinnedMesh) { d.bind(o.skeleton, o.bindMatrix); d.bindMode = o.bindMode; d.bindMatrixInverse.copy(o.bindMatrixInverse); }
    if (o.morphTargetInfluences) { d.morphTargetInfluences = o.morphTargetInfluences; d.morphTargetDictionary = o.morphTargetDictionary; }
    d.userData.depthOnly = true; d.frustumCulled = false; d.castShadow = d.receiveShadow = false; d.visible = false;
    o.add(d);
    out.push(d);
  }
  return out;
}

class Fighter {
  constructor(k, unit) {
    this.k = k; this.unit = unit;
    this.root = new THREE.Group(); scene.add(this.root);   // position + facing
    this.body = new THREE.Group(); this.root.add(this.body);   // the model, leaning into diagonal runs
    this.yaw = Math.PI / 2; this.height = 2.1; this.face = null; this.lean = 0;
    this.mixer = null; this.actions = {}; this.clips = {}; this.cur = null; this.oneShot = null;
    this.base = null; this.pend = null; this.pendT = 0; this.flip = 0; this.hitCd = 0; this.glowT = 0; this.lost = false;
    this.deadFor = -1;   // arena: seconds since the unit was killed (-1 alive)
    this.ph = null; this.hand = null; this.stunHold = 0.45; this.label = ""; this.scrolling = [];
    this.ice = makeIce(); this.root.add(this.ice);
    this.block = null;   // Ice Block's crystal (made on first use, to the model's height)
    this.fx = {}; this.fxFail = {};   // the manifest's effect models (made on first use) and those that failed
    this.stars = makeStars(); this.root.add(this.stars);
    this.glow = new THREE.PointLight(0x7fd0ff, 0, 7, 2); scene.add(this.glow);
    this.sheep = null; this.sheepFace = null; this.sheepPop = 1;   // Polymorph (made on first use)
    this.headH = null;   // eased height of the head (the sheep's back while polymorphed): nameplate, floating text
    this.blades = null; this.retK = 0; this.retFlash = 0;          // Retaliation's blades (made on first use)
    this.iceShell = null; this.manaShell = null; this.genShell = null; this.absorbT = 0;   // absorb shields (made on first use)
    this.hitT = 9; this.hitDir = v3(0, 0, 1);   // the last absorbed hit: seconds since, direction it came from (unit space)
    this.flareKey = null;                       // and the shield that took it ("ice_barrier", "mana_shield")
    this.upper = null; this.upperActs = {}; this.hips = null;        // upper-body half of clips (load), its overlay
    this.over = null; this.want = null; this.queued = null; this.castUntil = 0; this.oneShotKind = null; this.motionCache = {};
  }
  async load(def) {
    const gltf = await loadGltf(ASSETS + def.model);
    const model = SkeletonUtils.clone(gltf.scene);
    model.scale.setScalar(def.scale || 1);
    this.yaw = ((def.yaw_deg ?? 90) * Math.PI) / 180;
    const hide = new Set((def.hide || []).flatMap((n) => [n, sanitize(n)]));
    model.traverse((o) => {
      if (hide.has(o.name)) o.visible = false;
      if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; o.frustumCulled = false; }
    });
    rigItems(model, def.item_bones || {}, def.item_offsets || {});
    this.scrolling = await applyMaterials(model, def.materials || [], def.ambient || 0);
    if (def.texture_override) {
      const tex = await new THREE.TextureLoader().loadAsync(ASSETS + def.texture_override);
      tex.flipY = false; tex.colorSpace = THREE.SRGBColorSpace; tex.needsUpdate = true;
      model.traverse((o) => { if (o.isMesh && o.material && o.material.map) { o.material = o.material.clone(); o.material.map = tex; } });
    }
    for (const at of def.attach || []) {   // extra gear on a bone (weapons, shields)
      const bone = byName(model, at.bone);
      if (!bone) { console.warn(`assets3d: ${def.model} has no bone "${at.bone}"`); continue; }
      const w = (await loadGltf(ASSETS + at.model)).scene.clone(true);
      if (at.scale) w.scale.setScalar(at.scale);
      if (at.offset) w.position.fromArray(at.offset);
      if (at.rot_deg) w.rotation.set(...at.rot_deg.map((d) => (d * Math.PI) / 180));
      w.traverse((o) => { if (o.isMesh) o.castShadow = true; });
      bone.add(w);
    }
    this.body.add(model);
    this.model = model; this.gltf = gltf;   // (Mirror Image copies the model and plays its clips)
    this.hand = byName(model, def.hand_bone || "handslot.r") || byName(model, "hand.r");
    model.updateMatrixWorld(true);
    this.height = clamp(new THREE.Box3().setFromObject(model).max.y, 1.2, 4.5);
    this.mixer = new THREE.AnimationMixer(model);
    this.mixer.addEventListener("finished", (e) => {
      if (e.action === this.oneShot) { this.oneShot = null; this.oneShotKind = null; this.play(this.base); }
    });
    for (const clip of gltf.animations) this.actions[clip.name] = this.mixer.clipAction(clip);
    this.clips = def.clips || {};
    // the upper body: the first spine bone found and everything under it (casts and swings while moving play there)
    const spine = [def.upper_body_bone, ...UPPER_BODY_BONES].filter(Boolean).map((n) => byName(model, n)).find(Boolean);
    if (spine) { this.upper = new Set(); spine.traverse((o) => this.upper.add(o.name)); }
    this.hips = ["bone_EXP_C1_Pelvis1", "bone_Root", "hips", "Hips", "pelvis"].map((n) => byName(model, n)).find(Boolean) || null;
    this.stunHold = def.stun_hold === undefined ? 0.45 : def.stun_hold;   // null: loop the stun clip
    this.label = def.label || def.model;
  }
  buildPlaceholder() {   // a simple figure when no model is configured
    const color = new THREE.Color(this.unit.color || "#888"), war = this.unit.class === "warrior";
    const g = new THREE.Group(), m = (c, o = {}) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.6, ...o });
    const legs = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.36, 0.9, 12), m(0x3b3026)); legs.position.y = 0.45; g.add(legs);
    const torso = new THREE.Mesh(new THREE.CapsuleGeometry(war ? 0.46 : 0.36, 0.6, 6, 14), m(color)); torso.position.y = 1.25; g.add(torso);
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.25, 16, 12), m(war ? 0x5f8f3a : 0xd8d0c0)); head.position.y = 1.95; g.add(head);
    if (!war) { const hat = new THREE.Mesh(new THREE.ConeGeometry(0.3, 0.7, 14), m(0x2b3f7a)); hat.position.y = 2.35; g.add(hat); }
    const arm = new THREE.Group(); arm.position.set(0.55, 1.55, 0); g.add(arm);
    const weapon = war
      ? new THREE.Mesh(new THREE.BoxGeometry(0.08, 1.7, 0.08), m(0x8a8a90, { metalness: 0.7, roughness: 0.3 }))
      : new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 1.9, 8), m(0x5a3b22));
    weapon.position.set(0, -0.15, 0.3); weapon.rotation.x = Math.PI / 2.4; arm.add(weapon);
    if (war) { const blade = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.42, 0.05), weapon.material); blade.position.y = 0.75; weapon.add(blade); }
    else { const orb = new THREE.Mesh(new THREE.SphereGeometry(0.12, 12, 8), new THREE.MeshBasicMaterial({ color: hdr(0x9fdcff, 3) })); orb.position.y = 1.0; weapon.add(orb); }
    g.traverse((o) => { if (o.isMesh) o.castShadow = true; });
    this.ph = { g, arm, torso, swing: 0, cast: 0, hit: 0, kneel: 0 };
    this.model = g; this.body.add(g); this.yaw = Math.PI / 2; this.height = war ? 2.2 : 2.6; this.hand = weapon;
    this.label = "stand-in figure";
  }
  /* manifest slot (idle, run, ..., "spell:<key>") -> clip name present in the model, with fallbacks */
  clipFor(slot) {
    for (let s = slot; s; s = FALLBACK[s]) {
      const v = s.startsWith("spell:") ? (this.clips.spells || {})[s.slice(6)] : this.clips[s];
      for (const n of Array.isArray(v) ? v : v ? [v] : []) if (this.actions[n]) return n;
    }
    return null;
  }
  hasSlot(slot) { return [].concat(this.clips[slot] || []).some((n) => this.actions[n]); }   // no fallbacks
  play(slot) {   // the looping (or held) base animation
    if (!this.mixer) return;
    const n = this.clipFor(slot) || (slot === "spin" ? this.motionClip("spin") : null) || this.clipFor("idle");
    const a = n && this.actions[n];
    if (!a) return;
    if (a === this.cur && a.isRunning() && !this.oneShot) return;
    // played once and held on the last frame (death, kneel; WoW's Stun clip loops unless stun_hold freezes it)
    const held = slot === "defeat" || slot === "death" || (slot === "stun" && this.stunHold !== null);
    a.reset();
    a.setLoop(held ? THREE.LoopOnce : THREE.LoopRepeat, Infinity);
    a.clampWhenFinished = held;
    a.setEffectiveTimeScale(1).setEffectiveWeight(1);
    // a death further back than the cross-fade (a seek past it) starts lying down, not falling again
    const into = this.deadFor >= 0 && held ? Math.min(this.deadFor, a.getClip().duration) : 0;
    a.time = into;
    if (this.cur && this.cur !== a && into < 0.2) a.crossFadeFrom(this.cur, 0.2, false);
    a.play();
    this.cur = a;
  }
  setBase(slot) {
    if (slot === this.base) return;
    this.base = slot;
    if (HELD.has(slot)) this.stopOverlay();   // stunned, frozen, dead: a cast's motion stops
    if (!this.oneShot || HELD.has(slot)) { this.oneShot = null; this.play(slot); }
  }
  /* a full-body one-shot over the base (standing casts and swings, hit reactions, victory); `repeat`: a short clip
   * repeats up to MIN_ONESHOT_S (casts and swings) */
  once(name, maxDur = 1.1, repeat = false) {
    if (!this.mixer || !name || HELD.has(this.base)) return null;
    const a = this.actions[name];
    if (!a) return null;
    if (this.trk && (this.trk.a === this.oneShot || (this.over && this.trk.a === this.over.a))) this.trk.rec.cutBy = this.trk.rec.cutBy || name;
    this.stopOverlay();
    a.reset();
    const n = repeat ? loopsOf(a) : 1;
    a.setLoop(n > 1 ? THREE.LoopRepeat : THREE.LoopOnce, n);
    a.clampWhenFinished = true;
    a.setEffectiveTimeScale(Math.max(1, a.getClip().duration / maxDur)).setEffectiveWeight(1);
    if (this.cur && this.cur !== a) a.crossFadeFrom(this.cur, 0.1, false);
    a.play();
    this.cur = a; this.oneShot = a; this.oneShotKind = null;
    return a;
  }
  /* the clip's upper-body half: the tracks of the spine and everything above it (UPPER_BODY_BONES), made on first use */
  upperAction(name) {
    if (!this.upper || !this.actions[name]) return null;
    if (!(name in this.upperActs)) {
      const clip = this.actions[name].getClip();
      const tracks = clip.tracks.filter((t) => this.upper.has(THREE.PropertyBinding.parseTrackName(t.name).nodeName));
      this.upperActs[name] = tracks.length ? this.mixer.clipAction(new THREE.AnimationClip(`${name}#upper`, clip.duration, tracks)) : null;
    }
    return this.upperActs[name];
  }
  /* a one-shot on the upper body only, over whatever the legs do (a cast or a swing while running): weighted LAYER_W
   * against the base, so the base's upper half gives way to it, in over 0.12 s and out over its last 0.2 s
   * (updateOverlay); `from` starts it part-way (a standing one-shot handed over when the unit starts to move) */
  overlayOnce(name, maxDur = 1.1, from = 0) {
    const a = this.upperAction(name);
    if (!a || HELD.has(this.base)) return false;
    if (this.trk && this.over && this.trk.a === this.over.a) this.trk.rec.cutBy = this.trk.rec.cutBy || name;
    this.stopOverlay();
    const ts = Math.max(1, a.getClip().duration / maxDur), n = loopsOf(a);
    a.reset();
    a.setLoop(n > 1 ? THREE.LoopRepeat : THREE.LoopOnce, n);
    a.clampWhenFinished = true;
    a.setEffectiveTimeScale(ts).setEffectiveWeight(0);
    a.time = from;
    a.play();
    // its own clock (mixer seconds since it started, counting `from`): a repeated clip's time wraps around
    this.over = { a, t0: this.mixer.time - from / ts, T: (n * a.getClip().duration) / ts };
    return true;
  }
  updateOverlay(dts) {   // before the mixer runs: the overlay's weight for where this frame takes it; gone once it ends
    const o = this.over;
    if (!o) return;
    const t = this.mixer.time - o.t0;
    if (t >= o.T) { this.stopOverlay(); return; }
    const e = t + dts;
    o.a.setEffectiveWeight(LAYER_W * clamp(Math.min(e / 0.12, (o.T - e) / 0.2), 0, 1));
  }
  stopOverlay() { if (this.over) { this.over.a.stop(); this.over = null; } }
  /* a clip for a cast motion kind (castMotion): the manifest's clips.motions.<kind>, else the first MOTION_CLIPS name
   * the model has (WoW's names carry " (ID n variation v)"); "melee" is the unit's own attack swing */
  motionClip(kind) {
    if (!kind) return null;
    if (kind === "melee") return [].concat(this.clips.attack || []).find((n) => this.actions[n]) || null;
    if (!(kind in this.motionCache)) {
      const names = Object.keys(this.actions), want = [...[].concat((this.clips.motions || {})[kind] || []), ...(MOTION_CLIPS[kind] || [])];
      const find = (w) => (this.actions[w] ? w : names.find((n) => n.startsWith(w + " (") && n.includes("variation 0")) || names.find((n) => n.startsWith(w + " (")));
      this.motionCache[kind] = want.map(find).find(Boolean) || null;
    }
    return this.motionCache[kind];
  }
  spellClip(key, sp) { return this.clipFor("spell:" + key) || this.motionClip(castMotion(this.unit, sp)); }
  attack() {
    if (this.ph) { this.ph.swing = 1; return; }
    const list = [].concat(this.clips.attack || []).filter((n) => this.actions[n]);
    if (list.length && !(this.want && this.want.kind === "spell")) this.want = { kind: "attack", clip: list[this.flip++ % list.length] };
  }
  spell(key, sp = -1) {   // a successful cast: its motion starts in update(), once this tick's base slot is known
    if (this.ph) { if (this.unit.class === "warrior") this.ph.swing = 1; else this.ph.cast = 1; return; }
    this.want = { kind: "spell", key, clip: this.spellClip(key, sp), t0: tPlay };
  }
  /* a cast's or a swing's motion: the full clip when standing, its upper half over the legs when moving. A cast plays
   * at least MIN_SPELL_S (or to its end): a white swing meanwhile is skipped, another cast waits for it (only the
   * newest waits, so a burst of instants shows the first and the last). A cast made the moment a stun ends still
   * shows, as the base slot is already updated here. */
  startOneShot(w, slot, sp) {
    const rec = w.rec || (ANIM_LOG && w.kind === "spell" ? (w.rec = this.logCast(w, sp)) : null);
    if (w.kind === "spell" && w.clip && tPlay < this.castUntil) {
      if (this.queued && this.queued.rec) this.queued.rec.played = "skipped (a newer cast)";
      this.queued = w;
      return;
    }
    if (rec && w.t0 !== undefined) rec.waited = +(tPlay - w.t0).toFixed(2);
    const pose = { charge: "charge run", spin: "spin", frozen: "ice block", stealth_idle: "stealth pose", stealth_run: "stealth pose",
                   stealth_walk: "stealth pose" }[this.base];   // casts whose motion is a base pose
    if (!w.clip || !this.mixer) {
      if (rec) rec.played = !this.mixer ? "stand-in" : NO_CAST_MOTION.test(w.key) ? (pose ? `${pose} (base)` : "none (stance)") : "no clip";
      return;
    }
    if (HELD.has(this.base)) { if (rec) rec.played = pose ? `${pose} (base)` : `not played (${this.base})`; return; }
    if (w.kind === "attack" && tPlay < this.castUntil) return;   // a cast is still showing
    let a = null, mode = "upper";
    if (sp > 0.6 && MOVE_SLOTS.has(slot) && this.upperAction(w.clip)) {
      // an older full-body one-shot still playing gives the legs back to the run (and is not handed over later)
      if (this.oneShot) { this.oneShot = null; this.oneShotKind = null; this.play(slot); }
      if (this.overlayOnce(w.clip)) a = this.over.a;
    }
    if (!a && (a = this.once(w.clip, 1.1, true))) { this.oneShotKind = w.kind; mode = "full"; }
    if (!a) { if (rec) rec.played = "not played"; return; }
    if (rec) this.track(rec, a, mode);
    if (w.kind === "spell") this.castUntil = tPlay + Math.min(MIN_SPELL_S, a.getClip().duration / a.getEffectiveTimeScale());
  }
  /* a standing one-shot still playing when the unit starts to move: the legs go back to the run and the rest of the
   * motion continues on the upper body, from where it was */
  handOver(slot, sp) {
    if (!this.oneShot || !this.oneShotKind || this.over || sp <= 0.6 || !MOVE_SLOTS.has(slot) || HELD.has(slot)) return;
    const a = this.oneShot, from = a.time;
    if (!this.upperAction(a.getClip().name)) return;
    this.oneShot = null; this.oneShotKind = null;
    this.play(slot);   // cross-fades from the one-shot
    this.overlayOnce(a.getClip().name, 1.1, from);
    if (this.trk && this.trk.a === a) { this.trk.a = this.over.a; this.trk.mode = "upper"; this.trk.rec.played = "full, then upper"; }
  }
  logCast(w, sp) {   // ?animlog=1: what a cast played; how far it ran while visible is filled in by trackSpell
    const rec = { t: +tPlay.toFixed(2), k: this.k, cls: this.unit.class, key: w.key, clip: w.clip || null, base: this.base,
                  speed: +sp.toFixed(1), played: "", dur: 0, ran: 0, cutBy: null };
    ANIM_LOG.push(rec);
    return rec;
  }
  track(rec, a, mode) {
    rec.played = mode;
    rec.dur = +((loopsOf(a) * a.getClip().duration) / a.getEffectiveTimeScale()).toFixed(2);
    this.trk = { rec, a, mode, m0: mode === "upper" ? this.over.t0 : this.mixer.time };
  }
  trackSpell() {   // after the mixer ran: seconds of the motion played while it showed (a full one at weight >= 0.5)
    const tr = this.trk;
    const live = tr.mode === "upper" ? !!this.over && this.over.a === tr.a : this.oneShot === tr.a;
    if (live && (tr.mode === "upper" || tr.a.getEffectiveWeight() >= 0.5))
      tr.rec.ran = +Math.max(tr.rec.ran, Math.min(tr.rec.dur, this.mixer.time - tr.m0)).toFixed(2);
    if (!live) this.trk = null;
  }
  hitReact() {
    if (this.ph) { this.ph.hit = 1; return; }
    if (this.hitCd > 0 || this.oneShot || this.over || this.base !== "idle") return;
    this.once(this.clipFor("hit"), 0.7);
    this.hitCd = 1.2;
  }
  victory() {
    if (this.deadFor >= 0) return;   // a fallen winner stays down
    if (this.ph) { this.ph.cast = 1; return; }
    const n = this.clipFor("victory");
    if (n) this.once(n, 2.5);
  }
  /* a stealthed fighter is drawn see-through (it stays visible to the viewer), showing only its nearest surface:
   * depth-only copies of its meshes go first (depthCopies). Both passes come after everything else in the scene
   * (stealthOrder), so the depth they leave behind hides nothing drawn later (particles behind the fighter) */
  setStealth(on) {
    if (this.stealthOn === on && this.stealthModel === this.model) return;   // the model loads asynchronously
    if (this.stealthModel !== this.model && this.model) {   // own materials: clones share them (mirror matches)
      this.model.traverse((o) => { if (o.isMesh && o.material && !o.userData.depthOnly) o.material = Array.isArray(o.material) ? o.material.map((m) => m.clone()) : o.material.clone(); });
      this.depth = null;
    }
    this.stealthOn = on;
    this.stealthModel = this.model;
    if (!this.model) return;
    if (on && !this.depth) this.depth = depthCopies(this.model);   // made once, on the first stealth
    this.model.traverse((o) => {
      if (!o.isMesh || !o.material || o.userData.depthOnly) return;
      for (const m of [].concat(o.material)) {
        if (m.userData.baseOpacity === undefined) { m.userData.baseOpacity = m.opacity; m.userData.baseTransparent = m.transparent; }
        m.transparent = on || m.userData.baseTransparent;
        m.opacity = on ? 0.3 * m.userData.baseOpacity : m.userData.baseOpacity;
        m.needsUpdate = true;
      }
    });
    for (const d of this.depth || []) d.visible = on;
    this.order = undefined;
    this.stealthOrder(on ? 20 : null);
  }
  /* render order while stealthed: r for the depth copies, r + 1 for the see-through pass (null: as loaded). The
   * renderer sorts transparent objects by renderOrder first; several stealthed fighters get 20, 22, ... with the
   * farthest first (tick), so a nearer one does not hide a farther one behind its depth. */
  stealthOrder(r) {
    if (r === this.order || !this.model) return;
    this.order = r;
    this.model.traverse((o) => {
      if (!o.isMesh) return;
      if (o.userData.depthOnly) { o.renderOrder = r ?? 0; return; }
      if (o.userData.baseOrder === undefined) o.userData.baseOrder = o.renderOrder;
      o.renderOrder = r === null ? o.userData.baseOrder : r + 1;
    });
  }
  resetAnim() {
    if (this.mixer) this.mixer.stopAllAction();
    this.cur = null; this.oneShot = null; this.base = null; this.pend = null; this.face = null; this.glowT = 0;
    this.sheepFace = null; this.sheepPop = 1; this.retFlash = 0; this.absorbT = 0; this.hitT = 9; this.trk = null;
    this.over = null; this.want = null; this.queued = null; this.castUntil = 0; this.oneShotKind = null;
  }
  /* where the body is (its hips) in the unit's own space: lunging clips (a staff thrust) carry it off the unit's spot */
  bodyOffset() {   // (also brings the root's world matrix up to date, for localToWorld after it)
    if (!this.hips || !this.body.visible) { this.root.updateWorldMatrix(true, false); return v3(); }
    return this.root.worldToLocal(this.hips.getWorldPosition(v3())).setY(0);
  }
  /* absorb shields while their aura lasts (not inside the Ice Block): Ice Barrier's dome of ice plates (turning slowly,
   * frost glinting on it), Mana Shield's swirling sphere and its circle of glyphs on the ground; or the manifest's
   * models for them (modelEffect). They grow in and out (at once when paused, e.g. after a seek), fit the visible body
   * (a sheep too), and flare for a moment when they absorb a hit, from the side it came from (absorbHit). */
  updateShields(s, dts) {
    const h = this.headH ?? this.height, up = this.deadFor < 0 && s.iceMs < 0, off = this.bodyOffset();
    this.absorbT = Math.max(0, this.absorbT - dts * 3);
    this.hitT += dts;
    const shell = (cur, on, make, r, key) => {
      if (!on && !cur) return null;
      const sh = cur || make();
      if (!cur) { this.root.add(sh.g); if (sh.ring) this.root.add(sh.ring); }
      sh.k = dts > 0 ? clamp(sh.k + (on ? 1 : -1) * dts * 4, 0, 1) : on ? 1 : 0;
      sh.g.visible = sh.k > 0.001;
      if (sh.ring) sh.ring.visible = sh.g.visible;
      const grow = (0.85 + 0.15 * sh.k) * (1 + 0.06 * this.absorbT);
      sh.g.position.set(off.x, h * 0.5, off.z);
      sh.g.scale.set(r * grow, h * 0.58 * grow, r * grow);
      if (sh.g.visible) {
        const u = sh.u;
        const flare = this.flareKey === key;   // only the shield that took the hit flares
        u.time.value = tPlay; u.alpha.value = sh.k; u.hitT.value = flare ? this.hitT : 9; u.pulse.value = flare ? this.absorbT : 0;
        if (flare && this.hitT < 1) u.hitDir.value.copy(this.hitDir).applyAxisAngle(_Y, -sh.g.rotation.y);   // into the turning shell
      }
      return sh;
    };
    const iceOn = s.barrier && up, manaOn = s.manaShield && up;
    const iceModel = this.modelEffect("ice_barrier", iceOn, dts), manaModel = this.modelEffect("mana_shield", manaOn, dts);
    const ice = (this.iceShell = shell(this.iceShell, iceOn && !iceModel, makeIceShell, 1.0, "ice_barrier"));
    if (ice && ice.g.visible) {
      ice.g.rotation.y += dts * 0.22;
      if (dts > 0 && ice.k > 0.5 && Math.random() < dts * 6) {   // frost glinting on the dome
        const d = v3(rand(-1, 1), rand(-0.6, 1), rand(-1, 1)).normalize();
        fxp.emit(this.root.localToWorld(v3(off.x + d.x, h * 0.5 + d.y * h * 0.58, off.z + d.z)), v3(0, rand(0.05, 0.2), 0),
          hdr(0xeaf8ff, 1.7), 0.1, 0.7, { a: 0.9 });
      }
    }
    const mana = (this.manaShell = shell(this.manaShell, manaOn && !manaModel, makeManaShell, 1.12, "mana_shield"));
    if (mana && mana.g.visible) {
      mana.ring.position.set(off.x, 0.05, off.z);
      mana.ring.rotation.z = tPlay * 0.35;
      if (dts > 0 && mana.k > 0.5 && Math.random() < dts * 5) {   // arcane motes drifting up from the glyphs
        const a = rand(0, TAU);
        fxp.emit(this.root.localToWorld(v3(off.x + Math.cos(a) * 1.0, 0.15, off.z + Math.sin(a) * 1.0)), v3(0, rand(0.4, 0.9), 0),
          hdr(0xb98aff, 1.8), 0.12, 0.9, { a: 0.8 });
      }
    }
    // any other absorb shield (Power Word: Shield, a ward) while no built-in one shows: a bubble in its school's colour
    const genOn = s.shield >= 0 && up && !iceOn && !manaOn;
    if (genOn) this.genTint = SHIELD_TINT[KA && KA.auraSchool ? KA.auraSchool(s.shield) : ""] || 0xdff0ff;
    const gen = (this.genShell = shell(this.genShell, genOn, makeGenericShell, 1.06, "generic"));
    if (gen && gen.g.visible) gen.u.tint.value.setHex(this.genTint || 0xffe6a0);
  }
  /* a shield took a hit (from fighter A, if known): the shield that absorbs first flares (Ice Barrier, then Mana
   * Shield, as the core spends them), with a ripple from the side the hit came from and a few sparks there */
  absorbHit(A) {
    this.absorbT = 1; this.hitT = 0;
    const c = this.chest();
    if (A && A !== this) {   // the direction of the attacker, in the unit's own space (the shells turn with the unit)
      const d = A.chest().sub(c);
      d.applyAxisAngle(_Y, -this.root.rotation.y).setY(d.y * 0.3);
      if (d.lengthSq() > 1e-4) this.hitDir.copy(d.normalize());
    }
    const iceUp = (this.iceShell && this.iceShell.k > 0) || (this.fx.ice_barrier && this.fx.ice_barrier.k > 0);
    const manaUp = (this.manaShell && this.manaShell.k > 0) || (this.fx.mana_shield && this.fx.mana_shield.k > 0);
    const genUp = !!(this.genShell && this.genShell.k > 0);
    this.flareKey = iceUp ? "ice_barrier" : manaUp ? "mana_shield" : genUp ? "generic" : null;
    if (!this.flareKey) return;
    const p = c.clone().add(this.hitDir.clone().applyAxisAngle(_Y, this.root.rotation.y).multiplyScalar(0.95));
    fxp.burst(p, iceUp ? hdr(0xd8f4ff, 1.8) : manaUp ? hdr(0xb08cff, 2) : hdr(this.genTint || 0xffe6a0, 1.9), 16, 3.2, 0.12, 0.35, { dr: 2 });
  }
  /* a shield broke (its aura removed before it ran out): Ice Barrier bursts into splinters of ice off its dome, Mana
   * Shield into arcane sparks, any other shield into sparks of its colour; it vanishes at once instead of fading.
   * kind: "ice", "mana" or "generic" (true / false: ice / mana, as before) */
  shieldBreak(kind) {
    if (kind === true || kind === false) kind = kind ? "ice" : "mana";
    const ice = kind === "ice";
    const sh = ice ? this.iceShell : kind === "mana" ? this.manaShell : this.genShell;
    const fxm = kind === "generic" ? null : this.fx[ice ? "ice_barrier" : "mana_shield"];
    const shown = !!sh && sh.k > 0.05;
    if (sh) { sh.k = 0; sh.g.visible = false; if (sh.ring) sh.ring.visible = false; }
    if (fxm) fxm.k = 0;
    const h = this.headH ?? this.height, c = this.root.position.clone().setY(h * 0.5);
    if (kind === "generic") {
      if (!shown) return;   // (none showed: a built-in shield was up over it)
      const col = this.genTint || 0xffe6a0;
      fxp.burst(c, hdr(col, 2.0), 60, 4.5, 0.16, 0.55, { dr: 2 });
      ringFx(this.root.position, hdr(col, 1.6), 2.2, 0.4, 0.1);
      flashFx(c, hdr(col, 1.1), 1.5, 0.22);
    } else if (ice) {
      for (let n = 0; n < 34; n++) {
        const d = v3(rand(-1, 1), rand(-0.5, 1), rand(-1, 1)).normalize();
        const p = c.clone().add(v3(d.x * 1.0, d.y * h * 0.58, d.z * 1.0));
        shards.emit(p, d.clone().multiplyScalar(rand(1.5, 4)).add(v3(0, rand(0.5, 2.5), 0)), rand(0.08, 0.16), rand(0.9, 1.4));
      }
      fxp.burst(c, hdr(0xe2f6ff, 1.8), 50, 4, 0.16, 0.6, { dr: 1.5 });
      flashFx(c, hdr(0xbfe8ff, 1.2), 1.6, 0.22);
    } else {
      fxp.burst(c, hdr(0xb98aff, 2.2), 70, 5, 0.18, 0.55, { dr: 2 });
      ringFx(this.root.position, hdr(0xa070ff, 1.8), 2.4, 0.4, 0.1);
      flashFx(c, hdr(0xc8a0ff, 1.2), 1.6, 0.22);
    }
  }
  /* Ice Block's crystal (or the manifest's model for it) while the aura lasts: it grows up from the ground in a
   * moment, glows cold, breathes mist over the floor, cracks in its last 0.8 s and trembles; the shatter itself is the
   * AURA_REMOVE event (iceBurst) */
  updateIceBlock(s, dts) {
    const on = s.iceMs >= 0 && this.deadFor < 0;
    if (this.modelEffect("ice_block", on, dts)) { if (this.block) this.block.g.visible = false; return; }
    if (!on && !this.block) return;
    if (!this.block) { this.block = makeIceBlock(this.height, 11 + this.k * 7); this.root.add(this.block.g); }
    const B = this.block;
    B.g.visible = on;
    if (!on) return;
    const g = clamp(s.iceMs / 220, 0, 1), e = 1 - Math.pow(1 - g, 3);
    B.g.scale.set(0.7 + 0.3 * e, Math.max(0.03, e), 0.7 + 0.3 * e);
    const crack = s.iceLeft >= 0 ? clamp(1 - s.iceLeft / 800, 0, 1) : 0;
    B.u.uIceTime.value = tPlay; B.u.uIceCrack.value = crack;
    const glass = $("quality").value === "high";   // low: plain see-through ice (no extra render of the scene)
    if (B.mat.transparent === glass) { B.mat.transparent = !glass; B.mat.needsUpdate = true; }
    B.g.position.set(crack > 0 && dts > 0 ? rand(-1, 1) * 0.015 * crack : 0, 0, crack > 0 && dts > 0 ? rand(-1, 1) * 0.015 * crack : 0);
    if (dts > 0 && Math.random() < dts * 10) {   // cold mist rolling off its foot
      const a = rand(0, TAU), r = rand(0.7, 1.2);
      fxp.emit(this.root.position.clone().add(v3(Math.cos(a) * r, rand(0.05, 0.3), Math.sin(a) * r)),
        v3(Math.cos(a) * rand(0.15, 0.4), rand(0.02, 0.12), Math.sin(a) * rand(0.15, 0.4)), hdr(0xcfe9ff, 0.55), rand(0.8, 1.3), rand(1.6, 2.4), { a: 0.22, dr: 0.6 });
    }
  }
  /* Ice Block ends: the crystal bursts into splinters, with a flash and a puff of frost (or forms: a puff of frost) */
  iceBurst(on) {
    const c = this.chest(), { H, R } = this.block || iceBlockSize(this.height);
    fxp.burst(c, hdr(0xd8f2ff, 1.6), on ? 60 : 80, on ? 2.5 : 6.5, on ? 0.3 : 0.15, on ? 0.6 : 0.8, on ? { dr: 2 } : { g: 7, dr: 0.6 });
    flashFx(c, hdr(0x9fdcff, 1.3), on ? 1.4 : 1.9, 0.3);
    if (on) { ringFx(this.root.position, hdr(0xbfe8ff, 1.4), 2.2, 0.35); return; }
    const o = this.root.position;
    for (let n = 0; n < 56; n++) {
      const a = rand(0, TAU), rr = R * Math.sqrt(Math.random()), y = rand(0.1, H), out = v3(Math.cos(a), 0, Math.sin(a));
      shards.emit(v3(o.x + out.x * rr, y, o.z + out.z * rr), out.multiplyScalar(rand(1.8, 5.5)).add(v3(0, rand(1, 4.5), 0)),
        rand(0.1, 0.26), rand(1.2, 1.9));
    }
    for (let n = 0; n < 10; n++) {   // the cold mist it leaves, low over the floor
      const a = rand(0, TAU);
      fxp.emit(o.clone().add(v3(Math.cos(a) * 0.6, rand(0.15, 0.6), Math.sin(a) * 0.6)), v3(Math.cos(a) * rand(0.6, 1.4), rand(0, 0.15), Math.sin(a) * rand(0.6, 1.4)),
        hdr(0xd8eeff, 0.5), rand(1.8, 2.6), rand(1.4, 2.0), { a: 0.1, dr: 1.4 });
    }
  }
  /* the manifest's model for an effect (effects.<key>) while `on`: made on first use (a copy of each part with its own
   * materials, for the fade), held on its attachment point, its clip looping on duel time; it grows and fades in and
   * out like the built-in effects and swells when a shield absorbs a hit. false: no model for it (or it failed to
   * load), the caller draws the built-in effect. */
  modelEffect(key, on, dts) {
    const parts = effectAssets[key];
    if (!parts || this.fxFail[key]) return false;
    let fx = this.fx[key];
    if (!fx) {
      if (!on) return true;
      try { fx = this.fx[key] = this.makeModelEffect(parts); }
      catch (e) { console.warn(`assets3d: effects.${key} failed, using the built-in effect`, e); this.fxFail[key] = true; return false; }
    }
    fx.k = dts > 0 ? clamp(fx.k + (on ? 1 : -1) * dts * 4, 0, 1) : on ? 1 : 0;
    const vis = fx.k > 0.001, h = this.headH ?? this.height, off = vis ? this.bodyOffset() : null;
    const flare = this.flareKey === key ? this.absorbT : 0, swell = (0.85 + 0.15 * fx.k) * (1 + 0.06 * flare);
    for (const p of fx.parts) {
      p.holder.visible = vis;
      if (!vis) continue;
      if (p.at === "chest") p.holder.position.set(off.x, Math.min(1.4, h * 0.55), off.z);
      else if (p.at === "head") p.holder.position.set(off.x, h, off.z);
      p.holder.scale.setScalar(swell);
      for (const [m, base] of p.mats) m.opacity = Math.min(1, base * fx.k * (1 + 0.5 * flare));
      if (p.mixer) p.mixer.update(dts);
    }
    return true;
  }
  makeModelEffect(parts) {
    const fx = { k: 0, parts: [] };
    for (const { def, gltf, tpl } of parts) {
      const obj = SkeletonUtils.clone(tpl), mats = [];
      const own = (m) => {   // this unit's own copy: the fade must not reach the other units' copies
        const c = m.clone();
        c.transparent = true;
        mats.push([c, m.opacity]);
        return c;
      };
      obj.traverse((o) => { if (o.isMesh) o.material = Array.isArray(o.material) ? o.material.map(own) : own(o.material); });
      obj.scale.setScalar(def.scale || 1);
      obj.rotation.y = ((def.yaw_deg || 0) * Math.PI) / 180;
      obj.position.fromArray(def.offset || [0, 0, 0]);
      const holder = new THREE.Group(), want = String(def.attach || "base");
      holder.add(obj);
      let at = ["base", "chest", "head"].includes(want) ? want : "chest";
      const bone = at === "chest" && want !== "chest" ? byName(this.model, want) : null;
      if (bone && !this.ph) { bone.add(holder); at = "bone"; }
      else {
        if (want !== at) console.warn(`assets3d: effects: no bone "${want}" in ${this.label}, using "chest"`);
        this.root.add(holder);
        holder.rotation.y = -this.yaw;   // +X: the way the unit faces, whatever the character model's own yaw_deg
      }
      holder.visible = false;
      let mixer = null;
      if (gltf.animations.length) {
        const names = gltf.animations.map((c) => c.name), w = def.clips && def.clips.loop;
        const pick = (n) => n && (names.find((x) => x === n) || names.find((x) => x.startsWith(n + " (")) || names.find((x) => x.startsWith(n)));
        if (w && !pick(w)) console.warn(`assets3d: effects: no clip "${w}" in ${def.model} (${names.join(", ")})`);
        const clip = gltf.animations.find((c) => c.name === (pick(w) || pick("Stand") || names[0]));
        mixer = new THREE.AnimationMixer(obj);
        mixer.clipAction(clip).setLoop(THREE.LoopRepeat, Infinity).play();
      }
      fx.parts.push({ holder, at, mats, mixer });
    }
    return fx;
  }
  /* the manifest's effects for any other aura (effects.<aura key or its start>, e.g. "evasion" for evasion_buff), shown
   * while it is up */
  updateModelEffects(s, dts) {
    for (const key in effectAssets) {
      if (BUILTIN_FX.has(key)) continue;
      this.modelEffect(key, this.deadFor < 0 && s.auras.some((x) => fxMatch(auraKey(x[0]), key)), dts);
    }
  }
  /* Polymorph's sheep: the manifest's optional "polymorph" model (sheepAsset), else the built-in one */
  ensureSheep() {
    if (this.sheep) return this.sheep;
    let sh = null;
    if (sheepAsset) {
      try {
        const { gltf, def } = sheepAsset, m = SkeletonUtils.clone(gltf.scene), root = new THREE.Group();
        m.scale.setScalar(def.scale || 1);
        m.rotation.y = ((def.yaw_deg ?? 90) * Math.PI) / 180;   // glTF models face +Z
        m.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.frustumCulled = false; } });
        root.add(m);
        root.updateMatrixWorld(true);
        sh = { root, model: m, top: clamp(new THREE.Box3().setFromObject(m).max.y, 0.4, 3), actions: {}, cur: null,
               clips: def.clips || {}, mixer: gltf.animations.length ? new THREE.AnimationMixer(m) : null };
        for (const c of gltf.animations) sh.actions[c.name] = sh.mixer.clipAction(c);
      } catch (e) { console.warn("assets3d: polymorph model failed, using the built-in sheep", e); sh = null; }
    }
    sh = sh || makeSheep();
    sh.phase = 0;
    sh.root.visible = false;
    scene.add(sh.root);
    return (this.sheep = sh);
  }
  /* polymorphed: the model hides and the sheep stands in, where the unit wanders, turned the way it moves; legs trot
   * while it moves (a model's run clip), a slow bob and a grazing nod while it stands (its idle clip) */
  updateSheep(s, sp, dts) {
    const on = !!s.poly && this.deadFor < 0;
    this.body.visible = !on;
    const top = on ? this.ensureSheep().top : this.height;
    this.headH = this.headH === null || dts <= 0 ? top : lerp(this.headH, top, ease(dts, 8));
    if (!this.sheep) return;
    const sh = this.sheep;
    sh.root.visible = on;
    if (!on) return;
    const moving = sp > 0.3;
    const want = moving ? Math.atan2(s.vy, s.vx) : this.sheepFace ?? s.f;
    this.sheepFace = this.sheepFace === null ? want : angLerp(this.sheepFace, want, ease(dts, 9));
    this.sheepPop = Math.min(1, this.sheepPop + dts * 5);   // pops in after the puff (Fighter.polyPuff)
    sh.root.position.copy(this.root.position);
    sh.root.rotation.y = this.sheepFace;
    sh.root.scale.setScalar(0.3 + 0.7 * Math.sin((this.sheepPop * Math.PI) / 2));
    sh.phase += dts * (moving ? clamp(sp, 0.8, 4) * 4.2 : 0);   // about 1.7 steps a second at a wander's 2.5 yd/s
    if (sh.legs) {   // the built-in sheep: diagonal pairs swing together
      const amp = moving ? 0.55 : 0;
      sh.legs.forEach((leg, n) => { leg.rotation.z = amp * Math.sin(sh.phase + (n % 2 ? Math.PI : 0)); });
      sh.body.position.y = moving ? Math.abs(Math.sin(sh.phase)) * 0.06 : Math.sin(tPlay * 2.2 + this.k) * 0.015;
      sh.head.rotation.z = moving ? Math.sin(sh.phase * 2) * 0.06 : -0.14 + Math.sin(tPlay * 0.9 + this.k * 1.7) * 0.14;
    } else if (sh.mixer) {   // a model: its idle and run clips (names from the manifest, else the usual ones)
      const pick = (...names) => names.flat().find((n) => n && sh.actions[n]);
      const name = moving ? pick(sh.clips.run, sh.clips.walk, "Run", "Walk", sh.clips.idle) : pick(sh.clips.idle, "Stand", "Idle");
      const a = name ? sh.actions[name] : null;
      if (a && a !== sh.cur) {
        a.reset().setLoop(THREE.LoopRepeat, Infinity).play();
        if (sh.cur) a.crossFadeFrom(sh.cur, 0.2, false);
        sh.cur = a;
      }
      if (sh.cur) sh.cur.setEffectiveTimeScale(moving ? clamp(sp / 2.5, 0.6, 1.6) : 1);
      sh.mixer.update(dts);
    }
  }
  polyPuff(on) {   // Polymorph starts or ends: a puff of pale smoke with a few violet sparkles
    const c = this.root.position.clone().add(v3(0, 0.8, 0));
    fxp.burst(c, hdr(0xf6ecff, 1.2), 40, 2.4, 0.5, 0.75, { dr: 2.8, up: 0.7 });
    fxp.burst(c, hdr(0xd68cff, 2.0), 22, 4.5, 0.15, 0.55, { dr: 2.2 });
    flashFx(c, hdr(0xe4bcff, 1.1), 1.2, 0.25);
    if (on) this.sheepPop = 0;
  }
  /* Retaliation's blades while the buff lasts: they grow in and out (at once when paused, e.g. after a seek), spin on
   * duel time, bob a little, and flare after a counterattack lands (retFlash) */
  updateBlades(on, dts) {
    if (!on && !this.blades) return;
    const B = this.blades || (this.blades = makeBlades());
    this.retK = dts > 0 ? clamp(this.retK + (on ? 1 : -1) * dts * 4, 0, 1) : on ? 1 : 0;
    B.g.visible = this.retK > 0.001;
    if (!B.g.visible) return;
    this.retFlash = Math.max(0, this.retFlash - dts * 3);
    const f = this.retFlash;
    B.spin += dts * TAU * (1.2 + 1.6 * f);
    const c = this.root.localToWorld(this.bodyOffset());   // around the body, wherever a swing carries it
    B.g.position.set(c.x, this.height * 0.45, c.z);
    B.g.rotation.y = B.spin;
    B.g.scale.setScalar(Math.sin((this.retK * Math.PI) / 2) * (1 + 0.2 * f));
    B.steel.emissiveIntensity = 0.25 + 1.6 * f;
    B.streak.opacity = 0.3 + 0.4 * f;
    B.items.forEach((h, n) => { h.position.y = Math.sin(tPlay * 3 + n * 2.1) * 0.07; });
  }
  retaliate(landed) {   // a Retaliation counterattack: the warrior swings back; one that lands flashes the blades
    this.attack();
    if (!landed) return;
    this.retFlash = 1;
    const c = this.root.position.clone().setY(this.height * 0.45);
    ringFx(c, hdr(0xd6e6ff, 1.6), 2.0, 0.25, c.y);
    fxp.burst(c, hdr(0xe8f0ff, 1.8), 16, 5, 0.12, 0.3, { up: 0.2, dr: 3 });
  }

  update(s, dts) {
    this.root.position.set(s.x, 0, -s.y);
    this.face = this.face === null ? s.f : angLerp(this.face, s.f, ease(dts, 16));
    const st = s.st, sp = Math.hypot(s.vx, s.vy), ice = s.iceMs >= 0;
    const stunned = has(st, "STUNNED") && !has(st, "INVULN");   // Ice Block stuns its own mage: no stun to show
    const stealthed = E.US_STEALTHED !== undefined && has(st, "STEALTHED");
    let slot = "idle", lean = 0;
    // killed in the arena: the death clip once, then lying down to the end (a model without one kneels)
    if (this.deadFor >= 0) slot = this.mixer && !this.clipFor("death") ? "defeat" : "death";
    else if (this.lost) slot = "defeat";
    else if (ice) slot = "frozen";   // Ice Block: held still in a neutral pose inside the ice
    else if (stunned) slot = "stun";
    else if (has(st, "CHARGING")) slot = "charge";
    else if (s.blade && this.mixer && (this.clipFor("spin") || this.motionClip("spin"))) slot = "spin";   // Bladestorm: spins, moving or not
    else if (castShown(s)) slot = "cast";   // (not under loss of control, nor a pet's cast)
    else if (sp > 0.5) {
      const rel = wrap(Math.atan2(s.vy, s.vx) - s.f), ar = Math.abs(rel);   // movement relative to facing (+ = left)
      if (ar <= Math.PI * 0.3) { slot = "run"; lean = rel; }
      else if (ar >= Math.PI * 0.7) { slot = "back"; lean = wrap(rel - Math.PI); }
      else if (this.clipFor(rel > 0 ? "strafe_left" : "strafe_right") !== this.clipFor("run")) slot = rel > 0 ? "strafe_left" : "strafe_right";
      else { slot = "run"; lean = rel; }   // no strafe clip (WoW models): turn the body toward the movement
    }
    if (slot === "idle" && tPlay < (H.config.countdown_ms || 0) / 1000) slot = "stand";   // relaxed before the duel starts
    // stealthed: the manifest's optional stealth clips (WoW: StealthStand, StealthWalk, StealthRun; StealthRun at
    // about run speed, e.g. Vanish's stealth); without them the normal clips play (the model is see-through either way)
    if (stealthed && (slot === "idle" || slot === "stand") && this.hasSlot("stealth_idle")) slot = "stealth_idle";
    else if (stealthed && slot === "run")
      slot = (sp >= 6.3 ? ["stealth_run", "stealth_walk"] : ["stealth_walk", "stealth_run"]).find((n) => this.hasSlot(n)) || slot;
    // locomotion changes must hold briefly (the policy re-decides every 100 ms)
    if (LOCO.has(slot) && LOCO.has(this.base) && slot !== this.base) {
      if (this.pend !== slot) { this.pend = slot; this.pendT = 0; }
      this.pendT += dts;
      if (this.pendT < 0.12) { slot = this.base; lean = this.lean; }
    } else this.pend = null;
    this.lean = angLerp(this.lean, clamp(lean, -Math.PI / 2, Math.PI / 2), ease(dts, 10));
    this.root.rotation.y = this.face + this.yaw;
    this.body.rotation.y = this.lean;
    this.hitCd -= dts;
    for (const [t, v] of this.scrolling) { t.offset.x = (t.offset.x + v[0] * dts) % 1; t.offset.y = (t.offset.y + v[1] * dts) % 1; }
    if (this.mixer) {
      this.setBase(slot);
      if (this.queued && tPlay >= this.castUntil) { const w = this.queued; this.queued = null; this.startOneShot(w, slot, sp); }
      if (this.want) { const w = this.want; this.want = null; this.startOneShot(w, slot, sp); }   // this tick's cast or swing
      this.handOver(slot, sp);
      this.updateOverlay(dts);
      if (this.cur && !this.oneShot) {
        if (slot === "run" || slot === "charge" || slot.startsWith("strafe") || slot === "stealth_run") this.cur.setEffectiveTimeScale(clamp(sp / 7.0, 0.6, 1.7));
        else if (slot === "back" || slot === "stealth_walk") this.cur.setEffectiveTimeScale(clamp(sp / 4.5, 0.6, 1.4));
        else if (slot === "stun" && this.stunHold !== null && this.cur.time >= this.cur.getClip().duration * this.stunHold) this.cur.paused = true;
        else if (slot === "frozen") this.cur.paused = true;   // the idle clip's first pose, once the cross-fade is done
      }
      this.mixer.update(dts);
      if (this.trk) this.trackSpell();
    } else if (this.ph) this.animatePlaceholder(slot, sp, dts);
    // persistent state effects
    this.setStealth(stealthed);
    this.updateSheep(s, sp, dts);
    this.updateBlades(s.retal && this.deadFor < 0, dts);
    this.updateShields(s, dts);
    this.updateIceBlock(s, dts);
    this.updateModelEffects(s, dts);
    this.ice.visible = has(st, "FROZEN");
    this.stars.visible = stunned && !s.fear;   // a cower (fear-type stun) gets dark wisps instead
    if (this.stars.visible) { this.stars.position.y = this.height + 0.2; this.stars.rotation.y = tPlay * 5; }
    const casting = castShown(s);
    this.glowT = Math.max(0, this.glowT - dts);
    this.glow.intensity = casting ? 5 + 2 * Math.sin(tPlay * 20) : ice ? 3.5 : this.glowT * 20;   // ice: lit cold from within
    // the glow's colour: the cast's school (holy gold, nature green, shadow violet; frost blue otherwise), after a cast its
    // spell's, inside an Ice Block blue
    const tint = casting ? castTint(s.cast) : this.glowTint || [0x7fd0ff, 0x8fd8ff];
    this.glow.color.setHex(ice && !casting ? 0x7fd0ff : tint[0]);
    const hp = casting || this.glowT > 0 ? this.handPos() : null;
    if (hp) this.glow.position.copy(hp);
    else if (ice) this.glow.position.copy(this.chest());
    // a cast at a friend (a heal, a shield, a buff): light streams from the hand to the friend while it lasts
    const mate = casting && friendlyCast(s.cast, this.k, s.ctgt) ? fighters[s.ctgt] : null;
    if (dts > 0 && mate && mate.deadFor < 0) {
      for (let n = 0; n < 2; n++) {
        if (Math.random() >= dts * 22) continue;
        const from = hp.clone().add(v3(rand(-0.12, 0.12), rand(-0.12, 0.12), rand(-0.12, 0.12))), lf = rand(0.45, 0.6);
        fxp.emit(from, mate.chest().sub(from).multiplyScalar(1 / lf), hdr(healSpell(s.cast) ? 0x9dffb4 : tint[1], 1.7), 0.17, lf, { a: 0.85 });
      }
    }
    if (dts > 0 && s.hot && this.deadFor < 0 && Math.random() < dts * 7) {   // a heal over time: motes rising around the body
      const a = rand(0, TAU), r = rand(0.35, 0.7), school = KA && KA.auraSchool ? KA.auraSchool(s.hot[0]) : "";
      fxp.emit(this.root.position.clone().add(v3(Math.cos(a) * r, rand(0.1, 1.2), Math.sin(a) * r)), v3(0, rand(0.5, 1.0), 0),
        hdr(school === "holy" ? 0xfff0a0 : 0x7dff9a, 1.5), 0.14, 1.0, { a: 0.8 });
    }
    if (dts > 0) {
      if (ice && Math.random() < dts * 8)   // frost glinting on the ice
        fxp.emit(this.root.position.clone().add(v3(rand(-0.8, 0.8), rand(0.2, this.height + 0.3), rand(-0.8, 0.8))), v3(0, rand(0.05, 0.25), 0),
          hdr(0xe8f8ff, 1.6), 0.14, 0.9, { a: 0.9 });
      if (stunned && s.fear && Math.random() < dts * 18)   // cowering in fear
        fxp.emit(this.headTop().add(v3(rand(-0.35, 0.35), rand(-0.5, 0), rand(-0.35, 0.35))), v3(rand(-0.2, 0.2), rand(0.3, 0.7), rand(-0.2, 0.2)),
          hdr(0x7a3cff, 1.1), 0.3, 0.9, { a: 0.55, dr: 1 });
      if (casting && Math.random() < dts * 45)
        fxp.emit(hp.clone().add(v3(rand(-0.15, 0.15), rand(-0.1, 0.1), rand(-0.15, 0.15))), v3(rand(-0.3, 0.3), rand(0.3, 0.9), rand(-0.3, 0.3)),
          hdr(tint[1], 2), 0.22, 0.5, { dr: 1 });
      if (has(st, "CHARGING") && Math.random() < dts * 70)
        fxp.emit(this.root.position.clone().add(v3(rand(-0.4, 0.4), 0.15, rand(-0.4, 0.4))), v3(rand(-1.2, 1.2), rand(0.4, 1.2), rand(-1.2, 1.2)),
          new THREE.Color(0x6a5238), 1.1, 0.8, { dr: 1.6, a: 0.5 });
      if (s.chilled && Math.random() < dts * 10)
        fxp.emit(this.root.position.clone().add(v3(rand(-0.5, 0.5), rand(0.1, 1.6), rand(-0.5, 0.5))), v3(0, rand(-0.2, 0.2), 0),
          hdr(0x5aa8ff, 1.5), 0.3, 1.0, { a: 0.7 });
      if (s.armor && Math.random() < dts * 4)
        fxp.emit(this.root.position.clone().add(v3(rand(-0.6, 0.6), rand(0.2, 1.8), rand(-0.6, 0.6))), v3(0, 0.15, 0),
          hdr(0xc8ecff, 1.2), 0.12, 1.2, { a: 0.8 });
    }
  }
  animatePlaceholder(slot, sp, dts) {
    const p = this.ph;
    p.swing = Math.max(0, p.swing - dts * 3.5); p.cast = Math.max(0, p.cast - dts * 2.5); p.hit = Math.max(0, p.hit - dts * 4);
    p.kneel = slot === "defeat" ? Math.min(1, p.kneel + dts * 2) : 0;
    const fall = slot === "death" ? Math.pow(clamp(this.deadFor / 0.7, 0, 1), 2) : 0;   // topples over backwards
    const bob = sp > 0.5 && !fall ? Math.abs(Math.sin(tPlay * 11)) * 0.08 : 0;
    p.g.position.y = bob - p.kneel * 0.55 + fall * 0.36;   // lying on its back, not half under the floor
    // the weapon arm flung back over the head, so the weapon lies flat instead of pointing at the sky
    p.arm.rotation.x = slot === "cast" ? -1.4 + Math.sin(tPlay * 9) * 0.1 : fall ? -fall * 1.3 : -p.swing * 2.4 - p.cast * 1.3;
    p.g.rotation.x = (slot === "stun" ? 0.22 + Math.sin(tPlay * 6) * 0.06 : 0) - p.hit * 0.2 + p.kneel * 0.35 - fall * (Math.PI / 2);
  }
  handPos() { return this.hand ? this.hand.getWorldPosition(v3()) : this.root.localToWorld(v3(0.45, 1.5, 0.35)); }
  chest() { return this.root.position.clone().add(v3(0, Math.min(1.4, this.height * 0.55), 0)); }
  headTop() { return this.root.position.clone().add(v3(0, (this.headH ?? this.height) + 0.3, 0)); }
}
let fighters = [];

/* ------------------------------------------------------------------ pets
 * The simulation's pets have no body: the Water Elemental (aura water_elemental: Waterbolt every 2.5 s, Freeze on
 * command) and Mirror Image (mirror_image_aura: its three images' Frostbolts every 3 s, one projectile in the replay)
 * are auras on the mage that cast at the mage's target, so their projectiles and events name the mage as the source.
 * Here they get bodies near their owner: their bolts leave the pet's hands, the pet plays the cast and its spell's
 * name floats over it, and the owner shows nothing (a stunned, sheeped or Ice Blocked mage keeps still). Which spells
 * are a pet's comes from the ruleset data (petAuraOf). A pet's timeline is read from the replay ahead, so a seek shows
 * the same as playing up to it: its aura's spans (it rises in when summoned and sinks away when the aura ends) and its
 * shots (it winds up before a bolt leaves and throws it; an instant's frost flies to the target, landing with it).
 *   water_elemental  a translucent humanoid of flowing water on a swirling base, about 2.6 yd tall, a little behind
 *                    the mage and 2.4 yd to its right (as seen toward the mage's target), following it smoothly and
 *                    facing the target; or the manifest's "pets" model
 *   mirror_image     three see-through, slightly blue copies of the mage's own model around it, playing its clips
 *   (another pet)    a small glowing wisp beside its owner */
const PET_BODIES = [["water_elemental", "elemental"], ["mirror_image", "images"]];   // pet aura (key or its start) -> body
/* where its bodies stand: [yards forward, yards to the right], forward being toward the owner's target (eased; its
 * facing without one): a little behind it and well to the side, so their bolts fly past the owner, not out of it */
const PET_FORM = { elemental: [[-1.2, 2.4]], images: [[0.6, -1.8], [-1.2, -2.0], [0.9, 1.7]], wisp: [[-1.0, 1.3]] };
const PET_CLEAR = { elemental: 1.5, images: 1.1, wisp: 1.0 };   // yards a body keeps from every fighter
const PET_WIND = 0.8, PET_WIND_INSTANT = 0.35;   // s: the wind-up before a bolt leaves, before an instant
const PET_REL = 0.5;       // s: the throw after the release
const PET_FLIGHT = 0.3;    // s: an instant's frost flies from the pet to its target this long, landing with the spell
const PET_IN = 0.7, PET_OUT = 0.6;   // s: rising in after the summon, sinking away after the aura ends
let pets = [];             // a PetSlot per unit and pet aura in the replay (buildPets)
let petAssets = {};        // the manifest's optional "pets": key -> {def, gltf, tpl}, a model instead of a built-in body
const petSlotOf = (k, a) => pets.find((p) => p.k === k && p.aura === a) || null;
const smooth01 = (x) => { const t = clamp(x, 0, 1); return t * t * (3 - 2 * t); };
/* whom unit k (its pets) faces at frame i: the other duellist; in the arena its victim (ABI 9: the last enemy it
 * targeted, which its auto attack and pets keep on while it has a friend selected), else its target if that is an
 * enemy, else the nearest living enemy */
function targetOf(k, i) {
  if (!ARENA) return NU === 2 ? 1 - k : -1;
  const u = FR[i].u, foe = (t) => relation(k, t) === "enemy" && !has(u[t][U.ST], "DEAD");
  const vic = u[k].length > 22 ? u[k][22] : -1, t = u[k][21];
  if (foe(vic)) return vic;
  if (foe(t)) return t;
  let best = -1, bd = Infinity;
  for (let j = 0; j < NU; j++) {
    if (teamOf(j) === teamOf(k) || has(u[j][U.ST], "DEAD")) continue;
    const d = Math.hypot(u[j][U.X] - u[k][U.X], u[j][U.Y] - u[k][U.Y]);
    if (d < bd) { bd = d; best = j; }
  }
  return best;
}

/* the Water Elemental's water: the surface wobbles slowly (vertex); deep blue water lit from above, bright caustic veins
 * flowing up the body (spiralling down the base, foaming where it meets the floor), a fresnel rim that the bloom turns
 * into a soft glow, and a glow while it gathers a bolt (fragment). Drawn see-through, its nearest surface only: a
 * depth pass of every piece first (renderOrder 4, then 5). */
const WATER_VERT = `uniform float uTime; uniform float uWobble;
  varying vec3 vN; varying vec3 vW; varying vec3 vO;
  float wh(vec3 p) { p = fract(p * 0.1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
  float wn(vec3 p) {
    vec3 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(wh(i), wh(i + vec3(1.0, 0.0, 0.0)), f.x), mix(wh(i + vec3(0.0, 1.0, 0.0)), wh(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
               mix(mix(wh(i + vec3(0.0, 0.0, 1.0)), wh(i + vec3(1.0, 0.0, 1.0)), f.x), mix(wh(i + vec3(0.0, 1.0, 1.0)), wh(i + 1.0), f.x), f.y), f.z);
  }
  void main() {
    vec3 w0 = (modelMatrix * vec4(position, 1.0)).xyz;
    vec3 p = position + normal * (wn(w0 * 2.4 + vec3(0.0, -uTime * 1.6, uTime * 0.6)) - 0.5) * uWobble;
    vec4 w = modelMatrix * vec4(p, 1.0);
    vW = w.xyz; vO = position; vN = normalize(mat3(modelMatrix) * normal);
    gl_Position = projectionMatrix * viewMatrix * w;
  }`;
const WATER_FRAG = `uniform float uTime; uniform float uAlpha; uniform float uGlow; uniform float uSwirl;
  varying vec3 vN; varying vec3 vW; varying vec3 vO;
  ${GLSL_NOISE}
  void main() {
    vec3 N = normalize(vN), V = normalize(cameraPosition - vW), L = normalize(vec3(-0.5, 0.78, 0.4));
    float ndv = clamp(dot(N, V), 0.0, 1.0), rim = pow(1.0 - ndv, 2.2);
    vec3 q = vW * vec3(1.8, 1.25, 1.8) + vec3(0.0, uTime * 0.8, 0.0);   // flowing up the body
    if (uSwirl > 0.5) {   // the base: spiralling down into the floor
      float a = atan(vO.z, vO.x) + uTime * 2.4 - vO.y * 4.0;
      q = vec3(cos(a) * 1.8, vO.y * 3.9 - uTime * 1.8, sin(a) * 1.8);
    }
    float n1 = fbm3(q), n2 = fbm3(q * 2.2 + vec3(n1 * 2.0, -uTime * 0.45, n1 * 1.3));
    float veins = 1.0 - smoothstep(0.0, 0.08, abs(n2 - 0.5));
    float diff = 0.62 + 0.38 * max(dot(N, L), 0.0), spec = pow(max(dot(reflect(-L, N), V), 0.0), 30.0);
    vec3 col = mix(vec3(0.02, 0.12, 0.34), vec3(0.12, 0.45, 0.88), smoothstep(0.25, 0.8, n1)) * diff
      + vec3(0.3, 0.72, 1.0) * rim * 1.6 + vec3(0.8, 0.95, 1.0) * (veins * 0.5 + spec * 1.4) + vec3(0.45, 0.8, 1.0) * uGlow;
    float a = 0.4 + 0.42 * rim + 0.22 * veins + 0.35 * spec;
    if (uSwirl > 0.5) {   // foam where it meets the floor
      float foam = smoothstep(0.3, 0.0, vO.y) * smoothstep(0.35, 0.75, n2);
      col += vec3(0.5, 0.72, 0.95) * foam * 0.6; a = mix(a, 0.75, foam * 0.4);
    }
    gl_FragColor = vec4(col, clamp(a, 0.0, 1.0) * uAlpha);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }`;
const foamTex = canvasTex(256, 256, (g, w, h) => {   // foam and ripples on the floor around the Water Elemental
  const r = rng(53), cx = w / 2, cy = h / 2;
  for (let k = 0; k < 5; k++) {
    g.strokeStyle = `rgba(210,240,255,${0.32 - k * 0.05})`; g.lineWidth = 3.5 - k * 0.5;
    g.beginPath(); g.arc(cx, cy, w * (0.2 + k * 0.06) + r() * 4, 0, TAU); g.stroke();
  }
  for (let k = 0; k < 160; k++) {
    const a = r() * TAU, d = w * (0.14 + Math.pow(r(), 1.5) * 0.32);
    g.fillStyle = `rgba(235,248,255,${0.12 + r() * 0.45})`;
    g.beginPath(); g.ellipse(cx + Math.cos(a) * d, cy + Math.sin(a) * d, 1 + r() * 4, 1 + r() * 2, a, 0, TAU); g.fill();
  }
}, 1, 1, false);
const ELEMENTAL_GEO = {};
const FIST_AT = new THREE.Vector3(0, -0.64, 0);   // a fist's centre in its elbow's space
/* shared by every Water Elemental, one geometry per moving part (few draws): yards, facing +X, its base on the floor */
function elementalGeometry() {
  if (ELEMENTAL_GEO.torso) return ELEMENTAL_GEO;
  const lathe = (pts) => new THREE.LatheGeometry(pts.map(([r, y]) => new THREE.Vector2(r, y)), 32);
  const crest = new THREE.ConeGeometry(0.13, 0.62, 14, 3).translate(0, 0.31, 0)   // a wave swept back off the head, flattened
    .applyMatrix4(new THREE.Matrix4().compose(v3(-0.14, 0.1, 0), new THREE.Quaternion().setFromAxisAngle(v3(0, 0, 1), 1.25), v3(1, 1, 0.55)));
  const eye = (z) => new THREE.SphereGeometry(0.042, 10, 8).translate(0.22, 0.035, z);
  return Object.assign(ELEMENTAL_GEO, {
    base: lathe([[0.82, 0.0], [0.62, 0.04], [0.44, 0.12], [0.31, 0.3], [0.26, 0.52], [0.29, 0.75], [0.36, 0.95], [0.4, 1.1], [0.2, 1.2]]),
    torso: lathe([[0.33, 0.9], [0.44, 1.12], [0.55, 1.42], [0.62, 1.72], [0.61, 1.98], [0.5, 2.16], [0.3, 2.28], [0.0, 2.33]]),
    head: mergeGeometries([new THREE.SphereGeometry(0.25, 24, 16), crest]),
    eyes: mergeGeometries([eye(-0.09), eye(0.09)]),
    shoulder: mergeGeometries([new THREE.SphereGeometry(0.28, 20, 14), new THREE.CapsuleGeometry(0.145, 0.36, 4, 14).translate(0, -0.3, 0)]),
    forearm: mergeGeometries([new THREE.CylinderGeometry(0.15, 0.22, 0.52, 16, 2).translate(0, -0.28, 0).toNonIndexed(),
                              new THREE.IcosahedronGeometry(0.27, 3).translate(FIST_AT.x, FIST_AT.y, FIST_AT.z)]),   // with its fist
  });
}
const WATER_ORB = hdr(0x7fd8ff, 2.2), FROST_ORB = hdr(0xeaf8ff, 2.6);
/* The built-in Water Elemental: a hunched torso of water on a swirling column that spreads into a splash on the floor,
 * a small head with glowing eyes and a crest swept back, long arms with big fists; a soft shadow and a ring of foam on
 * the floor, spray, drips and mist. It rises out of the floor when summoned and sinks back into it. Winding up, its
 * fists come together before its chest round a growing ball of water (white frost before Freeze); the throw thrusts
 * them at the target and the bolt leaves from between them (hand). */
class ElementalBody {
  constructor(k) {
    const G = elementalGeometry();
    this.seed = k * 1.7 + 0.3; this.height = 2.6;
    this.pos = v3(); this.yaw = null; this.speed = 0; this.placed = false;
    this.root = new THREE.Group(); this.root.visible = false; scene.add(this.root);
    const u = this.u = { uTime: { value: 0 }, uAlpha: { value: 1 }, uGlow: { value: 0 }, uWobble: { value: 0.035 } };
    const water = (swirl) => new THREE.ShaderMaterial({ uniforms: { ...u, uSwirl: { value: swirl } }, vertexShader: WATER_VERT,
      fragmentShader: WATER_FRAG, transparent: true, depthWrite: false });
    const body = water(0), base = water(1);
    const depth = new THREE.ShaderMaterial({ uniforms: u, vertexShader: WATER_VERT, fragmentShader: "void main() { gl_FragColor = vec4(0.0); }",
      transparent: true, colorWrite: false, depthWrite: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    this.twins = [];
    const part = (geo, mat, parent, x = 0, y = 0, z = 0) => {   // a piece of water and its depth twin (drawn first)
      const m = new THREE.Mesh(geo, mat), d = new THREE.Mesh(geo, depth);
      m.position.set(x, y, z); m.renderOrder = 5; d.renderOrder = 4; m.frustumCulled = d.frustumCulled = false;
      m.add(d); this.twins.push(d); parent.add(m);
      return m;
    };
    this.rise = new THREE.Group(); this.root.add(this.rise);
    part(G.base, base, this.rise);
    this.upper = new THREE.Group(); this.rise.add(this.upper);
    part(G.torso, body, this.upper).scale.set(0.82, 1, 1.12);
    this.head = part(G.head, body, this.upper, 0.2, 2.38, 0);   // (with its crest)
    this.head.scale.set(1, 0.9, 0.95);
    this.eyeMat = new THREE.MeshBasicMaterial({ color: hdr(0xe2f8ff, 3.2), transparent: true, depthWrite: false, fog: false });
    const eyes = new THREE.Mesh(G.eyes, this.eyeMat);
    eyes.renderOrder = 6; eyes.frustumCulled = false; this.head.add(eyes);
    this.arms = [1, -1].map((sg) => {   // right (+Z) and left, hanging from the shoulders
      const sh = new THREE.Group(); sh.position.set(0, 1.95, sg * 0.64); this.upper.add(sh);
      part(G.shoulder, body, sh);   // shoulder and upper arm
      const el = new THREE.Group(); el.position.set(0, -0.62, 0); sh.add(el);
      part(G.forearm, body, el);    // forearm and fist
      return { sg, sh, el };
    });
    // on the floor: a soft contact shadow and a turning ring of foam
    this.shadow = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 2.6), new THREE.MeshBasicMaterial({ color: 0x06121f, map: glowTex,
      transparent: true, opacity: 0.4, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }));
    this.foam = new THREE.Mesh(new THREE.PlaneGeometry(2.3, 2.3), new THREE.MeshBasicMaterial({ map: foamTex, color: hdr(0x8fcaff, 0.6),
      transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 }));
    for (const [m, y] of [[this.shadow, 0.03], [this.foam, 0.045]]) { m.rotation.x = -Math.PI / 2; m.position.y = y; m.renderOrder = 2; this.root.add(m); }
    this.orbMat = addMat(WATER_ORB.clone(), 0.9);   // the water it gathers between its fists
    this.orb = new THREE.Mesh(GEO.sphere, this.orbMat); this.orb.renderOrder = 12; this.orb.visible = false; scene.add(this.orb);
  }
  show(on) { this.root.visible = on; if (!on) this.orb.visible = false; }
  update(T, dts, fade, ph) {
    const u = this.u, e = 1 - Math.pow(1 - fade, 3);
    this.root.position.copy(this.pos); this.root.rotation.y = this.yaw;
    this.rise.position.y = -(1 - e) * 2.3;   // rises out of the floor (and sinks back into it)
    this.rise.scale.setScalar(0.7 + 0.3 * e);
    u.uTime.value = T + this.seed * 10; u.uAlpha.value = clamp(fade * 1.2, 0, 1); u.uGlow.value = 0.22 * ph.w + 0.4 * ph.r;
    for (const d of this.twins) d.visible = fade > 0.5;   // a fading body hides nothing behind it
    this.eyeMat.opacity = fade;
    // idle sway; winding up, the fists come together before the chest; the throw thrusts them at the target
    this.upper.position.y = Math.sin(T * 2.2 + this.seed) * 0.05;
    this.upper.rotation.z = -(0.05 + 0.04 * ph.w + 0.16 * ph.r);
    this.upper.rotation.x = Math.sin(T * 1.3 + this.seed) * 0.03;
    this.head.rotation.z = 0.06 * Math.sin(T * 1.1 + this.seed) - 0.12 * ph.r;
    for (const a of this.arms) {   // [swing forward, inward, elbow bend]: idle, wound up, thrown
      const idle = [0.2 + 0.07 * Math.sin(T * 1.6 + a.sg), -0.18, 0.42 + 0.06 * Math.sin(T * 2.1 + a.sg * 0.7)];
      const p = idle.map((v, n) => lerp(lerp(v, [1.0, 0.62, 1.2][n], ph.w), [1.5, 0.3, 0.1][n], ph.r));
      a.sh.rotation.set(a.sg * p[1], 0, p[0]);
      a.el.rotation.z = p[2];
    }
    this.root.updateMatrixWorld(true);
    this.shadow.material.opacity = 0.4 * fade;
    this.foam.material.opacity = fade;
    this.foam.rotation.z = T * 0.5;
    this.foam.scale.setScalar(1 + 0.05 * Math.sin(T * 3.1 + this.seed));
    const g = ph.w * (1 - ph.r);   // the ball of water (frost) between its fists, gone with the throw
    this.orb.visible = g > 0.03;
    if (this.orb.visible) {
      this.orb.position.copy(this.hand());
      this.orb.scale.setScalar((0.08 + 0.17 * g) * (1 + 0.08 * Math.sin(T * 17)));
      this.orbMat.color.copy(ph.instant ? FROST_ORB : WATER_ORB);
      this.orbMat.opacity = 0.85 * g;
    }
    if (dts <= 0) return;
    const o = this.root.position;
    if (Math.random() < dts * 26 * fade) {   // spray off the swirling base
      const a = rand(0, TAU), r = rand(0.45, 0.8);
      fxp.emit(v3(o.x + Math.cos(a) * r, rand(0.05, 0.3), o.z + Math.sin(a) * r), v3(Math.cos(a) * rand(0.4, 1.2), rand(0.8, 2), Math.sin(a) * rand(0.4, 1.2)),
        hdr(0xa8dcff, 1.3), rand(0.07, 0.13), rand(0.45, 0.75), { g: 7, a: 0.8 });
    }
    if (Math.random() < dts * 3 * fade)   // mist over the floor
      fxp.emit(v3(o.x + rand(-0.6, 0.6), rand(0.1, 0.4), o.z + rand(-0.6, 0.6)), v3(rand(-0.3, 0.3), rand(0, 0.15), rand(-0.3, 0.3)),
        hdr(0xcfe9ff, 0.5), rand(0.7, 1.1), rand(1.2, 1.8), { a: 0.18, dr: 0.8 });
    for (const a of this.arms) if (Math.random() < dts * 5 * fade) {   // drips off the fists
      fxp.emit(a.el.localToWorld(FIST_AT.clone()).add(v3(rand(-0.15, 0.15), -0.2, rand(-0.15, 0.15))), v3(0, rand(-0.6, -0.2), 0),
        hdr(0x9fd8ff, 1.4), 0.08, 0.6, { g: 9 });
    }
    if (g > 0.05 && Math.random() < dts * 45 * g) {   // drawn in toward the gathering water
      const d = v3(rand(-1, 1), rand(-1, 1), rand(-1, 1)).normalize().multiplyScalar(rand(0.4, 0.7));
      fxp.emit(this.hand().add(d), d.clone().multiplyScalar(-2.6), ph.instant ? hdr(0xeaf8ff, 1.8) : hdr(0x8fd8ff, 1.8), 0.1, 0.3, { a: 0.9 });
    }
  }
  hand() {   // between the fists, a little ahead: where its bolts leave
    const a = this.arms[0].el.localToWorld(FIST_AT.clone()), b = this.arms[1].el.localToWorld(FIST_AT.clone()), y = this.yaw ?? 0;
    return a.add(b).multiplyScalar(0.5).add(v3(Math.cos(y) * 0.22, 0, -Math.sin(y) * 0.22));
  }
  top() { return this.root.position.clone().setY(this.rise.position.y + this.height * this.rise.scale.y); }
}

/* SkeletonUtils.clone gives every skinned mesh of a model its own copy of the skeleton, so each recomputes and uploads
 * the same bone matrices every frame (a WoW character: 16 of them). Meshes bound to the same bones, in the same order
 * and with the same inverses, share one (before any depth copies, which bind to their mesh's skeleton). */
function shareSkeletons(model) {
  const shared = [];
  model.traverse((o) => {
    if (!o.isSkinnedMesh || o.userData.depthOnly) return;
    const sk = o.skeleton, same = shared.find((s) => s.bones.length === sk.bones.length && s.bones.every((b, i) => b === sk.bones[i])
      && s.boneInverses.every((m, i) => m.equals(sk.boneInverses[i])));
    if (same) o.bind(same, o.bindMatrix); else shared.push(sk);
  });
}
/* a copy's meshes that look alike merged into one, for far fewer draws: a WoW character's 16 skinned body pieces, mostly
 * on the same texture, and its gear's pieces on the same bone. Alike: one parent and, when skinned, one skeleton, bind
 * and placement (rigid pieces get their placement baked in); the same material settings and textures; geometries
 * that merge (the same attributes) */
const mergeKey = (o) => {
  const m = o.material, g = o.geometry, id = (t) => (t ? t.uuid : "");
  return [o.parent.uuid, o.isSkinnedMesh ? `${o.skeleton.uuid}|${o.matrix.elements.join()}|${o.bindMatrix.elements.join()}` : "rigid",
          m.type, m.name, id(m.map), id(m.emissiveMap), id(m.normalMap), id(m.alphaMap), m.color ? m.color.getHex() : "",
          m.emissive ? m.emissive.getHex() : "", m.emissiveIntensity, m.blending, m.alphaTest, m.transparent, m.opacity, m.side,
          m.depthWrite, m.vertexColors, !!g.index, Object.keys(g.attributes).sort().join(), Object.keys(g.morphAttributes).length].join("|");
};
function mergeAlike(model) {
  const groups = new Map();
  model.traverse((o) => {
    if (!o.isMesh || o.userData.depthOnly || Array.isArray(o.material) || !o.visible || o.children.length) return;
    const key = mergeKey(o);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(o);
  });
  for (const list of groups.values()) {
    const a = list[0], skinned = !!a.isSkinnedMesh;
    const geo = list.length > 1 ? mergeGeometries(list.map((o) => (skinned ? o.geometry : (o.updateMatrix(), o.geometry.clone().applyMatrix4(o.matrix))))) : null;
    if (!geo) continue;   // (a lone piece, or geometries that do not merge)
    const mesh = skinned ? new THREE.SkinnedMesh(geo, a.material) : new THREE.Mesh(geo, a.material);
    mesh.name = a.name; mesh.frustumCulled = false;
    if (skinned) { mesh.position.copy(a.position); mesh.quaternion.copy(a.quaternion); mesh.scale.copy(a.scale); mesh.bind(a.skeleton, a.bindMatrix); }
    a.parent.add(mesh);
    for (const o of list) o.parent.remove(o);
  }
}
/* Mirror Image's copies share one rig: a copy of the owner's model at the origin, never drawn, whose skeleton plays the
 * owner's clips once a frame (idle or run, the ready loop while they wind up, the cast from the release); each image
 * draws its meshes from that skeleton where it stands (detached binding: the skeleton's pose, the image's placement).
 * Three images thus cost about one skeleton (a WoW character's has 225 bones); they move as one, and cast together as
 * they do in the game. */
class MirrorRig {
  constructor(owner, sp) {
    const m = SkeletonUtils.clone(owner.model), drop = [];
    m.traverse((o) => { if (o.userData.depthOnly) drop.push(o); });   // the owner's stealth copies, if it made any
    for (const o of drop) o.parent.remove(o);
    shareSkeletons(m);
    mergeAlike(m);
    m.position.set(0, 0, 0); m.quaternion.identity();   // (its scale stays: the bones carry it)
    this.skinned = []; this.items = [];   // the meshes the images copy: skinned ones, and gear hanging on bones
    m.traverse((o) => { if (o.isMesh && o.visible) (o.isSkinnedMesh ? this.skinned : this.items).push(o); });
    m.visible = false; m.matrixWorldAutoUpdate = false;   // never drawn; its matrices are brought up to date in update
    scene.add(m);
    this.model = m; this.hand = owner.hand ? byName(m, owner.hand.name) : null;
    this.mixer = new THREE.AnimationMixer(m);
    const act = (name) => {
      if (!name || !owner.actions[name]) return null;
      const a = this.mixer.clipAction(owner.actions[name].getClip());
      a.setLoop(THREE.LoopRepeat, Infinity); a.play(); a.setEffectiveWeight(0);
      return a;
    };
    const idle = owner.clipFor("idle"), other = (name) => (name && name !== idle ? name : null);
    this.acts = { idle: act(idle), run: act(other(owner.clipFor("run"))), ready: act(other(owner.hasSlot("cast") ? owner.clipFor("cast") : null)),
                  cast: act(other(owner.spellClip(spellKey(sp), sp))) };
  }
  update(T, ph, run) { poseClips(this.acts, T, ph, run); this.mixer.update(0); this.model.updateMatrixWorld(true); }
}
/* Mirror Image: a copy of the owner (from its rig), see-through and slightly blue with a cold rim; without a model, a
 * copy of its stand-in figure */
const MIRROR_TINT = new THREE.Color(0.7, 0.85, 1.15), MIRROR_GLOW = new THREE.Color(0.45, 0.66, 1.0);
const mirrorRim = (sh) => {
  sh.fragmentShader = sh.fragmentShader.replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
    totalEmissiveRadiance += vec3(0.32, 0.58, 1.0) * pow(1.0 - abs(dot(normal, normalize(vViewPosition))), 2.4) * 1.3;`);
};
class ImageBody {
  constructor(owner, n, rig) {
    this.n = n; this.height = owner.height; this.yawOff = owner.yaw; this.rig = rig;
    this.pos = v3(); this.yaw = null; this.speed = 0; this.placed = false;
    this.root = new THREE.Group(); this.root.visible = false; scene.add(this.root);
    this.mats = []; this.depth = []; this.items = []; this.arm = null; this.handObj = null;
    let m;
    if (!rig) {   // the stand-in figure: a copy that raises its weapon arm to cast
      m = owner.model.clone(true);
      this.arm = m.children[owner.model.children.indexOf(owner.ph.arm)] || null;
      this.handObj = this.arm ? this.arm.children[0] : null;
    } else {
      m = new THREE.Group();
      for (const o of rig.skinned) {   // drawn with the rig's skeleton, placed by this image (bindMatrixInverse: none)
        const c = new THREE.SkinnedMesh(o.geometry, o.material);
        c.bind(o.skeleton, o.bindMatrix); c.bindMode = THREE.DetachedBindMode; c.bindMatrixInverse.identity();
        m.add(c);
      }
      for (const o of rig.items) {   // gear on the rig's bones: where the rig holds it, placed by this image (update)
        const c = new THREE.Mesh(o.geometry, o.material);
        c.matrixAutoUpdate = false;
        m.add(c); this.items.push([c, o]);
      }
      this.depth = depthCopies(m);   // its nearest surface only (made before the materials turn see-through)
    }
    m.traverse((o) => {
      if (!o.isMesh) return;
      o.castShadow = false; o.receiveShadow = false; o.frustumCulled = false;
      if (o.userData.depthOnly) { o.visible = true; o.renderOrder = 6; return; }
      o.material = Array.isArray(o.material) ? o.material.map((x) => this.ghost(x)) : this.ghost(o.material);
      o.renderOrder = 7;
    });
    this.model = m; this.root.add(m);
  }
  ghost(m) {   // the owner's material, see-through and slightly blue, with a cold rim
    const c = m.clone(), add = c.blending === THREE.AdditiveBlending;
    c.transparent = true;
    if (!add) {
      if (c.color) c.color.multiply(MIRROR_TINT);
      if (c.emissive) { c.emissive.copy(MIRROR_GLOW); c.emissiveIntensity = c.emissiveMap ? Math.max(0.5, c.emissiveIntensity) : 0.18; }
      if (c.isMeshStandardMaterial) { c.onBeforeCompile = mirrorRim; c.customProgramCacheKey = () => "duel3d-mirror"; }
    }
    this.mats.push([c, (add ? 1 : 0.55) * c.opacity]);
    return c;
  }
  show(on) { this.root.visible = on; }
  update(T, dts, fade, ph) {   // (the rig was posed for this frame first: PetSlot.update)
    this.root.position.copy(this.pos); this.root.rotation.y = this.yaw + this.yawOff;
    this.root.scale.setScalar(0.85 + 0.15 * smooth01(fade));
    for (const [c, base] of this.mats) c.opacity = base * fade;
    for (const d of this.depth) d.visible = fade > 0.5;
    for (const [c, o] of this.items) { c.matrix.copy(o.matrixWorld); c.matrixWorldNeedsUpdate = true; }   // (the rig sits at the origin)
    if (this.arm) this.arm.rotation.x = -1.4 * ph.w - 1.2 * ph.r * (1 - ph.w);
  }
  hand() {   // where its bolts leave (its matrices brought up to date here: a bolt may leave before the frame is drawn)
    this.root.updateMatrixWorld(true);
    if (this.rig && this.rig.hand) return this.root.localToWorld(this.rig.hand.getWorldPosition(v3()));
    return this.handObj ? this.handObj.getWorldPosition(v3()) : this.root.localToWorld(v3(0.45, this.height * 0.6, 0.35));
  }
  top() { return this.root.position.clone().setY(this.height * this.root.scale.y); }
}

/* the manifest's model for a pet ("pets"): its own copy of the materials (for the fade) and clips stand, run, ready
 * (the wind-up) and cast; scaled to `height` yards unless it gives a scale */
class ModelBody {
  constructor(asset, n) {
    const { def, gltf, tpl } = asset;
    this.n = n; this.pos = v3(); this.yaw = null; this.speed = 0; this.placed = false; this.mats = [];
    this.root = new THREE.Group(); this.root.visible = false; scene.add(this.root);
    const m = SkeletonUtils.clone(tpl);
    shareSkeletons(m);
    m.traverse((o) => { if (o.isMesh) o.material = Array.isArray(o.material) ? o.material.map((x) => this.own(x)) : this.own(o.material); });
    m.rotation.y = ((def.yaw_deg ?? 90) * Math.PI) / 180;   // glTF models face +Z
    m.updateMatrixWorld(true);
    const h0 = Math.max(0.05, new THREE.Box3().setFromObject(m).max.y);
    m.scale.setScalar(def.scale || (def.height || 2.6) / h0);
    this.height = h0 * m.scale.x;
    this.model = m; this.root.add(m);
    const names = gltf.animations.map((c) => c.name), want = def.clips || {};
    const pick = (w) => w && (names.find((x) => x === w) || names.find((x) => x.startsWith(w + " (")) || names.find((x) => x.startsWith(w)));
    for (const w of Object.values(want)) if (typeof w === "string" && !pick(w)) console.warn(`assets3d: pets: no clip "${w}" in ${def.model} (${names.join(", ")})`);
    this.mixer = names.length ? new THREE.AnimationMixer(m) : null;
    const act = (w) => {
      const c = w && gltf.animations.find((x) => x.name === w);
      if (!c || !this.mixer) return null;
      const a = this.mixer.clipAction(c);
      a.setLoop(THREE.LoopRepeat, Infinity); a.play(); a.setEffectiveWeight(0);
      return a;
    };
    const idle = pick(want.stand) || pick(want.idle) || pick("Stand") || names[0], other = (w) => (w && w !== idle ? w : null);
    this.acts = { idle: act(idle), run: act(other(pick(want.run) || pick("Run"))), ready: act(other(pick(want.ready))),
                  cast: act(other(pick(want.cast) || pick("SpellCastDirected"))) };
    this.handObj = def.hand_bone ? byName(m, def.hand_bone) : null;
    if (def.hand_bone && !this.handObj) console.warn(`assets3d: pets: no bone "${def.hand_bone}" in ${def.model}`);
  }
  own(m) { const c = m.clone(); c.transparent = true; this.mats.push([c, c.opacity]); return c; }
  show(on) { this.root.visible = on; }
  update(T, dts, fade, ph) {
    this.root.position.copy(this.pos); this.root.rotation.y = this.yaw;
    this.root.scale.setScalar(0.8 + 0.2 * smooth01(fade));
    for (const [c, base] of this.mats) c.opacity = base * fade;
    if (this.mixer) { poseClips(this.acts, T + this.n * 0.37, ph, clamp((this.speed - 0.8) / 2.5, 0, 1)); this.mixer.update(0); }
  }
  hand() {
    this.root.updateMatrixWorld(true);
    return this.handObj ? this.handObj.getWorldPosition(v3()) : this.root.localToWorld(v3(0.6, this.height * 0.62, 0));
  }
  top() { return this.root.position.clone().setY(this.height * this.root.scale.y); }
}

/* a pet of no known kind: a small glowing wisp beside its owner */
class WispBody {
  constructor() {
    this.pos = v3(); this.yaw = null; this.speed = 0; this.placed = false; this.height = 1.9;
    this.root = new THREE.Group(); this.root.visible = false; scene.add(this.root);
    this.core = new THREE.Mesh(GEO.sphere, new THREE.MeshBasicMaterial({ color: hdr(0xcfe6ff, 2.4), transparent: true, fog: false }));
    this.halo = new THREE.Mesh(GEO.sphere, addMat(hdr(0x6fa8ff, 1.2), 0.35));
    this.root.add(this.core, this.halo);
  }
  show(on) { this.root.visible = on; }
  update(T, dts, fade, ph) {
    this.root.position.copy(this.pos).setY(1.5 + 0.12 * Math.sin(T * 2.4));
    const s = smooth01(fade) * (1 + 0.35 * ph.w);
    this.core.scale.setScalar(0.16 * s); this.halo.scale.setScalar(0.42 * s);
    this.core.material.opacity = fade; this.halo.material.opacity = 0.35 * fade;
    this.root.updateMatrixWorld(true);
  }
  hand() { return this.root.position.clone(); }
  top() { return this.root.position.clone().add(v3(0, 0.4, 0)); }
}

/* a pet's clips weighted by time, so a seek shows the same pose: idle (run while it moves), the ready loop while it
 * winds up, the cast clip from the release on (sped up to about a second, as the characters' casts are) */
function poseClips(acts, T, ph, run) {
  const s = ph.since, castW = acts.cast && s < 0.9 ? smooth01(s / 0.06) * (1 - smooth01((s - 0.5) / 0.4)) : 0;
  const readyW = acts.ready ? ph.w * (1 - castW) : 0, rest = Math.max(0, 1 - castW - readyW), runW = acts.run ? rest * run : 0;
  const go = (a, w, t) => {
    if (!a) return;
    a.setEffectiveWeight(w);
    if (w > 0) { const d = a.getClip().duration || 1; a.time = Math.min(d - 1e-4, ((t % d) + d) % d); }
  };
  go(acts.idle, rest - runW, T);
  go(acts.run, runW, T * 1.3);
  go(acts.ready, readyW, T);
  if (acts.cast) { const d = acts.cast.getClip().duration; go(acts.cast, castW, Math.min(d - 1e-3, Math.max(0, s) * Math.max(1, d))); }
}

/* one pet of one unit: its aura's spans and its shots (from the replay), its bodies, where they stand and what they do */
class PetSlot {
  constructor(k, aura, spans, shots) {
    this.k = k; this.aura = aura; this.spans = spans; this.shots = shots; this.instants = shots.filter((s) => s.instant);
    const key = auraKey(aura);
    this.name = (H.auras[aura] || {}).name || key;
    this.builtin = (PET_BODIES.find(([p]) => fxMatch(key, p)) || [null, "wisp"])[1];
    this.assetKey = Object.keys(petAssets).find((p) => fxMatch(key, p)) || null;
    this.form = PET_FORM[this.builtin]; this.clear = PET_CLEAR[this.builtin];
    this.sp = shots.length ? shots[0].sp : H.spells.findIndex((_, j) => petAuraOf(j) === aura);   // a spell it casts (its cast clip)
    this.bodies = []; this.rig = null; this.fade = 0; this.anchor = null; this.snap = true; this.flights = new Map();
  }
  build() {   // its bodies: the manifest's model, else the built-in ones (made at boot: their shaders compile up front)
    const owner = fighters[this.k], made = [];
    if (this.assetKey) {
      try { for (let n = 0; n < this.form.length; n++) made.push(new ModelBody(petAssets[this.assetKey], n)); }
      catch (e) {
        console.warn(`assets3d: pets.${this.assetKey} failed, using the built-in pet`, e);
        for (const b of made) scene.remove(b.root);
        made.length = 0;
      }
    }
    if (!made.length) {
      if (this.builtin === "elemental") made.push(new ElementalBody(this.k));
      else if (this.builtin === "images") {
        this.rig = owner.ph ? null : new MirrorRig(owner, this.sp);
        for (let n = 0; n < this.form.length; n++) made.push(new ImageBody(owner, n, this.rig));
      } else made.push(new WispBody());
    }
    this.bodies = made;
  }
  fadeAt(T) {   // 0..1: rising in after the aura starts, sinking away after it ends
    let k = 0;
    for (const [t0, t1] of this.spans) {
      if (T < t0) break;
      k = Math.max(k, Math.min(clamp((T - t0) / PET_IN, 0, 1), T <= t1 ? 1 : 1 - clamp((T - t1) / PET_OUT, 0, 1)));
    }
    return k;
  }
  /* what it does at time T: w the wind-up (0..1), r the throw (0..1), since: seconds since its last release, shot: the
   * shot it winds up for or throws, instant: that shot is an instant (frost, not water) */
  castPhase(T) {
    const s = this.shots;
    let lo = 0, hi = s.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (s[m].t <= T) lo = m + 1; else hi = m; }
    const prev = s[lo - 1] || null, next = s[lo] || null, since = prev ? T - prev.t : 1e9;
    const lead = next ? next.t - T : 1e9, wind = next && next.instant ? PET_WIND_INSTANT : PET_WIND;
    const w = Math.max(lead < wind ? 1 - lead / wind : 0, since < 0.15 ? 1 - since / 0.15 : 0);   // the hands open as it leaves
    const r = since < PET_REL ? smooth01(since / 0.08) * (1 - smooth01((since - 0.12) / (PET_REL - 0.12))) : 0;
    const shot = lead < wind ? next : since < PET_REL ? prev : null;
    return { w: smooth01(w), r, since, shot, instant: !!(shot && shot.instant) };
  }
  spot(n) {   // where body n stands: its place around the owner, kept clear of the fighters and the pillars
    const owner = fighters[this.k], [fw, rt] = this.form[n], a = this.anchor ?? owner.face ?? 0, o = owner.root.position;
    const c = Math.cos(a), s = Math.sin(a);   // facing a: forward (c, 0, -s), right (s, 0, c)
    const p = v3(o.x + c * fw + s * rt, 0, o.z - s * fw + c * rt);
    const away = (x, z, R) => {
      const dx = p.x - x, dz = p.z - z, d = Math.hypot(dx, dz);
      if (d >= R) return;
      if (d < 1e-4) p.x += R; else { p.x += (dx / d) * (R - d); p.z += (dz / d) * (R - d); }
    };
    for (const f of fighters) if (f.deadFor < 0) away(f.root.position.x, f.root.position.z, this.clear);
    for (const o of pets) {   // and clear of the other pets (two mages side by side: two elementals)
      if (o === this || o.fade <= 0) continue;
      for (const b of o.bodies) if (b.placed) away(b.pos.x, b.pos.z, (this.clear + o.clear) * 0.6);
    }
    for (const q of H.pillars || []) away(q[0], -q[1], q[2] + 0.9);
    return p;
  }
  update(i, dts) {
    const T = tPlay, owner = fighters[this.k];
    this.fade = owner ? this.fadeAt(T) : 0;
    const vis = this.fade > 0.001;
    for (const b of this.bodies) b.show(vis);
    if (!vis) { this.snap = true; return; }
    const face = owner.face ?? FR[i].u[this.k][U.F], o = owner.root.position, ot = targetOf(this.k, i);
    const op = ot >= 0 && ot !== this.k && fighters[ot] ? fighters[ot].root.position : null;   // the owner's target
    const toward = op && Math.hypot(op.x - o.x, op.z - o.z) > 0.5 ? Math.atan2(o.z - op.z, op.x - o.x) : face;
    this.anchor = this.snap || this.anchor === null ? toward : angLerp(this.anchor, toward, ease(dts, 1.5));
    const ph = this.castPhase(T);
    const tk = ph.shot && fighters[ph.shot.dst] ? ph.shot.dst : ot;   // whom it faces: what it casts at, else the owner's target
    const tgt = tk >= 0 && tk !== this.k && fighters[tk] ? fighters[tk].root.position : null;
    this.bodies.forEach((b, n) => {
      const P = this.spot(n);
      if (this.snap || !b.placed) { b.pos.copy(P); b.speed = 0; b.placed = true; }
      else if (dts > 0) {   // follows smoothly, never faster than 15 yd/s (after a Blink it flows after the mage)
        const step = P.sub(b.pos).multiplyScalar(ease(dts, 2.6)), len = step.length(), max = 15 * dts;
        if (len > max) step.multiplyScalar(max / len);
        b.pos.add(step);
        b.speed = lerp(b.speed, Math.min(len, max) / dts, ease(dts, 8));
      }
      const want = tgt ? Math.atan2(b.pos.z - tgt.z, tgt.x - b.pos.x) : face;
      b.yaw = this.snap || b.yaw === null ? want : angLerp(b.yaw, want, ease(dts, 6));
    });
    // the images' shared rig plays their clips once for all (running while any of them hurries after the owner)
    if (this.rig) this.rig.update(T, ph, Math.max(...this.bodies.map((b) => clamp((b.speed - 0.8) / 2.5, 0, 1))));
    for (const b of this.bodies) b.update(T, dts, this.fade, ph);
    this.snap = false;
  }
  launchPoints() {   // where its bolts leave: each body's hands (a body not placed yet: its spot)
    return this.bodies.map((b, n) => (b.placed && b.yaw !== null ? b.hand() : this.spot(n).setY(1.6)));
  }
  /* an instant's frost, flying from the pet's hands to its target and landing with the spell (CAST_SUCCESS) */
  syncFlights(T, dts) {
    for (const s of this.instants) {
      let m = this.flights.get(s);
      const live = this.fade > 0 && T >= s.t && T < s.end && fighters[s.dst];
      if (!live) { if (m) { scene.remove(m); this.flights.delete(s); } continue; }
      if (!m) { m = makeProjectile("freeze"); m.userData.from = this.launchPoints()[0]; scene.add(m); this.flights.set(s, m); }
      const frac = clamp((T - s.t) / (s.end - s.t), 0, 1), to = fighters[s.dst].chest();
      const p = m.userData.from.clone().lerp(to, frac);
      p.y += Math.sin(frac * Math.PI) * 0.35;
      m.position.copy(p); m.lookAt(to);
      if (dts > 0) for (let n = 0; n < 2; n++)
        fxp.emit(p.clone().add(v3(rand(-0.06, 0.06), rand(-0.06, 0.06), rand(-0.06, 0.06))), v3(rand(-0.3, 0.3), rand(-0.3, 0.3), rand(-0.3, 0.3)),
          hdr(0xdff4ff, 1.5), 0.15, 0.3, { dr: 2 });
    }
  }
  /* its instant (Freeze) lands: the spell's name over the pet, frost bursting on the target */
  castEvent(sp, dst) {
    const def = H.spells[sp] || {}, b = this.bodies[0], up = !!b && b.placed && this.fade > 0;
    popText((up ? b.top() : fighters[this.k].headTop()).add(v3(0, 0.45, 0)), def.name || spellKey(sp), "#a8e2ff", "600 13px system-ui",
      def.icon, `pet${this.k}:${this.aura}`, up ? -1 : this.k);
    const B = fighters[dst];
    if (!B || dst === this.k || this.shots.some((s) => !s.instant && s.sp === sp && Math.abs(s.t - tPlay) < 0.06)) return;   // a bolt shows where it hits
    const o = B.root.position;
    ringFx(o, hdr(0x9fdcff, 1.6), 3.2, 0.45);
    fxp.burst(o.clone().setY(0.5), hdr(0xdff4ff, 1.6), 70, 4.5, 0.2, 0.6, { up: 0.4, dr: 2.4 });
    flashFx(B.chest(), hdr(0x9fdcff, 1.2), 1.1, 0.25);
    for (let n = 0; n < 12; n++) {
      const a = rand(0, TAU);
      shards.emit(o.clone().add(v3(Math.cos(a) * 0.5, rand(0.2, 1.0), Math.sin(a) * 0.5)),
        v3(Math.cos(a) * rand(1.5, 3.5), rand(1, 3), Math.sin(a) * rand(1.5, 3.5)), rand(0.08, 0.16), rand(0.7, 1.1));
    }
  }
  /* summoned (the elemental rises out of a splash, the images appear in a puff) or gone */
  summonFx(on) {
    this.bodies.forEach((b, n) => {
      const at = on || !b.placed ? this.spot(n) : b.pos.clone();
      if (this.builtin === "elemental") {
        const p = at.clone().setY(0.3);
        fxp.burst(p, hdr(0x9fd8ff, 1.6), on ? 70 : 90, on ? 4.5 : 5.5, 0.16, 0.8, { g: 8, up: 1.4, dr: 0.8 });
        fxp.burst(p.clone().setY(0.7), hdr(0xdff4ff, 1.0), 24, 1.6, 0.5, 0.9, { dr: 2.5, a: 0.4 });
        ringFx(at, hdr(0x6cc8ff, 1.5), 2.6, 0.5);
      } else {
        const p = at.clone().setY(1.1);
        fxp.burst(p, hdr(0xb8a8ff, 1.8), 36, 3, 0.16, 0.5, { dr: 2.2 });
        flashFx(p, hdr(0xa8c8ff, 1.1), 1.0, 0.25);
      }
    });
  }
  drawLabel(g) {   // its name, small, over a single pet (the images go without)
    const b = this.bodies[0];
    if (this.fade < 0.3 || this.bodies.length !== 1 || !b.placed) return;
    const p = project(b.top().add(v3(0, 0.3, 0)));
    if (!p.ok) return;
    g.globalAlpha = 0.85 * this.fade;
    text(g, this.name, p.x, p.y, "600 10px system-ui", ARENA ? TEAM_COLORS[teamOf(this.k)] : H.units[this.k].color, "center", 2.5);
    g.globalAlpha = 1;
  }
  reset() { this.snap = true; for (const m of this.flights.values()) scene.remove(m); this.flights.clear(); }
}

/* each unit's pets in this replay: the auras its pet spells belong to, their spans, and the pets' shots (seconds) */
function buildPets() {
  pets = [];
  const owners = new Set();
  H.spells.forEach((_, sp) => { const a = petAuraOf(sp); if (a >= 0) owners.add(a); });
  if (!owners.size) return;
  const shots = new Map(), seen = new Set();
  const add = (k, a, s) => { const key = `${k}:${a}`; if (!shots.has(key)) shots.set(key, []); shots.get(key).push(s); };
  FR.forEach((f, j) => {
    const now = f.t * tickMs;
    for (const [sp, src, dst, land, total] of f.p) {   // bolts, from the moment they leave
      const a = petAuraOf(sp), key = `${sp}:${src}:${now + land}`;
      if (a < 0 || seen.has(key)) continue;
      seen.add(key);
      add(src, a, { t: (now + land - total) / 1000, end: (now + land) / 1000, sp, dst });
    }
    for (const e of f.e) {   // instants (Freeze), released PET_FLIGHT before they land (not a bolt's cast)
      const a = e[0] === E.EV_CAST_SUCCESS ? petAuraOf(e[3]) : -1;
      if (a < 0 || f.p.some((p) => p[0] === e[3] && p[1] === e[1] && p[3] >= p[4] - tickMs)) continue;
      add(e[1], a, { t: j * dt - PET_FLIGHT, end: j * dt, sp: e[3], dst: e[2], instant: true });
    }
  });
  for (let k = 0; k < NU; k++) for (const a of owners) {
    const spans = [];
    let t0 = -1;
    FR.forEach((f, j) => {
      const on = f.a[k].some((x) => x[0] === a);
      if (on && t0 < 0) t0 = j * dt;
      else if (!on && t0 >= 0) { spans.push([t0, j * dt]); t0 = -1; }
    });
    if (t0 >= 0) spans.push([t0, Infinity]);
    if (!spans.length) continue;
    const slot = new PetSlot(k, a, spans, (shots.get(`${k}:${a}`) || []).sort((p, q) => p.t - q.t));
    slot.build();
    pets.push(slot);
  }
}

/* ------------------------------------------------------------------ projectiles (keyed by spell, caster and landing time) */
const projs = new Map();
const PROJ_MAT = {
  frostbolt: [new THREE.MeshBasicMaterial({ color: hdr(0x58b8ff, 2.2), fog: false }), addMat(hdr(0x2a7cff, 1.2), 0.4)],
  ice_lance: [new THREE.MeshBasicMaterial({ color: hdr(0xbfeaff, 2.4), fog: false }), addMat(hdr(0x6cc8ff, 1.0), 0.3)],
  waterbolt: [new THREE.MeshBasicMaterial({ color: hdr(0x63c4ff, 1.6), fog: false }), addMat(hdr(0x1a78e8, 1.0), 0.45)],   // the elemental's
  freeze: [new THREE.MeshBasicMaterial({ color: hdr(0xeaf8ff, 2.6), fog: false }), addMat(hdr(0x9fdcff, 1.3), 0.45)],     // its Freeze's frost
};
const PROJ_TRAIL = { ice_lance: [0xbfefff, 0.22, 2], waterbolt: [0x7fd0ff, 0.24, 1.5] };   // trail colour, size, brightness
/* a bolt of another spell: holy, nature and shadow ones (the priest's Smite, Holy Fire) in their school's colours; any
 * other one looks like a Frostbolt, as it always did. [core, halo, trail] per school (header spell "school") */
const PROJ_SCHOOL = { 1: [0xfff2c0, 0xffc84a, 0xffe08a], 3: [0xc8ffb0, 0x2fbf4a, 0x9dff8a], 5: [0xd8b0ff, 0x6a2cff, 0xb48cff] };
const projSchoolMat = {};
function projMat(key, school) {
  if (PROJ_MAT[key] || !PROJ_SCHOOL[school]) return PROJ_MAT[key] || PROJ_MAT.frostbolt;
  const [c, h] = PROJ_SCHOOL[school];
  return (projSchoolMat[school] = projSchoolMat[school]
    || [new THREE.MeshBasicMaterial({ color: hdr(c, 2.4), fog: false }), addMat(hdr(h, 1.2), 0.45)]);
}
const projTrail = (key, school) => PROJ_TRAIL[key] || (!PROJ_MAT[key] && PROJ_SCHOOL[school] ? [PROJ_SCHOOL[school][2], 0.34, 2] : [0x5cc0ff, 0.34, 2]);
function makeProjectile(key, scale = 1, school = -1) {
  const g = new THREE.Group(), [core, halo] = projMat(key, school);
  if (key === "ice_lance") {
    const s = new THREE.Mesh(GEO.shard, core); s.scale.set(0.7, 0.7, 3.2); g.add(s);
    const h = new THREE.Mesh(GEO.halo, halo); h.scale.set(0.6, 0.6, 1.6); g.add(h);
  } else {
    g.add(new THREE.Mesh(GEO.bolt, core));
    g.add(new THREE.Mesh(GEO.halo, halo));
  }
  g.scale.setScalar(scale * (key === "waterbolt" ? 1.12 : key === "freeze" ? 0.7 : 1));   // Waterbolt: a ball of water
  return g;
}
/* each projectile from where it was cast: a pet's from the pet's hands (Mirror Image's one projectile is a bolt from
 * each image; the replay names the owner as the source), any other from its caster's hand. A bolt already in flight
 * flies on whatever happens to its caster (an Ice Block or a Polymorph does not stop it in the game either). */
function syncProjectiles(i, a, dts) {
  const f = FR[i], now = f.t * tickMs, seen = new Set();
  for (const [sp, src, dst, land, total] of f.p) {
    const key = `${sp}:${src}:${now + land}`, sk = spellKey(sp);
    seen.add(key);
    let m = projs.get(key);
    if (!m) {
      const pa = petAuraOf(sp), slot = pa >= 0 ? petSlotOf(src, pa) : null;
      const from = slot && slot.bodies.length ? slot.launchPoints() : [fighters[src].handPos()];
      m = new THREE.Group();
      const school = (H.spells[sp] || {}).school;
      m.userData.parts = from.map((p) => { const b = makeProjectile(sk, from.length > 1 ? 0.75 : 1, school); m.add(b); return { b, from: p }; });
      m.userData.trail = projTrail(sk, school);
      scene.add(m); projs.set(key, m);
    }
    const frac = total > 0 ? clamp(1 - (land - a * tickMs) / total, 0, 1) : 1;
    const to = fighters[dst].chest(), [tc, ts, tk] = m.userData.trail, parts = m.userData.parts;
    for (const { b, from } of parts) {
      const p = from.clone().lerp(to, frac);
      p.y += Math.sin(frac * Math.PI) * 0.5;
      b.position.copy(p);
      b.lookAt(to);
      if (dts > 0) for (let k = 0; k < (parts.length > 1 ? 1 : sk === "waterbolt" ? 2 : 3); k++)
        fxp.emit(p.clone().add(v3(rand(-0.08, 0.08), rand(-0.08, 0.08), rand(-0.08, 0.08))), v3(rand(-0.3, 0.3), rand(-0.3, 0.3), rand(-0.3, 0.3)),
          hdr(tc, tk), ts * (parts.length > 1 ? 0.8 : 1), 0.35, { dr: 2, g: sk === "waterbolt" ? 4 : 0 });   // Waterbolt drips
    }
  }
  for (const [key, m] of projs) if (!seen.has(key)) { scene.remove(m); projs.delete(key); }
}
function clearProjectiles() { for (const m of projs.values()) scene.remove(m); projs.clear(); }

/* ------------------------------------------------------------------ Shadow Sight orbs ("the eye", frame field "o") */
const orbMeshes = [];
function syncOrbs(i) {
  const o = FR[i] && FR[i].o;
  if (!o) { for (const m of orbMeshes) m.visible = false; return; }
  while (orbMeshes.length < o.length) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(0.35, 20, 14),
      new THREE.MeshStandardMaterial({ color: 0x8a5cff, emissive: 0x9a6cff, emissiveIntensity: 2.5, roughness: 0.3 }));
    const light = new THREE.PointLight(0xa070ff, 6, 6);
    m.add(light);
    scene.add(m);
    orbMeshes.push(m);
  }
  o.forEach((ob, k) => {
    const m = orbMeshes[k];
    m.visible = !!ob[2];
    m.position.set(ob[0], 1.2 + 0.15 * Math.sin(lastNow / 400 + k), -ob[1]);
    m.rotation.y = lastNow / 700;
  });
}

/* ------------------------------------------------------------------ events -> animation and effects */
const fct = [];   // floating text: {text, color, font, t0, pos, dx, icon, k (unit above whose head it rises), lift}
let shake = 0;
const SCHOOL_COLOR = ["#ffffff", "#ffe680", "#ff8a3a", "#7dff7a", "#86d6ff", "#c58aff", "#ff9aff"];
function popText(pos, text, color, font, icon = null, owner = "", k = -1) {   // texts of one owner stack instead of overlapping
  const stack = owner ? fct.filter((t) => t.owner === owner && tPlay - t.t0 < 0.6).length : 0;
  fct.push({ text, color, font, t0: tPlay, pos, dx: owner ? 0 : rand(-26, 26), dy: stack * 18, icon, owner, k, lift: 0 });
}

function fireEvents(j) {
  for (const [type, src, dst, sp, au, amount, oc, flags, extra] of FR[j].e) {
    const kind = EV[type], A = fighters[src], B = fighters[dst];
    if (kind === "CAST_SUCCESS" && A) {
      const key = spellKey(sp), def = H.spells[sp] || {}, pa = petAuraOf(sp);
      lastCast[src].set(sp, tPlay);
      if (pa !== -1) {   // a pet's spell (Freeze, also while its owner is stunned or sheeped): the pet casts it, the owner shows nothing
        const slot = pa >= 0 ? petSlotOf(src, pa) : null;
        if (slot) slot.castEvent(sp, dst);
        else popText(A.headTop().add(v3(0, 0.5, 0)), def.name || key, "#a8e2ff", "600 13px system-ui", def.icon, "cast" + src, src);
        continue;
      }
      // under loss of control from before the cast to after it, only an escape moves the unit (it breaks the control)
      if (isEscape(sp) || !(ccAt(src, j - 1) && ccAt(src, j))) {
        A.spell(key, sp);
        if (A.unit.power === "mana") { A.glowT = 0.35; A.glowTint = castTint(sp); }
      }
      popText(A.headTop().add(v3(0, 0.5, 0)), def.name || key, "#ffd770", "600 13px system-ui", def.icon, "cast" + src, src);
      if (B && B !== A && friendlyCast(sp, src, dst)) friendlyBeam(A, B, sp);   // a heal, shield or buff lands on a friend
      if (key === "frost_nova") {
        ringFx(A.root.position, hdr(0x6cc8ff, 1.6), 10, 0.5);
        ringFx(A.root.position, hdr(0x2f8fff, 1.2), 6.5, 0.7, 0.3);
        fxp.burst(A.root.position.clone().add(v3(0, 0.4, 0)), hdr(0x8fd8ff, 1.4), 110, 10, 0.22, 0.7, { up: 0.25, dr: 2.8 });
        flashFx(A.chest(), hdr(0x6cc8ff, 1.2), 1.3, 0.25);
      } else if (key === "piercing_howl") {
        ringFx(A.root.position, hdr(0xff8a3a, 2), 10, 0.55, 0.9, true);
        ringFx(A.root.position, hdr(0xffc070, 1.5), 6, 0.4, 1.4, true);
        shake = Math.max(shake, 0.12);
      } else if (key === "charge") {
        fxp.burst(A.root.position.clone().add(v3(0, 0.3, 0)), new THREE.Color(0x7a6040), 50, 3.5, 1.0, 0.9, { dr: 2, a: 0.6 });
      }
    } else if (kind === "LEAP" && A) {   // Blink: a flash where the mage left and where it arrived
      const p0 = FR[Math.max(0, j - 1)].u[src], p1 = FR[j].u[src];
      for (const [x, y] of [[p0[U.X], p0[U.Y]], [p1[U.X], p1[U.Y]]]) {
        const c = W3(x, y, 1.1);
        flashFx(c, hdr(0xa080ff, 1.4), 1.0, 0.3);
        fxp.burst(c, hdr(0xa080ff, 1.6), 50, 4.5, 0.2, 0.5, { dr: 2 });
      }
      A.face = null; A.lean = 0;
    } else if (kind === "CHARGE_END" && B) {
      fxp.burst(B.chest(), hdr(0xffe0a0, 2), 30, 4, 0.3, 0.4);
      shake = Math.max(shake, 0.25);
    } else if (kind === "DAMAGE" && B && src !== dst) {
      const o = OUT[oc] || "", periodic = (flags & 1) !== 0, physical = extra === 0;
      if (sp < 0 && !periodic && A) A.attack();   // white swing, landed or not
      else if (A && spellKey(sp) === "retaliation_strike") A.retaliate(o === "HIT" || o === "CRIT");   // a counterattack
      const top = B.headTop();
      if (o === "HIT" || o === "CRIT") {
        const crit = o === "CRIT";
        popText(top, fmtN(amount), periodic ? "#ff8f8f" : SCHOOL_COLOR[extra] || "#fff",
          crit ? "800 30px system-ui" : periodic ? "600 15px system-ui" : "700 20px system-ui", null, "", dst);
        if (periodic) fxp.burst(B.chest(), new THREE.Color(0xb01010), 14, 1.4, 0.18, 0.7, { g: 7 });
        else {
          B.hitReact();
          if (physical) {
            slashFx(A ? A.root.position : top, B.root.position, crit ? hdr(0xffd890, 3) : hdr(0xffffff, 2), crit);
            fxp.burst(B.chest(), crit ? hdr(0xffcf60, 2.5) : hdr(0xfff0dd, 1.6), crit ? 40 : 16, 4.5, 0.18, 0.35);
            if (spellKey(sp) === "mortal_strike" || crit) fxp.burst(B.chest(), new THREE.Color(0xc01010), 26, 3, 0.2, 0.7, { g: 6 });
          } else {
            fxp.burst(B.chest(), hdr(0x7fd0ff, 1.6), crit ? 70 : 34, crit ? 6 : 4.5, 0.22, 0.5, { dr: 1.5 });
            flashFx(B.chest(), hdr(0x5ab8ff, 1.2), crit ? 1.1 : 0.7, 0.2);
          }
          if (crit) shake = Math.max(shake, 0.28);
        }
      } else if (o && o !== "ABSORB") {   // (a hit absorbed whole: its ABSORB event shows the amount)
        popText(top, o[0] + o.slice(1).toLowerCase(), "#cfd3dc", "600 16px system-ui", null, "", dst);
      }
    } else if (kind === "HEAL" && B) {   // green numbers (a crit bigger), sparkles rising; a friend's heal splashes at the feet
      const crit = OUT[oc] === "CRIT";
      fxp.burst(B.chest(), hdr(0x7dff9a, 1.5), crit ? 26 : 14, crit ? 1.6 : 1.0, 0.25, 0.9, { g: -1.5 });
      popText(B.headTop(), "+" + fmtN(amount), PALETTE.heal, crit ? "800 24px system-ui" : "600 15px system-ui", null, "", dst);
      if (A && A !== B && (flags & 1) === 0) ringFx(B.root.position, hdr(0x7dff9a, 1.4), 1.8, 0.45, 0.08);
    } else if (kind === "ABSORB" && B) {
      B.absorbHit(A);   // Ice Barrier / Mana Shield / any other shield flares, toward the attacker
      if (amount > 0) popText(B.headTop(), `(${fmtN(amount)} absorbed)`, "#a8dcff", "600 13px system-ui", null, "", dst);
    } else if (kind === "IMMUNE" && B) {
      popText(B.headTop(), "Immune", "#cfd3dc", "600 16px system-ui", null, "", dst);
    } else if ((kind === "AURA_APPLY" || kind === "AURA_REMOVE") && B && petSlotOf(dst, au)) {
      petSlotOf(dst, au).summonFx(kind === "AURA_APPLY");   // a pet summoned, or gone
    } else if ((kind === "AURA_APPLY" || kind === "AURA_REMOVE") && B && isPolyAura(au)) {
      B.polyPuff(kind === "AURA_APPLY");   // turned into a sheep, or back
    } else if ((kind === "AURA_APPLY" || kind === "AURA_REMOVE") && B && auraKey(au) === "ice_block_aura") {
      B.iceBurst(kind === "AURA_APPLY");   // the ice forms in a puff of frost, and shatters
    } else if (kind === "AURA_REMOVE" && B && flags === 1 && (isBarrierAura(au) || isManaShieldAura(au) || absorbAura(au))
               && !has(FR[j].u[dst][U.ST], "DEAD") && !FR[j].a[dst].some((x) => auraKey(x[0]) === "ice_block_aura")) {
      // spent (removed before it ran out, alive, not by Ice Block): it breaks
      B.shieldBreak(isBarrierAura(au) ? "ice" : isManaShieldAura(au) ? "mana" : "generic");
    }
  }
}
/* a heal, shield or buff cast on a friend lands: light runs from the caster's hand to the friend, which lights up
 * (green for a heal or a shield, else the spell's school colour: holy gold, ...) */
function friendlyBeam(A, B, sp) {
  const from = A.handPos(), to = B.chest(), col = healSpell(sp) ? 0x9dffb4 : castTint(sp)[1];
  for (let n = 0; n < 26; n++) {
    const f = n / 25, p = from.clone().lerp(to, f);
    p.y += Math.sin(f * Math.PI) * 0.35;
    fxp.emit(p, v3(rand(-0.25, 0.25), rand(0.1, 0.5), rand(-0.25, 0.25)), hdr(col, 1.8), rand(0.14, 0.22), rand(0.3, 0.5), { dr: 2.5 });
  }
  fxp.burst(to, hdr(col, 1.7), 22, 2.2, 0.2, 0.6, { g: -1.2, dr: 1.5 });
  flashFx(to, hdr(col, 1.0), 1.1, 0.25);
}

/* ------------------------------------------------------------------ camera */
const cam = { look: v3(), az: 0, dist: 20, el: 0.25, init: false, drift: 0, side: 0, axis: null, fitAll: null, fitPts: null, overK: 0 };
/* the distance from `look` at which every point fits the view, the camera at azimuth az and elevation el looking at
 * `look`: each point within mx of the half-width (the corner unit frames take the sides) and my of the half-height */
const _fu = v3(), _fr = v3(), _fv = v3(), _fp = v3();
function fitDist(look, az, el, pts, mx = 0.55, my = 0.72) {
  _fu.set(Math.cos(az) * Math.cos(el), Math.sin(el), Math.sin(az) * Math.cos(el));   // look -> camera
  _fr.crossVectors(_Y, _fu).normalize();   // the screen's right
  _fv.crossVectors(_fu, _fr);              // and up
  const tv = Math.tan((camera.fov * Math.PI) / 360), th = tv * camera.aspect;
  let d = 0;
  for (const p of pts) {
    _fp.copy(p).sub(look);
    const z = _fp.dot(_fu);
    d = Math.max(d, z + Math.abs(_fp.dot(_fr)) / (th * mx), z + Math.abs(_fp.dot(_fv)) / (tv * my));
  }
  return d;
}
function updateCamera(st, real) {
  const mode = $("cam").value;
  if (mode === "free") { controls.update(); return; }
  let a, b;
  if (ARENA) {   // each side is a team's centroid (its living members, else all of them)
    // living: also whoever the final blow killed, so the camera holds the last scene through the end
    const up = (s, k) => !has(s.st, "DEAD") || deathStart[k][FR.length - 1] === FR.length - 1;
    const side = (t) => {
      let m = st.map((s, k) => [s, k]).filter(([s, k]) => teamOf(k) === t && up(s, k));
      if (!m.length) m = st.map((s, k) => [s, k]).filter(([, k]) => teamOf(k) === t);
      return W3(m.reduce((q, [s]) => q + s.x, 0) / m.length, m.reduce((q, [s]) => q + s.y, 0) / m.length);
    };
    a = side(0); b = side(1);
    if (mode === "follow0" || mode === "follow1") { const k = TEAMS[mode === "follow0" ? 0 : 1][0]; a = W3(st[k].x, st[k].y); }
    // frame every living fighter: their centroid, and how far they are spread (crossed fights apart)
    let live = st.filter((s, k) => up(s, k));
    if (!live.length) live = st;
    // 3v3: the fight is the fighters not in stealth (a rogue sneaking along the wall would drag the camera far out), all
    // of them when every living one is; the 2v2 keeps framing every living one, as it always did
    const seen = live.filter((s) => E.US_STEALTHED === undefined || !has(s.st, "STEALTHED"));
    const fight = NU > 4 && seen.length ? seen : live;
    const mid = (vals) => (NU > 4 ? (Math.min(...vals) + Math.max(...vals)) / 2 : vals.reduce((q, v) => q + v, 0) / vals.length);
    cam.arenaMid = W3(mid(fight.map((s) => s.x)), mid(fight.map((s) => s.y)));   // 3v3: the middle of their extent
    cam.arenaSpread = Math.max(...fight.map((s) => Math.hypot(W3(s.x, s.y).x - cam.arenaMid.x, W3(s.x, s.y).z - cam.arenaMid.z)));
    // feet and nameplates must stay in view (fitDist): every living fighter's, or when that is too wide to see from
    // inside the wall, those not in stealth
    const pts = (l) => l.flatMap((s) => [W3(s.x, s.y, 0), W3(s.x, s.y, 3.4)]);
    cam.fitAll = pts(live);
    cam.fitPts = seen.length && seen.length < live.length ? pts(seen) : cam.fitAll;
  } else { a = W3(st[0].x, st[0].y); b = W3(st[1].x, st[1].y); }
  const sep = Math.hypot(b.x - a.x, b.z - a.z), inner = arenaR - 5;
  const r = (p) => Math.hypot(p.x, p.z);
  // the fighters' axis, held steady while they stand on top of each other
  const axisNow = Math.atan2(b.z - a.z, b.x - a.x);
  cam.axis = cam.axis === null ? axisNow : angLerp(cam.axis, axisNow, ease(real, 3) * clamp((sep - 0.5) / 4, 0, 1));
  let look, want;
  if (mode === "follow0" || mode === "follow1") {
    const me = mode === "follow0" ? a : b, other = mode === "follow0" ? b : a;
    const ang = cam.axis + (mode === "follow0" ? 0 : Math.PI), dir = v3(Math.cos(ang), 0, Math.sin(ang));   // me -> other
    want = me.clone().addScaledVector(dir, -6).add(v3(-dir.z * 1.6, 3.0, dir.x * 1.6));
    look = me.clone().addScaledVector(dir, Math.min(sep * 0.4, 8)).setY(1.6);
  } else {
    look = (ARENA ? cam.arenaMid.clone() : a.clone().lerp(b, 0.5)).setY(1.2);
    cam.drift += real * (mode === "cinematic" ? 0.1 : 0);
    const swing = mode === "cinematic" ? Math.sin(cam.drift) * 0.5 : 0;
    // the arena's two fights and its pillars read better from higher up
    const dist = ARENA ? clamp(cam.arenaSpread * 1.9 + 10, 16, 52) : clamp(sep * 0.8 + 6, 9, 36);
    const el = ARENA ? 0.62 : mode === "cinematic" ? 0.22 + 0.05 * Math.sin(cam.drift * 0.7) : 0.17;
    const at = (az, e, d) => look.clone().add(v3(Math.cos(az) * d * Math.cos(e), d * Math.sin(e) + 0.6, Math.sin(az) * d * Math.cos(e)));
    const cand = (side) => {
      const az = cam.axis + side * (Math.PI / 2 + swing);
      if (!ARENA || !cam.fitPts) return at(az, el, dist);
      // the arena (up to six fighters, 3v3): far enough back that every living one fits between the corner frames;
      // steeper when that would put the camera behind the wall; then the same without the stealthed ones; a fight
      // spread too wide even so is seen from above the stands (56 degrees down)
      for (const set of cam.fitPts === cam.fitAll ? [cam.fitAll] : [cam.fitAll, cam.fitPts]) {
        for (const e of [el, 0.74, 0.86, 0.98, 1.1]) {
          const need = fitDist(look, az, e, set);
          if (e === el && need <= dist) return at(az, el, dist);   // the usual framing holds them all (as before)
          const p = at(az, e, Math.max(dist, need));
          if (r(p) <= inner) return p;
        }
      }
      const p = at(az, 0.98, Math.min(95, Math.max(dist, fitDist(look, az, 0.98, cam.fitPts))));
      p.over = true;   // above the stands: the wall does not hold it back
      return p;
    };
    if (!cam.side) cam.side = r(cand(1)) <= r(cand(-1)) ? 1 : -1;   // start on the arena-centre side
    want = cand(cam.side);
    if (r(want) > inner) { const o = cand(-cam.side); if (r(o) < r(want) - 3) { cam.side = -cam.side; want = o; } }
  }
  // smooth in polar coordinates around the look point: the camera swings around the fighters, never through them
  cam.overK = cam.init ? lerp(cam.overK, want.over ? 1 : 0, ease(real, 1.6)) : want.over ? 1 : 0;   // (eased: no jump)
  const d = want.sub(look), dist = Math.max(0.5, d.length());
  const az = Math.atan2(d.z, d.x), el = Math.asin(clamp(d.y / dist, -1, 1));
  if (!cam.init) { cam.look.copy(look); cam.az = az; cam.dist = dist; cam.el = el; cam.init = true; }
  else {
    cam.look.lerp(look, ease(real, 4));
    cam.az = angLerp(cam.az, az, ease(real, 1.6));
    cam.dist = lerp(cam.dist, dist, ease(real, 1.6));
    cam.el = lerp(cam.el, el, ease(real, 1.6));
  }
  const pos = cam.look.clone().add(v3(Math.cos(cam.az) * Math.cos(cam.el), Math.sin(cam.el), Math.sin(cam.az) * Math.cos(cam.el)).multiplyScalar(cam.dist));
  const rr = r(pos);
  if (rr > inner) {   // stay inside the wall (unless a wide 3v3 fight is seen from above the stands: cam.overK)
    const f = inner / rr, k = cam.overK;
    pos.set(lerp(pos.x * f, pos.x, k), lerp(pos.y + (rr - inner) * 0.4, pos.y, k), lerp(pos.z * f, pos.z, k));
  }
  camera.position.copy(pos);
  if (shake > 0) {
    camera.position.add(v3(rand(-1, 1), rand(-1, 1), rand(-1, 1)).multiplyScalar(shake));
    shake = Math.max(0, shake - real * 1.5);
  }
  camera.lookAt(cam.look);
}
let camMode = $("cam").value;
$("cam").onchange = () => {
  const was = camMode, free = (camMode = $("cam").value) === "free";
  controls.enabled = free;
  if (free) { controls.target.copy(cam.look); controls.update(); }
  else if (was === "free" && cam.init) {   // continue from where the free camera was
    cam.look.copy(controls.target);
    const d = camera.position.clone().sub(cam.look);
    cam.dist = Math.max(0.5, d.length()); cam.az = Math.atan2(d.z, d.x); cam.el = Math.asin(clamp(d.y / cam.dist, -1, 1));
  }
};

/* ------------------------------------------------------------------ overlay (2D canvas; recorded with the video) */
const _pv = v3();
function project(v) {
  _pv.copy(v).project(camera);
  const pr = renderer.getPixelRatio();
  return { x: (((_pv.x + 1) / 2) * ui.width) / pr, y: (((1 - _pv.y) / 2) * ui.height) / pr, ok: _pv.z < 1 && _pv.z > -1 };
}
function rrect(g, x, y, w, h, r) { g.beginPath(); if (g.roundRect) g.roundRect(x, y, w, h, r); else g.rect(x, y, w, h); }
function bar(g, x, y, w, h, frac, color, back = "rgba(0,0,0,0.65)") {
  const f = clamp(frac, 0, 1);
  g.fillStyle = back; g.fillRect(x - 1, y - 1, w + 2, h + 2);
  g.fillStyle = color; g.fillRect(x, y, w * f, h);
  g.fillStyle = "rgba(255,255,255,0.14)"; g.fillRect(x, y, w * f, Math.max(1, h * 0.35));
}
function text(g, s, x, y, font, color, align = "left", stroke = 3) {
  g.font = font; g.textAlign = align; g.lineJoin = "round";
  if (stroke) { g.lineWidth = stroke; g.strokeStyle = "rgba(0,0,0,0.85)"; g.strokeText(s, x, y); }
  g.fillStyle = color; g.fillText(s, x, y);
}
const powerColor = (u) => (u.power === "rage" ? "#c8302a" : u.power === "energy" ? "#e8d54a" : "#2f6fe0");
const IC = typeof Icons !== "undefined" ? Icons : null;   // icons.js (a classic script: not on window)
const icon = (name) => (IC ? IC.image(name) : null);
const KA = typeof KeyAuras !== "undefined" ? KeyAuras : null;   // keyauras.js: the strip above each nameplate
const plateLift = [];   // per unit: how far its floating text rises (over its key-aura strip and its plate's stacking)
const plateDy = [], plateUp = [];   // per unit: its nameplate's offset up the screen (eased), moved up last frame

function auraRow(g, auras, x, y, size, alignRight) {   // timed auras, debuffs first
  const shown = auras.filter((a) => { const d = H.auras[a[0]]; return d && !d.hidden && a[2] >= 0; })
    .sort((p, q) => (H.auras[q[0]].debuff ? 1 : 0) - (H.auras[p[0]].debuff ? 1 : 0)).slice(0, 8);
  let ix = alignRight ? x - size : x;
  for (const a of shown) {
    const d = H.auras[a[0]], im = icon(d.icon);
    if (im) g.drawImage(im, ix, y, size, size);
    else {
      g.fillStyle = d.debuff ? "#4d3500" : "#123247"; g.fillRect(ix, y, size, size);
      text(g, (d.name || d.key).slice(0, 2), ix + size / 2, y + size * 0.66, `600 ${Math.round(size * 0.42)}px system-ui`, "#fff", "center", 0);
    }
    const el = a[3] > 0 ? clamp(1 - a[2] / a[3], 0, 1) : 0;
    g.fillStyle = "rgba(0,0,0,0.5)"; g.fillRect(ix, y, size, size * el);
    if (d.debuff) {   // a debuff: heavy border and a corner notch (shape, not only hue)
      g.strokeStyle = PALETTE.debuff; g.lineWidth = 3; g.strokeRect(ix + 1.5, y + 1.5, size - 3, size - 3);
      g.fillStyle = PALETTE.debuff; g.beginPath(); g.moveTo(ix, y); g.lineTo(ix + size * 0.36, y); g.lineTo(ix, y + size * 0.36); g.fill();
    } else { g.strokeStyle = PALETTE.buff; g.lineWidth = 1.5; g.strokeRect(ix + 0.75, y + 0.75, size - 1.5, size - 1.5); }
    if (a[4] > 1) text(g, String(a[4]), ix + size - 3, y + size - 4, `800 ${Math.round(size * 0.42)}px system-ui`, "#fff", "right", 3);
    const sec = a[2] / 1000;
    text(g, sec < 3 ? sec.toFixed(1) : String(Math.ceil(sec)), ix + size / 2, y + size + 13, "700 12px system-ui",
      sec < 3 ? "#ffd27a" : "#f0f0f0", "center", 3);
    ix += alignRight ? -(size + 4) : size + 4;
  }
}
/* the unit's abilities in slot order, WoW action-button style: a dark clockwise sweep for the cooldown
 * (a lighter one for the global cooldown), seconds left, gold border while casting, a flash when cast */
/* the ability grid: wraps to rows of `perRow` icons; returns its height */
function cooldownRow(g, k, s, i, x, y, size, alignRight, perRow = 999) {
  const u = H.units[k], n = u.slots.length, gap = 3, cols = Math.min(n, perRow), wTot = cols * (size + gap) - gap;
  const x0 = alignRight ? x - wTot : x;
  let ix = x0;
  const gtot = gcdTot[k][i] || 1500;
  for (let j = 0; j < n; j++) {
    if (j > 0 && j % cols === 0) { ix = x0; y += size + gap; }
    const sp = u.slots[j], d = H.spells[sp] || {}, im = icon(d.icon);
    const cd = s.cds[j] || 0, tot = d.cooldown_ms || 0;
    if (im) g.drawImage(im, ix, y, size, size);
    else {
      g.fillStyle = "#2a2f3a"; g.fillRect(ix, y, size, size);
      text(g, (d.name || d.key || "?").split(" ").map((w) => w[0]).join("").slice(0, 2), ix + size / 2, y + size * 0.64,
        `700 ${Math.round(size * 0.4)}px system-ui`, "#dfe3ea", "center", 0);
    }
    const frac = cd > 0 && tot > 0 ? clamp(cd / tot, 0, 1) : s.gcd > 0 ? clamp(s.gcd / gtot, 0, 1) : 0;
    if (frac > 0) {   // the covered part shrinks clockwise from 12 o'clock
      const cx = ix + size / 2, cy = y + size / 2, a0 = -Math.PI / 2 + TAU * (1 - frac);
      g.save(); g.beginPath(); g.rect(ix, y, size, size); g.clip();
      g.beginPath(); g.moveTo(cx, cy); g.arc(cx, cy, size, a0, -Math.PI / 2 + TAU); g.closePath();
      g.fillStyle = cd > 0 ? "rgba(0,0,0,0.68)" : "rgba(0,0,0,0.42)"; g.fill();
      g.restore();
    }
    if (cd > 0) {
      const sec = cd / 1000;
      text(g, sec < 3 ? sec.toFixed(1) : String(Math.ceil(sec)), ix + size / 2, y + size * 0.66, `800 ${Math.round(size * 0.42)}px system-ui`,
        sec < 3 ? "#ffd27a" : "#ffffff", "center", 3);
    }
    const flash = lastCast[k].has(sp) ? clamp(1 - (tPlay - lastCast[k].get(sp)) / 0.4, 0, 1) : 0;
    g.lineWidth = 2;
    g.strokeStyle = s.cast === sp ? "#f0b232" : flash > 0 ? `rgba(255,255,255,${0.35 + 0.65 * flash})` : "rgba(0,0,0,0.9)";
    g.strokeRect(ix + 1, y + 1, size - 2, size - 2);
    if (flash > 0) { g.fillStyle = `rgba(255,240,200,${0.35 * flash})`; g.fillRect(ix, y, size, size); }
    ix += size + gap;
  }
  return Math.ceil(n / cols) * (size + gap);
}
/* the ability grid's icon size and icons per row for a frame of width w; gridH: its height */
function gridLayout(k, w, compact) {
  const n = H.units[k].slots.length, isz = compact ? 22 : n > 16 ? 25 : 33;
  return { isz, per: Math.max(6, Math.floor((w + 3) / (isz + 3))) };
}
const gridH = (k, w, compact) => {
  const n = H.units[k].slots.length, { isz, per } = gridLayout(k, w, compact);
  return Math.ceil(n / Math.min(n, per)) * (isz + 3);
};

/* ------------------------------------------------------------------ key cooldowns under the unit frames */
const KEY_GAP = 3, KEY_GROUP_GAP = 6;   // between icons; extra between trinket, defensives and offensives
const KEY_FLASH_S = 0.7;                // the flash when a key cooldown is used (duel seconds)
const KEY_GLOW = "255,204,77";          // the active glow (rgb), golden like the broadcast's
const KEY_BADGE = { trinket: "#4d3a0f", defensive: "#163f57", offensive: "#5a2314", other: "#3a3f4b" };   // no-icon badges

/* Each unit's row: KEY_COOLDOWNS for its class resolved against its slots, [{slot, sp, aura (header aura index,
 * -1: none), role, name, icon, tot}]. tot[frame] = the length of the cooldown in progress, read where the slot's
 * remaining time jumps up, so the sweep covers the real length: a shared cooldown (the PvP trinket puts Will of
 * the Forsaken on 45 s, Retaliation puts Recklessness on 12 s) or one shortened by talents. */
function buildKeyCooldowns() {
  return H.units.map((u, k) => {
    const own = u.class_key || u.class;
    const split = (ref) => (ref.includes(":") ? ref.split(":") : [own, ref]);
    const slotOf = (ref) => {
      const [ck, key] = split(ref);
      return u.slots.findIndex((sp) => H.spells[sp] && H.spells[sp].key === key && H.spells[sp].class === ck);
    };
    const auraOf = (ref, spRef) => {   // the aura named, else (a kit still to come) the spell's own key, <key>_aura, <key>_buff
      const [ck, key] = split(ref);
      let i = H.auras.findIndex((a) => a.key === key && a.class === ck);
      if (i < 0 && !ref.includes(":")) i = H.auras.findIndex((a) => a.key === key && a.class === "common");
      if (i < 0 && spRef) {
        const [sc, sk] = split(spRef);
        for (const c of [sk, sk + "_aura", sk + "_buff"]) if (i < 0) i = H.auras.findIndex((a) => a.key === c && a.class === sc);
      }
      return i;
    };
    const out = [], used = new Set();
    const add = (j, aura, role) => {
      if (j < 0 || used.has(j)) return;
      used.add(j);
      const sp = u.slots[j], d = H.spells[sp];
      out.push({ slot: j, sp, aura, role, name: d.name || d.key, icon: d.icon });
    };
    const spec = KEY_COOLDOWNS[u.class_key] || KEY_COOLDOWNS[u.class];
    if (spec) {
      for (const role of KEY_CD_ROLES) for (const e of spec[role] || []) {
        const [s, a] = Array.isArray(e) ? e : [e, null];
        add(slotOf(s), a ? auraOf(a, s) : -1, role);
      }
    } else {   // not in the table: the trinket, then the long cooldowns in slot order (the longest when too many)
      add(slotOf("common:pvp_trinket"), -1, "trinket");
      const cd = (j) => H.spells[u.slots[j]].cooldown_ms || 0;
      const long = u.slots.map((_, j) => j).filter((j) => H.spells[u.slots[j]] && !used.has(j) && cd(j) >= KEY_CD_FALLBACK_MS);
      const keep = new Set([...long].sort((p, q) => cd(q) - cd(p) || p - q).slice(0, KEY_CD_FALLBACK_MAX - out.length));
      for (const j of long) {
        if (!keep.has(j)) continue;
        const d = H.spells[u.slots[j]];
        add(j, H.auras.findIndex((a) => a.name === d.name && !a.debuff && !a.hidden && (a.duration_ms || 0) >= 1500), "other");
      }
    }
    for (const e of out) {
      const tot = new Float32Array(FR.length);
      let prev = 0, cur = H.spells[e.sp].cooldown_ms || 0;
      FR.forEach((f, j) => {
        const v = (f.cd[k] && f.cd[k][e.slot]) || 0;
        if (v > prev) cur = v + tickMs;   // set during the tick before this frame
        tot[j] = Math.max(1, cur);
        prev = v;
      });
      e.tot = tot;
    }
    return out;
  });
}

/* icon size of the key-cooldown rows for frames of width w: the same for every unit, the longest row fits */
function keySize(w, compact) {
  const n = Math.max(1, ...keyCds.map((l) => l.length));
  const groups = Math.max(0, ...keyCds.map((l) => l.filter((e, j) => j > 0 && e.role !== l[j - 1].role).length));
  return clamp(Math.floor((w - (n - 1) * KEY_GAP - groups * KEY_GROUP_GAP) / n), compact ? 18 : 22, compact ? 28 : 34);
}

/* unit k's key cooldown e at frame i (+ a of a tick; tc = duel time): active (its aura on the unit: ms left of it,
 * -1 without an end), the cooldown left and its length, and the flash after a use (1 -> 0) */
function keyCdState(k, e, i, a, tc) {
  const f = FR[i], cd = Math.max(0, ((f.cd[k] && f.cd[k][e.slot]) || 0) - a * tickMs);
  let act = null;
  if (e.aura >= 0) {   // on the unit; a spell cast on friends (Pain Suppression): also on an ally, put there by this unit
    const onFriend = ARENA && KA && KA.spellSide && KA.spellSide(e.sp);
    for (let j = 0; j < NU; j++) {
      if (j !== k && (!onFriend || teamOf(j) !== teamOf(k))) continue;
      for (const x of f.a[j]) if (x[0] === e.aura && (j === k || x[1] === k) && (!act || x[2] < 0 || (act[2] >= 0 && x[2] > act[2]))) act = x;
    }
  }
  let flash = 0;
  find: for (let j = i; j >= Math.max(0, i - Math.ceil(KEY_FLASH_S / dt)); j--) {
    for (const ev of FR[j].e) {
      if (ev[0] !== E.EV_CAST_SUCCESS || ev[1] !== k || ev[3] !== e.sp) continue;
      const age = tc - j * dt;
      if (age >= 0 && age < KEY_FLASH_S) flash = Math.pow(1 - age / KEY_FLASH_S, 1.5);
      break find;
    }
  }
  return { active: !!act, rem: act ? (act[2] < 0 ? -1 : Math.max(0, act[2] - a * tickMs)) : 0, cd, tot: e.tot[i] || 1, flash };
}

/* one key cooldown, broadcast style: ready in full colour; active with a gently pulsing golden glow and the seconds
 * it still lasts; on cooldown greyed out, dark over the part still to go, the elapsed part sweeping clockwise from
 * 12 o'clock, with the seconds left; a bright flash when used. Without an icon image: keyauras.js's badge, tinted
 * by role. Two passes, so a glow spills over the neighbouring icons instead of hiding under them: "base" (the
 * icon and its state), then "top" (glow, flash, border, seconds). */
function drawKeyCd(g, pass, e, st, x, y, s) {
  const im = icon(e.icon), cx = x + s / 2, cy = y + s / 2;
  const cooling = !st.active && st.cd > 0;
  const ms = st.active ? st.rem : cooling ? st.cd : -1;   // the seconds shown (-1: none)
  g.save();
  if (pass === "base") {
    if (im) g.drawImage(im, x, y, s, s);
    else if (KA && KA.badge) KA.badge(g, KA.abbr(e.name), x, y, s, KEY_BADGE[e.role] || KEY_BADGE.other, ms >= 0);
    else { g.fillStyle = KEY_BADGE[e.role] || KEY_BADGE.other; g.fillRect(x, y, s, s); }
    if (cooling) {
      const el = clamp(1 - st.cd / st.tot, 0, 1), hand = -Math.PI / 2 + TAU * el;
      g.beginPath(); g.rect(x, y, s, s); g.clip();
      g.globalCompositeOperation = "saturation"; g.fillStyle = "#808080"; g.fillRect(x, y, s, s);   // greyed out
      g.globalCompositeOperation = "source-over";
      g.fillStyle = "rgba(0,0,0,0.2)"; g.fillRect(x, y, s, s);
      g.beginPath(); g.moveTo(cx, cy); g.arc(cx, cy, s, hand, -Math.PI / 2 + TAU); g.closePath();   // still to go
      g.fillStyle = "rgba(0,0,0,0.6)"; g.fill();
      if (el > 0.005) {   // the sweep's edge, like a clock hand
        g.beginPath(); g.moveTo(cx, cy); g.lineTo(cx + Math.cos(hand) * s, cy + Math.sin(hand) * s);
        g.strokeStyle = "rgba(255,255,255,0.6)"; g.lineWidth = 1; g.stroke();
      }
    }
    g.restore();
    return;
  }
  const pulse = 0.5 + 0.5 * Math.sin((lastNow / 1000) * TAU * 0.8);   // real time: it breathes while paused too
  if (st.active) {   // a golden glow around the icon, breathing, and a border from gold toward white
    g.shadowColor = `rgba(${KEY_GLOW},${0.75 + 0.25 * pulse})`; g.shadowBlur = 9 + 9 * pulse;
    g.strokeStyle = `rgba(${KEY_GLOW},1)`; g.lineWidth = 3;
    for (let n = 0; n < 2; n++) g.strokeRect(x - 0.5, y - 0.5, s + 1, s + 1);   // twice: a stronger halo
    g.shadowBlur = 0;
    g.lineWidth = 1.5; g.strokeStyle = `rgb(255,${236 + Math.round(19 * pulse)},${170 + Math.round(80 * pulse)})`;
    g.strokeRect(x + 1.25, y + 1.25, s - 2.5, s - 2.5);
  } else {
    g.lineWidth = 1; g.strokeStyle = "rgba(0,0,0,0.9)"; g.strokeRect(x - 0.5, y - 0.5, s + 1, s + 1);
    if (!cooling) { g.strokeStyle = "rgba(255,255,255,0.22)"; g.strokeRect(x + 0.5, y + 0.5, s - 1, s - 1); }
  }
  if (st.flash > 0) {   // used: the icon lights up white and a glowing ring bursts out of it
    const f = st.flash, o = 1 + 5 * (1 - f);
    g.fillStyle = `rgba(255,252,238,${0.78 * f})`; g.fillRect(x, y, s, s);
    g.shadowColor = `rgba(255,240,200,${f})`; g.shadowBlur = 8 + 18 * f;
    g.strokeStyle = `rgba(255,250,232,${f})`; g.lineWidth = 1.5 + 2.5 * f;
    for (let n = 0; n < 2; n++) g.strokeRect(x - o, y - o, s + 2 * o, s + 2 * o);
    g.shadowBlur = 0;
  }
  if (ms >= 0) {   // tenths below 3 s, like the other timers
    const sec = ms / 1000, t = sec < 3 ? sec.toFixed(1) : String(Math.ceil(sec));
    const fs = Math.round(s * (t.length > 2 ? 0.37 : 0.44));
    text(g, t, cx, im ? cy + fs * 0.36 : y + s - Math.max(2, s * 0.1), `800 ${fs}px system-ui`,
      st.active ? "#ffe27a" : sec < 3 ? "#ffd27a" : "#ffffff", "center", 3);
  }
  g.restore();
}

/* unit k's key-cooldown row under its frame, from the edge x: rightward, or leftward on a right-hand frame (mirrored,
 * so the trinket is always next to the portrait). Returns its height, 0 when the unit has none. */
function keyCooldownRow(g, k, i, a, tc, x, y, size, alignRight) {
  const list = keyCds[k] || [], at = [];
  let ix = alignRight ? x - size : x;
  list.forEach((e, n) => {
    if (n > 0 && e.role !== list[n - 1].role) ix += alignRight ? -KEY_GROUP_GAP : KEY_GROUP_GAP;
    at.push([e, keyCdState(k, e, i, a, tc), ix]);
    ix += alignRight ? -(size + KEY_GAP) : size + KEY_GAP;
  });
  for (const pass of ["base", "top"]) for (const [e, st, x0] of at) drawKeyCd(g, pass, e, st, x0, y, size);
  return list.length ? size : 0;
}
const FRAME_H = 62;
/* height of everything a frame may show, from its top: the frame, key cooldowns, the ability grid (with "all
 * abilities"), auras and cast bar. The arena stacks its team frames this far apart, so they never move. */
function frameBlockH(k, w, compact) {
  return FRAME_H + 6 + ((keyCds[k] || []).length ? keySize(w, compact) + 6 : 0) + (showAll ? gridH(k, w, compact) + 3 : 0)
    + (compact ? 40 : 56) + 22 + 12;
}
function unitFrame(g, k, s, i, x, y, w, right, compact = false, a = 0, tc = 0) {
  const u = H.units[k], h = FRAME_H, r = 26;
  g.fillStyle = "rgba(8,10,16,0.68)"; rrect(g, x, y, w, h, 8); g.fill();
  g.strokeStyle = (ARENA ? TEAM_COLORS[teamOf(k)] : u.color) + "88"; g.lineWidth = 1.5; rrect(g, x + 0.75, y + 0.75, w - 1.5, h - 1.5, 8); g.stroke();
  if (has(s.st, "DEAD")) g.globalAlpha = 0.45;
  const cx = right ? x + w - 38 : x + 38, cy = y + 40, im = icon(u.icon);
  g.save(); g.beginPath(); g.arc(cx, cy, r, 0, TAU); g.clip();
  if (im) g.drawImage(im, cx - r, cy - r, 2 * r, 2 * r); else { g.fillStyle = u.color; g.fillRect(cx - r, cy - r, 2 * r, 2 * r); }
  g.restore();
  g.beginPath(); g.arc(cx, cy, r, 0, TAU);
  const stun = !has(s.st, "INVULN") && has(s.st, "STUNNED");
  g.strokeStyle = has(s.st, "INVULN") ? "#bfe9ff" : stun ? PALETTE.cc : has(s.st, "ROOTED") ? PALETTE.root : u.color;
  g.lineWidth = 3; if (stun) g.setLineDash([5, 4]); g.stroke(); g.setLineDash([]);
  if (!im) text(g, u.class_key[0].toUpperCase(), cx, cy + 9, "800 26px system-ui", "#111", "center", 0);
  const bx = right ? x + 10 : x + 76, bw = w - 86;
  text(g, u.name, right ? bx + bw : bx, y + 18, "700 14px system-ui", u.color, right ? "right" : "left");
  const row = FR[i].u[k], t = ARENA && row.length > 22 && !has(s.st, "DEAD") ? row[21] : -1, rel = relation(k, t);
  if (rel) {   // ABI 9 arenas: whom it has selected, at the other end of the name line (a friend or itself in the friend colour)
    const tg = rel === "self" ? "▸ self" : `▸ ${unitTag(t)}`;
    text(g, tg, right ? bx : bx + bw, y + 17, "700 11px system-ui", rel === "enemy" ? TEAM_COLORS[teamOf(t)] : FRIEND_COLOR, right ? "left" : "right", 2.5);
  }
  bar(g, bx, y + 25, bw, 16, s.hp / u.max_hp, s.hp / u.max_hp > 0.35 ? PALETTE.hp : PALETTE.hpLow);
  text(g, `${fmtN(s.hp)} / ${fmtN(u.max_hp)}`, bx + bw / 2, y + 37.5, "600 11px system-ui", "#fff", "center", 2.5);
  bar(g, bx, y + 45, bw, 7, u.max_power ? s.pow / u.max_power : 0, powerColor(u));
  // under the frame: the key cooldowns (broadcast style), with "all abilities" every ability (wrapped: 32 rogue
  // slots would not fit in one row), then the timed auras and the cast bar
  const ex = right ? x + w : x;
  let top = y + h + 6;
  const kh = keyCooldownRow(g, k, i, a, tc, ex, top, keySize(w, compact), right);
  if (kh) top += kh + 6;
  if (showAll) {
    const { isz, per } = gridLayout(k, w, compact);
    top += cooldownRow(g, k, s, i, ex, top, isz, right, per) + 3;
  }
  auraRow(g, s.auras, ex, top, compact ? 26 : 36, right);
  if (castShown(s) && s.ctot > 0) {   // cast bar under the auras (none under loss of control, none for a pet)
    const sd = H.spells[s.cast] || {}, ci = icon(sd.icon), cw = 220, iw = ci ? 24 : 0, cy2 = top + (compact ? 40 : 56);
    const x0 = right ? x + w - cw : x;
    if (ci) g.drawImage(ci, right ? x0 + cw - 20 : x0, cy2, 20, 20);
    const bx0 = right ? x0 : x0 + iw;
    bar(g, bx0, cy2 + 2, cw - iw, 16, 1 - s.crem / s.ctot, "#f0b232");
    text(g, sd.name || "", bx0 + (cw - iw) / 2, cy2 + 14.5, "600 12px system-ui", "#fff", "center", 2.5);
  }
  g.globalAlpha = 1;
}
/* a unit's nameplate over its head (name, health, cast bar and, above the name, its key auras: loss of control
 * in red, its own major cooldowns in gold, major instants just used) as a screen box; null when not shown */
function plateBox(g, k, s, i, a) {
  const p = project(fighters[k].headTop());
  if (!p.ok || (ARENA && has(s.st, "DEAD"))) return null;
  const items = KA && !has(s.st, "DEAD") ? KA.items(FR, i, k, a) : [], size = ARENA ? 30 : 38;   // the arena camera is farther out
  const strip = KA && KA.measure ? KA.measure(items, size) : { w: 0, h: items.length ? size : 0 };   // (a cached older keyauras.js)
  g.font = "600 12px system-ui";
  const half = Math.max(46 + 14, g.measureText(H.units[k].name).width / 2, strip.w / 2);   // bar + cast icon, name, strip
  return { k, s, p, items, size, h: strip.h, x0: p.x - half, x1: p.x + half, top: p.y - (strip.h ? 31 + strip.h : 28), bot: p.y + 7, dy: 0 };
}
/* plates of units standing close together stack up the screen instead of overlapping: the lowest one stays over
 * its unit's head, each other one moves up past the plates it would cover. A plate that was moved up stays above
 * until its unit is clearly lower on the screen, so two plates do not keep swapping; offsets ease in. */
function stackPlates(boxes, real) {
  const key = (b) => b.p.y - (plateUp[b.k] ? 16 : 0);
  boxes.sort((p, q) => key(q) - key(p));
  const placed = [];
  for (const b of boxes) {
    for (let n = 0; n < placed.length; n++) {   // each step clears one placed plate, so this ends
      const o = placed.find((c) => c.x0 < b.x1 + 4 && b.x0 < c.x1 + 4 && c.top + c.dy < b.bot + b.dy + 3 && b.top + b.dy < c.bot + c.dy + 3);
      if (!o) break;
      b.dy = o.top + o.dy - 3 - b.bot;
    }
    placed.push(b);
    plateUp[b.k] = b.dy < -1;
    plateDy[b.k] = plateDy[b.k] === undefined ? b.dy : lerp(plateDy[b.k], b.dy, ease(real, 12));
  }
}
function nameplate(g, b) {
  const { k, s, p } = b, u = H.units[k], w = 92, dy = plateDy[k] || 0, y = p.y + dy;
  text(g, u.name, p.x, y - 16, "600 12px system-ui", ARENA ? TEAM_COLORS[teamOf(k)] : u.color, "center");
  bar(g, p.x - w / 2, y - 11, w, 6, s.hp / u.max_hp, s.hp / u.max_hp > 0.35 ? PALETTE.hp : PALETTE.hpLow);
  if (castShown(s) && s.ctot > 0) {
    bar(g, p.x - w / 2, y - 2, w, 5, 1 - s.crem / s.ctot, "#f0b232");
    const ci = icon((H.spells[s.cast] || {}).icon);
    if (ci) g.drawImage(ci, p.x - w / 2 - 14, y - 5, 12, 12);
  }
  if (b.items.length) KA.draw(g, b.items, p.x, y - 31, b.size, "bottom");
  plateLift[k] = (b.h ? b.h + 8 : 0) - dy;
}
/* the arena, top centre: each team's living members ("3/3") in its colour and, with the growing dampening on (frame
 * field "dp"), its value between them */
function scoreboard(g, W, i) {
  const f = FR[i], up = [0, 1].map((t) => TEAMS[t].filter((k) => !has(f.u[k][U.ST], "DEAD")).length);
  const dp = typeof f.dp === "number" ? `Dampening ${+f.dp.toFixed(1)}%` : "";
  const pill = (s, x, color, align) => {
    g.font = "700 13px system-ui";
    const w = g.measureText(s).width + 18, x0 = align === "right" ? x - w : align === "left" ? x : x - w / 2;
    g.fillStyle = "rgba(8,10,16,0.72)"; rrect(g, x0, 44, w, 22, 11); g.fill();
    g.strokeStyle = color; g.lineWidth = 1.5; rrect(g, x0 + 0.75, 44.75, w - 1.5, 20.5, 10); g.stroke();
    text(g, s, x0 + w / 2, 59.5, "700 13px system-ui", color, "center", 0);
    return w;
  };
  const cx = W / 2, mid = dp ? pill(dp, cx, "#ffcf7a", "center") : 0;
  pill(`A ${up[0]}/${TEAMS[0].length}`, cx - mid / 2 - 8, TEAM_COLORS[0], "right");
  pill(`B ${up[1]}/${TEAMS[1].length}`, cx + mid / 2 + 8, TEAM_COLORS[1], "left");
}
function banner(g, W, Hh, line1, color, line2 = "") {
  text(g, line1, W / 2, Hh * 0.36, "700 32px Georgia, serif", color, "center", 6);
  if (line2) text(g, line2, W / 2, Hh * 0.36 + 28, "500 15px system-ui", "#e8e2d0", "center", 4);
}
function drawOverlay(st, tc, i, real) {
  const pr = renderer.getPixelRatio(), W = ui.width / pr, Hh = ui.height / pr;
  g2.setTransform(1, 0, 0, 1, 0, 0);
  g2.clearRect(0, 0, ui.width, ui.height);
  g2.setTransform(pr, 0, 0, pr, 0, 0);
  // the corner unit frames first: what hangs over the fighters (nameplates, key auras, combat text) stays on top
  for (const p of pets) p.drawLabel(g2);   // (a pet's name goes under even the frames)
  const fw = Math.min(360, W * 0.31), a = clamp(tc / dt - i, 0, 1);
  if (ARENA) {   // team A left, team B right, members stacked (as far apart as the tallest frame block may reach)
    const fw2 = Math.min(300, W * 0.26), n = Math.max(TEAMS[0].length, TEAMS[1].length);
    let step = Math.max(150, ...H.units.map((_, k) => frameBlockH(k, fw2, true)));
    if (n > 2) step = Math.max(FRAME_H + 40, Math.min(step, (Hh - 52 - 64) / n));   // 3v3: three must fit above the controls
    TEAMS.forEach((m, t) => m.forEach((k, r) => unitFrame(g2, k, st[k], i, t ? W - 16 - fw2 : 16, 52 + r * step, fw2, t === 1, true, a, tc)));
    if (n > 2 || typeof FR[i].dp === "number") scoreboard(g2, W, i);   // (an older 2v2 replay stays as it was)
  } else {
    unitFrame(g2, 0, st[0], i, 16, 52, fw, false, false, a, tc);
    unitFrame(g2, 1, st[1], i, W - 16 - fw, 52, fw, true, false, a, tc);
  }
  const plates = [];
  for (let k = 0; k < NU; k++) {
    const b = plateBox(g2, k, st[k], i, a);
    plateLift[k] = 0;
    if (b) plates.push(b); else { plateDy[k] = undefined; plateUp[k] = false; }
  }
  stackPlates(plates, real);
  for (const b of plates) nameplate(g2, b);
  for (let i = fct.length - 1; i >= 0; i--) {   // floating combat text
    const t = fct[i], age = tPlay - t.t0;
    if (age > 1.4 || age < 0) { fct.splice(i, 1); continue; }
    const p = project(t.pos);
    if (!p.ok) continue;
    if (t.k >= 0) t.lift = Math.max(t.lift, plateLift[t.k] || 0);   // rise above the unit's key-aura strip
    const pop = Math.min(1, age * 9), x = p.x + t.dx, y = p.y - 24 - age * 46 - t.dy - t.lift;
    g2.globalAlpha = clamp(1 - (age - 0.8) / 0.6, 0, 1);
    g2.save(); g2.translate(x, y); g2.scale(0.6 + 0.4 * pop, 0.6 + 0.4 * pop);
    const im = icon(t.icon);
    if (im) { g2.font = t.font; const tw = g2.measureText(t.text).width; g2.drawImage(im, -tw / 2 - 20, -13, 16, 16); }
    text(g2, t.text, 0, 0, t.font, t.color, "center", 4);
    g2.restore();
    g2.globalAlpha = 1;
  }
  const cd = (H.config.countdown_ms || 0) / 1000;
  if (tc < cd) banner(g2, W, Hh, ARENA ? `Gates open in ${Math.ceil(cd - tc)}` : `Duel starts in ${Math.ceil(cd - tc)}`, "#f0d68a",
    ARENA ? "preparation: buffs and stealth only" : "as in WoW, duellists may move and use non-hostile spells until the flag drops");
  else if (tc < cd + 0.9) banner(g2, W, Hh, "Fight!", "#ffcf5a");
  if (tPlay >= duration() && FR.length > 1) {
    const w = TR.winner, l = 1 - w, named = w === 0 || w === 1;
    const line = !named ? (ARENA ? "The match ended in a draw" : "The duel ended in a draw")
      : ARENA ? `Team ${"AB"[w]} wins the match`
      : TR.end_reason === "fled" ? `${H.units[l].name} has fled from ${H.units[w].name} in a duel`
      : `${H.units[w].name} has defeated ${H.units[l].name} in a duel`;
    banner(g2, W, Hh, line, named ? (ARENA ? TEAM_COLORS[w] : H.units[w].color) : "#ddd", `${TR.end_reason} · ${TR.seconds.toFixed(1)} s`);
  }
  text(g2, caption, 16, Hh - 58, "500 12px system-ui", "rgba(230,230,230,0.7)", "left", 3);
}

/* ------------------------------------------------------------------ main loop */
let lastNow = performance.now(), sun = null;
function setPlaying(p) { playing = p; $("play").textContent = p ? "❚❚ Pause" : "▶ Play"; }
function seek(t) { tPlay = clamp(t, 0, duration()); endHold = 0; lastEv = -2; }
function resetEffects() {
  clearProjectiles(); clearFx(); fxp.clear(); shards.clear(); fct.length = 0; shake = 0; victoryFired = false;
  for (const m of lastCast) m.clear();
  for (const f of fighters) { f.resetAnim(); f.lost = false; }
  for (const p of pets) p.reset();   // pets stand in their places at once
}

function tick(now) {
  requestAnimationFrame(tick);
  const real = Math.min(0.1, Math.max(0, (now - lastNow) / 1000));
  lastNow = now;
  const dts = playing ? real * speed : 0;
  if (playing) {
    tPlay += dts;
    if (!Number.isNaN(untilT) && tPlay >= untilT) { tPlay = untilT; untilT = NaN; setPlaying(false); }
    if (tPlay > duration()) {
      endHold += dts;
      if (endHold > 3.5) { setPlaying(false); if (recording) stopRecording(); }
    }
  }
  const tc = Math.min(tPlay, duration());
  // events of every frame passed since the last tick, in order; a seek resets the effects instead
  const fi = Math.min(FR.length - 1, Math.floor(tc / dt + 1e-6));
  if (lastEv < -1 || fi < lastEv || fi - lastEv > 40) resetEffects();
  else for (let j = lastEv + 1; j <= fi; j++) fireEvents(j);
  lastEv = fi;
  // the arena's last frame shows whoever the final blow killed as dead (flags, casts and auras come from frame i);
  // a duel's loser is flagged on its last frame at 1 HP, so a duel stays on the frame before (nobody dies in a duel)
  const last = Math.max(0, FR.length - (ARENA ? 1 : 2));
  const fr = clamp(tc / dt, 0, FR.length - 1), i = clamp(Math.floor(fr), 0, last), a = clamp(fr - i, 0, 1);
  const st = stateAt(i, a);
  const ended = tPlay >= duration();
  for (const f of fighters) {
    f.lost = ended && TR.end_reason === "kill" && teamOf(f.k) !== TR.winner;   // kneels (a duel's loser: duels end at 1 HP)
    // fi, not i: the killing blow can be on the last frame; tPlay runs on through the hold after the end
    const ds = deathStart[f.k] ? deathStart[f.k][fi] : -1;
    f.deadFor = ds >= 0 ? Math.max(0, tPlay - ds * dt) : -1;
  }
  if (ended && !victoryFired && (TR.winner === 0 || TR.winner === 1)) {
    victoryFired = true;
    for (const f of fighters) if (teamOf(f.k) === TR.winner && f.deadFor < 0 && !has(st[f.k].st, "DEAD")) f.victory();
  }
  fighters.forEach((f, k) => f.update(st[k], dts));
  for (const p of pets) p.update(i, dts);   // after their owners (they stand around them), before the bolts leave them
  syncProjectiles(i, a, dts);
  for (const p of pets) p.syncFlights(tPlay, dts);
  syncOrbs(i);
  fxp.update(dts);
  shards.update(dts);
  updateFx(dts);
  for (const [t, v] of effectScroll) { t.offset.x = (t.offset.x + v[0] * dts) % 1; t.offset.y = (t.offset.y + v[1] * dts) % 1; }
  for (const t of torches) {   // flicker and flames on real time
    const fl = 0.8 + 0.2 * Math.sin(now / 83 + t.ph) * Math.sin(now / 37 + t.ph * 2.3);
    if (t.light) t.light.intensity = 90 * fl;
    t.flame.scale.setScalar(0.8 + 0.4 * fl);
    if (Math.random() < real * 24)
      amb.emit(t.pos.clone().add(v3(rand(-0.15, 0.15), 0, rand(-0.15, 0.15))), v3(rand(-0.15, 0.15), rand(1.0, 1.8), rand(-0.15, 0.15)),
        hdr(Math.random() < 0.5 ? 0xff9a3a : 0xffc860, 2.5), rand(0.35, 0.6), rand(0.35, 0.6), { dr: 0.5 });
  }
  amb.update(real);
  waveFlag(now);
  if (sun) {   // the shadow box follows the fight
    const m = W3(st.reduce((q, s) => q + s.x, 0) / st.length, st.reduce((q, s) => q + s.y, 0) / st.length);
    sun.target.position.copy(m);
    sun.position.copy(m).add(v3(-38, 42, 26));
  }
  updateCamera(st, real);
  // stealthed fighters are drawn last, the farthest first (Fighter.stealthOrder)
  const sneaking = fighters.filter((f) => f.stealthOn);
  if (sneaking.length > 1) sneaking.sort((p, q) => q.root.position.distanceToSquared(camera.position) - p.root.position.distanceToSquared(camera.position));
  sneaking.forEach((f, n) => f.stealthOrder(20 + 2 * n));
  if (pillarMeshes.length) fadePillars(real);
  if (fill) { fill.position.copy(camera.position); fill.target.position.copy(cam.look); }
  captureIceView();   // the scene behind any Ice Block, for its glass (high quality)
  if ($("quality").value === "high") composer.render(); else renderer.render(scene, camera);
  drawOverlay(st, tc, i, real);
  if (recording) { recording.ctx.drawImage(glCanvas, 0, 0); recording.ctx.drawImage(ui, 0, 0); }
  $("scrub").value = String(fi);
  $("time").textContent = `${tc.toFixed(1)} / ${duration().toFixed(1)} s`;
}

function resize() {
  const w = window.innerWidth, h = window.innerHeight, pr = renderer.getPixelRatio();
  renderer.setSize(w, h, false);
  composer.setPixelRatio(pr);
  composer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  ui.width = Math.round(w * pr); ui.height = Math.round(h * pr);
  const sc = (h * pr) / 2 / Math.tan((camera.fov * Math.PI) / 360);   // point sizes are in yards
  fxp.material.uniforms.scale.value = sc; amb.material.uniforms.scale.value = sc;
}

/* ------------------------------------------------------------------ recording (WebM via MediaRecorder) */
function startRecording() {
  if (!window.MediaRecorder) { alert("This browser cannot record canvas video (no MediaRecorder)."); return; }
  const c = document.createElement("canvas");
  c.width = glCanvas.width; c.height = glCanvas.height;
  const ctx = c.getContext("2d");
  const mime = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"].find((m) => MediaRecorder.isTypeSupported(m));
  const rec = new MediaRecorder(c.captureStream(60), { mimeType: mime, videoBitsPerSecond: 16e6 });
  const chunks = [];
  rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  rec.onstop = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(chunks, { type: "video/webm" }));
    a.download = (Q.get("file") || "duel").split("/").pop().replace(/\.jsonl$/, "") + "_3d.webm";
    document.body.appendChild(a); a.click(); a.remove();
    $("rec").classList.remove("on"); $("rec").textContent = "● Record video";
  };
  recording = { rec, canvas: c, ctx };
  speed = 1; $("speed").value = "1";
  seek(0); setPlaying(true);
  $("rec").classList.add("on"); $("rec").textContent = "■ Stop recording";
  rec.start(250);
}
function stopRecording() { if (recording) { const r = recording; recording = null; r.rec.stop(); } }

/* ------------------------------------------------------------------ boot */
async function loadManifest() {
  try {
    const r = await fetch(ASSETS + "manifest.json", { cache: "no-store" });
    return r.ok ? await r.json() : null;
  } catch (e) { return null; }
}
/* one part of an effect model (manifest "effects"): loaded once, its material rules applied; each unit copies it */
async function loadEffectPart(def) {
  const gltf = await loadGltf(ASSETS + def.model), tpl = SkeletonUtils.clone(gltf.scene);
  for (const [t, v] of await applyMaterials(tpl, def.materials || [], def.ambient || 0)) effectScroll.set(t, v);
  tpl.traverse((o) => { if (o.isMesh) { o.castShadow = false; o.receiveShadow = false; o.frustumCulled = false; } });
  return { def, gltf, tpl };
}
async function boot() {
  const file = Q.get("file");
  if (!file) { $("loadmsg").textContent = "no replay given: open duel3d.html?file=<replay>"; return; }
  $("link2d").href = "duel.html?file=" + encodeURIComponent(file);
  const r = await fetch("/api/replay?file=" + encodeURIComponent(file));
  if (!r.ok) throw new Error(`replay not found (${r.status})`);
  const rec = parseReplay(await r.text());
  H = rec.header; FR = rec.frames; TR = rec.trailer; E = H.enums; tickMs = H.config.tick_ms; dt = tickMs / 1000;
  for (const [k, v] of Object.entries(E)) { if (k.startsWith("EV_")) EV[v] = k.slice(3); else if (k.startsWith("OUT_")) OUT[v] = k.slice(4); }
  arenaR = (H.arena && H.arena.radius) || 60;
  NU = H.units.length; ARENA = H.mode === "arena" || NU > 2;
  TEAM = teamsOf(H);
  TEAMS = [0, 1].map((t) => H.units.map((_, k) => k).filter((k) => TEAM[k] === t));
  lastCast = H.units.map(() => new Map());
  const big = Math.max(TEAMS[0].length, TEAMS[1].length) > 2;   // 3v3: classes and tags (the full names would not fit)
  const nm = (k) => (big ? `${H.units[k].class[0].toUpperCase()}${H.units[k].class.slice(1)} ${unitTag(k)}` : H.units[k].name);
  $("title").textContent = ARENA ? `${TEAMS.map((m) => m.map(nm).join(" + ")).join(" vs ")} · seed ${H.seed}`
                                 : `${H.units[0].name} vs ${H.units[1].name} · seed ${H.seed}`;
  // whom each cast in progress is aimed at (its EV_CAST_START's target): heals on a friend stream toward the friend
  castTgt = H.units.map(() => new Int8Array(FR.length).fill(-1));
  const aim = H.units.map(() => -1);
  FR.forEach((f, j) => {
    for (const e of f.e) if (e[0] === E.EV_CAST_START && e[1] >= 0 && e[1] < NU) aim[e[1]] = e[2];
    for (let k = 0; k < NU; k++) castTgt[k][j] = f.u[k][U.CAST] >= 0 ? aim[k] : -1;
  });
  const w = TR.winner;
  $("result").innerHTML = w === 0 || w === 1
    ? `<span class="badge win">${ARENA ? "Team " + "AB"[w] : H.units[w].name} wins</span> <span class="muted">${TR.end_reason} · ${TR.seconds.toFixed(1)} s</span>`
    : `<span class="badge">${TR.end_reason}</span>`;
  caption = `RL_Duel · ${file.split("/").pop().replace(/\.jsonl$/, "")}`;
  $("scrub").max = String(FR.length - 1);
  gcdTot = H.units.map((_, k) => {   // a global cooldown starts where the remaining time jumps up
    let tot = 1500, prev = 0;
    return FR.map((f) => { const v = f.u[k][U.GCD]; if (v > prev) tot = Math.max(v, 1); prev = v; return tot; });
  });
  // arena units die for real (0 HP, flag DEAD) and fall where they stand; a duel's loser is flagged DEAD on
  // the last frame at 1 HP (WoW duels end before death) and kneels instead (Fighter.lost)
  deathStart = H.units.map((_, k) => {
    const out = new Int32Array(FR.length).fill(-1);
    if (ARENA) FR.forEach((f, j) => { if (has(f.u[k][U.ST], "DEAD")) out[j] = j > 0 && out[j - 1] >= 0 ? out[j - 1] : j; });
    return out;
  });
  iceEnd = H.units.map((_, k) => {   // per unit and frame: the frame its Ice Block ends in (it cracks just before)
    const out = new Int32Array(FR.length).fill(-1);
    for (let j = FR.length - 1, end = -1; j >= 0; j--) {
      const on = FR[j].a[k].some((x) => auraKey(x[0]) === "ice_block_aura");
      end = !on ? -1 : end >= 0 ? end : j + 1 < FR.length ? j + 1 : 1e9;   // still up at the end: no cracks
      out[j] = end;
    }
    return out;
  });
  keyCds = buildKeyCooldowns();   // the key-cooldown rows under the unit frames (KEY_COOLDOWNS)
  if (IC) IC.fillFromRuleset(H).catch(() => {}).then(() => IC.want([...H.units, ...H.spells, ...H.auras].map((x) => x.icon))).catch(() => {});
  // which auras and spells the key-aura strips show, which spells are a pet's, which casts are escapes (ruleset data)
  const kaReady = KA ? KA.prepare(H).catch(() => {}) : null;
  const man = await loadManifest();
  sun = buildLights();
  buildSky();
  let arenaModel = null;
  if (man && man.arena && man.arena.model) {   // an exported arena replaces the built-in one
    try {
      $("loadmsg").textContent = "loading arena…";
      arenaModel = (await loadGltf(ASSETS + man.arena.model)).scene;
      arenaModel.scale.setScalar(man.arena.scale || 1);
      if (man.arena.offset) arenaModel.position.fromArray(man.arena.offset);
      if (man.arena.yaw_deg) arenaModel.rotation.y = (man.arena.yaw_deg * Math.PI) / 180;
      arenaModel.traverse((o) => { if (o.isMesh) { o.receiveShadow = true; o.castShadow = !!man.arena.cast_shadows; } });
      scene.add(arenaModel);
      if (man.arena.radius) arenaR = man.arena.radius;
    } catch (e) { console.warn("assets3d: arena model failed, using the built-in arena", e); arenaModel = null; }
  }
  if (!arenaModel) buildArena();
  if (man && man.polymorph && man.polymorph.model) {   // Polymorph's sheep from a model (else the built-in one)
    try {
      $("loadmsg").textContent = "loading sheep…";
      sheepAsset = { gltf: await loadGltf(ASSETS + man.polymorph.model), def: man.polymorph };
    } catch (e) { console.warn("assets3d: polymorph model failed, using the built-in sheep", e); sheepAsset = null; }
  }
  effectAssets = {};
  for (const [key, val] of Object.entries((man && man.effects) || {})) {   // spell effect models (else the built-in ones)
    const defs = [].concat(val || []).filter((d) => d && d.model);
    if (!defs.length || key.startsWith("_")) continue;
    try {
      $("loadmsg").textContent = `loading ${key}…`;
      effectAssets[key] = await Promise.all(defs.map(loadEffectPart));
    } catch (e) { console.warn(`assets3d: effects.${key} failed, using the built-in effect`, e); delete effectAssets[key]; }
  }
  petAssets = {};
  for (const [key, def] of Object.entries((man && man.pets) || {})) {   // pet models (else the built-in pets)
    if (!def || !def.model || key.startsWith("_")) continue;
    try {
      $("loadmsg").textContent = `loading ${key}…`;
      petAssets[key] = await loadEffectPart(def);
    } catch (e) { console.warn(`assets3d: pets.${key} failed, using the built-in pet`, e); }
  }
  if (H.flag) buildFlag();   // the arena has no duel flag
  for (const p of H.pillars || []) {   // the 2v2 arena's pillars: stone columns (fade when they hide the fight)
    const col = new THREE.Mesh(new THREE.CylinderGeometry(p[2], p[2] * 1.08, 7, 28),
      new THREE.MeshStandardMaterial({ color: 0x8a7d6b, roughness: 0.9, transparent: true, opacity: 1 }));
    col.position.copy(W3(p[0], p[1], 3.5));
    col.castShadow = true; col.receiveShadow = true;
    col.userData.r = p[2];
    scene.add(col);
    pillarMeshes.push(col);
  }
  fighters = [];
  for (let k = 0; k < NU; k++) {
    const f = new Fighter(k, H.units[k]);
    const def = man && man.characters ? man.characters[H.units[k].class_key] || man.characters[H.units[k].class] : null;
    $("loadmsg").textContent = `loading ${H.units[k].class_key}…`;
    if (def) { try { await f.load(def); } catch (e) { console.warn(`assets3d: ${def.model} failed, using a stand-in`, e); f.buildPlaceholder(); } }
    else f.buildPlaceholder();
    fighters.push(f);
  }
  await kaReady;   // (long done by now: the models took longer)
  try { buildPets(); } catch (e) { console.warn("pets failed, the duel plays without them", e); pets = []; }
  if (pets.length) renderer.compile(scene, camera);   // their shaders now, not when the first one is summoned
  $("assets").textContent = man ? `models: assets3d/${fighters.some((f) => f.ph) ? " (partly stand-ins)" : ""}` : "stand-in figures · no assets3d/ (see docs/3d.md)";
  $("assets").title = fighters.map((f) => `${f.unit.class_key}: ${f.label}`).join("\n")
    + Object.entries(effectAssets).map(([k, parts]) => `\n${k}: ${parts.map((p) => p.def.model).join(" + ")}`).join("")
    + Object.entries(petAssets).map(([k, p]) => `\npets.${k}: ${p.def.model}`).join("")
    + (man && man.source ? "\n" + man.source : "");
  resize();
  $("loading").style.display = "none";
  if (Q.get("cam")) { $("cam").value = Q.get("cam"); $("cam").onchange(); }
  seek(parseFloat(Q.get("t") || "0") || 0);
  if (Q.get("autoplay") === "1") setPlaying(true);
  lastNow = performance.now();
  requestAnimationFrame(tick);
  // for scripted captures: duel3d.seek(10); duel3d.until(12); duel3d.play()
  window.duel3d = { seek, until: (t) => { untilT = t; }, play: () => setPlaying(true), pause: () => setPlaying(false),
                    time: () => tPlay, duration, ready: true,
                    abilities: (on) => { showAll = !!on; if ($("allab")) $("allab").checked = showAll; },   // "all abilities"
                    keyCooldowns: () => keyCds.map((l) => l.map((e) => `${e.role}: ${e.name}${e.aura >= 0 ? ` [${H.auras[e.aura].key}]` : ""}`)),
                    animLog: () => ANIM_LOG,   // with ?animlog=1: what each successful cast played (see ANIM_LOG)
                    pets: () => pets.map((p) => ({ unit: p.k, aura: auraKey(p.aura), body: p.assetKey ? `model (pets.${p.assetKey})` : p.builtin,
                      fade: +p.fade.toFixed(2), bodies: p.bodies.length, shots: p.shots.length, instants: p.instants.length,
                      spells: H.spells.map((s, j) => (petAuraOf(j) === p.aura ? s.key : null)).filter(Boolean),
                      at: p.bodies.map((b) => (b.placed ? [+b.pos.x.toFixed(1), +(-b.pos.z).toFixed(1)] : null)) })),
                    // the camera and where each fighter's feet and head land on the screen (-1..1; for checking the framing)
                    camInfo: () => ({ dist: +cam.dist.toFixed(1), el: +cam.el.toFixed(2), overK: +cam.overK.toFixed(2),
                      units: fighters.map((f) => [f.root.position.clone(), f.root.position.clone().setY(3.4)].map((p) => {
                        p.project(camera); return [+p.x.toFixed(2), +p.y.toFixed(2)]; })) }),
                    castClips: () => fighters.map((f) => ({ cls: f.unit.class, clips: f.unit.slots.map((sp) =>
                      [H.spells[sp].key, f.mixer ? f.spellClip(H.spells[sp].key, sp) : null]) })),   // each ability's motion clip
                    // fixed shot for captures: view(unit, [right, up, forward] yards from it, look height)
                    view: (k, off = [0, 1.6, 3.2], h = 1.4) => {
                      const f = fighters[k], c = Math.cos(f.face), sn = Math.sin(f.face);
                      const fwd = v3(c, 0, -sn), right = v3(sn, 0, c), base = f.root.position;
                      $("cam").value = "free"; $("cam").onchange();
                      camera.position.copy(base).addScaledVector(right, off[0]).addScaledVector(fwd, off[2]).add(v3(0, off[1], 0));
                      controls.target.copy(base).add(v3(0, h, 0)); controls.update();
                    } };
}

$("play").onclick = () => { if (tPlay >= duration()) seek(0); setPlaying(!playing); };
$("speed").onchange = () => { speed = parseFloat($("speed").value); };
$("scrub").oninput = () => { seek(parseInt($("scrub").value, 10) * dt); };
$("rec").onclick = () => { if (recording) { setPlaying(false); stopRecording(); } else startRecording(); };
if ($("allab")) {   // (a cached older duel3d.html has no toggle)
  $("allab").checked = showAll;
  $("allab").onchange = () => { showAll = $("allab").checked; $("allab").blur(); };   // blur: Space plays/pauses again
}
window.addEventListener("resize", () => { if (FR) resize(); });
window.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  if (e.code === "Space") { e.preventDefault(); $("play").click(); }
  else if (e.code === "ArrowRight" && FR) seek(tPlay + 2);
  else if (e.code === "ArrowLeft" && FR) seek(tPlay - 2);
});
boot().catch((e) => { $("loadmsg").textContent = "error: " + e.message; console.error(e); });
