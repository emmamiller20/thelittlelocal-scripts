#!/usr/bin/env python3
"""
The Little Local — Sitemap Generator
Fetches all Live event record IDs from Airtable and generates a sitemap.xml
for thelittlelocal.org, including all static pages and individual event pages.
Run nightly via GitHub Actions after the scraper.
"""

import os
import json
import urllib.request
import urllib.error
from datetime import date

AIRTABLE_TOKEN = os.environ['AIRTABLE_TOKEN']
AIRTABLE_BASE  = 'appG42DbKfRJqFOLS'
AIRTABLE_TABLE = 'tbl3LCDYBHSR1gp17'
BASE_URL       = 'https://thelittlelocal.org'
OUTPUT_FILE    = 'sitemap.xml'


def fetch_airtable_records():
    """Fetch all record IDs from Airtable (handles pagination)."""
    records = []
    offset = None

    while True:
        url = f'https://api.airtable.com/v0/{AIRTABLE_BASE}/{AIRTABLE_TABLE}?pageSize=100'
        if offset:
            url += f'&offset={offset}'

        req = urllib.request.Request(url, headers={
            'Authorization': f'Bearer {AIRTABLE_TOKEN}',
            'Content-Type': 'application/json'
        })

        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            error_body = e.read().decode('utf-8')
            print(f'HTTP {e.code} error: {error_body}')
            raise

        records.extend(data.get('records', []))
        offset = data.get('offset')
        if not offset:
            break

    return records


def build_sitemap(record_ids):
    """Build sitemap.xml content."""
    today = date.today().isoformat()

    static_pages = [
        ('/', '1.0', 'daily'),
        ('/events', '0.9', 'daily'),
        ('/about', '0.7', 'weekly'),
    ]

    lines = ['<?xml version="1.0" encoding="UTF-8"?>']
    lines.append('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">')

    # Static pages
    for path, priority, changefreq in static_pages:
        lines.append('  <url>')
        lines.append(f'    <loc>{BASE_URL}{path}</loc>')
        lines.append(f'    <lastmod>{today}</lastmod>')
        lines.append(f'    <changefreq>{changefreq}</changefreq>')
        lines.append(f'    <priority>{priority}</priority>')
        lines.append('  </url>')

    # Event pages
    for record_id in record_ids:
        lines.append('  <url>')
        lines.append(f'    <loc>{BASE_URL}/events/{record_id}</loc>')
        lines.append(f'    <lastmod>{today}</lastmod>')
        lines.append(f'    <changefreq>weekly</changefreq>')
        lines.append(f'    <priority>0.8</priority>')
        lines.append('  </url>')

    lines.append('</urlset>')
    return '\n'.join(lines)


def main():
    print('Fetching Airtable records...')
    records = fetch_airtable_records()

    # Debug: show field names from first record so we can confirm the Status field name
    if records:
        print(f'Fields in first record: {list(records[0].get("fields", {}).keys())}')

    # Only include Live events
    live_ids = [
        r['id'] for r in records
        if r.get('fields', {}).get('status') == 'Live'
    ]

    print(f'Found {len(live_ids)} Live events out of {len(records)} total records')

    sitemap = build_sitemap(live_ids)

    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        f.write(sitemap)

    print(f'Written {OUTPUT_FILE} with {len(live_ids)} event URLs + 3 static pages')


if __name__ == '__main__':
    main()
