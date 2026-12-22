import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { createStage, drawAnalemma, drawProfiles, drawSunPath, sunriseMinutes, sunENU, zoneUnix, zoneNow, wallClock, nextLightMoment, autoHours, renderPartStill, createPartStage } from './viewer-core.js';
import { t, lang, pickLanguage, setLanguage, languageSelector } from './i18n.js';

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const STATIC = document.documentElement.classList.contains('static');   // hosted preview: no server
const stage = createStage($('c'));
window.__sundialStage = stage;   // scripted camera for the visual audit
const DEFAULTS = { lat: 48.7758, lon: 9.1829, name: 'Stuttgart, Germany', dia: 150, year: new Date().getFullYear(), minr: 4 };
const state = { hero: null, heroLoop: null, info: null, own: null, design: null, tz: null, locating: null, place: null, geoms: null, sweep: null, job: null, gen: 0, when: 'now', moment: null, whyTimer: null, partStage: null, partsDrawn: false, partsInfo: null, thanked: null, regen: false, placing: null };
const STAGE_KEYS = { queued: 'stQueued', design: 'stDesign', dial: 'stDial', roller_1: 'stR1', roller_2: 'stR2', stand: 'stStand', export: 'stExport' };

// the page text is normally filled by the small module in <head> before three.js has loaded; the hosted preview inlines everything and fills it here
if (!$('langBox').firstChild) { setLanguage(pickLanguage(), false); languageSelector($('langBox')); }
const fmtDeg = (v, pos, neg) => `\u2066${Math.abs(v).toFixed(2)}° ${v >= 0 ? pos : neg}\u2069`;   // isolated LTR run: keeps '48.78° N' in order inside Arabic text
const smooth = () => (window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');   // scrollIntoView ignores the stylesheet's scroll-behavior
const fmtMins = (m) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
const fmtHM = (h) => fmtMins(((Math.round(h * 60) % 1440) + 1440) % 1440);   // hours of the day, wrapped: a midnight-sun sunrise of -0.3 h is 23:41, not "-1:-19"
const coordsText = (p) => `${fmtDeg(p.lat, 'N', 'S')}, ${fmtDeg(p.lon, 'E', 'W')}`;
// what to call the chosen place: its name, else 'Your location' after geolocation, else the coordinates (never frozen into data, so a language change re-renders it)
const placeLabel = (p = state.place) => (p ? p.name || (p.geo ? t('placeGeo') : coordsText(p)) : '');
const paramsLabel = (p) => p.place_name || (state.place && Math.abs(state.place.lat - p.lat) < 1e-3 && Math.abs(state.place.lon - p.lon) < 1e-3 ? placeLabel() : coordsText(p));
const fmtDate = (y, mo, d, opts = { day: 'numeric', month: 'long' }) => new Date(Date.UTC(y, mo - 1, d)).toLocaleDateString(lang(), { ...opts, timeZone: 'UTC' });
const rollerLabels = () => { const f = (m, d) => new Date(Date.UTC(2026, m, d)).toLocaleDateString(lang(), { day: 'numeric', month: 'short', timeZone: 'UTC' }); return { roller_1: { name: 'I', top: f(5, 21), bottom: f(11, 21) }, roller_2: { name: 'II', top: f(5, 21), bottom: f(11, 21) } }; };
const store = { get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* blocked */ } } };
const SESSION_ID = (() => { let id = store.get('sundial-session'); if (!id) { id = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, '0')).join(''); store.set('sundial-session', id); } return id; })();
const session = { get(k) { try { return JSON.parse(sessionStorage.getItem(k)); } catch (e) { return null; } }, set(k, v) { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* blocked */ } } };

// Leaflet only when a map is opened
let leafletReady = null;
function ensureLeaflet() {
  if (window.L) return Promise.resolve();
  if (!leafletReady) leafletReady = new Promise((res, rej) => {
    // pinned with subresource integrity: a changed CDN file is refused, not run
    const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'; css.integrity = 'sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY='; css.crossOrigin = 'anonymous'; document.head.appendChild(css);
    const js = document.createElement('script'); js.src = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'; js.integrity = 'sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo='; js.crossOrigin = 'anonymous'; js.onload = res; js.onerror = rej; document.head.appendChild(js);
  });
  return leafletReady;
}
// the four part geometries: one small GLB when the server made one, else the STLs
async function loadGeometries(info) {
  if (info.files.glb) {
    const gltf = await new Promise((res, rej) => new GLTFLoader().load(info.files.glb, res, undefined, rej));
    const out = {};
    gltf.scene.traverse((o) => { if (o.isMesh) { const n = (o.name || o.parent?.name || '').replace(/\.\d+$/, ''); for (const k of ['dial', 'roller_1', 'roller_2', 'stand']) if (n === k || n.startsWith(k)) out[k] = o.geometry; } });
    if (['dial', 'roller_1', 'roller_2', 'stand'].every((k) => out[k])) return out;
  }
  const loader = new STLLoader();
  const load = (url) => new Promise((res, rej) => loader.load(url, res, undefined, rej));
  const [dial, roller_1, roller_2, stand] = await Promise.all([load(info.files.dial), load(info.files.roller_1), load(info.files.roller_2), load(info.files.stand)]);
  return { dial, roller_1, roller_2, stand };
}
// the parts go on the stage one per task, so the page keeps breathing while each one's creased normals are computed;
// resolves false when a newer dial took the stage over in between
async function placeParts(info, g) {
  state.placing = info;
  const order = [['dial', g.dial, info.assembly.dial_to_world], ['roller_1', g.roller_1, info.assembly.rollers_to_world.roller_1], ['roller_2', g.roller_2, info.assembly.rollers_to_world.roller_2], ['stand', g.stand, info.assembly.stand_to_world]];
  for (const [name, geom, rows] of order) {
    if (state.placing !== info) return false;
    stage.addPart(name, geom, rows);
    await new Promise((res) => setTimeout(res, 16));
  }
  if (state.placing !== info) return false;
  $('stage').classList.remove('loading');
  return true;
}
function currentParams() {
  if (STATIC && state.info) return state.info.params;
  return { lat: +$('lat').value, lon: +$('lon').value, utc_offset_h: +$('utc').value, year: +$('year').value };
}
function showBeat(id, on) { $(id).hidden = !on; }

