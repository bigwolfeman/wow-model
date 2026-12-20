/* combat.cpp — casting, hit tables, damage, auras, diminishing returns,
 * procs, melee swings, projectiles and charges; since ABI 5 also stances,
 * combo points, stealth, interrupts and school lockouts, absorbs,
 * immunities, dispels, cooldown resets, dual wield, on-next-swing attacks,
 * channels and periodic triggered spells.
 *
 * Formulas follow AzerothCore (3.3.5a) as documented in docs/research/
 * mechanics_*.md; constants live in DuelGlobals so they are data, not code. */
#include "internal.h"

static inline const DuelClassDef& K(const Ctx& c, const Unit& u) { return c.r->classes[u.cls]; }
static inline const DuelGlobals& G(const Ctx& c) { return c.r->g; }
static inline const DuelSpellDef& SP(const Ctx& c, int s) { return c.r->spells[s]; }
static inline const DuelAuraDef& AD(const Ctx& c, int a) { return c.r->auras[a]; }

static void fire_procs(Ctx& c, int owner, uint32_t events, int spell, int aura_def, int target, int amount);
static void spell_effects(Ctx& c, int ui, int ti, int spell, const SpellHit& h, bool aoe_only = false);
static void trigger_spell(Ctx& c, int ui, int spell, int ti);
static void cast_finish(Ctx& c, int ui, int spell, int ti);

/* ---- small queries --------------------------------------------------------- */
bool unit_loc(const Unit& u) { return (u.state & (US_STUNNED | US_FEARED | US_CONFUSED)) != 0; }

/* Spell::CheckCasterAuras (mechanics_v2 §3.6). SF_USABLE_STUNNED / SF_USABLE_FEARED / SF_USABLE_LOC are
 * ATTR5_ALLOW_WHILE_STUNNED / FLEEING / CONFUSED. A stun only allows ALLOW_WHILE_STUNNED spells when every
 * stun aura's mechanic is STUN, FREEZE or HORROR (Sap, Gouge, the cower and Ice Block are "not a stun").
 * An SF2_ESCAPE spell (IMMUNITY_PURGES_EFFECT) ignores the preventing auras its own immunity covers: the
 * PvP trinket, Will of the Forsaken, Berserker Rage, Blink, Ice Block. Silence and pacify follow
 * PreventionType; as the game client greys silenced spells out, the escape path does not lift them.
 * A pet's own spell (SF2_PET_AI: Freeze, cast by the Water Elemental on the mage's command) is checked against the
 * pet, not the owner (PetHandler.cpp:330-420, 1011-1083: no owner state check), and the abstract pets cannot be
 * crowd-controlled: the owner's stun, Ice Block, silence or lockout never stop it. */
int cast_permission(const Ctx& c, int ui, int spell) {
    const Unit& u = c.e->u[ui];
    const DuelSpellDef& sd = c.r->spells[spell];
    if (sd.flags2 & SF2_PET_AI) return FAIL_NONE;
    const uint32_t stun_ok = MECH_STUN | MECH_FREEZE | MECH_HORROR;
    int prevented = FAIL_NONE;
    if (u.state & US_STUNNED) {
        if (sd.flags & SF_USABLE_STUNNED) {
            for (int i = 0; i < u.n_auras && prevented == FAIL_NONE; ++i) {
                if (u.auras[i].def < 0) continue;
                const DuelAuraDef& ad = c.r->auras[u.auras[i].def];
                for (int k = 0; k < ad.n_effects; ++k)
                    if (ad.effects[k].type == AE_STUN && ad.mechanic && (ad.mechanic & ~stun_ok)) prevented = FAIL_STUNNED;
            }
        } else prevented = FAIL_STUNNED;
    } else if ((u.state & US_CONFUSED) && !(sd.flags & SF_USABLE_LOC)) prevented = FAIL_LOC;
    else if ((u.state & US_FEARED) && !(sd.flags & SF_USABLE_FEARED)) prevented = FAIL_LOC;
    if (prevented != FAIL_NONE && (sd.flags2 & SF2_ESCAPE)) {
        uint32_t im = c.s->spell_imm_mech[spell], is = c.s->spell_imm_school[spell];
        for (int i = 0; i < u.n_auras; ++i) {
            if (u.auras[i].def < 0) continue;
            const DuelAuraDef& ad = c.r->auras[u.auras[i].def];
            if ((ad.mechanic & im) || ((is >> ad.school) & 1u)) continue;
            for (int k = 0; k < ad.n_effects; ++k) {
                int t = ad.effects[k].type;
                if (t == AE_STUN && !((sd.flags & SF_USABLE_STUNNED) && (ad.mechanic & MECH_STUN))) return FAIL_STUNNED;
                if (t == AE_CONFUSE && !(sd.flags & SF_USABLE_LOC)) return FAIL_LOC;
                if (t == AE_FEAR && !(sd.flags & SF_USABLE_FEARED)) return FAIL_LOC;
            }
        }
        prevented = FAIL_NONE;
    }
    if (prevented != FAIL_NONE) return prevented;
    if ((u.state & US_SILENCED) && (sd.flags2 & SF2_PREV_SILENCE)) return FAIL_SILENCED;
    if ((u.state & US_PACIFIED) && (sd.flags2 & SF2_PREV_PACIFY)) return FAIL_PACIFIED;
    return FAIL_NONE;
}

/* Player::HasItemFitToSpellRequirements (P:12811-12846): a weapon spell needs a usable fitting item in any hand
 * (a disarmed slot is hidden). Melee spells: the main hand, or an off-hand weapon that is not disarmed; ranged
 * (thrown) spells: the ranged slot. */
static bool weapon_usable(const Ctx& c, const Unit& u, const DuelSpellDef& sd) {
    if (!(sd.flags & SF_REQ_WEAPON)) return true;
    if (sd.flags2 & SF2_RANGED) return !u.disarm_ranged;
    return !(u.state & US_DISARMED) || (c.r->classes[u.cls].oh_speed > 0.0f && !u.disarm_oh);
}
static inline float unit_ap(const Ctx& c, const Unit& u) { return K(c, u).attack_power + u.ap_bonus; }

/* Leeway (Object.cpp): 2.66 yd only when BOTH units move forward or strafe (not pure
 * backpedal) and neither walks. */
static float leeway(const Ctx& c, const Unit& a, const Unit& b) {
    return (a.lee_move && b.lee_move) ? G(c).melee_leeway : 0.0f;
}

/* Auto-attack reach: MeleeRange (5.0 for two players) + leeway, centre to centre. */
float melee_reach(const Ctx& c, const Unit& a, const Unit& b) {
    return G(c).melee_range + leeway(c, a, b);
}

bool in_melee_range(const Ctx& c, int ai, int bi) {
    const Unit& a = c.e->u[ai];
    const Unit& b = c.e->u[bi];
    return unit_dist(a, b) < melee_reach(c, a, b);
}

/* Spell::CheckRange (centre to centre):
 *  melee-range abilities: real = max(5 - (leeway ? 2 : 4), 0); ok iff d < real + MeleeRange + leeway
 *    (AzerothCore: 6.0 yd standing, 10.66 yd when both move);
 *  others: ok iff d < max + CR_caster + CR_target (+min(3, 10%) at cast completion);
 *  min range: too close iff d < min + CR_caster + CR_target. */
bool fight_over(const Ctx& c) {
    const Env* e = c.e;
    if (e->arena) return e->done != 0;
    return !unit_alive(e->u[0]) || !unit_alive(e->u[1]);
}

bool spell_in_range(const Ctx& c, int ui, int spell, float completion) {
    return spell_in_range_to(c, ui, c.e->u[ui].target, spell, completion);
}

bool spell_in_range_to(const Ctx& c, int ui, int ti, int spell, float completion) {
    const DuelSpellDef& sd = SP(c, spell);
    if (sd.flags & SF_NO_TARGET) return true;
    const Unit& u = c.e->u[ui];
    const Unit& t = c.e->u[ti];
    float d = unit_dist(u, t);
    if (sd.flags & SF_MELEE_RANGE) {
        float lee = leeway(c, u, t);
        float real = G(c).melee_ability_range - (lee > 0.0f ? 2.0f : 4.0f);
        if (real < 0.0f) real = 0.0f;
        return d < real + G(c).melee_range + lee;
    }
    float size = 2.0f * G(c).combat_reach;
    if (sd.range_min > 0.0f && d < sd.range_min + size) return false;
    /* a spell with a range per side (Penance: 30 yd at a foe, 40 at a friend; SpellRangeEntry RangeMax[hostile/friend]) */
    float maxr = (sd.range_enemy > 0.0f && is_enemy(c.e, ui, ti)) ? sd.range_enemy : sd.range_max;
    if (completion > 0.0f) {
        float lv = maxr * G(c).cast_leeway_pct / 100.0f;
        maxr += lv < G(c).cast_leeway_max ? lv : G(c).cast_leeway_max;
    }
    return d < maxr + size;
}

/* FacingCasterFlags: target in the front 180 degrees unless within 2 yd. */
static bool facing_ok(const Ctx& c, const Unit& u, const Unit& t, float arc) {
    return has_in_arc(u, t, arc) || unit_dist(u, t) < G(c).facing_exempt_dist;
}

int aura_find(const Unit& u, int def, int caster) {
    for (int i = 0; i < u.n_auras; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def == def && (caster < 0 || a.caster == caster)) return i;
    }
    return -1;
}

static int aura_find_effect(const Ctx& c, const Unit& u, int type, int misc) {
    for (int i = 0; i < u.n_auras; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == type && (misc < -1 || ad.effects[k].misc == misc)) return i;
    }
    return -1;
}

bool spell_enabled(const Unit& u, const DuelRuleset* r, int spell) {
    for (int i = 0; i < u.n_auras; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = r->auras[a.def];
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_ENABLE_SPELL && ad.effects[k].misc == spell) return true;
    }
    return false;
}

static float resil_pct(const Ctx& c, const Unit& t) {
    float rp = G(c).resil_per_pct;
    return rp > 0.0f ? K(c, t).resilience / rp : 0.0f;
}

/* Stealth detection (Unit::CanDetectStealthOf; docs/research/mechanics_v2.md): an observer sees a
 * stealthed unit within base + (detection - stealth) * per_level yards, scaled down when the unit is
 * behind the observer, and always within the contact range. Shadow Sight raises detection. */
bool can_see(const Ctx& c, int observer, int target) {
    const Unit& o = c.e->u[observer];
    const Unit& t = c.e->u[target];
    if (!(t.state & US_STEALTHED) || !unit_alive(o)) return true;
    /* a group member is always detectable (Unit::IsAlwaysDetectableFor, docs/research/mechanics_v2.md 1.2): the
     * arena team is a group. A duel's two units are never on one team. */
    if (o.team == t.team) return true;
    const DuelGlobals& g = G(c);
    float stealth = K(c, t).stealth_level + t.stealth_bonus;
    float detect = K(c, o).detect_level + o.detect_bonus;
    float dist = unit_dist(o, t);
    if (dist < g.stealth_min_range) return true;   /* distance < combatReach */
    float range = g.stealth_base_range + (detect - stealth) * g.stealth_per_level;
    if (g.stealth_max_range > 0.0f && range > g.stealth_max_range) range = g.stealth_max_range;
    if (!has_in_arc(o, t, DUEL_PI)) range *= g.stealth_behind_mult;
    return dist <= range;
}

/* Arena target slots (ABI 9). A player can select itself and its living allies (always seen, see can_see), and a
 * living enemy it sees: in 3.3.5a an unseen unit cannot be selected. When it sees no living enemy at all, any living
 * enemy can be selected, but only to turn toward where it was last seen (apply_facing): every targeted spell at it
 * fails FAIL_NOT_VISIBLE, so the mask rows hold only spells without a target. Dead units cannot be selected. */
bool target_selectable(const Ctx& c, int ui, int ti) {
    const Env* e = c.e;
    if (ti < 0 || ti >= e->n_units) return false;
    if (ti == ui) return true;
    if (!unit_alive(e->u[ti])) return false;
    if (!is_enemy(e, ui, ti) || can_see(c, ui, ti)) return true;
    for (int j = 0; j < e->n_units; ++j)
        if (j != ti && is_enemy(e, ui, j) && unit_alive(e->u[j]) && can_see(c, ui, j)) return false;
    return true;
}

/* Which side a targeted spell takes (SpellInfo::CheckExplicitTarget, SPELL_FAILED_BAD_TARGETS): enemies by default,
 * the caster and its allies with SF2_FRIENDLY (heals, Power Word: Shield), both with SF2_ANY_TARGET (Penance, Dispel
 * Magic). A duel's target is always the enemy and no duel spell is friendly. */
bool spell_side_ok(const Ctx& c, int ui, int ti, int spell) {
    uint32_t f2 = c.r->spells[spell].flags2;
    if (f2 & SF2_ANY_TARGET) return true;
    bool friendly = !is_enemy(c.e, ui, ti);
    return friendly == ((f2 & SF2_FRIENDLY) != 0);
}

/* Does this cast act as a hostile one (the countdown, combat, stealth)? An SF_HOSTILE spell does, except a spell that
 * takes a friend (SF2_FRIENDLY / SF2_ANY_TARGET) cast at the caster or an ally: Penance on a friend is a heal, allowed in
 * the preparation, and it starts no combat (ABI 10; ABI 9 treated it as hostile). Same as SF_HOSTILE for every spell of
 * the three older kits. */
static bool hostile_at(const Ctx& c, int ui, int ti, int spell) {
    const DuelSpellDef& sd = c.r->spells[spell];
    if (!(sd.flags & SF_HOSTILE)) return false;
    if ((sd.flags & SF_NO_TARGET) || !(sd.flags2 & (SF2_FRIENDLY | SF2_ANY_TARGET))) return true;
    return ti >= 0 && ti < c.e->n_units && is_enemy(c.e, ui, ti);
}

/* An effect with a side (ABI 10) only runs when the explicit target is on it: 1 = the caster or an ally, 2 = an enemy. */
static bool effect_side_ok(const Ctx& c, int ui, int ti, const DuelEffectDef& ef) {
    if (ef.side == 0) return true;
    bool friendly = ti < 0 || ti >= c.e->n_units || !is_enemy(c.e, ui, ti);
    return ef.side == 1 ? friendly : !friendly;
}

/* The target-aura bonus of a spell (ABI 10): Glyph of Smite (+20 % on a target with the caster's own Holy Fire),
 * Renewed Hope (+2 % crit for Penance heals on a Weakened Soul target, OVERRIDE_CLASS_SCRIPTS 7997/7998). */
static bool tgt_aura_on(const Ctx& c, int ui, int ti, const DuelSpellDef& sd) {
    if (sd.tgt_aura < 0 || sd.tgt_aura >= c.r->n_auras || ti < 0 || ti >= c.e->n_units) return false;
    return aura_find(c.e->u[ti], sd.tgt_aura, sd.tgt_aura_own ? ui : -1) >= 0;
}

/* An arena cooldown tracker (what OmniBar or Gladius show a player): when a team sees `caster` start or reset
 * the cooldown of `spell` (either member can see it: arena frames, voice), both members note when the spell is
 * ready again. Uses they did not see stay unknown (0 = assumed ready). */
void observe_cooldown(Ctx& c, int caster, int spell) {
    Env* e = c.e;
    const Unit& cu = e->u[caster];
    if (spell < 0 || spell >= c.r->n_spells) return;
    int slot = c.s->slot_of_spell[cu.cls][spell];
    if (slot < 0 || slot >= DUEL_MAX_SLOTS) return;
    int32_t now = (int32_t)((int64_t)e->tick * c.s->cfg.tick_ms);
    int32_t end = cu.cd_ms[spell] > 0 ? now + cu.cd_ms[spell] : 0;
    for (int k = 0; k < e->n_units; ++k) {
        if (!is_enemy(e, k, caster)) continue;
        bool seen = false;
        for (int j = 0; j < e->n_units && !seen; ++j)
            if (e->u[j].team == e->u[k].team && unit_alive(e->u[j]) && can_see(c, j, caster)) seen = true;
        if (seen) e->u[k].cd_seen_end[caster][slot] = end;
    }
}

/* ---- rolls ----------------------------------------------------------------- */
static float roll_points(Ctx& c, int32_t lo, int32_t hi) {
    if (hi < lo) hi = lo;
    uint32_t d = c.e->debug;
    if (d & DBG_ROLL_MIN) return (float)lo;
    if (d & DBG_ROLL_MAX) return (float)hi;
    if (d & DBG_ROLL_AVG) return 0.5f * (float)(lo + hi);
    return (float)rng_int(c.e, lo, hi);
}

static float roll_range(Ctx& c, float lo, float hi) {
    uint32_t d = c.e->debug;
    if (d & DBG_ROLL_MIN) return lo;
    if (d & DBG_ROLL_MAX) return hi;
    if (d & DBG_ROLL_AVG) return 0.5f * (lo + hi);
    return (float)rng_int(c.e, (int32_t)lo, (int32_t)hi);
}

/* Weapon damage of a hand (0 main, 1 off) incl. the AP bonus (AP/14 per second of `speed`) and the
 * physical %-done multipliers (TOTAL_PCT), as Player::CalculateMinMaxDamage builds them; rolled as
 * urand(uint32(min), uint32(max)). The off hand deals oh_dmg_mult of it; a disarmed hand fights with
 * its fists (unarmed min/max). */
static void weapon_range(const Ctx& c, const Unit& u, int hand, float speed, float& lo, float& hi) {
    const DuelClassDef& k = K(c, u);
    float wmin = hand ? k.oh_min : k.weapon_min, wmax = hand ? k.oh_max : k.weapon_max;
    bool disarmed = hand ? u.disarm_oh != 0 : (u.state & US_DISARMED) != 0;
    if (disarmed) { wmin = G(c).unarmed_min; wmax = G(c).unarmed_max; }
    float bonus = unit_ap(c, u) / 14.0f * speed + u.dmg_done_flat;   /* ABI 17: + flat TOTAL_VALUE (0 under wotlk335) */
    float pct = k.phys_dmg_mult;
    lo = floorf((wmin + bonus) * pct);
    hi = floorf((wmax + bonus) * pct);
    if (lo < 0.0f) lo = 0.0f;
    if (hi < lo) hi = lo;
    if (hand) {
        lo = floorf(lo * k.oh_dmg_mult);
        hi = floorf(hi * k.oh_dmg_mult);
    }
}

static float roll_weapon(Ctx& c, int ui, int hand, float speed) {
    float lo, hi;
    weapon_range(c, c.e->u[ui], hand, speed, lo, hi);
    return roll_range(c, lo, hi);
}

static float hand_speed(const Ctx& c, const Unit& u, int hand) {
    const DuelClassDef& k = K(c, u);
    bool disarmed = hand ? u.disarm_oh != 0 : (u.state & US_DISARMED) != 0;
    if (disarmed) return G(c).unarmed_speed;
    return hand ? k.oh_speed : k.weapon_speed;
}

static bool roll_crit(Ctx& c, float chance) {
    uint32_t d = c.e->debug;
    if (d & DBG_FORCE_CRIT) return true;
    if (d & DBG_FORCE_NOCRIT) return false;
    return roll_pct(c.e, chance);
}

/* ---- the vanilla 1.12.1 rules (ABI 17) ---------------------------------------------------------------------------
 * Switched on by DuelGlobals.rule_flags (RF_*); every branch below is dead under wotlk335 (rule_flags 0), so the 3.3.5a
 * engine draws the same random numbers and does the same float operations as before. The referee is CMaNGOS Classic
 * (celguar/mangos-classic 3e0e725, src/game/...; docs/research/vanilla1121-shadow-arms-spec.md). */
static inline bool RF(const Ctx& c, uint32_t f) { return (c.r->g.rule_flags & f) != 0; }

/* chance_u (shared/Util/Util.h:93): a % as a premultiplied integer, rounded to two decimals */
static inline uint32_t chance_u(float pct) { return (uint32_t)roundf((pct > 0.0f ? pct : 0.0f) * 100.0f); }

/* SPELL_PARTIAL_RESIST_DISTRIBUTION (Entities/Unit.cpp:78-218 InitSpellPartialResistDistribution): chances x 100 of a
 * 0 / 25 / 50 / 75 / 100 % resist per whole % of effective resistance, 0 .. 100 */
static const uint16_t PARTIAL_RESIST[101][5] = {
    {10000,0,0,0,0}, {9700,200,100,0,0}, {9400,400,200,0,0}, {9000,800,200,0,0}, {8700,1000,300,0,0},
    {8400,1200,400,0,0}, {8200,1300,400,100,0}, {7900,1500,500,100,0}, {7600,1700,600,100,0}, {7300,1900,700,100,0},
    {6900,2300,700,100,0}, {6600,2500,800,100,0}, {6300,2700,900,100,0}, {6000,2900,1000,100,0},
    {5800,3000,1000,200,0}, {5400,3300,1100,200,0}, {5100,3600,1100,200,0}, {4800,3800,1200,200,0},
    {4400,4200,1200,200,0}, {4100,4400,1300,200,0}, {3700,4800,1300,200,0}, {3400,5000,1400,200,0},
    {3100,5200,1500,200,0}, {3000,5200,1500,200,100}, {2800,5300,1500,300,100}, {2500,5500,1600,300,100},
    {2400,5400,1700,400,100}, {2300,5300,1800,500,100}, {2200,5100,2100,500,100}, {2100,5000,2200,600,100},
    {2000,4900,2400,600,100}, {1900,4700,2600,700,100}, {1800,4600,2700,800,100}, {1700,4400,3000,800,100},
    {1600,4300,3100,900,100}, {1500,4200,3200,1000,100}, {1400,4100,3300,1100,100}, {1300,3900,3600,1100,100},
    {1300,3600,3800,1200,100}, {1200,3500,3900,1300,100}, {1100,3400,4000,1400,100}, {1000,3300,4100,1500,100},
    {900,3100,4400,1500,100}, {800,3000,4500,1600,100}, {800,2700,4700,1700,100}, {700,2600,4800,1800,100},
    {600,2500,4900,1900,100}, {600,2300,5000,1900,200}, {500,2200,5100,2000,200}, {300,2200,5300,2000,200},
    {200,2100,5400,2100,200}, {200,2000,5300,2200,300}, {200,2000,5100,2200,500}, {200,1900,5000,2300,600},
    {100,1900,4900,2500,600}, {100,1800,4800,2600,700}, {100,1700,4700,2700,800}, {100,1600,4500,3000,800},
    {100,1500,4400,3100,900}, {100,1500,4100,3300,1000}, {100,1400,4000,3400,1100}, {100,1300,3900,3500,1200},
    {100,1200,3800,3600,1300}, {100,1100,3600,3900,1300}, {100,1100,3300,4100,1400}, {100,1000,3200,4200,1500},
    {100,900,3100,4300,1600}, {100,800,3000,4400,1700}, {100,800,2700,4600,1800}, {100,700,2600,4700,1900},
    {100,600,2400,4900,2000}, {100,600,2200,5000,2100}, {100,500,2100,5100,2200}, {100,500,1800,5300,2300},
    {100,400,1700,5400,2400}, {100,300,1600,5500,2500}, {100,300,1500,5300,2800}, {100,200,1500,5200,3000},
    {0,200,1500,5200,3100}, {0,200,1400,5000,3400}, {0,200,1300,4800,3700}, {0,200,1300,4400,4100},
    {0,200,1200,4200,4400}, {0,200,1200,3800,4800}, {0,200,1100,3600,5100}, {0,200,1100,3300,5400},
    {0,200,1000,3000,5800}, {0,100,1000,2900,6000}, {0,100,900,2700,6300}, {0,100,800,2500,6600},
    {0,100,700,2300,6900}, {0,100,700,1900,7300}, {0,100,600,1700,7600}, {0,100,500,1500,7900},
    {0,100,400,1300,8200}, {0,0,400,1200,8400}, {0,0,300,1000,8700}, {0,0,200,800,9000}, {0,0,200,400,9400},
    {0,0,100,200,9700}, {0,0,0,0,10000}
};

/* the row for an effective resistance of index / 100 %: linear between the whole-% rows, each column rounded
 * (InitSpellPartialResistDistribution inflates the table to 10001 rows this way) */
static void partial_resist_row(uint32_t index, uint32_t out[5]) {
    if (index > 10000) index = 10000;
    const uint32_t row = index / 100, inter = index % 100;
    for (int col = 0; col < 5; ++col) {
        if (row >= 100) { out[col] = PARTIAL_RESIST[100][col]; continue; }
        const double base = (double)PARTIAL_RESIST[row][col];
        const int64_t diff = (int64_t)PARTIAL_RESIST[row + 1][col] - (int64_t)PARTIAL_RESIST[row][col];
        const double v = base + round((double)diff * ((double)inter / 100.0));
        out[col] = (uint32_t)(v > 0.0 ? v : 0.0);
    }
}

/* Unit::CalculateEffectiveMagicResistancePercent (Entities/Unit.cpp:3988-4039) for a player attacker: physical and holy
 * are never resisted; res / max(attacker max skill, 100) * 100 * 0.75, capped at resist_cap_pct (75). No resistance
 * penetration exists in this kit; a negative resistance (vulnerability) is not modelled (returns 0). */
static float eff_resist_pct(const Ctx& c, int ti, int school) {
    if (school <= SCHOOL_HOLY || school >= DUEL_N_SCHOOLS) return 0.0f;
    const int32_t res = (int32_t)K(c, c.e->u[ti]).resist[school];
    if (res <= 0) return 0.0f;
    const float skill = G(c).resist_skill > 100.0f ? G(c).resist_skill : 100.0f;
    float pct = ((float)res / skill) * 100.0f;
    pct *= 0.75f;
    return pct < G(c).resist_cap_pct ? pct : G(c).resist_cap_pct;
}

/* SPELL_AURA_MOD_MECHANIC_RESISTANCE (117): the chance % of target ti to resist `spell` by the mechanic of the auras it
 * applies, the largest over its effects (Unit::CalculateSpellResistChance, Entities/Unit.cpp:4100-4125: spell Mechanic
 * plus the strongest EffectMechanic). Hardiness 25 vs stun, Unbreakable Will 15 vs stun, fear and silence. */
static float mech_resist_pct(const Ctx& c, int ti, int spell) {
    const Unit& t = c.e->u[ti];
    const DuelSpellDef& sd = SP(c, spell);
    float best = 0.0f;
    for (int k = 0; k < sd.n_effects; ++k) {
        const DuelEffectDef& ef = sd.effects[k];
        if (ef.target == TGT_SELF || ef.target == TGT_FRIEND) continue;
        /* the aura's mechanic stands for the spell's (Charge Stun 7922, Silence 15487: Mechanic = the aura's); an
         * INTERRUPT effect carries MECHANIC_INTERRUPT (Pummel 6554 EffectMechanic2 26) */
        int32_t m = 0;
        if (ef.type == EFF_APPLY_AURA && ef.aura >= 0) m = AD(c, ef.aura).mechanic;
        else if (ef.type == EFF_INTERRUPT) m = MECH_INTERRUPT;
        if (!m) continue;
        float r = 0.0f;
        for (int i = 0; i < t.n_auras; ++i) {
            const AuraInst& a = t.auras[i];
            if (a.def < 0) continue;
            const DuelAuraDef& ad = AD(c, a.def);
            for (int j = 0; j < ad.n_effects; ++j)
                if (ad.effects[j].type == AE_MECHANIC_RESIST_PCT && (ad.effects[j].misc & m)) r += a.amount[j];
        }
        if (r > best) best = r;
    }
    return best;
}

/* Unit::MagicSpellHitResult (Entities/Unit.cpp:2911-2937) for a player caster: miss and every full resist share ONE die
 * side (urand(1, 10000) <= chance_u). Miss (Unit::CalculateSpellMissChance, Unit.cpp:3925-3967): spell_miss_base (4,
 * same level) - spell hit - the school's talent hit (Shadow Focus) - the target's MOD_ATTACKER_SPELL_HIT_CHANCE, at
 * least spell_miss_min (1 %). A wand shot (SPELL_ATTR_EX3_NORMAL_RANGED_ATTACK) misses like a ranged attack
 * (CalculateEffectiveMissChance: 5 % + skill difference - hit, floor 1 % for DmgClass MAGIC). Full resists
 * (CalculateSpellResistChance, Unit.cpp:4079-4125): a binary spell adds the whole effective resistance %, any other the
 * 100 % column of the partial-resist row, then the mechanic resist chance. Every miss is logged as a resist, like the
 * 1.12 combat log (SPELL_MISS_RESIST). */
static int roll_spell_hit_vanilla(Ctx& c, int ui, int ti, int spell) {
    if (c.e->debug & DBG_FORCE_HIT) return OUT_HIT;
    const Unit& t = c.e->u[ti];
    const DuelClassDef& ku = K(c, c.e->u[ui]);
    const DuelClassDef& kt = K(c, t);
    const DuelSpellDef& sd = SP(c, spell);
    const int school = sd.school;
    float chance;
    if (sd.flags2 & SF2_AUTO_REPEAT)
        chance = G(c).melee_miss_base + kt.melee_hit_taken_red + (kt.defense_skill - ku.weapon_skill) * G(c).skill_factor
                 - ku.melee_hit;
    else
        chance = G(c).spell_miss_base - ku.spell_hit - ku.spell_hit_school[school] - sd.hit_bonus -
                 t.spell_hit_taken[school];   /* ABI 18: hit_bonus, a talent's class mask (Shadow Focus) */
    if (chance < G(c).spell_miss_min) chance = G(c).spell_miss_min;
    if (chance > 100.0f) chance = 100.0f;
    const float pct = eff_resist_pct(c, ti, school);
    if (pct > 0.0f) {
        if (sd.flags2 & SF2_BINARY) chance += pct;
        else {
            uint32_t row[5];
            partial_resist_row((uint32_t)(pct * 100.0f), row);
            chance += (float)row[4] * 0.01f;
        }
    }
    chance += mech_resist_pct(c, ti, spell);
    if (chance > 100.0f) chance = 100.0f;
    const uint32_t cu = chance_u(chance);
    if (cu > 0 && (uint32_t)rng_int(c.e, 1, 10000) <= cu) return OUT_RESIST;
    if (t.spell_resist_pct > 0.0f && ((t.spell_resist_mask >> school) & 1u) && roll_pct(c.e, t.spell_resist_pct))
        return OUT_RESIST;
    return OUT_HIT;
}

