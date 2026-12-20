/* internal.h — engine-private state and helpers (not part of the ABI). */
#ifndef DUEL_INTERNAL_H
#define DUEL_INTERNAL_H

#include "duelcore.h"

static const int32_t FAR_MS = 1 << 29;   /* "long ago" for combat / five-second-rule timers */

/* mechanics counted as crowd control in the play-style stats */
#define DUEL_CC_MECH_MASK (MECH_ROOT | MECH_STUN | MECH_POLYMORPH | MECH_SILENCE | MECH_DISARM | MECH_FEAR | \
    MECH_DISORIENT | MECH_SAPPED | MECH_KNOCKOUT | MECH_HORROR | MECH_SLEEP | MECH_CHARM | MECH_FREEZE)

#define DUEL_QUEUE_MAX 8     /* pending requests per unit (one per spell category) */
#define DUEL_PEND_MAX 8      /* decisions in flight under an input delay (ABI 17; the config check bounds the delay) */
#include <cmath>
#include <cstring>
#include <cstdint>

#define DUEL_ENUM_DEF(n, v) n = (v),
enum { DUEL_ENUM_LIST(DUEL_ENUM_DEF) };
#undef DUEL_ENUM_DEF

static const float DUEL_PI = 3.14159265358979323846f;
static const int   DUEL_EVENT_RING = 1024;

struct AuraInst {
    int16_t def;            /* aura def index */
    int8_t  caster;         /* unit index 0/1 */
    int8_t  stacks;
    int32_t remaining_ms;   /* -1 = permanent */
    int32_t duration_ms;    /* applied duration (after DR) */
    int32_t tick_timer_ms;  /* time until the next periodic tick */
    int32_t charges;        /* 0 = unlimited */
    int16_t spell;          /* source spell def, -1 none */
    int16_t ticks_left;
    float   amount[DUEL_MAX_EFFECTS]; /* per-effect value computed at application */
    float   break_left;     /* damage left before a break-on-damage aura breaks */
    int32_t cd_ms;          /* internal cooldown kept on the aura (Cheat Death) */
    int32_t period_ms;      /* this instance's tick period: the def's, or hasted (a SF2_HASTED_CHANNEL channel aura) */
    int8_t  ch_target;      /* a channel aura's target (Penance bolts go there), -1 none */
};

#define DUEL_HP_HIST 128    /* decisions of own-health history kept for the observation and the bots (ABI 16:
                               12.8 s at 10 Hz, 4.2 s at 30 Hz); the config check refuses a decision period whose
                               longest window (DUEL_HP_WINDOW_MAX_MS) does not fit */
#define DUEL_HP_WINDOW_MAX_MS 3000   /* the longest health-history window read (mem.*.hp_d3) */

/* decisions in `ms` of game time at this config's decision period (tick_ms * frame_skip), at least 1: the health-
 * history windows are times (1 s, 3 s), not decision counts (ABI 16). 100 ms decisions: 1 s = 10, 3 s = 30. */
static inline int decisions_in_ms(const DuelConfig& c, int32_t ms) {
    const int32_t dec_ms = c.tick_ms * c.frame_skip;
    const int n = (int)((2 * (int64_t)ms + dec_ms) / (2 * (int64_t)dec_ms));   /* round half up */
    return n < 1 ? 1 : n;
}

