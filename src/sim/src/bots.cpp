/* bots.cpp — scripted ("handwritten") policies used for validation, as
 * baselines and as training opponents. Bots see the full state (they are
 * test fixtures, not agents). Spells are found by their 3.3.5a spell ids
 * (all ranks), so a ruleset change of rank keeps them working. ABI 17: the
 * lists also hold the 1.12.1 ids of the vanilla1121 kits (no 3.3.5a kit uses
 * them, so the wotlk335 bots are unchanged). */
#include "internal.h"

static const int ID_CHARGE[] = {100, 6178, 11578};
static const int ID_MS[] = {12294, 21551, 21552, 21553, 25248, 30330, 47485, 47486};
static const int ID_REND[] = {772, 6546, 6547, 6548, 11572, 11573, 11574, 25208, 46845, 47465};
static const int ID_HAMSTRING[] = {1715, 7373};
static const int ID_OVERPOWER[] = {7384, 11585};
static const int ID_FROSTBOLT[] = {116, 205, 837, 7322, 8406, 8407, 8408, 10179, 10180, 10181,
                                   25304, 27071, 27072, 38697, 42841, 42842};
static const int ID_ICE_LANCE[] = {30455, 42913, 42914};
static const int ID_FROST_NOVA[] = {122, 865, 6131, 10230, 27088, 42917};
static const int ID_BLINK[] = {1953};
static const int ID_FOF_BUFF[] = {44544};
static const int ID_PIERCING_HOWL[] = {12323};
/* ABI 5 kits */
static const int ID_PVP_TRINKET[] = {42292, 5579, 23276};   /* + the vanilla Insignias */
static const int ID_HEROIC_STRIKE[] = {47450, 47449, 11567};
static const int ID_EXECUTE[] = {47471, 47470, 20662};
static const int ID_BLADESTORM[] = {46924};
static const int ID_BERSERKER_RAGE[] = {18499};
static const int ID_ICE_BLOCK[] = {45438};
static const int ID_ICE_BARRIER[] = {43039, 43038, 33405};
static const int ID_DEEP_FREEZE[] = {44572};
static const int ID_CONE_OF_COLD[] = {42931, 42930};
static const int ID_SUMMON_WATER_ELEMENTAL[] = {31687};
static const int ID_FREEZE[] = {33395};
static const int ID_STEALTH[] = {1784};
static const int ID_CHEAP_SHOT[] = {1833};
static const int ID_GARROTE[] = {48676, 48675};
static const int ID_AMBUSH[] = {48691, 48690};
static const int ID_HEMORRHAGE[] = {48660, 48659};
static const int ID_SINISTER[] = {48638, 48637};
static const int ID_BACKSTAB[] = {48657, 48656};
static const int ID_KIDNEY[] = {8643, 408};
static const int ID_EVISCERATE[] = {48668, 48667};
static const int ID_KICK[] = {1766};
static const int ID_BLIND[] = {2094};
static const int ID_EVASION[] = {26669};
static const int ID_SPRINT[] = {11305};
static const int ID_VANISH[] = {26889};
static const int ID_CLOAK[] = {31224};
static const int ID_SHADOWSTEP[] = {36554};
static const int ID_PREMEDITATION[] = {14183};
/* ABI 9: arena team play */
static const int ID_COUNTERSPELL[] = {2139};
static const int ID_PUMMEL[] = {6552, 6554};
static const int ID_POLYMORPH[] = {118, 12824, 12825, 12826, 28271, 28272, 61305, 61721, 61780};
static const int ID_SAP[] = {6770, 2070, 11297, 51724};
static const int ID_INTIMIDATING_SHOUT[] = {5246};
/* ABI 11: the Discipline priest and the counters */
static const int ID_PWS[] = {48066, 48065, 10901};
static const int ID_PENANCE[] = {53007, 47540};
static const int ID_FLASH_HEAL[] = {48071, 48070, 10917};
static const int ID_RENEW[] = {48068, 48067, 10929};
static const int ID_DESPERATE_PRAYER[] = {48173, 48172};
static const int ID_PAIN_SUPPRESSION[] = {33206};
static const int ID_POWER_INFUSION[] = {10060};
static const int ID_INNER_FOCUS[] = {14751};
static const int ID_SMITE[] = {48123, 48122};
static const int ID_HOLY_FIRE[] = {48135, 48134};
static const int ID_SWP[] = {48125, 48124, 10894};
static const int ID_FEAR_WARD[] = {6346};
static const int ID_PSYCHIC_SCREAM[] = {10890};
static const int ID_DISPEL_MAGIC[] = {988, 527};
static const int ID_MASS_DISPEL[] = {32375};
static const int ID_SHADOWFIEND[] = {34433};
static const int ID_SWD[] = {48158, 48157};
static const int ID_WEAKENED_SOUL[] = {6788};
static const int ID_PWS_AURA[] = {48066, 48065, 10901};
static const int ID_FEAR_WARD_AURA[] = {6346};
static const int ID_SPELLSTEAL[] = {30449};
static const int ID_GOUGE[] = {1776};
static const int ID_HAMSTRING_AURA[] = {1715};
static const int ID_ARCANE_TORRENT[] = {28730, 25046};
/* ABI 17: the vanilla 1.12.1 Shadow Priest (data/rules/vanilla1121/priest_shadow.json) */
static const int ID_MIND_BLAST[] = {8092, 8102, 8103, 8104, 8105, 8106, 10945, 10946, 10947};
static const int ID_MIND_FLAY[] = {15407, 17311, 17312, 17313, 17314, 18807};
static const int ID_VAMPIRIC_EMBRACE[] = {15286};
static const int ID_DEVOURING_PLAGUE[] = {2944, 19276, 19277, 19278, 19279, 19280};
static const int ID_SHOOT[] = {5019};
static const int ID_SHADOWFORM[] = {15473};
static const int ID_WOTF[] = {7744};
static const int ID_INNER_FIRE[] = {588, 7128, 602, 1006, 10951, 10952};
static const int ID_TOUCH_OF_WEAKNESS[] = {2652, 19261, 19262, 19264, 19265, 19266};
static const int ID_GREATER_HEAL[] = {2060, 10963, 10964, 10965};
/* ABI 17: the vanilla 1.12.1 Arms Warrior (data/rules/vanilla1121/warrior_arms.json) */
static const int ID_INTERCEPT[] = {20252, 20616, 20617};
static const int ID_WHIRLWIND[] = {1680};
static const int ID_BLOODRAGE[] = {2687};
static const int ID_BLOOD_FURY[] = {20572};
static const int ID_BERSERKER_STANCE[] = {2458};
static const int ID_RECKLESSNESS[] = {1719};
/* ABI 18: the rest of the vanilla Arms kit and its stances */
static const int ID_BATTLE_STANCE[] = {2457};
static const int ID_DEFENSIVE_STANCE[] = {71};
static const int ID_DISARM_V[] = {676};
static const int ID_THUNDER_CLAP_V[] = {6343, 8198, 8204, 8205, 11580, 11581};
static const int ID_DEMO_SHOUT_V[] = {1160, 6190, 11554, 11555, 11556};
static const int ID_RETALIATION_V[] = {20230};
static const int ID_BATTLE_SHOUT_V[] = {6673, 5242, 6192, 11549, 11550, 11551, 25289};

#define NIDS(a) (int)(sizeof(a) / sizeof((a)[0]))
#define SP_OF(s, sp) ((s)->r.spells[sp])
#define K_OF(s, u) ((s)->r.classes[(u).cls])

static bool id_in(int id, const int* ids, int n) {
    for (int i = 0; i < n; ++i) if (ids[i] == id) return true;
    return false;
}

static int slot_of(const DuelSim* s, int cls, const int* ids, int n) {
    const DuelClassDef& k = s->r.classes[cls];
    for (int j = 0; j < k.n_slots; ++j)
        if (id_in(s->r.spells[k.slots[j]].wow_id, ids, n)) return j;
    return -1;
}

static const AuraInst* aura_of(const DuelSim* s, const Unit& u, const int* ids, int n, int caster) {
    for (int i = 0; i < u.n_auras; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        if ((caster < 0 || a.caster == caster) && id_in(s->r.auras[a.def].wow_id, ids, n)) return &a;
    }
    return nullptr;
}

static int32_t max_root_remaining(const DuelSim* s, const Unit& u) {
    int32_t best = 0;
    for (int i = 0; i < u.n_auras; ++i) {
        const AuraInst& a = u.auras[i];
        if (a.def < 0) continue;
        const DuelAuraDef& ad = s->r.auras[a.def];
        bool cc = false;
        for (int k = 0; k < ad.n_effects; ++k)
            if (ad.effects[k].type == AE_ROOT || ad.effects[k].type == AE_STUN) cc = true;
        if (cc && a.remaining_ms > best) best = a.remaining_ms;
    }
    return best;
}

/* Kiting that respects the duel boundary: among the full-speed directions reachable
 * with FC_AWAY (away, +-45, +-90 degrees), pick the one that keeps the most distance
 * to the enemy without straying past ~38 yd from the duel flag. */
static void kite_move(const Env* e, int a, int32_t out[3]) {
    const Unit& me = e->u[a];
    const Unit& en = e->u[e->u[a].target];
    static const int moves[5] = {MV_FWD, MV_FWD_LEFT, MV_FWD_RIGHT, MV_LEFT, MV_RIGHT};
    static const float offs[5] = {0.0f, 0.25f * DUEL_PI, -0.25f * DUEL_PI, 0.5f * DUEL_PI, -0.5f * DUEL_PI};
    float away = atan2f(me.y - en.y, me.x - en.x);
    float best = -1e30f;
    int bm = MV_FWD;
    for (int i = 0; i < 5; ++i) {
        float ang = away + offs[i];
        float nx = me.x + cosf(ang) * 6.0f, ny = me.y + sinf(ang) * 6.0f;
        float de = sqrtf((nx - en.x) * (nx - en.x) + (ny - en.y) * (ny - en.y));
        float df = sqrtf((nx - e->flag_x) * (nx - e->flag_x) + (ny - e->flag_y) * (ny - e->flag_y));
        float score = de - 4.0f * fmaxf(0.0f, df - 34.0f);
        if (score > best) { best = score; bm = moves[i]; }
    }
    out[1] = bm;
    out[2] = FC_AWAY;
}

