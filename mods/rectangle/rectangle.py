import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from tempfile import NamedTemporaryFile
import uuid

DATA = Path(__file__).resolve().parents[2] / "data" / "rectangle"
HISTORY_LIMIT = 20
HISTORY = {"undo", "redo"}
DIRECTIONS = {"left", "right", "up", "down"}
FIXED = {f"{axis}{n}" for axis in ("cols", "rows") for n in range(2, 7)}
CORNERS = {f"corner-{y}-{x}" for y in ("up", "down") for x in ("left", "right")}
MODES = DIRECTIONS | FIXED | CORNERS | {
    "main", "main-right", "main-up", "main-down", "center", "center-band", "equal", "rows", "grid", "restore",
} | {f"{kind}-{d}" for d in DIRECTIONS for kind in ("duo", "third", "sixty")}
CUSTOM = re.compile(r"mix-([12])-(left|right|up|down)-(25|[3-6][05]|70|75)-(equal|rows|(?:cols|rows)[2-6])")
UNSUPPORTED = "This tab isn't supported. Choose a tab with only local terminals."


class Refused(Exception):
    pass


def rpc(method, *, process, **params):
    def expired(*_):
        raise TimeoutError(method)

    seq = 1 if method == "doc.get" else 2
    request = dict(jsonrpc="2.0", id=seq, method=method, params=dict(name="herdr-app", **params))
    # Bound both a blocked write and a partial response on this single-threaded CLI.
    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.alarm(4)
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        reply = json.loads(process.stdout.readline())
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    if reply["id"] != seq:
        raise ValueError("Unexpected reply")
    if "error" in reply:
        if reply["error"].get("data", {}).get("kind") == "conflict":
            raise Refused("The layout changed elsewhere. Try again.")
        raise Refused("Herdr rejected the layout change.")
    return reply["result"]


def structure(node, leaves):
    kind, key = node["type"], node["id"]
    shape = {"type": kind, "id": key}
    if "size" in node:
        size = node["size"]
        if (set(size) not in ({"px"}, {"weight"}) or
                not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in size.values())):
            raise Refused(UNSUPPORTED)
        shape["size"] = size
    if kind == "block":
        if key in leaves or not re.fullmatch(r"t[a-z0-9]+", node["content"].get("terminal", "")):
            raise Refused(UNSUPPORTED)
        leaves[key] = {k: v for k, v in node.items() if k != "size"}
    elif (kind in ("row", "column") and node["children"]
          and not node.keys() - {"id", "type", "children", "size"}):
        shape["children"] = [structure(c, leaves) for c in node["children"]]
    else:
        raise Refused(UNSUPPORTED)
    return shape


