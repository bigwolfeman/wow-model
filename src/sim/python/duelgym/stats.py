"""Character sheet: base stats + gear + buffs + talents -> core.ClassDef fields.

Formulas are AzerothCore's (3.3.5a), level 80, see
docs/research/mechanics_damage_stats.md §8-9:

  HP      = BaseHP + min(sta,20) + (sta-min(sta,20))*10 (+ flat) (* pct)
  mana    = BaseMana + min(int,20) + (int-min(int,20))*15
  AP(war) = 3*80 + 2*Str - 20 + flat AP           (* (1 + AP%))
  AP(rog) = 2*80 + Str + Agi - 20 + flat AP
  crit    = class base + agi (or int) ratio + rating/45.906 + flat %
  hit     = rating/32.79 (melee) | /26.232 (spell); haste rating/32.79
  expertise points = rating/8.1975 (+ racial/talents); 0.25% dodge/parry per point
  ArP %   = rating/13.99573 (+ flat %, e.g. Battle Stance)
  armor   = items + 2*agi (+ flat)
  dodge   = non-diminished part + diminished agi part (cap/k constants)
  mana/s  = sqrt(int)*spi*0.003345 (spirit) + mp5/5; inside the 5-second rule
            only the interrupt-allowed share of spirit regen counts.

A loadout looks like:
  {"base": {"hp":..,"mana":..,"str":..,"agi":..,"sta":..,"int":..,"spi":..},
   "items": [{"slot":"head","stats":{"stamina":..,"resilience_rating":..}}, ...],  # gems/enchants included
   "bonus": {...same keys...},                     # set bonuses, misc flat stats
   "buffs": [{"name":"Battle Shout","attack_power":548}, ...],
   "stat_pct": {"stamina": 0.0, "intellect": 0.0, ...},   # talents/racials (+0.03 = +3%)
   "weapon": {"min":..,"max":..,"speed":3.6,"type":"2h","kind":"axe"},
   "offhand": {"min":..,"max":..,"speed":1.8,"type":"dagger","kind":"dagger"},   # dual wield
   "offhand_dmg_pct": 0,          # Dual Wield Specialization (+% on top of the 50% off-hand factor)
   "energy_bonus": 0, "energy_regen_pct": 0, "stealth_level": 0, "detect_bonus": 0,
   "stun_dur_red_pct": 0,         # Hardiness (Orc): stun durations taken -15%
   "stance_rage_keep": 0,         # rage kept on a stance change (Stance/Tactical Mastery)
   "meta_crit_dmg_pct": 3, "regen_interrupt_pct": 0,
   "talent_stats": {"melee_crit": 3, "spell_hit": 3, ...},  # flat % from talents
   "overrides": {...}}                               # force any final field
"""
from __future__ import annotations

import math

RATING = dict(melee_hit=32.79, spell_hit=26.232, crit=45.906, haste=32.79, expertise_per_point=8.1975,
              armor_pen=13.99573, resilience=94.2712, dodge=45.2502, parry=45.2502, defense=4.9185)

# class constants at level 80 (gtChanceTo*Crit, dodge DR, regen)
CLASS = {
    "warrior": dict(melee_crit_base=3.1891, agi_per_crit=62.5, spell_crit_base=0.0, int_per_crit=0.0,
                    dodge_base=3.6640, crit_to_dodge=0.85 / 1.15, dodge_cap=88.129021, parry_cap=47.003525,
                    k=0.9560, base_parry=5.0, regen_mp_per_spt=0.0, crit_ratio_agi=0.00016),
    "mage": dict(melee_crit_base=3.454, agi_per_crit=51.02, spell_crit_base=0.9075, int_per_crit=166.67,
                 dodge_base=3.6587, crit_to_dodge=1.00 / 1.15, dodge_cap=150.375940, parry_cap=0.0,
                 k=0.9830, base_parry=0.0, regen_mp_per_spt=0.003345, crit_ratio_agi=0.000196),
    # StatSystem.cpp dodge/parry constants; gtChanceToMeleeCrit(Base) for class 4 at level 80
    "rogue": dict(melee_crit_base=-0.295, agi_per_crit=83.33, spell_crit_base=0.0, int_per_crit=0.0,
                  dodge_base=2.0957, crit_to_dodge=2.00 / 1.15, dodge_cap=145.560408, parry_cap=145.560408,
                  k=0.9880, base_parry=5.0, regen_mp_per_spt=0.0, crit_ratio_agi=0.00012),
    # ABI 10, docs/research/priest.md §2.1 / §13.6: gtChanceToMeleeCrit(Base), gtChanceToSpellCrit(Base) [class 5, L80]
    # (1.2375 % + 0.006 % per Intellect), StatSystem.cpp dodge constants, gtRegenMPPerSpt 0.003345
    "priest": dict(melee_crit_base=3.1765, agi_per_crit=52.08, spell_crit_base=1.2375, int_per_crit=166.67,
                   dodge_base=3.4178, crit_to_dodge=1.00 / 1.15, dodge_cap=150.375940, parry_cap=0.0,
                   k=0.9830, base_parry=0.0, regen_mp_per_spt=0.003345, crit_ratio_agi=0.000192),
}

