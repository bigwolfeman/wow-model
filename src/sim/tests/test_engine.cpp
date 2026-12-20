/* test_engine.cpp — mechanics unit tests against hand-built rulesets.
 * Every expected number is derived from the AzerothCore rules documented in
 * docs/research/mechanics_*.md, not from running the engine.
 * Build: build.ps1 / build.sh (links the sources directly, so internals are visible). */
#include "../src/internal.h"
#include <cstdio>
#include <cstdlib>
#include <cmath>
#include <vector>

static int fails = 0, checks = 0;
#define CHECK(cond, ...) do { ++checks; if (!(cond)) { ++fails; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
#define NEAR(a, b, tol) (fabs((double)(a) - (double)(b)) <= (tol))

/* ---- fixture ruleset ------------------------------------------------------- */
enum { S_BOLT, S_NOVA, S_CHARGE, S_STRIKE, S_LANCE, S_REND, S_BLINK, S_INSTANT, S_ENABLED,
       S_STANCE_D, S_DEF_ONLY, S_CPGEN, S_FINISH, S_STEALTH, S_OPENER, S_KICK, S_BLOCK, S_SHATTER, S_COLDSNAP,
       S_HS, S_FEAR, S_TRINKET, S_TRINKET2, S_CLOAK,
       /* ABI 9: friendly and either-side spells, heals, shields (class 3, a healer-like fixture) */
       S_FHEAL, S_FSHIELD, S_ANYHIT, S_SELFHEAL, S_HOT, S_WARD,
       /* ABI 10: a direct heal (the healing framework) */
       S_DHEAL, S_THEAL,
       /* ABI 11: a one-attempt Magic dispel (friend or foe), a damage spell with Shadow Word: Death's backlash */
       S_DISPEL1, S_SWD, N_SPELLS_T };
enum { A_ROOT, A_STUN, A_SNARE40, A_SNARE50, A_REND, A_FOF, A_WINDOW, A_CAPPED, A_PROCROOT, A_TALENT,
       A_JUGG, A_SLOW, A_LOOPER, A_CCTAL, A_CRITANY, A_CASTBUFF, A_CASTTAL, A_DW, A_STANCE_B, A_STANCE_D, A_STEALTH, A_ABSORB, A_ICEBLOCK, A_FEAR, A_CLOAK, A_CPSTUN, A_DEADLY,
       A_POISON_TAL, A_SHADOWSIGHT, A_CHEATDEATH, A_CDBUFF,
       A_HSHIELD, A_HOT, A_MS,
       /* ABI 10: healing done -50 / +4, healing taken +15, a shield that absorbs first and one that absorbs last */
       A_UA, A_FP, A_FW, A_SHFIRST, A_SHLAST, A_TRIGHEAL, A_HEALPROCS,
       /* ABI 11: Magic buffs with 0 and 100 % dispel resistance from their caster's class, the backlash DoT */
       A_BUFFR0, A_BUFFR100, A_BACKLASH, N_AURAS_T };
enum { P_ICD, P_LOOP, P_CC, P_CASTCRIT, P_POISON,
       P_HCRIT_ANY, P_HCRIT_TRIG,   /* ABI 10: heal-crit procs without / with TRIGGERED_CAN_PROC */
       N_PROCS_T };

static void globals(DuelGlobals& g) {
    memset(&g, 0, sizeof g);
    g.melee_range = 5.0f; g.melee_leeway = 2.66f; g.combat_reach = 1.5f;
    g.run_speed = 7.0f; g.back_speed = 4.5f;
    g.charge_speed = 42.0f; g.charge_cap_min = 28.0f; g.charge_cap_run_mult = 4.0f;
    g.gcd_min_ms = 1000; g.pushback_ms = 500; g.max_pushbacks = 2; g.dr_reset_ms = 15000;
    g.dr_mult[0] = 1.0f; g.dr_mult[1] = 0.5f; g.dr_mult[2] = 0.25f; g.dr_mult[3] = 0.0f;
    g.spell_miss_base = 4.0f; g.melee_miss_base = 5.0f; g.spell_crit_mult = 1.5f;
    g.resil_per_pct = 94.2712f; g.resil_crit_dmg_factor = 2.2f; g.resil_crit_dmg_cap = 33.0f;
    g.resil_dmg_factor = 2.0f; g.resil_dmg_cap = 100.0f; g.armor_k = 15232.5f; g.armor_cap_pct = 75.0f;
    g.rage_conversion = 453.32216f; g.rage_hit_factor = 3.5f; g.rage_crit_factor = 7.0f; g.rage_taken_factor = 2.5f;
    g.combat_timeout_ms = 5000; g.regen_tick_ms = 2000; g.fsr_ms = 5000; g.ooc_rage_decay_per_s = 1.0f;
    g.max_rage = 100.0f; g.melee_swing_arc = 2.0943951f; g.melee_ability_range = 5.0f;
    g.cast_leeway_max = 3.0f; g.cast_leeway_pct = 10.0f; g.facing_exempt_dist = 2.0f; g.queue_window_ms = 400;
    g.aoe_leeway = 2.66f; g.leeway_min_speed = 4.97f;
    g.orb_aura = -1; g.unarmed_min = 1.0f; g.unarmed_max = 2.0f; g.unarmed_speed = 2.0f;
    g.max_energy = 100.0f; g.max_combo = 5; g.fear_turn_ms = 1000; g.fear_speed_mult = 1.0f; g.confuse_speed = 2.5f;
    g.stealth_base_range = 9.0f; g.stealth_per_level = 0.2f; g.stealth_behind_mult = 0.5f; g.stealth_min_range = 1.5f;
    g.orb_radius = 1.5f;
}

static DuelEffectDef eff(int type, int target, int lo, int hi, float coef, float value, int aura) {
    DuelEffectDef e;
    memset(&e, 0, sizeof e);
    e.type = type; e.target = target; e.base_min = lo; e.base_max = hi; e.coef = coef; e.value = value; e.aura = aura;
    return e;
}

