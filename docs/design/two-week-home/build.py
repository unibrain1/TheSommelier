"""Make the two-week home page mockup from local pipeline output.

Usage: python3 build.py SITE_DIR DATA_DIR OUT.dc.html
"""

import datetime as dt
import json
import sys

SITE, DATA_DIR, OUT = sys.argv[1:4]
R = SITE + "/"
p = json.load(open(R + "plan.json"))
S = json.load(open(R + "pairing_suggestions.json"))["suggestions"]
W = p["allWeeks"]


def wine(w):
    return f"{w['vintage']} {w['name']}"


def kind(b):
    return {
        "rose": "Rosé",
        "white": "White",
        "red": "Red",
        "sparkling": "Sparkling",
    }.get(b, "Red")


weeks = []
pull = []
for i, w in enumerate(W[:2]):
    start = dt.datetime.strptime(w["date"], "%b %d, %Y").date()
    end = start + dt.timedelta(6)
    pull.append(
        dict(id=f"w{i}", wine=wine(w), kind=kind(w["badge"]), why="Bottle of the week")
    )
    meals = []
    for s in S:
        d = dt.date.fromisoformat(s["date"])
        if not start <= d <= end:
            continue
        b = s.get("suggested_bottle")
        name = ", ".join(x.strip() for x in s["meal"].split("\n"))
        score = (s.get("pairing") or {}).get("score")
        if b:
            open_ = f"{b['vintage']} {b['wine']}"
            tag = "Sommelier pick"
            if open_ not in [x["wine"] for x in pull]:
                pull.append(
                    dict(
                        id=f"m{len(pull)}",
                        wine=open_,
                        kind=b["type"],
                        why=f"{d:%a}: {name}",
                    )
                )
        else:
            open_ = wine(w)
            tag = "Pairs well" if score == "good" else "Bottle of the week"
        meals.append(
            dict(
                day=f"{d:%a}",
                num=str(d.day),
                meal=name,
                open=open_,
                tag=tag,
                pick=bool(b),
                plain=not b,
            )
        )
    weeks.append(
        dict(
            title=["This week", "Next week"][i],
            range=f"{start:%b} {start.day} – {end:%b} {end.day}",
            wine=wine(w),
            kind=kind(w["badge"]),
            urgent=w["urgent"],
            note=w["note"],
            meals=meals,
        )
    )
plan = [
    dict(
        n=w["week"],
        date=w["date"].split(",")[0],
        wine=wine(w),
        kind=kind(w["badge"]),
        urgent=w["urgent"],
        occ=w.get("occasion") or "",
    )
    for w in W
]
ch = p["changelogHistory"][0]
near = [c for c in ch["changes"] if c.get("week") in (1, 2)]
changes = [
    dict(text=c["description"], week=f"Week {c['week']}" if c.get("week") else "")
    for c in (near or ch["changes"][:8])
]
# Same rule as Insights: the window ends in the next two calendar years.
YEAR = 2026
inv = json.load(open(DATA_DIR + "/inventory.json"))
held = sum(x["Quantity"] for x in inv)
due = []
for x in sorted(inv, key=lambda x: (x["EndConsume"] or 9999, x["Wine"])):
    e = x["EndConsume"]
    if not (e and YEAR < e <= YEAR + 2):
        continue
    hits = [
        w
        for w in W
        if str(w["vintage"]) == str(x["Vintage"]) and w["name"] == x["Wine"]
    ]
    q = x["Quantity"]
    rest = max(q - len(hits), 0)
    due.append(
        dict(
            wine=f"{x['Vintage']} {x['Wine']}",
            info=f"{q} bottle{'s' if q > 1 else ''} · window ends {e}",
            slots=[f"Week {w['week']} · {w['date']}" for w in hits],
            missing=(
                ("Not in the plan" if not hits else f"{rest} more not in the plan")
                if rest
                else ""
            ),
            q=q,
            planned=min(q, len(hits)),
        )
    )