// ============================================================ 1 · where
let map, marker;
async function initMap() {
  if (map || STATIC) return;
  await ensureLeaflet();
  if (map) return;
  const p = currentParams();
  map = L.map('map', { zoomControl: false }).setView([p.lat, p.lon], 6);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: OSM_ATTRIBUTION }).addTo(map);
  marker = L.marker([p.lat, p.lon], { draggable: true }).addTo(map);
  marker.on('dragend', () => setLocation(marker.getLatLng().lat, marker.getLatLng().lng));
  map.on('click', (e) => setLocation(e.latlng.lat, e.latlng.lng));
}
function parseCoords(q) {
  const m = q.match(/^\s*(-?\d+(?:[.,]\d+)?)\s*°?\s*([NS])?\s*[,;\s]\s*(-?\d+(?:[.,]\d+)?)\s*°?\s*([EW])?\s*$/i);
  if (!m) return null;
  let lat = parseFloat(m[1].replace(',', '.')), lon = parseFloat(m[3].replace(',', '.'));
  if (m[2] && m[2].toUpperCase() === 'S') lat = -Math.abs(lat);
  if (m[4] && m[4].toUpperCase() === 'W') lon = -Math.abs(lon);
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? { lat, lon } : null;
}
const OSM_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
// Nominatim allows one request a second: a burst of map clicks sends only the last one
let reverseSeq = 0, reverseLast = 0;
async function reverseName(lat, lon) {
  const mine = ++reverseSeq;
  const wait = reverseLast + 1100 - Date.now();
  if (wait > 0) await new Promise((res) => setTimeout(res, wait));
  if (mine !== reverseSeq) return '';   // superseded by a newer click
  reverseLast = Date.now();
  try {
    const r = await (await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&zoom=10&lat=${lat}&lon=${lon}`, { headers: { 'Accept-Language': lang() } })).json();
    const a = r.address || {};
    const town = a.city || a.town || a.village || a.municipality || a.county || a.state || '';
    return [town, a.country].filter(Boolean).join(', ') || r.display_name || '';
  } catch (e) { return ''; }
}
async function setLocation(lat, lon, { name = '', pan = false, lookupName = true, geo = false } = {}) {
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
  lat = Math.max(-89.9, Math.min(89.9, lat)); lon = ((lon + 540) % 360) - 180;
  $('lat').value = lat.toFixed(4); $('lon').value = lon.toFixed(4);
  const place = { lat, lon, name, geo };
  state.place = place;
  if (marker) { marker.setLatLng([lat, lon]); if (pan) map.setView([lat, lon], Math.max(map.getZoom(), 7)); }
  $('placeCoords').textContent = `${fmtDeg(lat, 'N', 'S')} · ${fmtDeg(lon, 'E', 'W')}`;   // each half is its own isolated LTR run
  $('placeName').textContent = name || t('placeLooking');
  hints();
  // the zone is applied the moment it arrives (the name lookup can take seconds), and generate() waits for it
  const tzReq = fetchZone(lat, lon).then((tz) => { if (tz && state.place === place) { applyZone(tz); hints(); } return tz; });
  state.locating = tzReq;
  const nameReq = !name && lookupName ? reverseName(lat, lon) : Promise.resolve(name);
  const [, found] = await Promise.all([tzReq, nameReq]);
  if (state.place !== place) return;   // superseded
  // stays empty when no name could be found: shown as coordinates, sent as '' so the server names the files itself;
  // the one exception is the opening place, which must never greet a visitor with bare numbers
  place.name = found || name || (Math.abs(lat - DEFAULTS.lat) < 1e-6 && Math.abs(lon - DEFAULTS.lon) < 1e-6 ? DEFAULTS.name : '');
  $('placeName').textContent = placeLabel();
  store.set('sundial-place', place);
  hints(); redrawFigures();
}
// the zone rules of the dial's year (zones do change: a dial engraved for next year must follow next year's rules)
function fetchZone(lat, lon) {
  const year = +$('year').value;
  return fetch(`/api/timezone?lat=${lat}&lon=${lon}${year >= 1900 && year <= 2200 ? `&year=${year}` : ''}`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
}
function applyZone(tz) { $('utc').value = tz.utc_offset_h; $('label').value = tz.label; $('summer').value = tz.summer_label || ''; state.tz = tz; }
async function refreshZone() {
  const p = state.place; if (!p) return;
  const tz = await fetchZone(p.lat, p.lon);
  if (tz && state.place === p) { applyZone(tz); hints(); redrawFigures(); }
}
function zoneWords() {
  const tz = state.tz; if (!tz) return '';
  const abbr = tz.abbr || tz.label || `UTC${tz.utc_offset_h >= 0 ? '+' : ''}${tz.utc_offset_h}`;
  return tz.dst ? t('zoneWords', { abbr, summer: tz.summer_label || '' }) : t('zoneWordsNo', { abbr });
}
function hints() {
  if (STATIC) return;
  const p = currentParams();
  $('placeZone').textContent = zoneWords();
  $('hintTilt').textContent = `${Math.abs(p.lat).toFixed(1)}°`;
  const ah = $('autoHours').checked ? autoHours(p) : { first: +$('hFirst').value, last: +$('hLast').value };
  $('hintHours').textContent = t('hHoursV', { a: ah.first, b: ah.last });
  $('hintSummer').textContent = state.tz ? (state.tz.dst ? t('summerYes', { s: state.tz.summer_label || '' }) : t('summerNo')) : '–';
  const a = Math.abs(p.lat);
  // the hour range is clamped to 3..21 wherever the summer day is longer than that, polar circle or not
  const clamped = $('autoHours').checked && (ah.earliest < 3 || ah.latest > 21);
  const w = a < 27 ? t('warnLow') : a < 35 ? t('warnLowish') : clamped ? (ah.midnightSun ? t('warnMidnight') : t('warnClamp', { a: fmtHM(ah.earliest), b: fmtHM(ah.latest) })) : '';
  $('placeWarn').textContent = w; $('placeWarn').hidden = !w;
  $('sizeLine').textContent = t('sizeLine', { mm: $('dia').value, y: $('year').value });
  $('diaLabel').textContent = t('dia', { mm: $('dia').value });
  $('diaNote').textContent = t('diaNote', { mm: $('dia').value, bed: bedFor(+$('dia').value) });
}
const BEDS = [180, 220, 250, 300, 350, 400];
// the bed a dial needs: the server's own figure for the dial that exists, else an estimate from the widest part,
// the stand's analemma plate (about 154 mm at Ø 120, 170 mm at Ø 150), plus 10 mm, like the server does
function bedFor(dia) {
  if (state.info && Math.round(state.info.params.scale_radius * 2) === dia && state.info.bed_mm) return state.info.bed_mm;
  const footprint = Math.max(dia, 90 + 0.53 * dia);
  return BEDS.find((b) => b >= footprint + 10) || BEDS[BEDS.length - 1];
}
async function search() {
  const q = $('search').value.trim(); if (!q) return;
  const c = parseCoords(q);
  if (c) { closeResults(); await setLocation(c.lat, c.lon, { pan: true }); return; }
  $('status').textContent = t('stSearching');
  try {
    const res = await (await fetch(`https://nominatim.openstreetmap.org/search?format=json&limit=5&q=${encodeURIComponent(q)}`, { headers: { 'Accept-Language': lang() } })).json();
    $('status').textContent = '';
    if (!res.length) { $('status').textContent = t('stNothing'); return; }
    const ul = $('searchResults'); ul.innerHTML = '';
    const seen = new Set();
    for (const r of res) {
      if (seen.has(r.display_name)) continue; seen.add(r.display_name);
      const li = document.createElement('li'); li.tabIndex = 0;
      const parts = r.display_name.split(', ');
      li.innerHTML = `${esc(parts[0])}<small>${esc(parts.slice(1).join(', '))}</small>`;
      const pick = () => { closeResults(); $('search').value = parts[0]; setLocation(+r.lat, +r.lon, { name: `${parts[0]}, ${parts[parts.length - 1]}`, pan: true }); };
      li.addEventListener('click', pick); li.addEventListener('keydown', (e) => { if (e.key === 'Enter') pick(); });
      ul.appendChild(li);
    }
    ul.hidden = false;
  } catch (e) { $('status').textContent = t('stSearchFail'); }
}
function closeResults() { $('searchResults').hidden = true; }
function compactWhere(on) {
  $('where').hidden = on && !STATIC;
  $('againWrap').hidden = !on;
  $('againBtn').textContent = t('anotherPlace');
}

// the page's own shadows follow the sun of the moment shown in the viewer
let shadowKey = '';
function sunShadow(r) {
  let v;
  if (!r || !r.up) v = ['0px', '8px', '30px', '0.10'];
  else {
    const elev = Math.max(3, r.elev) * Math.PI / 180, az = r.az * Math.PI / 180;
    const len = Math.min(34, 5 / Math.tan(elev));                      // long shadows at low sun
    const sx = -Math.sin(az) * len, sy = Math.cos(az) * len;           // north is up on the page; the shadow falls away from the sun
    v = [`${sx.toFixed(1)}px`, `${sy.toFixed(1)}px`, `${(18 + len * 1.2).toFixed(0)}px`, (0.14 + 0.16 * Math.min(1, r.elev / 45)).toFixed(2)];
  }
  const key = v.join(' ');
  if (key === shadowKey) return;   // unchanged: no document-wide style recalc
  shadowKey = key;
  const root = document.documentElement.style;
  root.setProperty('--sx', v[0]); root.setProperty('--sy', v[1]); root.setProperty('--sblur', v[2]); root.setProperty('--salpha', v[3]);
}

// the last dial anyone made, as the opening picture; the sun loops through its day
let heroOnScreen = true;   // the day loop pauses while the hero is scrolled away
if ('IntersectionObserver' in window) new IntersectionObserver((es) => { heroOnScreen = es[0].isIntersecting; }).observe($('heroSlot'));
async function loadHero(attempt = 0) {
  if (state.info || state.own) return;   // the visitor's own dial is on its way or already here
  try {
    const r = await fetch('/api/latest');
    if (r.status === 404 && attempt < 15) { setTimeout(() => loadHero(attempt + 1), 20000); return; }   // a fresh server is still making its first dial (up to five minutes on a slow host)
    if (!r.ok) return;
    const { age_s, info } = await r.json();
    if (state.info || state.own) return;
    state.hero = { info, age_s, at: performance.now(), pending: true };
    $('heroSlot').prepend($('stage')); $('heroSlot').hidden = false;
    const g = await loadGeometries(info);
    if (state.hero?.info !== info || state.own) return;
    if (!(await placeParts(info, g))) return;
    stage.setInfo(info); state.hero.pending = false;
    heroCaption(); heroLoop(); redrawFigures();
  } catch (e) {
    // no hero after all: give the stage back to the today beat so the visitor's own dial has somewhere to appear
    if (state.hero && state.hero.pending && !state.own) endHero();
  }
}
function heroCaption() {
  const h = state.hero; if (!h) return;
  const age = h.age_s + (performance.now() - h.at) / 1000;
  const ago = age < 90 ? t('agoNow') : age < 3600 ? t('agoMin', { n: Math.round(age / 60) }) : age < 86400 ? t('agoH', { n: Math.round(age / 3600) }) : t('agoD', { n: Math.round(age / 86400) });
  const p = h.info.params, now = zoneNow(p);
  $('heroText').textContent = t('heroText', { place: p.place_name || `${fmtDeg(p.lat, 'N', 'S')}, ${fmtDeg(p.lon, 'E', 'W')}`, ago, t: wallClock(p.tz_name) || fmtMins(now.mins) });
}
function heroLoop() {
  cancelAnimationFrame(state.heroLoop);
  const p = state.hero.info.params, now = inDesignYear(zoneNow(p), p.year);
  const y = now.y, mo = now.mo, d = now.d;
  const start = sunriseMinutes(y, mo, d, p);
  let end = start; for (let m = 1439; m > start; m -= 2) { if (sunENU(zoneUnix(y, mo, d, m / 60, p.utc_offset_h), p.lat, p.lon)[2] > 0) { end = m; break; } }
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce) { sunShadow(stage.setTime(y, mo, d, Math.round((start + end) / 2), 'auto', false)); return; }   // one still frame, mid-day
  const dur = 24000, t0 = performance.now();
  const tick = (ts) => {
    if (!state.hero) return;
    if (heroOnScreen) {
      const k = ((ts - t0) % dur) / dur;
      sunShadow(stage.setTime(y, mo, d, Math.round(start + (end - start) * k), 'auto', false));
    }
    state.heroLoop = requestAnimationFrame(tick);
  };
  state.heroLoop = requestAnimationFrame(tick);
}
function endHero() {
  cancelAnimationFrame(state.heroLoop); state.hero = null;
  if ($('stage').parentElement !== $('today')) $('today').insertBefore($('stage'), $('readout'));
  $('heroSlot').hidden = true;
}