static DuelRuleset* make_rules() {
    DuelRuleset* r = (DuelRuleset*)calloc(1, sizeof(DuelRuleset));
    globals(r->g);
    r->n_spells = N_SPELLS_T; r->n_auras = N_AURAS_T; r->n_procs = N_PROCS_T; r->n_classes = 4;
    auto spell = [&](int i, int school, int def, int cast, int cd, int gcd, int ptype, int cost, float rmin, float rmax, uint32_t flags) -> DuelSpellDef& {
        DuelSpellDef& s = r->spells[i];
        s.wow_id = 1000 + i; s.school = school; s.defense = def; s.cast_ms = cast; s.cooldown_ms = cd; s.gcd_ms = gcd;
        s.power_type = ptype; s.cost = cost; s.range_min = rmin; s.range_max = rmax; s.flags = flags;
        s.crit_mult = 0.0f; s.dmg_mult = 1.0f; s.req_aura = -1;
        s.flags2 = school != SCHOOL_PHYSICAL ? SF2_PREV_SILENCE : SF2_PREV_PACIFY;   /* PreventionType */
        s.excl_aura = -1;
        s.excl_target_aura = -1;   /* ABI 10 */
        s.tgt_aura = -1;
        return s;
    };
    DuelSpellDef& bolt = spell(S_BOLT, SCHOOL_FROST, DEF_MAGIC, 2000, 0, 1500, POWER_MANA, 100, 0, 30, SF_REQ_FACING | SF_HASTE_GCD | SF_HOSTILE | SF_FOF_CONSUMER);
    bolt.n_effects = 2;
    bolt.effects[0] = eff(EFF_SCHOOL_DAMAGE, TGT_ENEMY, 1000, 1000, 0.0f, 0, -1);
    bolt.effects[1] = eff(EFF_APPLY_AURA, TGT_ENEMY, 0, 0, 0, 0, A_SNARE40);
    DuelSpellDef& nova = spell(S_NOVA, SCHOOL_FROST, DEF_MAGIC, 0, 25000, 1500, POWER_MANA, 100, 0, 0, SF_NO_TARGET | SF_HOSTILE | SF_HASTE_GCD);
    nova.n_effects = 2;
    nova.effects[0] = eff(EFF_SCHOOL_DAMAGE, TGT_ENEMY_AOE, 100, 100, 0, 0, -1); nova.effects[0].radius = 10.0f;
    nova.effects[1] = eff(EFF_APPLY_AURA, TGT_ENEMY_AOE, 0, 0, 0, 0, A_ROOT); nova.effects[1].radius = 10.0f;
    DuelSpellDef& ch = spell(S_CHARGE, SCHOOL_PHYSICAL, DEF_NONE, 0, 15000, 0, POWER_RAGE, 0, 8, 25, SF_NOT_WHILE_ROOTED | SF_HOSTILE);
    ch.n_effects = 3;
    ch.effects[0] = eff(EFF_ENERGIZE, TGT_SELF, 15, 15, 0, 0, -1); ch.effects[0].misc = POWER_RAGE;
    ch.effects[1] = eff(EFF_APPLY_AURA, TGT_ENEMY, 0, 0, 0, 0, A_STUN);
    ch.effects[2] = eff(EFF_CHARGE, TGT_ENEMY, 0, 0, 0, 0, -1);
    DuelSpellDef& st = spell(S_STRIKE, SCHOOL_PHYSICAL, DEF_MELEE, 0, 6000, 1500, POWER_RAGE, 30, 0, 0, SF_REQ_FACING | SF_MELEE_RANGE | SF_HOSTILE);
    st.n_effects = 1;
    st.effects[0] = eff(EFF_WEAPON_DAMAGE, TGT_ENEMY, 380, 380, 0, 1.0f, -1);
    DuelSpellDef& ln = spell(S_LANCE, SCHOOL_FROST, DEF_MAGIC, 0, 0, 1500, POWER_MANA, 50, 0, 30, SF_REQ_FACING | SF_HOSTILE | SF_TRIPLE_VS_FROZEN | SF_FOF_CONSUMER | SF_HASTE_GCD);
    ln.n_effects = 1;
    ln.effects[0] = eff(EFF_SCHOOL_DAMAGE, TGT_ENEMY, 200, 200, 0, 0, -1);
    DuelSpellDef& rd = spell(S_REND, SCHOOL_PHYSICAL, DEF_MELEE, 0, 0, 1500, POWER_RAGE, 10, 0, 0, SF_REQ_FACING | SF_MELEE_RANGE | SF_HOSTILE);
    rd.n_effects = 1;
    rd.effects[0] = eff(EFF_APPLY_AURA, TGT_ENEMY, 0, 0, 0, 0, A_REND);
    DuelSpellDef& bl = spell(S_BLINK, SCHOOL_ARCANE, DEF_NONE, 0, 15000, 1500, POWER_MANA, 100, 0, 0, SF_NO_TARGET | SF_USABLE_STUNNED);
    bl.n_effects = 2;
    bl.effects[0] = eff(EFF_REMOVE_MECHANIC, TGT_SELF, 0, 0, 0, 0, -1); bl.effects[0].misc = MECH_STUN | MECH_ROOT;
    bl.effects[1] = eff(EFF_LEAP, TGT_SELF, 0, 0, 0, 20.0f, -1);
    DuelSpellDef& ins = spell(S_INSTANT, SCHOOL_FROST, DEF_MAGIC, 0, 0, 1500, POWER_MANA, 0, 0, 30, SF_HOSTILE | SF_HASTE_GCD);
    ins.n_effects = 1;
    ins.effects[0] = eff(EFF_APPLY_AURA, TGT_ENEMY, 0, 0, 0, 0, A_CAPPED);
    DuelSpellDef& en = spell(S_ENABLED, SCHOOL_PHYSICAL, DEF_MELEE, 0, 0, 1500, POWER_RAGE, 5, 0, 0, SF_MELEE_RANGE | SF_REQ_ENABLED | SF_NO_AVOID | SF_HOSTILE);
    en.n_effects = 1;
    en.effects[0] = eff(EFF_WEAPON_DAMAGE, TGT_ENEMY, 0, 0, 0, 1.0f, -1);

    auto aura = [&](int i, int dur, int period, int dr, int mech, uint32_t flags, int school) -> DuelAuraDef& {
        DuelAuraDef& a = r->auras[i];
        a.wow_id = 2000 + i; a.duration_ms = dur; a.period_ms = period; a.max_stacks = 1; a.dr_group = dr;
        a.mechanic = mech; a.flags = flags; a.school = school;
        return a;
    };
    DuelAuraDef& root = aura(A_ROOT, 8000, 0, DR_CTRL_ROOT, MECH_ROOT | MECH_FREEZE, AF_DEBUFF | AF_BREAK_ON_DAMAGE, SCHOOL_FROST);
    root.pvp_cap_ms = 10000; root.break_threshold = 2652.0f; root.n_effects = 2;
    root.effects[0].type = AE_ROOT; root.effects[1].type = AE_FROZEN;
    DuelAuraDef& stun = aura(A_STUN, 1500, 0, DR_CHARGE, MECH_STUN, AF_DEBUFF, SCHOOL_PHYSICAL);
    stun.n_effects = 1; stun.effects[0].type = AE_STUN;
    DuelAuraDef& s40 = aura(A_SNARE40, 9000, 0, -1, MECH_SNARE, AF_DEBUFF | AF_CHILL, SCHOOL_FROST);
    s40.n_effects = 1; s40.effects[0].type = AE_MOD_SPEED_PCT; s40.effects[0].value = -40.0f;
    DuelAuraDef& s50 = aura(A_SNARE50, 15000, 0, -1, MECH_SNARE, AF_DEBUFF, SCHOOL_PHYSICAL);
    s50.n_effects = 1; s50.effects[0].type = AE_MOD_SPEED_PCT; s50.effects[0].value = -50.0f; s50.pvp_cap_ms = 10000;
    DuelAuraDef& rend = aura(A_REND, 15000, 3000, -1, MECH_BLEED, AF_DEBUFF | AF_BLEED, SCHOOL_PHYSICAL);
    rend.n_effects = 1; rend.effects[0].type = AE_PERIODIC_DAMAGE; rend.effects[0].value = 500.0f; /* 100 per tick */
    DuelAuraDef& fof = aura(A_FOF, 15000, 0, -1, 0, 0, SCHOOL_FROST);
    fof.charges = 2; fof.n_effects = 1; fof.effects[0].type = AE_FOF;
    DuelAuraDef& win = aura(A_WINDOW, 5000, 0, -1, 0, 0, SCHOOL_PHYSICAL);
    win.n_effects = 1; win.effects[0].type = AE_ENABLE_SPELL; win.effects[0].misc = S_ENABLED;
    DuelAuraDef& cap = aura(A_CAPPED, 50000, 0, DR_INCAP, 0, AF_DEBUFF, SCHOOL_ARCANE);
    cap.pvp_cap_ms = 10000; cap.n_effects = 1; cap.effects[0].type = AE_SILENCE;
    DuelAuraDef& proot = aura(A_PROCROOT, 5000, 0, DR_RAND_ROOT, MECH_ROOT, AF_DEBUFF, SCHOOL_FROST);
    proot.n_effects = 2; proot.effects[0].type = AE_ROOT; proot.effects[1].type = AE_FROZEN;
    DuelAuraDef& tal = aura(A_TALENT, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    tal.n_effects = 1; tal.effects[0].type = AE_PROC; tal.effects[0].misc = P_ICD;
    DuelAuraDef& jug = aura(A_JUGG, 10000, 0, -1, 0, 0, SCHOOL_PHYSICAL);   /* Juggernaut: +crit, 1 charge */
    jug.charges = 1; jug.n_effects = 1; jug.effects[0].type = AE_MOD_SPELL_CRIT_PCT;
    jug.effects[0].value = 100.0f; jug.effects[0].misc = S_STRIKE;
    DuelAuraDef& slow = aura(A_SLOW, 5000, 0, -1, 0, AF_DEBUFF, SCHOOL_FROST);  /* Ice Armor chill: swings +25% */
    slow.n_effects = 1; slow.effects[0].type = AE_MOD_ATTACK_SPEED_PCT; slow.effects[0].value = -25.0f;
    DuelAuraDef& loop = aura(A_LOOPER, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    loop.n_effects = 1; loop.effects[0].type = AE_PROC; loop.effects[0].misc = P_LOOP;
    DuelAuraDef& cct = aura(A_CCTAL, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    cct.n_effects = 1; cct.effects[0].type = AE_PROC; cct.effects[0].misc = P_CC;
    DuelAuraDef& cra = aura(A_CRITANY, 10000, 0, -1, 0, 0, SCHOOL_ARCANE);   /* +100 crit, any spell, 1 charge */
    cra.charges = 1; cra.n_effects = 1; cra.effects[0].type = AE_MOD_SPELL_CRIT_PCT;
    cra.effects[0].value = 100.0f; cra.effects[0].misc = -1;
    DuelAuraDef& cbf = aura(A_CASTBUFF, 5000, 0, -1, 0, 0, SCHOOL_ARCANE);   /* +100 crit, any spell, no charges */
    cbf.n_effects = 1; cbf.effects[0].type = AE_MOD_SPELL_CRIT_PCT; cbf.effects[0].value = 100.0f;
    cbf.effects[0].misc = -1;
    DuelAuraDef& ctl = aura(A_CASTTAL, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_ARCANE);
    ctl.n_effects = 1; ctl.effects[0].type = AE_PROC; ctl.effects[0].misc = P_CASTCRIT;
    DuelAuraDef& dw = aura(A_DW, 6000, 1000, -1, MECH_BLEED, AF_DEBUFF | AF_BLEED | AF_ROLLING, SCHOOL_PHYSICAL);
    dw.n_effects = 1; dw.effects[0].type = AE_PERIODIC_DAMAGE;

    DuelProcDef& p = r->procs[P_ICD];   /* Taste-for-Blood-like: on Rend tick, 100%, ICD 5800 -> window */
    p.events = PE_PERIODIC_TICK; p.aura_mask[0] = 1ull << A_REND; p.chance = 100.0f; p.icd_ms = 5800;
    p.action = PA_APPLY_AURA_SELF; p.aura = A_WINDOW;
    DuelProcDef& pl = r->procs[P_LOOP];  /* a data loop: applying the snare re-applies the snare */
    pl.events = PE_APPLY_AURA; pl.aura_mask[0] = 1ull << A_SNARE40; pl.chance = 100.0f;
    pl.action = PA_APPLY_AURA_TARGET; pl.aura = A_SNARE40;
    DuelProcDef& pc = r->procs[P_CC];    /* Second-Wind-like: struck by a root/stun -> window */
    pc.events = PE_CC_TAKEN; pc.chance = 100.0f; pc.action = PA_APPLY_AURA_SELF; pc.aura = A_WINDOW;
    DuelProcDef& pcc = r->procs[P_CASTCRIT];   /* on casting Lance: +100% crit buff (must not help that cast) */
    pcc.events = PE_CAST; pcc.spell_mask[0] = 1ull << S_LANCE; pcc.chance = 100.0f;
    pcc.action = PA_APPLY_AURA_SELF; pcc.aura = A_CASTBUFF;

    /* class 0: caster (mana) — class 1: fighter (rage, 2H swings) */
    DuelClassDef& m = r->classes[0];
    m.class_id = CLASS_MAGE; m.power_type = POWER_MANA; m.max_hp = 20000; m.max_power = 20000; m.start_power = 20000;
    m.base_mana = 3268; m.spell_power = 0; m.spell_crit = 0; m.armor = 1000; m.dodge = 5.0f; m.parry = 0;
    m.phys_dmg_mult = 1; m.magic_dmg_mult = 1; m.melee_crit_mult = 2.0f; m.rage_gain_mult = 1; m.speed = 7.0f;
    m.n_slots = 6; m.slots[0] = S_BOLT; m.slots[1] = S_NOVA; m.slots[2] = S_LANCE; m.slots[3] = S_BLINK; m.slots[4] = S_INSTANT; m.slots[5] = S_STRIKE;
    m.spell_crit_vs_frozen = 50.0f;
    DuelClassDef& w = r->classes[1];
    w.class_id = CLASS_WARRIOR; w.power_type = POWER_RAGE; w.max_hp = 30000; w.max_power = 100; w.start_power = 0;
    w.attack_power = 1400; w.melee_crit = 0; w.armor = 10000; w.dodge = 5.0f; w.parry = 5.0f;
    w.weapon_min = 1000; w.weapon_max = 1000; w.weapon_speed = 3.6f; w.normalized_speed = 3.3f;
    w.phys_dmg_mult = 1; w.magic_dmg_mult = 1; w.melee_crit_mult = 2.0f; w.rage_gain_mult = 1; w.speed = 7.0f;
    w.n_slots = 4; w.slots[0] = S_CHARGE; w.slots[1] = S_STRIKE; w.slots[2] = S_REND; w.slots[3] = S_ENABLED;
    w.n_passives = 1; w.passives[0] = A_TALENT; w.autoattack = 1;

    /* ---- ABI 5 fixtures ---- */
    w.passives[w.n_passives++] = A_STANCE_B;
    w.stance_rage_keep = 10.0f;
    DuelSpellDef& sdf = spell(S_STANCE_D, SCHOOL_PHYSICAL, DEF_NONE, 0, 1000, 0, POWER_RAGE, 0, 0, 0, SF_NO_TARGET);
    sdf.n_effects = 1; sdf.effects[0] = eff(EFF_STANCE, TGT_SELF, 0, 0, 0, 0, A_STANCE_D); sdf.effects[0].misc = 1;
    DuelSpellDef& dfo = spell(S_DEF_ONLY, SCHOOL_PHYSICAL, DEF_MELEE, 0, 0, 1500, POWER_RAGE, 10, 0, 0, SF_REQ_FACING | SF_MELEE_RANGE | SF_HOSTILE);
    dfo.stance_mask = 1 << 1; dfo.n_effects = 1; dfo.effects[0] = eff(EFF_WEAPON_DAMAGE, TGT_ENEMY, 0, 0, 0, 1.0f, -1);
    DuelSpellDef& cpg = spell(S_CPGEN, SCHOOL_PHYSICAL, DEF_MELEE, 0, 0, 0, POWER_ENERGY, 0, 0, 0, SF_MELEE_RANGE | SF_HOSTILE);
    cpg.n_effects = 2; cpg.effects[0] = eff(EFF_WEAPON_DAMAGE, TGT_ENEMY, 0, 0, 0, 1.0f, -1);
    cpg.effects[1] = eff(EFF_ADD_COMBO, TGT_ENEMY, 1, 1, 0, 0, -1);
    DuelSpellDef& fin = spell(S_FINISH, SCHOOL_PHYSICAL, DEF_MELEE, 0, 0, 0, POWER_ENERGY, 0, 0, 0, SF_MELEE_RANGE | SF_HOSTILE | SF_FINISHER);
    fin.n_effects = 2; fin.effects[0] = eff(EFF_SCHOOL_DAMAGE, TGT_ENEMY, 100, 100, 0, 0, -1); fin.effects[0].per_cp = 100.0f;
    fin.effects[1] = eff(EFF_APPLY_AURA, TGT_ENEMY, 0, 0, 0, 0, A_CPSTUN);
    fin.effects[1].dur_base_ms = 1000; fin.effects[1].dur_per_cp_ms = 1000;
    DuelSpellDef& stl = spell(S_STEALTH, SCHOOL_PHYSICAL, DEF_NONE, 0, 0, 0, POWER_ENERGY, 0, 0, 0, SF_NO_TARGET | SF_REQ_OUT_OF_COMBAT);
    stl.n_effects = 1; stl.effects[0] = eff(EFF_APPLY_AURA, TGT_SELF, 0, 0, 0, 0, A_STEALTH);
    DuelSpellDef& opn = spell(S_OPENER, SCHOOL_PHYSICAL, DEF_MELEE, 0, 0, 0, POWER_ENERGY, 0, 0, 0, SF_MELEE_RANGE | SF_HOSTILE | SF_REQ_STEALTH);
    opn.n_effects = 1; opn.effects[0] = eff(EFF_WEAPON_DAMAGE, TGT_ENEMY, 0, 0, 0, 1.0f, -1);
    DuelSpellDef& kick = spell(S_KICK, SCHOOL_PHYSICAL, DEF_NONE, 0, 10000, 0, POWER_ENERGY, 0, 0, 0, SF_MELEE_RANGE | SF_HOSTILE);
    kick.n_effects = 1; kick.effects[0] = eff(EFF_INTERRUPT, TGT_ENEMY, 4000, 4000, 0, 0, -1);
    DuelSpellDef& blk = spell(S_BLOCK, SCHOOL_FROST, DEF_NONE, 0, 300000, 1500, POWER_MANA, 0, 0, 0, SF_NO_TARGET | SF_USABLE_STUNNED);
    blk.n_effects = 1; blk.effects[0] = eff(EFF_APPLY_AURA, TGT_SELF, 0, 0, 0, 0, A_ICEBLOCK);
    DuelSpellDef& sht = spell(S_SHATTER, SCHOOL_PHYSICAL, DEF_NONE, 0, 300000, 1500, POWER_RAGE, 0, 0, 30, SF_HOSTILE | SF_IGNORE_IMMUNE);
    sht.n_effects = 1; sht.effects[0] = eff(EFF_REMOVE_INVULN, TGT_ENEMY, 0, 0, 0, 0, -1);
    nova.cd_groups = 1;
    DuelSpellDef& csn = spell(S_COLDSNAP, SCHOOL_FROST, DEF_NONE, 0, 480000, 0, POWER_MANA, 0, 0, 0, SF_NO_TARGET);
    csn.n_effects = 1; csn.effects[0] = eff(EFF_RESET_COOLDOWNS, TGT_SELF, 0, 0, 0, 0, -1); csn.effects[0].misc = 1;
    DuelSpellDef& hs = spell(S_HS, SCHOOL_PHYSICAL, DEF_MELEE, 0, 0, 0, POWER_RAGE, 15, 0, 0, SF_MELEE_RANGE | SF_HOSTILE | SF_NEXT_SWING);
    hs.n_effects = 1; hs.effects[0] = eff(EFF_WEAPON_DAMAGE, TGT_ENEMY, 200, 200, 0, 1.0f, -1);
    DuelSpellDef& fr = spell(S_FEAR, SCHOOL_SHADOW, DEF_MAGIC, 0, 0, 1500, POWER_MANA, 0, 0, 30, SF_HOSTILE);
    fr.n_effects = 1; fr.effects[0] = eff(EFF_APPLY_AURA, TGT_ENEMY, 0, 0, 0, 0, A_FEAR);
    DuelSpellDef& tr = spell(S_TRINKET, SCHOOL_PHYSICAL, DEF_NONE, 0, 120000, 0, POWER_RAGE, 0, 0, 0, SF_NO_TARGET | SF_USABLE_LOC | SF_USABLE_STUNNED | SF_USABLE_FEARED);
    tr.cd_category = 7; tr.cd_category_ms = 120000;
    tr.n_effects = 1; tr.effects[0] = eff(EFF_REMOVE_MECHANIC, TGT_SELF, 0, 0, 0, 0, -1);
    tr.effects[0].misc = MECH_STUN | MECH_ROOT | MECH_FEAR | MECH_SNARE | MECH_POLYMORPH | MECH_DISORIENT | MECH_SAPPED;
    DuelSpellDef& tr2 = spell(S_TRINKET2, SCHOOL_PHYSICAL, DEF_NONE, 0, 120000, 0, POWER_RAGE, 0, 0, 0, SF_NO_TARGET | SF_USABLE_FEARED);
    tr2.cd_category = 7; tr2.cd_category_ms = 120000;
    tr2.n_effects = 1; tr2.effects[0] = eff(EFF_REMOVE_MECHANIC, TGT_SELF, 0, 0, 0, 0, -1); tr2.effects[0].misc = MECH_FEAR;
    DuelSpellDef& clk = spell(S_CLOAK, SCHOOL_PHYSICAL, DEF_NONE, 0, 90000, 1000, POWER_ENERGY, 0, 0, 0, SF_NO_TARGET);
    clk.n_effects = 2; clk.effects[0] = eff(EFF_DISPEL, TGT_SELF, 0, 0, 0, 0, -1); clk.effects[0].misc = 1 << DISPEL_MAGIC;
    clk.effects[1] = eff(EFF_APPLY_AURA, TGT_SELF, 0, 0, 0, 0, A_CLOAK);
    cap.dispel = DISPEL_MAGIC;

    DuelAuraDef& stb = aura(A_STANCE_B, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    stb.n_effects = 1; stb.effects[0].type = AE_STANCE; stb.effects[0].misc = 0;
    DuelAuraDef& std_ = aura(A_STANCE_D, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    std_.n_effects = 1; std_.effects[0].type = AE_STANCE; std_.effects[0].misc = 1;
    DuelAuraDef& sth = aura(A_STEALTH, 0, 0, -1, 0, AF_BREAK_ON_ACTION, SCHOOL_PHYSICAL);
    sth.n_effects = 2; sth.effects[0].type = AE_STEALTH; sth.effects[1].type = AE_MOD_SPEED_PCT; sth.effects[1].value = -30.0f;
    DuelAuraDef& abs_ = aura(A_ABSORB, 30000, 0, -1, 0, 0, SCHOOL_FROST);
    abs_.n_effects = 1; abs_.effects[0].type = AE_ABSORB; abs_.effects[0].value = 1000.0f;
    DuelAuraDef& ib = aura(A_ICEBLOCK, 10000, 0, -1, 0, AF_INVULN, SCHOOL_FROST);
    ib.n_effects = 4; ib.effects[0].type = AE_IMMUNE_DAMAGE; ib.effects[1].type = AE_IMMUNE_SPELLS;
    ib.effects[2].type = AE_STUN; ib.effects[3].type = AE_PACIFY;
    DuelAuraDef& fa = aura(A_FEAR, 8000, 0, DR_FEAR, MECH_FEAR, AF_DEBUFF, SCHOOL_SHADOW);
    fa.n_effects = 1; fa.effects[0].type = AE_FEAR;
    DuelAuraDef& ca = aura(A_CLOAK, 5000, 0, -1, 0, 0, SCHOOL_SHADOW);
    ca.n_effects = 1; ca.effects[0].type = AE_SPELL_RESIST_PCT; ca.effects[0].value = 100.0f; ca.effects[0].misc = 0x7E;
    DuelAuraDef& cps = aura(A_CPSTUN, 1000, 0, DR_CTRL_STUN, MECH_STUN, AF_DEBUFF, SCHOOL_PHYSICAL);
    cps.n_effects = 1; cps.effects[0].type = AE_STUN;
    DuelAuraDef& dp = aura(A_DEADLY, 12000, 3000, -1, 0, AF_DEBUFF | AF_STACK_SCALES, SCHOOL_NATURE);
    dp.max_stacks = 5; dp.n_effects = 1; dp.effects[0].type = AE_PERIODIC_DAMAGE; dp.effects[0].value = 400.0f;
    DuelAuraDef& pt = aura(A_POISON_TAL, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_NATURE);
    pt.n_effects = 1; pt.effects[0].type = AE_PROC; pt.effects[0].misc = P_POISON;
    DuelAuraDef& ssa = aura(A_SHADOWSIGHT, 15000, 0, -1, 0, 0, SCHOOL_ARCANE);
    ssa.n_effects = 1; ssa.effects[0].type = AE_DETECT_STEALTH; ssa.effects[0].value = 1000.0f;
    DuelAuraDef& chd = aura(A_CHEATDEATH, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    chd.n_effects = 1; chd.effects[0].type = AE_CHEAT_DEATH; chd.effects[0].value = 100.0f; chd.effects[0].coef = 10.0f;
    chd.effects[0].misc = A_CDBUFF;
    DuelAuraDef& cdb = aura(A_CDBUFF, 3000, 0, -1, 0, 0, SCHOOL_PHYSICAL);
    cdb.n_effects = 1; cdb.effects[0].type = AE_MOD_DMG_TAKEN_ALL_PCT; cdb.effects[0].value = -90.0f;

    DuelProcDef& pp = r->procs[P_POISON];   /* a poison: on any melee hit by the main or off hand, PPM 60 */
    pp.events = PE_WHITE | PE_YELLOW; pp.require = PE_DEAL_HIT; pp.ppm = 60.0f;
    pp.action = PA_APPLY_AURA_TARGET; pp.aura = A_DEADLY; pp.spell = -1;
    for (int pi = 0; pi < N_PROCS_T; ++pi) if (pi != P_POISON) r->procs[pi].spell = -1;

    /* class 2: rogue (energy, dual wield, stealth) */
    DuelClassDef& rg = r->classes[2];
    rg.class_id = CLASS_ROGUE; rg.power_type = POWER_ENERGY; rg.max_hp = 20000; rg.max_power = 100; rg.start_power = 100;
    rg.attack_power = 2000; rg.armor = 3000; rg.dodge = 10.0f; rg.parry = 5.0f;
    rg.weapon_min = 300; rg.weapon_max = 300; rg.weapon_speed = 2.0f; rg.normalized_speed = 1.7f; rg.mh_type = WEAPON_DAGGER;
    rg.oh_min = 200; rg.oh_max = 200; rg.oh_speed = 1.5f; rg.oh_dmg_mult = 0.75f; rg.dw_miss_pct = 19.0f;
    rg.oh_type = WEAPON_DAGGER; rg.oh_normalized_speed = 1.7f;
    rg.phys_dmg_mult = 1; rg.magic_dmg_mult = 1; rg.melee_crit_mult = 2.0f; rg.rage_gain_mult = 1; rg.speed = 7.0f;
    rg.energy_regen = 10.0f; rg.stealth_level = 400.0f; rg.detect_level = 400.0f;
    rg.n_slots = 4; rg.slots[0] = S_CPGEN; rg.slots[1] = S_FINISH; rg.slots[2] = S_STEALTH; rg.slots[3] = S_KICK;
    rg.n_passives = 2; rg.passives[0] = A_POISON_TAL; rg.passives[1] = A_CHEATDEATH; rg.autoattack = 1;
    r->classes[0].detect_level = 400.0f; r->classes[1].detect_level = 400.0f;
    r->classes[0].stealth_level = 400.0f; r->classes[1].stealth_level = 400.0f;

    /* ---- ABI 9 fixtures: a friendly heal and shield (40 yd), a spell for friend or foe, a self heal, a HoT, a
     * plain ward; a heal-like shield (AF_HEAL_ABSORB), a 3 %-a-second HoT, a -50 % healing-taken debuff ---- */
    DuelSpellDef& fh = spell(S_FHEAL, SCHOOL_HOLY, DEF_NONE, 0, 0, 1500, POWER_MANA, 0, 0, 40, 0);
    fh.flags2 |= SF2_FRIENDLY; fh.n_effects = 1; fh.effects[0] = eff(EFF_HEAL_PCT, TGT_FRIEND, 0, 0, 0, 10.0f, -1);
    DuelSpellDef& fs = spell(S_FSHIELD, SCHOOL_HOLY, DEF_NONE, 0, 0, 1500, POWER_MANA, 0, 0, 40, 0);
    fs.flags2 |= SF2_FRIENDLY; fs.n_effects = 1; fs.effects[0] = eff(EFF_APPLY_AURA, TGT_FRIEND, 0, 0, 0, 0, A_HSHIELD);
    DuelSpellDef& ah = spell(S_ANYHIT, SCHOOL_HOLY, DEF_MAGIC, 0, 0, 1500, POWER_MANA, 0, 0, 30, SF_HOSTILE);
    ah.flags2 |= SF2_ANY_TARGET; ah.n_effects = 2;
    ah.effects[0] = eff(EFF_SCHOOL_DAMAGE, TGT_ENEMY, 100, 100, 0, 0, -1);
    ah.effects[1] = eff(EFF_HEAL_PCT, TGT_FRIEND, 0, 0, 0, 5.0f, -1);
    DuelSpellDef& sh = spell(S_SELFHEAL, SCHOOL_HOLY, DEF_NONE, 0, 0, 1500, POWER_MANA, 0, 0, 0, SF_NO_TARGET);
    sh.n_effects = 1; sh.effects[0] = eff(EFF_HEAL_PCT, TGT_SELF, 0, 0, 0, 20.0f, -1);
    DuelSpellDef& ho = spell(S_HOT, SCHOOL_NATURE, DEF_NONE, 0, 0, 1500, POWER_MANA, 0, 0, 0, SF_NO_TARGET);
    ho.n_effects = 1; ho.effects[0] = eff(EFF_APPLY_AURA, TGT_SELF, 0, 0, 0, 0, A_HOT);
    DuelSpellDef& wd = spell(S_WARD, SCHOOL_FROST, DEF_NONE, 0, 0, 1500, POWER_MANA, 0, 0, 0, SF_NO_TARGET);
    wd.n_effects = 1; wd.effects[0] = eff(EFF_APPLY_AURA, TGT_SELF, 0, 0, 0, 0, A_ABSORB);
    DuelAuraDef& hsh = aura(A_HSHIELD, 30000, 0, -1, 0, AF_HEAL_ABSORB, SCHOOL_HOLY);
    hsh.n_effects = 1; hsh.effects[0].type = AE_ABSORB; hsh.effects[0].value = 1000.0f;
    DuelAuraDef& hot = aura(A_HOT, 10000, 1000, -1, 0, 0, SCHOOL_NATURE);
    hot.n_effects = 1; hot.effects[0].type = AE_PERIODIC_HEAL_PCT; hot.effects[0].value = 3.0f;
    DuelAuraDef& ms = aura(A_MS, 10000, 0, -1, 0, AF_DEBUFF, SCHOOL_PHYSICAL);
    ms.n_effects = 1; ms.effects[0].type = AE_MOD_HEAL_TAKEN_PCT; ms.effects[0].value = -50.0f;
    /* ---- ABI 10 fixtures: a direct heal of 1000 (no spell-power part), Unrelenting Assault-like -50 % and Focused
     * Power-like +4 % healing done, a +15 % healing-taken buff, a shield that absorbs first (absorb_prio 1, 300) and
     * a heal-like one that absorbs last (absorb_prio -1, 1000) ---- */
    DuelSpellDef& dh = spell(S_DHEAL, SCHOOL_HOLY, DEF_MAGIC, 0, 0, 1500, POWER_MANA, 0, 0, 40, 0);
    dh.flags2 |= SF2_FRIENDLY; dh.n_effects = 1; dh.effects[0] = eff(EFF_HEAL, TGT_FRIEND, 1000, 1000, 0, 0, -1);
    DuelAuraDef& ua = aura(A_UA, 6000, 0, -1, 0, AF_DEBUFF, SCHOOL_PHYSICAL);
    ua.n_effects = 1; ua.effects[0].type = AE_MOD_HEAL_DONE_PCT; ua.effects[0].value = -50.0f;
    DuelAuraDef& fpa = aura(A_FP, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    fpa.n_effects = 1; fpa.effects[0].type = AE_MOD_HEAL_DONE_PCT; fpa.effects[0].value = 4.0f;
    DuelAuraDef& fwa = aura(A_FW, 8000, 0, -1, 0, 0, SCHOOL_HOLY);
    fwa.n_effects = 1; fwa.effects[0].type = AE_MOD_HEAL_TAKEN_PCT; fwa.effects[0].value = 15.0f;
    DuelAuraDef& shf = aura(A_SHFIRST, 12000, 0, -1, 0, 0, SCHOOL_HOLY);
    shf.n_effects = 1; shf.effects[0].type = AE_ABSORB; shf.effects[0].value = 300.0f; shf.absorb_prio = 1;
    DuelAuraDef& shl = aura(A_SHLAST, 30000, 0, -1, 0, 0, SCHOOL_HOLY);
    shl.n_effects = 1; shl.effects[0].type = AE_ABSORB; shl.effects[0].value = 1000.0f; shl.absorb_prio = -1;
    /* a triggered self heal (from a periodic trigger aura) and two heal-crit procs that energize 1 and 10 */
    DuelSpellDef& th = spell(S_THEAL, SCHOOL_HOLY, DEF_MAGIC, 0, 0, 0, POWER_MANA, 0, 0, 0, SF_NO_TARGET);
    th.n_effects = 1; th.effects[0] = eff(EFF_HEAL, TGT_SELF, 100, 100, 0, 0, -1);
    DuelAuraDef& tha = aura(A_TRIGHEAL, 10000, 1000, -1, 0, 0, SCHOOL_HOLY);
    tha.n_effects = 1; tha.effects[0].type = AE_PERIODIC_TRIGGER; tha.effects[0].misc = S_THEAL;
    DuelAuraDef& hpa = aura(A_HEALPROCS, 0, 0, -1, 0, AF_HIDDEN, SCHOOL_PHYSICAL);
    hpa.n_effects = 2; hpa.effects[0].type = AE_PROC; hpa.effects[0].misc = P_HCRIT_ANY;
    hpa.effects[1].type = AE_PROC; hpa.effects[1].misc = P_HCRIT_TRIG;
    for (int pi = P_HCRIT_ANY; pi <= P_HCRIT_TRIG; ++pi) {
        DuelProcDef& pd = r->procs[pi];
        pd.events = PE_HEAL_CRIT; pd.chance = 100.0f; pd.action = PA_ENERGIZE; pd.aura = -1; pd.spell = -1;
        pd.value = pi == P_HCRIT_ANY ? 1.0f : 10.0f;
        pd.cond = pi == P_HCRIT_TRIG ? PC_TRIGGERED_OK : 0u;
    }
    /* ---- ABI 11 fixtures ---- */
    DuelSpellDef& d1 = spell(S_DISPEL1, SCHOOL_HOLY, DEF_MAGIC, 0, 0, 1500, POWER_MANA, 0, 0, 30, SF_HOSTILE);
    d1.flags2 |= SF2_ANY_TARGET; d1.n_effects = 2;
    d1.effects[0] = eff(EFF_DISPEL, TGT_ENEMY, 1, 1, 0, 0, -1); d1.effects[0].misc = 1 << DISPEL_MAGIC; d1.effects[0].side = 2;
    d1.effects[1] = eff(EFF_DISPEL, TGT_FRIEND, 1, 1, 0, 0, -1); d1.effects[1].misc = 1 << DISPEL_MAGIC; d1.effects[1].side = 1;
    DuelSpellDef& swd = spell(S_SWD, SCHOOL_SHADOW, DEF_MAGIC, 0, 0, 1500, POWER_MANA, 0, 0, 30, SF_HOSTILE);
    swd.n_effects = 2;
    swd.effects[0] = eff(EFF_BACKLASH, TGT_ENEMY, 0, 0, 0, 0, A_BACKLASH);
    swd.effects[1] = eff(EFF_SCHOOL_DAMAGE, TGT_ENEMY, 1000, 1000, 0, 0, -1);
    DuelAuraDef& b0 = aura(A_BUFFR0, 30000, 0, -1, 0, 0, SCHOOL_HOLY);
    b0.dispel = DISPEL_MAGIC; b0.owner_class = -1; b0.n_effects = 1; b0.effects[0].type = AE_MOD_DODGE_PCT;
    DuelAuraDef& b100 = aura(A_BUFFR100, 30000, 0, -1, 0, 0, SCHOOL_HOLY);
    b100.dispel = DISPEL_MAGIC; b100.dispel_resist = 100; b100.owner_class = 1; b100.n_effects = 1;
    b100.effects[0].type = AE_MOD_PARRY_PCT;
    DuelAuraDef& bk = aura(A_BACKLASH, 1000, 1000, -1, 0, AF_HIDDEN | AF_REMOVE_ON_KILL, SCHOOL_SHADOW);
    bk.n_effects = 1; bk.effects[0].type = AE_PERIODIC_DAMAGE;
    DuelClassDef& hl = r->classes[3];   /* class 3: a healer (mana, no weapon) */
    hl = r->classes[0];
    hl.n_slots = 9; hl.slots[0] = S_FHEAL; hl.slots[1] = S_FSHIELD; hl.slots[2] = S_ANYHIT; hl.slots[3] = S_SELFHEAL;
    hl.slots[4] = S_HOT; hl.slots[5] = S_WARD; hl.slots[6] = S_BOLT; hl.slots[7] = S_NOVA; hl.slots[8] = S_DHEAL;
    hl.n_slots = 11; hl.slots[9] = S_DISPEL1; hl.slots[10] = S_SWD;   /* ABI 11 */
    return r;
}

static DuelConfig make_cfg(int n) {
    DuelConfig c;
    memset(&c, 0, sizeof c);
    c.num_envs = n; c.num_threads = 1; c.tick_ms = 50; c.frame_skip = 2; c.max_ticks = 100000;
    c.arena_shape = ARENA_CIRCLE; c.arena_radius = 200.0f; c.spawn_dist_min = 20; c.spawn_dist_max = 20;
    c.spawn_facing = 1; c.reward_win = 1; c.reward_loss = -1; c.reward_timeout = -1;
    c.countdown_ms = 0; c.flag_out_radius = 0; c.record_events = 1;
    return c;
}

/* A fresh single env: mage (0) at the origin facing +x, warrior (1) at (d, 0) facing -x. */
struct T {
    DuelRuleset* r; DuelSim* s; Env* e; Ctx c;
    T(float d, uint32_t dbg = 0, uint64_t seed = 1, int cls1 = 1) {
        r = make_rules();
        DuelConfig cfg = make_cfg(1);
        char err[256] = {0};
        s = duel_create(r, &cfg, err, 256);
        if (!s) { printf("create failed: %s\n", err); exit(2); }
        s->envs[0].cls[1] = cls1;
        duel_env_reset(s, 0, seed);
        e = &s->envs[0];
        e->debug = dbg;
        place(0, 0.0f, 0.0f, 0.0f);
        place(1, d, 0.0f, DUEL_PI);
        c = Ctx{s, e, &s->r};
    }
    ~T() { duel_destroy(s); free(r); }
    void place(int k, float x, float y, float f) { e->u[k].x = x; e->u[k].y = y; e->u[k].facing = f; }
    int cast(int k, int spell) { return try_cast(c, k, spell, false); }
    void tick(int n = 1) { for (int i = 0; i < n; ++i) env_tick(s, e); }
    Unit& u(int k) { return e->u[k]; }
    std::vector<DuelEvent> events() {
        std::vector<DuelEvent> v(DUEL_EVENT_RING);
        int n = duel_env_drain_events(s, 0, v.data(), (int)v.size());
        v.resize(n);
        return v;
    }
    int last_damage(int src = -1) {
        int amt = -1;
        for (auto& ev : events()) if (ev.type == EV_DAMAGE && (src < 0 || ev.src == src)) amt = ev.amount;
        return amt;
    }
};

/* ---- tests -------------------------------------------------------------------- */
static void test_spell_damage_resilience() {
    /* Bolt 1000 flat, no SP; target resilience R. Expected per mechanics_damage_stats §5:
     * dmg -= floor(dmg * min(2*R/94.2712, 100)/100). */
    for (float R : {0.0f, 500.0f, 1200.0f}) {
        T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
        t.s->r.classes[1].resilience = R;
        CHECK(t.cast(0, S_BOLT) == FAIL_NONE, "bolt cast");
        t.events();
        t.tick(41);
        float p = fminf(2.0f * R / 94.2712f, 100.0f);
        int exp = 1000 - (int)floorf(1000.0f * p / 100.0f);
        int got = t.last_damage(0);
        CHECK(got == exp, "bolt vs res %.0f: got %d want %d", R, got, exp);
    }
}

static void test_spell_crit_resilience() {
    /* crit: dmg = floor(1000*1.5) = 1500; crit reduction min(2.2*r,33)%, then 2*r%. */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_CRIT);
    float R = 1000.0f;
    t.s->r.classes[1].resilience = R;
    t.cast(0, S_BOLT);
    t.events();
    t.tick(41);
    float r = R / 94.2712f;
    float d = 1500.0f;
    d -= floorf(d * fminf(2.2f * r, 33.0f) / 100.0f);
    d -= floorf(d * fminf(2.0f * r, 100.0f) / 100.0f);
    CHECK(t.last_damage(0) == (int)d, "crit vs res: got %d want %d", t.last_damage(0), (int)d);
}

static void test_spell_miss_rate() {
    /* 4% base miss vs a same-level player, irand(1,10000) < 400 -> 3.99%. */
    T t(20.0f);
    int miss = 0, n = 200000;
    for (int i = 0; i < n; ++i) miss += (roll_pct(t.e, 0.0f), 0);   /* keep RNG warm */
    for (int i = 0; i < n; ++i) {
        int32_t hit = 9600, tmp = 10000 - hit;
        if (rng_int(t.e, 1, 10000) < tmp) ++miss;
    }
    double rate = (double)miss / n;
    CHECK(NEAR(rate, 0.0399, 0.0015), "spell miss rate %.4f", rate);
}

static void test_cast_time_haste_gcd() {
    /* 10% haste: cast int(2000/1.1)=1818 ms; GCD int(1500/1.1)=1363 ms; cast completes after
     * ceil(1818/50)=37 ticks (the first decrement happens in the casting tick). */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.s->r.classes[0].spell_haste = 10.0f;
    CHECK(t.cast(0, S_BOLT) == FAIL_NONE, "cast");
    CHECK(t.u(0).cast_total_ms == 1818, "cast total %d", t.u(0).cast_total_ms);
    CHECK(t.u(0).gcd_ms == 1363, "gcd %d", t.u(0).gcd_ms);
    t.tick(36);
    CHECK(t.u(0).cast_spell == S_BOLT, "still casting after 36 ticks");
    t.tick(1);
    CHECK(t.u(0).cast_spell < 0, "cast finished on tick 37");
    /* 60% haste clamps the GCD at 1000 */
    T t2(20.0f);
    t2.s->r.classes[0].spell_haste = 60.0f;
    t2.cast(0, S_LANCE);
    CHECK(t2.u(0).gcd_ms == 1000, "gcd floor %d", t2.u(0).gcd_ms);
}

static void test_pushback() {
    /* 500 ms per hit, max 2, never above the full cast time. DoT ticks: none. */
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.u(1).swing_ms = 100000;                    /* no swings while setting up */
    t.cast(0, S_BOLT);
    t.tick(10);                                  /* 1500 ms left */
    int before = t.u(0).cast_remaining_ms;
    Ctx& c = t.c;
    (void)c;
    t.u(1).swing_ms = 0;
    t.tick(1);                                   /* warrior swings (in range, facing) */
    CHECK(t.u(0).pushbacks == 1, "pushbacks %d", t.u(0).pushbacks);
    CHECK(t.u(0).cast_remaining_ms == before - 50 + 500, "pushed %d -> %d", before, t.u(0).cast_remaining_ms);
}

static void test_move_cancels_cast_refunds_gcd() {
    T t(20.0f);
    int32_t a[6] = {1 + 0, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};    /* slot 0 = Bolt */
    env_decide(t.s, t.e, a);
    CHECK(t.u(0).cast_spell == S_BOLT && t.u(0).gcd_ms > 0, "cast started with GCD");
    int32_t mv[6] = {0, MV_FWD, FC_KEEP, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, mv);
    CHECK(t.u(0).cast_spell < 0, "movement cancelled the cast");
    CHECK(t.u(0).gcd_ms == 0, "GCD refunded on cancel (got %d)", t.u(0).gcd_ms);
    /* a cast-time spell requested with a movement input fails (SPELL_FAILED_MOVING); the unit keeps moving */
    int32_t both[6] = {1, MV_FWD, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, both);
    CHECK(t.u(0).cast_spell < 0 && t.u(0).move_dir == MV_FWD, "no cast-time spell while moving");
}

static void test_dr_and_pvp_cap() {
    /* Frost-Nova-like root, 8 s, CONTROLLED_ROOT: 8000, 4000, 2000, immune; reset 15 s after removal. */
    T t(5.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    int durations[4];
    for (int i = 0; i < 4; ++i) {
        int idx = aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
        durations[i] = idx >= 0 ? t.u(1).auras[idx].duration_ms : 0;
        if (idx >= 0) aura_remove_at(t.c, 1, idx, false);
    }
    CHECK(durations[0] == 8000 && durations[1] == 4000 && durations[2] == 2000 && durations[3] == 0,
          "DR durations %d %d %d %d", durations[0], durations[1], durations[2], durations[3]);
    t.tick(15000 / 50 + 1);
    int idx = aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    CHECK(idx >= 0 && t.u(1).auras[idx].duration_ms == 8000, "DR reset after 15 s");
    /* PvP cap first, then DR: 50 s -> 10 s -> 5 s */
    T t2(5.0f);
    int a1 = aura_apply(t2.c, 0, 1, A_CAPPED, S_INSTANT, 0.0f, false);
    int d1 = t2.u(1).auras[a1].duration_ms;
    aura_remove_at(t2.c, 1, a1, false);
    int a2 = aura_apply(t2.c, 0, 1, A_CAPPED, S_INSTANT, 0.0f, false);
    CHECK(d1 == 10000 && t2.u(1).auras[a2].duration_ms == 5000, "cap then DR: %d, %d", d1, t2.u(1).auras[a2].duration_ms);
}

static void test_break_threshold() {
    /* Root breaks once accumulated damage reaches 2652 (caster level 80). */
    T t(5.0f);
    int idx = aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    CHECK(idx >= 0 && (t.u(1).state & US_ROOTED), "rooted");
    t.u(1).auras[idx].break_left = 2652.0f;
    /* 2000 damage: still rooted; +700: broken */
    t.u(1).hp = 30000;
    extern void test_deal(Ctx & c, int src, int dst, float dmg);
    test_deal(t.c, 0, 1, 2000.0f);
    CHECK(t.u(1).state & US_ROOTED, "2000 < 2652 keeps the root");
    test_deal(t.c, 0, 1, 700.0f);
    CHECK(!(t.u(1).state & US_ROOTED), "2700 >= 2652 breaks the root");
}

static void test_snares_strongest_only() {
    T t(10.0f);
    aura_apply(t.c, 0, 1, A_SNARE40, S_BOLT, 0.0f, false);
    aura_apply(t.c, 0, 1, A_SNARE50, S_BOLT, 0.0f, false);
    CHECK(NEAR(t.u(1).speed_mult, 0.5f, 1e-6), "speed %.3f (want 0.5, strongest slow only)", t.u(1).speed_mult);
    int idx = aura_find(t.u(1), A_SNARE50, -1);
    CHECK(t.u(1).auras[idx].duration_ms == 10000, "15 s snare capped to 10 s in PvP");
}

static void test_melee_ranges() {
    T t(5.5f);
    CHECK(!in_melee_range(t.c, 1, 0), "auto-attack: 5.5 yd standing is out of range");
    t.u(0).lee_move = 1; t.u(1).lee_move = 1;
    CHECK(in_melee_range(t.c, 1, 0), "auto-attack: 5.5 yd in range with leeway (7.66)");
    t.u(0).lee_move = 0; t.u(1).lee_move = 0;
    CHECK(spell_in_range(t.c, 1, S_STRIKE, 0.0f), "melee ability reaches 6.0 yd (AC quirk)");
    t.place(1, 6.2f, 0, DUEL_PI);
    CHECK(!spell_in_range(t.c, 1, S_STRIKE, 0.0f), "6.2 yd out of ability range standing");
    t.u(0).lee_move = 1; t.u(1).lee_move = 1;
    CHECK(spell_in_range(t.c, 1, S_STRIKE, 0.0f), "6.2 yd in ability range when both move (10.66)");
    /* 30 yd spell: d < 33 at start, d < 36 at completion */
    t.place(1, 32.9f, 0, DUEL_PI);
    CHECK(spell_in_range(t.c, 0, S_BOLT, 0.0f), "32.9 < 33 in range at start");
    t.place(1, 35.5f, 0, DUEL_PI);
    CHECK(!spell_in_range(t.c, 0, S_BOLT, 0.0f) && spell_in_range(t.c, 0, S_BOLT, 1.0f), "35.5: completion leeway only");
}

static void test_charge() {
    /* stun at cast, rage +15, travel at 28 yd/s to a point 1.5 yd short of the target */
    T t(20.0f);
    CHECK(t.cast(1, S_CHARGE) == FAIL_NONE, "charge ok at 20 yd");
    CHECK(t.u(0).state & US_STUNNED, "stun lands at cast time");
    CHECK(NEAR(t.u(1).power, 15.0f, 1e-4), "rage %.1f", t.u(1).power);
    CHECK(NEAR(t.u(1).charge_tx, 1.5f, 1e-3), "destination x %.3f", t.u(1).charge_tx);
    int ticks = 0;
    while (t.u(1).charging && ticks < 100) { t.tick(); ++ticks; }
    /* 18.5 yd at 1.4 yd/tick -> 14 ticks */
    CHECK(ticks == 14, "arrival after %d ticks (want 14)", ticks);
    T t2(9.0f);
    CHECK(t2.cast(1, S_CHARGE) == FAIL_RANGE, "9 yd < 8+3 is too close");
    T t3(20.0f);
    aura_apply(t3.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    CHECK(t3.cast(1, S_CHARGE) == FAIL_ROOTED, "charge fails while rooted");
}

static void test_white_rage() {
    /* 1000-1000 weapon, AP 1400, speed 3.6: weapon roll 1000 + 1400/14*3.6 = 1360; armor 1000:
     * ceil(1360*(1 - 1000/16232.5)) = 1277. rage: r = 1277/453.32216*7.5 = 21.13, f = uint32(3.6*3.5) = 12,
     * add = min((21.13+12)/2, 2r) = 16.56 -> 16.5 (0.1 truncation). */
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.u(1).swing_ms = 0;
    t.tick(1);
    int dmg = t.last_damage(1);
    CHECK(dmg == 1277, "white damage %d (want 1277)", dmg);
    float r = 1277.0f / 453.32216f * 7.5f;
    float add = floorf(fminf((r + 12.0f) / 2.0f, 2.0f * r) * 10.0f) / 10.0f;
    CHECK(NEAR(t.u(1).power, add, 1e-3), "rage %.2f want %.2f", t.u(1).power, add);
    CHECK(t.u(1).swing_ms == 3600, "swing timer reset to full 3600 (got %d)", t.u(1).swing_ms);
}

static void test_armor_and_arp() {
    /* Strike: normalized 1000 + 1400/14*3.3 = 1330, +380 fixed = 1710 vs 1000 armor, 30% ArP:
     * maxpen = min((1000+15232.5)/3, 1000) = 1000 -> armor 700 -> ceil(1710*(1-700/15932.5)) = 1635 */
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.s->r.classes[1].armor_pen_pct = 30.0f;
    t.u(1).power = 100;
    CHECK(t.cast(1, S_STRIKE) == FAIL_NONE, "strike");
    int got = t.last_damage(1);
    int want = (int)ceilf(1710.0f * (1.0f - 700.0f / (700.0f + 15232.5f)));
    CHECK(got == want, "strike %d want %d", got, want);
}

static void test_avoidance_rules() {
    /* casting or stunned victims cannot dodge or parry; players can't dodge from behind */
    T t(3.0f);
    t.s->r.classes[0].dodge = 100.0f;      /* would dodge everything */
    int dodged = 0;
    for (int i = 0; i < 200; ++i) { extern int test_yellow(Ctx & c, int a, int v); dodged += test_yellow(t.c, 1, 0) == OUT_DODGE; }
    CHECK(dodged > 150, "dodge works normally (%d/200)", dodged);
    t.u(0).cast_spell = S_BOLT;
    dodged = 0;
    for (int i = 0; i < 200; ++i) { extern int test_yellow(Ctx & c, int a, int v); dodged += test_yellow(t.c, 1, 0) == OUT_DODGE; }
    CHECK(dodged == 0, "no dodge while casting (%d)", dodged);
    t.u(0).cast_spell = -1;
    t.place(0, 0, 0, DUEL_PI);              /* victim faces away: attacker behind */
    dodged = 0;
    for (int i = 0; i < 200; ++i) { extern int test_yellow(Ctx & c, int a, int v); dodged += test_yellow(t.c, 1, 0) == OUT_DODGE; }
    CHECK(dodged == 0, "no dodge from behind (%d)", dodged);
}

static void test_fof_and_shatter() {
    /* FoF: 2 charges; Lance x3 when the caster has FoF (frozen treatment), charges spent per cast. */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    aura_apply(t.c, 0, 0, A_FOF, -1, 0.0f, true);
    t.events();
    t.cast(0, S_LANCE);
    t.u(0).gcd_ms = 0;
    CHECK(t.last_damage(0) == 600, "lance x3 with FoF: %d", t.last_damage(0));
    t.cast(0, S_LANCE);
    t.u(0).gcd_ms = 0;
    CHECK(t.last_damage(0) == 600, "second FoF lance x3");
    CHECK(aura_find(t.u(0), A_FOF, -1) < 0, "FoF gone after 2 charges");
    t.cast(0, S_LANCE);
    CHECK(t.last_damage(0) == 200, "third lance x1: %d", t.last_damage(0));
    /* Shatter: +50 crit vs frozen. With 0 base crit, a frozen target must crit about half the time. */
    T t2(20.0f, DBG_FORCE_HIT);
    aura_apply(t2.c, 0, 1, A_PROCROOT, -1, 0.0f, false);
    t2.u(1).auras[aura_find(t2.u(1), A_PROCROOT, -1)].remaining_ms = 1 << 29;
    int crits = 0, n = 4000;
    for (int i = 0; i < n; ++i) {
        t2.u(0).gcd_ms = 0;
        t2.u(0).power = t2.u(0).max_power;
        t2.events();
        t2.cast(0, S_LANCE);
        for (auto& ev : t2.events()) if (ev.type == EV_DAMAGE && ev.outcome == OUT_CRIT) ++crits;
        t2.u(1).hp = t2.u(1).max_hp;
    }
    CHECK(NEAR((double)crits / n, 0.5, 0.03), "shatter crit rate %.3f", (double)crits / n);
}

static void test_proc_icd() {
    /* Rend ticks every 3 s; the proc (100%, ICD 5800) fires on ticks 1, 3, 5 -> 3 times in 15 s */
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    aura_apply(t.c, 1, 0, A_REND, S_REND, 0.0f, false);
    t.events();
    int procs = 0, ticks = 0;
    for (int i = 0; i < 15000 / 50 + 2; ++i) {
        t.tick();
        for (auto& ev : t.events()) {
            if (ev.type == EV_PROC && ev.src == 1) ++procs;
            if (ev.type == EV_DAMAGE && ev.src == 1 && (ev.flags & 1)) ++ticks;
        }
        t.u(1).swing_ms = 100000;   /* no white swings */
    }
    CHECK(ticks == 5, "rend ticks %d", ticks);
    CHECK(procs == 3, "ICD-limited procs %d (want 3)", procs);
}

static void test_enable_window_consumed() {
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.u(1).power = 100;
    CHECK(t.cast(1, S_ENABLED) == FAIL_NOT_ENABLED, "needs the window");
    aura_apply(t.c, 1, 1, A_WINDOW, -1, 0.0f, true);
    CHECK(t.cast(1, S_ENABLED) == FAIL_NONE, "castable inside the window");
    CHECK(aura_find(t.u(1), A_WINDOW, -1) < 0, "window consumed");
}

static void test_first_lethal_hit_ends_duel() {
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.u(0).hp = 10; t.u(1).hp = 10;
    extern void test_deal(Ctx & c, int src, int dst, float dmg);
    test_deal(t.c, 0, 1, 100.0f);
    test_deal(t.c, 1, 0, 100.0f);    /* the duel is over: must not land */
    CHECK(!unit_alive(t.u(1)) && unit_alive(t.u(0)), "only the first lethal hit lands");
}

static void test_blink_frees_and_moves() {
    T t(20.0f);
    aura_apply(t.c, 1, 0, A_STUN, S_CHARGE, 0.0f, false);
    CHECK(t.u(0).state & US_STUNNED, "stunned");
    CHECK(t.cast(0, S_BLINK) == FAIL_NONE, "blink usable while stunned");
    CHECK(!(t.u(0).state & US_STUNNED), "stun removed");
    CHECK(NEAR(t.u(0).x, 20.0f, 1e-3), "blinked 20 yd along facing (x=%.2f)", t.u(0).x);
}

static void test_spell_queue() {
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.cast(0, S_LANCE);                         /* GCD 1500 */
    t.tick(23);                                 /* GCD left 350 ms */
    int32_t a[6] = {3, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};   /* slot 2 = Lance, queueable */
    env_decide(t.s, t.e, a);
    CHECK((t.u(0).n_queue == 1 && t.u(0).queue[0] == S_LANCE), "queued within 400 ms of GCD end");
    t.events();
    int fired_at = -1;
    for (int i = 1; i <= 10 && fired_at < 0; ++i) {
        t.tick();
        for (auto& ev : t.events()) if (ev.type == EV_CAST_SUCCESS && ev.src == 0) fired_at = i;
    }
    CHECK(fired_at == 8, "queued lance fired on the first tick after the GCD (tick %d)", fired_at);
}

static void test_charged_crit_buff() {
    /* Juggernaut-style buff (+100 crit, 1 charge): applies to the Strike that spends it (review C1) */
    T t(3.0f, DBG_FORCE_HIT);
    auto strike_crit = [&]() {
        t.u(1).power = 100; t.u(1).cd_ms[S_STRIKE] = 0; t.u(1).gcd_ms = 0;
        t.events();
        CHECK(t.cast(1, S_STRIKE) == FAIL_NONE, "strike");
        int out = -1;
        for (auto& ev : t.events()) if (ev.type == EV_DAMAGE && ev.src == 1 && ev.spell == S_STRIKE) out = ev.outcome;
        return out == OUT_CRIT;
    };
    aura_apply(t.c, 1, 1, A_JUGG, -1, 0.0f, true);
    CHECK(strike_crit(), "the charged +100%% crit counts for the cast that spends it");
    CHECK(aura_find(t.u(1), A_JUGG, -1) < 0, "buff spent");
    CHECK(!strike_crit(), "next strike: 0%% base crit again");
}

static void test_swing_rescale() {
    /* MOD_ATTACK_SPEED_PCT -25: a running swing is rescaled (x1.25 remaining), removal scales back,
     * and a slow present at the reset lengthens the whole next swing (review M1) */
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.u(1).swing_ms = 0;
    t.tick(1);
    CHECK(t.u(1).swing_ms == 3600, "timer after the swing %d", t.u(1).swing_ms);
    t.tick(20);
    CHECK(t.u(1).swing_ms == 2600, "timer 1 s later %d", t.u(1).swing_ms);
    aura_apply(t.c, 0, 1, A_SLOW, -1, 0.0f, true);
    CHECK(t.u(1).swing_ms == 3250, "slowed remaining 2600*1.25 = 3250 (got %d)", t.u(1).swing_ms);
    aura_remove_at(t.c, 1, aura_find(t.u(1), A_SLOW, -1), false);
    CHECK(t.u(1).swing_ms == 2600, "restored %d", t.u(1).swing_ms);
    aura_apply(t.c, 0, 1, A_SLOW, -1, 0.0f, true);
    t.u(1).swing_ms = 1;
    t.tick(1);
    CHECK(t.u(1).swing_ms == 4500, "slowed full swing 3600*1.25 = 4500 (got %d)", t.u(1).swing_ms);
}

static void test_charge_speed_cap() {
    /* SPEED_CHARGE 42, capped at max(28, 4 x run speed): 7.56 yd/s -> 30.24 yd/s; snared -> 28 */
    T t(20.0f);
    t.s->r.classes[1].speed = 7.56f;
    CHECK(t.cast(1, S_CHARGE) == FAIL_NONE, "charge");
    CHECK(NEAR(t.u(1).charge_speed, 30.24f, 1e-3), "charge speed %.3f", t.u(1).charge_speed);
    int ticks = 0;
    while (t.u(1).charging && ticks < 100) { t.tick(); ++ticks; }
    CHECK(ticks == 13, "18.5 yd at 1.512 yd/tick -> 13 ticks (got %d)", ticks);
    T t2(20.0f);
    t2.s->r.classes[1].speed = 7.56f;
    aura_apply(t2.c, 0, 1, A_SNARE50, -1, 0.0f, false);
    CHECK(t2.cast(1, S_CHARGE) == FAIL_NONE, "charge while snared");
    CHECK(NEAR(t2.u(1).charge_speed, 28.0f, 1e-4), "snared: 4 x 3.78 < 28 -> 28 (%.2f)", t2.u(1).charge_speed);
}

static void test_projectile_launch() {
    /* flight floor(max(5, d - CR_caster) / speed * 1000); damage and the frozen check at launch */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.s->r.spells[S_LANCE].speed = 38.0f;
    CHECK(t.cast(0, S_LANCE) == FAIL_NONE, "lance");
    CHECK(t.e->n_proj == 1 && t.e->proj[0].land_ms == 486, "flight %d ms (want 486)",
          t.e->n_proj ? t.e->proj[0].land_ms : -1);
    aura_apply(t.c, 0, 1, A_PROCROOT, -1, 0.0f, false);   /* frozen while the lance flies */
    t.events();
    t.tick(12);
    CHECK(t.e->n_proj == 0, "landed");
    CHECK(t.last_damage(0) == 200, "launched at a non-frozen target: x1 (%d)", t.last_damage(0));
}

static void test_queue_rule() {
    /* AzerothCore: not executable now, and GCD, cooldown and current cast all end within 400 ms */
    T t(20.0f);
    Unit& u = t.u(0);
    u.gcd_ms = 300;
    CHECK(cast_queueable(t.c, 0, S_LANCE), "GCD 300 ms left: queueable");
    u.cd_ms[S_NOVA] = 1000;
    CHECK(!cast_queueable(t.c, 0, S_NOVA), "GCD ok, cooldown 1000 ms: not queueable");
    u.gcd_ms = 1000; u.cd_ms[S_NOVA] = 300;
    CHECK(!cast_queueable(t.c, 0, S_NOVA), "cooldown ok, GCD 1000 ms: not queueable");
    u.gcd_ms = 0; u.cast_spell = S_BOLT; u.cast_remaining_ms = 300;
    CHECK(cast_queueable(t.c, 0, S_LANCE), "cast ends in 300 ms: queueable");
    u.cast_remaining_ms = 900;
    CHECK(!cast_queueable(t.c, 0, S_LANCE), "cast ends in 900 ms: not queueable");
    u.cast_spell = -1;
    CHECK(!cast_queueable(t.c, 0, S_NOVA), "only the cooldown blocks: executable now (fails NOT_READY)");
}

static void test_queue_holds_until_executable() {
    /* no expiry: a request with 381 ms of GCD left fires on the first tick after the GCD (QA D5) */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.cast(0, S_LANCE);
    t.u(0).gcd_ms = 381;
    int32_t a[6] = {3, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, a);
    CHECK((t.u(0).n_queue == 1 && t.u(0).queue[0] == S_LANCE), "queued");
    t.events();
    int fired = -1;
    for (int i = 1; i <= 12 && fired < 0; ++i) {
        t.tick();
        for (auto& ev : t.events()) if (ev.type == EV_CAST_SUCCESS && ev.src == 0) fired = i;
    }
    CHECK(fired == 9, "fired on tick %d (want 9)", fired);
    /* AzerothCore quirk: it fires once the GCD clears even with cooldown left, then fails NOT_READY */
    T t2(20.0f);
    t2.u(0).gcd_ms = 200; t2.u(0).cd_ms[S_NOVA] = 350;
    int32_t n[6] = {2, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t2.s, t2.e, n);
    CHECK((t2.u(0).n_queue == 1 && t2.u(0).queue[0] == S_NOVA), "queued behind the GCD");
    t2.events();
    int at = -1, why = -1;
    for (int i = 1; i <= 10 && at < 0; ++i) {
        t2.tick();
        for (auto& ev : t2.events()) if (ev.type == EV_CAST_FAIL && ev.src == 0) { at = i; why = ev.extra; }
    }
    CHECK(at == 5 && why == FAIL_COOLDOWN, "fired on tick %d with fail %d (want 5, cooldown)", at, why);
}

static void test_moving_blocks_cast_time_spells() {
    /* Spell::prepare: SPELL_FAILED_MOVING for cast-time spells; instants are fine; rooted = not moving */
    T t(20.0f);
    int32_t a[6] = {1, MV_BACK, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, a);
    CHECK(t.u(0).cast_spell < 0 && t.u(0).move_dir == MV_BACK, "Bolt refused while backpedalling");
    t.tick(1);
    CHECK(t.u(0).x < -0.2f, "kept moving (x=%.3f)", t.u(0).x);
    t.events();
    int32_t b[6] = {3, MV_BACK, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, b);
    bool cast = false;
    for (auto& ev : t.events()) if (ev.type == EV_CAST_SUCCESS && ev.src == 0) cast = true;
    CHECK(cast, "instant Lance while moving");
    T t2(20.0f);
    aura_apply(t2.c, 1, 0, A_ROOT, -1, 0.0f, false);
    env_decide(t2.s, t2.e, a);
    CHECK(t2.u(0).cast_spell == S_BOLT, "rooted: a held move key doesn't block the cast");
    aura_remove_at(t2.c, 0, aura_find(t2.u(0), A_ROOT, -1), false);
    t2.tick(1);   /* no new decision: the key is still held */
    CHECK(t2.u(0).cast_spell < 0, "root gone: the held key moves at once and cancels the cast");
}

static void test_movement_before_updates() {
    /* every unit moves before any unit updates (Map::Update): a target running out of reach this
     * tick is out of reach for the chaser's swing, whichever unit updates first (review M1) */
    int swings = 0;
    for (uint64_t seed = 1; seed <= 30; ++seed) {
        T t(4.9f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT, seed);
        int32_t a[6] = {0, MV_FWD, FC_AWAY, 0, MV_NONE, FC_TARGET};
        env_decide(t.s, t.e, a);
        t.events();
        t.tick(1);
        swings += t.last_damage(1) > 0;
    }
    CHECK(swings == 0, "the swing used a stale position in %d of 30 runs", swings);
}

static void test_projectile_from_decision() {
    /* the flight starts with the first update after the launch: 486 ms = landing in the 11th tick */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.s->r.spells[S_LANCE].speed = 38.0f;
    int32_t a[6] = {3, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, a);
    t.events();
    int landed = -1;
    for (int i = 1; i <= 15 && landed < 0; ++i) {
        t.tick();
        if (t.last_damage(0) > 0) landed = i;
    }
    CHECK(landed == 11, "landed in tick %d (want 11)", landed);
}

static void test_aoe_reach_per_effect() {
    /* each enemy effect keeps its own radius (review m3) */
    T t(7.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.s->r.spells[S_NOVA].effects[1].radius = 4.0f;
    CHECK(t.cast(0, S_NOVA) == FAIL_NONE, "nova");
    CHECK(t.last_damage(0) == 100, "10 yd damage effect hits at 7 yd");
    CHECK(!(t.u(1).state & US_ROOTED), "4 yd root effect does not");
}

static void test_charged_crit_any_spell() {
    /* a charged crit buff for any spell (misc -1) counts and is spent (review m4) */
    T t(20.0f, DBG_FORCE_HIT);
    aura_apply(t.c, 0, 0, A_CRITANY, -1, 0.0f, true);
    t.events();
    t.cast(0, S_LANCE);
    int out = -1;
    for (auto& ev : t.events()) if (ev.type == EV_DAMAGE && ev.src == 0) out = ev.outcome;
    CHECK(out == OUT_CRIT && aura_find(t.u(0), A_CRITANY, -1) < 0, "crit and spent (outcome %d)", out);
}

static void test_cast_procs_after_launch() {
    /* CAST-phase procs come after the launch: a buff from casting Lance can't help that Lance (review m6) */
    T t(20.0f, DBG_FORCE_HIT);
    aura_apply(t.c, 0, 0, A_CASTTAL, -1, 0.0f, true);
    auto lance_crit = [&]() {
        t.u(0).gcd_ms = 0;
        t.events();
        t.cast(0, S_LANCE);
        int out = -1;
        for (auto& ev : t.events()) if (ev.type == EV_DAMAGE && ev.src == 0) out = ev.outcome;
        return out == OUT_CRIT;
    };
    CHECK(!lance_crit() && aura_find(t.u(0), A_CASTBUFF, -1) >= 0, "first Lance: no crit, buff applied after");
    CHECK(lance_crit(), "second Lance: crit from the buff");
}

static void test_cc_taken_from_dr_immune() {
    /* a DR-immune root still procs Second Wind: the hit counts (review m2) */
    T t(20.0f);
    aura_apply(t.c, 1, 1, A_CCTAL, -1, 0.0f, true);
    for (int i = 0; i < 3; ++i) aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    aura_remove_at(t.c, 1, aura_find(t.u(1), A_WINDOW, -1), false);
    CHECK(aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false) < 0, "fourth root: immune");
    CHECK(aura_find(t.u(1), A_WINDOW, -1) >= 0, "CC_TAKEN still fired");
}

static void test_dr_reset_needs_more_than_15s() {
    /* GetDiminishing resets only when more than 15000 ms passed (QA D2) */
    T t(5.0f);
    int idx = aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    aura_remove_at(t.c, 1, idx, false);
    t.tick(300);
    idx = aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    CHECK(idx >= 0 && t.u(1).auras[idx].duration_ms == 4000, "at 15000 ms: still diminished (%d)",
          idx >= 0 ? t.u(1).auras[idx].duration_ms : -1);
    aura_remove_at(t.c, 1, idx, false);
    t.tick(301);
    idx = aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    CHECK(idx >= 0 && t.u(1).auras[idx].duration_ms == 8000, "at 15050 ms: reset");
}

static void test_mana_regen_rules() {
    /* five-second rule until > 5000 ms after the spend (QA D3); integer mana, fraction carried (QA D4) */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.s->r.classes[0].mp5_casting = 0.0f;
    t.s->r.classes[0].mp5_not_casting = 500.0f;   /* 5 mana per tick outside the rule */
    t.u(0).power = 1000.0f;
    CHECK(t.cast(0, S_LANCE) == FAIL_NONE, "lance (50 mana)");
    t.tick(100);
    CHECK(NEAR(t.u(0).power, 950.0f, 1e-4), "still inside the rule at 5000 ms (%.1f)", t.u(0).power);
    t.tick(1);
    CHECK(NEAR(t.u(0).power, 955.0f, 1e-4), "regen after 5000 ms (%.1f)", t.u(0).power);
    T t2(20.0f);
    t2.s->r.classes[0].mp5_casting = t2.s->r.classes[0].mp5_not_casting = 3.7f;
    t2.u(0).power = 1000.0f;
    t2.tick(100);
    CHECK(t2.u(0).power == 1003.0f, "3.7 mana over 5 s -> +3 whole, 0.7 carried (%.4f)", t2.u(0).power);
}

static void test_rolling_carry_is_integer() {
    /* new per-tick + int(old_per_tick * ticks_left / total_ticks) (QA D8) */
    T t(20.0f);
    aura_apply(t.c, 1, 0, A_DW, -1, 600.0f, true);   /* 100 per tick, 6 ticks */
    t.tick(80);
    int idx = aura_find(t.u(0), A_DW, -1);
    CHECK(idx >= 0 && t.u(0).auras[idx].ticks_left == 2, "2 ticks left (%d)", idx >= 0 ? t.u(0).auras[idx].ticks_left : -1);
    aura_apply(t.c, 1, 0, A_DW, -1, 600.0f, true);
    idx = aura_find(t.u(0), A_DW, -1);
    CHECK(idx >= 0 && NEAR(t.u(0).auras[idx].amount[0], 133.0f, 1e-4), "100 + int(100*2/6) = 133 (%.2f)",
          idx >= 0 ? t.u(0).auras[idx].amount[0] : -1.0f);
}

void test_deal(Ctx& c, int src, int dst, float dmg);

static void test_duel_ends_at_one_hp() {
    /* DealDamage: damage >= health - 1 ends the duel; the loser keeps 1 HP (QA D9) */
    T t(3.0f);
    t.u(1).hp = 1001.0f;
    test_deal(t.c, 0, 1, 1000.0f);
    CHECK(!unit_alive(t.u(1)) && t.u(1).hp == 1.0f, "exactly 1 HP left ends it (hp %.0f)", t.u(1).hp);
    T t2(3.0f);
    t2.u(1).hp = 1002.0f;
    test_deal(t2.c, 0, 1, 1000.0f);
    CHECK(unit_alive(t2.u(1)) && t2.u(1).hp == 2.0f, "2 HP left: still dueling");
    T t3(3.0f);
    t3.u(1).hp = 500.0f;
    test_deal(t3.c, 0, 1, 1000.0f);
    CHECK(!unit_alive(t3.u(1)) && t3.u(1).hp == 1.0f, "overkill is cut to health - 1 (hp %.0f)", t3.u(1).hp);
}

static void test_flag_distance_object_sizes() {
    /* IsWithinDistInMap subtracts both object sizes: 50 + 1.5 + 0.389 yd (QA D7) */
    DuelRuleset* r = make_rules();
    DuelConfig cfg = make_cfg(1);
    cfg.flag_out_radius = 50.0f; cfg.flag_in_radius = 40.0f; cfg.flag_timeout_ms = 10000;
    char err[128];
    DuelSim* s = duel_create(r, &cfg, err, 128);
    duel_env_reset(s, 0, 1);
    Env* e = &s->envs[0];
    e->flag_x = 0.0f; e->flag_y = 0.0f;
    e->u[1].x = 0.0f; e->u[1].y = 0.0f;
    e->u[0].x = 51.5f; e->u[0].y = 0.0f;
    env_tick(s, e);
    CHECK(e->u[0].oob_ms == 0, "51.5 yd is inside (oob %d)", e->u[0].oob_ms);
    e->u[0].x = 52.0f;
    env_tick(s, e);
    CHECK(e->u[0].oob_ms == 50, "52 yd starts the flee timer (oob %d)", e->u[0].oob_ms);
    duel_destroy(s);
    free(r);
}

static void test_dr_immune_removes_existing() {
    /* the immune DR level removes the caster's existing copy (Spell.cpp:3278) */
    T t(20.0f);
    for (int i = 0; i < 3; ++i) aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false);
    CHECK(aura_find(t.u(1), A_ROOT, -1) >= 0 && (t.u(1).state & US_ROOTED), "third root active");
    CHECK(aura_apply(t.c, 0, 1, A_ROOT, S_NOVA, 0.0f, false) < 0, "fourth: immune");
    CHECK(aura_find(t.u(1), A_ROOT, -1) < 0 && !(t.u(1).state & US_ROOTED), "immune level removed the old root");
}

static void test_rage_refund_quantized() {
    /* an avoided rage ability is charged irand(0, cost*10/4) tenths of rage (review minor 7) */
    T t(3.0f);
    t.s->r.classes[0].dodge = 100.0f;
    float lo = 1e9f, hi = -1e9f;
    bool tenths = true;
    for (int i = 0; i < 400; ++i) {
        t.u(1).power = 100.0f; t.u(1).cd_ms[S_STRIKE] = 0; t.u(1).gcd_ms = 0;
        t.cast(1, S_STRIKE);
        float spent = 100.0f - t.u(1).power;
        lo = fminf(lo, spent); hi = fmaxf(hi, spent);
        if (fabsf(spent * 10.0f - roundf(spent * 10.0f)) > 1e-3f) tenths = false;
    }
    CHECK(lo >= -1e-4f && hi <= 7.5f + 1e-4f && hi > 6.5f, "avoided strike costs %.2f..%.2f (want 0..7.5)", lo, hi);
    CHECK(tenths, "charged in 0.1-rage steps");
}

static void test_ooc_rage_decay_ticks() {
    /* out of combat: -2 rage per 2 s regen tick, not continuously (review minor 8) */
    T t(30.0f);
    t.u(1).power = 50.0f;
    t.tick(39);
    CHECK(NEAR(t.u(1).power, 50.0f, 1e-4), "no decay before the first tick (%.2f)", t.u(1).power);
    t.tick(1);
    CHECK(NEAR(t.u(1).power, 48.0f, 1e-4), "-2 at 2000 ms (%.2f)", t.u(1).power);
}

static void test_rooted_move_keeps_cast() {
    /* movement input while rooted can't cancel a cast (review minor 3) */
    T t(20.0f);
    CHECK(t.cast(0, S_BOLT) == FAIL_NONE, "bolt");
    aura_apply(t.c, 1, 0, A_ROOT, -1, 0.0f, false);
    int32_t a[6] = {0, MV_FWD, FC_KEEP, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, a);
    CHECK(t.u(0).cast_spell == S_BOLT, "rooted: still casting");
    aura_remove_at(t.c, 0, aura_find(t.u(0), A_ROOT, -1), false);
    env_decide(t.s, t.e, a);
    CHECK(t.u(0).cast_spell < 0, "free again: moving cancels the cast");
}

static void test_cc_taken_from_triggered() {
    /* Second-Wind-like PE_CC_TAKEN procs from triggered roots too (class review M1) */
    T t(20.0f);
    aura_apply(t.c, 1, 1, A_CCTAL, -1, 0.0f, true);
    aura_apply(t.c, 0, 1, A_PROCROOT, -1, 0.0f, true);   /* from_proc: Frostbite */
    CHECK(aura_find(t.u(1), A_WINDOW, -1) >= 0, "CC_TAKEN proc fired from a triggered root");
}

static void test_proc_recursion_guard() {
    /* a data loop (apply aura -> proc -> apply the same aura) stops at the depth limit */
    T t(20.0f);
    aura_apply(t.c, 0, 0, A_LOOPER, -1, 0.0f, true);
    t.events();
    aura_apply(t.c, 0, 1, A_SNARE40, -1, 0.0f, false);
    int procs = 0;
    for (auto& ev : t.events()) if (ev.type == EV_PROC && ev.src == 0) ++procs;
    CHECK(procs == 9, "proc chain bounded at depth 9 (got %d)", procs);
    CHECK(t.e->proc_depth == 0, "depth restored (%d)", t.e->proc_depth);
}

static int first_success_tick(T& t, int unit, int spell, int max_ticks) {
    for (int i = 1; i <= max_ticks; ++i) {
        t.tick();
        for (auto& ev : t.events())
            if (ev.type == EV_CAST_SUCCESS && ev.src == unit && ev.spell == spell) return i;
    }
    return -1;
}

static void test_queue_category_rules() {
    /* CanRequestSpellCast: one pending request per SpellCategory; the first one stays (review r3) */
    T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t.u(0).gcd_ms = 300;
    int32_t bolt[6] = {1, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};
    int32_t lance[6] = {3, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t.s, t.e, bolt);
    env_decide(t.s, t.e, lance);   /* same category (0): refused, fails on the GCD */
    CHECK(t.u(0).n_queue == 1 && t.u(0).queue[0] == S_BOLT, "first request kept (n=%d)", t.u(0).n_queue);
    t.events();
    int at = -1;
    for (int i = 1; i <= 10 && at < 0; ++i) {
        t.tick();
        for (auto& ev : t.events()) if (ev.type == EV_CAST_START && ev.src == 0 && ev.spell == S_BOLT) at = i;
    }
    CHECK(at == 7, "queued Bolt starts when the GCD clears (tick %d)", at);
    /* different categories queue side by side and fire in order */
    T t2(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t2.s->r.spells[S_NOVA].category = 35;
    t2.u(0).gcd_ms = 300;
    int32_t nova[6] = {2, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};
    env_decide(t2.s, t2.e, lance);
    env_decide(t2.s, t2.e, nova);
    CHECK(t2.u(0).n_queue == 2, "two categories pending (n=%d)", t2.u(0).n_queue);
    t2.events();
    int lance_at = first_success_tick(t2, 0, S_LANCE, 10);
    int nova_at = first_success_tick(t2, 0, S_NOVA, 40);
    CHECK(lance_at == 7 && nova_at == 30, "Lance at tick %d (want 7), Nova %d ticks later (want 30)", lance_at, nova_at);
    /* a successful cast doesn't clear pending requests */
    T t3(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    t3.s->r.spells[S_REND].gcd_ms = 0;               /* make Rend off the GCD for this test */
    t3.u(1).power = 100.0f;
    t3.u(1).gcd_ms = 300;
    int32_t strike[6] = {0, MV_NONE, FC_KEEP, 2, MV_NONE, FC_TARGET};
    int32_t rend[6] = {0, MV_NONE, FC_KEEP, 3, MV_NONE, FC_TARGET};
    env_decide(t3.s, t3.e, strike);
    t3.events();
    env_decide(t3.s, t3.e, rend);
    bool rend_cast = false;
    for (auto& ev : t3.events()) if (ev.type == EV_CAST_SUCCESS && ev.src == 1 && ev.spell == S_REND) rend_cast = true;
    CHECK(rend_cast && t3.u(1).n_queue == 1 && t3.u(1).queue[0] == S_STRIKE, "Rend cast, Strike still queued");
    CHECK(first_success_tick(t3, 1, S_STRIKE, 10) == 7, "queued Strike fires when the GCD clears");
}

static void test_determinism() {
    /* same seed -> identical results; thread count must not matter */
    DuelRuleset* r = make_rules();
    std::vector<float> obs_ref;
    for (int threads : {1, 4}) {
        DuelConfig cfg = make_cfg(64);
        cfg.num_threads = threads; cfg.record_events = 0; cfg.countdown_ms = 3000; cfg.flag_out_radius = 50; cfg.flag_in_radius = 40; cfg.flag_timeout_ms = 10000;
        char err[128];
        DuelSim* s = duel_create(r, &cfg, err, 128);
        std::vector<int32_t> bots(64 * 2, BOT_RANDOM);
        duel_set_bots(s, bots.data());
        int D = duel_obs_dim(s);
        std::vector<float> obs((size_t)64 * 2 * D), term((size_t)64 * 2 * D), rew(128);
        std::vector<uint8_t> masks(64 * 2 * DUEL_MASK_DIM), done(64), trunc(64);
        std::vector<DuelEpStats> st(64);
        duel_reset_all(s, 42, obs.data(), masks.data());
        for (int i = 0; i < 500; ++i)
            duel_step(s, nullptr, obs.data(), masks.data(), rew.data(), done.data(), trunc.data(), term.data(), st.data());
        if (obs_ref.empty()) obs_ref = obs;
        else CHECK(obs == obs_ref, "observations differ between 1 and 4 threads");
        duel_destroy(s);
    }
    free(r);
}

static void test_countdown_blocks_hostile() {
    DuelRuleset* r = make_rules();
    DuelConfig cfg = make_cfg(1);
    cfg.countdown_ms = 3000;
    char err[128];
    DuelSim* s = duel_create(r, &cfg, err, 128);
    duel_env_reset(s, 0, 1);
    Env* e = &s->envs[0];
    Ctx c{s, e, &s->r};
    CHECK(try_cast(c, 0, S_BOLT, false) == FAIL_COUNTDOWN, "hostile spell blocked during countdown");
    CHECK(try_cast(c, 0, S_BLINK, false) == FAIL_NONE, "self spell allowed during countdown");
    duel_destroy(s);
    free(r);
}

/* small hooks into combat.cpp internals for tests */
extern int test_yellow_impl(Ctx& c, int a, int v);
int test_yellow(Ctx& c, int a, int v) { return test_yellow_impl(c, a, v); }
extern void test_deal_impl(Ctx& c, int src, int dst, float dmg);
void test_deal(Ctx& c, int src, int dst, float dmg) { test_deal_impl(c, src, dst, dmg); }


/* ===== ABI 5 mechanics ===================================================== */
static float armor_after(float dmg, float armor) { return ceilf(dmg * (1.0f - armor / (armor + 15232.5f))); }

static void test_stances() {
    T t(3.0f);
    Unit& w = t.u(1);
    w.power = 50.0f;
    CHECK(w.stance == 0, "starts in battle stance (passive), got %d", w.stance);
    CHECK(t.cast(1, S_DEF_ONLY) == FAIL_STANCE, "defensive-only ability blocked in battle stance");
    CHECK(t.cast(1, S_STANCE_D) == FAIL_NONE, "stance change");
    CHECK(w.stance == 1, "now defensive, got %d", w.stance);
    CHECK(aura_find(w, A_STANCE_B, -1) < 0, "battle stance aura removed");
    CHECK(NEAR(w.power, 10.0f, 1e-4), "rage above the kept amount is lost: %.2f", w.power);
    CHECK(w.gcd_ms == 0, "stance change is off the GCD");
    CHECK(t.cast(1, S_DEF_ONLY) == FAIL_NONE, "defensive-only ability usable now");
    CHECK(t.cast(1, S_STANCE_D) == FAIL_COOLDOWN, "1 s stance cooldown");
}

static void test_combo_and_finisher() {
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT | DBG_ROLL_AVG, 1, 2);
    Unit& rg = t.u(1);
    CHECK(t.cast(1, S_FINISH) == FAIL_NO_COMBO, "finisher needs a combo point");
    for (int i = 0; i < 6; ++i) t.cast(1, S_CPGEN);
    CHECK(rg.combo == 5, "combo points capped at 5, got %d", rg.combo);
    t.events();
    CHECK(t.cast(1, S_FINISH) == FAIL_NONE, "finisher cast");
    CHECK(rg.combo == 0, "combo points spent, %d left", rg.combo);
    int dmg = -1;
    for (auto& ev : t.events()) if (ev.type == EV_DAMAGE && ev.spell == S_FINISH) dmg = ev.amount;
    float want = armor_after(100.0f + 100.0f * 5.0f, 1000.0f);
    CHECK(dmg == (int)want, "finisher damage %d want %d (100 + 100 per CP, then armor)", dmg, (int)want);
    int si = aura_find(t.u(0), A_CPSTUN, 1);
    CHECK(si >= 0 && t.u(0).auras[si].duration_ms == 6000, "stun 1 s + 1 s per CP = 6000 (got %d)",
          si >= 0 ? t.u(0).auras[si].duration_ms : -1);
}

static int obs_index(DuelSim* s, const char* name) {
    std::vector<char> buf(1 << 20);
    obs_layout_text(s, buf.data(), (int)buf.size());
    int idx = 0;
    const char* p = buf.data();
    while (*p) {
        const char* e = strchr(p, '\n');
        if (!e) break;
        if ((size_t)(e - p) == strlen(name) && strncmp(p, name, (size_t)(e - p)) == 0) return idx;
        ++idx;
        p = e + 1;
    }
    return -1;
}

static void test_stealth_visibility() {
    T t(20.0f, 0, 1, 2);
    CHECK(t.cast(1, S_STEALTH) == FAIL_NONE, "stealth out of combat");
    CHECK((t.u(1).state & US_STEALTHED) != 0, "stealthed");
    CHECK(t.cast(0, S_LANCE) == FAIL_NOT_VISIBLE, "20 yd in front: unseen (range 9)");
    std::vector<float> ob(t.s->obs_dim);
    write_obs(t.s, t.e, 0, ob.data());
    int vi = obs_index(t.s, "enemy.visible"), hi = obs_index(t.s, "enemy.hp");
    CHECK(vi >= 0 && ob[vi] == 0.0f, "observation: enemy not visible");
    CHECK(hi >= 0 && ob[hi] == 0.0f, "observation: unseen enemy's health hidden");
    t.place(1, 8.0f, 0.0f, DUEL_PI);
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_NONE, "8 yd in front: seen");
    t.place(1, -8.0f, 0.0f, 0.0f);
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_NOT_VISIBLE, "8 yd behind: unseen (range halved)");
    aura_apply(t.c, 0, 0, A_SHADOWSIGHT, -1, 0.0f, false);
    t.place(1, 20.0f, 0.0f, DUEL_PI);
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_NONE, "Shadow Sight sees the rogue at 20 yd");
    t.place(1, 3.0f, 0.0f, DUEL_PI);
    CHECK(t.cast(1, S_OPENER) == FAIL_NONE, "stealth opener");
    CHECK(!(t.u(1).state & US_STEALTHED), "attacking breaks stealth");
    CHECK(t.cast(1, S_OPENER) == FAIL_NOT_STEALTHED, "opener needs stealth");
}

static void test_interrupt_lockout() {
    T t(3.0f, DBG_FORCE_HIT, 1, 2);
    CHECK(t.cast(0, S_BOLT) == FAIL_NONE && t.u(0).cast_spell == S_BOLT, "mage casting");
    CHECK(t.cast(1, S_KICK) == FAIL_NONE, "kick");
    CHECK(t.u(0).cast_spell < 0, "cast interrupted");
    CHECK(t.u(0).lock_ms[SCHOOL_FROST] == 4000, "frost locked 4000, got %d", t.u(0).lock_ms[SCHOOL_FROST]);
    t.u(0).gcd_ms = 0;
    CHECK(try_cast(t.c, 0, S_BOLT, true) == FAIL_LOCKED, "frost spell locked");
    CHECK(try_cast(t.c, 0, S_BLINK, true) == FAIL_NONE, "arcane spell still usable");
    bool logged = false;
    for (auto& ev : t.events()) if (ev.type == EV_INTERRUPT && ev.extra == SCHOOL_FROST && ev.amount == 4000) logged = true;
    CHECK(logged, "interrupt logged with school and lock");
    t.tick(80);
    CHECK(t.u(0).lock_ms[SCHOOL_FROST] == 0, "lock over after 4 s");
}

static void test_absorb() {
    T t(3.0f);
    aura_apply(t.c, 0, 0, A_ABSORB, -1, 0.0f, false);
    test_deal_impl(t.c, 1, 0, 600.0f);
    CHECK(NEAR(t.u(0).hp, 20000.0f, 0.01), "fully absorbed: hp %.0f", t.u(0).hp);
    test_deal_impl(t.c, 1, 0, 600.0f);
    CHECK(NEAR(t.u(0).hp, 19800.0f, 0.01), "400 absorbed, 200 taken: hp %.0f", t.u(0).hp);
    CHECK(aura_find(t.u(0), A_ABSORB, -1) < 0, "depleted absorb removed");
    int a1 = -1, a2 = -1;
    for (auto& ev : t.events()) if (ev.type == EV_ABSORB) { if (a1 < 0) a1 = ev.amount; else a2 = ev.amount; }
    CHECK(a1 == 600 && a2 == 400, "absorb events %d %d", a1, a2);
}

static void test_iceblock_and_shattering_throw() {
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    CHECK(t.cast(0, S_BLOCK) == FAIL_NONE, "ice block");
    CHECK((t.u(0).state & (US_INVULN | US_PACIFIED | US_STUNNED)) == (US_INVULN | US_PACIFIED | US_STUNNED), "invulnerable and helpless");
    t.u(1).power = 100.0f;
    t.events();
    CHECK(t.cast(1, S_STRIKE) == FAIL_NONE, "strike at an ice block");
    int out = -1;
    for (auto& ev : t.events()) if (ev.type == EV_DAMAGE && ev.spell == S_STRIKE) out = ev.outcome;
    CHECK(out == OUT_IMMUNE, "immune outcome, got %d", out);
    CHECK(NEAR(t.u(0).hp, 20000.0f, 0.01), "no damage");
    t.u(0).gcd_ms = 0;
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_STUNNED, "no casting inside ice block");
    t.u(1).gcd_ms = 0;
    CHECK(t.cast(1, S_SHATTER) == FAIL_NONE, "shattering throw goes through the immunity");
    CHECK(aura_find(t.u(0), A_ICEBLOCK, -1) < 0 && !(t.u(0).state & US_INVULN), "ice block removed");
}

static void test_cooldown_reset() {
    T t(3.0f);
    CHECK(t.cast(0, S_NOVA) == FAIL_NONE && t.u(0).cd_ms[S_NOVA] == 25000, "nova on cooldown");
    CHECK(t.cast(0, S_COLDSNAP) == FAIL_NONE, "cold snap (off the GCD)");
    CHECK(t.u(0).cd_ms[S_NOVA] == 0, "nova reset");
    CHECK(t.u(0).cd_ms[S_COLDSNAP] == 480000, "cold snap itself on cooldown");
}

static void test_heroic_strike_next_swing() {
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT | DBG_ROLL_AVG);
    Unit& w = t.u(1);
    w.power = 50.0f;
    w.swing_ms = 100000;
    CHECK(t.cast(1, S_HS) == FAIL_NONE && w.next_swing == S_HS, "queued on the next swing");
    CHECK(NEAR(w.power, 50.0f, 1e-4) && w.gcd_ms == 0, "not paid yet, no GCD");
    t.events();
    w.swing_ms = 0;
    t.tick(1);
    int hs = -1, white = 0;
    for (auto& ev : t.events())
        if (ev.type == EV_DAMAGE && ev.src == 1) { if (ev.spell == S_HS) hs = ev.amount; else if (ev.spell == -1) ++white; }
    float raw = floorf(1000.0f + 1400.0f / 14.0f * 3.3f) + 200.0f;
    CHECK(hs == (int)armor_after(raw, 1000.0f), "heroic strike %d want %d", hs, (int)armor_after(raw, 1000.0f));
    CHECK(white == 0, "the white swing was replaced");
    CHECK(NEAR(w.power, 35.0f, 1e-4), "15 rage paid at the swing: %.1f", w.power);
    CHECK(w.next_swing < 0, "queue cleared");
    /* not enough rage at the swing: a normal swing happens */
    w.power = 20.0f;
    w.swing_ms = 100000;
    t.cast(1, S_HS);
    w.power = 5.0f;
    w.swing_ms = 0;
    t.events();
    t.tick(1);
    int hs2 = 0, white2 = 0;
    for (auto& ev : t.events())
        if (ev.type == EV_DAMAGE && ev.src == 1) { if (ev.spell == S_HS) ++hs2; else if (ev.spell == -1) ++white2; }
    CHECK(hs2 == 0 && white2 == 1, "unaffordable heroic strike falls back to a white swing (%d, %d)", hs2, white2);
}

static void test_fear_trinket_shared_cooldown() {
    T t(10.0f, DBG_FORCE_HIT);
    CHECK(t.cast(0, S_FEAR) == FAIL_NONE, "fear");
    CHECK((t.u(1).state & US_FEARED) != 0, "warrior feared");
    t.u(1).power = 100.0f;
    CHECK(try_cast(t.c, 1, S_STRIKE, true) == FAIL_LOC, "no abilities while feared");
    float d0 = unit_dist(t.u(0), t.u(1));
    t.tick(10);
    CHECK(unit_dist(t.u(0), t.u(1)) > d0 + 2.0f, "fleeing moves away (%.1f -> %.1f)", d0, unit_dist(t.u(0), t.u(1)));
    CHECK(t.cast(1, S_TRINKET) == FAIL_NONE, "PvP trinket usable while feared");
    CHECK(!(t.u(1).state & US_FEARED), "fear removed");
    CHECK(t.u(1).cd_ms[S_TRINKET2] == 120000, "shared category cooldown on the other trinket (%d)", t.u(1).cd_ms[S_TRINKET2]);
}

static void test_dual_wield_and_poison() {
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT | DBG_ROLL_AVG | DBG_FORCE_PROC, 1, 2);
    t.u(0).swing_ms = 100000;
    t.u(1).combat_ms = 0;
    t.events();
    t.tick(1);
    int mh = -1, oh = -1, first_oh_tick = -1;
    for (auto& ev : t.events())
        if (ev.type == EV_DAMAGE && ev.src == 1 && ev.spell == -1) { if (ev.flags & 8) oh = ev.amount; else mh = ev.amount; }
    CHECK(oh < 0 && t.u(1).oh_swing_ms == 200, "off hand waits 200 ms after the main hand (%d)", t.u(1).oh_swing_ms);
    for (int i = 1; i <= 5 && oh < 0; ++i) {
        t.tick(1);
        for (auto& ev : t.events())
            if (ev.type == EV_DAMAGE && ev.src == 1 && ev.spell == -1 && (ev.flags & 8)) { oh = ev.amount; first_oh_tick = i; }
    }
    CHECK(first_oh_tick == 4, "off hand on the 4th tick after (%d)", first_oh_tick);
    float mhr = floorf(300.0f + 2000.0f / 14.0f * 2.0f);
    float ohr = floorf(floorf(200.0f + 2000.0f / 14.0f * 1.5f) * 0.75f);
    CHECK(mh == (int)armor_after(mhr, 1000.0f), "main hand %d want %d", mh, (int)armor_after(mhr, 1000.0f));
    CHECK(oh == (int)armor_after(ohr, 1000.0f), "off hand %d want %d", oh, (int)armor_after(ohr, 1000.0f));
    int di = aura_find(t.u(0), A_DEADLY, 1);
    CHECK(di >= 0 && t.u(0).auras[di].stacks == 2, "a poison stack from each hand (%d)", di >= 0 ? t.u(0).auras[di].stacks : -1);
    t.u(1).swing_ms = 100000; t.u(1).oh_swing_ms = 100000;
    t.events();
    t.tick(60);
    int tick = -1;
    for (auto& ev : t.events()) if (ev.type == EV_DAMAGE && ev.aura == A_DEADLY && tick < 0) tick = ev.amount;
    CHECK(tick == 200, "stacking poison ticks per stack: %d want 200", tick);
}

static void test_cheat_death() {
    T t(3.0f, 0, 1, 2);
    test_deal_impl(t.c, 0, 1, 1000000.0f);
    CHECK(NEAR(t.u(1).hp, 2000.0f, 0.5) && unit_alive(t.u(1)), "cheat death leaves 10%%: hp %.0f", t.u(1).hp);
    CHECK(aura_find(t.u(1), A_CDBUFF, -1) >= 0, "damage reduction buff");
    test_deal_impl(t.c, 0, 1, 1000000.0f);
    CHECK(!unit_alive(t.u(1)) && NEAR(t.u(1).hp, 1.0f, 0.01), "once a minute: the next lethal hit ends the duel");
}

static void test_cloak_dispel_and_resist() {
    T t(3.0f, DBG_FORCE_HIT, 1, 2);
    CHECK(t.cast(0, S_INSTANT) == FAIL_NONE && aura_find(t.u(1), A_CAPPED, -1) >= 0, "magic debuff on the rogue");
    CHECK(t.cast(1, S_CLOAK) == FAIL_NONE, "cloak while silenced (physical)");
    CHECK(aura_find(t.u(1), A_CAPPED, -1) < 0, "harmful magic removed");
    t.e->debug = 0;
    t.u(0).gcd_ms = 0;
    t.events();
    t.cast(0, S_INSTANT);
    int out = -1;
    for (auto& ev : t.events()) if (ev.type == EV_DAMAGE && ev.spell == S_INSTANT) out = ev.outcome;
    CHECK(out == OUT_RESIST || out == OUT_MISS, "spells resisted under cloak (%d)", out);
    CHECK(aura_find(t.u(1), A_CAPPED, -1) < 0, "debuff not reapplied");
}

static void test_orbs() {
    DuelRuleset* r = make_rules();
    r->g.orb_aura = A_SHADOWSIGHT;
    DuelConfig cfg = make_cfg(1);
    cfg.orb_spawn_ms = 1000; cfg.orb_dist = 5.0f;
    char err[256] = {0};
    DuelSim* s = duel_create(r, &cfg, err, 256);
    CHECK(s != nullptr, "create: %s", err);
    if (!s) return;
    duel_env_reset(s, 0, 3);
    Env* e = &s->envs[0];
    CHECK(!e->orbs[0].active && e->orbs[0].timer_ms == 1000, "orb waits");
    float fx = e->flag_x, fy = e->flag_y;
    CHECK(NEAR(sqrtf((e->orbs[0].x - fx) * (e->orbs[0].x - fx) + (e->orbs[0].y - fy) * (e->orbs[0].y - fy)), 5.0f, 0.01), "5 yd from the flag");
    e->u[0].x = 100.0f; e->u[0].y = 0.0f; e->u[1].x = -100.0f; e->u[1].y = 0.0f;
    for (int i = 0; i < 20; ++i) env_tick(s, e);
    CHECK(e->orbs[0].active && e->orbs[1].active, "orbs appear after 1 s");
    e->u[0].x = e->orbs[0].x; e->u[0].y = e->orbs[0].y;
    env_tick(s, e);
    CHECK(!e->orbs[0].active && e->orbs[0].timer_ms == -1, "taken, no respawn");
    CHECK(aura_find(e->u[0], A_SHADOWSIGHT, -1) >= 0, "taker gets Shadow Sight");
    duel_destroy(s);
    free(r);
}

/* ---- crowd-control audit (docs/cc_audit.md, tools/cc_matrix.py) ------------------------------------------------ */
static int count_events(T& t, int type, int src, int spell, int extra = -999) {
    int n = 0;
    for (auto& ev : t.events())
        if (ev.type == type && ev.src == src && ev.spell == spell && (extra == -999 || ev.extra == extra)) ++n;
    return n;
}

static void test_absorbed_hit_breaks_take_damage_cc() {
    /* Unit::DealDamage (U:1031-1043): a hit that absorbs take entirely still removes the TAKE_DAMAGE auras
     * (Polymorph, Sap, Gouge, Blind, the cower); a damage-capped CC (Frost Nova: 2652) only counts what got through */
    T t(3.0f);
    DuelAuraDef& sap = t.s->r.auras[A_FEAR];             /* a Sap-like aura: breaks on any damage */
    sap.flags |= AF_BREAK_ON_DAMAGE; sap.break_threshold = 0.0f;
    aura_apply(t.c, 0, 0, A_ABSORB, -1, 0.0f, false);     /* 1000 absorbed */
    aura_apply(t.c, 1, 0, A_FEAR, -1, 0.0f, false);
    aura_apply(t.c, 1, 0, A_ROOT, -1, 0.0f, false);       /* capped at 2652 */
    CHECK(aura_find(t.u(0), A_FEAR, -1) >= 0 && aura_find(t.u(0), A_ROOT, -1) >= 0, "both CCs on");
    test_deal_impl(t.c, 1, 0, 600.0f);
    CHECK(NEAR(t.u(0).hp, 20000.0f, 0.01), "the hit was fully absorbed (hp %.0f)", t.u(0).hp);
    CHECK(aura_find(t.u(0), A_FEAR, -1) < 0, "a fully absorbed hit breaks an any-damage CC");
    int ri = aura_find(t.u(0), A_ROOT, -1);
    CHECK(ri >= 0 && NEAR(t.u(0).auras[ri].break_left, 2652.0f, 0.01), "the capped root counts none of it (%.0f)",
          ri >= 0 ? t.u(0).auras[ri].break_left : -1.0f);
    test_deal_impl(t.c, 1, 0, 600.0f);                     /* 400 absorbed, 200 taken */
    ri = aura_find(t.u(0), A_ROOT, -1);
    CHECK(ri >= 0 && NEAR(t.u(0).auras[ri].break_left, 2452.0f, 0.01), "the capped root counts the 200 taken (%.0f)",
          ri >= 0 ? t.u(0).auras[ri].break_left : -1.0f);
}

static void test_cast_through_a_channel() {
    /* mechanics_time_move_auras.md §3.10, U:3866-3896: a channel does not block a new cast, the new generic cast
     * interrupts it (no GCD refund); a pet's own spell does not; the spell queue treats the channel like no cast */
    T t(20.0f);
    DuelSpellDef& ch = t.s->r.spells[S_FEAR];              /* repurposed: an Evocation-like self channel */
    ch.cast_ms = 3000; ch.flags = SF_NO_TARGET | SF_CHANNEL; ch.n_effects = 1;
    ch.effects[0] = eff(EFF_APPLY_AURA, TGT_SELF, 0, 0, 0, 0, A_CASTBUFF);
    t.s->r.auras[A_CASTBUFF].flags |= AF_CHANNEL;
    DuelSpellDef& pet = t.s->r.spells[S_INSTANT];          /* a Freeze-like pet action */
    pet.flags2 |= SF2_PET_AI; pet.gcd_ms = 0;
    CHECK(t.cast(0, S_FEAR) == FAIL_NONE && (t.u(0).state & US_CHANNELING), "channel started");
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_GCD, "the channel's GCD still holds GCD spells");
    CHECK(try_cast(t.c, 0, S_COLDSNAP, true) == FAIL_NONE, "an off-GCD spell is castable at once");
    CHECK(t.cast(0, S_INSTANT) == FAIL_NONE && (t.u(0).state & US_CHANNELING), "a pet's spell leaves the channel");
    t.tick(31);
    CHECK((t.u(0).state & US_CHANNELING) && t.u(0).gcd_ms == 0, "still channeling after the GCD");
    t.events();
    CHECK(t.cast(0, S_LANCE) == FAIL_NONE, "a GCD spell after the GCD");
    CHECK(!(t.u(0).state & US_CHANNELING) && aura_find(t.u(0), A_CASTBUFF, 0) < 0, "it interrupted the channel");
    CHECK(t.u(0).gcd_ms > 0, "and started its own GCD");
    /* the spell queue: a request in the last 400 ms of the channel's GCD fires when the GCD ends, during it */
    T q(20.0f);
    DuelSpellDef& ch2 = q.s->r.spells[S_FEAR];
    ch2.cast_ms = 3000; ch2.flags = SF_NO_TARGET | SF_CHANNEL; ch2.n_effects = 1;
    ch2.effects[0] = eff(EFF_APPLY_AURA, TGT_SELF, 0, 0, 0, 0, A_CASTBUFF);
    q.s->r.auras[A_CASTBUFF].flags |= AF_CHANNEL;
    CHECK(q.cast(0, S_FEAR) == FAIL_NONE, "channel");
    while (q.u(0).gcd_ms > 300) q.tick();
    q.events();
    int32_t lance[6] = {3, 0, 0, 0, 0, 0};                 /* slot 3 = S_LANCE */
    duel_env_tick(q.s, 0, lance, 1);
    CHECK(count_events(q, EV_QUEUE, 0, S_LANCE) == 1, "queued at the end of the channel's GCD");
    int fired_at = -1;
    for (int i = 0; i < 20 && fired_at < 0; ++i) {
        bool chan = (q.u(0).state & US_CHANNELING) != 0;
        q.tick();
        if (count_events(q, EV_CAST_SUCCESS, 0, S_LANCE) && chan) fired_at = i;
    }
    CHECK(fired_at >= 0 && !(q.u(0).state & US_CHANNELING), "it fired during the channel and ended it (%d)", fired_at);
}

static void test_disarm_interrupts_a_weapon_cast() {
    /* Player::RemoveItemDependentAurasAndCasts (P:12928-12932): a disarm interrupts the casts that need the weapon
     * (Slam, Shattering Throw), refunding the GCD; casts with another usable weapon or none go on */
    T t(3.0f);
    DuelSpellDef& sl = t.s->r.spells[S_STRIKE];            /* a Slam-like weapon cast */
    sl.cast_ms = 1500; sl.flags |= SF_REQ_WEAPON;
    DuelAuraDef& da = t.s->r.auras[A_CDBUFF];              /* repurposed: Disarm (main hand) */
    da.mechanic = MECH_DISARM; da.flags = AF_DEBUFF; da.duration_ms = 10000;
    da.n_effects = 1; da.effects[0].type = AE_DISARM; da.effects[0].misc = 1;
    t.u(1).power = 100.0f;
    CHECK(t.cast(1, S_STRIKE) == FAIL_NONE && t.u(1).cast_spell == S_STRIKE && t.u(1).gcd_ms > 0, "Slam started");
    CHECK(t.cast(0, S_BOLT) == FAIL_NONE && t.u(0).cast_spell == S_BOLT, "the mage casts a Frostbolt");
    aura_apply(t.c, 0, 1, A_CDBUFF, -1, 0.0f, false);
    CHECK(t.u(1).cast_spell < 0 && t.u(1).gcd_ms == 0, "the disarm interrupted the Slam and refunded its GCD");
    aura_apply(t.c, 1, 0, A_CDBUFF, -1, 0.0f, false);
    CHECK(t.u(0).cast_spell == S_BOLT, "a cast without a weapon goes on");
    T r(3.0f, 0, 1, 2);                                     /* unit 1: the dual-wielding rogue */
    DuelSpellDef& rc = r.s->r.spells[S_CPGEN];
    rc.cast_ms = 1000; rc.flags |= SF_REQ_WEAPON;
    DuelAuraDef& rd = r.s->r.auras[A_CDBUFF];
    rd.mechanic = MECH_DISARM; rd.flags = AF_DEBUFF; rd.duration_ms = 10000;
    rd.n_effects = 1; rd.effects[0].type = AE_DISARM; rd.effects[0].misc = 1;
    CHECK(r.cast(1, S_CPGEN) == FAIL_NONE && r.u(1).cast_spell == S_CPGEN, "rogue weapon cast");
    aura_apply(r.c, 0, 1, A_CDBUFF, -1, 0.0f, false);
    CHECK(r.u(1).cast_spell == S_CPGEN, "the off-hand weapon still fits: no interrupt");
    rd.effects[0].misc = 1 | 2;                             /* Dismantle: both hands */
    int di = aura_find(r.u(1), A_CDBUFF, -1);
    if (di >= 0) aura_remove_at(r.c, 1, di, false);
    aura_apply(r.c, 0, 1, A_CDBUFF, -1, 0.0f, false);
    CHECK(r.u(1).cast_spell < 0, "with both hands disarmed it is interrupted");
}

static void test_owner_free_procs_stop_only_while_stunned() {
    /* spell_warr_retaliation::CheckProc (SWr:899-904): no counterattack while the warrior is stunned
     * (UNIT_STATE_STUNNED); a feared or confused warrior still counterattacks */
    T t(3.0f);
    DuelProcDef& p = t.s->r.procs[P_ICD];                  /* the warrior's passive: Retaliation-like */
    p.events = PE_TAKE_DAMAGE; p.require = 0; p.aura_mask[0] = 0; p.cond = PC_OWNER_FREE; p.icd_ms = 0;
    p.chance = 100.0f; p.action = PA_APPLY_AURA_SELF; p.aura = A_WINDOW;
    aura_apply(t.c, 0, 1, A_STUN, -1, 0.0f, false);
    test_deal_impl(t.c, 0, 1, 100.0f);
    CHECK(aura_find(t.u(1), A_WINDOW, -1) < 0, "no proc while stunned");
    int si = aura_find(t.u(1), A_STUN, -1);
    if (si >= 0) aura_remove_at(t.c, 1, si, false);
    aura_apply(t.c, 0, 1, A_FEAR, -1, 0.0f, false);
    CHECK((t.u(1).state & US_FEARED) != 0, "feared");
    test_deal_impl(t.c, 0, 1, 100.0f);
    CHECK(aura_find(t.u(1), A_WINDOW, -1) >= 0, "a feared owner still procs");
}

static void test_gcd_blocked_spell_waits_in_the_queue() {
    /* Will of the Forsaken (StartRecoveryCategory 133, no GCD of its own): GlobalCooldownMgr::HasGlobalCooldown
     * (CharmInfo.cpp:397) makes the queue hold it for a running GCD and fire it when the GCD ends */
    T t(20.0f);
    t.s->r.spells[S_TRINKET2].flags2 |= SF2_GCD_BLOCKED;
    DuelClassDef& w = t.s->r.classes[1];
    w.slots[w.n_slots++] = S_TRINKET2;                     /* action 5 */
    t.u(1).gcd_ms = 1000;
    t.events();
    int32_t a[6] = {0, 0, 0, 5, 0, 0};
    duel_env_tick(t.s, 0, a, 1);
    CHECK(count_events(t, EV_CAST_FAIL, 1, S_TRINKET2, FAIL_GCD) == 1, "outside the window: fails on the GCD");
    while (t.u(1).gcd_ms > 300) t.tick();
    t.events();
    duel_env_tick(t.s, 0, a, 1);
    CHECK(count_events(t, EV_QUEUE, 1, S_TRINKET2) == 1, "inside the window: queued");
    int ok = 0;
    for (int i = 0; i < 10 && !ok; ++i) {
        t.tick();
        ok = count_events(t, EV_CAST_SUCCESS, 1, S_TRINKET2);
    }
    CHECK(ok == 1 && t.u(1).gcd_ms == 0, "fired when the GCD ended");
}

static void test_fear_interrupts_stops_swings_and_flees() {
    /* SetControlled(FLEEING): CastStop (U:13944-13953), MELEE_ATTACKING cleared, FleeingMovementGenerator. The real
     * kits never fear a player in a duel (Intimidating Shout cowers its target), so the fixture's fear is the test */
    T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
    CHECK(t.cast(0, S_BOLT) == FAIL_NONE && t.u(0).cast_spell == S_BOLT && t.u(0).gcd_ms > 0, "bolt casting");
    aura_apply(t.c, 1, 0, A_FEAR, -1, 0.0f, false);
    CHECK(t.u(0).cast_spell < 0 && t.u(0).gcd_ms == 0, "a fear interrupts the cast bar and refunds the GCD");
    T w(2.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);           /* the warrior next to the mage, its swing ready */
    w.u(1).swing_ms = 0;
    aura_apply(w.c, 0, 1, A_FEAR, -1, 0.0f, false);
    float x0 = w.u(1).x;
    w.events();
    int32_t idle[6] = {0, 0, 1, 0, MV_BACK, 1};             /* the feared warrior "presses" back and face-target */
    for (int i = 0; i < 20; ++i) duel_env_tick(w.s, 0, idle, 1);
    int swings = 0;
    for (auto& ev : w.events()) if (ev.type == EV_DAMAGE && ev.src == 1 && ev.spell == -1) ++swings;
    CHECK(swings == 0, "a feared unit does not swing (%d)", swings);
    CHECK(w.u(1).x > x0 + 3.0f, "it runs away from the source whatever it presses (%.1f -> %.1f)", x0, w.u(1).x);
}

static void test_pet_spell_ignores_the_owner_state() {
    /* a pet's own spell (SF2_PET_AI: Freeze) is checked against the pet (PetHandler.cpp:330-420), and the abstract
     * pets cannot be controlled: the owner's stun, Ice Block, silence, lockout or cast bar never stop it */
    T t(20.0f);
    DuelSpellDef& pet = t.s->r.spells[S_INSTANT];
    pet.flags2 |= SF2_PET_AI; pet.gcd_ms = 0;              /* keeps PreventionType SILENCE (frost) */
    aura_apply(t.c, 1, 0, A_STUN, -1, 0.0f, false);
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_STUNNED, "the owner is stunned");
    CHECK(try_cast(t.c, 0, S_INSTANT, true) == FAIL_NONE, "the pet is not");
    int si = aura_find(t.u(0), A_STUN, -1);
    if (si >= 0) aura_remove_at(t.c, 0, si, false);
    aura_apply(t.c, 1, 0, A_CAPPED, -1, 0.0f, false);      /* silence */
    t.u(0).lock_ms[SCHOOL_FROST] = 5000;
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_SILENCED, "the owner is silenced");
    CHECK(try_cast(t.c, 0, S_INSTANT, true) == FAIL_NONE, "silence and a Frost lockout do not reach the pet");
    t.u(0).lock_ms[SCHOOL_FROST] = 0;
    int ci = aura_find(t.u(0), A_CAPPED, -1);
    if (ci >= 0) aura_remove_at(t.c, 0, ci, false);
    CHECK(t.cast(0, S_BLOCK) == FAIL_NONE && (t.u(0).state & US_INVULN), "own Ice Block");
    CHECK(try_cast(t.c, 0, S_LANCE, true) == FAIL_STUNNED, "nothing of the mage's own in Ice Block");
    CHECK(try_cast(t.c, 0, S_INSTANT, true) == FAIL_NONE, "the pet acts");
    T b(20.0f);
    DuelSpellDef& pet2 = b.s->r.spells[S_INSTANT];
    pet2.flags2 |= SF2_PET_AI; pet2.gcd_ms = 0;
    CHECK(b.cast(0, S_BOLT) == FAIL_NONE && b.u(0).cast_spell == S_BOLT, "the mage casts a Frostbolt");
    CHECK(b.cast(0, S_INSTANT) == FAIL_NONE && b.u(0).cast_spell == S_BOLT, "the pet acts, the cast bar goes on");
}

