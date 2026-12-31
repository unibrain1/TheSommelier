"""Run the scripts of a site page in node, with a small fake browser.

page_scripts() gives the scripts of a page in page order. run_page() parses the HTML of
the page into a fake DOM, runs the scripts in a node vm context and then runs a scenario.

The fake DOM parses each innerHTML write, as a browser does. So markup that a page forgets
to escape becomes an element that a test can find. The parser and the selectors support
only what the pages use. Some other input throws an error, but not all of it. So do not
trust a count of 0 from a new kind of selector. The fake DOM is not complete. A member
that it does not have is undefined, so its use does not always fail a test.

A scenario is the body of an async JS function. It gets `page` and returns a JSON value:

  page.texts(selector)   the text of each element that matches
  page.count(selector)   the number of elements that match
  page.attrs(selector)   the attributes of each element that matches
  page.html(selector)    the inner HTML of the first element that matches
  page.click(selector)   a click on the one element that matches
  page.check(selector, index, on)  a change of a checkbox
  page.warnings, page.errors       the console output
  page.fetched           the [url, cache mode] of each fetch
  page.scrolled          the ids of the elements that got scrollIntoView()

run_page(browser=...) adds the browser members that only a page with motion or a
tooltip needs. Without it, the scripts do not see them. The keys, all optional:
  media     False removes matchMedia
  observer  False removes IntersectionObserver
  reduce    the answer of matchMedia('(prefers-reduced-motion: reduce)')
  width     window.innerWidth, 1000 by default
The clock of performance.now(), setTimeout() and requestAnimationFrame() moves only
with page.advance(). With `browser`, the scenario also has:

  page.observed()                 the className of each element that is observed now
  page.intersect(on, index)       reports one observed element, or all without index
  page.advance(ms, {frames, timers})  moves the clock, then runs frames and due timers
  page.pending()                  { frames, timers }, the number of each that waits
  page.move(selector, index, x, y)    a pointermove on an element
  page.leave(selector)            a pointerleave on the first element that matches
  page.style(selector)            the el.style values that a script wrote
  page.queries                    the media queries that the page asked for
"""

import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

SITE = Path(__file__).resolve().parent.parent / "site"

SCRIPT = re.compile(r"<script([^>]*)>(.*?)</script[^>]*>", re.S | re.I)
SCRIPT_SRC = re.compile(r'\ssrc="([^"]+)"')

