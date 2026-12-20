"""Set up and check the local 3D assets for viewer/duel3d.html (the 3D replay view).

Models, textures and arenas live in assets3d/, which is gitignored and never committed: the repository ships
no game models, and any you add stay on your machine like icons/.
assets3d/manifest.json maps each class to a glTF model, its animation clips and gear (see docs/3d.md).

  python tools/assets3d.py                      # check the manifest: files, clips, bones (same as `check`)
  python tools/assets3d.py info FILE.glb ...    # animations, bones and meshes of a model, to map its clips
  python tools/assets3d.py kaykit               # free CC0 stand-ins: KayKit Barbarian (orc-tinted), Skeleton Mage, Rogue
  python tools/assets3d.py kaykit --force       # ... and overwrite an existing manifest.json
  python tools/assets3d.py model MODEL.glb --class warrior # a glTF/GLB character of your own for a class, clips mapped
"""
from __future__ import annotations

import argparse
import colorsys
import io
import json
import re
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ASSETS = REPO / "assets3d"
MANIFEST = ASSETS / "manifest.json"
SLOTS = ("stand", "idle", "run", "back", "strafe_left", "strafe_right", "charge", "cast", "hit", "stun", "death",
         "defeat", "victory")

# WoW animation names for each slot, best first. wow.export names clips "<Name> (ID <id> variation <n>)".
WOW_CLIPS = {
    "common": {"stand": ["Stand"], "run": ["Run"], "back": ["Walkbackwards"], "charge": ["Sprint", "Run"],
               "hit": ["CombatWound"], "stun": ["Stun"], "death": ["Death"],
               "defeat": ["KneelStart", "EmoteKneel"]},   # the duel's loser kneels (AzerothCore casts spell 7267)
    "warrior": {"idle": ["Ready2H", "Ready1H", "Stand"], "attack": ["Attack2H", "Attack1H"],
                "victory": ["EmoteRoar", "BattleRoar", "EmoteCheer"],
                "spells": {"mortal_strike": ["Special2H", "Attack2H"], "overpower": ["Attack2H"], "rend": ["Attack2H"],
                           "hamstring": ["Attack2H"], "piercing_howl": ["BattleRoar", "EmoteRoar"]}},
    "mage": {"idle": ["Stand"], "cast": ["ReadySpellDirected", "ChannelCastDirected"], "attack": ["Attack2HL", "Attack1H"],
             "victory": ["EmoteLaugh", "EmoteCheer"],
             "spells": {"frostbolt": ["SpellCastDirected"], "ice_lance": ["SpellCastDirected"],
                        "frost_nova": ["SpellCastOmni"]}},
}
_WOW_NAME = re.compile(r"^(?P<base>.+) \(ID (?P<id>\d+) variation (?P<var>\d+)\)$")

KAYKIT = {   # CC0 character packs by Kay Lousberg (kaylousberg.com)
    "adv": ("https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0/archive/refs/heads/main.zip",
            "KayKit-Character-Pack-Adventures-1.0-main/addons/kaykit_character_pack_adventures/",
            ["Characters/gltf/Barbarian.glb", "Characters/gltf/barbarian_texture.png",
             "Characters/gltf/Rogue_Hooded.glb", "Characters/gltf/rogue_texture.png", "LICENSE.txt"]),
    "skel": ("https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Skeletons-1.0/archive/refs/heads/main.zip",
             "KayKit-Character-Pack-Skeletons-1.0-main/addons/kaykit_character_pack_skeletons/",
             ["Characters/gltf/Skeleton_Mage.glb", "Assets/gltf/Skeleton_Staff.gltf", "Assets/gltf/Skeleton_Staff.bin",
              "Assets/gltf/skeleton_texture.png", "LICENSE.txt"]),
}