/* ---- ABI 9: 3v3, target slots of friends and foes, friendly spells, the melee victim, both healing layers ---- */
static DuelConfig arena_cfg(int ts) {
    DuelConfig c = make_cfg(1);
    c.mode = MODE_ARENA; c.team_size = ts; c.arena_radius = 40.0f; c.arena_start_dist = 66.0f;
    c.countdown_ms = 0; c.flag_out_radius = 0.0f;
    return c;
}

/* An arena env with the given classes per slot (team 0 first). */
struct Ar {
    DuelRuleset* r; DuelSim* s; Env* e; Ctx c;
    Ar(const DuelConfig& cfg, std::vector<int32_t> cls, uint32_t dbg = DBG_FORCE_HIT | DBG_FORCE_NOCRIT, uint64_t seed = 1) {
        r = make_rules();
        char err[256] = {0};
        s = duel_create(r, &cfg, err, 256);
        if (!s) { printf("create failed: %s\n", err); exit(2); }
        cls.resize((size_t)units_of(s), 0);
        duel_set_matchups(s, cls.data());
        duel_env_reset(s, 0, seed);
        e = &s->envs[0];
        e->debug = dbg;
        c = Ctx{s, e, &s->r};
    }
    ~Ar() { duel_destroy(s); free(r); }
    void reset(uint64_t seed) { duel_env_reset(s, 0, seed); }
    void place(int k, float x, float y, float f) { e->u[k].x = x; e->u[k].y = y; e->u[k].facing = f; }
    Unit& u(int k) { return e->u[k]; }
    int slot1(int k, int spell) const {   /* 1-based class slot of a spell, 0 none */
        const DuelClassDef& kd = s->r.classes[e->u[k].cls];
        for (int j = 0; j < kd.n_slots; ++j) if (kd.slots[j] == spell) return j + 1;
        return 0;
    }
    std::vector<uint8_t> masks(int k) {
        std::vector<uint8_t> m((size_t)DUEL_N_TARGETS * DUEL_MASK_DIM);
        write_masks(s, e, k, m.data());
        return m;
    }
    bool row_ok(const std::vector<uint8_t>& m, int t) const { return m[(size_t)t * DUEL_MASK_DIM] != 0; }
    bool bit(const std::vector<uint8_t>& m, int t, int k, int spell) const {
        int j = slot1(k, spell);
        return j > 0 && m[(size_t)t * DUEL_MASK_DIM + j] != 0;
    }
    /* one decision for unit k (the others keep their inputs): ability spell (-1 none), move, face, target slot */
    void decide(int k, int spell, int mv, int fc, int tslot) {
        std::vector<int32_t> a((size_t)e->n_units * 4, 0);
        for (int i = 0; i < e->n_units; ++i) { a[i * 4 + 1] = e->u[i].move_dir; a[i * 4 + 2] = FC_KEEP; a[i * 4 + 3] = target_slot_of(e, i, e->u[i].target); }
        a[k * 4 + 0] = spell >= 0 ? slot1(k, spell) : 0;
        a[k * 4 + 1] = mv; a[k * 4 + 2] = fc; a[k * 4 + 3] = tslot;
        env_decide(s, e, a.data());
    }
    void tick(int n = 1) { for (int i = 0; i < n; ++i) env_tick(s, e); }
    std::vector<DuelEvent> events() {
        std::vector<DuelEvent> v(DUEL_EVENT_RING);
        int n = duel_env_drain_events(s, 0, v.data(), (int)v.size());
        v.resize(n);
        return v;
    }
    void kill(int k) { e->u[k].hp = 0.0f; e->u[k].state |= US_DEAD; }
    float obs(int k, const char* name) {
        std::vector<float> ob(s->obs_dim);
        write_obs(s, e, k, ob.data());
        int i = obs_index(s, name);
        return i >= 0 ? ob[i] : -999.0f;
    }
};

