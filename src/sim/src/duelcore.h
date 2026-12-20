/* duelcore.h — public C ABI of the RL_Duel simulator core.
 *
 * A vectorized, deterministic simulator of 1v1 duels (and, since ABI 6, arena
 * matches: 2v2, and 3v3 since ABI 9) built on WotLK 3.3.5a combat rules. A duel
 * env holds two units (agent slots 0 and 1), an arena env 2 * team_size (team 0:
 * slots [0, team_size), team 1: the rest). The rules are data: the caller
 * compiles a DuelRuleset (spells, auras, procs, class stat sheets, global
 * constants) and hands it to duel_create.
 * Per-env arrays below are sized by n_units = duel_units(sim) (2, 4 or 6) and
 * actions by duel_act_width(sim) (3 or 4).
 *
 * Arena target slots (ABI 9): every unit sees the others in its own frame of
 * DUEL_N_TARGETS slots, [enemy 0, enemy 1, enemy 2, self, ally 0, ally 1]. The
 * enemies and the allies are each ordered by class (ruleset order), and units of
 * one class by their place in the gate formation (random every match), so the
 * order never depends on env slots or teams. The observation's enemyK / allyK
 * blocks, the target action and the mask rows all use this frame.
 *
 * Conventions (mirroring RL_Surf's surfcore.h):
 *  - All buffers are caller-allocated, row-major, C-contiguous.
 *  - Same-step autoreset: when an env ends, its final observation goes to
 *    terminal_obs, the env resets, and the new episode's first observation is
 *    written to obs. Rows of envs that did not end are left untouched in
 *    terminal_obs.
 *  - Envs never interact; each has its own RNG stream, so results do not
 *    depend on the thread count.
 *  - Bump DUEL_ABI_VERSION on EVERY struct or semantic change. New struct
 *    fields go at the end; new exports are additive.
 *  - Enum values are exported by name through duel_describe_enums(), so the
 *    Python side never hard-codes a number.
 */
#ifndef DUELCORE_H
#define DUELCORE_H

#include <stdint.h>

#if defined(_WIN32)
#  ifdef DUELCORE_BUILD
#    define DUEL_API __declspec(dllexport)
#  else
#    define DUEL_API
#  endif
#else
#  define DUEL_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define DUEL_ABI_VERSION 18

/* ---- capacities (part of the ABI) -------------------------------------- */
#define DUEL_MAX_SPELLS      192
#define DUEL_MAX_AURAS       256
#define DUEL_MAX_PROCS       96
#define DUEL_MAX_CLASSES     8
#define DUEL_MAX_SLOTS       32   /* ability slots per class; ability head = 1 + slots */
#define DUEL_MAX_EFFECTS     4
#define DUEL_MAX_PASSIVES    32
#define DUEL_MAX_UNIT_AURAS  48
#define DUEL_N_DR            12
#define DUEL_N_SCHOOLS       7
#define DUEL_N_ORBS          2
#define DUEL_SPELL_WORDS     3    /* 64-bit words of a spell bit mask (192 spells) */
#define DUEL_AURA_WORDS      4    /* 64-bit words of an aura bit mask (256 auras) */
#define DUEL_N_ACT           3    /* duel action heads: ability, move, face */
#define DUEL_N_ACT_ARENA     4    /* arena: + target (a target slot of the unit's frame, 0 .. DUEL_N_TARGETS - 1) */
#define DUEL_MAX_UNITS       6    /* units per env (arena 3v3); a duel uses 2 */
#define DUEL_MAX_TEAM        3    /* units per arena team */
#define DUEL_N_TARGETS       6    /* arena target slots: enemies 0-2, self, allies 0-1 */
#define DUEL_N_ENEMY_SLOTS   3
#define DUEL_SLOT_SELF       3    /* the unit itself */
#define DUEL_SLOT_ALLY0      4
#define DUEL_N_ALLY_SLOTS    2
#define DUEL_MAX_PILLARS     4    /* arena pillars (line of sight, collision) */
#define DUEL_N_MOVE          9
#define DUEL_N_FACE          3
#define DUEL_MASK_DIM        (1 + DUEL_MAX_SLOTS)