struct Unit {
    int32_t cls;                 /* class def index */
    int32_t team;                /* 0 or 1; units of the other team are enemies */
    int32_t target;              /* current target (selection): single-target spells, facing; arena: may be itself
                                    or an ally */
    int32_t victim;              /* auto attack and pets: the last enemy it targeted (AzerothCore keeps the melee
                                    victim apart from the selection: selecting a friend does not stop the attack) */
    int32_t frame;               /* arena: place in the team's gate formation (random per match) */
    int8_t  tslot[DUEL_N_TARGETS];   /* arena target slots: env slot per slot, -1 none (internal.h arena_frames) */
    int8_t  tinv[DUEL_MAX_UNITS];    /* the inverse: target slot of each env slot, -1 none */
    int32_t cast_target;         /* the target a cast bar was started on (it keeps it, as in WoW) */
    int32_t combo_target;        /* the unit the combo points are on */
    int32_t charge_target;       /* the unit a Charge / Intercept runs at */
    float   spawn_x, spawn_y;    /* arena: the gate it starts at (it stays there during the preparation) */
    float   x, y, facing;
    float   vx, vy;              /* last tick's velocity (yd/s) */
    float   hp, max_hp, power, max_power;
    int32_t move_dir, face_mode; /* held inputs */
    int32_t cast_spell;          /* -1 none */
    int32_t cast_remaining_ms, cast_total_ms, pushbacks;
    int32_t gcd_ms;
    int32_t swing_ms;
    int32_t combat_ms;           /* ms since last combat action; large = out of combat */
    int32_t fsr_ms;              /* ms since the last mana spend (five-second rule) */
    float   power_frac;          /* fractional mana regen carried over (Player::Regenerate) */
    int32_t regen_ms;            /* accumulator for 2 s regen ticks (out-of-combat rage decay) */
    int32_t charging;            /* charge spell def + 1 while charging, else 0 */
    float   charge_tx, charge_ty;    /* fixed charge destination (set at cast) */
    float   charge_speed;            /* spline speed fixed at cast */
    int16_t queue[DUEL_QUEUE_MAX]; /* pending spell requests, FIFO (AzerothCore SpellQueue) */
    int8_t  queue_target[DUEL_QUEUE_MAX]; /* the target each request was made at */
    int32_t n_queue;
    int32_t lee_move;            /* moving forward/strafing this tick (melee leeway) */
    int32_t oob_ms;              /* time spent beyond the duel flag radius */
    uint32_t state;              /* US_* derived from auras + casting */
    float   speed_mult;
    int32_t n_auras;
    AuraInst auras[DUEL_MAX_UNIT_AURAS];
    int32_t cd_ms[DUEL_MAX_SPELLS];
    int32_t dr_level[DUEL_N_DR];
    int32_t dr_reset_ms[DUEL_N_DR];
    int32_t dr_removed_tick[DUEL_N_DR]; /* tick of the last removal per DR group (reset clock) */
    int32_t proc_icd_ms[DUEL_MAX_PROCS];
    float   dmg_done, dmg_taken;
    int32_t ep_cc, ep_cc_ms, ep_loc_ms, ep_root_ms, ep_interrupts;   /* play-style stats */
    int16_t ep_casts[DUEL_MAX_SLOTS];
    /* aura-derived modifiers (recomputed by unit_recompute) */
    float   phys_taken_pct;      /* +% physical damage taken (non-stacking max) */
    float   bleed_taken_pct;     /* +% bleed damage taken */
    float   heal_taken_pct;
    float   dmg_done_pct;        /* +% all damage done */
    float   magic_done_pct;      /* +% magic damage done (negative = Unrelenting Assault-like) */
    float   spell_crit_taken_pct;/* +% chance to be crit by spells (Winter's Chill stacks) */
    float   swing_time_mult;     /* attack-speed slows (Ice Armor chill: x1.25) */
    int32_t immune_mech;         /* mechanic-immunity mask (Blink's 1 s stun/root immunity) */
    /* ---- ABI 5 ---- */
    int32_t combo;               /* combo points on the opponent */
    int32_t stance;              /* current stance (from an AE_STANCE aura), -1 none */
    int32_t lock_ms[DUEL_N_SCHOOLS]; /* school lockout (interrupts) */
    int32_t oh_swing_ms;         /* off-hand swing timer */
    int32_t next_swing;          /* queued on-next-swing spell def, -1 none */
    int32_t channel_aura;        /* aura def applied by the current channel (removed if it breaks), -1 */
    int32_t energy_ms;           /* accumulator for energy ticks */
    int32_t disarm_oh;           /* off hand disarmed (Dismantle) */
    int32_t disarm_ranged;       /* ranged slot disarmed (Disarm, Dismantle): no throws */
    float   slow_mult;           /* the slows alone: backpedal, walk and confused wander speed */
    float   fear_dir;            /* current flee / wander direction */
    int32_t fear_turn_ms;        /* until the next direction change */
    float   conf_ox, conf_oy;    /* confuse (Polymorph, Blind): wander box centre, set when it starts */
    float   conf_tx, conf_ty;    /* current waypoint */
    int32_t conf_on;             /* 1 while a wander is set up */
    /* aura-derived (unit_recompute) */
    float   ap_bonus;            /* flat attack power from auras (Blood Fury ...) */
    float   arp_bonus;           /* armor penetration % from auras (Battle Stance) */
    float   armor_mult;          /* own armor multiplier from auras (Shattering Throw -20%) */
    float   max_hp_bonus;        /* max health from auras (Tremendous Fortitude) */
    float   rage_taken_mult;     /* rage from damage taken (Berserker Rage x3) */
    int32_t only_next_swing;     /* Bladestorm: only on-next-swing abilities */
    int32_t free_cast;           /* spell being cast instant and free by an AE_INSTANT_SPELL buff, -1 */
    int32_t attack_stopped;      /* auto attack off (Gouge, Sap, Blind, Stealth, Vanish) until a melee ability */
    float   dmg_taken_flat;      /* flat physical damage taken per hit (Hemorrhage) */
    float   aoe_taken_pct;       /* % damage taken from area spells (Feint -50) */
    float   low_hp_bonus_pct;    /* +% damage vs targets under low_hp_pct health (Dirty Deeds) */
    float   low_hp_pct;
    float   seen_x[DUEL_MAX_UNITS], seen_y[DUEL_MAX_UNITS];   /* where each unit was last seen by this one */
    int32_t seen_ok[DUEL_MAX_UNITS];
    float   spell_hit_taken[7];  /* attackers' spell hit chance modifier per school (Cloak -90, racial -2) */
    float   dodge_bonus;         /* + dodge % (Evasion) */
    float   parry_bonus;
    float   melee_crit_bonus;    /* + melee crit % (Recklessness-like, uncharged) */
    float   crit_taken_bonus;    /* + chance to be crit */
    float   dmg_taken_all[DUEL_N_SCHOOLS]; /* multiplicative damage-taken modifiers per school */
    uint32_t immune_dmg;         /* school mask immune to damage */
    uint32_t immune_spells;      /* school mask immune to hostile spells and auras */
    float   spell_resist_pct;    /* chance to resist hostile spells (Cloak of Shadows) */
    uint32_t spell_resist_mask;
    float   cast_time_mult;      /* cast-time multiplier from auras (haste < 1, Mind-numbing > 1) */
    float   pushback_immune;     /* % chance to ignore pushback (Icy Veins) */
    float   stealth_bonus;       /* added to the class stealth level */
    float   detect_bonus;        /* added to the class detection (Shadow Sight) */
    int32_t allow_stealth_spells;/* Shadow Dance */
    float   energy_regen_mult;
    float   haste_bonus;         /* + melee and spell haste % (Icy Veins is spell only: AE_MOD_CAST_SPEED_PCT) */
    /* ---- what a player remembers (observation memory, ABI 8) ---- */
    int32_t seen_ms[DUEL_MAX_UNITS];   /* when each unit was last seen by this one (ms since the start) */
    float   seen_hp[DUEL_MAX_UNITS];   /* its health fraction then */
    int32_t cd_seen_end[DUEL_MAX_UNITS][DUEL_MAX_SLOTS]; /* enemies' cooldowns as seen used (an arena cooldown
                                          tracker): ms since the start when the slot is ready again, 0 unknown */
    float   hp_hist[DUEL_HP_HIST];     /* own health fraction at the last decisions (ring, Env::n_decisions) */
    float   rand_dmg_pct;              /* training randomization: + % damage done (unit_recompute) */
    int32_t match_immune;              /* ABI 14 training randomization: immune to all damage this match (a healer,
                                          cfg.rand_healer_immune_prob; unit_recompute puts it in immune_dmg) */
    float   heal_done;                 /* health restored by this unit (episode statistics, ABI 9) */
    int32_t ep_alive_ms, ep_engaged_ms, ep_stealth_ms;            /* arena play time after the gates (ABI 9) */
    int32_t ep_ahead_ms, ep_ahead_engaged_ms, ep_ahead_stealth_ms;
    /* ---- healing (ABI 10, aura-derived in unit_recompute) ---- */
    float   heal_taken_pos;            /* the strongest positive MOD_HEALING_PCT (Focused Will); heal_taken_pct = negative */
    float   heal_done_mult;            /* product of the MOD_HEALING_DONE_PERCENT auras (Focused Power, Unrelenting Assault) */
    float   heal_done_pos;             /* the largest positive one (the Power Word: Shield script reads only it) */
    float   heal_done_neg;             /* the strongest negative one (regeneration auras take only it) */
    float   cost_pct;                  /* sum of MOD_POWER_COST_SCHOOL_PCT (Power Infusion -20) */
    int32_t n_next_spell;              /* AF_NEXT_SPELL auras on the unit (0: the cost and spend scans are skipped) */
    /* ---- fleeing (ABI 11: AzerothCore's FleeingMovementGenerator) ---- */
    int32_t flee_on;                   /* 1 while a fear's flight is set up */
    int32_t flee_moving;               /* 1 while walking a leg to (flee_tx, flee_ty) */
    float   flee_tx, flee_ty;          /* the current leg's end point */
    int32_t flee_ms;                   /* until the next leg may start (travel time + 800-1500 ms pause, 100/200 ms retry) */
    int32_t flee_bad;                  /* legs in a row that were too short (_invalidPathsCount: from 5 on, random ways) */
    float   dispel_resist;             /* sum of MOD_DISPEL_RESIST on the unit (Pain Suppression 65; unit_recompute) */
    /* ---- the vanilla 1.12.1 rules (ABI 17; all neutral under wotlk335) ---- */
    float   school_done_mult[DUEL_N_SCHOOLS]; /* product of MOD_DAMAGE_PERCENT_DONE by school (Shadowform +15 shadow) */
    float   armor_flat;                /* flat armor from auras: Inner Fire +1813, Sunder Armor -450 per stack */
    float   dmg_done_flat;             /* flat physical damage done (Touch of Weakness -22): weapon TOTAL_VALUE */
    int32_t wand_spell;                /* the running auto-repeat spell (wand Shoot), -1 none */
    int32_t wand_target;               /* its target */
    int32_t wand_ms;                   /* ranged attack timer: until the next shot may fire (counts down always) */
    int32_t channel_tgt_aura;          /* the enemy aura a channel put on its target (Mind Flay), -1 none */
    int32_t channel_tgt;               /* that target */
};