static void test_arena_3v3_frames_and_spawn() {
    DuelConfig cfg = arena_cfg(3);
    Ar a(cfg, {0, 1, 2, 2, 0, 1});   /* mage, warrior, rogue v rogue, mage, warrior */
    CHECK(a.e->n_units == 6 && units_of(a.s) == 6 && mask_rows_of(a.s) == DUEL_N_TARGETS, "3v3: six units, six mask rows");
    CHECK(a.u(0).team == 0 && a.u(2).team == 0 && a.u(3).team == 1 && a.u(5).team == 1, "teams: slots 0-2 and 3-5");
    const int8_t* f0 = a.u(0).tslot;   /* enemies by class: mage 4, warrior 5, rogue 3; itself; allies: warrior 1, rogue 2 */
    CHECK(f0[0] == 4 && f0[1] == 5 && f0[2] == 3 && f0[3] == 0 && f0[4] == 1 && f0[5] == 2,
          "frame of unit 0: %d %d %d %d %d %d", f0[0], f0[1], f0[2], f0[3], f0[4], f0[5]);
    const int8_t* f3 = a.u(3).tslot;   /* the rogue of team 1: enemies mage 0, warrior 1, rogue 2; allies mage 4, warrior 5 */
    CHECK(f3[0] == 0 && f3[1] == 1 && f3[2] == 2 && f3[3] == 3 && f3[4] == 4 && f3[5] == 5,
          "frame of unit 3: %d %d %d %d %d %d", f3[0], f3[1], f3[2], f3[3], f3[4], f3[5]);
    CHECK(a.u(3).tinv[5] == 5 && a.u(0).tinv[3] == 2 && a.u(0).tinv[0] == DUEL_SLOT_SELF, "inverse frames");
    CHECK(a.u(0).target == 4 && a.u(0).victim == 4 && a.u(3).target == 0, "everyone starts on the first enemy of its frame");
    /* the gates 66 yd apart, a line of three at each, 3 yd apart (+-0.5 yd lateral, +-1 yd forward jitter) */
    float cx[2] = {0, 0}, cy[2] = {0, 0};
    for (int k = 0; k < 6; ++k) { cx[a.u(k).team] += a.u(k).x / 3.0f; cy[a.u(k).team] += a.u(k).y / 3.0f; }
    float gap = sqrtf((cx[0] - cx[1]) * (cx[0] - cx[1]) + (cy[0] - cy[1]) * (cy[0] - cy[1]));
    CHECK(NEAR(gap, 66.0f, 2.0f), "gates %.2f yd apart (66)", gap);
    for (int t = 0; t < 2; ++t) {
        int seen = 0, at[3] = {-1, -1, -1};
        for (int k = 3 * t; k < 3 * t + 3; ++k) { seen |= 1 << a.u(k).frame; at[a.u(k).frame] = k; }
        CHECK(seen == 7, "team %d: the places are a permutation of 0-2 (%d)", t, seen);
        if (seen != 7) continue;
        for (int p = 0; p < 2; ++p) {
            float d = unit_dist(a.u(at[p]), a.u(at[p + 1]));
            CHECK(d > 1.5f && d < 4.7f, "team %d: neighbours %.2f yd apart (3)", t, d);
        }
    }
    /* the order is random per match and does not depend on the slot: slot 0 takes every place */
    int cnt[3] = {0, 0, 0};
    for (uint64_t seed = 1; seed <= 300; ++seed) { a.reset(seed); cnt[a.u(0).frame]++; }
    CHECK(cnt[0] > 70 && cnt[1] > 70 && cnt[2] > 70, "slot 0's place over 300 matches: %d %d %d", cnt[0], cnt[1], cnt[2]);
    /* units of one class are listed by their place: the mage's two warrior allies */
    Ar b(cfg, {1, 1, 0, 2, 2, 0});
    int first0 = 0, ok = 1;
    for (uint64_t seed = 1; seed <= 200; ++seed) {
        b.reset(seed);
        int x = b.u(2).tslot[DUEL_SLOT_ALLY0], y = b.u(2).tslot[DUEL_SLOT_ALLY0 + 1];
        if (b.u(x).frame > b.u(y).frame || b.u(x).cls != 1 || b.u(y).cls != 1) ok = 0;
        first0 += x == 0;
        int r1 = b.u(4).tslot[1], r2 = b.u(4).tslot[2];   /* enemies of team 1: the mage, then the warriors by place */
        if (b.u(4).tslot[0] != 2 || b.u(r1).frame > b.u(r2).frame || b.u(r1).cls != 1) ok = 0;
    }
    CHECK(ok, "same-class units ordered by their place");
    CHECK(first0 > 60 && first0 < 140, "the lower slot comes first %d of 200 times (about half)", first0);
    /* a 2v2: two units per gate, 3 yd apart; the third enemy and second ally slots are empty */
    Ar c(arena_cfg(2), {0, 2, 2, 0});
    CHECK(c.e->n_units == 4 && c.u(0).tslot[2] == -1 && c.u(0).tslot[5] == -1 && c.u(0).tslot[4] == 1,
          "2v2 frame: %d %d %d %d %d %d", c.u(0).tslot[0], c.u(0).tslot[1], c.u(0).tslot[2], c.u(0).tslot[3],
          c.u(0).tslot[4], c.u(0).tslot[5]);
    CHECK(NEAR(unit_dist(c.u(0), c.u(1)), 3.0f, 1.6f), "2v2 partners %.2f yd apart", unit_dist(c.u(0), c.u(1)));
    DuelConfig bad = arena_cfg(4);
    char err[128] = {0};
    DuelRuleset* rr = make_rules();
    CHECK(duel_create(rr, &bad, err, 128) == nullptr, "team_size 4 is refused");
    free(rr);
}