/* ---- enums (X-macros: name, value) -------------------------------------- */
#define DUEL_ENUM_LIST(X)                                                     \
  /* schools */                                                               \
  X(SCHOOL_PHYSICAL, 0) X(SCHOOL_HOLY, 1) X(SCHOOL_FIRE, 2)                   \
  X(SCHOOL_NATURE, 3) X(SCHOOL_FROST, 4) X(SCHOOL_SHADOW, 5)                  \
  X(SCHOOL_ARCANE, 6)                                                         \
  /* power types (WoW numbering) */                                           \
  X(POWER_MANA, 0) X(POWER_RAGE, 1) X(POWER_ENERGY, 3) X(POWER_NONE, 15)      \
  /* hit-table selection */                                                   \
  X(DEF_MAGIC, 0) X(DEF_MELEE, 1) X(DEF_NONE, 2)                              \
  /* spell effect types */                                                    \
  X(EFF_NONE, 0) X(EFF_SCHOOL_DAMAGE, 1) X(EFF_WEAPON_DAMAGE, 2)              \
  X(EFF_APPLY_AURA, 3) X(EFF_CHARGE, 4) X(EFF_LEAP, 5) X(EFF_ENERGIZE, 6)     \
  X(EFF_REMOVE_MECHANIC, 7) X(EFF_SCRIPT, 8) X(EFF_INTERRUPT, 9)              \
  X(EFF_DISPEL, 10) X(EFF_REMOVE_INVULN, 11) X(EFF_RESET_COOLDOWNS, 12)       \
  X(EFF_STANCE, 13) X(EFF_ADD_COMBO, 14) X(EFF_TELEPORT_BEHIND, 15)           \
  X(EFF_REMOVE_AURA, 16) X(EFF_HEAL_PCT, 17) X(EFF_TRIGGER_SPELL, 18)         \
  X(EFF_LOSE_HEALTH, 19) X(EFF_SANCTUARY, 20)                                 \
  /* ABI 10: a direct heal (base_min..base_max + coef * spell power, the healer's healing-done and the target's      \
   * healing-taken modifiers, heal crit x1.5; TGT_FRIEND or TGT_SELF). EFF_ENERGIZE with value > 0 restores that %   \
   * of the receiver's maximum power (Arcane Torrent 6 %, Rapture 2.5 %) */                                          \
  X(EFF_HEAL, 21)                                                             \
  /* ABI 11: EFF_DISPEL (10) is AzerothCore's Spell::EffectDispel: base_min attempts, each a uniform random pick among  \
   * the target's visible Magic auras of the right polarity (a friend's harmful, a foe's beneficial ones), rolled      \
   * against Aura::CalcDispelChance; a failed roll uses the attempt. EFF_STEAL: Spellsteal (one attempt, the stolen     \
   * aura moves to the caster with its current amounts, at most 2 min). EFF_CLOAK: Cloak of Shadows (the 35729 case of \
   * Spell::EffectTriggerSpell). EFF_MASS_DISPEL: radius around the explicit target (base_min Magic auras per friend   \
   * and per foe, then the IMMUNE_SHIELD removal of 39897 with the dispel roll). EFF_BACKLASH: an aura on the caster  \
   * carrying the spell's non-crit hit damage (Shadow Word: Death 32409) */                                           \
  X(EFF_STEAL, 22) X(EFF_CLOAK, 23) X(EFF_MASS_DISPEL, 24) X(EFF_BACKLASH, 25)                                     \
  /* ABI 18: Mana Burn (CMaNGOS classic Spell::EffectPowerBurn, SpellEffects.cpp:1807-1832): burns min(the target's  \
   * power of type misc, base_min..base_max) and deals int(burned x value) damage of the spell's school with the      \
   * caster's and the target's % modifiers and no crit (CalculateSpellEffectDamage, Spell.cpp:6349-6378). A target  \
   * of another power type: FAIL_BAD_TARGET (Spell::CheckCast, Spell.cpp:5534-5541) */                             \
  X(EFF_POWER_BURN, 26)                                                                                           \
  /* effect targets (TGT_FRIEND, ABI 9: the explicit target when it is the     \
   * caster or an ally; skipped on an enemy. TGT_ENEMY effects are skipped on  \
   * a friendly target. ABI 11: TGT_ENEMY_AOE_OTHER, an area effect that skips \
   * the explicit target: Intimidating Shout's fear, spell_warr_intimidating_shout) */ \
  X(TGT_ENEMY, 0) X(TGT_SELF, 1) X(TGT_ENEMY_AOE, 2) X(TGT_FRIEND, 3)         \
  X(TGT_ENEMY_AOE_OTHER, 4)                                                   \
  /* aura effect types */                                                     \
  X(AE_NONE, 0) X(AE_MOD_SPEED_PCT, 1) X(AE_ROOT, 2) X(AE_STUN, 3)            \
  X(AE_PERIODIC_DAMAGE, 4) X(AE_MOD_DMG_TAKEN_PCT, 5)                         \
  X(AE_MOD_HEAL_TAKEN_PCT, 6) X(AE_MOD_SPELL_CRIT_PCT, 7) X(AE_FROZEN, 8)     \
  X(AE_ENABLE_SPELL, 9) X(AE_FOF, 10) X(AE_PROC, 11)                          \
  X(AE_MOD_BLEED_TAKEN_PCT, 12) X(AE_SILENCE, 13)                             \
  X(AE_PERIODIC_ENERGIZE, 14) X(AE_MOD_DMG_DONE_PCT, 15)                      \
  X(AE_MOD_MAGIC_DMG_DONE_PCT, 16) X(AE_PERIODIC_HEAL_PCT, 17)                \
  X(AE_MOD_SPELL_CRIT_TAKEN_PCT, 18) X(AE_MOD_ATTACK_SPEED_PCT, 19)           \
  X(AE_MECHANIC_IMMUNITY, 20) X(AE_STANCE, 21) X(AE_STEALTH, 22)              \
  X(AE_DETECT_STEALTH, 23) X(AE_FEAR, 24) X(AE_CONFUSE, 25) X(AE_DISARM, 26)  \
  X(AE_MOD_DODGE_PCT, 27) X(AE_MOD_MELEE_CRIT_PCT, 28) X(AE_ABSORB, 29)       \
  X(AE_MANA_SHIELD, 30) X(AE_IMMUNE_DAMAGE, 31) X(AE_IMMUNE_SPELLS, 32)       \
  X(AE_SPELL_RESIST_PCT, 33) X(AE_MOD_CAST_SPEED_PCT, 34)                     \
  X(AE_PUSHBACK_IMMUNE, 35) X(AE_PERIODIC_TRIGGER, 36)                        \
  X(AE_MOD_DMG_TAKEN_ALL_PCT, 37) X(AE_MOD_ATTACK_POWER, 38)                  \
  X(AE_CHEAT_DEATH, 39) X(AE_ALLOW_STEALTH_SPELLS, 40) X(AE_PACIFY, 41)       \
  X(AE_MOD_PARRY_PCT, 42) X(AE_SPELL_REFLECT, 43) X(AE_MOD_ENERGY_REGEN_PCT, 44) \
  X(AE_MOD_CRIT_TAKEN_PCT, 45) X(AE_MOD_HASTE_PCT, 46)                        \
  X(AE_MOD_ARMOR_PEN_PCT, 47) X(AE_MOD_ARMOR_PCT, 48) X(AE_MOD_MAX_HEALTH, 49)  \
  X(AE_MOD_RAGE_TAKEN_PCT, 50) X(AE_ONLY_NEXT_SWING, 51) X(AE_INSTANT_SPELL, 52) \
  X(AE_MOD_DMG_TAKEN_FLAT, 53) X(AE_MOD_SPELL_HIT_TAKEN_PCT, 54) X(AE_MOD_AOE_TAKEN_PCT, 55) \
  X(AE_MECHANIC_DURATION_PCT, 56) X(AE_MOD_DMG_VS_LOW_HP_PCT, 57)             \
  /* ABI 10, the healing framework: a HoT (value = base per tick, coef = spell power per tick, snapshotted when    \
   * applied; the healer's healing-done % and the taken modifiers at every tick); healing done % (product, Focused  \
   * Power +4, Unrelenting Assault -50); healing received from the aura's caster per stack (Grace); mana cost %     \
   * (Power Infusion -20, Inner Focus -100); dispel resistance % (Pain Suppression 65, read by the Phase 2b roll) */ \
  X(AE_PERIODIC_HEAL, 58) X(AE_MOD_HEAL_DONE_PCT, 59) X(AE_MOD_HEAL_FROM_CASTER_PCT, 60)                          \
  X(AE_MOD_POWER_COST_PCT, 61) X(AE_DISPEL_RESIST, 62)                        \
  /* ABI 17, the vanilla 1.12.1 rules (CMaNGOS Classic, docs/research/vanilla1121-shadow-arms-spec.md): a chance % to  \
   * resist a hostile aura of the misc mechanics at apply (SPELL_AURA_MOD_MECHANIC_RESISTANCE 117: Hardiness,        \
   * Unbreakable Will; Unit::SpellHitResult resist chance, Unit.cpp:4079-4125); this aura's periodic damage heals its \
   * caster by value % of the damage dealt (SPELL_AURA_PERIODIC_LEECH 53: Devouring Plague, SpellAuras.cpp            \
   * PeriodicTick); on the unit carrying it, value % of the misc-school damage its caster deals to it heals the caster \
   * (Vampiric Embrace 15286 -> 15290, UnitAuraProcHandler.cpp:1024-1037); flat armor (SPELL_AURA_MOD_RESISTANCE 22  \
   * on armor: Inner Fire, Sunder Armor per stack); flat physical damage done (SPELL_AURA_MOD_DAMAGE_DONE 13: Touch  \
   * of Weakness -22) */                                                                                              \
  X(AE_MECHANIC_RESIST_PCT, 63) X(AE_LEECH_PCT, 64) X(AE_HEAL_CASTER_ON_DMG, 65) X(AE_MOD_ARMOR_FLAT, 66)          \
  X(AE_MOD_DMG_DONE_FLAT, 67)                                                 \
  /* ABI 17: % damage done to the misc schools, a product (SPELL_AURA_MOD_DAMAGE_PERCENT_DONE 79: Shadowform +15 shadow, \
   * Unit::SpellDamageBonusDone DoneTotalMod, Unit.cpp:7200-7230; also DoT ticks and wand shots) */                    \
  X(AE_MOD_SCHOOL_DMG_DONE_PCT, 68)                                           \
  /* aura flags (bitmask) */                                                  \
  X(AF_DEBUFF, 1) X(AF_HIDDEN, 2) X(AF_BREAK_ON_DAMAGE, 4) X(AF_CHILL, 8)     \
  X(AF_BLEED, 16) X(AF_ROLLING, 32) X(AF_UNIQUE_TARGET, 64)                   \
  X(AF_NO_DMG_BREAK_FROM_CASTER, 128) X(AF_TICK_ON_APPLY, 256)                \
  X(AF_IGNORE_DMG_MODS, 512) X(AF_INVULN, 1024) X(AF_STACK_SCALES, 2048)      \
  X(AF_CHANNEL, 4096) X(AF_BREAK_ON_ACTION, 8192) X(AF_CONSUME_ON_ABILITY, 16384) \
  X(AF_UNIQUE_CASTER, 32768) X(AF_PURGE_ON_APPLY, 65536) X(AF_BREAK_ON_DISARM, 131072) \
  X(AF_FIRST_TICK_HALF, 262144) X(AF_KEEP_ON_DOT, 524288) X(AF_WARRIOR_DAZE, 1048576) \
  /* ABI 9: an absorb shield scaled like a heal by its caster's healing-done   \
   * modifiers (Power Word: Shield, Sacred Shield, Divine Aegis): the arena's  \
   * healing-done % (74410) applies to it; other shields stay full */         \
  X(AF_HEAL_ABSORB, 2097152)                                                  \
  /* ABI 10: a "next spell" buff (Inner Focus, Borrowed Time): its effects apply to, and it is spent by, the next   \
   * cast (CAST phase) of a spell in the spell list of its PROC effect (a proc def used as the list; its own events \
   * never fire) */                                                                                                  \
  X(AF_NEXT_SPELL, 4194304)                                                   \
  /* ABI 11: ATTR4_CANNOT_BE_STOLEN (Inner Focus, Borrowed Time); removed when its owner lands a killing blow (Shadow \
   * Word: Death's backlash, proc flag KILL with 1 charge); a charged MECHANIC_IMMUNITY that spends a charge on every  \
   * hostile aura it blocks (Fear Ward) */                                                                             \
  X(AF_NO_STEAL, 8388608) X(AF_REMOVE_ON_KILL, 16777216) X(AF_WARD, 33554432)  \
  /* ABI 17: loses one charge per melee or ranged hit taken, gone at 0 (Inner Fire 10952: ProcFlags 680, 20 charges) */ \
  X(AF_CHARGE_ON_MELEE_TAKEN, 67108864)                                       \
  /* ABI 17: loses one charge per melee swing or melee ability it makes, hit or not (Enrage 14204: ProcFlags 20,  \
   * 12 charges, spell_proc_event 12880 procEx TRIGGER_ON_NO_DAMAGE; SpellAuras.cpp:766-786) */                   \
  X(AF_CHARGE_ON_MELEE_DONE, 134217728)                                       \
  /* mechanics (bitmask) */                                                   \
  X(MECH_NONE, 0) X(MECH_SNARE, 1) X(MECH_ROOT, 2) X(MECH_STUN, 4)            \
  X(MECH_BLEED, 8) X(MECH_FREEZE, 16) X(MECH_POLYMORPH, 32)                   \
  X(MECH_SILENCE, 64) X(MECH_DISARM, 128) X(MECH_FEAR, 256)                   \
  X(MECH_DISORIENT, 512) X(MECH_SAPPED, 1024) X(MECH_KNOCKOUT, 2048)          \
  X(MECH_HORROR, 4096) X(MECH_INVULN, 8192) X(MECH_DAZE, 16384)               \
  X(MECH_SLEEP, 32768) X(MECH_CHARM, 65536) X(MECH_SHIELD, 131072)            \
  /* ABI 17: MECHANIC_INTERRUPT (26), the effect mechanic of an INTERRUPT effect (Pummel 6554); resisted by Focused \
   * Casting 27828 (Unit::CalculateSpellResistChance, Entities/Unit.cpp:4108-4121: effect mechanics) */          \
  X(MECH_INTERRUPT, 262144)                                                  \
  /* diminishing-returns groups (index; -1 = none) */                         \
  X(DR_CTRL_STUN, 0) X(DR_CTRL_ROOT, 1) X(DR_RAND_ROOT, 2) X(DR_CHARGE, 3)    \
  X(DR_RAND_STUN, 4) X(DR_INCAP, 5) X(DR_FEAR, 6) X(DR_SILENCE, 7)            \
  X(DR_DISARM, 8) X(DR_HORROR, 9) X(DR_DISORIENT, 10) X(DR_OPENER_STUN, 11)   \
  /* spell flags (bitmask) */                                                 \
  X(SF_REQ_FACING, 1) X(SF_REQ_BEHIND, 2) X(SF_MELEE_RANGE, 4)                \
  X(SF_USABLE_STUNNED, 8) X(SF_REQ_OUT_OF_COMBAT, 16) X(SF_NO_AVOID, 32)      \
  X(SF_TRIPLE_VS_FROZEN, 64) X(SF_FOF_CONSUMER, 128)                          \
  X(SF_NOT_WHILE_ROOTED, 256) X(SF_AP_SCALING, 512) X(SF_REQ_TARGET_FROZEN, 1024) \
  X(SF_NO_TARGET, 2048) X(SF_HASTE_GCD, 4096) X(SF_REQ_ENABLED, 8192)         \
  X(SF_HOSTILE, 16384) X(SF_TORMENT, 32768) X(SF_REQ_STEALTH, 65536)          \
  X(SF_FINISHER, 131072) X(SF_REQ_WEAPON, 262144) X(SF_REQ_DAGGER, 524288)    \
  X(SF_NEXT_SWING, 1048576) X(SF_CHANNEL, 2097152) X(SF_REQ_TARGET_OOC, 4194304) \
  X(SF_USABLE_LOC, 8388608) X(SF_REQ_TARGET_FACING, 16777216)                 \
  X(SF_EXECUTE, 33554432) X(SF_NO_STEALTH_BREAK, 67108864)                    \
  X(SF_IGNORE_IMMUNE, 134217728) X(SF_OFFHAND, 268435456)                     \
  X(SF_USABLE_FEARED, 536870912) X(SF_NOT_IN_STEALTH, 1073741824)             \
  /* spell flags, second word (DuelSpellDef.flags2) */                        \
  X(SF2_PREV_SILENCE, 1) X(SF2_PREV_PACIFY, 2) X(SF2_CANCEL_AURA, 4)          \
  X(SF2_EXECUTE_RAGE, 8) X(SF2_REQ_ENRAGED, 16) X(SF2_CONSUME_ENRAGE, 32)     \
  X(SF2_ESCAPE, 64) X(SF2_CONE, 128) X(SF2_FREEZE_SWING, 256) X(SF2_RESET_SWING, 512) \
  X(SF2_CD_ON_AURA_END, 1024) X(SF2_NO_REVEAL, 2048) X(SF2_GCD_BLOCKED, 4096)  \
  X(SF2_NO_COMBAT, 8192) X(SF2_STOP_ATTACK, 16384) X(SF2_NO_WEAPON_PROCS, 32768)   X(SF2_PET_AI, 65536) X(SF2_DAZE_BONUS, 131072) X(SF2_RANGED, 262144)        \
  X(SF2_NO_PUSHBACK, 524288)                                                  \
  /* which explicit targets a targeted spell takes (ABI 9; neither = enemies   \
   * only): FRIENDLY = the caster or an ally, ANY_TARGET = friend or foe.      \
   * SF_NO_TARGET spells take any target slot. */                             \
  X(SF2_FRIENDLY, 1048576) X(SF2_ANY_TARGET, 2097152)                         \
  /* ABI 10: ATTR3_NOT_A_PROC (a triggered spell that may still proc heal procs: the Penance bolts); a channel     \
   * whose duration and channel-aura period shrink with cast speed (ATTR5_SPELL_HASTE_AFFECTS_PERIODIC: Penance) */  \
  X(SF2_NOT_A_PROC, 4194304) X(SF2_HASTED_CHANNEL, 8388608)                   \
  /* ABI 11: a pet's melee attack (the Shadowfiend): the pet stands at its target, so no range or line of sight from \
   * the owner is checked */                                                                                          \
  X(SF2_PET_MELEE, 16777216)                                                  \
  /* ABI 17: a binary spell (pre-WotLK SpellMgr.h:696 IsBinarySpell: any non-damage effect): school resistance gives \
   * full resists only, and its DoT ticks take 10 % of the partial mitigation; an auto-repeat ranged spell (wand Shoot \
   * 5019): it fires every cooldown_ms on its own timer until the unit moves, casts or loses the target */           \
  X(SF2_BINARY, 33554432) X(SF2_AUTO_REPEAT, 67108864)                        \
  /* proc events (bitmask) */                                                 \
  X(PE_DEAL_HIT, 1) X(PE_DEAL_CRIT, 2) X(PE_WHITE, 4) X(PE_YELLOW, 8)         \
  X(PE_SPELL, 16) X(PE_PERIODIC_TICK, 32) X(PE_APPLY_AURA, 64)                \
  X(PE_DODGED, 128) X(PE_TAKE_DAMAGE, 256) X(PE_CAST, 512) X(PE_CC_TAKEN, 1024) \
  X(PE_MAINHAND, 2048) X(PE_OFFHAND, 4096) X(PE_INTERRUPT, 8192)              \
  X(PE_ABSORB_BREAK, 16384) X(PE_FINISHER, 32768) X(PE_PARRIED, 65536)          X(PE_PARTY_CRIT, 131072)                                                    \
  /* ABI 10: on the healer: a heal landed / a critical heal (amount = the heal, overheal included; target = the    \
   * healed unit); a helpful spell landed on a friend or itself (Borrowed Time, Renewed Hope on Power Word: Shield); \
   * on the shield's caster: its absorb shield was used up (Rapture; Phase 2b adds dispel and steal); on the victim: \
   * a critical hit taken that was not fully absorbed (Focused Will). PE_TRIGGERED marks events of a triggered spell \
   * without SF2_NOT_A_PROC: only procs with PC_TRIGGERED_OK see them (SpellAuras.cpp Aura::GetProcEffectMask) */    \
  X(PE_HEAL, 262144) X(PE_HEAL_CRIT, 524288) X(PE_HELPFUL, 1048576) X(PE_SHIELD_BROKEN, 2097152)               \
  X(PE_TAKEN_CRIT, 4194304) X(PE_TRIGGERED, 8388608)                          \
  /* proc conditions (bitmask) */                                             \
  X(PC_TARGET_CASTING, 1) X(PC_NOT_FROM_PROC, 2) X(PC_PER_COMBO, 4)           \
  X(PC_ATTACKER_FRONT, 8) X(PC_OWNER_FREE, 16)                                \
  /* ABI 10: TRIGGERED_CAN_PROC (spell_proc AttributesMask); the internal cooldown keeps a 500 ms window after the  \
   * first proc in which further procs still pay out (Rapture, SpellAuras.cpp:1740-1790) */                          \
  X(PC_TRIGGERED_OK, 32) X(PC_ICD_WINDOW, 64)                                 \
  /* proc actions */                                                          \
  X(PA_NONE, 0) X(PA_APPLY_AURA_SELF, 1) X(PA_APPLY_AURA_TARGET, 2)           \
  X(PA_SCRIPT, 3) X(PA_ENERGIZE, 4) X(PA_ADD_COMBO, 5) X(PA_TRIGGER_SPELL, 6) \
  /* ABI 10: the aura on the event's target even if it is the owner (Grace, Inspiration on a self-heal); an absorb   \
   * of value % of the triggering heal added to the target's existing one and capped by the aura's absorb value     \
   * (Divine Aegis); the aura on every living member of the owner's team (Renewed Hope) */                          \
  X(PA_APPLY_AURA_HEALED, 7) X(PA_ABSORB_FROM_HEAL, 8) X(PA_APPLY_AURA_TEAM, 9) \
  /* ABI 11: value % of the owner's maximum power (Mana Leech 34650: 5 % per Shadowfiend hit) */                     \
  X(PA_ENERGIZE_PCT, 10)                                                      \
  /* ABI 17: engine rule switches (DuelGlobals.rule_flags; 0 = the 3.3.5a engine). MELEE_SKILL: weapon skill vs     \
   * defense, 0.04 %/point on miss, dodge, parry (Unit.cpp:3834-3896, 3268-3336); RAGE_VANILLA: attacker rage         \
   * dmg/c*7.5 from white hits only, none from avoided swings (Player::RewardRage, Player.cpp:2458-2479); SPELL_RESIST: \
   * school resistance, binary and partial resists, the 1 % spell miss floor (Unit.cpp:3925-4125); PUSHBACK_SEQ:       \
   * 1000, 800, 600, 400, 200, 200 ... ms per hit, no cap, channels lose the same, a resist chance (Spell.h:828,       \
   * Spell.cpp:6873-6953); ARMOR_FLOAT: armor mitigation as a float, no round-up, min 1 (Unit.cpp:2370-2394);         \
   * REGEN_TICKS: mana in whole 2 s ticks (Player::Regenerate, Player.cpp:2500-2520) */                               \
  X(RF_MELEE_SKILL, 1) X(RF_RAGE_VANILLA, 2) X(RF_SPELL_RESIST, 4) X(RF_PUSHBACK_SEQ, 8) X(RF_ARMOR_FLOAT, 16)    \
  X(RF_REGEN_TICKS, 32)                                                       \
  /* scripts */                                                               \
  X(SCR_NONE, 0) X(SCR_DEEP_WOUNDS, 1) X(SCR_REND, 2)                         \
  /* ABI 10: Rapture: value % of the owner's maximum mana; the shielded unit gets 2 % mana, 8 rage or 16 energy */  \
  X(SCR_RAPTURE, 3)                                                           \
  /* unit state flags (bitmask, derived from auras) */                        \
  X(US_STUNNED, 1) X(US_ROOTED, 2) X(US_FROZEN, 4) X(US_SILENCED, 8)          \
  X(US_CHARGING, 16) X(US_CASTING, 32) X(US_DEAD, 64) X(US_IN_COMBAT, 128)    \
  X(US_MOVING, 256) X(US_SNARED, 512) X(US_STEALTHED, 1024) X(US_FEARED, 2048) \
  X(US_CONFUSED, 4096) X(US_DISARMED, 8192) X(US_INVULN, 16384)               \
  X(US_PACIFIED, 32768) X(US_CHANNELING, 65536)                               \
  /* move inputs */                                                           \
  X(MV_NONE, 0) X(MV_FWD, 1) X(MV_BACK, 2) X(MV_LEFT, 3) X(MV_RIGHT, 4)       \
  X(MV_FWD_LEFT, 5) X(MV_FWD_RIGHT, 6) X(MV_BACK_LEFT, 7) X(MV_BACK_RIGHT, 8) \
  /* face inputs */                                                           \
  X(FC_KEEP, 0) X(FC_TARGET, 1) X(FC_AWAY, 2)                                 \
  /* combat-log event types */                                                \
  X(EV_CAST_START, 1) X(EV_CAST_SUCCESS, 2) X(EV_CAST_FAIL, 3)                \
  X(EV_CAST_INTERRUPT, 4) X(EV_DAMAGE, 5) X(EV_AURA_APPLY, 6)                 \
  X(EV_AURA_REFRESH, 7) X(EV_AURA_REMOVE, 8) X(EV_PROC, 9) X(EV_DEATH, 10)    \
  X(EV_ENERGIZE, 11) X(EV_IMMUNE, 12) X(EV_PUSHBACK, 13) X(EV_CHARGE_END, 14) \
  X(EV_LEAP, 15) X(EV_TIMEOUT, 16) X(EV_FLED, 17) X(EV_QUEUE, 18) X(EV_HEAL, 19) \
  X(EV_ABSORB, 20) X(EV_INTERRUPT, 21) X(EV_STEALTH, 22) X(EV_ORB, 23)        \
  X(EV_COMBO, 24) X(EV_DISPEL, 25) X(EV_RESET_CD, 26) X(EV_REFLECT, 27)       \
  /* ABI 11: a dispel or steal attempt that failed its roll (aura = the aura that resisted); a stolen aura (src = the \
   * thief, dst = the victim, amount = its remaining duration) */                                                      \
  X(EV_DISPEL_FAIL, 28) X(EV_STEAL, 29)                                       \
  /* outcomes */                                                              \
  X(OUT_HIT, 0) X(OUT_CRIT, 1) X(OUT_MISS, 2) X(OUT_DODGE, 3) X(OUT_PARRY, 4) \
  X(OUT_BLOCK, 5) X(OUT_IMMUNE, 6) X(OUT_RESIST, 7) X(OUT_ABSORB, 8)          \
  X(OUT_REFLECT, 9)                                                           \
  /* cast-fail reasons */                                                     \
  X(FAIL_NONE, 0) X(FAIL_COOLDOWN, 1) X(FAIL_GCD, 2) X(FAIL_POWER, 3)         \
  X(FAIL_RANGE, 4) X(FAIL_FACING, 5) X(FAIL_STUNNED, 6) X(FAIL_CASTING, 7)    \
  X(FAIL_MOVING, 8) X(FAIL_STATE, 9) X(FAIL_IN_COMBAT, 10) X(FAIL_ROOTED, 11) \
  X(FAIL_NOT_ENABLED, 12) X(FAIL_SILENCED, 13) X(FAIL_DEAD, 14)               \
  X(FAIL_TARGET_STATE, 15) X(FAIL_INTERRUPTED_MOVE, 16) X(FAIL_COUNTDOWN, 17) \
  X(FAIL_STANCE, 18) X(FAIL_NO_COMBO, 19) X(FAIL_LOCKED, 20)                  \
  X(FAIL_NOT_STEALTHED, 21) X(FAIL_NOT_VISIBLE, 22) X(FAIL_DISARMED, 23)      \
  X(FAIL_WEAPON, 24) X(FAIL_TARGET_HP, 25) X(FAIL_LOC, 26) X(FAIL_INTERRUPTED, 27) \
  X(FAIL_IMMUNE, 28) X(FAIL_PACIFIED, 29) X(FAIL_LOS, 30)                    \
  X(FAIL_BAD_TARGET, 31)  /* a hostile spell at a friend, a friendly one at a foe */ \
  /* ABI 10: a stronger shield of the same kind is already on the target (SPELL_FAILED_AURA_BOUNCED) */             \
  X(FAIL_AURA_BOUNCED, 32)                                                    \
  /* bots (ABI 11: BOT_PRIEST is the scripted Discipline priest) */                                                 \
  X(BOT_NONE, 0) X(BOT_IDLE, 1) X(BOT_RANDOM, 2) X(BOT_WARRIOR, 3)            \
  X(BOT_MAGE, 4) X(BOT_ROGUE, 5) X(BOT_PRIEST, 6)                             \
  /* classes (WoW numbering) */                                               \
  X(CLASS_WARRIOR, 1) X(CLASS_ROGUE, 4) X(CLASS_PRIEST, 5) X(CLASS_MAGE, 8)   \
  /* weapon types */                                                          \
  X(WEAPON_NONE, 0) X(WEAPON_DAGGER, 1) X(WEAPON_SWORD, 2) X(WEAPON_AXE, 3)   \
  X(WEAPON_MACE, 4) X(WEAPON_FIST, 5) X(WEAPON_POLEARM, 6) X(WEAPON_STAFF, 7) \
  /* dispel types (Spell.dbc Dispel) */                                       \
  X(DISPEL_NONE, 0) X(DISPEL_MAGIC, 1) X(DISPEL_CURSE, 2) X(DISPEL_DISEASE, 3) \
  X(DISPEL_POISON, 4) X(DISPEL_ENRAGE, 9)                                     \
  /* ABI 11: Spell.dbc DmgClass of an aura's spell (Cloak of Shadows reads it) */                                     \
  X(DC_NONE, 0) X(DC_MAGIC, 1) X(DC_MELEE, 2) X(DC_RANGED, 3)                 \
  /* arena shapes */                                                          \
  X(ARENA_CIRCLE, 0) X(ARENA_SQUARE, 1)                                       \
  X(MODE_DUEL, 0) X(MODE_ARENA, 1)                                            \
  /* debug flags (tests only) */                                              \
  X(DBG_FORCE_HIT, 1) X(DBG_FORCE_CRIT, 2) X(DBG_FORCE_NOCRIT, 4)             \
  X(DBG_FORCE_PROC, 8) X(DBG_FORCE_NOPROC, 16) X(DBG_ROLL_MIN, 32)            \
  X(DBG_ROLL_MAX, 64) X(DBG_ROLL_AVG, 128)                                    \
  /* ABI 11: every dispel / steal / mechanic-dispel roll passes or fails (the pick stays random) */                   \
  X(DBG_DISPEL_PASS, 256) X(DBG_DISPEL_FAIL, 512)

