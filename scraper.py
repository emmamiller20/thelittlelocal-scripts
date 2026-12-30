#!/usr/bin/env python3
"""
The Little Local - daily scraper.

Reads the Airtable Sources and Events tables once per run, checks the pages that are due,
and writes a plain-English report of anything new:
  * pages that have gone (dead links, on two different days)
  * changes to events we list (time, day, price, term time, cancelled, sold out, date moved)
  * possibly new events on source pages (new lines with a future date that has a year)
  * new council events for children in E4/E10/E11/E17

It never writes to Airtable or the website. Its memory (what it checked, what it already
reported, page photos) lives on the `scraper-state` branch, in the folder given by STATE_DIR.
Each finding is reported once. Claude turns findings into review cards; Emma approves; changes
go live only when she merges a pull request (see claude/how-changes-go-live.md).

Rules followed: claude/scraper-rules.md (future dates with a year, kids only, our areas).
"""
import datetime as dt
import hashlib
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site'))
from dates import BANK, inhol, monthly_next, weekdays  # noqa: E402  WF holidays; days named in a recurrence

BASE = 'appG42DbKfRJqFOLS'
EVENTS_TABLE = 'tbl3LCDYBHSR1gp17'
SOURCES_TABLE = os.environ.get('SOURCES_TABLE', 'Sources')
STATE = os.environ.get('STATE_DIR', 'memory')
TEST = os.environ.get('TEST', '').lower() in ('1', 'true', 'yes')
TODAY = dt.date.fromisoformat(os.environ['TODAY']) if os.environ.get('TODAY') else dt.datetime.now(dt.timezone.utc).date()
REPO_URL = 'https://github.com/' + os.environ.get('GITHUB_REPOSITORY', 'emmamiller20/thelittlelocal-scripts')
MAX_MINUTES = float(os.environ.get('MAX_MINUTES', '40'))
HOST_GAP = 2.5          # seconds between two visits to the same site
UA = 'Mozilla/5.0 (compatible; TheLittleLocalBot/1.0; +https://www.thelittlelocal.org/about/)'
BROWSER_HOSTS = ('happity.co.uk', 'classforkids.io', 'tidycal.com', 'bookwhen.com', 'churchsuite.com', 'eventbrite.co.uk',
                 'eventbrite.com', 'dice.fm', 'tickettailor.com', 'skiddle.com', 'ents24.com')
SKIP_HOSTS = ('facebook.com', 'instagram.com', 'fb.me', 'linktr.ee')   # can't be read: Emma forwards these
OUR_AREAS = ('E4', 'E10', 'E11', 'E17')
START = time.time()


# ---------------------------------------------------------------- memory
def load(name, default):
    try:
        with open(os.path.join(STATE, name), encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(name, data):
    os.makedirs(os.path.dirname(os.path.join(STATE, name)) or STATE, exist_ok=True)
    with open(os.path.join(STATE, name), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)


checked = load('state/checked.json', {})      # url -> {last, fails, status, lines}
# fingerprint -> {first, last}. Test runs keep their own list, so a test never hides a real report.
REPORTED_FILE = 'state/reported-test.json' if TEST else 'state/already-reported.json'
reported = load(REPORTED_FILE, {})
photos = load('state/photos.json', {})        # url -> og:image
# Events the website leaves out because the council's own page says the series has ended
# (Emma's standing rule, 20 Dec). Only council pages; nothing in Airtable changes; undone by itself
# when the page shows new dates. id -> {url, why, since}
hidden = load('state/hidden.json', {})


# ---------------------------------------------------------------- Airtable (read only)
api_calls = 0


def airtable(table, fields=None):
    global api_calls
    tok = os.environ.get('AIRTABLE_TOKEN')
    if not tok:
        sys.exit('AIRTABLE_TOKEN is not set')
    rows, offset = [], None
    while True:
        q = [('pageSize', '100')] + [('fields[]', f) for f in (fields or [])]
        if offset:
            q.append(('offset', offset))
        url = f'https://api.airtable.com/v0/{BASE}/{urllib.parse.quote(table)}?' + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + tok})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
        api_calls += 1
        for rec in data['records']:
            rows.append({k: (', '.join(map(str, v)) if isinstance(v, list) else str(v)) for k, v in rec['fields'].items()})
        offset = data.get('offset')
        if not offset:
            return rows


# ---------------------------------------------------------------- fetching
last_visit = {}
browser = None


def host(url):
    return urllib.parse.urlparse(url).netloc.lower().removeprefix('www.')


def polite(url):
    h = host(url)
    wait = HOST_GAP - (time.time() - last_visit.get(h, 0))
    if wait > 0:
        time.sleep(wait)
    last_visit[h] = time.time()


def fetch_plain(url):
    polite(url)
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'en-GB,en'})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.geturl(), r.read(3_000_000).decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, url, ''
    except Exception as e:  # DNS, timeout, TLS
        return 'error: ' + type(e).__name__, url, ''