struct SpellHit {                /* launch-time result: hit roll, crit roll, damage per effect */
    int32_t outcome;             /* OUT_*, -1 = not rolled (no hostile effect) */
    int32_t crit;
    uint32_t reached;            /* bit k: enemy effect k had the target in reach at launch */
    float   dmg[DUEL_MAX_EFFECTS];   /* damage per effect; EFF_HEAL: the healer's side of the heal (done modifiers) */
    int32_t combo;               /* combo points a finisher spent (scales effects and durations) */
    int32_t heal_crit;           /* ABI 10: the heal crit roll (rolled at launch, like the damage crit) */
    int32_t triggered;           /* a triggered spell (procs, periodic triggers): heal procs need SF2_NOT_A_PROC */
    float   backlash;            /* ABI 11: the first damage effect's hit before crit and resilience (GetHitDamage at
                                    OnHit: Shadow Word: Death's backlash) */
};

struct Proj {                    /* a spell in flight (Frostbolt, Ice Lance ...) */
    int16_t spell;
    int8_t  src, dst;
    int32_t land_ms;
    int32_t total_ms;
    int32_t born_tick;           /* flight starts with the first update after the launch */
    SpellHit hit;                /* AzerothCore rolls hit/crit and computes damage at launch */
};
#define DUEL_MAX_PROJ 16   /* spells in flight per env (the snapshot shows the first 8) */

