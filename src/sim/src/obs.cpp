/* obs.cpp — egocentric observation vector and action masks.
 *
 * One code path both writes values and (in naming mode) emits the feature
 * names, so the layout reported to Python can never drift from the values.
 * Hidden information stays hidden: enemy cooldowns, GCD and swing timer are
 * not observed (a player can't see them); an enemy's cooldowns appear only as
 * a tracker of the uses this unit's team saw (mem.*.cd), as an addon shows. */
#include "internal.h"

/* ABI 17: the max-health feature's scale, from the ruleset (vanilla1121: 5000 for level-60 health); 0 = 40000, the
 * level-80 value upstream divides by */
static inline float hp_norm(const DuelSim* s) { return s->r.g.obs_hp_norm > 0.0f ? s->r.g.obs_hp_norm : 40000.0f; }
#include <cstdio>
#include <cstdarg>
#include <cstdlib>

struct ObsWriter {
    float* out;      /* values (may be null in naming mode) */
    int    n;
    char*  names;    /* naming mode buffer (null = size query only) */
    int    nlen;
    int    npos;
    bool   naming;
    void put(float v) { if (out) out[n] = v; n++; }
    void name(const char* fmt, ...) {
        if (!naming) return;
        char tmp[96];
        va_list ap;
        va_start(ap, fmt);
        int k = vsnprintf(tmp, sizeof tmp, fmt, ap);
        va_end(ap);
        if (k < 0) k = 0;
        if (k > (int)sizeof tmp - 1) k = (int)sizeof tmp - 1;
        if (names && npos + k + 1 < nlen) {
            memcpy(names + npos, tmp, (size_t)k);
            names[npos + k] = '\n';
        }
        npos += k + 1;
    }
};

#define PUT(w, v, ...) do { if ((w).naming) (w).name(__VA_ARGS__); (w).put((float)(v)); } while (0)

static void obs_emit(const DuelSim* s, const Env* e, int agent, ObsWriter& w);
static void obs_emit_arena(const DuelSim* s, const Env* e, int agent, ObsWriter& w);

/* a dummy env for the naming / sizing pass of the current mode */
static Env* layout_env(const DuelSim* s) {
    Env* e = (Env*)calloc(1, sizeof(Env));
    e->arena = s->cfg.mode == MODE_ARENA;
    e->n_units = units_of(s);
    const int ts = e->arena ? e->n_units / 2 : 1;
    for (int k = 0; k < e->n_units; ++k) {
        e->u[k].team = e->arena ? k / ts : k;
        e->u[k].frame = e->arena ? k % ts : 0;
        e->u[k].cls = 0;
        e->u[k].cast_spell = -1;
        e->u[k].max_hp = 1.0f;
        e->u[k].hp = 1.0f;
    }
    arena_frames(e);
    for (int k = 0; k < e->n_units; ++k) e->u[k].target = e->u[k].victim = e->u[k].tslot[0];   /* duel: 1 - k */
    return e;
}

static inline float clip01(float v) { return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v); }
static inline float clipf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

void obs_init_layout(DuelSim* s) {
    s->n_obs_auras = 0;
    for (int i = 0; i < DUEL_MAX_AURAS; ++i) s->aura_obs_slot[i] = -1;
    for (int i = 0; i < s->r.n_auras; ++i) {
        if (s->r.auras[i].flags & AF_HIDDEN) continue;
        s->aura_obs_slot[i] = (int16_t)s->n_obs_auras;
        s->obs_aura_def[s->n_obs_auras++] = (int16_t)i;
    }
    /* dimension = count of a naming pass over a dummy env */
    Env* e = layout_env(s);
    ObsWriter w{nullptr, 0, nullptr, 0, 0, false};
    if (e->arena) obs_emit_arena(s, e, 0, w);
    else obs_emit(s, e, 0, w);
    s->obs_dim = w.n;
    free(e);
}

/* The orbs in the order a unit sees them: the one more to its left first. */
static void orb_order(const Env* e, const Unit& me, int out[DUEL_N_ORBS]) {
    float s[DUEL_N_ORBS];
    for (int o = 0; o < DUEL_N_ORBS; ++o) {
        out[o] = o;
        s[o] = sinf(wrap_pi(atan2f(e->orbs[o].y - me.y, e->orbs[o].x - me.x) - me.facing));
    }
    for (int i = 1; i < DUEL_N_ORBS; ++i)
        for (int j = i; j > 0 && s[out[j]] > s[out[j - 1]]; --j) { int t = out[j]; out[j] = out[j - 1]; out[j - 1] = t; }
}

static void unit_flags(ObsWriter& w, const char* who, const Unit& u, const Ctx& c, bool self) {
    PUT(w, (u.state & US_STUNNED) != 0, "%s.stunned", who);
    PUT(w, (u.state & US_ROOTED) != 0, "%s.rooted", who);
    PUT(w, (u.state & US_FROZEN) != 0, "%s.frozen", who);
    PUT(w, (u.state & US_SILENCED) != 0, "%s.silenced", who);
    PUT(w, u.charging != 0, "%s.charging", who);
    PUT(w, u.cast_spell >= 0, "%s.casting", who);
    PUT(w, in_combat(c, u), "%s.in_combat", who);
    PUT(w, (u.state & US_MOVING) != 0, "%s.moving", who);
    PUT(w, clipf(u.speed_mult, 0.0f, 2.0f), "%s.speed_mult", who);
    PUT(w, (u.state & US_STEALTHED) != 0, "%s.stealthed", who);
    PUT(w, (u.state & US_FEARED) != 0, "%s.feared", who);
    PUT(w, (u.state & US_CONFUSED) != 0, "%s.confused", who);
    PUT(w, (u.state & US_DISARMED) != 0, "%s.disarmed", who);
    PUT(w, (u.state & US_PACIFIED) != 0, "%s.pacified", who);
    PUT(w, (u.state & US_INVULN) != 0, "%s.invulnerable", who);
    PUT(w, (u.state & US_CHANNELING) != 0, "%s.channeling", who);
    PUT(w, self ? (float)u.combo / 5.0f : 0.0f, "%s.combo", who);   /* a victim never sees the rogue's points */
    for (int st = 0; st < 3; ++st) PUT(w, u.stance == st, "%s.stance[%d]", who, st);
    for (int sc = 0; sc < DUEL_N_SCHOOLS; ++sc) PUT(w, clip01((float)u.lock_ms[sc] / 8000.0f), "%s.lock[%d]", who, sc);
}

