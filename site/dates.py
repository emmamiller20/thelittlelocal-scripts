import re,datetime as dt
D=dt.date
# WF school holidays 2026-27 (term: Autumn 2 Sep–18 Dec 2026, half term 26–30 Oct; Spring 4 Jan–25 Mar 2027, half term 15–19 Feb; Summer 12 Apr–22 Jul 2027, half term 31 May–4 Jun)
HOL=[(D(2026,10,26),D(2026,10,30)),(D(2026,12,19),D(2027,1,3)),(D(2027,2,15),D(2027,2,19)),(D(2027,3,26),D(2027,4,11)),(D(2027,5,31),D(2027,6,4)),(D(2027,7,23),D(2027,8,31))]
# Public holidays (England) + Christmas/Boxing/New Year's Day themselves — never used as a calculated next date (Emma, 8 Dec 2026)
BANK={D(2026,12,25),D(2026,12,26),D(2026,12,28),D(2027,1,1),D(2027,3,26),D(2027,3,29),D(2027,5,3),D(2027,5,31),D(2027,8,30),
      D(2027,12,25),D(2027,12,26),D(2027,12,27),D(2027,12,28),D(2028,1,1),D(2028,1,3)}
def inhol(d): return any(a<=d<=b for a,b in HOL)
DAYS={'mon':0,'tue':1,'wed':2,'thu':3,'fri':4,'sat':5,'sun':6}
PAT=r'\b(mon|tue|wed|thu|fri|sat|sun)(?:day|days|s|\.)?\b|\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b'
def weekdays(text):
    t=text.lower()
    m=re.search(r'\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\s*(?:to|–|-)\s*(mon|tue|wed|thu|fri|sat|sun)[a-z]*',t)
    if m:
        a,b=DAYS[m.group(1)],DAYS[m.group(2)]; return list(range(a,b+1)) if a<=b else []
    found=set()
    for a,b in re.findall(PAT,t):
        found.add(DAYS[(a or b)[:3]])
    return sorted(found)
def next_date(recurrence,term_only,today):
    w=weekdays(recurrence)
    if not w: return None
    d=today
    for _ in range(400):
        if d.weekday() in w and d not in BANK and not (term_only and inhol(d)): return d
        d+=dt.timedelta(1)
ORD={'first':1,'second':2,'third':3,'fourth':4,'last':-1}
def nth_weekday(y,m,wd,n):
    import calendar
    days=[D(y,m,d) for d in range(1,calendar.monthrange(y,m)[1]+1) if D(y,m,d).weekday()==wd]
    return days[n-1] if n>0 else days[-1]
def monthly_next(recurrence,today):
    t=recurrence.lower()
    m=re.search(r'\b(first|second|third|fourth|last)\s+(?:and\s+\w+\s+)?(mon|tue|wed|thu|fri|sat|sun)[a-z]*',t)
    if not m: return None
    n=ORD[m.group(1)]; wd=DAYS[m.group(2)]
    y,mo=today.year,today.month
    for _ in range(14):
        d=nth_weekday(y,mo,wd,n)
        if d>=today and d not in BANK: return d
        mo+=1
        if mo>12: mo=1;y+=1
