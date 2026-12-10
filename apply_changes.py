"""Apply approved event changes to the Airtable Events table.

Each file in changes/pending/ is a JSON list of records, each a dict of Airtable field values that
includes "id" (The Little Local's own event number). A record with an id already in the table is
updated; a new id is added. After a successful run the file is moved to changes/applied/.
Only Claude writes these files, and only after Emma has approved the changes on the review page.
"""
import glob, json, os, shutil, sys, urllib.request

TOKEN = os.environ['AIRTABLE_TOKEN']
URL = 'https://api.airtable.com/v0/appG42DbKfRJqFOLS/tbl3LCDYBHSR1gp17'

import re
skipped = set()   # columns in our data that the Airtable table doesn't have (e.g. founder_verified)

def call(method, body):
    while True:
        for rec in body['records']:
            for k in skipped: rec['fields'].pop(k, None)
        req = urllib.request.Request(URL, data=json.dumps(body).encode(), method=method,
                                     headers={'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=60) as r: return json.load(r)
        except urllib.error.HTTPError as e:
            msg = e.read().decode()
            m = re.search(r'Unknown field name: \\?"([^"\\]+)', msg)
            if e.code == 422 and m and m.group(1) not in skipped:
                print('Skipping a column the table does not have:', m.group(1)); skipped.add(m.group(1)); continue
            sys.exit(f'Airtable said {e.code}: {msg[:500]}')

files = sorted(glob.glob('changes/pending/*.json'))
if not files: print('No pending changes.'); sys.exit(0)
os.makedirs('changes/applied', exist_ok=True)
for f in files:
    recs = json.load(open(f, encoding='utf-8'))
    for i in range(0, len(recs), 10):   # Airtable takes 10 records per request
        batch = [{'fields': {k: v for k, v in r.items() if v not in (None,)}} for r in recs[i:i + 10]]
        res = call('PATCH', {'performUpsert': {'fieldsToMergeOn': ['id']}, 'typecast': True, 'records': batch})
        print(f, f'{len(res.get("createdRecords", []))} added,', f'{len(res.get("updatedRecords", []))} updated')
    shutil.move(f, os.path.join('changes/applied', os.path.basename(f)))