/* Back inside the duel area when the flee timer is running (or about to). */
static bool return_to_flag(const Env* e, int a, int32_t out[3]) {
    const Unit& me = e->u[a];
    float fx = e->flag_x - me.x, fy = e->flag_y - me.y;
    float df = sqrtf(fx * fx + fy * fy);
    if (me.oob_ms <= 0 && df < 47.0f) return false;
    /* face away from the enemy only if that also points at the flag; otherwise run at the flag
     * by facing the target and picking the move whose direction is closest to the flag */
    const Unit& en = e->u[e->u[a].target];
    float want = atan2f(fy, fx);
    float base = atan2f(en.y - me.y, en.x - me.x);          /* FC_TARGET facing */
    static const float offs[9] = {0, 0, DUEL_PI, 0.5f * DUEL_PI, -0.5f * DUEL_PI, 0.25f * DUEL_PI,
                                  -0.25f * DUEL_PI, 0.75f * DUEL_PI, -0.75f * DUEL_PI};
    int best = MV_FWD;
    float bd = 1e9f;
    for (int m = 1; m < 9; ++m) {
        float d = fabsf(wrap_pi(base + offs[m] - want));
        if (m == MV_BACK || m == MV_BACK_LEFT || m == MV_BACK_RIGHT) d += 0.3f;   /* backpedal is slow */
        if (d < bd) { bd = d; best = m; }
    }
    out[1] = best;
    out[2] = FC_TARGET;
    return true;
}

struct BotCtx {
    DuelSim* s;
    Env* e;
    int a;
    Ctx c;
    bool usable(int slot) {
        if (slot < 0) return false;
        const DuelClassDef& k = s->r.classes[e->u[a].cls];
        return slot < k.n_slots && try_cast(c, a, k.slots[slot], true) == FAIL_NONE;
    }
};

static bool purge_worthy(const BotCtx& b, int j, bool steal);

static void warrior_bot(BotCtx& b, int32_t out[3]) {
    const Unit& me = b.e->u[b.a];
    const Unit& en = b.e->u[b.e->u[b.a].target];
    float d = unit_dist(me, en);
    out[0] = 0;
    out[1] = d > 3.5f ? MV_FWD : MV_NONE;
    out[2] = FC_TARGET;
    if (me.charging) { out[1] = MV_NONE; return; }
    if (unit_loc(me)) {   /* feared or cowering: Berserker Rage; a long stun: the trinket */
        int br = slot_of(b.s, me.cls, ID_BERSERKER_RAGE, NIDS(ID_BERSERKER_RAGE));
        int tr = slot_of(b.s, me.cls, ID_PVP_TRINKET, NIDS(ID_PVP_TRINKET));
        if (b.usable(br)) { out[0] = br + 1; return; }
        if (max_root_remaining(b.s, me) > 2500 && b.usable(tr)) { out[0] = tr + 1; return; }
        return;
    }
    if (return_to_flag(b.e, b.a, out)) {
        int ch2 = slot_of(b.s, me.cls, ID_CHARGE, NIDS(ID_CHARGE));
        if (b.usable(ch2)) out[0] = ch2 + 1;
        return;
    }
    if ((int64_t)b.e->tick * b.s->cfg.tick_ms < b.s->cfg.countdown_ms) {   /* countdown: sit in charge range */
        out[1] = d > 20.0f ? MV_FWD : (d < 14.0f ? MV_BACK : MV_NONE);
        return;
    }
    int ch = slot_of(b.s, me.cls, ID_CHARGE, NIDS(ID_CHARGE));
    int ms = slot_of(b.s, me.cls, ID_MS, NIDS(ID_MS));
    int rend = slot_of(b.s, me.cls, ID_REND, NIDS(ID_REND));
    int ham = slot_of(b.s, me.cls, ID_HAMSTRING, NIDS(ID_HAMSTRING));
    int op = slot_of(b.s, me.cls, ID_OVERPOWER, NIDS(ID_OVERPOWER));
    if (b.usable(ch)) { out[0] = ch + 1; return; }
    int howl = slot_of(b.s, me.cls, ID_PIERCING_HOWL, NIDS(ID_PIERCING_HOWL));
    if (!in_melee_range(b.c, b.a, b.e->u[b.a].target)) {
        if (d < 10.0f && en.speed_mult >= 1.0f && !(en.state & US_ROOTED) && b.usable(howl)) out[0] = howl + 1;
        return;
    }
    int ex = slot_of(b.s, me.cls, ID_EXECUTE, NIDS(ID_EXECUTE));
    int bs = slot_of(b.s, me.cls, ID_BLADESTORM, NIDS(ID_BLADESTORM));
    int hst = slot_of(b.s, me.cls, ID_HEROIC_STRIKE, NIDS(ID_HEROIC_STRIKE));
    if (b.usable(ex)) { out[0] = ex + 1; return; }
    if (b.usable(op)) { out[0] = op + 1; return; }
    if (me.power >= 40.0f && en.hp > 0.5f * en.max_hp && b.usable(bs)) { out[0] = bs + 1; return; }
    if (me.power >= 70.0f && me.next_swing < 0 && b.usable(hst)) { out[0] = hst + 1; return; }
    const AuraInst* hs = aura_of(b.s, en, ID_HAMSTRING, NIDS(ID_HAMSTRING), b.a);
    if ((!hs || hs->remaining_ms < 3000) && !(en.state & US_ROOTED) && b.usable(ham)) { out[0] = ham + 1; return; }
    if (b.usable(ms)) { out[0] = ms + 1; return; }
    const AuraInst* rd = aura_of(b.s, en, ID_REND, NIDS(ID_REND), b.a);
    if (!rd && b.usable(rend)) { out[0] = rend + 1; return; }
}

static void mage_bot(BotCtx& b, int32_t out[3]) {
    const DuelSim* s = b.s;
    const Unit& me = b.e->u[b.a];
    const Unit& en = b.e->u[b.e->u[b.a].target];
    float d = unit_dist(me, en);
    out[0] = 0;
    out[1] = MV_NONE;
    out[2] = FC_TARGET;
    int fb = slot_of(s, me.cls, ID_FROSTBOLT, NIDS(ID_FROSTBOLT));
    int il = slot_of(s, me.cls, ID_ICE_LANCE, NIDS(ID_ICE_LANCE));
    int nova = slot_of(s, me.cls, ID_FROST_NOVA, NIDS(ID_FROST_NOVA));
    int blink = slot_of(s, me.cls, ID_BLINK, NIDS(ID_BLINK));
    bool en_held = (en.state & (US_ROOTED | US_STUNNED)) != 0;
    bool fof = aura_of(s, me, ID_FOF_BUFF, NIDS(ID_FOF_BUFF), -1) != nullptr;

    if (me.cast_spell >= 0) return;                       /* keep casting */
    int ib = slot_of(s, me.cls, ID_ICE_BLOCK, NIDS(ID_ICE_BLOCK));
    int bar = slot_of(s, me.cls, ID_ICE_BARRIER, NIDS(ID_ICE_BARRIER));
    int df = slot_of(s, me.cls, ID_DEEP_FREEZE, NIDS(ID_DEEP_FREEZE));
    int coc = slot_of(s, me.cls, ID_CONE_OF_COLD, NIDS(ID_CONE_OF_COLD));
    int tr = slot_of(s, me.cls, ID_PVP_TRINKET, NIDS(ID_PVP_TRINKET));
    if (me.state & US_INVULN) {   /* inside Ice Block: leave it once healthy enough or the enemy is held */
        if ((me.hp > 0.4f * me.max_hp || en_held) && b.usable(ib)) out[0] = ib + 1;
        return;
    }
    if (me.hp < 0.2f * me.max_hp && b.usable(ib)) { out[0] = ib + 1; return; }
    if (unit_loc(me)) {
        if (max_root_remaining(s, me) > 2500 && b.usable(tr)) out[0] = tr + 1;
        else if (b.usable(blink)) { out[0] = blink + 1; out[2] = FC_AWAY; }
        return;
    }
    int swe = slot_of(s, me.cls, ID_SUMMON_WATER_ELEMENTAL, NIDS(ID_SUMMON_WATER_ELEMENTAL));
    int frz = slot_of(s, me.cls, ID_FREEZE, NIDS(ID_FREEZE));
    if (!en_held && d < 12.0f && !b.usable(nova) && b.usable(frz)) { out[0] = frz + 1; return; }
    if (b.usable(swe)) { out[0] = swe + 1; return; }
    if (en_held && b.usable(df)) { out[0] = df + 1; return; }
    if (!aura_of(s, me, ID_ICE_BARRIER, NIDS(ID_ICE_BARRIER), -1) && b.usable(bar)) { out[0] = bar + 1; return; }
    int steal = slot_of(s, me.cls, ID_SPELLSTEAL, NIDS(ID_SPELLSTEAL));   /* ABI 11: a shield, Pain Suppression, ... */
    if (steal >= 0 && me.power > 0.3f * me.max_power && purge_worthy(b, b.e->u[b.a].target, true) && b.usable(steal)) {
        out[0] = steal + 1;
        return;
    }
    if (!en_held && d < 9.0f && b.usable(coc) && !b.usable(nova)) { out[0] = coc + 1; return; }
    if (return_to_flag(b.e, b.a, out)) {
        if (!(en.state & (US_ROOTED | US_STUNNED)) && d < 8.5f && b.usable(nova)) out[0] = nova + 1;
        return;
    }
    if (me.state & US_STUNNED) {
        if (b.usable(blink)) { out[0] = blink + 1; out[2] = FC_AWAY; }
        return;
    }
    if ((me.state & US_ROOTED) && d < 8.0f && b.usable(blink)) {
        out[0] = blink + 1;
        out[2] = FC_AWAY;
        return;
    }
    if (!en_held && d < 8.5f && b.usable(nova)) { out[0] = nova + 1; return; }
    if (en_held) {
        int32_t rem = max_root_remaining(s, en);
        if (d < 11.0f) {
            if (fof && d > 6.0f && b.usable(il)) { out[0] = il + 1; out[1] = MV_BACK; return; }
            kite_move(b.e, b.a, out);
            return;
        }
        int32_t ct = 0;
        if (fb >= 0) {
            const DuelClassDef& k = s->r.classes[me.cls];
            ct = (int32_t)((float)s->r.spells[k.slots[fb]].cast_ms / (1.0f + k.spell_haste / 100.0f));
        }
        if (b.usable(fb) && rem > ct + 300) { out[0] = fb + 1; return; }
        if (b.usable(il)) { out[0] = il + 1; return; }
        if (d < 20.0f) kite_move(b.e, b.a, out);   /* far enough: hold position, keep facing */
        return;
    }
    if (d < 7.0f && b.usable(blink) && !b.usable(nova)) {
        float away = atan2f(me.y - en.y, me.x - en.x);
        float lx = me.x + cosf(away) * 20.0f, ly = me.y + sinf(away) * 20.0f;
        float dl = sqrtf((lx - b.e->flag_x) * (lx - b.e->flag_x) + (ly - b.e->flag_y) * (ly - b.e->flag_y));
        kite_move(b.e, b.a, out);
        if (dl < 40.0f) {
            out[0] = blink + 1;
            out[1] = MV_FWD;                 /* blink goes along the facing (away) */
            out[2] = FC_AWAY;
        }
        return;
    }
    if (d < 14.0f || en.charging) {
        if (fof && b.usable(il)) { out[0] = il + 1; out[1] = MV_BACK; return; }
        kite_move(b.e, b.a, out);
        return;
    }
    if (b.usable(fb)) { out[0] = fb + 1; return; }
    if (fof && b.usable(il)) { out[0] = il + 1; return; }
    if (d > 30.0f) { out[1] = MV_FWD; return; }    /* walk back into Frostbolt range */
    if (d > 25.0f) return;
    kite_move(b.e, b.a, out);
}

