#!/usr/bin/env python3
"""Record one poll of the exchange's market-watch feed and rebuild the session's candles.

The feed gives one row per listed stock: last price, the session's cumulative high, low and
volume, and the feed's own write time (minute resolution, about 15 minutes behind the clock).
One run of this script = one poll. Every poll is kept in intraday/points-<date>.jsonl
(append-only, deduped on the feed's write time) and intraday/candles-<date>.json is rebuilt
from all the points of that session at 5, 15, 30 and 60 minutes.

Candles are built on exchange time, never on our clock: the interval high is the new
cumulative high when it moved and the last price when it did not, and an interval's volume is
the difference between the last cumulative volume inside it and the one before it.

Outside the session (Sunday to Thursday, 10:00-14:40 Cairo) the script prints SKIP and exits 0,
so the workflow can fire on a fixed cron all year without recording anything at night or on a
holiday the exchange is shut for (a shut market keeps its last write time, so no point is added).

usage: intraday_record.py [OUTDIR] [--force]
"""
import datetime, json, os, sys, urllib.request

FEED = ('https://beta.egx.com.eg/api/bff/egx/market-watch'
        '?Page=1&PageSize=400&SortBy=value&SortDescending=true')
H = {'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json',
     'x-egx-bff-request': '1', 'x-egx-bff-client': 'web'}
WINDOWS = (5, 15, 30, 60)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))


def cairo_now():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo('Africa/Cairo')).replace(tzinfo=None)
    except Exception:
        return datetime.datetime.utcnow() + datetime.timedelta(hours=2)


def fetch_rows():
    req = urllib.request.Request(FEED, headers=H)
    raw = urllib.request.urlopen(req, timeout=25).read()
    feed = json.loads(raw.decode('utf-8'))
    rows = feed['data']['data'] if isinstance(feed.get('data'), dict) else feed['data']
    out = []
    for r in rows:
        sym = (r.get('reuters') or '').replace('.CA', '').strip()
        wt = str(r.get('writeTime') or '')
        if not sym or len(wt) < 12 or not wt.isdigit():
            continue
        try:
            out.append({'s': sym, 't': wt[8:12], 'wt': wt,
                        'p': float(r.get('closePrice') or 0),
                        'h': float(r.get('high') or 0),
                        'l': float(r.get('low') or 0),
                        'v': int(r.get('volume') or 0),
                        'val': float(r.get('value') or 0)})
        except (TypeError, ValueError):
            continue
    return out


def append_points(path, rows):
    have = {}
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            try:
                d = json.loads(line)
                have[d['s']] = d['t']
            except Exception:
                pass
    added = 0
    with open(path, 'a', encoding='utf-8') as f:
        for r in rows:
            if have.get(r['s']) == r['t']:
                continue
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
            added += 1
    return added


def load_points(path):
    pts = {}
    if not os.path.exists(path):
        return pts
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        pts.setdefault(d['s'], []).append([d['t'], d['p'], d['h'], d['l'], d['v'], d.get('val', 0)])
    return pts


def candles_for(series, minutes):
    out, prev_hi, prev_lo, prev_vol, prev_val, bucket, cur = [], None, None, None, None, None, None
    for t, p, hi, lo, vol, val in series:
        b = (int(t[:2]) * 60 + int(t[2:])) // minutes
        iv_hi = hi if (prev_hi is None or hi > prev_hi) else p
        iv_lo = lo if (prev_lo is None or lo < prev_lo) else p
        dv = 0 if prev_vol is None else max(0, vol - prev_vol)
        dval = 0.0 if prev_val is None else max(0.0, val - prev_val)
        prev_hi, prev_lo, prev_vol, prev_val = max(hi, prev_hi or hi), min(lo, prev_lo or lo), vol, val
        if bucket != b:
            if cur:
                out.append(cur)
            bucket = b
            cur = {'t': '%02d:%02d' % (b * minutes // 60, b * minutes % 60),
                   'o': p, 'h': iv_hi, 'l': iv_lo, 'c': p, 'v': dv, 'val': round(dval, 2)}
        else:
            cur['h'] = max(cur['h'], iv_hi)
            cur['l'] = min(cur['l'], iv_lo)
            cur['c'] = p
            cur['v'] += dv
            cur['val'] = round(cur['val'] + dval, 2)
    if cur:
        out.append(cur)
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    force = '--force' in sys.argv[1:]
    outdir = args[0] if args else os.path.join(ROOT, 'intraday')
    now = cairo_now()
    if not force:
        if now.weekday() in (4, 5):
            return print('SKIP weekend')
        hm = now.strftime('%H:%M')
        if hm < '10:00' or hm > '14:40':
            return print('SKIP outside session', hm)
    rows = fetch_rows()
    if not rows:
        return print('SKIP feed empty')
    wt_all = max(r['wt'] for r in rows)
    d8 = wt_all[:8] if wt_all[:8].isdigit() else now.strftime('%Y%m%d')
    date = d8[:4] + '-' + d8[4:6] + '-' + d8[6:8]
    os.makedirs(outdir, exist_ok=True)
    ppath = os.path.join(outdir, 'points-%s.jsonl' % date)
    added = append_points(ppath, rows)
    pts = load_points(ppath)
    candles = {str(m): {s: candles_for(series, m) for s, series in pts.items()} for m in WINDOWS}
    cpath = os.path.join(outdir, 'candles-%s.json' % date)
    json.dump({'date': date, 'built_at': now.strftime('%Y-%m-%dT%H:%M'), 'feed_write': wt_all[8:12],
               'symbols': len(pts), 'minutes': candles},
              open(cpath, 'w', encoding='utf-8'), ensure_ascii=False)
    print('POINTS %s +%d points, %d symbols, feed %s-%s'
          % (date, added, len(pts), min(s[0][0] for s in pts.values()), max(s[-1][0] for s in pts.values())))


if __name__ == '__main__':
    main()
