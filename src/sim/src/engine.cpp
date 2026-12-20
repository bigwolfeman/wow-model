/* engine.cpp — env lifecycle, decisions, the tick loop, movement, regen,
 * rewards, and the exported C API. */
#include "internal.h"
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#ifdef _OPENMP
#include <omp.h>
#endif


bool unit_alive(const Unit& u) { return !(u.state & US_DEAD) && u.hp > 0.0f; }
int team_size_of(const DuelSim* s) { return s->cfg.team_size == 3 ? 3 : 2; }
int units_of(const DuelSim* s) { return s->cfg.mode == MODE_ARENA ? 2 * team_size_of(s) : 2; }
int act_width_of(const DuelSim* s) { return s->cfg.mode == MODE_ARENA ? DUEL_N_ACT_ARENA : DUEL_N_ACT; }
int mask_rows_of(const DuelSim* s) { return s->cfg.mode == MODE_ARENA ? DUEL_N_TARGETS : 1; }
bool in_combat(const Ctx& c, const Unit& u) { return u.combat_ms < c.r->g.combat_timeout_ms; }
void enter_combat(Ctx& c, int a, int b) {
    c.e->u[a].combat_ms = 0;
    c.e->u[b].combat_ms = 0;
}

/* Dampening (ABI 9, an arena option; not a 3.3.5a rule, chosen so that healer games end): from the gate opening on,
 * damp_start_pct, + damp_rate_pct every damp_step_s seconds, at most damp_max_pct (and 100). On a whole-tick clock,
 * so it is the same for every unit of the env at any moment. ABI 12: the rise waits damp_delay_s after the gate
 * (the first step lands at delay + step), and a match with a healer class in it starts at damp_start_healer_pct
 * (when > 0), as retail's schedules do. */
float damp_pct(const DuelSim* s, const Env* e) {
    const DuelConfig& cfg = s->cfg;
    if (!e->arena || !cfg.dampening) return 0.0f;
    int64_t since = (int64_t)e->tick * cfg.tick_ms - cfg.countdown_ms;
    if (since < 0) return 0.0f;   /* the preparation */
    float d = cfg.damp_start_pct;
    if (cfg.damp_start_healer_pct > 0.0f)
        for (int i = 0; i < e->n_units; ++i)
            if (s->r.classes[e->u[i].cls].healer) { d = cfg.damp_start_healer_pct; break; }
    int64_t step = (int64_t)(cfg.damp_step_s * 1000.0f + 0.5f);
    int64_t ramp = since - (int64_t)(cfg.damp_delay_s * 1000.0f + 0.5f);
    if (step > 0 && ramp >= 0) d += cfg.damp_rate_pct * (float)(ramp / step);
    float cap = cfg.damp_max_pct < 100.0f ? cfg.damp_max_pct : 100.0f;
    if (d > cap) d = cap;
    return d < 0.0f ? 0.0f : d;
}

/* Arena frames (ABI 9). Every unit lists the others in its own target slots: the enemies (slots 0-2), itself (3),
 * its allies (4-5). Enemies and allies are each ordered by class (ruleset order), units of one class by their place
 * in the gate formation, which is drawn at random every match (like the join order behind WoW's arena frames). So
 * neither the env slot nor the team shows in the order: a team swap or a permutation of the slots gives every unit
 * the same frame. Dead units keep their slot for the whole match. */
void arena_frames(Env* e) {
    for (int i = 0; i < e->n_units; ++i) {
        Unit& u = e->u[i];
        for (int t = 0; t < DUEL_N_TARGETS; ++t) u.tslot[t] = -1;
        for (int j = 0; j < DUEL_MAX_UNITS; ++j) u.tinv[j] = -1;
        int en[DUEL_MAX_UNITS], al[DUEL_MAX_UNITS], ne = 0, na = 0;
        for (int j = 0; j < e->n_units; ++j) {
            if (j == i) continue;
            int* lst = is_enemy(e, i, j) ? en : al;
            int& n = is_enemy(e, i, j) ? ne : na;
            int k = n++;   /* insertion sort by (class, formation place, slot) */
            while (k > 0) {
                const Unit& p = e->u[lst[k - 1]];
                const Unit& q = e->u[j];
                bool after = p.cls > q.cls || (p.cls == q.cls && (p.frame > q.frame || (p.frame == q.frame && lst[k - 1] > j)));
                if (!after) break;
                lst[k] = lst[k - 1];
                --k;
            }
            lst[k] = j;
        }
        for (int k = 0; k < ne && k < DUEL_N_ENEMY_SLOTS; ++k) u.tslot[k] = (int8_t)en[k];
        u.tslot[DUEL_SLOT_SELF] = (int8_t)i;
        for (int k = 0; k < na && k < DUEL_N_ALLY_SLOTS; ++k) u.tslot[DUEL_SLOT_ALLY0 + k] = (int8_t)al[k];
        for (int t = 0; t < DUEL_N_TARGETS; ++t)
            if (u.tslot[t] >= 0) u.tinv[u.tslot[t]] = (int8_t)t;
    }
}

void log_event(Env* e, int16_t type, int8_t src, int8_t dst, int16_t spell, int16_t aura,
               int32_t amount, int16_t outcome, int16_t flags, int32_t extra) {
    if (!e->ev) return;
    int idx;
    if (e->ev_count < DUEL_EVENT_RING) {
        idx = (e->ev_head + e->ev_count) % DUEL_EVENT_RING;
        e->ev_count++;
    } else {                                   /* full: overwrite the oldest */
        idx = e->ev_head;
        e->ev_head = (e->ev_head + 1) % DUEL_EVENT_RING;
    }
    DuelEvent& v = e->ev[idx];
    v.tick = e->tick;
    v.type = type;
    v.src = src;
    v.dst = dst;
    v.spell = spell;
    v.aura = aura;
    v.amount = amount;
    v.outcome = outcome;
    v.flags = flags;
    v.extra = extra;
}

/* ---- reset ------------------------------------------------------------------- */
static void clamp_arena(const DuelConfig& cfg, float& x, float& y) {
    float R = cfg.arena_radius;
    if (cfg.arena_shape == ARENA_SQUARE) {
        x = x < -R ? -R : (x > R ? R : x);
        y = y < -R ? -R : (y > R ? R : y);
    } else {
        float r = sqrtf(x * x + y * y);
        if (r > R) { x *= R / r; y *= R / r; }
    }
}

static void unit_init(DuelSim* s, Env* e, int i) {
    Unit& u = e->u[i];
    memset(&u, 0, sizeof(u));
    u.cls = e->cls[i];
    const DuelClassDef& k = s->r.classes[u.cls];
    u.max_hp = u.hp = k.max_hp;
    u.max_power = k.max_power;
    u.power = k.start_power;
    u.cast_spell = -1;
    u.n_queue = 0;
    u.combat_ms = FAR_MS;
    u.fsr_ms = FAR_MS;
    u.speed_mult = 1.0f;
    u.slow_mult = 1.0f;
    u.stance = -1;
    u.next_swing = -1;
    u.channel_aura = -1;
    u.swing_time_mult = 1.0f;
    u.cast_time_mult = 1.0f;
    u.energy_regen_mult = 1.0f;
    u.armor_mult = 1.0f;
    u.rage_taken_mult = 1.0f;
    u.free_cast = -1;
    u.heal_done_mult = 1.0f;
    for (int s2 = 0; s2 < DUEL_N_SCHOOLS; ++s2) u.dmg_taken_all[s2] = 1.0f;
    for (int s2 = 0; s2 < DUEL_N_SCHOOLS; ++s2) u.school_done_mult[s2] = 1.0f;   /* ABI 17 */
    u.wand_spell = -1;
    u.wand_target = -1;
    u.channel_tgt_aura = -1;
    u.channel_tgt = -1;
}

static void env_reset_finish(DuelSim* s, Env* e);
static void arena_spawn(DuelSim* s, Env* e);

static void env_reset_episode(DuelSim* s, Env* e) {
    const DuelConfig& cfg = s->cfg;
    e->tick = 0;
    e->done = 0;
    e->winner = -1;
    e->end_reason = 0;
    e->n_proj = 0;
    e->pend_total = 0;      /* ABI 17: decisions in flight belong to the old episode */
    for (int i = 0; i < DUEL_MAX_UNITS; ++i) {
        e->pend_n[i] = 0;
        e->pend_head[i] = 0;
        e->bot_next_ms[i] = 0;
    }
    e->episode++;
    e->arena = cfg.mode == MODE_ARENA;
    e->n_units = units_of(s);
    e->n_pillars = 0;
    e->bot_focus[0] = e->bot_focus[1] = -1;
    const int ts = e->arena ? e->n_units / 2 : 1;
    for (int i = 0; i < e->n_units; ++i) {
        unit_init(s, e, i);
        e->act[i][0] = 0;
        e->act[i][1] = MV_NONE;
        e->act[i][2] = FC_KEEP;
        e->act[i][3] = 0;
        e->prev_potential[i] = 0.0f;
        Unit& u = e->u[i];
        u.team = e->n_units == 2 ? i : i / ts;           /* duel: 0 v 1; arena: [0, ts) v [ts, 2 ts) */
        u.target = e->n_units == 2 ? 1 - i : (u.team == 0 ? ts : 0);   /* arena: set again after the frames */
        u.victim = u.target;
        u.cast_target = u.target;
        u.combo_target = u.target;
        u.charge_target = u.target;
    }
    if (e->arena) {
        arena_spawn(s, e);
        return;
    }
    arena_frames(e);   /* a duel: the opponent, then itself (unused by the duel's own code paths) */
    float d = cfg.spawn_dist_min + (cfg.spawn_dist_max - cfg.spawn_dist_min) * rng_u01(e);
    float half = 0.5f * d;
    float phi = rng_u01(e) * 2.0f * DUEL_PI;
    float lim = cfg.arena_radius - half - 1.0f;
    if (lim < 0.0f) lim = 0.0f;
    float mx, my;
    if (cfg.arena_shape == ARENA_SQUARE) {
        mx = (2.0f * rng_u01(e) - 1.0f) * lim;
        my = (2.0f * rng_u01(e) - 1.0f) * lim;
    } else {
        float rr = lim * sqrtf(rng_u01(e));
        float th = rng_u01(e) * 2.0f * DUEL_PI;
        mx = rr * cosf(th);
        my = rr * sinf(th);
    }
    Unit& a = e->u[0];
    Unit& b = e->u[1];
    a.x = mx - half * cosf(phi);
    a.y = my - half * sinf(phi);
    b.x = mx + half * cosf(phi);
    b.y = my + half * sinf(phi);
    clamp_arena(cfg, a.x, a.y);
    clamp_arena(cfg, b.x, b.y);
    e->flag_x = 0.5f * (a.x + b.x);
    e->flag_y = 0.5f * (a.y + b.y);
    /* Shadow Sight orbs: on both sides of the duel flag, across the line between the duellists */
    for (int o = 0; o < DUEL_N_ORBS; ++o) {
        float side = o == 0 ? 1.0f : -1.0f;
        float ox = e->flag_x + side * cfg.orb_dist * cosf(phi + 0.5f * DUEL_PI);
        float oy = e->flag_y + side * cfg.orb_dist * sinf(phi + 0.5f * DUEL_PI);
        clamp_arena(cfg, ox, oy);
        e->orbs[o].x = ox;
        e->orbs[o].y = oy;
        e->orbs[o].active = 0;
        /* arena: the orbs appear orb_spawn_ms after the gates open (mechanics_v2 §2.1) */
        e->orbs[o].timer_ms = (cfg.orb_spawn_ms > 0 && s->r.g.orb_aura >= 0) ? cfg.countdown_ms + cfg.orb_spawn_ms : -1;
    }
    if (cfg.spawn_facing == 1) {
        a.facing = bearing(a, b);
        b.facing = bearing(b, a);
    } else {
        a.facing = wrap_pi(rng_u01(e) * 2.0f * DUEL_PI);
        b.facing = wrap_pi(rng_u01(e) * 2.0f * DUEL_PI);
    }
    env_reset_finish(s, e);
}

