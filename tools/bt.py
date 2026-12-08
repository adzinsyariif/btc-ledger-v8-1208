#!/usr/bin/env python3
"""V8 build tools: exact-integer replay of the btc-ledger engine + bot driver.

Written fresh for the v8 rebuild (Dec 2026). Engine semantics follow the
competition RULES (fills at next candle open, 0.3% fee, score = final BTC x
(1 - worst drawdown), exact integer arithmetic). The bot is driven as a
subprocess over the real line protocol, exactly like the grader.
"""
import gzip
import json
import math
import random
import statistics
import subprocess
import sys

PBTC = 10 ** 12
QTY = 10 ** 12
START = 10 ** 12
STEP_MS = 900_000
UNIVERSE = ["ETH", "SOL", "RAY"]
KIT = "/home/hatch/workspace/makefun/elha-v8-1208-kit/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit"


def after_fee(x):
    return x * 9970 // 10000


def value(q, p):
    return q * p // QTY


def parse_decision(line):
    try:
        x = json.loads(line)
    except Exception:
        return None
    if not isinstance(x, dict):
        return None
    keys = sorted(x.keys())
    if x.get("action") == "hold":
        return ("hold",) if keys == ["action"] else None
    if x.get("action") not in ("buy", "sell") or keys != ["action", "pct"]:
        return None
    pct = x.get("pct")
    if type(pct) is not int:
        if isinstance(pct, float) and pct.is_integer() and 20 <= pct <= 100:
            pct = int(pct)
        else:
            return None
    if pct < 20 or pct > 100:
        return None
    return (x["action"], pct)


class Engine:
    def __init__(self, steps):
        self.steps = steps
        self.btc = START
        self.qty = {a: 0 for a in UNIVERSE}
        self.latest = {}
        self.curve = [START]
        self.trades = 0
        self.pending = []  # (asset, side, amount, decided_step)

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def fill(self, step):
        opens = {cd["asset"]: cd["o"] for cd in step}
        for asset, side, amount, _k in self.pending:
            if asset not in opens:
                continue  # no candle at next step: rejected
            open_ = opens[asset]
            if side == "buy":
                q = after_fee(amount) * QTY // open_
                if q == 0:
                    continue
                self.btc -= amount
                self.qty[asset] += q
            else:
                gross = value(amount, open_)
                self.btc += after_fee(gross)
                self.qty[asset] -= amount
            self.trades += 1
        self.pending = []

    def decide_one(self, k, cd, line, is_last):
        d = parse_decision(line)
        if d is None or d[0] == "hold":
            return
        if is_last:
            return  # order decided on last step never fills
        side, pct = d
        want = self.equity() * pct // 100
        if side == "buy":
            waiting = sum(a for _as, s, a, _st in self.pending if s == "buy")
            if want > self.btc - waiting:
                return
            self.pending.append((cd["asset"], "buy", want, k))
            return
        selling = sum(a for as_, s, a, _st in self.pending if s == "sell" and as_ == cd["asset"])
        left = self.qty[cd["asset"]] - selling
        if left <= 0:
            return
        q = want * QTY // cd["c"]
        if q == 0:
            return
        self.pending.append((cd["asset"], "sell", min(q, left), k))

    def run(self, decide):
        last = len(self.steps) - 1
        for k, step in enumerate(self.steps):
            self.fill(step)
            for cd in step:
                self.latest[cd["asset"]] = cd["c"]
                self.decide_one(k, cd, decide(k, cd), k == last)
            self.curve.append(self.equity())
        self.pending = []
        for a in UNIVERSE:
            q = self.qty[a]
            if q == 0:
                continue
            self.btc += after_fee(value(q, self.latest[a]))
            self.qty[a] = 0
        self.curve.append(self.btc)
        return self.score()

    def score(self):
        peak = self.curve[0]
        num, den = 1, 1
        for e in self.curve:
            peak = max(peak, e)
            if e * den < num * peak:
                num, den = e, peak
        final = self.curve[-1]
        return {
            "final": final,
            "score": final * num // den,
            "dd_ppm": (den - num) * 1_000_000 // den,
            "trades": self.trades,
        }


def candle_line(cd):
    return json.dumps(
        {"asset": cd["asset"], "t": cd["t"], "open": str(cd["o"]), "high": str(cd["h"]),
         "low": str(cd["l"]), "close": str(cd["c"]), "volume": "0"},
        separators=(",", ":"),
    )