// ============================================================ 2 · making
const clamp = (v, lo, hi, dflt) => (Number.isFinite(v) ? Math.max(lo, Math.min(hi, v)) : dflt);
function requestBody() {
  // the same limits as the inputs and the API, so a typed 1800 or 12 never comes back as a 422
  return {
    lat: clamp(+$('lat').value, -89.9, 89.9, DEFAULTS.lat), lon: clamp(+$('lon').value, -180, 180, DEFAULTS.lon), utc_offset_h: clamp(+$('utc').value, -14, 14, 0), zone_label: $('label').value, summer_label: $('summer').value,
    year: clamp(Math.round(+$('year').value), 1900, 2200, DEFAULTS.year), scale_radius: clamp(+$('dia').value, 80, 300, DEFAULTS.dia) / 2, min_roller_radius: clamp(+$('minr').value, 2, 15, DEFAULTS.minr),
    hour_first: $('autoHours').checked ? null : clamp(Math.round(+$('hFirst').value), 1, 11, 5), hour_last: $('autoHours').checked ? null : clamp(Math.round(+$('hLast').value), 13, 23, 20),
    place_name: state.place?.name || '', tz_name: state.tz?.tz || '',
  };
}
function stageList(stages, done, current, ahead) {
  const ol = $('stages'); ol.innerHTML = '';
  const items = ahead > 0 ? ['queued', ...stages] : stages;
  for (const st of items) {
    const li = document.createElement('li');
    li.className = done.includes(st) ? 'done' : st === current ? 'doing' : '';
    li.innerHTML = `<span class="mark"></span><span>${st === 'queued' ? (ahead === 1 ? t('stQueued1') : t('stQueued', { n: ahead })) : t(STAGE_KEYS[st])}</span>`;
    ol.appendChild(li);
  }
}
function startMaking(body) {
  state.makingBody = body;
  $('makingPlace').textContent = placeLabel() || coordsText(body);
  showBeat('making', true); showBeat('today', false); showBeat('home', false);
  $('failBox').hidden = true; $('barFill').style.width = '0%'; $('stageNote').textContent = '';
  $('stages').innerHTML = ''; $('stages').hidden = false; document.querySelector('#making .bar').hidden = false;   // the previous dial's ticks must not stand beside an empty bar
  $('makingFacts').innerHTML = '';
  state.design = null;   // the roller figure waits for this dial's own profiles
  $('profileCap').textContent = t('ch2capDrawing');
  if ($('profileFig').clientWidth) drawProfiles($('profileFig'), null, rollerLabels(), { empty: t('ch2capDrawing'), scalePlane: t('scalePlane') });
  $('making').scrollIntoView({ behavior: smooth(), block: 'start' });
  // facts and figures come from the fast design call while the meshes build
  const q = new URLSearchParams({ lat: body.lat, lon: body.lon, utc_offset_h: body.utc_offset_h, year: body.year, scale_radius: body.scale_radius, min_roller_radius: body.min_roller_radius });
  if (body.hour_first != null) { q.set('hour_first', body.hour_first); q.set('hour_last', body.hour_last); }
  const ah = autoHours(body);
  makingFacts({ sunrise_earliest: ah.earliest, sunset_latest: ah.latest, hour_first: body.hour_first ?? ah.first, hour_last: body.hour_last ?? ah.last,
    minute_ticks: body.scale_radius * Math.PI / 720 >= 0.7, tilt_deg: Math.abs(body.lat) }, body);
  fetch(`/api/design?${q}`).then((r) => r.json()).then((d) => { state.design = d; makingFacts(d, body, true); redrawFigures(); animateProfiles(); }).catch(() => {});
  animateAnalemma();
  const now = zoneNow(body);
  drawSunPath($('sunPath'), body, now.y, now.mo, now.d, now.mins, { hours: (h) => fmtMins(h * 60) });
  $('sunPathCap').textContent = t('sunPathCap', { place: placeLabel() });
  rotateWhy();
}
// the longest day in standard time (clocks show an hour more where there is summer time); north of the polar circle the sun does not set at all
function longestDay(d, summerLabel) {
  if (d.sunrise_earliest < 0 || d.sunset_latest >= 24) return t('midnightSun');
  return t(summerLabel ? 'fDayVStd' : 'fDayV', { a: fmtHM(d.sunrise_earliest), b: fmtHM(d.sunset_latest) });
}
function makingFacts(d, body, full = false) {
  const rows = [
    [t('fDay'), longestDay(d, body.summer_label)],
    [t('fHours'), t('fHoursV', { a: d.hour_first, b: d.hour_last, t: d.minute_ticks ? t('tick1') : t('tick5') })],
    [t('fTilt'), `${d.tilt_deg.toFixed(1)}°`],
    [t('fSummerRow'), body.summer_label ? t('yesLabel', { s: body.summer_label }) : t('noSummerRow')],
    [t('fRoller'), full ? t('fRollerV', { a: d.roller_r_min.toFixed(1), b: d.roller_r_max.toFixed(1) }) : '…'],
  ];
  const dl = $('makingFacts');
  if (full && dl.children.length === 10) { dl.lastElementChild.textContent = rows[4][1]; dl.lastElementChild.classList.add('in'); return; }
  dl.innerHTML = '';
  rows.forEach(([k, v], i) => {
    const dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = k; dd.textContent = v; dt.className = dd.className = 'in'; dt.style.animationDelay = dd.style.animationDelay = `${i * 0.35}s`;
    dl.append(dt, dd);
  });
}
function animateAnalemma() {
  const p = currentParams();
  const labels = { axisEot: t('axisEot'), axisDecl: t('axisDecl'), locale: lang() };
  $('analemmaCap').textContent = t('ch1cap', { lat: fmtDeg(p.lat, 'N', 'S'), lon: fmtDeg(p.lon, 'E', 'W') });
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce) { drawAnalemma($('analemma'), p, labels, 1); return; }
  const t0 = performance.now(), dur = 2500;
  const tick = (now) => { const k = Math.min(1, (now - t0) / dur); drawAnalemma($('analemma'), p, labels, k); if (k < 1) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
}
function animateProfiles() {
  const src = state.design; if (!src) return;
  const words = { empty: t('ch2capEmpty'), scalePlane: t('scalePlane') };
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce || !$('profileFig').clientWidth) return;
  const t0 = performance.now(), dur = 1800;
  const tick = (now) => { const k = Math.min(1, (now - t0) / dur); drawProfiles($('profileFig'), src.profiles, rollerLabels(), words, 1 - Math.pow(1 - k, 2)); if (k < 1) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
}
function rotateWhy() {
  clearInterval(state.whyTimer);
  let i = 0;
  const show = () => { $('whyCardH').textContent = t(`wc${i + 1}h`); $('whyCardP').textContent = t(`wc${i + 1}p`); i = (i + 1) % 3; };
  show(); state.whyTimer = setInterval(show, 8000);
}
// the server's refusal, read defensively: a proxy error page is not JSON, a 422 detail is a list of field errors
async function errorDetail(r) {
  const txt = await r.text();
  try {
    const d = JSON.parse(txt).detail;
    if (Array.isArray(d)) return d.map((x) => `${x.loc && x.loc.length ? x.loc[x.loc.length - 1] + ': ' : ''}${x.msg || ''}`).join('; ');
    return d ? String(d) : '';
  } catch (e) { return ''; }
}
function busyText(detail) {
  if (/full right now/i.test(detail)) return t('busyFull');
  if (/from your connection/i.test(detail)) return t('busyAddr');   // a shared address (office, household) has dials queued, not this visitor
  if (/already (have )?dials in the queue/i.test(detail)) return t('busyMine');
  if (/slow down/i.test(detail)) return t('busySlow');
  return detail ? t('stBusy', { e: detail }) : t('busyFull');
}
const busyButtons = (on) => { $('generate').disabled = on; $('regenBtn').disabled = on; };
// one generation at a time: a newer call (Regenerate, retry, a share link) supersedes the older one, whose job follower and result then go quiet
async function generate(bodyOverride) {
  if (STATIC) return;   // the hosted preview has no server
  const gen = ++state.gen;
  busyButtons(true); $('status').textContent = '';
  if (state.locating) { try { await state.locating; } catch (e) { /* zone lookup failed: the inputs keep what they have */ } }   // the zone of a just-chosen place must be in first
  if (gen !== state.gen) return;
  const body = bodyOverride || requestBody();
  startMaking(body);
  try {
    const r = await fetch('/api/generate', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Sundial-Session': SESSION_ID }, body: JSON.stringify(body) });
    if (!r.ok) {
      const detail = await errorDetail(r);
      if (r.status === 429) { const e = new Error(busyText(detail)); e.plain = true; throw e; }
      throw new Error(detail || `${r.status} ${r.statusText}`);
    }
    const start = await r.json();
    if (gen !== state.gen) return;
    if (start.cached) {
      stageList(['design', 'dial', 'roller_1', 'roller_2', 'stand', 'export'], ['design', 'dial', 'roller_1', 'roller_2', 'stand', 'export'], null, 0);
      $('barFill').style.width = '100%'; $('stageNote').textContent = t('stCached');
      await new Promise((res) => setTimeout(res, 1000));
      if (gen !== state.gen) return;
      await onResult(start.info, gen);
    } else {
      session.set('sundial-job', { id: start.job, body });
      await followJob(start.job, start.estimates, start.stages, body, gen);
    }
  } catch (e) { if (gen === state.gen) fail(e.message, body, e.plain); }
  finally { if (gen === state.gen) busyButtons(false); }
}
function followJob(jid, estimates, stages, body, gen = state.gen) {
  return new Promise((resolve) => {
    let view = null, timer = null, es = null, finished = false;
    const stale = () => gen !== state.gen;
    const stop = () => { if (finished) return; finished = true; clearInterval(timer); if (es) es.close(); resolve(); };
    const total = stages.reduce((s, st) => s + (estimates[st] || 5), 0);
    const paint = () => {
      if (stale()) return stop();
      if (!view) return;
      const done = view.done_stages || [];
      stageList(stages, done, view.status === 'queued' ? 'queued' : view.stage, view.ahead);
      let secs = done.reduce((s, st) => s + (estimates[st] || 5), 0);
      const cur = view.stage, est = estimates[cur] || 5;
      const elapsed = view.stage_elapsed + (performance.now() - view.at) / 1000;
      let over = false;
      if (cur) {
        // past its estimate the bar keeps creeping, slowly, into the next stage's share instead of standing still
        const cap = est * 0.95, i = stages.indexOf(cur), nextEst = i >= 0 && i + 1 < stages.length ? (estimates[stages[i + 1]] || 5) : 5;
        secs += elapsed <= cap ? elapsed : Math.min(cap + nextEst * 0.6, cap + (elapsed - cap) * 0.3);
        over = elapsed > est * 1.15;
      }
      const frac = view.status === 'done' ? 1 : Math.min(0.97, secs / total);
      $('barFill').style.width = `${(frac * 100).toFixed(1)}%`;
      const left = Math.max(5, Math.round((total - secs) / 5) * 5);   // coarse on purpose: the note is a live region, read aloud on every change
      const spent = done.reduce((s, st) => s + (estimates[st] || 5), 0) + (cur ? elapsed : 0);   // uncapped: the real time so far
      const note = view.status === 'queued' ? t('stQueuedNote') : view.status === 'done' ? t('stLoading') : (over || spent > total * 1.15) ? t('toGoLonger') : t('toGo', { s: left });
      if ($('stageNote').textContent !== note) $('stageNote').textContent = note;
    };
    const finish = async (v) => {
      if (finished) return; finished = true;
      clearInterval(timer); if (es) es.close();
      session.set('sundial-job', null);
      if (stale()) return resolve();
      if (v.status === 'done') {
        view = v; view.at = performance.now(); paint();
        try { await onResult(v.info, gen); }
        catch (e) { if (!stale()) fail(e.message, body); }   // the parts did not download: say so instead of hanging on 'Loading the parts…'
      } else fail(v.error || 'failed', body);
      resolve();
    };
    const take = (v) => { if (stale()) return stop(); view = v; view.at = performance.now(); paint(); if (v.status === 'done' || v.status === 'failed') finish(v); };
    // the server forgot the job (it restarted): asking again is cheap and either
    // finds the dial in the cache or starts it over, so do that once before giving up
    let recovered = false;
    async function gone() {
      if (finished) return;
      if (recovered || !body) return finish({ status: 'failed', error: t('stGone') });
      recovered = true;
      try {
        const r = await fetch('/api/generate', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Sundial-Session': SESSION_ID }, body: JSON.stringify(body) });
        if (!r.ok) throw new Error(r.statusText);
        const start = await r.json();
        if (start.cached) return finish({ status: 'done', info: start.info });
        jid = start.job; session.set('sundial-job', { id: jid, body });
        listen();
      } catch (e) { finish({ status: 'failed', error: t('stGone') }); }
    }
    timer = setInterval(paint, 250);
    function listen() {
      if ('EventSource' in window) {
        es = new EventSource(`/api/jobs/${jid}/events`);
        es.onmessage = (ev) => take(JSON.parse(ev.data));
        es.addEventListener('gone', () => { es.close(); es = null; gone(); });
        es.onerror = () => { es.close(); es = null; poll(); };
      } else poll();
    }
    async function poll() {
      while (!finished) {
        try { const r = await fetch(`/api/jobs/${jid}`); if (r.status === 404) return gone(); take(await r.json()); }
        catch (e) { /* network blip: keep polling */ }
        await new Promise((res) => setTimeout(res, 1500));
      }
    }
    listen();
  });
}
function fail(msg, body, plain = false) {
  $('failText').textContent = plain ? msg : t('stError', { e: msg.replace(/^generation failed:\s*/i, '') });
  const started = $('stages').children.length > 0;
  $('stages').hidden = !started; document.querySelector('#making .bar').hidden = !started;
  $('failBox').hidden = false; $('stageNote').textContent = '';
  $('retryBtn').onclick = () => generate(body);
  // a smaller dial only helps when the build itself failed, not a full queue, a lost job or a lost connection
  $('smallerBtn').hidden = plain || msg === t('stGone') || /failed to fetch|networkerror|load failed/i.test(msg);
  $('smallerBtn').onclick = () => { $('dia').value = Math.max(80, Math.round(body.scale_radius * 2 * 0.8 / 5) * 5); hints(); generate(); };
}

// ============================================================ 3 · today
async function onResult(info, gen = state.gen) {
  state.own = info;   // from here on the hero stays out of the way
  const g = await loadGeometries(info);
  if (gen !== state.gen) return;
  state.geoms = g;
  // the stage comes back from the hero slot whatever state the hero is in (still loading, failed, or shown)
  if (state.hero || $('stage').parentElement !== $('today')) endHero();
  if (!(await placeParts(info, g)) || gen !== state.gen) return;
  clearInterval(state.whyTimer);
  afterLoad(info);
  showBeat('making', false); showBeat('today', true); showBeat('home', true);
  compactWhere(true);
  downloads(info);
  $('today').scrollIntoView({ behavior: smooth(), block: 'start' });
}
function afterLoad(info) {
  stage.setInfo(info); state.info = info;
  const y = info.params.year;
  $('simDate').min = `${y}-01-01`; $('simDate').max = `${y}-12-31`;
  $('todayPlace').textContent = paramsLabel(info.params);
  fillInfo(); accuracyLine(); redrawFigures();
  goTo('now'); sweepIn();
}
// choose the moment the viewer shows: now, or the next first light
function goTo(when) {
  const info = state.info; if (!info) return;
  state.when = when;
  const p = info.params, y = p.year;
  let m;
  if (when === 'now' || when === 'tomorrow') {
    const nowInYear = inDesignYear(zoneNow(p), y);        // the dial is engraved for one year: show that year's date
    m = when === 'now' ? { ...nowInYear, today: true } : nextLightMoment(p, info.design, { ...nowInYear, mins: 1440 });
    if (when === 'now') {
      // sun down or outside the engraved hours (also before first light in the morning): show the next lit moment instead of a dark dial
      const nl = nextLightMoment(p, info.design, nowInYear);
      if (nl.mins !== nowInYear.mins || nl.d !== nowInYear.d || nl.mo !== nowInYear.mo) { m = nl; state.when = 'tomorrow'; }
    }
  } else if (when === 'noon') { const now = inDesignYear(zoneNow(p), y); m = { ...now, mins: 720, today: true }; }
  if (m.y !== y) m = { ...m, y };   // polar night: the sun may return only next calendar year, but the dial is engraved for this one
  state.moment = m;
  $('simDate').value = `${m.y}-${String(m.mo).padStart(2, '0')}-${String(m.d).padStart(2, '0')}`;
  $('simTime').value = m.mins;
  $('todayEyebrow').textContent = t(eyebrowKey());
  update();
}
// today's date moved into the design year; 29 February becomes 28 February when that year has none
function inDesignYear(now, y) {
  const dim = new Date(Date.UTC(y, now.mo, 0)).getUTCDate();
  return { ...now, y, d: Math.min(now.d, dim) };
}
// the heading over the viewer follows the moment shown: now, noon today, the next first light, or neutral once the visitor scrubs away
function eyebrowKey() {
  if (!state.moment) return 'dialEyebrow';
  if (state.when === 'now') return 'todayEyebrow';
  if (state.when === 'noon') return 'noonEyebrow';
  const k = state.moment.daysAhead;
  return k === 0 ? 'laterTodayEyebrow' : k > 1 ? 'laterEyebrow' : 'tomorrowEyebrow';
}
function leaveMoment() { state.moment = null; $('todayEyebrow').textContent = t(eyebrowKey()); }
function dateParts() { return $('simDate').value.split('-').map(Number); }
function update() {
  const mins = +$('simTime').value;
  const tt = fmtMins(mins);
  $('simTimeVal').textContent = tt; $('simTime').setAttribute('aria-valuetext', tt);
  if (!state.info) return;
  const [y, mo, d] = dateParts();
  if (!(y > 0 && mo > 0 && d > 0)) return;   // the date input is empty or rejected its value
  const r = stage.setTime(y, mo, d, mins, $('rollerSel').value, $('explode').checked);
  sunShadow(r);
  const p = state.info.params;
  const dateTxt = fmtDate(y, mo, d);
  const status = !r.up ? t('below') : !r.inRange ? t('outside') : t('inPlace', { n: r.roller === 'roller_1' ? 'I' : 'II' });
  // what the visitor can check against a clock: solar time minus standard zone time (equation of time plus the longitude term), wrapped for zones a day east of their meridian
  const ahead = (((r.eotMin + 4 * (p.lon - 15 * p.utc_offset_h)) + 720) % 1440 + 1440) % 1440 - 720;
  const eot = ahead >= 0 ? t('eotAhead', { x: ahead.toFixed(1) }) : t('eotBehind', { x: (-ahead).toFixed(1) });
  const m = state.moment, atMoment = m && m.mins === mins && m.mo === mo && m.d === d;
  let lead = '';
  if (atMoment && state.when === 'now') { const wc = wallClock(p.tz_name); lead = t('readNow') + (wc && wc !== tt ? ` · ${t('clocksShow', { t: wc })}` : ''); }
  else if (atMoment && state.when === 'tomorrow') lead = (m.daysAhead === 1 ? t('readTomorrow') + ' · ' : '') + t('readFirstLight');
  // the 'Tomorrow morning' chip is not lit when the first light shown is days away (polar night)
  for (const b of document.querySelectorAll('#chips .chip')) { const on = atMoment && b.dataset.when === state.when && !(state.when === 'tomorrow' && m.daysAhead > 1); b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); }
  $('readout').innerHTML = `<span class="big">${tt}</span>${lead ? `<span>${lead}</span>` : ''}<span>${dateTxt}</span><span>${t('sunHigh', { x: r.elev.toFixed(0) })}</span><span>${eot}</span><span>${status}${r.wrongRoller ? ', ' + t('wrongRoller') : ''}</span>` +
    (r.up && r.inRange ? `<span class="dot"><i></i>${t('legendDot')}</span>` : '');
  announceReadout();
}
// the visual readout changes on every frame of the sweep and every slider tick; the screen reader hears it once, after the last change
let readoutTimer = null;
function announceReadout() {
  clearTimeout(readoutTimer);
  readoutTimer = setTimeout(() => { $('readoutLive').textContent = [...$('readout').children].map((el) => el.textContent.trim()).filter(Boolean).join(', '); }, 400);
}
function sweepIn() {
  if (state.sweep) cancelAnimationFrame(state.sweep);
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const [y, mo, d] = dateParts();
  const end = +$('simTime').value, start = sunriseMinutes(y, mo, d, state.info.params);
  if (reduce || end <= start) { update(); return; }
  const t0 = performance.now(), dur = 2600;
  const tick = (now) => {
    const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 3);
    $('simTime').value = Math.round(start + (end - start) * e); update();
    if (k < 1) state.sweep = requestAnimationFrame(tick); else state.sweep = null;
  };
  state.sweep = requestAnimationFrame(tick);
}
for (const id of ['simTime', 'simDate', 'rollerSel', 'explode']) $(id).addEventListener('input', () => { if (id !== 'explode' && id !== 'rollerSel') leaveMoment(); update(); });
$('explode').addEventListener('change', () => stage.zoom($('explode').checked ? 1.4 : 1 / 1.4));
for (const b of document.querySelectorAll('#chips .chip')) b.addEventListener('click', () => {
  if (b.dataset.when) { goTo(b.dataset.when); return; }
  const year = state.info ? state.info.params.year : +$('year').value;
  leaveMoment(); $('simDate').value = `${year}-${b.dataset.date}`; $('simTime').value = b.dataset.min; update();
});
// the server writes dates as '09 Jun' (English, zero-padded); the page shows them in the visitor's language
const MONTHS3 = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function parseMD(s) { const m = /^(\d{1,2})\s+([A-Za-z]{3})/.exec(String(s || '')); const mo = m ? MONTHS3.indexOf(m[2]) + 1 : 0; return mo ? { mo, d: +m[1] } : null; }
function locMD(s) { const p = parseMD(s); return p ? fmtDate(state.info?.params.year || DEFAULTS.year, p.mo, p.d, { day: 'numeric', month: 'short' }) : s; }
const dayNo = (p) => Math.round((Date.UTC(2026, p.mo - 1, p.d) - Date.UTC(2026, 0, 1)) / 86400000);
// the accuracy list, tidied for reading: an error that rounds to a minute still 'reads to the minute', and
// neighbouring ranges of the same roller (either side of a solstice) become one range
function accItems(info) {
  const out = [];
  for (const a of info.accuracy || []) {
    if (+Math.abs(a.max_error_min).toFixed(1) <= 1.0) continue;
    const f = parseMD(a.from), to = parseMD(a.to), last = out[out.length - 1];
    if (last && last.roller === a.roller && f && last.tp && dayNo(f) - dayNo(last.tp) <= 10) {
      last.to = a.to; last.tp = to;
      if (a.sign !== last.sign) last.sign = null;   // fast on one side, slow on the other: no single word for it
      if (Math.abs(a.max_error_min) > Math.abs(last.max_error_min)) last.max_error_min = a.max_error_min;
    } else out.push({ ...a, tp: to });
  }
  return out;
}
function accText(a, short) {
  const m = Math.abs(a.max_error_min).toFixed(1), from = locMD(a.from), to = locMD(a.to), one = a.from === a.to;
  if (short || !a.sign) return one ? t('accOn', { d: from, m }) : t('accItemShort', { from, to, m });
  return one ? t('accItemOn', { d: from, m, sign: t(a.sign) }) : t('accItem', { from, to, m, sign: t(a.sign) });
}
const shadowText = (info) => (info.shadowed || []).map((x) => t('shItem', { from: locMD(x.from), to: locMD(x.to), h: x.hours })).join('; ');
// the server's warnings in the visitor's language, matched by their fixed English wording
function warnText(w) {
  const s = String(w || ''); let m;
  if (/^Below about 27/i.test(s)) return t('warnLow');
  if (/^Low latitude/i.test(s)) return t('warnLowish');
  if (/^Small dial/i.test(s)) return t('warnSmall');
  if (/^Manual hour range/i.test(s)) return t('warnManual');
  if ((m = /up from (\d\d:\d\d) to (\d\d:\d\d)/i.exec(s)) && /3 to 21/.test(s)) return t('warnClamp', { a: m[1], b: m[2] });
  if (/polar circle/i.test(s)) return t('warnPolar');
  return s;
}
function accuracyLine() {
  const info = state.info; if (!info) return;
  const acc = accItems(info).map((a) => accText(a, true)).join('; ');
  const sh = shadowText(info);
  // one calm paragraph: the accuracy, the wing's shadow, and the server's warnings in the same tone, not a coloured list
  $('accLine').textContent = [acc ? t('accExc', { x: acc }) : t('accAll'), sh ? t('shLine', { x: sh }) : '', ...(info.warnings || []).map(warnText)].filter(Boolean).join(' ');
  $('warnings').innerHTML = '';
}
// step 2 of the setup aims the plate at the pole the dial was shaped for: south of the equator that is true south
function applySteps(lat) {
  const south = Number.isFinite(lat) && lat < 0;
  for (const el of document.querySelectorAll('[data-i18n="s2h"], [data-i18n="s2p"]')) el.innerHTML = t(el.dataset.i18n + (south ? 'S' : ''));
}
function fillInfo() {
  const info = state.info; if (!info) return;
  const d = info.design, p = info.params;
  applySteps(p.lat);
  const rows = [
    [t('fPlace'), `${esc(p.place_name || d.location_text || (p.lat.toFixed(4) + '°, ' + p.lon.toFixed(4) + '°'))}, ${esc(p.zone_label || 'UTC' + p.utc_offset_h)}`],
    [t('fHours'), t('fHoursV', { a: d.hour_first, b: d.hour_last, t: d.minute_ticks ? t('tick1') : t('tick5') })],
    [t('fDay'), longestDay(d, p.summer_label)],
    [t('fRoller'), t('fRollerV', { a: d.roller_r_min.toFixed(1), b: d.roller_r_max.toFixed(1) })],
    [t('fStand'), t('fStandV', { t: d.tilt_deg.toFixed(1), w: d.plate_bounds ? (d.plate_bounds[2] - d.plate_bounds[0]).toFixed(0) : '?', l: d.plate_bounds ? (d.plate_bounds[3] - d.plate_bounds[1]).toFixed(0) : '?' })],
  ];
  if (info.bounds) rows.push([t('fFoot'), `${(info.bounds.dial[1][0] - info.bounds.dial[0][0]).toFixed(0)} × ${(info.bounds.dial[1][1] - info.bounds.dial[0][1]).toFixed(0)} × ${(info.bounds.dial[1][2] - info.bounds.dial[0][2]).toFixed(0)} mm`]);
  const acc = accItems(info).map((a) => accText(a, false)).join('; ');
  rows.push([t('fAcc'), acc ? t('fAccExc', { x: acc }) : t('fAccAll')]);
  const sh = shadowText(info);
  rows.push([t('fShadow'), sh || t('never')]);
  if (info.stability) rows.push([t('fTip'), t('fTipV', { a: info.stability.tip_angle_deg.toFixed(0) })]);
  if (d.thread) rows.push([t('fThread'), t('fThreadV', { p: d.thread.pitch.toFixed(1), c: d.thread.clearance.toFixed(1) })]);
  $('infoList').innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
}
function redrawFigures() {
  const p = currentParams();
  const labels = { axisEot: t('axisEot'), axisDecl: t('axisDecl'), locale: lang() };
  const cap = t('ch1cap', { lat: fmtDeg(p.lat, 'N', 'S'), lon: fmtDeg(p.lon, 'E', 'W') });
  for (const [c, capId] of [['analemma2', 'analemmaCap2'], ['analemma3', 'analemmaCap3']]) { if ($(c).clientWidth) drawAnalemma($(c), p, labels); $(capId).textContent = cap; }
  // the rollers drawn are the visitor's own (the dial being made first, then the finished one); before any, the newest dial from the workshop
  const making = !$('making').hidden && state.design;
  const own = making || state.info || state.design, src = own || (state.hero && state.hero.info);
  const d = making ? state.design : state.info ? state.info.design : state.design ? state.design : src ? src.design : null;
  const words = { empty: t('ch2capEmpty'), scalePlane: t('scalePlane') };
  const pcap = src ? t(own ? 'ch2cap' : 'ch2capHero', { rmin: d.roller_r_min.toFixed(1), rmax: d.roller_r_max.toFixed(1), len: (d.roller_z_max - d.roller_z_min).toFixed(0) }) : t('ch2capEmpty');
  $('profileFig2').parentElement.hidden = !src;   // the story figure waits for a real dial instead of showing a blank card
  for (const [c, capId] of [['profileFig', 'profileCap'], ['profileFig2', 'profileCap2'], ['profileFig3', 'profileCap3']]) { if ($(c).clientWidth) drawProfiles($(c), src ? src.profiles : null, rollerLabels(), words); $(capId).textContent = pcap; }
}

