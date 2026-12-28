"""Compare placement against a saved rectangle.py on deterministic transitions."""
import argparse
import importlib.util
import math
from itertools import combinations
from random import Random

from mods.rectangle import rectangle as current


def layout(mode, keys, focus, aspect):
    return current.arrange(mode, "tab", focus, {k: dict(type="block", id=k) for k in keys}, aspect)


def measure(module, initial, mode, focus, aspect):
    before = current.centers(initial, aspect)
    order = list(before)
    target = layout(mode, order, focus, aspect)
    result = module.place(initial, target, mode, focus, order, aspect)
    after = current.centers(result, aspect)
    assert before.keys() == after.keys()
    if mode not in current.FIXED | {"grid", "equal", "rows"}:
        if mode.startswith(("duo-", "mix-2-")):
            order.remove(order[(order.index(focus) + 1) % len(order)])
        order.remove(focus)
    moves = [math.dist(before[k], after[k]) for k in order]
    flips = sum((before[i][axis] - before[j][axis]) * (after[i][axis] - after[j][axis]) < -1e-10
                for i, j in combinations(order, 2) for axis in (0, 1))
    return flips, sum(d > 0.5 + 1e-10 for d in moves), sum(d < 1e-10 for d in moves), sum(moves), max(moves)


def compare(base, seed, cases):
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
        a, b = (measure(m, initial, end, focus, aspect) for m in (base, current))
        assert b[0] <= a[0] and b[1] <= a[1] and b[2] >= a[2], (a, b)
        assert b[3] <= a[3] * 1.02 + 1e-8 and b[4] <= a[4] + 0.02000001, (a, b)
        changed += a != b
        for total, row in zip(totals, (a, b)):
            for i, value in enumerate(row):
                total[i] += value
    print(cases, "transitions,", changed, "changed. Reversals, long moves, stationary, travel, sum of maxima:")
    for row in totals:
        print(*(round(x, 3) for x in row))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline")
    parser.add_argument("--seed", type=int, default=20261228)
    parser.add_argument("--cases", type=int, default=2000)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("baseline", args.baseline)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    compare(base, args.seed, args.cases)
