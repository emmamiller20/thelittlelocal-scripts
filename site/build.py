"""Build The Little Local website from the Airtable Events table.

Usage:
  python site/build.py                      # reads Airtable (needs AIRTABLE_TOKEN), writes ./public
  python site/build.py --csv events.csv     # reads a CSV export instead (for testing)
Options: --out DIR   --base /prefix (for a preview at github.io/<repo>)   --today YYYY-MM-DD

The table is found by its ID, so renaming the table or the base in Airtable is safe.
Only rows with status = Live are published. Nothing here writes to Airtable.
"""
import argparse, csv, datetime as dt, html, json, os, re, shutil, sys, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
from dates import weekdays, monthly_next, BANK, inhol

BASE_ID, TABLE_ID = 'appG42DbKfRJqFOLS', 'tbl3LCDYBHSR1gp17'
SITE = 'https://www.thelittlelocal.org'
HERE = os.path.dirname(os.path.abspath(__file__))

ap = argparse.ArgumentParser()
ap.add_argument('--csv'); ap.add_argument('--out', default='public'); ap.add_argument('--base', default='')
ap.add_argument('--today'); ap.add_argument('--no-geo', action='store_true')
A = ap.parse_args()
TODAY = dt.date.fromisoformat(A.today) if A.today else dt.datetime.now(dt.timezone.utc).date()
HORIZON = TODAY + dt.timedelta(days=120)
B = A.base.rstrip('/')

# ---------- read the data ----------
def from_airtable():
    tok = os.environ.get('AIRTABLE_TOKEN')
    if not tok: sys.exit('AIRTABLE_TOKEN is not set')
    rows, offset = [], None
    while True:
        q = {'pageSize': 100, 'filterByFormula': "{status}='Live'"}
        if offset: q['offset'] = offset
        url = f'https://api.airtable.com/v0/{BASE_ID}/{TABLE_ID}?' + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + tok})
        with urllib.request.urlopen(req, timeout=60) as r: data = json.load(r)
        for rec in data['records']:
            f = {k: (', '.join(v) if isinstance(v, list) else str(v)) for k, v in rec['fields'].items()}
            f.setdefault('id', rec['id']); rows.append(f)
        offset = data.get('offset')
        if not offset: return rows

rows = list(csv.DictReader(open(A.csv, encoding='utf-8'))) if A.csv else from_airtable()
g = lambda r, k: (r.get(k) or '').strip()
rows = [r for r in rows if g(r, 'status') == 'Live']

# Council series that have ended (Emma's standing rule, 20 Dec): the daily scraper lists them in
# state/hidden.json on the scraper-state branch; the website leaves them out. Nothing in Airtable changes.
# site/keep_showing.json lists ids Emma wants shown anyway.
def _ids(path):
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        return {str(k) for k in (data.keys() if isinstance(data, dict) else data)}
    except (FileNotFoundError, ValueError):
        return set()
HIDDEN = _ids(os.environ.get('HIDDEN_FILE', 'hidden.json')) - _ids(os.path.join(os.path.dirname(__file__), 'keep_showing.json'))
if HIDDEN:
    print('Left out (council says ended):', ', '.join(sorted(HIDDEN, key=lambda x: int(x) if x.isdigit() else 0)))
rows = [r for r in rows if str(g(r, 'id')) not in HIDDEN]

# ---------- dates ----------
def d(s):
    try: return dt.date.fromisoformat(s[:10])
    except Exception: return None
# Closed dates for regular sessions (e.g. a Christmas break): site/closures.json maps our event id to
# date ranges ["YYYY-MM-DD", "YYYY-MM-DD"]. Approved by Emma's Merge like any change; past ranges do nothing.
try:
    with open(os.path.join(os.path.dirname(__file__), 'closures.json'), encoding='utf-8') as _fh:
        CLOSED = {str(k): [(dt.date.fromisoformat(a), dt.date.fromisoformat(b)) for a, b in v['closed']]
                  for k, v in json.load(_fh).items() if not k.startswith('_')}
except FileNotFoundError:
    CLOSED = {}


