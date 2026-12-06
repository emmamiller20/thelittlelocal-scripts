#!/usr/bin/env python3
"""
The Little Local — WF Council event scraper
Fetches all WF Council event pages, compares to Airtable, reports changes.
Also monitors other third-party event pages (wildlondon, etc.) for new/changed events.
Run daily via GitHub Actions.
"""

import os
import re
import json
import time
import urllib.request
import urllib.error
from datetime import datetime
from html.parser import HTMLParser

AIRTABLE_TOKEN = os.environ['AIRTABLE_TOKEN']
AIRTABLE_BASE  = 'appG42DbKfRJqFOLS'
AIRTABLE_TABLE = 'tbl3LCDYBHSR1gp17'

# All WF Council event URLs — sourced directly from database
WF_URLS = [
    "https://www.walthamforest.gov.uk/events/stay-and-play-walthamstow-library-friday",
    "https://www.walthamforest.gov.uk/events/sensory-play-and-learn-leytonstone-family-hub",
    "https://www.walthamforest.gov.uk/events/sensory-play-and-learn-best-start-family-hub-walthamstow",
    "https://www.walthamforest.gov.uk/events/under-2s-play-session-best-start-family-hub-leytonstone",
    "https://www.walthamforest.gov.uk/events/bambinis-music-and-play-0-1-queens-road-family-hub",
    "https://www.walthamforest.gov.uk/events/little-ballers-queens-road-family-hub",
    "https://www.walthamforest.gov.uk/events/outdoor-dads-club-grow-wild",
    "https://www.walthamforest.gov.uk/events/grow-wild-explorer-first-session",
    "https://www.walthamforest.gov.uk/events/123-mini-chefs-best-start-family-hub-queens-road",
    "https://www.walthamforest.gov.uk/events/play-and-learn-under-2s-seddon-centre-leyton",
    "https://www.walthamforest.gov.uk/events/lets-create-seddon-centre-leyton",
    "https://www.walthamforest.gov.uk/events/lets-create-best-start-family-hub-leytonstone",
    "https://www.walthamforest.gov.uk/events/stay-and-play-leytonstone-library",
    "https://www.walthamforest.gov.uk/events/leytonstone-library-kids-film-club",
    "https://www.walthamforest.gov.uk/events/stay-and-play-barclay-primary-school-hoe-street",
    "https://www.walthamforest.gov.uk/events/sensory-play-and-learn-best-start-family-hub-chingford",
    "https://www.walthamforest.gov.uk/events/dads-stay-and-play-chingford-library",
    "https://www.walthamforest.gov.uk/events/little-ballers-chingford-library",
    "https://www.walthamforest.gov.uk/events/stay-and-play-chingford-library-tuesday",
    "https://www.walthamforest.gov.uk/events/stay-and-play-chingford-library-thursday",
    "https://www.walthamforest.gov.uk/events/stay-and-play-parkside-primary-school",
    "https://www.walthamforest.gov.uk/events/grandparents-group-best-start-family-hub-chingford",
    "https://www.walthamforest.gov.uk/events/stay-and-play-leyton-library-tuesday",
    "https://www.walthamforest.gov.uk/events/dads-stay-and-play-leyton-library",
    "https://www.walthamforest.gov.uk/events/stay-and-play-downsell-primary",
    "https://www.walthamforest.gov.uk/events/dads-stay-and-play-leytonstone-library",
    "https://www.walthamforest.gov.uk/events/under-2s-play-session-best-start-family-hub-leytonstone",
    "https://www.walthamforest.gov.uk/events/lets-create-best-start-family-hub-leytonstone",
    "https://www.walthamforest.gov.uk/events/play-and-learn-0-4-best-start-family-hub-leytonstone",
    "https://www.walthamforest.gov.uk/events/childrens-film-club-walthamstow-library",
    "https://www.walthamforest.gov.uk/events/stories-and-rhymes-walthamstow-library",
    "https://www.walthamforest.gov.uk/events/stories-and-rhymes-hale-end-library-wednesday",
    "https://www.walthamforest.gov.uk/events/stay-and-play-lea-bridge-library",
]

# WF Council listing pages to crawl for event discovery
# The scraper checks these for /events/<slug> links not already in WF_URLS or Airtable
WF_DISCOVERY_PAGES = [
    "https://www.walthamforest.gov.uk/events",
    "https://www.walthamforest.gov.uk/children-young-people-and-families",
    "https://www.walthamforest.gov.uk/children-young-people-and-families/family-activities-and-events",
]

