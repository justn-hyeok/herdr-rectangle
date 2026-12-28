import copy
import json
from itertools import permutations
from random import Random
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mods.rectangle import rectangle as r

tab = "tb" + "a" * 32
panes = [dict(type="block", id="p" + str(i), content={"terminal": "t" + str(i)}, title="private")
         for i in range(1, 7)]
panes[0]["size"] = {"weight": 0.32}
original = dict(id=tab, type="column", children=[
    dict(id="s0", type="row", children=panes[:3]), *panes[3:]])
doc = {"version": 8, "value": {"spaces": [{"tabs": [
    {"id": tab, "root": copy.deepcopy(original)}, {"id": "other", "root": {}}]}]}}
slot = doc["value"]["spaces"][0]["tabs"][0]


def rpc(method, **params):
    if method == "doc.get":
        return copy.deepcopy(doc)
    assert method == "doc.set" and params["version"] == doc["version"]
    assert params["value"]["spaces"][0]["tabs"][1] == {"id": "other", "root": {}}
    if fail:
        raise r.Refused("conflict")
    slot.update(params["value"]["spaces"][0]["tabs"][0])
    doc["version"] += 1


def reject(mode):
    old = copy.deepcopy(doc)
    try:
        r.apply(mode, tab, "p2")
    except r.Refused:
        assert old == doc
    else:
        raise AssertionError("Expected rejection")


# Verify global optimality against exhaustive permutations of small, tie-prone cost tables.
rng = Random(20261215)
for n in range(2, 7):
    for _ in range(10):
        cost = [[rng.randrange(20) for _ in range(n)] for _ in range(n)]
        selected = r.assignment(cost)
        assert sorted(selected) == list(range(n))
        assert sum(cost[i][j] for j, i in enumerate(selected)) == min(
            sum(cost[i][j] for j, i in enumerate(order)) for order in permutations(range(n)))
assert r.assignment([[1, 1], [1, 1]]) == [0, 1]

def layout(mode, order, focus, aspect):
    blocks = {key: dict(type="block", id=key) for key in order}
    return r.arrange(mode, "tab", focus, blocks, aspect)


# Tiny differences in equal column widths must not flip the order in a band.
for start, end, aspect in [("equal", "cols2", 16/9), ("rows", "rows2", 9/16)]:
    order = list("abcdef")
    current = layout(start, order, "a", aspect)
    slots = layout(end, order, "a", aspect)
    placed = r.place(current, slots, end, "a", order, aspect)
    assert list(r.centers(placed, aspect)) == order

# With two columns of four panes, expanding A used to invert two rows.
aspect = 16/9
current = layout("cols2", "abcdefgh", "a", aspect)
before = r.centers(current, aspect)
slots = layout("left", before, "a", aspect)
placed = r.place(current, slots, "left", "a", list(before), aspect)
after = r.centers(placed, aspect)
assert after["a"][0] == 0.25
for i in "bcdefgh":
    for j in "bcdefgh":
        for axis in (0, 1):
            assert (before[i][axis] - before[j][axis]) * (after[i][axis] - after[j][axis]) >= -1e-10

# Enlarging C on the right used to send D over half the tab height.
aspect = 9/16
current = layout("center", "abcd", "a", aspect)
before = r.centers(current, aspect)
slots = layout("main-right", before, "c", aspect)
placed = r.place(current, slots, "main-right", "c", list(before), aspect)
after = r.centers(placed, aspect)
assert list(after) == list("bdac")
assert max(sum((x-y)**2 for x, y in zip(before[k], after[k])) for k in "abd") < 0.4**2