struct Orb {                     /* arena Shadow Sight orb ("the eye") */
    float   x, y;
    int32_t active;
    int32_t timer_ms;            /* until it (re)appears; -1 never */
};

struct Env {
    Unit     u[DUEL_MAX_UNITS];
    int32_t  n_units;            /* 2 (duel), 4 or 6 (arena) */
    int32_t  arena;              /* team fight to the death (no duel flag, no 1 HP end) */
    int32_t  n_pillars;          /* arena pillars: line of sight and collision */
    float    pillar_x[DUEL_MAX_PILLARS], pillar_y[DUEL_MAX_PILLARS], pillar_r[DUEL_MAX_PILLARS];
    Orb      orbs[DUEL_N_ORBS];
    Proj     proj[DUEL_MAX_PROJ];
    int32_t  n_proj;
    uint64_t rng;
    int32_t  tick;
    int32_t  done;
    int32_t  winner;             /* -1 running, 0/1, 2 timeout, 3 double KO */
    int32_t  end_reason;         /* 0 running, 1 kill, 2 fled, 3 timeout, 4 double KO */
    int32_t  act[DUEL_MAX_UNITS][DUEL_N_ACT_ARENA]; /* last decision (arena: + target choice) */
    int32_t  bot[DUEL_MAX_UNITS];
    int32_t  cls[DUEL_MAX_UNITS];
    uint32_t debug;
    float    prev_potential[DUEL_MAX_UNITS];
    float    flag_x, flag_y;     /* duel flag (spawn midpoint) */
    int32_t  episode;
    uint64_t seed;
    int32_t  proc_depth;         /* > 0 while proc actions run (procs from procs) */
    int32_t  n_decisions;        /* decisions this episode (the health-history ring index) */
    int32_t  gates_open;         /* arena: the preparation is over (gate-open rules applied) */
    int32_t  bot_focus[2];       /* arena bots: each team's kill target (env slot, -1 none) */
    uint32_t aoe_sel;            /* ABI 11: the units an area spell with a target cap picked (bit = env slot) ... */
    int32_t  aoe_sel_on;         /* ... while it resolves (0 = no cap: every unit in reach) */
    /* ABI 17 input delay (DuelGlobals.session_latency_ms / 2 on the server_tick_ms grid): decisions wait here until
     * the world tick that would handle their packets (WorldSession::Update, World::UpdateSessions) */
    int32_t  pend_total;                         /* entries in all rings */
    int32_t  pend_n[DUEL_MAX_UNITS], pend_head[DUEL_MAX_UNITS];   /* one FIFO per unit (bots may lag more) */
    int32_t  pend_tick[DUEL_MAX_UNITS][DUEL_PEND_MAX];
    int32_t  pend_act[DUEL_MAX_UNITS][DUEL_PEND_MAX][DUEL_N_ACT_ARENA];
    /* ABI 17 bot cadence (DuelGlobals.bot_period_ms): the game time of each bot's next decision */
    int32_t  bot_next_ms[DUEL_MAX_UNITS];
    /* combat log ring (allocated only when recording) */
    DuelEvent* ev;
    int32_t  ev_head, ev_count;
};