static void unit_auras(ObsWriter& w, const char* who, const Unit& u, const DuelSim* s) {
    /* the first instance of every observed aura def, found in one pass over the unit's auras (ABI 9: it used to
     * scan the unit once per def; the result is the same) */
    const AuraInst* first[DUEL_MAX_AURAS];
    for (int j = 0; j < s->n_obs_auras; ++j) first[j] = nullptr;
    for (int i = 0; i < u.n_auras; ++i) {
        int def = u.auras[i].def;
        if (def < 0 || def >= DUEL_MAX_AURAS) continue;
        int sl = s->aura_obs_slot[def];
        if (sl >= 0 && !first[sl]) first[sl] = &u.auras[i];
    }
    for (int j = 0; j < s->n_obs_auras; ++j) {
        int def = s->obs_aura_def[j];
        const AuraInst* a = first[j];
        const DuelAuraDef& ad = s->r.auras[def];
        float active = a ? 1.0f : 0.0f;
        float rem = 0.0f, cnt = 0.0f;
        if (a) {
            rem = a->remaining_ms < 0 ? 1.0f : clipf((float)a->remaining_ms / 10000.0f, 0.0f, 3.0f);
            if (ad.charges > 0) cnt = (float)a->charges / (float)ad.charges;
            else if (ad.max_stacks > 1) cnt = (float)a->stacks / (float)ad.max_stacks;
            else cnt = 1.0f;
        }
        PUT(w, active, "%s.aura[%d].active", who, ad.wow_id);
        PUT(w, rem, "%s.aura[%d].remaining", who, ad.wow_id);
        PUT(w, cnt, "%s.aura[%d].count", who, ad.wow_id);
    }
}

static void unit_dr(ObsWriter& w, const char* who, const Unit& u) {
    for (int g = 0; g < DUEL_N_DR; ++g) {
        PUT(w, (float)u.dr_level[g] / 3.0f, "%s.dr[%d].level", who, g);
        PUT(w, clip01((float)u.dr_reset_ms[g] / 18000.0f), "%s.dr[%d].reset", who, g);
    }
}

/* What a healer reads on a unit frame (ABI 10, priest.md §13.1): the absorbs on it (all, and those the observer cast),
 * the observer's own HoT on it (time left), how many Magic debuffs (dispellable off a friend) and Magic buffs
 * (purgeable off a foe) it carries, and its healing modifiers: taken (Mortal Strike, Wound Poison, Focused Will) and
 * done (Unrelenting Assault, Focused Power). Weakened Soul, Grace and the rest are in the aura block. */
static void unit_heal_info(ObsWriter& w, const char* who, const Unit& u, int observer, const DuelSim* s) {
    float ab = 0.0f, ab_mine = 0.0f, hot = 0.0f;
    int nd = 0, nb = 0;
    for (int i = 0; i < u.n_auras && w.out; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = s->r.auras[a.def];
        for (int k = 0; k < ad.n_effects; ++k) {
            int ty = ad.effects[k].type;
            if (ty == AE_ABSORB || ty == AE_MANA_SHIELD) {
                ab += a.amount[k];
                if (a.caster == observer) ab_mine += a.amount[k];
            } else if (ty == AE_PERIODIC_HEAL && a.caster == observer && a.remaining_ms > 0) {
                hot = fmaxf(hot, (float)a.remaining_ms);
            }
        }
        if (!(ad.flags & AF_HIDDEN) && ad.dispel == DISPEL_MAGIC) {
            if (ad.flags & AF_DEBUFF) ++nd;
            else ++nb;
        }
    }
    float mh = u.max_hp > 0.0f ? u.max_hp : 1.0f;
    float taken = (1.0f + u.heal_taken_pct / 100.0f) * (1.0f + u.heal_taken_pos / 100.0f);
    PUT(w, clipf(ab / mh, 0.0f, 2.0f), "%s.absorb", who);
    PUT(w, clipf(ab_mine / mh, 0.0f, 2.0f), "%s.absorb_mine", who);
    PUT(w, clip01(hot / (hp_norm(s) * 0.375f)), "%s.hot_mine", who);   /* 15000 at the level-80 scale */
    PUT(w, clip01((float)nd / 4.0f), "%s.magic_debuffs", who);
    PUT(w, clip01((float)nb / 4.0f), "%s.magic_buffs", who);
    PUT(w, w.out ? clipf(taken, 0.0f, 2.0f) : 1.0f, "%s.heal_taken", who);
    PUT(w, w.out ? clipf(u.heal_done_mult, 0.0f, 2.0f) : 1.0f, "%s.heal_done", who);
}

static void unit_cast(ObsWriter& w, const char* who, const Unit& u, const DuelSim* s) {
    float prog = 0.0f, rem = 0.0f;
    int slot = -1;
    if (u.cast_spell >= 0) {
        prog = u.cast_total_ms > 0 ? 1.0f - (float)u.cast_remaining_ms / (float)u.cast_total_ms : 1.0f;
        rem = (float)u.cast_remaining_ms / 3000.0f;
        slot = s->slot_of_spell[u.cls][u.cast_spell];
    }
    PUT(w, prog, "%s.cast_progress", who);
    PUT(w, rem, "%s.cast_remaining", who);
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) PUT(w, slot == j, "%s.cast_slot[%d]", who, j);
}

/* ---- memory a player keeps (ABI 8) ------------------------------------------------------------
 * OpenAI Five reused an unseen hero's last observation and added "time since last seen", and estimated
 * hidden cooldowns with scripted logic. Here: where the enemy was last seen (relative to me now), how long
 * ago, its health then, the cooldowns it was seen using (what an arena cooldown tracker shows), and recent
 * health changes. None of it is zeroed while the enemy is hidden: that is what memory is for. */