/* ---- rules tables -------------------------------------------------------- */
typedef struct {
    int32_t type;        /* EFF_* */
    int32_t target;      /* TGT_* */
    int32_t base_min;    /* points: damage, power, lockout ms, combo points ... (inclusive range) */
    int32_t base_max;
    float   coef;        /* spell-power (or AP with SF_AP_SCALING) coefficient */
    float   value;       /* weapon-damage multiplier (EFF_WEAPON_DAMAGE), leap distance (EFF_LEAP), % heal */
    float   radius;      /* TGT_ENEMY_AOE radius around the caster, yards */
    int32_t aura;        /* aura def for EFF_APPLY_AURA / EFF_CHARGE arrival / EFF_STANCE, -1 none */
    int32_t misc;        /* mechanic mask, power type, stance, dispel type, cooldown groups, spell def */
    float   per_cp;      /* finishers: extra base points per combo point */
    float   cp_coef;     /* finishers: extra AP coefficient per combo point */
    int32_t dur_base_ms; /* applied aura duration override (0 = the aura's own) */
    int32_t dur_per_cp_ms; /* + per combo point (Kidney Shot, Rupture, Slice and Dice) */
    int32_t side;        /* ABI 10 (was padding): 0 always; 1 only when the explicit target is the caster or an ally;
                            2 only when it is an enemy (Penance: the heal or the damage channel) */
} DuelEffectDef;

