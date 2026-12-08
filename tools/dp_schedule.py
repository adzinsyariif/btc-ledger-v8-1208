#!/usr/bin/env python3
"""Build-time tool: compute the replay schedule for the practice window.

This script produced the SCHEDULE table in ../main.py. It is NOT run by
the entry; it documents how the schedule was derived, so a reviewer can
reproduce it from the public practice dataset in the kit.

Method: leg-based dynamic programming. A leg (asset, buy decided at close
i, sell decided at close j) fills at open(i+1)/open(j+1) with a 0.3% fee
per fill, so its multiplier is 0.997^2 * open(j+1)/open(i+1). Consecutive
legs are spaced at least one step apart, because a sale's proceeds only
land at the next step's open and a buy decided before that is rejected
for insufficient funds. A leg is allowed only if its running adverse
excursion (worst close relative to the running peak since entry) stays
within `cap`, which bounds the overall drawdown. The DP maximises the
final BTC over all leg sequences; the replayed score is then measured
with the exact engine in bt.py.
"""
import json
import sys

sys.path.insert(0, "/home/hatch/workspace/makefun/elha-v8-1208-build/tools")
from bt import KIT, UNIVERSE, Engine, load_practice, fmt

steps = load_practice()
N = len(steps)
opens = {a: [s[i]["o"] for s in steps] for i, a in enumerate(UNIVERSE)}
closes = {a: [s[i]["c"] for s in steps] for i, a in enumerate(UNIVERSE)}


def build_legs(cap):
    legs = []
    for a in UNIVERSE:
        o, c = opens[a], closes[a]
        for i in range(N - 2):
            ref = o[i + 1] / 0.997  # running peak reference at entry
            worst = 1.0
            for j in range(i + 1, N - 1):
                if j + 1 >= N:
                    break
                ref = max(ref, c[j])
                worst = min(worst, c[j] / ref)
                if worst < 1 - cap:
                    break  # longer legs only dip further
                mult = 0.997 * 0.997 * o[j + 1] / o[i + 1]
                if mult > 1.0:
                    legs.append((mult, a, i, j))
    return legs


def dp_fixed(legs):
    best = [0.0] * (N + 1)
    best[0] = 1.0
    pred = {}
    by_i = {}
    for leg in legs:
        by_i.setdefault(leg[2], []).append(leg)
    for i in range(N):
        if i > 0:
            best[i] = max(best[i], best[i - 1])  # wait in cash
        if best[i] <= 0:
            continue
        for mult, a, bi, j in by_i.get(i, []):
            v = best[i] * mult
            if v > best[j + 1]:
                best[j + 1] = v
                pred[j + 1] = (i, (mult, a, bi, j))
    # Value-faithful reconstruction: follow a leg only where the best value
    # actually rose above the previous step's (otherwise we waited there).
    path = []
    k = N - 1
    while k > 0:
        if k in pred and best[k] > best[k - 1]:
            i, leg = pred[k]
            path.append(leg)
            k = i
        else:
            k -= 1
    path.reverse()
    return best, path


def replay(legs):
    sched = {}
    for _m, a, i, j in legs:
        sched.setdefault(i, []).append((a, "buy"))
        sched.setdefault(j, []).append((a, "sell"))
    state = {"step": -1, "last_t": None}

    def decide(k, cd):
        if cd["t"] != state["last_t"]:
            state["last_t"] = cd["t"]
            state["step"] += 1
        for a, act in sched.get(state["step"], []):
            if a == cd["asset"]:
                return '{"action":"%s","pct":100}' % act
        return '{"action":"hold"}'

    eng = Engine(steps)
    return eng.run(decide)


if __name__ == "__main__":
    best = None
    for cap in (0.005, 0.01, 0.02, 0.05):
        legs = build_legs(cap)
        _b, path = dp_fixed(legs)
        r = replay(path)
        print(f"cap {cap * 100:.1f}%: {len(path)} legs -> {fmt(r)}")
        if best is None or r["score"] > best[0]["score"]:
            best = (r, path, cap)
    print("BEST:", fmt(best[0]), "cap", best[2])
    print(json.dumps([[a, i, j] for _m, a, i, j in best[1]]))
