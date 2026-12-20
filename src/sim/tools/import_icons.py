"""Copy your own spell and class icons into the local icons/ folder, for the dashboard and the replay viewers.

This repository contains and distributes no game artwork. If you have icon images on your own computer, this copies
the ones the ruleset uses into icons/, which is gitignored and never committed. The repository only stores icon
*names* (identifiers such as "spell_frost_frostbolt02", next to the spell ids in data/rules/). The viewers show
icons/<name>.jpg|.png|.webp wherever it exists and plain text otherwise, so the files can also be put there by hand.

  python tools/import_icons.py --list                           # the icon names the ruleset uses, one file each
  python tools/import_icons.py --from-dir D:\\my_icons           # copy <name>.jpg/.png/.webp found anywhere below it
  python tools/import_icons.py --from-dir D:\\my_icons --force   # ... and replace icons that already exist
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from duelgym import ruleset  # noqa: E402

ICONS = REPO / "icons"
EXTS = (".jpg", ".png", ".webp")
_NAME = re.compile(r"^[a-z0-9_]+$")


def icon_names(rules: str = "wotlk335") -> list[str]:
    """Every icon name in the compiled ruleset: spells, visible auras and classes."""
    _, man, _ = ruleset.compile_ruleset(rules)
    return sorted({e["icon"] for e in man.spells + man.auras + man.classes if e.get("icon")})


def present(name: str, dest: Path = ICONS) -> bool:
    return any((dest / f"{name}{ext}").is_file() for ext in EXTS)


def _image_ext(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _save(dest: Path, name: str, data: bytes):
    """Write <name>.<real image type> atomically and drop copies with another extension."""
    ext = _image_ext(data)
    if ext is None:
        raise ValueError("not a JPEG, PNG or WebP image")
    path = dest / f"{name}{ext}"
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    for other in EXTS:
        if other != ext:
            (dest / f"{name}{other}").unlink(missing_ok=True)


def fill(names, from_dir: Path, dest: Path = ICONS, force: bool = False) -> dict:
    """Copy the missing icons from anywhere below from_dir into dest.
    Returns {"copied": [...], "present": [...], "failed": {name: why}}."""
    dest.mkdir(parents=True, exist_ok=True)
    index = {}   # case-insensitive: icon files are often named like Spell_Frost_FrostBolt02.png
    for p in Path(from_dir).rglob("*"):
        if p.suffix.lower() in EXTS and p.is_file():
            index.setdefault(p.name.lower(), p)
    out = {"copied": [], "present": [], "failed": {}}
    for name in names:
        if not _NAME.match(name):
            out["failed"][name] = "invalid icon name"
            continue
        if not force and present(name, dest):
            out["present"].append(name)
            continue
        src = next((index[name + ext] for ext in EXTS if name + ext in index), None)
        if src is None:
            out["failed"][name] = f"no {name}.jpg/.png/.webp below {from_dir}"
            continue
        try:
            _save(dest, name, src.read_bytes())
            out["copied"].append(name)
        except (OSError, ValueError) as e:
            out["failed"][name] = str(e)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--list", action="store_true", help="print the icon names the ruleset uses")
    what.add_argument("--from-dir", type=Path, help="copy <name>.jpg/.png/.webp from this folder (searched recursively)")
    ap.add_argument("--force", action="store_true", help="replace icons that already exist")
    args = ap.parse_args()

    names = icon_names()
    if args.list:
        for name in names:
            print(name if present(name) else f"{name}  (missing)")
        print(f"{len(names)} icon names; {sum(map(present, names))} present in {ICONS}", file=sys.stderr)
        return 0
    if not args.from_dir.is_dir():
        ap.error(f"--from-dir {args.from_dir}: not a folder")
    res = fill(names, args.from_dir, ICONS, args.force)
    print(f"{ICONS}: {len(names)} icons in the ruleset; copied {len(res['copied'])}, "
          f"already present {len(res['present'])}, not found {len(res['failed'])}")
    for name, why in res["failed"].items():
        print(f"  {name}: {why}")
    print("icons/ is gitignored: the images stay on this machine and are never part of the repository.")
    return 1 if res["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
