#!/usr/bin/env python3
"""How often each stock actually reaches its buy zone, and how far it moves in a session.

For every symbol with enough history this measures, over the sessions on record:
  pf  the share of sessions whose low reached the accumulation zone floor
      (the lowest low of the 30 sessions before the session)
  pl  the share of sessions whose low reached the previous close minus half the
      average daily range of the 14 sessions before the session
  rp  the average daily range as a percentage of the previous close
  ra  the same average daily range in pounds, for a stop placed below a level
  n   the sessions measured

The floor and the 14-session range are always built from the sessions before the one being
measured, so no session is measured with its own outcome in the numbers it is judged by.

usage: zone_stats.py [OUT]   (default <repo>/zonestats.json)
"""
import datetime, json, os, sys, urllib.request

APP_BARS = 'https://egxlens.github.io/app/bars.json'
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
NEED = 40


def load_bars():
    req = urllib.request.Request(APP_BARS, headers={'User-Agent': 'Mozilla/5.0'})
    d = json.loads(urllib.request.urlopen(req, timeout=60).read())
    series = {}
    for sym, rows in (d.get('bars') or {}).items():
        series[sym] = {int(r[0]): (float(r[1]), float(r[2]), float(r[3]), float(r[4])) for r in rows if len(r) >= 5}
    # our own bars carry the sessions the app file has not published yet
    bdir = os.path.join(ROOT, 'bars')
    for f in sorted(os.listdir(bdir)) if os.path.isdir(bdir) else []:
        if not f.endswith('.json'):
            continue
        try:
            d2 = json.load(open(os.path.join(bdir, f), encoding='utf-8'))
        except Exception:
            continue
        sym = d2.get('sym') or f[:-5]
        for r in d2.get('bars') or []:
            k = int(str(r[0]).replace('-', ''))
            series.setdefault(sym, {}).setdefault(k, (float(r[1]), float(r[2]), float(r[3]), float(r[4])))
    return series


def measure(ser):
    ds = sorted(ser)
    if len(ds) < NEED + 30:
        return None
    hits_floor = hits_low = 0
    rp = ra = 0.0
    n = 0
    for i in range(NEED, len(ds)):
        prev = ser[ds[i - 1]]
        if prev[3] <= 0:
            continue
        rng = sum(ser[ds[j]][1] - ser[ds[j]][2] for j in range(i - 14, i)) / 14.0
        if rng <= 0:
            continue
        floor = min(ser[ds[j]][2] for j in range(i - 30, i))
        low = ser[ds[i]][2]
        n += 1
        if low <= floor:
            hits_floor += 1
        if low <= prev[3] - 0.5 * rng:
            hits_low += 1
        rp += rng / prev[3] * 100.0
        ra += rng
    if n < 60:
        return None
    return {'pf': round(100.0 * hits_floor / n, 1), 'pl': round(100.0 * hits_low / n, 1),
            'rp': round(rp / n, 2), 'ra': round(ra / n, 4), 'n': n}


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'zonestats.json')
    series = load_bars()
    res, last = {}, ''
    for sym, ser in series.items():
        m = measure(ser)
        if not m:
            continue
        res[sym] = m
        last = max(last, str(max(ser)))
    doc = {'generated': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
           'bars_through': last, 'symbols': res}
    json.dump(doc, open(out, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('ZONESTATS %d symbols, bars through %s, %d bytes' % (len(res), last, os.path.getsize(out)))


if __name__ == '__main__':
    main()
