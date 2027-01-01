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
    # Irregular dates: write "Dates: Sun 24 Jan, 21 Feb, 21 Mar ..." in recurrence_detail and exactly those days are used
    # (month names in order; the year rolls over after December, starting from next_date's year).
    ml = re.search(r'(?i)\bdates:\s*(.+)', rec)
    if ml:
        MON = {m: i + 1 for i, m in enumerate('jan feb mar apr may jun jul aug sep oct nov dec'.split())}
        listed, y, last = [], nd.year, None
        for dd, mon in re.findall(r'(?i)(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*', ml.group(1)):
            try: day = dt.date(y, MON[mon.lower()], int(dd))
            except ValueError: continue
            if last and day < last:
                y += 1; day = dt.date(y, MON[mon.lower()], int(dd))
            listed.append(day); last = day
        shut_l = CLOSED.get(g(r, 'id'), [])
        if len(listed) >= 2:
            return [x for x in listed if x not in BANK and not any(a <= x <= b for a, b in shut_l) and (not ex or x <= ex)] or [nd]
    if monthly_next(rec, TODAY):
        out, cur = [], max(nd, TODAY)
        shut_m = CLOSED.get(g(r, 'id'), [])
        while len(out) < 4:
            m = monthly_next(rec, cur)
            if not m or m > end: break
            if not any(a <= m <= b for a, b in shut_m): out.append(m)
            cur = m + dt.timedelta(days=1)
        return out
    one_off = freq.startswith('one') or freq.startswith('annual')
    if one_off and (not ex or ex <= nd): return [nd]
    wds = weekdays(rec)
    start = max(nd, TODAY)
    if not wds:
        if one_off and ex:
            shut0 = CLOSED.get(g(r, 'id'), [])
            days = [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]
            return [x for x in days if not any(a <= x <= b for a, b in shut0)] or [nd]
        return [nd]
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


# ---------- guides: curated views of the live list (built here, so they update with every rebuild) ----------
PXU = lambda i: f'https://images.pexels.com/photos/{i}/pexels-photo-{i}.jpeg?auto=compress&cs=tinysrgb&w=640&h=440&fit=crop'
SUBSCRIBE_URL = ''   # paste a Mailchimp (or similar) sign-up link here later; until then the button opens an email to Emma
def subscribe_box():
    href = SUBSCRIBE_URL or 'mailto:hi@thelittlelocal.org?subject=Keep%20me%20in%20the%20loop&body=Hi%20Emma%2C%20please%20keep%20me%20in%20the%20loop%20about%20The%20Little%20Local.'
    return ('<aside class="subscribe"><div><h2>Stay in the loop</h2><p>New guides and new corners of Waltham Forest are on the way. '
            'Leave your email and we\u2019ll let you know when there\u2019s something new.</p></div>'
            f'<a class="btn" href="{esc(href)}">Keep me posted</a></aside>')
def gcard(e, num=None):
    ds = [x for x in e['dates'] if x >= TODAY.isoformat()]
    t = (e['start'] + ('\u2013' + e['end'] if e['end'] and e['end'] != 'Various' else '')) if e['start'] else ''
    ages = e['ages'] or ', '.join(e['bands'])
    return (f'<a class="card" href="{B}/e/{esc(e["slug"])}/">'
            f'<div class="art" data-type="{esc(e["type"])}" data-name="{esc(e["name"])}" data-ages="{esc(e["ages"])}" data-id="{esc(e["id"])}" data-date="{ds[0] if ds else ""}">'
            + (f'<span class="rank" aria-label="Number {num}">{num}</span>' if num else '') + '</div>'
            f'<div class="body"><h3>{esc(e["name"])}</h3><span class="m">{esc(e["venue"])}</span>'
            f'<span class="m">{esc(e["area"])}{(" \u00b7 " + esc(ages)) if ages else ""}</span>'
            f'<span class="m">{esc(e["when"])}{(" \u00b7 " + esc(t)) if t else ""}</span>'
            f'<span class="c"><span>{esc(e["cost"])}</span></span></div></a>')