# Third-party event pages to monitor for new/changed events
THIRD_PARTY_MONITORS = [
    {
        "name": "Walthamstow Wetlands (London Wildlife Trust)",
        "url": "https://www.wildlondon.org.uk/nature-reserves/walthamstow-wetlands/events",
        "parser": "wildlondon",
        "db_link_match": "wildlondon.org.uk",  # matches Airtable records by this string in link field
    },
]


# ── WF Council parser ──────────────────────────────────────────────────────────

class WFPageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.data = {}
        self._current_label = None
        self._in_label = False
        self._in_value = False
        self._label_text = ''
        self._value_text = ''
        self._in_h1 = False
        self._h1_text = ''

    def handle_starttag(self, tag, attrs):
        if tag == 'h1':
            self._in_h1 = True
            self._h1_text = ''
        if tag == 'dt':
            self._in_label = True
            self._label_text = ''
        if tag == 'dd':
            self._in_value = True
            self._value_text = ''

    def handle_endtag(self, tag):
        if tag == 'h1':
            self._in_h1 = False
            if self._h1_text.strip():
                self.data['event_name'] = self._h1_text.strip()
        if tag == 'dt':
            self._in_label = False
            self._current_label = self._label_text.strip().lower()
        if tag == 'dd':
            self._in_value = False
            if self._current_label:
                self.data[self._current_label] = self._value_text.strip()

    def handle_data(self, data):
        if self._in_h1:
            self._h1_text += data
        if self._in_label:
            self._label_text += data
        if self._in_value:
            self._value_text += data


# ── Wild London parser ─────────────────────────────────────────────────────────

class WildLondonEventsParser(HTMLParser):
    """
    Parses the London Wildlife Trust nature reserve events listing page.
    Extracts event name, date, and time from the event cards.
    """
    def __init__(self):
        super().__init__()
        self.events = []
        self._in_event = False
        self._in_title = False
        self._in_date = False
        self._in_time = False
        self._current = {}
        self._depth = 0
        self._event_start_depth = None
        # Tag/class heuristics — may need tuning if LWT changes their template
        self._title_tags = {'h2', 'h3', 'h4'}
        self._collecting_title = False
        self._title_text = ''
        self._date_text = ''
        self._time_text = ''
        self._in_article = False
        self._article_depth = 0

    def handle_starttag(self, tag, attrs):
        attr_dict = dict(attrs)
        classes = attr_dict.get('class', '')
        self._depth += 1

        # Treat <article> or divs with 'event' in class as event containers
        if tag == 'article' or (tag == 'div' and 'event' in classes.lower()):
            self._in_article = True
            self._article_depth = self._depth
            self._current = {}
            self._title_text = ''
            self._date_text = ''
            self._time_text = ''

        if self._in_article:
            if tag in self._title_tags:
                self._collecting_title = True
                self._title_text = ''
            # Look for time/date elements
            if tag == 'time' or 'date' in classes.lower():
                self._in_date = True
                self._date_text = ''
                # datetime attribute is reliable if present
                dt = attr_dict.get('datetime', '')
                if dt:
                    self._current['datetime_attr'] = dt
            if 'time' in classes.lower() and tag not in ('article', 'section'):
                self._in_time = True
                self._time_text = ''

    def handle_endtag(self, tag):
        if self._in_article:
            if tag in self._title_tags and self._collecting_title:
                self._collecting_title = False
                if self._title_text.strip():
                    self._current['name'] = self._title_text.strip()
            if tag == 'time' or self._in_date:
                self._in_date = False
                if self._date_text.strip():
                    self._current['date'] = self._date_text.strip()
            if self._in_time:
                self._in_time = False
                if self._time_text.strip():
                    self._current['time'] = self._time_text.strip()

        if (tag == 'article') and self._in_article and self._depth <= self._article_depth:
            self._in_article = False
            if self._current.get('name'):
                self.events.append(dict(self._current))
            self._current = {}

        self._depth -= 1

    def handle_data(self, data):
        if self._in_article:
            if self._collecting_title:
                self._title_text += data
            if self._in_date:
                self._date_text += data
            if self._in_time:
                self._time_text += data