typedef struct {
    int32_t wow_id;      /* reference spell id (3.3.5a) */
    int32_t school;      /* SCHOOL_* */
    int32_t defense;     /* DEF_* */
    int32_t cast_ms;     /* base cast (or channel) time after static talents (0 = instant) */
    int32_t cooldown_ms;
    int32_t gcd_ms;      /* 0 = off the global cooldown */
    int32_t power_type;  /* POWER_* */
    int32_t cost;        /* absolute power cost */
    float   range_min;   /* yards */
    float   range_max;   /* yards (ignored with SF_MELEE_RANGE) */
    uint32_t flags;      /* SF_* */
    float   crit_bonus;  /* extra crit chance in percentage points (static talents) */
    float   crit_mult;   /* crit damage multiplier before resilience; 0 = class default */
    float   dmg_mult;    /* static damage multiplier (talents, glyphs) */
    int32_t req_aura;    /* aura def that must be on the caster (e.g. Overpower window), -1 none */
    int32_t n_effects;
    DuelEffectDef effects[DUEL_MAX_EFFECTS];
    float   speed;       /* projectile speed yd/s (0 = lands instantly) */
    int32_t category;    /* SpellCategory.dbc id: the spell queue holds one request per category */
    int32_t stance_mask; /* bit s: usable in stance s (0 = any stance) */
    uint32_t cd_groups;  /* cooldown-reset groups this spell belongs to (Cold Snap, Preparation) */
    int32_t cd_category; /* shared cooldown category (0 = none): casting starts cd_category_ms on all */
    int32_t cd_category_ms;
    uint32_t flags2;     /* SF2_*: PreventionType (silence / pacify), cancel-aura, Execute rage, enrage */
    int32_t excl_aura;   /* aura def that must NOT be on the caster (Hypothermia), -1 none */
    uint32_t school_mask;/* every school of the spell (Frostfire Bolt: fire | frost) for lockouts; 0 = 1 << school */
    /* ---- ABI 10 ---- */
    int32_t excl_target_aura; /* aura def that must NOT be on the target, from any caster (ExcludeTargetAuraSpell:
                                 Weakened Soul for Power Word: Shield), -1 none */
    float   range_enemy;      /* the range against an enemy when it differs from range_max (Penance: 30 yd at a foe,
                                 40 at a friend); 0 = range_max */
    float   pushback_red_pct; /* each pushback of this spell's cast or channel is this much shorter
                                 (SPELLMOD_NOT_LOSE_CASTING_TIME, Healing Focus 70) */
    int32_t tgt_aura;         /* aura def on the target that adds tgt_aura_crit / tgt_aura_dmg_pct to this spell, -1 none */
    int32_t tgt_aura_own;     /* 1: only the caster's own instance counts (Glyph of Smite: its own Holy Fire) */
    float   tgt_aura_crit;    /* + crit chance % (Renewed Hope: Penance heals on a Weakened Soul target +2) */
    float   tgt_aura_dmg_pct; /* + % damage or healing done (Glyph of Smite +20) */
    /* ---- ABI 11 ---- */
    int32_t max_targets;      /* MaxAffectedTargets of its area effects (Psychic Scream 5, Mass Dispel 10 a side); extra
                                 targets are dropped at random (Trinity::Containers::RandomResize); 0 = no cap */
    /* ---- ABI 17 ---- */
    int32_t stance_not_mask;  /* stances (bits of DuelUnit stance) it cannot be cast in: Spell.dbc StancesNot / ATTR_NOT_SHAPESHIFT
                                 (Shadowform blocks Renew, Flash Heal ...: SpellMgr.cpp:389-432 GetErrorAtShapeshiftedCast) */
    /* ---- ABI 18 ---- */
    float   hit_bonus;        /* % less chance to miss for this spell (SPELLMOD_RESIST_MISS_CHANCE, Unit::GetHitChance,
                                 Unit.cpp:3716-3738: a talent's class mask, e.g. Shadow Focus); the vanilla roll only */
} DuelSpellDef;