def series_key(e): return (re.sub(r'\s+(at|@)\s+.*$|\s+[-\u2013:]\s+.*$|\s*\(.*\)\s*$', '', e['name'].lower()).strip(), e['type'])
def pick_varied(cands, n, per_type=2, per_area=4):
    chosen, seen, tc, ac = [], set(), {}, {}
    for cap in (per_type, per_type + 1, 99):
        for e in cands:
            if len(chosen) >= n: return chosen
            if e in chosen or series_key(e) in seen: continue
            if tc.get(e['type'], 0) >= cap or ac.get(e['area'], 0) >= per_area: continue
            chosen.append(e); seen.add(series_key(e)); tc[e['type']] = tc.get(e['type'], 0) + 1; ac[e['area']] = ac.get(e['area'], 0) + 1
    return chosen
BABY = re.compile(r'(?i)baby|babies|toddler|newborn|under\s*[1-3]|months')
def is_little(e): return bool({'Under 1', '1\u20133 years'} & set(e['bands'])) or bool(BABY.search(e['ages'] + ' ' + e['name']))
SPORTS = [('Football', r'football|soccer|ballers'), ('Gymnastics and movement', r'gymnast|tumble|movement|acro'), ('Swimming', r'swim|splash'),
          ('Dance and ballet', r'danc|ballet'), ('Martial arts', r'karate|judo|martial|taekwondo|kung'), ('Multi-sport and other', r'sport|tennis|rugby|cricket|multi|athlet|cycl|climb|yoga')]
def sport_of(e):
    s = e['name'] + ' ' + e['type']
    for label, rx in SPORTS:
        if re.search(rx, s, re.I): return label
def is_under5(e):
    if e['bands']: return bool({'Under 1', '1\u20133 years', '3\u20135 years', 'All ages'} & set(e['bands']))
    m = re.search(r'\d+', e['ages'] or ''); return not m or int(m.group()) < 5

def open_groups(groups, prefix):
    """groups: [(label, blurb, photo_id, [events])]. A card per group; tapping it opens every session in that group underneath
    (app.js wires the buttons and hides the panels; without JavaScript all the panels simply show)."""
    cards, panels = [], []
    for i, (label, blurb, ph, es) in enumerate(groups):
        pid = f'{prefix}-{i}'
        cards.append(f'<button type="button" class="gcard gbtn" data-open="{pid}" aria-expanded="false" aria-controls="{pid}">'
                     f'<span class="gphoto" style="background-image:linear-gradient(180deg,rgba(0,0,0,0) 45%,rgba(0,0,0,.28)),url(\'{PXU(ph)}\')"></span>'
                     f'<span class="body"><span class="h3">{esc(label)}</span><span class="m">{len(es)} {"session" if len(es) == 1 else "sessions"}</span><span class="more-txt">Show all</span></span></button>')
        panels.append(f'<section class="kpanel" id="{pid}"><div class="kphead"><div><h3>{esc(label)}</h3>{f"<p class=sub>{esc(blurb)}</p>" if blurb else ""}</div>'
                      f'<button type="button" class="pill kclose" data-close="{pid}">Close</button></div><div class="grid">{"".join(gcard(e) for e in es[:36])}</div></section>')
    return '<div class="ggrid kinds">' + ''.join(cards) + '</div><div class="kpanels">' + ''.join(panels) + '</div>'

def sec(h, sub, cards): return f'<section class="gsec"><h2>{esc(h)}</h2>{f"<p class=sub>{esc(sub)}</p>" if sub else ""}<div class="grid">{"".join(cards)}</div></section>'
def see_all(href, text): return f'<p class="seeall"><a class="pill" href="{B}{href}">{esc(text)} \u2192</a></p>'
def weekday_name(iso_s): return DAYN[d(iso_s).weekday()]