/* Subtlety-style rogue: stealth in the countdown, open with Cheap Shot (Garrote on casters), build
 * with Hemorrhage (Backstab from behind), Kidney Shot at 4-5 points, Eviscerate; Kick casts, Evasion /
 * Cloak / Vanish when in trouble, trinket out of long CC. */
static void rogue_bot(BotCtx& b, int32_t out[3]) {
    const DuelSim* s = b.s;
    const Unit& me = b.e->u[b.a];
    const Unit& en = b.e->u[b.e->u[b.a].target];
    float d = unit_dist(me, en);
    out[0] = 0;
    out[1] = d > 2.5f ? MV_FWD : MV_NONE;
    out[2] = FC_TARGET;
#define RS(name) slot_of(s, me.cls, ID_##name, NIDS(ID_##name))
    int stl = RS(STEALTH), cs = RS(CHEAP_SHOT), gar = RS(GARROTE), amb = RS(AMBUSH), hemo = RS(HEMORRHAGE);
    int ss = RS(SINISTER), bst = RS(BACKSTAB), ks = RS(KIDNEY), evi = RS(EVISCERATE), kick = RS(KICK);
    int eva = RS(EVASION), spr = RS(SPRINT), van = RS(VANISH), cos = RS(CLOAK), step = RS(SHADOWSTEP);
    int blind = RS(BLIND), tr = RS(PVP_TRINKET), prem = RS(PREMEDITATION);
#undef RS
    bool stealthed = (me.state & US_STEALTHED) != 0;
    bool en_cc = (en.state & (US_STUNNED | US_CONFUSED | US_FEARED)) != 0;
    if (unit_loc(me)) {
        if (max_root_remaining(s, me) > 2000 && b.usable(tr)) out[0] = tr + 1;
        return;
    }
    if (return_to_flag(b.e, b.a, out)) return;
    if ((int64_t)b.e->tick * s->cfg.tick_ms < s->cfg.countdown_ms) {
        out[1] = MV_NONE;
        if (!stealthed && b.usable(stl)) out[0] = stl + 1;
        return;
    }
    if (!stealthed && !in_combat(b.c, me) && b.usable(stl)) { out[0] = stl + 1; return; }
    if (en.cast_spell >= 0 && b.usable(kick)) { out[0] = kick + 1; return; }
    if (en.cast_spell >= 0 && SP_OF(s, en.cast_spell).defense == DEF_MAGIC && b.usable(cos)) { out[0] = cos + 1; return; }
    if (me.hp < 0.35f * me.max_hp) {
        if (b.usable(van)) { out[0] = van + 1; return; }
        if (d < 6.0f && b.usable(eva)) { out[0] = eva + 1; return; }
        if (d < 10.0f && !en_cc && b.usable(blind)) { out[0] = blind + 1; return; }
    }
    if (d > 12.0f && b.usable(step)) { out[0] = step + 1; return; }
    if (d > 15.0f && b.usable(spr)) { out[0] = spr + 1; return; }
    if (stealthed) {
        out[1] = d > 1.5f ? MV_FWD : MV_NONE;
        if (me.combo == 0 && b.usable(prem)) { out[0] = prem + 1; return; }
        bool caster = K_OF(s, en).power_type == POWER_MANA;
        if (caster && b.usable(gar)) { out[0] = gar + 1; return; }
        if (b.usable(cs)) { out[0] = cs + 1; return; }
        if (b.usable(amb)) { out[0] = amb + 1; return; }
        return;
    }
    if (me.combo >= 4 && !en_cc && b.usable(ks)) { out[0] = ks + 1; return; }
    if (me.combo >= 5 && b.usable(evi)) { out[0] = evi + 1; return; }
    if (b.usable(bst)) { out[0] = bst + 1; return; }
    if (b.usable(hemo)) { out[0] = hemo + 1; return; }
    if (b.usable(ss)) { out[0] = ss + 1; return; }
    if (d < 3.5f) out[1] = MV_LEFT;   /* drift around the target, sometimes behind it */
}

static void random_bot(BotCtx& b, int32_t out[3]) {
    uint8_t mask[DUEL_MASK_DIM];
    write_mask(b.s, b.e, b.a, mask);
    int cands[DUEL_MASK_DIM];
    int n = 0;
    for (int j = 1; j < DUEL_MASK_DIM; ++j)
        if (mask[j]) cands[n++] = j;
    out[0] = (n > 0 && rng_u01(b.e) < 0.5f) ? cands[rng_int(b.e, 0, n - 1)] : 0;
    out[1] = rng_int(b.e, 0, DUEL_N_MOVE - 1);
    out[2] = rng_int(b.e, 0, DUEL_N_FACE - 1);
}

/* ---- arena team play (ABI 9) ---------------------------------------------------------------------------------
 * A scripted team kills one enemy at a time. The focus is the living enemy the team sees with the lowest health
 * fraction; it stays the focus until it dies, the whole team loses sight of it, it turns immune (Ice Block) or it is
 * under a crowd control that damage would break (no one hits its own team's sheep), or another enemy falls 25
 * points of health below it. A member that cannot select the focus takes the weakest enemy it sees. The other enemies
 * are off-targets for crowd control: the mage polymorphs one when no enemy is on it, the rogue saps one that is out of
 * combat and blinds one that is beating on a teammate, the warrior makes such a one cower; every member interrupts an
 * enemy cast in reach. Bots see the whole state (they are fixtures), but they select only what target_selectable
 * allows and cast only what try_cast allows on that target, and act through apply_decision like the agents. */
static float hp_of(const Unit& u) { return u.max_hp > 0.0f ? u.hp / u.max_hp : 0.0f; }

static bool team_sees(const BotCtx& b, int j) {
    const Env* e = b.e;
    for (int k = 0; k < e->n_units; ++k)
        if (e->u[k].team == e->u[b.a].team && unit_alive(e->u[k]) && can_see(b.c, k, j)) return true;
    return false;
}

/* under a crowd control that any damage breaks (Polymorph, Sap, Blind, Gouge, the cower) */
static bool breakable_cc(const DuelSim* s, const Unit& t) {
    for (int i = 0; i < t.n_auras; ++i) {
        if (t.auras[i].def < 0) continue;
        const DuelAuraDef& ad = s->r.auras[t.auras[i].def];
        if ((ad.flags & AF_BREAK_ON_DAMAGE) && (ad.flags & AF_DEBUFF) && ad.break_threshold <= 0.0f &&
            (ad.mechanic & DUEL_CC_MECH_MASK))
            return true;
    }
    return false;
}

/* the spell's crowd control would be immune or last a quarter at best (diminishing returns level 2+) */
static bool cc_poor(const BotCtx& b, const Unit& t, int slot) {
    const DuelSpellDef& sd = b.s->r.spells[b.s->r.classes[b.e->u[b.a].cls].slots[slot]];
    for (int k = 0; k < sd.n_effects; ++k) {
        const DuelEffectDef& ef = sd.effects[k];
        bool on_foe = ef.target == TGT_ENEMY || ef.target == TGT_ENEMY_AOE || ef.target == TGT_ENEMY_AOE_OTHER;
        if (ef.type != EFF_APPLY_AURA || !on_foe || ef.aura < 0) continue;
        const DuelAuraDef& ad = b.s->r.auras[ef.aura];
        if (ad.mechanic & t.immune_mech) return true;
        int g = ad.dr_group;
        if (g < 0 || g >= DUEL_N_DR) continue;
        int lvl = t.dr_level[g];
        bool active = false;
        for (int i = 0; i < t.n_auras && !active; ++i)
            active = t.auras[i].def >= 0 && b.s->r.auras[t.auras[i].def].dr_group == g;
        if (!active && (int64_t)(b.e->tick - t.dr_removed_tick[g]) * b.s->cfg.tick_ms > (int64_t)b.s->r.g.dr_reset_ms)
            lvl = 0;
        if (lvl >= 2) return true;
    }
    return false;
}