def occurrences(r):
    nd, ex = d(g(r, 'next_date')), d(g(r, 'expiry_date'))
    freq, rec, term = g(r, 'frequency').lower(), g(r, 'recurrence_detail'), 'yes' in g(r, 'term_time').lower()
    if not nd: return []
    end = min(ex, HORIZON) if ex else HORIZON
    if monthly_next(rec, TODAY):
        out, cur = [], max(nd, TODAY)
        while len(out) < 4:
            m = monthly_next(rec, cur)
            if not m or m > end: break
            out.append(m); cur = m + dt.timedelta(days=1)
        return out
    one_off = freq.startswith('one') or freq.startswith('annual')
    if one_off and (not ex or ex <= nd): return [nd]
    wds = weekdays(rec)
    start = max(nd, TODAY)
    if not wds:
        return [start + dt.timedelta(days=i) for i in range((end - start).days + 1)] if one_off and ex else [nd]
    out, cur = [], start
    shut = CLOSED.get(g(r, 'id'), [])
    while cur <= end:
        if cur.weekday() in wds and cur not in BANK and not (term and inhol(cur)) \
                and not any(a <= cur <= b for a, b in shut): out.append(cur)
        cur += dt.timedelta(days=1)
    return out or [nd]

# ---------- tidy text ----------
INTERNAL = re.compile(r'(?i)(page not fully retrieved|confirm all details|incorrectly|inactive \d|expired|claude|\bCHECK\b|verify|unconfirmed|duplicate)')
def public_notes(t):
    keep = []
    for p in re.split(r'\s\|\s', t or ''):
        keep += [x for x in re.split(r'(?<=[.!?])\s+', p.strip()) if x and not INTERNAL.search(x)]
    return ' '.join(keep).strip()
def clean_when(t): return re.sub(r'(?i)\s*[–-]?\s*CHECK.*$', '', t or '').strip()
def tod(t):
    m = re.match(r'(\d{1,2}):(\d{2})', t or '')
    if not m: return ''
    h = int(m.group(1)); return 'Morning' if h < 12 else ('Afternoon' if h < 17 else 'Evening')
def slug(e):
    s = re.sub(r'[^a-z0-9]+', '-', (e['name'] + ' ' + e['venue']).lower()).strip('-')[:70].rstrip('-')
    return f"{s}-{e['id']}"
PC = re.compile(r'\b([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})\b', re.I)

events = []
for r in rows:
    occ = [x for x in occurrences(r) if x >= TODAY]
    if not occ: continue
    when = clean_when(g(r, 'recurrence_detail'))
    e = {'id': g(r, 'id'), 'name': g(r, 'event_name'), 'venue': g(r, 'venue_name'), 'address': g(r, 'address'),
         'area': g(r, 'area') or 'Various', 'type': g(r, 'event_type') or 'Activity', 'ages': g(r, 'age_range'),
         'bands': [b.strip() for b in g(r, 'age_band').split(',') if b.strip()], 'start': g(r, 'start_time'),
         'end': g(r, 'end_time'), 'cost': g(r, 'cost') or 'Contact provider', 'band': g(r, 'cost_band'),
         'booking': g(r, 'booking'), 'freq': g(r, 'frequency'),
         'when': (when if len(when) <= 60 else when[:57].rsplit(' ', 1)[0] + '…') or g(r, 'frequency'), 'whenFull': when,
         'term': 'yes' in g(r, 'term_time').lower(), 'link': g(r, 'link'), 'notes': public_notes(g(r, 'notes')),
         'io': g(r, 'indoor_outdoor'), 'tod': tod(g(r, 'start_time')), 'dates': [x.isoformat() for x in occ[:60]],
         'regular': not g(r, 'frequency').lower().startswith('one'), 'verified': bool(g(r, 'founder_verified')),
         'checked': g(r, 'last_verified')}
    m = PC.search(e['address']); e['pc'] = (m.group(1) + ' ' + m.group(2)).upper() if m else ''
    e['slug'] = slug(e); events.append(e)
events.sort(key=lambda e: (e['dates'][0], e['start'] or '99'))

# ---------- postcodes -> map positions (for "near me"), cached between runs ----------
cache_path = os.path.join(HERE, 'postcode_cache.json')
cache = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
if not A.no_geo:
    need = sorted({e['pc'] for e in events if e['pc'] and e['pc'] not in cache})
    for i in range(0, len(need), 100):
        try:
            body = json.dumps({'postcodes': need[i:i + 100]}).encode()
            req = urllib.request.Request('https://api.postcodes.io/postcodes', data=body, headers={'Content-Type': 'application/json'})
            for item in json.load(urllib.request.urlopen(req, timeout=30))['result']:
                res = item.get('result')
                cache[item['query'].upper()] = [round(res['latitude'], 5), round(res['longitude'], 5)] if res else None
        except Exception as ex:
            print('postcode lookup skipped:', ex)
    for oc in sorted({e['area'] for e in events if e['area'] != 'Various'} - set(cache)):
        try:
            res = json.load(urllib.request.urlopen(f'https://api.postcodes.io/outcodes/{oc}', timeout=30))['result']
            cache[oc] = [round(res['latitude'], 5), round(res['longitude'], 5)]
        except Exception as ex:
            print('outcode lookup skipped:', oc, ex)
    json.dump(cache, open(cache_path, 'w'), indent=0, sort_keys=True)
