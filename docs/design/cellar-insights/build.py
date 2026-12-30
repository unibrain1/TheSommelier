"""Mockup of the Cellar Insights page. The design reference, not pipeline code.

Usage: python3 build.py BOTTLES_TSV INVENTORY_TSV OUT_HTML
"""

# ruff: noqa: E731, E741  (short chart helpers in a design reference)

import collections as C
import csv
import datetime as dt
import html
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent


def rd(f) -> list[dict[str, Any]]:
    return list(csv.DictReader(open(f, encoding="latin-1"), delimiter="\t"))


def day(s):
    try:
        return dt.datetime.strptime(s, "%m/%d/%Y").date()
    except ValueError:
        return None


def num(s):
    try:
        return float(s)
    except ValueError:
        return 0.0


B = rd(sys.argv[1])
I = rd(sys.argv[2])
TODAY = dt.date.today()
Y = list(range(2022, TODAY.year + 1))
# The cellar started over with a bulk import. Earlier records are not this cellar.
START = dt.date(2022, 4, 4)
TYPES = [
    ("Red", "#8b3a3a"),
    ("White", "#c49b2a"),
    ("Rosé", "#e83e8c"),
    ("Sparkling", "#29abe0"),
]


def kind(t):
    if "Sparkling" in t:
        return "Sparkling"
    for k in ("Red", "White", "Rosé"):
        if t.startswith(k):
            return k
    return None


for b in B:
    b["p"] = day(b["PurchaseDate"])
    b["c"] = day(b["ConsumptionDate"])
drunk = [
    b
    for b in B
    if b["c"]
    and b["c"] > START
    and b["ShortType"] in ("Drank", "Restaurant", "Drank friend")
]


def held(d):
    return [b for b in B if b["p"] and b["p"] <= d and not (b["c"] and b["c"] <= d)]


E = html.escape


N = len(I)
W = list(range(TODAY.year + 1, TODAY.year + 10))
ends = [int(r["EndConsume"]) if r["EndConsume"].isdigit() else None for r in I]
value = round(sum(num(r["Valuation"]) for r in I))
valued = sum(num(r["Valuation"]) > 0 for r in I)
pending = sum(b["BottleState"] == "-1" for b in B)
last = sum(1 for b in drunk if b["c"] > TODAY - dt.timedelta(days=365))
due = sum(1 for e in ends if e and e <= TODAY.year)
soon = sum(1 for e in ends if e and TODAY.year < e <= TODAY.year + 2)
COL = dict(TYPES)
COL["Other"] = "#8a7f6c"
kinds = C.Counter(kind(r["Type"]) or "Other" for r in I)
order = [k for k in COL if kinds[k]]


def legend(keys):
    return (
        '<div class="legend">'
        + "".join(f'<span><i style="background:{COL[k]}"></i>{k}</span>' for k in keys)
        + "</div>"
    )


def table(head, rows):
    return (
        '<details><summary>Table</summary><div class="scroll"><table><tr>'
        + "".join(f"<th>{h}</th>" for h in head)
        + "</tr>"
        + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        + "</table></div></details>"
    )


def num_(v, pre=""):
    return f'<b class="count" data-n="{v}" data-pre="{pre}">{pre}{v:,}</b>'


# 1. Bottle rack: one bottle for each bottle held.
BOTTLE = "M5 0h4v7c0 3 4 4 4 9v18q0 2-2 2H3q-2 0-2-2V16c0-5 4-6 4-9z"
bl = sorted((kind(r["Type"]) or "Other" for r in I), key=order.index)
cols = 27
rows = (N + cols - 1) // cols
rack = (
    f'<svg viewBox="0 0 {cols * 22} {rows * 44}" role="img" aria-label="{N} bottles by type">'
    + "".join(
        f'<g transform="translate({i % cols * 22 + 4},{i // cols * 44 + 2})"><path class="drop" style="--d:{i * 9}ms" d="{BOTTLE}" fill="{COL[k]}" data-tip="{k}: {kinds[k]} bottles"/></g>'
        for i, k in enumerate(bl)
    )
    + "</svg>"
)