ndue = sum(d["q"] for d in due)
nplanned = sum(d["planned"] for d in due)
data = json.dumps(
    dict(
        due=due,
        ndue=ndue,
        nplanned=nplanned,
        held=held,
        weeks=weeks,
        pull=pull,
        plan=plan,
        changes=changes,
        nnear=len(near),
        ntotal=len(ch["changes"]),
    ),
    ensure_ascii=False,
).replace("</", "<\\/")
B = "font-family:'DM Sans',sans-serif;cursor:pointer"


def nav(k, label):
    return f'<button onClick="{{{{ {k}.go }}}}" aria-current="{{{{ {k}.current }}}}" style="{B};min-height:44px;padding:0 4px;background:none;border:0;border-bottom:3px solid {{{{ {k}.line }}}};color:{{{{ {k}.color }}}};font-size:15px;font-weight:600">{label}</button>'


def tile(go, num, label, sep=True):
    return f'<button onClick="{{{{ {go} }}}}" style="{B};flex:1;min-height:56px;padding:4px clamp(4px,2vw,24px);background:none;border:0;border-right:{"1px solid #dfd7ca" if sep else "0"};text-align:center;color:#3e3f3a"><span style="display:block;font-family:\'Playfair Display\',serif;font-size:32px;font-weight:500;line-height:1;color:#325d88">{num}</span><span style="display:block;margin-top:6px;font-size:10px;letter-spacing:1.2px;text-transform:uppercase;font-weight:500;color:#63615a;white-space:nowrap">{label}</span></button>'


