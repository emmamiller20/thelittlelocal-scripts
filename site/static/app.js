{
const B = window.BASE || '';
const app = document.getElementById('app');
/* School-holiday notice: dismiss it, and stay dismissed on this device until the notice ends. */
{ const hol = document.getElementById('hol'), x = hol && hol.querySelector('.hol-x');
  if (hol && x) { try { if (localStorage.getItem('hol-x') === x.dataset.until) hol.hidden = true; } catch (e) {}
    x.addEventListener('click', () => { hol.hidden = true; try { localStorage.setItem('hol-x', x.dataset.until); } catch (e) {} }); } }
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pad = n => String(n).padStart(2, '0');
const iso = d => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
const now = new Date(); const T = iso(now); const TM = iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1));
const DAYS = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
const MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const pd = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const dname = s => s === T ? 'Today' : s === TM ? 'Tomorrow' : DAYS[pd(s).getDay()].slice(0, 3) + ' ' + pd(s).getDate() + ' ' + MON[pd(s).getMonth()];
const AREAS = {E17:'Walthamstow', E10:'Leyton', E11:'Leytonstone', E4:'Chingford'};

/* Photos (Pexels, as used on the old site). Each activity gets one of its type's photos, the same one every time. */
const PX = id => `https://images.pexels.com/photos/${id}/pexels-photo-${id}.jpeg?auto=compress&cs=tinysrgb&w=640&h=440&fit=crop`;
const POOL = {
  'Stay & Play':[8435791,39629993,7705713,7946407,3661456], 'Sensory':[6693308,39629993,27177805], 'Story & Reading':[6393165,12788609],
  'Fitness & Yoga':[38430253], 'Music':[8363157,8535238], 'Sport':[36871459],
  'Arts & Crafts':[7031298,33738065,6941078,3662630], 'Gardening':[7782192,11286045], '*':[32504627,8432222,7898481,5094096,8435791,7705713]};
/* Football classes are listed after everything else on the same day, so other activities are easier to find. */
const isBall = e => /football|soccer|ballers/i.test(e.name + ' ' + e.type) ? 1 : 0;
const hash = s => [...String(s)].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
/* Football/soccer classes get photos matched to the age group: little ones under 5, older children 5+, any mix if no age is given. */
const BALL_YOUNG = [23944958, 4241359], BALL_OLDER = [7307483, 8813567, 972513];
const ballPool = e => { const a = String(e.ages || ''); const n = parseFloat((a.match(/\d+(\.\d+)?/) || [])[0]);
  return /baby|toddler|pre-?school/i.test(a) || n < 5 ? BALL_YOUNG : !a ? BALL_YOUNG.concat(BALL_OLDER) : BALL_OLDER; };
/* Photos matched to what the activity is. The name is checked first (first rule that matches wins), then the type, then a general play photo. */
const NAME_PHOTOS = [
  [/feeding|breastfe|nursing|HENRY/i, [10956985, 10472186, 7491270]],
  [/duplo|lego|construction|building block|blocks/i, [32325655, 3661342, 3933255]],
  [/swim|splash|aqua/i, [6011945, 12918910, 32928609]],
  [/garden|green gym|planting|allotment/i, [7782192, 11286045]],
  [/film|cinema|movie/i, [28397777, 8790328]],
  [/yoga|massage/i, [5093595, 4457982]],
  [/tuff tray|messy|sensory/i, [8435776]]];