G = []   # (slug, title, h1, intro, desc, count, body_html, photo_id)
# 1. Top 10 free things (Emma's pinned picks go first), with "ways in" group cards above
PINNED = [r'\bmille?\b']   # venue or name patterns Emma wants in the Top 10, in order. Edit this list to change them.
KIND = {'Stay & Play': ('Stay and plays', 8435791), 'Story & Reading': ('Story and rhyme times', 6393165), 'Music': ('Music and singing', 8363157),
        'Sensory': ('Sensory sessions', 6693308), 'Arts & Crafts': ('Craft sessions', 7898481), 'Sport': ('Sport and movement', 36871459), 'Fitness & Yoga': ('Yoga and fitness', 38430253)}
free = [e for e in events if e['band'] == 'Free']
free_sorted = sorted(free, key=lambda e: (not e['regular'], not e['verified'], e['dates'][0]))
pins = []
for rx in PINNED:
    hit = next((e for e in free_sorted if re.search(rx, e['venue'] + ' ' + e['name'], re.I)), None)
    print('Top 10 pin', rx, '->', (hit['name'] + ' @ ' + hit['venue']) if hit else 'NO MATCH (nothing pinned)')
    if hit and hit not in pins: pins.append(hit)
rest = pick_varied([e for e in free_sorted if e['regular'] and e not in pins] + [e for e in free_sorted if not e['regular'] and e not in pins], 10 - len(pins))
top = pins + rest
def kind_groups():
    out = []
    for t, (label, ph) in KIND.items():
        es = sorted([e for e in free if e['type'] == t], key=lambda e: (e['dates'][0], e['start'] or '99'))
        if len(es) >= 3: out.append((label, '', ph, es))
    return out
if len(top) >= 5:
    kc = kind_groups()
    G.append(('top-10-free-things-to-do-in-waltham-forest', 'Top Free Kids Events Waltham Forest',
        'Top Free Kids Events Waltham Forest',
        'Free events and activities for kids in Waltham Forest, from weekly sessions to one-off events. Too many stay and plays to choose between? Start with the kinds of session below.',
        'Top free kids events in Waltham Forest: stay and plays, story times, music and more across Walthamstow, Leyton, Leytonstone and Chingford.',
        len(free), ('<section class="gsec"><h2>Free, by kind</h2><p class="sub">Tap a kind of session to see every one.</p>' + open_groups(kc, 'free') + '</section>' if kc else '')
        + '<section class="gsec"><h2>Our picks to start with</h2><div class="grid">' + ''.join(gcard(e) for e in top) + '</div></section>' + see_all('/whats-on/?band=Free', f'See all {len(free)} free activities'), 32504627))
# 2. Baby and toddler events, grouped by what a parent is looking for
little = [e for e in events if is_little(e)]
CATS = [('Stay and plays', 'Drop-in play with other babies and toddlers. The easiest place to start.', lambda e: e['type'] == 'Stay & Play' or re.search(r'stay (and|&) play', e['name'], re.I), 'Stay & Play'),
        ('Sensory sessions', 'Lights, textures and sounds for the youngest explorers.', lambda e: e['type'] == 'Sensory' or re.search(r'sensory', e['name'], re.I), 'Sensory'),
        ('Music and singing', 'Songs, instruments and movement, from newborns up.', lambda e: e['type'] == 'Music' or re.search(r'music|sing|beeps|bells|rhythm', e['name'], re.I), 'Music'),
        ('Story and rhyme times', 'Short sessions of books, songs and rhymes, mostly in libraries.', lambda e: e['type'] == 'Story & Reading' or re.search(r'story|stories|rhyme', e['name'], re.I), 'Story & Reading'),
        ('Baby massage, yoga and movement', 'Calm, gentle classes for babies and their grown-ups.', lambda e: e['type'] == 'Fitness & Yoga' or re.search(r'massage|yoga|movement|tumble', e['name'], re.I), 'Fitness & Yoga'),
        ('Support and coffee', 'Feeding support, dads\u2019 groups and a chat over a hot drink.', lambda e: e['type'] == 'Caf\u00e9 & Social' or re.search(r'support|feeding|dads|coffee|new baby', e['name'], re.I), 'Caf\u00e9 & Social')]