static float hp_now(const Unit& u) { return u.max_hp > 0.0f ? u.hp / u.max_hp : 0.0f; }

/* health change over the last `ms` of game time (ABI 16: a time, converted with the decision period) */
static float hp_delta(const DuelSim* s, const Env* e, const Unit& u, int32_t ms) {
    int idx = e->n_decisions - decisions_in_ms(s->cfg, ms);
    if (idx < 0) idx = 0;
    return clipf(hp_now(u) - u.hp_hist[idx % DUEL_HP_HIST], -1.0f, 1.0f);
}

/* `obs` (and its teammates `mates[0..n_mates)`, in frame order) remember enemy `ti` (-1 = an empty slot): the last
 * sighting, by whoever saw it last (the first of them on a tie) */
static void enemy_memory(ObsWriter& w, const char* who, const DuelSim* s, const Env* e, const Unit& me, int obs,
                         const int* mates, int n_mates, int ti, bool seen_now) {
    const DuelConfig& cfg = s->cfg;
    const Unit* src = nullptr;
    if (ti >= 0) {
        if (e->u[obs].seen_ok[ti]) src = &e->u[obs];
        for (int m = 0; m < n_mates; ++m) {
            int mate = mates[m];
            if (mate >= 0 && e->u[mate].seen_ok[ti] && (!src || e->u[mate].seen_ms[ti] > src->seen_ms[ti]))
                src = &e->u[mate];
        }
    }
    const Unit* en = ti >= 0 ? &e->u[ti] : nullptr;
    bool known = en && (seen_now || src);
    float now = (float)((int64_t)e->tick * cfg.tick_ms);
    float lx = 0.0f, ly = 0.0f;
    if (known) { lx = seen_now ? en->x : src->seen_x[ti]; ly = seen_now ? en->y : src->seen_y[ti]; }
    float dx = lx - me.x, dy = ly - me.y;
    float b = wrap_pi(atan2f(dy, dx) - me.facing);
    PUT(w, known ? 1.0f : 0.0f, "mem.%s.seen", who);
    PUT(w, seen_now || !en ? 0.0f : (src ? clip01((now - (float)src->seen_ms[ti]) / 30000.0f) : 1.0f),
        "mem.%s.seen_ago", who);   /* an empty slot (a 2v2's third enemy) is all zeros */
    PUT(w, known ? clipf(sqrtf(dx * dx + dy * dy) / 40.0f, 0.0f, 2.0f) : 0.0f, "mem.%s.last_dist", who);
    PUT(w, known ? cosf(b) : 0.0f, "mem.%s.last_cos", who);
    PUT(w, known ? sinf(b) : 0.0f, "mem.%s.last_sin", who);
    PUT(w, !en ? 0.0f : (seen_now ? hp_now(*en) : (src ? src->seen_hp[ti] : 1.0f)), "mem.%s.last_hp", who);
    PUT(w, en && seen_now ? hp_delta(s, e, *en, 1000) : 0.0f, "mem.%s.hp_d1", who);
    PUT(w, en && seen_now ? hp_delta(s, e, *en, DUEL_HP_WINDOW_MAX_MS) : 0.0f, "mem.%s.hp_d3", who);
    const DuelClassDef* ek = en ? &s->r.classes[en->cls] : nullptr;
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) {
        float v = 0.0f;
        if (ek && j < ek->n_slots) {
            int32_t end = me.cd_seen_end[ti][j];
            int32_t cd = s->r.spells[ek->slots[j]].cooldown_ms;
            if (end > 0 && cd > 0) v = clip01(((float)end - now) / (float)cd);
        }
        PUT(w, v, "mem.%s.cd[%d]", who, j);
    }
}