/* Unit::RollMagicResistanceMultiplierOutcomeAgainst + CalculateDamageAbsorbAndResist (Entities/Unit.cpp:4041-4077,
 * 2396-2411): the part of a magic hit resisted by school resistance. Binary spells skip it on the direct hit; DoT ticks
 * of a binary spell use 10 % of the resistance (pre-TBC). One die over the row's 0 / 25 / 50 / 75 % columns (the 100 %
 * column was the hit roll's). The core returns portion / NUM_SPELL_PARTIAL_RESISTS (5), so the steps are 0, 20, 40 and
 * 60 % of the damage, not the 25 % steps the enum names; the referee is the core, so the sim does the same. */
static float partial_resist(Ctx& c, int ti, int school, bool binary, bool dot, float dmg) {
    if (!RF(c, RF_SPELL_RESIST) || dmg <= 0.0f || (binary && !dot)) return dmg;
    float pct = eff_resist_pct(c, ti, school);
    if (pct <= 0.0f) return dmg;
    if (dot && binary) pct *= 0.1f;
    const uint32_t index = (uint32_t)(pct * 100.0f);
    if (!index) return dmg;
    uint32_t row[5];
    partial_resist_row(index, row);
    const uint32_t r = (uint32_t)rng_int(c.e, 1, 10000);
    uint32_t rolling = 0;
    int portion = 0;
    for (int side = 0; side < 5; ++side)
        if (row[side]) {
            rolling += row[side];
            if (r <= rolling) { portion = side; break; }
        }
    if (portion > 3) portion = 3;
    const float mult = (float)portion / 5.0f;
    const int32_t resisted = (int32_t)((float)(int64_t)dmg * mult);
    return dmg - (float)resisted;
}

/* Spell (magic) hit, MagicSpellHitResult for a same-level player:
 * HitChance = (100-base_miss)*100 + int(hit%*100), clamped [100,10000];
 * miss if irand(1,10000) < 10000-HitChance (so 4% nominal = 3.99%). No 1% floor.
 * A spell-resist aura on the target (Cloak of Shadows) then resists the whole spell. */
static int roll_spell_hit(Ctx& c, int ui, int ti, int spell) {
    if (RF(c, RF_SPELL_RESIST)) return roll_spell_hit_vanilla(c, ui, ti, spell);   /* ABI 17 */
    if (c.e->debug & DBG_FORCE_HIT) return OUT_HIT;
    const DuelClassDef& k = K(c, c.e->u[ui]);
    int32_t hit = (int32_t)((100.0f - G(c).spell_miss_base) * 100.0f) + (int32_t)(k.spell_hit * 100.0f);
    hit += (int32_t)(c.e->u[ti].spell_hit_taken[SP(c, spell).school] * 100.0f);   /* MagicSpellHitResult */
    if (hit < 100) hit = 100;
    if (hit > 10000) hit = 10000;
    int32_t tmp = 10000 - hit;
    if (tmp > 0 && rng_int(c.e, 1, 10000) < tmp) return OUT_MISS;
    const Unit& t = c.e->u[ti];
    if (t.spell_resist_pct > 0.0f && ((t.spell_resist_mask >> SP(c, spell).school) & 1u) &&
        roll_pct(c.e, t.spell_resist_pct))
        return OUT_RESIST;
    return OUT_HIT;
}

/* Attack-table chances in hundredths (int32(chance*100)), RollMeleeOutcomeAgainst /
 * MeleeSpellHitResult rules for a player victim:
 *  - miss = 5% + victim's "chance to be hit" reduction - attacker hit%, clamped [0, 60];
 *    white attacks of a dual-wielder +19%;
 *  - no dodge/parry/block while the victim casts (non-instant / channel) or is
 *    stunned/feared/confused (AC rule); a player can't dodge from behind and
 *    nobody parries or blocks from behind;
 *  - expertise removes 0.25% dodge and parry per point. */
struct MeleeTable { int32_t miss, dodge, parry; };

static MeleeTable melee_table(const Ctx& c, int ui, int ti, bool no_avoid, bool white) {
    const Unit& u = c.e->u[ui];
    const Unit& t = c.e->u[ti];
    const DuelClassDef& ku = K(c, u);
    const DuelClassDef& kt = K(c, t);
    float miss = G(c).melee_miss_base + kt.melee_hit_taken_red - ku.melee_hit;
    if (white && ku.oh_speed > 0.0f) miss += ku.dw_miss_pct;
    if (miss < 0.0f) miss = 0.0f;
    if (miss > 60.0f) miss = 60.0f;
    bool behind = !has_in_arc(t, u, DUEL_PI);
    bool helpless = t.cast_spell >= 0 || unit_loc(t);
    int32_t exp = (int32_t)(ku.expertise_pct * 100.0f);
    MeleeTable m;
    m.miss = (int32_t)(miss * 100.0f);
    float dodge = kt.dodge + t.dodge_bonus;
    float parry = kt.parry > 0.0f ? kt.parry + t.parry_bonus : 0.0f;
    m.dodge = (no_avoid || behind || helpless) ? 0
            : (int32_t)(dodge * 100.0f) - exp - (int32_t)(ku.dodge_red_pct * 100.0f);
    m.parry = (no_avoid || behind || helpless || parry <= 0.0f) ? 0 : (int32_t)(parry * 100.0f) - exp;
    if (m.dodge < 0) m.dodge = 0;
    if (m.parry < 0) m.parry = 0;
    if (RF(c, RF_MELEE_SKILL)) {
        /* ABI 17, vanilla (CalculateEffectiveMissChance / DodgeChance / ParryChance, Entities/Unit.cpp:3834-3896,
         * 3268, 3298): (defense - weapon skill) * 0.04 % on miss, dodge and parry, both skills max(value, max for level)
         * against a player (Orc 2H axe 305 vs 300); floor 0 for melee; chances as chance_u (rounded) */
        const float diff = (kt.defense_skill - ku.weapon_skill) * G(c).skill_factor;
        float vm = G(c).melee_miss_base + kt.melee_hit_taken_red - ku.melee_hit + diff;
        if (white && ku.oh_speed > 0.0f) vm += ku.dw_miss_pct;
        m.miss = (int32_t)chance_u(vm < 100.0f ? vm : 100.0f);
        m.dodge = (no_avoid || behind || helpless) ? 0 : (int32_t)chance_u(dodge + diff);
        m.parry = (no_avoid || behind || helpless || parry <= 0.0f) ? 0 : (int32_t)chance_u(parry + diff);
    }
    return m;
}

/* ABI 17, vanilla: the attack die (Die<>, shared/Util/Util.h:107-131): urand(1, 10000), sides in order, a side with a
 * chance wins when the roll is <= the running sum. White: miss, dodge, parry, (block, glancing: none against a player,
 * Unit.cpp:3172), crit, (crushing: NPCs only); yellow (MeleeSpellHitResult, Unit.cpp:2869-2909): miss, resist (the
 * mechanic resist chance), dodge, parry. */
static int melee_die_vanilla(Ctx& c, const MeleeTable& m, int32_t resist, int32_t crit) {
    const int32_t r = rng_int(c.e, 1, 10000);
    int32_t sum = 0;
    if (m.miss > 0 && r <= (sum += m.miss)) return OUT_MISS;
    if (resist > 0 && r <= (sum += resist)) return OUT_RESIST;
    if (m.dodge > 0 && r <= (sum += m.dodge)) return OUT_DODGE;
    if (m.parry > 0 && r <= (sum += m.parry)) return OUT_PARRY;
    if (crit > 0 && r <= (sum += crit)) return OUT_CRIT;
    return OUT_HIT;
}

/* Yellow (special) attacks: two-roll system; this is the avoidance roll. */
static int roll_yellow(Ctx& c, int ui, int ti, bool no_avoid, int spell = -1) {
    if (c.e->debug & DBG_FORCE_HIT) return OUT_HIT;
    MeleeTable m = melee_table(c, ui, ti, no_avoid, false);
    if (RF(c, RF_MELEE_SKILL))
        return melee_die_vanilla(c, m, spell >= 0 ? (int32_t)chance_u(mech_resist_pct(c, ti, spell)) : 0, 0);
    int32_t r = rng_int(c.e, 0, 10000);   /* urand(0,10000): 10001 outcomes, as in AC */
    int32_t sum = m.miss;
    if (r < sum) return OUT_MISS;
    sum += m.dodge;
    if (m.dodge > 0 && r < sum) return OUT_DODGE;
    sum += m.parry;
    if (m.parry > 0 && r < sum) return OUT_PARRY;
    return OUT_HIT;
}

static float aura_crit_bonus(const Ctx& c, const Unit& u, int spell) {
    float b = 0.0f;
    for (int i = 0; i < u.n_auras; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        if (ad.flags & AF_CONSUME_ON_ABILITY) continue;   /* spent by the cast: via extra_crit */
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_MOD_SPELL_CRIT_PCT && ad.charges == 0 &&   /* charged: via extra_crit */
                (ad.effects[k].misc < 0 || ad.effects[k].misc == spell))
                b += ad.effects[k].value;
    }
    return b;
}

static float crit_chance(const Ctx& c, int ui, int ti, int spell, bool frozen) {
    const Unit& u = c.e->u[ui];
    const Unit& t = c.e->u[ti];
    const DuelClassDef& ku = K(c, u);
    const DuelSpellDef& sd = SP(c, spell);
    float ch;
    /* ABI 18, vanilla (Unit::CalculateSpellCritChance, Unit.cpp:3898-3923): DmgClass melee / ranged and wands take the
     * weapon crit; a DmgClass magic spell of the physical school (Thunder Clap) takes the spell crit */
    const bool magic_phys = RF(c, RF_SPELL_RESIST) && sd.defense == DEF_MAGIC && sd.school == SCHOOL_PHYSICAL;
    if (sd.defense == DEF_MELEE || (sd.school == SCHOOL_PHYSICAL && !magic_phys) || (sd.flags2 & SF2_AUTO_REPEAT))
        ch = ku.melee_crit + u.melee_crit_bonus;   /* ABI 17: a wand shot crits as a ranged attack (U:3898-3910) */
    else ch = ku.spell_crit + ((frozen && !(sd.flags2 & SF2_PET_AI)) ? ku.spell_crit_vs_frozen : 0.0f) + t.spell_crit_taken_pct;
    ch += sd.crit_bonus + aura_crit_bonus(c, u, spell) + t.crit_taken_bonus;
    if (sd.tgt_aura_crit != 0.0f && tgt_aura_on(c, ui, ti, sd)) ch += sd.tgt_aura_crit;
    ch -= resil_pct(c, t) + K(c, t).crit_taken_red;
    return ch;
}

/* Heal crit (ABI 10; Unit::SpellCritChanceDone / SpellTakenCritChance, Unit.cpp:8953-9159): the caster's spell crit for
 * the school (Intellect, rating, Focused Will; Holy Specialization is in the spell's crit_bonus), static crit auras,
 * a one-cast buff (Inner Focus, `extra`) and the target-aura bonus (Renewed Hope). Nothing on the target side reduces it:
 * resilience and "chance to be crit" modifiers only touch harmful spells. */
static float heal_crit_chance(const Ctx& c, int ui, int ti, int spell, float extra) {
    const Unit& u = c.e->u[ui];
    const DuelSpellDef& sd = SP(c, spell);
    float ch = K(c, u).spell_crit + sd.crit_bonus + aura_crit_bonus(c, u, spell) + extra;
    if (sd.tgt_aura_crit != 0.0f && tgt_aura_on(c, ui, ti, sd)) ch += sd.tgt_aura_crit;
    return ch;
}

/* ---- damage pipeline -------------------------------------------------------
 * Order and rounding follow AzerothCore (docs/research/mechanics_damage_stats.md §7):
 * done mods (truncate) -> taken mods (truncate) -> armor (ceil) -> crit (truncate)
 * -> resilience (each reduction truncated, so the remainder rounds up) -> absorbs. */

/* Unit::ApplyResilience: crit-damage reduction min(2.2*res%, 33%) on crits, then
 * damage reduction min(2*res%, 100%) on everything from a player. */
static float apply_resilience(const Ctx& c, const Unit& t, float dmg, bool crit) {
    float r = resil_pct(c, t);
    if (crit) {
        float p = r * G(c).resil_crit_dmg_factor;
        if (p > G(c).resil_crit_dmg_cap) p = G(c).resil_crit_dmg_cap;
        dmg -= floorf(dmg * p / 100.0f);
    }
    float p = r * G(c).resil_dmg_factor;
    if (p > G(c).resil_dmg_cap) p = G(c).resil_dmg_cap;
    dmg -= floorf(dmg * p / 100.0f);
    return dmg;
}

/* Unit::CalcArmorReducedDamage for a level-80 attacker; the result rounds UP. */
static float armor_reduce(const Ctx& c, const Unit& u, const Unit& t, float dmg) {
    if (RF(c, RF_ARMOR_FLOAT)) {
        /* ABI 17, Unit::CalcArmorReducedDamage (Entities/Unit.cpp:2370-2394): x = 0.1 * armor / (8.5 * attacker level + 40)
         * (armor_k = 550 at 60), reduction x / (1 + x) capped at 75 %, the damage a float of at least 1 that the caller
         * truncates. Armor = items * % mods + flat auras (Inner Fire, Sunder Armor), never below 0. */
        float armor = K(c, t).armor * t.armor_mult + t.armor_flat;
        if (armor < 0.0f) armor = 0.0f;
        float x = 0.1f * armor / G(c).armor_k;
        x = x / (1.0f + x);
        if (x < 0.0f) x = 0.0f;
        const float capm = G(c).armor_cap_pct / 100.0f;
        if (x > capm) x = capm;
        const float nd = dmg - dmg * x;
        return floorf(nd > 1.0f ? nd : 1.0f);
    }
    float armor = K(c, t).armor * t.armor_mult;
    float arp = K(c, u).armor_pen_pct + u.arp_bonus;
    float k = G(c).armor_k;
    if (armor > 0.0f && arp > 0.0f) {
        float maxpen = (armor + k) / 3.0f;
        if (maxpen > armor) maxpen = armor;
        armor -= maxpen * (arp > 100.0f ? 100.0f : arp) / 100.0f;
    }
    if (armor < 0.0f) armor = 0.0f;
    float mit = armor / (armor + k);
    float capm = G(c).armor_cap_pct / 100.0f;
    if (mit > capm) mit = capm;
    if (mit < 0.0f) mit = 0.0f;
    float out = ceilf(dmg * (1.0f - mit));
    return out < 0.0f ? 0.0f : out;
}

static float crit_mult_for(const Ctx& c, const Unit& u, const DuelSpellDef& sd) {
    if (sd.crit_mult > 0.0f) return sd.crit_mult;
    if (sd.defense == DEF_MELEE || sd.school == SCHOOL_PHYSICAL) return K(c, u).melee_crit_mult;
    return G(c).spell_crit_mult;
}

/* Finishers: base + per_cp * CP; an AP bonus per combo point between cp_coef and `value` (Eviscerate
 * rolls irand(AP*CP*0.03, AP*CP*0.07), SpellEffects.cpp EffectSchoolDMG) or exactly cp_coef. */
static float combo_bonus(Ctx& c, const Unit& u, const DuelEffectDef& ef, int cp) {
    if (cp <= 0) return 0.0f;
    float b = floorf(ef.per_cp * (float)cp);
    if (ef.cp_coef > 0.0f) {
        float ap = unit_ap(c, u);
        if (ef.type == EFF_SCHOOL_DAMAGE && ef.value > ef.cp_coef)
            b += roll_range(c, floorf(ap * (float)cp * ef.cp_coef), floorf(ap * (float)cp * ef.value));
        else
            b += floorf(ap * (float)cp * ef.cp_coef);
    }
    return b;
}

static inline bool is_area_target(int t) { return t == TGT_ENEMY_AOE || t == TGT_ENEMY_AOE_OTHER; }

static float compute_effect_damage(Ctx& c, int ui, int ti, int spell, const DuelEffectDef& ef,
                                   bool frozen, bool crit, int cp, float extra_dmg_pct, float* precrit = nullptr) {
    const Unit& u = c.e->u[ui];
    const Unit& t = c.e->u[ti];
    const DuelClassDef& ku = K(c, u);
    const DuelSpellDef& sd = SP(c, spell);
    bool physical = sd.school == SCHOOL_PHYSICAL;
    float dmg;
    if (ef.type == EFF_WEAPON_DAMAGE) {
        /* EffectWeaponDmg: weapon roll (TOTAL_PCT included) + fixed bonus * TOTAL_PCT,
         * then the weapon-% multiplier. */
        int hand = (sd.flags & SF_OFFHAND) ? 1 : 0;
        /* normalized (Mortal Strike, Overpower ...) unless misc bit 1: the weapon's own speed (Heroic Strike, Slam) */
        float nspeed = (ef.misc & 1) ? hand_speed(c, u, hand) : (hand ? ku.oh_normalized_speed : ku.normalized_speed);
        bool hand_disarmed = hand ? u.disarm_oh != 0 : (u.state & US_DISARMED) != 0;
        if (hand_disarmed) nspeed = (ef.misc & 1) ? G(c).unarmed_speed : 2.4f;
        float w = roll_weapon(c, ui, hand, nspeed);
        float fixed = floorf((roll_points(c, ef.base_min, ef.base_max) + combo_bonus(c, u, ef, cp)) * ku.phys_dmg_mult);
        dmg = floorf((w + fixed) * ef.value);
    } else {
        float power = (sd.flags & SF_AP_SCALING) ? unit_ap(c, u) : ku.spell_power + ku.spell_power_school[sd.school];
        dmg = roll_points(c, ef.base_min, ef.base_max) + floorf(ef.coef * power) + combo_bonus(c, u, ef, cp);
        if (physical && u.dmg_done_flat != 0.0f) {   /* ABI 17: MeleeDamageBonusDone DoneFlat (Unit.cpp:7567-7584) */
            dmg += u.dmg_done_flat;
            if (dmg < 0.0f) dmg = 0.0f;
        }
        /* MeleeDamageBonusDone: physical %-done. ABI 18, vanilla: a magic-class physical spell (Thunder Clap) goes
         * through SpellDamageBonusDone instead (Unit::CalculateSpellDamage, Entities/Unit.cpp:1840-1855), which skips
         * a %-done aura that needs an item (EquippedItemClass != -1: Two-Handed Weapon Specialization, Unit.cpp:
         * 7157-7168). WotLK applies such an aura there when the item fits. */
        const bool spell_path = RF(c, RF_SPELL_RESIST) && sd.defense == DEF_MAGIC;
        if (physical && !spell_path) dmg = floorf(dmg * ku.phys_dmg_mult);
    }
    /* done side: spell-specific talent %, global %, Ice Lance vs frozen, one-cast buffs (Shadowstep) */
    float done = sd.dmg_mult * (1.0f + u.dmg_done_pct / 100.0f) * (1.0f + extra_dmg_pct / 100.0f);
    /* ABI 11: a melee pet's swing (the Shadowfiend) is the pet's own: the owner's magic damage % (Focused Power) is not
     * on it */
    if (!physical && !(sd.flags2 & SF2_PET_MELEE)) done *= ku.magic_dmg_mult * (1.0f + u.magic_done_pct / 100.0f);
    /* ABI 17: Shadowform. Not on a wand shot: a weapon-damage spell takes MOD_DAMAGE_PERCENT_DONE only through the
     * weapon's physical TOTAL_PCT (MeleeDamageBonusDone, Unit.cpp:7600-7618) */
    if (u.school_done_mult[sd.school] != 1.0f && !(sd.flags2 & SF2_AUTO_REPEAT)) done *= u.school_done_mult[sd.school];
    if ((sd.flags & SF_TRIPLE_VS_FROZEN) && frozen) done *= 3.0f;
    if ((sd.flags & SF_TORMENT) && (t.state & US_SNARED)) done *= 1.0f + ku.dmg_vs_snared_pct / 100.0f;
    if ((sd.flags2 & SF2_DAZE_BONUS) && !(sd.flags2 & SF2_PET_AI)) {   /* Heroic Strike vs Piercing Howl / Dazed (SWr:922-988) */
        for (int i = 0; i < t.n_auras; ++i)
            if (t.auras[i].def >= 0 && (AD(c, t.auras[i].def).flags & AF_WARRIOR_DAZE)) { done *= 1.35f; break; }
    }
    if (u.low_hp_bonus_pct > 0.0f && t.hp < t.max_hp * u.low_hp_pct / 100.0f && !(sd.flags2 & SF2_PET_AI))
        done *= 1.0f + u.low_hp_bonus_pct / 100.0f;   /* Dirty Deeds (class script 6428) */
    if (sd.tgt_aura_dmg_pct != 0.0f && tgt_aura_on(c, ui, ti, sd))
        done *= 1.0f + sd.tgt_aura_dmg_pct / 100.0f;   /* Glyph of Smite vs its own Holy Fire (Unit.cpp:8417-8423) */
    dmg = floorf(dmg * done);
    /* taken side */
    if (physical && t.dmg_taken_flat > 0.0f) dmg += t.dmg_taken_flat;   /* Hemorrhage (charges spent at the hit) */
    if (is_area_target(ef.target) && t.aoe_taken_pct != 0.0f) dmg = floorf(dmg * (1.0f + t.aoe_taken_pct / 100.0f));   /* Feint */
    if (physical) dmg = floorf(dmg * (1.0f + t.phys_taken_pct / 100.0f));
    if (t.dmg_taken_all[sd.school] != 1.0f) dmg = floorf(dmg * t.dmg_taken_all[sd.school]);
    if (RF(c, RF_ARMOR_FLOAT)) {
        /* ABI 18, vanilla: the crit bonus comes before armor (Unit::CalculateSpellDamage, Entities/Unit.cpp:1859-1871) */
        if (precrit) *precrit = physical ? armor_reduce(c, u, t, dmg) : dmg;
        if (crit) dmg = floorf(dmg * crit_mult_for(c, u, sd));
        if (physical) dmg = armor_reduce(c, u, t, dmg);
        return apply_resilience(c, t, dmg, crit);
    }
    if (physical) dmg = armor_reduce(c, u, t, dmg);
    if (precrit) *precrit = dmg;   /* ABI 11: m_damage at OnHit (done and taken modifiers, no crit, no resilience) */
    if (crit) dmg = floorf(dmg * crit_mult_for(c, u, sd));
    return apply_resilience(c, t, dmg, crit);
}

/* Healing in an arena has two layers (ABI 9), both exactly 1 while off, so nothing else changes then:
 *  1. the 3.3.5a rule "Arena - Dampening" (74410, patch 3.3.2, docs/research/priest.md): MOD_HEALING_DONE_PERCENT
 *     arena_heal_done_pct (-10) on every unit in the arena (spell_area). AzerothCore applies it in the healer's
 *     done-modifier product (Unit::SpellPctHealingModsDone, Unit.cpp:9239-9324), to the periodic health regeneration
 *     auras through the target's strongest negative healing-done modifier (SpellAuraEffects.cpp:6603-6638), and to the
 *     heal-like shields by script (Power Word: Shield, spell_priest.cpp:687-696). Ice Barrier, Mana Shield and the
 *     wards stay full ("it will not affect defensive shields or auras", blue post of 2 Feb 2010);
 *  2. the growing dampening (engine.cpp damp_pct; not a 3.3.5a rule): healing taken and the size of every absorb
 *     shield when it is applied are multiplied by 1 - dampening %, on top of layer 1. */
static inline float arena_heal_mult(const Ctx& c) {
    if (!c.e->arena || c.s->cfg.arena_heal_done_pct == 0.0f) return 1.0f;
    float m = 1.0f + c.s->cfg.arena_heal_done_pct / 100.0f;
    return m > 0.0f ? m : 0.0f;
}
static inline float damp_mult(const Ctx& c) {
    float d = damp_pct(c.s, c.e);
    return d > 0.0f ? 1.0f - d / 100.0f : 1.0f;
}
/* ABI 15, the healer buff (2026-10-13; a balance knob, not a 3.3.5a rule): a healer class's healing done changes by
 * healer_heal_done_pct in an arena, on top of layer 1 (its direct heals and HoT ticks through heal_done_total, its
 * heal-like shields in heal_absorb_amount). Exactly 1 while off. */
static inline float healer_heal_mult(const Ctx& c, const Unit& u) {
    if (!c.e->arena || c.s->cfg.healer_heal_done_pct == 0.0f || !K(c, u).healer) return 1.0f;
    float m = 1.0f + c.s->cfg.healer_heal_done_pct / 100.0f;
    return m > 0.0f ? m : 0.0f;
}

/* Restores `heal` health (already floored, after the healing-taken modifiers) and credits `healer` with what it
 * restored (episode statistics; -1 = no unit, e.g. the sheep's regeneration). */
static void heal_apply(Ctx& c, int healer, int dst, float heal) {
    Unit& w = c.e->u[dst];
    float before = w.hp;
    w.hp = fminf(w.max_hp, w.hp + heal);
    if (healer >= 0 && w.hp > before) c.e->u[healer].heal_done += w.hp - before;
}

/* ---- the healing framework (ABI 10, docs/research/priest.md §9) -------------------------------------------------
 * Done side (Unit::SpellHealingBonusDone, Unit.cpp:9314-9443): heal = float(base + int32(SP * coef)) * DoneTotalMod, the
 * product of every MOD_HEALING_DONE_PERCENT on the healer (Focused Power +4 %, Unrelenting Assault -50 %, and in an arena
 * "Arena - Dampening" -10 %), then the spell's SPELLMOD_DAMAGE %, truncated.
 * Taken side (SpellHealingBonusTaken, Unit.cpp:9445-9573): * (1 + the strongest negative MOD_HEALING_PCT: Mortal Strike,
 * Wound Poison) * (1 + the strongest positive one: Focused Will) * the MOD_HEALING_RECEIVED auras of that healer (Grace),
 * and the growing dampening (the optional arena layer), truncated.
 * Crit (SpellCriticalHealingBonus, Unit.cpp:9200-9237): + heal / 2 (integer), applied after the taken side. */
static inline float heal_done_total(const Ctx& c, const Unit& u) {
    return u.heal_done_mult * arena_heal_mult(c) * healer_heal_mult(c, u);
}

static float heal_taken_total(const Ctx& c, const Unit& t, int healer) {
    float m = 1.0f;
    if (t.heal_taken_pct != 0.0f) m *= 1.0f + t.heal_taken_pct / 100.0f;
    if (t.heal_taken_pos != 0.0f) m *= 1.0f + t.heal_taken_pos / 100.0f;
    if (healer >= 0)
        for (int i = 0; i < t.n_auras; ++i) {
            const AuraInst& a = t.auras[i];
            if (a.def < 0 || a.caster != healer) continue;
            const DuelAuraDef& ad = AD(c, a.def);
            for (int k = 0; k < ad.n_effects; ++k)
                if (ad.effects[k].type == AE_MOD_HEAL_FROM_CASTER_PCT) m *= 1.0f + a.amount[k] * (float)a.stacks / 100.0f;
        }
    m *= damp_mult(c);
    return m < 0.0f ? 0.0f : m;
}

/* the healer's side of a direct heal effect (rolled at launch) */
static float heal_done_amount(Ctx& c, int ui, int ti, int spell, const DuelEffectDef& ef) {
    const Unit& u = c.e->u[ui];
    const DuelSpellDef& sd = SP(c, spell);
    float base = roll_points(c, ef.base_min, ef.base_max);
    float bonus = floorf(ef.coef * K(c, u).spell_power);   /* DoneTotal = int32(DoneAdvertisedBenefit * coeff) */
    float done = heal_done_total(c, u);
    if (sd.tgt_aura_dmg_pct != 0.0f && tgt_aura_on(c, ui, ti, sd)) done *= 1.0f + sd.tgt_aura_dmg_pct / 100.0f;
    float heal = (base + bonus) * done;
    if (sd.dmg_mult != 1.0f) heal *= sd.dmg_mult;          /* SPELLMOD_DAMAGE % (none of the default heals has one) */
    return heal > 0.0f ? floorf(heal) : 0.0f;
}

/* the heal-like shield's size (spell_pri_power_word_shield CalculateSpellAmount, spell_priest.cpp:660-699): int(base)
 * + int(coef * spell power) (Improved Power Word: Shield x1.15 and Borrowed Time +0.40 are in the data), then + int(% of
 * it) for the largest positive healing-done % only (Focused Power: a negative one, Unrelenting Assault, is ignored), then
 * the arena's -10 % (74410) the same way, then the healer buff (ABI 15) the same way; the growing dampening (not a
 * 3.3.5a rule) shrinks it last. */
static float heal_absorb_amount(const Ctx& c, int src, const DuelAuraEffectDef& ef) {
    const Unit& s = c.e->u[src];
    int32_t amount = (int32_t)ef.value + (int32_t)(ef.coef * K(c, s).spell_power);
    if (s.heal_done_pos > 0.0f) amount += (int32_t)((float)amount * s.heal_done_pos / 100.0f);
    if (arena_heal_mult(c) != 1.0f) amount += (int32_t)((float)amount * c.s->cfg.arena_heal_done_pct / 100.0f);
    if (healer_heal_mult(c, s) != 1.0f) amount += (int32_t)((float)amount * c.s->cfg.healer_heal_done_pct / 100.0f);
    float v = (float)(amount > 0 ? amount : 0);
    float dm = damp_mult(c);
    if (dm < 1.0f) v = floorf(v * dm);
    return v;
}

static void gain_power(Unit& u, float amount) {
    u.power += amount;
    if (u.power > u.max_power) u.power = u.max_power;
    if (u.power < 0.0f) u.power = 0.0f;
}

/* Rage is kept in display units; the server stores rage*10 as an integer. */
static float rage_quantize(float r) { return floorf(r * 10.0f) / 10.0f; }