const nameRule = e => { const n = String(e.name || ''); const r = NAME_PHOTOS.find(x => x[0].test(n)); return r ? r[1] : null; };
const photo = e => { const p = /football|soccer|ballers/i.test(String(e.name || '')) ? ballPool(e) : (nameRule(e) || POOL[e.type] || POOL['*']); return PX(p[hash(e.id) % p.length]); };
const stamp = d => d ? `<span class="stamp"><small>${d === T ? 'Today' : d === TM ? 'Tmrw' : DAYS[pd(d).getDay()].slice(0, 3)}</small><b>${pd(d).getDate()}</b></span>` : '';
const artInner = (e, d) => `<span class="tag">${esc(e.type)}</span>${stamp(d)}`;
const art = (e, d) => `<div class="art" style="background-image:linear-gradient(180deg,rgba(0,0,0,0) 55%,rgba(0,0,0,.18)),url('${photo(e)}')">${artInner(e, d)}</div>`;
const time = e => e.start ? (e.end && e.end !== 'Various' ? e.start + '–' + e.end : e.start) : '';
const nextOn = (e, from) => e.dates.find(d => d >= (from || T));
const url = e => `${B}/e/${e.slug}/`;
let HOME = null;
const miles = e => (HOME && e.geo) ? haversine(HOME, e.geo) : null;
function haversine(a, b) { const R = 3958.8, r = x => x * Math.PI / 180; const dl = r(b[0] - a[0]), dn = r(b[1] - a[1]);
  const h = Math.sin(dl / 2) ** 2 + Math.cos(r(a[0])) * Math.cos(r(b[0])) * Math.sin(dn / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(h)); }
/* "0.8 mi · 19 min walk": straight-line distance, with walking time at about 3 mph
   allowing for streets not being straight (×1.25). Walking time is left off past about an hour. */
const away = mi => { if (mi < 0.1) return 'Nearby · 2 min walk'; const m = Math.max(2, Math.round(mi * 1.25 * 20));
  return mi.toFixed(1) + ' mi' + (m <= 60 ? ' · ' + m + ' min walk' : ''); };
const card = (e, from) => { const n = nextOn(e, from), mi = miles(e);
  return `<a class="card" href="${url(e)}">${art(e, n)}<div class="body"><h3>${esc(e.name)}</h3><span class="m">${esc(e.venue)}</span>
  <span class="m">${esc(e.area)}${(e.ages || e.bands.length) ? ' · ' + esc(e.ages || e.bands.join(', ')) : ''}</span>
  <span class="m">${esc(e.when)}${time(e) ? ' · ' + esc(time(e)) : ''}</span>
  <span class="c"><span>${esc(e.cost)}</span>${mi != null ? `<span class="dist">${away(mi)}</span>` : ''}</span></div></a>`; };

let EV = [];
const KEYS = ['q','day','tod','area','band','age','type','io','freq','pc','within'];
const F = Object.fromEntries(KEYS.map(k => [k, '']));
let shown = 24;
const weekend = () => { const o = []; for (let i = 0; i < 7; i++) { const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + i); if (d.getDay() === 6 || d.getDay() === 0) o.push(iso(d)); } return o; };
function match(e) {
  if (F.q) { const s = (e.name + ' ' + e.venue + ' ' + e.type + ' ' + e.notes + ' ' + e.address).toLowerCase(); if (!F.q.toLowerCase().split(/\s+/).every(w => s.includes(w))) return false; }
  if (F.day) { const ds = e.dates.filter(d => d >= T);
    if (F.day === 'today' && !ds.includes(T)) return false;
    if (F.day === 'tomorrow' && !ds.includes(TM)) return false;
    if (F.day === 'weekend') { const w = weekend(); if (!ds.some(d => w.includes(d))) return false; }
    if (DAYS.includes(F.day) && !ds.includes(nextDay(F.day))) return false; }
  if (F.tod && e.tod !== F.tod) return false;
  if (F.area && e.area !== F.area) return false;
  if (F.band && e.band !== F.band) return false;
  if (F.age && !(e.bands.includes(F.age) || e.bands.includes('All ages'))) return false;
  if (F.type && e.type !== F.type) return false;
  if (F.io && !e.io.toLowerCase().includes(F.io.toLowerCase())) return false;
  if (F.freq === 'regular' && !e.regular) return false; if (F.freq === 'oneoff' && e.regular) return false;
  if (F.within && HOME) { const m = miles(e); if (m == null || m > +F.within) return false; }
  return true; }