// ============================================================ 4 · home
const PART_META = { dial: { name: 'partDial', sup: 'supDial', kind: 'dial' }, roller_1: { name: 'partR1', sup: 'supRoller', kind: 'roller' }, roller_2: { name: 'partR2', sup: 'supRoller', kind: 'roller' }, stand: { name: 'partStand', sup: 'supStand', kind: 'stand' } };
function fileUrl(info, key, name) { return `${info.files[key]}?download_name=${encodeURIComponent(name)}`; }
async function downloads(info) {
  if (STATIC) return;
  const slug = info.zip_name.replace(/\.zip$/, '');
  $('dlZip').href = `${info.zip}?download_name=${encodeURIComponent(info.zip_name)}`; $('dlZip').download = info.zip_name;
  const mb = (n) => t('dlZipSub', { mb: n ? (n / 1048576).toFixed(1) : '?' });
  $('dlZipSub').textContent = mb(info.zip_bytes);
  if (!info.zip_bytes) fetch(info.zip, { method: 'HEAD' }).then((r) => { $('dlZipSub').textContent = mb(+r.headers.get('content-length')); }).catch(() => {});
  $('dlNote').textContent = t('dlNote', { bed: info.bed_mm });
  $('thanks').hidden = state.thanked !== info;   // a language change keeps the thank-you; a new dial clears it
  // on a language change only the words change: the thumbnails already drawn move into the rebuilt cards
  const keep = state.partsDrawn && state.partsInfo === info, drawn = new Map();
  const box = $('parts');
  if (keep) for (const c of box.querySelectorAll('canvas')) drawn.set(c.dataset.part, c);
  box.innerHTML = '';
  for (const key of ['dial', 'roller_1', 'roller_2', 'stand']) {
    const f = info.parts[key], meta = PART_META[key];
    const el = document.createElement('div'); el.className = 'part'; el.tabIndex = 0;
    const [x, y, z] = f.size_mm.map((v) => v.toFixed(0));
    el.innerHTML = `<canvas data-part="${key}" aria-hidden="true"></canvas><div class="pname">${t(meta.name)}</div><div class="pfacts">${t('pSize', { x, y, z })}<br>${t('pWeight', { v: f.volume_cm3.toFixed(0), g: f.weight_g })}</div><div class="psup">${t(meta.sup)}</div><a href="${fileUrl(info, key, slug + '-' + key)}" download="${slug}-${key}.stl">${t('dlThis')} ↓</a>`;
    if (drawn.has(key)) el.querySelector('canvas').replaceWith(drawn.get(key));
    el.querySelector('a').addEventListener('click', (e) => e.stopPropagation());
    const open = () => openPart(key, info, slug);
    el.addEventListener('click', open);
    // preventDefault: the dialog takes focus to its close button, and the same key's keypress/keyup would close it again (Space would also scroll the page)
    el.addEventListener('keydown', (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target === el) { e.preventDefault(); open(); } });
    box.appendChild(el);
  }
  state.partsDrawn = keep && drawn.size === 4; state.partsInfo = info;
  if ($('partsBox').open) drawParts();
}
function drawParts() {
  if (state.partsDrawn || !state.geoms) return;
  state.partsDrawn = true;
  for (const c of document.querySelectorAll('#parts canvas')) renderPartStill(c, state.geoms[c.dataset.part].clone(), PART_META[c.dataset.part].kind);
}
$('partsBox').addEventListener('toggle', () => { if ($('partsBox').open) drawParts(); });
function openPart(key, info, slug) {
  const dlg = $('partView'), f = info.parts[key], meta = PART_META[key];
  $('partViewH').textContent = t(meta.name);
  const [x, y, z] = f.size_mm.map((v) => v.toFixed(0));
  $('partViewNote').textContent = `${t('pSize', { x, y, z })} · ${t('pWeight', { v: f.volume_cm3.toFixed(0), g: f.weight_g })} · ${t(meta.sup)}`;
  $('partViewDl').href = fileUrl(info, key, `${slug}-${key}`); $('partViewDl').download = `${slug}-${key}.stl`;
  dlg.showModal();
  if (state.partStage) state.partStage();
  const old = $('partCanvas'), canvas = old.cloneNode();   // a force-lost WebGL context stays lost on its canvas, so each opening gets a new one
  old.replaceWith(canvas);
  state.partStage = createPartStage(canvas, state.geoms[key].clone(), meta.kind);
}
$('partView').addEventListener('close', () => { if (state.partStage) { state.partStage(); state.partStage = null; } });
$('dlZip').addEventListener('click', () => { state.thanked = state.info; $('thanks').hidden = false; requestAnimationFrame(() => { $('thanks').textContent = t('thanks'); }); });
$('donate').addEventListener('click', () => $('coffee').showModal());
let historyMap = null;
async function openHistory() {
  $('history').showModal();
  try {
    const [h] = await Promise.all([(await fetch('/api/history')).json(), ensureLeaflet()]);
    $('historyCount').textContent = h.count ? t('historyCount', { n: h.count, p: h.places }) : t('historyEmpty');
    if (!historyMap) {
      // one copy of the world, never the repeating globe of zoom 0: the sheet is at most ~560 px wide, so zoom 1 (512 px) fits it
      historyMap = L.map('historyMap', { zoomControl: false, minZoom: 1, maxBounds: [[-85, -180], [85, 180]], maxBoundsViscosity: 1 }).setView([25, 10], 1);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 12, noWrap: true, bounds: [[-85, -180], [85, 180]], attribution: OSM_ATTRIBUTION }).addTo(historyMap);
      historyMap.dots = L.layerGroup().addTo(historyMap);
    }
    historyMap.dots.clearLayers();
    const byPlace = new Map();
    for (const it of h.items) { const k = `${it.lat},${it.lon}`; const e = byPlace.get(k) || { ...it, n: 0 }; e.n++; e.t = Math.max(e.t, it.t); if (it.place) e.place = it.place; byPlace.set(k, e); }
    const list = $('historyList'); list.innerHTML = '';
    for (const e of [...byPlace.values()].sort((a, b) => b.t - a.t)) {
      const when = new Date(e.t * 1000).toLocaleDateString(lang(), { day: 'numeric', month: 'short' });
      L.circleMarker([e.lat, e.lon], { radius: 5 + Math.min(6, Math.sqrt(e.n) * 2), color: '#B4842A', fillColor: '#B4842A', fillOpacity: 0.55, weight: 1 })
        .bindPopup(`${esc(e.place || `${e.lat}, ${e.lon}`)}<br>${e.n > 1 ? e.n + ' · ' : ''}${e.mm ? e.mm + ' mm · ' : ''}${when}`).addTo(historyMap.dots);
      const li = document.createElement('li'); li.innerHTML = `<span>${esc(e.place || `${e.lat}°, ${e.lon}°`)}${e.n > 1 ? ` ×${e.n}` : ''}</span><span>${when}</span>`; list.appendChild(li);
    }
    const pts = [...byPlace.values()].map((e) => [e.lat, e.lon]);
    setTimeout(() => { historyMap.invalidateSize(); if (pts.length) historyMap.fitBounds(L.latLngBounds(pts).pad(0.6), { maxZoom: 4, minZoom: 1 }); }, 80);
  } catch (e) { $('historyCount').textContent = t('stSearchFail'); }
}
$('historyBtn').addEventListener('click', openHistory);
$('shareBtn').addEventListener('click', async () => {
  const p = state.info ? state.info.params : requestBody();
  const url = `${location.origin}${location.pathname}#at=${p.lat.toFixed(4)},${p.lon.toFixed(4)},${Math.round(p.scale_radius * 2)},${p.year},${encodeURIComponent(p.place_name || '')}`;
  try { await navigator.clipboard.writeText(url); $('shareDone').textContent = t('shared'); }
  catch (e) { $('shareDone').textContent = url; }
});