H = "margin:0;font-family:'Playfair Display',serif;font-weight:500"
CARD = "background:#fff;border:1px solid #dfd7ca;border-radius:12px"
html = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Sommelier two-week homepage</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600&family=Playfair+Display:ital,wght@0,500;1,400&display=swap">
<style>body{{margin:0;background:#f8f5f0}}a{{color:#325d88}}a:hover{{color:#1f3c5a}}</style>
</helmet>
<div style="min-height:100%;background:#f8f5f0;color:#3e3f3a;font-family:'DM Sans',sans-serif;font-size:16px;line-height:1.45">
<header style="background:#fff;border-bottom:1px solid #dfd7ca">
<div style="max-width:1040px;margin:0 auto;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:24px;padding:clamp(24px,4vw,40px) 16px 20px">
<div style="display:flex;align-items:center;gap:clamp(16px,2.5vw,24px)">
<img src="logo.png" alt="The Sommelier" style="width:clamp(80px,12vw,120px);height:clamp(80px,12vw,120px);flex:none;object-fit:cover;border-radius:50%;box-shadow:0 2px 12px rgba(0,0,0,.08)">
<div>
<h1 style="margin:0 0 4px;font-family:'Playfair Display',serif;font-size:clamp(29px,3.5vw,45px);font-weight:500;line-height:1.1;letter-spacing:-.01em"><em style="color:#325d88;font-weight:400">The</em> Sommelier</h1>
<div style="font-family:'Playfair Display',serif;font-style:italic;font-size:15px;color:#63615a;margin-bottom:4px">Drink the right bottles at the right time.</div>
<div style="font-size:12px;letter-spacing:1.5px;text-transform:uppercase;font-weight:500;color:#716e66">One bottle a week</div>
</div>
</div>
<div style="flex:0 1 440px;min-width:min(100%,340px)">
<sc-if value="{{{{ isHome }}}}" hint-placeholder-val="{{{{ true }}}}"><div style="display:flex">{tile("goPick", "{{ toPull }}", "To pull")}{tile("goIns", "{{ held }}", "In cellar")}{tile("goDue", "{{ ndue }}", "Due soon")}{tile("goChanges", "{{ nnear }}", "Changes", False)}</div></sc-if>
<div style="margin-top:12px;text-align:right;font-size:12px;font-style:italic;color:#63615a">{{{{ updated }}}} <sc-if value="{{{{ stale }}}}" hint-placeholder-val="{{{{ false }}}}"><strong style="margin-left:6px;padding:2px 8px;border-radius:99px;background:#fbe9c6;color:#6b4a00">Old</strong></sc-if></div>
</div>
</div>
<nav aria-label="Main" style="max-width:1040px;margin:0 auto;display:flex;gap:24px;padding:0 16px">{nav("navHome", "Home")}{nav("navPlan", "Plan")}{nav("navPick", "Pick List")}{nav("navIns", "Insights")}</nav>
</header>
<main style="max-width:1040px;margin:0 auto;padding:16px;display:flex;flex-direction:column;gap:16px">

<sc-if value="{{{{ isHome }}}}" hint-placeholder-val="{{{{ true }}}}">
<div style="display:flex;flex-wrap:wrap;gap:16px;align-items:flex-start">
<sc-for list="{{{{ weeks }}}}" as="w" hint-placeholder-count="2">
<section style="{CARD};flex:1 1 320px;min-width:0;overflow:hidden">
<div style="padding:14px 16px;border-bottom:1px solid #dfd7ca">
<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px"><h2 style="{H};font-size:21px">{{{{ w.title }}}}</h2><span style="font-size:13px;color:#63615a">{{{{ w.range }}}}</span></div>
<div style="margin-top:10px;font-size:12px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:#63615a">Bottle of the week · {{{{ w.kind }}}}</div>
<div style="{H};font-size:18px;margin-top:2px">{{{{ w.wine }}}}</div>
<sc-if value="{{{{ w.urgent }}}}" hint-placeholder-val="{{{{ true }}}}"><div style="margin-top:4px;font-size:13px;font-weight:600;color:#a32d29">Drink now — past its window</div></sc-if>
<button onClick="{{{{ w.toggle }}}}" aria-expanded="{{{{ w.open }}}}" style="{B};min-height:44px;padding:0;background:none;border:0;color:#325d88;font-size:14px;font-weight:600">{{{{ w.noteLabel }}}}</button>
<sc-if value="{{{{ w.open }}}}" hint-placeholder-val="{{{{ false }}}}"><p style="margin:0;font-size:14px;font-style:italic;color:#63615a">{{{{ w.note }}}}</p></sc-if>
</div>
<sc-for list="{{{{ w.meals }}}}" as="m" hint-placeholder-count="4">
<div style="display:flex;gap:12px;padding:12px 16px;border-bottom:1px solid #eee8de">
<div style="width:36px;flex:none;text-align:center"><div style="font-size:12px;font-weight:600;color:#63615a;text-transform:uppercase">{{{{ m.day }}}}</div><div style="{H};font-size:20px">{{{{ m.num }}}}</div></div>
<div style="min-width:0;flex:1"><div style="font-weight:600;font-size:15px">{{{{ m.meal }}}}</div>
<sc-if value="{{{{ m.pick }}}}" hint-placeholder-val="{{{{ false }}}}"><div style="font-size:14px;margin-top:3px;color:#325d88">{{{{ m.open }}}}</div><div style="font-size:12px;color:#325d88;font-weight:600">{{{{ m.tag }}}}</div></sc-if>
<sc-if value="{{{{ m.plain }}}}" hint-placeholder-val="{{{{ true }}}}"><div style="font-size:13px;margin-top:3px;color:#3f5c1c">✓ {{{{ m.tag }}}}</div></sc-if>
</div>
</div>
</sc-for>
</section>
</sc-for>
</div>
<button onClick="{{{{ goPlan }}}}" style="{B};{CARD};min-height:48px;color:#325d88;font-size:15px;font-weight:600">Full 52-week plan →</button>
</sc-if>

<sc-if value="{{{{ isPlan }}}}" hint-placeholder-val="{{{{ false }}}}">
<h2 style="{H};font-size:22px">52-week plan</h2>
<div style="display:flex;flex-wrap:wrap;gap:8px"><sc-for list="{{{{ filters }}}}" as="f" hint-placeholder-count="6"><button onClick="{{{{ f.pick }}}}" aria-pressed="{{{{ f.on }}}}" style="{B};min-height:44px;padding:0 16px;border-radius:99px;border:1px solid #c5bdb0;background:{{{{ f.bg }}}};color:{{{{ f.fg }}}};font-size:14px">{{{{ f.label }}}}</button></sc-for></div>
<div style="{CARD};overflow:hidden"><sc-for list="{{{{ planRows }}}}" as="r" hint-placeholder-count="8"><div style="display:flex;gap:12px;padding:10px 16px;border-bottom:1px solid #eee8de"><div style="width:56px;flex:none;font-size:13px;color:#63615a">{{{{ r.date }}}}</div><div style="flex:1;min-width:0"><div style="{H};font-size:16px">{{{{ r.wine }}}}</div><div style="font-size:12px;color:#63615a">Week {{{{ r.n }}}} · {{{{ r.kind }}}} {{{{ r.extra }}}}</div></div></div></sc-for></div>
<button onClick="{{{{ toggleChanges }}}}" aria-expanded="{{{{ showChanges }}}}" style="{B};{CARD};min-height:48px;color:#325d88;font-size:15px;font-weight:600">What changed</button>
<sc-if value="{{{{ showChanges }}}}" hint-placeholder-val="{{{{ false }}}}"><div style="{CARD};padding:12px 16px"><p style="margin:0 0 8px;font-size:14px;color:#63615a">{{{{ changeSummary }}}}</p><sc-for list="{{{{ changes }}}}" as="c" hint-placeholder-count="4"><div style="padding:6px 0;border-top:1px solid #eee8de;font-size:14px">{{{{ c.week }}}} · {{{{ c.text }}}}</div></sc-for></div></sc-if>
</sc-if>

<sc-if value="{{{{ isPick }}}}" hint-placeholder-val="{{{{ false }}}}">
<h2 style="{H};font-size:22px">Pick list</h2>
<p style="margin:0;font-size:14px;color:#63615a">This week and next week · {{{{ pickedText }}}}</p>
<div style="{CARD};overflow:hidden"><sc-for list="{{{{ pullRows }}}}" as="b" hint-placeholder-count="7"><label style="display:flex;gap:14px;align-items:center;min-height:56px;padding:8px 16px;border-bottom:1px solid #eee8de;cursor:pointer"><input type="checkbox" checked="{{{{ b.done }}}}" onChange="{{{{ b.flip }}}}" style="width:22px;height:22px;flex:none"><span style="min-width:0;opacity:{{{{ b.fade }}}}"><span style="display:block;{H};font-size:16px">{{{{ b.wine }}}}</span><span style="display:block;font-size:13px;color:#63615a">{{{{ b.kind }}}} · {{{{ b.why }}}}</span></span></label></sc-for></div>
</sc-if>

<sc-if value="{{{{ isIns }}}}" hint-placeholder-val="{{{{ false }}}}">
<h2 style="{H};font-size:22px">Cellar Insights</h2>
<div style="{CARD};padding:20px">This screen is a placeholder. The approved Insights design (#247) goes here, below the same navigation.</div>
</sc-if>

<sc-if value="{{{{ isDue }}}}" hint-placeholder-val="{{{{ false }}}}">
<h2 style="{H};font-size:22px">Due soon</h2>
<p style="margin:0;font-size:14px;color:#63615a">{{{{ dueSummary }}}}</p>
<div style="{CARD};overflow:hidden"><sc-for list="{{{{ due }}}}" as="d" hint-placeholder-count="8"><div style="padding:12px 16px;border-bottom:1px solid #eee8de"><div style="{H};font-size:16px">{{{{ d.wine }}}}</div><div style="font-size:13px;color:#63615a">{{{{ d.info }}}}</div><div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px"><sc-for list="{{{{ d.slots }}}}" as="t" hint-placeholder-count="1"><span style="padding:3px 10px;border-radius:99px;background:#d6dfe7;color:#1f3c5a;font-size:13px">{{{{ t }}}}</span></sc-for><sc-if value="{{{{ d.missing }}}}" hint-placeholder-val="{{{{ false }}}}"><span style="padding:3px 10px;border-radius:99px;background:#fbe9c6;color:#6b4a00;font-size:13px;font-weight:600">{{{{ d.missing }}}}</span></sc-if></div></div></sc-for></div>
</sc-if>

<sc-if value="{{{{ isStatus }}}}" hint-placeholder-val="{{{{ false }}}}">
<h2 style="{H};font-size:22px">Status</h2>
<div style="{CARD};padding:20px">This screen is a placeholder. The current Status page does not change.</div>
</sc-if>
</main>
<footer style="max-width:1040px;margin:0 auto;padding:8px 16px 24px"><button onClick="{{{{ goStatus }}}}" style="{B};min-height:44px;padding:0;background:none;border:0;color:#63615a;font-size:13px;text-decoration:underline">Status</button></footer>
</div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"stale":{{"editor":"boolean","default":false}},"$preview":{{"width":1280,"height":1000}}}}'>
const DATA = {data};
class Component extends DCLogic {{
  state = {{ screen: 'home', filter: 'All', notes: {{}}, done: {{}}, changes: false }};
  renderVals() {{
    const s = this.state;
    const go = (screen, changes) => () => {{ this.setState({{ screen: screen, changes: !!changes }}); }};
    const nav = (k) => ({{ go: go(k), current: s.screen === k ? 'page' : 'false', line: s.screen === k ? '#325d88' : 'transparent', color: s.screen === k ? '#325d88' : '#63615a' }});
    const weeks = DATA.weeks.map((w, i) => ({{ ...w, open: !!s.notes[i], noteLabel: s.notes[i] ? 'Hide tasting note' : 'Tasting note', toggle: () => this.setState({{ notes: {{ ...s.notes, [i]: !s.notes[i] }} }}) }}));
    const filters = ['All','Urgent','Red','White','Rosé','Sparkling'].map((l) => ({{ label: l, on: s.filter === l, bg: s.filter === l ? '#325d88' : '#fff', fg: s.filter === l ? '#fff' : '#3e3f3a', pick: () => this.setState({{ filter: l }}) }}));
    const planRows = DATA.plan.filter((r) => s.filter === 'All' || (s.filter === 'Urgent' ? r.urgent : r.kind === s.filter)).map((r) => ({{ ...r, extra: (r.urgent ? '· Urgent ' : '') + (r.occ ? '· ' + r.occ : '') }}));
    const pullRows = DATA.pull.map((b) => ({{ ...b, done: !!s.done[b.id], fade: s.done[b.id] ? 0.5 : 1, flip: () => this.setState({{ done: {{ ...s.done, [b.id]: !s.done[b.id] }} }}) }}));
    const stale = this.props.stale ?? false;
    return {{
      stale: stale, updated: stale ? 'Updated Sat Apr 11' : 'Updated today 10:30',
      navHome: nav('home'), navPlan: nav('plan'), navPick: nav('pick'), navIns: nav('insights'),
      isHome: s.screen === 'home', isPlan: s.screen === 'plan', isPick: s.screen === 'pick', isIns: s.screen === 'insights', isStatus: s.screen === 'status',
      goDue: go('due'), isDue: s.screen === 'due', due: DATA.due, ndue: DATA.ndue, held: DATA.held,
      dueSummary: DATA.ndue + ' bottles with a window that ends in 2027 or 2028. ' + DATA.nplanned + ' are in the plan.',
      goPick: go('pick'), goIns: go('insights'), goPlan: go('plan'), goStatus: go('status'), goChanges: go('plan', true),
      weeks: weeks, filters: filters, planRows: planRows, pullRows: pullRows,
      toPull: DATA.pull.length, nnear: DATA.nnear,
      pickedText: pullRows.filter((b) => b.done).length + ' of ' + pullRows.length + ' pulled',
      showChanges: s.changes, toggleChanges: () => this.setState({{ changes: !s.changes }}),
      changes: DATA.changes,
      changeSummary: DATA.ntotal + ' changes in the last sync. ' + (DATA.nnear ? DATA.nnear + ' of them affect the next two weeks.' : 'None affect the next two weeks. The first ones are below.')
    }};
  }}
}}
</script>
</body>
</html>
'''
open(OUT, "w").write(html)
