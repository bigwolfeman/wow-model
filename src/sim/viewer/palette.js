"use strict";
/* One colour palette for every viewer page (duel.js, duel3d.js, keyauras.js, runs.js) and the headless review videos
 * (python/duelgym/render.py drives duel.html). It is safe for red-green colour blindness (deuteranopia, protanopia):
 * Okabe-Ito hues, no red-green pair anywhere. Hue is never the only cue: a debuff also has a heavier border and a
 * corner notch, a stun ring is dashed, a friend link is dotted with a "+", a heal number has a "+".
 * tests/python/test_review.py::test_palette_safe_for_red_green_blindness checks the pairs below under a simulated
 * deuteranopia and protanopia (Machado 2009). Agent Note: .agents/notes/implemented/process/2026-12-20-match-review-videos.md */
const PALETTE = Object.freeze({
  teamA: "#56B4E9",     // sky blue: side A / team A
  teamB: "#E69F00",     // orange: side B / team B
  buff: "#56B4E9",      // thin solid border
  debuff: "#E69F00",    // heavy border + corner notch
  hp: "#009E73",        // bluish green health bar
  hpLow: "#F0E442",     // the small bars on the map below 35 % health
  rage: "#D55E00",      // vermillion
  mana: "#0072B2",      // blue
  heal: "#009E73",      // heal numbers ("+N") and heal beams
  damage: "#F2F2F2",    // damage numbers (a tick: dim, a crit: bold and larger)
  damageTick: "#B8BCC6",
  friend: "#F2F2F2",    // a friend selected (dotted line, "+") or itself (dotted ring)
  buffBeam: "#F0E442",  // a buff cast on a friend
  cc: "#CC79A7",        // loss of control (key auras, the dashed stun ring)
  cd: "#F0B232",        // own major cooldowns, casting ring, cast bars
  wand: "#A9B4C8",      // a running wand (auto-repeat Shoot): a striped cool-grey bar, the cast bar stays free
  pop: "#FFD24A",
  root: "#9FD3FF",
  good: "#56B4E9",
  bad: "#E69F00",
  /* chart series: Okabe-Ito order, then two neutrals */
  series: ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7", "#F2F2F2", "#999999", "#8C6BB1"],
});