static void break_auras_on_damage(Ctx& c, int ui, int src, int amount) {
    Unit& u = c.e->u[ui];
    for (int i = 0; i < u.n_auras; ++i) {
        AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        if (ad.break_chance_div > 0.0f && amount > 0) {
            /* ABI 17, vanilla fear: Unit::HandleRemoveByDamageChanceProc (Spells/UnitAuraProcHandler.cpp:1727-1740), a
             * chance of damage / (25 * level - 150) per damage taken, DoT ticks included */
            if (roll_pct(c.e, (float)amount / ad.break_chance_div * 100.0f)) aura_remove_at(c, ui, i, false);
            continue;
        }
        if (!(ad.flags & AF_BREAK_ON_DAMAGE)) continue;
        if ((ad.flags & AF_NO_DMG_BREAK_FROM_CASTER) && a.caster == src) continue;
        if (ad.break_threshold > 0.0f) {
            a.break_left -= (float)amount;
            if (a.break_left > 0.0f) continue;
        }
        aura_remove_at(c, ui, i, false);
    }
}

void break_stealth(Ctx& c, int ui, bool periodic) {
    Unit& u = c.e->u[ui];
    if (!(u.state & US_STEALTHED)) return;
    for (int i = 0; i < u.n_auras; ++i) {
        if (u.auras[i].def < 0) continue;
        uint32_t f = AD(c, u.auras[i].def).flags;
        if ((f & AF_BREAK_ON_ACTION) && !(periodic && (f & AF_KEEP_ON_DOT))) aura_remove_at(c, ui, i, false);
    }
}

/* Absorbs (Unit::CalcAbsorbResist): school absorbs (Ice Barrier ...) in application order, then
 * mana shields (misc = mana per point). A depleted absorb is removed and fires PE_ABSORB_BREAK on
 * its owner (Shattered Barrier). Returns the amount absorbed. */
void shield_broken(Ctx& c, int ti, int def, int caster, int spell) {
    if (caster < 0 || caster >= c.e->n_units) return;
    fire_procs(c, caster, PE_SHIELD_BROKEN, spell, def, ti, 0);
}

static int absorb_damage(Ctx& c, int ti, int src, int school, int amount) {
    Unit& t = c.e->u[ti];
    int left = amount, absorbed = 0;
    for (int pass = 0; pass < 2 && left > 0; ++pass) {
        int want = pass == 0 ? AE_ABSORB : AE_MANA_SHIELD;
        /* Acore::AbsorbAuraOrderPred (ABI 10): by absorb_prio, higher first (Divine Aegis before the mage's shields,
         * Power Word: Shield after them), equal ones in application order (a stable insertion sort) */
        int order[DUEL_MAX_UNIT_AURAS], no = 0;
        for (int i = 0; i < t.n_auras; ++i) {
            if (t.auras[i].def < 0) continue;
            int p = AD(c, t.auras[i].def).absorb_prio, j = no++;
            while (j > 0 && AD(c, t.auras[order[j - 1]].def).absorb_prio < p) { order[j] = order[j - 1]; --j; }
            order[j] = i;
        }
        for (int oi = 0; oi < no && left > 0; ++oi) {
            int i = order[oi];
            AuraInst& a = t.auras[i];
            if (a.def < 0) continue;
            const DuelAuraDef& ad = AD(c, a.def);
            for (int k = 0; k < ad.n_effects && left > 0; ++k) {
                const DuelAuraEffectDef& ef = ad.effects[k];
                if (ef.type != want) continue;
                if (want == AE_ABSORB && ef.misc && !((ef.misc >> school) & 1)) continue;
                float cap = a.amount[k];
                float ratio = want == AE_MANA_SHIELD ? (ef.misc > 0 ? (float)ef.misc / 10.0f : 1.0f) : 0.0f;
                if (ratio > 0.0f && t.power / ratio < cap) cap = floorf(t.power / ratio);
                int take = (int)cap < left ? (int)cap : left;
                if (take <= 0) continue;
                a.amount[k] -= (float)take;
                left -= take;
                absorbed += take;
                if (ratio > 0.0f) t.power -= (float)take * ratio;
                if (a.amount[k] <= 0.0f || (ratio > 0.0f && t.power < ratio)) {
                    int def = a.def, caster = a.caster, sp = a.spell;
                    aura_remove_at(c, ti, i, false);
                    fire_procs(c, ti, PE_ABSORB_BREAK, -1, def, src, 0);
                    if (want == AE_ABSORB) shield_broken(c, ti, def, caster, sp);   /* AURA_REMOVE_BY_ENEMY_SPELL: Rapture */
                    break;
                }
            }
        }
    }
    return absorbed;
}

/* Cheat Death (spell_rog_cheat_death): a hit that would take the rogue's whole health instead leaves
 * 10% (or absorbs everything below 10%), at most once a minute, then -90% damage taken for a while.
 * AE_CHEAT_DEATH: value = chance %, coef = health % kept, misc = buff aura; the aura keeps the cooldown. */
static int cheat_death(Ctx& c, int ti, int amount) {
    Unit& t = c.e->u[ti];
    int ci = aura_find_effect(c, t, AE_CHEAT_DEATH, -2);
    if (ci < 0 || (float)amount < t.hp) return 0;
    AuraInst& a = t.auras[ci];
    if (a.cd_ms > 0) return 0;
    const DuelAuraDef& ad = AD(c, a.def);
    const DuelAuraEffectDef* ef = nullptr;
    for (int k = 0; k < ad.n_effects; ++k) if (ad.effects[k].type == AE_CHEAT_DEATH) ef = &ad.effects[k];
    if (!ef || !roll_pct(c.e, ef->value)) return 0;
    a.cd_ms = 60000;
    float keep = floorf(t.max_hp * ef->coef / 100.0f);
    int absorbed = t.hp > keep ? amount - (int)(t.hp - keep) : amount;
    if (ef->misc >= 0) aura_apply(c, ti, ti, ef->misc, -1, 0.0f, true);
    log_event(c.e, EV_PROC, (int8_t)ti, (int8_t)ti, -1, (int16_t)ef->misc, absorbed, 0, 0, -1);
    return absorbed;
}

/* ABI 17, vanilla pushback (Unit::InterruptOrDelaySpell, Entities/Unit.cpp:1298-1340; Spell::Delayed / DelayedChannel,
 * Spells/Spell.cpp:6873-6953): a damage hit (not a DoT tick) first rolls the resist chance, SPELLMOD_NOT_LOSE_CASTING_TIME
 * of the spell (pushback_red_pct: Mind Blast gloves 23043, 50) + SPELL_AURA_RESIST_PUSHBACK (pushback_immune: Martyrdom's
 * Focused Casting 100); a resisted hit delays nothing. Else the delay is GetNextDelayAtDamageMsTime (Spell.h:828):
 * pushback_ms - step * hits so far, at least pushback_min_ms (1000, 800, 600, 400, 200, 200 ...), no cap on the count.
 * A cast bar gets it back, up to the full cast time; a channel loses it, and so do its auras on the caster and on the
 * channel target (DelaySpellAuraHolder). */
static void pushback_vanilla(Ctx& c, int src, int dst) {
    Env* e = c.e;
    Unit& t = e->u[dst];
    const DuelSpellDef& cs = SP(c, t.cast_spell);
    const float resist = cs.pushback_red_pct + t.pushback_immune;
    if (resist > 0.0f && roll_pct(e, resist)) return;
    int32_t dl = G(c).pushback_ms - G(c).pushback_step_ms * t.pushbacks;
    if (dl < G(c).pushback_min_ms) dl = G(c).pushback_min_ms;
    t.pushbacks++;
    if (cs.flags & SF_CHANNEL) {
        if (dl > t.cast_remaining_ms) dl = t.cast_remaining_ms;
        t.cast_remaining_ms -= dl;
        int ai = t.channel_aura >= 0 ? aura_find(t, t.channel_aura, dst) : -1;
        if (ai >= 0 && t.auras[ai].remaining_ms > 0) t.auras[ai].remaining_ms -= dl;
        if (t.channel_tgt_aura >= 0 && t.channel_tgt >= 0) {   /* DelaySpellAuraHolder(spell id): each aura of it */
            Unit& w = e->u[t.channel_tgt];
            for (int i = 0; i < w.n_auras; ++i)
                if (w.auras[i].def >= 0 && w.auras[i].caster == dst && w.auras[i].spell == t.cast_spell &&
                    w.auras[i].remaining_ms > 0) w.auras[i].remaining_ms -= dl;
        }
        log_event(e, EV_PUSHBACK, (int8_t)src, (int8_t)dst, (int16_t)t.cast_spell, -1, -dl, 0, 0, t.pushbacks);
    } else {
        if (t.cast_remaining_ms + dl > t.cast_total_ms) dl = t.cast_total_ms - t.cast_remaining_ms;
        t.cast_remaining_ms += dl;
        log_event(e, EV_PUSHBACK, (int8_t)src, (int8_t)dst, (int16_t)t.cast_spell, -1, dl, 0, 0, t.pushbacks);
    }
}

/* ABI 17: an aura that loses a charge on every melee swing or melee ability of its owner, hit or not (Enrage 14204:
 * ProcFlags 20 = DEAL_MELEE_SWING | DEAL_MELEE_ABILITY with procEx TRIGGER_ON_NO_DAMAGE, spell_proc_event 12880;
 * Aura::IsAffectedOnSpell, Spells/SpellAuras.cpp:766-786), removed at 0 */
static void spend_melee_done_charges(Ctx& c, int ui) {
    Unit& u = c.e->u[ui];
    for (int i = 0; i < u.n_auras; ++i) {
        AuraInst& a = u.auras[i];
        if (a.def < 0 || a.charges <= 0 || !(AD(c, a.def).flags & AF_CHARGE_ON_MELEE_DONE)) continue;
        if (--a.charges <= 0) aura_remove_at(c, ui, i, false);
    }
}

/* ABI 17, vanilla: after damage from `src` landed on `dst` (amount after absorbs; the duel's last hit included).
 *  - AF_CHARGE_ON_MELEE_TAKEN (Inner Fire, ProcFlags 680: melee and ranged hits taken) loses one charge per hit;
 *  - Vampiric Embrace (AE_HEAL_CASTER_ON_DMG on dst, cast by src; UnitAuraProcHandler.cpp:1024-1037, spell_proc_event
 *    15286 school mask 32, ProcFlags 655360 = harmful spell and periodic hits taken): value % of the damage
 *    (triggerAmount * damage / 100, an integer) heals src and its team within 30 yd (15290, radius index 10), through
 *    their healing-taken modifiers (Mortal Strike), no coefficient. A wand shot (a ranged attack) and white swings do not
 *    proc it. */
static void vanilla_after_damage(Ctx& c, int src, int dst, int amount, int absorbed, int school, int spell, bool periodic) {
    Env* e = c.e;
    Unit& t = e->u[dst];
    const bool melee = !periodic && (spell < 0 || SP(c, spell).defense == DEF_MELEE);
    for (int i = 0; i < t.n_auras; ++i) {
        AuraInst& a = t.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        if (melee && (ad.flags & AF_CHARGE_ON_MELEE_TAKEN) && a.charges > 0) {   /* a landed hit, absorbed or not */
            if (--a.charges <= 0) { aura_remove_at(c, dst, i, false); continue; }
        }
        if (a.caster != src || amount <= 0 || spell < 0 || (SP(c, spell).flags2 & SF2_AUTO_REPEAT)) continue;
        for (int k = 0; k < ad.n_effects; ++k) {
            const DuelAuraEffectDef& ef = ad.effects[k];
            if (ef.type != AE_HEAL_CASTER_ON_DMG || !((ef.misc >> school) & 1)) continue;
            const int32_t base = (int32_t)a.amount[k] * amount / 100;
            if (base <= 0) continue;
            for (int j = 0; j < e->n_units; ++j) {
                Unit& w = e->u[j];
                if (!unit_alive(w) || is_enemy(e, src, j) || (j != src && unit_dist(e->u[src], w) > 30.0f)) continue;
                float heal = floorf((float)base * heal_taken_total(c, w, src));
                heal_apply(c, src, j, heal);
                log_event(e, EV_HEAL, (int8_t)src, (int8_t)j, (int16_t)spell, a.def, (int32_t)heal, 0, 0, 0);
            }
        }
    }
}

/* Applies final (already mitigated) damage. Returns the integer amount dealt. */
static int deal_damage(Ctx& c, int src, int dst, float dmgf, int school, int spell, int aura,
                       int outcome, int flags) {
    Env* e = c.e;
    Unit& t = e->u[dst];
    Unit& s = e->u[src];
    /* The first lethal hit ends the duel; nothing lands afterwards (DuelComplete). */
    if (fight_over(c) || !unit_alive(t)) return 0;
    bool periodic = (flags & 1) != 0;
    int amount = (int)floorf(dmgf);
    if (amount < 0) amount = 0;
    /* Ice Block ...: the hit is immune. ABI 14: a healer immune for the match takes no damage at all, its own
     * included (Shadow Word: Death's backlash), so it cannot die */
    if ((src != dst || t.match_immune) && ((t.immune_dmg >> school) & 1u)) {
        log_event(e, EV_DAMAGE, (int8_t)src, (int8_t)dst, (int16_t)spell, (int16_t)aura, 0, OUT_IMMUNE,
                  (int16_t)flags, school);
        return 0;
    }
    int absorbed = 0;
    /* ABI 11: a unit's damage to itself is absorbed too (Unit::CalcAbsorbResist has no attacker check: Power Word: Shield
     * takes Shadow Word: Death's backlash); no older kit deals damage to itself through here */
    if (amount > 0) {
        absorbed = absorb_damage(c, dst, src, school, amount);
        amount -= absorbed;
        if (amount > 0 && src != dst) {
            int cd = cheat_death(c, dst, amount);
            amount -= cd;
            absorbed += cd;
        }
        if (absorbed > 0)
            log_event(e, EV_ABSORB, (int8_t)src, (int8_t)dst, (int16_t)spell, (int16_t)aura, absorbed, 0,
                      (int16_t)flags, school);
    }
    /* Unit::DealDamage (Unit.cpp:1158-1172): damage >= health - 1 from the opponent ends the duel
     * and is cut to health - 1, so the loser is left at 1 HP */
    bool duel_ends = !e->arena && src != dst && amount > 0 && (float)amount >= t.hp - 1.0f;
    if (duel_ends) amount = t.hp > 1.0f ? (int)(t.hp - 1.0f) : 0;
    t.hp -= (float)amount;
    t.dmg_taken += (float)amount;
    if (src != dst) s.dmg_done += (float)amount;
    log_event(e, EV_DAMAGE, (int8_t)src, (int8_t)dst, (int16_t)spell, (int16_t)aura, amount,
              (int16_t)(amount == 0 && absorbed > 0 ? OUT_ABSORB : outcome), (int16_t)flags, school);
    if (src != dst && !periodic) enter_combat(c, src, dst);   /* DoT ticks don't refresh combat */
    if (src != dst && !periodic && school == SCHOOL_PHYSICAL && t.dmg_taken_flat > 0.0f && amount + absorbed > 0) {
        for (int i = 0; i < t.n_auras; ++i) {
            if (t.auras[i].def < 0 || t.auras[i].charges <= 0) continue;
            const DuelAuraDef& fd = AD(c, t.auras[i].def);
            for (int k = 0; k < fd.n_effects; ++k)
                if (fd.effects[k].type == AE_MOD_DMG_TAKEN_FLAT) {
                    if (--t.auras[i].charges <= 0) aura_remove_at(c, dst, i, false);
                    break;
                }
        }
    }
    if (G(c).rule_flags && src != dst) vanilla_after_damage(c, src, dst, amount, absorbed, school, spell, periodic);   /* ABI 17 */
    if (src != dst && amount + absorbed > 0) break_stealth(c, dst, periodic);
    /* Unit::DealDamage (U:1031-1043) removes the AURA_INTERRUPT_FLAG_TAKE_DAMAGE auras (Polymorph, Sap, Gouge, Blind,
     * the cower) on every damage event, "before checking !damage (absorbed damage breaks that type of auras)". The
     * damage-capped CC (Frost Nova ...) only counts damage that got through (HandleBreakableCCAuraProc, SAE:1205). */
    if (amount <= 0 && absorbed > 0) break_auras_on_damage(c, dst, src, 0);
    if (amount > 0) {
        if (RF(c, RF_PUSHBACK_SEQ)) {
            if (t.cast_spell >= 0 && src != dst && !periodic && !(SP(c, t.cast_spell).flags2 & SF2_NO_PUSHBACK))
                pushback_vanilla(c, src, dst);
        } else
        if (t.cast_spell >= 0 && src != dst && !periodic && !(SP(c, t.cast_spell).flags2 & SF2_NO_PUSHBACK)) {
            const DuelSpellDef& cs = SP(c, t.cast_spell);
            if (!(t.pushback_immune >= 100.0f || (t.pushback_immune > 0.0f && roll_pct(e, t.pushback_immune)))) {
                if (cs.flags & SF_CHANNEL) {
                    /* Spell::DelayedChannel (Spell.cpp:8150-8188): a quarter of the channel per hit, at most
                     * twice (isDelayableNoMore), and the channel's own auras lose the same time
                     * (DelayOwnedAuras): an Evocation cut short also loses its last ticks. ABI 10: AddPct(delay,
                     * -SPELLMOD_NOT_LOSE_CASTING_TIME) shortens it (Healing Focus 70 % on Penance) */
                    if (t.pushbacks < 2) {
                        t.pushbacks++;
                        int32_t dl = t.cast_total_ms / 4;
                        if (cs.pushback_red_pct > 0.0f) dl += (int32_t)((float)dl * -cs.pushback_red_pct / 100.0f);
                        if (dl > t.cast_remaining_ms) dl = t.cast_remaining_ms;
                        t.cast_remaining_ms -= dl;
                        int ai = t.channel_aura >= 0 ? aura_find(t, t.channel_aura, dst) : -1;
                        if (ai >= 0 && t.auras[ai].remaining_ms > 0) t.auras[ai].remaining_ms -= dl;
                        log_event(e, EV_PUSHBACK, (int8_t)src, (int8_t)dst, (int16_t)t.cast_spell, -1, -dl, 0, 0, t.pushbacks);
                    }
                } else if (t.pushbacks < G(c).max_pushbacks) {
                    /* Spell::Delayed (Spell.cpp:8104+): 500 ms, AddPct(-SPELLMOD_NOT_LOSE_CASTING_TIME): Healing Focus
                     * 2/2 makes a heal's pushback 150 ms (ABI 10) */
                    int32_t pb = G(c).pushback_ms;
                    if (cs.pushback_red_pct > 0.0f) pb += (int32_t)((float)pb * -cs.pushback_red_pct / 100.0f);
                    t.cast_remaining_ms += pb;
                    if (t.cast_remaining_ms > t.cast_total_ms) t.cast_remaining_ms = t.cast_total_ms;
                    t.pushbacks++;
                    log_event(e, EV_PUSHBACK, (int8_t)src, (int8_t)dst, (int16_t)t.cast_spell, -1,
                              pb, 0, 0, t.pushbacks);
                }
            }
        }
        if (K(c, t).power_type == POWER_RAGE && src != dst && t.hp > 0.0f) {
            if (RF(c, RF_RAGE_VANILLA))   /* ABI 17: RewardRage(damage, false): dmg / c * 2.5, then Berserker Rage x1.3 */
                gain_power(t, rage_quantize((float)amount / G(c).rage_conversion * G(c).rage_taken_factor * t.rage_taken_mult));
            else
                gain_power(t, rage_quantize(G(c).rage_taken_factor * (float)amount / G(c).rage_conversion * t.rage_taken_mult));
        }
        break_auras_on_damage(c, dst, src, amount);
        uint32_t ev = PE_TAKE_DAMAGE;
        if (!periodic && src != dst) {
            if (spell < 0) ev |= PE_WHITE;
            else if (SP(c, spell).defense == DEF_MELEE && !(SP(c, spell).flags2 & SF2_RANGED)) ev |= PE_YELLOW;
            if (outcome == OUT_CRIT) ev |= PE_TAKEN_CRIT;   /* a crit taken that got through the absorbs (Focused Will) */
        }
        /* the beaten unit procs nothing: in a duel DuelComplete runs inside DealDamage and the two are no
         * longer hostile (no Retaliation counter after the last hit), in the arena it is dead */
        if (!duel_ends && t.hp > 0.0f) fire_procs(c, dst, ev, spell, aura, src, amount);
    }
    if (duel_ends || t.hp <= 0.0f) {
        if (t.hp < 0.0f) t.hp = 0.0f;
        t.state |= US_DEAD;                /* lost the duel */
        t.cast_spell = -1;
        t.state &= ~(US_CASTING | US_CHANNELING);
        log_event(e, EV_DEATH, (int8_t)src, (int8_t)dst, (int16_t)spell, (int16_t)aura, 0, 0, 0, 0);
        /* ABI 11: a killing blow (Unit::Kill -> PROC_FLAG_KILL on the killer) spends the killer's AF_REMOVE_ON_KILL auras:
         * Shadow Word: Death's backlash (32409, 1 charge) deals nothing. A duel ends at 1 health: no kill */
        if (src != dst && t.hp <= 0.0f && unit_alive(s))
            for (int i = 0; i < s.n_auras; ++i)
                if (s.auras[i].def >= 0 && (AD(c, s.auras[i].def).flags & AF_REMOVE_ON_KILL)) aura_remove_at(c, src, i, false);
        if (e->arena) {   /* Unit::setDeathState: auras go, nothing pending stays */
            for (int i = 0; i < t.n_auras; ++i)
                if (t.auras[i].def >= 0) aura_remove_at(c, dst, i, false);
            t.n_queue = 0;
            t.next_swing = -1;
            t.charging = 0;
            t.state &= ~US_CHARGING;
            t.channel_aura = -1;
            for (int j = 0; j < e->n_units; ++j)   /* Unit::ClearComboPointHolders */
                if (e->u[j].combo_target == dst && e->u[j].combo) e->u[j].combo = 0;
        }
    }
    return amount;
}

/* ---- auras ----------------------------------------------------------------- */
static void auras_compact(Unit& u) {
    int w = 0;
    for (int i = 0; i < u.n_auras; ++i)
        if (u.auras[i].def >= 0) u.auras[w++] = u.auras[i];
    u.n_auras = w;
}

static bool dr_group_active(const Ctx& c, const Unit& u, int g) {
    for (int i = 0; i < u.n_auras; ++i)
        if (u.auras[i].def >= 0 && AD(c, u.auras[i].def).dr_group == g) return true;
    return false;
}

void unit_recompute(Ctx& c, int ui) {
    Unit& u = c.e->u[ui];
    uint32_t was = u.state;
    u.state &= (US_CASTING | US_CHARGING | US_DEAD | US_IN_COMBAT | US_MOVING | US_CHANNELING);   /* aura bits recomputed */
    float pos = 0.0f, neg = 0.0f;
    u.phys_taken_pct = 0.0f;
    u.bleed_taken_pct = 0.0f;
    u.heal_taken_pct = 0.0f;
    u.dmg_done_pct = u.rand_dmg_pct;   /* 0 unless training randomizes the units (cfg.rand_stat_pct) */
    u.magic_done_pct = 0.0f;
    u.spell_crit_taken_pct = 0.0f;
    float old_swing_mult = u.swing_time_mult > 0.0f ? u.swing_time_mult : 1.0f;
    u.swing_time_mult = 1.0f;
    u.immune_mech = 0;
    u.stance = -1;
    u.ap_bonus = 0.0f;
    u.dodge_bonus = 0.0f;
    u.parry_bonus = 0.0f;
    u.melee_crit_bonus = 0.0f;
    u.crit_taken_bonus = 0.0f;
    for (int s = 0; s < DUEL_N_SCHOOLS; ++s) u.dmg_taken_all[s] = 1.0f;
    u.immune_dmg = u.match_immune ? 0x7Fu : 0u;   /* ABI 14: a healer immune for the match (not to spells: CC lands) */
    u.immune_spells = 0;
    u.spell_resist_pct = 0.0f;
    u.spell_resist_mask = 0;
    u.cast_time_mult = 1.0f;
    u.pushback_immune = 0.0f;
    u.stealth_bonus = 0.0f;
    u.detect_bonus = 0.0f;
    u.allow_stealth_spells = 0;
    u.energy_regen_mult = 1.0f;
    u.haste_bonus = 0.0f;
    u.disarm_oh = 0;
    u.disarm_ranged = 0;
    u.arp_bonus = 0.0f;
    u.armor_mult = 1.0f;
    u.rage_taken_mult = 1.0f;
    u.only_next_swing = 0;
    u.dmg_taken_flat = 0.0f;
    u.aoe_taken_pct = 0.0f;
    u.low_hp_bonus_pct = 0.0f;
    u.low_hp_pct = 0.0f;
    for (int s = 0; s < DUEL_N_SCHOOLS; ++s) u.spell_hit_taken[s] = 0.0f;
    u.heal_taken_pos = 0.0f;
    u.heal_done_mult = 1.0f;
    u.heal_done_pos = 0.0f;
    u.heal_done_neg = 0.0f;
    u.cost_pct = 0.0f;
    u.n_next_spell = 0;
    u.dispel_resist = 0.0f;
    for (int s = 0; s < DUEL_N_SCHOOLS; ++s) u.school_done_mult[s] = 1.0f;   /* ABI 17 */
    u.armor_flat = 0.0f;
    u.dmg_done_flat = 0.0f;
    float hp_bonus = 0.0f;
    for (int i = 0; i < u.n_auras; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        if (ad.mechanic & MECH_SNARE) u.state |= US_SNARED;   /* Torment the Weak (Unit.cpp:8394) */
        bool one_cast = (ad.flags & AF_CONSUME_ON_ABILITY) != 0;   /* applies to the next ability only */
        bool next_spell = (ad.flags & AF_NEXT_SPELL) != 0;          /* ABI 10: only the cast that spends it */
        if (next_spell) u.n_next_spell++;
        /* a stacking aura's amount per stack (AuraEffect::CalculateAmount: amount *= stacks), ABI 10: Focused Will */
        float stk = (ad.flags & AF_STACK_SCALES) ? (float)a.stacks : 1.0f;
        for (int k = 0; k < ad.n_effects; ++k) {
            float v = a.amount[k];
            int misc = ad.effects[k].misc;
            switch (ad.effects[k].type) {
            case AE_MOD_SPEED_PCT:
                if (v > pos) pos = v;
                if (v < neg) neg = v;
                break;
            case AE_ROOT: u.state |= US_ROOTED; break;
            case AE_STUN: u.state |= US_STUNNED; break;
            case AE_FROZEN: u.state |= US_FROZEN; break;
            case AE_SILENCE: u.state |= US_SILENCED; break;
            case AE_FEAR: u.state |= US_FEARED; break;
            case AE_CONFUSE: u.state |= US_CONFUSED; break;
            case AE_PACIFY: u.state |= US_PACIFIED; break;
            case AE_STEALTH: u.state |= US_STEALTHED; u.stealth_bonus += v; break;
            case AE_DETECT_STEALTH: u.detect_bonus += v; break;
            case AE_DISARM:
                if (misc == 0 || (misc & 1)) u.state |= US_DISARMED;
                if (misc & 2) u.disarm_oh = 1;
                if (misc & 4) u.disarm_ranged = 1;
                break;
            case AE_MOD_DMG_TAKEN_PCT:   /* non-stacking: strongest wins (Blood Frenzy) */
                if (v > u.phys_taken_pct) u.phys_taken_pct = v;
                break;
            case AE_MOD_BLEED_TAKEN_PCT:
                if (v > u.bleed_taken_pct) u.bleed_taken_pct = v;
                break;
            case AE_MOD_HEAL_TAKEN_PCT:   /* GetMaxNegativeAuraModifier / GetMaxPositiveAuraModifier: one of each sign */
                if (v * stk < u.heal_taken_pct) u.heal_taken_pct = v * stk;
                if (v * stk > u.heal_taken_pos) u.heal_taken_pos = v * stk;
                break;
            case AE_MOD_HEAL_DONE_PCT:    /* GetTotalAuraMultiplier: the product (ABI 10) */
                u.heal_done_mult *= 1.0f + v / 100.0f;
                if (v > u.heal_done_pos) u.heal_done_pos = v;
                if (v < u.heal_done_neg) u.heal_done_neg = v;
                break;
            case AE_MOD_POWER_COST_PCT: if (!next_spell) u.cost_pct += v; break;   /* UNIT_FIELD_POWER_COST_MULTIPLIER */
            case AE_DISPEL_RESIST: u.dispel_resist += v; break;   /* GetTotalAuraModifier(MOD_DISPEL_RESIST), ABI 11 */
            case AE_MOD_DMG_DONE_PCT: if (!one_cast) u.dmg_done_pct += v; break;
            case AE_MOD_MAGIC_DMG_DONE_PCT: u.magic_done_pct += v; break;
            case AE_MOD_SPELL_CRIT_TAKEN_PCT: u.spell_crit_taken_pct += v * (float)a.stacks; break;
            case AE_MOD_ATTACK_SPEED_PCT:   /* haste h>0: /(1+h); slow h<0: *(1+|h|) (ApplyPercentModFloatVar) */
                u.swing_time_mult *= v >= 0.0f ? 1.0f / (1.0f + v / 100.0f) : 1.0f - v / 100.0f;
                break;
            case AE_MECHANIC_IMMUNITY: u.immune_mech |= misc; break;
            case AE_STANCE: u.stance = misc; break;
            case AE_MOD_DODGE_PCT: u.dodge_bonus += v; break;
            case AE_MOD_PARRY_PCT: u.parry_bonus += v; break;
            case AE_MOD_MELEE_CRIT_PCT: if (!one_cast && a.charges == 0 && ad.charges == 0) u.melee_crit_bonus += v; break;
            case AE_MOD_CRIT_TAKEN_PCT: u.crit_taken_bonus += v; break;
            case AE_MOD_DMG_TAKEN_ALL_PCT:
                for (int s = 0; s < DUEL_N_SCHOOLS; ++s)
                    if (!misc || ((misc >> s) & 1)) u.dmg_taken_all[s] *= 1.0f + v * stk / 100.0f;
                break;
            case AE_IMMUNE_DAMAGE:
                u.immune_dmg |= misc ? (uint32_t)misc : 0x7Fu;
                if (!misc || misc == 0x7F) u.state |= US_INVULN;
                break;
            case AE_IMMUNE_SPELLS: u.immune_spells |= misc ? (uint32_t)misc : 0x7Fu; break;
            case AE_SPELL_RESIST_PCT:
                if (v > u.spell_resist_pct) u.spell_resist_pct = v;
                u.spell_resist_mask |= misc ? (uint32_t)misc : 0x7Eu;
                break;
            case AE_MOD_CAST_SPEED_PCT:   /* + haste shortens casts, - (Mind-numbing) lengthens them */
                u.cast_time_mult *= v >= 0.0f ? 1.0f / (1.0f + v / 100.0f) : 1.0f - v / 100.0f;
                break;
            case AE_PUSHBACK_IMMUNE: if (v > u.pushback_immune) u.pushback_immune = v; break;
            case AE_MOD_ATTACK_POWER: u.ap_bonus += v; break;
            case AE_ALLOW_STEALTH_SPELLS: u.allow_stealth_spells = 1; break;
            case AE_MOD_ENERGY_REGEN_PCT: u.energy_regen_mult *= 1.0f + v / 100.0f; break;
            case AE_MOD_HASTE_PCT: u.haste_bonus += v; break;
            case AE_MOD_ARMOR_PEN_PCT: u.arp_bonus += v; break;
            case AE_MOD_ARMOR_PCT: u.armor_mult *= 1.0f + v / 100.0f; break;
            case AE_MOD_MAX_HEALTH: hp_bonus += v; break;
            case AE_MOD_RAGE_TAKEN_PCT: u.rage_taken_mult *= 1.0f + v / 100.0f; break;
            case AE_ONLY_NEXT_SWING: u.only_next_swing = 1; break;
            case AE_MOD_DMG_TAKEN_FLAT: u.dmg_taken_flat += v; break;
            case AE_MOD_AOE_TAKEN_PCT: u.aoe_taken_pct += v; break;
            case AE_MOD_DMG_VS_LOW_HP_PCT: u.low_hp_bonus_pct += v; u.low_hp_pct = (float)misc; break;
            case AE_MOD_SPELL_HIT_TAKEN_PCT:
                for (int s = 1; s < DUEL_N_SCHOOLS; ++s)
                    if (!misc || ((misc >> s) & 1)) u.spell_hit_taken[s] += v;
                break;
            /* ABI 17 (vanilla): SPELL_AURA_MOD_RESISTANCE on armor (TOTAL_VALUE, stacks scale: Sunder Armor),
             * SPELL_AURA_MOD_DAMAGE_DONE physical (UNIT_MOD_DAMAGE_MAINHAND TOTAL_VALUE: Touch of Weakness),
             * SPELL_AURA_MOD_DAMAGE_PERCENT_DONE by school (a product: Shadowform) */
            case AE_MOD_ARMOR_FLAT: u.armor_flat += v * stk; break;
            case AE_MOD_DMG_DONE_FLAT: u.dmg_done_flat += v * stk; break;
            case AE_MOD_SCHOOL_DMG_DONE_PCT:
                for (int s = 0; s < DUEL_N_SCHOOLS; ++s)
                    if (!misc || ((misc >> s) & 1)) u.school_done_mult[s] *= 1.0f + v * stk / 100.0f;
                break;
            default: break;
            }
        }
    }
    /* HandleAuraModIncreaseHealth: +amount health on apply, -amount on removal (never below 1) */
    if (hp_bonus != u.max_hp_bonus) {
        float d = hp_bonus - u.max_hp_bonus;
        u.max_hp += d;
        if (d > 0.0f) u.hp += d;
        else if (u.hp > 0.0f) u.hp = u.hp > -d ? u.hp + d : 1.0f;
        if (u.hp > u.max_hp) u.hp = u.max_hp;
        u.max_hp_bonus = hp_bonus;
    }
    /* Strongest slow only (GetMaxNegativeAuraModifier), strongest speed-up only. */
    u.speed_mult = (1.0f + pos / 100.0f) * (1.0f + neg / 100.0f);
    if (u.speed_mult < 0.0f) u.speed_mult = 0.0f;
    u.slow_mult = 1.0f + neg / 100.0f;   /* MOVE_RUN_BACK / MOVE_WALK: "only apply debuffs" */
    if (u.slow_mult < 0.0f) u.slow_mult = 0.0f;
    /* Unit.cpp:13068-13085: a haste/slow change rescales the remaining swing time */
    if (u.swing_ms > 0 && u.swing_time_mult != old_swing_mult)
        u.swing_ms = (int32_t)((float)u.swing_ms * u.swing_time_mult / old_swing_mult);
    if (u.oh_swing_ms > 0 && u.swing_time_mult != old_swing_mult)
        u.oh_swing_ms = (int32_t)((float)u.oh_swing_ms * u.swing_time_mult / old_swing_mult);
    if (!(u.state & US_CONFUSED)) u.conf_on = 0;   /* a new confuse starts a new wander box */
    if (!(u.state & US_FEARED)) { u.flee_on = 0; u.flee_moving = 0; }   /* ABI 11: a new fear starts a new flight */
    if ((was & US_STEALTHED) != (u.state & US_STEALTHED))
        log_event(c.e, EV_STEALTH, (int8_t)ui, (int8_t)ui, -1, -1, (u.state & US_STEALTHED) ? 1 : 0, 0, 0, 0);
}