static void test_arena_target_slots_and_spell_sides() {
    DuelConfig cfg = arena_cfg(3);
    Ar a(cfg, {3, 1, 0, 1, 0, 2});   /* healer 0, warrior 1, mage 2 v warrior 3, mage 4, rogue 5 */
    a.place(0, 0.0f, 0.0f, 0.0f);
    a.place(1, -5.0f, 2.0f, 0.0f);
    a.place(2, -5.0f, -2.0f, 0.0f);
    a.place(3, 15.0f, 0.0f, DUEL_PI);
    a.place(4, 15.0f, 4.0f, DUEL_PI);
    a.place(5, 15.0f, -4.0f, DUEL_PI);
    const int8_t* f = a.u(0).tslot;   /* enemies mage 4, warrior 3, rogue 5; itself; allies mage 2, warrior 1 */
    CHECK(f[0] == 4 && f[1] == 3 && f[2] == 5 && f[4] == 2 && f[5] == 1, "healer frame %d %d %d %d %d %d",
          f[0], f[1], f[2], f[3], f[4], f[5]);
    std::vector<uint8_t> m = a.masks(0);
    bool all = true;
    for (int t = 0; t < DUEL_N_TARGETS; ++t) all = all && a.row_ok(m, t);
    CHECK(all, "every living, seen unit can be selected");
    for (int t = 0; t < DUEL_N_TARGETS; ++t) {
        bool foe = t < DUEL_N_ENEMY_SLOTS;
        CHECK(a.bit(m, t, 0, S_BOLT) == foe, "a hostile spell on enemy slots only (slot %d)", t);
        CHECK(a.bit(m, t, 0, S_FHEAL) == !foe, "a friendly heal on itself and allies only (slot %d)", t);
        CHECK(a.bit(m, t, 0, S_FSHIELD) == !foe, "a friendly shield on itself and allies only (slot %d)", t);
        CHECK(a.bit(m, t, 0, S_ANYHIT), "a friend-or-foe spell on every slot (slot %d)", t);
        CHECK(a.bit(m, t, 0, S_NOVA) && a.bit(m, t, 0, S_SELFHEAL) && a.bit(m, t, 0, S_WARD),
              "spells without a target on every slot (slot %d)", t);
    }
    a.u(0).target = 1;
    CHECK(try_cast(a.c, 0, S_BOLT, true) == FAIL_BAD_TARGET, "a hostile spell at an ally: BAD_TARGET");
    a.u(0).target = 0;
    CHECK(try_cast(a.c, 0, S_BOLT, true) == FAIL_BAD_TARGET, "a hostile spell at itself: BAD_TARGET");
    CHECK(try_cast(a.c, 0, S_FHEAL, true) == FAIL_NONE, "a friendly heal on itself");
    a.u(0).target = 3;
    CHECK(try_cast(a.c, 0, S_FHEAL, true) == FAIL_BAD_TARGET, "a friendly heal at an enemy: BAD_TARGET");
    CHECK(try_cast(a.c, 0, S_ANYHIT, true) == FAIL_NONE, "friend-or-foe at an enemy");
    /* range for a friend: 40 yd + both reaches (1.5 each) */
    a.u(0).target = 1;
    a.place(1, -44.0f, 0.0f, 0.0f);
    CHECK(try_cast(a.c, 0, S_FHEAL, true) == FAIL_RANGE, "an ally 44 yd away: out of range (43)");
    a.place(1, -42.0f, 0.0f, 0.0f);
    CHECK(try_cast(a.c, 0, S_FHEAL, true) == FAIL_NONE, "an ally 42 yd away: in range");
    /* a target slot that cannot be selected keeps the current target; dead units cannot be selected */
    a.decide(0, -1, MV_NONE, FC_KEEP, DUEL_SLOT_ALLY0 + 1);
    CHECK(a.u(0).target == 1 && a.u(0).victim == 4, "selecting an ally: target 1, victim stays %d", a.u(0).victim);
    a.kill(2);
    m = a.masks(0);
    CHECK(!a.row_ok(m, DUEL_SLOT_ALLY0), "a dead ally's row is all zeros");
    a.decide(0, -1, MV_NONE, FC_KEEP, DUEL_SLOT_ALLY0);
    CHECK(a.u(0).target == 1, "a dead unit's slot keeps the current target (%d)", a.u(0).target);
    /* unseen enemies: a stealthed rogue at 15 yd (detection 9 yd) is not selectable while others are seen */
    aura_apply(a.c, 5, 5, A_STEALTH, -1, 0.0f, false);
    m = a.masks(0);
    CHECK(!a.row_ok(m, 2) && a.row_ok(m, 0) && a.row_ok(m, 1), "an unseen enemy's row is all zeros");
    aura_apply(a.c, 3, 3, A_STEALTH, -1, 0.0f, false);
    aura_apply(a.c, 4, 4, A_STEALTH, -1, 0.0f, false);
    m = a.masks(0);   /* none seen: any living enemy can be selected, to turn toward where it was last seen */
    CHECK(a.row_ok(m, 0) && a.row_ok(m, 1) && a.row_ok(m, 2), "no enemy seen: the unseen ones become selectable");
    CHECK(!a.bit(m, 0, 0, S_BOLT) && !a.bit(m, 0, 0, S_ANYHIT) && a.bit(m, 0, 0, S_NOVA),
          "... but only for spells without a target");
    /* a stealthed ally is always seen (a group member) */
    aura_apply(a.c, 1, 1, A_STEALTH, -1, 0.0f, false);
    CHECK(can_see(a.c, 0, 1) && a.row_ok(a.masks(0), DUEL_SLOT_ALLY0 + 1), "a stealthed ally stays visible and selectable");
    /* a 2v2: the empty slots have rows of zeros; the own row is always selectable, even dead */
    Ar b(arena_cfg(2), {3, 1, 0, 2});
    m = b.masks(0);
    CHECK(!b.row_ok(m, 2) && !b.row_ok(m, DUEL_SLOT_ALLY0 + 1) && b.row_ok(m, DUEL_SLOT_SELF), "2v2: empty slots zero");
    b.kill(0);
    m = b.masks(0);
    int sum = 0;
    for (size_t i = 0; i < m.size(); ++i) sum += m[i];
    CHECK(sum == 1 && m[(size_t)DUEL_SLOT_SELF * DUEL_MASK_DIM] == 1, "a dead unit: only its own slot, no ability");
}