# 2. Glass that fills to the share of the top grape.
grape, gn = C.Counter(r["Varietal"] for r in I).most_common(1)[0]
share = round(gn / N * 100)
BOWL = "M30 10H170C172 90 150 140 100 140S28 90 30 10Z"
fy = 140 - 130 * share / 100
glass = f'<svg class="glass" viewBox="0 0 200 250" role="img" aria-label="{share}% {E(grape)}"><clipPath id="bowl"><path d="{BOWL}"/></clipPath><g clip-path="url(#bowl)"><g class="fill"><path d="M-200 {fy} q50 -10 100 0 t100 0 t100 0 t100 0 t100 0 V160 H-200Z" fill="#8b3a3a" class="wave"/></g></g><path d="{BOWL}" class="line"/><path d="M100 140V232M55 236H145" class="line"/></svg>'

# 3. Life of the cellar: bottles held at the start and at each month end.
ME = [
    dt.date(y, m + 1, 1) - dt.timedelta(1) if m < 12 else dt.date(y, 12, 31)
    for y in Y
    for m in range(1, 13)
]
P = [START] + [d for d in ME if START < d < TODAY] + [TODAY]
H = [len(held(d)) for d in P]
VW, VH = 660, 270
lo, span = START.toordinal(), (TODAY - START).days
x = lambda d: 30 + (d.toordinal() - lo) / span * (VW - 60)
y = lambda v: VH - 30 - v / max(H) * (VH - 80)
pts = " ".join(f"L{x(d):.1f} {y(v):.1f}" for d, v in zip(P, H))
life = f'<svg viewBox="0 0 {VW} {VH}" role="img" aria-label="Bottles held each month since April 2022"><path class="area" d="M{x(START)} {VH - 30} {pts} L{x(TODAY)} {VH - 30}Z"/><path class="draw" pathLength="1" d="M{pts[1:]}"/>'
for i, (d, v) in enumerate(zip(P, H)):
    life += f'<circle class="pop" style="--d:{200 + i * 30}ms" cx="{x(d):.1f}" cy="{y(v):.1f}" r="3" data-tip="{d:%-d %b %Y}: {v} bottles"/>'
for yy in Y[1:]:
    life += f'<text x="{x(dt.date(yy, 1, 1)):.1f}" y="{VH - 10}" class="ax" text-anchor="middle">{yy}</text>'
life += f'<text x="30" y="{VH - 10}" class="ax">Apr 2022</text>'
peak = H.index(max(H))
for i, txt, anchor, dy in (
    (0, f"Start {H[0]}", "start", 24),
    (peak, f"Peak {H[peak]}", "middle", -14),
    (len(P) - 1, f"Today {H[-1]}", "end", 24),
):
    life += f'<text class="note pop" style="--d:1800ms" x="{x(P[i]):.1f}" y="{y(H[i]) + dy:.1f}" text-anchor="{anchor}">{txt}</text>'
life += "</svg>" + table(
    ["Date", "Held"], [(f"{d:%-d %b %Y}", v) for d, v in zip(P, H)]
)

# 3b. Mix over time: stacked areas, one point for each month.
HELD = [held(d) for d in P]
RC = ["#325d88", "#b06a3b", "#4f8a6b", "#8a7f6c"]
# The same regions in the area chart and the ring, so a color always means one region.
REGS = [
    n for n, _ in C.Counter(b["Region"] for h in HELD for b in h).most_common(3)
] + ["Other"]