// ============================================================ sheets
function openSettings() { hints(); $('settings').showModal(); }
$('openSettings').addEventListener('click', openSettings);
$('openSettings2').addEventListener('click', openSettings);
// Regenerate only on a submit the browser let through (so an invalid year never starts a build); Escape and the × just close the sheet
$('settings').querySelector('form').addEventListener('submit', () => { state.regen = true; });
$('settings').addEventListener('cancel', () => { state.regen = false; });
$('settings').addEventListener('close', () => { if (state.regen) { state.regen = false; generate(); } });
$('settingsClose').addEventListener('click', () => { state.regen = false; $('settings').close(); });
$('resetBtn').addEventListener('click', () => {
  $('dia').value = DEFAULTS.dia; $('year').value = DEFAULTS.year; $('minr').value = DEFAULTS.minr; $('autoHours').checked = true; $('hFirst').disabled = $('hLast').disabled = true;
  if (state.tz) { $('utc').value = state.tz.utc_offset_h; $('label').value = state.tz.label; $('summer').value = state.tz.summer_label || ''; }
  hints();
});
$('openDetails').addEventListener('click', () => { $('details').showModal(); fillInfo(); redrawFigures(); });
$('dia').addEventListener('input', hints);
$('year').addEventListener('change', () => { hints(); refreshZone(); });
$('autoHours').addEventListener('change', () => { const a = $('autoHours').checked; $('hFirst').disabled = a; $('hLast').disabled = a; hints(); });
for (const id of ['hFirst', 'hLast']) $(id).addEventListener('change', hints);
$('lat').addEventListener('change', () => setLocation(+$('lat').value, +$('lon').value, { pan: true }));
$('lon').addEventListener('change', () => setLocation(+$('lat').value, +$('lon').value, { pan: true }));
$('utc').addEventListener('change', () => { redrawFigures(); hints(); });