static void test_arena_line_of_sight_to_a_friend() {
    DuelConfig cfg = arena_cfg(2);
    cfg.arena_pillars = 4; cfg.pillar_radius = 2.5f; cfg.pillar_dist = 10.0f;
    Ar a(cfg, {3, 1, 0, 2});
    float px = a.e->pillar_x[0], py = a.e->pillar_y[0], d = sqrtf(px * px + py * py), ux = px / d, uy = py / d;
    a.place(0, px - ux * 6.0f, py - uy * 6.0f, atan2f(uy, ux));
    a.place(1, px + ux * 6.0f, py + uy * 6.0f, 0.0f);   /* the ally behind the pillar */
    a.place(2, -30.0f, -30.0f, 0.0f);
    a.place(3, 30.0f, 30.0f, 0.0f);
    a.u(0).target = 1;
    CHECK(try_cast(a.c, 0, S_FHEAL, true) == FAIL_LOS, "a heal needs line of sight to the ally");
    CHECK(!a.bit(a.masks(0), DUEL_SLOT_ALLY0, 0, S_FHEAL), "... and the mask knows it");
    a.place(1, px - ux * 6.0f + uy * 4.0f, py - uy * 6.0f - ux * 4.0f, 0.0f);
    CHECK(try_cast(a.c, 0, S_FHEAL, true) == FAIL_NONE, "beside the healer: in sight");
}

static void test_arena_victim_and_friendly_casts() {
    Ar a(arena_cfg(2), {1, 0, 0, 1});   /* warrior 0 + mage 1 v mage 2 + warrior 3 */
    a.place(0, 0.0f, 0.0f, 0.0f);
    a.place(1, -3.0f, 0.0f, 0.0f);
    a.place(2, 2.0f, 0.0f, DUEL_PI);
    a.place(3, 25.0f, 10.0f, DUEL_PI);
    CHECK(a.u(0).tslot[0] == 2 && a.u(0).tslot[1] == 3 && a.u(0).tslot[DUEL_SLOT_ALLY0] == 1, "warrior frame");
    a.decide(0, -1, MV_NONE, FC_TARGET, 0);
    a.events();
    a.decide(0, -1, MV_NONE, FC_KEEP, DUEL_SLOT_ALLY0);   /* select the ally, keep facing the enemy */
    CHECK(a.u(0).target == 1 && a.u(0).victim == 2, "target the ally, the victim stays the enemy");
    int at2 = 0, at1 = 0;
    for (int i = 0; i < 160; ++i) {
        a.tick();
        for (auto& ev : a.events())
            if (ev.type == EV_DAMAGE && ev.src == 0 && ev.spell < 0) { at2 += ev.dst == 2; at1 += ev.dst == 1; }
    }
    CHECK(at2 >= 2 && at1 == 0, "the auto attack keeps hitting the enemy (%d swings) and never the ally (%d)", at2, at1);
    /* an area spell with a friend selected hits the enemies around, not the friend */
    a.decide(1, S_NOVA, MV_NONE, FC_KEEP, DUEL_SLOT_SELF);
    CHECK((a.u(2).state & US_ROOTED) && !(a.u(0).state & US_ROOTED) && !(a.u(3).state & US_ROOTED),
          "Frost-Nova-like spell cast with itself selected: the enemy in reach rooted, the ally and the far enemy not");
    /* a heal and a shield on an ally; the healer is credited; friend-or-foe both ways */
    Ar b(arena_cfg(2), {3, 1, 0, 2});
    b.place(0, 0.0f, 0.0f, 0.0f); b.place(1, -5.0f, 0.0f, 0.0f); b.place(2, 10.0f, 0.0f, DUEL_PI); b.place(3, 12.0f, 3.0f, DUEL_PI);
    b.u(1).hp = 10000.0f;
    b.u(0).target = 1;
    CHECK(try_cast(b.c, 0, S_FHEAL, false) == FAIL_NONE, "heal the ally");
    CHECK(b.u(1).hp == 13000.0f && b.u(0).heal_done == 3000.0f, "10 %% of 30000 = 3000 (hp %.0f, credited %.0f)",
          b.u(1).hp, b.u(0).heal_done);
    b.u(0).gcd_ms = 0;
    CHECK(try_cast(b.c, 0, S_FSHIELD, false) == FAIL_NONE, "shield the ally");
    int si = aura_find(b.u(1), A_HSHIELD, 0);
    CHECK(si >= 0 && b.u(1).auras[si].amount[0] == 1000.0f && b.u(1).dr_level[0] == 0, "the ally's shield: 1000, no DR");
    b.u(0).gcd_ms = 0;
    b.u(1).hp = 10000.0f;
    CHECK(try_cast(b.c, 0, S_ANYHIT, false) == FAIL_NONE && b.u(1).hp == 11500.0f, "friend-or-foe on the ally: 5 %% heal");
    b.u(0).gcd_ms = 0;
    b.u(0).target = 2;
    float hp2 = b.u(2).hp;
    CHECK(try_cast(b.c, 0, S_ANYHIT, false) == FAIL_NONE && b.u(2).hp == hp2 - 100.0f, "friend-or-foe on the enemy: 100 damage");
}

static void test_arena_team_elimination_3v3() {
    Ar a(arena_cfg(3), {0, 1, 2, 0, 1, 2});
    for (int k = 0; k < 6; ++k) a.place(k, (k < 3 ? -20.0f : 20.0f), 3.0f * (k % 3), 0.0f);
    a.kill(0); a.kill(1);
    a.tick();
    CHECK(!a.e->done, "two of three down: the match goes on");
    a.kill(2);
    a.tick();
    CHECK(a.e->done && a.e->winner == 1 && a.e->end_reason == 1, "all three down: team 1 wins (done %d winner %d)",
          a.e->done, a.e->winner);
}

/* ABI 13 arena_first_death: the first death ends the match and loses it for that team (a retail Solo Shuffle round);
 * a death on both teams in the same tick is both teams out. Off, one death goes on (test_arena_team_elimination_3v3). */
static void test_arena_first_death() {
    DuelConfig cfg = arena_cfg(3);
    cfg.arena_first_death = 1;
    Ar a(cfg, {0, 1, 2, 0, 1, 2});
    for (int k = 0; k < 6; ++k) a.place(k, (k < 3 ? -20.0f : 20.0f), 3.0f * (k % 3), 0.0f);
    a.tick(3);
    CHECK(!a.e->done, "first death: nobody down, the match goes on");
    a.kill(4);
    a.tick();
    CHECK(a.e->done && a.e->winner == 0 && a.e->end_reason == 1,
          "first death: one of team 1 down, team 0 wins (done %d winner %d reason %d)", a.e->done, a.e->winner,
          a.e->end_reason);
    a.reset(2);
    a.kill(0);
    a.tick();
    CHECK(a.e->done && a.e->winner == 1 && a.e->end_reason == 1, "first death: one of team 0 down, team 1 wins (winner %d)",
          a.e->winner);
    a.reset(3);
    a.kill(2); a.kill(3);
    a.tick();
    CHECK(a.e->done && a.e->winner == 3 && a.e->end_reason == 4,
          "first death on both teams in one tick: both out (winner %d reason %d)", a.e->winner, a.e->end_reason);
    DuelConfig c2 = arena_cfg(2);
    c2.arena_first_death = 1;
    Ar b(c2, {3, 0, 1, 2});   /* the healer, mage v warrior, rogue */
    b.kill(0);
    b.tick();
    CHECK(b.e->done && b.e->winner == 1, "first death, 2v2: the healer down, team 1 wins (winner %d)", b.e->winner);
}

static void test_arena_random_bot_follows_the_masks() {
    Ar a(arena_cfg(3), {3, 1, 0, 1, 0, 2}, 0, 7);
    int bad = 0, picks = 0, friendly = 0;
    for (int i = 0; i < 400; ++i) {
        for (int k = 0; k < 6; ++k) {
            if (!unit_alive(a.u(k))) continue;
            std::vector<uint8_t> m = a.masks(k);
            int32_t out[DUEL_N_ACT_ARENA];
            duel_env_bot_action(a.s, 0, k, BOT_RANDOM, out);
            ++picks;
            if (!m[(size_t)out[3] * DUEL_MASK_DIM] || (out[0] > 0 && !m[(size_t)out[3] * DUEL_MASK_DIM + out[0]])) ++bad;
            friendly += out[3] >= DUEL_SLOT_SELF;
        }
        std::vector<int32_t> bots(6, BOT_RANDOM);
        duel_set_bots(a.s, bots.data());
        env_decide(a.s, a.e, nullptr);
        a.tick(2);
        if (a.e->done) break;
    }
    CHECK(bad == 0 && picks > 500, "the random bot picks selectable slots and allowed abilities (%d bad of %d)", bad, picks);
    CHECK(friendly > picks / 6, "... friendly slots too (%d of %d)", friendly, picks);
}

