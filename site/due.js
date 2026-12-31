// Due soon: the held bottles with a window that ends in the next two calendar years.

function dueHtml(wine) {
  const weeks = wine.weeks.map(function(w) {
    return '<span class="chip">' + escapeHtml('Week ' + w.week + ' · ' + w.date) + '</span>';
  });
  if (wine.unplanned > 0) {
    const text = wine.weeks.length ? wine.unplanned + ' more not in the plan' : 'Not in the plan';
    weeks.push('<span class="chip chip-missing">' + escapeHtml(text) + '</span>');
  }
  return '<li class="due-row"><div class="row-wine">' + escapeHtml(wineLabel(wine.vintage, wine.name)) + '</div>' +
    '<div class="row-info">' + escapeHtml(plural(wine.quantity, 'bottle') + ' · window ends ' + wine.end) + '</div>' +
    '<div class="chips">' + weeks.join('') + '</div></li>';
}

function renderDue(due) {
  const planned = due.wines.reduce(function(sum, wine) { return sum + wine.quantity - wine.unplanned; }, 0);
  document.getElementById('due-summary').textContent = plural(due.bottles, 'bottle') + ' with a window that ends in ' +
    due.years.join(' or ') + '. In the plan: ' + planned + '.';
  document.getElementById('due-rows').innerHTML = due.wines.map(dueHtml).join('');
  showMessage('');
}

// The list does not need plan.json, so a bad plan does not stop the list. loadPage() still fills the header.
loadPage().catch(function(e) { console.warn('plan.json: ' + e); });
fetchOptional('cellar.json').then(function(cellar) {
  if (!cellar) throw new Error('no cellar.json');
  renderDue(cellar.due);
}).catch(function(e) {
  showMessage('The Due soon list is not available.');
  console.error('cellar.json: load or render failed', e);
});
