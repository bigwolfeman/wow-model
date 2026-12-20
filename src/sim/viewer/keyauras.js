"use strict";
/* Key auras: what matters at a glance, drawn next to each character by both replay viewers (duel.js under
 * the unit, duel3d.js above its nameplate), each icon with a sweep and the seconds left:
 *   - loss of control on the unit (PALETTE.cc border): debuffs with a stun, root, confuse, fear, silence, pacify or
 *     disarm effect or mechanic, and school lockouts from interrupts (frame field "locks"). Snares are left
 *     out: one is on somebody most of the fight;
 *   - the unit's own major cooldowns while they last (gold border): auras of at least 1.5 s that a major
 *     spell (base cooldown 30 s or more, or an escape such as Ice Block) puts on its caster, unless they
 *     only restore power (Bloodrage);
 *   - a 1.5 s pop-up (gold glow) when a unit uses a major spell that leaves no such aura on anybody and is
 *     more than an attack (PvP trinket, Will of the Forsaken, Cold Snap, Blink, Preparation, Shattering Throw).
 * Replays name their auras only, so effect types, mechanics and base cooldowns come from the ruleset data
 * (/data/rules/<ruleset>/, read once, as icons.js does for old replays). Without it, loss of control still
 * shows, as plain badges from the unit's state flags. Without an icon image an icon is a coloured badge
 * with an abbreviation of the name. The same data tells both viewers which spells a pet casts (petAura: the
 * Water Elemental's Waterbolt and Freeze, Mirror Image's Frostbolts) and which casts are escapes (isEscape).
 * Healing (ABI 9 arenas, the priest): which spells are cast on a friend (spellSide: "friend" for heals, shields and
 * buffs, "any" for spells on a friend or a foe such as Penance and Dispel Magic; from the spell's "target" or its
 * effects' targets), which heal or shield (isHeal), which auras are absorb shields (isAbsorb: ABSORB / MANA_SHIELD
 * effects) and which heal their bearer over time (isHot: PERIODIC_HEAL effects). A major spell's aura on a friend
 * (Pain Suppression) is a key cooldown on that friend. Without the ruleset data the priest's spells are known by
 * name. */