with TemporaryDirectory() as temp, patch.object(r, "rpc", rpc), patch.object(r.subprocess, "Popen"):
    r.DATA = Path(temp)
    fail = False
    def pane_order(root):
        blocks = {}
        r.structure(root, blocks)
        return list(blocks)

    # A rejected write must leave both stacks intact, and a no-op must preserve redo.
    reject("undo")
    reject("redo")
    r.apply("equal", tab, "p2")
    first = copy.deepcopy(slot["root"])
    r.apply("grid", tab, "p2")
    second = copy.deepcopy(slot["root"])
    fail = True
    reject("undo")
    fail = False
    r.apply("undo", tab, "p2")
    assert slot["root"] == first
    r.apply("equal", tab, "p2")
    r.apply("undo", tab, "p2")
    assert slot["root"] == original
    reject("undo")
    r.apply("redo", tab, "p2")
    assert slot["root"] == first
    fail = True
    reject("redo")
    fail = False
    r.apply("redo", tab, "p2")
    assert slot["root"] == second
    reject("redo")
    r.apply("undo", tab, "p2")
    r.apply("left", tab, "p2")
    reject("redo")
    slot["root"]["children"].reverse()
    reject("undo")
    slot["root"]["children"].reverse()
    r.apply("restore", tab, "p2")
    assert slot["root"] == original
    reject("undo")
    reject("redo")

    with patch.object(r, "HISTORY_LIMIT", 2):
        for mode in ("left", "right", "grid", "undo", "undo"):
            r.apply(mode, tab, "p2")
        reject("undo")
        r.apply("restore", tab, "p2")
        assert slot["root"] == original
        reject("redo")

    # Same 2x2 screen, opposite traversal: no pane may jump across the diagonal.
    four = copy.deepcopy(panes[:4])
    four[0].pop("size")
    columns = dict(id=tab, type="row", children=[
        dict(id="s1", type="column", children=four[:2]),
        dict(id="s2", type="column", children=four[2:])])
    slot["root"] = copy.deepcopy(columns)
    r.apply("rows2", tab, "p3")
    assert pane_order(slot["root"]) == ["p1", "p3", "p2", "p4"]
    assert r.centers(slot["root"], 16/9) == r.centers(columns, 16/9)
    version = doc["version"]
    r.apply("grid", tab, "p1")
    assert doc["version"] == version
    r.apply("restore", tab, "p1")
    assert slot["root"] == columns

    # Resizing a compatible tree must preserve its split IDs and order.
    r.apply("cols2", tab, "p4")
    assert [s["id"] for s in slot["root"]["children"]] == ["s1", "s2"]
    assert pane_order(slot["root"]) == pane_order(columns)
    r.apply("mix-2-left-60-rows", tab, "p1")
    assert [s["id"] for s in slot["root"]["children"]] == ["s1", "s2"]
    assert pane_order(slot["root"]) == pane_order(columns)
    assert slot["root"]["children"][0]["size"] == {"weight": 0.6}
    r.apply("mix-2-left-60-rows", tab, "p4")
    assert pane_order(slot["root"])[:2] == ["p4", "p1"]
    r.apply("restore", tab, "p4")
    assert slot["root"] == columns

    # When a corner is pinned, the remaining panes take the cheapest available slots.
    r.apply("corner-up-left", tab, "p4")
    moved = slot["root"]
    assert pane_order(moved)[0] == "p4"
    for aspect in (16/9, 9/16):
        a, b = r.centers(columns, aspect), r.centers(moved, aspect)
        def movement(order):
            return sum((a[src][0] - b[dst][0]) ** 2 + (a[src][1] - b[dst][1]) ** 2
                       for src, dst in zip(order, b))
        assert movement(b) == min(movement(("p4", *order)) for order in permutations(["p1", "p2", "p3"]))
    r.apply("restore", tab, "p4")

    pair = dict(id=tab, type="row", children=copy.deepcopy(four[:2]))
    pair["children"][0]["size"] = {"weight": 3}
    assert r.centers(pair, 1)["p1"] == (0.375, 0.5)
    pair["children"][0]["size"] = {"px": 300}
    assert r.centers(pair, 1)["p1"] == (0.25, 0.5)
    pair["children"][1]["size"] = {"px": 100}
    assert r.centers(pair, 1)["p1"] == (0.375, 0.5)
    slot["root"] = copy.deepcopy(original)
    reject("restore")
    for mode in ("grid", "mix-2-right-65-rows3", "corner-down-right", "corner-down-left"):
        r.apply(mode, tab, "p2")
        old = copy.deepcopy(doc)
        shape = r.structure(slot["root"], {})
        reordered = copy.deepcopy(shape)
        reordered["children"].reverse()
        assert not r.same_layout(shape, reordered)
        resized = copy.deepcopy(shape)
        resized["children"][0]["size"]["weight"] = 0.1
        assert not r.same_layout(shape, resized)
        with patch.object(r, "save") as save:
            r.apply(mode, tab, "p2")
            save.assert_not_called()
        assert old == doc
        r.apply("restore", tab, "p2")
        assert slot["root"] == original
    r.apply("corner-down-right", tab, "p2")
    version = doc["version"]
    r.apply("corner-down-right", tab, "p2", 9/16)
    assert doc["version"] == version + 1
    r.apply("corner-down-right", tab, "p3", 9/16)
    assert doc["version"] == version + 2
    r.apply("restore", tab, "p2")
    assert slot["root"] == original
    r.apply("corner-down-left", tab, "p2")
    slot["root"]["children"][0]["children"].reverse()
    manual = copy.deepcopy(slot["root"])
    reject("restore")
    r.apply("corner-down-left", tab, "p2")
    assert slot["root"] != manual
    backup = next(r.DATA.glob("*.json"))
    legacy = json.loads(backup.read_text())
    del legacy["intent"]
    r.save(backup, legacy)
    r.apply("restore", tab, "p2")
    assert slot["root"] == manual
    slot["root"] = copy.deepcopy(original)
    for mode in ["grid", "equal", "left", "right", "up", "down", "main"]:
        r.apply(mode, tab, "p2")
        root = slot["root"]
        leaves = {}
        r.structure(root, leaves)
        assert sorted(leaves) == [p["id"] for p in panes]
        assert all("size" not in p and p["title"] == "private" for p in leaves.values())
        assert root["id"] == tab
        children = root["children"]
        assert abs(sum(c["size"]["weight"] for c in children) - 1) < 1e-9
        if mode == "grid":
            assert [len(row["children"]) for row in children] == [3, 3]
        elif mode == "equal":
            assert len(children) == 6
        else:
            assert root["type"] == ("column" if mode in ("up", "down") else "row")
            assert children[int(mode in ("right", "down"))]["id"] == "p2"
            assert children[0]["size"]["weight"] == (2/3 if mode == "main" else 0.5)
        saved = next(r.DATA.glob("*.json")).read_text()
        assert "private" not in saved and "content" not in saved
    fail = True
    reject("grid")
    reject("restore")
    fail = False
    lead = slot["root"]["children"][0]
    lead["title"] = "renamed"
    lead["content"]["terminal"] = "t99"
    lead["size"]["weight"] = 0.2
    reject("restore")
    lead["size"]["weight"] = 2/3
    r.apply("restore", tab, "p2")
    panes[1].update(title="renamed", content={"terminal": "t99"})
    assert slot["root"] == original
    reject("restore")
    for bad in [dict(content={"mod":"test"}), dict(id="p2"), dict(content={"terminal":"t99"})]:
        slot["root"] = copy.deepcopy(original)
        slot["root"]["children"][1].update(bad)
        reject("main")

    def verify(node):
        if node["type"] != "block":
            children = node["children"]
            assert len(children) >= 2
            assert abs(sum(c["size"]["weight"] for c in children) - 1) < 1e-9
            for child in children:
                verify(child)

    expected = {4: [2, 2], 5: [3, 2], 6: [3, 3], 7: [3, 2, 2], 8: [3, 3, 2], 10: [4, 3, 3]}
    for count in range(2, 21):
        original = dict(id=tab, type="column", children=[
            dict(id=f"p{i}", type="block", content={"terminal": f"t{i}"}) for i in range(1, count+1)])
        slot["root"] = copy.deepcopy(original)
        if count == 2:
            reject("mix-2-left-60-equal")
            reject("mix-1-left-60-rows")
        if count <= 4:
            reject("mix-2-left-60-cols2")
        for mode in sorted(r.MODES - {"restore"}):
            if ((mode in r.FIXED and count <= int(mode[-1])) or
                    (count < 3 and mode.startswith(("center", "corner", "duo")))):
                reject(mode)
                continue
            before = {}
            r.structure(slot["root"], before)
            order = list(before)
            r.apply(mode, tab, "p2", str(16/9))
            root = slot["root"]
            verify(root)
            leaves = {}
            r.structure(root, leaves)
            assert set(leaves) == {c["id"] for c in original["children"]}
            children = root["children"]
            if mode == "grid" and count >= 4:
                sizes = [len(c["children"]) for c in children]
                assert min(sizes) >= 2 and max(sizes) - min(sizes) <= 1
                if count in expected:
                    assert sizes == expected[count]
            elif mode in r.CORNERS:
                assert root["type"] == "column" and len(children) == 2
                row = children[int("-down-" in mode)]
                assert row["type"] == "row" and row["size"]["weight"] == 0.5
                selected = row["children"][int(mode.endswith("-right"))]
                assert selected["id"] == "p2" and selected["size"]["weight"] == 0.5
                if count == 4:
                    assert all(len(row["children"]) == 2 for row in children)
            elif mode.startswith("center"):
                assert root["type"] == ("row" if mode == "center" else "column")
                assert children[1]["id"] == "p2"
                assert [c["size"]["weight"] for c in children] == [0.25, 0.5, 0.25]
            elif mode in r.FIXED:
                assert root["type"] == ("row" if mode.startswith("cols") else "column")
                assert len(children) == int(mode[-1])
                sizes = [len(c.get("children", [c])) for c in children]
                assert max(sizes) - min(sizes) <= 1
            elif mode in ("rows", "equal"):
                assert len(children) == count and root["type"] == ("row" if mode == "equal" else "column")
            elif mode != "grid":
                direction = mode.split("-")[-1]
                assert root["type"] == ("column" if direction in ("up", "down") else "row")
                selected = children[int(direction in ("right", "down"))]
                if mode.startswith("duo"):
                    assert selected["type"] == ("row" if root["type"] == "column" else "column")
                    following = order[(order.index("p2") + 1) % count]
                    assert [c["id"] for c in selected["children"]] == ["p2", following]
                else:
                    assert selected["id"] == "p2"
                weight = {"main": 2/3, "duo": 2/3, "third": 1/3, "sixty": 0.6}.get(mode.split("-")[0], 0.5)
                assert selected["size"]["weight"] == weight
        r.apply("grid", tab, "p2", 9/16)
        verify(slot["root"])
        if count in (5, 6, 7, 8, 10):
            assert slot["root"]["type"] == "row" and len(slot["root"]["children"]) < expected[count][0]
        r.apply("restore", tab, "p2")
        assert slot["root"] == original
    reject("bogus")
    for invalid in ("mix-3-up-60-rows", "mix-1-left-63-equal", "mix-1-right-20-rows",
                    "mix-2-down-75-cols7", "mix-1-up-50-rows2-extra"):
        reject(invalid)
    r.apply("mix-2-right-65-rows3", tab, "p20")
    rest, lead = slot["root"]["children"]
    assert lead["size"]["weight"] == 0.65 and rest["size"]["weight"] == 0.35
    assert [c["id"] for c in lead["children"]] == ["p20", "p1"]
    assert [len(c["children"]) for c in rest["children"]] == [6, 6, 6]
    r.apply("restore", tab, "p20")
    assert slot["root"] == original
    r.apply("duo-down", tab, "p20")
    assert [b["id"] for b in slot["root"]["children"][1]["children"]] == ["p20", "p1"]
    r.apply("restore", tab, "p20")
    assert slot["root"] == original