/* A weekday in the Day filter means the next one coming up (today counts), e.g. "Saturday" = this Saturday. */
const nextDay = name => { for (let i = 0; i < 7; i++) { const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + i); if (DAYS[d.getDay()] === name) return iso(d); } return T; };
const fromDate = () => F.day === 'today' ? T : F.day === 'tomorrow' ? TM : F.day === 'weekend' ? weekend()[0] : DAYS.includes(F.day) ? nextDay(F.day) : T;
const opts = (arr, cur, label) => `<option value="">${label}</option>` + arr.map(([v, t]) => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(t)}</option>`).join('');
const link = (k, v) => `${B}/whats-on/?${k}=${encodeURIComponent(v)}`;

function home() {
  const tod = EV.filter(e => e.dates.includes(T)).slice(0, 8);
  const reg = EV.filter(e => e.regular && e.band === 'Free').slice(0, 8);
  const cnt = a => EV.filter(e => e.area === a).length;
  app.innerHTML = `<div class="wrap"><section class="hero"><div><h1>Where are you taking your little local today?</h1><p>What’s on for children in Waltham Forest: stay and plays, classes and outings, by area, age and cost.</p>
  <div class="chips">${[['day','today','Today'],['day','tomorrow','Tomorrow'],['day','weekend','This weekend'],['band','Free','Free'],['band','Under £10','Under £10'],['io','Indoor','Indoors'],['io','Outdoor','Outdoors']].map(([k, v, t]) => `<a class="pill" href="${link(k, v)}">${t}</a>`).join('')}</div>
  <a class="btn" href="${B}/whats-on/">See everything →</a></div>
  <div class="collage" aria-hidden="true">${[32504627, 8432222, 7898481, 5094096].map(id => `<img src="${PX(id)}" alt="" loading="eager">`).join('')}</div></section>
  <section class="sec"><div class="sechead"><div><h2>On today</h2><p class="sub">${tod.length ? DAYS[now.getDay()] + ' ' + now.getDate() + ' ' + MON[now.getMonth()] : 'Nothing listed for today — try tomorrow.'}</p></div><a class="pill" href="${link('day', 'today')}">All of today</a></div><div class="grid">${tod.map(e => card(e)).join('')}</div></section>
  ${(window.GUIDES || []).length ? `<section class="sec"><div class="sechead"><div><h2>Guides</h2><p class="sub">Good places to start.</p></div><a class="pill" href="${B}/guides/">All guides</a></div><div class="ggrid">${window.GUIDES.map(x => `<a class="gcard" href="${B}/guides/${x.slug}/"><div class="gphoto" style="background-image:linear-gradient(180deg,rgba(0,0,0,0) 45%,rgba(0,0,0,.28)),url('${PX(x.photo)}')"></div><div class="body"><h3>${esc(x.title)}</h3></div></a>`).join('')}</div></section>` : ''}
  <section class="sec"><div class="sechead"><div><h2>Near you</h2><p class="sub">Pick your patch.</p></div></div><div class="areas">${Object.entries(AREAS).map(([a, n]) => `<a class="area" href="${link('area', a)}"><b>${a}</b><span>${n} · ${cnt(a)} activities</span></a>`).join('')}</div></section>
  <section class="sec"><div class="sechead"><div><h2>Free and regular</h2><p class="sub">Every week, no cost.</p></div><a class="pill" href="${link('band', 'Free')}">All free activities</a></div><div class="grid">${reg.map(e => card(e)).join('')}</div></section></div>`; }

function whatson() {
  const p = new URLSearchParams(location.search); for (const k of KEYS) F[k] = p.get(k) || '';
  if (p.get('costBand')) F.band = p.get('costBand');
  const types = [...new Set(EV.map(e => e.type))].sort();
  const sel = (k, arr, label) => `<label class="sel"><select data-f="${k}" aria-label="${label}" class="${F[k] ? 'on' : ''}">${opts(arr, F[k], label)}</select></label>`;
  app.innerHTML = `<div class="wrap"><section class="wo-head"><h1>What’s on near you?</h1><p>Kids events, baby classes, stay-and-play sessions and family activities across Waltham Forest — Walthamstow, Leyton, Leytonstone and Chingford.</p></section>
  <div class="filters"><input type="search" id="q" placeholder="Search activities" aria-label="Search activities" value="${esc(F.q)}">
  <input id="pc" placeholder="Postcode" aria-label="Your postcode, to sort by distance" value="${esc(F.pc)}" autocomplete="postal-code">
  <label class="sel" id="withinwrap" ${F.pc ? '' : 'hidden'}><select data-f="within" aria-label="Distance" class="${F.within ? 'on' : ''}">${opts([['1','Within 1 mile'],['2','Within 2 miles'],['3','Within 3 miles'],['5','Within 5 miles']], F.within, 'Any distance')}</select></label>
  ${sel('day', [['today','Today'],['tomorrow','Tomorrow'], ...[...Array(5)].map((_, i) => DAYS[(now.getDay() + i + 2) % 7]).map(d => [d, d + ' ' + pd(nextDay(d)).getDate() + ' ' + MON[pd(nextDay(d)).getMonth()]])], 'Day')}
  ${sel('tod', [['Morning','Morning'],['Afternoon','Afternoon'],['Evening','Evening']], 'Time of day')}
  ${sel('area', [...Object.keys(AREAS), 'Various'].map(a => [a, AREAS[a] ? a + ' ' + AREAS[a] : a]), 'Area')}
  ${sel('band', ['Free','Under £10','£10–£20','£20+'].map(b => [b, b]), 'Cost band')}
  ${sel('age', ['Under 1','1–3 years','3–5 years','5+ years'].map(b => [b, b]), 'Age range')}
  ${sel('type', types.map(t => [t, t]), 'Event type')}
  ${sel('io', [['Indoor','Indoors'],['Outdoor','Outdoors']], 'Indoor or outdoor')}
  ${sel('freq', [['regular','Regular'],['oneoff','One-off events']], 'Frequency')}</div>
  <div class="count" id="count" aria-live="polite"></div><div class="grid" id="list"></div><div class="more" id="more"></div></div>`;
  document.getElementById('q').addEventListener('input', ev => { F.q = ev.target.value; shown = 24; draw(); });
  const pc = document.getElementById('pc');
  const setPc = () => { F.pc = pc.value.trim().toUpperCase(); locate(); };
  pc.addEventListener('change', setPc); pc.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); setPc(); } });
  app.querySelectorAll('select[data-f]').forEach(s => s.addEventListener('change', () => { F[s.dataset.f] = s.value; s.classList.toggle('on', !!s.value); shown = 24; draw(); }));
  if (F.pc) locate(); else draw(); }
async function locate() {
  const pc = document.getElementById('pc'), ww = document.getElementById('withinwrap');
  if (!F.pc) { HOME = null; pc.classList.remove('on'); ww.hidden = true; F.within = ''; draw(); return; }
  try { const r = await fetch('https://api.postcodes.io/postcodes/' + encodeURIComponent(F.pc)); const j = await r.json();
    if (j.status !== 200) throw 0; HOME = [j.result.latitude, j.result.longitude]; pc.classList.add('on'); ww.hidden = false; }
  catch { HOME = null; pc.classList.remove('on'); ww.hidden = true; document.getElementById('count').textContent = 'We couldn’t find that postcode — check it and try again.'; return; }
  shown = 24; draw(); }
function draw() {
  const fd = fromDate();
  let res = EV.filter(match);
  res.sort(HOME ? (a, b) => (miles(a) ?? 99) - (miles(b) ?? 99) : (a, b) => (nextOn(a, fd) || '9').localeCompare(nextOn(b, fd) || '9') || isBall(a) - isBall(b) || (a.start || '99').localeCompare(b.start || '99'));
  const any = KEYS.some(k => F[k]);
  const q = new URLSearchParams(); for (const k of KEYS) if (F[k]) q.set(k, F[k]);
  history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : ''));
  document.getElementById('count').innerHTML = `<span>${res.length} ${res.length === 1 ? 'activity' : 'activities'}${HOME ? ', nearest first' : ''}</span>${any ? '<button class="linkbtn" id="clear">Clear filters</button>' : ''}`;
  document.getElementById('list').innerHTML = res.length ? res.slice(0, shown).map(e => card(e, fd)).join('') : '<div class="empty">Nothing matches those filters. Try a different day or area.</div>';
  document.getElementById('more').innerHTML = res.length > shown ? `<button class="btn" id="mb">Show more (${res.length - shown} left)</button>` : '';
  const mb = document.getElementById('mb'); if (mb) mb.onclick = () => { shown += 24; draw(); };
  const cl = document.getElementById('clear'); if (cl) cl.onclick = () => { for (const k of KEYS) F[k] = ''; HOME = null; shown = 24; history.replaceState(null, '', location.pathname); whatson(); }; }

/* Event and guide pages are built on the server; this just adds the photos (and date stamps) to their cards. */
function eventPage() {
  document.querySelectorAll('.art[data-id]').forEach(a => {
    const e = {id: a.dataset.id, type: a.dataset.type, name: a.dataset.name, ages: a.dataset.ages};
    a.style.backgroundImage = `linear-gradient(180deg,rgba(0,0,0,0) 55%,rgba(0,0,0,.18)),url('${photo(e)}')`;
    const d = a.dataset.date, rank = a.querySelector('.rank');
    a.insertAdjacentHTML('beforeend', artInner(e, d >= T ? d : '')); if (rank) a.prepend(rank); }); }

/* Guide pages: tapping a group card opens that group's sessions underneath it. Without JavaScript the panels just show. */
{ const panels = [...document.querySelectorAll('.kpanel')], btns = [...document.querySelectorAll('[data-open]')];
  const show = id => { panels.forEach(p => p.hidden = p.id !== id); btns.forEach(b => { const on = b.dataset.open === id; b.setAttribute('aria-expanded', on); b.classList.toggle('open', on); b.querySelector('.more-txt') && (b.querySelector('.more-txt').textContent = on ? 'Showing' : 'Show all'); });
    const p = id && document.getElementById(id); if (p) p.scrollIntoView({behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth', block: 'start'}); };
  if (panels.length) { panels.forEach(p => p.hidden = true);
    btns.forEach(b => b.addEventListener('click', () => show(b.getAttribute('aria-expanded') === 'true' ? '' : b.dataset.open)));
    document.querySelectorAll('[data-close]').forEach(b => b.addEventListener('click', () => { show(''); const g = document.querySelector(`[data-open="${b.dataset.close}"]`); g && g.focus(); })); } }

/* Clean up anything the old Softr site left behind in this browser. */
if ('serviceWorker' in navigator) navigator.serviceWorker.getRegistrations().then(rs => rs.forEach(r => r.unregister())).catch(() => {});
if (window.caches) caches.keys().then(ks => ks.forEach(k => caches.delete(k))).catch(() => {});

/* Navigation highlight */
const path = location.pathname.replace(B, '');
const cur = path.startsWith('/whats-on') || path.startsWith('/e/') ? 'whats-on' : path.startsWith('/about') ? 'about' : path.startsWith('/guides') ? 'guides' : 'home';
document.querySelector(`[data-nav="${cur}"]`)?.setAttribute('aria-current', 'page');

/* Cookie banner: Google Analytics only loads after "Accept". Plausible is cookie-free and always on. */
const consent = document.getElementById('consent');
const ga = () => { const s = document.createElement('script'); s.async = true; s.src = 'https://www.googletagmanager.com/gtag/js?id=G-4229043D7Z'; document.head.appendChild(s);
  window.dataLayer = window.dataLayer || []; window.gtag = function () { dataLayer.push(arguments); }; gtag('js', new Date()); gtag('config', 'G-4229043D7Z'); };
let choice = null; try { choice = localStorage.getItem('tll-consent'); } catch {}
if (choice === 'yes') ga(); else if (!choice && consent) consent.hidden = false;
const save = v => { try { localStorage.setItem('tll-consent', v); } catch {} consent.hidden = true; if (v === 'yes') ga(); };
document.getElementById('c-yes')?.addEventListener('click', () => save('yes'));
document.getElementById('c-no')?.addEventListener('click', () => save('no'));

const view = app?.dataset.view;
if (view) fetch(B + '/events.json', {cache: 'no-cache'}).then(r => r.json()).then(d => { EV = d; view === 'home' ? home() : whatson(); })
  .catch(() => { app.innerHTML = '<p class="wrap" style="padding:40px 0">Sorry — the activities couldn’t load. Please refresh the page.</p>'; });
else eventPage();
}