def arrange(mode, tab, pane, leaves, aspect=16/9):
    def split(axis, children, weights=None):
        if len(children) == 1:
            return children[0]
        weights = weights or [1] * len(children)
        total = sum(weights)
        for child, weight in zip(children, weights):
            child["size"] = {"weight": weight / total}
        return {"id": "s" + uuid.uuid4().hex, "type": axis, "children": children}

    def bands(items, count, columns):
        outer, inner = ("row", "column") if columns else ("column", "row")
        size, extra = divmod(len(items), count)
        groups = []
        start = 0
        for i in range(count):
            end = start + size + (i < extra)
            groups.append(split(inner, items[start:end]))
            start = end
        return split(outer, groups)

    def grid(items, ratio):
        # Aim for 8:5 terminals, grouping across the shorter axis so the last band stays useful.
        n = len(items)
        columns = ratio < 1
        count = round(math.sqrt(n * (ratio / 1.6 if columns else 1.6 / ratio)))
        count = min(n // 2, max(2 if n >= 5 else 1, count))
        return bands(items, max(1, count), columns)

    def fixed(items, layout):
        if layout in ("equal", "rows"):
            return split("row" if layout == "equal" else "column", items)
        count = int(layout[-1])
        columns = layout.startswith("cols")
        if len(items) <= count:
            unit = "columns" if columns else "rows"
            raise Refused(f"Arranging {count} {unit} needs at least {count + 1} panes.")
        return bands(items, count, columns)

    blocks = list(leaves.values())
    if mode in ("equal", "rows") or mode in FIXED:
        root = fixed(blocks, mode)
    elif mode == "grid":
        root = grid(blocks, aspect)
    else:
        lead = leaves[pane]
        others = [b for b in blocks if b["id"] != pane]
        if len(others) < 2 and mode.startswith(("center", "corner-", "duo-")):
            raise Refused("This layout needs at least 3 panes.")
        if mode.startswith("center"):
            band = mode == "center-band"
            mid = (len(others) + 1) // 2
            ratio = aspect * 4 if band else aspect / 4
            root = split("column" if band else "row",
                         [grid(others[:mid], ratio), lead, grid(others[mid:], ratio)], [1, 2, 1])
        elif mode in CORNERS:
            # For three terminals the far half stays whole. Otherwise fill all four quarters.
            cut = (len(others) + 1) // 3
            near = [lead, grid(others[:cut], aspect)]
            far = others[cut:]
            mid = (len(far) + 1) // 2
            rows = [split("row", near[::-1] if mode.endswith("-right") else near),
                    split("row", [grid(group, aspect) for group in (far[:mid], far[mid:]) if group])]
            root = split("column", rows[::-1] if "-down-" in mode else rows)
        else:
            custom = CUSTOM.fullmatch(mode)
            if custom:
                number, direction, percent, layout = custom.groups()
                remaining = len(blocks) - int(number)
                if remaining < 1 or (remaining == 1 and layout != "equal"):
                    raise Refused("There aren't enough panes for this custom layout.")
                duo = number == "2"
                weights = [int(percent), 100 - int(percent)]
            else:
                direction = mode.split("-")[-1]
                duo = mode.startswith("duo-")
                weights = {"main": [2, 1], "duo": [2, 1], "third": [1, 2],
                           "sixty": [3, 2]}.get(mode.split("-")[0], [1, 1])
            vertical = direction in ("up", "down")
            if duo:
                following = others.pop(blocks.index(lead) % len(others))
                lead = split("row" if vertical else "column", [lead, following])
            share = weights[1] / sum(weights)
            rest = fixed(others, layout) if custom else grid(others, aspect / share if vertical else aspect * share)
            pair = [lead, rest]
            if direction in ("right", "down"):
                pair.reverse()
                weights.reverse()
            root = split("column" if vertical else "row", pair, weights)
    root["id"] = tab
    return root


def resized(current, slots, pinned):
    if current["type"] != slots["type"]:
        return None
    result = dict(slots, id=current["id"])
    if slots["type"] == "block":
        return None if slots["id"] in pinned and slots["id"] != current["id"] else result
    if len(current["children"]) != len(slots["children"]):
        return None
    result["children"] = []
    for before, after in zip(current["children"], slots["children"]):
        child = resized(before, after, pinned)
        if child is None:
            return None
        result["children"].append(child)
    return result


def bounds(tree, aspect):
    positions = {}

    def visit(node, x, y, width, height):
        if node["type"] == "block":
            positions[node["id"]] = (x, y, width, height)
            return
        sizes = [child.get("size", {}) for child in node["children"]]
        # Without absolute tab dimensions, mixed px/weight splits use one share per fixed child.
        unit = "px" if all("px" in size for size in sizes) else "weight"
        weights = [size.get(unit, 1) for size in sizes]
        total = sum(weights)
        for child, weight in zip(node["children"], weights):
            share = weight / total
            if node["type"] == "row":
                visit(child, x, y, width * share, height)
                x += width * share
            else:
                visit(child, x, y, width, height * share)
                y += height * share

    scale = max(1, aspect)
    visit(tree, 0, 0, aspect / scale, 1 / scale)
    return positions


def centers(tree, aspect):
    return {key: (x + w / 2, y + h / 2)
            for key, (x, y, w, h) in bounds(tree, aspect).items()}


def travel(a, b):
    x, y, w, h = a
    u, v, p, q = b
    dx, dy = x - u + (w - p) / 2, y - v + (h - q) / 2
    # Most candidate cells are disjoint. Only compute the intersection
    # for pairs that pass both interval checks.
    shared = 0
    if x < u + p and u < x + w and y < v + q and v < y + h:
        shared = (min(x + w, u + p) - max(x, u)) * (min(y + h, v + q) - max(y, v))
    # Coordinates use the tab's longer edge as one unit. Penalize long
    # jumps more steeply, but allow short moves to avoid stranding a pane.
    distance2 = dx * dx + dy * dy
    jump = distance2 - 0.45 ** 2 if distance2 > 0.45 ** 2 else 0
    stay = 0.025 if distance2 < 1e-20 else 0
    score = distance2 + 0.35 * math.sqrt(distance2) + 1.5 * jump - 0.25 * shared - stay
    return round(score * 10**10)


def assignment(cost):
    """Hungarian minimum-cost matching. Return the source row for each destination column."""
    n = len(cost)
    u, v = [0] * (n + 1), [0] * (n + 1)
    owner, previous = [0] * (n + 1), [0] * (n + 1)
    for row in range(1, n + 1):
        owner[0] = row
        column = 0
        # Store distances before subtracting the common offset. Apply
        # potential updates once, when the augmenting path is complete.
        best = [math.inf] * (n + 1)
        remaining = list(range(1, n + 1))
        visited = []
        offset = 0
        while owner[column]:
            visited.append((column, offset))
            i = owner[column]
            costs = cost[i - 1]
            shift = offset - u[i]
            minimum, next_column = math.inf, 0
            for j in remaining:
                reduced = costs[j - 1] + shift - v[j]
                if reduced < best[j]:
                    best[j], previous[j] = reduced, column
                if best[j] < minimum or (best[j] == minimum and owner[next_column] and not owner[j]):
                    minimum, next_column = best[j], j
            column, offset = next_column, minimum
            if owner[column]:
                remaining.remove(column)
        for j, entered in visited:
            delta = offset - entered
            u[owner[j]] += delta
            v[j] -= delta
        while column:
            owner[column] = owner[previous[column]]
            column = previous[column]
    return [row - 1 for row in owner[1:]]


def stable_assignment(cost, before, after):
    """Compare alternatives only for long jumps or reversed pane order."""
    def points(rects):
        return [(round(x + w / 2, 10), round(y + h / 2, 10)) for x, y, w, h in rects]

    start, end = points(before), points(after)
    n = len(start)

    def reversals(order):
        return sum((start[i][axis] - start[j][axis]) * (end[a][axis] - end[b][axis]) < 0
                   for a, i in enumerate(order) for b, j in enumerate(order[:a]) for axis in (0, 1))

    def metrics(order):
        moves = [math.dist(start[i], end[j]) for j, i in enumerate(order)]
        return (sum(d > 0.5 + 1e-9 for d in moves), reversals(order),
                max(moves, default=0), sum(moves))

    original = assignment(cost)
    best = original
    score = metrics(original)
    jumps, flips, longest, total = score
    if not jumps and not flips:
        return original

    # Tied centers share a rank. Only movable panes participate.
    def ranks(positions):
        columns = list(zip(*positions))
        return [tuple(sum((x > y) - (x < y) for y in column) / n
                      for x, column in zip(point, columns)) for point in positions]

    # The distance score uses 1e10 units and the tie-breaker scales by n cubed.
    scale = 10**10 * n**3

    def candidates():
        if flips:
            old, new = ranks(start), ranks(end)
            yield assignment([[cost[i][j] + round(0.2 * scale * math.dist(u, v)**2)
                               for j, v in enumerate(new)] for i, u in enumerate(old)])
        if jumps:
            yield assignment([[cost[i][j] + (scale if math.dist(u, v) > 0.5 + 1e-9 else 0)
                               for j, v in enumerate(end)] for i, u in enumerate(start)])

    # Prefer fewer jumps, then fewer reversals. Keep stationary panes fixed.
    # Bound extra travel to 2% overall and 2% of the long edge for the worst move.
    for option in candidates():
        if option == original or any(start[i] == end[j] and option[j] != i for j, i in enumerate(original)):
            continue
        result = metrics(option)
        if (result[:2] < score[:2] and result[1] <= flips and result[2] <= longest + 0.02
                and result[3] <= total * 1.02 + 1e-9):
            best, score = option, result
    return best


def place(current, slots, mode, pane, order, aspect):
    pinned = set()
    if mode not in FIXED and mode not in ("grid", "equal", "rows"):
        pinned.add(pane)
        if mode.startswith(("duo-", "mix-2-")):
            pinned.add(order[(order.index(pane) + 1) % len(order)])
    same = resized(current, slots, pinned)
    if same is not None:
        return same

    before = bounds(current, aspect)
    after = bounds(slots, aspect)
    sources = [key for key in before if key not in pinned]
    targets = [key for key in after if key not in pinned]
    # Break symmetric ties by traversal order, independent of floating point noise.
    n = len(sources)
    scale = n**3
    starts = [before[k] for k in sources]
    ends = [after[k] for k in targets]
    cost = [[travel(src, dst) * scale + (i - j) ** 2
             for j, dst in enumerate(ends)] for i, src in enumerate(starts)]
    chosen = stable_assignment(cost, starts, ends)
    assigned = {key: sources[i] for key, i in zip(targets, chosen)}

    def fill(node):
        if node["type"] == "block":
            node["id"] = assigned.get(node["id"], node["id"])
        else:
            for child in node["children"]:
                fill(child)

    fill(slots)
    return slots


def same_layout(a, b, repeat=False):
    # Split IDs are regenerated. Only an unchanged repeat already proved the original pane order.
    if a["type"] != b["type"] or a.get("size") != b.get("size"):
        return False
    if a["type"] == "block":
        return repeat or a["id"] == b["id"]
    left, right = a["children"], b["children"]
    return len(left) == len(right) and all(same_layout(x, y, repeat) for x, y in zip(left, right))


def preserve_unselected(before, after, selected, aspect):
    old = bounds(before, aspect)
    new = bounds(after, aspect)
    for key, rect in old.items():
        if key in selected:
            continue
        other = new.get(key)
        if other is None or any(abs(left - right) > 1e-9 for left, right in zip(rect, other)):
            raise Refused("The selected layout would move an unselected pane. Nothing changed.")


def restore(node, leaves):
    if node["type"] == "block":
        block = leaves.pop(node["id"])
        return dict(block, size=node["size"]) if "size" in node else block
    return dict(node, children=[restore(child, leaves) for child in node["children"]])


def save(path, value):
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        json.dump(value, file)
    os.replace(file.name, path)


def apply(mode, tab_id, pane_id, aspect=16/9, selected=None):
    aspect = float(aspect)
    if not math.isfinite(aspect) or aspect <= 0:
        aspect = 16/9
    if (mode not in MODES and mode not in HISTORY and not CUSTOM.fullmatch(mode)) or not re.fullmatch(r"tb[a-f0-9]{32}", tab_id):
        raise Refused(UNSUPPORTED)
    hc = shutil.which("hc") or str(Path.home() / ".local/bin/hc")
    with subprocess.Popen([hc, "connect"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as process:
        try:
            update(process, mode, tab_id, pane_id, aspect, selected)
        finally:
            process.kill()


def collect_ids(node):
    if node["type"] == "block":
        return {node["id"]}
    result = set()
    for child in node["children"]:
        result.update(collect_ids(child))
    return result


def selected_subtree(node, selected):
    """Return the smallest complete subtree whose leaves are exactly selected IDs."""
    if not selected:
        return None
    if node["type"] == "block":
        return node if {node["id"]} == selected else None
    if collect_ids(node) == selected:
        return node
    for child in node["children"]:
        found = selected_subtree(child, selected)
        if found is not None:
            return found
    return None


def selected_region(node, selected):
    """Return a complete subtree or a contiguous sibling range with one rectangular area."""
    exact = selected_subtree(node, selected)
    if exact is not None:
        return {"node": exact, "parent": None, "start": None, "end": None}

    def find(parent):
        if parent["type"] not in ("row", "column"):
            return None
        children = parent["children"]
        child_ids = [collect_ids(child) for child in children]
        for start in range(len(children)):
            joined = set()
            for end in range(start, len(children)):
                joined.update(child_ids[end])
                if joined == selected and all(child_ids[i] <= selected for i in range(start, end + 1)):
                    region = {key: value for key, value in parent.items() if key != "children"}
                    region["id"] = parent["id"] + ":selected"
                    region["children"] = children[start:end + 1]
                    return {"node": region, "parent": parent, "start": start, "end": end}
                if not joined <= selected:
                    break
        for child in children:
            found = find(child)
            if found is not None:
                return found
        return None

    return find(node)


def rectangle_aspect(tree, target_ids, aspect):
    """Get the actual aspect ratio of a subtree or contiguous sibling range."""
    found = bounds(tree, aspect)
    rects = [found[key] for key in target_ids if key in found]
    if not rects:
        return aspect
    left = min(rect[0] for rect in rects)
    top = min(rect[1] for rect in rects)
    right = max(rect[0] + rect[2] for rect in rects)
    bottom = max(rect[1] + rect[3] for rect in rects)
    return (right - left) / (bottom - top) if bottom > top else aspect


def aggregate_size(parent, start, end):
    """Keep a flat sibling range's exact parent-axis share when it is wrapped."""
    children = parent["children"][start:end + 1]
    explicit = [child.get("size", {}) for child in parent["children"]]
    units = {next(iter(size)) for size in explicit if size}
    if len(units) > 1:
        raise Refused("This selection mixes fixed pixels and weighted panes, so it was left unchanged.")
    unit = next(iter(units), "weight")
    if unit not in ("px", "weight"):
        raise Refused(UNSUPPORTED)
    if unit == "px" and any(not child.get("size") for child in parent["children"]):
        raise Refused("This selection has mixed pane sizes, so it was left unchanged.")
    total = sum(child.get("size", {}).get(unit, 1) for child in children)
    return {unit: total}


def replace_subtree(node, target_id, replacement):
    if node["id"] == target_id:
        result = dict(node)
        result.update({key: value for key, value in replacement.items() if key != "id"})
        return result
    if node["type"] == "block":
        return node
    result = dict(node)
    result["children"] = [replace_subtree(child, target_id, replacement) for child in node["children"]]
    return result


def replace_region(root, region, replacement):
    parent = region["parent"]
    if parent is None:
        return replace_subtree(root, region["node"]["id"], replacement)
    start, end = region["start"], region["end"]
    replacement = dict(replacement)
    total_size = aggregate_size(parent, start, end)
    children = parent["children"]
    if replacement["type"] == parent["type"]:
        unit, total = next(iter(total_size.items()))
        inner = []
        for child in replacement["children"]:
            item = dict(child)
            share = child.get("size", {}).get("weight", 1)
            item["size"] = {unit: total * share}
            inner.append(item)
        rebuilt = children[:start] + inner + children[end + 1:]
    else:
        replacement["size"] = total_size
        rebuilt = children[:start] + [replacement] + children[end + 1:]
    def rebuild(node):
        if node is parent:
            result = dict(node)
            result["children"] = rebuilt
            return result
        if node["type"] == "block":
            return node
        result = dict(node)
        result["children"] = [rebuild(child) for child in node["children"]]
        return result

    return rebuild(root)

def update(process, mode, tab_id, pane_id, aspect, selected=None):
    doc = rpc("doc.get", process=process)
    tabs = [t for s in doc["value"]["spaces"] if not s.get("machine")
            for t in s["tabs"] if t["id"] == tab_id]
    if len(tabs) != 1 or tabs[0]["root"]["id"] != tab_id:
        raise Refused(UNSUPPORTED)
    tab = tabs[0]
    leaves = {}
    current = structure(tab["root"], leaves)
    if pane_id not in leaves or len({b["content"]["terminal"] for b in leaves.values()}) != len(leaves):
        raise Refused(UNSUPPORTED)
    selected = [str(p) for p in (selected or [])]
    if len(leaves) < 2:
        raise Refused("This tab needs at least two terminals. Press ⌘D to split.")
    path = DATA / (tab_id + ".json")
    previous = json.loads(path.read_text()) if path.exists() else None
    unchanged = previous and previous["expected"] == current
    undo = previous.get("undo", []) if unchanged else []
    redo = previous.get("redo", []) if unchanged else []
    snapshot = {"layout": current, "intent": previous.get("intent") if unchanged else None}
    if mode == "restore":
        if not unchanged:
            raise Refused("Nothing was restored: there is no saved layout, or the tab's panes changed.")
        expected = previous["original"]
    elif mode in HISTORY:
        stack = undo if mode == "undo" else redo
        if not stack:
            raise Refused("No matching layout history for this tab.")
        expected = stack[-1]["layout"]
        intent = stack[-1]["intent"]
        if mode == "undo":
            undo, redo = undo[:-1], redo + [snapshot]
        else:
            undo, redo = undo + [snapshot], redo[:-1]
    else:
        if selected:
            if any(p not in leaves for p in selected):
                raise Refused("The selected pane is no longer in this tab. Choose again.")
            if len(selected) < 2:
                raise Refused("Select at least two panes before arranging.")
            selected = [key for key in leaves if key in set(selected)]
            if pane_id not in selected:
                raise Refused("The focused pane is outside the selection. Choose a selected pane.")
            region = selected_region(current, set(selected))
            if region is None or region["node"]["type"] == "block":
                raise Refused("The selected panes do not form one rectangular area. Nothing changed.")
            local = {key: {"type": "block", "id": key} for key in selected}
            lead = pane_id if pane_id in local else selected[0]
            region_node = region["node"]
            local_aspect = rectangle_aspect(current, selected, aspect)
            layout = arrange(mode, region_node["id"], lead, local, local_aspect)
            layout["id"] = region_node["id"]
            expected_local = place(region_node, layout, mode, lead, selected, local_aspect)
            expected = replace_region(current, region, expected_local)
            preserve_unselected(current, expected, set(selected), aspect)
            intent = [mode, pane_id, selected]
        else:
            slots = {key: {"type": "block", "id": key} for key in leaves}
            layout = arrange(mode, tab_id, pane_id, slots, aspect)
            intent = [mode, pane_id]
            if unchanged and previous.get("intent") == intent and same_layout(layout, current, repeat=True):
                return
            expected = place(current, layout, mode, pane_id, list(leaves), aspect)
        if same_layout(expected, current):
            return
        undo, redo = (undo + [snapshot])[-HISTORY_LIMIT:], []
    target = restore(expected, leaves)
    if leaves or target["id"] != tab_id or structure(target, {}) != expected:
        raise Refused(UNSUPPORTED)
    if mode != "restore":
        # Save before writing so a lost reply never loses the original layout.
        save(path, {"original": previous["original"] if unchanged else current,
                    "expected": expected, "intent": intent, "undo": undo, "redo": redo})
    tab["root"] = target
    try:
        rpc("doc.set", process=process, value=doc["value"], version=doc["version"])
    except Refused:
        if mode != "restore":
            if previous:
                save(path, previous)
            else:
                path.unlink()
        raise
    if mode == "restore":
        path.unlink()


if __name__ == "__main__":
    try:
        DATA.mkdir(parents=True, mode=0o700, exist_ok=True)
        with (DATA / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            args = sys.argv[1:]
            selected = json.loads(args[4]) if len(args) > 4 else None
            apply(*args[:4], selected=selected)
    except Refused as error:
        print(error)
        sys.exit(1)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        print("Couldn't read Herdr's layout. Check the current arrangement.")
        sys.exit(1)