NORMALIZED_SPEED = {"2h": 3.3, "1h": 2.4, "dagger": 1.7, "ranged": 2.8}

STAT_KEYS = ["strength", "agility", "stamina", "intellect", "spirit"]
BASE_KEY = {"strength": "str", "agility": "agi", "stamina": "sta", "intellect": "int", "spirit": "spi"}


def _sum_stats(lo: dict) -> dict:
    tot = {}
    for src in lo.get("items", []):
        for k, v in src.get("stats", {}).items():
            tot[k] = tot.get(k, 0.0) + float(v)
    for k, v in lo.get("bonus", {}).items():
        tot[k] = tot.get(k, 0.0) + float(v)
    for b in lo.get("buffs", []):
        for k, v in b.items():
            if k != "name" and isinstance(v, (int, float)):
                tot[k] = tot.get(k, 0.0) + float(v)
    return tot


# ---- vanilla 1.12.1 (ABI 17): CMaNGOS Classic, docs/research/vanilla1121-shadow-arms-spec.md §2.5 -------------------
# Player::GetMeleeCritFromAgility / GetDodgeFromAgility (Entities/Player.cpp:5168-5254): agility per 1 % at level L is
# v1 * (60 - L) / 59 + v60 * (L - 1) / 59 with the class's level-1 and level-60 rates (crit, dodge)
VANILLA_AGI = {"warrior": ((3.9, 20.0), (3.9, 20.0)), "priest": ((11.0, 20.0), (11.0, 20.0)),
               "mage": ((12.9, 20.0), (12.9, 20.0)), "rogue": ((2.2, 29.0), (1.1, 14.5))}
# Player::GetSpellCritFromIntellect (Player.cpp:5256-5290): base + int / (rate0 + rate1 * L)
VANILLA_INT_CRIT = {"warrior": (0.0, 0.0, 10.0), "rogue": (0.0, 0.0, 10.0), "priest": (2.97, 10.03, 0.82),
                    "mage": (3.70, 14.77, 0.65)}
# PLAYER_BASE_DODGE (Entities/StatSystem.cpp:482-496)
VANILLA_BASE_DODGE = {"warrior": 0.0, "rogue": 0.0, "priest": 3.0, "mage": 3.25}
# Unit::OCTRegenMPPerSpirit (Entities/Unit.cpp:12240-12261): (spi / div + add) per 2 s tick, halved to per second
VANILLA_SPIRIT_REGEN = {"priest": (4.0, 12.5), "mage": (4.0, 12.5)}
SCHOOL_NAMES = ("physical", "holy", "fire", "nature", "frost", "shadow", "arcane")


def _f32(x: float) -> float:
    import struct
    return struct.unpack("f", struct.pack("f", x))[0]


def _vanilla_rate(pair, level: int) -> float:
    v1, v60 = pair
    return v1 * (60.0 - level) / 59.0 + v60 * (level - 1.0) / 59.0