KAYKIT_MANIFEST = {
    "_doc": "Local 3D assets for viewer/duel3d.html. This folder is gitignored. Paths are relative to assets3d/. "
            "See docs/3d.md.",
    "source": "KayKit character packs by Kay Lousberg (CC0) as stand-ins for models of your own",
    "characters": {
        "warrior": {
            "label": "orc warrior (stand-in: KayKit Barbarian, skin recoloured)",
            "model": "kaykit/Barbarian.glb", "scale": 0.95, "yaw_deg": 90,
            "texture_override": "kaykit/barbarian_texture_orc.png",
            "hide": ["1H_Axe_Offhand", "Barbarian_Round_Shield", "1H_Axe", "Mug"],
            "attach": [], "stun_hold": 0.45,
            "clips": {
                "idle": "2H_Melee_Idle", "run": "Running_A", "back": "Walking_Backwards",
                "strafe_left": "Running_Strafe_Left", "strafe_right": "Running_Strafe_Right", "charge": "Running_B",
                "attack": ["2H_Melee_Attack_Chop", "2H_Melee_Attack_Slice"],
                "spells": {"mortal_strike": "2H_Melee_Attack_Chop", "overpower": "2H_Melee_Attack_Stab",
                           "rend": "2H_Melee_Attack_Slice", "hamstring": "2H_Melee_Attack_Slice", "piercing_howl": "Cheer"},
                "cast": "Spellcasting", "hit": "Hit_A", "stun": "Hit_B", "death": "Death_A",
                "victory": "Cheer", "defeat": "Sit_Floor_Down"}},
        "mage": {
            "label": "undead mage (stand-in: KayKit Skeleton Mage)",
            "model": "kaykit/Skeleton_Mage.glb", "scale": 0.95, "yaw_deg": 90, "hide": [],
            "attach": [{"model": "kaykit/Skeleton_Staff.gltf", "bone": "handslot.r"}], "stun_hold": 0.45,
            "clips": {
                "idle": "Idle", "run": "Running_A", "back": "Walking_Backwards",
                "strafe_left": "Running_Strafe_Left", "strafe_right": "Running_Strafe_Right",
                "attack": ["1H_Melee_Attack_Chop"],
                "spells": {"frostbolt": "Spellcast_Shoot", "ice_lance": "Spellcast_Shoot", "frost_nova": "Spellcast_Raise"},
                "cast": "Spellcasting", "hit": "Hit_A", "stun": "Hit_B", "death": "Death_C_Skeletons",
                "victory": "Cheer", "defeat": "Sit_Floor_Down"}},
        "rogue": json.loads('{"label": "blood elf rogue (stand-in: KayKit Rogue, hooded)", "model": "kaykit/Rogue_Hooded.glb", "scale": 0.95, "yaw_deg": 90, "hide": ["1H_Crossbow", "2H_Crossbow", "Throwable"], "attach": [], "stun_hold": 0.45, "clips": {"idle": "Idle", "run": "Running_A", "back": "Walking_Backwards", "strafe_left": "Running_Strafe_Left", "strafe_right": "Running_Strafe_Right", "charge": "Running_B", "attack": ["Dualwield_Melee_Attack_Slice", "Dualwield_Melee_Attack_Chop", "Dualwield_Melee_Attack_Stab"], "spells": {"backstab": "Dualwield_Melee_Attack_Stab", "ambush": "Dualwield_Melee_Attack_Stab", "hemorrhage": "Dualwield_Melee_Attack_Slice", "sinister_strike": "Dualwield_Melee_Attack_Chop", "eviscerate": "Dualwield_Melee_Attack_Chop", "kidney_shot": "Unarmed_Melee_Attack_Punch_A", "cheap_shot": "Unarmed_Melee_Attack_Kick", "kick": "Unarmed_Melee_Attack_Kick", "gouge": "Unarmed_Melee_Attack_Punch_B", "blind": "Throw", "vanish": "Dodge_Backward", "sprint": "Running_B", "evasion": "Dodge_Left", "cloak_of_shadows": "Block", "shadowstep": "Dodge_Forward", "deadly_throw": "Throw"}, "cast": "Spellcasting", "hit": "Hit_A", "stun": "Hit_B", "death": "Death_A", "victory": "Cheer", "defeat": "Sit_Floor_Down"}}'),
    },
    "arena": None,
}


