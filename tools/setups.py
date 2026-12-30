#!/usr/bin/env python3
"""Ahmed's breakout / support / resistance system, computed for every stock.

His rule (16 Dec): a stock that broke out and confirmed entry — the last thing
on the stock is a breakout candle, or a breakout plus a green confirmation
candle on the daily frame.  Built on the same level ladder the app reads.

Definitions, and they are printed on the page itself:

    breakout     close above the highest high of the 20 sessions before it
    green        close >= open
    confirmation the session after a breakout is green, closes above the level
                 and its low never went back under it
    invalid      any close back under the level after the confirmation
    قرب          distance to the nearest level <= 2%
    لمس          the session's high or low reached the level within 0.5% of it
    اخترق        close above the resistance
    ارتد         touched the support and closed above it

Everything comes from the ladder in levels.py: swing highs and lows over the
last 126 sessions (2 bars either side) plus the 21-session classic pivot,
deduped, split around the session close.  No second detector is invented here.

Four levels, for every stock, same formulas as the rest of the site:
    stop = lowest low of the last 5 sessions - 0.3 x ATR(14)
    near = nearest resistance above the close
    far  = the next resistance above that
    spec = first resistance at least 2% above far, else the 1y high

Writes setups.json next to index.html.  Standard library only.
"""
import json, os, sys, time, datetime
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import levels as L

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'setups.json')
BARS_DIR = os.path.join(HERE, '..', 'bars')

NEAR_PCT = 2.0        # «قرب» = 2% or less
TOUCH_PCT = 0.5       # «لمس» = reached within 0.5% of the level
APPROACH_PCT = 1.0    # the stock came to the level: previous close at least 1% away
BOUNCE_PCT = 1.0      # «ارتد» = closed at least 1% back above the support, on a green candle
MAX_AGE = 5           # a confirmed setup stays on the list this many sessions
SPEC_GAP = 0.02


def r3(x):
    return round(x * 1000) / 1000


def clean(bars, feed_row, session):
    out = []
    for x in bars:
        if x['v'] == 0 and x['o'] == x['h'] == x['l'] == x['c']:
            continue
        out.append({'d': x['d'], 'o': x['o'], 'h': max(x['h'], x['o'], x['c']),
                    'l': min(x['l'], x['o'], x['c']), 'c': x['c'], 'v': x['v']})
    if feed_row and out:
        row = {'d': session, 'o': feed_row['openPrice'],
               'h': max(feed_row['high'], feed_row['openPrice'], feed_row['closePrice']),
               'l': min(feed_row['low'], feed_row['openPrice'], feed_row['closePrice']),
               'c': feed_row['closePrice'], 'v': feed_row.get('volume') or 0}
        if out[-1]['d'] == session:
            out[-1] = row
        elif out[-1]['d'] < session:
            out.append(row)
    return out


def atr(b, i, n=14):
    trs = []
    for k in range(max(1, i - n + 1), i + 1):
        trs.append(max(b[k]['h'] - b[k]['l'], abs(b[k]['h'] - b[k - 1]['c']), abs(b[k]['l'] - b[k - 1]['c'])))
    return sum(trs) / len(trs) if trs else None


def vol_ratio(b, i):
    vols = [x['v'] for x in b[max(0, i - 20):i] if x['v']]
    if not vols or not b[i]['v']:
        return None
    return round(b[i]['v'] / (sum(vols) / len(vols)), 2)


def touches(b, level, band=0.008):
    """The app's own touch counter: separate visits to the level in 126 sessions."""
    n, prev = 0, False
    for x in b[-126:]:
        hit = abs(x['l'] - level) / level <= band or (x['l'] <= level <= x['h'])
        if hit and not prev:
            n += 1
        prev = hit
    return n


def significant(sup, res, b, minimum=3):
    """Keep only levels the engine would use: visited at least `minimum` times."""
    sup = [x for x in sup if touches(b, x) >= minimum]
    res = [x for x in res if touches(b, x) >= minimum]
    return sup, res


def levels_for(b, i, entry, res=None):
    if res is None:
        _, _, res = L.ladder(b[:i + 1])
    near = next((x for x in res if x > entry * 1.0005), None)
    far = next((x for x in res if near and x > near * 1.0005), None)
    spec = next((x for x in res if far and x >= far * (1 + SPEC_GAP)), None)
    if spec is None:
        yh = r3(max(x['h'] for x in b[:i + 1]))
        if far and yh >= far * (1 + SPEC_GAP):
            spec = yh
    a = atr(b, i)
    stop = min(x['l'] for x in b[max(0, i - 4):i + 1]) - 0.3 * a if a else None
    return {'stop': r3(stop) if stop else None, 'near': near, 'far': far, 'spec': spec}