if len(little) >= 6:
    groups, used = [], set()
    ordered = sorted(little, key=lambda e: (e['dates'][0], e['start'] or '99'))
    PH = {'Stay and plays': 8435791, 'Sensory sessions': 6693308, 'Music and singing': 8363157, 'Story and rhyme times': 6393165, 'Baby massage, yoga and movement': 38430253, 'Support and coffee': 39629993}
    for label, blurb, test, typ in CATS + [('More for little ones', '', lambda e: True, '')]:
        es = []
        for e in ordered:
            if e['id'] in used or not test(e): continue
            used.add(e['id']); es.append(e)
        if es: groups.append((label, blurb, PH.get(label, 32504627), es))
    parts = [open_groups(groups, 'baby')]
    G.append(('baby-and-toddler-events-waltham-forest', 'Baby and toddler events in Waltham Forest', 'Baby and toddler events in Waltham Forest',
        'Groups and classes for under-threes, sorted by what you\u2019re after. Term-time sessions pause in the school holidays, so check before you go.',
        'Baby and toddler groups and classes in Waltham Forest: stay and play, sensory, music, story time and baby massage in Walthamstow, Leyton, Leytonstone and Chingford.',
        len(little), ''.join(parts) + see_all('/whats-on/?age=Under%201', 'See every baby and toddler activity'), 8435791))
# 3. Rainy day: indoor things in the next 7 days
rain_days = [(TODAY + dt.timedelta(days=i)).isoformat() for i in range(7)]
indoor = [e for e in events if 'indoor' in e['io'].lower() and 'outdoor' not in e['io'].lower()]
parts, rain_n = [], set()
for i, day in enumerate(rain_days):
    es = sorted([e for e in indoor if day in e['dates']], key=lambda e: (e['band'] != 'Free', e['start'] or '99'))
    if es:
        parts.append(sec('Today' if i == 0 else 'Tomorrow' if i == 1 else nice(day), f'{len(es)} indoor activities', [gcard(e) for e in es[:6]])); rain_n |= {e['id'] for e in es}
if len(rain_n) >= 6:
    G.append(('rainy-day-activities-waltham-forest', 'Rainy day activities in Waltham Forest', 'Rainy day Waltham Forest',
        'Something dry to do with the children, for each of the next seven days. Free things come first. Pair it with the full list if you want to filter by area or age.',
        'Indoor things to do with kids in Waltham Forest this week: stay and plays, classes and library sessions, each day.',
        len(indoor), ''.join(parts) + see_all('/whats-on/?io=Indoor', 'See all indoor activities'), 7705713))
# 4. Under-5 sports
sporty = [e for e in events if sport_of(e) and is_under5(e)]
if len(sporty) >= 4:
    parts = []
    for label, _ in SPORTS:
        es = sorted([e for e in sporty if sport_of(e) == label], key=lambda e: (e['dates'][0], e['start'] or '99'))
        if es: parts.append(sec(label, f'{len(es)} sessions', [gcard(e) for e in es[:12]]))
    G.append(('under-5-sports-waltham-forest', 'Sports and movement for under-5s in Waltham Forest', 'Under 5 sports in Waltham Forest',
        'Thinking about which sport to try? Here are the football, gymnastics, swimming, dance and multi-sport sessions for under-fives, grouped by sport so you can compare what\u2019s nearby.',
        'Sports classes for under 5s in Waltham Forest: football, gymnastics, swimming, dance and multi-sport, in Walthamstow, Leyton, Leytonstone and Chingford.',
        len(sporty), ''.join(parts) + see_all('/whats-on/?type=Sport', 'See all sport activities'), 23944958))

# 5 and 6. Venue guides: places that are not on the calendar, read from site/venues.json (only approved places are in that file)
def listing_box():
    href = ('mailto:hi@thelittlelocal.org?subject=List%20my%20venue&body=Hi%2C%20I%27d%20like%20to%20suggest%20my%20venue%20for%20The%20Little%20Local.%0A%0A'
            'Name%3A%0AAddress%3A%0AOpening%20hours%3A%0APrices%3A%0AWebsite%3A%0A')
    return ('<aside class="subscribe"><div><h2>Want your place listed?</h2><p>Run a caf\u00e9, play space or venue for little ones in Waltham Forest? '
            'Tell us about it. We check every place before it goes up.</p></div>'
            f'<a class="btn" href="{href}">Get in touch</a></aside>')