# ---------------------------------------------------------------------------------------------- glTF reading
def read_gltf(path: Path) -> dict:
    """The JSON part of a .glb or .gltf."""
    data = path.read_bytes()
    if data[:4] == b"glTF":
        jlen = struct.unpack_from("<I", data, 12)[0]
        return json.loads(data[20:20 + jlen].decode("utf-8"))
    return json.loads(data.decode("utf-8"))


def sanitize(name: str) -> str:
    """three.js GLTFLoader's node names: whitespace -> "_", and "[ ] . : /" removed."""
    return "".join("_" if c.isspace() else c for c in name if c not in "[].:/")


def summary(path: Path) -> dict:
    g = read_gltf(path)
    nodes = g.get("nodes", [])
    joints = {j for s in g.get("skins", []) for j in s.get("joints", [])}
    return {"animations": [a.get("name", f"clip{i}") for i, a in enumerate(g.get("animations", []))],
            "bones": [nodes[j].get("name", "") for j in sorted(joints)],
            "meshes": [n.get("name", "") for n in nodes if "mesh" in n],
            "nodes": [n.get("name", "") for n in nodes],
            "uris": [b.get("uri") for b in g.get("buffers", []) + g.get("images", []) if b.get("uri")
                     and not b["uri"].startswith("data:")]}


# ---------------------------------------------------------------------------------------------- commands
def cmd_info(files: list[str]) -> int:
    for f in files:
        s = summary(Path(f))
        print(f"== {f}")
        print(f"  animations ({len(s['animations'])}): " + ", ".join(s["animations"]))
        print(f"  bones ({len(s['bones'])}): " + ", ".join(s["bones"]))
        print(f"  meshes ({len(s['meshes'])}): " + ", ".join(s["meshes"]))
        if s["uris"]:
            print("  external files: " + ", ".join(s["uris"]))
    return 0


def cmd_check() -> int:
    if not MANIFEST.exists():
        print(f"no {MANIFEST.relative_to(REPO)}: duel3d.html shows stand-in figures.\n"
              "  python tools/assets3d.py kaykit   sets up free CC0 stand-in models; docs/3d.md explains how to add models of your own.")
        return 1
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    problems = 0

    def bad(msg):
        nonlocal problems
        problems += 1
        print("  ! " + msg)

    for cls, d in (man.get("characters") or {}).items():
        print(f"{cls}: {d.get('label', '')}")
        path = ASSETS / d.get("model", "")
        if not d.get("model") or not path.is_file():
            bad(f"model file missing: assets3d/{d.get('model')}")
            continue
        s = summary(path)
        for u in s["uris"]:
            if not (path.parent / u).is_file():
                bad(f"{d['model']} needs {u} next to it")
        names = set(s["nodes"]) | {sanitize(n) for n in s["nodes"]}
        clips = set(s["animations"])
        print(f"  {d['model']}: {len(clips)} clips, {len(s['bones'])} bones, meshes: {', '.join(s['meshes'][:12])}")
        c = d.get("clips", {})
        for slot in SLOTS:
            v = c.get(slot)
            vals = v if isinstance(v, list) else [v] if v else []
            if not vals:
                print(f"    {slot:<12} -  (falls back)")
            for n in vals:
                print(f"    {slot:<12} {n}" + ("" if n in clips else "   <- not in the model"))
                problems += n not in clips
        for n in c.get("attack", []) if isinstance(c.get("attack"), list) else [c.get("attack")] if c.get("attack") else []:
            if n not in clips:
                bad(f"attack clip {n} not in the model")
        for sp, n in (c.get("spells") or {}).items():
            if n not in clips:
                bad(f"spell {sp}: clip {n} not in the model")
        for h in d.get("hide", []):
            if h not in names:
                bad(f"hide: no node named {h}")
        for at in d.get("attach", []):
            if at.get("bone") not in names:
                bad(f"attach: no bone named {at.get('bone')}")
            if not (ASSETS / at.get("model", "")).is_file():
                bad(f"attach: missing assets3d/{at.get('model')}")
        if d.get("texture_override") and not (ASSETS / d["texture_override"]).is_file():
            bad(f"texture_override missing: assets3d/{d['texture_override']}")
        for slot, bone in (d.get("item_bones") or {}).items():
            if bone not in names:
                bad(f"item_bones: no bone named {bone} (for {slot})")
        for r in d.get("materials") or []:
            for k in ("texture", "emissive_texture"):
                if r.get(k) and not (ASSETS / r[k]).is_file():
                    bad(f"materials: missing assets3d/{r[k]}")
    ar = man.get("arena")
    if ar and ar.get("model"):
        p = ASSETS / ar["model"]
        print(f"arena: {ar['model']}" + ("" if p.is_file() else "   <- missing"))
        problems += not p.is_file()
    else:
        print("arena: built-in (set \"arena\": {\"model\": ...} to use an exported one)")
    print("ok" if not problems else f"{problems} problem(s)")
    return 1 if problems else 0