def analyse(sym, raw, feed_row, session, name, sector):
    b = clean(raw, feed_row, session)
    if len(b) < 46:
        return sym, None
    last = b[-1]
    _s, _r = L.ladder(b)[1], L.ladder(b)[2]
    sup, res = significant(_s, _r, b)
    if not sup:
        sup = _s
    if not res:
        res = _r
    sup0 = sup[0] if sup else None
    res0 = res[0] if res else None
    sd = round((1 - sup0 / last['c']) * 100, 2) if sup0 else None
    rd = round((res0 / last['c'] - 1) * 100, 2) if res0 else None

    # was a level reached in the last session, coming to it from a real distance?
    prev_close = b[-2]['c']
    touched = None
    if (res0 is not None and last['h'] >= res0 * (1 - TOUCH_PCT / 100)
            and abs(prev_close - res0) / res0 * 100 >= APPROACH_PCT):
        touched = 'res'
    if (sup0 is not None and last['l'] <= sup0 * (1 + TOUCH_PCT / 100)
            and abs(prev_close - sup0) / sup0 * 100 >= APPROACH_PCT):
        if touched is None or (res0 is not None and last['c'] <= res0):
            touched = 'sup'

    # the breakout machinery, on the last two sessions
    state, level, breakDate, confirmDate, breakPct, vr, ok = 'none', None, None, None, None, None, False
    for i in (len(b) - 1, len(b) - 2):
        if i < 21:
            continue
        lvl = max(x['h'] for x in b[i - 20:i])
        if not (b[i]['c'] > lvl and b[i - 1]['c'] <= lvl):
            continue
        level, breakDate = r3(lvl), b[i]['d']
        breakPct, vr = round((b[i]['c'] / lvl - 1) * 100, 2), vol_ratio(b, i)
        if i == len(b) - 1:
            state = 'broke'
        else:
            c = b[i + 1]
            ok = bool(c['c'] >= c['o'] and c['c'] > lvl and c['l'] >= lvl)
            confirmDate = c['d']
            state = 'broke_confirmed' if ok else 'broke_rejected'
        break

    # a bounce off support: reached the level, then closed back above it with a green candle
    if state == 'none' and sup0 is not None:
        prev = b[-2]
        green = last['c'] >= last['o']
        rejected = last['c'] >= sup0 * (1 + BOUNCE_PCT / 100)
        prev_touch = (prev['l'] <= sup0 * (1 + TOUCH_PCT / 100)
                      and prev['c'] >= sup0 * (1 + BOUNCE_PCT / 100) and prev['c'] >= prev['o'])
        if touched == 'sup' and rejected and green:
            state, level = 'bounced', r3(sup0)
        elif prev_touch and green and last['c'] > prev['c'] and abs(b[-3]['c'] - sup0) / sup0 * 100 >= APPROACH_PCT:
            state, level, confirmDate = 'bounced_confirmed', r3(sup0), last['d']

    lv = levels_for(b, len(b) - 1, last['c'], res)
    return sym, {'n': name, 'sec': sector, 'd': last['d'], 'c': r3(last['c']),
                 'o': r3(last['o']), 'h': r3(last['h']), 'l': r3(last['l']),
                 's': sup0, 'sd': sd, 'r': res0, 'rd': rd, 't': touched,
                 'st': state, 'lvl': level, 'bd': breakDate, 'cd': confirmDate,
                 'bp': breakPct, 'vr': vr, 'ok': ok,
                 'stop': lv['stop'], 'near': lv['near'], 'far': lv['far'], 'spec': lv['spec']}