# Exercise the real pipe and child cleanup, including a stalled partial line.
with TemporaryDirectory() as temp:
    r.DATA = Path(temp)
    helper = r.DATA / "hc"
    helper.write_text(f"#!{sys.executable}\n" + """import json, signal, sys
get = json.loads(sys.stdin.readline())
assert get['method'] == 'doc.get'
print(json.dumps({'id': get['id'], 'result': """ + repr(doc) + """}), flush=True)
put = json.loads(sys.stdin.readline())
assert put['method'] == 'doc.set' and put['params']['version'] == """ + str(doc["version"]) + """
print(json.dumps({'id': put['id'], 'error': {'data': {'kind': 'conflict'}}}), flush=True)
signal.pause()
""")
    helper.chmod(0o700)
    children = []
    popen = subprocess.Popen

    def launch(*args, **kwargs):
        children.append(popen(*args, **kwargs))
        return children[-1]

    with patch.object(r.shutil, "which", return_value=str(helper)), patch.object(subprocess, "Popen", launch):
        try:
            r.apply("grid", tab, "p2")
        except r.Refused as error:
            assert "changed elsewhere" in str(error)
        else:
            raise AssertionError("Expected conflict")
        assert len(children) == 1 and children[0].returncode is not None
        assert not list(r.DATA.glob("*.json"))
        for failure, expected in [("pass", ValueError), ("print('{', end='', flush=True); signal.pause()", TimeoutError)]:
            helper.write_text(f"#!{sys.executable}\nimport signal, sys\nsys.stdin.readline()\n" + failure)
            with patch.object(r.signal, "alarm", lambda n: r.signal.setitimer(r.signal.ITIMER_REAL, n / 20)):
                try:
                    r.apply("grid", tab, "p2")
                except expected:
                    pass
                else:
                    raise AssertionError("Expected broken pipe or timeout")
            assert children[-1].returncode is not None
