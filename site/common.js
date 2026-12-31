// Shared code of the site pages. This file does nothing at load: each page calls
// the functions that it needs. status.html uses only the time helpers, the late rule and the version.

const MINUTE_MS = 60000;
const FUTURE_TOLERANCE_MS = 5 * MINUTE_MS;
const OLD_GRACE_MS = 60 * MINUTE_MS;
const OLD_FALLBACK_MS = 600 * MINUTE_MS;

// The label, the glass color and the fill path of each plan badge.
const BADGES = {
  red: { label: 'Red', color: '#8b3a3a', fill: 'M8 5h8l-1 6a3.5 3.5 0 01-6 0L8 5z' },
  white: { label: 'White', color: '#c49b2a', fill: 'M9.2 8.5h5.6l-.5 2.5a3.5 3.5 0 01-4.6 0L9.2 8.5z' },
  rose: { label: 'Rosé', color: '#e83e8c', fill: 'M8.8 7h6.4l-.7 4a3.5 3.5 0 01-5 0L8.8 7z' },
  sparkling: { label: 'Sparkling', color: '#29abe0', fill: 'M10 8h4l-.5 4h-3z' }
};

const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

// Safe in HTML text and in a quoted attribute. null and undefined give ''.
function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"']/g, function(c) { return HTML_ESCAPES[c]; });
}

function plural(count, noun) {
  return count + ' ' + noun + (count === 1 ? '' : 's');
}

// ---- Badges ----

// A badge from JSON goes into a class name, so only a known badge passes.
function safeBadge(badge) {
  return Object.prototype.hasOwnProperty.call(BADGES, badge) ? badge : 'red';
}

// The badge of a CellarTracker type, such as "White - Sparkling".
function typeBadge(type) {
  const text = String(type || '').toLowerCase();
  if (text.includes('sparkling')) return 'sparkling';
  if (text.includes('rosé')) return 'rose';
  if (text.includes('white')) return 'white';
  return 'red';
}

function badgeLabel(badge) {
  return BADGES[safeBadge(badge)].label;
}

function glassIcon(badge, size) {
  const glass = BADGES[safeBadge(badge)];
  const stroke = ' stroke="' + glass.color + '" stroke-width="1.5"';
  return '<svg width="' + size + '" height="' + size + '" viewBox="0 0 24 24" fill="none" aria-hidden="true">' +
    '<path d="M7 2h10l-1.5 9a3.5 3.5 0 01-7 0L7 2z"' + stroke + '/>' +
    '<path d="' + glass.fill + '" fill="' + glass.color + '" opacity="0.35"/>' +
    '<path d="M12 14v5M9 19h6"' + stroke + ' stroke-linecap="round"/></svg>';
}

// ---- Dates ----
// Days are compared as local YYYY-MM-DD text, so a clock change cannot move a day.

function dayKey(date) {
  return date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0') +
    '-' + String(date.getDate()).padStart(2, '0');
}

function addDays(date, days) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

function mondayOf(date) {
  return addDays(date, -((date.getDay() + 6) % 7));
}

// The Monday of a plan week. Its date is text such as "Apr 13, 2026".
function weekKey(week) {
  return dayKey(new Date(week.date));
}

function isoDate(iso) {
  return new Date(iso + 'T12:00:00');
}

function dayName(iso) {
  return isoDate(iso).toLocaleDateString('en-US', { weekday: 'short' });
}

