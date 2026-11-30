"""Unit tests for main.py (v2 V-bottom breakout bot), stdlib unittest only.

Drives the real wire callback (makefun_bars.run) over synthetic 1-minute
bars and a tiny fill simulator: a buy decided on bar k fills at bar k+1's
open (here open == close), fee 4 bps, no slippage/impact beyond that.
"""
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars as sdk  # noqa: E402
import main as botmod  # noqa: E402

USDC = 1_000_000
MINT = "cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij"
START_MS = 1_795_902_480_000
START_CASH = 1_000 * USDC


def hello():
    return {
        "type": "hello",
        "protocol": sdk.PROTOCOL,
        "seed": "7",
        "symbols": [{"symbol": "CBBTC", "mint": MINT, "price_scale": 5, "qty_scale": 8}],
        "capital": {"quote": "USDC", "quote_scale": 6, "quote_units": str(START_CASH)},
        "bar_interval": "1m",
        "first_close_ms": START_MS,
        "caps": {"max_open_positions": 1, "max_orders_per_bar": 16,
                 "max_weight_bps": 10000, "shorts": False, "leverage": False},
        "fees": {"fee_bps": 4, "slippage_bps": 2, "min_notional_quote_units": str(USDC)},
        "latency_bars": 1,
    }


def bar(seq, close):
    t = START_MS + seq * 60_000
    c = str(close)
    depth = str(600_000_000_000_000)
    return {"symbol": "CBBTC", "t": t, "o": c, "h": c, "l": c, "c": c,
            "v": None, "o_depth": [depth], "c_depth": [depth]}


def account(cash, positions=(), equity=None):
    return {"cash_quote_units": str(cash),
            "positions": [{"symbol": s, "qty": str(q), "cost_quote_units": str(c)}
                          for s, q, c in positions],
            "equity_quote_units": str(cash if equity is None else equity)}


def replay(closes, _ignored=None):
    """Correct single-pass replay: build each batch only after the previous
    reply is known, using makefun_bars.BarsState directly."""
    bot = botmod.Bot()
    state = sdk.BarsState(hello())
    cash, qty, cost = START_CASH, 0, 0
    pending = []
    replies = []
    for seq, close in enumerate(closes):
        fills = []
        if pending:
            price = close
            for o in pending:
                if o["side"] == "buy":
                    notional = int(o["notional_quote_units"])
                    spend = notional * 9996 // 10000
                    q = spend * 10 ** 13 // (price * 10 ** 6)
                    cash -= notional
                    qty += q
                    cost += notional
                    fills.append({"client_id": "o1", "symbol": "CBBTC", "side": "buy",
                                  "status": "filled", "reason": None, "decided_bar": seq - 1,
                                  "fill_bar": seq, "price": str(price), "qty": str(q),
                                  "notional_quote_units": str(notional),
                                  "fee_quote_units": str(notional - spend)})
                else:
                    q = int(o["qty"])
                    gross = q * price * 10 ** 6 // 10 ** 13
                    proceeds = gross * 9996 // 10000
                    cash += proceeds
                    qty -= q
                    cost = 0
                    fills.append({"client_id": "o1", "symbol": "CBBTC", "side": "sell",
                                  "status": "filled", "reason": None, "decided_bar": seq - 1,
                                  "fill_bar": seq, "price": str(price), "qty": str(q),
                                  "notional_quote_units": str(gross),
                                  "fee_quote_units": str(gross - proceeds)})
            pending = []
        acct = account(cash, [("CBBTC", qty, cost)] if qty else (),
                       cash + (qty * close * 10 ** 6 // 10 ** 13 if qty else 0))
        batch = {"type": "batch", "seq": seq, "t": START_MS + seq * 60_000,
                 "bars": [bar(seq, close)], "fills": fills, "account": acct}
        state.apply_batch(batch)
        orders = bot.on_batch(state, batch)
        # Validate through the shim's order checker (protocol conformance).
        state.to_orders(orders)
        state.record_orders(state.to_orders(orders))
        replies.append((seq, orders))
        pending = list(orders)
    return {"replies": replies, "cash": cash, "qty": qty}


def vbottom_closes():
    """Decline 60000 -> 58080 over 241 bars, then rise +100/bar."""
    closes = [6_000_000 - 800 * i for i in range(241)]  # price scale 5: 60000.00 -> 58080.00
    closes += [5_808_000 + 10_000 * k for k in range(1, 120)]  # +100.00/bar
    return closes


class TestV2(unittest.TestCase):
    def test_no_trade_during_warmup(self):
        closes = [6_000_000 - 800 * i for i in range(240)]
        r = replay(closes)
        buys = [o for _, os_ in r["replies"] for o in os_ if o["side"] == "buy"]
        self.assertEqual(buys, [])

    def test_vbottom_entry_fires(self):
        closes = vbottom_closes()
        r = replay(closes)
        buys = [(seq, o) for seq, os_ in r["replies"] for o in os_ if o["side"] == "buy"]
        self.assertEqual(len(buys), 1)
        seq, order = buys[0]
        # Entry once the close breaks the previous 60-bar high after the slide.
        self.assertGreaterEqual(seq, 241)
        self.assertEqual(int(order["notional_quote_units"]), START_CASH)

    def test_take_profit_exit(self):
        closes = vbottom_closes()
        # After entry, keep rising: +325 bps over the fill must trigger a sell.
        r = replay(closes)
        sells = [(seq, o) for seq, os_ in r["replies"] for o in os_ if o["side"] == "sell"]
        self.assertEqual(len(sells), 1)
        self.assertGreater(r["cash"], START_CASH)

    def test_trailing_stop_exit(self):
        closes = [6_000_000 - 800 * i for i in range(241)]
        closes += [5_808_000 + 10_000 * k for k in range(1, 20)]  # rise ~+190 bps
        closes += [5_998_000 - 10_000 * k for k in range(1, 60)]  # then fall hard
        closes += [5_408_000] * 30
        r = replay(closes)
        sells = [(seq, o) for seq, os_ in r["replies"] for o in os_ if o["side"] == "sell"]
        self.assertEqual(len(sells), 1)
        # The sale happens on the way down, before the flat tail.
        self.assertLess(sells[0][0], len(closes) - 30)

    def test_no_fallback_after_a_buy(self):
        # Main signal fires early; then flat prices to bar 1439: no fallback buy.
        closes = vbottom_closes() + [6_080_000] * (1440 - len(vbottom_closes()))
        closes = closes[:1440]
        r = replay(closes)
        buys = [o for _, os_ in r["replies"] for o in os_ if o["side"] == "buy"]
        self.assertEqual(len(buys), 1)

    def test_last_resort_fires_when_nothing_else_does(self):
        closes = [6_000_000] * 1440  # perfectly flat: no signal ever
        r = replay(closes)
        buys = [(seq, o) for seq, os_ in r["replies"] for o in os_ if o["side"] == "buy"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0][0], 1430)
        self.assertEqual(int(buys[0][1]["notional_quote_units"]), START_CASH // 2)

    def test_deterministic_replies(self):
        closes = vbottom_closes()
        r1 = replay(closes)
        r2 = replay(closes)
        self.assertEqual(r1["replies"], r2["replies"])
        self.assertEqual(r1["cash"], r2["cash"])

    def test_bps_change(self):
        self.assertEqual(botmod.bps_change(10325, 10000), 325)
        self.assertEqual(botmod.bps_change(9890, 10000), -110)
        self.assertEqual(botmod.bps_change(10000, 10000), 0)


if __name__ == "__main__":
    unittest.main()