typedef struct {
    int32_t type;        /* AE_* */
    float   value;       /* % for mods, damage per tick for periodic (if fixed), absorb base */
    int32_t misc;        /* school mask, spell def idx, proc def idx, power type, stance */
    float   coef;        /* spell-power / AP coefficient (periodic: whole duration; absorb) */
} DuelAuraEffectDef;

typedef struct {
    int32_t wow_id;
    int32_t duration_ms;  /* 0 = permanent (passives) */
    int32_t period_ms;    /* periodic tick period */
    int32_t max_stacks;
    int32_t charges;      /* 0 = unlimited */
    int32_t dr_group;     /* DR_* or -1 */
    int32_t mechanic;     /* MECH_* bitmask */
    uint32_t flags;       /* AF_* */
    int32_t school;
    int32_t pvp_cap_ms;   /* duration cap vs players (0 = none) */
    int32_t n_effects;
    DuelAuraEffectDef effects[DUEL_MAX_EFFECTS];
    float   break_threshold; /* damage needed to break (AF_BREAK_ON_DAMAGE); 0 = any damage */
    int32_t dispel;       /* DISPEL_* */
    /* ---- ABI 10 ---- */
    int32_t absorb_prio;  /* order of the absorb shields (Acore::AbsorbAuraOrderPred): a higher one absorbs first, equal
                             ones in application order (Divine Aegis 1; the mage's wards and Ice Barrier 0; the shields
                             the predicate does not name, Power Word: Shield, -1) */
    /* ---- ABI 11 ---- */
    int32_t dmg_class;    /* DC_*: the DmgClass of its spell (Cloak of Shadows removes MAGIC-class harmful auras) */
    int32_t dispel_resist;/* SPELLMOD_RESIST_DISPEL_CHANCE its caster's talents give it (Silent Resolve 30 on the priest's,
                             Arcane Subtlety 30 on the frost mage's: by their spell class masks), counted only while its
                             caster is of owner_class (a stolen copy has the thief as caster: 0) */
    int32_t owner_class;  /* class def whose talents give dispel_resist, -1 none */
    /* ---- ABI 17 ---- */
    float   break_chance_div; /* > 0: each damage taken removes it with chance damage / div (fear: div = 25*level - 150 =
                                 1350 at 60, HandleRemoveByDamageChanceProc, UnitAuraProcHandler.cpp:1727-1740); 0 = off */
} DuelAuraDef;

typedef struct {
    uint32_t events;      /* PE_* that may trigger (any bit) */
    uint32_t require;     /* PE_* that must all be present (e.g. PE_DEAL_CRIT) */
    uint64_t spell_mask[DUEL_SPELL_WORDS];  /* bit i = spell def i triggers; all 0 = any spell */
    uint64_t aura_mask[DUEL_AURA_WORDS];    /* PE_APPLY_AURA / PE_PERIODIC_TICK: bit i = aura def i; all 0 = any */
    uint32_t aura_flags;  /* for PE_APPLY_AURA: applied aura must have all these AF_* */
    float    chance;      /* percent */
    int32_t  icd_ms;
    int32_t  action;      /* PA_* */
    int32_t  aura;        /* aura def for PA_APPLY_AURA_* */
    int32_t  script;      /* SCR_* for PA_SCRIPT */
    float    value;       /* script parameter / energize amount / combo points */
    uint32_t cond;        /* PC_* conditions that must hold */
    float    ppm;         /* procs per minute: chance = ppm * weapon speed / 60 (0 = use chance) */
    int32_t  spell;       /* spell def for PA_TRIGGER_SPELL, -1 none */
} DuelProcDef;