struct DuelSim {
    DuelRuleset r;
    DuelConfig  cfg;
    Env*        envs;
    int32_t     obs_dim;
    int32_t     n_obs_auras;
    int16_t     obs_aura_def[DUEL_MAX_AURAS];   /* obs slot -> aura def */
    int16_t     aura_obs_slot[DUEL_MAX_AURAS];  /* aura def -> obs slot or -1 */
    int32_t     slot_of_spell[DUEL_MAX_CLASSES][DUEL_MAX_SPELLS]; /* spell -> slot per class, -1 */
    /* immunities a spell's own self auras grant (the CheckCasterAuras escape path, mechanics_v2 §3.6) */
    uint32_t    spell_imm_mech[DUEL_MAX_SPELLS];
    uint32_t    spell_imm_school[DUEL_MAX_SPELLS];
};

/* ---- RNG: per-env splitmix64 stream (same generator as RL_Surf) ---------- */
static inline uint64_t sm64(uint64_t* s) {
    uint64_t z = (*s += 0x9E3779B97F4A7C15ull);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
    return z ^ (z >> 31);
}
static inline float rng_u01(Env* e) { return (float)(sm64(&e->rng) >> 40) * (1.0f / 16777216.0f); }
static inline int32_t rng_int(Env* e, int32_t lo, int32_t hi) {     /* inclusive */
    if (hi <= lo) return lo;
    return lo + (int32_t)(sm64(&e->rng) % (uint64_t)(hi - lo + 1));
}
/* Draws only when the outcome is uncertain, like roll_chance_f callers in practice. */
static inline bool roll_pct(Env* e, float pct) {
    if (pct <= 0.0f) return false;
    if (pct >= 100.0f) return true;
    return rng_u01(e) * 100.0f < pct;
}

