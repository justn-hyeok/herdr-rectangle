"""Exercise the installer in disposable copies of an upstream Herdr T3 checkout."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.dont_write_bytecode = True
import install


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def cli(root, *args, reject=False):
    old = snapshot(root)
    result = subprocess.run([sys.executable, "-B", install.__file__, *args],
                            env=dict(os.environ, HERDR_APP_HOME=str(root)),
                            capture_output=True, text=True)
    assert (result.returncode != 0) == reject, result.stderr
    if reject:
        assert snapshot(root) == old, result.stderr
    return result.stdout


def failure(root, uninstall, destination):
    old = snapshot(root)
    replace = os.replace

    def interrupted(src, dst):
        if dst == root / destination:
            raise OSError("simulated failure")
        replace(src, dst)

    with patch.object(install.os, "replace", interrupted):
        try:
            install.run(root, uninstall)
        except OSError as exc:
            assert str(exc) == "simulated failure"
        else:
            raise AssertionError("Expected a failed write.")
    assert snapshot(root) == old


def check(root, fixture):
    assert len(set(install.ORIGINALS.values())) == len(install.ORIGINALS)
    paths = (install.LAYOUT, install.KEYS, *install.UPSTREAM)
    for name in paths:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fixture / name, root / name)
    layout, keys = root / install.LAYOUT, root / install.KEYS
    original = snapshot(root)
    cli(root, "--uninstall")
    failure(root, False, install.KEYS)
    cli(root)
    installed = snapshot(root)
    cli(root)
    assert installed == snapshot(root)
    for name in install.RUNTIME:
        assert (root / name).read_bytes() == (install.SOURCE / name).read_bytes()
    assert not (root / "mods/t3-menu/check-menu.cjs").exists()
    assert {f.name for f in (root / "mods/rectangle").iterdir()} == {"rectangle.py", "main.js", "mod.json"}
    assert (root / "mods/t3-pane/selection.js").read_bytes() == (install.SOURCE / "mods/t3-pane/selection.js").read_bytes()
    assert (root / install.ORIGINALS["mods/t3-pane/main.js"]).read_bytes() == original[Path("mods/t3-pane/main.js")]
    assert (root / install.ORIGINALS["mods/t3-pane/mod.json"]).read_bytes() == original[Path("mods/t3-pane/mod.json")]
    assert json.loads(layout.read_bytes())["floating"][0] == install.BLOCK
    assert json.loads(keys.read_bytes())[install.SECTION].items() >= install.KEYMAP.items()
    for name, backup in install.ORIGINALS.items():
        assert (root / backup).read_bytes() == original[Path(name)]
    failure(root, True, "mods/t3-menu/popup-menu.js")
    for name in (*install.RUNTIME, *install.ORIGINALS.values()):
        file = root / name
        file.write_bytes(b"local change")
        cli(root, reject=True)
        cli(root, "--uninstall", reject=True)
        file.write_bytes(installed[Path(name)])
    cli(root, "--uninstall")
    cli(root, "--uninstall")
    assert snapshot(root) == original

    cli(root, "--language", "ko")
    for name in install.RUNTIME:
        assert (root / name).read_bytes() == install.source(name, "ko")
    assert "창 배치" in (root / "mods/t3-menu/main.js").read_text(encoding="utf-8")
    cli(root, "--language", "ko")
    cli(root, reject=True)
    cli(root, "--uninstall")
    assert snapshot(root) == original

    for name in install.UPSTREAM:
        file = root / name
        file.write_bytes(b"custom menu")
        cli(root, reject=True)
        file.write_bytes(original[Path(name)])
    extra = root / "mods/t3-menu/rectangles.js"
    extra.write_bytes(b"unrelated")
    cli(root, reject=True)
    extra.unlink()
    mod = root / "mods/rectangle"
    mod.mkdir()
    (mod / "notes.md").touch()
    cli(root, reject=True)
    (mod / "notes.md").unlink()
    mod.rmdir()
    mod.symlink_to(root / "mods/t3-menu", target_is_directory=True)
    cli(root, reject=True)
    mod.unlink()
    layout.write_bytes(b'{"floating":[],"floating":[],"terminal_menu":"t3-menu"}')
    cli(root, reject=True)
    layout.write_bytes(original[Path(install.LAYOUT)])
    values = json.loads(layout.read_bytes())
    values["floating"].append(install.BLOCK)
    layout.write_text(json.dumps(values))
    cli(root, reject=True)
    layout.write_bytes(original[Path(install.LAYOUT)])
    keymap = {install.SECTION: {"ctrl-alt-g": "user.grid"}, "global": {"ctrl-alt-e": "user.editor"}}
    keys.write_text(json.dumps(keymap))
    assert "ctrl-alt-g" in cli(root)
    active = json.loads(keys.read_bytes())
    assert active[install.SECTION]["ctrl-alt-g"] == "user.grid"
    assert "ctrl-alt-e" not in active[install.SECTION]
    active[install.SECTION]["ctrl-alt-m"] = "user.changed"
    keys.write_text(json.dumps(active))
    values = json.loads(layout.read_bytes())
    values["other"] = True
    layout.write_text(json.dumps(values))
    (mod / "jsconfig.json").write_text("{}")
    cli(root, "--uninstall")
    keymap[install.SECTION]["ctrl-alt-m"] = "user.changed"
    assert json.loads(keys.read_bytes()) == keymap
    assert json.loads(layout.read_bytes())["other"]
    assert (mod / "jsconfig.json").read_text() == "{}"
    keys.unlink()
    cli(root)
    cli(root, "--uninstall")
    assert not keys.exists()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="Pristine herdr-t3 checkout")
    with TemporaryDirectory() as temp:
        check(Path(temp), parser.parse_args().fixture)
    print("Installer checks passed")
