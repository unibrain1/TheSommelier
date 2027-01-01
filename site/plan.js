// Plan: the 52 weeks with the filters, and What Changed.

let planWeeks = [];

function rowHtml(week) {
  const marks = ['Week ' + week.week, badgeLabel(week.badge)];
  if (week.urgent) marks.push('Urgent');
  if (week.occasion) marks.push(week.occasion);
  return '<li class="plan-row"><div class="plan-date">' + escapeHtml(String(week.date).split(',')[0]) + '</div>' +
    '<div><div class="row-wine">' + escapeHtml(wineLabel(week.vintage, week.name)) + '</div>' +
    '<div class="row-info">' + escapeHtml(marks.join(' · ')) + '</div></div></li>';
}

function renderRows(filter) {
  const shown = planWeeks.filter(function(week) {
    if (filter === 'all') return true;
    return filter === 'urgent' ? week.urgent : safeBadge(week.badge) === filter;
  });
  document.getElementById('plan-rows').innerHTML = shown.map(rowHtml).join('');
  showMessage(shown.length ? '' : 'No bottles match this filter.');
}

function winesHtml(title, wines) {
  if (!wines.length) return '';
  return '<h3>' + title + '</h3><ul class="change-list">' +
    wines.map(function(wine) { return '<li>' + escapeHtml(wine) + '</li>'; }).join('') + '</ul>';
}

function renderWeekChanges(cellar) {
  const changes = planChanges(cellar);
  let html = '<p>The changes of the last 7 days are not available.</p>';
  if (changes) {
    html = '<p>In the last 7 days, ' + plural(changes.entered.length, 'wine') + ' entered the plan and ' +
      plural(changes.left.length, 'wine') + ' left it. A move to another week does not count.</p>' +
      winesHtml('Entered', changes.entered) + winesHtml('Left', changes.left);
  }
  document.getElementById('changes-week').innerHTML = html;
}

function historyDate(iso) {
  return isoDate(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function changeCellHtml(changes, type) {
  const items = (changes || []).filter(function(c) { return c.type === type; });
  if (!items.length) return '<td>—</td>';
  return '<td>' + items.map(function(c) {
    const hasWeek = c.week !== null && c.week !== undefined;
    return '<div>' + (hasWeek ? '<span class="week-pill ' + type + '">Wk ' + escapeHtml(c.week) + '</span> ' : '') +
      escapeHtml(c.description) + '</div>';
  }).join('') + '</td>';
}

function renderHistory(history) {
  const box = document.getElementById('changes-history');
  if (!history.length) {
    box.innerHTML = '<p>No changes in the last 90 days.</p>';
    return;
  }
  box.innerHTML = '<table class="history-table"><thead><tr><th>Date</th><th>Added</th><th>Removed</th></tr></thead><tbody>' +
    history.map(function(entry) {
      return '<tr><td class="history-date">' + escapeHtml(historyDate(entry.date)) + '</td>' +
        changeCellHtml(entry.changes, 'added') + changeCellHtml(entry.changes, 'removed') + '</tr>';
    }).join('') + '</tbody></table>';
}

Promise.all([loadPage(), fetchOptional('cellar.json')]).then(function(results) {
  planWeeks = results[0].allWeeks;
  setUpButtons('[data-filter]', function(button) { renderRows(button.dataset.filter); });
  renderRows('all');
  renderWeekChanges(results[1]);
  renderHistory(results[0].changelogHistory || []);
  // The browser goes to #changes before the rows exist, so the page goes there again.
  if (location.hash === '#changes') {
    const changes = document.getElementById('changes');
    changes.open = true;
    changes.scrollIntoView();
  }
}).catch(function(e) {
  // With no plan, the filters do nothing and What Changed is empty.
  document.getElementById('filters').hidden = true;
  document.getElementById('changes').hidden = true;
  showPlanError(e);
});