/* ---- geometry ------------------------------------------------------------ */
static inline float wrap_pi(float a) {
    while (a > DUEL_PI) a -= 2.0f * DUEL_PI;
    while (a < -DUEL_PI) a += 2.0f * DUEL_PI;
    return a;
}
static inline float unit_dist(const Unit& a, const Unit& b) {
    float dx = b.x - a.x, dy = b.y - a.y;
    return sqrtf(dx * dx + dy * dy);
}
static inline float bearing(const Unit& a, const Unit& b) { return atan2f(b.y - a.y, b.x - a.x); }
/* WoW HasInArc: is b inside the `arc`-wide cone centred on a's facing. */
static inline bool has_in_arc(const Unit& a, const Unit& b, float arc) {
    float d = wrap_pi(bearing(a, b) - a.facing);
    return d >= -arc * 0.5f && d <= arc * 0.5f;
}

static inline uint32_t spell_schools(const DuelSpellDef& sd) {
    return sd.school_mask ? sd.school_mask : (1u << sd.school);
}

/* ---- units and teams -------------------------------------------------------- */
static inline bool is_enemy(const Env* e, int a, int b) { return e->u[a].team != e->u[b].team; }
/* Unit i's target slot of env slot j (its frame, arena_frames), the self slot if j is out of range. */
static inline int target_slot_of(const Env* e, int i, int j) {
    if (j < 0 || j >= e->n_units) return DUEL_SLOT_SELF;
    int t = e->u[i].tinv[j];
    return t >= 0 ? t : DUEL_SLOT_SELF;
}
/* A random update order of the units. Two units draw one bit (the duel's order since ABI 1). */
static inline void unit_order(Env* e, int order[DUEL_MAX_UNITS]) {
    int n = e->n_units;
    if (n <= 2) {
        int f = (int)(sm64(&e->rng) & 1ull);
        order[0] = f;
        order[1] = 1 - f;
        return;
    }
    for (int i = 0; i < n; ++i) order[i] = i;
    for (int i = n - 1; i > 0; --i) {
        int j = (int)(sm64(&e->rng) % (uint64_t)(i + 1));
        int t = order[i]; order[i] = order[j]; order[j] = t;
    }
}