// ============================================================ static preview
async function loadStatic() {
  const info = await (await fetch('info.json')).json();
  const meshes = await (await fetch('meshes.json')).json();
  const loader = new GLTFLoader();
  const toBuffer = (b64) => { const bin = atob(b64); const u8 = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i); return u8.buffer; };
  const one = (name, rows) => new Promise((res, rej) => loader.parse(toBuffer(meshes[name]), '', (g) => {
    let geom = null; g.scene.traverse((o) => { if (o.isMesh && !geom) geom = o.geometry; });
    stage.addPart(name, geom, rows); res();
  }, rej));
  const a = info.assembly;
  await Promise.all([one('dial', a.dial_to_world), one('stand', a.stand_to_world), one('roller_1', a.rollers_to_world.roller_1), one('roller_2', a.rollers_to_world.roller_2)]);
  $('stage').classList.remove('loading');
  showBeat('today', true);
  afterLoad(info);
}

// ============================================================ start
function onLanguage() {
  hints(); redrawFigures(); fillInfo(); accuracyLine(); update();
  if (state.place) { $('placeName').textContent = placeLabel(); if (!$('making').hidden) $('makingPlace').textContent = placeLabel(); }
  if (!$('making').hidden && state.makingBody) {   // the card being made: its facts and captions in the new language
    const b = state.makingBody, p = currentParams(), ah = autoHours(b);
    $('makingFacts').innerHTML = '';   // a full redraw, not the roller-row update makingFacts does on a filled list
    makingFacts(state.design || { sunrise_earliest: ah.earliest, sunset_latest: ah.latest, hour_first: b.hour_first ?? ah.first, hour_last: b.hour_last ?? ah.last, minute_ticks: b.scale_radius * Math.PI / 720 >= 0.7, tilt_deg: Math.abs(b.lat) }, b, !!state.design);
    $('makingPlace').textContent = placeLabel() || coordsText(b);
    $('analemmaCap').textContent = t('ch1cap', { lat: fmtDeg(p.lat, 'N', 'S'), lon: fmtDeg(p.lon, 'E', 'W') });
    $('sunPathCap').textContent = t('sunPathCap', { place: placeLabel() || coordsText(b) });
  }
  heroCaption();
  if (state.info) { $('todayEyebrow').textContent = t(eyebrowKey()); $('todayPlace').textContent = paramsLabel(state.info.params); if (!STATIC) downloads(state.info); }
  compactWhere($('where').hidden);   // re-translate only: a visitor who opened 'Another place' keeps the card
  if (!STATIC && !$('making').hidden) rotateWhy();
}
document.addEventListener('languagechange', onLanguage);
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', redrawFigures);
if (STATIC) {
  loadStatic().catch((e) => { $('readout').innerHTML = `<span class="big">!</span><span>${e.message}</span>`; });
} else {
  $('geoBtn').addEventListener('click', () => {
    $('status').textContent = t('stLocating');
    if (!navigator.geolocation) { $('status').textContent = t('stNoGeo'); return; }
    navigator.geolocation.getCurrentPosition((p) => { $('status').textContent = ''; setLocation(p.coords.latitude, p.coords.longitude, { pan: true, geo: true }); },
      () => { $('status').textContent = t('stNoGeo'); }, { timeout: 12000 });
  });
  $('searchBtn').addEventListener('click', search);
  $('search').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); search(); } if (e.key === 'Escape') closeResults(); });
  document.addEventListener('click', (e) => { if (!e.target.closest('.search-wrap')) closeResults(); });
  $('mapToggle').addEventListener('click', async () => { const b = $('mapBox'); b.hidden = !b.hidden; if (!b.hidden) { await initMap(); setTimeout(() => map.invalidateSize(), 50); } });
  $('generate').addEventListener('click', () => generate());
  $('againBtn').addEventListener('click', () => { compactWhere(false); $('where').scrollIntoView({ behavior: smooth() }); });
  // where to start: a shared link, a job left running, the last place, or Stuttgart
  let at = (location.hash.match(/#at=([^&]+)/) || [])[1];
  if (at && !(Number.isFinite(+at.split(',')[0]) && Number.isFinite(+at.split(',')[1]))) { history.replaceState(null, '', location.pathname); at = null; }   // a link truncated in a chat: fall through to the last place
  const pending = session.get('sundial-job');
  const last = store.get('sundial-place');
  if (!at && !pending) loadHero();   // the opening picture is for plain visits; a shared link shows its own dial, not a stranger's first
  (async () => {
    if (at) {
      const [lat, lon, dia, year, name] = at.split(',');
      $('dia').value = +dia || DEFAULTS.dia; $('year').value = +year || DEFAULTS.year;
      await setLocation(+lat, +lon, { name: decodeURIComponent(name || '') });
      generate();
    } else if (pending) {
      const r = await fetch(`/api/jobs/${pending.id}`).catch(() => null);
      if (r && r.ok) {
        const b = pending.body;
        await setLocation(b.lat, b.lon, { name: b.place_name });
        $('dia').value = Math.round(b.scale_radius * 2); $('year').value = b.year;
        generate(b);   // asking again finds the running job (or the finished dial in the cache) and shares the button and error handling
      } else { session.set('sundial-job', null); await setLocation(DEFAULTS.lat, DEFAULTS.lon); }
    } else if (last && Number.isFinite(last.lat)) {
      await setLocation(last.lat, last.lon, { name: last.name });
    } else {
      await setLocation(DEFAULTS.lat, DEFAULTS.lon);   // named by the reverse lookup in the visitor's language
    }
    // the map opens on demand ('Adjust on the map') on every screen: opened by default it pushed the button below the fold of a laptop
  })();
}
onLanguage();