static void env_reset_finish(DuelSim* s, Env* e) {
    Ctx c{s, e, &s->r};
    const DuelConfig& cfg = s->cfg;
    for (int i = 0; i < e->n_units; ++i) {
        apply_passives(c, i);
        unit_recompute(c, i);
    }
    /* Training randomization (OpenAI Five's randomized initial state): stronger or weaker units and cooldowns
     * already used, so the policy meets fights it would otherwise never see (a one-sided matchup is
     * sometimes close, a fight without the trinket). Evaluation keeps both at 0. The RNG is only drawn when
     * they are on, so the default game is unchanged. */
    if (cfg.rand_stat_pct > 0.0f || cfg.rand_cd_prob > 0.0f || cfg.rand_hp_bonus_pct > 0.0f) {
        for (int i = 0; i < e->n_units; ++i) {
            Unit& u = e->u[i];
            if (cfg.rand_stat_pct > 0.0f) {
                float p = cfg.rand_stat_pct;
                u.max_hp *= 1.0f + p * (2.0f * rng_u01(e) - 1.0f);
                u.hp = u.max_hp;
                u.rand_dmg_pct = 100.0f * p * (2.0f * rng_u01(e) - 1.0f);
            }
            if (cfg.rand_hp_bonus_pct > 0.0f) {   /* ABI 14: + U(0, p) % max health */
                u.max_hp *= 1.0f + cfg.rand_hp_bonus_pct / 100.0f * rng_u01(e);
                u.hp = u.max_hp;
            }
            if (cfg.rand_cd_prob > 0.0f) {
                const DuelClassDef& k = s->r.classes[u.cls];
                for (int j = 0; j < k.n_slots; ++j) {
                    int sp = k.slots[j];
                    int32_t cd = s->r.spells[sp].cooldown_ms;
                    if (cd >= 30000 && rng_u01(e) < cfg.rand_cd_prob) u.cd_ms[sp] = rng_int(e, 1, cd);
                }
            }
            unit_recompute(c, i);
        }
    }
    /* ABI 14: a team's healer immune to all damage for the match (one draw per team that has a healer). The team can
     * only lose by another member's death (or the time limit), and the enemies can only crowd-control the healer. */
    if (e->arena && cfg.rand_healer_immune_prob > 0.0f)
        for (int t = 0; t < 2; ++t) {
            bool has = false;
            for (int i = 0; i < e->n_units; ++i) has |= e->u[i].team == t && s->r.classes[e->u[i].cls].healer != 0;
            if (!has || rng_u01(e) >= cfg.rand_healer_immune_prob) continue;
            for (int i = 0; i < e->n_units; ++i)
                if (e->u[i].team == t && s->r.classes[e->u[i].cls].healer) {
                    e->u[i].match_immune = 1;
                    unit_recompute(c, i);
                }
        }
    for (int i = 0; i < e->n_units; ++i) {
        Unit& u = e->u[i];
        float h = u.max_hp > 0.0f ? u.hp / u.max_hp : 0.0f;
        for (int k = 0; k < DUEL_HP_HIST; ++k) u.hp_hist[k] = h;
        for (int j = 0; j < e->n_units; ++j)   /* the start: everyone sees everyone (no one is stealthed yet) */
            if (j != i && can_see(c, i, j)) {
                const Unit& o = e->u[j];
                u.seen_x[j] = o.x; u.seen_y[j] = o.y; u.seen_ok[j] = 1; u.seen_ms[j] = 0;
                u.seen_hp[j] = o.max_hp > 0.0f ? o.hp / o.max_hp : 0.0f;
            }
    }
    /* ABI 17, vanilla: the 2 s regen timer of each player runs from its login, not from the duel start: a random
     * phase (only drawn under RF_REGEN_TICKS) */
    if ((s->r.g.rule_flags & RF_REGEN_TICKS) && s->r.g.regen_tick_ms > cfg.tick_ms)
        for (int i = 0; i < e->n_units; ++i)
            e->u[i].regen_ms = rng_int(e, 0, s->r.g.regen_tick_ms / cfg.tick_ms - 1) * cfg.tick_ms;
    e->n_decisions = 0;
    e->gates_open = 0;
    e->ev_head = 0;
    e->ev_count = 0;
}

/* The arena gates open (Battleground::StartingEventOpenDoors, docs/research/mechanics_v2.md 2.1): ResetAllPowers
 * (full health and mana, full energy, rage 0) and every positive, non-permanent aura with 30 s or less left is
 * removed. Stealth is permanent and stays, so a rogue may stealth in the preparation; Sprint, Vanish's buff,
 * Icy Veins or Evasion cast before the gates do not carry into the fight. */
static void arena_gates_open(Ctx& c) {
    Env* e = c.e;
    for (int i = 0; i < e->n_units; ++i) {
        Unit& u = e->u[i];
        if (!unit_alive(u)) continue;
        for (int k = u.n_auras - 1; k >= 0; --k) {
            const AuraInst& a = u.auras[k];
            if (a.def < 0) continue;
            const DuelAuraDef& ad = c.r->auras[a.def];
            if ((ad.flags & AF_DEBUFF) || a.remaining_ms < 0 || a.remaining_ms > 30000) continue;
            aura_remove_at(c, i, k, false);
        }
        const DuelClassDef& k = c.r->classes[u.cls];
        u.hp = u.max_hp;
        u.power = k.power_type == POWER_RAGE ? 0.0f : u.max_power;
        unit_recompute(c, i);
    }
}

/* Arena: the teams start at two gates arena_start_dist apart across the centre, each in a line of up to three
 * (3 yd apart), facing the other gate; the Shadow Sight orbs lie on the cross axis (like the arena's buff spots).
 * AzerothCore teleports every member to the team's one start position (BattlegroundMgr.cpp:650-660,
 * SendToBattleground -> GetTeamStartPosition; battleground_template has one per team, BattlegroundMgr.cpp:453-454),
 * and the players spread out during the preparation; the line stands for that. Who stands where is random per team
 * and match: a fixed layout would be symmetric only under a mirror image, a policy with a handedness would favour one
 * team, and the place also orders units of one class in the target frames (arena_frames). */
static void arena_spawn(DuelSim* s, Env* e) {
    const DuelConfig& cfg = s->cfg;
    float D = cfg.arena_start_dist > 0.0f ? cfg.arena_start_dist : 40.0f;
    float phi = rng_u01(e) * 2.0f * DUEL_PI;
    float ax = cosf(phi), ay = sinf(phi), px = -ay, py = ax;
    const int ts = e->n_units / 2;
    int place[2][DUEL_MAX_TEAM];
    for (int t = 0; t < 2; ++t) {   /* a random order per team (Fisher-Yates) */
        for (int k = 0; k < ts; ++k) place[t][k] = k;
        for (int k = ts - 1; k > 0; --k) {
            int j = (int)(sm64(&e->rng) % (uint64_t)(k + 1));
            int x = place[t][k]; place[t][k] = place[t][j]; place[t][j] = x;
        }
    }
    for (int i = 0; i < e->n_units; ++i) {
        Unit& u = e->u[i];
        float side = u.team == 0 ? -1.0f : 1.0f;
        u.frame = place[u.team][i - u.team * ts];
        float lat = ((float)u.frame - 0.5f * (float)(ts - 1)) * 3.0f + (rng_u01(e) - 0.5f);
        float fwd = (rng_u01(e) - 0.5f) * 2.0f;
        u.x = side * 0.5f * D * ax + lat * px + fwd * ax;
        u.y = side * 0.5f * D * ay + lat * py + fwd * ay;
        clamp_arena(cfg, u.x, u.y);
        u.spawn_x = u.x;
        u.spawn_y = u.y;
        u.facing = wrap_pi(atan2f(-side * ay, -side * ax));
    }
    arena_frames(e);
    for (int i = 0; i < e->n_units; ++i) {   /* everyone starts on the first enemy of its frame */
        Unit& u = e->u[i];
        u.target = u.victim = u.cast_target = u.combo_target = u.charge_target = u.tslot[0];
    }
    e->flag_x = 0.0f;
    e->flag_y = 0.0f;
    int np = cfg.arena_pillars < 0 ? 0 : (cfg.arena_pillars > DUEL_MAX_PILLARS ? DUEL_MAX_PILLARS : cfg.arena_pillars);
    for (int k = 0; k < np; ++k) {   /* between the gates and the orbs: diagonals of the gates' axis */
        float a = phi + 0.25f * DUEL_PI + 0.5f * DUEL_PI * (float)k;
        e->pillar_x[k] = cfg.pillar_dist * cosf(a);
        e->pillar_y[k] = cfg.pillar_dist * sinf(a);
        e->pillar_r[k] = cfg.pillar_radius > 0.0f ? cfg.pillar_radius : 2.5f;
    }
    e->n_pillars = np;
    for (int o = 0; o < DUEL_N_ORBS; ++o) {
        float sd = o == 0 ? 1.0f : -1.0f;
        float ox = sd * cfg.orb_dist * px, oy = sd * cfg.orb_dist * py;
        clamp_arena(cfg, ox, oy);
        e->orbs[o].x = ox;
        e->orbs[o].y = oy;
        e->orbs[o].active = 0;
        e->orbs[o].timer_ms = (cfg.orb_spawn_ms > 0 && s->r.g.orb_aura >= 0) ? cfg.countdown_ms + cfg.orb_spawn_ms : -1;
    }
    env_reset_finish(s, e);
}

static void env_seed(Env* e, uint64_t seed) {
    uint64_t t = seed;
    e->rng = sm64(&t) | 1ull;
    e->seed = seed;
    e->episode = 0;
}

/* ---- arena orbs, fear movement ------------------------------------------------------ */
/* Shadow Sight orbs (arena buff objects): appear orb_spawn_ms into the duel; the first living unit
 * within orb_radius takes it and gets the orb aura; a taken orb returns after orb_respawn_ms. */
void orbs_update(Ctx& c, int32_t dt) {
    Env* e = c.e;
    const DuelConfig& cfg = c.s->cfg;
    int aura = c.r->g.orb_aura;
    if (aura < 0 || aura >= c.r->n_auras) return;
    for (int o = 0; o < DUEL_N_ORBS; ++o) {
        Orb& b = e->orbs[o];
        if (!b.active) {
            if (b.timer_ms < 0) continue;
            b.timer_ms -= dt;
            if (b.timer_ms > 0) continue;
            b.timer_ms = 0;
            b.active = 1;
            log_event(e, EV_ORB, -1, -1, -1, (int16_t)aura, 1, 0, 0, o);
        }
        int order[DUEL_MAX_UNITS];
        unit_order(e, order);   /* several in reach: no slot favoured */
        for (int k = 0; k < e->n_units; ++k) {
            int i = order[k];
            Unit& u = e->u[i];
            if (!unit_alive(u)) continue;
            float dx = u.x - b.x, dy = u.y - b.y;
            if (dx * dx + dy * dy > c.r->g.orb_radius * c.r->g.orb_radius) continue;
            b.active = 0;
            b.timer_ms = cfg.orb_respawn_ms > 0 ? cfg.orb_respawn_ms : -1;
            log_event(e, EV_ORB, (int8_t)i, (int8_t)i, -1, (int16_t)aura, 0, 0, 0, o);
            aura_apply(c, i, i, aura, -1, 0.0f, false);
            break;
        }
    }
}

/* Feared (ABI 11): AzerothCore's FleeingMovementGenerator, legs of straight flight away from the fear's caster with pauses
 * (flee_point, flee_leg). Confused (Polymorph, Blind): ConfusedMovementGenerator, a slow wander in a small box. */
static int fear_source(const Ctx& c, int i) {
    const Unit& u = c.e->u[i];
    for (int a = 0; a < u.n_auras; ++a) {
        if (u.auras[a].def < 0 || u.auras[a].caster == i) continue;
        const DuelAuraDef& ad = c.r->auras[u.auras[a].def];
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_FEAR) return u.auras[a].caster;
    }
    return u.victim >= 0 ? u.victim : 1 - i;
}

/* WorldObject::GetFirstCollisionPosition for the arena: the way from (x0, y0) to (x1, y1) stops at the first pillar (a
 * unit's body stays PILLAR_BODY outside the stone) or at the arena wall, backed off by CONTACT_DISTANCE (0.5 yd). */
void first_collision(const Ctx& c, float x0, float y0, float& x1, float& y1) {
    const Env* e = c.e;
    const DuelConfig& cfg = c.s->cfg;
    float dx = x1 - x0, dy = y1 - y0, L = sqrtf(dx * dx + dy * dy);
    if (L < 1e-6f) return;
    float ux = dx / L, uy = dy / L, t = L;
    for (int k = 0; k < e->n_pillars; ++k) {
        float fx = x0 - e->pillar_x[k], fy = y0 - e->pillar_y[k];
        float R = e->pillar_r[k] + PILLAR_BODY;
        float b = fx * ux + fy * uy, cc = fx * fx + fy * fy - R * R;
        if (cc <= 0.0f) continue;   /* touching it already (pillar_push keeps units outside) */
        float disc = b * b - cc;
        if (disc < 0.0f) continue;
        float h = -b - sqrtf(disc);
        if (h >= 0.0f && h < t) t = h;
    }
    float R = cfg.arena_radius;
    if (cfg.arena_shape == ARENA_SQUARE) {
        if (ux > 1e-6f) t = fminf(t, (R - x0) / ux);
        if (ux < -1e-6f) t = fminf(t, (-R - x0) / ux);
        if (uy > 1e-6f) t = fminf(t, (R - y0) / uy);
        if (uy < -1e-6f) t = fminf(t, (-R - y0) / uy);
    } else {
        float b = x0 * ux + y0 * uy, cc = x0 * x0 + y0 * y0 - R * R;
        float disc = b * b - cc;
        if (disc >= 0.0f) {
            float h = -b + sqrtf(disc);   /* where the way leaves the circle */
            if (h < t) t = h;
        }
    }
    if (t < L) t = fmaxf(0.0f, t - 0.5f);   /* CONTACT_DISTANCE short of the obstacle */
    x1 = x0 + ux * t;
    y1 = y0 + uy * t;
}

