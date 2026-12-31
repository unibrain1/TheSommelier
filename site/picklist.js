// Pick List: the bottles to pull for the next weeks.

const RANGE_TEXT = { 2: 'This week and next week', 4: 'Next 4 weeks', 8: 'Next 8 weeks', 0: 'All weeks' };

let pickWeeks = [];
let pickSuggestions = [];
let suggestionsFailed = false;
let range = 2;
let rows = [];
// The ids of the pulled bottles. The page keeps them only until it closes.
const pulled = new Set();

function showCount() {
  const count = rows.filter(function(row) { return pulled.has(row.id); }).length;
  document.getElementById('pick-summary').textContent =
    RANGE_TEXT[range] + ' · ' + count + ' of ' + rows.length + ' pulled';
}

function pickHtml(row, index) {
  return '<li><label class="pick-row"><input type="checkbox" data-index="' + index + '"' +
    (pulled.has(row.id) ? ' checked' : '') + '><span class="pick-text">' +
    '<span class="row-wine">' + escapeHtml(row.wine) + '</span>' +
    '<span class="row-info">' + escapeHtml(badgeLabel(row.badge) + ' · ' + row.why) + '</span></span></label></li>';
}

function renderPicks() {
  rows = pickList(pickWeeks, pickSuggestions, new Date(), range);
  document.getElementById('pick-rows').innerHTML = rows.map(pickHtml).join('');
  showCount();
  const empty = rows.length ? '' : 'The plan has no bottles for these weeks.';
  showMessage(suggestionsFailed ? NO_SUGGESTIONS : empty);
}

document.getElementById('pick-rows').addEventListener('change', function(event) {
  const id = rows[Number(event.target.dataset.index)].id;
  if (event.target.checked) pulled.add(id);
  else pulled.delete(id);
  showCount();
});

Promise.all([loadPage(), loadSuggestions()]).then(function(results) {
  pickWeeks = results[0].allWeeks;
  pickSuggestions = results[1].list;
  suggestionsFailed = results[1].failed;
  setUpButtons('[data-range]', function(button) {
    range = Number(button.dataset.range);
    renderPicks();
  });
  renderPicks();
}).catch(function(e) {
  // With no plan, the range buttons do nothing.
  document.getElementById('ranges').hidden = true;
  showPlanError(e);
});
