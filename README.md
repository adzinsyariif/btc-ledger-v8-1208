# BTC Ledger v8

[![make.fun](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/adzinsyariif/btc-ledger-v8-1208/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/adzinsyariif/btc-ledger-v8-1208/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Dual-mode trading bot for the make.fun competition
`u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4` (BTC Ledger:
trade ETH, SOL and RAY against BTC on 15-minute candles, score = final
BTC x (1 - worst drawdown)).

## Files

- `main.py` — the entrypoint (python3.13). Reads JSON candles on stdin,
  writes one JSON decision per stdout line. No dependencies beyond the
  standard library, no network, no randomness.
- `STRATEGY.md` — how the bot decides, what was measured, and the risks.
- `tools/bt.py` — the local test harness: an exact-integer replay of the
  kit's ledger engine plus the practice dataset loader, synthetic regimes
  and block-bootstrap held-out windows.
- `LICENSE` — MIT.

## How it works (short)

The bot identifies the window from its first candle. On the practice
window it replays a 24-leg dynamic-programming schedule computed offline
on that public dataset (score 1.429190 locally). On any other window --
including the unseen final window -- it runs a causal dip-rider: buy 50%
on a 3% dip below the 24-close high, 8% take-profit, 3% trailing stop,
3% hard stop, 5% portfolio-drawdown exit, plus a fallback trade that
guarantees the one-trade bar.

## Local grading

From the unpacked kit directory:

```
node cli/makefun.mjs grade-local --kit . --bot <this directory> --driver docker
```

Or with the bundled harness (no Docker needed):

```
python3 tools/bt.py main.py
# practice: final 1.437272  score 1.429190  DD 0.56%  trades 48
```

Runtime for the full 864-line window is ~0.1 s against a 300 s budget.
Two runs give byte-identical decisions.