void aura_remove_at(Ctx& c, int ui, int idx, bool expired) {
    Unit& u = c.e->u[ui];
    AuraInst& a = u.auras[idx];
    if (a.def < 0) return;
    int def = a.def;
    const DuelAuraDef& ad = AD(c, def);
    a.def = -1;
    if (ad.dr_group >= 0 && ad.dr_group < DUEL_N_DR) {
        u.dr_reset_ms[ad.dr_group] = G(c).dr_reset_ms;   /* countdown for the observation */
        u.dr_removed_tick[ad.dr_group] = (int32_t)c.e->tick;
    }
    if (!(ad.flags & AF_HIDDEN))
        log_event(c.e, EV_AURA_REMOVE, a.caster, (int8_t)ui, a.spell, (int16_t)def, 0, 0,
                  expired ? 0 : 1, 0);
    int cd_started = -1;
    if (a.spell >= 0 && a.caster == ui && (SP(c, a.spell).flags2 & SF2_CD_ON_AURA_END)) {
        u.cd_ms[a.spell] = SP(c, a.spell).cooldown_ms;
        cd_started = a.spell;
    }
    unit_recompute(c, ui);
    if (cd_started >= 0) observe_cooldown(c, ui, cd_started);   /* seen once the aura (Stealth) is gone */
    /* a channel's own aura ending (expired or dispelled) ends the channel */
    if ((ad.flags & AF_CHANNEL) && u.channel_aura == def && u.cast_spell >= 0 && !expired) cast_cancel(c, ui, FAIL_INTERRUPTED);
}

static float periodic_total(Ctx& c, int src, int dst, const DuelAuraDef& ad, const DuelAuraEffectDef& ef,
                            int spell, int cp) {
    const Unit& s = c.e->u[src];
    const Unit& t = c.e->u[dst];
    const DuelClassDef& k = K(c, s);
    float total;
    if (ef.misc == SCR_REND && ef.type == AE_PERIODIC_DAMAGE) {
        /* spell_warr_rend: per tick = DBC base (with DoT done mods) + coef * (raw avg weapon
         * damage + AP/14 * speed); the whole amount +35% while the target is above 75% health
         * (ranks 9-10). value = DBC base over the full duration. */
        float avgw = 0.5f * (k.weapon_min + k.weapon_max) + unit_ap(c, s) / 14.0f * k.weapon_speed;
        int ticks = ad.period_ms > 0 ? ad.duration_ms / ad.period_ms : 1;
        float effmod = spell >= 0 ? SP(c, spell).dmg_mult : 1.0f;     /* Improved Rend: EFFECT1 spellmod */
        float base = ef.value * effmod * k.phys_dmg_mult * (1.0f + s.dmg_done_pct / 100.0f);
        total = base + ef.coef * avgw * (float)ticks * effmod;
        if (t.hp > 0.75f * t.max_hp) total *= 1.35f;
        return total;
    } else {
        float power = (ad.school == SCHOOL_PHYSICAL) ? unit_ap(c, s) : K(c, s).spell_power + K(c, s).spell_power_school[ad.school];
        total = ef.value + ef.coef * power;
        if (cp > 0 && spell >= 0) {   /* Rupture-like finisher DoTs: the spell's per-CP data */
            const DuelSpellDef& sd = SP(c, spell);
            for (int k2 = 0; k2 < sd.n_effects; ++k2)
                if (sd.effects[k2].type == EFF_APPLY_AURA && sd.effects[k2].aura >= 0 &&
                    &AD(c, sd.effects[k2].aura) == &ad) {
                    total += sd.effects[k2].per_cp * (float)cp + sd.effects[k2].cp_coef * (float)cp * power;
                    break;
                }
        }
    }
    float mult = 1.0f;
    if (spell >= 0) mult *= SP(c, spell).dmg_mult;
    if (s.low_hp_bonus_pct > 0.0f && t.hp < t.max_hp * s.low_hp_pct / 100.0f) mult *= 1.0f + s.low_hp_bonus_pct / 100.0f;
    mult *= (ad.school == SCHOOL_PHYSICAL) ? k.phys_dmg_mult : k.magic_dmg_mult;
    mult *= 1.0f + s.dmg_done_pct / 100.0f;
    if (s.school_done_mult[ad.school] != 1.0f) mult *= s.school_done_mult[ad.school];   /* ABI 17: Shadowform */
    return total * mult;
}

/* dur_override > 0 replaces the aura's duration (finishers: base + per combo point). */
static int aura_apply_d(Ctx& c, int src, int dst, int def, int spell, float computed0, bool from_proc,
                        int32_t dur_override, int cp) {
    if (def < 0 || def >= c.r->n_auras) return -1;
    Env* e = c.e;
    Unit& t = e->u[dst];
    if (!unit_alive(t)) return -1;
    const DuelAuraDef& ad = AD(c, def);
    int32_t duration = dur_override > 0 ? dur_override : ad.duration_ms;
    bool hostile = src != dst && is_enemy(e, src, dst);   /* an ally's buff is not hostile (ABI 9) */
    bool pierce = spell >= 0 && (SP(c, spell).flags & SF_IGNORE_IMMUNE);
    if (hostile && !pierce && (((ad.mechanic & t.immune_mech) != 0) || ((t.immune_spells >> ad.school) & 1u))) {
        log_event(e, EV_IMMUNE, (int8_t)src, (int8_t)dst, (int16_t)spell, (int16_t)def, 0, OUT_IMMUNE, 0, 1);
        /* ABI 11: a ward whose mechanic immunity blocked it spends a charge (Fear Ward: the next fear fails and the ward
         * is gone; spell_proc 6346 HitMask IMMUNE) */
        if (ad.mechanic & t.immune_mech)
            for (int i = 0; i < t.n_auras; ++i) {
                AuraInst& w = t.auras[i];
                if (w.def < 0 || !(AD(c, w.def).flags & AF_WARD)) continue;
                const DuelAuraDef& wd = AD(c, w.def);
                bool covers = false;
                for (int k = 0; k < wd.n_effects; ++k)
                    if (wd.effects[k].type == AE_MECHANIC_IMMUNITY && (wd.effects[k].misc & ad.mechanic)) covers = true;
                if (!covers) continue;
                if (w.charges > 1) w.charges--;
                else aura_remove_at(c, dst, i, false);
            }
        return -1;
    }

    if (duration > 0 && ad.pvp_cap_ms > 0 && hostile && duration > ad.pvp_cap_ms) duration = ad.pvp_cap_ms;
    if (duration > 0 && ad.dr_group >= 0 && ad.dr_group < DUEL_N_DR && hostile) {
        int g = ad.dr_group;
        int lvl = t.dr_level[g];
        /* GetDiminishing (Unit.cpp:11366): reset when more than 15 s passed since the last aura of
         * the group was removed, by the global clock (independent of the update order) */
        if (!dr_group_active(c, t, g) &&
            (int64_t)(e->tick - t.dr_removed_tick[g]) * c.s->cfg.tick_ms > (int64_t)G(c).dr_reset_ms)
            lvl = 0;
        float mult = G(c).dr_mult[lvl < 3 ? lvl : 3];
        if (mult <= 0.0f) {
            int old = aura_find(t, def, src);
            if (old >= 0) aura_remove_at(c, dst, old, false);   /* Spell.cpp:3278 */
            log_event(e, EV_IMMUNE, (int8_t)src, (int8_t)dst, (int16_t)spell, (int16_t)def, 0, OUT_IMMUNE, 0, 0);
            /* the hit itself still counts (missInfo stays NONE, Spell.cpp:2749): Second Wind procs */
            if (ad.mechanic & (MECH_ROOT | MECH_STUN)) fire_procs(c, dst, PE_CC_TAKEN, spell, def, src, 0);
            return -1;
        }
        duration = (int32_t)((float)duration * mult);
        t.dr_level[g] = lvl + 1 > 3 ? 3 : lvl + 1;
        t.dr_reset_ms[g] = G(c).dr_reset_ms;
    }
    /* Hardiness / Iron Will (MECHANIC_DURATION_MOD on STUN): after the cap and DR, d += int(d * mod%) */
    if (duration > 0 && hostile && (ad.mechanic & MECH_STUN) && K(c, t).stun_dur_mult > 0.0f && K(c, t).stun_dur_mult != 1.0f)
        duration += (int32_t)((float)duration * (K(c, t).stun_dur_mult - 1.0f));
    if (duration > 0 && hostile && ad.mechanic) {   /* MECHANIC_DURATION_MOD(_NOT_STACK) on the victim */
        float mod = 0.0f;
        for (int i = 0; i < t.n_auras; ++i) {
            if (t.auras[i].def < 0) continue;
            const DuelAuraDef& md = AD(c, t.auras[i].def);
            for (int k = 0; k < md.n_effects; ++k)
                if (md.effects[k].type == AE_MECHANIC_DURATION_PCT && (md.effects[k].misc & ad.mechanic) && md.effects[k].value < mod)
                    mod = md.effects[k].value;
        }
        if (mod != 0.0f) duration += (int32_t)((float)duration * mod / 100.0f);
    }
    /* ATTR5_EXTRA_INITIAL_PERIOD (Bladestorm): a tick at once, then every period up to the end (7 over 6 s) */
    int ticks = (ad.period_ms > 0 && duration > 0) ? duration / ad.period_ms + ((ad.flags & AF_TICK_ON_APPLY) ? 1 : 0) : 0;
    int idx = aura_find(t, def, (ad.flags & AF_UNIQUE_TARGET) ? -1 : src);
    bool refresh = idx >= 0;
    float carry[DUEL_MAX_EFFECTS] = {0.0f, 0.0f, 0.0f, 0.0f};
    if (refresh) {
        AuraInst& a = t.auras[idx];
        if (ad.flags & AF_ROLLING) {
            /* CastDelayedSpellWithPeriodicAmount (Unit.cpp:15857-15869): the new per-tick amount
             * gets int(old_per_tick * ticks_left / total_ticks) */
            int old_ticks = ad.period_ms > 0 ? a.duration_ms / ad.period_ms : 0;
            for (int k = 0; k < ad.n_effects; ++k)
                if (ad.effects[k].type == AE_PERIODIC_DAMAGE && old_ticks > 0)
                    carry[k] = floorf(a.amount[k] * (float)a.ticks_left / (float)old_ticks);
        }
        if (a.stacks < ad.max_stacks) a.stacks++;
    } else {
        /* Reuse a removed slot rather than compacting: callers may be iterating. */
        idx = -1;
        if (t.n_auras >= DUEL_MAX_UNIT_AURAS) {
            for (int i = 0; i < t.n_auras; ++i)
                if (t.auras[i].def < 0) { idx = i; break; }
            if (idx < 0) return -1;
        } else {
            idx = t.n_auras++;
        }
        AuraInst& a = t.auras[idx];
        memset(&a, 0, sizeof(a));
        a.def = (int16_t)def;
        a.caster = (int8_t)src;
        a.stacks = 1;
    }
    AuraInst& a = t.auras[idx];
    a.spell = (int16_t)spell;
    a.duration_ms = duration;
    a.remaining_ms = duration > 0 ? duration : -1;
    a.charges = ad.charges;
    a.ticks_left = (int16_t)ticks;
    a.tick_timer_ms = (ad.flags & AF_TICK_ON_APPLY) ? 0 : (ad.flags & AF_FIRST_TICK_HALF) ? ad.period_ms / 2 : ad.period_ms;
    a.period_ms = ad.period_ms;
    a.ch_target = -1;
    a.break_left = ad.break_threshold;
    const Unit& srcu = e->u[src];
    for (int k = 0; k < ad.n_effects; ++k) {
        const DuelAuraEffectDef& ef = ad.effects[k];
        float v = ef.value;
        if (ef.type == AE_PERIODIC_DAMAGE) {
            float total = computed0 > 0.0f ? computed0 : periodic_total(c, src, dst, ad, ef, spell, cp);
            v = (ticks > 0 ? total / (float)ticks : 0.0f) + carry[k];
        } else if (ef.type == AE_ABSORB && computed0 > 0.0f && k == 0) {
            v = computed0;   /* an absorb computed by its proc (Divine Aegis: % of a heal that already had every layer) */
        } else if (ef.type == AE_ABSORB && (ad.flags & AF_HEAL_ABSORB)) {
            v = heal_absorb_amount(c, src, ef);   /* Power Word: Shield (ABI 10: the AzerothCore script's formula) */
        } else if (ef.type == AE_ABSORB || ef.type == AE_MANA_SHIELD) {
            /* absorb amount: base + coef * spell power (Ice Barrier, Mana Shield, the wards), snapshotted. The growing
             * dampening shrinks any shield by the % of the moment it is applied, and it keeps that size. Cheat Death is
             * no shield: its absorb is unlimited and chosen per hit (spell_rogue.cpp:184-208), so it is not touched. */
            v = floorf(ef.value + ef.coef * K(c, srcu).spell_power) * (spell >= 0 ? SP(c, spell).dmg_mult : 1.0f);
            float dm = damp_mult(c);
            if (dm < 1.0f) v = floorf(v * dm);
        } else if (ef.type == AE_PERIODIC_HEAL) {
            /* a HoT's tick (AuraEffect::CalculateAmount -> SpellHealingBonusDone(DOT) with the healer's done % left out,
             * SpellAuraEffects.cpp:552-560): base + int32(SP * coef per tick), SPELLMOD_DOT %, truncated; the healing-done
             * % and every taken modifier apply at each tick (aura_tick) */
            float bonus = floorf(ef.coef * K(c, srcu).spell_power);
            v = floorf((ef.value + bonus) * (spell >= 0 ? SP(c, spell).dmg_mult : 1.0f));
        } else if (ef.type == AE_MOD_ATTACK_POWER && ef.coef > 0.0f) {
            /* Blood Fury (Spells/SpellEffects.cpp:764-773): uint32(25 x GetTotalAttackPowerValue / 100), the total attack
             * power with every aura on the caster (Battle Shout, a Demoralizing Shout on it) at the cast (ABI 18) */
            v = ef.value + floorf(ef.coef * unit_ap(c, srcu));
        }
        a.amount[k] = v;
    }
    if (!(ad.flags & AF_HIDDEN))
        log_event(e, refresh ? EV_AURA_REFRESH : EV_AURA_APPLY, (int8_t)src, (int8_t)dst, (int16_t)spell,
                  (int16_t)def, duration, 0, from_proc ? 4 : 0, a.stacks);
    if ((ad.flags & AF_PURGE_ON_APPLY) && !hostile) {
        /* ATTR1_IMMUNITY_PURGES_EFFECT (SI:2515-2603): drop hostile auras the new immunity covers */
        uint32_t im = 0, is = 0;
        for (int k = 0; k < ad.n_effects; ++k) {
            if (ad.effects[k].type == AE_MECHANIC_IMMUNITY) im |= (uint32_t)ad.effects[k].misc;
            if (ad.effects[k].type == AE_IMMUNE_SPELLS || ad.effects[k].type == AE_IMMUNE_DAMAGE)
                is |= ad.effects[k].misc ? (uint32_t)ad.effects[k].misc : 0x7Fu;
        }
        for (int i = 0; i < t.n_auras; ++i) {
            if (t.auras[i].def < 0 || i == idx || t.auras[i].caster == dst) continue;
            const DuelAuraDef& od = AD(c, t.auras[i].def);
            if ((od.mechanic & im) || ((is >> od.school) & 1u)) aura_remove_at(c, dst, i, false);
        }
    }
    if (ad.flags & AF_UNIQUE_CASTER) {   /* one such aura per caster (one sheep at a time); Grace: one target per priest */
        for (int j = 0; j < e->n_units; ++j) {
            if (j == dst) continue;
            int o = aura_find(e->u[j], def, src);
            if (o >= 0) aura_remove_at(c, j, o, false);
        }
    }
    if (ad.mechanic & MECH_DISARM) {
        t.next_swing = -1;
        for (int i = 0; i < t.n_auras; ++i)
            if (t.auras[i].def >= 0 && (AD(c, t.auras[i].def).flags & AF_BREAK_ON_DISARM)) aura_remove_at(c, dst, i, false);
    }
    unit_recompute(c, dst);
    if (hostile && (ad.flags & AF_DEBUFF) && !(spell >= 0 && (SP(c, spell).flags2 & SF2_NO_REVEAL))) break_stealth(c, dst);
    if (unit_loc(t)) {
        if (t.cast_spell >= 0) cast_cancel(c, dst, FAIL_STUNNED);
        /* ABI 18: Unit::SetStunned / SetFeared call CastStop at once (Entities/Unit.cpp:1479-1484, 10134-10143), which
         * ends the wand too: a stun that a trinket breaks within the same tick still stops it */
        wand_stop(c, dst);
    } else if ((t.state & US_SILENCED) && t.cast_spell >= 0 && (SP(c, t.cast_spell).flags2 & SF2_PREV_SILENCE)) {
        cast_cancel(c, dst, FAIL_SILENCED);
    }
    /* Player::RemoveItemDependentAurasAndCasts (P:12928-12932): a disarm interrupts the current casts that need the
     * weapon it took (Slam, Shattering Throw); as any interrupted cast bar, that refunds the GCD */
    if ((ad.mechanic & MECH_DISARM) && t.cast_spell >= 0 && !weapon_usable(c, t, SP(c, t.cast_spell)))
        cast_cancel(c, dst, FAIL_DISARMED);
    if (hostile) {
        if (ad.mechanic & DUEL_CC_MECH_MASK) {
            Unit& su = e->u[src];
            su.ep_cc++;
            if (duration > 0) su.ep_cc_ms += duration;
        }
        fire_procs(c, src, PE_APPLY_AURA, spell, def, dst, 0);
        /* "struck by a stun or root" (spell_warr_second_wind::CheckProc: mechanic mask). Triggered
         * CC (Frostbite) counts: 29838 has SPELL_ATTR3_CAN_PROC_FROM_PROCS (SpellAuras.cpp:2246).
         * A proc that must ignore triggered CC can use cond NOT_FROM_PROC. */
        if (ad.mechanic & (MECH_ROOT | MECH_STUN)) fire_procs(c, dst, PE_CC_TAKEN, spell, def, src, 0);
    }
    return idx;
}

int aura_apply(Ctx& c, int src, int dst, int def, int spell, float computed0, bool from_proc) {
    return aura_apply_d(c, src, dst, def, spell, computed0, from_proc, 0, 0);
}

/* ABI 11 loadout rule: against an enemy team with a healer (a class with `healer`), the passive vs_healer_from is replaced
 * by vs_healer_to: the Subtlety rogue's main hand carries Wound Poison VII instead of Instant Poison (healer_counters.md
 * §2.4). Decided at reset from the episode's classes: duels and arenas without a priest keep the old passives. */
void apply_passives(Ctx& c, int ui) {
    const Env* e = c.e;
    const DuelClassDef& k = K(c, e->u[ui]);
    bool vs_healer = false;
    if (k.vs_healer_from >= 0 && k.vs_healer_to >= 0 && k.vs_healer_from != k.vs_healer_to)
        for (int j = 0; j < e->n_units; ++j)
            if (is_enemy(e, ui, j) && c.r->classes[e->u[j].cls].healer) vs_healer = true;
    for (int i = 0; i < k.n_passives; ++i) {
        int p = k.passives[i];
        if (vs_healer && p == k.vs_healer_from) p = k.vs_healer_to;
        aura_apply(c, ui, ui, p, -1, 0.0f, false);
    }
}

static void aura_tick(Ctx& c, int ui, int idx) {
    Unit& u = c.e->u[ui];
    AuraInst a = u.auras[idx];          /* copy: damage may remove auras */
    const DuelAuraDef& ad = AD(c, a.def);
    for (int k = 0; k < ad.n_effects; ++k) {
        const DuelAuraEffectDef& ef = ad.effects[k];
        if (ef.type == AE_PERIODIC_DAMAGE) {
            /* HandlePeriodicDamageAurasTick: snapshotted amount -> taken mods -> (bleeds
             * skip armor; Rend / Deep Wounds never crit) -> resilience. Stacking DoTs
             * (Deadly Poison) tick per stack. */
            int src = a.caster;
            float dmg = floorf(a.amount[k]);
            if (ad.flags & AF_STACK_SCALES) dmg *= (float)a.stacks;
            bool physical = ad.school == SCHOOL_PHYSICAL;
            if (physical && (ad.flags & AF_BLEED)) dmg += u.dmg_taken_flat;   /* Unit.cpp:8852-8861 */
            float taken = 1.0f;
            if (physical) taken *= 1.0f + u.phys_taken_pct / 100.0f;
            /* Trauma (MOD_MECHANIC_DAMAGE_TAKEN_PERCENT, bleed) on bleed ticks, unless the DoT has
             * SPELL_ATTR6_IGNORE_CASTER_DAMAGE_MODIFIERS (Deep Wounds 12721; SpellInfo.cpp:1655) */
            if ((ad.flags & AF_BLEED) && !(ad.flags & AF_IGNORE_DMG_MODS)) taken *= 1.0f + u.bleed_taken_pct / 100.0f;
            dmg = floorf(dmg * taken);
            if (u.dmg_taken_all[ad.school] != 1.0f) dmg = floorf(dmg * u.dmg_taken_all[ad.school]);
            if (physical && !(ad.flags & AF_BLEED)) dmg = armor_reduce(c, c.e->u[src], u, dmg);
            dmg = apply_resilience(c, u, dmg, false);
            if (RF(c, RF_SPELL_RESIST))   /* ABI 17: DoT ticks of a binary spell resist with 10 % of the resistance */
                dmg = partial_resist(c, ui, ad.school, a.spell >= 0 && (SP(c, a.spell).flags2 & SF2_BINARY), true, dmg);
            int amount = deal_damage(c, src, ui, dmg, ad.school, a.spell, a.def, OUT_HIT, 1);
            for (int k2 = 0; k2 < ad.n_effects; ++k2) {
                /* ABI 17, SPELL_AURA_PERIODIC_LEECH (Spells/SpellAuras.cpp:4665-4745, Devouring Plague): the damage
                 * dealt (DealDamage's return) * multiplier, here value % (100 * EffectMultipleValue, with SPELLMOD_ALL_
                 * EFFECTS applied to the damage again: Darkness 5/5 -> 110), heals the caster through its healing-taken
                 * modifiers (SpellHealingBonusTaken) */
                if (ad.effects[k2].type != AE_LEECH_PCT || amount <= 0 || src == ui || !unit_alive(c.e->u[src])) continue;
                const int32_t base = (int32_t)((float)amount * a.amount[k2] / 100.0f);
                const float heal = floorf((float)base * heal_taken_total(c, c.e->u[src], src));
                heal_apply(c, src, src, heal);
                log_event(c.e, EV_HEAL, (int8_t)src, (int8_t)src, a.spell, a.def, (int32_t)heal, 0, 1, 0);
            }
            if (src != ui) fire_procs(c, src, PE_PERIODIC_TICK, a.spell, a.def, ui, amount);
        } else if (ef.type == AE_PERIODIC_HEAL_PCT) {
            if (!fight_over(c)) {
                /* SPELL_AURA_OBS_MOD_HEALTH (Enraged Regeneration, Second Wind, Glyph of Evocation): % of max health
                 * times the healing-taken modifiers, and in an arena the target's arena dampening (74410) and the
                 * growing dampening (HandlePeriodicHealAurasTick, SpellAuraEffects.cpp:6603-6638; one truncation here,
                 * AzerothCore truncates the % first: at most 1 health per tick). The sheep's regeneration is
                 * Player::RegenerateHealth: no modifier of either kind, no healer. */
                bool regen = (ad.mechanic & MECH_POLYMORPH) != 0;
                float hmod = regen ? 1.0f : 1.0f + u.heal_taken_pct / 100.0f;
                if (!regen && u.heal_taken_pos != 0.0f) hmod *= 1.0f + u.heal_taken_pos / 100.0f;   /* ABI 10 */
                float x = u.max_hp * a.amount[k] / 100.0f * hmod;
                /* the target's strongest negative MOD_HEALING_DONE_PERCENT: the arena's -10 % (74410) or, when stronger,
                 * Unrelenting Assault's -50 % (ABI 10; both are healing-done auras, only the strongest counts here) */
                float apct = c.e->arena ? c.s->cfg.arena_heal_done_pct : 0.0f;
                float dn = (u.heal_done_neg < apct) ? fmaxf(0.0f, 1.0f + u.heal_done_neg / 100.0f) : arena_heal_mult(c);
                float m = regen ? 1.0f : dn * damp_mult(c);
                if (m != 1.0f) x *= m;
                float heal = floorf(x);
                heal_apply(c, regen ? -1 : a.caster, ui, heal);
                log_event(c.e, EV_HEAL, (int8_t)(regen ? ui : a.caster), (int8_t)ui, -1, a.def, (int32_t)heal, 0, 1, 0);
            }
        } else if (ef.type == AE_PERIODIC_HEAL) {
            /* a HoT tick (HandlePeriodicHealAurasTick, SpellAuraEffects.cpp:6581-6660): the snapshotted amount * the
             * healer's healing-done % now (Focused Power, the arena's -10 %, Unrelenting Assault), truncated, then the
             * target's taken side (heal_taken_total), truncated. Disc HoTs never crit (no ABILITY_PERIODIC_CRIT). */
            if (!fight_over(c)) {
                int src = a.caster;
                float x = floorf(a.amount[k] * heal_done_total(c, c.e->u[src]));
                float heal = floorf(x * heal_taken_total(c, u, src));
                heal_apply(c, src, ui, heal);
                log_event(c.e, EV_HEAL, (int8_t)src, (int8_t)ui, a.spell, a.def, (int32_t)heal, 0, 1, 0);
            }
        } else if (ef.type == AE_PERIODIC_ENERGIZE) {
            if (in_combat(c, u) || !(ad.flags & AF_HIDDEN)) {   /* passives (Anger Management) need combat */
                float amt = a.amount[k];
                if (ef.coef > 0.0f) amt = floorf(u.max_power * ef.coef / 100.0f);   /* % of max power (Evocation) */
                gain_power(u, amt);
                if (!(ad.flags & AF_HIDDEN))   /* passive trickles (Anger Management) stay out of the log */
                    log_event(c.e, EV_ENERGIZE, (int8_t)ui, (int8_t)ui, -1, a.def, (int32_t)amt, 0, 1, 0);
            }
        } else if (ef.type == AE_PERIODIC_TRIGGER) {
            if (ef.misc >= 0 && ef.misc < c.r->n_spells && !fight_over(c)) {
                int tgt = u.victim;   /* Bladestorm whirlwinds, pets: at the owner's victim (PetAI::OwnerAttacked) */
                /* ABI 11: a pet sent at a target (the Shadowfiend) keeps attacking it while it lives, then the owner's victim */
                if (!(ad.flags & AF_CHANNEL) && a.ch_target >= 0 && a.ch_target < c.e->n_units && unit_alive(c.e->u[a.ch_target]))
                    tgt = a.ch_target;
                if ((ad.flags & AF_CHANNEL) && a.ch_target >= 0) {
                    /* a channel's bolts go to the channel target (Penance); a dead target ends the channel
                     * (Spell::UpdateChanneledTargetList) */
                    tgt = a.ch_target;
                    if (!unit_alive(c.e->u[tgt])) {
                        if (u.cast_spell >= 0 && u.channel_aura == a.def) cast_cancel(c, ui, FAIL_TARGET_STATE);
                        continue;
                    }
                }
                trigger_spell(c, ui, ef.misc, tgt);
            }
        }
    }
}