static int team_focus(BotCtx& b) {
    Env* e = b.e;
    const Unit& me = e->u[b.a];
    auto ok = [&](int j) {
        return j >= 0 && j < e->n_units && is_enemy(e, b.a, j) && unit_alive(e->u[j]) && !(e->u[j].state & US_INVULN) &&
               !e->u[j].match_immune && !breakable_cc(b.s, e->u[j]) && team_sees(b, j);   /* ABI 14: unkillable */
    };
    int best = -1;
    float bh = 2.0f;
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {   /* frame order: ties never depend on the env slot */
        int j = me.tslot[t];
        if (!ok(j)) continue;
        float h = hp_of(e->u[j]);
        if (h < bh) { bh = h; best = j; }
    }
    int f = e->bot_focus[me.team];
    if (ok(f) && !(best >= 0 && bh < hp_of(e->u[f]) - 0.25f)) return f;
    e->bot_focus[me.team] = best;
    return best;
}

/* the bot's target: the team focus, else the weakest enemy it can select (one it sees before one it does not) */
static int arena_pick(BotCtx& b, int& focus) {
    Env* e = b.e;
    const Unit& me = e->u[b.a];
    focus = team_focus(b);
    if (focus >= 0 && target_selectable(b.c, b.a, focus)) return focus;
    int best = -1;
    float score = 1e9f;
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
        int j = me.tslot[t];
        if (j < 0 || !target_selectable(b.c, b.a, j)) continue;
        const Unit& o = e->u[j];
        float sc = (can_see(b.c, b.a, j) ? 0.0f : 100.0f) + (breakable_cc(b.s, o) ? 50.0f : 0.0f) + hp_of(o) * 10.0f
                 + unit_dist(me, o) * 0.01f + (o.match_immune ? 200.0f : 0.0f);   /* ABI 14: the last choice */
        if (sc < score) { score = sc; best = j; }
    }
    return best;
}

/* press class slot `slot` at enemy j if it can select j and cast it there: the decision switches the target to j */
static bool cast_at(BotCtx& b, int j, int slot, int32_t out[DUEL_N_ACT_ARENA]) {
    if (slot < 0 || j < 0 || !target_selectable(b.c, b.a, j)) return false;
    Unit& me = b.e->u[b.a];
    int keep = me.target;
    me.target = j;
    if (!b.usable(slot)) { me.target = keep; return false; }
    out[0] = slot + 1;
    out[1] = MV_NONE;
    out[2] = FC_TARGET;
    out[3] = target_slot_of(b.e, b.a, j);
    return true;
}

/* an enemy on one of my team: casting, or in melee reach of the teammate it targets */
static bool threatens(const BotCtx& b, const Unit& o) {
    const Env* e = b.e;
    if (o.target < 0 || o.target >= e->n_units || e->u[o.target].team != e->u[b.a].team) return false;
    return o.cast_spell >= 0 || unit_dist(o, e->u[o.target]) < 6.0f;
}

static bool is_healer(const DuelSim* s, const Unit& u) { return s->r.classes[u.cls].healer != 0; }

/* the first living unit of the given side in my frame that is a healer (-1 none): enemies (slots 0-2) or allies (4-5) */
static int frame_healer(const BotCtx& b, bool enemy) {
    const Unit& me = b.e->u[b.a];
    for (int t = enemy ? 0 : DUEL_SLOT_ALLY0; t < (enemy ? DUEL_N_ENEMY_SLOTS : DUEL_N_TARGETS); ++t) {
        int j = me.tslot[t];
        if (j >= 0 && unit_alive(b.e->u[j]) && is_healer(b.s, b.e->u[j])) return j;
    }
    return -1;
}

/* a beneficial Magic aura worth a Spellsteal or an offensive Dispel Magic (Power Word: Shield, Pain Suppression, Power
 * Infusion, Fear Ward, Renew, Divine Aegis; Ice Barrier, Icy Veins, Mana Shield, Fingers of Frost, Brain Freeze) that
 * the roll does not refuse outright */
static bool purge_worthy(const BotCtx& b, int j, bool steal) {
    const Unit& t = b.e->u[j];
    for (int i = 0; i < t.n_auras; ++i) {
        if (t.auras[i].def < 0) continue;
        const DuelAuraDef& ad = b.s->r.auras[t.auras[i].def];
        if ((ad.flags & (AF_DEBUFF | AF_HIDDEN)) || ad.dispel != DISPEL_MAGIC || ad.duration_ms <= 0) continue;
        if (steal && (ad.flags & AF_NO_STEAL)) continue;
        if (dispel_chance(b.c, j, i, true) < 30) continue;
        bool big = false;
        for (int k = 0; k < ad.n_effects; ++k) {
            int ty = ad.effects[k].type;
            if (((ty == AE_ABSORB || ty == AE_MANA_SHIELD) && t.auras[i].amount[k] >= 2500.0f) ||
                ty == AE_DISPEL_RESIST || ty == AE_MECHANIC_IMMUNITY ||
                (ty == AE_MOD_CAST_SPEED_PCT && t.auras[i].remaining_ms > 5000) ||
                (!steal && (ty == AE_PERIODIC_HEAL || ty == AE_FOF || ty == AE_INSTANT_SPELL)))
                big = true;
        }
        if (big) return true;
    }
    return false;
}

static bool team_play(BotCtx& b, int bot, int focus, int32_t out[DUEL_N_ACT_ARENA]) {
    const DuelSim* s = b.s;
    Env* e = b.e;
    const Unit& me = e->u[b.a];
    if (unit_loc(me) || me.charging || me.cast_spell >= 0) return false;
    if ((int64_t)e->tick * s->cfg.tick_ms < s->cfg.countdown_ms) return false;   /* the preparation */
#define TS(name) slot_of(s, me.cls, ID_##name, NIDS(ID_##name))
    int kick = bot == BOT_MAGE ? TS(COUNTERSPELL) : bot == BOT_ROGUE ? TS(KICK) : bot == BOT_WARRIOR ? TS(PUMMEL) : -1;
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS && kick >= 0; ++t) {   /* any enemy's interruptible cast in reach */
        int j = me.tslot[t];
        if (j < 0 || !unit_alive(e->u[j])) continue;
        int cs = e->u[j].cast_spell;
        if (cs >= 0 && (s->r.spells[cs].flags2 & SF2_PREV_SILENCE) && cast_at(b, j, kick, out)) return true;
    }
    /* ABI 11, healers in the game: peel for my own healer (crowd control on an enemy in melee of it or casting at it),
     * then control the enemy healer when it is not the kill target; the mage steals its buffs */
    const int my_healer = frame_healer(b, false), en_healer = frame_healer(b, true);
    auto free_cc = [&](int j) {
        const Unit& o = e->u[j];
        return j >= 0 && unit_alive(o) && can_see(b.c, b.a, j) && !breakable_cc(s, o) &&
               !(o.state & (US_STUNNED | US_CONFUSED | US_FEARED | US_INVULN));
    };
    if (my_healer >= 0) {
        const Unit& h = e->u[my_healer];
        for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
            int j = me.tslot[t];
            if (j < 0 || !free_cc(j)) continue;
            const Unit& o = e->u[j];
            bool on_healer = o.target == my_healer && (o.cast_spell >= 0 || unit_dist(o, h) < 6.0f);
            if (!on_healer || j == focus) continue;
            if (bot == BOT_MAGE) {
                int nova = TS(FROST_NOVA), poly = TS(POLYMORPH);
                if (unit_dist(me, o) < 9.0f && !(o.state & US_ROOTED) && !cc_poor(b, o, nova) && cast_at(b, j, nova, out))
                    return true;
                if (!cc_poor(b, o, poly) && cast_at(b, j, poly, out)) return true;
            } else if (bot == BOT_ROGUE) {
                int blind = TS(BLIND), gouge = TS(GOUGE);
                if (!cc_poor(b, o, gouge) && cast_at(b, j, gouge, out)) return true;
                if (!cc_poor(b, o, blind) && cast_at(b, j, blind, out)) return true;
            } else if (bot == BOT_WARRIOR) {
                int shout = TS(INTIMIDATING_SHOUT), ham = TS(HAMSTRING);
                if (!cc_poor(b, o, shout) && cast_at(b, j, shout, out)) return true;
                if (!aura_of(s, o, ID_HAMSTRING_AURA, NIDS(ID_HAMSTRING_AURA), -1) && cast_at(b, j, ham, out)) return true;
            }
        }
    }
    if (bot == BOT_MAGE && me.power > 0.3f * me.max_power) {   /* Spellsteal a shield, Pain Suppression, Power Infusion ... */
        int ss = TS(SPELLSTEAL);
        for (int t = 0; t < DUEL_N_ENEMY_SLOTS && ss >= 0; ++t) {
            int j = me.tslot[t];
            if (j >= 0 && unit_alive(e->u[j]) && purge_worthy(b, j, true) && cast_at(b, j, ss, out)) return true;
        }
    }
    if (en_healer >= 0 && en_healer != focus && free_cc(en_healer)) {
        const Unit& h = e->u[en_healer];
        bool go = focus >= 0 && hp_of(e->u[focus]) < 0.6f;   /* the kill is on: lock the healer out */
        if (bot == BOT_MAGE) {
            int poly = TS(POLYMORPH);
            bool up = false;
            for (int j = 0; j < e->n_units && !up; ++j)
                up = is_enemy(e, b.a, j) && aura_of(s, e->u[j], ID_POLYMORPH, NIDS(ID_POLYMORPH), b.a) != nullptr;
            if (!up && !cc_poor(b, h, poly) && cast_at(b, en_healer, poly, out)) return true;
        } else if (bot == BOT_ROGUE) {
            int sap = TS(SAP), blind = TS(BLIND);
            bool stealthed = (me.state & US_STEALTHED) != 0;
            if (stealthed && !in_combat(b.c, h) && !cc_poor(b, h, sap) && cast_at(b, en_healer, sap, out)) return true;
            if (!stealthed && (go || h.cast_spell >= 0) && !cc_poor(b, h, blind) && cast_at(b, en_healer, blind, out))
                return true;
        } else if (bot == BOT_WARRIOR) {
            int shout = TS(INTIMIDATING_SHOUT);
            if (go && !cc_poor(b, h, shout) && cast_at(b, en_healer, shout, out)) return true;
        }
    }
    int foes = 0;
    float near = 1e9f;
    for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
        int j = me.tslot[t];
        if (j < 0 || !unit_alive(e->u[j])) continue;
        ++foes;
        near = fminf(near, unit_dist(me, e->u[j]));
    }
    if (focus < 0 || foes < 2) return false;   /* crowd control on a second enemy only */
    auto off = [&](int j) {
        const Unit& o = e->u[j];
        return j >= 0 && j != focus && unit_alive(o) && can_see(b.c, b.a, j) && !breakable_cc(s, o) &&
               !(o.state & (US_STUNNED | US_CONFUSED | US_FEARED | US_INVULN));
    };
    if (bot == BOT_MAGE) {
        int poly = TS(POLYMORPH);
        bool up = false;   /* one sheep at a time (a second cast would only move it) */
        for (int j = 0; j < e->n_units && poly >= 0 && !up; ++j)
            up = is_enemy(e, b.a, j) && aura_of(s, e->u[j], ID_POLYMORPH, NIDS(ID_POLYMORPH), b.a) != nullptr;
        if (poly >= 0 && !up && near > 8.0f)
            for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
                int j = me.tslot[t];
                if (j >= 0 && off(j) && !cc_poor(b, e->u[j], poly) && cast_at(b, j, poly, out)) return true;
            }
    } else if (bot == BOT_ROGUE) {
        int sap = TS(SAP), blind = TS(BLIND);
        bool stealthed = (me.state & US_STEALTHED) != 0;
        for (int t = 0; t < DUEL_N_ENEMY_SLOTS; ++t) {
            int j = me.tslot[t];
            if (j < 0 || !off(j) || cc_poor(b, e->u[j], stealthed ? sap : blind)) continue;
            if (stealthed && !in_combat(b.c, e->u[j]) && cast_at(b, j, sap, out)) return true;
            if (!stealthed && threatens(b, e->u[j]) && cast_at(b, j, blind, out)) return true;
        }
    } else if (bot == BOT_WARRIOR) {
        int shout = TS(INTIMIDATING_SHOUT);
        for (int t = 0; t < DUEL_N_ENEMY_SLOTS && shout >= 0; ++t) {
            int j = me.tslot[t];
            if (j >= 0 && off(j) && threatens(b, e->u[j]) && !cc_poor(b, e->u[j], shout) && cast_at(b, j, shout, out))
                return true;
        }
    }