static void obs_emit(const DuelSim* s, const Env* e, int agent, ObsWriter& w) {
    Ctx c{const_cast<DuelSim*>(s), const_cast<Env*>(e), &s->r};
    const Unit& me = e->u[agent];
    const int ti = me.target >= 0 ? me.target : 1 - agent;
    const Unit& en = e->u[ti];
    const DuelConfig& cfg = s->cfg;
    const DuelClassDef& km = s->r.classes[me.cls];
    float R = cfg.arena_radius > 0.0f ? cfg.arena_radius : 1.0f;

    PUT(w, 1.0f - (float)e->tick / (float)cfg.max_ticks, "time_left");
    /* the duel countdown: hostile actions wait for the flag; buffs and stealth are allowed */
    float cd_left = cfg.countdown_ms > 0 ? clip01(1.0f - (float)e->tick * (float)cfg.tick_ms / (float)cfg.countdown_ms) : 0.0f;
    PUT(w, cd_left <= 0.0f, "duel.started");
    PUT(w, cd_left, "duel.countdown");

    /* ---- self ---- */
    for (int k = 0; k < s->r.n_classes; ++k) PUT(w, me.cls == k, "self.class[%d]", k);
    PUT(w, me.max_hp > 0.0f ? me.hp / me.max_hp : 0.0f, "self.hp");
    PUT(w, me.max_power > 0.0f ? me.power / me.max_power : 0.0f, "self.power");
    PUT(w, me.max_hp / hp_norm(s), "self.max_hp");
    unit_flags(w, "self", me, c, true);
    unit_cast(w, "self", me, s);
    PUT(w, (float)me.gcd_ms / 1500.0f, "self.gcd");
    PUT(w, km.autoattack && km.weapon_speed > 0.0f ? clip01((float)me.swing_ms / (km.weapon_speed * 1000.0f)) : 0.0f,
        "self.swing");
    PUT(w, km.oh_speed > 0.0f ? clip01((float)me.oh_swing_ms / (km.oh_speed * 1000.0f)) : 0.0f, "self.oh_swing");
    PUT(w, me.next_swing >= 0, "self.next_swing");
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) {
        float v = 0.0f;
        if (j < km.n_slots) {
            int sp = km.slots[j];
            int cd = s->r.spells[sp].cooldown_ms;
            v = cd > 0 ? clip01((float)me.cd_ms[sp] / (float)cd) : 0.0f;
        }
        PUT(w, v, "self.cd[%d]", j);
    }
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) {
        float v = 0.0f;
        if (j < km.n_slots && w.out) v = try_cast(c, agent, km.slots[j], true) == FAIL_NONE ? 1.0f : 0.0f;
        PUT(w, v, "self.usable[%d]", j);
    }
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) {   /* own pending spell-queue requests */
        float v = 0.0f;
        if (j < km.n_slots)
            for (int q = 0; q < me.n_queue; ++q) if (me.queue[q] == km.slots[j]) v = 1.0f;
        PUT(w, v, "self.queued[%d]", j);
    }
    unit_auras(w, "self", me, s);
    unit_dr(w, "self", me);
    unit_heal_info(w, "self", me, agent, s);   /* ABI 10 */

    /* ---- enemy (only what a player can see; nothing but the class while stealthed and unseen) ---- */
    bool vis = !w.out || can_see(c, agent, ti);
    for (int k = 0; k < s->r.n_classes; ++k) PUT(w, en.cls == k, "enemy.class[%d]", k);
    PUT(w, en.max_hp / hp_norm(s), "enemy.max_hp");
    PUT(w, vis ? 1.0f : 0.0f, "enemy.visible");
    int hide0 = w.n;
    PUT(w, en.max_hp > 0.0f ? en.hp / en.max_hp : 0.0f, "enemy.hp");
    PUT(w, en.max_power > 0.0f ? en.power / en.max_power : 0.0f, "enemy.power");
    unit_flags(w, "enemy", en, c, false);
    unit_cast(w, "enemy", en, s);
    unit_auras(w, "enemy", en, s);
    unit_dr(w, "enemy", en);
    unit_heal_info(w, "enemy", en, agent, s);   /* ABI 10 */

    /* ---- geometry: self ---- */
    float rm = sqrtf(me.x * me.x + me.y * me.y), re = sqrtf(en.x * en.x + en.y * en.y);
    float edge_m, edge_e;
    if (cfg.arena_shape == ARENA_SQUARE) {
        edge_m = R - fmaxf(fabsf(me.x), fabsf(me.y));
        edge_e = R - fmaxf(fabsf(en.x), fabsf(en.y));
    } else {
        edge_m = R - rm;
        edge_e = R - re;
    }
    float cf = cosf(me.facing), sf = sinf(me.facing);
    int hide1 = w.n;   /* the enemy block ends here; self geometry is always known */
    PUT(w, me.x / R, "geo.self_x");
    PUT(w, me.y / R, "geo.self_y");
    PUT(w, edge_m / R, "geo.self_edge");
    /* duel flag: a player sees it and gets a "leaving the duel area" countdown */
    float FR = cfg.flag_out_radius > 0.0f ? cfg.flag_out_radius : 50.0f;
    float fxm = e->flag_x - me.x, fym = e->flag_y - me.y;
    float fxe = e->flag_x - en.x, fye = e->flag_y - en.y;
    float fb = wrap_pi(atan2f(fym, fxm) - me.facing);
    PUT(w, clipf(sqrtf(fxm * fxm + fym * fym) / FR, 0.0f, 3.0f), "geo.flag_dist");
    PUT(w, cosf(fb), "geo.flag_cos");
    PUT(w, sinf(fb), "geo.flag_sin");
    PUT(w, cfg.flag_timeout_ms > 0 ? clip01((float)me.oob_ms / (float)cfg.flag_timeout_ms) : 0.0f, "self.oob");
    PUT(w, clipf((me.vx * cf + me.vy * sf) / 7.0f, -2.0f, 2.0f), "geo.self_v_fwd");
    PUT(w, clipf((-me.vx * sf + me.vy * cf) / 7.0f, -2.0f, 2.0f), "geo.self_v_left");
    /* Shadow Sight orbs ("the eye"): seen by both. The two are alike, so they are listed left to right as
     * this unit sees them: a fixed order would tell each duellist which slot it is in (orb 0 always lies
     * on slot 0's left and on slot 1's right). */
    int oord[DUEL_N_ORBS];
    orb_order(e, me, oord);
    for (int o = 0; o < DUEL_N_ORBS; ++o) {
        const Orb& b = e->orbs[oord[o]];
        float ox = b.x - me.x, oy = b.y - me.y;
        float ob = wrap_pi(atan2f(oy, ox) - me.facing);
        PUT(w, b.active ? 1.0f : 0.0f, "orb[%d].active", o);
        PUT(w, b.timer_ms < 0 ? 1.0f : clip01((float)b.timer_ms / 90000.0f), "orb[%d].timer", o);
        PUT(w, clipf(sqrtf(ox * ox + oy * oy) / 40.0f, 0.0f, 3.0f), "orb[%d].dist", o);
        PUT(w, cosf(ob), "orb[%d].cos", o);
        PUT(w, sinf(ob), "orb[%d].sin", o);
    }

    /* ---- geometry: enemy (hidden while unseen) ---- */
    int hide2 = w.n;
    float d = unit_dist(me, en);
    float rel = wrap_pi(bearing(me, en) - me.facing);
    float erel = wrap_pi(bearing(en, me) - en.facing);
    PUT(w, clipf(d / 40.0f, 0.0f, 2.0f), "geo.dist");
    PUT(w, cosf(rel), "geo.bearing_cos");
    PUT(w, sinf(rel), "geo.bearing_sin");
    PUT(w, cosf(erel), "geo.enemy_facing_cos");
    PUT(w, sinf(erel), "geo.enemy_facing_sin");
    PUT(w, has_in_arc(me, en, DUEL_PI), "geo.enemy_in_front");
    PUT(w, has_in_arc(en, me, DUEL_PI), "geo.me_in_enemy_front");
    PUT(w, d < melee_reach(c, me, en), "geo.in_melee");
    PUT(w, en.x / R, "geo.enemy_x");
    PUT(w, en.y / R, "geo.enemy_y");
    PUT(w, edge_e / R, "geo.enemy_edge");
    PUT(w, clipf(sqrtf(fxe * fxe + fye * fye) / FR, 0.0f, 3.0f), "geo.enemy_flag_dist");
    PUT(w, clipf((en.vx * cf + en.vy * sf) / 7.0f, -2.0f, 2.0f), "geo.enemy_v_fwd");
    PUT(w, clipf((-en.vx * sf + en.vy * cf) / 7.0f, -2.0f, 2.0f), "geo.enemy_v_left");
    int hide3 = w.n;
    if (!vis && w.out) {
        for (int k = hide0; k < hide1; ++k) w.out[k] = 0.0f;
        for (int k = hide2; k < hide3; ++k) w.out[k] = 0.0f;
    }
    /* spells in flight */
    float in_n = 0.0f, in_t = 0.0f, out_n = 0.0f, out_t = 0.0f;
    for (int i = 0; i < e->n_proj; ++i) {
        const Proj& p = e->proj[i];
        float t = (float)p.land_ms / 2000.0f;
        if (p.dst == agent) { in_n += 1.0f; in_t = in_n == 1.0f ? t : fminf(in_t, t); }
        else { out_n += 1.0f; out_t = out_n == 1.0f ? t : fminf(out_t, t); }
    }
    PUT(w, in_n / 2.0f, "geo.incoming_n");
    PUT(w, in_t, "geo.incoming_t");
    PUT(w, out_n / 2.0f, "geo.outgoing_n");
    PUT(w, out_t, "geo.outgoing_t");
    /* ---- memory (ABI 8) ---- */
    PUT(w, hp_delta(s, e, me, 1000), "mem.self.hp_d1");
    PUT(w, hp_delta(s, e, me, DUEL_HP_WINDOW_MAX_MS), "mem.self.hp_d3");
    enemy_memory(w, "enemy", s, e, me, agent, nullptr, 0, ti, vis);
}