static void test_arena_healing_layers() {
    /* layer 1, the 3.3.5a arena rule (74410): -10 % healing done; layer 2, the growing dampening: from the gates (no
     * preparation here) 0 %, +1 % every 10 s */
    DuelConfig cfg = arena_cfg(2);
    cfg.arena_heal_done_pct = -10.0f; cfg.dampening = 1;
    cfg.damp_start_pct = 0.0f; cfg.damp_rate_pct = 1.0f; cfg.damp_step_s = 10.0f; cfg.damp_max_pct = 100.0f;
    Ar a(cfg, {3, 1, 0, 2});
    a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -5.0f, 0.0f, 0.0f); a.place(2, 30.0f, 10.0f, DUEL_PI); a.place(3, 30.0f, -10.0f, DUEL_PI);
    auto selfheal = [&]() { a.u(0).gcd_ms = 0; a.u(0).hp = 5000.0f; try_cast(a.c, 0, S_SELFHEAL, false); return a.u(0).hp - 5000.0f; };
    CHECK(damp_pct(a.s, a.e) == 0.0f && a.obs(0, "arena.heal_done") == -0.1f && a.obs(0, "arena.dampening") == 0.0f,
          "at the gate: dampening 0 %%, arena -10 %%");
    /* 20 % of 20000 = 4000, x 0.9 done (arena) = 3600, x 1 taken */
    float h = selfheal();
    CHECK(h == 3600.0f && a.u(0).heal_done == 3600.0f, "self heal at 0 s: %.0f (3600)", h);
    a.tick(500);   /* 25 s: two whole 10 s steps */
    DuelSnapshot snap;
    duel_env_snapshot(a.s, 0, &snap);
    CHECK(damp_pct(a.s, a.e) == 2.0f && snap.dampening == 2.0f && NEAR(a.obs(0, "arena.dampening"), 0.02f, 1e-7),
          "25 s: dampening 2 %% (%.2f)", damp_pct(a.s, a.e));
    h = selfheal();
    CHECK(h == 3528.0f, "self heal at 25 s: int(3600 x 0.98) = 3528 (%.0f)", h);
    aura_apply(a.c, 2, 0, A_MS, -1, 0.0f, false);
    h = selfheal();
    CHECK(h == 1764.0f, "with -50 %% healing taken: int(3600 x 0.5 x 0.98) = 1764 (%.0f)", h);
    /* shields at 25 s: a plain one shrinks by the dampening only (1000 x 0.98 = 980), a heal-like one takes the arena
     * -10 % first (1000 + int(-100) = 900, then int(900 x 0.98) = 882) */
    a.u(0).gcd_ms = 0;
    try_cast(a.c, 0, S_WARD, false);
    int wi = aura_find(a.u(0), A_ABSORB, 0);
    CHECK(wi >= 0 && a.u(0).auras[wi].amount[0] == 980.0f, "plain shield at 25 s: 980 (%.1f)", wi >= 0 ? a.u(0).auras[wi].amount[0] : -1.0f);
    a.u(0).gcd_ms = 0;
    a.u(0).target = 0;
    try_cast(a.c, 0, S_FSHIELD, false);
    int hi = aura_find(a.u(0), A_HSHIELD, 0);
    CHECK(hi >= 0 && a.u(0).auras[hi].amount[0] == 882.0f, "heal-like shield at 25 s: 882 (%.1f)", hi >= 0 ? a.u(0).auras[hi].amount[0] : -1.0f);
    a.tick(400);   /* 45 s: 4 %; a shield keeps the size it was cast with */
    wi = aura_find(a.u(0), A_ABSORB, 0);
    CHECK(damp_pct(a.s, a.e) == 4.0f && wi >= 0 && a.u(0).auras[wi].amount[0] == 980.0f, "the shield is still 980 at 45 s");
    /* the HoT, 3 % of 20000 a second = 600, cast at 45 s: its ticks come in the updates at 45.95, 46.95 ... s, so
     * five at 4 % (int(600 x 0.9 x 0.96) = 518), then int(600 x 0.9 x 0.95) = 513 from 50.95 s */
    a.u(0).gcd_ms = 0;
    a.u(0).hp = 1000.0f;
    a.events();
    try_cast(a.c, 0, S_HOT, false);
    std::vector<int> ticks;
    for (int i = 0; i < 160 && ticks.size() < 7; ++i) {
        a.tick();
        for (auto& ev : a.events()) if (ev.type == EV_HEAL && ev.dst == 0 && ev.aura == A_HOT) ticks.push_back(ev.amount);
    }
    CHECK(ticks.size() == 7 && ticks[0] == 518 && ticks[4] == 518 && ticks[5] == 513 && ticks[6] == 513,
          "HoT ticks: %d %d %d %d %d %d %d (518 x5, 513 x2)", ticks.size() > 0 ? ticks[0] : -1,
          ticks.size() > 1 ? ticks[1] : -1, ticks.size() > 2 ? ticks[2] : -1, ticks.size() > 3 ? ticks[3] : -1,
          ticks.size() > 4 ? ticks[4] : -1, ticks.size() > 5 ? ticks[5] : -1, ticks.size() > 6 ? ticks[6] : -1);
    CHECK(a.u(0).hp == 1000.0f + 5 * 518 + 2 * 513, "the HoT restored %.0f", a.u(0).hp - 1000.0f);
    /* the cap */
    DuelConfig cc = cfg;
    cc.damp_max_pct = 3.0f;
    Ar b(cc, {3, 1, 0, 2});
    b.tick(1200);
    CHECK(damp_pct(b.s, b.e) == 3.0f, "capped at 3 %% after 60 s (%.1f)", damp_pct(b.s, b.e));
    /* the preparation: 0 until the gates, then the start value */
    DuelConfig cp = cfg;
    cp.countdown_ms = 5000; cp.damp_start_pct = 30.0f;
    Ar c(cp, {3, 1, 0, 2});
    c.tick(99);
    float before = damp_pct(c.s, c.e);
    c.tick(1);
    CHECK(before == 0.0f && damp_pct(c.s, c.e) == 30.0f, "0 %% in the preparation, 30 %% at the gate (%.1f, %.1f)",
          before, damp_pct(c.s, c.e));
    /* ABI 12, retail Solo Shuffle: 10 % at the gate, the rise (+1 % every 2.4 s = 25 %/min) only from 60 s on: the first
     * step lands at 62.4 s; 35 % at 2:00, 100 % at 4:36 */
    DuelConfig cs = cfg;
    cs.damp_start_pct = 10.0f; cs.damp_rate_pct = 1.0f; cs.damp_step_s = 2.4f; cs.damp_delay_s = 60.0f;
    Ar sh(cs, {3, 1, 0, 2});
    float dq[5];
    sh.tick(1199); dq[0] = damp_pct(sh.s, sh.e);   /* 59.95 s */
    sh.tick(48);   dq[1] = damp_pct(sh.s, sh.e);   /* 62.35 s */
    sh.tick(1);    dq[2] = damp_pct(sh.s, sh.e);   /* 62.40 s */
    sh.tick(1152); dq[3] = damp_pct(sh.s, sh.e);   /* 120 s */
    sh.tick(3120); dq[4] = damp_pct(sh.s, sh.e);   /* 276 s */
    CHECK(dq[0] == 10.0f && dq[1] == 10.0f && dq[2] == 11.0f && dq[3] == 35.0f && dq[4] == 100.0f,
          "Solo Shuffle schedule: %.1f %.1f %.1f %.1f %.1f (10 10 11 35 100)", dq[0], dq[1], dq[2], dq[3], dq[4]);
    /* ABI 12, retail 2v2: 30 % with a healer in the match (either team), 10 % without; +1 % every 10 s from the gate */
    DuelConfig c2 = cfg;
    c2.damp_start_pct = 10.0f; c2.damp_start_healer_pct = 30.0f; c2.damp_rate_pct = 1.0f; c2.damp_step_s = 10.0f;
    Ar nh(c2, {1, 0, 2, 1});
    Ar h0(c2, {3, 1, 0, 2});
    Ar h1(c2, {1, 0, 3, 2});
    h0.s->r.classes[3].healer = 1;
    h1.s->r.classes[3].healer = 1;
    float g[3] = {damp_pct(nh.s, nh.e), damp_pct(h0.s, h0.e), damp_pct(h1.s, h1.e)};
    nh.tick(500); h0.tick(500); h1.tick(500);   /* 25 s */
    CHECK(g[0] == 10.0f && g[1] == 30.0f && g[2] == 30.0f && damp_pct(nh.s, nh.e) == 12.0f &&
          damp_pct(h0.s, h0.e) == 32.0f && damp_pct(h1.s, h1.e) == 32.0f,
          "2v2 schedule: no healer %.0f, healer on team 0 / 1 %.0f / %.0f at the gate; %.0f / %.0f / %.0f at 25 s",
          g[0], g[1], g[2], damp_pct(nh.s, nh.e), damp_pct(h0.s, h0.e), damp_pct(h1.s, h1.e));
    /* layer 1 alone (the default arena): no growth; layer 2 off */
    DuelConfig c1 = arena_cfg(2);
    c1.arena_heal_done_pct = -10.0f;
    Ar d1(c1, {3, 1, 0, 2});
    d1.tick(1000);
    d1.u(0).hp = 5000.0f;
    try_cast(d1.c, 0, S_SELFHEAL, false);
    CHECK(d1.u(0).hp == 8600.0f && damp_pct(d1.s, d1.e) == 0.0f, "arena -10 %% only, at 50 s: +3600 (%.0f)", d1.u(0).hp - 5000.0f);
    d1.u(0).gcd_ms = 0;
    try_cast(d1.c, 0, S_WARD, false);   /* a plain shield is not touched by the arena rule */
    d1.u(0).gcd_ms = 0;
    d1.u(0).target = 0;
    try_cast(d1.c, 0, S_FSHIELD, false);
    int p1 = aura_find(d1.u(0), A_ABSORB, 0), q1 = aura_find(d1.u(0), A_HSHIELD, 0);
    CHECK(p1 >= 0 && d1.u(0).auras[p1].amount[0] == 1000.0f && q1 >= 0 && d1.u(0).auras[q1].amount[0] == 900.0f,
          "arena rule: plain shield 1000, heal-like 900");
    /* a duel never dampens: the same rules in a duel heal 20 % = 4000 */
    DuelConfig dc = make_cfg(1);
    dc.arena_heal_done_pct = -10.0f; dc.dampening = 1; dc.damp_start_pct = 50.0f; dc.damp_rate_pct = 1.0f; dc.damp_step_s = 10.0f;
    dc.damp_max_pct = 100.0f;
    DuelRuleset* dr = make_rules();
    char err[128] = {0};
    DuelSim* ds = duel_create(dr, &dc, err, 128);
    ds->envs[0].cls[0] = 3;
    duel_env_reset(ds, 0, 1);
    Ctx dcx{ds, &ds->envs[0], &ds->r};
    for (int i = 0; i < 600; ++i) env_tick(ds, &ds->envs[0]);
    ds->envs[0].u[0].hp = 5000.0f;
    try_cast(dcx, 0, S_SELFHEAL, false);
    CHECK(ds->envs[0].u[0].hp == 9000.0f && damp_pct(ds, &ds->envs[0]) == 0.0f, "a duel: +4000, no dampening (%.0f)",
          ds->envs[0].u[0].hp - 5000.0f);
    duel_destroy(ds);
    free(dr);
}

/* ---- ABI 10: the healing framework (docs/research/priest.md §9) ------------------------------------------------- */
static void test_healing_framework_abi10() {
    DuelConfig cfg = arena_cfg(2);
    cfg.arena_heal_done_pct = -10.0f;
    Ar a(cfg, {3, 1, 0, 2});
    a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -5.0f, 0.0f, 0.0f); a.place(2, 30.0f, 10.0f, DUEL_PI); a.place(3, 30.0f, -10.0f, DUEL_PI);
    a.tick();   /* the gates open (they would purge the short buffs below) */
    auto heal = [&](int tgt) {
        a.u(0).gcd_ms = 0; a.u(0).target = tgt; a.u(tgt).hp = 1000.0f;
        int f = try_cast(a.c, 0, S_DHEAL, false);
        return f == FAIL_NONE ? a.u(tgt).hp - 1000.0f : -1.0f;
    };
    float h = heal(1);
    CHECK(h == 900.0f, "direct heal 1000 x the arena's 0.9 = 900 (%.0f)", h);
    aura_apply(a.c, 0, 0, A_FP, -1, 0.0f, false);
    h = heal(1);
    CHECK(h == 935.0f, "+4 %% healing done: 1000 x (1.04f x 0.9f = 0.93599999) = 935 (%.0f)", h);
    aura_apply(a.c, 2, 0, A_UA, -1, 0.0f, false);
    h = heal(1);
    CHECK(h == 467.0f, "Unrelenting Assault on the healer: x 0.5 more = 467 (%.0f)", h);
    aura_apply(a.c, 2, 1, A_MS, -1, 0.0f, false);
    aura_apply(a.c, 1, 1, A_FW, -1, 0.0f, false);
    h = heal(1);
    CHECK(h == 268.0f, "taken: the strongest negative (-50) x the strongest positive (+15): int(467 x 0.575) = 268 (%.0f)", h);
    a.e->debug = DBG_FORCE_HIT | DBG_FORCE_CRIT;
    h = heal(1);
    CHECK(h == 402.0f, "a crit heal adds heal / 2 after the taken side: 268 + 134 = 402 (%.0f)", h);
    a.e->debug = DBG_FORCE_HIT | DBG_FORCE_NOCRIT;
    /* the heal-like shield ignores the negative healing-done % (the PW:S script): 1000 + int(1000 x 4 %) = 1040, then
     * + int(1040 x -10 %) = 936 */
    a.u(0).gcd_ms = 0;
    a.u(0).target = 0;
    try_cast(a.c, 0, S_FSHIELD, false);
    int hi = aura_find(a.u(0), A_HSHIELD, 0);
    CHECK(hi >= 0 && a.u(0).auras[hi].amount[0] == 936.0f, "heal-like shield under Unrelenting Assault: 936 (%.1f)",
          hi >= 0 ? a.u(0).auras[hi].amount[0] : -1.0f);
    /* a regeneration aura takes the strongest negative healing-done %: Unrelenting Assault's -50 instead of the arena's
     * -10 (3 % of 20000 = 600 -> 300) */
    a.u(0).gcd_ms = 0;
    a.u(0).hp = 1000.0f;
    a.events();
    try_cast(a.c, 0, S_HOT, false);
    int first_tick = -1;
    for (int i = 0; i < 40 && first_tick < 0; ++i) {
        a.tick();
        for (auto& ev : a.events()) if (ev.type == EV_HEAL && ev.dst == 0 && ev.aura == A_HOT) first_tick = ev.amount;
    }
    CHECK(first_tick == 300, "regeneration under Unrelenting Assault: 300 (%d)", first_tick);
    /* absorb order (AbsorbAuraOrderPred): the first-absorbing shield, then the plain ward, then the heal-like one,
     * whatever the application order */
    aura_apply(a.c, 1, 1, A_SHLAST, -1, 0.0f, false);
    aura_apply(a.c, 1, 1, A_ABSORB, -1, 0.0f, false);
    aura_apply(a.c, 1, 1, A_SHFIRST, -1, 0.0f, false);
    a.u(1).hp = a.u(1).max_hp;
    test_deal(a.c, 2, 1, 400.0f);
    int wi = aura_find(a.u(1), A_ABSORB, -1), li = aura_find(a.u(1), A_SHLAST, -1);
    CHECK(aura_find(a.u(1), A_SHFIRST, -1) < 0 && wi >= 0 && a.u(1).auras[wi].amount[0] == 900.0f && li >= 0 &&
          a.u(1).auras[li].amount[0] == 1000.0f && a.u(1).hp == a.u(1).max_hp,
          "400 damage: 300 by the first shield (gone), 100 by the ward, none by the last one");
    /* the regeneration and the taken side show in the observation */
    CHECK(NEAR(a.obs(0, "ally0.heal_taken"), 0.575f, 1e-6) && NEAR(a.obs(0, "self.heal_done"), 0.52f, 1e-6),
          "ally0.heal_taken %.3f (0.575), self.heal_done %.3f (0.52)", a.obs(0, "ally0.heal_taken"), a.obs(0, "self.heal_done"));
}

/* ABI 10: the triggered-proc rule (Aura::GetProcEffectMask): a triggered heal procs only TRIGGERED_CAN_PROC rows, unless
 * the spell has ATTR3_NOT_A_PROC (the Penance bolts); a cast heal procs every row */
static void test_triggered_heals_proc_only_triggered_ok_rows() {
    DuelConfig cfg = arena_cfg(2);
    Ar a(cfg, {3, 1, 0, 2}, DBG_FORCE_HIT | DBG_FORCE_CRIT);
    a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -5.0f, 0.0f, 0.0f); a.place(2, 30.0f, 10.0f, DUEL_PI); a.place(3, 30.0f, -10.0f, DUEL_PI);
    a.tick();   /* the gates */
    aura_apply(a.c, 0, 0, A_HEALPROCS, -1, 0.0f, false);
    a.u(0).power = 0.0f;
    a.u(0).fsr_ms = 0;   /* (regen counted out below) */
    a.u(0).gcd_ms = 0; a.u(0).target = 1;
    try_cast(a.c, 0, S_DHEAL, false);   /* a cast heal, a crit: both procs */
    float p1 = a.u(0).power;
    CHECK(p1 == 11.0f, "a cast crit heal procs both rows: +1 +10 = %.0f", p1);
    aura_apply(a.c, 0, 0, A_TRIGHEAL, -1, 0.0f, false);
    a.events();
    int ticks = 0;
    std::vector<int> gains;
    for (int i = 0; i < 25; ++i) {
        a.tick();
        for (auto& ev : a.events()) {
            if (ev.type == EV_HEAL && ev.src == 0 && ev.spell == S_THEAL) ++ticks;
            if (ev.type == EV_ENERGIZE && ev.src == 0 && (ev.flags & 4)) gains.push_back(ev.amount);
        }
    }
    CHECK(ticks == 1 && gains.size() == 1 && gains[0] == 10, "a triggered crit heal: only the TRIGGERED_CAN_PROC row "
          "(%d heals, %d procs, first %d)", ticks, (int)gains.size(), gains.empty() ? -1 : gains[0]);
    a.s->r.spells[S_THEAL].flags2 |= SF2_NOT_A_PROC;   /* ATTR3_NOT_A_PROC: every row again */
    gains.clear();
    for (int i = 0; i < 21; ++i) {
        a.tick();
        for (auto& ev : a.events()) if (ev.type == EV_ENERGIZE && ev.src == 0 && (ev.flags & 4)) gains.push_back(ev.amount);
    }
    CHECK(gains.size() == 2, "with NOT_A_PROC the triggered crit heal procs both rows (%d procs)", (int)gains.size());
}

/* ABI 11: Spell::EffectDispel. An aura with a 0 % chance (100 % resistance from its caster's class) leaves the list
 * without using the attempt, so a one-attempt dispel always takes the other one; a failed roll uses the attempt and
 * removes nothing; the resistance counts only while the caster is of the owning class. */
static void test_dispel_core_abi11() {
    int always = 0, runs = 0;
    for (uint64_t seed = 1; seed <= 24; ++seed) {
        Ar a(arena_cfg(2), {3, 1, 1, 3}, DBG_FORCE_HIT | DBG_FORCE_NOCRIT, seed);
        a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -3.0f, 0.0f, 0.0f); a.place(2, 10.0f, 0.0f, DUEL_PI); a.place(3, 10.0f, 5.0f, DUEL_PI);
        a.tick();
        aura_apply(a.c, 2, 2, A_BUFFR100, -1, 0.0f, false);   /* cast by the class-1 unit: 0 % */
        aura_apply(a.c, 2, 2, A_BUFFR0, -1, 0.0f, false);
        a.u(0).target = 2;
        a.u(0).gcd_ms = 0;
        ++runs;
        if (try_cast(a.c, 0, S_DISPEL1, false) == FAIL_NONE && aura_find(a.u(2), A_BUFFR0, -1) < 0 &&
            aura_find(a.u(2), A_BUFFR100, -1) >= 0)
            ++always;
    }
    CHECK(always == runs, "the 0 %% aura is skipped, the attempt takes the other one: %d / %d", always, runs);
    {
        Ar a(arena_cfg(2), {3, 1, 1, 3}, DBG_FORCE_HIT | DBG_FORCE_NOCRIT | DBG_DISPEL_FAIL, 3);
        a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -3.0f, 0.0f, 0.0f); a.place(2, 10.0f, 0.0f, DUEL_PI); a.place(3, 10.0f, 5.0f, DUEL_PI);
        a.tick();
        aura_apply(a.c, 2, 2, A_BUFFR0, -1, 0.0f, false);
        a.events();
        a.u(0).target = 2; a.u(0).gcd_ms = 0;
        try_cast(a.c, 0, S_DISPEL1, false);
        int fail = 0, chance = -1;
        for (auto& ev : a.events()) if (ev.type == EV_DISPEL_FAIL && ev.dst == 2) { ++fail; chance = ev.amount; }
        CHECK(fail == 1 && chance == 100 && aura_find(a.u(2), A_BUFFR0, -1) >= 0,
              "a failed roll uses the attempt and removes nothing (%d fails, chance %d)", fail, chance);
        /* the resistance belongs to the caster's class: the same aura cast by a class-3 unit is removed */
        a.e->debug = DBG_FORCE_HIT | DBG_FORCE_NOCRIT;
        aura_apply(a.c, 3, 2, A_BUFFR100, -1, 0.0f, false);
        int bi = aura_find(a.u(2), A_BUFFR100, -1);
        CHECK(bi >= 0 && dispel_chance(a.c, 2, bi, true) == 100, "a class-3 caster's copy: chance 100 (%d)",
              bi >= 0 ? dispel_chance(a.c, 2, bi, true) : -1);
    }
}

/* ABI 11: Shadow Word: Death. A hit that leaves the target alive puts the stored hit (here 1000) on the caster as a
 * 1 s DoT that ticks once; a killing blow removes it (proc flag KILL): no self-damage. */
static void test_shadow_word_death_backlash() {
    {
        Ar a(arena_cfg(2), {3, 1, 1, 3});
        a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -3.0f, 0.0f, 0.0f); a.place(2, 10.0f, 0.0f, DUEL_PI); a.place(3, 10.0f, 5.0f, DUEL_PI);
        a.tick();
        a.events();
        a.u(0).target = 2; a.u(0).gcd_ms = 0;
        float hp0 = a.u(0).hp;
        CHECK(try_cast(a.c, 0, S_SWD, false) == FAIL_NONE, "SW:D cast");
        int bi = aura_find(a.u(0), A_BACKLASH, 0);
        CHECK(bi >= 0 && a.u(0).auras[bi].amount[0] == 1000.0f, "the backlash holds the hit (%.0f)", bi >= 0 ? a.u(0).auras[bi].amount[0] : -1.0f);
        int self = 0, at = -1;
        for (int i = 0; i < 25; ++i) {
            a.tick();
            for (auto& ev : a.events())
                if (ev.type == EV_DAMAGE && ev.src == 0 && ev.dst == 0 && (ev.flags & 1)) { self += ev.amount; if (at < 0) at = i; }
        }
        CHECK(self == 1000 && a.u(0).hp == hp0 - 1000.0f && at == 19, "one 1000 tick after 1 s (%d at tick %d)", self, at);
    }
    {
        Ar a(arena_cfg(2), {3, 1, 1, 3});
        a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -3.0f, 0.0f, 0.0f); a.place(2, 10.0f, 0.0f, DUEL_PI); a.place(3, 10.0f, 5.0f, DUEL_PI);
        a.tick();
        a.u(2).hp = 500.0f;
        a.events();
        a.u(0).target = 2; a.u(0).gcd_ms = 0;
        float hp0 = a.u(0).hp;
        try_cast(a.c, 0, S_SWD, false);
        a.tick(25);
        CHECK(!unit_alive(a.u(2)) && aura_find(a.u(0), A_BACKLASH, -1) < 0 && a.u(0).hp == hp0,
              "a killing blow cancels the backlash (hp %.0f -> %.0f)", hp0, a.u(0).hp);
    }
}

/* ABI 14 training randomization (2026-10-11). rand_healer_immune_prob: each team's healer is immune to all
 * damage for the whole match, its own Shadow Word: Death backlash included, and nobody else is; its own spells and the
 * others' damage go on. rand_hp_bonus_pct: every unit's max health * (1 + U(0, p / 100)), drawn per unit, full health. */
static void test_training_randomization_abi14() {
    DuelConfig cfg = arena_cfg(2);
    cfg.rand_healer_immune_prob = 1.0f;
    Ar a(cfg, {3, 0, 0, 3});   /* healer, caster v caster, healer */
    a.s->r.classes[3].healer = 1;
    a.reset(5);
    CHECK(a.u(0).match_immune && a.u(3).match_immune && !a.u(1).match_immune && !a.u(2).match_immune,
          "probability 1: both healers immune, nobody else (%d %d %d %d)", a.u(0).match_immune, a.u(1).match_immune,
          a.u(2).match_immune, a.u(3).match_immune);
    CHECK(a.u(0).immune_dmg == 0x7Fu && a.u(1).immune_dmg == 0u, "to every school (%x %x)", a.u(0).immune_dmg,
          a.u(1).immune_dmg);
    a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -3.0f, 0.0f, 0.0f); a.place(2, 10.0f, 0.0f, DUEL_PI); a.place(3, 10.0f, 5.0f, DUEL_PI);
    a.tick();
    float h0 = a.u(0).hp, h1 = a.u(1).hp, h2 = a.u(2).hp;
    a.u(2).target = 0; a.u(2).gcd_ms = 0;
    CHECK(try_cast(a.c, 2, S_LANCE, false) == FAIL_NONE, "a damage spell at the immune healer");
    a.tick(20);
    CHECK(a.u(0).hp == h0, "it takes no damage (%.0f -> %.0f)", h0, a.u(0).hp);
    a.u(2).target = 1; a.u(2).gcd_ms = 0;
    CHECK(try_cast(a.c, 2, S_LANCE, false) == FAIL_NONE, "the same spell at its ally");
    a.tick(20);
    CHECK(a.u(1).hp < h1, "the ally does (%.0f -> %.0f)", h1, a.u(1).hp);
    a.u(0).target = 2; a.u(0).gcd_ms = 0;
    CHECK(try_cast(a.c, 0, S_SWD, false) == FAIL_NONE, "the immune healer casts Shadow Word: Death");
    a.tick(25);
    CHECK(a.u(2).hp < h2 && a.u(0).hp == h0, "its target is hit, its backlash does nothing (%.0f -> %.0f, own %.0f)",
          h2, a.u(2).hp, a.u(0).hp);
    unit_recompute(a.c, 0);
    CHECK(a.u(0).immune_dmg == 0x7Fu, "an aura recompute keeps the match immunity");

    DuelConfig c0 = arena_cfg(2), c1 = arena_cfg(2);
    c1.rand_hp_bonus_pct = 50.0f;
    Ar b0(c0, {3, 0, 0, 3}), b1(c1, {3, 0, 0, 3});
    bool in_range = true, full = true, differ = false;
    float lo = 2.0f, hi = 0.0f;
    for (uint64_t seed = 1; seed <= 25; ++seed) {
        b0.reset(seed); b1.reset(seed);
        float r0 = b1.u(0).max_hp / b0.u(0).max_hp;
        for (int k = 0; k < 4; ++k) {
            float r = b1.u(k).max_hp / b0.u(k).max_hp;
            in_range &= r >= 1.0f && r <= 1.5f + 1e-4f;
            full &= b1.u(k).hp == b1.u(k).max_hp;
            differ |= fabsf(r - r0) > 0.01f;
            lo = fminf(lo, r); hi = fmaxf(hi, r);
            CHECK(!b1.u(k).match_immune, "no immune healer while that option is off");
        }
    }
    CHECK(in_range && full && differ && lo < 1.1f && hi > 1.4f,
          "max health bonus U(0, 50 %%) per unit, full health (range %.3f..%.3f)", lo, hi);
}

/* ABI 15, the healer buff (2026-10-13; a balance knob, not a 3.3.5a rule). healer_heal_done_pct: a healer class's healing done
 * changes by that % in an arena, on top of the arena's -10 %: its direct heals, % heals and heal-like shields. The same
 * spells cast by a class that is no healer stay as they were. */
