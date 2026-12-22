#!/usr/bin/env python3
"""Compute the two levels the app's pick payload does not carry.

Far target  = the next resistance above the engine's own near target (t1).
Speculative = the next resistance above the far target, or the 1-year high
              when no further resistance exists in the data.

The resistance ladder is the app's own: swing highs and lows over the last
126 sessions with a 2-left / 2-right window, plus the 21-session classic
pivot (2*P - Low / 2*P - High), rounded to 3 decimals, deduped, filtered to
levels above the session close and sorted ascending.  It is a straight port
of the level function shipped in the app, and it is checked against the
engine's published t1 on every run: if the nearest resistance does not
reproduce t1, the symbol is flagged in the output instead of being trusted
silently.

Which symbols: the app's CARDS payload first, because every stock the app draws a
card for carries its own t1 there. Anything the app only has a STATE for (a plan
without a card) falls back to that state's target, and the engine's pick list is
the last resort. The source used to be the pick list alone, which left the whole
session without levels whenever the engine published no pick.

Bars come from the same public source the app reads for its own daily chart
(Yahoo Finance chart API, SYM.CA, 1y daily).  The last bar is replaced with
the exchange snapshot row when the two cover the same session, so the
session close is the official one.

Output: levels.json next to index.html.
"""
import json, os, time, urllib.request, urllib.error, datetime
from concurrent.futures import ThreadPoolExecutor

FEED = "https://egxlens.github.io/app/"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}.CA?range=1y&interval=1d"
JINA = "https://r.jina.ai/"
UA = "Mozilla/5.0 (compatible; deepmissr-levels/1.0)"
SPEC_GAP = 0.02   # how much wider than the far target a speculative target must be
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "levels.json")


def get(url, tries=4, timeout=25):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            last = "HTTP %s" % e.code
            if e.code in (429, 403, 502, 503):
                time.sleep(2 + 3 * i)
                continue
            raise
        except Exception as e:  # noqa: BLE001
            last = "%s: %s" % (type(e).__name__, e)
            time.sleep(1 + 2 * i)
    raise RuntimeError("failed %s (%s)" % (url, last))


def get_json(url):
    txt = get(url)
    i = txt.find("{")
    if i < 0:
        raise RuntimeError("no json in %s" % url)
    return json.loads(txt[i:])


def bars_for(sym, feed_row, session):
    try:
        doc = get_json(YAHOO.format(sym=sym))
    except Exception:
        doc = get_json(JINA + YAHOO.format(sym=sym))
    res = (doc.get("chart") or {}).get("result") or []
    if not res:
        raise RuntimeError("no chart result")
    res = res[0]
    ts = res.get("timestamp") or []
    q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    bars = []
    for i, t in enumerate(ts):
        try:
            o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
            v = (q.get("volume") or [None] * len(ts))[i] or 0
        except Exception:
            continue
        if None in (o, h, l, c):
            continue
        bars.append({"t": int(t), "d": datetime.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d"),
                     "o": float(o), "h": float(h), "l": float(l), "c": float(c), "v": float(v)})
    if not bars:
        raise RuntimeError("no usable bars")
    if feed_row:
        row = {"t": bars[-1]["t"], "d": session, "o": float(feed_row["openPrice"]), "h": float(feed_row["high"]),
               "l": float(feed_row["low"]), "c": float(feed_row["closePrice"]), "v": float(feed_row.get("volume") or 0)}
        if bars[-1]["d"] == session:
            bars[-1] = row
        elif bars[-1]["d"] < session:
            bars.append(row)
    return bars


def r3(x):
    return round(x * 1000) / 1000


def ladder(bars):
    t = bars[-126:]
    last = bars[-1]["c"]
    highs, lows = [], []
    for p in range(2, len(t) - 2):
        h, l = t[p]["h"], t[p]["l"]
        if h == max(b["h"] for b in t[p - 2:p + 3]):
            highs.append(h)
        if l == min(b["l"] for b in t[p - 2:p + 3]):
            lows.append(l)
    a = bars[-21:]
    hi = max(b["h"] for b in a)
    lo = min(b["l"] for b in a)
    cl = a[-1]["c"]
    piv = (hi + lo + cl) / 3
    highs.append(2 * piv - lo)
    lows.append(2 * piv - hi)
    sup = sorted({r3(x) for x in lows if x < last}, reverse=True)
    res = sorted({r3(x) for x in highs if x > last})
    return last, sup, res


