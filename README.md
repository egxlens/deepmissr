# ديب مصر (DEEPMISSR)

محو أمية المتداولين — A phone-first Arabic page for the Egyptian Exchange: each session, the stocks that passed the measured conditions, why each one appeared, and which conditions it passed. Plus a public log of every idea and how it ended.

Static site, no build step. `index.html` is the whole app.

Data comes from the public feed published next to the app at `https://egxlens.github.io/app/`: `snap.json`, `movers_today.json`, `live.json`, `drop.json`, `hits.json`, `sharia.json`, `engine.json`. Nothing is copied from any other site: the layout, code, design and text here are our own.

Nothing here is a recommendation.

## The two computed levels

The feed's pick payload carries the stop and one target (`t1`). The site also shows a far target and a speculative target. Those two are computed here, in `tools/levels.py`, and written to `levels.json`:

- the resistance ladder is the app's own: swing highs and lows over the last 126 sessions (2 bars either side) plus the 21-session classic pivot, deduped and sorted above the session close;
- far target = the next resistance above the engine's `t1`; speculative target = the next resistance above that, or the 1-year high when there is no further resistance;
- every run checks the ladder against the engine's published `t1` and records `t1_match` per symbol. If the nearest resistance stops reproducing `t1`, the run says so instead of trusting the numbers silently.

`.github/workflows/levels.yml` reruns it after each session (Sun-Thu, 14:15 and 16:15 UTC) and commits the file. The site only uses `levels.json` when its `session` equals the live snapshot date; otherwise the two levels show a dash and say they are not available for that session.

## Daily chart

`bars/<symbol>.json` supplies up to 126 completed daily candles. The chart uses only the recorded OHLC values. Its default layer marks the most recent qualifying breakout and its confirmation when present; historical markers don't mean a setup is still valid. Session support, resistance, stop and targets use the same `setups.json` fields as the rule page, only when the candle and setup dates match.

The overlays can be switched independently. Fibonacci uses the same last-90-candle high/low ordering and retracement ratios as the app; the last daily close splits the result into supports below and resistances above. The two simple moving averages use 20 and 50 available daily closes and are omitted until enough closes exist. Zooming and panning change the visible candles, not the inputs to either calculation. A level outside the visible price range stays named in the legend, without rescaling the chart to fit it.

The stock header pairs the live price with the live feed's own change percentage. When it falls back to the daily close, it pairs that close with the daily change instead.

Tap the smaller stock chart or its full-screen link to open a larger chart, then use the back link to return to the stock. Layer choices follow the stock between those two views. Browser page zoom stays enabled: if the visible viewport is narrow, the chart fits the visible portion of its card and moves its level names and prices into a wrapping key directly below the plot.

The timeframe strip starts on daily and remembers the last selection on this browser across stocks and chart views. Weekly bars group Sunday through Thursday and monthly bars group Gregorian calendar months: first open, highest high, lowest low, final observed close and summed volume. A truncated opening group is excluded; the current incomplete group is faded and excluded from overlay calculations. Weekly and monthly overlays use the aggregated candles instead of the daily indicators. A layer that lacks history or a valid level draws nothing for it. The hourly choice is disabled because the current feed only publishes latest intraday quotes, not historical intraday candles.

The layer checkboxes start with support/resistance, breakout/confirmation, and stop/targets enabled. RSI is optional and uses the app's Wilder RSI(14) on the selected timeframe. It starts after 15 completed closes, with its own 0–100 pane and reference lines at 30 and 70.

Automatic overlays are on by default and make the same decision in both stock and full-chart views. They use the latest completed candle on the selected timeframe: a just-triggered or confirmed breakout shows its levels and available risk/target lines; otherwise only individual levels within 2% of the close appear. If nothing is near, RSI appears at 70 or above or 30 or below, then the 20/50 averages are considered if the close is below the 20 and above the 50. When none apply, no layer is drawn. Turn off Automatic to show the manual checkboxes and keep their previous choices for the stock.

The timeframe strip reads live, daily, weekly, monthly, in that order, and opens on live while the market is open. One small line above the plot names the newest feed write, and an info button beside it opens the details: the newest candle, how many minutes old the feed is, and that the candles are built from exchange snapshots written about every quarter hour. Nothing else explains itself above the chart.

The live frame draws the session from its opening snapshot as candles. A snapshot carries one price, so a candle that saw a single write opens at the price last seen and closes at the new one, which makes the move visible without inventing a range that was never traded. The opening snapshot holds the day's cumulative high and low, so it is drawn from the open to the first sample and never as a five-minute range. The price scale and the time axis follow the samples that exist and widen as new ones arrive; the newest candle stays in view, and a zoom the reader set is left alone.

The daily frame carries today's session as a live, faded candle built from the same snapshots, so the newest close is today's price rather than the previous session's. It is excluded from every overlay calculation until it closes.

Levels on the live frame come from the last closed daily session, since that is what the engine publishes, and the automatic decision checks them against the newest live price. A breakout the live price has fallen back under stays named, with a note that only a daily close invalidates it. The averages and RSI belong to the daily frame.

The frame re-reads the feed every five minutes without reloading the page and keeps the current zoom, pan position and layer choices. When today's file is missing it walks back through the last trading days and names the session it found, saying the market is closed; when no session file exists at all it says so.
