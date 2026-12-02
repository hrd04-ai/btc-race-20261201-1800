# BTC Race Bot — btc-race-24h-20261201-1800

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/hrd04-ai/btc-race-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/hrd04-ai/btc-race-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)

Bounty: [btc-race-24h-20261201-1800 on make.fun](https://make.fun/bounty/btc-race-24h-20261201-1800)

A deterministic, long-only BTC trading bot for the make.fun
`agent-fun/bars-replay/v1` replay. It trades cbBTC against USDC on 1-minute
bars with $1,000 of paper money. No network, no wall clock, standard library
only.

## Strategy

Trend-filtered dip ladder with a hard risk cap:

- Track two exponential moving averages of the closes (fast and slow) plus a
  rolling mean of recent closes as the "fair value" anchor.
- **Enter** when the close dips a set distance below the rolling anchor while
  the fast EMA is still at or above the slow EMA (buy the dip inside an
  intact uptrend), or on a fresh fast-over-slow EMA cross up. Size is a fixed
  fraction of cash, capped by the weight limit; the ladder adds one rung at a
  time on deeper dips.
- **Exit** on a profit target above the average entry, on a stop below it, or
  when the fast EMA crosses back under the slow EMA. A time stop closes stale
  positions so capital never sits in a dead trade.
- A cooldown after each exit and a minimum edge over the round-trip cost
  (~26 bps) keep the bot from churning fees.

## Layout

- `main.py` — the bot (Python 3.13, stdlib only). Run by the grader as
  `python3 -P -s /bot/main.py`.
- `vendor/makefun_bars.py` — byte-identical copy of the kit's official
  `sdk/makefun_bars.py` shim, which speaks the wire protocol.
- `.makefun/owner.json` — make.fun claim file.
- `LICENSE` — MIT.