static inline float frand_e(Env* e, float lo, float hi) { return lo + (hi - lo) * rng_u01(e); }

/* FleeingMovementGenerator::GetPoint (AzerothCore): away from the fear's caster while it is within 28 yd (0.4-1.3 x the
 * missing distance, +-22.5 degrees), any direction 9-18 yd between 28 and 43 yd, and beyond 43 yd 6-15 yd at the angle
 * -casterAngle +-45 degrees (AzerothCore negates the angle there). After five legs in a row too short to walk, the caster
 * is ignored and the way is random. The point is moved back to the first collision. */
static void flee_point(Ctx& c, int i, float& px, float& py) {
    Unit& u = c.e->u[i];
    int src = fear_source(c, i);
    float cd = 0.0f, ca;
    if (u.flee_bad < 5 && src >= 0 && src < c.e->n_units && src != i) {
        const Unit& f = c.e->u[src];
        cd = unit_dist(f, u);
        ca = cd > 0.2f ? atan2f(u.y - f.y, u.x - f.x) : frand_e(c.e, 0.0f, 2.0f * DUEL_PI);
    } else {
        ca = frand_e(c.e, 0.0f, 2.0f * DUEL_PI);
    }
    float d, a;
    if (cd < 28.0f) {
        d = frand_e(c.e, 0.4f, 1.3f) * (28.0f - cd);
        a = ca + frand_e(c.e, -DUEL_PI / 8.0f, DUEL_PI / 8.0f);
    } else if (cd > 43.0f) {
        d = frand_e(c.e, 0.4f, 1.0f) * (43.0f - 28.0f);
        a = -ca + frand_e(c.e, -DUEL_PI / 4.0f, DUEL_PI / 4.0f);
    } else {
        d = frand_e(c.e, 0.6f, 1.2f) * (43.0f - 28.0f);
        a = frand_e(c.e, 0.0f, 2.0f * DUEL_PI);
    }
    px = u.x + cosf(a) * d;
    py = u.y + sinf(a) * d;
    first_collision(c, u.x, u.y, px, py);
}

/* FleeingMovementGenerator::SetTargetLocation: a new leg to GetPoint's point (a path of at most 30 yd); one shorter than
 * 2 yd is retried in 100 ms; a leg walked takes its travel time plus a 0.8-1.5 s pause before the next one. */
static void flee_leg(Ctx& c, int i, float speed) {
    Unit& u = c.e->u[i];
    float px, py;
    flee_point(c, i, px, py);
    if (c.e->n_pillars && !in_los(c.e, u.x, u.y, px, py)) { u.flee_ms = 200; return; }
    float dx = px - u.x, dy = py - u.y, L = sqrtf(dx * dx + dy * dy);
    if (L > 30.0f) { px = u.x + dx / L * 30.0f; py = u.y + dy / L * 30.0f; L = 30.0f; }   /* SetPathLengthLimit(30) */
    if (L < 2.0f) { u.flee_bad++; u.flee_ms = 100; return; }                            /* MIN_PATH_LENGTH */
    u.flee_bad = 0;
    u.flee_tx = px;
    u.flee_ty = py;
    u.flee_moving = 1;
    int32_t travel = speed > 0.0f ? (int32_t)(L / speed * 1000.0f) : 0;
    u.flee_ms = travel + rng_int(c.e, 800, 1500);
}

void fear_move(Ctx& c, int i, float dt_s, float& mx, float& my) {
    Unit& u = c.e->u[i];
    const DuelGlobals& g = c.r->g;
    int32_t dt = (int32_t)(dt_s * 1000.0f + 0.5f);
    bool feared = (u.state & US_FEARED) != 0;
    if (feared) {
        /* ABI 11: FleeingMovementGenerator. move_unit calls this only while the unit can move (not rooted or stunned:
         * the generator's interrupt, during which its timer stands still) */
        float sp = c.r->classes[u.cls].speed * u.speed_mult * (g.fear_speed_mult > 0.0f ? g.fear_speed_mult : 1.0f);
        mx = my = 0.0f;
        if (!u.flee_on) {   /* DoInitialize: StopMoving, SetTargetLocation at once */
            u.flee_on = 1;
            u.flee_bad = 0;
            u.flee_moving = 0;
            u.flee_ms = 0;
        } else if (u.flee_ms > 0) {
            u.flee_ms -= dt;
        }
        if (!u.flee_moving && u.flee_ms <= 0) flee_leg(c, i, sp);
        if (!u.flee_moving) return;
        float dx = u.flee_tx - u.x, dy = u.flee_ty - u.y, d = sqrtf(dx * dx + dy * dy);
        float step = sp * dt_s;
        if (step >= d) { step = d; u.flee_moving = 0; }   /* the leg's end: the pause runs out the timer */
        if (d > 1e-6f) { mx = dx / d * step; my = dy / d * step; }
        return;
    }
    if (!feared) {
        /* ConfusedMovementGenerator: waypoints in a 4x4 yd box around where the confuse began, walked at
         * walk speed (slows apply), with a 0.6-1.2 s pause at each one (mechanics_v2 §3.4) */
        if (!u.conf_on) { u.conf_on = 1; u.conf_ox = u.x; u.conf_oy = u.y; u.conf_tx = u.x; u.conf_ty = u.y; u.fear_turn_ms = 0; }
        mx = my = 0.0f;
        float dx = u.conf_tx - u.x, dy = u.conf_ty - u.y, d = sqrtf(dx * dx + dy * dy);
        if (d > 0.05f) {
            float step = g.confuse_speed * u.slow_mult * dt_s;   /* walk speed: slows only */
            if (step > d) step = d;
            mx = dx / d * step;
            my = dy / d * step;
            if (step >= d) u.fear_turn_ms = rng_int(c.e, 600, 1200);   /* arrived: pause */
            return;
        }
        u.fear_turn_ms -= dt;
        if (u.fear_turn_ms <= 0) {
            u.conf_tx = u.conf_ox + 4.0f * rng_u01(c.e) - 2.0f;
            u.conf_ty = u.conf_oy + 4.0f * rng_u01(c.e) - 2.0f;
        }
        return;
    }
}

/* ---- decisions ------------------------------------------------------------------ */
static void apply_facing(Ctx& c, int i) {
    Unit& u = c.e->u[i];
    int ti = u.target;
    if (ti < 0 || ti == i) return;
    const Unit& t = c.e->u[ti];
    float tx = t.x, ty = t.y;
    if (!can_see(c, i, ti)) {   /* an undetected (stealthed) enemy: turn to (or from) where it was last seen */
        if (!u.seen_ok[ti]) return;
        tx = u.seen_x[ti];
        ty = u.seen_y[ti];
        if ((tx - u.x) * (tx - u.x) + (ty - u.y) * (ty - u.y) < 0.01f) return;
    }
    float b = atan2f(ty - u.y, tx - u.x);
    if (u.face_mode == FC_TARGET) u.facing = b;
    else if (u.face_mode == FC_AWAY) u.facing = wrap_pi(b + DUEL_PI);
}

static inline int clampi(int v, int lo, int hi) { return v < lo ? lo : (v > hi ? hi : v); }

static void apply_decision(Ctx& c, int i, const int32_t* a) {
    Env* e = c.e;
    Unit& u = e->u[i];
    int ability = clampi(a[0], 0, DUEL_MAX_SLOTS);
    int mv = clampi(a[1], 0, DUEL_N_MOVE - 1);
    int fc = clampi(a[2], 0, DUEL_N_FACE - 1);
    e->act[i][0] = ability;
    e->act[i][1] = mv;
    e->act[i][2] = fc;
    if (e->arena) {
        /* the target slot of the unit's frame; a slot that cannot be selected (absent, dead, unseen) keeps the
         * current target, as a click on nothing would */
        int want = clampi(a[3], 0, DUEL_N_TARGETS - 1);
        e->act[i][3] = want;
        int t = u.tslot[want];
        if (t >= 0 && unit_alive(u) && target_selectable(c, i, t)) {
            u.target = t;
            if (is_enemy(e, i, t)) u.victim = t;   /* the auto attack follows a new hostile target */
        }
    }
    if (!unit_alive(u)) return;
    u.face_mode = fc;
    u.move_dir = mv;
    bool loc = unit_loc(u);   /* stunned, feared, confused, pacified: no control of the character */
    /* Order inside a decision: turn, move, then the cast request (mouse-turn is instant). */
    if (!loc && !u.charging) apply_facing(c, i);
    bool moving = mv != MV_NONE && !(u.state & US_ROOTED) && !loc && !u.charging;
    if (moving && u.cast_spell >= 0) cast_cancel(c, i, FAIL_INTERRUPTED_MOVE);   /* moving cancels a cast */
    if (ability > 0) {
        const DuelClassDef& k = c.r->classes[u.cls];
        int slot = ability - 1;
        if (slot < k.n_slots) {
            int spell = k.slots[slot];
            int perm = loc ? cast_permission(c, i, spell) : FAIL_NONE;
            if (perm != FAIL_NONE) {
                log_event(e, EV_CAST_FAIL, (int8_t)i, (int8_t)u.target, (int16_t)spell, -1, 0, 0, 0, perm);
                return;
            }
            if (cast_queueable(c, i, spell)) {
                u.queue_target[u.n_queue] = (int8_t)u.target;
                u.queue[u.n_queue++] = (int16_t)spell;
                log_event(e, EV_QUEUE, (int8_t)i, (int8_t)u.target, (int16_t)spell, -1, 0, 0, 0,
                          u.cast_spell >= 0 ? FAIL_CASTING : FAIL_GCD);
            } else {
                /* Spell::prepare (Spell.cpp:3667-3679): no cast-time spell while moving.
                 * A cast that succeeds here leaves pending requests alone, as in AzerothCore. */
                bool timed = c.r->spells[spell].cast_ms > 0 && instant_aura_index(c, i, spell) < 0;   /* m_casttime */
                int fail = (moving && timed) ? FAIL_MOVING : try_cast(c, i, spell, false);
                if (fail != FAIL_NONE)
                    log_event(e, EV_CAST_FAIL, (int8_t)i, (int8_t)u.target, (int16_t)spell, -1, 0, 0, 0, fail);
            }
        }
    }
}

/* ABI 17: the tick at which a decision made now takes effect: now + input_delay_ms, up to the next server_tick_ms grid
 * point (WORLD_SLEEP_CONST, WorldRunnable.cpp:32: each world loop handles the packets that arrived meanwhile) */
static int64_t decision_due_tick(const DuelSim* s, const Env* e, int32_t extra_ms) {
    const DuelGlobals& g = s->r.g;
    const int64_t tm = s->cfg.tick_ms;
    if (g.input_delay_ms <= 0 && g.server_tick_ms <= 0 && extra_ms <= 0) return (int64_t)e->tick;
    int64_t ms = (int64_t)e->tick * tm + (g.input_delay_ms > 0 ? g.input_delay_ms : 0) + extra_ms;
    if (g.server_tick_ms > 0) ms = (ms + g.server_tick_ms - 1) / g.server_tick_ms * g.server_tick_ms;
    return (ms + tm - 1) / tm;
}

