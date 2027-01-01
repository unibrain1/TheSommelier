// Home: the four tiles, and the cards of this week and next week.

// The class and the text of a confidence value.
const CONFIDENCE = { high: 'high', medium: 'med', low: 'low' };

function setTile(id, count) {
  document.getElementById(id).textContent = Number.isInteger(count) ? String(count) : '—';
}

function showCellarTiles(cellar) {
  const changes = planChanges(cellar);
  setTile('tile-held', cellar && cellar.held);
  setTile('tile-due', cellar && cellar.due && cellar.due.bottles);
  setTile('tile-changes', changes && changes.entered.length + changes.left.length);
}

function confidenceHtml(confidence) {
  if (!Object.prototype.hasOwnProperty.call(CONFIDENCE, confidence)) return '';
  return ' <span class="confidence-badge ' + confidence + '">' + CONFIDENCE[confidence] +
    '<span class="sr-only"> confidence</span></span>';
}

function mealHtml(meal, week, todayKey) {
  const bottle = meal.suggested_bottle;
  const meta = [];
  let kind = 'partial';
  let icon = '—';
  let detail = 'enjoy the planned wine';
  if (bottle) {
    kind = 'sommelier';
    icon = glassIcon(typeBadge(bottle.type), 18);
    detail = 'The Sommelier suggests: ' + wineLabel(bottle.vintage, bottle.wine);
    if (bottle.window && bottle.window !== '?–?') meta.push('Window ' + bottle.window);
    if (Number(bottle.score)) meta.push('Score CT' + Math.round(bottle.score));
  } else if (meal.pairing.score === 'good') {
    kind = 'good';
    icon = glassIcon(week.badge, 18);
    detail = 'planned wine pairs well';
  }
  const past = meal.date < todayKey;
  if (past) kind = 'past';
  return '<div class="pairing-row ' + kind + '"><span class="pairing-icon">' + icon + '</span><div>' +
    (past ? '<span class="sr-only">Past </span>' : '') +
    '<strong>' + escapeHtml(dayName(meal.date) + ': ' + mealName(meal.meal)) + '</strong>' +
    confidenceHtml(meal.pairing.confidence) +
    '<div class="pairing-detail">' + escapeHtml(detail) + '</div>' +
    (meta.length ? '<div class="pairing-meta">' + escapeHtml(meta.join(' · ')) + '</div>' : '') +
    '</div></div>';
}

function cardHtml(week, meals, todayKey) {
  const badge = safeBadge(week.badge);
  const mark = week.evolution ? ' evolution' : week.urgent ? ' urgent' : week.special ? ' special' : '';
  let html = '<div class="week-card' + mark + '">' +
    '<div class="card-top"><span class="week-num">Week ' + escapeHtml(week.week) + '</span>' +
    '<span class="week-date">' + escapeHtml(week.date) + '</span></div>' +
    '<div class="badge badge-' + badge + '">' + glassIcon(badge, 14) + badgeLabel(badge) + '</div>' +
    '<div class="wine-name"><em>' + escapeHtml(week.vintage) + '</em> ' + escapeHtml(week.name) + '</div>' +
    '<div class="wine-appellation">' + escapeHtml(week.appellation) + '</div>';
  if (week.window || week.score) {
    html += '<div class="wine-meta">' +
      (week.window ? '<span>Window <strong>' + escapeHtml(week.window) + '</strong></span>' : '') +
      (week.score ? '<span>Score <strong>' + escapeHtml(week.score) + '</strong></span>' : '') +
      '</div>';
  }
  if (week.occasion) html += '<div class="occasion-tag">' + escapeHtml(week.occasion) + '</div>';
  if (week.urgent) html += '<div class="urgent-flag">⚠ Drink now — urgent</div>';
  if (week.evolution) html += '<div class="evolution-flag">◉ Evolution track</div>';
  if (week.note) html += '<div class="note-text">' + escapeHtml(week.note) + '</div>';
  html += meals.map(function(meal) { return mealHtml(meal, week, todayKey); }).join('');
  return html + '</div>';
}

function weekHtml(title, monday, weeks, suggestions, todayKey) {
  const start = dayKey(monday);
  const end = dayKey(addDays(monday, 7));
  const week = weeks.find(function(w) { return weekKey(w) === start; });
  const meals = suggestions.filter(function(s) { return s.pairing && s.date >= start && s.date < end; });
  return '<section class="week"><h2>' + title + '</h2>' +
    (week ? cardHtml(week, meals, todayKey)
      : '<p class="no-week">The plan has no week that starts on ' + monthDay(monday) + '.</p>') +
    '</section>';
}

function renderHome(plan, suggestions, today) {
  const monday = mondayOf(today);
  const todayKey = dayKey(today);
  document.getElementById('weeks').innerHTML =
    weekHtml('This week', monday, plan.allWeeks, suggestions, todayKey) +
    weekHtml('Next week', addDays(monday, 7), plan.allWeeks, suggestions, todayKey);
  setTile('tile-pull', pickList(plan.allWeeks, suggestions, today, 2).length);
  showMessage('');
}

fetchOptional('cellar.json').then(showCellarTiles);
Promise.all([loadPage(), loadSuggestions()]).then(function(results) {
  renderHome(results[0], results[1].list, new Date());
  if (results[1].failed) showMessage(NO_SUGGESTIONS);
}).catch(showPlanError);
