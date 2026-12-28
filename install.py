"""Install Herdr Rectangle into a compatible Herdr T3 home."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from stat import S_IMODE
from tempfile import NamedTemporaryFile

SOURCE = Path(__file__).resolve().parent
LAYOUT = "layouts/herdr-t3.json"
KEYS = "keys.json"
SECTION = "layout:herdr-t3"
BACKUP = ".herdr-rectangle-backup"
MANIFEST = BACKUP + "/manifest.json"
UPSTREAM = {
    "mods/t3-menu/popup-menu.js": "a690a4658971f6bb1a3e3bb3af5c6315291268c5c2fff7deaebd50260cc6bce5",
    "mods/t3-menu/mod.json": "3dd8dd8a128884692bad59ba782fad34ad81ad0847f591a97971f903a99335e5",
    "mods/t3-menu/main.js": "ba3183bd22ed087efa6a04cdd1f8ab6bd32ce1bff40f20cde77341ba71551f19",
    "mods/t3-pane/main.js": "72becb95b7af55fca562bf0e808d3613e7cd4391c1aa4014d9dceffdb9818d67",
    "mods/t3-pane/mod.json": "c7fbc39109c1a7e1267583e770680bcad43f127e5576996d030c6b4c17365cf3",
}
RUNTIME = ("mods/rectangle/rectangle.py", "mods/rectangle/main.js", "mods/rectangle/mod.json",
           "mods/t3-menu/rectangles.js", "mods/t3-pane/selection.js", *UPSTREAM)
ORIGINALS = {name: BACKUP + "/" + Path(name).name for name in (*UPSTREAM, LAYOUT, KEYS)}
# Both T3 modules use main.js and mod.json. Keep backup paths distinct.
ORIGINALS["mods/t3-pane/main.js"] = BACKUP + "/t3-pane-main.js"
ORIGINALS["mods/t3-pane/mod.json"] = BACKUP + "/t3-pane-mod.json"
BLOCK = {"id": "rectangle-keys", "content": {"mod": "rectangle", "props": {"part": "keys"}},
         "edge": "bottom", "align": "start"}
KEYMAP = {"ctrl-alt-" + key: "rectangle." + mode for key, mode in {
    "left": "left", "right": "right", "up": "up", "down": "down",
    "m": "main", "e": "equal", "g": "grid", "backspace": "restore",
}.items()}


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys. Resolve them before installing.")
    return result


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def read(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Expected a regular file: {path}")
    return path.read_bytes() if path.exists() else None


def replace(path, content, mode):
    if content is None:
        path.unlink()
        return
    with NamedTemporaryFile(dir=path.parent, prefix=".rectangle-", delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(content)
            file.flush()
            os.fchmod(file.fileno(), mode)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def commit(home, before, changes):
    written = []
    created = []
    try:
        for name, content in changes.items():
            path = home / name
            if before[name] == content:
                continue
            if not path.parent.exists():
                path.parent.mkdir(mode=0o700)
                created.append(path.parent)
            if read(path) != before[name]:
                raise ValueError(f"Concurrent edit to {name}")
            mode = S_IMODE(path.stat().st_mode) if path.exists() else 0o600
            replace(path, content, mode)
            written.append((name, mode))
    except BaseException:
        for name, mode in reversed(written):
            if read(home / name) == changes[name]:
                replace(home / name, before[name], mode)
        for directory in reversed(created):
            if not any(directory.iterdir()):
                directory.rmdir()
        raise


def reserved(obj):
    if isinstance(obj, dict):
        return obj.get("id") == BLOCK["id"] or obj.get("mod") == "rectangle" or any(map(reserved, obj.values()))
    return isinstance(obj, list) and any(map(reserved, obj))


def source(name, language):
    text = (SOURCE / name).read_bytes().decode()
    if language != "en":
        for english, local in json.loads((SOURCE / f"{language}.json").read_bytes()).get(name, {}).items():
            if english not in text:
                raise ValueError(f"{language}.json is out of date: {name}: {english}")
            text = text.replace(english, local)
    return text.encode()


def update(home, uninstall, language):
    for name in ("layouts", "mods", "mods/t3-menu", "mods/t3-pane", "mods/rectangle", BACKUP):
        path = home / name
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f"Expected a directory: {name}")
    before = {name: read(home / name) for name in (*RUNTIME, *ORIGINALS, *ORIGINALS.values(), MANIFEST)}
    active = before[MANIFEST] is not None
    if uninstall and not active:
        return "Nothing installed by this installer."
    if not before[LAYOUT]:
        raise ValueError("Install Herdr T3 first.")
    layout = json.loads(before[LAYOUT], object_pairs_hook=unique)
    keys = json.loads(before[KEYS] if before[KEYS] is not None else b"{}", object_pairs_hook=unique)
    if not isinstance(layout, dict) or not isinstance(layout.get("floating"), list):
        raise ValueError("Missing T3 floating layout.")
    if not isinstance(keys, dict) or not all(isinstance(keys.get(s, {}), dict) for s in (SECTION, "terminal", "global")):
        raise ValueError("Invalid keys.json.")
    section = keys.setdefault(SECTION, {})
    if active:
        state = json.loads(before[MANIFEST], object_pairs_hook=unique)
        if state.get("version") != 1 or not set(state["added"]) <= KEYMAP.keys():
            raise ValueError("Invalid installer manifest.")
        installed = state.get("installed", {})
        original_hashes = state.get("original", {})
        added_runtime = [name for name in RUNTIME if name not in installed]
        for name in RUNTIME:
            if name in installed:
                if before[name] is None or sha256(before[name]).hexdigest() != installed[name]:
                    raise ValueError(f"Installed file changed: {name}. Refusing to overwrite it.")
            elif (sha256(before[name]).hexdigest() if before[name] is not None else None) != UPSTREAM.get(name):
                raise ValueError(f"Unsupported T3 file for upgrade: {name}")
        for name, backup in ORIGINALS.items():
            data = before[backup]
            expected = original_hashes.get(name)
            if expected is None and name not in original_hashes:
                if data is not None:
                    raise ValueError(f"Unexpected backup: {backup}")
                continue
            if (sha256(data).hexdigest() if data is not None else None) != expected:
                raise ValueError(f"Backup changed: {name}")
        if layout["floating"].count(BLOCK) != 1:
            raise ValueError("The Rectangle layout block was removed or changed.")
        layout["floating"].remove(BLOCK)
        if reserved(layout):
            raise ValueError("Another layout block references Rectangle.")
        if not uninstall:
            if not added_runtime and any(before[name] != source(name, language) for name in RUNTIME):
                raise ValueError("Uninstall the previous version first.")
            if not added_runtime:
                return "Herdr Rectangle is already installed."
            payload = {name: source(name, language) for name in RUNTIME}
            changes = {backup: before[name] for name, backup in ORIGINALS.items() if name in added_runtime}
            changes[MANIFEST] = encode({
                "version": 1, "added": state["added"],
                "original": {name: sha256(before[name]).hexdigest() if name in added_runtime else original_hashes[name] for name in ORIGINALS},
                "installed": {name: sha256(data).hexdigest() for name, data in payload.items()},
            })
            changes.update(payload)
            commit(home, before, changes)
            return "Herdr Rectangle upgraded."
        for key in state["added"]:
            if section.get(key) == KEYMAP[key]:
                del section[key]
        originals = {name: before[backup] for name, backup in ORIGINALS.items()}
        if not section and SECTION not in json.loads(originals[KEYS] or b"{}"):
            keys.pop(SECTION)
        changes = {}
        for name, obj in ((KEYS, keys), (LAYOUT, layout)):
            old = originals[name]
            changes[name] = old if json.loads(old or b"{}") == obj else encode(obj)
        changes.update((name, originals.get(name)) for name in reversed(RUNTIME) if name in installed)
        changes.update((name, None) for name in (*ORIGINALS.values(), MANIFEST))
        commit(home, before, changes)
        for directory in (home / BACKUP, home / "mods/rectangle"):
            if not any(directory.iterdir()):
                directory.rmdir()
        return "Herdr Rectangle uninstalled."

    if (home / BACKUP).exists():
        raise ValueError("A previous backup exists without a manifest.")
    mod = home / "mods/rectangle"
    if mod.exists() and any(p.name not in ("gpui-kit.d.ts", "jsconfig.json") for p in mod.iterdir()):
        raise ValueError("An existing Rectangle mod is not owned by this installer.")
    for name in RUNTIME:
        data = before[name]
        if (sha256(data).hexdigest() if data is not None else None) != UPSTREAM.get(name):
            raise ValueError(f"Unsupported or modified T3 installation: {name}")
    if layout.get("terminal_menu") != "t3-menu" or reserved(layout):
        raise ValueError("T3 needs its default terminal menu and no existing Rectangle block.")
    layout["floating"].insert(0, BLOCK)
    occupied = {key for name in (SECTION, "terminal", "global") for key in keys.get(name, {})}
    added = {key: action for key, action in KEYMAP.items() if key not in occupied}
    section.update(added)
    payload = {name: source(name, language) for name in RUNTIME}
    changes = {backup: before[name] for name, backup in ORIGINALS.items()}
    changes[MANIFEST] = encode({
        "version": 1, "added": list(added),
        "original": {name: sha256(before[name]).hexdigest() if before[name] is not None else None for name in ORIGINALS},
        "installed": {name: sha256(data).hexdigest() for name, data in payload.items()},
    })
    changes.update(payload)
    changes.update({LAYOUT: encode(layout), KEYS: encode(keys)})
    commit(home, before, changes)
    skipped = ", ".join(sorted(KEYMAP.keys() - added.keys()))
    return "Herdr Rectangle installed." + (f" Preserved existing shortcuts: {skipped}" if skipped else "")


def run(home, uninstall=False, language="en"):
    # Share T3's update lock. Never remove a lock acquired by another process.
    lock = home / ".herdr-t3-update.lock"
    lock.mkdir()
    try:
        return update(home, uninstall, language)
    finally:
        lock.rmdir()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true", help="Restore T3 and remove the installed Rectangle files.")
    parser.add_argument("--language", choices=("en", "ko"), default="en", help="Menu and message language (default: en).")
    args = parser.parse_args()
    try:
        print(run(Path(os.environ.get("HERDR_APP_HOME") or "~/.config/herdr-app").expanduser(), args.uninstall, args.language))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(1, f"Herdr Rectangle: {error}\n")