typedef struct {
    int32_t class_id;      /* CLASS_* */
    int32_t power_type;    /* POWER_* */
    float   max_hp;
    float   max_power;
    float   start_power;
    float   base_mana;     /* for %-of-base-mana costs (informational after compile) */
    float   attack_power;
    float   spell_power;
    float   melee_crit;    /* % */
    float   spell_crit;    /* % */
    float   melee_hit;     /* % */
    float   spell_hit;     /* % */
    float   expertise_pct; /* % reduction of target dodge and parry */
    float   armor_pen_pct; /* % */
    float   melee_haste;   /* % */
    float   spell_haste;   /* % */
    float   resilience;    /* rating */
    float   armor;
    float   dodge;         /* % */
    float   parry;         /* % (0 = cannot parry) */
    float   block;         /* % (0 = no shield) */
    float   weapon_min;
    float   weapon_max;
    float   weapon_speed;      /* seconds */
    float   normalized_speed;  /* 3.3 for 2H, 2.4 one-hand, 1.7 dagger */
    float   mp5_casting;       /* mana per 5 s while inside the five-second rule */
    float   mp5_not_casting;   /* mana per 5 s outside it */
    float   phys_dmg_mult;     /* static physical damage done multiplier (2H spec ...) */
    float   magic_dmg_mult;    /* static magic damage done multiplier */
    float   melee_hit_taken_red; /* % less chance to be hit by melee (Arctic Winds) */
    float   crit_taken_red;    /* % less chance to be crit (talents), on top of resilience */
    float   melee_crit_mult;   /* white/yellow crit multiplier before resilience (2.0 + Impale) */
    float   rage_gain_mult;    /* Endless Rage etc. */
    float   speed;             /* run speed yd/s */
    float   spell_crit_vs_frozen; /* Shatter: +% spell crit vs frozen targets */
    float   dmg_vs_snared_pct;    /* Torment the Weak: +% damage of SF_TORMENT spells vs snared targets */
    int32_t n_slots;
    int32_t slots[DUEL_MAX_SLOTS];       /* spell def per action slot */
    int32_t n_passives;
    int32_t passives[DUEL_MAX_PASSIVES]; /* aura defs applied permanently at reset */
    int32_t autoattack;                  /* 1 = swings a weapon */
    float   dodge_red_pct;               /* attacks are dodged this much less (Weapon Mastery) */
    /* ---- ABI 5 ---- */
    float   oh_min, oh_max, oh_speed;    /* off-hand weapon (oh_speed 0 = no off-hand) */
    float   oh_dmg_mult;                 /* off-hand damage multiplier (0.5 * (1 + Dual Wield Specialization)) */
    float   dw_miss_pct;                 /* extra white-attack miss chance while dual wielding (19) */
    int32_t mh_type, oh_type;            /* WEAPON_* */
    float   energy_regen;                /* energy per second */
    float   stealth_level;               /* stealth value (5 * level + talents) */
    float   detect_level;                /* stealth detection value (5 * level + talents) */
    float   stun_dur_mult;               /* duration multiplier for stuns taken (Hardiness 0.85; 0 = 1) */
    float   stance_rage_keep;            /* rage kept on a stance change (Tactical Mastery) */
    float   oh_normalized_speed;         /* off-hand normalized speed (1.7 dagger, 2.4 one-hand) */
    int32_t pad5;
    /* ---- ABI 11: loadout rules decided per episode at reset ---- */
    int32_t healer;                      /* 1 = a healer (Discipline priest) for the rule below */
    int32_t vs_healer_from;              /* against an enemy team with a healer this passive aura def ... */
    int32_t vs_healer_to;                /* ... is replaced by this one (the Subtlety rogue's main hand: Instant Poison ->
                                            Wound Poison VII); -1 none */
    /* ---- ABI 17 (read with RF_MELEE_SKILL / RF_SPELL_RESIST) ---- */
    float   weapon_skill;                /* max(weapon skill, max skill for level) vs players: 300 at 60, Orc axe 305
                                            (Unit::GetWeaponSkillValue, Unit.cpp:4127) */
    float   defense_skill;               /* max defense for level vs players: 300 at 60 (Unit.cpp:3023) */
    float   resist[7];                   /* school resistance by DUEL school (physical unused): Undead +10 shadow ... */
    float   spell_hit_school[7];         /* extra spell hit % per school (Shadow Focus: shadow +6, SPELLMOD_RESIST_MISS_CHANCE) */
    float   spell_power_school[7];       /* extra spell damage per school on top of spell_power (+shadow damage items:
                                            SPELL_AURA_MOD_DAMAGE_DONE by school, Unit::SpellBaseDamageBonusDone); heals
                                            use spell_power only */
} DuelClassDef;

typedef struct {
    float   melee_range;        /* NOMINAL_MELEE_RANGE-style floor */
    float   melee_leeway;       /* extra reach while both units move (0 = off) */
    float   combat_reach;       /* per-unit reach added to range checks */
    float   run_speed;
    float   back_speed;
    float   charge_speed;       /* requested Charge spline speed (SPEED_CHARGE 42) */
    int32_t gcd_min_ms;
    int32_t pushback_ms;
    int32_t max_pushbacks;
    int32_t dr_reset_ms;
    float   dr_mult[4];
    float   spell_miss_base;    /* % vs same-level player */
    float   spell_miss_min;
    float   melee_miss_base;
    float   melee_miss_min;
    float   spell_crit_mult;    /* 1.5 */
    float   resil_per_pct;      /* rating per 1% crit-chance reduction at 80 */
    float   resil_crit_dmg_factor;
    float   resil_crit_dmg_cap;
    float   resil_dmg_factor;
    float   resil_dmg_cap;
    float   armor_k;            /* 467.5*80 - 22167.5 */
    float   armor_cap_pct;
    float   rage_conversion;
    float   rage_hit_factor;
    float   rage_crit_factor;
    float   rage_taken_factor;
    int32_t combat_timeout_ms;
    int32_t regen_tick_ms;
    int32_t fsr_ms;             /* five-second rule */
    float   ooc_rage_decay_per_s;
    float   max_rage;
    float   melee_swing_arc;    /* facing cone for auto-attacks (radians) */
    float   melee_ability_range;/* SpellRange "Melee Range" RangeMax (5.0) */
    float   cast_leeway_max;    /* completion range tolerance: +min(max, pct% of range) */
    float   cast_leeway_pct;
    float   facing_exempt_dist; /* no facing requirement this close (2.0) */
    int32_t queue_window_ms;    /* spell queue window (400) */
    float   aoe_leeway;         /* AoE radius bonus while run speed > leeway_min_speed (2.66) */
    float   leeway_min_speed;   /* 4.97 yd/s */
    float   charge_cap_min;     /* MoveSplineInit: velocity <= max(charge_cap_min, */
    float   charge_cap_run_mult;/*   charge_cap_run_mult * current run speed)   (28, 4) */
    /* ---- ABI 5 ---- */
    int32_t orb_aura;           /* aura def given by a Shadow Sight orb (-1 = no orbs) */
    float   unarmed_min, unarmed_max, unarmed_speed;   /* disarmed main hand */
    float   stealth_base_range; /* detection: visible within base + (detect - stealth) * per_level yards */
    float   stealth_per_level;
    float   stealth_behind_mult;/* range multiplier when the stealthed unit is behind the observer */
    float   stealth_min_range;  /* always visible this close (melee contact) */
    float   fear_speed_mult;    /* fleeing speed as a fraction of run speed */
    float   confuse_speed;      /* polymorph/confuse wander speed, yd/s */
    int32_t fear_turn_ms;       /* fleeing picks a new direction this often */
    int32_t energy_tick_ms;     /* energy is granted in ticks of this length (0 = every update) */
    float   max_energy;
    int32_t max_combo;
    float   orb_radius;         /* pickup radius */
    float   stealth_max_range;  /* MAX_PLAYER_STEALTH_DETECT_RANGE (30): detection never reaches further */
    /* ---- ABI 17: the vanilla 1.12.1 engine rules (all 0 in wotlk335 = the 3.3.5a engine unchanged) ---- */
    uint32_t rule_flags;        /* RF_* switches */
    float   skill_factor;       /* % per point of (defense - weapon skill): 0.04 (Unit.cpp:3268, 3298, 3336, 3834-3896) */
    float   resist_skill;       /* effective resistance % = res / max(this, 100) * 100 * 0.75: the attacker's max skill,
                                   300 at 60 (Unit::CalculateEffectiveMagicResistancePercent, Unit.cpp:3988-4039) */
    float   resist_cap_pct;     /* 75 */
    int32_t pushback_step_ms;   /* RF_PUSHBACK_SEQ: pushback_ms - step * n, at least pushback_min_ms (1000, 200, 200) */
    int32_t pushback_min_ms;
    int32_t server_tick_ms;     /* world loop (WORLD_SLEEP_CONST 50, WorldRunnable.cpp:32): a decision reaches the game at
                                   the first world tick after its input delay; 0 = at once */
    int32_t map_update_ms;      /* map update interval (MapUpdateInterval, min 50, GridDefines.h:44): a finished cast bar
                                   lands at the next map update; it is also the map diff of the GCD latency rule */
    int32_t session_latency_ms; /* the session's latency (round trip, the client's CMSG_PING value, WorldSocket.cpp:799):
                                   the GCD is cut by min(latency, 300) + min(map diff, 200) when > 0 (Player::AddGCD,
                                   Player.cpp:21080-21088) */
    float   obs_hp_norm;        /* the observation's health scale (0 = 40000, the level-80 value) */
    int32_t input_delay_ms;     /* the time from a decision to its packet in the server's receive queue (one way: half the
                                   round trip, 30 ms for a 60 ms session); applied at the next server_tick_ms grid point */
    int32_t bot_period_ms;      /* scripted / random bots decide at most once per this much game time, on a fixed grid,
                                   whatever the policy's decision rate (100 = upstream's 10 Hz); 0 = every decision */
    int32_t bot_reaction_ms;    /* a bot decision's extra delay before its input leaves (reaction time), on top of
                                   input_delay_ms; 0 = none */
} DuelGlobals;