static void test_healer_heal_bonus_abi15() {
    for (int healer = 0; healer <= 1; ++healer) {
        DuelConfig cfg = arena_cfg(2);
        cfg.arena_heal_done_pct = -10.0f;
        cfg.healer_heal_done_pct = 10.0f;
        Ar a(cfg, {3, 1, 0, 2});
        a.s->r.classes[3].healer = healer;
        a.place(0, 0.0f, 0.0f, 0.0f); a.place(1, -5.0f, 0.0f, 0.0f); a.place(2, 30.0f, 10.0f, DUEL_PI); a.place(3, 30.0f, -10.0f, DUEL_PI);
        a.tick();
        const char* who = healer ? "a healer" : "no healer";
        a.u(0).gcd_ms = 0; a.u(0).target = 1; a.u(1).hp = 1000.0f;
        CHECK(try_cast(a.c, 0, S_DHEAL, false) == FAIL_NONE, "%s: the direct heal", who);
        float h = a.u(1).hp - 1000.0f, want = healer ? 990.0f : 900.0f;
        CHECK(h == want, "%s: direct heal 1000 x 0.9 (arena)%s = %.0f (%.0f)", who, healer ? " x 1.1f (= 0.99f)" : "",
              want, h);
        a.u(0).gcd_ms = 0; a.u(1).max_hp = 20000.0f; a.u(1).hp = 1000.0f;
        CHECK(try_cast(a.c, 0, S_FHEAL, false) == FAIL_NONE, "%s: the %% heal", who);
        h = a.u(1).hp - 1000.0f; want = healer ? 1980.0f : 1800.0f;
        CHECK(h == want, "%s: 10 %% of 20000 x 0.9%s = %.0f (%.0f)", who, healer ? " x 1.1" : "", want, h);
        /* the heal-like shield, int steps as in the PW:S script: 1000 + int(1000 x -10 %) = 900, + int(900 x 10 %) */
        a.u(0).gcd_ms = 0; a.u(0).target = 0;
        CHECK(try_cast(a.c, 0, S_FSHIELD, false) == FAIL_NONE, "%s: the heal-like shield", who);
        int hi = aura_find(a.u(0), A_HSHIELD, 0);
        want = healer ? 990.0f : 900.0f;
        CHECK(hi >= 0 && a.u(0).auras[hi].amount[0] == want, "%s: heal-like shield %.0f (%.1f)", who, want,
              hi >= 0 ? a.u(0).auras[hi].amount[0] : -1.0f);
    }
}

/* ---- ABI 17: vanilla 1.12.1 rules (data/rules/vanilla1121, docs/research/vanilla1121-shadow-arms-spec.md) ----------
 * Each block switches the fixture to the vanilla rule under test (its RF_* flag and globals). Every expected number is
 * worked out by hand from the CMaNGOS classic source named in the comment, not read from the engine. */
extern void test_partial_resist_row_impl(uint32_t index, uint32_t out[5]);
extern float test_partial_resist_impl(Ctx& c, int ti, int school, float dmg);
extern float test_eff_resist_pct_impl(const Ctx& c, int ti, int school);
extern void test_deal_school_impl(Ctx& c, int src, int dst, float dmg, int school);
extern int test_roll_spell_hit_impl(Ctx& c, int ui, int ti, int spell);

/* ---- ABI 18: the vanilla abilities added after the first port (Mana Burn, Shadow Focus's class mask) -------------- */
static void test_vanilla_rules_abi18() {
    {   /* Spell::EffectPowerBurn (Spells/SpellEffects.cpp:1807-1832): new_damage = min(GetPower, damage), the target
         * loses it, the caster deals int32(new_damage x EffectMultipleValue) through CalculateSpellEffectDamage. The
         * fixture bolt (frost, no modifiers) becomes a 1000-point burn at x 0.5 against a mana target. */
        T t(20.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
        DuelSpellDef& b = t.s->r.spells[S_BOLT];
        b.n_effects = 1;
        b.effects[0] = eff(EFF_POWER_BURN, TGT_ENEMY, 1000, 1000, 0.0f, 0.5f, -1);
        b.effects[0].misc = POWER_MANA;
        b.cost = 0;
        t.s->r.classes[1].power_type = POWER_MANA;
        t.s->r.classes[1].max_power = 10000.0f;
        t.u(1).max_power = 10000.0f;
        const float have[3] = {5000.0f, 100.0f, 0.0f};
        const int burn[3] = {1000, 100, 0}, dmg[3] = {500, 50, -1};
        for (int k = 0; k < 3; ++k) {
            t.u(1).power = have[k];
            t.u(0).gcd_ms = 0;
            CHECK(t.cast(0, S_BOLT) == FAIL_NONE, "burn cast %d", k);
            t.events();
            t.tick(41);
            int got_burn = 0, got_dmg = -1;
            for (auto& ev : t.events()) {
                if (ev.type == EV_ENERGIZE && ev.src == 0 && ev.dst == 1) got_burn = -ev.amount;
                if (ev.type == EV_DAMAGE && ev.src == 0) got_dmg = ev.amount;
            }
            CHECK(got_burn == burn[k] && got_dmg == dmg[k], "%.0f mana: burned %d dealt %d (want %d / %d)", have[k],
                  got_burn, got_dmg, burn[k], dmg[k]);
            CHECK(NEAR(t.u(1).power, have[k] - burn[k], 1e-3), "%.0f mana left %.0f", have[k], t.u(1).power);
        }
        /* a target of another power type: SPELL_FAILED_BAD_TARGETS (Spell::CheckCast, Spells/Spell.cpp:5534-5541) */
        t.s->r.classes[1].power_type = POWER_RAGE;
        t.u(0).gcd_ms = 0;
        CHECK(t.cast(0, S_BOLT) == FAIL_BAD_TARGET, "burn vs rage: bad target");
        CHECK(try_cast(t.c, 0, S_BOLT, true) == FAIL_BAD_TARGET, "the dry run (the action mask) says so too");
    }
    {   /* a stun ends the wand when it lands (Unit::SetStunned -> CastStop, Entities/Unit.cpp:1479-1484, 10134-10143),
         * even when it is gone again before the unit's next wand update */
        T t(20.0f);
        t.s->r.spells[S_INSTANT].flags2 |= SF2_AUTO_REPEAT;
        CHECK(t.cast(0, S_INSTANT) == FAIL_NONE && t.u(0).wand_spell == S_INSTANT, "the wand runs");
        int k = aura_apply(t.c, 1, 0, A_STUN, S_CHARGE, 0.0f, false);
        CHECK(k >= 0 && t.u(0).wand_spell == -1, "the stun stops the wand at once");
        aura_remove_at(t.c, 0, k, false);
        t.tick(1);
        CHECK(t.u(0).wand_spell == -1, "and it stays stopped after the stun is gone");
    }
    {   /* Shadow Focus (15328): a SPELLMOD_RESIST_MISS_CHANCE spell mod on a class mask, so a per-spell hit_bonus.
         * Unit::MagicSpellHitResult at level 60 vs 60: miss 4 % (spell_miss_base) - hit, floor 1 %: 4 - 3 = 1 %
         * with a bonus of 3, the floor with 6, 4 % with none. 3 sigma over 200000 rolls: 0.04 -> 263, 0.01 -> 134. */
        T t(20.0f);
        DuelGlobals& g = t.s->r.g;
        g.rule_flags = RF_SPELL_RESIST; g.resist_skill = 300.0f; g.resist_cap_pct = 75.0f; g.spell_miss_min = 1.0f;
        t.s->r.classes[1].resist[SCHOOL_FROST] = 0.0f;
        t.s->r.classes[0].spell_hit = 0.0f;
        const float bonus[3] = {0.0f, 3.0f, 6.0f};
        const int want[3] = {8000, 2000, 2000}, tol[3] = {263, 134, 134};
        for (int k = 0; k < 3; ++k) {
            t.s->r.spells[S_INSTANT].hit_bonus = bonus[k];
            int miss = 0;
            for (int i = 0; i < 200000; ++i) miss += test_roll_spell_hit_impl(t.c, 0, 1, S_INSTANT) != OUT_HIT;
            CHECK(abs(miss - want[k]) < tol[k], "hit_bonus %.0f: %d misses / 200000 (want %d)", bonus[k], miss, want[k]);
        }
    }
}

static void test_vanilla_rules_abi17() {
    {   /* Player::RewardRage (Entities/Player.cpp:2458-2479), level 60: c = 0.0091107836 * 60^2 + 3.225598133 * 60 +
         * 4.2652911 = 230.6. A 1000-damage white hit: attacker 1000 / 230.6 * 7.5 = 32.52 -> 32.5 (ModifyPower takes
         * uint32(rage * 10)); victim 1000 / 230.6 * 2.5 = 10.84 -> 10.8. */
        T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
        DuelGlobals& g = t.s->r.g;
        g.rule_flags = RF_RAGE_VANILLA; g.rage_conversion = 230.59999084472656f;
        t.s->r.classes[1].attack_power = 0.0f;                       /* weapon 1000-1000: exactly 1000 */
        DuelClassDef& m = t.s->r.classes[0];
        m.armor = 0.0f; m.power_type = POWER_RAGE; m.max_power = 100.0f;
        t.u(0).power = 0.0f; t.u(0).max_power = 100.0f;
        t.u(1).power = 0.0f;
        t.u(1).swing_ms = 0;
        t.events();
        t.tick(1);
        int dmg = t.last_damage(1);
        CHECK(dmg == 1000, "vanilla white hit %d (want 1000)", dmg);
        CHECK(NEAR(t.u(1).power, 32.5f, 1e-4), "attacker rage %.3f (want 32.5)", t.u(1).power);
        CHECK(NEAR(t.u(0).power, 10.8f, 1e-4), "victim rage %.3f (want 10.8)", t.u(0).power);
    }
    {   /* partial resists: Unit::CalculateEffectiveMagicResistancePercent (Unit.cpp:3988-4039) = res / 300 * 100 * 0.75
         * at level 60; 10 shadow resistance (the Undead racial) = 2.5 % -> index 250 of the inflated table
         * (InitSpellPartialResistDistribution, Unit.cpp:80-218): halfway between rows 2 {9400,400,200,0,0} and
         * 3 {9000,800,200,0,0}, each column base + round(diff * 0.5): {9200,600,200,0,0}. 0 resistance: index 0, never
         * resisted. */
        uint32_t row[5];
        test_partial_resist_row_impl(0, row);
        CHECK(row[0] == 10000 && row[1] == 0 && row[2] == 0 && row[3] == 0 && row[4] == 0, "row 0");
        test_partial_resist_row_impl(250, row);
        CHECK(row[0] == 9200 && row[1] == 600 && row[2] == 200 && row[3] == 0 && row[4] == 0,
              "row 250 = {%u,%u,%u,%u,%u} (want 9200,600,200,0,0)", row[0], row[1], row[2], row[3], row[4]);
        test_partial_resist_row_impl(10000, row);
        CHECK(row[4] == 10000, "row 10000 is a full resist");
        T t(20.0f);
        t.s->r.g.rule_flags = RF_SPELL_RESIST; t.s->r.g.resist_skill = 300.0f; t.s->r.g.resist_cap_pct = 75.0f;
        DuelClassDef& w = t.s->r.classes[1];
        w.resist[SCHOOL_SHADOW] = 0.0f;
        int full0 = 0;
        for (int i = 0; i < 4000; ++i) full0 += test_partial_resist_impl(t.c, 1, SCHOOL_SHADOW, 1000.0f) == 1000.0f;
        CHECK(full0 == 4000, "0 resistance: every hit lands in full (%d / 4000)", full0);
        w.resist[SCHOOL_SHADOW] = 10.0f;
        CHECK(NEAR(test_eff_resist_pct_impl(t.c, 1, SCHOOL_SHADOW), 2.5f, 1e-5), "10 res = 2.5 %%");
        /* the core's portions are 0, 20, 40 % of the damage (portion / NUM_SPELL_PARTIAL_RESISTS, Unit.cpp:4041-4077) */
        int n[3] = {0, 0, 0}, other = 0;
        const int N = 40000;
        for (int i = 0; i < N; ++i) {
            float d = test_partial_resist_impl(t.c, 1, SCHOOL_SHADOW, 1000.0f);
            if (d == 1000.0f) n[0]++; else if (d == 800.0f) n[1]++; else if (d == 600.0f) n[2]++; else other++;
        }
        /* 3 sigma of a binomial over 40000: p 0.92 -> 163, 0.06 -> 143, 0.02 -> 84 */
        CHECK(other == 0 && abs(n[0] - 36800) < 163 && abs(n[1] - 2400) < 143 && abs(n[2] - 800) < 84,
              "10 res: %d full, %d -20 %%, %d -40 %%, %d other (want 36800 / 2400 / 800 / 0)", n[0], n[1], n[2], other);
        t.s->r.g.rule_flags = 0;
        CHECK(test_partial_resist_impl(t.c, 1, SCHOOL_SHADOW, 1000.0f) == 1000.0f, "no RF_SPELL_RESIST: no partials");
    }
    {   /* pushback: Spell::Delayed (Spells/Spell.cpp:6873-6904) + GetNextDelayAtDamageMsTime (Spell.h:828): 1000, 800,
         * 600, 400, 200, 200 ms, no limit on the count, never past the full cast time */
        T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
        DuelGlobals& g = t.s->r.g;
        g.rule_flags = RF_PUSHBACK_SEQ; g.pushback_ms = 1000; g.pushback_step_ms = 200; g.pushback_min_ms = 200; g.max_pushbacks = 0;
        t.s->r.spells[S_BOLT].cast_ms = 10000;
        t.u(1).swing_ms = 100000;
        CHECK(t.cast(0, S_BOLT) == FAIL_NONE, "10 s cast");
        t.tick(100);                                                  /* 5000 ms left */
        const int want[6] = {1000, 800, 600, 400, 200, 200};
        for (int k = 0; k < 6; ++k) {
            int before = t.u(0).cast_remaining_ms;
            t.u(1).swing_ms = 0;
            t.tick(1);
            t.u(1).swing_ms = 100000;
            CHECK(t.u(0).pushbacks == k + 1 && t.u(0).cast_remaining_ms == before - 50 + want[k],
                  "pushback #%d: %d -> %d (want +%d)", k + 1, before, t.u(0).cast_remaining_ms, want[k]);
        }
        t.u(0).cast_remaining_ms = 9900;               /* 9850 + 200 would pass the full cast: capped at 10000 */
        t.u(1).swing_ms = 0;
        t.tick(1);
        /* the swing lands before this tick's 50 ms of casting: capped at 10000, then 9950 */
        CHECK(t.u(0).cast_remaining_ms == 9950, "pushback stops at the full cast time (%d)", t.u(0).cast_remaining_ms);
    }
    {   /* fear break: Unit::HandleRemoveByDamageChanceProc (Spells/UnitAuraProcHandler.cpp:1727-1740): a chance of
         * damage / (25 * 60 - 150 = 1350) per hit. 675 damage = 50 %, 1350 = 100 %. */
        T t(20.0f);
        t.s->r.auras[A_FEAR].break_chance_div = 1350.0f;
        t.s->r.auras[A_FEAR].flags &= ~AF_BREAK_ON_DAMAGE;
        int broke = 0;
        const int N = 4000;
        for (int i = 0; i < N; ++i) {
            aura_apply(t.c, 0, 1, A_FEAR, -1, 0.0f, false);
            t.u(1).hp = t.u(1).max_hp;
            t.u(1).dr_level[DR_FEAR] = 0;
            test_deal_school_impl(t.c, 0, 1, 675.0f, SCHOOL_FROST);
            if (aura_find(t.u(1), A_FEAR, 0) < 0) broke++;
            else aura_remove_at(t.c, 1, aura_find(t.u(1), A_FEAR, 0), false);
        }
        CHECK(abs(broke - 2000) < 95, "675 damage breaks the fear %d / 4000 times (want 2000 +- 3 sigma)", broke);
        aura_apply(t.c, 0, 1, A_FEAR, -1, 0.0f, false);
        test_deal_school_impl(t.c, 0, 1, 1350.0f, SCHOOL_FROST);
        CHECK(aura_find(t.u(1), A_FEAR, 0) < 0, "1350 damage always breaks it");
    }
    {   /* Inner Fire 10952: SPELL_AURA_MOD_RESISTANCE (armor) 1395 x 1.3 = 1813, ProcCharges 20, ProcFlags 680 (melee and
         * ranged hits taken): one charge per landed white hit, gone after the 20th (SpellAuraHolder charges) */
        T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
        t.s->r.g.rule_flags = RF_ARMOR_FLOAT;
        DuelAuraDef& inf = t.s->r.auras[A_CASTBUFF];
        inf.flags = AF_CHARGE_ON_MELEE_TAKEN; inf.charges = 20; inf.duration_ms = 600000;
        inf.n_effects = 1; inf.effects[0].type = AE_MOD_ARMOR_FLAT; inf.effects[0].value = 1813.0f;
        aura_apply(t.c, 0, 0, A_CASTBUFF, -1, 0.0f, false);
        int ai = aura_find(t.u(0), A_CASTBUFF, 0);
        CHECK(ai >= 0 && t.u(0).auras[ai].charges == 20 && t.u(0).armor_flat == 1813.0f, "Inner Fire: 20 charges, +1813 armor");
        t.u(0).hp = t.u(0).max_hp = 1e9f;
        for (int k = 1; k <= 20; ++k) {
            t.u(1).swing_ms = 0;
            t.tick(1);
            ai = aura_find(t.u(0), A_CASTBUFF, 0);
            if (k < 20) CHECK(ai >= 0 && t.u(0).auras[ai].charges == 20 - k, "after hit %d: %d charges", k, ai >= 0 ? t.u(0).auras[ai].charges : -1);
        }
        CHECK(aura_find(t.u(0), A_CASTBUFF, 0) < 0 && t.u(0).armor_flat == 0.0f, "the 20th hit takes the last charge");
    }
    {   /* Execute 20662 (WarriorExecute::OnCast, Spells/Scripts/Scripting/ClassScripts/Warrior.cpp:36-41, after TakePower
         * in Spell::cast, Spell.cpp:3282-3291): 600 + rage x 10 x 1.5 of the rage left after the cost; a hit sets rage
         * to 0 (WarriorExecuteDamage::OnHit, Warrior.cpp:44-50). 100 rage - 30 cost = 70: 600 + 700 x 1.5 = 1650. */
        T t(3.0f, DBG_FORCE_HIT | DBG_FORCE_NOCRIT);
        t.s->r.g.rule_flags = RF_RAGE_VANILLA; t.s->r.g.rage_conversion = 230.59999084472656f;
        t.s->r.classes[0].armor = 0.0f;
        DuelSpellDef& ex = t.s->r.spells[S_STRIKE];
        ex.flags2 |= SF2_EXECUTE_RAGE;
        ex.effects[0] = eff(EFF_SCHOOL_DAMAGE, TGT_ENEMY, 600, 600, 0.0f, 0.0f, -1);
        ex.effects[0].per_cp = 1.5f; ex.effects[0].misc = 1000;
        t.u(1).swing_ms = 100000;
        t.u(1).power = 100.0f;
        t.events();
        CHECK(t.cast(1, S_STRIKE) == FAIL_NONE, "execute");
        int got = t.last_damage(1);
        CHECK(got == 1650 && t.u(1).power == 0.0f, "execute at 100 rage: %d (want 1650), rage %.1f (want 0)", got, t.u(1).power);
        t.u(1).gcd_ms = 0; t.u(1).cd_ms[S_STRIKE] = 0;
        t.u(1).power = 45.0f;                                           /* 15 left: 600 + 150 x 1.5 = 825 */
        CHECK(t.cast(1, S_STRIKE) == FAIL_NONE, "execute 2");
        got = t.last_damage(1);
        CHECK(got == 825 && t.u(1).power == 0.0f, "execute at 45 rage: %d (want 825)", got);
    }
    {   /* GCD latency rule: Player::AddGCD (Entities/Player.cpp:21079-21088): 1500 - min(60 ms latency, 300) -
         * min(50 ms map diff, 200) = 1390 */
        T t(20.0f);
        t.s->r.g.session_latency_ms = 60; t.s->r.g.map_update_ms = 50;
        CHECK(t.cast(0, S_INSTANT) == FAIL_NONE && t.u(0).gcd_ms == 1390, "GCD %d (want 1390)", t.u(0).gcd_ms);
        T t2(20.0f);
        t2.s->r.g.session_latency_ms = 400; t2.s->r.g.map_update_ms = 250;
        CHECK(t2.cast(0, S_INSTANT) == FAIL_NONE && t2.u(0).gcd_ms == 1000, "GCD caps (%d, want 1500-300-200)", t2.u(0).gcd_ms);
    }
    {   /* the input delay and the bot cadence: a decision made at tick 0 with input_delay 30 on a 50 ms world loop is
         * handled at the next world tick (50 ms); a bot with bot_period 100 decides on every second 50 ms decision */
        T t(20.0f);
        t.s->r.g.input_delay_ms = 30; t.s->r.g.server_tick_ms = 50;
        int32_t a[6] = {1 + 4, MV_NONE, FC_TARGET, 0, MV_NONE, FC_KEEP};   /* slot 4 = S_INSTANT */
        env_decide(t.s, t.e, a);
        CHECK(t.u(0).gcd_ms == 0 && t.e->pend_total == 2, "the decision waits (%d in flight)", t.e->pend_total);
        t.tick(1);                                     /* tick 0 (0-50 ms): not yet */
        CHECK(t.u(0).gcd_ms == 0 && t.e->pend_total == 2, "still in flight during tick 0");
        t.tick(1);                                     /* tick 1 starts at 50 ms: handled first, then 50 ms of GCD */
        CHECK(t.u(0).gcd_ms == 1500 - 50 && t.e->pend_total == 0, "handled at the 50 ms world tick (gcd %d)", t.u(0).gcd_ms);
        T b(20.0f);
        b.s->r.g.bot_period_ms = 100;
        b.e->bot[0] = BOT_RANDOM;
        int decided = 0;
        for (int k = 0; k < 10; ++k) {
            uint64_t rng0 = b.e->rng;
            env_decide(b.s, b.e, nullptr);
            decided += b.e->bot_next_ms[0] == (k / 2 + 1) * 100 && (k % 2 == 0 ? b.e->rng != rng0 : true);
            b.tick(1);
        }
        CHECK(decided == 10, "a 100 ms bot decides on every second 50 ms decision (%d / 10)", decided);
    }
}

int main() {
    test_spell_damage_resilience();
    test_spell_crit_resilience();
    test_spell_miss_rate();
    test_cast_time_haste_gcd();
    test_pushback();
    test_move_cancels_cast_refunds_gcd();
    test_dr_and_pvp_cap();
    test_break_threshold();
    test_snares_strongest_only();
    test_melee_ranges();
    test_charge();
    test_white_rage();
    test_armor_and_arp();
    test_avoidance_rules();
    test_fof_and_shatter();
    test_proc_icd();
    test_enable_window_consumed();
    test_first_lethal_hit_ends_duel();
    test_blink_frees_and_moves();
    test_spell_queue();
    test_determinism();
    test_countdown_blocks_hostile();
    test_charged_crit_buff();
    test_swing_rescale();
    test_charge_speed_cap();
    test_projectile_launch();
    test_queue_rule();
    test_dr_immune_removes_existing();
    test_rage_refund_quantized();
    test_vanilla_rules_abi17();
    test_vanilla_rules_abi18();
    test_ooc_rage_decay_ticks();
    test_rooted_move_keeps_cast();
    test_cc_taken_from_triggered();
    test_proc_recursion_guard();
    test_queue_holds_until_executable();
    test_moving_blocks_cast_time_spells();
    test_movement_before_updates();
    test_projectile_from_decision();
    test_aoe_reach_per_effect();
    test_charged_crit_any_spell();
    test_cast_procs_after_launch();
    test_cc_taken_from_dr_immune();
    test_dr_reset_needs_more_than_15s();
    test_mana_regen_rules();
    test_rolling_carry_is_integer();
    test_duel_ends_at_one_hp();
    test_flag_distance_object_sizes();
    test_queue_category_rules();
    test_stances();
    test_combo_and_finisher();
    test_stealth_visibility();
    test_interrupt_lockout();
    test_absorb();
    test_iceblock_and_shattering_throw();
    test_cooldown_reset();
    test_heroic_strike_next_swing();
    test_fear_trinket_shared_cooldown();
    test_dual_wield_and_poison();
    test_cheat_death();
    test_cloak_dispel_and_resist();
    test_orbs();
    test_absorbed_hit_breaks_take_damage_cc();
    test_cast_through_a_channel();
    test_disarm_interrupts_a_weapon_cast();
    test_owner_free_procs_stop_only_while_stunned();
    test_gcd_blocked_spell_waits_in_the_queue();
    test_fear_interrupts_stops_swings_and_flees();
    test_pet_spell_ignores_the_owner_state();
    test_arena_3v3_frames_and_spawn();
    test_arena_target_slots_and_spell_sides();
    test_arena_line_of_sight_to_a_friend();
    test_arena_victim_and_friendly_casts();
    test_arena_team_elimination_3v3();
    test_arena_first_death();
    test_arena_random_bot_follows_the_masks();
    test_arena_healing_layers();
    test_healing_framework_abi10();
    test_triggered_heals_proc_only_triggered_ok_rows();
    test_dispel_core_abi11();
    test_shadow_word_death_backlash();
    test_training_randomization_abi14();
    test_healer_heal_bonus_abi15();
    printf("%s: %d checks, %d failures\n", fails ? "FAILED" : "OK", checks, fails);
    return fails ? 1 : 0;
}