#undef TS
    return false;
}

/* a random agent through the agents' path: a random selectable target slot, then (half of the time) a random
 * ability allowed by that slot's mask row, a random move and facing */
static void random_bot_arena(BotCtx& b, int32_t out[DUEL_N_ACT_ARENA]) {
    uint8_t m[DUEL_N_TARGETS * DUEL_MASK_DIM];
    write_masks(b.s, b.e, b.a, m);
    int rows[DUEL_N_TARGETS], nr = 0;
    for (int t = 0; t < DUEL_N_TARGETS; ++t)
        if (m[t * DUEL_MASK_DIM]) rows[nr++] = t;
    int t = nr > 0 ? rows[rng_int(b.e, 0, nr - 1)] : DUEL_SLOT_SELF;
    const uint8_t* row = m + (size_t)t * DUEL_MASK_DIM;
    int cands[DUEL_MASK_DIM];
    int n = 0;
    for (int j = 1; j < DUEL_MASK_DIM; ++j)
        if (row[j]) cands[n++] = j;
    out[0] = (n > 0 && rng_u01(b.e) < 0.5f) ? cands[rng_int(b.e, 0, n - 1)] : 0;
    out[1] = rng_int(b.e, 0, DUEL_N_MOVE - 1);
    out[2] = rng_int(b.e, 0, DUEL_N_FACE - 1);
    out[3] = t;
}

/* ---- the scripted Discipline priest (ABI 11) -------------------------------------------------------------------------
 * A healer for evaluation and the bot share of training. It acts through the same gate as the agents (try_cast on the
 * chosen target, apply_decision), in this order:
 *  - out of a long stun / fear / Polymorph with the PvP trinket while a teammate (or itself) is low;
 *  - Desperate Prayer under 40 %; Pain Suppression on a teammate under 35 %;
 *  - Dispel Magic a hard crowd control off a teammate (Polymorph, Deep Freeze, a fear, a silence on a caster, a root on
 *    a melee teammate);
 *  - Shadow Word: Death just before an enemy Polymorph on it lands (the backlash tick breaks the sheep);
 *  - Psychic Scream when two enemies, or one melee enemy, are within reach (not immune, fear DR fresh);
 *  - Power Word: Shield the teammate being hit (no Weakened Soul); Inner Focus before a heal under 40 %; Penance or Flash
 *    Heal the weakest teammate under 70 %; Renew under 90 %;
 *  - Mass Dispel an Ice-Blocked enemy; Dispel Magic a valuable buff off an enemy;
 *  - Fear Ward on a teammate against a warrior or a priest; Power Infusion on the DPS partner during a go; Shadowfiend
 *    under 60 % mana;
 *  - damage on the team's kill target: Shadow Word: Pain, Holy Fire, Penance, Smite, Shadow Word: Death to finish.
 * It walks to a teammate it cannot see or reach and steps away from a melee enemy when nothing is urgent. In a duel it
 * plays the same rules with itself as the only teammate (a duel has no target choice: friendly spells go on itself). */
static bool press_at(BotCtx& b, int j, int slot, int32_t out[DUEL_N_ACT_ARENA]) {
    if (slot < 0 || j < 0) return false;
    if (b.e->arena) return cast_at(b, j, slot, out);
    const Unit& me = b.e->u[b.a];
    const DuelSpellDef& sd = b.s->r.spells[b.s->r.classes[me.cls].slots[slot]];
    const bool friendly = (sd.flags2 & SF2_FRIENDLY) != 0;
    if (j == b.a) {
        if (!friendly && !(sd.flags & SF_NO_TARGET)) return false;
    } else if (j != me.target || friendly) {
        return false;
    }
    if (!b.usable(slot)) return false;
    out[0] = slot + 1;
    out[1] = MV_NONE;
    out[2] = FC_TARGET;
    return true;
}

/* how badly a teammate needs a Dispel Magic: 3 a hard crowd control, 2 a silence on a caster or a root on a melee unit */
static int dispel_need(const DuelSim* s, const Unit& t) {
    int best = 0;
    const DuelClassDef& k = s->r.classes[t.cls];
    for (int i = 0; i < t.n_auras; ++i) {
        if (t.auras[i].def < 0) continue;
        const DuelAuraDef& ad = s->r.auras[t.auras[i].def];
        if (!(ad.flags & AF_DEBUFF) || (ad.flags & AF_HIDDEN) || ad.dispel != DISPEL_MAGIC) continue;
        int pr = 0;
        if (ad.mechanic & (MECH_POLYMORPH | MECH_STUN | MECH_FEAR | MECH_HORROR | MECH_SLEEP | MECH_DISORIENT)) pr = 3;
        else if ((ad.mechanic & MECH_SILENCE) && k.power_type == POWER_MANA) pr = 2;
        else if ((ad.mechanic & MECH_ROOT) && k.autoattack) pr = 2;
        if (pr > best) best = pr;
    }
    return best;
}

static int32_t cc_left(const DuelSim* s, const Unit& u) {
    int32_t best = 0;
    for (int i = 0; i < u.n_auras; ++i) {
        if (u.auras[i].def < 0) continue;
        const DuelAuraDef& ad = s->r.auras[u.auras[i].def];
        bool cc = false;
        for (int k = 0; k < ad.n_effects; ++k) {
            int ty = ad.effects[k].type;
            if (ty == AE_STUN || ty == AE_FEAR || ty == AE_CONFUSE) cc = true;
        }
        if (cc && (ad.flags & AF_DEBUFF) && u.auras[i].remaining_ms > best) best = u.auras[i].remaining_ms;
    }
    return best;
}