for e in events:
    e['geo'] = cache.get(e['pc']) or cache.get(e['area'])

# ---------- write the site ----------
out = A.out
if os.path.exists(out): shutil.rmtree(out)
shutil.copytree(os.path.join(HERE, 'static'), out)
json.dump(events, open(os.path.join(out, 'events.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
tpl = open(os.path.join(HERE, 'page.html'), encoding='utf-8').read()
# Put a short fingerprint on the stylesheet and script addresses, so a browser can never keep using an old copy after they change.
import hashlib
def _fp(name): return hashlib.md5(open(os.path.join(HERE, 'static', name), 'rb').read()).hexdigest()[:8]
for _n in ('style.css', 'app.js'):
    assert tpl.count('/' + _n + '"') == 1, _n
    tpl = tpl.replace('/' + _n + '"', '/' + _n + '?v=' + _fp(_n) + '"')
esc = lambda s: html.escape(str(s or ''), quote=True)
DAYN = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
nice = lambda s: (lambda x: f"{DAYN[x.weekday()][:3]} {x.day} {x.strftime('%b')}")(d(s))

def page(path, title, desc, body, extra_head='', canonical=None):
    h = tpl.replace('{{TITLE}}', esc(title)).replace('{{DESC}}', esc(desc)).replace('{{BASE}}', B)
    h = h.replace('{{CANON}}', SITE + (canonical or path)).replace('{{HEAD}}', extra_head).replace('{{BODY}}', body)
    full = os.path.join(out, path.strip('/'), 'index.html') if path != '/' else os.path.join(out, 'index.html')
    os.makedirs(os.path.dirname(full), exist_ok=True); open(full, 'w', encoding='utf-8').write(h)

DESC = 'Calendar of kids events, baby classes, stay-and-play sessions and family activities across Waltham Forest — Walthamstow, Leyton, Leytonstone and Chingford, filtered by distance, age and cost.'
# School-holiday notice at the top of Home and What's on. Shows itself between these dates (inclusive).
HOL_FROM, HOL_TO = dt.date(2026, 12, 20), dt.date(2027, 1, 4)
def holiday_banner():
    if not (HOL_FROM <= TODAY <= HOL_TO): return ''
    icon = ('<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/>'
            '<line x1="12" y1="16" x2="12.01" y2="16"/></svg>')
    return ('<div class="hol" id="hol" role="note"><div class="wrap in">' + icon +
            '<p>It\u2019s school holidays - <strong>double check with the organisers</strong> before heading out. '
            'And enjoy this festive season \U0001F384\u2728\U0001F385</p>'
            f'<button type="button" class="hol-x" aria-label="Dismiss this notice" data-until="{HOL_TO.isoformat()}">&times;</button></div></div>')

def static_list(view, h1, intro):
    """Plain-HTML list of the next 7 days, so crawlers and AI tools that don't run JavaScript still see real events.
    app.js replaces everything inside #app as soon as it loads, so visitors never see this."""
    parts = [f'<div class="wrap"><h1>{esc(h1)}</h1><p>{esc(intro)}</p>']
    for i in range(7):
        day = (TODAY + dt.timedelta(days=i)).isoformat()
        todays = [e for e in events if day in e['dates']]
        if not todays: continue
        label = 'Today' if i == 0 else 'Tomorrow' if i == 1 else nice(day)
        parts.append(f'<h2>{esc(label)} - {esc(nice(day))}</h2><ul>')
        for e in todays[:25]:
            t = (' - ' + e['start']) if e['start'] else ''
            parts.append(f'<li><a href="{B}/e/{esc(e["slug"])}/">{esc(e["name"])}</a> ({esc(e["venue"])}{esc(t)})</li>')
        parts.append('</ul>')
    parts.append('</div>')
    return f'<main id="app" data-view="{view}">' + ''.join(parts) + '</main>'

page('/', 'Kids Events Waltham Forest | Family Activities in E17, E10, E11 & E4', DESC, holiday_banner() + static_list("home", "Where are you taking your little local today?", "What's on for children in Waltham Forest in the next 7 days."))
page('/whats-on/', "What's on for kids in Waltham Forest | The Little Local", DESC, holiday_banner() + static_list("whatson", "What's on near you?", "Kids events, baby classes and family activities in Waltham Forest over the next 7 days."))
page('/about/', 'About | The Little Local', 'Why The Little Local exists, and how to get in touch.', open(os.path.join(HERE, 'about.html'), encoding='utf-8').read())

for e in events:
    t = (e['start'] + ('–' + e['end'] if e['end'] and e['end'] != 'Various' else '')) if e['start'] else ''
    up = [x for x in e['dates']][:8]
    web = e['link'].startswith('http')
    ld = {'@context': 'https://schema.org', '@type': 'Event', 'name': e['name'], 'startDate': up[0] + (('T' + e['start']) if re.match(r'^\d{2}:\d{2}$', e['start']) else ''),
          'eventAttendanceMode': 'https://schema.org/OfflineEventAttendanceMode', 'eventStatus': 'https://schema.org/EventScheduled',
          'location': {'@type': 'Place', 'name': e['venue'], 'address': e['address'] or e['area']},
          'description': (e['notes'] or f"{e['type']} in {e['area']}, Waltham Forest.")[:300], 'isAccessibleForFree': e['band'] == 'Free'}
    if web: ld['url'] = e['link']
    head = '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False).replace('</', '<\\/') + '</script>'
    body = f'''<main class="wrap"><a class="back" href="{B}/whats-on/">← Back to what’s on</a>
<article class="ev" data-id="{esc(e['id'])}"><div><div class="art big" data-type="{esc(e['type'])}" data-name="{esc(e['name'])}" data-ages="{esc(e['ages'])}" data-id="{esc(e['id'])}" data-date="{up[0]}"></div><h1>{esc(e['name'])}</h1>
<p class="lead">{esc(nice(up[0]))}{(' · ' + esc(t)) if t else ''}</p><p class="note">{esc(e['whenFull'] or e['when'])}{' · term time only' if e['term'] and 'term time' not in (e['whenFull'] or e['when'] or '').lower() else ''}</p>
<p class="warn"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg><span>Organisers can change plans last minute. <strong>Please check</strong> their website before you go.</span></p>
{f"<p>{esc(e['notes'])}</p>" if e['notes'] else ''}
{('<h2 class="h2s">Coming up</h2><ul class="dates">' + ''.join(f'<li>{esc(nice(x))}</li>' for x in up) + '</ul>') if len(up) > 1 else ''}</div>
<dl class="facts"><div><dt>Where</dt><dd>{esc(e['venue'])}<br><span class="note">{esc(e['address'])}</span><br><a href="https://www.google.com/maps/search/?api=1&amp;query={urllib.parse.quote(e['address'] or e['venue'])}" target="_blank" rel="noopener">Open in maps</a></dd></div>
<div><dt>Ages</dt><dd>{esc(e['ages'] or ', '.join(e['bands']) or 'All ages')}</dd></div><div><dt>Cost</dt><dd>{esc(e['cost'])}</dd></div>
{f"<div><dt>Booking</dt><dd>{esc(e['booking'])}</dd></div>" if e['booking'] else ''}
{(f'<div><a class="btn" href="{esc(e["link"])}" target="_blank" rel="noopener">Visit or book →</a></div>' if web else (f'<div><dt>Contact</dt><dd><a href="{esc(e["link"])}">{esc(re.sub(r"^(mailto|tel):", "", e["link"]))}</a></dd></div>')) if e['link'] else ''}
<div class="note">{esc(e['area'])}{(' · ' + esc(e['io'])) if e['io'] else ''}{(' · checked ' + esc(nice(e['checked']))) if d(e['checked']) else ''}{' · confirmed by Emma' if e['verified'] else ''}</div></dl></article></main>'''
    page(f"/e/{e['slug']}/", f"{e['name']} – {e['venue']} | The Little Local", (e['notes'] or f"{e['type']} for families in {e['area']}, Waltham Forest.")[:155], body, head)

# sitemap, robots, custom domain
urls = ['/', '/whats-on/', '/about/'] + [f"/e/{e['slug']}/" for e in events]
open(os.path.join(out, 'sitemap.xml'), 'w').write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
    ''.join(f'<url><loc>{SITE}{u}</loc><lastmod>{TODAY.isoformat()}</lastmod></url>\n' for u in urls) + '</urlset>\n')
open(os.path.join(out, 'robots.txt'), 'w').write(f'User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n')
if not B: open(os.path.join(out, 'CNAME'), 'w').write('www.thelittlelocal.org\n')
for f in ('404.html',):
    p = os.path.join(out, f); txt = open(p).read().replace('{{BASE}}', B)
    open(p, 'w').write(txt)
print(f'{len(rows)} live rows -> {len(events)} events with upcoming dates -> {out}/ ({len(urls)} pages)')
