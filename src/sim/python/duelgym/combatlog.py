"""Human-readable combat log from core.Event records."""
from __future__ import annotations

from .ruleset import Manifest

_REV = None


def _rev(enums: dict, prefix: str) -> dict:
    return {v: k[len(prefix):] for k, v in enums.items() if k.startswith(prefix)}


def format_event(ev, man: Manifest, enums: dict, tick_ms: int, names=("A", "B")) -> str:
    """One combat-log line; tick_ms is the sim's live tick (sim.cfg.tick_ms), never assumed."""
    evn = _rev(enums, "EV_")
    outn = _rev(enums, "OUT_")
    failn = _rev(enums, "FAIL_")
    t = ev.tick * tick_ms / 1000.0
    src = names[ev.src] if 0 <= ev.src <= 1 else "?"
    dst = names[ev.dst] if 0 <= ev.dst <= 1 else "?"
    spell = man.spells[ev.spell]["name"] if 0 <= ev.spell < len(man.spells) else "melee"
    aura = ""
    if 0 <= ev.aura < len(man.auras):   # two auras of one name (Mind Flay's DoT and snare): "Mind Flay (snare)"
        a = man.auras[ev.aura]
        aura = a["name"] + (f" ({a['tag']})" if a.get("tag") else "")
    wand = 0 <= ev.spell < len(man.spells) and man.spells[ev.spell].get("auto_repeat", False)
    kind = evn.get(ev.type, str(ev.type))
    if kind == "DAMAGE":
        out = outn.get(ev.outcome, "?")
        what = aura if (ev.flags & 1) and aura else spell
        tag = "" if out == "HIT" else f" {out}"
        return f"{t:7.2f}  {src} {what} -> {dst} {ev.amount}{tag}{' (tick)' if ev.flags & 1 else ''}"
    if kind in ("AURA_APPLY", "AURA_REFRESH"):
        return f"{t:7.2f}  {dst} gains {aura} ({ev.amount / 1000:.1f}s){' [proc]' if ev.flags & 4 else ''}" \
               f"{' refresh' if kind == 'AURA_REFRESH' else ''}"
    if kind == "AURA_REMOVE":
        return f"{t:7.2f}  {dst} loses {aura}{' (removed early)' if ev.flags & 1 else ''}"
    if kind == "CAST_START":
        if wand:   # a wand: an ongoing state (first shot after the wind-up), not a cast bar
            return f"{t:7.2f}  {src} starts {spell} (first shot in {ev.amount} ms)"
        return f"{t:7.2f}  {src} begins {spell} ({ev.amount} ms)"
    if kind == "CAST_SUCCESS":
        return f"{t:7.2f}  {src} casts {spell}"
    if kind == "CAST_FAIL":
        return f"{t:7.2f}  {src} {spell} failed: {failn.get(ev.extra, ev.extra)}"
    if kind == "CAST_INTERRUPT":
        if wand:
            return f"{t:7.2f}  {src} stops {spell}"
        return f"{t:7.2f}  {src} {spell} interrupted: {failn.get(ev.extra, ev.extra)}"
    if kind == "PUSHBACK":
        # a cast bar gets time back (+); a channel loses it (-, ABI 17 vanilla Spell::DelayedChannel)
        return f"{t:7.2f}  {dst} {spell} pushed back ({ev.amount:+d} ms, #{ev.extra})"
    if kind == "ENERGIZE":
        return f"{t:7.2f}  {src} gains {ev.amount} power ({spell if ev.spell >= 0 else aura})"
    if kind == "HEAL":
        return f"{t:7.2f}  {dst} heals {ev.amount} ({aura})"
    if kind == "PROC":
        # a proc that casts a spell (Shadow Weaving, Touch of Weakness) has no aura of its own: name the proc row
        procs = getattr(man, "procs", None) or []
        what = aura or (procs[ev.extra].get("key", "?") if 0 <= ev.extra < len(procs) else "?")
        return f"{t:7.2f}  {src} proc -> {what}"
    if kind == "IMMUNE":
        why = "mechanic immunity" if ev.extra == 1 else "diminishing returns"
        return f"{t:7.2f}  {dst} IMMUNE to {aura} ({why})"
    if kind == "CHARGE_END":
        return f"{t:7.2f}  {src} charge arrives"
    if kind == "LEAP":
        return f"{t:7.2f}  {src} blinks {ev.amount / 100:.1f} yd"
    if kind == "DEATH":
        return f"{t:7.2f}  {dst} is defeated (duel over)"
    if kind == "FLED":
        return f"{t:7.2f}  {src} FLED the duel area (loses)"
    if kind == "QUEUE":
        return f"{t:7.2f}  {src} queues {spell}"
    if kind == "TIMEOUT":
        return f"{t:7.2f}  TIMEOUT"
    if kind == "ABSORB":
        return f"{t:7.2f}  {dst} absorbs {ev.amount} of {src}'s {aura or spell}"
    if kind == "INTERRUPT":
        sch = ["physical", "holy", "fire", "nature", "frost", "shadow", "arcane"]
        school = sch[ev.extra] if 0 <= ev.extra < len(sch) else ev.extra
        return f"{t:7.2f}  {src} interrupts {dst}'s {spell}: {school} locked {ev.amount / 1000:.1f}s"
    if kind == "STEALTH":
        return f"{t:7.2f}  {src} {'enters' if ev.amount else 'leaves'} stealth"
    if kind == "ORB":
        return (f"{t:7.2f}  Shadow Sight orb {ev.extra} appears" if ev.amount
                else f"{t:7.2f}  {src} takes Shadow Sight orb {ev.extra}")
    if kind == "COMBO":
        return f"{t:7.2f}  {src} combo points: {ev.amount} ({ev.extra:+d})"
    if kind == "DISPEL":
        return f"{t:7.2f}  {dst} loses {aura} (dispelled)"
    if kind == "DISPEL_FAIL":   # ABI 11: a failed dispel / steal roll; amount = the chance
        return f"{t:7.2f}  {src} fails to {'steal' if ev.extra == 1 else 'dispel'} {aura} from {dst} ({ev.amount}%)"
    if kind == "STEAL":         # ABI 11: Spellsteal
        return f"{t:7.2f}  {src} steals {aura} from {dst} ({ev.amount / 1000:.1f}s)"
    if kind == "RESET_CD":
        return f"{t:7.2f}  {src} cooldown reset: {spell}"
    if kind == "REFLECT":
        return f"{t:7.2f}  {dst} reflects {spell}"
    return f"{t:7.2f}  {kind} src={src} dst={dst} spell={spell} aura={aura} amount={ev.amount}"