static void priest_bot(BotCtx& b, int32_t out[DUEL_N_ACT_ARENA]) {
    DuelSim* s = b.s;
    Env* e = b.e;
    Unit& me = e->u[b.a];
    out[0] = 0;
    out[1] = MV_NONE;
    out[2] = FC_TARGET;
#define PS(name) slot_of(s, me.cls, ID_##name, NIDS(ID_##name))
    const int pws = PS(PWS), pen = PS(PENANCE), fh = PS(FLASH_HEAL), renew = PS(RENEW), dp = PS(DESPERATE_PRAYER);
    const int sup = PS(PAIN_SUPPRESSION), pi = PS(POWER_INFUSION), inf = PS(INNER_FOCUS), smite = PS(SMITE);
    const int hf = PS(HOLY_FIRE), swp = PS(SWP), fw = PS(FEAR_WARD), scream = PS(PSYCHIC_SCREAM), dm = PS(DISPEL_MAGIC);
    const int md = PS(MASS_DISPEL), fiend = PS(SHADOWFIEND), swd = PS(SWD), tr = PS(PVP_TRINKET);
    const int torrent = PS(ARCANE_TORRENT);
#undef PS
    int fr[DUEL_MAX_UNITS], nf = 0, en[DUEL_MAX_UNITS], ne = 0;
    for (int t = 0; t < DUEL_N_TARGETS; ++t) {   /* frame order: no env-slot bias */
        int j = e->arena ? me.tslot[t] : (t == DUEL_SLOT_SELF ? b.a : (t == 0 ? 1 - b.a : -1));
        if (j < 0 || !unit_alive(e->u[j])) continue;
        if (is_enemy(e, b.a, j)) en[ne++] = j;
        else fr[nf++] = j;
    }
    const bool prep = (int64_t)e->tick * s->cfg.tick_ms < s->cfg.countdown_ms;
    int low = -1;                                 /* the weakest teammate (itself included) */
    for (int q = 0; q < nf; ++q)
        if (low < 0 || hp_of(e->u[fr[q]]) < hp_of(e->u[low])) low = fr[q];
    const float low_hp = low >= 0 ? hp_of(e->u[low]) : 1.0f;
    if (me.cast_spell >= 0) return;               /* keep casting (the Penance channel too) */
    if (!e->arena && me.oob_ms > 0 && return_to_flag(e, b.a, out)) return;   /* the duel's flee timer runs */
    if (unit_loc(me)) {
        if (cc_left(s, me) > 2500 && (low_hp < 0.5f || hp_of(me) < 0.6f)) press_at(b, b.a, tr, out);
        return;
    }
    int foe_wr = 0;                               /* a warrior or a priest on the other side: Fear Ward */
    for (int q = 0; q < ne; ++q) {
        int cid = s->r.classes[e->u[en[q]].cls].class_id;
        if (cid == CLASS_WARRIOR || cid == CLASS_PRIEST) foe_wr = 1;
    }
    if (prep) {                                   /* the gates: a 3 min Fear Ward outlasts the purge */
        if (foe_wr)
            for (int q = 0; q < nf; ++q) {
                int j = fr[q];
                if (j != b.a && aura_of(s, e->u[j], ID_FEAR_WARD_AURA, NIDS(ID_FEAR_WARD_AURA), -1)) continue;
                if (j == b.a && nf > 1) continue;
                if (press_at(b, j, fw, out)) return;
            }
        return;
    }
    /* being hit: its health fell over the last second, or an enemy in melee targets it */
    auto hit_now = [&](int j) {
        const Unit& u = e->u[j];
        int idx = e->n_decisions - decisions_in_ms(s->cfg, 1000);   /* ABI 16: one second of game time */
        if (idx < 0) idx = 0;
        if (hp_of(u) < u.hp_hist[idx % DUEL_HP_HIST] - 0.02f) return true;
        for (int q = 0; q < ne; ++q) {
            const Unit& o = e->u[en[q]];
            if (o.target == j && (o.cast_spell >= 0 || unit_dist(o, u) < 6.0f)) return true;
        }
        return false;
    };
    if (hp_of(me) < 0.4f && press_at(b, b.a, dp, out)) return;
    if (low >= 0 && low_hp < 0.35f && !aura_of(s, e->u[low], ID_PAIN_SUPPRESSION, NIDS(ID_PAIN_SUPPRESSION), -1) &&
        press_at(b, low, sup, out)) return;
    {   /* the worst crowd control on a teammate */
        int best = -1, need = 0;
        for (int q = 0; q < nf; ++q) {
            int n = dispel_need(s, e->u[fr[q]]);
            if (n > need) { need = n; best = fr[q]; }
        }
        if (best >= 0 && need >= 2 && press_at(b, best, dm, out)) return;
    }
    /* an enemy Polymorph about to land on it: Shadow Word: Death now, the backlash tick in 1 s breaks the sheep */
    for (int q = 0; q < ne && swd >= 0; ++q) {
        const Unit& o = e->u[en[q]];
        if (o.cast_spell < 0 || o.cast_target != b.a || o.cast_remaining_ms > 1000) continue;
        bool poly = false;
        const DuelSpellDef& cs = s->r.spells[o.cast_spell];
        for (int k = 0; k < cs.n_effects; ++k)
            if (cs.effects[k].type == EFF_APPLY_AURA && cs.effects[k].aura >= 0 &&
                (s->r.auras[cs.effects[k].aura].mechanic & (MECH_POLYMORPH | MECH_FEAR | MECH_DISORIENT)) &&
                (s->r.auras[cs.effects[k].aura].flags & AF_BREAK_ON_DAMAGE))
                poly = true;
        if (!poly) continue;
        for (int r = 0; r < ne; ++r)   /* the caster itself only late: the hit pushes its cast back 500 ms */
            if ((en[r] != en[q] || o.cast_remaining_ms <= 450) && press_at(b, en[r], swd, out)) return;
    }
    {   /* Psychic Scream: two enemies, or a melee one, in reach and not already controlled or immune */
        int n = 0, melee = 0;
        for (int q = 0; q < ne && scream >= 0; ++q) {
            const Unit& o = e->u[en[q]];
            if (unit_dist(me, o) > 7.5f || breakable_cc(s, o) || (o.immune_mech & MECH_FEAR) ||
                (o.state & (US_STUNNED | US_FEARED | US_CONFUSED | US_INVULN)) || cc_poor(b, o, scream))
                continue;
            ++n;
            if (s->r.classes[o.cls].autoattack) ++melee;
        }
        if ((n >= 2 || melee >= 1) && press_at(b, b.a, scream, out)) return;
    }
    for (int q = 0; q < ne && torrent >= 0; ++q) {   /* Arcane Torrent: silence an enemy cast within 8 yd */
        const Unit& o = e->u[en[q]];
        if (o.cast_spell >= 0 && (s->r.spells[o.cast_spell].flags2 & SF2_PREV_SILENCE) && unit_dist(me, o) < 7.5f &&
            press_at(b, b.a, torrent, out))
            return;
    }
    {   /* Power Word: Shield the weakest teammate being hit */
        int best = -1;
        for (int q = 0; q < nf; ++q) {
            int j = fr[q];
            const Unit& u = e->u[j];
            if (aura_of(s, u, ID_WEAKENED_SOUL, NIDS(ID_WEAKENED_SOUL), -1) || aura_of(s, u, ID_PWS_AURA, NIDS(ID_PWS_AURA), -1))
                continue;
            if (!hit_now(j) && hp_of(u) > 0.8f) continue;
            if (best < 0 || hp_of(u) < hp_of(e->u[best])) best = j;
        }
        if (best >= 0 && press_at(b, best, pws, out)) return;
    }
    if (low >= 0 && low_hp < 0.7f) {
        if (low_hp < 0.4f && !aura_of(s, me, ID_INNER_FOCUS, NIDS(ID_INNER_FOCUS), -1) && press_at(b, b.a, inf, out)) return;
        if (press_at(b, low, pen, out)) return;
        if (press_at(b, low, fh, out)) return;
    }
    if (low >= 0 && low_hp < 0.9f && !aura_of(s, e->u[low], ID_RENEW, NIDS(ID_RENEW), b.a) && press_at(b, low, renew, out))
        return;
    if (low_hp > 0.4f) {   /* offensive dispels while nobody is in danger */
        for (int q = 0; q < ne; ++q)
            if ((e->u[en[q]].state & US_INVULN) && press_at(b, en[q], md, out)) return;
        for (int q = 0; q < ne; ++q)
            if (purge_worthy(b, en[q], false) && press_at(b, en[q], dm, out)) return;
    }
    if (foe_wr)
        for (int q = 0; q < nf; ++q) {
            int j = fr[q];
            if (aura_of(s, e->u[j], ID_FEAR_WARD_AURA, NIDS(ID_FEAR_WARD_AURA), -1)) continue;
            if (j == b.a && nf > 1) continue;
            if (press_at(b, j, fw, out)) return;
        }
    int focus = e->arena ? team_focus(b) : me.target;
    if (focus >= 0 && hp_of(e->u[focus]) < 0.6f)   /* a go: Power Infusion on a damage dealer */
        for (int q = 0; q < nf; ++q) {
            int j = fr[q];
            if (j == b.a || is_healer(s, e->u[j]) || aura_of(s, e->u[j], ID_POWER_INFUSION, NIDS(ID_POWER_INFUSION), -1)) continue;
            if (press_at(b, j, pi, out)) return;
        }
    if (me.max_power > 0.0f && me.power < 0.6f * me.max_power && in_combat(b.c, me))
        for (int q = 0; q < ne; ++q)
            if (press_at(b, focus >= 0 ? focus : en[q], fiend, out)) return;
    /* step away from a melee enemy on it, toward a teammate it cannot see or reach */
    if (e->arena)
        for (int q = 0; q < nf; ++q) {
            int j = fr[q];
            if (j == b.a) continue;
            const Unit& u = e->u[j];
            bool blocked = !in_los(e, me.x, me.y, u.x, u.y);
            if (blocked || unit_dist(me, u) > 36.0f) {
                if (target_selectable(b.c, b.a, j)) {
                    me.target = j;
                    out[1] = blocked ? ((me.frame & 1) ? MV_FWD_RIGHT : MV_FWD_LEFT) : MV_FWD;   /* around the pillar */
                    out[2] = FC_TARGET;
                    out[3] = target_slot_of(e, b.a, j);
                    return;
                }
            }
        }
    if (!e->arena && return_to_flag(e, b.a, out)) return;   /* a duel: back inside the flag's area */
    for (int q = 0; q < ne; ++q) {
        const Unit& o = e->u[en[q]];
        if (s->r.classes[o.cls].autoattack && o.target == b.a && unit_dist(me, o) < 5.0f && !unit_loc(o) && low_hp > 0.5f) {
            if (e->arena) {
                me.target = en[q];
                out[3] = target_slot_of(e, b.a, en[q]);
                out[1] = MV_FWD;
                out[2] = FC_AWAY;
            } else {
                kite_move(e, b.a, out);   /* away, but inside the duel area */
            }
            return;
        }
    }
    /* damage on the kill target (or the nearest enemy) */
    int tgt = focus;
    if (tgt < 0 || !target_selectable(b.c, b.a, tgt))
        for (int q = 0; q < ne; ++q)
            if (tgt < 0 || unit_dist(me, e->u[en[q]]) < unit_dist(me, e->u[tgt])) tgt = en[q];
    if (tgt < 0) return;
    const Unit& t = e->u[tgt];
    if (breakable_cc(s, t) || (t.state & US_INVULN) || t.match_immune) return;
    if (hp_of(t) < 0.25f && press_at(b, tgt, swd, out)) return;
    if (!aura_of(s, t, ID_SWP, NIDS(ID_SWP), b.a) && press_at(b, tgt, swp, out)) return;
    if (press_at(b, tgt, hf, out)) return;
    if (low_hp > 0.8f && press_at(b, tgt, pen, out)) return;
    if (press_at(b, tgt, smite, out)) return;
    if (e->arena && target_selectable(b.c, b.a, tgt)) {   /* face it at least */
        me.target = tgt;
        out[3] = target_slot_of(e, b.a, tgt);
    }
}