def compute_stats_vanilla(cd: dict, g: dict) -> dict:
    """The level-60 CMaNGOS Classic sheet (no ratings, no resilience, no expertise, no dodge DR).

    HP / mana: Player::UpdateMaxHealth / UpdateMaxPower (StatSystem.cpp:154-210): base + min(stat, 20) + 10 (15) per
    point above 20. Melee AP (StatSystem.cpp:213-260): warrior 3 L + 2 Str - 20, others as listed there, + items.
    Armor: items + 2 Agi (StatSystem.cpp:134-152). Crit: agility / class rate (+ flat % from items and talents), no base
    crit. Dodge: class base + agility / class rate; parry 5 % base for classes with the skill (StatSystem.cpp:464-480).
    Mana per second: spirit (Unit.cpp:12240-12261) + mp5 / 5 (StatSystem.cpp:557-575), the spirit part times the
    MOD_MANA_REGEN_INTERRUPT % (Meditation) inside the five-second rule. Skills against a player use max(skill, max for
    level) (Unit.cpp:4127): weapon_skill from the loadout (Orc axe 305), defense 5 L + items."""
    cls = cd["class"]
    level = int(g.get("level", 60))
    lo = cd.get("loadout", {})
    base = lo.get("base", {})
    tot = _sum_stats(lo)
    pct = lo.get("stat_pct", {})
    ts = lo.get("talent_stats", {})
    stat = {}
    for k in STAT_KEYS:
        stat[k] = math.floor((float(base.get(BASE_KEY[k], 0.0)) + tot.get(k, 0.0)) * (1.0 + pct.get(k, 0.0)))
    sta, inte, agi, stre, spi = stat["stamina"], stat["intellect"], stat["agility"], stat["strength"], stat["spirit"]
    out: dict = {}
    hp = float(base.get("hp", 0.0)) + min(sta, 20) + (sta - min(sta, 20)) * 10 + tot.get("health", 0.0)
    out["max_hp"] = math.floor(hp * (1.0 + pct.get("health", 0.0)))
    base_mana = float(base.get("mana", 0.0))
    out["base_mana"] = base_mana
    if base_mana > 0:
        out["max_power"] = math.floor(base_mana + min(inte, 20) + (inte - min(inte, 20)) * 15 + tot.get("mana", 0.0))
        out["start_power"] = out["max_power"]
    else:
        out["max_power"] = g.get("max_rage", 100.0)
        out["start_power"] = float(lo.get("start_rage", 0.0))
    if cls == "warrior":
        ap = level * 3 + 2 * stre - 20
    elif cls == "rogue":
        ap = level * 2 + stre + agi - 20
    else:
        ap = stre - 10   # priest, mage (the default branch)
    ap += tot.get("attack_power", 0.0)
    out["attack_power"] = math.floor(ap * (1.0 + pct.get("attack_power", 0.0)))
    out["armor"] = math.floor((tot.get("armor", 0.0) + 2 * agi) * (1.0 + pct.get("armor", 0.0)))
    out["spell_power"] = math.floor(tot.get("spell_power", 0.0))
    crit_agi, dodge_agi = VANILLA_AGI[cls]
    out["melee_crit"] = agi / _vanilla_rate(crit_agi, level) + tot.get("crit_pct", 0.0) + ts.get("melee_crit", 0.0)
    b, r0, r1 = VANILLA_INT_CRIT[cls]
    out["spell_crit"] = (b + inte / (r0 + r1 * level) if b else 0.0) + tot.get("spell_crit_pct", 0.0) + ts.get("spell_crit", 0.0)
    out["melee_hit"] = tot.get("hit_pct", 0.0) + ts.get("melee_hit", 0.0)
    out["spell_hit"] = tot.get("spell_hit_pct", 0.0) + ts.get("spell_hit", 0.0)
    for k in ("expertise_pct", "armor_pen_pct", "melee_haste", "spell_haste", "resilience", "block"):
        out[k] = 0.0
    out["dodge"] = VANILLA_BASE_DODGE[cls] + agi / _vanilla_rate(dodge_agi, level) + tot.get("dodge_pct", 0.0) + ts.get("dodge", 0.0)
    out["parry"] = (5.0 + tot.get("parry_pct", 0.0) + ts.get("parry", 0.0)) if lo.get("can_parry", cls == "warrior") else 0.0
    w = lo.get("weapon", {})
    out["weapon_min"] = float(w.get("min", 0.0))
    out["weapon_max"] = float(w.get("max", 0.0))
    out["weapon_speed"] = float(w.get("speed", 0.0))
    out["normalized_speed"] = NORMALIZED_SPEED.get(w.get("type", "1h"), 2.4)
    out["mh_type"] = w.get("kind", "dagger" if w.get("type") == "dagger" else "none")
    out["oh_type"] = "none"
    out["oh_dmg_mult"] = 0.0
    out["dw_miss_pct"] = 0.0
    out["energy_regen"] = 0.0
    out["stealth_level"] = 0.0
    out["detect_level"] = float(g.get("player_detect_level", 0.0))
    out["stun_dur_mult"] = 1.0
    out["stance_rage_keep"] = float(lo.get("stance_rage_keep", 0.0))
    div, add = VANILLA_SPIRIT_REGEN.get(cls, (0.0, 0.0))
    spirit = _f32(_f32(spi / div + add) / 2.0) if div else 0.0          # per second, a float in the core
    mp5s = tot.get("mp5", 0.0) / 5.0
    interrupt = min(lo.get("regen_interrupt_pct", 0.0), 100.0)
    out["mp5_not_casting"] = (mp5s + spirit) * 5.0
    out["mp5_casting"] = (mp5s + spirit * interrupt / 100.0) * 5.0
    out["crit_dmg_bonus_pcts"] = [float(p) for p in lo.get("crit_dmg_bonus_pcts", [])]
    mult = 2.0
    for p in out["crit_dmg_bonus_pcts"]:
        mult *= 1.0 + p / 100.0
    out["melee_crit_mult"] = mult
    out["dodge_red_pct"] = 0.0
    out["phys_dmg_mult"] = 1.0
    out["magic_dmg_mult"] = 1.0
    out["melee_hit_taken_red"] = 0.0
    out["crit_taken_red"] = 0.0
    out["rage_gain_mult"] = 1.0
    out["speed"] = g.get("run_speed", 7.0) * float(lo.get("speed_mult", 1.0))
    out["spell_crit_vs_frozen"] = 0.0
    out["dmg_vs_snared_pct"] = 0.0
    out["oh_min"] = out["oh_max"] = out["oh_speed"] = 0.0
    out["oh_normalized_speed"] = 0.0
    out["weapon_skill"] = float(lo.get("weapon_skill", 5 * level))
    out["defense_skill"] = float(5 * level + tot.get("defense", 0.0))
    out["resist"] = {n: tot.get("resist_" + n, 0.0) for n in SCHOOL_NAMES[1:] if tot.get("resist_" + n, 0.0)}
    out["spell_power_school"] = {n: tot.get("spell_power_" + n, 0.0) for n in SCHOOL_NAMES[1:]
                                 if tot.get("spell_power_" + n, 0.0)}
    out["spell_hit_school"] = {n: float(v) for n, v in lo.get("spell_hit_school", {}).items()}
    out["_stats"] = stat
    for kk, v in lo.get("overrides", {}).items():
        out[kk] = v
    return out