void auras_update(Ctx& c, int ui, int32_t dt) {
    Unit& u = c.e->u[ui];
    int n0 = u.n_auras;   /* auras added by procs during this pass start next tick */
    for (int i = 0; i < n0; ++i) {
        if (u.auras[i].def < 0) continue;
        if (u.auras[i].cd_ms > 0) u.auras[i].cd_ms = u.auras[i].cd_ms > dt ? u.auras[i].cd_ms - dt : 0;
        bool permanent = u.auras[i].duration_ms <= 0;
        if (!permanent) u.auras[i].remaining_ms -= dt;
        const DuelAuraDef& ad = AD(c, u.auras[i].def);
        if (ad.period_ms > 0) {
            u.auras[i].tick_timer_ms -= dt;
            while (u.auras[i].def >= 0 && u.auras[i].tick_timer_ms <= 0 &&
                   (u.auras[i].ticks_left > 0 || permanent)) {
                u.auras[i].tick_timer_ms += u.auras[i].period_ms > 0 ? u.auras[i].period_ms : ad.period_ms;
                if (u.auras[i].ticks_left > 0) u.auras[i].ticks_left--;
                aura_tick(c, ui, i);
                if (!unit_alive(u)) return;
            }
        }
        if (u.auras[i].def >= 0 && !permanent && u.auras[i].remaining_ms <= 0)
            aura_remove_at(c, ui, i, true);
    }
    auras_compact(u);
}

/* Removes auras carrying any of the mechanics in `mask` (PvP trinket, Blink, Vanish ...). A hostile
 * removal (Dispel Mechanic) ends the unit's own auras too, e.g. a stealthed unit's snare. */
static void remove_mechanic(Ctx& c, int ui, int mask) {
    Unit& u = c.e->u[ui];
    for (int i = 0; i < u.n_auras; ++i) {
        if (u.auras[i].def < 0) continue;
        const DuelAuraDef& ad = AD(c, u.auras[i].def);
        bool hit = (ad.mechanic & mask) != 0;
        if (!hit) {   /* effect-level mechanics: an aura that roots/stuns/fears without a mechanic flag */
            for (int k = 0; k < ad.n_effects && !hit; ++k) {
                int ty = ad.effects[k].type;
                hit = ((mask & MECH_STUN) && ty == AE_STUN && (ad.flags & AF_DEBUFF)) ||
                      ((mask & MECH_ROOT) && ty == AE_ROOT && (ad.flags & AF_DEBUFF)) ||
                      ((mask & MECH_FEAR) && ty == AE_FEAR) ||
                      ((mask & (MECH_POLYMORPH | MECH_DISORIENT)) && ty == AE_CONFUSE) ||
                      ((mask & MECH_SNARE) && ty == AE_MOD_SPEED_PCT && ad.effects[k].value < 0.0f && (ad.flags & AF_DEBUFF));
            }
        }
        if (hit) aura_remove_at(c, ui, i, false);
    }
}

/* ---- procs ----------------------------------------------------------------- */
static void run_script(Ctx& c, const DuelProcDef& pd, int owner, int target, int amount) {
    (void)amount;
    if (pd.script == SCR_DEEP_WOUNDS) {
        /* spell_warr_deep_wounds_aura + spell_warr_deep_wounds (spell_warrior.cpp:254-284, 1065-1093):
         *   bp   = int32((MINDAMAGE + MAXDAMAGE) / 2)   sheet: AP bonus and TOTAL_PCT (2H spec, Wrecking Crew)
         *   dmg  = MeleeDamageBonusTaken(bp, 12868)      Blood Frenzy, and Trauma (12868 has mechanic BLEED)
         *   tick = int32(dmg * value% / ticks)           ApplyPct(damage, 16 * rank / 6)
         * Refreshes roll the unticked remainder in (AF_ROLLING). */
        const Unit& o = c.e->u[owner];
        const Unit& t = c.e->u[target];
        const DuelClassDef& k = K(c, o);
        const DuelAuraDef& ad = AD(c, pd.aura);
        float pct = k.phys_dmg_mult * (1.0f + o.dmg_done_pct / 100.0f);
        float bonus = unit_ap(c, o) / 14.0f * k.weapon_speed;
        float bp = floorf(0.5f * ((k.weapon_min + bonus) * pct + (k.weapon_max + bonus) * pct));
        float dmg = floorf(bp * (1.0f + t.phys_taken_pct / 100.0f) * (1.0f + t.bleed_taken_pct / 100.0f));
        int ticks = ad.period_ms > 0 ? ad.duration_ms / ad.period_ms : 1;
        float tick = floorf(dmg * pd.value / 100.0f / (float)ticks);
        aura_apply(c, owner, target, pd.aura, -1, tick * (float)ticks, true);
    } else if (pd.script == SCR_RAPTURE) {
        /* Rapture (SpellAuras.cpp:1740-1790): the priest gets CalculatePct(max mana, value) (47755); the shielded unit
         * (100 % at rank 3) 2 % of its maximum mana (63654), 8 rage (63653) or 16 energy (63655) */
        Unit& o = c.e->u[owner];
        if (K(c, o).power_type == POWER_MANA) {
            float m = floorf(o.max_power * pd.value / 100.0f);
            gain_power(o, m);
            log_event(c.e, EV_ENERGIZE, (int8_t)owner, (int8_t)owner, -1, -1, (int32_t)m, 0, 4, POWER_MANA);
        }
        if (target >= 0 && target < c.e->n_units && unit_alive(c.e->u[target])) {
            Unit& t = c.e->u[target];
            int pt = K(c, t).power_type;
            float g = pt == POWER_MANA ? floorf(t.max_power * 2.0f / 100.0f) : pt == POWER_RAGE ? 8.0f
                    : pt == POWER_ENERGY ? 16.0f : 0.0f;
            if (g > 0.0f) {
                gain_power(t, g);
                log_event(c.e, EV_ENERGIZE, (int8_t)owner, (int8_t)target, -1, -1, (int32_t)g, 0, 4, pt);
            }
        }
    }
}

static void add_combo(Ctx& c, int ui, int n, int target) {
    Unit& u = c.e->u[ui];
    int mx = G(c).max_combo > 0 ? G(c).max_combo : 5;
    if (target >= 0 && target != u.combo_target) {   /* points on a new target: the old ones are gone */
        u.combo = 0;
        u.combo_target = target;
    }
    int old = u.combo;
    u.combo += n;
    if (u.combo > mx) u.combo = mx;
    if (u.combo < 0) u.combo = 0;
    if (u.combo != old) log_event(c.e, EV_COMBO, (int8_t)ui, (int8_t)u.combo_target, -1, -1, u.combo, 0, 0, n);
}

static void fire_procs(Ctx& c, int owner, uint32_t events, int spell, int aura_def, int target, int amount) {
    Env* e = c.e;
    static const int MAXP = 24;
    if (e->u[owner].state & US_DEAD) return;
    if (e->proc_depth > 8) return;   /* a data loop (aura -> proc -> aura ...) must not blow the stack */
    /* collect first: proc actions may add or remove auras */
    int list[MAXP], from[MAXP], from_def[MAXP];
    int n = 0;
    const Unit& u = e->u[owner];
    for (int i = 0; i < u.n_auras && n < MAXP; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        for (int k = 0; k < ad.n_effects && n < MAXP; ++k)
            if (ad.effects[k].type == AE_PROC) { from[n] = i; from_def[n] = a.def; list[n++] = ad.effects[k].misc; }
    }
    for (int j = 0; j < n; ++j) {
        int p = list[j];
        if (p < 0 || p >= c.r->n_procs) continue;
        const DuelProcDef& pd = c.r->procs[p];
        if (!(pd.events & events)) continue;
        if ((pd.require & events) != pd.require) continue;
        if (!mask_empty(pd.spell_mask, DUEL_SPELL_WORDS) && (spell < 0 || !mask_has(pd.spell_mask, DUEL_SPELL_WORDS, spell))) continue;
        if (!mask_empty(pd.aura_mask, DUEL_AURA_WORDS) && (aura_def < 0 || !mask_has(pd.aura_mask, DUEL_AURA_WORDS, aura_def))) continue;
        if (pd.aura_flags && (aura_def < 0 || (AD(c, aura_def).flags & pd.aura_flags) != pd.aura_flags)) continue;
        if ((pd.cond & PC_TARGET_CASTING) && (target < 0 || e->u[target].cast_spell < 0)) continue;
        if ((pd.cond & PC_NOT_FROM_PROC) && e->proc_depth > 0) continue;
        if ((pd.cond & PC_ATTACKER_FRONT) && (target < 0 || !has_in_arc(e->u[owner], e->u[target], DUEL_PI))) continue;
        /* spell_warr_retaliation::CheckProc (SWr:899-904): not while the owner is stunned (UNIT_STATE_STUNNED: every
         * MOD_STUN aura, Sap, Gouge and the cower included; a feared or confused owner still counterattacks) */
        if ((pd.cond & PC_OWNER_FREE) && (e->u[owner].state & US_STUNNED)) continue;
        /* a triggered spell without ATTR3_NOT_A_PROC procs only TRIGGERED_CAN_PROC rows (ABI 10, heal events only) */
        if ((events & PE_TRIGGERED) && !(pd.cond & PC_TRIGGERED_OK)) continue;
        Unit& o = e->u[owner];
        if (o.auras[from[j]].def != from_def[j]) continue;   /* the source aura went away meanwhile */
        /* PC_ICD_WINDOW (Rapture): within 500 ms of the proc that started the cooldown more procs still pay out */
        bool in_window = (pd.cond & PC_ICD_WINDOW) && o.proc_icd_ms[p] > pd.icd_ms - 500;
        if (o.proc_icd_ms[p] > 0 && !in_window) continue;
        float chance = pd.chance;
        if (pd.ppm > 0.0f) {   /* procs per minute over the weapon that hit (Unit::GetPPMProcChance) */
            const DuelClassDef& k = K(c, o);
            float sp = (events & PE_OFFHAND) ? k.oh_speed : k.weapon_speed;
            chance = pd.ppm * sp / 60.0f * 100.0f;
        }
        if (pd.cond & PC_PER_COMBO) chance *= (float)amount;   /* Relentless Strikes: % per combo point */
        bool ok;
        if (e->debug & DBG_FORCE_PROC) ok = true;
        else if (e->debug & DBG_FORCE_NOPROC) ok = false;
        else ok = roll_pct(e, chance);
        if (!ok) continue;
        if (pd.icd_ms > 0 && !in_window) o.proc_icd_ms[p] = pd.icd_ms;
        log_event(e, EV_PROC, (int8_t)owner, (int8_t)target, (int16_t)spell, (int16_t)pd.aura, amount, 0, 0, p);
        if (o.auras[from[j]].charges > 0) {   /* a charged proc aura (Retaliation) spends one per proc */
            if (--o.auras[from[j]].charges <= 0) aura_remove_at(c, owner, from[j], false);
        }
        e->proc_depth++;
        switch (pd.action) {
        case PA_APPLY_AURA_SELF: aura_apply(c, owner, owner, pd.aura, -1, 0.0f, true); break;
        case PA_APPLY_AURA_TARGET:
            if (target >= 0 && target != owner) aura_apply(c, owner, target, pd.aura, -1, 0.0f, true);
            break;
        case PA_SCRIPT: run_script(c, pd, owner, target, amount); break;
        case PA_ENERGIZE:
            gain_power(o, pd.value);
            log_event(e, EV_ENERGIZE, (int8_t)owner, (int8_t)owner, (int16_t)spell, -1, (int32_t)pd.value, 0, 4, -1);
            break;
        case PA_ENERGIZE_PCT: {   /* ABI 11: ENERGIZE_PCT of the owner's maximum power (Mana Leech 34650: 5 %) */
            float amt = floorf(o.max_power * pd.value / 100.0f);
            gain_power(o, amt);
            log_event(e, EV_ENERGIZE, (int8_t)owner, (int8_t)owner, (int16_t)spell, -1, (int32_t)amt, 0, 4, K(c, o).power_type);
        } break;
        case PA_ADD_COMBO:   /* on the current target (Honor Among Thieves 51699 needs a hostile selection) */
            if (o.target >= 0 && is_enemy(e, owner, o.target)) add_combo(c, owner, (int)pd.value, o.target);
            break;
        case PA_TRIGGER_SPELL:
            if (pd.spell >= 0 && pd.spell < c.r->n_spells)
                trigger_spell(c, owner, pd.spell, (target >= 0 && target != owner) ? target : o.victim);
            break;
        case PA_APPLY_AURA_HEALED:   /* Grace, Inspiration: on the healed unit, the healer itself included */
            if (target >= 0 && target < e->n_units && unit_alive(e->u[target])) aura_apply(c, owner, target, pd.aura, -1, 0.0f, true);
            break;
        case PA_APPLY_AURA_TEAM:     /* Renewed Hope 63944 -> 68066 on the party */
            for (int m = 0; m < e->n_units; ++m)
                if (!is_enemy(e, owner, m) && unit_alive(e->u[m])) aura_apply(c, owner, m, pd.aura, -1, 0.0f, true);
            break;
        case PA_ABSORB_FROM_HEAL:
            /* Divine Aegis (spell_pri_divine_aegis, spell_priest.cpp:201-237): CalculatePct(int32(heal), value), plus the
             * target's existing Aegis (any caster), capped at the aura's absorb value (125 * level = 10000) */
            if (target >= 0 && target < e->n_units && unit_alive(e->u[target]) && pd.aura >= 0) {
                const DuelAuraDef& da = AD(c, pd.aura);
                float cap = da.n_effects > 0 ? da.effects[0].value : 0.0f;
                int32_t absorb = (int32_t)((float)amount * pd.value / 100.0f);
                int ex = aura_find(e->u[target], pd.aura, -1);
                if (ex >= 0) absorb += (int32_t)e->u[target].auras[ex].amount[0];
                if (cap > 0.0f && (float)absorb > cap) absorb = (int32_t)cap;
                if (absorb > 0) aura_apply(c, owner, target, pd.aura, -1, (float)absorb, true);
            }
            break;
        default: break;
        }
        e->proc_depth--;
    }
}

/* ---- spells ---------------------------------------------------------------- */
static void place_unit(Ctx& c, int ui, float nx, float ny) {
    Unit& u = c.e->u[ui];
    const DuelConfig& cfg = c.s->cfg;
    if (cfg.arena_shape == ARENA_SQUARE) {
        float R = cfg.arena_radius;
        nx = nx < -R ? -R : (nx > R ? R : nx);
        ny = ny < -R ? -R : (ny > R ? R : ny);
    } else {
        float r = sqrtf(nx * nx + ny * ny);
        if (r > cfg.arena_radius) { nx *= cfg.arena_radius / r; ny *= cfg.arena_radius / r; }
    }
    if (c.e->n_pillars) pillar_push(c.e, nx, ny);
    u.x = nx;
    u.y = ny;
}

static bool los(const Ctx& c, int a, int b) {
    const Env* e = c.e;
    return !e->n_pillars || in_los(e, e->u[a].x, e->u[a].y, e->u[b].x, e->u[b].y);
}

static void leap_forward(Ctx& c, int ui, float distance) {
    Unit& u = c.e->u[ui];
    float x0 = u.x, y0 = u.y;
    float dx = cosf(u.facing), dy = sinf(u.facing);
    /* Blink stops at the first pillar in its path (the destination is the last point before a collision),
     * it does not jump through the stone */
    for (int k = 0; k < c.e->n_pillars; ++k) {
        float fx = x0 - c.e->pillar_x[k], fy = y0 - c.e->pillar_y[k];
        float R = c.e->pillar_r[k] + PILLAR_BODY;
        float b = fx * dx + fy * dy, cc = fx * fx + fy * fy - R * R;
        if (cc <= 0.0f) continue;   /* already touching it (pillar_push keeps units outside) */
        float disc = b * b - cc;
        if (disc < 0.0f) continue;
        float t = -b - sqrtf(disc);
        if (t >= 0.0f && t < distance) distance = t;
    }
    place_unit(c, ui, x0 + dx * distance, y0 + dy * distance);
    float moved = sqrtf((u.x - x0) * (u.x - x0) + (u.y - y0) * (u.y - y0));
    log_event(c.e, EV_LEAP, (int8_t)ui, (int8_t)ui, -1, -1, (int32_t)(moved * 100.0f), 0, 0, 0);
}

static bool aoe_reaches(const Ctx& c, const Unit& u, const Unit& t, const DuelEffectDef& ef, uint32_t flags2 = 0) {
    if (!is_area_target(ef.target)) return true;
    if ((flags2 & SF2_CONE) && !has_in_arc(u, t, 1.8151424f)) return false;   /* 104 deg (S:9516-9535) */
    float rad = ef.radius;
    if (K(c, u).speed * u.speed_mult > G(c).leeway_min_speed) rad += G(c).aoe_leeway;
    if (c.e->n_pillars && !in_los(c.e, u.x, u.y, t.x, t.y)) return false;   /* CheckEffectTarget: LoS */
    return unit_dist(u, t) <= rad;   /* SRC_AREA_ENEMY: no target reach in PvP */
}

/* Launch phase (Spell::HandleLaunchPhase): hit roll, crit roll and damage of every damage effect. */
static SpellHit spell_launch(Ctx& c, int ui, int ti, int spell, bool frozen, float extra_crit, float extra_dmg, int cp,
                             bool aoe_only = false) {
    SpellHit h;
    h.outcome = -1;
    h.crit = 0;
    h.reached = 0;
    h.combo = cp;
    h.heal_crit = 0;
    h.triggered = 0;
    h.backlash = 0.0f;
    bool backlash_set = false;
    for (int k = 0; k < DUEL_MAX_EFFECTS; ++k) h.dmg[k] = 0.0f;
    const Unit& u = c.e->u[ui];
    const Unit& t = c.e->u[ti];
    const DuelSpellDef& sd = SP(c, spell);
    bool crit_rolled = false;
    const bool foe = is_enemy(c.e, ui, ti);   /* enemy effects never land on a friend (an area spell cast with a */
    if (!aoe_only) {                          /* friend selected hits the enemies through area_targets) */
        /* direct heals (ABI 10): the crit roll and the healer's side at launch (Spell::EffectHeal runs in the launch
         * phase; the crit was rolled with the other target data), one roll for the spell */
        bool hrolled = false;
        for (int k = 0; k < sd.n_effects; ++k) {
            const DuelEffectDef& ef = sd.effects[k];
            if (ef.type != EFF_HEAL || !effect_side_ok(c, ui, ti, ef)) continue;
            int wi = ef.target == TGT_SELF ? ui : ti;
            if ((ef.target == TGT_FRIEND && foe) || !unit_alive(c.e->u[wi])) continue;
            if (!hrolled) {
                h.heal_crit = roll_crit(c, heal_crit_chance(c, ui, wi, spell, extra_crit)) ? 1 : 0;
                hrolled = true;
            }
            h.dmg[k] = heal_done_amount(c, ui, wi, spell, ef);
        }
    }
    for (int k = 0; k < sd.n_effects; ++k) {
        const DuelEffectDef& ef = sd.effects[k];
        if (!foe || (ef.target != TGT_ENEMY && !is_area_target(ef.target))) continue;
        if (aoe_only && !is_area_target(ef.target)) continue;
        if (!aoe_only && ef.target == TGT_ENEMY_AOE_OTHER) continue;   /* ABI 11: never the explicit target */
        if (is_area_target(ef.target) && c.e->aoe_sel_on && ti >= 0 && ti < 32 && !((c.e->aoe_sel >> ti) & 1u))
            continue;                                                  /* ABI 11: not drawn under the target cap */
        if (!unit_alive(t) || !aoe_reaches(c, u, t, ef, sd.flags2)) continue;
        h.reached |= 1u << k;
        if (h.outcome < 0) {
            if (((t.immune_spells >> sd.school) & 1u) && !(sd.flags & SF_IGNORE_IMMUNE)) h.outcome = OUT_IMMUNE;
            else if (sd.defense == DEF_MAGIC) h.outcome = roll_spell_hit(c, ui, ti, spell);
            else if (sd.defense == DEF_MELEE) h.outcome = roll_yellow(c, ui, ti, (sd.flags & SF_NO_AVOID) != 0, spell);
            else h.outcome = OUT_HIT;
        }
        if (h.outcome != OUT_HIT) break;
        if (ef.type == EFF_SCHOOL_DAMAGE || ef.type == EFF_WEAPON_DAMAGE) {
            if (!crit_rolled) {
                h.crit = roll_crit(c, crit_chance(c, ui, ti, spell, frozen) + extra_crit) ? 1 : 0;
                crit_rolled = true;
            }
            float pre = 0.0f;
            h.dmg[k] = compute_effect_damage(c, ui, ti, spell, ef, frozen, h.crit != 0, cp, extra_dmg, &pre);
            if (RF(c, RF_SPELL_RESIST))   /* ABI 17: partial resist of the direct hit (after crit) */
                h.dmg[k] = partial_resist(c, ti, sd.school, (sd.flags2 & SF2_BINARY) != 0, false, h.dmg[k]);
            if (!backlash_set) { h.backlash = pre; backlash_set = true; }
        }
    }
    return h;
}

/* ---- dispels (ABI 11; AzerothCore Spell::EffectDispel, EffectStealBeneficialBuff, EffectDispelMechanic and the Cloak
 * of Shadows case of EffectTriggerSpell; docs/research/priest.md §9, healer_counters.md §1.2) ------------------------ */

/* Aura::CalcDispelChance (SpellAuras.cpp:1221-1240): 100 - the SPELLMOD_RESIST_DISPEL_CHANCE of the aura's caster on it
 * (dispel_resist of the def while the caster is of owner_class: Silent Resolve 3/3 on the priest's buffs and DoTs, Arcane
 * Subtlety 2/2 on the frost mage's buffs, by their class masks) - the target's MOD_DISPEL_RESIST on an offensive dispel
 * (Pain Suppression 65), clamped to [0, 100]. A friendly dispel ignores the target's resistance. */
int dispel_chance(const Ctx& c, int ti, int idx, bool offensive) {
    const Unit& t = c.e->u[ti];
    const AuraInst& a = t.auras[idx];
    const DuelAuraDef& ad = AD(c, a.def);
    int resist = 0;
    if (ad.owner_class >= 0 && a.caster >= 0 && a.caster < c.e->n_units && c.e->u[a.caster].cls == ad.owner_class)
        resist += ad.dispel_resist;
    if (offensive) resist += (int)t.dispel_resist;
    if (resist < 0) resist = 0;
    if (resist > 100) resist = 100;
    return 100 - resist;
}

static bool dispel_roll(Ctx& c, int chance) {
    uint32_t d = c.e->debug;
    if (d & DBG_DISPEL_PASS) return true;
    if (d & DBG_DISPEL_FAIL) return false;
    return roll_pct(c.e, (float)chance);
}

/* Trinity::Containers::RandomResize: keep `cap` of the n entries, picked at random */
static void random_resize(Ctx& c, int* v, int& n, int cap) {
    if (cap <= 0 || n <= cap) return;
    for (int i = 0; i < cap; ++i) {
        int j = rng_int(c.e, i, n - 1);
        int x = v[i]; v[i] = v[j]; v[j] = x;
    }
    n = cap;
}

/* MaxAffectedTargets (ABI 11): an area spell with a cap draws its targets among the enemies in reach at random
 * (Spell::SelectImplicitAreaTargets -> RandomResize). A targeted spell's explicit target stays out of the draw (its own
 * effects take it; Intimidating Shout's area fear skips it by script); a spell without a target (Psychic Scream) draws
 * among every enemy in reach. The pick holds while the spell resolves (Env::aoe_sel). */
static void aoe_select(Ctx& c, int ui, int ti, int spell) {
    Env* e = c.e;
    const DuelSpellDef& sd = SP(c, spell);
    e->aoe_sel_on = 0;
    if (sd.max_targets <= 0) return;
    bool area = false;
    for (int k = 0; k < sd.n_effects; ++k) if (is_area_target(sd.effects[k].target)) area = true;
    if (!area) return;
    const bool notarget = (sd.flags & SF_NO_TARGET) != 0;
    const Unit& u = e->u[ui];
    int cand[DUEL_MAX_UNITS], n = 0;
    uint32_t sel = 0;
    for (int j = 0; j < e->n_units; ++j) {
        if (j == ui || !is_enemy(e, ui, j) || !unit_alive(e->u[j])) continue;
        if (j == ti && !notarget) { sel |= 1u << j; continue; }
        bool reach = false;
        for (int k = 0; k < sd.n_effects && !reach; ++k) {
            const DuelEffectDef& ef = sd.effects[k];
            if (ef.target == TGT_ENEMY_AOE || (ef.target == TGT_ENEMY_AOE_OTHER && j != ti))
                reach = aoe_reaches(c, u, e->u[j], ef, sd.flags2);
        }
        if (reach) cand[n++] = j;
    }
    random_resize(c, cand, n, sd.max_targets);
    for (int q = 0; q < n; ++q) sel |= 1u << cand[q];
    e->aoe_sel = sel;
    e->aoe_sel_on = 1;
}

/* The candidates (Unit::GetDispellableAuraList, Unit.cpp:5648-5708; the steal's own loop, SpellEffects.cpp:5903-5925):
 * visible, not passive, of a dispel type in `mask`; a Magic aura only of the right polarity (a friend's harmful, a foe's
 * beneficial ones); a steal takes beneficial ones without ATTR4_CANNOT_BE_STOLEN. Each aura is listed once, whatever its
 * stacks ("5 stacks of Winter's Chill and a Polymorph: 50 % Polymorph"); its stacks are the charges a dispel can take. */
static int dispel_list(const Ctx& c, int ui, int ti, uint32_t mask, bool steal, int* idx, int* chg) {
    const Unit& t = c.e->u[ti];
    const bool friendly = !is_enemy(c.e, ui, ti);
    int n = 0;
    for (int i = 0; i < t.n_auras; ++i) {
        const AuraInst& a = t.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        if (ad.flags & AF_HIDDEN) continue;
        if (ad.dispel <= 0 || ad.dispel >= 32 || !((mask >> ad.dispel) & 1u)) continue;
        const bool harmful = (ad.flags & AF_DEBUFF) != 0;
        if (steal) {
            if (harmful || (ad.flags & AF_NO_STEAL)) continue;
        } else if (ad.dispel == DISPEL_MAGIC && harmful != friendly) {
            continue;
        }
        idx[n] = i;
        chg[n] = a.stacks > 0 ? a.stacks : 1;
        ++n;
    }
    return n;
}

/* Unit::RemoveAurasDueToSpellBySteal (Unit.cpp:5033-5117): the thief gets the aura cast by itself, with the victim's
 * current amounts (the absorb left, the snapshotted HoT tick), min(time left, 2 min), its charges and one stack, the
 * periodic timer restarted (ResetPeriodic(true): the first tick one period later). A copy the thief already has (any
 * caster) that lasts at least as long, or is permanent, stays and nothing is added; a shorter one is replaced. */