NY_NOTE = ('<p class="warn"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
           '<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>'
           '<span><strong>New Year\u2019s Day:</strong> most places are closed on Friday 1 January. Check before you go.</span></p>') if TODAY <= dt.date(2027, 1, 1) else ''
try:
    with open(os.path.join(os.path.dirname(__file__), 'venues.json'), encoding='utf-8') as _fh: VENUES = json.load(_fh).get('venues', [])
except OSError: VENUES = []
EVBY = {e['id']: e for e in events}
VPHOTOS = {'free': [8435791, 7946407], 'coffee': [39629993, 7705713], 'cafes': [7705713, 3661456, 7946407]}
def vcard(v, i):
    ph = VPHOTOS.get(v['section'], VPHOTOS['cafes']); photo = ph[i % len(ph)]
    rows = ''.join(f'<span class="vrow"><b>{lab}</b>{esc(txt)}</span>' for lab, txt in (('Where', v['address']), ('When', v['hours']), ('Cost', v['cost'])) if txt)
    ev = EVBY.get(str(v.get('event_id') or ''))
    links = ''
    if v.get('link'): links += f'<a class="btn" href="{esc(v["link"])}" rel="noopener">{esc(v.get("link_text") or "Visit their page")}</a>'
    elif ev: links += f'<a class="btn" href="{B}/e/{esc(ev["slug"])}/">{esc(v.get("link_text_event") or "See it on our calendar")}</a>'
    return (f'<article class="card vcard"><div class="gphoto" style="background-image:url(\'{PXU(photo)}\')"></div><div class="body"><h3>{esc(v["name"])}</h3>'
            f'<span class="m">{esc(v["area"])}</span><p>{esc(v["note"])}</p>{rows}{links}'
            f'<span class="m vchk">Last checked {nice(v["checked"])}</span></div></article>')
def vsec(h, sub, vs):
    return sec(h, sub, [vcard(v, i) for i, v in enumerate(vs)]) if vs else ''
vf = [v for v in VENUES if 'meet-a-friend' in v['guides']]
free_v = [v for v in vf if v['section'] == 'free']; coffee_v = [v for v in vf if v['section'] == 'coffee']
if len(vf) >= 4:
    to_cafes = f'<p class="seeall"><a class="pill" href="{B}/guides/play-cafes-waltham-forest/">Play caf\u00e9s, where your child plays for a fee \u2192</a></p>'
    G.append(('meet-a-friend-with-your-kids-waltham-forest', 'Where to meet a friend with your kids in Waltham Forest', 'Where to meet a friend with your kids',
        'Places where you can have a coffee and a proper catch-up while the children play. Free places to turn up first, then coffee shops with toys.',
        'Where to meet a friend with toddlers in Waltham Forest: free drop-in play, caf\u00e9s with play areas and coffee shops with toys in Walthamstow and Leyton.',
        len(vf), NY_NOTE + vsec('Free, just turn up', 'No booking. Some ask for a small donation.', free_v)
        + vsec('Coffee shops with toys', 'A coffee for you, a toy corner for them.', coffee_v) + to_cafes + listing_box(), 7946407))
pc = [v for v in VENUES if 'play-cafes' in v['guides']]
if len(pc) >= 3:
    G.append(('play-cafes-waltham-forest', 'Play caf\u00e9s in Waltham Forest', 'Play caf\u00e9s in Waltham Forest',
        'Play caf\u00e9s charge for your child to play, and most want you to book ahead. Here are the ones we\u2019ve checked, with prices.',
        'Play caf\u00e9s in Waltham Forest: prices, opening times and booking for soft play and role play caf\u00e9s in Walthamstow.',
        len(pc), NY_NOTE + vsec('Book a session', 'You pay for your child to play. Grown-ups are usually included or free.', pc) + listing_box(), 3661456))