const KeyAuras = (() => {
  // effect types / mechanics that take control away -> rank (lower = shown first: full loss of control,
  // then silences and lockouts, roots, disarms)
  const LOC_EFFECTS = { STUN: 0, CONFUSE: 0, FEAR: 0, SILENCE: 1, PACIFY: 1, ROOT: 2, DISARM: 3 };
  const LOC_MECHS = { STUN: 0, FREEZE: 0, KNOCKOUT: 0, SAPPED: 0, POLYMORPH: 0, DISORIENT: 0, FEAR: 0, HORROR: 0,
                      CHARM: 0, SLEEP: 0, BANISH: 0, SILENCE: 1, ROOT: 2, DISARM: 3 };
  // the state-flag fallback (no ruleset data): flag, label, rank
  const LOC_STATES = [["STUNNED", "Stunned", 0], ["FEARED", "Feared", 0], ["CONFUSED", "Incapacitated", 0],
                      ["SILENCED", "Silenced", 1], ["PACIFIED", "Pacified", 1], ["ROOTED", "Rooted", 2], ["DISARMED", "Disarmed", 3]];
  const SCHOOLS = ["Physical", "Holy", "Fire", "Nature", "Frost", "Shadow", "Arcane"];
  const MAJOR_CD_MS = 30000, MIN_AURA_MS = 1500, POP_MS = 1500, FRESH_MS = 400;
  const MAX = { cc: 3, cd: 4, pop: 2 };   // per unit, so a strip stays compact
  const COLOR = { cc: PALETTE.cc, cd: PALETTE.cd, pop: PALETTE.pop };   // palette.js
  const U_ST = 8, U_LOCKS = 19;           // unit frame fields (see recorder.py)

  let H = null, gen = 0;
  let status = "none";   // "loading" | "rules" (ruleset data) | "states" (state-flag fallback)
  let aura = [];         // header aura index -> {kind: "cc", rank} | {kind: "cd", prio} | null
  let mechs = [];        // header aura index -> Set of mechanics
  let pop = [];          // header spell index -> {prio} for major spells without a lasting key aura
  let kicks = [];        // header spell index -> true when the spell interrupts (names a lockout)
  let target = [];       // header spell index -> "enemy" | "area" | "self" | null: whom its effects reach (3D cast motions)
  let weapon = [];       // header spell index -> true when it deals weapon damage
  let petOf = [];        // header spell index -> header aura index of the pet that casts it; -1: not a pet's, -2: a pet's of no known aura
  let escape = [];       // header spell index -> true for escapes: usable under loss of control, as they break it
  let side = [];         // header spell index -> "friend" | "any" | null: cast on a friend, on a friend or a foe, else hostile/self
  let healSp = [];       // header spell index -> true when it heals or shields (a heal, a heal over time, an absorb)
  let absorbA = [];      // header aura index -> true for an absorb shield (Ice Barrier, Mana Shield, the wards, PW:S)
  let hotA = [];         // header aura index -> true for a heal over time on its bearer (Renew, Enraged Regeneration)
  let schoolA = [];      // header aura index -> its school ("frost", "holy", ...; "" unknown), for the shields' colour
  let abbr = new Map();  // name -> badge text
  /* Without the ruleset data: the 3.3.5a kit's pet spells (-> the aura that stands for the pet) and escapes, by name */
  const PET_FALLBACK = { waterbolt: "water_elemental", freeze: "water_elemental", mirror_image_bolt: "mirror_image_aura" };
  const ESCAPE_FALLBACK = new Set(["pvp_trinket", "ice_block", "blink", "will_of_the_forsaken", "berserker_rage"]);
  /* ... and the healing ones (the Discipline priest's kit, the existing shields and heals over time) */
  const FRIEND_FALLBACK = new Set(["power_word_shield", "flash_heal", "greater_heal", "binding_heal", "renew", "prayer_of_mending",
                                   "pain_suppression", "power_infusion", "fear_ward", "guardian_spirit"]);
  const ANY_FALLBACK = new Set(["penance", "dispel_magic"]);
  const HEAL_FALLBACK = /heal|renew|penance|shield|mending/;
  const ABSORB_FALLBACK = /^(power_word_shield|ice_barrier|mana_shield|frost_ward|fire_ward|divine_aegis)/;
  const HOT_FALLBACK = /^(renew|enraged_regeneration|second_wind)/;
  const FRIEND_T = /^(FRIEND|FRIENDLY|ALLY|PARTY|RAID)(_AOE)?$/;   // effect targets that reach a friend (TGT_FRIEND)
  const isHealT = (t) => /HEAL/.test(t) && !/^MOD_/.test(t);           // HEAL, HEAL_PCT, PERIODIC_HEAL(_PCT); not MOD_HEAL_TAKEN_PCT
  const isAbsorbT = (t) => /ABSORB|MANA_SHIELD/.test(t) && !/^MOD_/.test(t);

  /* Classify the header's auras and spells for this replay; resolves once the ruleset was read (or not). */
  async function prepare(h) {
    const my = ++gen;
    H = h; status = "loading";
    aura = h.auras.map(() => null); mechs = h.auras.map(() => null); pop = h.spells.map(() => null); kicks = h.spells.map(() => false);
    target = h.spells.map(() => null); weapon = h.spells.map(() => false);
    petOf = h.spells.map(() => -1); escape = h.spells.map(() => false);
    side = h.spells.map(() => null); healSp = h.spells.map(() => false);
    absorbA = h.auras.map(() => false); hotA = h.auras.map(() => false); schoolA = h.auras.map(() => "");
    abbrevs(h);
    try {
      const base = `/data/rules/${encodeURIComponent(h.ruleset || "wotlk335")}/`;
      const get = (f) => fetch(base + f).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
      const rs = await get("ruleset.json");
      const files = [rs.common, ...(rs.classes || [])].filter(Boolean);
      const docs = await Promise.all(files.map(get));
      if (my !== gen) return;
      const A = new Map(), S = new Map();
      docs.forEach((d, n) => {
        const ck = d.key || (files[n] === rs.common ? "common" : "");
        for (const a of d.auras || []) A.set(`${ck}:${a.key}`, a);
        for (const s of d.spells || []) S.set(`${ck}:${s.key}`, { ...s, ck });
      });
      classify(h, A, S);
      // a replay from a newer kit than the local data (the priest's): its spells and auras by name
      h.spells.forEach((s, j) => { if (!S.has(`${s.class}:${s.key}`)) byName(j, s); });
      h.auras.forEach((a, i) => { if (!A.has(`${a.class}:${a.key}`)) auraByName(i, a); });
      status = "rules";
    } catch (e) {
      if (my !== gen) return;
      status = "states";
      h.spells.forEach((s, j) => byName(j, s));   // no ruleset data: pets, escapes and friendly spells by name
      h.auras.forEach((a, i) => auraByName(i, a));
    }
  }
  function byName(j, s) {
    const owner = PET_FALLBACK[s.key];
    if (owner) { const i = H.auras.findIndex((a) => a.key === owner && a.class === s.class); petOf[j] = i >= 0 ? i : -2; }
    escape[j] = escape[j] || ESCAPE_FALLBACK.has(s.key);
    side[j] = FRIEND_FALLBACK.has(s.key) ? "friend" : ANY_FALLBACK.has(s.key) ? "any" : null;
    healSp[j] = !!side[j] && HEAL_FALLBACK.test(s.key);
  }
  function auraByName(i, a) {
    const key = a.key || "";
    absorbA[i] = ABSORB_FALLBACK.test(key);
    hotA[i] = !a.debuff && HOT_FALLBACK.test(key);
    schoolA[i] = /^(ice_barrier|frost_ward)/.test(key) ? "frost" : /^mana_shield/.test(key) ? "arcane" : /^fire_ward/.test(key) ? "fire"
      : /^(power_word_shield|divine_aegis|renew)/.test(key) ? "holy" : "";
  }

  function classify(h, A, S) {
    const ref = (ck, key) => (key.includes(":") ? key : `${ck}:${key}`);
    const auraIdx = new Map(h.auras.map((a, i) => [`${a.class}:${a.key}`, i]));
    const spellIdx = new Map(h.spells.map((s, i) => [`${s.class}:${s.key}`, i]));
    h.auras.forEach((a, i) => {   // loss of control: debuffs by effect type and mechanic
      const d = A.get(`${a.class}:${a.key}`);
      if (!d) return;
      mechs[i] = new Set(d.mechanic || []);
      const ranks = [...(d.effects || []).map((e) => LOC_EFFECTS[e.type]), ...(d.mechanic || []).map((m) => LOC_MECHS[m])]
        .filter((r) => r !== undefined);
      if (a.debuff && !a.hidden && ranks.length) aura[i] = { kind: "cc", rank: Math.min(...ranks) };
      const types = (d.effects || []).map((e) => String(e.type || ""));   // shields and heals over time
      absorbA[i] = types.some(isAbsorbT);
      hotA[i] = !a.debuff && !aura[i] && types.some((t) => isHealT(t) && /PERIODIC/.test(t));
      schoolA[i] = String(d.school || "").toLowerCase();
    });
    const major = (s) => !s.pet && ((s.cooldown_ms || 0) >= MAJOR_CD_MS || (s.flags2 || []).includes("ESCAPE"));
    const only = (d, re) => (d.effects || []).length > 0 && d.effects.every((e) => re.test(e.type));   // power only (Bloodrage), damage only (Heroic Throw)
    const applied = (s, depth = 0) => {   // [[aura "class:key", target], ...], following triggered spells
      const out = [];
      for (const e of s.effects || []) {
        if (e.type === "APPLY_AURA" && e.aura) out.push([ref(s.ck, e.aura), e.target]);
        const t = e.type === "TRIGGER_SPELL" && e.spell && S.get(ref(s.ck, e.spell));
        if (t && depth < 3) out.push(...applied(t, depth + 1));
      }
      return out;
    };
    for (const s of S.values()) {   // the unit's own major cooldowns: what a major spell puts on its caster (or on a friend)
      if (!major(s)) continue;
      for (const [ak, target] of applied(s)) {
        const i = auraIdx.get(ak), a = h.auras[i], d = A.get(ak);
        if (!a || (target !== "SELF" && !FRIEND_T.test(String(target || ""))) || a.hidden || a.debuff || a.duration_ms < MIN_AURA_MS || (aura[i] && aura[i].kind === "cc")
            || (d && only(d, /ENERGIZE/))) continue;
        aura[i] = { kind: "cd", prio: Math.max(s.cooldown_ms || 0, aura[i] ? aura[i].prio : 0) };
      }
    }
    for (const s of S.values()) {   // major instants without a lasting aura (on the caster, or a key one on anybody)
      const j = spellIdx.get(`${s.ck}:${s.key}`);
      if (j === undefined) continue;
      kicks[j] = (s.effects || []).some((e) => e.type === "INTERRUPT");
      const reach = new Set((s.effects || []).map((e) => e.target));
      const friendly = [...reach].some((t) => FRIEND_T.test(String(t || "")));
      target[j] = reach.has("ENEMY") ? "enemy" : reach.has("ENEMY_AOE") ? "area" : friendly ? "friend" : reach.has("SELF") ? "self" : null;
      weapon[j] = (s.effects || []).some((e) => e.type === "WEAPON_DAMAGE");
      // ABI 9: the spell's side ("target": "friendly" / "any" in the data, or effects on a friend), and whether it heals
      const tg = String(s.target || "").toLowerCase();
      side[j] = tg === "any" ? "any" : tg === "friendly" || tg === "friend" || friendly ? "friend" : null;
      healSp[j] = (s.effects || []).some((e) => isHealT(String(e.type || "")) || (e.type === "APPLY_AURA" && e.aura
        && (() => { const i = auraIdx.get(ref(s.ck, e.aura)); return i !== undefined && (absorbA[i] || hotA[i]); })()));
      const lasts = applied(s).some(([ak, target]) => {
        const i = auraIdx.get(ak);
        return aura[i] || (target === "SELF" && h.auras[i] && h.auras[i].duration_ms >= MIN_AURA_MS);
      });
      if (major(s) && !only(s, /DAMAGE/) && !lasts) pop[j] = { prio: s.cooldown_ms || 0 };
    }
    /* Pets: the simulation's pets are auras on their owner whose periodic triggers cast at the owner's target, so
     * their spells' events and projectiles name the owner as the source. A spell the ruleset marks "pet" is cast by
     * the pet of the aura that triggers it (the Water Elemental's aura casts Waterbolt, Mirror Image's its
     * Frostbolts) or that it requires (Freeze needs the Water Elemental). Escapes (flag ESCAPE: PvP trinket, Ice
     * Block, Blink, Will of the Forsaken, Berserker Rage) are the casts allowed under loss of control: they break it. */
    const trig = new Map();   // "class:spell" -> "class:aura" that triggers it
    for (const [ak, d] of A) {
      for (const e of d.effects || []) if (/TRIGGER/.test(e.type || "") && e.spell) trig.set(ref(ak.split(":")[0], e.spell), ak);
    }
    for (const s of S.values()) {
      const j = spellIdx.get(`${s.ck}:${s.key}`);
      if (j === undefined) continue;
      escape[j] = [...(s.flags || []), ...(s.flags2 || [])].includes("ESCAPE");
      if (!s.pet) continue;
      const owner = s.req_aura ? ref(s.ck, s.req_aura) : trig.get(`${s.ck}:${s.key}`), i = owner ? auraIdx.get(owner) : undefined;
      petOf[j] = i === undefined ? -2 : i;
    }
  }

  /* Short badge texts: initials ("Frost Nova" -> FN, "Will of the Forsaken" -> WotF) or the start of a single
   * word ("Polymorph" -> Poly, "Blind"); names that would share one get letters more on the word where they
   * differ ("Ice Block" / "Ice Barrier" -> IBl / IBa, "Frost Ward" / "Fire Ward" -> FrW / FiW). */
  function abbrevs(h) {
    abbr = new Map();
    const words = (n) => n.replace(/\(.*?\)/g, " ").split(/[^A-Za-z']+/).filter(Boolean).slice(0, 4);
    const short = (n, p = -1, extra = 0) => {   // word p gets `extra` letters more
      const w = words(n);
      if (w.length < 2) return (w[0] || n || "?").slice(0, w[0] && w[0].length <= 5 ? 5 : 4);
      return w.map((x, j) => (/^(of|the|and)$/i.test(x) ? x[0].toLowerCase() : x[0].toUpperCase()) + (j === p ? x.slice(1, 1 + extra) : "")).join("");
    };
    const names = [...new Set([...h.auras, ...h.spells].map((x) => x.name).filter(Boolean))];
    const groups = new Map();
    for (const n of names) { const b = short(n); groups.set(b, [...(groups.get(b) || []), n]); }
    for (const [b, ns] of groups) {
      let ls = ns.length === 1 ? [b] : null;
      const nw = Math.max(...ns.map((n) => words(n).length));
      for (let extra = 1; extra <= 3 && !ls; extra++) {
        for (let p = nw - 1; p >= 0 && !ls; p--) {
          const t = ns.map((n) => short(n, p, extra));
          if (new Set(t).size === t.length) ls = t;
        }
      }
      ns.forEach((n, j) => abbr.set(n, ls ? ls[j] : b));
    }
  }
  const abbrOf = (name) => abbr.get(name) || String(name || "?").slice(0, 4);

  /* The interrupt behind unit k's current lockout: the interrupting spell (cast in the same tick), lock
   * length and school, from the latest EV_INTERRUPT against k. */
  function lockSource(frames, i, k) {
    const E = H.enums, back = Math.ceil(12000 / H.config.tick_ms);
    for (let j = i; j >= Math.max(0, i - back); j--) {
      const ev = frames[j].e;
      for (let n = ev.length - 1; n >= 0; n--) {
        const e = ev[n];
        if (e[0] !== E.EV_INTERRUPT || e[2] !== k) continue;
        const casts = ev.filter((c) => c[0] === E.EV_CAST_SUCCESS && c[1] === e[1] && c[3] >= 0);
        const by = casts.find((c) => kicks[c[3]]) || casts[casts.length - 1];
        return { spell: by ? by[3] : -1, total: e[5], school: e[8] };
      }
    }
    return null;
  }

  /* Unit k's key items at frame i (+ frac of a tick, for smooth countdowns between frames), in strip order:
   * loss of control (worst first), cooldowns (longest base cooldown first), pop-ups (newest first).
   * Item: {kind: "cc" | "cd" | "pop", name, icon, abbr, rem (ms, -1 = unknown), dur, count, age (pop-ups)}. */
  function items(frames, i, k, frac = 0) {
    if (!H || status === "loading" || !frames[i]) return [];
    const E = H.enums, tick = H.config.tick_ms, shift = frac * tick, f = frames[i], u = f.u[k], st = u[U_ST];
    const out = [], byDef = new Map();
    for (const a of f.a[k] || []) {   // one item per aura (the longest, when two casters put the same one)
      const c = aura[a[0]], d = H.auras[a[0]];
      if (!c || !d) continue;
      const rem = a[2] < 0 ? -1 : Math.max(0, a[2] - shift), prev = byDef.get(a[0]);
      if (prev && prev.rem >= rem) continue;
      byDef.set(a[0], { kind: c.kind, rank: c.rank || 0, prio: c.prio || 0, def: a[0], name: d.name + (d.tag ? ` (${d.tag})` : ""), icon: d.icon,
                        abbr: abbrOf(d.name), rem, dur: a[3], count: a[4] });
    }
    out.push(...byDef.values());
    const locks = Array.isArray(u[U_LOCKS]) ? u[U_LOCKS] : null;
    const lock = locks ? Math.max(...locks) : 0;
    if (lock > 0) {   // interrupted: the school stays locked (not an aura)
      const src = lockSource(frames, i, k), sd = src && src.spell >= 0 ? H.spells[src.spell] : null;
      const school = SCHOOLS[locks.indexOf(lock)] || "";
      out.push({ kind: "cc", rank: 1, prio: 0, def: -1, name: `${sd ? sd.name : "Interrupted"}: ${school} locked`,
                 icon: sd ? sd.icon : "", abbr: sd ? abbrOf(sd.name) : "Lock", rem: Math.max(0, lock - shift),
                 dur: Math.max(lock, src ? src.total : 0), count: 0 });
    }
    if (status === "states") {   // no ruleset data: loss of control from the state flags (Ice Block is no stun)
      const invuln = E.US_INVULN !== undefined && (st & E.US_INVULN);
      for (const [flag, name, rank] of LOC_STATES) {
        const bit = E["US_" + flag];
        if (bit && (st & bit) && !(flag === "STUNNED" && invuln))
          out.push({ kind: "cc", rank, prio: 0, def: -1, name, icon: "", abbr: flag.slice(0, 4), rem: -1, dur: 0, count: 0 });
      }
    }
    const win = Math.ceil(POP_MS / tick), pops = new Map();
    for (let j = i; j >= Math.max(0, i - win); j--) {
      for (const e of frames[j].e) {
        if (e[0] !== E.EV_CAST_SUCCESS || e[1] !== k || !pop[e[3]] || pops.has(e[3])) continue;
        const age = (i - j) * tick + shift;
        if (age < POP_MS) pops.set(e[3], age);
      }
    }
    for (const [sp, age] of pops) {
      const d = H.spells[sp];
      out.push({ kind: "pop", rank: 0, prio: pop[sp].prio, def: -1, name: d.name, icon: d.icon, abbr: abbrOf(d.name), rem: -1, dur: 0, count: 0, age });
    }
    const pick = (kind, cmp) => out.filter((x) => x.kind === kind).sort(cmp).slice(0, MAX[kind]);
    return [...pick("cc", (a, b) => a.rank - b.rank || b.rem - a.rem),
            ...pick("cd", (a, b) => b.prio - a.prio || a.def - b.def),
            ...pick("pop", (a, b) => a.age - b.age)];
  }

  const image = (name) => (name && typeof Icons !== "undefined" ? Icons.image(name) : null);
  function label(g, s, x, y, px, weight, color) {   // centred text with a dark outline that scales with it
    g.font = `${weight} ${px.toFixed(1)}px system-ui`; g.textAlign = "center"; g.lineJoin = "round";
    g.lineWidth = Math.min(3.5, Math.max(2, px * 0.28)); g.strokeStyle = "rgba(0,0,0,0.9)"; g.strokeText(s, x, y);
    g.fillStyle = color; g.fillText(s, x, y);
  }
  /* The stand-in for a missing icon image: a coloured square of size s with the abbreviation, centred, or in
   * its upper part when a timer goes under it (timed). Also used by duel3d.js's key-cooldown row. */
  function badge(g, text, x, y, s, fill, timed = false) {
    g.fillStyle = fill; g.fillRect(x, y, s, s);
    const t = text || "?", fs = Math.max(7, Math.min(s * 0.4, (s - 4) / (t.length * 0.6)));
    label(g, t, x + s / 2, timed ? y + s * 0.45 : y + s / 2 + fs * 0.36, fs, 700, "#f6eedb");
  }
  function drawOne(g, it, x, y, s) {
    const a0 = g.globalAlpha, color = COLOR[it.kind];
    let sc = 1, fresh = 0;
    if (it.kind === "pop") {   // grows in, then fades over the last part of its 1.5 s
      g.globalAlpha = a0 * Math.min(1, (1 - it.age / POP_MS) * 2.5);
      sc = 0.7 + 0.3 * Math.min(1, it.age / 150);
      fresh = 1 - Math.min(1, it.age / 500);
    } else if (it.rem >= 0 && it.dur > 0) fresh = 1 - Math.min(1, (it.dur - it.rem) / FRESH_MS);   // just applied
    const ss = s * sc, x0 = x + (s - ss) / 2, y0 = y + (s - ss) / 2, cx = x0 + ss / 2, cy = y0 + ss / 2;
    const im = image(it.icon), timed = it.kind !== "pop" && it.rem >= 0;
    if (fresh > 0 || it.kind === "pop") {   // glow while new (pop-ups: throughout)
      g.save(); g.shadowColor = color; g.shadowBlur = (it.kind === "pop" ? 10 : 6) + 12 * fresh;
      g.fillStyle = color; g.fillRect(x0 - 1, y0 - 1, ss + 2, ss + 2); g.restore();
    }
    if (im) g.drawImage(im, x0, y0, ss, ss);
    else badge(g, it.abbr, x0, y0, ss, it.kind === "cc" ? "#4a2440" : "#4d3a0f", timed);   // no icon image
    if (timed && it.dur > 0) {   // elapsed part, dark, clockwise from 12 o'clock
      const el = Math.min(1, Math.max(0, 1 - it.rem / it.dur));
      if (el > 0) {
        g.save(); g.beginPath(); g.rect(x0, y0, ss, ss); g.clip();
        g.beginPath(); g.moveTo(cx, cy); g.arc(cx, cy, ss, -Math.PI / 2, -Math.PI / 2 + el * 2 * Math.PI); g.closePath();
        g.fillStyle = "rgba(0,0,0,0.5)"; g.fill(); g.restore();
      }
    }
    if (fresh > 0) { g.fillStyle = `rgba(255,255,255,${0.35 * fresh})`; g.fillRect(x0, y0, ss, ss); }
    const lw = Math.max(1.5, ss * 0.08);
    g.lineWidth = 1; g.strokeStyle = "rgba(0,0,0,0.9)"; g.strokeRect(x0 - 0.5, y0 - 0.5, ss + 1, ss + 1);
    g.lineWidth = lw; g.strokeStyle = color; g.strokeRect(x0 + lw / 2, y0 + lw / 2, ss - lw, ss - lw);
    if (timed) {   // seconds left (tenths below 3 s, like the other timers)
      const sec = it.rem / 1000, fs = Math.round(ss * (im ? 0.44 : 0.4));
      label(g, sec < 3 ? sec.toFixed(1) : String(Math.ceil(sec)), cx, im ? cy + fs * 0.36 : y0 + ss - Math.max(2, ss * 0.1),
            fs, 800, sec < 3 ? "#ffd27a" : "#ffffff");
    }
    if (it.count > 1 && im) label(g, String(it.count), x0 + ss - 5, y0 + ss * 0.34, ss * 0.3, 800, "#ffffff");   // charges / stacks
    g.globalAlpha = a0;
  }

  /* The row draw() makes of these items: {w, h} in pixels (0 x 0 when empty), the gap and each icon's size.
   * size: loss of control and pop-ups, cooldowns 0.82 of it. */
  function measure(list, size) {
    if (!list.length) return { w: 0, h: 0, gap: 0, sz: [] };
    const gap = Math.max(3, Math.round(size * 0.14));
    const sz = list.map((it) => (it.kind === "cd" ? Math.round(size * 0.82) : size));
    return { w: sz.reduce((s, v) => s + v, 0) + gap * (list.length - 1), h: Math.max(...sz), gap, sz };
  }

  /* Draw a unit's items as one row centred on x: anchor "top" puts the row's top edge at y (under a unit),
   * "bottom" its bottom edge (above a nameplate). Returns the row's height, 0 when there is nothing to show. */
  function draw(g, list, x, y, size, anchor = "top") {
    if (!list.length) return 0;
    const { w, h, gap, sz } = measure(list, size);
    let ix = Math.round(x - w / 2);
    g.save();
    list.forEach((it, n) => {
      drawOne(g, it, ix, Math.round(anchor === "top" ? y : y - sz[n]), sz[n]);
      ix += sz[n] + gap;
    });
    g.restore();
    return h;
  }

  return {
    prepare, items, draw, measure,
    isKey: (def) => !!aura[def],                                 // shown in the strip (other aura rows skip it)
    isPop: (sp) => !!pop[sp],
    hasMechanic: (def, m) => !!(mechs[def] && mechs[def].has(m)),
    abbr: abbrOf, badge,                                         // the no-icon badge, for other icon rows
    spellTarget: (sp) => target[sp] || null,                     // from the ruleset data (null without it)
    spellWeapon: (sp) => !!weapon[sp],
    petAura: (sp) => (petOf[sp] === undefined ? -1 : petOf[sp]), // the pet aura casting spell sp (-1: the unit's own spell)
    isEscape: (sp) => !!escape[sp],                              // usable under loss of control (it breaks it)
    spellSide: (sp) => side[sp] || null,                         // "friend" | "any" | null (hostile or self)
    isHeal: (sp) => !!healSp[sp],                                // heals or shields
    isAbsorb: (def) => !!absorbA[def],                           // an absorb shield
    isHot: (def) => !!hotA[def],                                 // a heal over time on its bearer
    auraSchool: (def) => schoolA[def] || "",                     // "frost", "arcane", "holy", ... ("" unknown)
  };
})();