static void steal_copy(Ctx& c, int ui, int ti, int idx) {
    Env* e = c.e;
    Unit& u = e->u[ui];
    const AuraInst src = e->u[ti].auras[idx];
    const DuelAuraDef& ad = AD(c, src.def);
    const int32_t dur = (src.remaining_ms < 0 || src.remaining_ms > 120000) ? 120000 : src.remaining_ms;
    int ex = aura_find(u, src.def, -1);
    if (ex >= 0) {
        if (u.auras[ex].remaining_ms < 0 || u.auras[ex].remaining_ms >= dur) return;
        aura_remove_at(c, ui, ex, false);
    }
    int slot = -1;
    if (u.n_auras >= DUEL_MAX_UNIT_AURAS) {
        for (int i = 0; i < u.n_auras; ++i)
            if (u.auras[i].def < 0) { slot = i; break; }
        if (slot < 0) return;
    } else {
        slot = u.n_auras++;
    }
    AuraInst& a = u.auras[slot];
    memset(&a, 0, sizeof(a));
    a.def = src.def;
    a.caster = (int8_t)ui;
    a.stacks = 1;
    a.spell = src.spell;
    a.duration_ms = dur;
    a.remaining_ms = dur;
    a.charges = src.charges;
    a.period_ms = ad.period_ms;
    a.tick_timer_ms = ad.period_ms;
    a.ticks_left = (int16_t)(ad.period_ms > 0 ? dur / ad.period_ms : 0);
    a.ch_target = -1;
    a.break_left = ad.break_threshold;
    for (int k = 0; k < DUEL_MAX_EFFECTS; ++k) a.amount[k] = src.amount[k];
    if (!(ad.flags & AF_HIDDEN))
        log_event(e, EV_AURA_APPLY, (int8_t)ui, (int8_t)ui, src.spell, src.def, dur, 0, 0, 1);
    unit_recompute(c, ui);
}

static bool aura_absorbs(const DuelAuraDef& ad) {
    for (int k = 0; k < ad.n_effects; ++k)
        if (ad.effects[k].type == AE_ABSORB) return true;
    return false;
}

/* Spell::EffectDispel (SpellEffects.cpp:2704-2816) and EffectStealBeneficialBuff (5885-5992): `count` attempts, each a
 * uniform random pick from the candidates; an aura with a 0 % chance leaves the list without using an attempt; a failed
 * roll uses the attempt (SMSG_DISPEL_FAILED); a success takes one charge (stack), and the aura leaves the list when none
 * is left. The removals follow the loop with AURA_REMOVE_BY_ENEMY_SPELL: a dispelled or stolen Power Word: Shield pays
 * Rapture (shield_broken). Returns the charges removed. */
static int dispel_run(Ctx& c, int ui, int ti, int spell, uint32_t mask, int count, bool steal) {
    Env* e = c.e;
    if (ti < 0 || ti >= e->n_units || !unit_alive(e->u[ti])) return 0;
    if (steal && ti == ui) return 0;   /* "can't steal from self" */
    int idx[DUEL_MAX_UNIT_AURAS], chg[DUEL_MAX_UNIT_AURAS];
    int n = dispel_list(c, ui, ti, mask, steal, idx, chg);
    if (n == 0) return 0;
    const bool offensive = is_enemy(e, ui, ti);
    int won[DUEL_MAX_UNIT_AURAS], wn[DUEL_MAX_UNIT_AURAS], nw = 0;
    for (int cnt = 0; cnt < count && n > 0;) {
        int p = rng_int(e, 0, n - 1);
        int chance = dispel_chance(c, ti, idx[p], offensive);
        bool drop = false;
        if (chance <= 0) {
            drop = true;   /* "Dispel effects will no longer attempt to remove effects that have 100% dispel resistance" */
        } else {
            if (dispel_roll(c, chance)) {
                int w = -1;
                for (int q = 0; q < nw; ++q) if (won[q] == idx[p]) w = q;
                if (w < 0) { w = nw++; won[w] = idx[p]; wn[w] = 0; }
                wn[w]++;
                drop = --chg[p] <= 0;
            } else {
                log_event(e, EV_DISPEL_FAIL, (int8_t)ui, (int8_t)ti, (int16_t)spell, e->u[ti].auras[idx[p]].def, chance,
                          OUT_RESIST, 0, steal ? 1 : 0);
            }
            ++cnt;
        }
        if (drop) {   /* std::list::erase keeps the order */
            for (int q = p; q + 1 < n; ++q) { idx[q] = idx[q + 1]; chg[q] = chg[q + 1]; }
            --n;
        }
    }
    int removed = 0;
    Unit& t = e->u[ti];
    for (int q = 0; q < nw; ++q) {
        AuraInst& a = t.auras[won[q]];
        if (a.def < 0) continue;
        const int def = a.def, caster = a.caster, sp = a.spell;
        const DuelAuraDef& ad = AD(c, def);
        int take = wn[q];
        if (steal) {
            steal_copy(c, ui, ti, won[q]);
            log_event(e, EV_STEAL, (int8_t)ui, (int8_t)ti, (int16_t)spell, (int16_t)def,
                      a.remaining_ms < 0 || a.remaining_ms > 120000 ? 120000 : a.remaining_ms, OUT_HIT, 0, 0);
        } else {
            log_event(e, EV_DISPEL, (int8_t)ui, (int8_t)ti, (int16_t)spell, (int16_t)def, take, OUT_HIT, 0, 0);
        }
        removed += take;
        if (a.stacks > take) {
            a.stacks = (int8_t)(a.stacks - take);
            unit_recompute(c, ti);
        } else {
            aura_remove_at(c, ti, won[q], false);
            if (aura_absorbs(ad)) shield_broken(c, ti, def, caster, sp);   /* AURA_REMOVE_BY_ENEMY_SPELL: Rapture */
        }
    }
    return removed;
}

/* Cloak of Shadows (31224 triggers 35729: the case in Spell::EffectTriggerSpell, SpellEffects.cpp:881-918). The rogue's
 * applied auras are walked in spell id order (Unit::AuraApplicationMap is keyed by spell id). The first one whose
 * mechanics include BLEED ends the walk ("Pounce Bleed shouldn't be removed by Cloak of Shadows" -- the code returns, so
 * auras with a higher spell id stay too). Every other harmful, non-passive aura whose spell is of DmgClass MAGIC, or of
 * a Magic / Curse / Disease / Poison dispel type, is removed. (Its third clause, generic DmgClass NONE auras made only of
 * periodic damage, trigger or dummy effects, matches no aura of the kits.) So the DBC damage class decides, not the
 * dispel type alone: Piercing Howl, Demoralizing Shout, the Charge and Intercept stuns and the Fireball DoT (MAGIC,
 * dispel None) go; Hamstring and Mortal Strike (MELEE), the cower (NONE) and Blind (RANGED) stay. */
static void cloak_remove(Ctx& c, int ui, int spell) {
    Unit& t = c.e->u[ui];
    int ord[DUEL_MAX_UNIT_AURAS], n = 0;
    for (int i = 0; i < t.n_auras; ++i) {   /* stable insertion sort by spell id */
        if (t.auras[i].def < 0) continue;
        int id = AD(c, t.auras[i].def).wow_id, j = n++;
        while (j > 0 && AD(c, t.auras[ord[j - 1]].def).wow_id > id) { ord[j] = ord[j - 1]; --j; }
        ord[j] = i;
    }
    for (int q = 0; q < n; ++q) {
        int i = ord[q];
        if (t.auras[i].def < 0) continue;
        const DuelAuraDef& ad = AD(c, t.auras[i].def);
        if (ad.mechanic & MECH_BLEED) return;
        if (!(ad.flags & AF_DEBUFF) || (ad.flags & AF_HIDDEN)) continue;
        bool typed = ad.dispel == DISPEL_MAGIC || ad.dispel == DISPEL_CURSE || ad.dispel == DISPEL_DISEASE ||
                     ad.dispel == DISPEL_POISON;
        if (ad.dmg_class != DC_MAGIC && !typed) continue;
        int def = t.auras[i].def;
        log_event(c.e, EV_DISPEL, (int8_t)ui, (int8_t)ui, (int16_t)spell, (int16_t)def, 1, OUT_HIT, 0, 2);
        aura_remove_at(c, ui, i, false);
    }
}

/* Mass Dispel (32375, its enemy part 32592 and that one's 39897; priest.md §8.6, §10.1). The ground target is stood in
 * for by the explicit target's position (the caster's own slot centres it on him), radius ef.radius (15 yd), each side
 * capped at max_targets (10), line of sight from the centre.
 *  - friends, the caster included (32375 E0, a friendly dispel): base_min Magic auras each;
 *  - foes it may attack (not in a duel's countdown or the preparation): one not immune to the school rolls spell hit and
 *    loses base_min beneficial Magic auras (32592, an offensive dispel; an Ice-Blocked mage is immune to it);
 *  - then every foe, immunities ignored (39897, ATTR0_NO_IMMUNITIES) rolls spell hit and loses its IMMUNE_SHIELD auras,
 *    each with the dispel roll (EffectDispelMechanic, SpellEffects.cpp:5416-5456: 70 % against the frost mage's Arcane
 *    Subtlety, 5 % under Pain Suppression).
 * The spell is DONT_BREAK_STEALTH, and an area spell ignores stealth when it picks targets. */
static void mass_dispel(Ctx& c, int ui, int ti, int spell, const DuelEffectDef& ef) {
    Env* e = c.e;
    const DuelSpellDef& sd = SP(c, spell);
    const Unit& ctr = e->u[(ti >= 0 && ti < e->n_units) ? ti : ui];
    const float cx = ctr.x, cy = ctr.y, rad = ef.radius;
    const bool may_attack = (int64_t)e->tick * c.s->cfg.tick_ms >= c.s->cfg.countdown_ms;
    int fr[DUEL_MAX_UNITS], nf = 0, fo[DUEL_MAX_UNITS], no = 0;
    for (int j = 0; j < e->n_units; ++j) {
        const Unit& o = e->u[j];
        if (!unit_alive(o)) continue;
        float dx = o.x - cx, dy = o.y - cy;
        if (dx * dx + dy * dy > rad * rad) continue;
        if (e->n_pillars && !in_los(e, cx, cy, o.x, o.y)) continue;
        if (!is_enemy(e, ui, j)) fr[nf++] = j;
        else if (may_attack) fo[no++] = j;
    }
    random_resize(c, fr, nf, sd.max_targets);
    random_resize(c, fo, no, sd.max_targets);
    const uint32_t mask = ef.misc ? (uint32_t)ef.misc : (1u << DISPEL_MAGIC);
    const int cnt = ef.base_min > 0 ? ef.base_min : 1;
    Unit& u = e->u[ui];
    for (int q = 0; q < nf; ++q) {
        int j = fr[q];
        dispel_run(c, ui, j, spell, mask, cnt, false);
        if (j != ui && in_combat(c, e->u[j])) u.combat_ms = 0;   /* assisting a friend in combat */
    }
    for (int q = 0; q < no; ++q) {
        int j = fo[q];
        Unit& o = e->u[j];
        enter_combat(c, ui, j);
        if (!((o.immune_spells >> sd.school) & 1u) && roll_spell_hit(c, ui, j, spell) == OUT_HIT)
            dispel_run(c, ui, j, spell, mask, cnt, false);
        if (!unit_alive(o) || roll_spell_hit(c, ui, j, spell) != OUT_HIT) continue;
        for (int i = 0; i < o.n_auras; ++i) {
            if (o.auras[i].def < 0 || !(AD(c, o.auras[i].def).mechanic & MECH_SHIELD)) continue;
            int def = o.auras[i].def, ch = dispel_chance(c, j, i, true);
            if (!dispel_roll(c, ch)) {
                log_event(e, EV_DISPEL_FAIL, (int8_t)ui, (int8_t)j, (int16_t)spell, (int16_t)def, ch, OUT_RESIST, 0, 3);
                continue;
            }
            log_event(e, EV_DISPEL, (int8_t)ui, (int8_t)j, (int16_t)spell, (int16_t)def, 1, OUT_HIT, 0, 3);
            aura_remove_at(c, j, i, false);
        }
    }
}

static int effect_duration(const DuelEffectDef& ef, int cp) {
    if (ef.dur_base_ms <= 0 && ef.dur_per_cp_ms <= 0) return 0;
    return ef.dur_base_ms + ef.dur_per_cp_ms * (cp > 0 ? cp : 0);
}

/* Impact phase: applies a launched spell's results and its other effects. */
static void spell_effects(Ctx& c, int ui, int ti, int spell, const SpellHit& h, bool aoe_only) {
    Env* e = c.e;
    Unit& u = e->u[ui];
    Unit& t = e->u[ti];
    const DuelSpellDef& sd = SP(c, spell);
    int outcome = -1;
    bool crit = h.crit != 0;
    int total = 0;
    int hand_ev = (sd.flags2 & SF2_NO_WEAPON_PROCS) ? 0 : (sd.flags & SF_OFFHAND) ? PE_OFFHAND : PE_MAINHAND;
    const bool foe = is_enemy(e, ui, ti);
    /* ABI 10: a triggered spell without ATTR3_NOT_A_PROC procs only TRIGGERED_CAN_PROC rows (Aura::GetProcEffectMask) */
    const uint32_t trig = (h.triggered && !(sd.flags2 & SF2_NOT_A_PROC)) ? (uint32_t)PE_TRIGGERED : 0u;
    bool helped = false;   /* a helpful effect landed on a friend (or the caster) */
    for (int k = 0; k < sd.n_effects; ++k) {
        const DuelEffectDef& ef = sd.effects[k];
        bool on_enemy = ef.target == TGT_ENEMY || is_area_target(ef.target);
        if (aoe_only && !is_area_target(ef.target)) continue;   /* a second area target: area effects only */
        if (ef.target == TGT_FRIEND && (foe || !unit_alive(t))) continue;   /* a friend's effect: never on a foe */
        if (!effect_side_ok(c, ui, ti, ef)) continue;            /* ABI 10: an effect for one side of the target */
        if (ef.target == TGT_FRIEND) helped = true;
        if (on_enemy) {
            if (!foe || !unit_alive(t)) continue;                /* and a foe's never on a friend */
            if (!(h.reached & (1u << k))) continue;      /* out of this effect's reach at launch */
            if (outcome < 0) {
                outcome = h.outcome;
                if (!(sd.flags2 & SF2_NO_COMBAT)) enter_combat(c, ui, ti);   /* impact: AtTargetAttacked */
                if (outcome != OUT_HIT) {
                    log_event(e, EV_DAMAGE, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, 0, (int16_t)outcome, 0, sd.school);
                    /* Spell::TakePower: a missed/dodged/parried rage ability only charges irand(0, cost/4) */
                    /* Spell::TakePower (Spell.cpp:5497-5542): rage and energy spells that miss, are avoided,
                     * resisted or hit an immune target charge irand(0, cost / 4) only */
                    if (aoe_only) {
                    } else if (sd.power_type == POWER_RAGE && sd.cost > 0) {   /* in 0.1-rage units */
                        int32_t charged = rng_int(e, 0, sd.cost * 10 / 4);
                        gain_power(u, (float)sd.cost - (float)charged / 10.0f);
                    } else if (sd.power_type == POWER_ENERGY && sd.cost > 0) {
                        int32_t charged = rng_int(e, 0, sd.cost / 4);
                        gain_power(u, (float)(sd.cost - charged));
                    }
                    if (outcome == OUT_DODGE) fire_procs(c, ui, PE_DODGED | PE_YELLOW, spell, -1, ti, 0);
                    if (outcome == OUT_PARRY) fire_procs(c, ti, PE_PARRIED, spell, -1, ui, 0);
                }
            }
            if (outcome != OUT_HIT) continue;
        }
        switch (ef.type) {
        case EFF_SCHOOL_DAMAGE:
        case EFF_WEAPON_DAMAGE:
            total += deal_damage(c, ui, ti, h.dmg[k], sd.school, spell, -1, crit ? OUT_CRIT : OUT_HIT,
                                 (sd.flags & SF_OFFHAND) ? 8 : 0);
            break;
        case EFF_APPLY_AURA: {
            int ai = aura_apply_d(c, ui, ef.target == TGT_SELF ? ui : ti, ef.aura, spell, 0.0f, false,
                                  effect_duration(ef, h.combo), h.combo);
            /* ABI 11: a pet summoned at an enemy (the Shadowfiend's self aura of a targeted spell) attacks that enemy */
            if (ai >= 0 && ef.target == TGT_SELF && foe && !(sd.flags & SF_NO_TARGET) && ef.aura >= 0 &&
                !(AD(c, ef.aura).flags & AF_CHANNEL))
                for (int q = 0; q < AD(c, ef.aura).n_effects; ++q)
                    if (AD(c, ef.aura).effects[q].type == AE_PERIODIC_TRIGGER) u.auras[ai].ch_target = (int8_t)ti;
        } break;
        case EFF_CHARGE: {
            /* Path fixed at cast: ends CR_target short of where the target stands now. */
            u.charge_target = ti;
            float d = unit_dist(u, t);
            float stop = G(c).combat_reach;
            float kk = d > stop ? (d - stop) / d : 0.0f;
            u.charge_tx = u.x + (t.x - u.x) * kk;
            u.charge_ty = u.y + (t.y - u.y) * kk;
            /* SpellEffects.cpp:5172 + MoveSplineInit.cpp:106: SPEED_CHARGE, capped like the client */
            float cap = fmaxf(G(c).charge_cap_min, G(c).charge_cap_run_mult * K(c, u).speed * u.speed_mult);
            u.charge_speed = fminf(G(c).charge_speed, cap);
            u.charging = spell + 1;
            u.state |= US_CHARGING;
        } break;
        case EFF_LEAP:
            leap_forward(c, ui, ef.value);
            break;
        case EFF_ENERGIZE: {
            /* ENERGIZE_PCT (ABI 10: value > 0): CalculatePct(max power, value), Arcane Torrent 28730 6 % of max mana */
            float amt = ef.value > 0.0f ? floorf(u.max_power * ef.value / 100.0f) : roll_points(c, ef.base_min, ef.base_max);
            gain_power(u, amt);
            log_event(e, EV_ENERGIZE, (int8_t)ui, (int8_t)ui, (int16_t)spell, -1, (int32_t)amt, 0, 0, ef.misc);
        } break;
        case EFF_LOSE_HEALTH: {   /* health cost (Bloodrage): no combat, no procs, never lethal */
            float amt = roll_points(c, ef.base_min, ef.base_max);
            u.hp = u.hp > amt + 1.0f ? u.hp - amt : 1.0f;
        } break;
        case EFF_REMOVE_MECHANIC:
            remove_mechanic(c, ef.target == TGT_SELF ? ui : ti, ef.misc);
            break;
        case EFF_INTERRUPT:
            /* Spell::EffectInterruptCast: an interruptible cast or channel ends and its school is locked */
            /* (SpellEffects.cpp:3921-3952): only PreventionType SILENCE casts; Slam and Shattering
             * Throw can't be kicked. ProhibitSpellSchool locks the spell's whole school mask. */
            if (t.cast_spell >= 0 && (SP(c, t.cast_spell).flags2 & SF2_PREV_SILENCE)) {
                int isp = t.cast_spell;
                int school = SP(c, isp).school;
                uint32_t smask = spell_schools(SP(c, isp));
                int32_t lock = ef.base_min;
                cast_cancel(c, ti, FAIL_INTERRUPTED);
                u.ep_interrupts++;
                for (int sc = 0; sc < DUEL_N_SCHOOLS; ++sc)
                    if (((smask >> sc) & 1u) && lock > t.lock_ms[sc]) t.lock_ms[sc] = lock;
                log_event(e, EV_INTERRUPT, (int8_t)ui, (int8_t)ti, (int16_t)isp, -1, lock, 0, 0, school);
                fire_procs(c, ui, PE_INTERRUPT, spell, -1, ti, lock);
            }
            break;
        case EFF_DISPEL:   /* ABI 11: a friend's (or one's own) harmful auras, a foe's beneficial ones (a purge) */
            dispel_run(c, ui, ef.target == TGT_SELF ? ui : ti, spell, (uint32_t)ef.misc, ef.base_min > 0 ? ef.base_min : 1, false);
            break;
        case EFF_STEAL:    /* ABI 11: Spellsteal (STEAL_BENEFICIAL_BUFF, 1 aura) */
            if (foe) dispel_run(c, ui, ti, spell, ef.misc ? (uint32_t)ef.misc : (1u << DISPEL_MAGIC),
                                ef.base_min > 0 ? ef.base_min : 1, true);
            break;
        case EFF_CLOAK:    /* ABI 11: Cloak of Shadows' removal (35729) */
            cloak_remove(c, ef.target == TGT_SELF ? ui : ti, spell);
            break;
        case EFF_MASS_DISPEL:
            mass_dispel(c, ui, ti, spell, ef);
            break;
        case EFF_POWER_BURN: {   /* ABI 18: Mana Burn (Spell::EffectPowerBurn, SpellEffects.cpp:1807-1832) */
            if (!unit_alive(t) || K(c, t).power_type != ef.misc) break;
            const float want = roll_points(c, ef.base_min, ef.base_max);
            const float burned = floorf(fminf(t.power > 0.0f ? t.power : 0.0f, want));   /* int32(GetPower) */
            if (burned <= 0.0f) break;
            t.power -= burned;
            log_event(e, EV_ENERGIZE, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, -(int32_t)burned, 0, 0, ef.misc);
            /* int32(burned x multiplier), then the done and taken % modifiers (CalculateSpellEffectDamage): the
             * school damage path with a fixed base, no spell power (no bonus coefficient) and no crit */
            DuelEffectDef dd = ef;
            dd.type = EFF_SCHOOL_DAMAGE;
            dd.base_min = dd.base_max = (int32_t)(burned * ef.value);
            dd.coef = 0.0f;
            float dmg = compute_effect_damage(c, ui, ti, spell, dd, false, false, h.combo, 0.0f);
            if (RF(c, RF_SPELL_RESIST))
                dmg = partial_resist(c, ti, sd.school, (sd.flags2 & SF2_BINARY) != 0, false, dmg);
            total += deal_damage(c, ui, ti, dmg, sd.school, spell, -1, OUT_HIT, 0);
        } break;
        case EFF_BACKLASH:   /* ABI 11: Shadow Word: Death (spell_pri_shadow_word_death, OnHit: 32409 with GetHitDamage) */
            if (h.backlash > 0.0f && ef.aura >= 0 && unit_alive(u))
                aura_apply(c, ui, ui, ef.aura, spell, floorf(h.backlash), false);
            break;
        case EFF_REMOVE_INVULN: {
            Unit& w = e->u[ef.target == TGT_SELF ? ui : ti];
            for (int i = 0; i < w.n_auras; ++i)
                if (w.auras[i].def >= 0 && (AD(c, w.auras[i].def).flags & AF_INVULN)) {
                    int def = w.auras[i].def;
                    aura_remove_at(c, ef.target == TGT_SELF ? ui : ti, i, false);
                    log_event(e, EV_DISPEL, (int8_t)ui, (int8_t)(ef.target == TGT_SELF ? ui : ti), (int16_t)spell,
                              (int16_t)def, 0, 0, 0, 0);
                }
        } break;
        case EFF_RESET_COOLDOWNS:
            for (int s = 0; s < c.r->n_spells; ++s)
                if ((SP(c, s).cd_groups & (uint32_t)ef.misc) && u.cd_ms[s] > 0) {
                    u.cd_ms[s] = 0;
                    log_event(e, EV_RESET_CD, (int8_t)ui, (int8_t)ui, (int16_t)s, -1, 0, 0, 0, 0);
                    observe_cooldown(c, ui, s);   /* a seen Cold Snap / Preparation clears the trackers */
                }
            break;
        case EFF_STANCE: {
            /* Stance change: other stance auras end, rage above the kept amount is lost */
            for (int i = 0; i < u.n_auras; ++i) {
                if (u.auras[i].def < 0) continue;
                const DuelAuraDef& ad = AD(c, u.auras[i].def);
                for (int kk = 0; kk < ad.n_effects; ++kk)
                    if (ad.effects[kk].type == AE_STANCE) { aura_remove_at(c, ui, i, false); break; }
            }
            if (K(c, u).power_type == POWER_RAGE && u.power > K(c, u).stance_rage_keep) u.power = K(c, u).stance_rage_keep;
            if (ef.aura >= 0) aura_apply(c, ui, ui, ef.aura, spell, 0.0f, false);
        } break;
        case EFF_ADD_COMBO: {   /* combo points sit on an enemy only */
            int on = ef.target == TGT_SELF ? u.target : ti;
            if (on >= 0 && is_enemy(e, ui, on)) add_combo(c, ui, ef.base_min, on);
        } break;
        case EFF_TELEPORT_BEHIND: {
            /* Shadowstep: to the target's back, facing it */
            float d = ef.value > 0.0f ? ef.value : G(c).combat_reach;
            float x0 = u.x, y0 = u.y;
            place_unit(c, ui, t.x - cosf(t.facing) * d, t.y - sinf(t.facing) * d);
            u.facing = bearing(u, t);
            float moved = sqrtf((u.x - x0) * (u.x - x0) + (u.y - y0) * (u.y - y0));
            log_event(e, EV_LEAP, (int8_t)ui, (int8_t)ui, (int16_t)spell, -1, (int32_t)(moved * 100.0f), 0, 0, 1);
        } break;
        case EFF_REMOVE_AURA: {
            int w = ef.target == TGT_SELF ? ui : ti;
            if (ef.aura < 0 && ef.misc == 1) {   /* every damage-over-time effect (Glyph of Polymorph) */
                Unit& wu = e->u[w];
                for (int i = 0; i < wu.n_auras; ++i) {
                    if (wu.auras[i].def < 0) continue;
                    /* ABI 11: "SW:D shall not be removed" (spell_mage_glyph_of_polymorph excepts 32409): the unit's own
                     * DoT, Shadow Word: Death's backlash, the only one in the kits, stays */
                    if (wu.auras[i].caster == w) continue;
                    const DuelAuraDef& od = AD(c, wu.auras[i].def);
                    for (int j = 0; j < od.n_effects; ++j)
                        if (od.effects[j].type == AE_PERIODIC_DAMAGE) { aura_remove_at(c, w, i, false); break; }
                }
            } else {
                int idx = aura_find(e->u[w], ef.aura, -1);
                if (idx >= 0) aura_remove_at(c, w, idx, false);
            }
        } break;
        case EFF_SANCTUARY: {
            /* Spell::EffectSanctuary (SE:4203-4261): leave combat, the attacker stops (queued strike lost),
             * casts at the rogue are interrupted and projectiles in flight at him are dropped */
            u.combat_ms = FAR_MS;
            u.state &= ~US_IN_COMBAT;
            for (int j = 0; j < e->n_units; ++j) {
                if (!is_enemy(e, ui, j)) continue;
                Unit& en = e->u[j];
                if (en.victim == ui) en.next_swing = -1;   /* its attackers stop (RemoveAllAttackers) */
                if (en.cast_spell >= 0 && en.cast_target == ui && !(SP(c, en.cast_spell).flags & SF_NO_TARGET))
                    cast_cancel(c, j, FAIL_NOT_VISIBLE);
            }
            int w = 0;
            for (int i = 0; i < e->n_proj; ++i)
                if (!(e->proj[i].dst == ui && is_enemy(e, e->proj[i].src, ui))) e->proj[w++] = e->proj[i];
            e->n_proj = w;
        } break;
        case EFF_HEAL_PCT: {
            /* Spell::EffectHealPct (SpellEffects.cpp:1669-1686): CountPctFromMaxHealth, truncated; the healer's done
             * modifiers (in an arena its arena dampening 74410), truncated; the target's taken modifiers (the
             * strongest healing-taken reduction, and the growing dampening on top), truncated. No kit spell uses it
             * yet (the fixtures and Phase 2 do), so no duel changes. */
            int wi = ef.target == TGT_SELF ? ui : ti;
            Unit& w = e->u[wi];
            float heal = floorf(w.max_hp * ef.value / 100.0f);
            float done = arena_heal_mult(c) * healer_heal_mult(c, e->u[ui]);
            if (done != 1.0f) heal = floorf(heal * done);
            float taken = (1.0f + w.heal_taken_pct / 100.0f) * damp_mult(c);
            if (taken != 1.0f) heal = floorf(heal * taken);
            heal_apply(c, ui, wi, heal);
            log_event(e, EV_HEAL, (int8_t)ui, (int8_t)wi, (int16_t)spell, -1, (int32_t)heal, 0, 0, 0);
        } break;
        case EFF_TRIGGER_SPELL:
            if (ef.target == TGT_SELF && outcome >= 0 && outcome != OUT_HIT && outcome != OUT_IMMUNE) break;
            if (ef.misc >= 0 && ef.misc < c.r->n_spells && ef.misc != spell) trigger_spell(c, ui, ef.misc, ti);
            break;
        case EFF_HEAL: {
            /* ABI 10, Spell::DoAllEffectOnTarget (Spell.cpp:2826-2880): the launch-time heal through the target's
             * taken side, then the crit (+ heal / 2), HealBySpell, and the heal procs with the whole heal (overheal
             * included: Divine Aegis takes 30 % of it) */
            int wi = ef.target == TGT_SELF ? ui : ti;
            Unit& w = e->u[wi];
            if (!unit_alive(w) || fight_over(c)) break;
            float heal = floorf(h.dmg[k] * heal_taken_total(c, w, ui));
            if (h.heal_crit) heal += (float)((int32_t)heal / 2);
            heal_apply(c, ui, wi, heal);
            log_event(e, EV_HEAL, (int8_t)ui, (int8_t)wi, (int16_t)spell, -1, (int32_t)heal, h.heal_crit ? OUT_CRIT : OUT_HIT,
                      0, 0);
            helped = true;
            fire_procs(c, ui, PE_HEAL | (h.heal_crit ? PE_HEAL_CRIT : 0u) | trig, spell, -1, wi, (int)heal);
        } break;
        default: break;
        }
    }
    if (helped && !foe && unit_alive(u)) {
        /* assisting (Spell::DoAllEffectOnTarget): a helpful spell on a friend in combat puts the caster in combat too */
        if (ti != ui && in_combat(c, t)) u.combat_ms = 0;
        fire_procs(c, ui, PE_HELPFUL | trig, spell, -1, ti, 0);   /* Borrowed Time, Renewed Hope (HIT phase) */
    }
    if (G(c).rule_flags && outcome >= 0 && sd.defense == DEF_MELEE && !(sd.flags2 & SF2_RANGED) && foe)
        spend_melee_done_charges(c, ui);   /* ABI 17: a melee ability, hit or not (Enrage) */
    if (outcome == OUT_HIT) {
        uint32_t ev = PE_DEAL_HIT | (crit ? PE_DEAL_CRIT : 0) |
                      (sd.defense == DEF_MELEE ? ((sd.flags2 & SF2_RANGED) ? 0u : (uint32_t)(PE_YELLOW | hand_ev)) : PE_SPELL);
        fire_procs(c, ui, ev, spell, -1, ti, total);
        if (crit && e->n_units > 2)   /* a party member's critical strike (Honor Among Thieves) */
            for (int j = 0; j < e->n_units; ++j)
                if (j != ui && !is_enemy(e, ui, j) && unit_alive(e->u[j]))
                    fire_procs(c, j, PE_PARTY_CRIT | PE_DEAL_CRIT, spell, -1, ti, total);
    }
}

