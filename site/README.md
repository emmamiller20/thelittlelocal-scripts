# The Little Local website

The website at thelittlelocal.org is built from the Airtable **Events** table (found by its ID, so renaming the table or base is safe).

- **Rebuilds automatically** at about 6am, 12pm and 5pm (UK winter time), three times a day so the site stays inside Airtable's free API allowance.
- **To update straight away** after an upload: GitHub → Actions → *Build website* → *Run workflow*.
- Only rows with `status = Live` appear. One-off events disappear after their date; weekly ones skip bank holidays and (if term-time) school holidays.
- Internal notes (lines with CHECK, "duplicate", "Inactive …" etc.) are hidden from the public pages.

Files: `build.py` (reads Airtable, writes the site), `dates.py` (date rules), `page.html` (page frame), `about.html`, `static/` (styles, script, icon, 404 redirects for old Softr links).

Test locally with a CSV: `python site/build.py --csv events_v21_live_only.csv --out public --no-geo`
