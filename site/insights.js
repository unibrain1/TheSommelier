// Insights: what the cellar holds, how it changed and when to drink it. The writer of
// insights.json is scripts/insights_data.py, and its docstring describes each key.

const INSIGHTS_NO_DATA = 'Cellar Insights has no data. The Status page shows the last sync.';
const INSIGHTS_FAILED = 'Cellar Insights is not available. Refresh the page.';

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
  'September', 'October', 'November', 'December'];
const DAY_MS = 86400000;

const OTHER_COLOR = '#8a7f6c';
const TYPE_COLORS = new Map(Object.values(BADGES).map(function(b) { return [b.label, b.color]; }));
const REGION_COLORS = ['#325d88', '#b06a3b', '#4f8a6b'];
const BOUGHT_COLOR = '#325d88';
const REMOVED_COLOR = '#b06a3b';

const BOTTLE_PATH = 'M5 0h4v7c0 3 4 4 4 9v18q0 2-2 2H3q-2 0-2-2V16c0-5 4-6 4-9z';
const BOWL_PATH = 'M30 10H170C172 90 150 140 100 140S28 90 30 10Z';

// Limits on the list lengths and the drawn shapes. They make it less likely that a bad or
// very large file stops the browser.
const MAX_LIST = 5000;
const MAX_YEARS = 500;
const MAX_RACK = 1500;
const MAX_DOTS = 300;

// ---- Check of the data ----

function need(ok, name) {
  if (!ok) throw new Error('bad ' + name);
}