def stack(group, keys, colors, label):
    V = [C.Counter(group(b) for b in h) for h in HELD]
    keys = [k_ for k_ in keys if any(v[k_] for v in V)]
    VW, VH = 540, 250
    top_ = max(map(len, HELD))
    x = lambda d: 8 + (d.toordinal() - lo) / span * (VW - 16)
    y = lambda v: VH - 24 - v / top_ * (VH - 40)
    s = (
        '<div class="legend">'
        + "".join(
            f'<span><i style="background:{colors[k_]}"></i>{E(k_)} <b>{V[-1][k_]}</b></span>'
            for k_ in keys
        )
        + "</div>"
    )
    s += f'<svg viewBox="0 0 {VW} {VH}" role="img" aria-label="{label} held each month"><g class="wipe">'
    base = [0] * len(P)
    for k_ in keys:
        up = [b + v[k_] for b, v in zip(base, V)]
        pts = [f"{x(d):.1f} {y(v):.1f}" for d, v in zip(P, up)] + [
            f"{x(d):.1f} {y(v):.1f}" for d, v in zip(P[::-1], base[::-1])
        ]
        s += f'<path d="M{"L".join(pts)}Z" fill="{colors[k_]}" stroke="#fff" stroke-width="1"/>'
        base = up
    s += "</g>"
    step = (VW - 16) / (len(P) - 1)
    for d, v in zip(P, V):
        tip = f"{d:%b %Y}: " + ", ".join(f"{k_} {v[k_]}" for k_ in keys)
        s += f'<rect class="hit" x="{x(d) - step / 2:.1f}" y="16" width="{step:.1f}" height="{VH - 40}" data-tip="{E(tip)}"/>'
    for yy in Y[1:]:
        s += f'<text x="{x(dt.date(yy, 1, 1)):.1f}" y="{VH - 6}" class="ax" text-anchor="middle">{yy}</text>'
    return (
        s
        + "</svg>"
        + table(
            ["Date"] + [E(k_) for k_ in keys],
            [[f"{d:%-d %b %Y}"] + [v[k_] for k_ in keys] for d, v in zip(P, V)],
        )
    )


types_t = stack(lambda b: kind(b["Type"]) or "Other", list(COL), COL, "Bottles by type")
region_t = stack(
    lambda b: b["Region"] if b["Region"] in REGS else "Other",
    REGS,
    dict(zip(REGS, RC)),
    "Bottles by region",
)

# 4. In and out: bought above the line, removed below.
IN = [sum(1 for b in B if b["p"] and b["p"] > START and b["p"].year == yy) for yy in Y]
OUT = [sum(1 for b in B if b["c"] and b["c"] > START and b["c"].year == yy) for yy in Y]
VW = 540
mx = max(IN + OUT)
bw = (VW - 20) / len(Y)
mid = 170
k = 140 / mx
flow = f'<div class="legend"><span><i style="background:#325d88"></i>Bought</span><span><i style="background:#b06a3b"></i>Removed</span></div><svg viewBox="0 0 {VW} 345" role="img" aria-label="Bottles bought and removed by year">'
for i, yy in enumerate(Y):
    X = 10 + i * bw
    for v, cls, top_, c, w in (
        (IN[i], "grow", mid - 1 - IN[i] * k, "#325d88", "bought"),
        (OUT[i], "growd", mid + 19, "#b06a3b", "removed"),
    ):
        if v:
            flow += f'<rect class="{cls}" style="--d:{i * 60}ms" x="{X + bw * 0.28}" y="{top_}" width="{bw * 0.44}" height="{v * k}" rx="3" fill="{c}" data-tip="{yy}: {v} {w}"/>'
            ty = top_ - 4 if w == "bought" else top_ + v * k + 12
            flow += f'<text class="val" x="{X + bw / 2}" y="{ty}" text-anchor="middle">{v}</text>'
    flow += f'<text x="{X + bw / 2}" y="{mid + 13}" class="ax" text-anchor="middle">{yy}</text>'
flow += "</svg>" + table(["Year", "Bought", "Removed"], zip(Y, IN, OUT))

# 5. What you drank, stacked by type.
D = {
    t: [sum(1 for b in drunk if b["c"].year == yy and kind(b["Type"]) == t) for yy in Y]
    for t, _ in TYPES
}
tot = [sum(D[t][i] for t, _ in TYPES) for i in range(len(Y))]
VW = 540
k = 230 / max(tot)
drank = (
    legend([t for t, _ in TYPES])
    + f'<svg viewBox="0 0 {VW} 290" role="img" aria-label="Bottles drunk by type and year">'
)
for i, yy in enumerate(Y):
    X = 10 + i * bw
    base = 260
    drank += f'<g class="grow" style="--d:{i * 60}ms">'
    for t, c in TYPES:
        v = D[t][i]
        if v:
            base -= v * k
            drank += f'<rect x="{X + bw * 0.28}" y="{base}" width="{bw * 0.44}" height="{max(v * k - 2, 1)}" rx="2" fill="{c}" data-tip="{yy} {t}: {v}"/>'
    if tot[i]:
        drank += f'<text class="val" x="{X + bw / 2}" y="{base - 5}" text-anchor="middle">{tot[i]}</text>'
    drank += f'</g><text x="{X + bw / 2}" y="278" class="ax" text-anchor="middle">{yy}</text>'