void env_decide(DuelSim* s, Env* e, const int32_t* actions) {
    Ctx c{s, e, &s->r};
    const int A = act_width_of(s);
    /* the observation's health history: each unit's health at every decision (a ring of DUEL_HP_HIST) */
    for (int i = 0; i < e->n_units; ++i) {
        const Unit& h = e->u[i];
        e->u[i].hp_hist[e->n_decisions % DUEL_HP_HIST] = h.max_hp > 0.0f ? h.hp / h.max_hp : 0.0f;
    }
    e->n_decisions++;
    if (e->arena && !e->gates_open && (int64_t)e->tick * s->cfg.tick_ms >= s->cfg.countdown_ms) {
        arena_gates_open(c);   /* before this decision's requests: a buff cast at the gate stays */
        e->gates_open = 1;
    }
    int32_t act[DUEL_MAX_UNITS][DUEL_N_ACT_ARENA];
    bool skip[DUEL_MAX_UNITS] = {};
    const int32_t bp = s->r.g.bot_period_ms;
    const int64_t now_ms = (int64_t)e->tick * s->cfg.tick_ms;
    for (int i = 0; i < e->n_units; ++i) {
        act[i][3] = e->arena ? target_slot_of(e, i, e->u[i].target) : 0;
        if (e->bot[i] != BOT_NONE) {
            /* ABI 17: a bot decides once per bot_period_ms of game time (a fixed grid), so its reaction speed does not
             * follow the policy's decision rate; between its decisions it sends nothing and its held input stays */
            if (bp > 0 && now_ms < e->bot_next_ms[i]) {
                skip[i] = true;
                continue;
            }
            if (bp > 0) e->bot_next_ms[i] = (int32_t)((now_ms / bp + 1) * bp);
            bot_action(s, e, i, e->bot[i], act[i]);
        } else if (actions) {
            for (int k = 0; k < A; ++k) act[i][k] = actions[i * A + k];
        } else {
            act[i][0] = 0;                    /* no new input: keep held move/face/target */
            act[i][1] = e->act[i][1];
            act[i][2] = e->act[i][2];
        }
    }
    /* ABI 17 input delay: the decision's packets reach the server input_delay_ms later and are handled at the next
     * world tick (server_tick_ms grid). Without either it applies at once, as before. */
    const int64_t due = decision_due_tick(s, e, 0);
    const int64_t due_bot = s->r.g.bot_reaction_ms > 0 ? decision_due_tick(s, e, s->r.g.bot_reaction_ms) : due;
    bool queue = e->pend_total > 0;
    for (int i = 0; i < e->n_units && !queue; ++i)
        queue = skip[i] || (e->bot[i] != BOT_NONE ? due_bot : due) > (int64_t)e->tick;
    if (queue) {   /* each unit's decision joins its own FIFO; apply_pending hands it over when it is due */
        for (int i = 0; i < e->n_units; ++i) {
            if (skip[i]) continue;
            const int slot = (e->pend_head[i] + e->pend_n[i]) % DUEL_PEND_MAX;
            e->pend_tick[i][slot] = (int32_t)(e->bot[i] != BOT_NONE ? due_bot : due);
            memcpy(e->pend_act[i][slot], act[i], sizeof act[i]);
            e->pend_n[i]++;
            e->pend_total++;
        }
        return;
    }
    /* Random order per decision so no slot always acts first. */
    int order[DUEL_MAX_UNITS];
    unit_order(e, order);
    for (int k = 0; k < e->n_units; ++k) apply_decision(c, order[k], act[order[k]]);
}

/* ABI 17: the decisions whose packets have arrived by this tick, oldest first, before anything else in the tick
 * (World::UpdateSessions runs before the map update in each world loop, World.cpp:1763) */
static void apply_pending(Ctx& c) {
    Env* e = c.e;
    int order[DUEL_MAX_UNITS];
    unit_order(e, order);   /* random order per tick so no slot always acts first; each unit's own FIFO in order */
    for (int k = 0; k < e->n_units; ++k) {
        const int i = order[k];
        while (e->pend_n[i] > 0 && e->pend_tick[i][e->pend_head[i]] <= (int32_t)e->tick) {
            apply_decision(c, i, e->pend_act[i][e->pend_head[i]]);
            e->pend_head[i] = (e->pend_head[i] + 1) % DUEL_PEND_MAX;
            e->pend_n[i]--;
            e->pend_total--;
        }
    }
}

/* ---- tick ------------------------------------------------------------------------- */
static const float MOVE_ANGLE[DUEL_N_MOVE] = {
    0.0f, 0.0f, DUEL_PI, 0.5f * DUEL_PI, -0.5f * DUEL_PI,
    0.25f * DUEL_PI, -0.25f * DUEL_PI, 0.75f * DUEL_PI, -0.75f * DUEL_PI,
};

/* spline_phase = false: client movement (WorldSession packets, before any player update);
 * true: a server spline (Charge), advanced inside the unit's own update (Unit.cpp:642). */
static void move_unit(Ctx& c, int i, float dt_s, bool spline_phase) {
    DuelSim* s = c.s;
    Unit& u = c.e->u[i];
    Unit& t = c.e->u[u.charge_target >= 0 ? u.charge_target : 1 - i];
    if ((u.charging != 0) != spline_phase) return;
    float x0 = u.x, y0 = u.y;
    u.state &= ~US_MOVING;
    if (!unit_alive(u)) {
        u.vx = u.vy = 0.0f;
        return;
    }
    u.lee_move = 0;
    if (u.charging) {
        /* Spline to the destination fixed at cast time, at the speed fixed at cast time. */
        float dx = u.charge_tx - u.x, dy = u.charge_ty - u.y;
        float d = sqrtf(dx * dx + dy * dy);
        float step = (u.charge_speed > 0.0f ? u.charge_speed : c.r->g.charge_speed) * dt_s;
        if (d > 1e-4f) u.facing = atan2f(dy, dx);
        if (d <= step) {
            u.x = u.charge_tx;
            u.y = u.charge_ty;
            charge_arrive(c, i);
            u.facing = bearing(u, t);
        } else {
            u.x += dx / d * step;
            u.y += dy / d * step;
        }
    } else if (u.state & (US_FEARED | US_CONFUSED)) {
        /* fleeing / wandering (FleeingMovementGenerator, ConfusedMovementGenerator) */
        float mx = 0.0f, my = 0.0f;
        if (!(u.state & (US_ROOTED | US_STUNNED))) fear_move(c, i, dt_s, mx, my);
        else u.flee_moving = 0;   /* ABI 11: UNIT_STATE_NOT_MOVE stops the flight's leg (StopMoving); its timer waits */
        u.x += mx;
        u.y += my;
        if (mx != 0.0f || my != 0.0f) u.facing = atan2f(my, mx);
    } else if (!(u.state & US_STUNNED)) {
        apply_facing(c, i);
        bool moving = !(u.state & US_ROOTED) && u.move_dir != MV_NONE;
        /* a key held through a root moves as soon as the root ends, which cancels the cast */
        if (moving && u.cast_spell >= 0) cast_cancel(c, i, FAIL_INTERRUPTED_MOVE);
        if (moving) {
            int m = u.move_dir;
            bool back = (m == MV_BACK || m == MV_BACK_LEFT || m == MV_BACK_RIGHT);
            float base = back ? c.r->g.back_speed : c.r->classes[u.cls].speed;
            float sp = base * (back ? u.slow_mult : u.speed_mult);   /* backpedal: slows only */
            float ang = u.facing + MOVE_ANGLE[m];
            u.x += cosf(ang) * sp * dt_s;
            u.y += sinf(ang) * sp * dt_s;
            u.lee_move = (m != MV_BACK) && sp > 0.0f;   /* FORWARD / STRAFE flags; pure BACKWARD doesn't count */
        }
    }
    if (c.e->n_pillars) pillar_push(c.e, u.x, u.y);   /* no walking through a pillar */
    if (c.e->arena && (int64_t)c.e->tick * s->cfg.tick_ms < s->cfg.countdown_ms) {   /* the gates are still shut */
        float gx = u.x - u.spawn_x, gy = u.y - u.spawn_y, gd = sqrtf(gx * gx + gy * gy);
        const float GATE_ROOM = 4.0f;
        if (gd > GATE_ROOM) { u.x = u.spawn_x + gx / gd * GATE_ROOM; u.y = u.spawn_y + gy / gd * GATE_ROOM; }
    }
    clamp_arena(s->cfg, u.x, u.y);
    float dx = u.x - x0, dy = u.y - y0;
    u.vx = dx / dt_s;
    u.vy = dy / dt_s;
    if (dx * dx + dy * dy > 1e-8f) u.state |= US_MOVING;
}

/* Player::ProcessSpellQueue (PlayerUpdates.cpp:2435): at the start of the unit's update, fire the
 * requests at the front while they are executable; each succeeds or fails like a fresh request. */
static void process_queue(Ctx& c, int i) {
    Unit& u = c.e->u[i];
    if (!unit_alive(u)) { u.n_queue = 0; return; }   /* cleared on death (Player.cpp:1092) */
    while (u.n_queue > 0) {
        int spell = u.queue[0];
        if (!cast_queue_executable(c, i, spell)) break;
        int qt = u.queue_target[0];
        for (int q = 1; q < u.n_queue; ++q) { u.queue[q - 1] = u.queue[q]; u.queue_target[q - 1] = u.queue_target[q]; }
        u.n_queue--;
        int keep_target = u.target;   /* AzerothCore fires a queued request at the target it was made at */
        if (qt >= 0 && qt < c.e->n_units) u.target = qt;
        bool moving = u.move_dir != MV_NONE && !(u.state & US_ROOTED) && !unit_loc(u) && !u.charging;
        bool timed = c.r->spells[spell].cast_ms > 0 && instant_aura_index(c, i, spell) < 0;
        int fail = (moving && timed) ? FAIL_MOVING : try_cast(c, i, spell, false);
        if (fail != FAIL_NONE)
            log_event(c.e, EV_CAST_FAIL, (int8_t)i, (int8_t)u.target, (int16_t)spell, -1, 0, 0, 0, fail);
        u.target = keep_target;
    }
}

static void timers(Ctx& c, int i, int32_t dt) {
    Unit& u = c.e->u[i];
    if (u.gcd_ms > 0) u.gcd_ms = u.gcd_ms > dt ? u.gcd_ms - dt : 0;
    for (int k = 0; k < c.r->n_spells; ++k)
        if (u.cd_ms[k] > 0) u.cd_ms[k] = u.cd_ms[k] > dt ? u.cd_ms[k] - dt : 0;
    for (int g = 0; g < DUEL_N_DR; ++g)
        if (u.dr_reset_ms[g] > 0) u.dr_reset_ms[g] = u.dr_reset_ms[g] > dt ? u.dr_reset_ms[g] - dt : 0;
    for (int sc = 0; sc < DUEL_N_SCHOOLS; ++sc)
        if (u.lock_ms[sc] > 0) u.lock_ms[sc] = u.lock_ms[sc] > dt ? u.lock_ms[sc] - dt : 0;
    for (int p = 0; p < c.r->n_procs; ++p)
        if (u.proc_icd_ms[p] > 0) u.proc_icd_ms[p] = u.proc_icd_ms[p] > dt ? u.proc_icd_ms[p] - dt : 0;
    if (u.combat_ms < FAR_MS) u.combat_ms += dt;
    if (u.fsr_ms < FAR_MS) u.fsr_ms += dt;
    if (in_combat(c, u)) u.state |= US_IN_COMBAT;
    else u.state &= ~US_IN_COMBAT;
    for (int j = 0; j < c.e->n_units; ++j)
        if (j != i && can_see(c, i, j)) {
            const Unit& o = c.e->u[j];
            u.seen_x[j] = o.x; u.seen_y[j] = o.y; u.seen_ok[j] = 1;
            u.seen_ms[j] = (int32_t)((int64_t)c.e->tick * c.s->cfg.tick_ms);
            u.seen_hp[j] = o.max_hp > 0.0f ? o.hp / o.max_hp : 0.0f;
        }
    if (unit_loc(u) && !(u.state & US_INVULN)) u.ep_loc_ms += dt;   /* Ice Block is not CC */
    else if (u.state & US_ROOTED) u.ep_root_ms += dt;
}

static void regen(Ctx& c, int i, int32_t dt) {
    Unit& u = c.e->u[i];
    if (!unit_alive(u)) return;
    const DuelClassDef& k = c.r->classes[u.cls];
    const DuelGlobals& g = c.r->g;
    if (k.power_type == POWER_MANA && (g.rule_flags & RF_REGEN_TICKS)) {
        /* ABI 17, vanilla: Player::RegenerateAll each time m_regenTimer reaches 2000 ms (Entities/Player.cpp:1536-1539);
         * Player::Regenerate(POWER_MANA) (Player.cpp:2508-2520) adds uint32(rate * uint32(diff / 1000)), the rate per
         * second from Player::UpdateManaRegen (StatSystem.cpp:557-575), the interrupted rate while the last mana use is
         * under 5 s old (IsUnderLastManaUseEffect). The class sheet holds both rates x 5 (mp5). */
        u.regen_ms += dt;
        if (g.regen_tick_ms > 0 && u.regen_ms >= g.regen_tick_ms) {
            const int32_t diff = u.regen_ms / 100 * 100;
            u.regen_ms = 0;
            const float rate = ((u.fsr_ms < g.fsr_ms) ? k.mp5_casting : k.mp5_not_casting) / 5.0f;
            u.power += (float)(uint32_t)(rate * (float)(uint32_t)((float)diff / 1000.0f));
            if (u.power > u.max_power) u.power = u.max_power;
        }
    } else if (k.power_type == POWER_MANA) {
        /* Player::Regenerate runs every update; mana is an integer, the fraction is carried.
         * Inside the five-second rule while now - lastManaUse < 5000 (Unit.cpp:13264). */
        float mp5 = (u.fsr_ms > g.fsr_ms) ? k.mp5_not_casting : k.mp5_casting;
        float add = mp5 * (float)dt / 5000.0f + u.power_frac;
        float whole = floorf(add);
        u.power_frac = add - whole;
        u.power += whole;
        if (u.power >= u.max_power) { u.power = u.max_power; u.power_frac = 0.0f; }
    } else if (k.power_type == POWER_ENERGY) {
        /* Player::Regenerate(POWER_ENERGY): energy_regen per second, in ticks of energy_tick_ms
         * (0 = every update with the fraction carried) */
        float rate = k.energy_regen * u.energy_regen_mult;
        if (g.energy_tick_ms > 0) {
            u.energy_ms += dt;
            while (u.energy_ms >= g.energy_tick_ms) {
                u.energy_ms -= g.energy_tick_ms;
                u.power += rate * (float)g.energy_tick_ms / 1000.0f;
            }
        } else {
            float add = rate * (float)dt / 1000.0f + u.power_frac;
            float whole = floorf(add);
            u.power_frac = add - whole;
            u.power += whole;
        }
        if (u.power >= u.max_power) { u.power = u.max_power; u.power_frac = 0.0f; }
    } else if (k.power_type == POWER_RAGE) {
        /* Player::Regenerate: every 2000 ms out of combat, -2 rage (1 rage/s) */
        u.regen_ms += dt;
        while (g.regen_tick_ms > 0 && u.regen_ms >= g.regen_tick_ms) {
            u.regen_ms -= g.regen_tick_ms;
            if (!in_combat(c, u) && u.power > 0.0f) {
                u.power -= g.ooc_rage_decay_per_s * (float)g.regen_tick_ms / 1000.0f;
                if (u.power < 0.0f) u.power = 0.0f;
            }
        }
    }
}

