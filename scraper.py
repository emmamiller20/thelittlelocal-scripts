#!/usr/bin/env python3
"""
The Little Local — WF Council event scraper
Fetches all WF Council event pages, compares to Airtable, reports changes.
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
    "https://www.walthamforest.gov.uk/events/sensory-and-rhymes-paradox-centre",
    "https://www.walthamforest.gov.uk/events/under-2s-play-session-best-start-family-hub-leytonstone",
    "https://www.walthamforest.gov.uk/events/bambinis-music-and-play-0-1-queens-road-family-hub",
    "https://www.walthamforest.gov.uk/events/little-ballers-queens-road-family-hub",
    "https://www.walthamforest.gov.uk/events/outdoor-dads-club-grow-wild",
    "https://www.walthamforest.gov.uk/events/grow-wild-explorer-first-session",
    "https://www.walthamforest.gov.uk/events/123-mini-chefs-best-start-family-hub-queens-road",
    "https://www.walthamforest.gov.uk/events/play-and-learn-under-2s-seddon-centre-leyton",
    "https://www.walthamforest.gov.uk/events/lets-create-seddon-centre-leyton",
    "https://www.walthamforest.gov.uk/events/tambinis-music-and-rhymes-seddon-centre-leyton",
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
]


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


def main():
    print(f"The Little Local — WF Council Scraper")
    print(f"Run at: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 60)

    # Fetch all Airtable records once
    print("Fetching Airtable records...")
    airtable_records = get_all_airtable_records()
    print(f"  {len(airtable_records)} records loaded")

    results = {'ok': [], 'changed': [], 'dead': [], 'not_in_db': []}
    seen_urls = {}

    for url in WF_URLS:
        event_name = url.split('/')[-1].replace('-', ' ').title()

        # Fetch page (deduplicate)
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

    # Summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print(f"  ✓ No changes:    {len(results['ok'])}")
    print(f"  ⚠️  Changes found: {len(results['changed'])}")
    print(f"  ❌ Dead pages:    {len(results['dead'])}")
    print(f"  🔍 Not in DB:    {len(results['not_in_db'])}")

    # Save results for review step
    with open('pending_changes.json', 'w') as f:
        json.dump(results, f, indent=2)
    print("\nResults saved to pending_changes.json")

    if results['changed']:
        print("\n⚠️  REVIEW REQUIRED — changes detected but NOT pushed to Airtable.")
        print("Review pending_changes.json and run apply_changes.py to approve.")
        # Exit with code 2 to signal changes found (Actions can notify on this)
        exit(2)
    elif results['dead']:
        print("\n❌ Dead pages found — please check the URLs above.")
        exit(1)
    else:
        print("\n✅ All good — no changes detected.")
        exit(0)


if __name__ == '__main__':
    main()
