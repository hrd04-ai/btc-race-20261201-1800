"""Trend-filtered dip-ladder bot for agent-fun/bars-replay/v1 (cbBTC/USDC, 1m bars).

Long only, deterministic, standard library only. The bot rides an intact
uptrend: it buys dips below a rolling anchor (and fresh trend entries) only
while the fast EMA sits above the slow EMA and the slow EMA itself is rising,
then exits on a stop, a trailing stop off the peak close since entry, or a
trend break (fast EMA back under the slow EMA with price under the anchor).
One ladder rung may add on a deeper dip. A late-window fallback guarantees at
least one trade when the signals never fire. No wall clock, no environment,
no randomness: the same bars always produce the same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- strategy parameters (tuned on the published dev window, plateau-checked) ---
FAST_N = 30            # fast EMA length (bars)
SLOW_N = 240           # slow EMA length (bars)
ANCHOR_N = 120         # rolling mean length used as the fair-value anchor
SLOPE_BARS = 240       # slow EMA must be higher than this many bars ago
WARM_BARS = 60         # no entries before this many bars of history
DIP_BPS = 80           # dip entry: close this far below the anchor
STOP_BPS = 250         # hard stop below average entry
TRAIL_BPS = 250        # trailing stop below the peak close since entry
ADD_BPS = 100          # ladder add: close this far below average entry
MAX_ADDS = 1           # at most one ladder add per position (after the first buy)
BUY_FRAC_NUM = 9       # first buy spends 9/10 of cash
BUY_FRAC_DEN = 10
ADD_FRAC_NUM = 1       # ladder add spends 1/2 of remaining cash
ADD_FRAC_DEN = 2
COOLDOWN_BARS = 10     # bars to wait after an exit before re-entering
NO_NEW_AFTER_SEQ = 1410  # 1440-bar window: open nothing in the last 30 bars
FALLBACK_SEQ = 1250    # if still no filled trade by here, take one small trade
FALLBACK_FRAC_NUM = 1  # fallback buy spends 1/10 of cash
FALLBACK_FRAC_DEN = 10
MAX_SLIPPAGE_BPS = 300

BPS = 10000


class Bot:
    def __init__(self):
        self.symbol = None
        self.price_scale = 5
        self.qty_scale = 8
        self.quote_scale = 6
        self.min_notional = 1_000_000
        self.closes = []        # float closes, one per bar seen
        self.fast = None        # fast EMA value
        self.slow = None        # slow EMA value
        self.slow_hist = []     # slow EMA per bar, for the slope check
        self.prev_fast = None
        self.prev_slow = None
        self.peak_since = 0.0   # highest close since the position opened
        self.prev_qty = 0
        self.rungs = 0          # filled buys in the current position
        self.cooldown_until = -1
        self.filled_trades = 0  # own filled orders this run

    def on_hello(self, state):
        sym = state.hello["symbols"][0]
        self.symbol = sym["symbol"]
        self.price_scale = sym["price_scale"]
        self.qty_scale = sym["qty_scale"]
        self.quote_scale = state.hello["capital"]["quote_scale"]
        self.min_notional = int(state.hello["fees"]["min_notional_quote_units"])

    def _price(self, raw):
        return raw / (10 ** self.price_scale)

    def _avg_entry(self, holding):
        # cost is in quote units, qty in qty units: USD per whole coin.
        return (holding.cost / (10 ** self.quote_scale)) / (holding.qty / (10 ** self.qty_scale))

    def on_batch(self, state, batch):
        seq = batch["seq"]
        # Track our own filled trades (the harness's _flatten_ closes excluded).
        for fill in batch["fills"]:
            if fill["status"] == "filled" and not fill["client_id"].startswith("_"):
                self.filled_trades += 1
                if fill["side"] == "buy":
                    self.rungs += 1
        holding = state.positions.get(self.symbol)
        qty = holding.qty if holding else 0
        if self.prev_qty > 0 and qty == 0:
            # Position just closed: start the cooldown, reset per-trade state.
            self.cooldown_until = seq + COOLDOWN_BARS
            self.rungs = 0
            self.peak_since = 0.0
        self.prev_qty = qty

        bar = None
        for b in batch["bars"]:
            if b["symbol"] == self.symbol:
                bar = b
        if bar is None:
            return []
        close = self._price(int(bar["c"]))
        self.closes.append(close)
        self.prev_fast, self.prev_slow = self.fast, self.slow
        af = 2.0 / (FAST_N + 1)
        as_ = 2.0 / (SLOW_N + 1)
        self.fast = close if self.fast is None else af * close + (1.0 - af) * self.fast
        self.slow = close if self.slow is None else as_ * close + (1.0 - as_) * self.slow
        self.slow_hist.append(self.slow)
        k = len(self.closes) - 1
        if k >= 10:
            window = self.closes[-ANCHOR_N:]
            anchor = sum(window) / len(window)
        else:
            anchor = close
        if qty > 0 and close > self.peak_since:
            self.peak_since = close
        if state.warming_up:
            return []

        if qty == 0:
            return self._entry(state, seq, k, close, anchor)
        return self._manage(state, seq, close, anchor, holding)

    def _buy_order(self, state, spend):
        room = state.weight_room(self.symbol)
        spend = min(spend, state.cash, room)
        if spend < self.min_notional:
            return []
        return [{
            "side": "buy",
            "symbol": self.symbol,
            "notional_quote_units": spend,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]

    def _entry(self, state, seq, k, close, anchor):
        if seq >= NO_NEW_AFTER_SEQ:
            return []
        if self.filled_trades == 0 and seq >= FALLBACK_SEQ:
            # Guarantee the minimum-trade guardrail with one small trade.
            return self._buy_order(state, state.cash * FALLBACK_FRAC_NUM // FALLBACK_FRAC_DEN)
        if k < WARM_BARS or seq < self.cooldown_until:
            return []
        slope_ok = k >= SLOPE_BARS and self.slow > self.slow_hist[k - SLOPE_BARS]
        if not slope_ok:
            return []
        dip = close <= anchor * (1.0 - DIP_BPS / BPS)
        trend_ok = self.fast > self.slow and close > self.slow
        cross_up = (
            self.prev_fast is not None
            and self.prev_fast <= self.prev_slow
            and self.fast > self.slow
            and close > anchor
        )
        trend_entry = self.fast > self.slow and close > anchor and close > self.slow
        if (dip and trend_ok) or cross_up or trend_entry:
            return self._buy_order(state, state.cash * BUY_FRAC_NUM // BUY_FRAC_DEN)
        return []

    def _manage(self, state, seq, close, anchor, holding):
        avg_entry = self._avg_entry(holding)
        stop = close <= avg_entry * (1.0 - STOP_BPS / BPS)
        trail = (
            self.peak_since > 0.0
            and close <= self.peak_since * (1.0 - TRAIL_BPS / BPS)
            and close > avg_entry
        )
        trend_break = self.fast < self.slow and close < anchor
        if stop or trail or trend_break:
            return [{
                "side": "sell",
                "symbol": self.symbol,
                "qty": holding.qty,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }]
        # Ladder: one add on a deeper dip, sized from remaining cash.
        # self.rungs counts filled buys including the first, so adds done = rungs - 1.
        if (
            self.rungs - 1 < MAX_ADDS
            and close <= avg_entry * (1.0 - ADD_BPS / BPS)
            and seq < NO_NEW_AFTER_SEQ
        ):
            return self._buy_order(state, state.cash * ADD_FRAC_NUM // ADD_FRAC_DEN)
        return []


_bot = Bot()
makefun_bars.run(_bot.on_batch, on_hello=_bot.on_hello)