for slug_, title, h1, intro, gdesc, cnt, gbody, ph in G:
    ld = {'@context': 'https://schema.org', '@type': 'CollectionPage', 'name': title, 'description': gdesc, 'url': f'{SITE}/guides/{slug_}/'}
    page(f'/guides/{slug_}/', f'{title} | The Little Local', gdesc,
         f'<main id="app" class="wrap guide"><a class="back" href="{B}/guides/">\u2190 All guides</a><div class="ghead"><h1>{esc(h1)}</h1><p class="lead">{esc(intro)}</p>'
         '<p class="warn"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>'
         '<span>Organisers can change plans last minute. <strong>Please check</strong> their website before you go.</span></p></div>'
         + gbody + ('' if 'Want your place listed' in gbody else listing_box() + subscribe_box()) + '</main>',
         '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False) + '</script>')
BLURB = {'top-10-free-things-to-do-in-waltham-forest': 'Free sessions and events for little ones, across the borough.', 'baby-and-toddler-events-waltham-forest': 'Groups and classes for under-threes, day by day.', 'rainy-day-activities-waltham-forest': 'Something dry to do, each day this week.', 'under-5-sports-waltham-forest': 'Football, gymnastics, swimming and more, for little ones.', 'meet-a-friend-with-your-kids-waltham-forest': 'Coffee and a catch-up while the children play.', 'play-cafes-waltham-forest': 'Soft play and role play caf\u00e9s, with prices.'}
if G:
    hub = ''.join(f'<a class="gcard" href="{B}/guides/{s}/"><div class="gphoto" style="background-image:linear-gradient(180deg,rgba(0,0,0,0) 45%,rgba(0,0,0,.28)),url(\'{PXU(ph)}\')"></div>'
                  f'<div class="body"><h3>{esc(t)}</h3><span class="m">{esc(BLURB.get(s, ""))}</span></div></a>' for s, t, h, i, de, c, b, ph in G)
    page('/guides/', 'Guides to family life in Waltham Forest | The Little Local', 'Guides to free things, baby and toddler groups, rainy days and under-5s sports in Waltham Forest.',
         f'<main id="app" class="wrap guide"><div class="ghead"><h1>Guides</h1><p class="lead">Local guides for families with little ones in Waltham Forest.</p></div><div class="ggrid">{hub}</div>{subscribe_box()}</main>')
GUIDE_URLS = ['/guides/'] + [f'/guides/{g[0]}/' for g in G] if G else []
GUIDES_JS = '<script>window.GUIDES=' + json.dumps([{'slug': g[0], 'title': g[1], 'photo': g[7]} for g in G], ensure_ascii=False) + ';</script>'
print('Guides built:', ', '.join(f'{g[0]} ({g[5]})' for g in G) or 'none (not enough events yet)')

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

# the home page is written again now the guides are known, so it can show them
page('/', 'Kids Events Waltham Forest | Family Activities in E17, E10, E11 & E4', DESC, holiday_banner() + static_list("home", "Where are you taking your little local today?", "What's on for children in Waltham Forest in the next 7 days."), GUIDES_JS)

# sitemap, robots, custom domain
urls = ['/', '/whats-on/', '/about/'] + GUIDE_URLS + [f"/e/{e['slug']}/" for e in events]
open(os.path.join(out, 'sitemap.xml'), 'w').write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
    ''.join(f'<url><loc>{SITE}{u}</loc><lastmod>{TODAY.isoformat()}</lastmod></url>\n' for u in urls) + '</urlset>\n')
open(os.path.join(out, 'robots.txt'), 'w').write(f'User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n')
if not B: open(os.path.join(out, 'CNAME'), 'w').write('www.thelittlelocal.org\n')
for f in ('404.html',):
    p = os.path.join(out, f); txt = open(p).read().replace('{{BASE}}', B)
    open(p, 'w').write(txt)
print(f'{len(rows)} live rows -> {len(events)} events with upcoming dates -> {out}/ ({len(urls)} pages)')