def main():
    snap = L.get_json(L.FEED + 'snap.json?v=%d' % int(time.time()))
    session = snap['SNIPER_LAST_DATE']
    prices = snap.get('EGX_SNAPSHOT_PRICES') or {}
    syms = sorted(prices.keys())

    def job(sym):
        try:
            return sym, L.bars_for(sym, None, session)
        except Exception as e:  # noqa: BLE001
            return sym, e

    bars, errors = {}, {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=10) as ex:
        for sym, res in ex.map(job, syms):
            if isinstance(res, Exception):
                errors[sym] = '%s: %s' % (type(res).__name__, res)
            elif res:
                bars[sym] = res
    print('bars for %d of %d symbols in %.0fs' % (len(bars), len(syms), time.time() - t0))

    if not os.path.isdir(BARS_DIR):
        os.makedirs(BARS_DIR)
    for old in os.listdir(BARS_DIR):
        if old.endswith('.json'):
            os.remove(os.path.join(BARS_DIR, old))

    symbols, confirmed, waiting, watch, sniper = {}, [], [], [], []
    for sym in syms:
        raw = bars.get(sym)
        row = prices.get(sym, {})
        if not raw:
            # no exception was raised, so nothing else records why this symbol is absent
            errors.setdefault(sym, 'مفيش شموع للسهم في المصدر')
            continue
        s, e = analyse(sym, raw, row, session, row.get('nameA') or '', row.get('sectorA') or '')
        if not e:
            # analyse refuses a series shorter than 46 sessions; write that down instead of
            # dropping the symbol with no trace, so the site can say why it has no levels
            try:
                n = len(clean(raw, row, session))
            except Exception:
                n = 0
            errors[sym] = 'تاريخ السهم قصير — %d جلسة والحد الأدنى 46' % n
            continue
        symbols[sym] = e
        clean_bars = clean(raw, row, session)[-126:]
        with open(os.path.join(BARS_DIR, sym + '.json'), 'w', encoding='utf-8') as bf:
            bf.write(json.dumps({'sym': sym, 'session': session,
                                 'bars': [[x['d'], round(x['o'], 4), round(x['h'], 4),
                                           round(x['l'], 4), round(x['c'], 4), int(x['v'])]
                                          for x in clean_bars]}, ensure_ascii=False))
        st = e['st']
        if st == 'broke_confirmed':
            confirmed.append(sym)
        elif st == 'broke':
            waiting.append(sym)
        if st in ('broke', 'broke_confirmed', 'bounced', 'bounced_confirmed'):
            sniper.append(sym)
        else:
            near_r = e['rd'] is not None and e['rd'] <= NEAR_PCT
            near_s = e['sd'] is not None and e['sd'] <= NEAR_PCT
            if (near_r or near_s) and e['t'] is None:
                watch.append(sym)

    confirmed.sort(key=lambda s: (symbols[s]['cd'] or '', symbols[s]['vr'] or 0), reverse=True)
    waiting.sort(key=lambda s: symbols[s]['bp'] or 0, reverse=True)
    sniper.sort(key=lambda s: (symbols[s]['st'], symbols[s]['vr'] or 0), reverse=True)
    watch.sort(key=lambda s: min(symbols[s]['rd'] if symbols[s]['rd'] is not None else 99,
                                symbols[s]['sd'] if symbols[s]['sd'] is not None else 99))

    # The four lists above are recommendations, so they carry Sharia-compliant names
    # only (Ahmed's rule, 8 Dec 2026: every stock stays visible with its label, but
    # القناص and our recommendations show compliant stocks). The stock pages and the
    # `symbols` map stay complete, and each page keeps its label.
    try:
        sharia = L.get_json(L.FEED + 'sharia.json?v=%d' % int(time.time()))
        compliant = set(e['s'] for e in sharia['list'])
    except Exception as exc:
        raise SystemExit('no Sharia list, keeping the existing setups.json: %s: %s'
                         % (type(exc).__name__, exc))
    dropped = {'confirmed': [s for s in confirmed if s not in compliant],
               'waiting': [s for s in waiting if s not in compliant],
               'watch': [s for s in watch if s not in compliant],
               'sniper': [s for s in sniper if s not in compliant]}
    confirmed = [s for s in confirmed if s in compliant]
    waiting = [s for s in waiting if s in compliant]
    watch = [s for s in watch if s in compliant]
    sniper = [s for s in sniper if s in compliant]

    out = {'v': 1, 'session': session,
           'generated': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
           'defs': {'green': 'الإغلاق أكبر من أو يساوي الافتتاح',
                    'near': NEAR_PCT, 'touch': TOUCH_PCT, 'max_age': MAX_AGE,
                    'breakout': 'إغلاق فوق أعلى ٢٠ جلسة اللي قبلها',
                    'confirm': 'الشمعة اللي بعد الاختراق خضرا وتقفل فوق المستوى وأدناها ما ينزلش تحته',
                    'invalid': 'أي إغلاق يرجع تحت المستوى بعد التأكيد يلغي الحالة'},
           'universe': len(bars), 'snapshot_symbols': len(syms),
           'symbols': symbols,
           'lists': {'confirmed': confirmed, 'waiting': waiting, 'watch': watch, 'sniper': sniper},
           'sharia': {'source': sharia.get('publisher'), 'asof': sharia.get('asof'),
                      'list_size': len(compliant),
                      'applied_to': ['confirmed', 'waiting', 'watch', 'sniper'],
                      'note': 'القوايم دي توصيات، فبتعرض المطابق للشريعة بس. صفحة كل سهم بتفضل بليبلها.',
                      'filtered_out': dropped},
           'errors': errors}
    if not symbols:
        raise SystemExit('nothing computed, keeping the existing setups.json: %s' % errors)
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + '\n')
    print('session %s · universe %d · confirmed %d · waiting %d · watch %d · sniper %d'
          % (session, len(symbols), len(confirmed), len(waiting), len(watch), len(sniper)))
    print('sharia filter (%s, as of %s): dropped %s'
          % (sharia.get('publisher'), sharia.get('asof'),
             ', '.join('%s %d' % (k, len(v)) for k, v in dropped.items())))
    print('  confirmed:', ' '.join(confirmed) or '-')
    print('  waiting  :', ' '.join(waiting) or '-')
    print('  watch    :', ' '.join(watch[:20]) or '-')
    print('  sniper   :', ' '.join('%s(%s)' % (s, symbols[s]['st']) for s in sniper) or '-')


if __name__ == '__main__':
    main()