def compute_stats(cd: dict, g: dict) -> dict:
    """Returns a dict with every core.ClassDef float field plus base_mana/meta_crit_dmg_pct. The globals' "stat_model"
    picks the sheet: absent = the 3.3.5a level-80 sheet below, "vanilla1121" = compute_stats_vanilla (ABI 17)."""
    if g.get("stat_model") == "vanilla1121":
        return compute_stats_vanilla(cd, g)
    cls = cd["class"]
    C = CLASS[cls]
    lo = cd.get("loadout", {})
    base = lo.get("base", {})
    tot = _sum_stats(lo)
    pct = lo.get("stat_pct", {})
    ts = lo.get("talent_stats", {})

    stat = {}
    for k in STAT_KEYS:
        b = float(base.get(BASE_KEY[k], 0.0))
        stat[k] = math.floor((b + tot.get(k, 0.0)) * (1.0 + pct.get(k, 0.0)))
    sta, inte, agi, stre, spi = stat["stamina"], stat["intellect"], stat["agility"], stat["strength"], stat["spirit"]

    out: dict = {}
    hp = float(base.get("hp", 0.0)) + min(sta, 20) + (sta - min(sta, 20)) * 10 + tot.get("health", 0.0)
    out["max_hp"] = math.floor(hp * (1.0 + pct.get("health", 0.0)))
    base_mana = float(base.get("mana", 0.0))
    out["base_mana"] = base_mana
    if base_mana > 0:
        out["max_power"] = math.floor(base_mana + min(inte, 20) + (inte - min(inte, 20)) * 15 + tot.get("mana", 0.0))
        out["start_power"] = out["max_power"]
    elif cls == "rogue":
        out["max_power"] = float(g.get("max_energy", 100.0)) + float(lo.get("energy_bonus", 0.0))
        out["start_power"] = out["max_power"]
    else:
        out["max_power"] = g.get("max_rage", 100.0)
        out["start_power"] = float(lo.get("start_rage", 0.0))

    if cls == "warrior":
        ap = 3 * 80 + 2 * stre - 20
    elif cls == "rogue":
        ap = 2 * 80 + stre + agi - 20
    else:
        ap = stre - 10
    ap += tot.get("attack_power", 0.0)
    ap_per_armor = lo.get("ap_per_armor", 0.0)       # Armored to the Teeth (AP per 108 armor)
    armor = tot.get("armor", 0.0) + 2 * agi + lo.get("armor_per_int", 0.0) * inte   # Arcane Fortitude
    if ap_per_armor:
        ap += math.floor(armor / ap_per_armor)
    out["attack_power"] = math.floor(ap * (1.0 + pct.get("attack_power", 0.0)))
    out["armor"] = math.floor(armor * (1.0 + pct.get("armor", 0.0)))
    out["spell_power"] = math.floor(tot.get("spell_power", 0.0) + lo.get("sp_per_int", 0.0) * inte
                                    + lo.get("sp_per_spi", 0.0) * spi)

    crit_r = tot.get("crit_rating", 0.0)
    out["melee_crit"] = C["melee_crit_base"] + agi / C["agi_per_crit"] + crit_r / RATING["crit"] + ts.get("melee_crit", 0.0)
    if C["int_per_crit"]:
        crit_r_spell = crit_r + lo.get("spell_crit_rating_per_spi", 0.0) * spi   # Molten Armor style
        out["spell_crit"] = (C["spell_crit_base"] + inte / C["int_per_crit"] + crit_r_spell / RATING["crit"]
                             + ts.get("spell_crit", 0.0))
    else:   # no intellect scaling (gtChanceToSpellCrit 0): rating only, e.g. rogue poisons
        out["spell_crit"] = C["spell_crit_base"] + crit_r / RATING["crit"] + ts.get("spell_crit", 0.0)
    hit_r = tot.get("hit_rating", 0.0)
    out["melee_hit"] = hit_r / RATING["melee_hit"] + ts.get("melee_hit", 0.0)
    out["spell_hit"] = hit_r / RATING["spell_hit"] + ts.get("spell_hit", 0.0)
    exp_points = tot.get("expertise_rating", 0.0) / RATING["expertise_per_point"] + lo.get("expertise_points", 0.0)
    out["expertise_pct"] = exp_points * 0.25
    out["armor_pen_pct"] = tot.get("armor_penetration_rating", 0.0) / RATING["armor_pen"] + ts.get("armor_pen_pct", 0.0)
    haste_r = tot.get("haste_rating", 0.0)
    out["melee_haste"] = (1.0 + haste_r / RATING["haste"] / 100.0) * (1.0 + ts.get("melee_haste", 0.0) / 100.0) * 100.0 - 100.0
    out["spell_haste"] = (1.0 + haste_r / RATING["haste"] / 100.0) * (1.0 + ts.get("spell_haste", 0.0) / 100.0) * 100.0 - 100.0
    out["resilience"] = tot.get("resilience_rating", 0.0)

    # dodge with 3.3.5a diminishing returns (GetDodgeFromAgility + realDodge)
    base_agi = float(base.get("agi", 0.0))
    bonus_agi = agi - base_agi
    ratio = C["crit_ratio_agi"]
    nondim = C["dodge_base"] + 100.0 * base_agi * ratio * C["crit_to_dodge"]
    dim = 100.0 * bonus_agi * ratio * C["crit_to_dodge"] + tot.get("dodge_rating", 0.0) / RATING["dodge"]
    cap, k = C["dodge_cap"], C["k"]
    out["dodge"] = max(0.0, nondim + (dim * cap / (dim + cap * k) if dim > 0 else dim)) + ts.get("dodge", 0.0)
    if C["parry_cap"] > 0 and lo.get("can_parry", True):
        pdim = tot.get("parry_rating", 0.0) / RATING["parry"]
        pcap = C["parry_cap"]
        out["parry"] = C["base_parry"] + (pdim * pcap / (pdim + pcap * k) if pdim > 0 else 0.0) + ts.get("parry", 0.0)
    else:
        out["parry"] = 0.0
    out["block"] = 0.0

    w = lo.get("weapon", {})
    out["weapon_min"] = float(w.get("min", 0.0))
    out["weapon_max"] = float(w.get("max", 0.0))
    out["weapon_speed"] = float(w.get("speed", 0.0))
    out["normalized_speed"] = NORMALIZED_SPEED.get(w.get("type", "1h"), 2.4)
    out["mh_type"] = w.get("kind", "dagger" if w.get("type") == "dagger" else "none")
    oh = lo.get("offhand")
    if oh:
        # Unit(): UNIT_MOD_DAMAGE_OFFHAND TOTAL_PCT = 0.5; SPELL_AURA_MOD_OFFHAND_DAMAGE_PCT multiplies it
        out["oh_min"] = float(oh.get("min", 0.0))
        out["oh_max"] = float(oh.get("max", 0.0))
        out["oh_speed"] = float(oh.get("speed", 0.0))
        out["oh_normalized_speed"] = NORMALIZED_SPEED.get(oh.get("type", "1h"), 2.4)
        out["oh_type"] = oh.get("kind", "dagger" if oh.get("type") == "dagger" else "none")
        out["oh_dmg_mult"] = 0.5 * (1.0 + float(lo.get("offhand_dmg_pct", 0.0)) / 100.0)
        out["dw_miss_pct"] = float(g.get("dual_wield_miss_pct", 19.0))   # white swings only
    else:
        out["oh_type"] = "none"
        out["oh_dmg_mult"] = 0.0
        out["dw_miss_pct"] = 0.0
    out["energy_regen"] = (float(g.get("energy_per_s", 10.0)) * (1.0 + float(lo.get("energy_regen_pct", 0.0)) / 100.0)
                           if cls == "rogue" else 0.0)
    out["stealth_level"] = float(lo.get("stealth_level", 0.0))
    out["detect_level"] = float(g.get("player_detect_level", 0.0)) + float(lo.get("detect_bonus", 0.0))
    out["stun_dur_mult"] = 1.0 - float(lo.get("stun_dur_red_pct", 0.0)) / 100.0
    out["stance_rage_keep"] = float(lo.get("stance_rage_keep", 0.0))

    spirit_regen = math.sqrt(max(inte, 0)) * spi * C["regen_mp_per_spt"]       # mana / s
    mp5s = tot.get("mp5", 0.0) / 5.0
    interrupt = min(lo.get("regen_interrupt_pct", 0.0), 100.0) / 100.0
    out["mp5_not_casting"] = (mp5s + spirit_regen) * 5.0
    out["mp5_casting"] = (mp5s + spirit_regen * interrupt) * 5.0

    pcts = [float(p) for p in lo.get("crit_dmg_bonus_pcts", [])]
    if lo.get("meta_crit_dmg_pct"):
        pcts.append(float(lo["meta_crit_dmg_pct"]))
    out["crit_dmg_bonus_pcts"] = pcts
    mult = 2.0
    for p in pcts:
        mult *= 1.0 + p / 100.0
    out["melee_crit_mult"] = mult            # white swings multiply the MOD_CRIT_DAMAGE_BONUS sources
    out["dodge_red_pct"] = float(lo.get("dodge_red_pct", 0.0))
    out["phys_dmg_mult"] = 1.0
    out["magic_dmg_mult"] = 1.0
    out["melee_hit_taken_red"] = 0.0
    out["crit_taken_red"] = 0.0
    out["rage_gain_mult"] = 1.0
    out["speed"] = g.get("run_speed", 7.0) * float(lo.get("speed_mult", 1.0))   # e.g. Tuskarr's Vitality +8%
    out["spell_crit_vs_frozen"] = 0.0
    out["dmg_vs_snared_pct"] = 0.0
    out["_stats"] = stat
    for kk, v in lo.get("overrides", {}).items():
        out[kk] = v
    return out
