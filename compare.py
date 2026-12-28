"""Compare placement against a saved rectangle.py on deterministic transitions."""
import argparse
import importlib.util
import math
from itertools import combinations
from random import Random
from statistics import median
from time import perf_counter_ns

from mods.rectangle import rectangle as current


def layout(mode, keys, focus, aspect):
    return current.arrange(mode, "tab", focus, {k: dict(type="block", id=k) for k in keys}, aspect)


def measure(module, initial, mode, focus, aspect, exact=False):
    before = current.centers(initial, aspect)
    order = list(before)
    target = layout(mode, order, focus, aspect)
    result = module.place(initial, target, mode, focus, order, aspect)
    after = current.centers(result, aspect)
    assert before.keys() == after.keys()
    if exact:
        return current.bounds(result, aspect)
    if mode not in current.FIXED | {"grid", "equal", "rows"}:
        if mode.startswith(("duo-", "mix-2-")):
            order.remove(order[(order.index(focus) + 1) % len(order)])
        order.remove(focus)
    moves = [math.dist(before[k], after[k]) for k in order]
    flips = sum((before[i][axis] - before[j][axis]) * (after[i][axis] - after[j][axis]) < -1e-10
                for i, j in combinations(order, 2) for axis in (0, 1))
    return flips, sum(d > 0.5 + 1e-10 for d in moves), sum(d < 1e-10 for d in moves), sum(moves), max(moves)


def compare(base, seed, cases, exact=False):
    rng = Random(seed)
    modes = sorted(current.MODES - {"restore"} - current.FIXED)
    totals = [[0] * 5 for _ in range(2)]
    changed = 0
    for _ in range(cases):
        n = rng.randint(3, 20)
        aspect = rng.choice((16/9, 9/16, 1, 21/9, 4/3))
        choices = modes + sorted(m for m in current.FIXED if int(m[-1]) < n)
        start, end = rng.sample(choices, 2)
        initial = layout(start, range(n), rng.randrange(n), aspect)
        focus = rng.randrange(n)
        a, b = (measure(m, initial, end, focus, aspect, exact) for m in (base, current))
        if exact:
            if a != b:
                raise AssertionError((n, aspect, start, end, focus, a, b))
            continue
        assert b[0] <= a[0] and b[1] <= a[1] and b[2] >= a[2], (a, b)
        assert b[3] <= a[3] * 1.02 + 1e-8 and b[4] <= a[4] + 0.02000001, (a, b)
        changed += a != b
        for total, row in zip(totals, (a, b)):
            for i, value in enumerate(row):
                total[i] += value
    if exact:
        print(cases, "transitions with identical pane bounds")
        return
    print(cases, "transitions,", changed, "changed. Reversals, long moves, stationary, travel, sum of maxima:")
    for row in totals:
        print(*(round(x, 3) for x in row))


def benchmark(base):
    """Time placement only. Build fresh mutable slots outside the timed region."""
    for n in (8, 20, 50):
        order = list(range(n))
        aspect = 16/9
        initial = layout("cols2", order, 0, aspect)
        samples = {base: [], current: []}
        for turn in range(6):
            for module in ((base, current) if turn % 2 else (current, base)):
                batch = [(i % n, layout("left", order, i % n, aspect)) for i in range(100)]
                start = perf_counter_ns()
                for focus, slots in batch:
                    module.place(initial, slots, "left", focus, order, aspect)
                samples[module].append((perf_counter_ns() - start) / len(batch) / 1e6)
        print(n, "panes, median ms (baseline, current):",
              *(round(median(values), 4) for values in samples.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline")
    parser.add_argument("--seed", type=int, default=20261228)
    parser.add_argument("--cases", type=int, default=2000)
    parser.add_argument("--exact", action="store_true", help="require identical bounds for every pane")
    parser.add_argument("--timing", action="store_true", help="also benchmark two columns to left half")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("baseline", args.baseline)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    compare(base, args.seed, args.cases, args.exact)
    if args.timing:
        benchmark(base)