/* ---- arena observation (ABI 9: 2v2 and 3v3 share one layout) -------------------------------------------------
 * self (as in the duel, usable[] against the current target), then the allies (always known) and the enemies in the
 * unit's own frame order (arena_frames: by class, then by the place in the gate formation; never by env slot or
 * team), the same order as the target slots. Every ally and enemy block has a presence flag: a 2v2 leaves ally1 and
 * enemy2 empty (zeros). An enemy block is filled while any teammate sees that enemy (arena frames, voice) and zeroed
 * while none does. Then who targets whom (in this unit's frame), the geometry to each unit, the orbs, the pillars,
 * spells in flight, and the memory (mem.*), again in the frame order. */
static void other_block(ObsWriter& w, const char* who, const Unit& o, const Ctx& c, const DuelSim* s, bool present,
                        bool known, int observer) {
    PUT(w, present ? 1.0f : 0.0f, "%s.present", who);
    for (int k = 0; k < s->r.n_classes; ++k) PUT(w, present && o.cls == k, "%s.class[%d]", who, k);
    PUT(w, present ? o.max_hp / hp_norm(s) : 0.0f, "%s.max_hp", who);
    PUT(w, present && o.match_immune ? 1.0f : 0.0f, "%s.match_immune", who);   /* ABI 14, like max_hp: always known */
    PUT(w, present && unit_alive(o) ? 1.0f : 0.0f, "%s.alive", who);
    PUT(w, known ? 1.0f : 0.0f, "%s.known", who);
    int h0 = w.n;
    PUT(w, o.max_hp > 0.0f ? o.hp / o.max_hp : 0.0f, "%s.hp", who);
    PUT(w, o.max_power > 0.0f ? o.power / o.max_power : 0.0f, "%s.power", who);
    unit_flags(w, who, o, c, false);
    unit_cast(w, who, o, s);
    unit_auras(w, who, o, s);
    unit_dr(w, who, o);
    unit_heal_info(w, who, o, observer, s);   /* ABI 10 */
    if (!known && w.out)
        for (int k = h0; k < w.n; ++k) w.out[k] = 0.0f;
}

/* whom `o` has selected, in my frame (enemy 0-2, me, ally 0-1); zeros while it is unknown */
static void target_in_frame(ObsWriter& w, const char* who, const Unit& me, const Unit& o, bool known) {
    for (int t = 0; t < DUEL_N_TARGETS; ++t)
        PUT(w, known && me.tslot[t] >= 0 && o.target == me.tslot[t], "%s.target[%d]", who, t);
}

static void other_geo(ObsWriter& w, const char* who, const Unit& me, const Unit& o, const Ctx& c, float R, bool known) {
    int h0 = w.n;
    float d = unit_dist(me, o);
    float rel = wrap_pi(bearing(me, o) - me.facing);
    float orel = wrap_pi(bearing(o, me) - o.facing);
    float cf = cosf(me.facing), sf = sinf(me.facing);
    float edge = c.s->cfg.arena_shape == ARENA_SQUARE ? R - fmaxf(fabsf(o.x), fabsf(o.y)) : R - sqrtf(o.x * o.x + o.y * o.y);
    PUT(w, clipf(d / 40.0f, 0.0f, 2.0f), "geo.%s.dist", who);
    PUT(w, cosf(rel), "geo.%s.bearing_cos", who);
    PUT(w, sinf(rel), "geo.%s.bearing_sin", who);
    PUT(w, cosf(orel), "geo.%s.facing_cos", who);
    PUT(w, sinf(orel), "geo.%s.facing_sin", who);
    PUT(w, has_in_arc(me, o, DUEL_PI), "geo.%s.in_front", who);
    PUT(w, has_in_arc(o, me, DUEL_PI), "geo.%s.me_in_front", who);
    PUT(w, d < melee_reach(c, me, o), "geo.%s.in_melee", who);
    PUT(w, o.x / R, "geo.%s.x", who);
    PUT(w, o.y / R, "geo.%s.y", who);
    PUT(w, edge / R, "geo.%s.edge", who);
    PUT(w, clipf((o.vx * cf + o.vy * sf) / 7.0f, -2.0f, 2.0f), "geo.%s.v_fwd", who);
    PUT(w, clipf((-o.vx * sf + o.vy * cf) / 7.0f, -2.0f, 2.0f), "geo.%s.v_left", who);
    PUT(w, in_los(c.e, me.x, me.y, o.x, o.y) ? 1.0f : 0.0f, "geo.%s.los", who);
    if (!known && w.out)
        for (int k = h0; k < w.n; ++k) w.out[k] = 0.0f;
}

