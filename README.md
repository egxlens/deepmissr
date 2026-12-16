# DEEPMISSR

A phone-first Arabic page for the Egyptian Exchange: each session, the stocks that passed the measured conditions, why each one appeared, and which conditions it passed. Plus a public log of every idea and how it ended.

Static site, no build step. `index.html` is the whole app.

Data comes from the public feed published next to the app at `https://egxlens.github.io/app/`: `snap.json`, `movers_today.json`, `live.json`, `drop.json`, `hits.json`, `sharia.json`, `engine.json`. Nothing is copied from any other site: the layout, code, design and text here are our own.

Nothing here is a recommendation.

## The two computed levels

The feed's pick payload carries the stop and one target (`t1`). The site also shows a far target and a speculative target. Those two are computed here, in `tools/levels.py`, and written to `levels.json`:

- the resistance ladder is the app's own: swing highs and lows over the last 126 sessions (2 bars either side) plus the 21-session classic pivot, deduped and sorted above the session close;
- far target = the next resistance above the engine's `t1`; speculative target = the next resistance above that, or the 1-year high when there is no further resistance;
- every run checks the ladder against the engine's published `t1` and records `t1_match` per symbol. If the nearest resistance stops reproducing `t1`, the run says so instead of trusting the numbers silently.

`.github/workflows/levels.yml` reruns it after each session (Sun-Thu, 14:15 and 16:15 UTC) and commits the file. The site only uses `levels.json` when its `session` equals the live snapshot date; otherwise the two levels show a dash and say they are not available for that session.