function monthDay(date) {
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

// ---- Plan and meals ----

function wineLabel(vintage, name) {
  return [vintage, name].filter(Boolean).join(' ');
}

// A meal can hold one dish on each line.
function mealName(meal) {
  return String(meal || '').split('\n').map(function(s) { return s.trim(); }).filter(Boolean).join(', ');
}

// The bottles to pull for weekCount weeks from this week (0 = all weeks): the planned
// bottles, and the bottles suggested for a meal of today or later. There is one row for
// each planned week of a wine. A suggestion for a planned wine adds no row. If the meal
// comes first, the first planned row takes the date and reason of the meal. So a longer
// range cannot move the bottle of a near meal to a later week. The row id does not
// change with the range, so the page keeps the tick.
function pickList(weeks, suggestions, today, weekCount) {
  const monday = mondayOf(today);
  const start = dayKey(monday);
  const end = weekCount ? dayKey(addDays(monday, 7 * weekCount)) : '9999';
  const firstRows = new Map();
  const planned = {};
  const rows = [];

  weeks.forEach(function(w) {
    const key = weekKey(w);
    if (key < start || key >= end) return;
    const wineKey = w.vintage + '|' + w.name;
    planned[wineKey] = (planned[wineKey] || 0) + 1;
    const row = {
      id: 'wine|' + wineKey + '|' + planned[wineKey],
      sort: key + '|0',
      wine: wineLabel(w.vintage, w.name),
      badge: safeBadge(w.badge),
      why: 'Bottle of the week, ' + monthDay(isoDate(key))
    };
    if (!firstRows.has(wineKey)) firstRows.set(wineKey, row);
    rows.push(row);
  });

  const todayKey = dayKey(today);
  suggestions.forEach(function(s) {
    const bottle = s.suggested_bottle;
    if (!bottle || s.date < todayKey || s.date >= end) return;
    const wineKey = bottle.vintage + '|' + bottle.wine;
    const day = isoDate(s.date);
    const sort = dayKey(mondayOf(day)) + '|1|' + s.date;
    const why = dayName(s.date) + ', ' + monthDay(day) + ': ' + mealName(s.meal);
    const first = firstRows.get(wineKey);
    if (first) {
      if (sort < first.sort) Object.assign(first, { sort: sort, why: why });
      return;
    }
    const row = {
      id: 'wine|' + wineKey + '|1',
      sort: sort,
      wine: wineLabel(bottle.vintage, bottle.wine),
      badge: typeBadge(bottle.type),
      why: why
    };
    firstRows.set(wineKey, row);
    rows.push(row);
  });

  return rows.sort(function(a, b) { return a.sort < b.sort ? -1 : a.sort > b.sort ? 1 : 0; });
}

// The wines that entered or left the plan in the last 7 days, or null when
// cellar.json does not have them.
function planChanges(cellar) {
  const changes = cellar && cellar.changes;
  if (!changes || !Array.isArray(changes.entered) || !Array.isArray(changes.left)) return null;
  return changes;
}

// ---- Load ----

// The server sends no Cache-Control header, so a browser can use an old copy without a
// request. no-cache makes it ask the server each time.
function fetchJson(url) {
  return fetch(url, { cache: 'no-cache' }).then(function(r) {
    if (!r.ok) throw Object.assign(new Error(url + ': HTTP ' + r.status), { status: r.status });
    return r.json().then(function(data) {
      return { data: data, modified: r.headers.get('Last-Modified') };
    });
  });
}

// For a file that a page can work without. A failure gives null and a console warning.
function fetchOptional(url) {
  return fetchJson(url).then(function(file) { return file.data; }).catch(function(e) {
    console.warn(url + ': ' + e);
    return null;
  });
}

const NO_SUGGESTIONS = 'Meal suggestions are not available. Refresh the page.';

// Gives { list, failed }. pairing_suggestions.json does not exist when the menu feature
// is off, so a 404 is not a failure. The page must tell the user about any other
// failure, because the pick list is then too short.
function loadSuggestions() {
  const url = 'pairing_suggestions.json';
  return fetchJson(url).then(function(file) {
    const all = file.data && file.data.suggestions;
    if (!Array.isArray(all)) throw new Error(url + ': no suggestions list');
    const list = all.filter(function(s) { return s && typeof s.date === 'string'; });
    if (list.length < all.length) console.warn(url + ': ' + (all.length - list.length) + ' bad entries');
    return { list: list, failed: list.length < all.length };
  }).catch(function(e) {
    if (e.status === 404) return { list: [], failed: false };
    console.warn(url + ': ' + e);
    return { list: [], failed: true };
  });
}

// Fills the header and the footer, and gives the content of plan.json.
function loadPage() {
  showVersion();
  const planLoad = fetchJson('plan.json');
  showHeader(planLoad);
  return planLoad.then(function(file) {
    if (!file.data || !Array.isArray(file.data.allWeeks)) throw new Error('plan.json: no allWeeks list');
    return file.data;
  });
}

function showMessage(text) {
  document.getElementById('message').textContent = text;
}

function showPlanError(e) {
  showMessage('Unable to load the wine plan. Refresh the page. (' + e.message + ')');
  console.error('plan.json: load or render failed', e);
}

// ---- Header and footer ----

function parseTime(value) {
  return typeof value === 'string' ? Date.parse(value) : NaN;
}

// The next due time comes from the sync. The age limit is for a run with no valid next_run.
function isOld(runTime, nextRun, now) {
  const run = parseTime(runTime);
  if (isNaN(run) || run - now > FUTURE_TOLERANCE_MS) return false;
  const next = parseTime(nextRun);
  if (!isNaN(next)) return now > next + OLD_GRACE_MS;
  return now - run > OLD_FALLBACK_MS;
}

// A failed run is old, also when it published a new plan before it failed. With no
// usable status.json, the age of the plan decides.
function isPlanOld(status, planTime, now) {
  if (status && status.result === 'failed') return true;
  if (status && !isNaN(parseTime(status.run_time))) return isOld(status.run_time, status.next_run, now);
  return isOld(planTime, null, now);
}

function updatedText(planTime, now) {
  const time = parseTime(planTime);
  if (isNaN(time)) return 'Update time unknown';
  const date = new Date(time);
  const clock = { hour: 'numeric', minute: '2-digit' };
  if (dayKey(date) === dayKey(now)) return 'Updated today ' + date.toLocaleTimeString(undefined, clock);
  return 'Updated ' + date.toLocaleString(undefined,
    Object.assign({ weekday: 'short', month: 'short', day: 'numeric' }, clock));
}

// The Last-Modified time of plan.json is the time of the last publish of the plan.
function showHeader(planLoad) {
  const timeLoad = planLoad.then(function(file) { return file.modified; }, function() { return null; });
  timeLoad.then(function(planTime) {
    document.getElementById('updated').textContent = updatedText(planTime, new Date());
  });
  Promise.all([timeLoad, fetchOptional('status.json')]).then(function(results) {
    document.getElementById('updated-old').hidden = !isPlanOld(results[1], results[0], Date.now());
  });
}

// A missing version.json keeps "unknown" and never stops the page.
function showVersion() {
  fetchOptional('version.json').then(function(v) {
    if (v && typeof v.version === 'string' && v.version) {
      document.getElementById('app-version').textContent = v.version;
    }
  });
}

// ---- Filter buttons ----

// One button of the group is on. choose() gets the button that the user clicks.
function setUpButtons(selector, choose) {
  const buttons = document.querySelectorAll(selector);
  buttons.forEach(function(button) {
    button.addEventListener('click', function() {
      buttons.forEach(function(b) { b.setAttribute('aria-pressed', String(b === button)); });
      choose(button);
    });
  });
}