/* A triggered spell (proc, periodic trigger, effect): no cost, cooldown, GCD or cast bar. */
static void area_targets(Ctx& c, int ui, int ti, int spell, bool frozen_any, float extra_crit, float extra_dmg);

static void trigger_spell(Ctx& c, int ui, int spell, int ti) {
    Env* e = c.e;
    if (!unit_alive(e->u[ui])) return;
    const DuelSpellDef& sd = SP(c, spell);
    if (ti < 0 || ti >= e->n_units) ti = e->u[ui].victim;
    /* duel countdown: the opponent is no valid attack target before DUEL_STATE_IN_PROGRESS (U:10604) */
    if (hostile_at(c, ui, ti, spell) && (int64_t)e->tick * c.s->cfg.tick_ms < c.s->cfg.countdown_ms) return;
    const Unit& t = e->u[ti];
    if (sd.flags2 & SF2_PET_AI) {
        /* a pet's own cast (Water Elemental, Mirror Image): only at an enemy it sees, in range, and not
         * under a crowd control that any damage would break (pet AI) */
        /* ABI 11: a melee pet (SF2_PET_MELEE, the Shadowfiend) stands at its target: no range or sight line from the owner */
        bool melee = (sd.flags2 & SF2_PET_MELEE) != 0;
        if (!is_enemy(e, ui, ti) || !unit_alive(t) || !can_see(c, ui, ti) ||
            (!melee && (!spell_in_range_to(c, ui, ti, spell, 0.0f) || !los(c, ui, ti)))) return;
        for (int i = 0; i < t.n_auras; ++i) {
            if (t.auras[i].def < 0) continue;
            const DuelAuraDef& ad = AD(c, t.auras[i].def);
            if ((ad.flags & AF_BREAK_ON_DAMAGE) && ad.break_threshold <= 0.0f) return;
        }
    }
    bool frozen = (t.state & US_FROZEN) != 0;
    const uint32_t keep_sel = e->aoe_sel;
    const int32_t keep_on = e->aoe_sel_on;
    aoe_select(c, ui, ti, spell);
    SpellHit h = spell_launch(c, ui, ti, spell, frozen, 0.0f, 0.0f, 0);
    h.triggered = 1;
    if (sd.speed > 0.0f && !(sd.flags & SF_NO_TARGET) && e->n_proj < DUEL_MAX_PROJ) {
        Proj& p = e->proj[e->n_proj++];
        p.spell = (int16_t)spell;
        p.src = (int8_t)ui;
        p.dst = (int8_t)ti;
        p.land_ms = (int32_t)(fmaxf(unit_dist(e->u[ui], t) - G(c).combat_reach, 5.0f) / sd.speed * 1000.0f);
        p.total_ms = p.land_ms;
        p.born_tick = (int32_t)e->tick;
        p.hit = h;
        e->aoe_sel = keep_sel;
        e->aoe_sel_on = keep_on;
        return;
    }
    spell_effects(c, ui, ti, spell, h);
    area_targets(c, ui, ti, spell, false, 0.0f, 0.0f);
    e->aoe_sel = keep_sel;
    e->aoe_sel_on = keep_on;
}

/* An area spell hits every other enemy in reach too, each with its own hit roll and damage
 * (Spell::m_UniqueTargetInfo). A duel has no other enemy. */
static void area_targets(Ctx& c, int ui, int ti, int spell, bool frozen_any, float extra_crit, float extra_dmg) {
    Env* e = c.e;
    if (e->n_units <= 2) return;
    const DuelSpellDef& sd = SP(c, spell);
    bool aoe = false;
    for (int k = 0; k < sd.n_effects; ++k) if (is_area_target(sd.effects[k].target)) aoe = true;
    if (!aoe) return;
    for (int j = 0; j < e->n_units; ++j) {
        if (j == ti || !is_enemy(e, ui, j) || !unit_alive(e->u[j])) continue;
        if (e->aoe_sel_on && !((e->aoe_sel >> j) & 1u)) continue;   /* ABI 11: not drawn under the target cap */
        bool frozen = frozen_any || (e->u[j].state & US_FROZEN) != 0;
        SpellHit h = spell_launch(c, ui, j, spell, frozen, extra_crit, extra_dmg, 0, true);
        if (h.reached) spell_effects(c, ui, j, spell, h, true);
    }
}

static int fof_index(const Ctx& c, const Unit& u) { return aura_find_effect(c, u, AE_FOF, -2); }

int instant_aura_index(const Ctx& c, int ui, int spell) {
    const Unit& u = c.e->u[ui];
    for (int i = 0; i < u.n_auras; ++i) {
        if (u.auras[i].def < 0) continue;
        const DuelAuraDef& ad = AD(c, u.auras[i].def);
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_INSTANT_SPELL && (ad.effects[k].misc < 0 || ad.effects[k].misc == spell)) return i;
    }
    return -1;
}

/* ---- "next spell" buffs (ABI 10: Inner Focus, Borrowed Time) ----------------------------------------------------
 * An AF_NEXT_SPELL aura applies to, and is spent by, the next cast of a spell in the list of its PROC effect's proc
 * def (spell_mask; empty = every spell). It is spent at the CAST phase (the end of a cast bar, the start of a
 * channel): Borrowed Time (spell_proc -59887: CAST phase, damage class MAGIC, not triggered) hastes the cast and the
 * GCD while it lasts and goes when a listed spell is cast (Penance is not listed: it is hasted, not spent); Inner
 * Focus makes the listed cast free and gives it +25 % crit (the Penance bolts, triggered later, do not get it). */
static bool next_spell_applies(const Ctx& c, const AuraInst& a, int spell) {
    if (a.def < 0) return false;
    const DuelAuraDef& ad = AD(c, a.def);
    if (!(ad.flags & AF_NEXT_SPELL)) return false;
    for (int k = 0; k < ad.n_effects; ++k)
        if (ad.effects[k].type == AE_PROC) {
            int p = ad.effects[k].misc;
            if (p < 0 || p >= c.r->n_procs) return false;
            const DuelProcDef& pd = c.r->procs[p];
            return mask_empty(pd.spell_mask, DUEL_SPELL_WORDS) || mask_has(pd.spell_mask, DUEL_SPELL_WORDS, spell);
        }
    return true;
}

/* The power a cast costs now (SpellInfo::CalcPowerCost): the static cost (talents baked in), then for a mana spell of a
 * magic school x (1 + MOD_POWER_COST_SCHOOL_PCT sum / 100) (Power Infusion -20 %), truncated; a next-spell -100 % cost
 * buff (Inner Focus) makes it free. Unchanged for every spell of the three older kits (no such auras). */
static int32_t spell_cost(const Ctx& c, const Unit& u, int spell) {
    const DuelSpellDef& sd = SP(c, spell);
    if (sd.cost <= 0) return 0;
    if (u.n_next_spell == 0 && u.cost_pct == 0.0f) return sd.cost;   /* the common case (every older kit) */
    float pct = 0.0f;
    for (int i = 0; i < u.n_auras; ++i) {
        if (!next_spell_applies(c, u.auras[i], spell)) continue;
        const DuelAuraDef& ad = AD(c, u.auras[i].def);
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_MOD_POWER_COST_PCT) pct += ad.effects[k].value;
    }
    if (pct <= -100.0f) return 0;
    float cost = (float)sd.cost;
    if (pct != 0.0f) cost = floorf(cost * (1.0f + pct / 100.0f));
    if (u.cost_pct != 0.0f && sd.power_type == POWER_MANA && sd.school != SCHOOL_PHYSICAL)
        cost = floorf(cost * (1.0f + u.cost_pct / 100.0f));
    return cost > 0.0f ? (int32_t)cost : 0;
}

/* spends the next-spell buffs this cast uses and returns their crit bonus */
static float spend_next_spell(Ctx& c, int ui, int spell) {
    Unit& u = c.e->u[ui];
    float crit = 0.0f;
    if (u.n_next_spell == 0) return 0.0f;
    for (int i = 0; i < u.n_auras; ++i) {
        AuraInst& a = u.auras[i];
        if (!next_spell_applies(c, a, spell)) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_MOD_SPELL_CRIT_PCT) crit += ad.effects[k].value;
        if (a.charges > 1) a.charges--;
        else aura_remove_at(c, ui, i, false);
    }
    return crit;
}

/* Pays the cost, starts the cooldown and launches the spell. */
static void count_cast(Ctx& c, int ui, int spell) {
    Unit& u = c.e->u[ui];
    const DuelClassDef& k = K(c, u);
    for (int i = 0; i < k.n_slots; ++i)
        if (k.slots[i] == spell) { if (u.ep_casts[i] < 32767) u.ep_casts[i]++; return; }
}

static void cast_finish(Ctx& c, int ui, int spell, int ti) {
    Env* e = c.e;
    Unit& u = e->u[ui];
    Unit& t = e->u[ti];
    const DuelSpellDef& sd = SP(c, spell);
    int cp = (sd.flags & SF_FINISHER) && u.combo_target == ti ? u.combo : 0;
    count_cast(c, ui, spell);
    bool free_cast = u.free_cast == spell;
    u.free_cast = -1;
    int32_t cost = spell_cost(c, u, spell);   /* ABI 10: Power Infusion, Inner Focus (== sd.cost for the older kits) */
    if (cost > 0 && !free_cast) {
        u.power -= (float)cost;
        if (u.power < 0.0f) u.power = 0.0f;
        if (sd.power_type == POWER_MANA) u.fsr_ms = 0;
    }
    /* ATTR0_COOLDOWN_ON_EVENT (Stealth): the cooldown starts when its aura ends */
    if (sd.cooldown_ms > 0 && !(sd.flags2 & (SF2_CD_ON_AURA_END | SF2_AUTO_REPEAT))) u.cd_ms[spell] = sd.cooldown_ms;
    if (sd.flags2 & SF2_AUTO_REPEAT) u.wand_ms = sd.cooldown_ms;   /* ABI 17: the ranged attack timer (wand speed) */
    if (sd.cd_category > 0 && sd.cd_category_ms > 0)   /* shared category cooldown (PvP trinket ...) */
        for (int s = 0; s < c.r->n_spells; ++s)
            if (SP(c, s).cd_category == sd.cd_category && u.cd_ms[s] < sd.cd_category_ms) u.cd_ms[s] = sd.cd_category_ms;
    log_event(e, EV_CAST_SUCCESS, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, 0, 0, 0, cp);
    if (!(sd.flags & SF_NO_STEALTH_BREAK)) break_stealth(c, ui);
    observe_cooldown(c, ui, spell);   /* after the stealth break: an opener is seen, a stealthed Preparation not */
    if (sd.cd_category > 0 && sd.cd_category_ms > 0)
        for (int s = 0; s < c.r->n_spells; ++s)
            if (s != spell && SP(c, s).cd_category == sd.cd_category) observe_cooldown(c, ui, s);
    if (hostile_at(c, ui, ti, spell) && !(sd.flags2 & SF2_NO_COMBAT)) u.combat_ms = 0;   /* launch: caster only */
    /* ATTR0_CANCELS_AUTO_ATTACK_COMBAT stops the swing; any other melee ability starts it again */
    if (sd.flags2 & SF2_STOP_ATTACK) u.attack_stopped = 1;
    else if ((sd.flags & SF_HOSTILE) && sd.defense == DEF_MELEE && !(sd.flags2 & SF2_RANGED)) u.attack_stopped = 0;
    if (sd.flags2 & SF2_RESET_SWING) {   /* Heroic/Shattering Throw: auto-action reset spell */
        const DuelClassDef& kk = K(c, u);
        if (kk.autoattack)
            u.swing_ms = (int32_t)(hand_speed(c, u, 0) * 1000.0f / (1.0f + (kk.melee_haste + u.haste_bonus) / 100.0f) * u.swing_time_mult);
    }

    /* Consume what this cast used. An enabled-by-aura spell (Overpower) spends ONE window:
     * a charged buff (Taste for Blood) first, else the plain window (dodge combo point).
     * Charged crit buffs for this spell (Juggernaut) are spent too. */
    if (sd.flags & (SF_REQ_ENABLED | SF_EXECUTE)) {
        int pick = -1;
        for (int i = 0; i < u.n_auras; ++i) {
            const AuraInst& a = u.auras[i];
            if (a.def < 0) continue;
            const DuelAuraDef& ad = AD(c, a.def);
            for (int k = 0; k < ad.n_effects; ++k)
                if (ad.effects[k].type == AE_ENABLE_SPELL && ad.effects[k].misc == spell &&
                    (pick < 0 || (ad.charges > 0 && AD(c, u.auras[pick].def).charges == 0)))
                    pick = i;
        }
        /* Execute is free to use without the enabling aura below 20% health: keep the window */
        bool needed = (sd.flags & SF_REQ_ENABLED) || t.hp > 0.2f * t.max_hp;
        if (pick >= 0 && needed) {
            if (u.auras[pick].charges > 1) u.auras[pick].charges--;
            else aura_remove_at(c, ui, pick, false);
        }
    }
    float extra_crit = 0.0f, extra_dmg = 0.0f;   /* one-cast buffs: Juggernaut, Cold Blood, Shadowstep */
    bool ability = (sd.flags & SF_HOSTILE) != 0;
    bool damaging = false;   /* charged "any spell" crit buffs (Recklessness) are spent by damaging abilities */
    for (int k = 0; k < sd.n_effects; ++k)
        if (sd.effects[k].type == EFF_SCHOOL_DAMAGE || sd.effects[k].type == EFF_WEAPON_DAMAGE) damaging = true;
    for (int i = 0; i < u.n_auras; ++i) {
        AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = AD(c, a.def);
        if (ad.flags & AF_NEXT_SPELL) continue;   /* ABI 10: spent below by their own rule */
        bool consume = false;
        bool one_cast = (ad.flags & AF_CONSUME_ON_ABILITY) != 0;
        for (int k = 0; k < ad.n_effects; ++k) {
            const DuelAuraEffectDef& ef = ad.effects[k];
            bool match = ef.misc < 0 ? (ability && damaging) : ef.misc == spell;
            if (ef.type == AE_MOD_SPELL_CRIT_PCT && ad.charges > 0 && !one_cast && match) {
                consume = true;
                extra_crit += ef.value;
            } else if (one_cast && ability && match) {
                if (ef.type == AE_MOD_SPELL_CRIT_PCT || ef.type == AE_MOD_MELEE_CRIT_PCT) { consume = true; extra_crit += ef.value; }
                else if (ef.type == AE_MOD_DMG_DONE_PCT) { consume = true; extra_dmg += a.amount[k]; }
            }
        }
        if (consume) {
            if (a.charges > 1) a.charges--;
            else aura_remove_at(c, ui, i, false);
        }
    }
    extra_crit += spend_next_spell(c, ui, spell);   /* ABI 10: Inner Focus, Borrowed Time (CAST phase) */

    bool frozen = (t.state & US_FROZEN) != 0;
    bool fof_used = false;   /* Fingers of Frost: every target of this cast counts as frozen */
    if (sd.flags & SF_FOF_CONSUMER) {
        int fi = fof_index(c, u);
        if (fi >= 0) {
            frozen = true;
            fof_used = true;
            if (u.auras[fi].charges > 1) u.auras[fi].charges--;
            else aura_remove_at(c, ui, fi, false);
        }
    }
    int exec_extra = -1;
    if ((sd.flags2 & SF2_EXECUTE_RAGE) && sd.n_effects > 0) {
        /* spell_warr_execute: up to misc extra rage (30 - cost) becomes per_cp damage each; with Sudden
         * Death the warrior keeps at least `value` rage. Nothing extra is spent on a miss. */
        if (RF(c, RF_RAGE_VANILLA)) {
            /* WarriorExecute::OnCast (Spells/Scripts/Scripting/ClassScripts/Warrior.cpp:36-41): after TakePower
             * (Spell::cast, Spells/Spell.cpp:3282-3291) the bonus is GetPower(POWER_RAGE) (rage x 10) * DmgMultiplier
             * (1.5 on 20662), so per_cp counts tenths of rage; misc caps them (1000 = all of 100 rage) */
            exec_extra = (int)fminf(floorf(u.power * 10.0f + 0.5f), (float)sd.effects[0].misc);
        } else {
            exec_extra = (int)fminf(floorf(u.power), (float)sd.effects[0].misc);
        }
        if (exec_extra < 0) exec_extra = 0;
        cp = exec_extra;
    }
    if (sd.flags2 & SF2_CONSUME_ENRAGE)
        for (int i = 0; i < u.n_auras; ++i)
            if (u.auras[i].def >= 0 && AD(c, u.auras[i].def).dispel == DISPEL_ENRAGE) aura_remove_at(c, ui, i, false);
    const uint32_t keep_sel = e->aoe_sel;
    const int32_t keep_on = e->aoe_sel_on;
    aoe_select(c, ui, ti, spell);   /* ABI 11: MaxAffectedTargets (no draw without a cap) */
    SpellHit hit = spell_launch(c, ui, ti, spell, frozen, extra_crit, extra_dmg, cp);
    if (exec_extra >= 0 && hit.outcome == OUT_HIT) {
        if (RF(c, RF_RAGE_VANILLA)) {
            u.power = 0.0f;   /* WarriorExecuteDamage::OnHit (Warrior.cpp:44-50): SetPower(POWER_RAGE, 0) on SPELL_MISS_NONE */
        } else {
            u.power -= (float)exec_extra;
            if (u.power < sd.effects[0].value) u.power = sd.effects[0].value;
        }
    }
    if (sd.flags & SF_FINISHER) {
        /* combo points are spent unless the finisher missed (Spell::finish / TakePower) */
        if (hit.outcome < 0 || hit.outcome == OUT_HIT) {
            u.combo = 0;
            log_event(e, EV_COMBO, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, 0, 0, 0, -cp);
            fire_procs(c, ui, PE_FINISHER, spell, -1, ti, cp);
        }
    }
    fire_procs(c, ui, PE_CAST, spell, -1, ti, 0);   /* CAST-phase procs follow HandleLaunchPhase (Spell.cpp:4069-4124) */
    if (sd.speed > 0.0f && !(sd.flags & SF_NO_TARGET) && e->n_proj < DUEL_MAX_PROJ) {
        Proj& p = e->proj[e->n_proj++];
        p.spell = (int16_t)spell;
        p.src = (int8_t)ui;
        p.dst = (int8_t)ti;
        /* Spell.cpp:2474-2489: floor(max(5, d - CR_caster) / Speed * 1000) */
        p.land_ms = (int32_t)(fmaxf(unit_dist(u, t) - G(c).combat_reach, 5.0f) / sd.speed * 1000.0f);
        p.total_ms = p.land_ms;
        p.born_tick = (int32_t)e->tick;
        p.hit = hit;
        e->aoe_sel = keep_sel;
        e->aoe_sel_on = keep_on;
        return;
    }
    spell_effects(c, ui, ti, spell, hit);
    area_targets(c, ui, ti, spell, fof_used, extra_crit, extra_dmg);
    e->aoe_sel = keep_sel;
    e->aoe_sel_on = keep_on;
}

void proj_update(Ctx& c, int owner, int32_t dt) {
    Env* e = c.e;
    int w = 0;
    for (int i = 0; i < e->n_proj; ++i) {
        Proj p = e->proj[i];
        if (p.src != owner) { e->proj[w++] = p; continue; }
        /* SpellEvent starts the flight at its first execution after the cast (Spell.cpp:8531-8537) */
        if (p.born_tick != (int32_t)e->tick) p.land_ms -= dt;
        if (p.land_ms <= 0 && p.born_tick != (int32_t)e->tick) {
            spell_effects(c, p.src, p.dst, p.spell, p.hit);
        } else {
            e->proj[w++] = p;
        }
    }
    /* spell_effects never launches projectiles, so the array is stable here */
    e->n_proj = w;
}

/* UNIT_MOD_CAST_SPEED: haste rating and Enlightenment (class sheet), Icy Veins-like auras, Power Infusion, Borrowed Time */
static inline float cast_speed_mult(const Ctx& c, const Unit& u) {
    return 1.0f / (1.0f + (K(c, u).spell_haste + u.haste_bonus) / 100.0f) * u.cast_time_mult;
}

static int32_t cast_time_of(const Ctx& c, const Unit& u, const DuelSpellDef& sd) {
    /* channels are not hasted in 3.3.5a, except with ATTR5_SPELL_HASTE_AFFECTS_PERIODIC (ABI 10: Penance, int32(duration *
     * UNIT_MOD_CAST_SPEED)) */
    if (sd.flags & SF_CHANNEL) return (sd.flags2 & SF2_HASTED_CHANNEL) ? (int32_t)((float)sd.cast_ms * cast_speed_mult(c, u)) : sd.cast_ms;
    if (sd.defense != DEF_MAGIC) return sd.cast_ms;
    float ct = (float)sd.cast_ms / (1.0f + (K(c, u).spell_haste + u.haste_bonus) / 100.0f) * u.cast_time_mult;
    return (int32_t)ct;
}

static int try_cast_impl(Ctx& c, int ui, int spell, bool dry_run, bool timed);

/* ABI 17: a channel whose own effects land on its target (Mind Flay); the WotLK channels (Penance, Evocation) only
 * apply auras to the caster */
static bool channel_hits_target(const DuelSpellDef& sd) {
    for (int j = 0; j < sd.n_effects; ++j)
        if (sd.effects[j].target != TGT_SELF) return true;
    return false;
}

/* ABI 17: Unit::InterruptSpell(CURRENT_AUTOREPEAT_SPELL) */
void wand_stop(Ctx& c, int ui) {
    Unit& u = c.e->u[ui];
    if (u.wand_spell < 0) return;
    log_event(c.e, EV_CAST_INTERRUPT, (int8_t)ui, (int8_t)u.wand_target, (int16_t)u.wand_spell, -1, 0, 0, 0, FAIL_INTERRUPTED);
    u.wand_spell = -1;
    u.wand_target = -1;
}

/* ABI 17, Unit::_UpdateAutoRepeatSpell (Entities/Unit.cpp:4214-4292), once per unit update after the cast bar: the
 * ranged attack timer runs down always; moving (ChannelInterruptFlags MOVING of 5019) or losing control ends the wand;
 * a ready shot needs a living, attackable target and every cast check of the spell (SpellStart: range, sight, facing),
 * else the wand stops. The shot is a triggered cast (no GCD, no cost) that restarts the timer (cast_finish). */
void wand_update(Ctx& c, int ui, int32_t dt) {
    Unit& u = c.e->u[ui];
    if (u.wand_ms > 0) u.wand_ms -= dt;
    if (u.wand_ms < 0) u.wand_ms = 0;
    if (u.wand_spell < 0) return;
    if (!unit_alive(u) || (u.state & US_MOVING) || unit_loc(u)) { wand_stop(c, ui); return; }
    if (u.cast_spell >= 0 || u.wand_ms > 0) return;
    const int spell = u.wand_spell, ti = u.wand_target;
    const DuelSpellDef& sd = SP(c, spell);
    const Unit& t = c.e->u[ti];
    if (!unit_alive(t) || !is_enemy(c.e, ui, ti) || !can_see(c, ui, ti) || !spell_in_range_to(c, ui, ti, spell, 0.0f) ||
        !los(c, ui, ti) || ((sd.flags & SF_REQ_FACING) && !facing_ok(c, u, t, DUEL_PI)) || !weapon_usable(c, u, sd)) {
        wand_stop(c, ui);
        return;
    }
    cast_finish(c, ui, spell, ti);
}

int try_cast(Ctx& c, int ui, int spell, bool dry_run) { return try_cast_impl(c, ui, spell, dry_run, true); }

/* A request made in the spell-queue window (the last 400 ms of a GCD, cast or cooldown) waits only for the
 * timing; everything else (power, stance, combo points, stealth, range, line of sight, the target) must
 * already hold, as the client checks before it sends the request. */
int try_cast_untimed(Ctx& c, int ui, int spell) { return try_cast_impl(c, ui, spell, true, false); }

