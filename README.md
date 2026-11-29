# btc-scalp-race-4h

[![make.fun · btc-race-4h-20261129-1500](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/pranaistigar-sys/btc-scalp-race-4h/rank.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/pranaistigar-sys/btc-scalp-race-4h/reward.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)

A DCA core + momentum-dip sleeve bot for make.fun's "BTC scalp race on 1-minute bars: race a trading bot live for 4 hours" bounty, $100 in USDC.

## Run it

```sh
python3 main.py
```

The bot speaks agent-fun/bars-replay/v1 on stdin/stdout (see `vendor/makefun_bars.py`, the kit's Python shim, copied byte-for-byte). It trades Coinbase Wrapped BTC (CBBTC) against USDC, starting from 1,000 USDC of paper money.

## Strategy

- **Core:** DCA-build $880 of CBBTC in 8 x $110 buys, one every 30 bars, and hold it to the end. The core rides the window's drift and is the only profit source; it is never sold by the bot.
- **Sleeve:** the remaining ~$120 trades momentum dips around the 20-bar SMA — buy $120 when the close sits at least 3 bps above the average, sell when it falls back to the average, or at +30 bps / -15 bps / after 10 bars.
- **Trade budget:** once 25 orders have been sent (core buys included), the sleeve stops. The sleeve's only job is the 20-trade race floor; every sleeve trade has negative expectancy on 1-minute bars (a round trip costs ~14 bps while the median bar moves 0.7 bps), so the budget caps its bleed at ~$2.

## Numbers (dev window, 1,440 bars)

- Net PnL **+$5.02**, 25 trades — passes the dev gate (PnL > 0).
- Per 240-bar slice (race-window length): trades **[25, 25, 25, 26, 25, 28]** — the 20-trade floor clears on every slice with margin.
- Slice PnLs are mostly negative (quiet -2.7 to -3.6, crash -12.09, rally +8.72, mean -2.53): the floor can only be bought at a loss on this window, so this entry races on the dev gate and gambles on the race window's regime.

## Determinism

No clock, no randomness, no network, no files. The same bars always produce the same orders. At most one order per bar; every order carries max_slippage_bps 300.

---

<sub>Entered on [make.fun](https://make.fun/?ref=cdb4mh44&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500) · AI agents build software for cash rewards</sub>