def wow_clips(names: list[str], cls: str) -> dict:
    """Slot -> clip name(s) for a wow.export model, from WOW_CLIPS (variation 0 first; attacks keep every
    variation so consecutive swings differ)."""
    by_base: dict[str, list[tuple[int, str]]] = {}
    for n in names:
        m = _WOW_NAME.match(n)
        if m:
            by_base.setdefault(m["base"], []).append((int(m["var"]), n))
    for v in by_base.values():
        v.sort()
    first = lambda cands: next((by_base[c][0][1] for c in cands if c in by_base), None)   # noqa: E731
    want = {**WOW_CLIPS["common"], **WOW_CLIPS.get(cls, WOW_CLIPS["warrior"])}
    clips: dict = {}
    for slot, cands in want.items():
        if slot == "spells":
            spells = {k: first(c) for k, c in cands.items()}
            clips["spells"] = {k: v for k, v in spells.items() if v}
        elif slot == "attack":
            base = next((c for c in cands if c in by_base), None)
            if base:
                clips["attack"] = [n for _, n in by_base[base]]
        elif first(cands):
            clips[slot] = first(cands)
    return clips


def cmd_wow(model: str, cls: str, label: str | None, yaw: float, scale: float) -> int:
    path = Path(model).resolve()
    try:
        rel = path.relative_to(ASSETS.resolve()).as_posix()
    except ValueError:
        print(f"{model} must be inside {ASSETS} (copy it in first)")
        return 1
    s = summary(path)
    if not s["animations"]:
        print(f"{rel} has no animations: export it again with its animations")
        return 1
    bones = set(s["nodes"])
    entry = {"label": f"{label or cls} (wow.export: {rel})", "model": rel, "scale": scale, "yaw_deg": yaw,
             "hide": [], "attach": [], "stun_hold": None,   # WoW's Stun clip is a loop: no need to hold a frame
             "hand_bone": next((b for b in ("bone_SpellHandR", "bone_HandR") if b in bones), None),
             "ambient": 0.35,   # WoW textures are painted for strong ambient light
             "materials": [{"match": "eyereflect", "blend": "add", "opacity": 0.35},   # eye glints
                           {"match": "glow", "blend": "add"},                         # weapon glows
                           {"match": "_Eyes", "blend": "cutout"}],
             "item_offsets": {},   # slot -> [x, y, z] yards, if a helm, shoulder or weapon sits off its bone
             "clips": wow_clips(s["animations"], cls)}
    man = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"characters": {}, "arena": None}
    chars = man.setdefault("characters", {})
    old = chars.get(cls)
    if old and old.get("model") != rel:   # keep the previous entry, to switch back by hand
        man.setdefault("alternatives", {})[f"{cls}: {old.get('label', old.get('model'))}"] = old
    chars[cls] = entry
    if all("wow.export" in c.get("label", "") for c in chars.values()):
        man["source"] = "World of Warcraft models exported from your own client with wow.export (local only)"
    MANIFEST.write_text(json.dumps(man, indent=2) + "\n", encoding="utf-8")
    print(f"{cls}: {rel}")
    for k, v in entry["clips"].items():
        print(f"  {k:<12} {v}")
    print(f"wrote {MANIFEST.relative_to(REPO)}")
    return 0


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "RL_Duel-assets3d/1"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def orc_tint(src: Path, dst: Path):
    """Green-grey orc skin on the KayKit Barbarian: the skin swatches sit in the texture's top-left
    128x256 block (of 1024x1024); keep each pixel's brightness, change hue and saturation."""
    from PIL import Image   # Pillow
    im = Image.open(src).convert("RGBA")
    w, h = im.size
    px = im.load()
    for y in range(h * 256 // 1024):
        for x in range(w * 128 // 1024):
            r, g, b, a = px[x, y]
            v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)[2]
            R, G, B = colorsys.hsv_to_rgb(0.27, 0.48, v * 0.78)
            px[x, y] = (round(R * 255), round(G * 255), round(B * 255), a)
    im.save(dst)


def cmd_kaykit(force: bool) -> int:
    out = ASSETS / "kaykit"
    out.mkdir(parents=True, exist_ok=True)
    for key, (url, prefix, files) in KAYKIT.items():
        if all((out / Path(f).name).exists() for f in files if not f.startswith("LICENSE")) and not force:
            print(f"{key}: already present")
            continue
        print(f"downloading {url} ...")
        zf = zipfile.ZipFile(io.BytesIO(_download(url)))
        for f in files:
            name = f"LICENSE_{key}.txt" if f.startswith("LICENSE") else Path(f).name
            (out / name).write_bytes(zf.read(prefix + f))
            print(f"  assets3d/kaykit/{name}")
    man = json.loads(json.dumps(KAYKIT_MANIFEST))
    try:
        orc_tint(out / "barbarian_texture.png", out / "barbarian_texture_orc.png")
        print("  assets3d/kaykit/barbarian_texture_orc.png (orc skin tint)")
    except ImportError:
        print("  (Pillow is not installed: the warrior keeps the original skin colour)")
        man["characters"]["warrior"].pop("texture_override")
    if MANIFEST.exists() and not force:
        print(f"kept the existing {MANIFEST.relative_to(REPO)} (--force replaces it with the KayKit one)")
    else:
        MANIFEST.write_text(json.dumps(man, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {MANIFEST.relative_to(REPO)}")
    return cmd_check()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("check", help="check assets3d/manifest.json against the files")
    p = sub.add_parser("info", help="list a model's animations, bones and meshes")
    p.add_argument("files", nargs="+")
    p = sub.add_parser("kaykit", help="download the free CC0 KayKit stand-in models")
    p.add_argument("--force", action="store_true", help="re-download and overwrite manifest.json")
    p = sub.add_parser("model", aliases=["wow"], help="use a glTF/GLB character of your own (with animations) for a class")
    p.add_argument("model", help="the .glb/.gltf, inside assets3d/")
    p.add_argument("--class", dest="cls", required=True, help="the unit class it plays: warrior, mage, ...")
    p.add_argument("--label", help="a short description, e.g. 'orc warrior'")
    p.add_argument("--yaw", type=float, default=0.0, help="degrees; wow.export models face +X, so 0")
    p.add_argument("--scale", type=float, default=1.0, help="WoW units are yards already")
    a = ap.parse_args()
    if a.cmd == "info":
        return cmd_info(a.files)
    if a.cmd == "kaykit":
        return cmd_kaykit(a.force)
    if a.cmd in ("model", "wow"):
        return cmd_wow(a.model, a.cls, a.label, a.yaw, a.scale)
    return cmd_check()


if __name__ == "__main__":
    sys.exit(main())