/* ABI 18: the vanilla Arms Warrior (duel only), against the Shadow Priest and in the mirror. Battle Stance for Charge,
 * then Berserker Stance as the home stance (Pummel, Berserker Rage, Intercept, Recklessness, Whirlwind, +3 % crit), a
 * dance to Battle Stance for Overpower after a dodge and back (Tactical Mastery keeps 25 rage: a swap with more rage
 * is made only for a tool). Order: the Insignia on a long stun or a fear that damage has not broken; Charge; Pummel
 * a heal or a shadow cast (its 4 s lock also stops Psychic Scream); Berserker Rage (or Recklessness) just before the
 * enemy's Psychic Scream is ready; Intercept from range; Overpower; Execute; Recklessness and Blood Fury at the first
 * melee contact; Mortal Strike; Hamstring upkeep; Whirlwind with the rage for it and Mortal Strike; Intimidating
 * Shout on a cast that Pummel cannot reach; Bloodrage when short of rage; Heroic Strike with spare rage. In the
 * mirror also Disarm (a dance to Defensive Stance) or Retaliation against the enemy's Recklessness, and Thunder Clap
 * and Demoralizing Shout upkeep. Battle Shout is recast when it is gone. */
static void vanilla_warrior_bot(BotCtx& b, int32_t out[3]) {
    DuelSim* s = b.s;
    Unit& me = b.e->u[b.a];
    const int tgt = me.target;
    const Unit& en = b.e->u[tgt];
    const float d = unit_dist(me, en);
    out[0] = 0;
    out[1] = d > 3.5f ? MV_FWD : MV_NONE;
    out[2] = FC_TARGET;
    if (me.charging) { out[1] = MV_NONE; return; }
#define WS(name) slot_of(s, me.cls, ID_##name, NIDS(ID_##name))
    const int ch = WS(CHARGE), icp = WS(INTERCEPT), ms = WS(MS), ham = WS(HAMSTRING), howl = WS(PIERCING_HOWL);
    const int op = WS(OVERPOWER), hst = WS(HEROIC_STRIKE), ex = WS(EXECUTE), pum = WS(PUMMEL);
    const int shout = WS(INTIMIDATING_SHOUT), br = WS(BERSERKER_RAGE), blood = WS(BLOODRAGE), fury = WS(BLOOD_FURY);
    const int reck = WS(RECKLESSNESS), tr = WS(PVP_TRINKET), bshout = WS(BATTLE_SHOUT_V);
    const int st_bat = WS(BATTLE_STANCE), st_def = WS(DEFENSIVE_STANCE), st_zerk = WS(BERSERKER_STANCE);
    const int disarm = WS(DISARM_V), tclap = WS(THUNDER_CLAP_V), demo = WS(DEMO_SHOUT_V), retal = WS(RETALIATION_V);
    const int ww = WS(WHIRLWIND);
#undef WS
    if (unit_loc(me)) {   /* the Insignia on a long stun or on a fear that damage has not broken yet */
        if ((max_root_remaining(s, me) > 2000 || ((me.state & US_FEARED) && cc_left(s, me) > 3000)) && b.usable(tr))
            out[0] = tr + 1;
        return;
    }
    if (return_to_flag(b.e, b.a, out)) return;
    if ((int64_t)b.e->tick * s->cfg.tick_ms < s->cfg.countdown_ms) {   /* countdown: sit in charge range */
        out[1] = d > 20.0f ? MV_FWD : (d < 14.0f ? MV_BACK : MV_NONE);
        return;
    }
    if (b.usable(ch)) { out[0] = ch + 1; return; }
    /* a slot's spell would pass every check if the warrior stood in `stance` (bots see the full state: the stance is
     * swapped for the dry run and put back) */
    auto usable_in = [&](int slot, int stance) {
        if (slot < 0) return false;
        const int keep = me.stance;
        const float rage = me.power;
        me.stance = stance;
        if (me.power > K_OF(s, me).stance_rage_keep && keep != stance) me.power = K_OF(s, me).stance_rage_keep;
        const bool ok = b.usable(slot);
        me.stance = keep;
        me.power = rage;
        return ok;
    };
    auto cd_of = [&](const Unit& u, int slot) { return slot >= 0 ? u.cd_ms[K_OF(s, u).slots[slot]] : 1 << 30; };
    const bool melee = in_melee_range(b.c, b.a, tgt);
    const bool caster = K_OF(s, en).power_type == POWER_MANA;
    const float rage = me.power;
    const float keep = K_OF(s, me).stance_rage_keep;
    /* the enemy's cast: a heal or a shadow spell that Pummel can stop (PreventionType silence) */
    const bool kickable = en.cast_spell >= 0 && (SP_OF(s, en.cast_spell).flags2 & SF2_PREV_SILENCE) &&
                          !(en.state & (US_STUNNED | US_FEARED | US_CONFUSED));
    const int scream = slot_of(s, en.cls, ID_PSYCHIC_SCREAM, NIDS(ID_PSYCHIC_SCREAM));
    const int scream_cd = cd_of(en, scream);
    const bool fear_immune = aura_of(s, me, ID_BERSERKER_RAGE, NIDS(ID_BERSERKER_RAGE), b.a) ||
                             aura_of(s, me, ID_RECKLESSNESS, NIDS(ID_RECKLESSNESS), b.a);
    const bool scream_soon = scream >= 0 && scream_cd < 1500 && d < 12.0f && !fear_immune &&
                             !(en.lock_ms[SCHOOL_SHADOW] > 1500);
    const bool en_burst = aura_of(s, en, ID_RECKLESSNESS, NIDS(ID_RECKLESSNESS), -1) != nullptr;
    const AuraInst* window = nullptr;   /* the 4 s window after a dodge (not the talent's passive, same spell id) */
    for (int i = 0; i < me.n_auras && !window; ++i)
        if (me.auras[i].def >= 0 && me.auras[i].remaining_ms > 0 &&
            id_in(s->r.auras[me.auras[i].def].wow_id, ID_OVERPOWER, NIDS(ID_OVERPOWER)))
            window = &me.auras[i];
    const int ms_cd = cd_of(me, ms);
    /* burst at the first melee contact: Recklessness (and Blood Fury with it) as soon as he is in reach. Holding it
     * for a moment without Power Word: Shield with Mortal Strike ready dropped the win rate against the Shadow Priest
     * bot from 0.056 to 0.0005 (2 x 1024 duels, Berserker Stance default): the shield is back before such a moment
     * comes, and the crits are the warrior's rage. Berserker Stance as the default (over Battle Stance and its 10 %
     * less damage taken): 0.056 vs 0.031. */
    const bool burst_ok = melee;

    /* ---- the stance this decision wants (2 = Berserker, 0 = Battle, 1 = Defensive) ---- */
    int want = -1;
    if (melee && kickable && usable_in(pum, 2)) want = 2;
    else if (scream_soon && usable_in(br, 2)) want = 2;
    else if (!melee && d >= 8.0f && usable_in(icp, 2)) want = 2;
    else if (burst_ok && usable_in(reck, 2)) want = 2;
    else if (!caster && melee && en_burst && !(en.state & US_DISARMED) && usable_in(disarm, 1)) want = 1;
    else if (melee && window && window->remaining_ms > 400 && usable_in(op, 0)) want = 0;
    else if (!caster && melee && rage <= keep + 2.0f && ms_cd > 2500 &&
             !aura_of(s, en, ID_THUNDER_CLAP_V, NIDS(ID_THUNDER_CLAP_V), b.a) && usable_in(tclap, 0))
        want = 0;   /* the mirror: a free swap to Battle Stance for Thunder Clap's -10 % swing speed */
    else if (rage <= keep + 2.0f) want = 2;   /* free swaps back to Berserker Stance */
    if (want >= 0 && want != me.stance) {
        const int sw = want == 2 ? st_zerk : want == 1 ? st_def : st_bat;
        if (b.usable(sw)) { out[0] = sw + 1; return; }
    }

    if (!melee) {
        if (d >= 8.0f && b.usable(icp)) { out[0] = icp + 1; return; }
        if (scream_soon && b.usable(br)) { out[0] = br + 1; return; }
        if (d < 10.0f && !(en.state & (US_SNARED | US_ROOTED)) && b.usable(howl)) { out[0] = howl + 1; return; }
        if (rage < 20.0f && b.usable(blood)) { out[0] = blood + 1; return; }
        if (!aura_of(s, me, ID_BATTLE_SHOUT_V, NIDS(ID_BATTLE_SHOUT_V), b.a) && d > 12.0f && b.usable(bshout)) {
            out[0] = bshout + 1;
            return;
        }
        return;
    }
    if (kickable && b.usable(pum)) { out[0] = pum + 1; return; }
    if (scream_soon) {
        if (b.usable(br)) { out[0] = br + 1; return; }
        if (cd_of(me, br) > 1500 && caster && b.usable(reck)) { out[0] = reck + 1; return; }   /* fear immune too */
    }
    if (!caster && en_burst) {   /* the mirror: answer his Recklessness */
        if (b.usable(disarm)) { out[0] = disarm + 1; return; }
        if (!(en.state & US_DISARMED) && cd_of(me, disarm) > 1500 && b.usable(retal)) { out[0] = retal + 1; return; }
    }
    if (b.usable(op)) { out[0] = op + 1; return; }
    if (b.usable(ex)) { out[0] = ex + 1; return; }
    if (burst_ok && b.usable(reck)) { out[0] = reck + 1; return; }
    if (burst_ok && (aura_of(s, me, ID_RECKLESSNESS, NIDS(ID_RECKLESSNESS), b.a) || cd_of(me, reck) > 30000) &&
        b.usable(fury)) {
        out[0] = fury + 1;
        return;
    }
    if (b.usable(ms)) { out[0] = ms + 1; return; }
    const AuraInst* hs = aura_of(s, en, ID_HAMSTRING, NIDS(ID_HAMSTRING), b.a);
    if ((!hs || hs->remaining_ms < 2000) && !(en.state & US_ROOTED) && b.usable(ham)) { out[0] = ham + 1; return; }
    if (rage >= 30.0f + 25.0f && ms_cd > 1500 && b.usable(ww)) { out[0] = ww + 1; return; }   /* keep MS's 30 */
    if (kickable && cd_of(me, pum) > 1500 && hp_of(en) < 0.6f && b.usable(shout)) { out[0] = shout + 1; return; }
    if (rage < 20.0f && b.usable(blood)) { out[0] = blood + 1; return; }
    if (!caster) {   /* the mirror: his attack power and swing speed */
        if (!aura_of(s, en, ID_DEMO_SHOUT_V, NIDS(ID_DEMO_SHOUT_V), b.a) && rage >= 10.0f + 30.0f * (ms_cd < 2500) &&
            b.usable(demo)) {
            out[0] = demo + 1;
            return;
        }
        if (!aura_of(s, en, ID_THUNDER_CLAP_V, NIDS(ID_THUNDER_CLAP_V), b.a) && (ms_cd > 2500 || rage >= 50.0f) &&
            b.usable(tclap)) {
            out[0] = tclap + 1;
            return;
        }
    }
    if (!aura_of(s, me, ID_BATTLE_SHOUT_V, NIDS(ID_BATTLE_SHOUT_V), b.a) && ms_cd > 1500 && b.usable(bshout)) {
        out[0] = bshout + 1;
        return;
    }
    if (rage >= 30.0f + 15.0f && ms_cd > 1500 && me.next_swing < 0 && b.usable(hst)) { out[0] = hst + 1; return; }
}