drank += "</svg>" + table(
    ["Year"] + [t for t, _ in TYPES],
    [[yy] + [D[t][i] for t, _ in TYPES] for i, yy in enumerate(Y)],
)

# 6. Seasons: bubble area shows the count.
VW = 624
M = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
hy = list(range(2022, TODAY.year + 1))
g = {
    (a, m): sum(1 for b in drunk if b["c"].year == a and b["c"].month == m)
    for a in hy
    for m in range(1, 13)
}
gm = max(g.values())
bub = (
    f'<svg viewBox="0 0 {VW} {34 + len(hy) * 46}" role="img" aria-label="Bottles drunk by month">'
    + "".join(
        f'<text x="{64 + j * 49}" y="14" class="ax" text-anchor="middle">{m}</text>'
        for j, m in enumerate(M)
    )
)
for r, a in enumerate(hy):
    cy = 44 + r * 46
    bub += f'<text x="4" y="{cy + 4}" class="ax">{a}</text>'
    for j in range(12):
        v = g[a, j + 1]
        if v:
            rad = 22 * (v / gm) ** 0.5
            bub += f'<circle class="pop" style="--d:{(r * 12 + j) * 18}ms" cx="{64 + j * 49}" cy="{cy}" r="{rad:.1f}" fill="#8b3a3a" fill-opacity=".8" data-tip="{M[j]} {a}: {v}"/>'
            if rad > 9:
                bub += f'<text class="inb" x="{64 + j * 49}" y="{cy + 4}" text-anchor="middle">{v}</text>'
bub += "</svg>" + table(
    ["Year"] + M, [[a] + [g[a, m] for m in range(1, 13)] for a in hy]
)

# 7. Drinking window: one dot for each bottle.
labels = [f"≤{TODAY.year}"] + [f"’{str(a)[2:]}" for a in W] + [f"{W[-1] + 1}+", "none"]


def bucket(e):
    if e is None:
        return len(labels) - 1
    if e <= TODAY.year:
        return 0
    return min(e - TODAY.year, len(W) + 1)


stacks = [[] for _ in labels]
for r, e in zip(I, ends):
    stacks[bucket(e)].append(kind(r["Type"]) or "Other")
VW = 660
tall = max(map(len, stacks))
per = 3
step = 12
hh = (tall + per - 1) // per * step + 60
cw = VW / len(labels)
dots = (
    legend(order)
    + f'<svg viewBox="0 0 {VW} {hh}" role="img" aria-label="Bottles by last year of drinking window">'
)
for j, s in enumerate(stacks):
    for n, t in enumerate(sorted(s, key=order.index)):
        dots += f'<circle class="fall" style="--d:{j * 90 + n * 25}ms" cx="{j * cw + cw / 2 + (n % per - 1) * step:.1f}" cy="{hh - 32 - n // per * step}" r="5" fill="{COL[t]}" data-tip="{labels[j]}: {len(s)} bottles"/>'
    dots += f'<text class="val" x="{j * cw + cw / 2}" y="{hh - 38 - ((len(s) + per - 1) // per) * step}" text-anchor="middle">{len(s)}</text><text class="ax" x="{j * cw + cw / 2}" y="{hh - 8}" text-anchor="middle">{labels[j]}</text>'
dots += "</svg>" + table(
    ["Window ends", "Bottles"], [(l, len(s)) for l, s in zip(labels, stacks)]
)


# 8. Donut for regions, bars for producers.
def top(field, n):
    c = C.Counter(r[field] for r in I).most_common()
    out = c[:n]
    rest = sum(v for _, v in c[n:])
    return out + ([("Other", rest)] if rest else [])