typedef struct {
    int32_t n_spells, n_auras, n_procs, n_classes;
    DuelGlobals  g;
    DuelSpellDef spells[DUEL_MAX_SPELLS];
    DuelAuraDef  auras[DUEL_MAX_AURAS];
    DuelProcDef  procs[DUEL_MAX_PROCS];
    DuelClassDef classes[DUEL_MAX_CLASSES];
} DuelRuleset;

/* ---- env config ---------------------------------------------------------- */
typedef struct {
    int32_t num_envs;
    int32_t num_threads;      /* 0 = OpenMP default */
    int32_t tick_ms;          /* 50 */
    int32_t frame_skip;       /* ticks per decision */
    int32_t max_ticks;        /* episode length limit */
    int32_t arena_shape;      /* ARENA_* */
    float   arena_radius;     /* yards (half side for squares) */
    float   spawn_dist_min;
    float   spawn_dist_max;
    int32_t spawn_facing;     /* 0 random, 1 facing each other */
    float   reward_win;
    float   reward_loss;
    float   reward_timeout;   /* given to both on timeout */
    float   shaping_hp_coef;  /* per-step reward coef on delta(own hp frac - enemy hp frac); the potential is 0 at the end */
    int32_t record_events;    /* 1 = keep a combat log ring per env (debug/recording) */
    int32_t countdown_ms;     /* duel countdown: movement only, no hostile actions (3000) */
    float   flag_out_radius;  /* duel flag: beyond this many yards a flee timer runs (50; 0 = off) */
    float   flag_in_radius;   /* back within this cancels the timer (40) */
    int32_t flag_timeout_ms;  /* flee timer length (10000) -> the fleeing unit loses */
    int32_t mode;             /* MODE_DUEL (2 units, duel rules) or MODE_ARENA (2v2, fight to the death) */
    /* ---- ABI 5 ---- */
    int32_t orb_spawn_ms;     /* Shadow Sight orbs appear this long after the duel starts (0 = never) */
    int32_t orb_respawn_ms;   /* a taken orb comes back after this long (0 = never) */
    float   orb_dist;         /* orbs sit this far from the duel flag, on both sides */
    float   arena_start_dist; /* arena: distance between the two teams' start points (yards) */
    /* ---- ABI 7 ---- */
    int32_t arena_pillars;    /* arena: round pillars around the centre (0 none, up to DUEL_MAX_PILLARS) */
    float   pillar_radius;    /* yards */
    float   pillar_dist;      /* their distance from the centre (yards), between the gates' axis and the orbs */
    /* ---- ABI 8 ---- */
    float   rand_cd_prob;     /* training only: each cooldown of 30 s or more starts on cooldown (uniform remaining
                                 time) with this probability (0 = off) */
    float   rand_stat_pct;    /* training only: each unit's max health and damage done are scaled by 1 + U(-p, p)
                                 (0.1 = +-10 %; 0 = off) */
    float   reward_win_hp;    /* a kill also moves this times the winning side's mean health fraction from the loser
                                 to the winner (zero-sum: win with health left, lose dealing damage); 0 = off */
    float   reward_win_fast;  /* the winner also gets this times the fraction of the time limit left (a slow win is
                                 worth less; the loser is not paid for stalling); 0 = off */
    /* ---- ABI 9 ---- */
    int32_t team_size;        /* arena: units per team, 2 (2v2) or 3 (3v3); 0 = 2. All envs of a sim share it */
    float   arena_heal_done_pct; /* arena: the 3.3.5a rule "Arena - Dampening" (74410, patch 3.3.2): every unit's
                                 healing done changes by this % (-10 in the game; the Python binding's default), and
                                 the heal-like shields (AF_HEAL_ABSORB) with it; other shields stay full. 0 = off;
                                 never in a duel */
    int32_t dampening;        /* arena: 1 = the growing dampening on (never in a duel). Not a 3.3.5a rule (a design
                                 choice, so that healer games end): healing taken and the size of every absorb shield
                                 when it is applied are reduced by the dampening %, on top of arena_heal_done_pct */
    float   damp_start_pct;   /* the dampening % at the gate opening */
    float   damp_rate_pct;    /* it rises by this much ... */
    float   damp_step_s;      /* ... every this many seconds after the gate opening (<= 0: it stays at the start) */
    float   damp_max_pct;     /* and stops here (capped at 100) */
    /* ---- ABI 12: retail-style schedules (Dragonflight, 2022: Solo Shuffle 10 % then +25 %/min after 1 min; 2v2 30 %
     * with a healer, 10 % without, +6 %/min) ---- */
    float   damp_delay_s;     /* the rise starts this many seconds after the gate opening (0: at the gate) */
    float   damp_start_healer_pct; /* the start % instead of damp_start_pct when a healer class is in the match
                                 (DuelClassDef.healer, either team); 0 = damp_start_pct */
    /* ---- ABI 13 ---- */
    int32_t arena_first_death; /* arena: 1 = the match ends at the first death, which loses it for that team (as a
                                 retail Solo Shuffle round ends); a death on both teams in the same tick is both
                                 teams out. 0 = a team is out when all of its members are dead */
    /* ---- ABI 14: more training randomization (2026-10-11: self-play had become near-deterministic and
     * symmetric). Like rand_stat_pct, the RNG is drawn only while they are on, and evaluation keeps them at 0. ---- */
    float   rand_healer_immune_prob; /* arena: at the start of each match each team's healer (DuelClassDef.healer)
                                 is immune to all damage for the whole match with this probability, independently per
                                 team. Crowd control still lands (and no damage breaks it). Every unit sees it
                                 ("*.match_immune"); the bots stop focusing it. 0 = off */
    float   rand_hp_bonus_pct; /* each unit's max health is raised by U(0, p) % at the start of a match (50: up to
                                 +50 %), independently per unit and on top of rand_stat_pct; seen in "*.max_hp".
                                 0 = off */
    /* ---- ABI 15 ---- */
    float   healer_heal_done_pct; /* arena: a healer class's (DuelClassDef.healer) healing done changes by this %
                                 (2026-10-13: healers died too fast; not a 3.3.5a rule): its direct heals,
                                 HoT ticks and heal-like shields (AF_HEAL_ABSORB), on top of arena_heal_done_pct; Divine
                                 Aegis follows from the heals it is a % of. Not in the observation (a run's constant).
                                 0 = off; never in a duel */
} DuelConfig;

/* ---- observation-side structs ------------------------------------------- */
typedef struct {
    int16_t def; int8_t caster; int8_t stacks;
    int32_t remaining_ms;
    int32_t duration_ms;
    int32_t charges;
    float   amount;           /* first effect amount (snare %, tick damage, absorb left ...) */
} DuelAuraSnap;