/* ABI 17: the vanilla Shadow Priest (duel only). It starts in Shadowform with Inner Fire and Touch of Weakness up
 * (passives). Order: break loss of control (Will of the Forsaken for fear and cower, the Insignia for a long stun),
 * Power Word: Shield when the warrior is close or health drops, Psychic Scream when he reaches melee, leave the form
 * to heal only while he is held, keep Vampiric Embrace / Shadow Word: Pain / Devouring Plague up, Mind Blast while he
 * is held or far, Mind Flay to snare him, kite when nothing else is ready, else the wand. */
static void shadow_priest_bot(BotCtx& b, int32_t out[DUEL_N_ACT_ARENA]) {
    DuelSim* s = b.s;
    Env* e = b.e;
    Unit& me = e->u[b.a];
    out[0] = 0;
    out[1] = MV_NONE;
    out[2] = FC_TARGET;
    const int tgt = me.target;
    if (tgt < 0) return;
    const Unit& en = e->u[tgt];
    const float d = unit_dist(me, en);
#define SPS(name) slot_of(s, me.cls, ID_##name, NIDS(ID_##name))
    const int swp = SPS(SWP), mb = SPS(MIND_BLAST), mf = SPS(MIND_FLAY), ve = SPS(VAMPIRIC_EMBRACE);
    const int dp = SPS(DEVOURING_PLAGUE), shoot = SPS(SHOOT), scream = SPS(PSYCHIC_SCREAM), pws = SPS(PWS);
    const int fh = SPS(FLASH_HEAL), form = SPS(SHADOWFORM), wotf = SPS(WOTF), tr = SPS(PVP_TRINKET);
    const int inner = SPS(INNER_FIRE), tow = SPS(TOUCH_OF_WEAKNESS);
#undef SPS
    if (return_to_flag(e, b.a, out)) return;
    if ((int64_t)e->tick * s->cfg.tick_ms < s->cfg.countdown_ms) {   /* countdown: stand just outside charge range */
        out[1] = d < 26.0f ? MV_BACK : (d > 30.0f ? MV_FWD : MV_NONE);
        return;
    }
    if (unit_loc(me)) {
        if (press_at(b, b.a, wotf, out)) return;   /* usable on fear and on the cower (a stun aura with mechanic fear) */
        if (max_root_remaining(s, me) > 2000 && press_at(b, b.a, tr, out)) return;
        if ((me.state & US_FEARED) && cc_left(s, me) > 2500 && press_at(b, b.a, tr, out)) return;
        return;
    }
    if (me.cast_spell >= 0) return;   /* keep casting / channeling */
    const bool held = cc_left(s, en) > 600 || (en.state & US_ROOTED);
    const bool in_form = aura_of(s, me, ID_SHADOWFORM, NIDS(ID_SHADOWFORM), b.a) != nullptr;
    const bool close = d < 8.0f;
    if (!aura_of(s, me, ID_PWS_AURA, NIDS(ID_PWS_AURA), -1) && !aura_of(s, me, ID_WEAKENED_SOUL, NIDS(ID_WEAKENED_SOUL), -1) &&
        (close || hp_of(me) < 0.8f) && press_at(b, b.a, pws, out)) return;
    if (close && !held && press_at(b, tgt, scream, out)) return;
    if (!in_form) {   /* out of form only to heal while the warrior is held */
        if (held && hp_of(me) < 0.7f && press_at(b, b.a, fh, out)) return;
        if (press_at(b, b.a, form, out)) return;
    } else if (held && hp_of(me) < 0.4f && cc_left(s, en) > 2500 && hp_of(en) > 0.3f && press_at(b, b.a, form, out)) {
        return;   /* cancel Shadowform for a Flash Heal */
    }
    if (!aura_of(s, en, ID_VAMPIRIC_EMBRACE, NIDS(ID_VAMPIRIC_EMBRACE), b.a) && press_at(b, tgt, ve, out)) return;
    if (!aura_of(s, en, ID_SWP, NIDS(ID_SWP), b.a) && press_at(b, tgt, swp, out)) return;
    if (press_at(b, tgt, dp, out)) return;
    /* Mind Blast only while he is held or far (also casting it behind a shield: win rate 0.970 vs 0.972 over 4096
     * duels, no gain). Mind Flay snares him whenever he is free and unsnared: holding it back for the same safe
     * moments dropped the win rate to 0.83 against the vanilla warrior bot. */
    if ((held || d > 12.0f) && press_at(b, tgt, mb, out)) return;
    if (!held && d <= 24.0f && !(en.state & US_SNARED) && press_at(b, tgt, mf, out)) return;
    if (!close && !aura_of(s, me, ID_INNER_FIRE, NIDS(ID_INNER_FIRE), b.a) && press_at(b, b.a, inner, out)) return;
    if (!close && !aura_of(s, me, ID_TOUCH_OF_WEAKNESS, NIDS(ID_TOUCH_OF_WEAKNESS), b.a) && press_at(b, b.a, tow, out)) return;
    if (d < 10.0f && !held) { kite_move(e, b.a, out); return; }
    if (me.wand_spell < 0 && press_at(b, tgt, shoot, out)) return;
    if (me.wand_spell >= 0) return;   /* standing still keeps the wand going */
    if (d > 28.0f) out[1] = MV_FWD;
}

void bot_action(DuelSim* s, Env* e, int agent, int bot, int32_t out[DUEL_N_ACT_ARENA]) {
    out[0] = 0;
    out[1] = MV_NONE;
    out[2] = FC_KEEP;
    BotCtx b{s, e, agent, Ctx{s, e, &s->r}};
    if (bot == BOT_PRIEST) {   /* ABI 11: the scripted Discipline priest picks its own targets */
        if (e->arena) out[3] = target_slot_of(e, agent, e->u[agent].target);
        if (!unit_alive(e->u[agent])) return;
        /* ABI 17: under the vanilla rules a kit with Mind Blast is the Shadow Priest (duels) */
        if (!e->arena && s->r.g.rule_flags && slot_of(s, e->u[agent].cls, ID_MIND_BLAST, NIDS(ID_MIND_BLAST)) >= 0)
            shadow_priest_bot(b, out);
        else priest_bot(b, out);
        return;
    }
    if (e->arena) {
        if (bot == BOT_RANDOM) { random_bot_arena(b, out); return; }
        Unit& me = e->u[agent];
        int focus = -1;
        int pick = arena_pick(b, focus);
        if (pick >= 0) me.target = pick;   /* the class script plays against it; apply_decision selects it */
        out[3] = target_slot_of(e, agent, me.target);
        if (bot != BOT_IDLE && bot != BOT_NONE && unit_alive(me) && team_play(b, bot, focus, out)) return;
    }
    bool blocked = e->n_pillars && !in_los(e, e->u[agent].x, e->u[agent].y, e->u[e->u[agent].target].x,
                                           e->u[e->u[agent].target].y);
    switch (bot) {
    case BOT_RANDOM: random_bot(b, out); break;
    case BOT_WARRIOR: if (s->r.g.rule_flags) vanilla_warrior_bot(b, out); else warrior_bot(b, out); break;   /* ABI 17 */
    case BOT_MAGE: mage_bot(b, out); break;
    case BOT_ROGUE: rogue_bot(b, out); break;
    default: break;   /* BOT_IDLE / BOT_NONE: stand still */
    }
    if (blocked && bot != BOT_IDLE && bot != BOT_RANDOM && (out[1] == MV_NONE || out[1] == MV_FWD))   /* a pillar in */
        out[1] = (e->u[agent].frame & 1) ? MV_FWD_RIGHT : MV_FWD_LEFT;   /* the way: walk around it (no slot bias) */
}