print("Rectangle offline tests passed")

# Selected panes are only changed when they form one existing layout subtree.
def check_selected_layout_guards():
    import copy
    tab = "tb" + "a" * 32
    block = lambda key: {"id": key, "type": "block", "content": {"terminal": "t" + key[-1]}}
    current = {"id": tab, "type": "row", "children": [
        {"id": "left", "type": "column", "children": [block("p1"), block("p2")]},
        block("p3"),
    ]}
    leaves = {}
    from mods.rectangle import rectangle as rectangle_module
    # The source-level guard is exercised without hc by checking subtree discovery.
    assert rectangle_module.selected_subtree(current, {"p1", "p2"})["id"] == "left"
    assert rectangle_module.selected_subtree(current, {"p1", "p3"}) is None
    changed = rectangle_module.replace_subtree(current, "left", {"id": "left", "type": "row", "children": [block("p2"), block("p1")]})
    assert changed["children"][1]["id"] == "p3"
    assert [child["id"] for child in changed["children"][0]["children"]] == ["p2", "p1"]

    flat = {"id": tab, "type": "row", "children": [
        dict(id="p1", type="block", content={"terminal": "t1"}, size={"weight": 0.2}),
        dict(id="p2", type="block", content={"terminal": "t2"}, size={"weight": 0.3}),
        dict(id="p3", type="block", content={"terminal": "t3"}, size={"weight": 0.5}),
    ]}
    region = rectangle_module.selected_region(flat, {"p1", "p2"})
    assert region["parent"] is flat and (region["start"], region["end"]) == (0, 1)
    local = {key: {"type": "block", "id": key} for key in ("p1", "p2")}
    slots = rectangle_module.arrange("equal", region["node"]["id"], "p1", local, 1.0)
    placed = rectangle_module.place(region["node"], slots, "equal", "p1", ["p1", "p2"], 1.0)
    result = rectangle_module.replace_region(flat, region, placed)
    rectangle_module.preserve_unselected(flat, result, {"p1", "p2"}, 1.0)
    assert len(result["children"]) == 3 and all(child["type"] == "block" for child in result["children"])
    assert rectangle_module.bounds(result, 1.0)["p3"] == rectangle_module.bounds(flat, 1.0)["p3"]
    assert rectangle_module.selected_region(flat, {"p1", "p3"}) is None
    nested = {"id": tab, "type": "row", "children": [
        {"id": "left", "type": "column", "children": [block("p1"), block("p2")]}, block("p3")
    ]}
    assert rectangle_module.selected_region(nested, {"p1", "p3"}) is None

check_selected_layout_guards()
