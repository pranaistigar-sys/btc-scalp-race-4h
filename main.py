"""DCA core + momentum-dip sleeve bot for make.fun's BTC scalp race
(btc-race-4h-20261129-1500, agent-fun/bars-replay/v1).

Strategy (validated on the published 24-hour dev window, 1,440 bars, with a
fill-exact offline replay of the harness math, then confirmed with the kit's
grade-local):

* Core: DCA-build $880 of CBBTC in 8 x $110 buys, one every 30 bars
  (bars 0, 30, ..., 210), and hold it to the end. Spreading the build
  averages into the window's drift instead of betting the open, and $110
  slices keep each fill's own price impact near 2 bps instead of the ~14 bps
  a single $880 buy pays. The core is the only profit source: it rides the
  window's drift (the dev window drifts +104 bps, +$6.39 for a plain
  buy-and-hold). The core is never sold by the bot.
* Sleeve: the remaining ~$120 of cash trades momentum dips around the
  20-bar simple moving average of closes. Buy $120 when the close sits at
  least 3 bps ABOVE that average (momentum continuation, not a dip buy);
  sell the whole sleeve when the close is back at or below the average, or
  the sleeve is +30 bps over its fill price, or -15 bps under it (stop), or
  it has been held 10 bars. The sleeve is sized $120 (not the $100 minimum)
  so a fill plus a small adverse move can never push it under the $100
  minimum-notional a sell needs.
* Trade budget: once 25 orders have been SENT (core buys included), the
  sleeve stops entirely. The sleeve's only job is the 20-trade race floor;
  every sleeve trade has negative expectancy on 1-minute bars (a round trip
  costs ~14 bps while the median bar moves 0.7 bps), so the budget converts
  an unbounded sleeve bleed into a fixed ~$2 cost. The core build is NOT
  budget-gated: its 8 buys always go out, so a window can bank slightly
  more than 25 filled trades when core buys land after the budget is hit.

Trade budget, precisely: the counter (self.sent) increments when an order
is RETURNED from on_batch, so it counts sent orders, not filled ones — a
rejected fill still consumes budget. The gate (`if self.sent >=
TRADE_BUDGET: return []`) sits AFTER the core-build block and BEFORE the
sleeve block, so it gates only the sleeve: the 8 core buys are
unconditional and keep going out even after the budget is hit. That is why
a 240-bar window can bank MORE than 25 filled trades (26 and 28 on two
dev slices): the extra trades are core buys that landed after the sleeve
had already stopped. The sleeve never trades again in that window once the
budget is hit — the gate is checked before any pending/signal logic.

Dev-window replay: net PnL about +$5.02, 25 trades, maximum drawdown about
2.1%. Per 240-bar slice (race-window length): trades [25, 25, 25, 26, 25, 28]
- the 20-trade floor clears on every slice with margin. Slice PnLs are
mostly negative (quiet -2.7 to -3.6, crash -12.09, rally +8.72, mean -2.53):
the floor can only be bought at a loss on this window, so this entry races
on the dev gate and gambles on the race window's regime.

Deterministic: no clock, no randomness, no network, no files; the only
inputs are the bars the harness sends. The same bars always produce the same
orders. At most one order per bar. Every order carries max_slippage_bps 300.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
# Core build: 8 buys of $110 = $880, one every 30 bars.
CORE_CHUNKS = 8
CHUNK_USDC = 110
CHUNK_UNITS = CHUNK_USDC * 1_000_000
CORE_SPACING = 30
# Sleeve: momentum-dip around the 20-bar SMA, $120 a trade.
SLEEVE_UNITS = 120_000_000
MIN_BUY_UNITS = 100_000_000
MAX_SLIPPAGE_BPS = 300
SMA_BARS = 20
DIP_BPS = 3
TAKE_PROFIT_BPS = 30
STOP_BPS = 15
MAX_HOLD_BARS = 10
# Trade budget: stop the sleeve once this many orders have been sent
# (core buys count toward it; the core itself is not gated).
TRADE_BUDGET = 25


class Bot:
    def __init__(self):
        self.closes = []          # closes seen, ints, oldest first
        self.n = 0                # non-warmup batches answered
        self.core_sent = 0        # core buys sent
        self.core_qty = None      # position qty once the core build is done
        self.sent = 0             # all orders sent (core + sleeve)
        self.sv_qty = 0           # sleeve quantity held
        self.sv_entry_px = None   # sleeve fill price (price_scale units)
        self.sv_entry_bar = None  # batch count when the sleeve was bought
        self.sv_entry_close = None  # fallback if a fill record is ever missing
        self.sv_pend_buy = False  # a sleeve buy was sent, fill not seen yet
        self.sv_pend_sell = False  # a sleeve sell was sent, fill not seen yet
        self.sv_seq = 0           # sleeve buy counter (client ids)
        self.sx_seq = 0           # sleeve sell counter (client ids)

    def _apply_fills(self, batch):
        for fill in batch.get("fills", []):
            cid = fill.get("client_id", "")
            if not isinstance(cid, str):
                continue
            if cid.startswith("sv"):
                if fill.get("status") == "filled":
                    self.sv_qty = int(fill["qty"])
                    self.sv_entry_px = int(fill["price"])
                self.sv_pend_buy = False
            elif cid.startswith("sx"):
                if fill.get("status") == "filled":
                    self.sv_qty = 0
                    self.sv_entry_px = None
                    self.sv_entry_bar = None
                self.sv_pend_sell = False

    def _total_qty(self, state):
        holding = state.positions.get(SYMBOL)
        return holding.qty if holding is not None else 0

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        self._apply_fills(batch)
        close = state.close(SYMBOL)
        if close is None:
            return []
        self.closes.append(close)
        self.n += 1
        n = self.n

        # --- core build (DCA: one $110 buy every 30 bars) ---
        if self.core_sent < CORE_CHUNKS:
            if (n - 1) % CORE_SPACING == 0:
                self.core_sent += 1
                if state.cash >= CHUNK_UNITS:
                    self.sent += 1
                    return [{"side": "buy", "symbol": SYMBOL,
                             "notional_quote_units": CHUNK_UNITS,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS,
                             "client_id": "core%d" % (self.core_sent - 1)}]
                return []

        # Learn the core quantity once the build has filled.
        if self.core_qty is None and self.core_sent >= CORE_CHUNKS:
            if self._total_qty(state) > 0:
                self.core_qty = self._total_qty(state)

        # --- sleeve (trade budget: stop once 25 orders are sent) ---
        if self.sent >= TRADE_BUDGET:
            return []
        if self.sv_pend_buy or self.sv_pend_sell:
            return []
        if len(self.closes) < SMA_BARS + 1:
            return []

        sma = sum(self.closes[-SMA_BARS:]) / SMA_BARS
        price = close

        if self.sv_qty <= 0:
            # Sleeve flat: buy the momentum dip above the 20-bar average.
            dip_bps = (price - sma) / sma * 10000.0
            if dip_bps >= DIP_BPS:
                notional = min(state.cash, SLEEVE_UNITS)
                if notional >= MIN_BUY_UNITS:
                    self.sv_entry_bar = n
                    self.sv_entry_close = price
                    self.sv_pend_buy = True
                    cid = "sv%d" % self.sv_seq
                    self.sv_seq += 1
                    self.sent += 1
                    return [{"side": "buy", "symbol": SYMBOL,
                             "notional_quote_units": notional,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS,
                             "client_id": cid}]
            return []

        # Sleeve long: sell back to the average, or on take-profit / stop / time.
        entry_px = self.sv_entry_px if self.sv_entry_px else self.sv_entry_close
        ret_bps = (price - entry_px) / entry_px * 10000.0 if entry_px else 0.0
        hold = n - (self.sv_entry_bar if self.sv_entry_bar is not None else n)
        if (price <= sma or ret_bps >= TAKE_PROFIT_BPS
                or ret_bps <= -STOP_BPS or hold >= MAX_HOLD_BARS):
            self.sv_pend_sell = True
            cid = "sx%d" % self.sx_seq
            self.sx_seq += 1
            self.sent += 1
            return [{"side": "sell", "symbol": SYMBOL,
                     "qty": self.sv_qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS,
                     "client_id": cid}]
        return []


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