/* Arena play time per unit after the gates (ABI 9, episode statistics for the "lazy partner" charts): alive, engaged
 * (in combat, or within 30 yd of a living enemy), stealthed while a living teammate is in combat, and the same while
 * its team has more living units than the other. Statistics only: nothing in the game reads them. */
static void arena_play_time(Ctx& c, int32_t dt) {
    Env* e = c.e;
    int up[2] = {0, 0};
    bool fights[DUEL_MAX_UNITS];
    for (int i = 0; i < e->n_units; ++i) {
        fights[i] = unit_alive(e->u[i]) && in_combat(c, e->u[i]);
        if (unit_alive(e->u[i])) up[e->u[i].team]++;
    }
    for (int i = 0; i < e->n_units; ++i) {
        Unit& u = e->u[i];
        if (!unit_alive(u)) continue;
        bool engaged = fights[i], mate_fights = false;
        for (int j = 0; j < e->n_units; ++j) {
            if (j == i || !unit_alive(e->u[j])) continue;
            if (is_enemy(e, i, j)) { if (!engaged && unit_dist(u, e->u[j]) <= 30.0f) engaged = true; }
            else if (fights[j]) mate_fights = true;
        }
        bool hide = (u.state & US_STEALTHED) && mate_fights;
        u.ep_alive_ms += dt;
        if (engaged) u.ep_engaged_ms += dt;
        if (hide) u.ep_stealth_ms += dt;
        if (up[u.team] > up[1 - u.team]) {
            u.ep_ahead_ms += dt;
            if (engaged) u.ep_ahead_engaged_ms += dt;
            if (hide) u.ep_ahead_stealth_ms += dt;
        }
    }
}

void env_tick(DuelSim* s, Env* e) {
    if (e->done) return;
    Ctx c{s, e, &s->r};
    int32_t dt = s->cfg.tick_ms;
    float dts = (float)dt / 1000.0f;
    int order[DUEL_MAX_UNITS];
    unit_order(e, order);
    const int n = e->n_units;
    if (e->arena && !e->gates_open && (int64_t)e->tick * dt >= s->cfg.countdown_ms) {
        arena_gates_open(c);
        e->gates_open = 1;
    }
    if (e->pend_total > 0) apply_pending(c);   /* ABI 17 */
    /* ABI 17: with a map update interval longer than the tick, the units update only every map_update_ms, by that
     * much (Map::Update, the diff of MapManager's timer); client movement still runs every tick */
    const int32_t mu = s->r.g.map_update_ms;
    const bool map_tick = mu <= dt || ((int64_t)e->tick * dt) % mu == 0;
    const int32_t udt = mu > dt ? mu : dt;
    const float udts = (float)udt / 1000.0f;
    /* AzerothCore Map::Update: every session's packets first (movement here; cast requests were
     * handled by env_decide), then each player's whole update, one after the other in random
     * order (Map.cpp:441-489): spell queue, cast bar, spells in flight, auras, timers, spline
     * movement, melee swing, regen (PlayerUpdates.cpp:53-330, Unit.cpp:510-646). */
    for (int k = 0; k < n; ++k) move_unit(c, order[k], dts, false);
    orbs_update(c, dt);
    for (int k = 0; k < n && map_tick; ++k) {
        int i = order[k];
        process_queue(c, i);
        cast_update(c, i, udt);
        if (s->r.g.rule_flags) wand_update(c, i, udt);   /* ABI 17: Unit::_UpdateAutoRepeatSpell after the cast */
        proj_update(c, i, udt);
        auras_update(c, i, udt);
        timers(c, i, udt);
        move_unit(c, i, udts, true);
        swing_update(c, i, udt);
        regen(c, i, udt);
    }
    if (e->arena) {   /* a team is out when all of its members are dead (ABI 13 arena_first_death: at its first death) */
        if ((int64_t)e->tick * dt >= s->cfg.countdown_ms) arena_play_time(c, dt);
        bool up[2] = {false, false}, full[2] = {true, true};
        for (int i = 0; i < e->n_units; ++i) {
            if (unit_alive(e->u[i])) up[e->u[i].team] = true;
            else full[e->u[i].team] = false;
        }
        if (s->cfg.arena_first_death) { up[0] = full[0]; up[1] = full[1]; }
        e->tick++;
        if (!up[0] || !up[1]) {
            e->done = 1;
            e->winner = (!up[0] && !up[1]) ? 3 : (up[0] ? 0 : 1);
            e->end_reason = (!up[0] && !up[1]) ? 4 : 1;
        } else if (e->tick >= s->cfg.max_ticks) {
            e->done = 1;
            e->winner = 2;
            e->end_reason = 3;
            log_event(e, EV_TIMEOUT, 0, 2, -1, -1, 0, 0, 0, 0);
        }
        return;
    }
    bool d0 = !unit_alive(e->u[0]), d1 = !unit_alive(e->u[1]);
    bool fled = false;
    /* duel bounds: > out_radius from the flag starts a flee timer; back within in_radius cancels */
    const DuelConfig& cfg = s->cfg;
    if (cfg.flag_out_radius > 0.0f && !d0 && !d1) {
        for (int k = 0; k < 2; ++k) {
            Unit& u = e->u[k];
            float fx = u.x - e->flag_x, fy = u.y - e->flag_y;
            /* Player::CheckDuelDistance: IsWithinDistInMap minus both object sizes (Object.cpp:1261):
             * the player's combat reach and the flag's DEFAULT_WORLD_OBJECT_SIZE (0.389) */
            float fd = sqrtf(fx * fx + fy * fy) - s->r.g.combat_reach - 0.389f;
            if (fd > cfg.flag_out_radius || (u.oob_ms > 0 && fd >= cfg.flag_in_radius)) u.oob_ms += dt;
            else if (fd < cfg.flag_in_radius) u.oob_ms = 0;
            if (u.oob_ms >= cfg.flag_timeout_ms) {
                u.state |= US_DEAD;     /* fled = lost */
                if (k == 0) d0 = true; else d1 = true;
                fled = true;
                log_event(e, EV_FLED, (int8_t)k, (int8_t)(1 - k), -1, -1, 0, 0, 0, 0);
                break;
            }
        }
    }
    e->tick++;
    if (d0 || d1) {
        e->done = 1;
        e->winner = (d0 && d1) ? 3 : (d0 ? 1 : 0);
        e->end_reason = (d0 && d1) ? 4 : (fled ? 2 : 1);
    } else if (e->tick >= s->cfg.max_ticks) {
        e->done = 1;
        e->winner = 2;
        e->end_reason = 3;
        log_event(e, EV_TIMEOUT, 0, 1, -1, -1, 0, 0, 0, 0);
    }
}

/* ---- rewards / stats ---------------------------------------------------------------- */
static float hp_frac(const Unit& u) { return u.max_hp > 0.0f ? u.hp / u.max_hp : 0.0f; }

/* The end-of-fight bonuses on top of the win (ABI 8): the winner's health left moves reward_win_hp from the
 * loser to the winner (zero-sum: win with health to spare, lose having dealt damage), and the share of the
 * time limit left pays the winner reward_win_fast (a slow win is worth less; the loser is not paid for
 * stalling, and a timeout stays the worst result for both as long as reward_win_hp < loss - timeout).
 * A one-sided matchup thereby still has something to learn: how fast and how cleanly it is won. */
static float win_bonus(const DuelConfig& cfg, const Env* e, float winner_hp) {
    float left = 1.0f - (float)e->tick / (float)cfg.max_ticks;
    if (left < 0.0f) left = 0.0f;
    return cfg.reward_win_hp * winner_hp + cfg.reward_win_fast * left;
}

static void step_rewards_arena(DuelSim* s, Env* e, float* r) {
    const DuelConfig& cfg = s->cfg;
    float team_hp[2] = {0.0f, 0.0f};
    int team_n[2] = {0, 0};
    for (int i = 0; i < e->n_units; ++i) {
        r[i] = 0.0f;
        team_hp[e->u[i].team] += hp_frac(e->u[i]);
        team_n[e->u[i].team]++;
    }
    for (int t = 0; t < 2; ++t) if (team_n[t]) team_hp[t] /= (float)team_n[t];
    for (int i = 0; i < e->n_units; ++i) {
        int t = e->u[i].team;
        if (cfg.shaping_hp_coef != 0.0f) {   /* team HP difference, potential 0 at the end */
            float pot = e->done ? 0.0f : team_hp[t] - team_hp[1 - t];
            r[i] += cfg.shaping_hp_coef * (pot - e->prev_potential[i]);
            e->prev_potential[i] = pot;
        }
        if (e->done) {
            if (e->winner == 2) r[i] += cfg.reward_timeout;
            else if (e->winner == t) r[i] += cfg.reward_win + win_bonus(cfg, e, team_hp[t]);
            else if (e->winner == 1 - t) r[i] += cfg.reward_loss - cfg.reward_win_hp * team_hp[1 - t];
            else r[i] += cfg.reward_loss;   /* both teams out */
        }
    }
}

static void step_rewards(DuelSim* s, Env* e, float* r) {
    if (e->arena) { step_rewards_arena(s, e, r); return; }
    const DuelConfig& cfg = s->cfg;
    r[0] = r[1] = 0.0f;
    if (cfg.shaping_hp_coef != 0.0f) {
        for (int i = 0; i < 2; ++i) {
            float pot = hp_frac(e->u[i]) - hp_frac(e->u[1 - i]);
            /* potential-based shaping with phi(terminal) = 0 (Ng et al. 1999): the shaping sums to zero
               over every episode, so it speeds up learning without rewarding an HP lead at a timeout */
            if (e->done) pot = 0.0f;
            r[i] += cfg.shaping_hp_coef * (pot - e->prev_potential[i]);
            e->prev_potential[i] = pot;
        }
    }
    if (e->done) {
        switch (e->winner) {
        case 0: r[0] += cfg.reward_win + win_bonus(cfg, e, hp_frac(e->u[0]));
                r[1] += cfg.reward_loss - cfg.reward_win_hp * hp_frac(e->u[0]); break;
        case 1: r[1] += cfg.reward_win + win_bonus(cfg, e, hp_frac(e->u[1]));
                r[0] += cfg.reward_loss - cfg.reward_win_hp * hp_frac(e->u[1]); break;
        case 2: r[0] += cfg.reward_timeout; r[1] += cfg.reward_timeout; break;
        default: r[0] += cfg.reward_loss; r[1] += cfg.reward_loss; break;
        }
    }
}

static void fill_stats(const DuelSim* s, const Env* e, DuelEpStats* st) {
    memset(st, 0, sizeof(*st));
    st->ticks = e->tick;
    st->winner = e->winner;
    st->end_reason = e->end_reason;
    st->n_units = e->n_units;
    st->damp_pct = damp_pct(s, e);
    for (int i = 0; i < e->n_units; ++i) {
        st->cls[i] = e->u[i].cls;   /* the classes this episode was played with (e->cls may hold the next ones) */
        st->heal_done[i] = e->u[i].heal_done;
        st->alive_ms[i] = e->u[i].ep_alive_ms;
        st->engaged_ms[i] = e->u[i].ep_engaged_ms;
        st->stealth_ms[i] = e->u[i].ep_stealth_ms;
        st->ahead_ms[i] = e->u[i].ep_ahead_ms;
        st->ahead_engaged_ms[i] = e->u[i].ep_ahead_engaged_ms;
        st->ahead_stealth_ms[i] = e->u[i].ep_ahead_stealth_ms;
        st->dmg_done[i] = e->u[i].dmg_done;
        st->hp_frac[i] = hp_frac(e->u[i]);
        const Unit& u = e->u[i];
        st->cc_landed[i] = u.ep_cc;
        st->cc_ms[i] = u.ep_cc_ms;
        st->loc_ms[i] = u.ep_loc_ms;
        st->root_ms[i] = u.ep_root_ms;
        st->interrupts[i] = u.ep_interrupts;
        for (int k = 0; k < DUEL_MAX_SLOTS; ++k) st->casts[i][k] = u.ep_casts[k];
    }
}

