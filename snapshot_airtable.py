"""Save a read-only list of every Airtable Events row (any status) to data/airtable-snapshot.json.

Only reads (a few paged GET calls). Keeps just the fields needed to check ids, status and dates;
notes and other free text are left out. The workflow publishes the file to the `airtable-snapshot` branch.
"""
import json, os, urllib.parse, urllib.request

TOKEN = os.environ['AIRTABLE_TOKEN']
URL = 'https://api.airtable.com/v0/appG42DbKfRJqFOLS/tbl3LCDYBHSR1gp17'
KEEP = ['id', 'event_name', 'venue_name', 'area', 'status', 'frequency', 'next_date', 'expiry_date', 'last_verified', 'source']

rows, offset = [], None
while True:
    q = {'pageSize': '100'}
    if offset: q['offset'] = offset
    req = urllib.request.Request(URL + '?' + urllib.parse.urlencode(q), headers={'Authorization': 'Bearer ' + TOKEN})
    with urllib.request.urlopen(req, timeout=60) as r: page = json.load(r)
    rows += [{k: rec['fields'].get(k, '') for k in KEEP} for rec in page['records']]
    offset = page.get('offset')
    if not offset: break

def num(r):
    try: return int(str(r['id']))
    except ValueError: return 10**9
rows.sort(key=num)
os.makedirs('data', exist_ok=True)
with open('data/airtable-snapshot.json', 'w', encoding='utf-8') as f:
    json.dump({'rows': len(rows), 'highest_numeric_id': max((num(r) for r in rows if num(r) < 10**9), default=0), 'events': rows}, f, ensure_ascii=False, indent=0)
print(len(rows), 'rows saved')