_JS = r"""
const vm = require('vm');
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));

const VOID = new Set(['area', 'br', 'hr', 'img', 'input', 'link', 'meta']);
const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', nbsp: '\u00a0', middot: '\u00b7',
  larr: '\u2190', rarr: '\u2192', mdash: '\u2014' };

function decode(text) {
  return text.replace(/&(#\d+|\w+);/g, (all, name) => {
    if (name[0] === '#') return String.fromCodePoint(Number(name.slice(1)));
    if (!(name in ENTITIES)) throw new Error('harness: unknown entity ' + all);
    return ENTITIES[name];
  });
}
const encodeText = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const encodeAttr = (s) => s.replace(/&/g, '&amp;').replace(/"/g, '&quot;');

class TextNode {
  constructor(data) { this.data = data; }
  get textContent() { return this.data; }
  get outerHTML() { return encodeText(this.data); }
}

const scrolled = [];
const badWrites = [];
class Element {
  constructor(tag) {
    this.tag = tag; this.attributes = new Map(); this.childNodes = [];
    this.parentNode = null; this.listeners = {};
  }
  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  flag(name, on) { if (on) this.attributes.set(name, ''); else this.attributes.delete(name); }
  get id() { return this.getAttribute('id') || ''; }
  get className() { return this.getAttribute('class') || ''; }
  set className(value) { this.setAttribute('class', value); }
  get hidden() { return this.attributes.has('hidden'); }
  set hidden(on) { this.flag('hidden', on); }
  get open() { return this.attributes.has('open'); }
  set open(on) { this.flag('open', on); }
  get checked() { return this.attributes.has('checked'); }
  set checked(on) { this.flag('checked', on); }
  get dataset() {
    const data = {};
    for (const [name, value] of this.attributes) {
      if (name.startsWith('data-')) data[name.slice(5)] = value;
    }
    return data;
  }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(''); }
  set textContent(value) {
    const text = value === null ? '' : String(value);
    this.childNodes = text ? [new TextNode(text)] : [];
  }
  get innerHTML() { return this.childNodes.map((n) => n.outerHTML).join(''); }
  set innerHTML(html) {
    this.childNodes = [];
    // The page can catch this error, so it is also kept for the end of the run.
    try { parse(String(html), this); } catch (e) { badWrites.push(e); throw e; }
  }
  get outerHTML() {
    const attrs = [...this.attributes].map(([n, v]) => ' ' + n + '="' + encodeAttr(v) + '"').join('');
    return '<' + this.tag + attrs + '>' + (VOID.has(this.tag) ? '' : this.innerHTML + '</' + this.tag + '>');
  }
  get style() { return (this.styles = this.styles || {}); }
  closest(selector) {
    for (let up = this; up; up = up.parentNode) {
      if (matches(up, selector)) return up;
    }
    return null;
  }
  appendChild(child) { child.parentNode = this; this.childNodes.push(child); return child; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  scrollIntoView() { scrolled.push(this.id); }
  // The fake DOM has no layout. One fixed width shows that a page read it.
  get scrollWidth() { return 1000; }
  // As in a browser, an element that is not shown has no width.
  get offsetWidth() { return this.style.display === 'block' ? 100 : 0; }
  querySelectorAll(selector) {
    const found = [];
    const walk = (el) => el.childNodes.forEach((child) => {
      if (!(child instanceof Element)) return;
      if (matches(child, selector)) found.push(child);
      walk(child);
    });
    walk(this);
    return found;
  }
}

// A selector is tag, #id, .class and [attr="value"] parts, with spaces for descendants.
const PART = /^(?:([a-z][\w-]*)|#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:="([^"]*)")?\])/;
function matchesOne(el, simple) {
  let rest = simple;
  while (rest) {
    const m = PART.exec(rest);
    if (!m) throw new Error('harness: unknown selector ' + simple);
    const [all, tag, id, cls, attr, value] = m;
    if (tag && el.tag !== tag) return false;
    if (id && el.id !== id) return false;
    if (cls && !el.className.split(/\s+/).includes(cls)) return false;
    if (attr && !(value === undefined ? el.attributes.has(attr) : el.getAttribute(attr) === value)) return false;
    rest = rest.slice(all.length);
  }
  return true;
}
function matches(el, selector) {
  const parts = selector.trim().split(/\s+/);
  if (!matchesOne(el, parts.pop())) return false;
  let up = el.parentNode;
  while (parts.length && up) {
    if (matchesOne(up, parts[parts.length - 1])) parts.pop();
    up = up.parentNode;
  }
  return !parts.length;
}

const TAG = /^<([a-zA-Z][^\s\/>]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/;
const ATTR = /([^\s=\/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+)))?/g;
function parse(html, root) {
  let top = root;
  let rest = html;
  while (rest) {
    let m;
    if ((m = /^(?:<!--[\s\S]*?-->|<![^>]*>)/.exec(rest))) {
      rest = rest.slice(m[0].length);
    } else if ((m = /^<\/([a-zA-Z][\w-]*)\s*>/.exec(rest))) {
      const tag = m[1].toLowerCase();
      if (top === root || top.tag !== tag) throw new Error('harness: unexpected ' + m[0]);
      top = top.parentNode;
      rest = rest.slice(m[0].length);
    } else if ((m = TAG.exec(rest))) {
      const el = new Element(m[1].toLowerCase());
      const closed = /\/$/.test(m[2]);
      for (const a of m[2].replace(/\/$/, '').matchAll(ATTR)) {
        el.setAttribute(a[1].toLowerCase(), decode(a[2] ?? a[3] ?? a[4] ?? ''));
      }
      top.appendChild(el);
      rest = rest.slice(m[0].length);
      if (el.tag === 'script' || el.tag === 'style') {
        rest = rest.slice(rest.search(new RegExp('</' + el.tag, 'i')));
        top = el;
      } else if (!closed && !VOID.has(el.tag)) {
        top = el;
      }
    } else {
      if (/^<[a-zA-Z\/]/.test(rest)) throw new Error('harness: bad markup ' + rest.slice(0, 60));
      const text = /^<?[^<]*/.exec(rest)[0];
      top.appendChild(new TextNode(decode(text)));
      rest = rest.slice(text.length);
    }
  }
  if (top !== root) throw new Error('harness: no end tag for ' + top.tag);
}

const root = new Element('#document');
parse(input.html, root);

const show = (args) => args.map(String).join(" ");
const warnings = [];
const errors = [];
const fetched = [];

function fakeFetch(url, options) {
  fetched.push([url, options && options.cache]);
  const file = input.files[url];
  if (file === undefined) return Promise.resolve({ ok: false, status: 404, headers: { get: () => null } });
  if (file.reject) return Promise.reject(new TypeError('Failed to fetch'));
  const status = file.status || 200;
  return Promise.resolve({
    ok: status < 400,
    status,
    headers: { get: (name) => (name === 'Last-Modified' ? file.modified || null : null) },
    json: async () => JSON.parse(file.body),
  });
}

const context = vm.createContext({
  document: {
    getElementById: (id) => root.querySelectorAll('#' + id)[0] || null,
    querySelectorAll: (selector) => root.querySelectorAll(selector),
  },
  fetch: fakeFetch,
  location: { hash: input.hash },
  console: {
    warn: (...args) => warnings.push(show(args)),
    error: (...args) => errors.push(show(args)),
  },
});
vm.runInContext(`{
  const RealDate = Date;
  Date = class extends RealDate {
    constructor(...args) { if (args.length) super(...args); else super(${input.now}); }
    static now() { return ${input.now}; }
  };
}`, context);

function fire(el, type, extra) {
  for (let up = el; up; up = up.parentNode) {
    (up.listeners[type] || []).forEach((fn) => fn({ type, target: el, ...extra }));
  }
}
function one(selector) {
  const found = root.querySelectorAll(selector);
  if (found.length !== 1) throw new Error('harness: ' + found.length + ' elements match ' + selector);
  return found[0];
}
const page = {
  warnings, errors, fetched, scrolled,
  texts: (selector) => root.querySelectorAll(selector).map((el) => el.textContent.replace(/\s+/g, ' ').trim()),
  count: (selector) => root.querySelectorAll(selector).length,
  scrolls: (selector) => root.querySelectorAll(selector).map((el) => el.scrollLeft || 0),
  attrs: (selector) => root.querySelectorAll(selector).map((el) => Object.fromEntries(el.attributes)),
  html: (selector) => root.querySelectorAll(selector)[0].innerHTML,
  click: (selector) => fire(one(selector), 'click'),
  check(selector, index, on) {
    const box = root.querySelectorAll(selector)[index];
    box.checked = on;
    fire(box, 'change');
  },
};

function addBrowser(options) {
  let clock = 0;
  let frames = [];
  let timers = [];
  const observers = [];
  const queries = [];
  context.window = { innerWidth: options.width ?? 1000 };
  context.performance = { now: () => clock };
  context.requestAnimationFrame = (fn) => { frames.push(fn); };
  context.setTimeout = (fn, ms) => { timers.push({ at: clock + ms, fn }); };
  if (options.media !== false) {
    context.matchMedia = (query) => {
      queries.push(query);
      return { matches: !!options.reduce && query === '(prefers-reduced-motion: reduce)' };
    };
  }
  if (options.observer !== false) {
    context.IntersectionObserver = class {
      constructor(callback) { this.callback = callback; this.targets = []; observers.push(this); }
      observe(el) { this.targets.push(el); }
      unobserve(el) { this.targets = this.targets.filter((t) => t !== el); }
    };
  }
  Object.assign(page, {
    queries,
    observed: () => observers.flatMap((o) => o.targets.map((el) => el.className)),
    intersect(on, index) {
      for (const o of observers) {
        const targets = index === undefined ? [...o.targets] : [o.targets[index]];
        o.callback(targets.map((target) => ({ target, isIntersecting: on })));
      }
    },
    advance(ms, run = {}) {
      clock += ms;
      if (run.frames !== false) frames.splice(0).forEach((fn) => fn(clock));
      if (run.timers !== false) {
        const due = timers.filter((t) => t.at <= clock);
        timers = timers.filter((t) => t.at > clock);
        due.forEach((t) => t.fn());
      }
    },
    pending: () => ({ frames: frames.length, timers: timers.length }),
    move(selector, index, x, y) {
      fire(root.querySelectorAll(selector)[index], 'pointermove', { clientX: x, clientY: y });
    },
    leave: (selector) => fire(root.querySelectorAll(selector)[0], 'pointerleave'),
    style: (selector) => ({ ...root.querySelectorAll(selector)[0].style }),
  });
}

(async () => {
  if (input.browser) addBrowser(input.browser);
  input.scripts.forEach((script) => vm.runInContext(script, context));
  await new Promise((resolve) => setTimeout(resolve, 10));
  const AsyncFunction = (async () => {}).constructor;
  const out = await new AsyncFunction('page', input.scenario)(page);
  if (badWrites.length) throw badWrites[0];
  process.stdout.write(JSON.stringify(out === undefined ? null : out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def node() -> str:
    """Return the path of node. A missing node fails the test, it does not skip."""
    path = shutil.which("node")
    if path is None:
        pytest.fail("node is not on PATH. Install Node.js to test the site pages.")
    return path


def page_scripts(page: str) -> list[str]:
    """Return the source of each script of a site page, in page order."""
    scripts = []
    for attrs, inline in SCRIPT.findall((SITE / page).read_text(encoding="utf-8")):
        src = SCRIPT_SRC.search(attrs)
        scripts.append(
            (SITE / src.group(1)).read_text(encoding="utf-8") if src else inline
        )
    assert scripts, f"no <script> in {page}"
    return scripts


def json_file(data: Any, modified: str | None = None, status: int = 200) -> dict:
    """Return a fake response with JSON data and an optional Last-Modified header."""
    return {"body": json.dumps(data), "modified": modified, "status": status}


def plan_week(monday: date, number: int, **fields: Any) -> dict:
    """Return an invented week of plan.json."""
    week = {
        "week": number,
        "year": monday.year,
        "date": monday.strftime("%b %-d, %Y"),
        "season": "Spring",
        "badge": "red",
        "vintage": "2018",
        "name": f"Test Estate {number}",
        "appellation": "Test Valley",
        "window": "2020–2030",
        "score": "CT91",
        "urgent": False,
        "special": False,
        "evolution": False,
        "occasion": None,
        "note": "",
        "location": "Secret Rack A1",
    }
    unknown = set(fields) - set(week)
    assert not unknown, f"not a field of a plan week: {unknown}"
    return {**week, **fields}


def plan_file(weeks: list[dict], history: list[dict] | None = None) -> dict:
    """Return an invented plan.json."""
    return {"allWeeks": weeks, "changelogHistory": history or []}


def meal(
    day: date,
    name: str = "Test Stew",
    bottle: str | None = None,
    score: str = "poor",
    confidence: str | None = "high",
) -> dict:
    """Return an invented entry of pairing_suggestions.json."""
    suggested = bottle and {
        "vintage": "2019",
        "wine": bottle,
        "varietal": "Test Grape",
        "type": "White",
        "window": "2021–2028",
        "score": 92.4,
        "quantity": 2,
        "urgency": 1.5,
        "location": "Secret Rack B2",
        "move_from_week": None,
    }
    return {
        "date": day.isoformat(),
        "meal": name,
        "status": "ok",
        "pairing": {"score": score, "confidence": confidence},
        "planned_badge": "red",
        "suggested_bottle": suggested,
    }


def weeks_from(monday: date, count: int) -> list[dict]:
    """Return `count` plan weeks in sequence."""
    return [plan_week(monday + timedelta(weeks=i), i + 1) for i in range(count)]


def run_page(
    page: str,
    files: dict[str, dict],
    scenario: str,
    *,
    now: datetime,
    hash: str = "",
    tz: str = "America/Los_Angeles",
    browser: dict | None = None,
) -> Any:
    """Load a page at the local time `now` in `tz`, run a scenario, return its value.

    `files` maps a URL to a response of json_file(), or to {"reject": True} for a
    network error. A URL that is not in `files` gives a 404.
    """
    payload = {
        "html": (SITE / page).read_text(encoding="utf-8"),
        "scripts": page_scripts(page),
        "files": files,
        "scenario": scenario,
        "now": int(now.timestamp() * 1000),
        "hash": hash,
        "browser": browser,
    }
    proc = subprocess.run(
        [node(), "-e", _JS],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "TZ": tz, "LC_ALL": "en_US.UTF-8"},
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout, f"the scenario did not finish: {proc.stderr}"
    return json.loads(proc.stdout)