def parse_wildlondon_events(html):
    """
    Parse a Wild London events listing page.
    Falls back to regex extraction if the structural parser finds nothing.
    """
    parser = WildLondonEventsParser()
    parser.feed(html)

    if parser.events:
        return parser.events

    # Fallback: regex-based extraction of event titles and date strings
    events = []
    # Match headings followed by date-like text
    blocks = re.findall(
        r'<h[2-4][^>]*>(.*?)</h[2-4]>.*?'
        r'(\d{1,2}\s+\w+\s+\d{4}(?:\s+to\s+\d{1,2}\s+\w+\s+\d{4})?)',
        html, re.DOTALL | re.IGNORECASE
    )
    for title_html, date_str in blocks:
        title = re.sub(r'<[^>]+>', '', title_html).strip()
        if title and len(title) > 3:
            events.append({'name': title, 'date': date_str.strip()})

    return events


# ── Shared utilities ───────────────────────────────────────────────────────────

def fetch_page(url):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode('utf-8', errors='replace'), resp.status
    except urllib.error.HTTPError as e:
        return None, e.code
    except Exception as e:
        return None, str(e)


def parse_wf_page(html):
    parser = WFPageParser()
    parser.feed(html)
    return parser.data


def parse_times(date_str):
    if not date_str:
        return None, None
    m = re.search(r'(\d{1,2}(?::\d{2})?(?:am|pm))\s+to\s+(\d{1,2}(?::\d{2})?(?:am|pm))', date_str, re.I)
    if m:
        return m.group(1), m.group(2)
    return None, None


def normalize_time(t):
    if not t:
        return None
    t = t.strip().lower()
    try:
        fmt = '%I:%M%p' if ':' in t else '%I%p'
        return datetime.strptime(t, fmt).strftime('%H:%M')
    except:
        return t


# ── Airtable ───────────────────────────────────────────────────────────────────

def airtable_request(method, path, body=None):
    url = f'https://api.airtable.com/v0/{AIRTABLE_BASE}/{AIRTABLE_TABLE}{path}'
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Authorization', f'Bearer {AIRTABLE_TOKEN}')
    req.add_header('Content-Type', 'application/json')
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


def get_all_airtable_records():
    """Fetch all records from Airtable, handling pagination."""
    records = []
    offset = None
    while True:
        path = '?pageSize=100'
        if offset:
            path += f'&offset={offset}'
        result = airtable_request('GET', path)
        records.extend(result.get('records', []))
        offset = result.get('offset')
        if not offset:
            break
    return records


def find_matching_records(airtable_records, url):
    """Find all Airtable records whose link matches the given URL."""
    matches = []
    for r in airtable_records:
        fields = r.get('fields', {})
        link = fields.get('link', '') or fields.get('Link', '') or fields.get('URL', '') or fields.get('url', '')
        if link and url in link:
            matches.append(r)
    return matches


def detect_changes(fields, fetched):
    """Compare Airtable fields with freshly scraped values. Return dict of changes."""
    changes = {}

    date_field = fetched.get('event date', '') or fetched.get('date', '')
    how_often  = fetched.get('how often', '') or fetched.get('frequency', '')
    cost       = fetched.get('cost', '')

    start_raw, end_raw = parse_times(date_field)
    start_norm = normalize_time(start_raw)
    end_norm   = normalize_time(end_raw)

    # Time changes
    for key_at, key_local, val in [
        ('Start Time', 'start_time', start_norm),
        ('End Time',   'end_time',   end_norm),
    ]:
        stored = fields.get(key_at, '')
        if val and stored and val != stored:
            changes[key_at] = {'from': stored, 'to': val}

    # Cost changes
    if cost:
        stored_cost = fields.get('Cost', '') or ''
        cost_is_free = cost.strip().lower().startswith('free')
        stored_is_free = stored_cost.lower() in ('free', 'free – just turn up', 'free, just turn up')
        if cost_is_free and not stored_is_free and stored_cost:
            changes['Cost'] = {'from': stored_cost, 'to': cost.strip()}
        elif not cost_is_free and stored_is_free:
            changes['Cost'] = {'from': stored_cost, 'to': cost.strip()}

    # Recurrence / day changes
    if how_often:
        stored_rec = fields.get('Recurrence Detail', '') or ''
        days = ['monday','tuesday','wednesday','thursday','friday','saturday','sunday']
        stored_day = next((d for d in days if d in stored_rec.lower()), None)
        fetched_day = next((d for d in days if d in how_often.lower()), None)
        if stored_day and fetched_day and stored_day != fetched_day:
            changes['Recurrence Detail'] = {'from': stored_rec, 'to': how_often}

    return changes