now = C.Counter(r["Region"] if r["Region"] in REGS else "Other" for r in I)
reg = [(n, now[n]) for n in REGS]
at = 0
donut = '<div class="donutwrap"><svg class="donut" viewBox="0 0 42 42" role="img" aria-label="Regions">'
for n, (name, v) in enumerate(reg):
    p = v / N * 100
    donut += f'<circle class="seg" style="--p:{max(p - 0.6, 0.4):.2f};--d:{n * 250}ms" cx="21" cy="21" r="15.915" stroke="{RC[n]}" stroke-dashoffset="{25 - at:.2f}" data-tip="{E(name)}: {v}"/>'
    at += p
donut += (
    f'<text x="21" y="23" text-anchor="middle">{N}</text></svg><ul>'
    + "".join(
        f'<li><i style="background:{RC[n]}"></i>{E(name)} <b>{v}</b></li>'
        for n, (name, v) in enumerate(reg)
    )
    + "</ul></div>"
)
pr = top("Producer", 5)
pm = max(v for _, v in pr)
prod = "".join(
    f'<div class="prow"><span>{E(k_)}</span><div><i class="wide_" style="--w:{v / pm * 100:.1f}%;--d:{n * 120}ms"></i></div><b>{v}</b></div>'
    for n, (k_, v) in enumerate(pr)
)


def sec(kicker, head_, body, note="", w: float = 1):
    return f'<section class="reveal" style="--g:{w}"><div class="kicker">{kicker}</div><h2>{head_}</h2>{body}{f"<p class=note_>{note}</p>" if note else ""}</section>'


CSS = (HERE / "style.css").read_text()
JS = (HERE / "page.js").read_text()
page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cellar Insights proposal</title>
<meta name="claude:search" content="An animated infographic about a wine cellar: a rack of bottles, a filling wine glass, and charts of bottles held, bought and drunk over time, drinking windows and the current mix.">
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600&family=Playfair+Display:ital,wght@0,500;0,700;1,500&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body>
<header class="reveal"><div class="intro"><h1><em>Cellar</em><br>Insights</h1><p>Your wine, {TODAY:%-d %B %Y}</p>
<div class="stats"><div>{num_(N)}<span>bottles</span><small>includes {pending} pending</small></div><div>{num_(value, "$")}<span>estimated value</span><small>CellarTracker, {valued} of {N} bottles</small></div><div>{num_(last)}<span>drunk in 12 months</span><small>includes a bulk clean-up</small></div><div>{num_(soon)}<span>due soon</span><small>window ends {TODAY.year + 1}–{TODAY.year + 2}</small></div></div></div>
<div class="rack">{rack}{legend(order)}</div></header>
<main>
<div class="row">{sec("The life of the cellar", f"From {H[0]} bottles to {H[-1]}", life, "Bottles held since the cellar started over in April 2022, pending included.", 2)}
<section class="reveal pinot" style="--g:.8">{glass}<div class="kicker">Your grape</div><h2>{num_(share)}% {E(grape)}</h2><p>{gn} of {N} bottles.</p></section></div>
<div class="row">{sec("Over time", "Red, white and more", types_t, "Bottles held at each month end.")}
{sec("Over time", "Where they come from", region_t, "Bottles held at each month end.")}</div>
<div class="row">{sec("Looking ahead", "When to drink them", dots, "One dot is one bottle, at the last year of its drinking window.", 1.6)}
{sec("Where it is from", "Regions", donut, "", 0.9)}</div>
<div class="row">{sec("In and out", "What came in, what went out", flow, "Counted after the April 2022 import. 2022 is a part year.", 1)}
{sec("What you drank", f"{num_(len(drunk))} bottles since April 2022", drank, "Drunk at home, at a restaurant or with friends.", 1.15)}</div>
<div class="row">{sec("Who made it", "Top producers", prod, "", 0.8)}
{sec("Seasons", "When the corks come out", bub, "A larger circle is more bottles. March 2026 includes a one-day clean-up.", 1.4)}</div>
<p class="later">Coming later: value over time. It needs the daily history.</p>
</main><div id="tip"></div><script>{JS}</script></body></html>"""
Path(sys.argv[3]).write_text(page)
print(N, value, share, H[-1], len(drunk), len(page))