function isCount(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

function needObject(value, name) {
  need(value !== null && typeof value === 'object' && !Array.isArray(value), name);
}

function needList(value, name, isItem, length) {
  need(Array.isArray(value) && value.length <= MAX_LIST, name);
  need(length === undefined || value.length === length, name + ' length');
  need(value.every(isItem), name);
}

function isIsoDay(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const time = dayTime(value);
  return !isNaN(time) && new Date(time).toISOString().slice(0, 10) === value;
}

// A list of { name, bottles }.
function needBottles(value, name) {
  needList(value, name, function(item) {
    return item && typeof item.name === 'string' && isCount(item.bottles);
  });
}

// A list of { name, values }, with one value for each point of the chart.
function needSeries(value, name, length) {
  needList(value, name, function(item) { return item && typeof item.name === 'string'; });
  value.forEach(function(item) { needList(item.values, name + ' values', isCount, length); });
}

// Throws an error for data that the page cannot draw.
function checkInsights(data) {
  needObject(data, 'content');
  need(data.schema === 1, 'schema');
  need(isIsoDay(data.today), 'today');
  need(isIsoDay(data.start) && data.start <= data.today, 'start');
  need(isCount(data.opening), 'opening');

  needObject(data.stats, 'stats');
  ['bottles', 'pending', 'value', 'valued', 'drunk_12m', 'due_soon'].forEach(function(key) {
    need(isCount(data.stats[key]), 'stats.' + key);
  });
  needBottles(data.types, 'types');
  needBottles(data.regions, 'regions');
  needBottles(data.producers, 'producers');
  needObject(data.grape, 'grape');
  need(typeof data.grape.name === 'string' && isCount(data.grape.bottles), 'grape');
  need(isCount(data.grape.share) && data.grape.share <= 100, 'grape.share');

  needObject(data.history, 'history');
  const dates = data.history.dates;
  needList(dates, 'history.dates', function(day, i) {
    return isIsoDay(day) && (i === 0 || dates[i - 1] < day);
  });
  need(dates.length > 0, 'history.dates');
  needList(data.history.bottles, 'history.bottles', isCount, dates.length);
  needSeries(data.history.types, 'history.types', dates.length);
  needSeries(data.history.regions, 'history.regions', dates.length);

  needObject(data.flow, 'flow');
  needObject(data.drunk, 'drunk');
  [[data.flow.years, 'flow.years'], [data.drunk.years, 'drunk.years']].forEach(function(pair) {
    needList(pair[0], pair[1], isCount);
    need(pair[0].length > 0 && pair[0].length <= MAX_YEARS, pair[1]);
  });
  needList(data.flow.bought, 'flow.bought', isCount, data.flow.years.length);
  needList(data.flow.removed, 'flow.removed', isCount, data.flow.years.length);
  need(isCount(data.drunk.total), 'drunk.total');
  needSeries(data.drunk.types, 'drunk.types', data.drunk.years.length);
  needList(data.drunk.months, 'drunk.months', Array.isArray, data.drunk.years.length);
  data.drunk.months.forEach(function(row) { needList(row, 'drunk.months', isCount, 12); });

  needObject(data.windows, 'windows');
  needList(data.windows.labels, 'windows.labels', function(label) { return typeof label === 'string'; });
  need(data.windows.labels.length > 0, 'windows.labels');
  needList(data.windows.bottles, 'windows.bottles', isCount, data.windows.labels.length);
  needSeries(data.windows.types, 'windows.types', data.windows.labels.length);
}

// ---- Dates and numbers ----
// A day is UTC midnight, so the time zone of the browser cannot move it.

function dayTime(iso) {
  return Date.parse(iso + 'T00:00:00Z');
}

function yearOf(iso) {
  return Number(iso.slice(0, 4));
}

function monthName(iso) {
  return MONTH_NAMES[Number(iso.slice(5, 7)) - 1];
}

function shortMonth(iso) {
  return monthName(iso).slice(0, 3) + ' ' + yearOf(iso);
}

function shortDay(iso) {
  return Number(iso.slice(8)) + ' ' + shortMonth(iso);
}

function formatCount(value) {
  return value.toLocaleString('en-US');
}

function bottleText(count) {
  return formatCount(count) + (count === 1 ? ' bottle' : ' bottles');
}

// The largest value, but 1 or more, so it is safe as a divisor.
function scaleMax(values) {
  return Math.max(1, ...values);
}

function totals(series, length) {
  return Array.from({ length: length }, function(_, i) {
    return series.reduce(function(sum, item) { return sum + item.values[i]; }, 0);
  });
}

// ---- Shared markup ----

function typeColor(name) {
  return TYPE_COLORS.get(name) || OTHER_COLOR;
}

// The colors follow the order of data.regions, so a color is one region in all charts.
function regionColors(regions) {
  const named = regions.filter(function(r) { return r.name !== 'Other'; });
  const colors = new Map(named.map(function(r, i) { return [r.name, REGION_COLORS[i]]; }));
  return function(name) { return colors.get(name) || OTHER_COLOR; };
}

function dot(color) {
  return '<i style="background:' + color + '"></i>';
}

// items is a list of [label, color, optional count].
function legendHtml(items) {
  return '<div class="legend">' + items.map(function(item) {
    const count = item.length > 2 ? ' <b>' + formatCount(item[2]) + '</b>' : '';
    return '<span>' + dot(item[1]) + escapeHtml(item[0]) + count + '</span>';
  }).join('') + '</div>';
}

function typeLegend(items) {
  return legendHtml(items.map(function(item) { return [item.name, typeColor(item.name)]; }));
}

function tableHtml(head, rows) {
  function cells(tag, values) {
    return '<tr>' + values.map(function(value) {
      return '<' + tag + '>' + escapeHtml(value) + '</' + tag + '>';
    }).join('') + '</tr>';
  }
  return '<details><summary>Table</summary><div class="scroll"><table>' + cells('th', head) +
    rows.map(function(row) { return cells('td', row); }).join('') + '</table></div></details>';
}

function countHtml(value, prefix) {
  const pre = prefix || '';
  return '<b class="count" data-n="' + value + '" data-pre="' + pre + '">' + pre + formatCount(value) + '</b>';
}

function svgHtml(width, height, label, body) {
  return '<svg viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="' + escapeHtml(label) + '">' +
    body + '</svg>';
}

// A chart with text. On a small screen it is wider than its card, and this box scrolls.
// latest: time runs to the right, so the box starts at the right end.
function chartHtml(width, height, label, body, latest) {
  return '<div class="chart"' + (latest ? ' data-latest' : '') +
    ' role="group" tabindex="0" aria-label="' + escapeHtml(label) + '">' +
    svgHtml(width, height, label, body) + '</div>';
}

function svgText(cls, x, y, text, anchor) {
  return '<text class="' + cls + '" x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" text-anchor="' +
    (anchor || 'middle') + '">' + escapeHtml(text) + '</text>';
}

function tipAttr(text) {
  return ' data-tip="' + escapeHtml(text) + '"';
}

function delay(ms) {
  return ' style="--d:' + Math.round(ms) + 'ms"';
}

// title is HTML. The caller escapes the data in it.
function sectionHtml(kicker, title, body, note, share) {
  return '<section class="reveal" style="--g:' + share + '"><div class="kicker">' + kicker + '</div><h2>' + title +
    '</h2>' + body + (note ? '<p class="chart-note">' + escapeHtml(note) + '</p>' : '') + '</section>';
}

// ---- Charts ----

function statsHtml(stats, year) {
  function stat(number, label, detail) {
    return '<div>' + number + '<span>' + label + '</span>' +
      (detail ? '<small>' + escapeHtml(detail) + '</small>' : '') + '</div>';
  }
  return stat(countHtml(stats.bottles), 'bottles', 'includes ' + formatCount(stats.pending) + ' pending') +
    stat(countHtml(stats.value, '$'), 'estimated value',
      'CellarTracker, ' + formatCount(stats.valued) + ' of ' + bottleText(stats.bottles)) +
    stat(countHtml(stats.drunk_12m), 'drunk in 12 months') +
    stat(countHtml(stats.due_soon), 'due soon', 'window ends ' + (year + 1) + '–' + (year + 2));
}

// One bottle shape for each bottle. In a very large cellar, one shape is more bottles.
function rackHtml(types, bottles) {
  const columns = 27;
  const total = types.reduce(function(sum, type) { return sum + type.bottles; }, 0);
  const each = Math.max(1, Math.ceil(total / MAX_RACK));
  const shapes = [];
  types.forEach(function(type) {
    const shape = '" d="' + BOTTLE_PATH + '" fill="' + typeColor(type.name) + '"' +
      tipAttr(type.name + ': ' + bottleText(type.bottles)) + '/></g>';
    for (let n = Math.ceil(type.bottles / each); n > 0; n--) shapes.push(shape);
  });
  const pause = Math.min(9, 3000 / Math.max(1, shapes.length));
  const body = shapes.map(function(shape, i) {
    return '<g transform="translate(' + (i % columns * 22 + 4) + ',' + (Math.floor(i / columns) * 44 + 2) +
      ')"><path class="drop" style="--d:' + Math.round(i * pause) + 'ms' + shape;
  }).join('');
  const rows = Math.max(1, Math.ceil(shapes.length / columns));
  return svgHtml(columns * 22, rows * 44, bottleText(bottles) + ' by type', body) + typeLegend(types) +
    (each > 1 ? '<p class="chart-note">One shape is ' + bottleText(each) + '.</p>' : '');
}

function grapeHtml(grape, bottles) {
  const top = 140 - 130 * grape.share / 100;
  return '<section class="reveal grape" style="--g:.8">' +
    '<svg class="glass" viewBox="0 0 200 250" role="img" aria-label="' + escapeHtml(grape.share + '% ' + grape.name) +
    '"><clipPath id="insights-bowl"><path d="' + BOWL_PATH + '"/></clipPath>' +
    '<g clip-path="url(#insights-bowl)"><g class="fill"><path class="wave" fill="#8b3a3a" d="M-200 ' + top +
    ' q50 -10 100 0 t100 0 t100 0 t100 0 t100 0 V160 H-200Z"/></g></g>' +
    '<path class="line" d="' + BOWL_PATH + '"/><path class="line" d="M100 140V232M55 236H145"/></svg>' +
    '<div class="kicker">Your grape</div><h2>' + countHtml(grape.share) + '% ' + escapeHtml(grape.name) + '</h2>' +
    '<p>' + formatCount(grape.bottles) + ' of ' + bottleText(bottles) + '.</p></section>';
}

// The x of a day. A history of one day is in the center.
function timeScale(dates, left, right) {
  const first = dayTime(dates[0]);
  const span = dayTime(dates[dates.length - 1]) - first;
  return function(time) {
    return span ? left + (time - first) / span * (right - left) : (left + right) / 2;
  };
}

// Labels at the first of January. minX keeps them off a label at the left end.
function yearLabels(dates, x, y, minX) {
  const first = yearOf(dates[0]);
  const last = yearOf(dates[dates.length - 1]);
  const step = Math.ceil((last - first) / 12);
  let html = '';
  for (let year = first + 1; year <= last; year += step) {
    const at = x(dayTime(String(year).padStart(4, '0') + '-01-01'));
    if (at >= minX) html += svgText('ax', at, y, year);
  }
  return html;
}

function lifeHtml(history) {
  const width = 660;
  const height = 270;
  const floor = height - 30;
  const dates = history.dates;
  const held = history.bottles;
  const last = dates.length - 1;
  const peak = held.indexOf(Math.max(...held));
  const top = scaleMax(held);
  const scale = timeScale(dates, 30, width - 30);
  const xs = dates.map(function(day) { return scale(dayTime(day)); });
  const ys = held.map(function(count) { return floor - count / top * (height - 80); });
  const line = xs.map(function(x, i) { return x.toFixed(1) + ' ' + ys[i].toFixed(1); }).join('L');
  const pause = Math.min(30, 1500 / dates.length);

  let body = '<path class="area" d="M' + xs[0].toFixed(1) + ' ' + floor + 'L' + line + 'L' + xs[last].toFixed(1) +
    ' ' + floor + 'Z"/><path class="draw" pathLength="1" d="M' + line + '"/>';
  dates.forEach(function(day, i) {
    body += '<circle class="point pop"' + delay(200 + i * pause) + ' cx="' + xs[i].toFixed(1) + '" cy="' +
      ys[i].toFixed(1) + '" r="3"' + tipAttr(shortDay(day) + ': ' + bottleText(held[i])) + '/>';
  });
  body += yearLabels(dates, scale, height - 10, 100);
  body += svgText('ax', last ? 30 : xs[0], height - 10, shortMonth(dates[0]), last ? 'start' : 'middle');

  function note(i, label, anchor, above) {
    // A low point has its label above, because the axis labels are below it.
    const y = ys[i] + (above || ys[i] + 24 > floor ? -14 : 24);
    return '<g class="pop"' + delay(1800) + '>' +
      svgText('note', xs[i], y, label + ' ' + formatCount(held[i]), anchor) + '</g>';
  }
  if (last) {
    body += note(0, 'Start', 'start', false);
    if (held[peak]) body += note(peak, 'Peak', 'middle', true);
  }
  body += note(last, 'Today', last ? 'end' : 'middle', false);

  return chartHtml(width, height, 'Bottles held each month since ' + monthName(dates[0]) + ' ' + yearOf(dates[0]), body, true) +
    tableHtml(['Date', 'Held'], dates.map(function(day, i) { return [shortDay(day), held[i]]; }));
}

// Stacked areas, with one point for each date.
function stackHtml(dates, series, color, label) {
  const width = 540;
  const height = 250;
  const top = scaleMax(totals(series, dates.length));
  const scale = timeScale(dates, 8, width - 8);
  const xs = dates.map(function(day) { return scale(dayTime(day)); });
  const last = dates.length - 1;
  function points(counts) {
    return counts.map(function(count, i) {
      return xs[i].toFixed(1) + ' ' + (height - 24 - count / top * (height - 40)).toFixed(1);
    });
  }

  let base = dates.map(function() { return 0; });
  let body = '<g class="wipe">';
  series.forEach(function(item) {
    const up = base.map(function(count, i) { return count + item.values[i]; });
    body += '<path d="M' + points(up).concat(points(base).reverse()).join('L') + 'Z" fill="' + color(item.name) +
      '" stroke="#fff" stroke-width="1"/>';
    base = up;
  });
  body += '</g>';
  const step = (width - 16) / Math.max(1, last);
  dates.forEach(function(day, i) {
    const tip = shortMonth(day) + ': ' + series.map(function(item) {
      return item.name + ' ' + formatCount(item.values[i]);
    }).join(', ');
    body += '<rect class="hit" x="' + (xs[i] - step / 2).toFixed(1) + '" y="16" width="' + step.toFixed(1) +
      '" height="' + (height - 40) + '"' + tipAttr(tip) + '/>';
  });
  body += yearLabels(dates, scale, height - 6, 0);

  return legendHtml(series.map(function(item) { return [item.name, color(item.name), item.values[last]]; })) +
    chartHtml(width, height, label + ' held each month', body, true) +
    tableHtml(['Date'].concat(series.map(function(item) { return item.name; })), dates.map(function(day, i) {
      return [shortDay(day)].concat(series.map(function(item) { return item.values[i]; }));
    }));
}

// The columns of a chart with one column for each year. With many years, only some
// columns have a label, and the table has all the numbers.
function yearColumns(years, width) {
  const size = (width - 20) / years.length;
  const labelStep = Math.ceil(years.length / 14);
  return years.map(function(year, i) {
    const left = 10 + i * size;
    return {
      bar: ' x="' + (left + size * 0.28).toFixed(2) + '" width="' + (size * 0.44).toFixed(2) + '"',
      center: left + size / 2,
      labeled: i % labelStep === 0,
      delay: delay(Math.min(60, 1500 / years.length) * i)
    };
  });
}

function flowHtml(flow) {
  const width = 540;
  const middle = 170;
  const unit = 140 / scaleMax(flow.bought.concat(flow.removed));
  const body = yearColumns(flow.years, width).map(function(column, i) {
    const year = flow.years[i];
    const bought = flow.bought[i];
    const removed = flow.removed[i];
    let html = '';
    function bar(cls, y, count, color, word, labelY) {
      if (!count) return;
      html += '<rect class="' + cls + '"' + column.bar + column.delay + ' y="' + y.toFixed(1) + '" height="' +
        (count * unit).toFixed(1) + '" rx="3" fill="' + color + '"' +
        tipAttr(year + ': ' + formatCount(count) + ' ' + word) + '/>';
      if (column.labeled) html += svgText('val', column.center, labelY, formatCount(count));
    }
    const top = middle - 1 - bought * unit;
    bar('grow', top, bought, BOUGHT_COLOR, 'bought', top - 4);
    bar('growd', middle + 19, removed, REMOVED_COLOR, 'removed', middle + 31 + removed * unit);
    return html + (column.labeled ? svgText('ax', column.center, middle + 13, year) : '');
  }).join('');
  return legendHtml([['Bought', BOUGHT_COLOR], ['Removed', REMOVED_COLOR]]) +
    chartHtml(width, 345, 'Bottles bought and removed by year', body, true) +
    tableHtml(['Year', 'Bought', 'Removed'], flow.years.map(function(year, i) {
      return [year, flow.bought[i], flow.removed[i]];
    }));
}

function drunkHtml(drunk) {
  const width = 540;
  const sums = totals(drunk.types, drunk.years.length);
  const unit = 230 / scaleMax(sums);
  const body = yearColumns(drunk.years, width).map(function(column, i) {
    const year = drunk.years[i];
    let base = 260;
    let bars = '';
    drunk.types.forEach(function(type) {
      const count = type.values[i];
      if (!count) return;
      base -= count * unit;
      bars += '<rect' + column.bar + ' y="' + base.toFixed(1) + '" height="' +
        Math.max(count * unit - 2, 1).toFixed(1) + '" rx="2" fill="' + typeColor(type.name) + '"' +
        tipAttr(year + ' ' + type.name + ': ' + formatCount(count)) + '/>';
    });
    if (sums[i] && column.labeled) bars += svgText('val', column.center, base - 5, formatCount(sums[i]));
    return '<g class="grow"' + column.delay + '>' + bars + '</g>' +
      (column.labeled ? svgText('ax', column.center, 278, year) : '');
  }).join('');
  return typeLegend(drunk.types) + chartHtml(width, 290, 'Bottles drunk by type and year', body, true) +
    tableHtml(['Year'].concat(drunk.types.map(function(type) { return type.name; })), drunk.years.map(function(year, i) {
      return [year].concat(drunk.types.map(function(type) { return type.values[i]; }));
    }));
}

// The area of a circle shows the count.
function seasonsHtml(drunk) {
  const months = MONTH_NAMES.map(function(name) { return name.slice(0, 3); });
  const top = scaleMax(drunk.months.map(function(row) { return Math.max(...row); }));
  const pause = Math.min(18, 1500 / (drunk.years.length * 12));
  function centerX(month) { return 64 + month * 49; }

  let body = months.map(function(name, m) { return svgText('ax', centerX(m), 14, name); }).join('');
  drunk.years.forEach(function(year, r) {
    const y = 44 + r * 46;
    body += svgText('ax', 4, y + 4, year, 'start');
    drunk.months[r].forEach(function(count, m) {
      if (!count) return;
      const radius = 22 * Math.sqrt(count / top);
      body += '<circle class="pop"' + delay((r * 12 + m) * pause) + ' cx="' + centerX(m) + '" cy="' + y + '" r="' +
        radius.toFixed(1) + '" fill="#8b3a3a" fill-opacity=".8"' +
        tipAttr(months[m] + ' ' + year + ': ' + formatCount(count)) + '/>';
      if (radius > 9) body += svgText('inb', centerX(m), y + 4, formatCount(count));
    });
  });
  return chartHtml(624, 34 + drunk.years.length * 46, 'Bottles drunk by month', body) +
    tableHtml(['Year'].concat(months), drunk.years.map(function(year, r) { return [year].concat(drunk.months[r]); }));
}

// The number of bottles that one dot shows. It is 1 unless one column holds more
// than MAX_DOTS bottles.
function bottlesPerDot(windows) {
  return Math.ceil(scaleMax(totals(windows.types, windows.labels.length)) / MAX_DOTS);
}

function windowsHtml(windows, types) {
  const width = 660;
  const perRow = 3;
  const step = 12;
  const each = bottlesPerDot(windows);
  const columns = windows.labels.map(function(label, i) {
    const dots = [];
    windows.types.forEach(function(type) {
      for (let n = Math.ceil(type.values[i] / each); n > 0; n--) dots.push(typeColor(type.name));
    });
    return dots;
  });
  const tallest = Math.max(...columns.map(function(dots) { return Math.ceil(dots.length / perRow); }));
  const height = tallest * step + 60;
  const size = width / columns.length;

  const body = columns.map(function(dots, j) {
    const center = j * size + size / 2;
    const tip = tipAttr(windows.labels[j] + ': ' + bottleText(windows.bottles[j]));
    const pause = Math.min(25, 1500 / Math.max(1, dots.length));
    return dots.map(function(color, n) {
      return '<circle class="drop"' + delay(j * 90 + n * pause) + ' cx="' +
        (center + (n % perRow - 1) * step).toFixed(1) + '" cy="' + (height - 32 - Math.floor(n / perRow) * step) +
        '" r="5" fill="' + color + '"' + tip + '/>';
    }).join('') +
      svgText('val', center, height - 38 - Math.ceil(dots.length / perRow) * step, formatCount(windows.bottles[j])) +
      svgText('ax', center, height - 8, windows.labels[j]);
  }).join('');
  return typeLegend(types) + chartHtml(width, height, 'Bottles by last year of drinking window', body) +
    tableHtml(['Window ends', 'Bottles'], windows.labels.map(function(label, i) { return [label, windows.bottles[i]]; }));
}

function regionsHtml(regions, color, bottles) {
  const total = Math.max(1, regions.reduce(function(sum, region) { return sum + region.bottles; }, 0));
  let at = 0;
  const segments = regions.map(function(region, i) {
    if (!region.bottles) return '';
    const share = region.bottles / total * 100;
    const html = '<circle class="seg" style="--p:' + Math.max(share - 0.6, 0.4).toFixed(2) + ';--d:' + i * 250 +
      'ms" cx="21" cy="21" r="15.915" stroke="' + color(region.name) + '" stroke-dashoffset="' + (25 - at).toFixed(2) +
      '"' + tipAttr(region.name + ': ' + formatCount(region.bottles)) + '/>';
    at += share;
    return html;
  }).join('');
  return '<div class="donutwrap"><svg class="donut" viewBox="0 0 42 42" role="img" aria-label="Regions">' + segments +
    '<text x="21" y="23" text-anchor="middle">' + formatCount(bottles) + '</text></svg><ul>' +
    regions.map(function(region) {
      return '<li>' + dot(color(region.name)) + escapeHtml(region.name) + ' <b>' + formatCount(region.bottles) + '</b></li>';
    }).join('') + '</ul></div>';
}

function producersHtml(producers) {
  const top = scaleMax(producers.map(function(producer) { return producer.bottles; }));
  return producers.map(function(producer, i) {
    return '<div class="prow"><span>' + escapeHtml(producer.name) + '</span><div><i style="--w:' +
      (producer.bottles / top * 100).toFixed(1) + '%;--d:' + Math.min(i, 9) * 120 + 'ms"></i></div><b>' +
      formatCount(producer.bottles) + '</b></div>';
  }).join('');
}

// ---- Page ----

function chartsHtml(data) {
  const history = data.history;
  const held = history.bottles;
  const bottles = data.stats.bottles;
  const color = regionColors(data.regions);
  const start = monthName(data.start) + ' ' + yearOf(data.start);
  // With opening stock, the counts begin after the start date. Without it, the
  // first purchases count too.
  const counted = data.opening > 0 ? 'after the start of ' : 'from ';
  const partYear = data.start.endsWith('-01-01') ? '' : ' ' + yearOf(data.start) + ' is a part year.';
  const lifeTitle = held.length > 1
    ? 'From ' + bottleText(held[0]) + ' to ' + formatCount(held[held.length - 1])
    : bottleText(held[0]);
  const each = bottlesPerDot(data.windows);
  const monthEnds = 'Bottles held at each month end.';

  function row(cards) { return '<div class="row">' + cards.join('') + '</div>'; }
  return row([
    sectionHtml('The life of the cellar', lifeTitle, lifeHtml(history),
      'Bottles held since ' + start + ', pending included.', 2),
    grapeHtml(data.grape, bottles)
  ]) + row([
    sectionHtml('Over time', 'Red, white and more',
      stackHtml(history.dates, history.types, typeColor, 'Bottles by type'), monthEnds, 1),
    sectionHtml('Over time', 'Where they come from',
      stackHtml(history.dates, history.regions, color, 'Bottles by region'), monthEnds, 1)
  ]) + row([
    sectionHtml('Looking ahead', 'When to drink them', windowsHtml(data.windows, data.types),
      'One dot is ' + (each > 1 ? bottleText(each) : 'one bottle') + ', at the last year of its drinking window.', 1.6),
    sectionHtml('Where it is from', 'Regions', regionsHtml(data.regions, color, bottles), '', 0.9)
  ]) + row([
    sectionHtml('In and out', 'What came in, what went out', flowHtml(data.flow),
      'Counted ' + counted + start + '.' + partYear, 1),
    sectionHtml('What you drank',
      countHtml(data.drunk.total) + (data.drunk.total === 1 ? ' bottle' : ' bottles') + ' since ' + start,
      drunkHtml(data.drunk), 'Drunk at home, at a restaurant or with friends.', 1.15)
  ]) + row([
    sectionHtml('Who made it', 'Top producers', producersHtml(data.producers), '', 0.8),
    sectionHtml('Seasons', 'When the corks come out', seasonsHtml(data.drunk), 'A larger circle is more bottles.', 1.4)
  ]);
}

function renderInsights(data) {
  checkInsights(data);
  // All the markup is ready before the first write, so an error leaves no half page.
  const stats = statsHtml(data.stats, yearOf(data.today));
  const rack = rackHtml(data.types, data.stats.bottles);
  const charts = chartsHtml(data);

  document.getElementById('insights-date').textContent =
    'Your wine, ' + Number(data.today.slice(8)) + ' ' + monthName(data.today) + ' ' + yearOf(data.today);
  document.getElementById('insights-stats').innerHTML = stats;
  document.getElementById('insights-rack').innerHTML = rack;
  document.getElementById('insights-charts').innerHTML = charts;
  showMessage('');
  // Only a box that is on the page has a width.
  document.querySelectorAll('.chart[data-latest]').forEach(function(box) { box.scrollLeft = box.scrollWidth; });
}

// ---- Tooltip and motion ----

function setUpTooltip() {
  const page = document.getElementById('insights');
  const tip = document.getElementById('insights-tip');
  page.addEventListener('pointermove', function(event) {
    const mark = event.target.closest('[data-tip]');
    tip.style.display = mark ? 'block' : 'none';
    if (!mark) return;
    tip.textContent = mark.getAttribute('data-tip');
    tip.style.left = Math.max(0, Math.min(event.clientX + 12, window.innerWidth - (tip.offsetWidth || 0) - 8)) + 'px';
    tip.style.top = event.clientY + 12 + 'px';
  });
  page.addEventListener('pointerleave', function() { tip.style.display = 'none'; });
}

function countUp(el) {
  const value = Number(el.getAttribute('data-n'));
  const prefix = el.getAttribute('data-pre');
  const start = performance.now();
  let done = false;
  function show(number) { el.textContent = prefix + formatCount(number); }
  // Frames can stop in a hidden tab, so a timer sets the true value.
  setTimeout(function() { done = true; show(value); }, 1600);
  function step(now) {
    if (done) return;
    const part = Math.max(0, Math.min((now - start) / 1400, 1));
    show(Math.round(value * (1 - Math.pow(1 - part, 3))));
    if (part < 1) requestAnimationFrame(step);
  }
  step(start);
}

// Without this call, the page shows all its final values.
function setUpMotion() {
  if (typeof matchMedia !== 'function' || typeof IntersectionObserver !== 'function') return;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const seen = new IntersectionObserver(function(entries) {
    entries.forEach(function(entry) {
      if (!entry.isIntersecting) return;
      seen.unobserve(entry.target);
      entry.target.className += ' on';
      entry.target.querySelectorAll('.count').forEach(countUp);
    });
  }, { threshold: 0.05 });
  document.querySelectorAll('.reveal').forEach(function(el) { seen.observe(el); });
  document.getElementById('insights').className += ' motion';
}

// The charts do not need plan.json, so a bad plan does not stop them. loadPage() still fills the header.
loadPage().catch(function(e) { console.warn('plan.json: ' + e); });
fetchJson('insights.json').then(function(file) {
  if (file.data && file.data.empty === true) {
    showMessage(INSIGHTS_NO_DATA);
    return;
  }
  renderInsights(file.data);
  setUpTooltip();
  setUpMotion();
}).catch(function(e) {
  // The publish step of the sync removes the file when it cannot make it.
  if (e.status === 404) {
    showMessage(INSIGHTS_NO_DATA);
    return;
  }
  showMessage(INSIGHTS_FAILED);
  console.error('insights.json: load or render failed', e);
});