/* ---- C API ---------------------------------------------------------------------------- */
extern "C" {

DUEL_API int32_t duel_abi_version(void) { return DUEL_ABI_VERSION; }

DUEL_API int32_t duel_sizeof(int32_t which) {
    switch (which) {
    case 0: return (int32_t)sizeof(DuelRuleset);
    case 1: return (int32_t)sizeof(DuelConfig);
    case 2: return (int32_t)sizeof(DuelSnapshot);
    case 3: return (int32_t)sizeof(DuelEvent);
    case 4: return (int32_t)sizeof(DuelEpStats);
    case 5: return (int32_t)sizeof(DuelSpellDef);
    case 6: return (int32_t)sizeof(DuelAuraDef);
    case 7: return (int32_t)sizeof(DuelProcDef);
    case 8: return (int32_t)sizeof(DuelClassDef);
    case 9: return (int32_t)sizeof(DuelGlobals);
    default: return -1;
    }
}

DUEL_API int32_t duel_describe_enums(char* buf, int32_t len) {
    int pos = 0;
#define DUEL_DESCRIBE(n, v)                                                    \
    {                                                                          \
        char tmp[96];                                                          \
        int k = snprintf(tmp, sizeof tmp, "%s=%d\n", #n, (int)(v));            \
        if (buf && pos + k < len) memcpy(buf + pos, tmp, (size_t)k);           \
        pos += k;                                                              \
    }
    DUEL_ENUM_LIST(DUEL_DESCRIBE)
#undef DUEL_DESCRIBE
    if (buf && len > 0) buf[pos < len ? pos : len - 1] = 0;
    return pos + 1;
}

/* Field offsets of every ABI struct, so the Python mirrors are checked field by field. */
#define DUEL_LAYOUT_LIST(F)                                                                     \
    F(EffectDef, type) F(EffectDef, target) F(EffectDef, base_min) F(EffectDef, base_max)       \
    F(EffectDef, coef) F(EffectDef, value) F(EffectDef, radius) F(EffectDef, aura)               \
    F(EffectDef, misc) F(EffectDef, per_cp) F(EffectDef, cp_coef) F(EffectDef, dur_base_ms)     \
    F(EffectDef, dur_per_cp_ms) F(EffectDef, side)                                               \
    F(SpellDef, wow_id) F(SpellDef, school) F(SpellDef, defense) F(SpellDef, cast_ms)            \
    F(SpellDef, cooldown_ms) F(SpellDef, gcd_ms) F(SpellDef, power_type) F(SpellDef, cost)       \
    F(SpellDef, range_min) F(SpellDef, range_max) F(SpellDef, flags) F(SpellDef, crit_bonus)     \
    F(SpellDef, crit_mult) F(SpellDef, dmg_mult) F(SpellDef, req_aura) F(SpellDef, n_effects)    \
    F(SpellDef, effects) F(SpellDef, speed) F(SpellDef, category) F(SpellDef, stance_mask)      \
    F(SpellDef, cd_groups) F(SpellDef, cd_category) F(SpellDef, cd_category_ms) F(SpellDef, flags2) F(SpellDef, excl_aura) F(SpellDef, school_mask) \
    F(SpellDef, excl_target_aura) F(SpellDef, range_enemy) F(SpellDef, pushback_red_pct) F(SpellDef, tgt_aura)     \
    F(SpellDef, tgt_aura_own) F(SpellDef, tgt_aura_crit) F(SpellDef, tgt_aura_dmg_pct) F(SpellDef, max_targets)     \
    F(SpellDef, stance_not_mask) F(SpellDef, hit_bonus)                                                                \
    F(AuraEffectDef, type) F(AuraEffectDef, value) F(AuraEffectDef, misc) F(AuraEffectDef, coef) \
    F(AuraDef, wow_id) F(AuraDef, duration_ms) F(AuraDef, period_ms) F(AuraDef, max_stacks)      \
    F(AuraDef, charges) F(AuraDef, dr_group) F(AuraDef, mechanic) F(AuraDef, flags)              \
    F(AuraDef, school) F(AuraDef, pvp_cap_ms) F(AuraDef, n_effects) F(AuraDef, effects)          \
    F(AuraDef, break_threshold) F(AuraDef, dispel) F(AuraDef, absorb_prio) F(AuraDef, dmg_class)  \
    F(AuraDef, dispel_resist) F(AuraDef, owner_class) F(AuraDef, break_chance_div)              \
    F(ProcDef, events) F(ProcDef, require) F(ProcDef, spell_mask) F(ProcDef, aura_mask)          \
    F(ProcDef, aura_flags) F(ProcDef, chance) F(ProcDef, icd_ms) F(ProcDef, action)              \
    F(ProcDef, aura) F(ProcDef, script) F(ProcDef, value) F(ProcDef, cond) F(ProcDef, ppm)       \
    F(ProcDef, spell)                                                                           \
    F(ClassDef, class_id) F(ClassDef, power_type) F(ClassDef, max_hp) F(ClassDef, max_power)     \
    F(ClassDef, start_power) F(ClassDef, base_mana) F(ClassDef, attack_power)                    \
    F(ClassDef, spell_power) F(ClassDef, melee_crit) F(ClassDef, spell_crit) F(ClassDef, melee_hit) \
    F(ClassDef, spell_hit) F(ClassDef, expertise_pct) F(ClassDef, armor_pen_pct)                 \
    F(ClassDef, melee_haste) F(ClassDef, spell_haste) F(ClassDef, resilience) F(ClassDef, armor) \
    F(ClassDef, dodge) F(ClassDef, parry) F(ClassDef, block) F(ClassDef, weapon_min)             \
    F(ClassDef, weapon_max) F(ClassDef, weapon_speed) F(ClassDef, normalized_speed)              \
    F(ClassDef, mp5_casting) F(ClassDef, mp5_not_casting) F(ClassDef, phys_dmg_mult)             \
    F(ClassDef, magic_dmg_mult) F(ClassDef, melee_hit_taken_red) F(ClassDef, crit_taken_red)     \
    F(ClassDef, melee_crit_mult) F(ClassDef, rage_gain_mult) F(ClassDef, speed)                  \
    F(ClassDef, spell_crit_vs_frozen) F(ClassDef, dmg_vs_snared_pct) F(ClassDef, n_slots)        \
    F(ClassDef, slots) F(ClassDef, n_passives) F(ClassDef, passives) F(ClassDef, autoattack)     \
    F(ClassDef, dodge_red_pct) F(ClassDef, oh_min) F(ClassDef, oh_max) F(ClassDef, oh_speed)     \
    F(ClassDef, oh_dmg_mult) F(ClassDef, dw_miss_pct) F(ClassDef, mh_type) F(ClassDef, oh_type)  \
    F(ClassDef, energy_regen) F(ClassDef, stealth_level) F(ClassDef, detect_level)               \
    F(ClassDef, stun_dur_mult) F(ClassDef, stance_rage_keep) F(ClassDef, oh_normalized_speed)    \
    F(ClassDef, pad5) F(ClassDef, healer) F(ClassDef, vs_healer_from) F(ClassDef, vs_healer_to)  \
    F(ClassDef, weapon_skill) F(ClassDef, defense_skill) F(ClassDef, resist) F(ClassDef, spell_hit_school) \
    F(ClassDef, spell_power_school)                                                              \
    F(Globals, melee_range) F(Globals, melee_leeway) F(Globals, combat_reach) F(Globals, run_speed) \
    F(Globals, back_speed) F(Globals, charge_speed) F(Globals, gcd_min_ms) F(Globals, pushback_ms) \
    F(Globals, max_pushbacks) F(Globals, dr_reset_ms) F(Globals, dr_mult) F(Globals, spell_miss_base) \
    F(Globals, spell_miss_min) F(Globals, melee_miss_base) F(Globals, melee_miss_min)            \
    F(Globals, spell_crit_mult) F(Globals, resil_per_pct) F(Globals, resil_crit_dmg_factor)      \
    F(Globals, resil_crit_dmg_cap) F(Globals, resil_dmg_factor) F(Globals, resil_dmg_cap)        \
    F(Globals, armor_k) F(Globals, armor_cap_pct) F(Globals, rage_conversion)                    \
    F(Globals, rage_hit_factor) F(Globals, rage_crit_factor) F(Globals, rage_taken_factor)       \
    F(Globals, combat_timeout_ms) F(Globals, regen_tick_ms) F(Globals, fsr_ms)                   \
    F(Globals, ooc_rage_decay_per_s) F(Globals, max_rage) F(Globals, melee_swing_arc)            \
    F(Globals, melee_ability_range) F(Globals, cast_leeway_max) F(Globals, cast_leeway_pct)      \
    F(Globals, facing_exempt_dist) F(Globals, queue_window_ms) F(Globals, aoe_leeway)            \
    F(Globals, leeway_min_speed) F(Globals, charge_cap_min) F(Globals, charge_cap_run_mult)      \
    F(Globals, orb_aura) F(Globals, unarmed_min) F(Globals, unarmed_max) F(Globals, unarmed_speed) \
    F(Globals, stealth_base_range) F(Globals, stealth_per_level) F(Globals, stealth_behind_mult) \
    F(Globals, stealth_min_range) F(Globals, fear_speed_mult) F(Globals, confuse_speed)          \
    F(Globals, fear_turn_ms) F(Globals, energy_tick_ms) F(Globals, max_energy) F(Globals, max_combo) \
    F(Globals, orb_radius) F(Globals, stealth_max_range)                                        \
    F(Globals, rule_flags) F(Globals, skill_factor) F(Globals, resist_skill) F(Globals, resist_cap_pct) \
    F(Globals, pushback_step_ms) F(Globals, pushback_min_ms) F(Globals, server_tick_ms)          \
    F(Globals, map_update_ms) F(Globals, session_latency_ms) F(Globals, obs_hp_norm)             \
    F(Globals, input_delay_ms) F(Globals, bot_period_ms) F(Globals, bot_reaction_ms)              \
    F(Ruleset, n_spells) F(Ruleset, n_auras) F(Ruleset, n_procs) F(Ruleset, n_classes)           \
    F(Ruleset, g) F(Ruleset, spells) F(Ruleset, auras) F(Ruleset, procs) F(Ruleset, classes)     \
    F(Config, num_envs) F(Config, num_threads) F(Config, tick_ms) F(Config, frame_skip)          \
    F(Config, max_ticks) F(Config, arena_shape) F(Config, arena_radius) F(Config, spawn_dist_min) \
    F(Config, spawn_dist_max) F(Config, spawn_facing) F(Config, reward_win) F(Config, reward_loss) \
    F(Config, reward_timeout) F(Config, shaping_hp_coef) F(Config, record_events)                \
    F(Config, countdown_ms) F(Config, flag_out_radius) F(Config, flag_in_radius)                 \
    F(Config, flag_timeout_ms) F(Config, mode) F(Config, orb_spawn_ms) F(Config, orb_respawn_ms)  \
    F(Config, orb_dist) F(Config, arena_start_dist) F(Config, arena_pillars) F(Config, pillar_radius) \
    F(Config, pillar_dist) F(Config, rand_cd_prob) F(Config, rand_stat_pct) F(Config, reward_win_hp)   \
    F(Config, reward_win_fast) F(Config, team_size) F(Config, arena_heal_done_pct) F(Config, dampening) \
    F(Config, damp_start_pct)                                                                   \
    F(Config, damp_rate_pct) F(Config, damp_step_s) F(Config, damp_max_pct)                     \
    F(Config, damp_delay_s) F(Config, damp_start_healer_pct) F(Config, arena_first_death)        \
    F(Config, rand_healer_immune_prob) F(Config, rand_hp_bonus_pct) F(Config, healer_heal_done_pct) \
    F(AuraSnap, def) F(AuraSnap, caster) F(AuraSnap, stacks) F(AuraSnap, remaining_ms)           \
    F(AuraSnap, duration_ms) F(AuraSnap, charges) F(AuraSnap, amount)                            \
    F(UnitSnap, cls) F(UnitSnap, state) F(UnitSnap, x) F(UnitSnap, y) F(UnitSnap, facing)        \
    F(UnitSnap, hp) F(UnitSnap, max_hp) F(UnitSnap, power) F(UnitSnap, max_power)                \
    F(UnitSnap, cast_spell) F(UnitSnap, cast_remaining_ms) F(UnitSnap, cast_total_ms)            \
    F(UnitSnap, gcd_ms) F(UnitSnap, swing_ms) F(UnitSnap, speed_mult) F(UnitSnap, move_dir)      \
    F(UnitSnap, face_mode) F(UnitSnap, cd_ms) F(UnitSnap, n_auras) F(UnitSnap, auras)            \
    F(UnitSnap, dr_level) F(UnitSnap, dr_reset_ms) F(UnitSnap, dmg_done) F(UnitSnap, dmg_taken)  \
    F(UnitSnap, vx) F(UnitSnap, vy) F(UnitSnap, combo) F(UnitSnap, stance)                      \
    F(UnitSnap, oh_swing_ms) F(UnitSnap, next_swing) F(UnitSnap, lock_ms) F(UnitSnap, visible)   \
    F(UnitSnap, team) F(UnitSnap, target) F(UnitSnap, victim) F(UnitSnap, frame) F(UnitSnap, tslot)                \
    F(UnitSnap, wand_spell) F(UnitSnap, wand_target) F(UnitSnap, wand_ms) \
    F(OrbSnap, x) F(OrbSnap, y) F(OrbSnap, active) F(OrbSnap, timer_ms)                         \
    F(ProjSnap, spell) F(ProjSnap, src) F(ProjSnap, dst) F(ProjSnap, land_ms) F(ProjSnap, total_ms) \
    F(Snapshot, tick) F(Snapshot, done) F(Snapshot, winner) F(Snapshot, end_reason) F(Snapshot, u) \
    F(Snapshot, n_proj) F(Snapshot, queued) F(Snapshot, oob_ms) F(Snapshot, flag_x)              \
    F(Snapshot, flag_y) F(Snapshot, proj) F(Snapshot, orbs) F(Snapshot, n_units)                \
    F(Snapshot, n_pillars) F(Snapshot, pillars) F(Snapshot, dampening)                           \
    F(Event, tick) F(Event, type) F(Event, src) F(Event, dst) F(Event, spell) F(Event, aura)     \
    F(Event, amount) F(Event, outcome) F(Event, flags) F(Event, extra)                           \
    F(EpStats, ticks) F(EpStats, winner) F(EpStats, cls) F(EpStats, dmg_done) F(EpStats, hp_frac) \
    F(EpStats, end_reason) F(EpStats, n_units) F(EpStats, cc_landed) F(EpStats, cc_ms) F(EpStats, loc_ms)      \
    F(EpStats, root_ms) F(EpStats, interrupts) F(EpStats, casts) F(EpStats, heal_done) F(EpStats, damp_pct)     \
    F(EpStats, alive_ms) F(EpStats, engaged_ms) F(EpStats, stealth_ms) F(EpStats, ahead_ms)                  \
    F(EpStats, ahead_engaged_ms) F(EpStats, ahead_stealth_ms)

DUEL_API int32_t duel_describe_layout(char* buf, int32_t len) {
    int pos = 0;
#define DUEL_LAYOUT(S, f)                                                                      \
    {                                                                                          \
        char tmp[96];                                                                          \
        int k = snprintf(tmp, sizeof tmp, "%s.%s=%d\n", #S, #f, (int)offsetof(Duel##S, f));    \
        if (buf && pos + k < len) memcpy(buf + pos, tmp, (size_t)k);                           \
        pos += k;                                                                              \
    }
    DUEL_LAYOUT_LIST(DUEL_LAYOUT)
#undef DUEL_LAYOUT
    if (buf && len > 0) buf[pos < len ? pos : len - 1] = 0;
    return pos + 1;
}

static int fail(char* err, int32_t errlen, const char* msg) {
    if (err && errlen > 0) snprintf(err, (size_t)errlen, "%s", msg);
    return 0;
}

static int validate(const DuelRuleset* r, const DuelConfig* cfg, char* err, int32_t errlen) {
    char msg[256];
    if (!r || !cfg) return fail(err, errlen, "null ruleset/config");
    if (r->n_spells < 0 || r->n_spells > DUEL_MAX_SPELLS) return fail(err, errlen, "n_spells out of range");
    if (r->n_auras < 0 || r->n_auras > DUEL_MAX_AURAS) return fail(err, errlen, "n_auras out of range");
    if (r->n_procs < 0 || r->n_procs > DUEL_MAX_PROCS) return fail(err, errlen, "n_procs out of range");
    if (r->n_classes < 1 || r->n_classes > DUEL_MAX_CLASSES) return fail(err, errlen, "n_classes out of range");
    if (cfg->num_envs < 1) return fail(err, errlen, "num_envs must be >= 1");
    if (cfg->tick_ms < 1 || cfg->frame_skip < 1 || cfg->max_ticks < 1)
        return fail(err, errlen, "tick_ms/frame_skip/max_ticks must be >= 1");
    if (decisions_in_ms(*cfg, DUEL_HP_WINDOW_MAX_MS) >= DUEL_HP_HIST)
        return fail(err, errlen, "tick_ms * frame_skip too short: the 3 s health history does not fit DUEL_HP_HIST");
    {   /* ABI 17: the server grid and the input delay */
        const DuelGlobals& g = r->g;
        if (g.server_tick_ms < 0 || g.map_update_ms < 0 || g.input_delay_ms < 0 || g.session_latency_ms < 0)
            return fail(err, errlen, "globals: server_tick_ms / map_update_ms / input_delay_ms / session_latency_ms < 0");
        if ((g.server_tick_ms > 0 && g.server_tick_ms % cfg->tick_ms) || (g.map_update_ms > cfg->tick_ms && g.map_update_ms % cfg->tick_ms))
            return fail(err, errlen, "globals: server_tick_ms and map_update_ms must be multiples of tick_ms");
        const int64_t span = (int64_t)cfg->tick_ms * cfg->frame_skip;
        const int64_t lag = (int64_t)g.input_delay_ms + g.server_tick_ms + cfg->tick_ms;
        if (lag / span + 1 >= DUEL_PEND_MAX) return fail(err, errlen, "globals: input_delay_ms too long for DUEL_PEND_MAX");
        if (g.bot_period_ms < 0 || g.bot_reaction_ms < 0) return fail(err, errlen, "globals: bot_period_ms / bot_reaction_ms < 0");
        const int64_t bspan = g.bot_period_ms > span ? g.bot_period_ms : span;   /* a bot's decisions in flight */
        if ((lag + g.bot_reaction_ms) / bspan + 1 >= DUEL_PEND_MAX)
            return fail(err, errlen, "globals: bot_reaction_ms too long for DUEL_PEND_MAX");
    }
    if (cfg->mode == MODE_ARENA && cfg->team_size != 0 && cfg->team_size != 2 && cfg->team_size != 3)
        return fail(err, errlen, "team_size must be 2 or 3 (0 = 2)");
    for (int i = 0; i < r->n_spells; ++i) {
        const DuelSpellDef& sd = r->spells[i];
        if (sd.n_effects < 0 || sd.n_effects > DUEL_MAX_EFFECTS) {
            snprintf(msg, sizeof msg, "spell %d: n_effects out of range", i);
            return fail(err, errlen, msg);
        }
        for (int k = 0; k < sd.n_effects; ++k) {
            int a = sd.effects[k].aura;
            if (a < -1 || a >= r->n_auras) {
                snprintf(msg, sizeof msg, "spell %d effect %d: bad aura %d", i, k, a);
                return fail(err, errlen, msg);
            }
        }
        if (sd.excl_target_aura < -1 || sd.excl_target_aura >= r->n_auras || sd.tgt_aura < -1 || sd.tgt_aura >= r->n_auras) {
            snprintf(msg, sizeof msg, "spell %d: bad excl_target_aura / tgt_aura", i);
            return fail(err, errlen, msg);
        }
        if (sd.max_targets < 0) {   /* ABI 11 */
            snprintf(msg, sizeof msg, "spell %d: bad max_targets", i);
            return fail(err, errlen, msg);
        }
    }
    for (int i = 0; i < r->n_auras; ++i) {
        const DuelAuraDef& ad = r->auras[i];
        if (ad.n_effects < 0 || ad.n_effects > DUEL_MAX_EFFECTS) {
            snprintf(msg, sizeof msg, "aura %d: n_effects out of range", i);
            return fail(err, errlen, msg);
        }
        if (ad.dr_group < -1 || ad.dr_group >= DUEL_N_DR) {
            snprintf(msg, sizeof msg, "aura %d: bad dr_group", i);
            return fail(err, errlen, msg);
        }
        if (ad.owner_class < -1 || ad.owner_class >= DUEL_MAX_CLASSES) {   /* ABI 11 */
            snprintf(msg, sizeof msg, "aura %d: bad owner_class", i);
            return fail(err, errlen, msg);
        }
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_PROC && (ad.effects[k].misc < 0 || ad.effects[k].misc >= r->n_procs)) {
                snprintf(msg, sizeof msg, "aura %d: bad proc index", i);
                return fail(err, errlen, msg);
            }
    }
    if (r->g.orb_aura < -1 || r->g.orb_aura >= r->n_auras) return fail(err, errlen, "globals: bad orb_aura");
    for (int i = 0; i < r->n_auras; ++i)
        for (int k = 0; k < r->auras[i].n_effects; ++k)
            if (r->auras[i].effects[k].type == AE_PERIODIC_TRIGGER &&
                (r->auras[i].effects[k].misc < 0 || r->auras[i].effects[k].misc >= r->n_spells)) {
                snprintf(msg, sizeof msg, "aura %d: bad periodic trigger spell", i);
                return fail(err, errlen, msg);
            }
    for (int i = 0; i < r->n_procs; ++i) {
        const DuelProcDef& pd = r->procs[i];
        if (pd.action == PA_TRIGGER_SPELL && (pd.spell < 0 || pd.spell >= r->n_spells)) {
            snprintf(msg, sizeof msg, "proc %d: bad trigger spell", i);
            return fail(err, errlen, msg);
        }
        if ((pd.action == PA_APPLY_AURA_SELF || pd.action == PA_APPLY_AURA_TARGET || pd.action == PA_APPLY_AURA_HEALED ||
             pd.action == PA_APPLY_AURA_TEAM || pd.action == PA_ABSORB_FROM_HEAL || pd.script == SCR_DEEP_WOUNDS) &&
            (pd.aura < 0 || pd.aura >= r->n_auras)) {
            snprintf(msg, sizeof msg, "proc %d: bad aura", i);
            return fail(err, errlen, msg);
        }
    }
    for (int i = 0; i < r->n_classes; ++i) {
        const DuelClassDef& k = r->classes[i];
        if (k.n_slots < 0 || k.n_slots > DUEL_MAX_SLOTS) return fail(err, errlen, "class n_slots out of range");
        for (int j = 0; j < k.n_slots; ++j)
            if (k.slots[j] < 0 || k.slots[j] >= r->n_spells) return fail(err, errlen, "class slot: bad spell");
        if (k.n_passives < 0 || k.n_passives > DUEL_MAX_PASSIVES) return fail(err, errlen, "class n_passives");
        for (int j = 0; j < k.n_passives; ++j)
            if (k.passives[j] < 0 || k.passives[j] >= r->n_auras) return fail(err, errlen, "class passive: bad aura");
        if (k.max_hp <= 0.0f) return fail(err, errlen, "class max_hp must be > 0");
        if (k.vs_healer_from < -1 || k.vs_healer_from >= r->n_auras || k.vs_healer_to < -1 || k.vs_healer_to >= r->n_auras)
            return fail(err, errlen, "class vs_healer_from / vs_healer_to: bad aura");   /* ABI 11 */
    }
    return 1;
}

DUEL_API DuelSim* duel_create(const DuelRuleset* rules, const DuelConfig* cfg, char* err, int32_t errlen) {
    if (!validate(rules, cfg, err, errlen)) return nullptr;
    DuelSim* s = (DuelSim*)calloc(1, sizeof(DuelSim));
    if (!s) { fail(err, errlen, "out of memory"); return nullptr; }
    s->r = *rules;
    s->cfg = *cfg;
    s->envs = (Env*)calloc((size_t)cfg->num_envs, sizeof(Env));
    if (!s->envs) { free(s); fail(err, errlen, "out of memory (envs)"); return nullptr; }
    for (int c = 0; c < DUEL_MAX_CLASSES; ++c)
        for (int sp = 0; sp < DUEL_MAX_SPELLS; ++sp) s->slot_of_spell[c][sp] = -1;
    for (int c = 0; c < s->r.n_classes; ++c)
        for (int j = 0; j < s->r.classes[c].n_slots; ++j) s->slot_of_spell[c][s->r.classes[c].slots[j]] = j;
    for (int sp = 0; sp < s->r.n_spells; ++sp) {
        const DuelSpellDef& sd = s->r.spells[sp];
        uint32_t mech = 0, school = 0;
        for (int k = 0; k < sd.n_effects; ++k) {
            const DuelEffectDef& ef = sd.effects[k];
            if (ef.type != EFF_APPLY_AURA || ef.target != TGT_SELF || ef.aura < 0 || ef.aura >= s->r.n_auras) continue;
            const DuelAuraDef& ad = s->r.auras[ef.aura];
            for (int j = 0; j < ad.n_effects; ++j) {
                const DuelAuraEffectDef& ae = ad.effects[j];
                if (ae.type == AE_MECHANIC_IMMUNITY) mech |= (uint32_t)ae.misc;
                if (ae.type == AE_IMMUNE_SPELLS || ae.type == AE_IMMUNE_DAMAGE) school |= ae.misc ? (uint32_t)ae.misc : 0x7Fu;
            }
        }
        s->spell_imm_mech[sp] = mech;
        s->spell_imm_school[sp] = school;
    }
    obs_init_layout(s);
    for (int i = 0; i < cfg->num_envs; ++i) {
        Env* e = &s->envs[i];
        e->cls[0] = 0;
        e->cls[1] = s->r.n_classes > 1 ? 1 : 0;
        for (int k = 2; k < DUEL_MAX_UNITS; ++k) e->cls[k] = e->cls[k & 1];
        if (cfg->record_events) e->ev = (DuelEvent*)calloc(DUEL_EVENT_RING, sizeof(DuelEvent));
        env_seed(e, (uint64_t)i);
        env_reset_episode(s, e);
    }
    return s;
}

DUEL_API void duel_destroy(DuelSim* s) {
    if (!s) return;
    if (s->envs) {
        for (int i = 0; i < s->cfg.num_envs; ++i) free(s->envs[i].ev);
        free(s->envs);
    }
    free(s);
}

DUEL_API int32_t duel_obs_dim(const DuelSim* s) { return s ? s->obs_dim : -1; }
DUEL_API int32_t duel_obs_layout(const DuelSim* s, char* buf, int32_t len) { return obs_layout_text(s, buf, len); }

DUEL_API int32_t duel_units(const DuelSim* s) { return s ? units_of(s) : 0; }
DUEL_API int32_t duel_act_width(const DuelSim* s) { return s ? act_width_of(s) : 0; }
DUEL_API int32_t duel_mask_rows(const DuelSim* s) { return s ? mask_rows_of(s) : 0; }

DUEL_API void duel_set_matchups(DuelSim* s, const int32_t* cls) {
    const int U = units_of(s);
    for (int i = 0; i < s->cfg.num_envs; ++i)
        for (int k = 0; k < U; ++k) {
            int c = cls[i * U + k];
            s->envs[i].cls[k] = (c >= 0 && c < s->r.n_classes) ? c : 0;
        }
}

DUEL_API void duel_set_bots(DuelSim* s, const int32_t* bots) {
    const int U = units_of(s);
    for (int i = 0; i < s->cfg.num_envs; ++i)
        for (int k = 0; k < U; ++k) s->envs[i].bot[k] = bots[i * U + k];
}

static inline int nthreads(const DuelSim* s) {
#ifdef _OPENMP
    return s->cfg.num_threads > 0 ? s->cfg.num_threads : omp_get_max_threads();
#else
    (void)s;
    return 1;
#endif
}

DUEL_API void duel_reset_all(DuelSim* s, uint64_t seed, float* obs, uint8_t* masks) {
    const int N = s->cfg.num_envs, D = s->obs_dim;
    int nt = nthreads(s);
    (void)nt;
#pragma omp parallel for schedule(static) num_threads(nt)
    for (int i = 0; i < N; ++i) {
        Env* e = &s->envs[i];
        env_seed(e, seed + (uint64_t)i);
        env_reset_episode(s, e);
        const int U = e->n_units, MR = mask_rows_of(s) * DUEL_MASK_DIM;
        for (int a = 0; a < U; ++a) {
            if (obs) write_obs(s, e, a, obs + ((size_t)i * U + a) * D);
            if (masks) write_masks(s, e, a, masks + ((size_t)i * U + a) * MR);
        }
    }
}

DUEL_API void duel_step(DuelSim* s, const int32_t* actions, float* obs, uint8_t* masks,
                        float* rewards, uint8_t* done, uint8_t* trunc,
                        float* terminal_obs, DuelEpStats* ep_stats) {
    const int N = s->cfg.num_envs, D = s->obs_dim;
    int nt = nthreads(s);
    (void)nt;
#pragma omp parallel for schedule(static) num_threads(nt)
    for (int i = 0; i < N; ++i) {
        Env* e = &s->envs[i];
        const int U = units_of(s), A = act_width_of(s), MR = mask_rows_of(s) * DUEL_MASK_DIM;
        env_decide(s, e, actions ? actions + (size_t)i * U * A : nullptr);
        for (int k = 0; k < s->cfg.frame_skip && !e->done; ++k) env_tick(s, e);
        float r[DUEL_MAX_UNITS];
        step_rewards(s, e, r);
        if (e->done) {
            if (terminal_obs)
                for (int a = 0; a < U; ++a) write_obs(s, e, a, terminal_obs + ((size_t)i * U + a) * D);
            if (ep_stats) fill_stats(s, e, &ep_stats[i]);
            if (done) done[i] = 1;
            env_reset_episode(s, e);
        } else if (done) {
            done[i] = 0;
        }
        if (trunc) trunc[i] = 0;   /* the duel timer is part of the game (observed), not a truncation */
        if (rewards)
            for (int a = 0; a < U; ++a) rewards[(size_t)i * U + a] = r[a];
        for (int a = 0; a < U; ++a) {
            if (obs) write_obs(s, e, a, obs + ((size_t)i * U + a) * D);
            if (masks) write_masks(s, e, a, masks + ((size_t)i * U + a) * MR);
        }
    }
}

/* ---- single-env API ------------------------------------------------------------------- */
static Env* env_at(DuelSim* s, int32_t env) {
    if (!s || env < 0 || env >= s->cfg.num_envs) return nullptr;
    return &s->envs[env];
}

DUEL_API void duel_env_reset(DuelSim* s, int32_t env, uint64_t seed) {
    Env* e = env_at(s, env);
    if (!e) return;
    if (!e->ev) e->ev = (DuelEvent*)calloc(DUEL_EVENT_RING, sizeof(DuelEvent));
    env_seed(e, seed);
    env_reset_episode(s, e);
}

DUEL_API void duel_env_tick(DuelSim* s, int32_t env, const int32_t* actions, int32_t decide) {
    Env* e = env_at(s, env);
    if (!e || e->done) return;
    if (decide) env_decide(s, e, actions);
    env_tick(s, e);
}

DUEL_API void duel_env_snapshot(const DuelSim* s, int32_t env, DuelSnapshot* out) {
    if (!s || !out || env < 0 || env >= s->cfg.num_envs) return;
    const Env* e = &s->envs[env];
    memset(out, 0, sizeof(*out));
    out->tick = e->tick;
    out->done = e->done;
    out->winner = e->winner;
    out->end_reason = e->end_reason;
    out->n_proj = e->n_proj;
    out->flag_x = e->flag_x;
    out->flag_y = e->flag_y;
    for (int p = 0; p < e->n_proj && p < 8; ++p) {
        out->proj[p].spell = e->proj[p].spell;
        out->proj[p].src = e->proj[p].src;
        out->proj[p].dst = e->proj[p].dst;
        out->proj[p].land_ms = e->proj[p].land_ms;
        out->proj[p].total_ms = e->proj[p].total_ms;
    }
    out->n_units = e->n_units;
    for (int k = 0; k < e->n_units; ++k) {
        out->queued[k] = e->u[k].n_queue > 0 ? e->u[k].queue[0] : -1;   /* front of the queue */
        out->oob_ms[k] = e->u[k].oob_ms;
    }
    for (int i = 0; i < e->n_units; ++i) {
        const Unit& u = e->u[i];
        DuelUnitSnap& o = out->u[i];
        const DuelClassDef& k = s->r.classes[u.cls];
        o.cls = u.cls;
        o.state = (int32_t)u.state;
        o.x = u.x; o.y = u.y; o.facing = u.facing;
        o.hp = u.hp; o.max_hp = u.max_hp; o.power = u.power; o.max_power = u.max_power;
        o.cast_spell = u.cast_spell;
        o.cast_remaining_ms = u.cast_remaining_ms;
        o.cast_total_ms = u.cast_total_ms;
        o.gcd_ms = u.gcd_ms;
        o.swing_ms = u.swing_ms;
        o.speed_mult = u.speed_mult;
        o.move_dir = u.move_dir;
        o.face_mode = u.face_mode;
        for (int j = 0; j < k.n_slots; ++j) o.cd_ms[j] = u.cd_ms[k.slots[j]];
        int n = 0;
        for (int j = 0; j < u.n_auras && n < DUEL_MAX_UNIT_AURAS; ++j) {
            const AuraInst& a = u.auras[j];
            if (a.def < 0) continue;
            DuelAuraSnap& as = o.auras[n++];
            as.def = a.def;
            as.caster = a.caster;
            as.stacks = a.stacks;
            as.remaining_ms = a.remaining_ms;
            as.duration_ms = a.duration_ms;
            as.charges = a.charges;
            as.amount = a.amount[0];
        }
        o.n_auras = n;
        for (int g = 0; g < DUEL_N_DR; ++g) {
            o.dr_level[g] = u.dr_level[g];
            o.dr_reset_ms[g] = u.dr_reset_ms[g];
        }
        o.dmg_done = u.dmg_done;
        o.dmg_taken = u.dmg_taken;
        o.vx = u.vx;
        o.vy = u.vy;
        o.combo = u.combo;
        o.stance = u.stance;
        o.oh_swing_ms = u.oh_swing_ms;
        o.next_swing = u.next_swing;
        for (int sc = 0; sc < DUEL_N_SCHOOLS; ++sc) o.lock_ms[sc] = u.lock_ms[sc];
        Ctx c{const_cast<DuelSim*>(s), const_cast<Env*>(e), &s->r};
        if (!e->arena) o.visible = can_see(c, 1 - i, i) ? 1 : 0;
        else {   /* seen by a living enemy */
            o.visible = 0;
            for (int j = 0; j < e->n_units; ++j)
                if (is_enemy(e, i, j) && unit_alive(e->u[j]) && can_see(c, j, i)) o.visible = 1;
        }
        o.team = u.team;
        o.target = u.target;
        o.victim = u.victim;
        o.frame = u.frame;
        for (int t = 0; t < DUEL_N_TARGETS; ++t) o.tslot[t] = u.tslot[t];
        o.wand_spell = u.wand_spell;
        o.wand_target = u.wand_spell >= 0 ? u.wand_target : -1;
        o.wand_ms = u.wand_ms;
    }
    out->dampening = damp_pct(s, e);
    out->n_pillars = e->n_pillars;
    for (int k = 0; k < e->n_pillars; ++k) {
        out->pillars[k][0] = e->pillar_x[k];
        out->pillars[k][1] = e->pillar_y[k];
        out->pillars[k][2] = e->pillar_r[k];
    }
    for (int ob = 0; ob < DUEL_N_ORBS; ++ob) {
        out->orbs[ob].x = e->orbs[ob].x;
        out->orbs[ob].y = e->orbs[ob].y;
        out->orbs[ob].active = e->orbs[ob].active;
        out->orbs[ob].timer_ms = e->orbs[ob].timer_ms;
    }
}

DUEL_API int32_t duel_env_drain_events(DuelSim* s, int32_t env, DuelEvent* out, int32_t max) {
    Env* e = env_at(s, env);
    if (!e || !e->ev) return 0;
    int n = 0;
    while (e->ev_count > 0 && n < max) {
        out[n++] = e->ev[e->ev_head];
        e->ev_head = (e->ev_head + 1) % DUEL_EVENT_RING;
        e->ev_count--;
    }
    return n;
}

DUEL_API void duel_env_obs(DuelSim* s, int32_t env, float* obs, uint8_t* masks) {
    Env* e = env_at(s, env);
    if (!e) return;
    const int MR = mask_rows_of(s) * DUEL_MASK_DIM;
    for (int a = 0; a < e->n_units; ++a) {
        if (obs) write_obs(s, e, a, obs + (size_t)a * s->obs_dim);
        if (masks) write_masks(s, e, a, masks + (size_t)a * MR);
    }
}

DUEL_API void duel_env_bot_action(DuelSim* s, int32_t env, int32_t agent, int32_t bot, int32_t* out) {
    Env* e = env_at(s, env);
    if (!e || agent < 0 || agent >= e->n_units) return;
    int32_t a[DUEL_N_ACT_ARENA] = {0, MV_NONE, FC_KEEP, e->arena ? target_slot_of(e, agent, e->u[agent].target) : 0};
    int keep = e->u[agent].target;
    int focus[2] = {e->bot_focus[0], e->bot_focus[1]};
    bot_action(s, e, agent, bot, a);
    e->u[agent].target = keep;   /* a query: the decision itself is not applied */
    e->bot_focus[0] = focus[0];
    e->bot_focus[1] = focus[1];
    for (int k = 0; k < act_width_of(s); ++k) out[k] = a[k];
}

DUEL_API void duel_env_place(DuelSim* s, int32_t env, int32_t agent, float x, float y, float facing) {
    Env* e = env_at(s, env);
    if (!e || agent < 0 || agent >= e->n_units) return;
    e->u[agent].x = x;
    e->u[agent].y = y;
    e->u[agent].facing = facing;
}

DUEL_API void duel_env_set_debug(DuelSim* s, int32_t env, uint32_t flags) {
    Env* e = env_at(s, env);
    if (e) e->debug = flags;
}

} /* extern "C" */