/* ---- arena pillars -------------------------------------------------------- */
/* Line of sight between two points: no pillar circle crosses the segment. */
static inline bool in_los(const Env* e, float ax, float ay, float bx, float by) {
    for (int k = 0; k < e->n_pillars; ++k) {
        float dx = bx - ax, dy = by - ay, px = e->pillar_x[k] - ax, py = e->pillar_y[k] - ay;
        float L2 = dx * dx + dy * dy;
        float t = L2 > 1e-6f ? (px * dx + py * dy) / L2 : 0.0f;
        t = t < 0.0f ? 0.0f : (t > 1.0f ? 1.0f : t);
        float qx = ax + t * dx - e->pillar_x[k], qy = ay + t * dy - e->pillar_y[k];
        if (qx * qx + qy * qy < e->pillar_r[k] * e->pillar_r[k]) return false;
    }
    return true;
}
static const float PILLAR_BODY = 0.5f;   /* a unit's body: it stays this far outside a pillar */
/* Push a point out of every pillar it is inside (units slide along the stone). */
static inline void pillar_push(const Env* e, float& x, float& y) {
    for (int k = 0; k < e->n_pillars; ++k) {
        float dx = x - e->pillar_x[k], dy = y - e->pillar_y[k];
        float r = e->pillar_r[k] + PILLAR_BODY, d = sqrtf(dx * dx + dy * dy);
        if (d >= r) continue;
        if (d < 1e-4f) { dx = 1.0f; dy = 0.0f; d = 1.0f; }
        x = e->pillar_x[k] + dx / d * r;
        y = e->pillar_y[k] + dy / d * r;
    }
}

/* ---- shared engine entry points ------------------------------------------ */
struct Ctx { DuelSim* s; Env* e; const DuelRuleset* r; };

/* engine.cpp */
void env_reset(DuelSim* s, Env* e, uint64_t seed);
void env_decide(DuelSim* s, Env* e, const int32_t* actions6);
void env_tick(DuelSim* s, Env* e);
void log_event(Env* e, int16_t type, int8_t src, int8_t dst, int16_t spell, int16_t aura,
               int32_t amount, int16_t outcome, int16_t flags, int32_t extra);
bool unit_alive(const Unit& u);
bool in_combat(const Ctx& c, const Unit& u);
void enter_combat(Ctx& c, int a, int b);
void arena_frames(Env* e);                 /* every unit's target slots (tslot / tinv) */
float damp_pct(const DuelSim* s, const Env* e);   /* the current dampening % (0: off, duel, preparation) */

/* combat.cpp */
int  try_cast(Ctx& c, int ui, int spell, bool dry_run);
/* try_cast without the timing checks (cast bar, cooldown, GCD): what a queued request would face */
int  try_cast_untimed(Ctx& c, int ui, int spell);
/* an enemy saw `caster` start the cooldown of `spell` (or reset it): update their cooldown trackers */
void observe_cooldown(Ctx& c, int caster, int spell);
bool cast_queue_executable(const Ctx& c, int ui, int spell);
bool cast_queueable(const Ctx& c, int ui, int spell);
void cast_update(Ctx& c, int ui, int32_t dt);
void cast_cancel(Ctx& c, int ui, int reason);
void wand_update(Ctx& c, int ui, int32_t dt);   /* ABI 17: the auto-repeat (wand) spell */
void wand_stop(Ctx& c, int ui);
void swing_update(Ctx& c, int ui, int32_t dt);
void auras_update(Ctx& c, int ui, int32_t dt);
void unit_recompute(Ctx& c, int ui);
int  aura_find(const Unit& u, int def, int caster);
void aura_remove_at(Ctx& c, int ui, int idx, bool expired);
int  aura_apply(Ctx& c, int src, int dst, int def, int spell, float computed0, bool from_proc);
void apply_passives(Ctx& c, int ui);
void proj_update(Ctx& c, int owner, int32_t dt);
void charge_arrive(Ctx& c, int ui);
float melee_reach(const Ctx& c, const Unit& a, const Unit& b);
bool in_melee_range(const Ctx& c, int ai, int bi);
bool spell_in_range(const Ctx& c, int ui, int spell, float extra);              /* at the current target */
bool spell_in_range_to(const Ctx& c, int ui, int ti, int spell, float extra);
bool fight_over(const Ctx& c);   /* duel: the first unit down ends it for everyone */
bool spell_enabled(const Unit& u, const DuelRuleset* r, int spell);
bool can_see(const Ctx& c, int observer, int target);
/* arena: can `ui` select `ti` as its target (itself, a living ally, a living enemy it sees or, when it sees none, any
 * living enemy) */