def run_bot(bot_path, steps, cwd=None, cmd=None):
    """Drive a bot program over the line protocol; returns (result, answers, stderr)."""
    if cmd is None:
        cmd = [sys.executable, "-P", "-s", bot_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, cwd=cwd)
    answers = []

    def decide(k, cd):
        proc.stdin.write(candle_line(cd) + "\n")
        proc.stdin.flush()
        ans = proc.stdout.readline()
        if ans == "":
            raise RuntimeError(f"bot exited early at step {k} asset {cd['asset']}")
        answers.append(ans.strip())
        return ans.strip()

    eng = Engine(steps)
    try:
        result = eng.run(decide)
    finally:
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise RuntimeError("bot did not exit within 10s after stdin close")
    return result, answers, proc.stderr.read()


def load_practice(kit=KIT):
    def load(a):
        rows = []
        with gzip.open(f"{kit}/dataset/candles/{a}.ndjson.gz", "rt") as f:
            for line in f:
                rows.append(json.loads(line))
        return rows

    btc = load("BTC")
    per_asset = {}
    for a in UNIVERSE:
        rows = load(a)
        out = []
        for r, b in zip(rows, btc):
            assert r["t"] == b["t"]
            o = int(r["o"]) * PBTC // int(b["o"])
            c = int(r["c"]) * PBTC // int(b["c"])
            h = max(o, c, int(r["h"]) * PBTC // int(b["l"]))
            l = min(o, c, int(r["l"]) * PBTC // int(b["h"]))
            out.append({"asset": a, "t": r["t"], "o": o, "h": h, "l": l, "c": c})
        per_asset[a] = out
    steps = [[per_asset[a][i] for a in UNIVERSE] for i in range(len(btc))]
    return steps


def fmt(r):
    return (f"final {r['final']/PBTC:.6f}  score {r['score']/PBTC:.6f}  "
            f"DD {r['dd_ppm']/10000:.2f}%  trades {r['trades']}")


def baseline_hold(steps):
    return Engine(steps).run(lambda k, cd: '{"action":"hold"}')


def baseline_buyhold(steps, asset):
    state = {"done": False}

    def decide(k, cd):
        if cd["asset"] == asset and not state["done"]:
            state["done"] = True
            return '{"action":"buy","pct":100}'
        return '{"action":"hold"}'

    return Engine(steps).run(decide)


def synthetic(regime, seed=7, n=288):
    """BTC-quoted synthetic candles, own generator for held-out testing."""
    rng = random.Random(seed)
    starts = {"ETH": 0.028, "SOL": 0.00122, "RAY": 0.000023}
    vols = {"ETH": 0.0031, "SOL": 0.0037, "RAY": 0.0046}
    t0 = 1796084100000
    prices = dict(starts)
    steps = []
    for k in range(n):
        step = []
        common = rng.gauss(0, 1)
        for a in UNIVERSE:
            if regime == "uptrend":
                drift = 0.00045
            elif regime == "downtrend":
                drift = -0.00045
            elif regime == "sideways":
                drift = -0.02 * math.log(prices[a] / starts[a])
            elif regime == "crash":
                drift = -0.006 if 120 <= k < 145 else (0.0008 if 145 <= k < 200 else 0.0)
            elif regime == "whipsaw":
                drift = 0.0009 if (k // 36) % 2 == 0 else -0.0009
            elif regime == "flat":
                drift = 0.0
            else:
                raise ValueError(regime)
            shock = 0.7 * common + 0.7 * rng.gauss(0, 1)
            ret = drift + vols[a] * shock
            o = prices[a]
            c = o * math.exp(ret)
            hi = max(o, c) * (1 + abs(rng.gauss(0, vols[a] * 0.4)))
            lo = min(o, c) * (1 - abs(rng.gauss(0, vols[a] * 0.4)))
            step.append({
                "asset": a, "t": t0 + k * STEP_MS,
                "o": max(1, round(o * PBTC)), "h": max(1, round(hi * PBTC)),
                "l": max(1, round(lo * PBTC)), "c": max(1, round(c * PBTC)),
            })
            prices[a] = c
        steps.append(step)
    return steps


def block_bootstrap(steps, seed, block=12):
    """Held-out window: resample blocks of practice steps (same block index
    for all assets, preserving cross-asset correlation)."""
    rng = random.Random(seed)
    n = len(steps)
    nblocks = (n + block - 1) // block
    starts = [rng.randrange(0, n - block + 1) for _ in range(nblocks)]
    out = []
    for s in starts:
        out.extend(steps[s:s + block])
    return out[:n]


def split_halves(steps):
    """Two held-out windows: first half and second half of practice."""
    return [("practice-first-half", steps[:144]), ("practice-second-half", steps[144:])]


if __name__ == "__main__":
    bot = sys.argv[1]
    steps = load_practice()
    r, _a, err, = run_bot(bot, steps)
    print(f"practice: {fmt(r)}")
    if err.strip():
        print("stderr:", err.strip()[:300])