def main():
    snap = get_json(FEED + "snap.json?v=%d" % int(time.time()))
    session = snap.get("SNIPER_LAST_DATE")
    prices = snap.get("EGX_SNAPSHOT_PRICES") or {}
    cards = snap.get("CARDS") or {}
    states = ((snap.get("STATES") or {}).get("s") or {})
    picks = [p for p in (snap.get("SNIPER_PICKS") or []) if (p.get("cl") or {}).get("n", 0) >= 1]

    # Symbol source, in order of how close it is to what the app itself shows:
    #   card  the app's own card, which carries t1 (every stock it draws a card for)
    #   state the app's plan for a stock it has no card for: its target is the t1
    #   pick  the engine's pick list, kept as a last resort
    # A session with no picks is therefore still computed instead of being skipped.
    universe = {}
    for sym, c in cards.items():
        if isinstance(c, dict) and c.get("t1") is not None:
            universe[sym] = {"t1": c["t1"], "entry": c.get("e"), "src": "card"}
    for sym, st in states.items():
        if sym in universe or not isinstance(st, dict):
            continue
        if st.get("target") is not None:
            universe[sym] = {"t1": st["target"], "entry": st.get("entry"), "src": "state"}
    for p in picks:
        if p.get("sym") and p["sym"] not in universe and p.get("t1") is not None:
            universe[p["sym"]] = {"t1": p["t1"], "entry": p.get("entry"), "src": "pick"}
    src_n = {"card": 0, "state": 0, "pick": 0}
    for m in universe.values():
        src_n[m["src"]] += 1
    out = {"v": 1, "session": session,
           "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "source": "yahoo chart SYM.CA 1y daily, last bar replaced by the exchange snapshot row",
           "method": "swing highs 2/2 over 126 sessions + 21-session classic pivot; far = next resistance above t1; spec = first resistance at least %.0f%% above far, else the 1y high, else none" % (SPEC_GAP * 100),
           "symbols": {}, "errors": {}}
    def local_bars(sym):
        # setups.py already fetched and cleaned every bar it needed for this session
        # and wrote them next to the page; reuse them instead of hitting the network
        # once per symbol again.
        path = os.path.join(HERE, "..", "bars", sym + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except Exception:  # noqa: BLE001
            return None
        if doc.get("session") != session:
            return None
        rows = doc.get("bars") or []
        if len(rows) < 30:
            return None
        return [{"d": b[0], "o": b[1], "h": b[2], "l": b[3], "c": b[4], "v": b[5]} for b in rows]

    def compute(item):
        sym, meta = item
        bars = local_bars(sym) or bars_for(sym, prices.get(sym), session)
        last, sup, res = ladder(bars)
        t1 = meta["t1"]
        entry = meta["entry"] or last
        far = spec = None
        far_src = spec_src = None
        up = [x for x in res if x > t1 * 1.0005]
        if up:
            far, far_src = up[0], "resistance"
        # a speculative target has to be meaningfully wider than the far one: the
        # first resistance at least SPEC_GAP above it, else the year's high, else
        # nothing (the card then says so instead).
        up2 = [x for x in res if far and x >= far * (1 + SPEC_GAP)]
        if up2:
            spec, spec_src = up2[0], "resistance"
        elif far:
            full = bars if len(bars) > 150 else bars_for(sym, prices.get(sym), session)
            yh = r3(max(b["h"] for b in full))
            if yh >= far * (1 + SPEC_GAP):
                spec, spec_src = yh, "1y-high"
        match = bool(res) and abs(res[0] - t1) <= max(0.011, abs(t1) * 0.004)
        return sym, {"entry": entry, "t1": t1, "near": t1, "far": far, "spec": spec,
                     "far_src": far_src, "spec_src": spec_src,
                     "res0": res[0] if res else None, "t1_match": match,
                     "res": res[:6], "sup": sup[:3], "bars": len(bars),
                     "last_bar": bars[-1]["d"], "src": meta["src"]}

    def job(item):
        try:
            return compute(item)
        except Exception as e:  # noqa: BLE001
            return item[0], "%s: %s" % (type(e).__name__, e)

    if universe:
        with ThreadPoolExecutor(max_workers=10) as ex:
            for sym, res in ex.map(job, sorted(universe.items())):
                if isinstance(res, str):
                    out["errors"][sym] = res
                else:
                    out["symbols"][sym] = res
    if not out["symbols"]:
        # Never replace a good file with an empty run: the site would silently lose
        # every computed level.  A session where the engine published no picks is a
        # normal state, not an error: exit cleanly and leave the existing file alone,
        # so the scheduled workflow stays green and simply commits nothing.
        print("session %s: the app published no cards, states or picks, so there is "
              "nothing to compute; keeping the existing levels.json untouched" % session)
        return
    body = json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(body + "\n")
    ok = len(out["symbols"])
    far_n = sum(1 for v in out["symbols"].values() if v["far"])
    spec_n = sum(1 for v in out["symbols"].values() if v["spec"])
    # The card's t1 is the app's own target, so the ladder's nearest resistance does
    # not have to equal it; the count is a diagnostic, not a gate.
    mism = sum(1 for v in out["symbols"].values() if not v["t1_match"])
    print("session %s: %d/%d symbols (cards %d, states %d, picks %d), far %d, spec %d, "
          "ladder-vs-card t1 differs on %d, errors %d"
          % (session, ok, len(universe), src_n["card"], src_n["state"], src_n["pick"],
             far_n, spec_n, mism, len(out["errors"])))


if __name__ == "__main__":
    main()