static void obs_emit_arena(const DuelSim* s, const Env* e, int agent, ObsWriter& w) {
    Ctx c{const_cast<DuelSim*>(s), const_cast<Env*>(e), &s->r};
    const Unit& me = e->u[agent];
    const DuelConfig& cfg = s->cfg;
    const DuelClassDef& km = s->r.classes[me.cls];
    float R = cfg.arena_radius > 0.0f ? cfg.arena_radius : 1.0f;
    static const Unit none{};
    int en[DUEL_N_ENEMY_SLOTS], al[DUEL_N_ALLY_SLOTS];   /* env slots in my frame order, -1 = empty */
    for (int k = 0; k < DUEL_N_ENEMY_SLOTS; ++k) en[k] = me.tslot[k];
    for (int k = 0; k < DUEL_N_ALLY_SLOTS; ++k) al[k] = me.tslot[DUEL_SLOT_ALLY0 + k];

    PUT(w, 1.0f - (float)e->tick / (float)cfg.max_ticks, "time_left");
    float cd_left = cfg.countdown_ms > 0 ? clip01(1.0f - (float)e->tick * (float)cfg.tick_ms / (float)cfg.countdown_ms) : 0.0f;
    PUT(w, cd_left <= 0.0f, "arena.started");
    PUT(w, cd_left, "arena.countdown");
    PUT(w, cfg.arena_heal_done_pct / 100.0f, "arena.heal_done");   /* the 3.3.5a arena healing-done % (-0.1) */
    PUT(w, damp_pct(s, e) / 100.0f, "arena.dampening");            /* the growing dampening (0 while off) */

    /* ---- self ---- */
    for (int k = 0; k < s->r.n_classes; ++k) PUT(w, me.cls == k, "self.class[%d]", k);
    PUT(w, unit_alive(me) ? 1.0f : 0.0f, "self.alive");
    PUT(w, me.max_hp > 0.0f ? me.hp / me.max_hp : 0.0f, "self.hp");
    PUT(w, me.max_power > 0.0f ? me.power / me.max_power : 0.0f, "self.power");
    PUT(w, me.max_hp / hp_norm(s), "self.max_hp");
    PUT(w, me.match_immune ? 1.0f : 0.0f, "self.match_immune");   /* ABI 14 */
    unit_flags(w, "self", me, c, true);
    unit_cast(w, "self", me, s);
    PUT(w, (float)me.gcd_ms / 1500.0f, "self.gcd");
    PUT(w, km.autoattack && km.weapon_speed > 0.0f ? clip01((float)me.swing_ms / (km.weapon_speed * 1000.0f)) : 0.0f,
        "self.swing");
    PUT(w, km.oh_speed > 0.0f ? clip01((float)me.oh_swing_ms / (km.oh_speed * 1000.0f)) : 0.0f, "self.oh_swing");
    PUT(w, me.next_swing >= 0, "self.next_swing");
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) {
        float v = 0.0f;
        if (j < km.n_slots) {
            int sp = km.slots[j];
            int cd = s->r.spells[sp].cooldown_ms;
            v = cd > 0 ? clip01((float)me.cd_ms[sp] / (float)cd) : 0.0f;
        }
        PUT(w, v, "self.cd[%d]", j);
    }
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) {   /* against the current target */
        float v = 0.0f;
        if (j < km.n_slots && w.out) v = try_cast(c, agent, km.slots[j], true) == FAIL_NONE ? 1.0f : 0.0f;
        PUT(w, v, "self.usable[%d]", j);
    }
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) {
        float v = 0.0f;
        for (int q = 0; q < me.n_queue && j < km.n_slots; ++q) if (me.queue[q] == km.slots[j]) v = 1.0f;
        PUT(w, v, "self.queued[%d]", j);
    }
    unit_auras(w, "self", me, s);
    unit_dr(w, "self", me);
    unit_heal_info(w, "self", me, agent, s);   /* ABI 10 */
    for (int t = 0; t < DUEL_N_TARGETS; ++t) PUT(w, me.tslot[t] >= 0 && me.target == me.tslot[t], "self.target[%d]", t);
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t)   /* combo points sit on one enemy */
        PUT(w, en[t] >= 0 && me.combo_target == en[t] ? (float)me.combo / 5.0f : 0.0f, "self.combo_on[%d]", t);

    /* ---- allies (always known) ---- */
    char who[16];
    for (int k = 0; k < DUEL_N_ALLY_SLOTS; ++k) {
        snprintf(who, sizeof who, "ally%d", k);
        bool present = al[k] >= 0;
        const Unit& o = present ? e->u[al[k]] : none;
        other_block(w, who, o, c, s, present, present, agent);
        target_in_frame(w, who, me, o, present);
    }

    /* ---- enemies ---- */
    bool known[DUEL_N_ENEMY_SLOTS];
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
        snprintf(who, sizeof who, "enemy%d", t);
        bool present = en[t] >= 0;
        const Unit& o = present ? e->u[en[t]] : none;
        bool i_see = present && (!w.out || (unit_alive(me) && can_see(c, agent, en[t])));   /* the dead see nothing */
        known[t] = i_see;
        for (int k = 0; k < DUEL_N_ALLY_SLOTS && present && !known[t]; ++k)
            if (al[k] >= 0 && unit_alive(e->u[al[k]]) && can_see(c, al[k], en[t])) known[t] = true;
        PUT(w, i_see ? 1.0f : 0.0f, "%s.visible", who);
        other_block(w, who, o, c, s, present, known[t], agent);
        target_in_frame(w, who, me, o, known[t]);
    }

    /* ---- geometry ---- */
    float cf = cosf(me.facing), sf = sinf(me.facing);
    float edge_m = cfg.arena_shape == ARENA_SQUARE ? R - fmaxf(fabsf(me.x), fabsf(me.y)) : R - sqrtf(me.x * me.x + me.y * me.y);
    PUT(w, me.x / R, "geo.self_x");
    PUT(w, me.y / R, "geo.self_y");
    PUT(w, edge_m / R, "geo.self_edge");
    PUT(w, clipf((me.vx * cf + me.vy * sf) / 7.0f, -2.0f, 2.0f), "geo.self_v_fwd");
    PUT(w, clipf((-me.vx * sf + me.vy * cf) / 7.0f, -2.0f, 2.0f), "geo.self_v_left");
    int oord[DUEL_N_ORBS];
    orb_order(e, me, oord);   /* left to right as this unit sees them (a fixed order would give away the team) */
    for (int o = 0; o < DUEL_N_ORBS; ++o) {
        const Orb& b = e->orbs[oord[o]];
        float ox = b.x - me.x, oy = b.y - me.y;
        float ob = wrap_pi(atan2f(oy, ox) - me.facing);
        PUT(w, b.active ? 1.0f : 0.0f, "orb[%d].active", o);
        PUT(w, b.timer_ms < 0 ? 1.0f : clip01((float)b.timer_ms / 90000.0f), "orb[%d].timer", o);
        PUT(w, clipf(sqrtf(ox * ox + oy * oy) / 40.0f, 0.0f, 3.0f), "orb[%d].dist", o);
        PUT(w, cosf(ob), "orb[%d].cos", o);
        PUT(w, sinf(ob), "orb[%d].sin", o);
    }
    /* the arena's pillars, nearest first (zeros where there are none): a fixed order would give away
     * the team, since mirroring the arena maps pillar k onto pillar k + 2 */
    int pord[DUEL_MAX_PILLARS];
    float pd2[DUEL_MAX_PILLARS];
    for (int k = 0; k < e->n_pillars; ++k) {
        pord[k] = k;
        float dx = e->pillar_x[k] - me.x, dy = e->pillar_y[k] - me.y;
        pd2[k] = dx * dx + dy * dy;
    }
    for (int i = 1; i < e->n_pillars; ++i)
        for (int j = i; j > 0 && pd2[pord[j]] < pd2[pord[j - 1]]; --j) { int t = pord[j]; pord[j] = pord[j - 1]; pord[j - 1] = t; }
    for (int q = 0; q < DUEL_MAX_PILLARS; ++q) {
        bool on = q < e->n_pillars;
        int k = on ? pord[q] : 0;
        float px = on ? e->pillar_x[k] - me.x : 0.0f, py = on ? e->pillar_y[k] - me.y : 0.0f;
        float pb = wrap_pi(atan2f(py, px) - me.facing);
        PUT(w, on ? clipf(sqrtf(px * px + py * py) / 40.0f, 0.0f, 2.0f) : 0.0f, "pillar[%d].dist", q);
        PUT(w, on ? cosf(pb) : 0.0f, "pillar[%d].cos", q);
        PUT(w, on ? sinf(pb) : 0.0f, "pillar[%d].sin", q);
        PUT(w, on ? e->pillar_r[k] / 5.0f : 0.0f, "pillar[%d].radius", q);
    }
    for (int k = 0; k < DUEL_N_ALLY_SLOTS; ++k) {
        snprintf(who, sizeof who, "ally%d", k);
        other_geo(w, who, me, al[k] >= 0 ? e->u[al[k]] : none, c, R, al[k] >= 0);
    }
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
        snprintf(who, sizeof who, "enemy%d", t);
        other_geo(w, who, me, en[t] >= 0 ? e->u[en[t]] : none, c, R, known[t]);
    }
    /* spells in flight: at me, at each ally (from the enemies), from me */
    float in_n = 0.0f, in_t = 0.0f, out_n = 0.0f, out_t = 0.0f, al_n[DUEL_N_ALLY_SLOTS] = {0.0f, 0.0f};
    for (int i = 0; i < e->n_proj; ++i) {
        const Proj& p = e->proj[i];
        float t = (float)p.land_ms / 2000.0f;
        if (p.dst == agent) { in_n += 1.0f; in_t = in_n == 1.0f ? t : fminf(in_t, t); }
        else
            for (int k = 0; k < DUEL_N_ALLY_SLOTS; ++k)
                if (al[k] >= 0 && p.dst == al[k] && is_enemy(e, agent, p.src)) al_n[k] += 1.0f;
        if (p.src == agent) { out_n += 1.0f; out_t = out_n == 1.0f ? t : fminf(out_t, t); }
    }
    PUT(w, in_n / 2.0f, "geo.incoming_n");
    PUT(w, in_t, "geo.incoming_t");
    for (int k = 0; k < DUEL_N_ALLY_SLOTS; ++k) PUT(w, al_n[k] / 2.0f, "geo.ally%d.incoming_n", k);
    PUT(w, out_n / 2.0f, "geo.outgoing_n");
    PUT(w, out_t, "geo.outgoing_t");
    /* ---- memory (ABI 8, in the frame order since ABI 9): the team's last sighting of each enemy, its cooldowns as
     * seen used, health changes ---- */
    PUT(w, hp_delta(s, e, me, 1000), "mem.self.hp_d1");
    PUT(w, hp_delta(s, e, me, DUEL_HP_WINDOW_MAX_MS), "mem.self.hp_d3");
    for (int k = 0; k < DUEL_N_ALLY_SLOTS; ++k) {
        PUT(w, al[k] >= 0 ? hp_delta(s, e, e->u[al[k]], 1000) : 0.0f, "mem.ally%d.hp_d1", k);
        PUT(w, al[k] >= 0 ? hp_delta(s, e, e->u[al[k]], DUEL_HP_WINDOW_MAX_MS) : 0.0f, "mem.ally%d.hp_d3", k);
    }
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
        snprintf(who, sizeof who, "enemy%d", t);
        enemy_memory(w, who, s, e, me, agent, al, DUEL_N_ALLY_SLOTS, en[t], known[t]);
    }
}

