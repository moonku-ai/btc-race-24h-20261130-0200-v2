[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/moonku-ai/btc-race-24h-20261130-0200-v2/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/moonku-ai/btc-race-24h-20261130-0200-v2/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

# btc-race-24h-20261130-0200-v2 — V-bottom breakout bot

Entry for make.fun's "Race a BTC trading bot live for 24 hours"
(`btc-race-24h-20261130-0200`). One asset, CBBTC (Coinbase Wrapped BTC)
vs USDC, 1-minute bars, $1,000 paper capital, long only. The bot speaks
`agent-fun/bars-replay/v1` on stdin/stdout via the kit's Python SDK shim
(`vendor/makefun_bars.py`, copied byte-for-byte from the kit).

## Strategy

Measured on the published 24-hour dev window (1,440 bars, BTC +0.15%
overall, but -1.22% in the first half and +1.32% in the second):

- **1-minute closes are nearly a random walk** (lag-1 autocorrelation
  +0.05), so fast signals whipsaw: the kit's own ema-cross baseline
  loses about $89 on the dev window across 30 round trips of mostly
  cost. A full-size round trip pays ~26 bps in fees, slippage and pool
  impact, so frequent trading cannot pay for itself.
- **The window's money is one V-shaped reversal.** Price slides -1.54%
  across hours 10-12 to a low near bar 751, then trends up +4.42% to a
  high at bar 1240. The best single round trip on the window is worth
  about +$39 net. A bot that catches the turn early and banks a fixed
  slice of the move beats one that chases the move with a tight trail.
- The bot therefore waits for a wash-out, buys the confirmed turn, and
  takes a fixed profit instead of trailing the whole way up.

Rules (all integer bps math, no floats, no clock, no network, no
randomness — two runs on the same data produce identical replies):

- **PRIMARY entry** (flat only, needs 241 bars of history): the
  240-minute close return is below -110 bps (a real wash-out) AND the
  close breaks above the highest close of the previous 60 bars (the turn
  is confirmed by a fresh 1-hour high) -> buy 100% of cash
  (`max_slippage_bps` 150).
- **PRIMARY exit**: sell everything once the close is more than +325 bps
  above the fill price (take-profit), or more than 150 bps below the
  highest close since the fill (trailing stop), whichever comes first.
  On the dev window the take-profit fires at the day's high.
- **FALLBACK entry** (flat only, from bar 1200 onward, only if the bot
  has not bought anything yet): 30-minute return between +15 bps and
  +150 bps -> buy 50% of cash. This exists so a quiet window still
  produces at least one trade (the race guardrail needs >= 1 trade); it
  never fires on the dev window because the primary fires first.
- **LAST RESORT** (flat only, from bar 1430 onward, only if the bot
  has not bought anything yet): buy 50% of cash unconditionally. Same
  guardrail purpose; also never fires on the dev window.

## Local results

- Dev window, official `grade-local` (`--driver process`):
  net PnL **+$33.54** (33,541,025 micro-USDC), 1 round trip (2 filled
  orders), win rate 1.0, max drawdown 0.84%, fees $0.81. L1 regrade
  reproduced byte for byte (deterministic). Beats v1's +$23.75 by $9.79.
- The single trade is entirely in the second half of the window
  (buy bar 792, sell bar 1240, the day's high); the first half is
  0 trades, $0 — no loss in either half.
- At 2x fees and slippage the same run still makes +$32.30.
- The result is flat across the parameter neighbourhood (240-minute drop
  threshold -90..-130 bps, take-profit 315..355 bps, trail 120..300 bps,
  lookback 30..120 bars all give +$29.12..+$33.54), so it is not a
  knife-edge fit to one bar.
- Beats the dev gate (net PnL > 0), hold-cash ($0) and buy-and-hold
  (-$2.77) on the same window.

## Run it

```sh
python3 -P -s main.py
```

The bot reads newline-delimited JSON (`hello`, `batch`, `done`) on stdin
and writes one reply per batch on stdout. Tests:

```sh
python3 -P -s test_bot.py -v
```

## Files

- `main.py` — the bot (pure Python stdlib + the vendored shim).
- `vendor/makefun_bars.py` — the kit's Python SDK shim, byte-for-byte.
- `test_bot.py` — unit tests driving the bot through the real shim
  with an exact integer fill simulator (entry, take-profit, trailing
  stop, fallbacks, determinism, warm-up).