bool target_selectable(const Ctx& c, int ui, int ti);
/* does spell take `ti` as its explicit target by side (enemy / friend), SF2_FRIENDLY / SF2_ANY_TARGET */
bool spell_side_ok(const Ctx& c, int ui, int ti, int spell);
int  cast_permission(const Ctx& c, int ui, int spell);   /* FAIL_NONE or why CC / silence blocks it */
/* ABI 10: an absorb shield `def` (cast by `caster` with `spell`) on unit `ti` was removed by an enemy (used up by damage;
 * Phase 2b: dispelled or stolen, AURA_REMOVE_BY_ENEMY_SPELL): fires PE_SHIELD_BROKEN on the caster (Rapture) */
void shield_broken(Ctx& c, int ti, int def, int caster, int spell);
int  instant_aura_index(const Ctx& c, int ui, int spell); /* aura making this cast instant ("Fireball!"), -1 */
bool unit_loc(const Unit& u);               /* loss of control: stunned, feared, confused, pacified */
void break_stealth(Ctx& c, int ui, bool periodic = false);
void energy_regen(Ctx& c, int ui, int32_t dt);
void lockouts_update(Ctx& c, int ui, int32_t dt);
void orbs_update(Ctx& c, int32_t dt);
void fear_move(Ctx& c, int ui, float dt_s, float& mx, float& my);
/* ABI 11: the chance (0-100) that a dispel or steal removes aura `idx` of unit `ti` (Aura::CalcDispelChance) */
int  dispel_chance(const Ctx& c, int ti, int idx, bool offensive);
/* the env's arena wall and pillars: the last point before a collision on the way from (x0, y0) to (x1, y1), backed off
 * by CONTACT_DISTANCE (WorldObject::GetFirstCollisionPosition) */
void first_collision(const Ctx& c, float x0, float y0, float& x1, float& y1);
static inline bool mask_has(const uint64_t* m, int words, int i) {
    if (i < 0 || i >= words * 64) return false;
    return (m[i >> 6] >> (i & 63)) & 1ull;
}
static inline bool mask_empty(const uint64_t* m, int words) {
    for (int k = 0; k < words; ++k) if (m[k]) return false;
    return true;
}

/* obs.cpp */
void obs_init_layout(DuelSim* s);
void write_obs(DuelSim* s, Env* e, int agent, float* out);
void write_mask(DuelSim* s, Env* e, int agent, uint8_t* out);
void write_masks(DuelSim* s, Env* e, int agent, uint8_t* out);   /* duel: 1 row; arena: one per target slot */
int  units_of(const DuelSim* s);
int  team_size_of(const DuelSim* s);
int  act_width_of(const DuelSim* s);
int  mask_rows_of(const DuelSim* s);
int  obs_layout_text(const DuelSim* s, char* buf, int len);

/* bots.cpp */
void bot_action(DuelSim* s, Env* e, int agent, int bot, int32_t out[DUEL_N_ACT_ARENA]);

#endif