void write_obs(DuelSim* s, Env* e, int agent, float* out) {
    ObsWriter w{out, 0, nullptr, 0, 0, false};
    if (e->arena) obs_emit_arena(s, e, agent, w);
    else obs_emit(s, e, agent, w);
}

/* The policy's mask also hides a spell that would change nothing now. The engine still casts it, as
 * AzerothCore does, for bots and API callers:
 *  - a cooldown reset (Cold Snap, Preparation) while none of the spells it resets is cooling down;
 *  - a crowd-control breaker (the PvP trinket, Will of the Forsaken: a purge-on-apply mechanic immunity of
 *    at most 1 s) while the unit has no aura it would remove. */
static bool does_nothing_now(const Ctx& c, int agent, int spell) {
    const DuelSpellDef& sd = c.r->spells[spell];
    const Unit& u = c.e->u[agent];
    if (sd.n_effects <= 0) return false;
    for (int x = 0; x < sd.n_effects; ++x) {
        const DuelEffectDef& ef = sd.effects[x];
        if (ef.type == EFF_RESET_COOLDOWNS) {
            for (int s2 = 0; s2 < c.r->n_spells; ++s2)
                if ((c.r->spells[s2].cd_groups & (uint32_t)ef.misc) && u.cd_ms[s2] > 0) return false;
            continue;
        }
        if (ef.type == EFF_APPLY_AURA && ef.target == TGT_SELF && ef.aura >= 0) {
            const DuelAuraDef& ad = c.r->auras[ef.aura];
            if (!(ad.flags & AF_PURGE_ON_APPLY) || ad.duration_ms <= 0 || ad.duration_ms > 1000 || ad.n_effects <= 0)
                return false;
            uint32_t im = 0;
            for (int k = 0; k < ad.n_effects; ++k) {
                if (ad.effects[k].type != AE_MECHANIC_IMMUNITY) return false;
                im |= (uint32_t)ad.effects[k].misc;
            }
            for (int i = 0; i < u.n_auras; ++i)   /* what the purge would remove (combat.cpp aura_apply) */
                if (u.auras[i].def >= 0 && u.auras[i].caster != agent && (c.r->auras[u.auras[i].def].mechanic & im))
                    return false;
            continue;
        }
        return false;   /* any other effect does something */
    }
    return true;
}