static int try_cast_impl(Ctx& c, int ui, int spell, bool dry_run, bool timed) {
    Env* e = c.e;
    if (spell < 0 || spell >= c.r->n_spells) return FAIL_STATE;
    Unit& u = e->u[ui];
    const DuelSpellDef& sd = SP(c, spell);
    /* a duel has no target choice: a friendly spell with the opponent selected goes to the caster (the client's
     * auto self-cast; ABI 10). The arena picks the target slot (a friendly spell on an enemy slot is FAIL_BAD_TARGET). */
    const int ti = (!e->arena && (sd.flags2 & SF2_FRIENDLY) && !(sd.flags & SF_NO_TARGET) && is_enemy(e, ui, u.target))
                   ? ui : u.target;
    Unit& t = e->u[ti];
    if (!unit_alive(u)) return FAIL_DEAD;
    if (sd.flags2 & SF2_CANCEL_AURA) {   /* pressing it again cancels its own aura (Ice Block) */
        for (int i = 0; i < u.n_auras; ++i)
            if (u.auras[i].def >= 0 && u.auras[i].spell == spell && u.auras[i].caster == ui &&
                !(AD(c, u.auras[i].def).flags & AF_DEBUFF)) {   /* the buff, not Hypothermia */
                if (!dry_run) aura_remove_at(c, ui, i, false);
                return FAIL_NONE;
            }
    }
    if (!unit_alive(t) && (sd.flags & SF_HOSTILE) && (!e->arena || !(sd.flags & SF_NO_TARGET))) return FAIL_TARGET_STATE;
    if (hostile_at(c, ui, ti, spell) && (int64_t)e->tick * c.s->cfg.tick_ms < c.s->cfg.countdown_ms) return FAIL_COUNTDOWN;
    if (u.charging) return FAIL_STATE;
    const bool pet = (sd.flags2 & SF2_PET_AI) != 0;   /* the pet casts it: the owner's state does not apply */
    int perm = cast_permission(c, ui, spell);
    if (perm != FAIL_NONE) return perm;
    /* school lockouts (Player::ProhibitSpellSchool) only stop PreventionType SILENCE spells */
    if ((sd.flags2 & SF2_PREV_SILENCE) && !pet) {
        uint32_t smask = spell_schools(sd);
        for (int sc = 0; sc < DUEL_N_SCHOOLS; ++sc)
            if (((smask >> sc) & 1u) && u.lock_ms[sc] > 0) return FAIL_LOCKED;
    }
    /* Bladestorm (ALLOW_ONLY_ABILITY): nothing but on-next-swing abilities */
    if (u.only_next_swing && !(sd.flags & SF_NEXT_SWING) && !pet) return FAIL_STATE;
    if (sd.excl_aura >= 0 && aura_find(u, sd.excl_aura, -1) >= 0) return FAIL_STATE;   /* Hypothermia */
    if (sd.req_aura >= 0 && aura_find(u, sd.req_aura, -1) < 0) return FAIL_NOT_ENABLED;  /* a pet action needs the pet */
    if (timed && (sd.flags2 & SF2_GCD_BLOCKED) && u.gcd_ms > 0) return FAIL_GCD;   /* WotF: GCD category, no GCD */
    if (sd.flags2 & SF2_REQ_ENRAGED) {   /* Enraged Regeneration: an Enrage effect must be active */
        bool enraged = false;
        for (int i = 0; i < u.n_auras && !enraged; ++i)
            if (u.auras[i].def >= 0 && AD(c, u.auras[i].def).dispel == DISPEL_ENRAGE) enraged = true;
        if (!enraged) return FAIL_STATE;
    }
    if (timed) {
        /* Spell::prepare (S:3617-3623): a cast bar blocks a new cast (SPELL_IN_PROGRESS); a channel does not, the new
         * cast interrupts it (Unit::SetCurrentCastedSpell, U:3866-3896; mechanics_time_move_auras.md §3.10) */
        if (u.cast_spell >= 0 && !(u.state & US_CHANNELING) && !pet) return FAIL_CASTING;
        if (u.cd_ms[spell] > 0) return FAIL_COOLDOWN;
        if (sd.gcd_ms > 0 && u.gcd_ms > 0) return FAIL_GCD;
    }
    int instant_aura = instant_aura_index(c, ui, spell);   /* "Fireball!": instant and free */
    int32_t cost = spell_cost(c, u, spell);                 /* ABI 10: Power Infusion, Inner Focus */
    if (instant_aura < 0 && cost > 0 && u.power + 1e-4f < (float)cost) return FAIL_POWER;
    if (sd.stance_mask && (u.stance < 0 || !((sd.stance_mask >> u.stance) & 1))) return FAIL_STANCE;
    /* ABI 17: SPELL_ATTR_NOT_SHAPESHIFT without the form's bit (Spell::CheckCast -> GetErrorAtShapeshiftedCast,
     * Spells/SpellMgr.cpp:389-432): no Flash Heal, Renew, Greater Heal in Shadowform */
    if (sd.stance_not_mask && u.stance >= 0 && ((sd.stance_not_mask >> u.stance) & 1)) return FAIL_STANCE;
    if ((sd.flags2 & SF2_AUTO_REPEAT) && u.wand_spell == spell) return FAIL_STATE;   /* already shooting */
    for (int k = 0; k < sd.n_effects; ++k)   /* the stance it is already in is greyed out */
        if (sd.effects[k].type == EFF_STANCE && sd.effects[k].misc == u.stance) return FAIL_STATE;
    if ((sd.flags & SF_FINISHER) && (u.combo < 1 || u.combo_target != ti)) return FAIL_NO_COMBO;
    if ((sd.flags & SF_REQ_STEALTH) && !(u.state & US_STEALTHED) && !u.allow_stealth_spells) return FAIL_NOT_STEALTHED;
    if ((sd.flags & SF_NOT_IN_STEALTH) && (u.state & US_STEALTHED)) return FAIL_STATE;
    if (!weapon_usable(c, u, sd)) return FAIL_DISARMED;
    if ((sd.flags & SF_REQ_DAGGER) && K(c, u).mh_type != WEAPON_DAGGER) return FAIL_WEAPON;
    if ((sd.flags & SF_REQ_ENABLED) && !spell_enabled(u, c.r, spell)) return FAIL_NOT_ENABLED;
    if ((sd.flags & SF_REQ_OUT_OF_COMBAT) && in_combat(c, u)) return FAIL_IN_COMBAT;
    if ((sd.flags & SF_NOT_WHILE_ROOTED) && (u.state & US_ROOTED)) return FAIL_ROOTED;
    if ((sd.flags & SF_NEXT_SWING) && u.next_swing == spell) return FAIL_STATE;   /* already queued */
    if (!(sd.flags & SF_NO_TARGET)) {
        if (!spell_side_ok(c, ui, ti, spell)) return FAIL_BAD_TARGET;   /* a hostile spell at a friend, or ... */
        if (!unit_alive(t)) return FAIL_TARGET_STATE;
        if (!can_see(c, ui, ti)) return FAIL_NOT_VISIBLE;
        if (!spell_in_range_to(c, ui, ti, spell, 0.0f)) return FAIL_RANGE;   /* strict pass at start */
        if (!los(c, ui, ti)) return FAIL_LOS;
        if ((sd.flags & SF_REQ_TARGET_FROZEN) && !(t.state & US_FROZEN) && fof_index(c, u) < 0)
            return FAIL_TARGET_STATE;
        if ((sd.flags & SF_REQ_TARGET_OOC) && in_combat(c, t)) return FAIL_TARGET_STATE;
        if ((sd.flags & SF_EXECUTE) && t.hp > 0.2f * t.max_hp && !spell_enabled(u, c.r, spell)) return FAIL_TARGET_HP;
        /* ABI 10: ExcludeTargetAuraSpell (Weakened Soul: no Power Word: Shield from anyone, SPELL_FAILED_TARGET_AURASTATE) */
        if (sd.excl_target_aura >= 0 && sd.excl_target_aura < c.r->n_auras && aura_find(t, sd.excl_target_aura, -1) >= 0)
            return FAIL_TARGET_STATE;
        /* ABI 10: spell_pri_power_word_shield::CheckCast (spell_priest.cpp:740-767): a heal-like shield of the same kind
         * on the target (any caster) that holds more than the new one would is not overwritten (AURA_BOUNCED) */
        for (int k2 = 0; k2 < sd.n_effects; ++k2) {
            const DuelEffectDef& ef = sd.effects[k2];
            if (ef.type != EFF_APPLY_AURA || ef.target == TGT_SELF || ef.aura < 0) continue;
            const DuelAuraDef& sa = AD(c, ef.aura);
            if (!(sa.flags & AF_HEAL_ABSORB) || sa.n_effects < 1 || sa.effects[0].type != AE_ABSORB) continue;
            int ex = aura_find(t, ef.aura, -1);
            if (ex >= 0 && t.auras[ex].amount[0] > heal_absorb_amount(c, ui, sa.effects[0])) return FAIL_AURA_BOUNCED;
        }
        /* The caster's own facing is not part of the action mask (the agent turns in the same decision);
         * the target's facing is (being behind it, or it facing the caster: Backstab, Gouge). Facing is needed against
         * an enemy only (Penance on a friend: spell_pri_penance::CheckCast). */
        if (!dry_run && (sd.flags & SF_REQ_FACING) && is_enemy(e, ui, ti) && !facing_ok(c, u, t, DUEL_PI)) return FAIL_FACING;
        if ((sd.flags & SF_REQ_BEHIND) && has_in_arc(t, u, DUEL_PI)) return FAIL_FACING;
        if ((sd.flags & SF_REQ_TARGET_FACING) && !has_in_arc(t, u, DUEL_PI)) return FAIL_FACING;
    }
    /* ABI 18: a power burn needs a target of that power type (Spell::CheckCast, Spell.cpp:5534-5541: Mana Burn at a
     * warrior is SPELL_FAILED_BAD_TARGETS) */
    for (int k = 0; k < sd.n_effects; ++k)
        if (sd.effects[k].type == EFF_POWER_BURN && ti != ui && K(c, t).power_type != sd.effects[k].misc)
            return FAIL_BAD_TARGET;
    if (dry_run) return FAIL_NONE;

    /* a new generic cast breaks the unit's channel (Evocation); a pet's spell or an on-next-swing strike does not */
    if ((u.state & US_CHANNELING) && !pet && !(sd.flags & SF_NEXT_SWING)) cast_cancel(c, ui, FAIL_INTERRUPTED);
    if (sd.flags2 & SF2_AUTO_REPEAT) {
        /* ABI 17, a wand (Unit::SetCurrentCastedSpell, Entities/Unit.cpp:4347-4361): a CASTING_CANCELS_AUTOREPEAT
         * auto-repeat spell breaks the cast bar too, and ResetAutoRepeatSpells sets the 0.5 s wind-up before the
         * first shot (_UpdateAutoRepeatSpell, Unit.cpp:4232-4248: the timer is raised to 500 ms when less is left) */
        if (u.cast_spell >= 0) cast_cancel(c, ui, FAIL_INTERRUPTED);
        u.wand_spell = spell;
        u.wand_target = ti;
        if (u.wand_ms < 500) u.wand_ms = 500;
        log_event(e, EV_CAST_START, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, u.wand_ms, 0, 0, 0);
        return FAIL_NONE;
    }
    /* ABI 17: any other non-triggered cast, instant or not, ends the wand (SetCurrentCastedSpell, U:4318-4344);
     * an on-next-swing strike goes to the melee slot and does not */
    if (u.wand_spell >= 0 && !pet && !(sd.flags & SF_NEXT_SWING)) wand_stop(c, ui);
    if (instant_aura >= 0) {
        if (AD(c, u.auras[instant_aura].def).charges > 0 && u.auras[instant_aura].charges > 1) u.auras[instant_aura].charges--;
        else aura_remove_at(c, ui, instant_aura, false);
        u.free_cast = spell;
    }
    if (sd.flags & SF_NEXT_SWING) {   /* Heroic Strike: replaces the next main-hand swing (paid then) */
        u.next_swing = spell;
        log_event(e, EV_QUEUE, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, 0, 0, 0, -1);
        return FAIL_NONE;
    }
    const DuelClassDef& k = K(c, u);
    if (sd.gcd_ms > 0) {
        int32_t gcd = sd.gcd_ms;
        if (sd.flags & SF_HASTE_GCD) {
            gcd = (int32_t)((float)gcd / (1.0f + (k.spell_haste + u.haste_bonus) / 100.0f) * u.cast_time_mult);
            if (gcd < G(c).gcd_min_ms) gcd = G(c).gcd_min_ms;
        }
        if (G(c).session_latency_ms > 0) {
            /* ABI 17, Player::AddGCD (Entities/Player.cpp:21079-21088): with a session latency (the client's reported
             * round trip, WorldSession::SetLatency, Server/WorldSession.h:411) the server GCD is cut by
             * min(latency, 300) + min(map diff, 200) */
            const int32_t lat = G(c).session_latency_ms;
            const int32_t md = G(c).map_update_ms > 0 ? G(c).map_update_ms : c.s->cfg.tick_ms;
            gcd -= (lat > 300 ? 300 : lat) + (md > 200 ? 200 : md);
            if (gcd < 0) gcd = 0;
        }
        u.gcd_ms = gcd;
    }
    if (sd.cast_ms > 0 && u.free_cast != spell) {
        int32_t ct = cast_time_of(c, u, sd);
        u.next_swing = -1;   /* a cast-time spell cancels a queued Heroic Strike (U:3905-3913) */
        u.cast_spell = spell;
        u.cast_target = ti;
        u.cast_remaining_ms = ct;
        u.cast_total_ms = ct;
        u.pushbacks = 0;
        u.state |= US_CASTING;
        log_event(e, EV_CAST_START, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, ct, 0, 0, 0);
        if (sd.flags & SF_CHANNEL) {
            /* a channel pays and starts its cooldown now; its self auras run while it lasts */
            u.state |= US_CHANNELING;
            if (cost > 0) { u.power -= (float)cost; if (u.power < 0.0f) u.power = 0.0f; if (sd.power_type == POWER_MANA) u.fsr_ms = 0; }
            if (sd.cooldown_ms > 0) { u.cd_ms[spell] = sd.cooldown_ms; observe_cooldown(c, ui, spell); }
            u.channel_aura = -1;
            count_cast(c, ui, spell);
            spend_next_spell(c, ui, spell);   /* ABI 10: Inner Focus is spent by Penance's own cast */
            for (int j = 0; j < sd.n_effects; ++j)
                if (sd.effects[j].type == EFF_APPLY_AURA && sd.effects[j].target == TGT_SELF &&
                    effect_side_ok(c, ui, ti, sd.effects[j])) {
                    int ai = aura_apply_d(c, ui, ui, sd.effects[j].aura, spell, 0.0f, false, ct, 0);
                    u.channel_aura = sd.effects[j].aura;
                    if (ai >= 0) {
                        AuraInst& ca = u.auras[ai];
                        ca.ch_target = (int8_t)ti;   /* ABI 10: the bolts' target (Penance) */
                        const DuelAuraDef& cad = AD(c, ca.def);
                        if ((sd.flags2 & SF2_HASTED_CHANNEL) && cad.period_ms > 0) {
                            /* ATTR5_SPELL_HASTE_AFFECTS_PERIODIC: int32(amplitude * UNIT_MOD_CAST_SPEED), ticks over the
                             * hasted duration, the first at once with ATTR5_EXTRA_INITIAL_PERIOD (AF_TICK_ON_APPLY) */
                            ca.period_ms = (int32_t)((float)cad.period_ms * cast_speed_mult(c, u));
                            if (ca.period_ms < 1) ca.period_ms = 1;
                            ca.ticks_left = (int16_t)(ct / ca.period_ms + ((cad.flags & AF_TICK_ON_APPLY) ? 1 : 0));
                            ca.tick_timer_ms = (cad.flags & AF_TICK_ON_APPLY) ? 0 : ca.period_ms;
                        }
                    }
                }
            if (hostile_at(c, ui, ti, spell)) { u.combat_ms = 0; break_stealth(c, ui); }
            if (channel_hits_target(sd)) {
                /* ABI 17, a channel with an aura on its target (Mind Flay): the hit roll and the target's aura at the
                 * channel start (Spell::cast); a miss or resist leaves no living target in the list, and the channel
                 * ends at its next update (Spell::IsAliveUnitPresentInTargetList, Spells/Spell.cpp:1683-1712, 3701) */
                u.channel_tgt = ti;
                u.channel_tgt_aura = -1;
                for (int j = 0; j < sd.n_effects; ++j)
                    if (sd.effects[j].type == EFF_APPLY_AURA && sd.effects[j].target != TGT_SELF) u.channel_tgt_aura = sd.effects[j].aura;
                SpellHit hit = spell_launch(c, ui, ti, spell, (t.state & US_FROZEN) != 0, 0.0f, 0.0f, 0);
                if (hit.outcome != OUT_HIT) u.channel_tgt_aura = -2;   /* nothing landed: end at the next update */
                spell_effects(c, ui, ti, spell, hit);
            }
        }
        return FAIL_NONE;
    }
    cast_finish(c, ui, spell, ti);
    return FAIL_NONE;
}

/* Spell queue (SpellHandler.cpp:410-438, PlayerUpdates.cpp:2365-2460).
 * Executable = off the GCD, not casting, and the spell's cooldown within the window (a running
 * cooldown then fails NOT_READY). A request that is not executable is queued when the GCD, the
 * current cast and the cooldown all end within the window, and no request of the same SpellCategory
 * is pending. Requests wait, without expiring, and fire in order (PlayerUpdates.cpp:2435). */
/* only a cast bar counts as "casting" for the queue: channels don't (CanExecutePendingSpellCastRequest and
 * CanRequestSpellCast test the generic and melee spells, PlayerUpdates.cpp:2370-2420), nor do a pet's spells */
static bool cast_bar_busy(const Ctx& c, const Unit& u, int spell) {
    return u.cast_spell >= 0 && !(u.state & US_CHANNELING) && !(SP(c, spell).flags2 & SF2_PET_AI);
}

/* GlobalCooldownMgr::HasGlobalCooldown / GetGlobalCooldown (CharmInfo.cpp:397-411) look at the spell's
 * StartRecoveryCategory: a spell without a GCD of its own but in category 133 (Will of the Forsaken, SF2_GCD_BLOCKED)
 * waits for the running GCD like any GCD spell */
static bool uses_gcd(const DuelSpellDef& sd) { return sd.gcd_ms > 0 || (sd.flags2 & SF2_GCD_BLOCKED); }

bool cast_queue_executable(const Ctx& c, int ui, int spell) {
    const Unit& u = c.e->u[ui];
    bool on_gcd = uses_gcd(SP(c, spell)) && u.gcd_ms > 0;
    return !on_gcd && !cast_bar_busy(c, u, spell) && u.cd_ms[spell] <= G(c).queue_window_ms;
}

bool cast_queueable(const Ctx& c, int ui, int spell) {
    const Unit& u = c.e->u[ui];
    int32_t w = G(c).queue_window_ms;
    if (w <= 0 || cast_queue_executable(c, ui, spell)) return false;
    if (SP(c, spell).flags & SF_NEXT_SWING) return false;
    /* CanRequestSpellCast: one pending request per category (PlayerUpdates.cpp:2402) */
    if (u.n_queue >= DUEL_QUEUE_MAX) return false;
    for (int q = 0; q < u.n_queue; ++q)
        if (SP(c, u.queue[q]).category == SP(c, spell).category) return false;
    bool gcd_ok = !uses_gcd(SP(c, spell)) || u.gcd_ms <= w;
    bool cast_ok = !cast_bar_busy(c, u, spell) || u.cast_remaining_ms <= w;
    return gcd_ok && cast_ok && u.cd_ms[spell] <= w;
}

void cast_cancel(Ctx& c, int ui, int reason) {
    Unit& u = c.e->u[ui];
    if (u.cast_spell < 0) return;
    int spell = u.cast_spell;
    log_event(c.e, EV_CAST_INTERRUPT, (int8_t)ui, (int8_t)u.cast_target, (int16_t)spell, -1, 0, 0, 0, reason);
    u.cast_spell = -1;
    u.cast_remaining_ms = 0;
    bool channel = (u.state & US_CHANNELING) != 0;
    u.state &= ~(US_CASTING | US_CHANNELING);
    if (!channel) u.gcd_ms = 0;   /* a cancelled / interrupted cast bar refunds the GCD */
    if (channel && u.channel_aura >= 0) {
        int idx = aura_find(u, u.channel_aura, ui);
        u.channel_aura = -1;
        if (idx >= 0) aura_remove_at(c, ui, idx, false);
    }
    if (channel && u.channel_tgt >= 0) {
        /* ABI 17: Spell::cancel removes every aura of the channel on its target (RemoveAurasByCasterSpell: Mind Flay's
         * damage and its snare) */
        Unit& w = c.e->u[u.channel_tgt];
        const int wt = u.channel_tgt;
        const bool landed = u.channel_tgt_aura >= 0;
        u.channel_tgt = -1;
        u.channel_tgt_aura = -1;
        if (landed)
            for (int i = 0; i < w.n_auras; ++i)
                if (w.auras[i].def >= 0 && w.auras[i].caster == ui && w.auras[i].spell == spell) aura_remove_at(c, wt, i, false);
    }
}

void cast_update(Ctx& c, int ui, int32_t dt) {
    Unit& u = c.e->u[ui];
    if (u.cast_spell < 0) return;
    if (u.channel_tgt >= 0) {
        /* ABI 17: a channel on a target ends when nothing landed (u.channel_tgt_aura -2) or the target died
         * (Spell::update, Spells/Spell.cpp:3701), and is cancelled beyond 1.5 x its range (IsWithinCombatDistInMap,
         * Spell.cpp:3686-3696: both combat reaches added) */
        const Unit& w = c.e->u[u.channel_tgt];
        if (u.channel_tgt_aura == -2 || !unit_alive(w)) {
            u.cast_remaining_ms = 0;
        } else if (unit_dist(u, w) > SP(c, u.cast_spell).range_max * 1.5f + 2.0f * G(c).combat_reach) {
            cast_cancel(c, ui, FAIL_RANGE);
            return;
        }
    }
    u.cast_remaining_ms -= dt;
    if (u.cast_remaining_ms > 0) return;
    int spell = u.cast_spell;
    u.cast_spell = -1;
    u.cast_remaining_ms = 0;
    const DuelSpellDef& sd = SP(c, spell);
    if (u.state & US_CHANNELING) {   /* a channel just ends; its aura expires with it this tick */
        u.state &= ~(US_CASTING | US_CHANNELING);
        int ai = u.channel_aura >= 0 ? aura_find(u, u.channel_aura, ui) : -1;
        u.channel_aura = -1;
        u.channel_tgt = -1;   /* ABI 17: the target's aura runs out by itself (same duration) */
        u.channel_tgt_aura = -1;
        if (ai >= 0 && u.auras[ai].remaining_ms > dt) aura_remove_at(c, ui, ai, true);
        return;
    }
    u.state &= ~US_CASTING;
    int fail = FAIL_NONE;
    const int ti = u.cast_target;
    if (!(sd.flags & SF_NO_TARGET)) {
        const Unit& t = c.e->u[ti];
        if (!unit_alive(t)) fail = FAIL_TARGET_STATE;
        else if (!can_see(c, ui, ti)) fail = FAIL_NOT_VISIBLE;
        else if (!spell_in_range_to(c, ui, ti, spell, 1.0f)) fail = FAIL_RANGE;
        else if (!los(c, ui, ti)) fail = FAIL_LOS;
        else if ((sd.flags & SF_REQ_FACING) && is_enemy(c.e, ui, ti) && !facing_ok(c, u, t, DUEL_PI)) fail = FAIL_FACING;
    }
    if (fail == FAIL_NONE) {
        int32_t cost = spell_cost(c, u, spell);
        if (cost > 0 && u.power + 1e-4f < (float)cost) fail = FAIL_POWER;
    }
    if (fail != FAIL_NONE) {
        log_event(c.e, EV_CAST_FAIL, (int8_t)ui, (int8_t)ti, (int16_t)spell, -1, 0, 0, 0, fail);
        return;
    }
    cast_finish(c, ui, spell, ti);
}

/* ---- melee swings ------------------------------------------------------------ */
/* Unit::RewardRage for the attacker: r = dmg/c*7.5, add = min((r + f)/2, 2r),
 * f = uint32(unhasted speed*3.5) (doubled on crit), +% from Endless Rage. */
static void reward_rage_attacker(Ctx& c, Unit& u, float damage, bool crit, float speed) {
    const DuelClassDef& k = K(c, u);
    if (k.power_type != POWER_RAGE || damage <= 0.0f) return;
    if (RF(c, RF_RAGE_VANILLA)) {
        /* ABI 17, Player::RewardRage(damage, attacker) (Entities/Player.cpp:2458-2479): dmg / c * 7.5 from the white
         * damage dealt (Unit::DealDamage, Unit.cpp:930-933: DIRECT_DAMAGE, not ranged), no speed or crit factor;
         * ModifyPower(uint32(rage * 10)) truncates to 0.1 rage */
        gain_power(u, rage_quantize(damage / G(c).rage_conversion * 7.5f * k.rage_gain_mult));
        return;
    }
    float f = (float)(uint32_t)(speed * G(c).rage_hit_factor);
    if (crit) f *= 2.0f;
    float r = damage / G(c).rage_conversion * 7.5f;
    float add = (r + f) / 2.0f;
    if (add > 2.0f * r) add = 2.0f * r;
    add *= k.rage_gain_mult;
    gain_power(u, rage_quantize(add));
}

static float white_damage(Ctx& c, int ui, int ti, bool crit, int hand) {
    Unit& u = c.e->u[ui];
    Unit& t = c.e->u[ti];
    const DuelClassDef& k = K(c, u);
    float dmg = roll_weapon(c, ui, hand, hand_speed(c, u, hand));        /* TOTAL_PCT included */
    dmg = floorf(dmg * (1.0f + u.dmg_done_pct / 100.0f));                 /* MeleeDamageBonusDone */
    dmg += t.dmg_taken_flat;                                              /* TakenFlat (Hemorrhage), then % */
    dmg = floorf(dmg * (1.0f + t.phys_taken_pct / 100.0f));               /* MeleeDamageBonusTaken */
    if (t.dmg_taken_all[SCHOOL_PHYSICAL] != 1.0f) dmg = floorf(dmg * t.dmg_taken_all[SCHOOL_PHYSICAL]);
    dmg = armor_reduce(c, u, t, dmg);
    if (crit) dmg = floorf(dmg * k.melee_crit_mult);
    return dmg;
}

static void white_attack(Ctx& c, int ui, int hand) {
    Env* e = c.e;
    int ti = e->u[ui].victim;
    Unit& u = e->u[ui];
    Unit& t = e->u[ti];
    const DuelClassDef& k = K(c, u);
    break_stealth(c, ui);
    if (hand == 0 && u.next_swing >= 0) {   /* the queued Heroic Strike replaces this swing if it can be paid */
        int sp = u.next_swing;
        u.next_swing = -1;
        if (SP(c, sp).cost <= 0 || u.power + 1e-4f >= (float)SP(c, sp).cost) {
            enter_combat(c, ui, ti);
            cast_finish(c, ui, sp, ti);
            return;
        }
    }
    int outcome;
    if (e->debug & DBG_FORCE_HIT) {
        outcome = (e->debug & DBG_FORCE_CRIT) ? OUT_CRIT : OUT_HIT;
    } else {
        MeleeTable m = melee_table(c, ui, ti, false, true);
        float critf = k.melee_crit + u.melee_crit_bonus + t.crit_taken_bonus - resil_pct(c, t) - K(c, t).crit_taken_red;
        if (critf < 0.0f) critf = 0.0f;
        int32_t crit = (int32_t)(critf * 100.0f);
        if (e->debug & DBG_FORCE_NOCRIT) crit = 0;
        if (e->debug & DBG_FORCE_CRIT) crit = 10001;
        if (RF(c, RF_MELEE_SKILL)) {   /* ABI 17: vanilla die, crit as chance_u */
            if (!(e->debug & (DBG_FORCE_NOCRIT | DBG_FORCE_CRIT))) crit = (int32_t)chance_u(critf);
            outcome = melee_die_vanilla(c, m, 0, crit);
        } else {
            int32_t r = rng_int(e, 0, 10000);
            int32_t sum = m.miss;
            if (m.miss > 0 && r < sum) outcome = OUT_MISS;
            else if (m.dodge > 0 && r < (sum += m.dodge)) outcome = OUT_DODGE;
            else if (m.parry > 0 && r < (sum += m.parry)) outcome = OUT_PARRY;
            else if (crit > 0 && r < (sum += crit)) outcome = OUT_CRIT;
            else outcome = OUT_HIT;
        }
    }
    if ((t.immune_dmg >> SCHOOL_PHYSICAL) & 1u) outcome = OUT_IMMUNE;
    enter_combat(c, ui, ti);
    uint32_t hand_ev = hand ? PE_OFFHAND : PE_MAINHAND;
    float speed = hand_speed(c, u, hand);
    if (outcome != OUT_HIT && outcome != OUT_CRIT) {
        log_event(e, EV_DAMAGE, (int8_t)ui, (int8_t)ti, -1, -1, 0, (int16_t)outcome, hand ? 8 : 0, SCHOOL_PHYSICAL);
        /* a dodged/parried swing still rewards rage from the avoided post-armor damage */
        if ((outcome == OUT_DODGE || outcome == OUT_PARRY) && !RF(c, RF_RAGE_VANILLA))   /* vanilla: no reward call */
            reward_rage_attacker(c, u, white_damage(c, ui, ti, false, hand), false, speed);
        if (outcome == OUT_DODGE) fire_procs(c, ui, PE_DODGED | PE_WHITE | hand_ev, -1, -1, ti, 0);
        if (outcome == OUT_PARRY && K(c, t).autoattack) {
            const DuelClassDef& kt = K(c, t);
            int32_t T = (int32_t)(kt.weapon_speed * 1000.0f);   /* unhasted delay (Unit.cpp:2040-2073) */
            if (t.swing_ms > T * 6 / 10) t.swing_ms -= T * 4 / 10;
            else if (t.swing_ms > T * 2 / 10) t.swing_ms = T * 2 / 10;
        }
        if (outcome == OUT_PARRY) fire_procs(c, ti, PE_PARRIED, -1, -1, ui, 0);
        if (G(c).rule_flags) spend_melee_done_charges(c, ui);   /* ABI 17: a miss spends Enrage too */
        return;
    }
    bool crit = outcome == OUT_CRIT;
    float dmg = apply_resilience(c, t, white_damage(c, ui, ti, crit, hand), crit);
    int amount = deal_damage(c, ui, ti, dmg, SCHOOL_PHYSICAL, -1, -1, outcome, hand ? 8 : 0);
    reward_rage_attacker(c, u, (float)amount, crit, speed);
    fire_procs(c, ui, PE_DEAL_HIT | PE_WHITE | hand_ev | (crit ? PE_DEAL_CRIT : 0), -1, -1, ti, amount);
    if (G(c).rule_flags) spend_melee_done_charges(c, ui);
}

static bool swing_hand(Ctx& c, int ui, int hand, int32_t dt) {
    Unit& u = c.e->u[ui];
    const DuelClassDef& k = K(c, u);
    int32_t& timer = hand ? u.oh_swing_ms : u.swing_ms;
    bool frozen = u.cast_spell >= 0 && (SP(c, u.cast_spell).flags2 & SF2_FREEZE_SWING);
    if (frozen) return false;
    if (timer > 0) {
        timer -= dt;
        if (timer > 0) return false;
    }
    int ti = u.victim;   /* the melee victim: selecting a friend does not stop the attack (CombatHandler.cpp:28-71) */
    const Unit& t = c.e->u[ti];
    if ((u.state & (US_CHARGING | US_CASTING)) || !unit_alive(t) || (u.state & (US_PACIFIED | US_FEARED | US_CONFUSED)) ||
        (u.state & US_STEALTHED) || u.attack_stopped || !can_see(c, ui, ti) ||
        (int64_t)c.e->tick * c.s->cfg.tick_ms < c.s->cfg.countdown_ms) {
        timer = 0;   /* ready: swings as soon as possible */
        return false;
    }
    if (!in_melee_range(c, ui, ti) || !facing_ok(c, u, t, G(c).melee_swing_arc)) {
        timer = 100; /* Player::Update retries an out-of-range / bad-facing swing in 100 ms */
        return false;
    }
    if (!(u.state & US_STUNNED)) white_attack(c, ui, hand);   /* stunned: the swing is wasted, timer still resets */
    /* resetAttackTimer after the swing (so a chill from this hit's own proc counts); no overshoot */
    float sp = hand_speed(c, u, hand);
    timer = (int32_t)(sp * 1000.0f / (1.0f + (k.melee_haste + u.haste_bonus) / 100.0f) * u.swing_time_mult);
    /* dual wield: the other hand swings at least ATTACK_DISPLAY_DELAY (200 ms) later (PU:196-222) */
    if (k.oh_speed > 0.0f) {
        int32_t& other = hand ? u.swing_ms : u.oh_swing_ms;
        int32_t wait = hand ? 200 : 200 + dt;   /* the off hand still counts this tick down */
        if (other < wait) other = wait;
    }
    return true;
}

void swing_update(Ctx& c, int ui, int32_t dt) {
    Unit& u = c.e->u[ui];
    const DuelClassDef& k = K(c, u);
    if (!k.autoattack || !unit_alive(u)) return;
    swing_hand(c, ui, 0, dt);
    if (k.oh_speed > 0.0f && unit_alive(u)) swing_hand(c, ui, 1, dt);
}

/* ---- charge -------------------------------------------------------------------- */
void charge_arrive(Ctx& c, int ui) {
    Unit& u = c.e->u[ui];
    int spell = u.charging - 1;
    u.charging = 0;
    u.state &= ~US_CHARGING;
    u.attack_stopped = 0;   /* the charge starts the auto attack */
    if (spell < 0) return;
    log_event(c.e, EV_CHARGE_END, (int8_t)ui, (int8_t)u.charge_target, (int16_t)spell, -1, 0, 0, 0, 0);
}

/* ---- hooks for tests/test_engine.cpp (not part of the ABI) --------------------- */
int test_yellow_impl(Ctx& c, int a, int v) { return roll_yellow(c, a, v, false); }
void test_deal_impl(Ctx& c, int src, int dst, float dmg) {
    deal_damage(c, src, dst, dmg, SCHOOL_FROST, -1, -1, OUT_HIT, 0);
}
/* ABI 17 vanilla hooks */
void test_partial_resist_row_impl(uint32_t index, uint32_t out[5]) { partial_resist_row(index, out); }
float test_partial_resist_impl(Ctx& c, int ti, int school, float dmg) { return partial_resist(c, ti, school, false, false, dmg); }
float test_eff_resist_pct_impl(const Ctx& c, int ti, int school) { return eff_resist_pct(c, ti, school); }
int test_roll_spell_hit_impl(Ctx& c, int ui, int ti, int spell) { return roll_spell_hit(c, ui, ti, spell); }   /* ABI 18 */
void test_deal_school_impl(Ctx& c, int src, int dst, float dmg, int school) {
    deal_damage(c, src, dst, dmg, school, -1, -1, OUT_HIT, 0);
}