def apply_changes(record_id, changes):
    """Push approved changes to Airtable."""
    fields = {k: v['to'] for k, v in changes.items()}
    airtable_request('PATCH', f'/{record_id}', {'fields': fields})


# ── Third-party monitor ────────────────────────────────────────────────────────

def scrape_third_party(monitor, airtable_records, results):
    """
    Fetch a third-party events page, parse it, and report what's found.
    Flags new events (not in Airtable) for manual review.
    """
    name = monitor['name']
    url  = monitor['url']
    parser_type = monitor['parser']
    db_match = monitor.get('db_link_match', '')

    print(f"\nMonitoring: {name}")
    print(f"  URL: {url}")

    html, status = fetch_page(url)
    if html is None:
        print(f"  ❌ DEAD ({status})")
        results['dead'].append({'url': url, 'status': status, 'source': name})
        return

    # Parse
    if parser_type == 'wildlondon':
        events = parse_wildlondon_events(html)
    else:
        print(f"  ⚠️  Unknown parser type: {parser_type}")
        return

    if not events:
        print(f"  ⚠️  No events found — page structure may have changed")
        results['third_party_warnings'].append({
            'source': name, 'url': url,
            'issue': 'No events parsed — check page structure'
        })
        return

    print(f"  Found {len(events)} events on page")

    # Find Airtable records linked to this source
    db_records = [
        r for r in airtable_records
        if db_match and db_match in (
            r.get('fields', {}).get('link', '') or
            r.get('fields', {}).get('Link', '') or ''
        )
    ]
    db_names = {r.get('fields', {}).get('Event Name', '').lower() for r in db_records}

    new_events = []
    for ev in events:
        ev_name = ev.get('name', '')
        ev_date = ev.get('date', ev.get('datetime_attr', ''))
        ev_time = ev.get('time', '')
        label = f"{ev_name} ({ev_date})" if ev_date else ev_name

        # Rough name match against DB
        matched = any(
            ev_name.lower()[:20] in db_name or db_name[:20] in ev_name.lower()
            for db_name in db_names
        ) if db_names else False

        if not matched:
            print(f"  🆕 Possibly new: {label}")
            new_events.append({'name': ev_name, 'date': ev_date, 'time': ev_time, 'source': name, 'url': url})
        else:
            print(f"  ✓ Known: {label}")

    if new_events:
        results['third_party_new'].extend(new_events)


# ── WF Council discovery ───────────────────────────────────────────────────────