/* One ability's mask bit against the unit's current target: castable now, or in the queue window (a request in the
 * last 400 ms of a GCD or cast counts when only the timing is missing: everything else, power, stance, combo points,
 * stealth, range, line of sight, must already hold, as the client checks), and not a spell that would do nothing. */
static uint8_t mask_one(Ctx& c, int agent, int spell) {
    int fail = try_cast(c, agent, spell, true);
    bool timing = fail == FAIL_GCD || fail == FAIL_CASTING || fail == FAIL_COOLDOWN;
    int ok = fail == FAIL_NONE || (timing && cast_queueable(c, agent, spell) &&
                                   try_cast_untimed(c, agent, spell) == FAIL_NONE);
    if (ok && does_nothing_now(c, agent, spell)) ok = 0;
    return (uint8_t)ok;
}

void write_mask(DuelSim* s, Env* e, int agent, uint8_t* out) {
    Ctx c{s, e, &s->r};
    const Unit& u = e->u[agent];
    const DuelClassDef& k = s->r.classes[u.cls];
    out[0] = 1;
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j)
        out[1 + j] = (j < k.n_slots && unit_alive(u)) ? mask_one(c, agent, k.slots[j]) : (uint8_t)0;
}

/* The duel's one mask row, or (arena) one row per target slot of the unit's frame (enemy 0-2, itself, ally 0-1):
 * the ability mask as if that slot were the target, since the target is chosen in the same decision as the
 * ability. Entry 0 ("no ability") of a row says whether the slot can be selected at all (target_selectable), so an
 * absent, dead or unseen unit has a row of zeros; the unit's own row always has entry 0. By side: a hostile spell is
 * valid on enemy rows only, a friendly one (SF2_FRIENDLY) on its own and its allies' rows, SF2_ANY_TARGET on every
 * row; a spell without a target (SF_NO_TARGET, finishers aside: their combo points sit on one target) does not
 * depend on the target, so it is checked once and is the same on every selectable row. */
void write_masks(DuelSim* s, Env* e, int agent, uint8_t* out) {
    if (!e->arena) { write_mask(s, e, agent, out); return; }
    Ctx c{s, e, &s->r};
    Unit& u = e->u[agent];
    const DuelClassDef& k = s->r.classes[u.cls];
    memset(out, 0, (size_t)DUEL_N_TARGETS * DUEL_MASK_DIM);
    out[(size_t)DUEL_SLOT_SELF * DUEL_MASK_DIM] = 1;
    if (!unit_alive(u)) return;
    const int keep = u.target;
    int8_t free_bit[DUEL_MAX_SLOTS];
    for (int j = 0; j < DUEL_MAX_SLOTS; ++j) free_bit[j] = -1;
    for (int t = 0; t < DUEL_N_TARGETS; ++t) {
        int ti = u.tslot[t];
        if (ti < 0 || !target_selectable(c, agent, ti)) continue;
        uint8_t* row = out + (size_t)t * DUEL_MASK_DIM;
        row[0] = 1;
        u.target = ti;
        for (int j = 0; j < k.n_slots; ++j) {
            int sp = k.slots[j];
            const DuelSpellDef& sd = s->r.spells[sp];
            if ((sd.flags & SF_NO_TARGET) && !(sd.flags & SF_FINISHER)) {
                if (free_bit[j] < 0) free_bit[j] = (int8_t)mask_one(c, agent, sp);
                row[1 + j] = (uint8_t)free_bit[j];
            } else {
                row[1 + j] = spell_side_ok(c, agent, ti, sp) ? mask_one(c, agent, sp) : (uint8_t)0;
            }
        }
    }
    u.target = keep;
}

int obs_layout_text(const DuelSim* s, char* buf, int len) {
    Env* e = layout_env(s);
    ObsWriter w{nullptr, 0, buf, len, 0, true};
    if (e->arena) obs_emit_arena(s, e, 0, w);
    else obs_emit(s, e, 0, w);
    free(e);
    if (buf && len > 0) buf[w.npos < len ? w.npos : len - 1] = 0;
    return w.npos + 1;
}