class Browser:
    """Headless Chromium through Playwright, started only when a page needs it."""

    def __init__(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.b = self.pw.chromium.launch()
        self.ctx = self.b.new_context(user_agent=UA.replace('compatible; ', ''), locale='en-GB')

    def get(self, url):
        polite(url)
        page = self.ctx.new_page()
        try:
            resp = page.goto(url, wait_until='domcontentloaded', timeout=45000)
            try:
                page.wait_for_load_state('networkidle', timeout=15000)
            except Exception:
                pass
            return (resp.status if resp else 'error: no response'), page.url, page.content()
        except Exception as e:
            return 'error: ' + type(e).__name__, url, ''
        finally:
            page.close()

    def close(self):
        self.b.close()
        self.pw.stop()


page_cache = {}


def fetch(url, need_browser=False):
    """One visit per page per run: a page that is both a source and an event page is fetched once."""
    if url not in page_cache:
        page_cache[url] = _fetch(url, need_browser)
    return page_cache[url]


def _fetch(url, need_browser=False):
    global browser
    if not need_browser:
        status, final, html = fetch_plain(url)
        if status in (403, 405, 429) or (isinstance(status, str) and status.startswith('error')) or (status == 200 and len(page_text(html)) < 200 and '<script' in html):
            need_browser = True   # blocked or a page drawn by JavaScript: try a real browser
        else:
            return status, final, html, 'plain'
    try:
        if browser is None:
            browser = Browser()
        status, final, html = browser.get(url)
        return status, final, html, 'browser'
    except ImportError:
        return 'error: no browser installed', url, '', 'browser'


# ---------------------------------------------------------------- reading pages
MONTHS = {m: i for i, m in enumerate(
    'january february march april may june july august september october november december'.split(), 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS['sept'] = 9
MON = r'(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)'
DATE_RES = [
    (re.compile(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?' + MON + r'\.?,?\s+(20\d\d)\b', re.I), ('d', 'm', 'y')),
    (re.compile(r'\b' + MON + r'\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)\b', re.I), ('m', 'd', 'y')),
    (re.compile(r'\b(20\d\d)-(\d\d)-(\d\d)\b'), ('y', 'm', 'd')),
    (re.compile(r'\b(\d{1,2})/(\d{1,2})/(20\d\d)\b'), ('d', 'm', 'y')),
]
TIME_ANY = re.compile(r'\b\d{1,2}(?:[:.]\d{2})?\s?(?:am|pm)\b|\b\d{1,2}:\d{2}\b', re.I)


def page_text(html):
    # Event pages often keep the date in structured data (JSON-LD) rather than in visible text.
    extra = []
    for blob in re.findall(r'(?is)<script[^>]+ld\+json[^>]*>(.*?)</script>', html)[:8]:
        try:
            data = json.loads(blob)
        except ValueError:
            continue
        stack = [data]
        while stack and len(extra) < 200:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(x)
            elif isinstance(x, dict):
                if x.get('startDate') and x.get('name'):
                    m = re.match(r'(\d{4}-\d\d-\d\d)(?:T(\d\d:\d\d))?', str(x['startDate']))
                    if m:   # an event's own name with its date, so a report line says what it is
                        extra.append(f"{str(x['name']).strip()[:120]} – {m.group(1)}" + (f' {m.group(2)}' if m.group(2) else ''))
                stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
    h = re.sub(r'(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>', ' ', html)
    h = re.sub(r'(?i)<br\s*/?>|</?(p|div|li|tr|td|th|h[1-6]|dt|dd|section|article|header|footer|ul|ol|table|option)\b[^>]*>', '\n', h)
    h = htmllib.unescape(re.sub(r'<[^>]+>', ' ', h))
    lines = [re.sub(r'\s+', ' ', l).strip() for l in h.split('\n')] + extra
    return '\n'.join(l for l in lines if len(l) > 2)


def dates_in(text):
    found = set()
    for rx, order in DATE_RES:
        for m in rx.finditer(text):
            parts = dict(zip(order, m.groups()))
            try:
                mo = MONTHS[parts['m'].lower()] if not parts['m'].isdigit() else int(parts['m'])
                found.add(dt.date(int(parts['y']), mo, int(parts['d'])))
            except (ValueError, KeyError):
                pass
    return found


def future(dates):
    return {d for d in dates if TODAY <= d <= TODAY + dt.timedelta(days=450)}


# Most sites write "Sat 9 Jan" or "9th January" with no year. Read those too, as the next such
# date, but only up to 4 months ahead: further out, a date with no year is more often stale text.
LOOSE_RES = [
    re.compile(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?' + MON + r'\b(?!\.?,?\s*20\d\d)', re.I),
    re.compile(r'\b' + MON + r'\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?![:.]\d)(?!,?\s*20\d\d)', re.I),
]


def loose_dates(text):
    found = set()
    for n, rx in enumerate(LOOSE_RES):
        for m in rx.finditer(text):
            d, mo = (m.group(1), m.group(2)) if n == 0 else (m.group(2), m.group(1))
            for y in (TODAY.year, TODAY.year + 1):
                try:
                    when = dt.date(y, MONTHS[mo.lower()], int(d))
                except (ValueError, KeyError):
                    break
                if TODAY <= when <= TODAY + dt.timedelta(days=120):
                    found.add(when)
                    break
    return found


def og_image(html):
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html, re.I) or \
        re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', html, re.I)
    return htmllib.unescape(m.group(1)) if m else ''


def council_image(html, url):
    """Waltham Forest council event pages have no og:image, but most carry the event's own photo in the page body
    (a /sites/default/files/styles/... image). Take the first one that comes before the 'More events' list, so we
    never pick up a picture belonging to a different event. Returns '' if there isn't one."""
    if 'walthamforest.gov.uk/events/' not in url:
        return ''
    cut = re.search(r'more events', html, re.I)
    body = html[:cut.start()] if cut else html
    for m in re.finditer(r'<img[^>]+src=["\']([^"\']+/sites/default/files/[^"\']+)["\']', body, re.I):
        src = htmllib.unescape(m.group(1))
        if re.search(r'logo|icon|sprite|favicon|crest|header|footer', src, re.I):
            continue
        return urllib.parse.urljoin(url, src)
    return ''


def time_forms(hhmm):
    """'09:30' -> every way a page might write it."""
    m = re.match(r'^(\d{1,2}):(\d{2})$', (hhmm or '').strip())
    if not m:
        return set()
    h, mi = int(m.group(1)), m.group(2)
    h12, ap = (h % 12 or 12), ('am' if h < 12 else 'pm')
    forms = {f'{h}:{mi}', f'{h:02d}:{mi}', f'{h12}:{mi}{ap}', f'{h12}.{mi}{ap}', f'{h12}:{mi} {ap}', f'{h12}.{mi} {ap}'}
    if mi == '00':
        forms |= {f'{h12}{ap}', f'{h12} {ap}'}
    return forms


def has_time(text, hhmm):
    t = ' ' + text.lower().replace('\u2009', ' ').replace('\u202f', ' ') + ' '
    return any(re.search(r'(?<![\d:.])' + re.escape(f) + r'(?![\d])', t) for f in time_forms(hhmm))


def council_main(html):
    """Just this event's part of a council page: drop the "More events filed under…" cards below it."""
    for cut in ('More events filed under', 'View all events', 'Was this page useful'):
        i = html.find(cut)
        if i > 0:
            html = html[:i]
    return html


def load_closures():
    """site/closures.json: our event id -> closed date ranges (the website skips those dates)."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site', 'closures.json'), encoding='utf-8') as fh:
            return {str(k): [(dt.date.fromisoformat(a), dt.date.fromisoformat(b)) for a, b in v['closed']]
                    for k, v in json.load(fh).items() if not k.startswith('_')}
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return {}


CLOSED = load_closures()


def our_next(row, after=None):
    """The next date the website would show for one of our listings - the same rules as site/build.py,
    our own closures included. None when it can't be worked out."""
    def d(x):
        try:
            return dt.date.fromisoformat((x or '')[:10])
        except ValueError:
            return None
    nd, ex = d(row.get('next_date')), d(row.get('expiry_date'))
    if not nd:
        return None
    rec, freq = row.get('recurrence_detail') or '', (row.get('frequency') or '').lower()
    term = 'yes' in (row.get('term_time') or '').lower()
    shut = CLOSED.get(str(row.get('id')), [])
    start = max(nd, after or TODAY)
    if monthly_next(rec, start):
        cur = start
        for _ in range(14):
            m = monthly_next(rec, cur)
            if not m or (ex and m > ex):
                return None
            if not any(a <= m <= b for a, b in shut):
                return m
            cur = m + dt.timedelta(days=1)
        return None
    wds = weekdays(rec)
    if freq.startswith(('one', 'annual')) or not wds:
        return nd if nd >= start else None
    cur = start
    for _ in range(400):
        if ex and cur > ex:
            return None
        if cur.weekday() in wds and cur not in BANK and not (term and inhol(cur)) and not any(a <= cur <= b for a, b in shut):
            return cur
        cur += dt.timedelta(days=1)
    return None


def council_fields(html):
    """WF Council event pages keep their details as label/value pairs (<dt>/<dd> or plain lines)."""
    html = council_main(html)
    out = {}
    for k, v in re.findall(r'(?is)<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>', html):
        out.setdefault(page_text(k).strip().lower().rstrip(':'), page_text(v).replace('\n', ' ').strip())
    text = page_text(html)
    for lab in ('status', 'next up', 'event date', 'how often', 'time', 'location', 'cost', 'suitable for', 'filed under'):
        if lab not in out:
            m = re.search(r'(?im)^' + lab + r':?\s*$\n^(.+)$', text) or re.search(r'(?im)^' + lab + r':\s*(.+)$', text)
            if m:
                out[lab] = m.group(1).strip()
    h1 = re.search(r'(?is)<h1[^>]*>(.*?)</h1>', html)
    out['title'] = page_text(h1.group(1)).strip() if h1 else ''
    return out


def to24(t):
    m = re.match(r'(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)', t.strip(), re.I)
    if not m:
        return ''
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == 'pm' else 0)
    return f'{h:02d}:{m.group(2) or "00"}'


DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']


# ---------------------------------------------------------------- findings
findings = []      # new this run (not reported before)
seen_now = set()


def flag(kind, url, detail, key_extra='', **info):
    fp = hashlib.sha1(f'{kind}|{url}|{key_extra or detail}'.encode()).hexdigest()[:16]
    seen_now.add(fp)
    if fp in reported:
        reported[fp]['last'] = TODAY.isoformat()
        return
    reported[fp] = {'first': TODAY.isoformat(), 'last': TODAY.isoformat(), 'kind': kind, 'url': url}
    findings.append(dict(kind=kind, url=url, detail=detail, **info))


def label(row):
    return f"{row.get('event_name', '?')} (#{row.get('id', '?')})"


# ---------------------------------------------------------------- what is due today
def days_for(check_every):
    c = (check_every or '').lower()
    if 'daily' in c:
        return 1
    if 'weekly in dec' in c:
        return 7 if TODAY.month == 12 else 30
    if 'week' in c:
        return 7
    if 'term' in c:
        return 42
    if 'quarter' in c:
        return 90
    return 30   # monthly and anything unknown


def due(url, every):
    c = checked.get(url)
    if not c:
        return True
    if c.get('fails'):
        return True   # recheck a failing page the next day before calling it dead
    return (TODAY - dt.date.fromisoformat(c['last'])).days >= every


# ---------------------------------------------------------------- checks
def record_visit(url, status, html, how, every=1):
    c = checked.setdefault(url, {})
    first = 'last' not in c
    # On a page's first visit, back-date it by a few days so that weekly and monthly checks
    # are spread over the following days instead of all landing on the same one.
    offset = int(hashlib.md5(url.encode()).hexdigest(), 16) % every if (first and every > 1) else 0
    c['last'] = (TODAY - dt.timedelta(days=offset)).isoformat()
    c['status'] = status
    c['how'] = how
    if html:
        img = og_image(html) or council_image(html, url)
        if img:
            photos[url] = img


dead_counted = {}


def is_dead(url, status, final):
    if url in dead_counted:
        return dead_counted[url]
    c = checked.setdefault(url, {})
    gone = status in (404, 410) or (isinstance(status, str) and status.startswith('error') and 'browser' not in status)
    if gone:
        days = set(c.get('fail_days', [])) | {TODAY.isoformat()}
        c['fail_days'] = sorted(days)[-5:]
        c['fails'] = len(days)          # failures on different days, so one bad night isn't "dead"
    else:
        c['fails'] = 0
        c['fail_days'] = []
    dead_counted[url] = (gone, c['fails'])
    return dead_counted[url]


council_links = set()   # other council events linked from the pages we read ("More events filed under…")
SLUG_RE = re.compile(r'href=["\'](?:https?://(?:www\.)?walthamforest\.gov\.uk)?(/events/[a-z0-9][a-z0-9\-]{3,})["\'?#]')


def check_event_page(url, rows, every=1):
    council = 'walthamforest.gov.uk/events/' in url
    need_browser = any(h in host(url) for h in BROWSER_HOSTS)
    status, final, html, how = fetch(url, need_browser)
    record_visit(url, status, html, how, every)
    gone, fails = is_dead(url, status, final)
    if gone:
        if fails >= 2:
            for r in rows:
                flag('dead', url, f'Page not found ({status}) on two different days', key_extra=r.get('id', ''),
                     event=label(r), row=r.get('id'))
        return
    if status != 200 or not html:
        flag('blocked', host(url), f'This site turns away automated visits ({status}); its pages need checking by hand',
             key_extra=host(url), event=host(url))
        return
    if council:
        council_links.update(SLUG_RE.findall(html))
    text = page_text(council_main(html) if council else html)
    low = text.lower()

    if council:
        f = council_fields(html)
        checked[url]['council'] = {k: f.get(k, '') for k in ('status', 'next up', 'event date', 'how often', 'time', 'cost')}
        when = f.get('time') or f.get('event date') or f.get('date') or f.get('dates') or ''
        ended = re.match(r'(?i)\s*ended\b', f.get('event date') or '') or re.search(r'(?i)\bended\b', f.get('status') or '')
        pair = re.search(r'(\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm))\s*(?:to|-|–)\s*(\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm))', when, re.I)
        times = [pair.group(1), pair.group(2)] if pair and not ended else []
        said = (f.get('event date') or f.get('status') or '').strip()
        end_dates = sorted(dates_in(said))
        if ended and end_dates and end_dates[-1] < TODAY:
            for r in rows:
                rid = str(r.get('id'))
                if rid not in hidden:
                    hidden[rid] = {'url': url, 'why': said[:100], 'since': TODAY.isoformat(), 'name': r.get('event_name', '')}
                    # hidden quietly: not in the report (Emma, 29 Dec) - it comes back by itself as "Back on the website"
                    print(f'  hidden #{rid}: the council page says "{said[:80]}"')
        elif ended:
            print(f'  council page says "{said[:80]}" - not reported (Emma, 29 Dec)')
        if ended:
            return   # nothing else to compare on a finished series
        else:
            for r in rows:
                rid = str(r.get('id'))
                if rid in hidden:   # the council page shows dates again: back on the website
                    del hidden[rid]
                    flag('unhidden', url, 'Back on the website – the council page shows new dates again',
                         key_extra=f"{rid}|unhidden|{TODAY}", event=label(r), row=rid)
        # "Next up" later than the next date we'd show: probably a break we don't know about (Emma, 29 Dec)
        nxt = f.get('next up') or ''
        council_next = min(future(dates_in(nxt)) or loose_dates(nxt) or {None}, key=lambda x: x or dt.date.max)
        if council_next:
            for r in rows:
                # from tomorrow: the run is in the evening, when the council may already show the session after today's
                ours = our_next(r, after=TODAY + dt.timedelta(days=1))
                if ours and council_next > ours:   # our closures are already allowed for in `ours`
                    rid = str(r.get('id'))
                    gap_to = council_next - dt.timedelta(days=1)
                    flag('disagree', url, f"The council's next session is {council_next:%a %d %b %Y}; we show {ours:%a %d %b %Y}. "
                         f"Probably a break from {ours:%d %b} to {gap_to:%d %b %Y} - a closure for those dates would fix it.",
                         key_extra=f"{rid}|nextup|{council_next}", event=label(r), row=rid,
                         closure=[ours.isoformat(), gap_to.isoformat()], council_next=council_next.isoformat())
        often = (f.get('how often') or '') + ' ' + (f.get('event date') or '')
        cost = f.get('cost') or f.get('price') or ''
        for r in rows:
            if times:
                st = to24(times[0])
                en = to24(times[1]) if len(times) > 1 else ''
                if r.get('start_time', '')[:5] not in ('', st) and re.match(r'\d\d:\d\d', r.get('start_time', '')) and st:
                    flag('changed', url, f"Start time on the council page is {st}; we have {r['start_time']}",
                         key_extra=f"{r.get('id')}|start|{st}", event=label(r), row=r.get('id'), field='start_time', new=st)
                if en and re.match(r'\d\d:\d\d', r.get('end_time', '')) and r['end_time'][:5] != en:
                    flag('changed', url, f"End time on the council page is {en}; we have {r['end_time']}",
                         key_extra=f"{r.get('id')}|end|{en}", event=label(r), row=r.get('id'), field='end_time', new=en)
            page_days = {d for d in DAYS if d in (f.get('how often') or '').lower()}
            our_day = next((d for d in DAYS if d in (r.get('recurrence_detail', '') or '').lower()), None)
            page_day = ' and '.join(d for d in DAYS if d in page_days)
            if page_days and our_day and our_day not in page_days:
                flag('changed', url, f"Council page says {page_day.title()}s; we have \"{r.get('recurrence_detail')}\"",
                     key_extra=f"{r.get('id')}|day|{page_day}", event=label(r), row=r.get('id'), field='recurrence_detail')
            if cost and re.search(r'(?i)^free|£|\bpaid\b|donation', cost):
                page_free = cost.lower().startswith('free')
                our_free = (r.get('cost', '') or '').lower().startswith('free')
                if page_free != our_free and r.get('cost'):
                    flag('changed', url, f"Cost on the council page: \"{cost[:80]}\"; we have \"{r.get('cost')}\"",
                         key_extra=f"{r.get('id')}|cost|{page_free}", event=label(r), row=r.get('id'), field='cost')
            st_txt = (f.get('status') or '').lower()
            if any(w in st_txt for w in ('cancel', 'finished', 'postponed')):
                flag('check', url, f"Council page status: {f.get('status')}", key_extra=f"{r.get('id')}|status|{st_txt}",
                     event=label(r), row=r.get('id'))
            if re.search(r'term[- ]time only', low) and not (r.get('term_time', '') or '').upper().startswith('YES'):
                flag('changed', url, 'Council page says term time only; we show it in the school holidays too',
                     key_extra=f"{r.get('id')}|term", event=label(r), row=r.get('id'), field='term_time', new='YES – term time only')
    else:
        page_dates = future(dates_in(text))
        page_has_times = bool(TIME_ANY.search(text))
        mem = checked[url].setdefault('rows', {})
        for r in rows:
            rid = str(r.get('id'))
            was = mem.get(rid)          # what this page showed for this event last time (None = first look)
            now = {}
            one_off = (r.get('frequency', '') or '').lower().startswith('one')
            nd = r.get('next_date', '')
            if one_off and re.match(r'\d{4}-\d\d-\d\d$', nd) and dt.date.fromisoformat(nd) >= TODAY:
                d = dt.date.fromisoformat(nd)
                now['date'] = d in page_dates
                if page_dates and d not in page_dates:
                    shown = ', '.join(x.strftime('%a %d %b %Y') for x in sorted(page_dates)[:4])
                    flag('changed', url, f"We have {d.strftime('%a %d %b %Y')}; the page shows {shown}",
                         key_extra=f"{rid}|date|{nd}", event=label(r), row=rid, field='next_date')
                elif was and was.get('date') and not page_dates:
                    flag('check', url, "The page no longer shows a dated 2026/27 session",
                         key_extra=f"{rid}|nodate", event=label(r), row=rid)
            st = r.get('start_time', '')
            if re.match(r'\d\d:\d\d', st) and page_has_times:
                now['time'] = has_time(text, st[:5])
                if was and was.get('time') and not now['time'] and not one_off:
                    flag('check', url, f"Our start time {st[:5]} has disappeared from the page",
                         key_extra=f"{rid}|time|{st[:5]}", event=label(r), row=rid, field='start_time')
            name = re.split(r'[–(:|]', (r.get('event_name') or '').lower())[0].strip()[:25]
            at = low.find(name) if len(name) > 5 else -1
            window = low[at:at + 250] if at >= 0 else (low[:6000] if len(rows) == 1 and len(dated_lines(text)) <= 3 else '')
            for kind in ('sold out', 'cancelled', 'postponed'):
                now[kind] = bool(re.search(r'\b' + kind + r'\b', window))
                if now[kind] and was is not None and not was.get(kind):
                    if kind == 'sold out' and 'SOLD OUT' in (r.get('event_name', '') or '').upper():
                        continue
                    flag('check', url, f'The page now says "{kind}"', key_extra=f"{rid}|{kind}", event=label(r), row=rid)
            mem[rid] = now


def dated_lines(text):
    """Lines (with a little context) that mention a future date with a year."""
    out = {}
    lines = text.split('\n')
    for i, line in enumerate(lines):
        bare = re.sub(r'\b\d{4}-\d\d-\d\d\b|\b\d\d:\d\d\b|[·\s–-]', '', line)
        if (future(dates_in(line)) or loose_dates(line)) and len(bare) >= 6 and not re.search(
                r'(?i)next review|last (updated|reviewed)|close this panel|published|copyright|terms of service|cookie|developer society|opening (hours|times)', line):
            ctx = line if len(line) > 25 else ' · '.join(x for x in lines[max(0, i - 2):i + 2] if x and not re.fullmatch(r'[\d\s:\-–·]+', x))[:300]
            prev = lines[i - 1] if i else ''
            if prev and len(prev) < 90 and not dates_in(prev) and prev not in ctx and not re.search(
                    r'(?i)terms|privacy|cookie|copyright|developer society|sign in|log in|menu', prev):
                ctx = prev + ' · ' + ctx   # usually the event's name, in the heading above its date
            # the key is the line and the heading above it, not the lines after it, so a new event
            # appearing below an old one doesn't make the old one look new too
            key = re.sub(r'\d', '#', re.sub(r'\s+', ' ', (prev + ' · ' + line).lower()))[:160]
            key = re.sub('|'.join(DAYS + list(MONTHS)), '', key)
            out[hashlib.sha1(key.encode()).hexdigest()[:12]] = ctx[:300]
    return out


LINES_V = 2   # how dated lines are read; when it changes, pages get a fresh baseline without a report


# ---------------------------------------------------------------- Bookwhen schedules
# A Bookwhen page (bookwhen.com/<provider>) is a table: a month heading ("January, 2027", later just
# "February"), then rows of day number, weekday, time and class name; a second class on the same day
# leaves the date cell blank. The reader carries the month, year and day down the rows.
WD_RE = r'(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)\b\.?,?'
TIME_RE = r'(\d{1,2}(?:[:.]\d{2})?\s?[ap]m)'
LEAD = [
    ('wd', re.compile(r'^' + WD_RE + r'\s*', re.I)),
    ('day', re.compile(r'^(\d{1,2})(?:st|nd|rd|th)?\b(?![:.]\d|\s?[ap]m)\s*', re.I)),
    ('mon', re.compile(r'^' + MON + r'\b\.?,?\s*(20\d\d)?\b,?\s*', re.I)),
    ('time', re.compile(r'^' + TIME_RE + r'(?:\s*(?:-|–|to)\s*' + TIME_RE + r')?\s*(?:GMT|BST|UTC)?\b\s*', re.I)),
]
BW_JUNK = re.compile(r'(?i)(\b\d+\s+)?\b(places?|spaces?|tickets?)\s+(left|available|remaining)\b.*$|'
                     r'\b(full|sold out|fully booked|waiting list|book now|book|join waitlist)\s*$')
BW_NOT_TITLE = re.compile(r'(?i)^(schedule|memberships|vouchers|log ?in|sign ?in|terms|privacy|accessibility|times are shown|'
                          r'show more|loading|basket|powered by|filter|all events|today|next|previous|cookies?)\b')


def bookwhen_account(url):
    m = re.match(r'https?://(?:www\.)?bookwhen\.com/([A-Za-z0-9_-]+)', url or '')
    return m.group(1).lower() if m else ''


def bookwhen_sessions(text):
    """[{title, date, start, end}] read from a Bookwhen schedule page's text."""
    out = []
    month = year = day = wd = None
    pending = None   # a time seen on a line of its own, waiting for the class name
    for raw in text.split('\n'):
        rest, got = raw.strip(), {}
        moved = True
        while moved and rest:
            moved = False
            for k, rx in LEAD:
                if k not in got:
                    m = rx.match(rest)
                    if m and m.end():
                        got[k], rest, moved = m, rest[m.end():].strip(), True
                        break
        cleaned = BW_JUNK.sub('', rest).strip(' ·–-|')
        if rest and not cleaned and set(got) <= {'day'}:
            continue   # "3 places left", "Full": not a new date
        rest = cleaned
        if 'mon' in got:
            mo = MONTHS[got['mon'].group(1).lower()]
            if got['mon'].group(2):
                year = int(got['mon'].group(2))
            elif year is None:
                year = TODAY.year if mo >= TODAY.month - 1 else TODAY.year + 1
            elif month and mo < month:
                year += 1
            month = mo
            if 'day' not in got:
                day = None
        if 'day' in got:
            day, wd = int(got['day'].group(1)), None
        if 'wd' in got:
            wd = DAYS.index(next(d for d in DAYS if d.startswith(got['wd'].group(1).lower()[:3])))
        if 'time' in got:
            pending = (to24(got['time'].group(1)), to24(got['time'].group(2) or '') if got['time'].group(2) else '')
        title = rest if (rest and len(re.sub(r'[^A-Za-z]', '', rest)) >= 4 and not BW_NOT_TITLE.match(rest)
                         and not MONTHS.get(rest.lower().rstrip(',.'))) else ''
        if title and pending and month and year and day:
            try:
                when = dt.date(year, month, day)
            except ValueError:
                pending = None
                continue
            if wd is None or when.weekday() == wd:
                out.append(dict(title=title[:120], date=when, start=pending[0], end=pending[1]))
            pending = None
    return out


def row_slots(row):
    """(weekdays, start, end) of one of our listings."""
    wds = weekdays(row.get('recurrence_detail') or '')
    if not wds and re.match(r'\d{4}-\d\d-\d\d$', row.get('next_date') or ''):
        wds = [dt.date.fromisoformat(row['next_date']).weekday()]
    return wds, (row.get('start_time') or '').strip(), (row.get('end_time') or '').strip()


def check_bookwhen(url, text, events, name):
    acct = bookwhen_account(url)
    sessions = [x for x in bookwhen_sessions(text) if x['date'] >= TODAY]
    print(f'  bookwhen {acct}: {len(sessions)} upcoming sessions read')
    # keep a copy of what the page looked like, so the reader can be fixed against Bookwhen's real layout
    os.makedirs(os.path.join(STATE, 'pages'), exist_ok=True)
    with open(os.path.join(STATE, 'pages', f'bookwhen-{acct}.txt'), 'w', encoding='utf-8') as fh:
        fh.write(text[:30000])
    html = (page_cache.get(url) or (None, None, ''))[2] or ''
    with open(os.path.join(STATE, 'pages', f'bookwhen-{acct}.html'), 'w', encoding='utf-8') as fh:
        fh.write(html[:400000])
    if len(sessions) < 3:
        return False   # little or nothing read: fall back to the ordinary page check rather than guess
    classes = {}
    for x in sessions:
        k = (re.sub(r'\s+', ' ', x['title'].lower()), x['date'].weekday(), x['start'])
        classes.setdefault(k, dict(title=x['title'], wd=x['date'].weekday(), start=x['start'], end=x['end'], dates=[]))['dates'].append(x['date'])
    live = [e for e in events if (e.get('status') or '').lower() == 'live']
    ours = [e for e in live if bookwhen_account(e.get('link')) == acct]
    named = ours + [e for e in live if e not in ours and any(
        len(n) > 6 and n in c['title'].lower() for c in classes.values()
        for n in [re.split(r'[–(:|]', (e.get('event_name') or '').lower())[0].strip()])]

    def covered(c):
        for r in named:
            wds, a, b = row_slots(r)
            if c['wd'] in wds and (not a or a == c['start'] or (b and a <= c['start'] < b)):
                return True
        return False

    seen = set(checked[url].get('bw_seen', []))
    fresh = []
    for k, c in sorted(classes.items(), key=lambda kv: (kv[1]['wd'], kv[1]['start'])):
        key = f"{k[0]}|{k[1]}|{k[2]}"
        if covered(c) or key in seen:
            continue
        low = c['title'].lower()
        if any(w in low for w in ('pregnan', 'antenatal', 'prenatal', 'hypnobirth', 'birth prep')) or re.search(
                r'(?i)\badults?\b|adults only|grown[- ]ups only|choir|teens?\b', low):
            continue
        seen.add(key)
        end = f"–{c['end']}" if c['end'] else ''
        fresh.append(f"{c['title']} – {DAYS[c['wd']].title()}s {c['start']}{end}, {len(c['dates'])} date(s) "
                     f"from {min(c['dates']):%a %d %b %Y}")
    checked[url]['bw_seen'] = sorted(seen)
    if fresh:
        flag('possibly new', url, f'{len(fresh)} class(es) on Bookwhen we don\'t list', key_extra='bw|' + '|'.join(fresh)[:500],
             source=name, lines=fresh[:15], more=max(0, len(fresh) - 15), first_look=False)

    # our listings from this provider that the schedule no longer shows
    last = max(x['date'] for x in sessions)
    upto = min(last, TODAY + dt.timedelta(days=42))
    for r in ours:
        wds, a, b = row_slots(r)
        if not wds:
            continue
        expect = [TODAY + dt.timedelta(days=i) for i in range((upto - TODAY).days + 1)]
        expect = [d for d in expect if d.weekday() in wds and not inhol(d)]
        if not expect:
            continue
        hit = [x for x in sessions if x['date'] in expect and (not a or a == x['start'] or (b and a <= x['start'] < b))]
        if not hit:
            when = ', '.join(DAYS[w].title() + 's' for w in wds) + (f' {a}' if a else '')
            flag('check', url, f'Bookwhen shows no {when} sessions between {expect[0]:%d %b} and {expect[-1]:%d %b %Y}',
                 key_extra=f"bwmiss|{r.get('id')}|{expect[0]}", event=label(r), row=r.get('id'))
    return True


def check_source(src, events, known_names):
    url = src['url'].strip()
    diff = (src.get('scrape_difficulty') or '').lower()
    status, final, html, how = fetch(url, diff.startswith('needs browser') or any(h in host(url) for h in BROWSER_HOSTS))
    record_visit(url, status, html, how, days_for(src.get('check_every')))
    gone, fails = is_dead(url, status, final)
    name = src.get('source_name') or url
    if gone:
        if fails >= 2:
            flag('dead source', url, f'Source page not found ({status}) on two different days', source=name)
        return
    if status != 200 or not html:
        flag('blocked', host(url), f'This site turns away automated visits ({status}); its pages need checking by hand',
             key_extra=host(url), source=host(url))
        return
    text = page_text(html)
    if bookwhen_account(url) and url.rstrip('/').count('/') == 3:
        if check_bookwhen(url, text, events, name):   # a provider's whole Bookwhen schedule, read class by class
            return
    now = dated_lines(text)
    before = checked[url].get('lines')
    upgraded = before is not None and checked[url].get('lines_v') != LINES_V
    checked[url]['lines'] = sorted(now)
    checked[url]['lines_v'] = LINES_V
    if upgraded:
        return   # the scraper now reads more dates: take a fresh baseline quietly instead of reporting every page
    first_look = before is None
    new = [now[k] for k in now if before is None or k not in before]
    h = host(url)
    fresh = []
    for line in new:
        low = line.lower()
        if any(w in low for w in ('pregnan', 'antenatal', 'prenatal', 'hypnobirth', 'birth prep')):
            continue
        if any(n and n in low for n in known_names.get(h, ())):
            continue   # an event we already list from this site
        fresh.append(line)
    if fresh:
        flag('possibly new', url, f'{len(fresh)} new dated line(s)', key_extra='|'.join(sorted(fresh))[:500],
             source=name, lines=fresh[:15], more=max(0, len(fresh) - 15), first_look=first_look)


def discover_council(events, known_names):
    """New council event pages for children in our areas."""
    known = {e['link'].split('?')[0].rstrip('/') for e in events if 'walthamforest.gov.uk/events/' in (e.get('link') or '')}
    slugs = set()
    for base in ('https://www.walthamforest.gov.uk/events',
                 'https://www.walthamforest.gov.uk/children-young-people-and-families/family-activities-and-events'):
        for p in range(0, 12):
            url = f'{base}?page={p}' if p else base
            status, final, html, how = fetch(url, need_browser=True)   # the listing is drawn by JavaScript
            if status != 200:
                print(f'  listing {url}: {status} via {how}')
                break
            got = set(re.findall(r'href=["\'](?:https?://(?:www\.)?walthamforest\.gov\.uk)?(/events/[a-z0-9][a-z0-9\-]{3,})', html))
            if p == 0:
                print(f'  listing {url}: {status} via {how}, {len(html)} bytes, {len(got)} event links;',
                      page_text(html)[:300].replace('\n', ' | '))
            if not got - slugs and p:
                break
            slugs |= got
    print(f'Council links found on the event pages we read: {len(council_links)}')
    slugs |= council_links
    seen = load('state/council_seen.json', {})
    todo = [s for s in sorted(slugs) if 'https://www.walthamforest.gov.uk' + s not in known and s not in seen]
    print(f'Council listing: {len(slugs)} event pages, {len(todo)} not seen before')
    kid = re.compile(r'\b(baby|babies|toddler|under ?[1-8]s?|0 ?(?:to|-|–) ?\d|children|child|kids|family|families|'
                     r'parents? and|years? old|months|nursery|stay and play|rhyme|story ?time|half term|holiday)\b', re.I)
    adult = re.compile(r'\b(adults? only|18\+|over 18s|for adults|over 50s|older people|seniors|job|careers?|employment|'
                       r'pregnan|antenatal|youth|teen|young people aged 1[1-9]|aged 1[3-9]|clinic|vaccination|childminder|'
                       r'violence|vawg|coffee and chat|volunteer|biodiversity|drop[- ]in for adults|support group|invitation only|'
                       r'adult|it support|digital|quit right|stop smoking|smoking|community drop[- ]in|dental|money advice|'
                       r'benefits|housing|cost of living|blood pressure|health check)', re.I)
    for s in todo[:40]:
        url = 'https://www.walthamforest.gov.uk' + s
        status, final, html, how = fetch(url)
        if status != 200:
            continue
        f = council_fields(html)
        text = page_text(council_main(html))   # this event only - not the "More events" cards below it
        pcs = set(re.findall(r'\b(E1[01]|E17|E4)\s?\d[A-Z]{2}\b', text))
        is_kid = bool(kid.search(f.get('title', '') + ' ' + text[:3000])) and \
            not adult.search(f.get('title', '') + ' ' + (f.get('suitable for') or '') + ' ' + (f.get('cost') or ''))
        tl = (f.get('title') or '').lower()
        if any(n and n in tl for names in known_names.values() for n in names):
            is_kid = False   # an event we already list under another link
        in_area = bool(pcs & set(OUR_AREAS)) or not re.search(r'\b[A-Z]{1,2}\d{1,2}\s?\d[A-Z]{2}\b', text)
        fut = future(dates_in(text))
        seen[s] = {'first': TODAY.isoformat(), 'kids': is_kid, 'area': in_area, 'title': f.get('title', '')[:120]}
        if is_kid and in_area and fut:
            when = f.get('event date') or f.get('date') or ''
            flag('new council', url, f.get('title', s), title=f.get('title', ''), when=when[:120],
                 often=(f.get('how often') or '')[:80], suitable=(f.get('suitable for') or '')[:80],
                 where=(f.get('location') or f.get('venue') or f.get('address') or '')[:120], cost=(f.get('cost') or '')[:60])
    save('state/council_seen.json', seen)


# ---------------------------------------------------------------- Eventbrite (official API, read only)
# Waltham Forest Libraries post their regular sessions on Eventbrite. Its organiser page turns away
# automated visits, so we use Eventbrite's official API with Emma's own free private token
# (GitHub secret EVENTBRITE_TOKEN; never in the repo or the chat). A few calls a day.
EB_ORGANISERS = [o for o in os.environ.get('EVENTBRITE_ORGANISERS', '11667141273').split(',') if o.strip()]
PLACES = ['north chingford', 'chingford', 'hale end', 'higham hill', 'wood street', 'lea bridge', 'leytonstone',
          'leyton', 'walthamstow', 'harrow green', 'south chingford']


def place_of(text):
    t = (text or '').lower()
    p = next((p for p in PLACES if p in t), '')
    return 'chingford' if p == 'north chingford' else p   # Chingford Library is at North Chingford (The Green)


def eventbrite(path, params):
    tok = os.environ.get('EVENTBRITE_TOKEN')
    url = 'https://www.eventbriteapi.com/v3/' + path + '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + tok, 'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def eventbrite_sessions():
    """Every live, upcoming session of the organisers we follow: name, start, place, booking state."""
    out, calls = [], 0
    for org in EB_ORGANISERS:
        cont = None
        while calls < 80:
            # this endpoint takes status, order_by and expand (not time_filter or page_size)
            q = {'status': 'live', 'order_by': 'start_asc', 'expand': 'venue,ticket_availability'}
            if cont:
                q['continuation'] = cont
            try:
                data = eventbrite(f'organizers/{org.strip()}/events/', q)
            except urllib.error.HTTPError as e:
                body = e.read().decode('utf-8', 'replace')[:300]
                print(f'Eventbrite {e.code} with full options: {body}')
                calls += 1
                if e.code != 400:
                    raise
                # retry with only the basic options, in case one of the extras isn't allowed here
                q = {k: v for k, v in q.items() if k in ('status', 'continuation')}
                try:
                    data = eventbrite(f'organizers/{org.strip()}/events/', q)
                except urllib.error.HTTPError as e2:
                    print(f'Eventbrite {e2.code} with basic options: {e2.read().decode("utf-8", "replace")[:300]}')
                    raise
            calls += 1
            for e in data.get('events', []):
                if e.get('is_series_parent'):
                    continue   # the dated sessions of a series come as their own entries
                ta = e.get('ticket_availability') or {}
                v = e.get('venue') or {}
                addr = (v.get('address') or {})
                out.append({
                    'name': (e.get('name') or {}).get('text', ''),
                    'start': ((e.get('start') or {}).get('local') or '')[:16],
                    'end': ((e.get('end') or {}).get('local') or '')[:16],
                    'venue': v.get('name') or '',
                    'postcode': addr.get('postal_code') or '',
                    'url': (e.get('url') or '').split('?')[0],
                    'sold_out': bool(ta.get('is_sold_out')),
                    'bookable': bool(ta.get('has_available_tickets')),
                    'free': bool(e.get('is_free')),
                    'series': e.get('series_id') or '',
                })
            pg = data.get('pagination') or {}
            cont = pg.get('continuation')
            if not pg.get('has_more_items') or not cont:
                break
    print(f'Eventbrite: {len(out)} upcoming sessions from {len(EB_ORGANISERS)} organiser(s), {calls} calls')
    return out


ACTIVITIES = [('dads', r'dad'), ('stay and play', r'stay ?(&|and) ?play|play ?time'), ('stories and rhymes', r'stor|rhyme'),
              ('film club', r'film'), ('crafts', r'craft'), ('lego', r'lego|duplo|construction'), ('knitting', r'knit'),
              ('chatter books', r'chatter'), ('sensory', r'sensory')]


def activity_of(name):
    n = (name or '').lower()
    for label_, rx in ACTIVITIES:   # first match wins, so "Dads' stay and play" is 'dads'
        if re.search(rx, n):
            return label_
    return ''


def compare_council_eventbrite(events, sessions):
    """Where a council page and the libraries' Eventbrite disagree about the same session, report it so Emma can
    check. The website follows the council page on ordinary (non-holiday) days."""
    eb = {}
    for x in sessions:
        try:
            w = dt.datetime.fromisoformat(x['start'])
        except ValueError:
            continue
        if not (TODAY <= w.date() <= TODAY + dt.timedelta(days=42)) or inhol(w.date()):
            continue   # holidays are expected to differ; compare ordinary weeks only
        key = (place_of(x['venue'] + ' ' + x['name']), activity_of(x['name']))
        if key[0] and key[1]:
            eb.setdefault(key, []).append((w, x))
    for r in events:
        if (r.get('status') or '').lower() != 'live' or 'walthamforest.gov.uk/events/' not in (r.get('link') or ''):
            continue
        cp = (checked.get(r['link'].strip()) or {}).get('council')
        if not cp:
            continue
        key = (place_of((r.get('venue_name') or '') + ' ' + (r.get('event_name') or '')), activity_of(r.get('event_name')))
        hits = eb.get(key)
        if not key[0] or not key[1] or not hits:
            continue
        rid = str(r.get('id'))
        ebdays = sorted({w.weekday() for w, _ in hits})
        ebtimes = sorted({w.strftime('%H:%M') for w, _ in hits})
        often = (cp.get('how often') or '').lower()
        cdays = sorted({i for i, d in enumerate(DAYS) if d in often})
        pair = re.search(r'(\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm))', cp.get('time') or cp.get('event date') or '', re.I)
        ctime = to24(pair.group(1)) if pair else ''
        ended = re.match(r'(?i)\s*ended', cp.get('event date') or '') or 'ended' in (cp.get('status') or '').lower()
        said = lambda ds: ' and '.join(DAYS[d].title() + 's' for d in ds)
        url = hits[0][1]['url']
        if ended:
            continue   # an ended council series is hidden quietly and not reported (Emma, 29 Dec)
        bits = []
        if cdays and set(ebdays).isdisjoint(cdays):
            bits.append(f'the council says {said(cdays)}; Eventbrite says {said(ebdays)}')
        if ctime and set(cdays) & set(ebdays) and ctime not in ebtimes:
            bits.append(f"the council says {ctime}; Eventbrite says {', '.join(ebtimes[:3])}")
        # "just turn up" on the council page while Eventbrite has tickets is not reported: the site
        # follows the council and keeps saying drop-in (Emma, 29 Dec)
        if bits:
            flag('disagree', url, 'Council and Eventbrite disagree: ' + '; '.join(bits) + '. The site follows the council.',
                 key_extra=f"{rid}|disagree|{'|'.join(bits)}", event=label(r), row=rid, council=r['link'])

    # If in doubt the council page wins, and a session that has a council page links to it, never to Eventbrite (Emma, 29 Dec)
    council_keys = {}
    for r in events:
        if (r.get('status') or '').lower() == 'live' and 'walthamforest.gov.uk/events/' in (r.get('link') or ''):
            k = (place_of((r.get('venue_name') or '') + ' ' + (r.get('event_name') or '')), activity_of(r.get('event_name')))
            if k[0] and k[1]:
                council_keys.setdefault(k, r['link'].strip())
    for r in events:
        if (r.get('status') or '').lower() != 'live' or 'eventbrite.' not in (r.get('link') or ''):
            continue
        k = (place_of((r.get('venue_name') or '') + ' ' + (r.get('event_name') or '')), activity_of(r.get('event_name')))
        if k in council_keys:
            rid = str(r.get('id'))
            flag('changed', r['link'].strip(), 'Links to Eventbrite, but this session has a council page: the link should be the council page',
                 key_extra=f'{rid}|link-council', event=label(r), row=rid, field='link', new=council_keys[k])


def check_eventbrite(events):
    if not os.environ.get('EVENTBRITE_TOKEN'):
        print('Eventbrite: no EVENTBRITE_TOKEN secret yet - skipped')
        return
    try:
        sessions = eventbrite_sessions()
    except urllib.error.HTTPError as e:
        flag('blocked', 'eventbriteapi.com', f'Eventbrite API said {e.code}' + (' - the EVENTBRITE_TOKEN may need replacing' if e.code in (401, 403) else ' - Claude needs to adjust the request (see the run log)'),
             key_extra=f'eb|{e.code}', source='Eventbrite')
        return
    except Exception as e:
        print('Eventbrite check failed:', type(e).__name__, e)
        return
    first = not os.path.exists(os.path.join(STATE, 'state/eventbrite.json'))
    save('state/eventbrite.json', sessions)
    soon = TODAY + dt.timedelta(days=42)
    by_slot = {}
    for s in sessions:
        try:
            when = dt.datetime.fromisoformat(s['start'])
        except ValueError:
            continue
        if when.date() > soon:
            continue
        key = (when.weekday(), when.strftime('%H:%M'), place_of(s['venue'] + ' ' + s['name']))
        by_slot.setdefault(key, []).append((when, s))
    compare_council_eventbrite(events, sessions)
    matched = set()
    live = [e for e in events if (e.get('status') or '').lower() == 'live']
    for r in live:
        place = place_of((r.get('venue_name') or '') + ' ' + (r.get('event_name') or ''))
        st = (r.get('start_time') or '')[:5]
        days = [i for i, d in enumerate(DAYS) if d in (r.get('recurrence_detail') or '').lower()]
        if not place or not re.match(r'\d\d:\d\d$', st) or not days:
            continue
        hits = [x for d in days for x in by_slot.get((d, st, place), [])]
        if not hits:
            continue
        for d in days:
            matched.add((d, st, place))
        rid = str(r.get('id'))
        if 'walthamforest.gov.uk/events/' in (r.get('link') or ''):
            continue   # council listings: see compare_council_eventbrite
        booking = (r.get('booking') or '').lower() + ' ' + (r.get('cost') or '').lower()
        url = hits[0][1]['url']
        says_booking = re.search(r'\b(book|booking required|eventbrite|register)', booking) and \
            not re.search(r'no booking|no need to book|without booking', booking)
        if not says_booking and any(s['bookable'] or s['sold_out'] for _, s in hits):
            flag('changed', url, 'Eventbrite has bookable tickets for this session; we say no booking is needed',
                 key_extra=f'{rid}|eb-booking', event=label(r), row=rid, field='booking', new='Book free on Eventbrite')
        full = sorted(w.date() for w, s in hits if s['sold_out'] and w.date() <= TODAY + dt.timedelta(days=14))
        if full:
            shown = ', '.join(d.strftime('%a %d %b') for d in full)
            flag('check', url, f'Fully booked on Eventbrite: {shown}', key_extra=f'{rid}|full|{shown}',
                 event=label(r), row=rid)
    new = {}
    grown_up = re.compile(r'(?i)adult|teen|crochet|knit|colouring|it support|english|conversation|crossword|chess|book club|'
                          r'job|careers?|digital|wellbeing walk|over 50|senior')
    listed = {(place_of((r.get('venue_name') or '') + ' ' + (r.get('event_name') or '')), activity_of(r.get('event_name')))
              for r in live}
    for key, hits in by_slot.items():
        if key in matched or not key[2]:
            continue
        when, s = sorted(hits, key=lambda x: x[0])[0]
        if (key[2], activity_of(s['name'])) in listed and activity_of(s['name']):
            continue   # we list this kind of session at this library; any difference is reported as a disagreement
        if grown_up.search(s['name']):
            continue   # library sessions for adults, not for the site
        new.setdefault(s['series'] or s['url'], f"{s['name']} – {when.strftime('%a %d %b %Y, %H:%M')} – {s['venue']}"
                       f"{' – fully booked' if s['sold_out'] else ''} – {s['url']}")
    if new:
        lines = sorted(new.values())
        flag('possibly new', 'https://www.eventbrite.co.uk/o/' + EB_ORGANISERS[0], f'{len(lines)} Eventbrite session(s) we may not list',
             key_extra='|'.join(lines)[:500], source='Waltham Forest Libraries on Eventbrite', lines=lines[:25],
             more=max(0, len(lines) - 25), first_look=first)


# ---------------------------------------------------------------- report
def write_report(n_pages, n_sources, n_events, skipped):
    day = TODAY.strftime('%a %d %b %Y')
    groups = [
        ('unhidden', 'Back on the website (the council page shows new dates)'),
        ('dead', 'Pages that seem to have gone'),
        ('dead source', 'Source pages that seem to have gone'),
        ('changed', 'Changes to events we list'),
        ('disagree', 'Council page disagrees with Eventbrite or with our dates (the site follows the council)'),
        ('check', 'Worth a look'),
        ('new council', 'New council events for children'),
        ('possibly new', 'Possibly new events on source pages'),
        ('blocked', "Pages the scraper couldn't read"),
    ]
    out = [f'# Scraper report – {day}', '',
           f'Checked {n_pages} pages ({n_sources} source pages, {n_events} event pages). '
           f'**{len(findings)} new thing(s) to look at.** Each item is reported once. '
           'Nothing here is live: ask Claude to "check the scraper report" and it will turn these into review cards.', '']
    for kind, title in groups:
        items = [f for f in findings if f['kind'] == kind]
        if not items:
            continue
        out += [f'## {title} ({len(items)})', '']
        for f in items:
            if kind == 'possibly new':
                tag = ' (first look at this page)' if f.get('first_look') else ''
                out.append(f"### {f['source']}{tag}\n{f['url']}\n")
                out += [f'- {l}' for l in f['lines']]
                if f.get('more'):
                    out.append(f"- …and {f['more']} more")
                out.append('')
            elif kind == 'new council':
                bits = ' · '.join(x for x in (f.get('when'), f.get('often'), f.get('suitable'), f.get('where'), f.get('cost')) if x)
                out.append(f"- **{f['title']}** – {bits} – {f['url']}")
            else:
                who = f.get('event') or f.get('source') or ''
                out.append(f"- **{who}**: {f['detail']} – {f['url']}")
        out.append('')
    if skipped:
        out += ['## Not checked automatically', ''] + [f'- {s}' for s in skipped] + ['']
    out.append(f'_Airtable reads this run: {api_calls}._')
    os.makedirs(os.path.join(STATE, 'reports'), exist_ok=True)
    name = f'reports/{TODAY.isoformat()}' + ('-test' if TEST else '')
    with open(os.path.join(STATE, name + '.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(out))
    save(name + '.json', findings)
    return name + '.md', '\n'.join(out)


def write_notification(report_path):
    tmp = os.environ.get('RUNNER_TEMP') or '/tmp'
    for fn in ('notify.md', 'notify_title.txt'):
        try:
            os.remove(os.path.join(tmp, fn))
        except FileNotFoundError:
            pass
    if not findings:
        return
    counts = {}
    for f in findings:
        counts[f['kind']] = counts.get(f['kind'], 0) + 1
    words = {'disagree': 'council disagrees', 'hidden': 'hidden (ended)', 'unhidden': 'back on the site', 'dead': 'gone', 'dead source': 'source gone', 'changed': 'changed', 'check': 'worth a look',
             'new council': 'new council', 'possibly new': 'possibly new', 'blocked': "couldn't read"}
    summary = ', '.join(f'{n} {words.get(k, k)}' for k, n in counts.items())
    title = ('[TEST] ' if TEST else '') + f'Scraper: {len(findings)} to check ({TODAY.strftime("%a %d %b")})'
    link = f'{REPO_URL}/blob/scraper-state/{report_path}'
    body = '\n'.join([
        f'@emmamiller20 the daily check found **{summary}**.', '',
        f'**Read the report:** {link}', '',
        'Nothing has changed on the website or in Airtable. Next step: tell Claude "check the scraper report" – '
        "it'll turn these into review cards for you to approve. You can close this issue when that's done.",
    ] + (['', '_This is a test run._'] if TEST else []))
    with open(os.path.join(tmp, 'notify.md'), 'w', encoding='utf-8') as f:
        f.write(body)
    with open(os.path.join(tmp, 'notify_title.txt'), 'w', encoding='utf-8') as f:
        f.write(title)


# ---------------------------------------------------------------- main
def main():
    print(f'The Little Local scraper – {TODAY}' + (' (TEST)' if TEST else ''))
    sources = airtable(SOURCES_TABLE)
    if sources:
        print('Sources columns:', sorted({k for s in sources for k in s}))
    events = airtable(EVENTS_TABLE, ['id', 'event_name', 'venue_name', 'status', 'link', 'start_time', 'end_time',
                                     'recurrence_detail', 'frequency', 'next_date', 'expiry_date', 'term_time', 'cost', 'booking'])
    print(f'{len(sources)} sources, {len(events)} events ({api_calls} Airtable reads)')

    live = [e for e in events if (e.get('status') or '').lower() == 'live' and (e.get('link') or '').startswith('http')]
    by_link = {}
    for e in live:
        by_link.setdefault(e['link'].strip(), []).append(e)
    known_names = {}
    for e in events:
        if (e.get('link') or '').startswith('http'):
            n = (e.get('event_name') or '').lower()
            n = re.split(r'[–(:|]', n)[0].strip()[:30]
            if len(n) > 6:
                known_names.setdefault(host(e['link']), set()).add(n)

    # 1. event pages we list
    todo = []
    for url, rows in by_link.items():
        if any(h in host(url) for h in SKIP_HOSTS):
            continue
        council = 'walthamforest.gov.uk/events/' in url
        soon = any(re.match(r'\d{4}-\d\d-\d\d$', r.get('next_date', '')) and
                   0 <= (dt.date.fromisoformat(r['next_date']) - TODAY).days <= 10 for r in rows)
        one_off = any((r.get('frequency') or '').lower().startswith('one') for r in rows)
        every = 1 if (council or soon) else (3 if one_off else 7)
        if due(url, every) or (council and os.environ.get('RECHECK_COUNCIL')):
            todo.append((url, rows, every))
    # 2. source pages
    src_todo, skipped = [], []
    source_urls = set()
    for s in sources:
        url = (s.get('url') or '').strip()
        if not url.startswith('http') or url in source_urls or any(h in host(url) for h in SKIP_HOSTS):
            continue
        source_urls.add(url)
        diff = (s.get('scrape_difficulty') or '').lower()
        if diff.startswith('hard') or 'walthamforest.gov.uk/events' == url.rstrip('/').split('://')[-1].removeprefix('www.'):
            if diff.startswith('hard'):
                skipped.append(f"{s.get('source_name') or url} – {s.get('scrape_difficulty')} ({url})")
            continue
        every = days_for(s.get('check_every'))
        if bookwhen_account(url):
            every = min(every, 7)   # class schedules change often; reading one is cheap
        if due(url, every):
            src_todo.append(s)
    # every Bookwhen provider we list gets its whole schedule watched weekly, Sources row or not
    for e in live:
        acct = bookwhen_account(e.get('link'))
        url = f'https://bookwhen.com/{acct}'
        if acct and url not in source_urls:
            source_urls.add(url)
            if due(url, 7):
                src_todo.append({'url': url, 'source_name': f'Bookwhen: {acct}', 'check_every': 'Weekly'})
    print(f'Due today: {len(todo)} event pages, {len(src_todo)} source pages')

    n_ev = n_src = 0
    for url, rows, every in todo:
        if time.time() - START > MAX_MINUTES * 60:
            print('Out of time – the rest wait for tomorrow')
            break
        print('event ', url)
        check_event_page(url, rows, every)
        n_ev += 1
    for s in src_todo:
        if time.time() - START > MAX_MINUTES * 60:
            print('Out of time – the rest wait for tomorrow')
            break
        print('source', s['url'])
        check_source(s, events, known_names)
        n_src += 1
    # a source page that is also an event's own page gets the event checks too (no second visit)
    done = {u for u, _, _ in todo}
    for s in src_todo:
        u = s['url'].strip()
        if u in by_link and u not in done and u in page_cache:
            check_event_page(u, by_link[u], 7)
    if time.time() - START < MAX_MINUTES * 60:
        discover_council(events, known_names)
    check_eventbrite(events)

    # forget reports about things that have been quiet for 60 days, so they can be reported again
    for fp in [k for k, v in reported.items() if fp_old(v)]:
        del reported[fp]
    if browser:
        browser.close()
    report_path, text = write_report(n_ev + n_src, n_src, n_ev, skipped)
    save('state/checked.json', checked)
    save(REPORTED_FILE, reported)
    try:
        os.remove(os.path.join(STATE, 'state/reported.json'))   # old name, written only by test runs
    except FileNotFoundError:
        pass
    save('state/photos.json', photos)
    save('state/hidden.json', hidden)
    write_notification(report_path)
    print('\n' + text)


def fp_old(v):
    try:
        return (TODAY - dt.date.fromisoformat(v.get('last', v.get('first')))).days > 60
    except Exception:
        return False


if __name__ == '__main__':
    main()