typedef struct {
    int32_t cls;              /* class def index */
    int32_t state;            /* US_* */
    float   x, y, facing;
    float   hp, max_hp, power, max_power;
    int32_t cast_spell;       /* spell def, -1 none */
    int32_t cast_remaining_ms;
    int32_t cast_total_ms;
    int32_t gcd_ms;
    int32_t swing_ms;
    float   speed_mult;
    int32_t move_dir, face_mode;
    int32_t cd_ms[DUEL_MAX_SLOTS];
    int32_t n_auras;
    DuelAuraSnap auras[DUEL_MAX_UNIT_AURAS];
    int32_t dr_level[DUEL_N_DR];
    int32_t dr_reset_ms[DUEL_N_DR];
    float   dmg_done, dmg_taken;
    float   vx, vy;
    /* ---- ABI 5 ---- */
    int32_t combo;            /* combo points on the opponent */
    int32_t stance;           /* -1 none */
    int32_t oh_swing_ms;
    int32_t next_swing;       /* queued on-next-swing spell def, -1 none */
    int32_t lock_ms[DUEL_N_SCHOOLS]; /* school lockout per school */
    int32_t visible;          /* 1 = an enemy can see this unit (duel: the opponent) */
    /* ---- ABI 6 ---- */
    int32_t team;             /* 0 / 1 */
    int32_t target;           /* current target (env slot of the unit; arena: may be itself or an ally) */
    /* ---- ABI 9 ---- */
    int32_t victim;           /* what its auto attack and pets attack: the last enemy it targeted */
    int32_t frame;            /* arena: its place in the team's gate formation (orders units of one class) */
    int32_t tslot[DUEL_N_TARGETS];   /* arena: the env slot in each of its target slots, -1 = none */
    /* ---- ABI 18 ---- */
    int32_t wand_spell;       /* the running auto-repeat spell (wand Shoot), -1 none */
    int32_t wand_target;      /* its target (env slot), -1 none */
    int32_t wand_ms;          /* until its next shot may fire (the ranged attack timer) */
} DuelUnitSnap;

typedef struct {
    int16_t spell; int8_t src, dst;
    int32_t land_ms;          /* time to impact */
    int32_t total_ms;         /* flight time at launch */
} DuelProjSnap;

typedef struct {
    float   x, y;
    int32_t active;           /* 1 = can be picked up */
    int32_t timer_ms;         /* time until it (re)appears when inactive (-1 = never) */
} DuelOrbSnap;

typedef struct {
    int32_t tick;
    int32_t done;
    int32_t winner;           /* -1 running, 0/1 winner (arena: winning team), 2 timeout, 3 double KO */
    int32_t end_reason;       /* 0 running, 1 kill, 2 fled, 3 timeout, 4 double KO */
    DuelUnitSnap u[DUEL_MAX_UNITS];
    int32_t n_proj;
    int32_t queued[DUEL_MAX_UNITS];   /* queued spell per unit, -1 none */
    int32_t oob_ms[DUEL_MAX_UNITS];   /* time beyond the duel-flag radius */
    float   flag_x, flag_y;
    DuelProjSnap proj[8];
    DuelOrbSnap orbs[DUEL_N_ORBS];
    int32_t n_units;          /* 2, 4 or 6 */
    /* ---- ABI 7 ---- */
    int32_t n_pillars;
    float   pillars[DUEL_MAX_PILLARS][3];   /* x, y, radius */
    /* ---- ABI 9 ---- */
    float   dampening;        /* the current dampening % (0 when off) */
} DuelSnapshot;

typedef struct {
    int32_t tick;
    int16_t type;             /* EV_* */
    int8_t  src, dst;
    int16_t spell;            /* spell def, -1 = melee swing / n/a */
    int16_t aura;             /* aura def, -1 n/a */
    int32_t amount;
    int16_t outcome;          /* OUT_* */
    int16_t flags;            /* 1 = periodic, 2 = absorbed-by-immunity, 4 = from proc, 8 = off hand */
    int32_t extra;            /* fail reason, duration, school, ... */
} DuelEvent;

typedef struct {
    int32_t ticks;
    int32_t winner;           /* 0/1 (arena: team), 2 timeout, 3 double KO / both teams down */
    int32_t cls[DUEL_MAX_UNITS];
    float   dmg_done[DUEL_MAX_UNITS];
    float   hp_frac[DUEL_MAX_UNITS];
    int32_t end_reason;       /* 1 kill, 2 fled, 3 timeout, 4 double KO */
    int32_t n_units;          /* 2, 4 or 6: entries beyond it are zero */
    /* play style: crowd control and cooldown use per unit */
    int32_t cc_landed[DUEL_MAX_UNITS];  /* hostile CC auras landed (stun, root, fear, poly, sap, blind, silence, disarm ...) */
    int32_t cc_ms[DUEL_MAX_UNITS];      /* their total duration as applied (after DR) */
    int32_t loc_ms[DUEL_MAX_UNITS];     /* time this unit spent under loss of control */
    int32_t root_ms[DUEL_MAX_UNITS];    /* time this unit spent rooted without loss of control */
    int32_t interrupts[DUEL_MAX_UNITS]; /* casts this unit interrupted */
    int16_t casts[DUEL_MAX_UNITS][DUEL_MAX_SLOTS];   /* completed casts per class slot */
    /* ---- ABI 9 ---- */
    float   heal_done[DUEL_MAX_UNITS];  /* health this unit restored (after modifiers, overhealing not counted) */
    float   damp_pct;                   /* the dampening % at the end */
    /* arena play time per unit after the gates opened (0 in a duel), for the "lazy partner" charts: */
    int32_t alive_ms[DUEL_MAX_UNITS];          /* alive */
    int32_t engaged_ms[DUEL_MAX_UNITS];        /* alive and in combat or within 30 yd of a living enemy */
    int32_t stealth_ms[DUEL_MAX_UNITS];        /* alive and stealthed while a living teammate is in combat */
    int32_t ahead_ms[DUEL_MAX_UNITS];          /* alive while its team has more living units than the other */
    int32_t ahead_engaged_ms[DUEL_MAX_UNITS];  /* ... and engaged */
    int32_t ahead_stealth_ms[DUEL_MAX_UNITS];  /* ... and stealthed while a teammate fights */
} DuelEpStats;

typedef struct DuelSim DuelSim;

/* ---- API ----------------------------------------------------------------- */
DUEL_API int32_t  duel_abi_version(void);
DUEL_API int32_t  duel_sizeof(int32_t which); /* 0 ruleset 1 config 2 snapshot 3 event 4 epstats */
DUEL_API int32_t  duel_describe_enums(char* buf, int32_t len); /* "NAME=VALUE\n"... returns bytes needed */
DUEL_API int32_t  duel_describe_layout(char* buf, int32_t len); /* "Struct.field=offset\n"... */

DUEL_API DuelSim* duel_create(const DuelRuleset* rules, const DuelConfig* cfg, char* err, int32_t errlen);
DUEL_API void     duel_destroy(DuelSim* s);
DUEL_API int32_t  duel_obs_dim(const DuelSim* s);
DUEL_API int32_t  duel_obs_layout(const DuelSim* s, char* buf, int32_t len); /* "name\n" per feature */

/* Units per env (2 duel, 4 or 6 arena) and action ints per unit (3 duel, 4 arena). */
DUEL_API int32_t  duel_units(const DuelSim* s);
DUEL_API int32_t  duel_act_width(const DuelSim* s);
DUEL_API int32_t  duel_mask_rows(const DuelSim* s);   /* ability masks per unit: 1 (duel), 6 (arena: one per target slot) */

/* Per-env class assignment (class def index per slot, [N*U]) and bots ([N*U], BOT_*). */
DUEL_API void     duel_set_matchups(DuelSim* s, const int32_t* cls);
DUEL_API void     duel_set_bots(DuelSim* s, const int32_t* bots);

/* Vectorized API (U units, A action ints, M mask rows per unit). actions: [N*U*A] int32;
 * obs: [N*U*D] f32; masks: [N*U*M*MASK_DIM] u8 (arena: row t = the ability mask with target slot t as
 * the target; entry 0 of a row = the slot can be selected, so a row of zeros is an absent, dead or
 * unseen unit; the unit's own row always has entry 0); rewards: [N*U]; done/trunc: [N];
 * terminal_obs: [N*U*D]; ep_stats: [N] (valid where done). */
DUEL_API void     duel_reset_all(DuelSim* s, uint64_t seed, float* obs, uint8_t* masks);
DUEL_API void     duel_step(DuelSim* s, const int32_t* actions, float* obs, uint8_t* masks,
                            float* rewards, uint8_t* done, uint8_t* trunc,
                            float* terminal_obs, DuelEpStats* ep_stats);

/* Single-env debug / recording API (no autoreset). */
DUEL_API void     duel_env_reset(DuelSim* s, int32_t env, uint64_t seed);
DUEL_API void     duel_env_tick(DuelSim* s, int32_t env, const int32_t* actions, int32_t decide);   /* [U*A] */
DUEL_API void     duel_env_snapshot(const DuelSim* s, int32_t env, DuelSnapshot* out);
DUEL_API int32_t  duel_env_drain_events(DuelSim* s, int32_t env, DuelEvent* out, int32_t max);
DUEL_API void     duel_env_obs(DuelSim* s, int32_t env, float* obs, uint8_t* masks);   /* [U*D], [U*M*MASK_DIM] */
DUEL_API void     duel_env_bot_action(DuelSim* s, int32_t env, int32_t agent, int32_t bot, int32_t* out);   /* [A] */
DUEL_API void     duel_env_place(DuelSim* s, int32_t env, int32_t agent, float x, float y, float facing);
DUEL_API void     duel_env_set_debug(DuelSim* s, int32_t env, uint32_t flags);

#ifdef __cplusplus
}
#endif
#endif /* DUELCORE_H */