def discover_new_wf_events(known_urls, airtable_records):
    """
    Crawl WF Council event listing pages to find event URLs not already tracked.

    Builds a known-URL set from WF_URLS + any walthamforest.gov.uk/events/ links
    in Airtable, then fetches WF_DISCOVERY_PAGES (with up to 10 pages of pagination
    each) to harvest every /events/<slug> link.  Returns a sorted list of full URLs
    that are in neither source.
    """
    # Build the set of all event URLs we already know about
    known = set()
    for u in known_urls:
        known.add(u.rstrip('/'))

    for r in airtable_records:
        fields = r.get('fields', {})
        for key in ('link', 'Link', 'URL', 'url'):
            link = (fields.get(key) or '').strip().rstrip('/').split('?')[0]
            if 'walthamforest.gov.uk/events/' in link:
                known.add(link)
                break

    found = set()

    for base_url in WF_DISCOVERY_PAGES:
        prev_found_count = len(found)

        for page_num in range(0, 10):  # max 10 pages per listing URL
            url = f"{base_url}?page={page_num}" if page_num > 0 else base_url
            print(f"  Crawling: {url}")
            html, status = fetch_page(url)

            if html is None or status == 404:
                print(f"    ↳ skipped ({status})")
                break

            # Extract all /events/<slug> hrefs — slug must be at least 4 chars
            # and use only lowercase letters, digits and hyphens (no bare /events)
            slugs = re.findall(r'href="(/events/[a-z0-9][a-z0-9\-]{3,})"', html)
            new_on_page = set()
            for slug in slugs:
                full_url = f"https://www.walthamforest.gov.uk{slug}"
                if full_url not in known:
                    new_on_page.add(full_url)

            found |= new_on_page

            # Stop paginating if this page added nothing new
            if not new_on_page and page_num > 0:
                break

            time.sleep(0.5)

        newly_added = len(found) - prev_found_count
        if newly_added:
            print(f"  → {newly_added} new URL(s) from {base_url}")

    return sorted(found)


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print(f"The Little Local — Scraper")
    print(f"Run at: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 60)

    # Fetch all Airtable records once
    print("Fetching Airtable records...")
    airtable_records = get_all_airtable_records()
    print(f"  {len(airtable_records)} records loaded")

    results = {
        'ok': [],
        'changed': [],
        'dead': [],
        'not_in_db': [],
        'new_wf_urls': [],
        'third_party_new': [],
        'third_party_warnings': [],
    }
    seen_urls = {}

    # ── WF Council pages ──
    print("\n── WF Council pages ──")
    for url in WF_URLS:
        event_name = url.split('/')[-1].replace('-', ' ').title()

        if url not in seen_urls:
            print(f"\nFetching: {event_name[:50]}")
            html, status = fetch_page(url)
            seen_urls[url] = (html, status)
            time.sleep(0.5)
        else:
            html, status = seen_urls[url]

        if html is None:
            print(f"  ❌ DEAD ({status})")
            results['dead'].append({'url': url, 'status': status})
            continue

        fetched = parse_wf_page(html)
        page_name = fetched.get('event_name', event_name)

        matching = find_matching_records(airtable_records, url)
        if not matching:
            print(f"  ⚠️  Not found in Airtable")
            results['not_in_db'].append({'url': url, 'name': page_name})
            continue

        for record in matching:
            rec_id = record['id']
            fields = record.get('fields', {})
            rec_name = fields.get('Event Name', '') or fields.get('event_name', page_name)
            changes = detect_changes(fields, fetched)

            if changes:
                print(f"  ⚠️  CHANGES for '{rec_name}':")
                for field, diff in changes.items():
                    print(f"       {field}: '{diff['from']}' → '{diff['to']}'")
                results['changed'].append({
                    'record_id': rec_id,
                    'name': rec_name,
                    'url': url,
                    'changes': changes
                })
            else:
                print(f"  ✓ OK: {rec_name}")
                results['ok'].append(rec_name)

    # ── Third-party monitors ──
    print("\n── Third-party monitors ──")
    for monitor in THIRD_PARTY_MONITORS:
        scrape_third_party(monitor, airtable_records, results)
        time.sleep(1)

    # ── WF Council discovery: find event pages not yet tracked ──
    print("\n── WF Council event discovery ──")
    new_wf_urls = discover_new_wf_events(WF_URLS, airtable_records)
    if new_wf_urls:
        print(f"\n  🔍 Found {len(new_wf_urls)} WF Council URL(s) not yet tracked:")
        for url in new_wf_urls:
            print(f"     {url}")
        results['new_wf_urls'] = new_wf_urls
    else:
        print("  ✓ No new WF Council event URLs found")

    # ── Summary ──
    print("\n" + "=" * 60)
    print("SUMMARY")
    print(f"  ✓ No changes:              {len(results['ok'])}")
    print(f"  ⚠️  Changes found:           {len(results['changed'])}")
    print(f"  ❌ Dead pages:              {len(results['dead'])}")
    print(f"  🔍 Not in Airtable:        {len(results['not_in_db'])}")
    print(f"  🔍 New WF URLs discovered: {len(results['new_wf_urls'])}")
    print(f"  🆕 New third-party events: {len(results['third_party_new'])}")
    print(f"  ⚠️  Monitor warnings:       {len(results['third_party_warnings'])}")

    with open('pending_changes.json', 'w') as f:
        json.dump(results, f, indent=2)
    print("\nResults saved to pending_changes.json")

    if results['changed']:
        print("\n⚠️  REVIEW REQUIRED — changes detected but NOT pushed to Airtable.")
        print("Review pending_changes.json and run apply_changes.py to approve.")
        exit(2)
    elif results['dead']:
        print("\n❌ Dead pages found — please check the URLs above.")
        exit(1)
    elif results['new_wf_urls']:
        print("\n🔍 New WF Council event URLs found — review pending_changes.json.")
        exit(2)
    elif results['third_party_new']:
        print("\n🆕 Possibly new third-party events found — review pending_changes.json.")
        exit(2)
    else:
        print("\n✅ All good — no changes detected.")
        exit(0)


if __name__ == '__main__':
    main()
