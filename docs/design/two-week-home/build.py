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
GLASS = {
    "red": ("#8b3a3a", "M8 5h8l-1 6a3.5 3.5 0 01-6 0L8 5z"),
    "white": ("#c49b2a", "M9.2 8.5h5.6l-.5 2.5a3.5 3.5 0 01-4.6 0L9.2 8.5z"),
    "rose": ("#e83e8c", "M8.8 7h6.4l-.7 4a3.5 3.5 0 01-5 0L8.8 7z"),
    "sparkling": ("#29abe0", "M10 8h4l-.5 4h-3z"),
}


def glass(b):
    k = (b or "red").lower().replace("é", "e")
    k = k if k in GLASS else "red"
    return dict(color=GLASS[k][0], fill=GLASS[k][1])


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
        # Old local data has no confidence value, so the mockup shows a sample one.
        conf = (s.get("pairing") or {}).get("confidence") or (
            "high" if b else "medium" if score == "good" else "low"
        )
        m = dict(
            title=f"{d:%a}: {name}",
            conf="med" if conf == "medium" else conf,
            meta="",
            hasGlass=True,
            dash=False,
        )
        if b:
            open_ = f"{b['vintage']} {b['wine']}"
            if open_ not in [x["wine"] for x in pull]:
                pull.append(
                    dict(
                        id=f"m{len(pull)}",
                        wine=open_,
                        kind=b["type"],
                        why=f"{d:%a}: {name}",
                    )
                )
            bits = []
            if b.get("window") and b["window"] != "?–?":
                bits.append(f"Window {b['window']}")
            if b.get("score"):
                bits.append(f"Score CT{round(float(b['score']))}")
            m.update(
                cls="pr sommelier",
                detail=f"The Sommelier suggests: {open_}",
                meta=" · ".join(bits),
                **glass(b["type"]),
            )
        elif score == "good":
            m.update(
                cls="pr good", detail="planned wine pairs well", **glass(w["badge"])
            )
        else:
            m.update(
                cls="pr partial",
                detail="enjoy the planned wine",
                hasGlass=False,
                dash=True,
                color="",
                fill="",
            )
        m["confCls"] = "cb " + conf
        meals.append(m)
    weeks.append(
        dict(
            title=["This week", "Next week"][i],
            range=f"{start:%b} {start.day} – {end:%b} {end.day}",
            n=w["week"],
            date=w["date"],
            kind=kind(w["badge"]),
            vintage=w["vintage"],
            name=w["name"],
            appellation=w.get("appellation") or "",
            window=w.get("window") or "",
            score=w.get("score") or "",
            occasion=w.get("occasion") or "",
            urgent=w["urgent"],
            evolution=bool(w.get("evolution")),
            cardCls="wc "
            + (
                "evo"
                if w.get("evolution")
                else "urg"
                if w["urgent"]
                else "spc"
                if w.get("special")
                else ""
            ),
            badgeCls="bd b-" + w["badge"],
            note=w["note"],
            meals=meals,
            **glass(w["badge"]),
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
CARDS = '<sc-for list="{{ weeks }}" as="w" hint-placeholder-count="2">\n<section style="flex:1 1 320px;min-width:0">\n<h2 style="margin:0 0 8px;font-family:\'Playfair Display\',serif;font-weight:500;font-size:21px">{{ w.title }}</h2>\n<div class="{{ w.cardCls }}">\n<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;color:#63615a"><span style="font-size:13px;font-weight:600;letter-spacing:1px;text-transform:uppercase">Week {{ w.n }}</span><span style="font-size:14px">{{ w.date }}</span></div>\n<div class="{{ w.badgeCls }}"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7 2h10l-1.5 9a3.5 3.5 0 01-7 0L7 2z" stroke="{{ w.color }}" stroke-width="1.5"/><path d="{{ w.fill }}" fill="{{ w.color }}" opacity="0.35"/><path d="M12 14v5M9 19h6" stroke="{{ w.color }}" stroke-width="1.5" stroke-linecap="round"/></svg>{{ w.kind }}</div>\n<div style="font-family:\'Playfair Display\',serif;font-size:19px;font-weight:500;line-height:1.3"><em style="color:#325d88;font-weight:400">{{ w.vintage }}</em> {{ w.name }}</div>\n<div style="font-size:14px;color:#63615a;margin-top:4px">{{ w.appellation }}</div>\n<div style="display:flex;flex-wrap:wrap;gap:16px;margin-top:12px;padding-top:10px;border-top:1px solid #dfd7ca;font-size:14px;color:#63615a"><span>Window <strong style="color:#3e3f3a">{{ w.window }}</strong></span><sc-if value="{{ w.score }}" hint-placeholder-val="{{ true }}"><span>Score <strong style="color:#3e3f3a">{{ w.score }}</strong></span></sc-if></div>\n<sc-if value="{{ w.occasion }}" hint-placeholder-val="{{ false }}"><div style="display:inline-block;margin-top:10px;padding:3px 10px;border-radius:999px;background:#d6dfe7;color:#325d88;font-size:11px;font-weight:600;letter-spacing:.5px;text-transform:uppercase">{{ w.occasion }}</div></sc-if>\n<sc-if value="{{ w.urgent }}" hint-placeholder-val="{{ false }}"><div style="margin-top:8px;font-size:11px;font-weight:600;letter-spacing:.5px;text-transform:uppercase;color:#a32d29">⚠ Drink now — urgent</div></sc-if>\n<sc-if value="{{ w.evolution }}" hint-placeholder-val="{{ false }}"><div style="margin-top:8px;font-size:11px;font-weight:600;letter-spacing:.5px;text-transform:uppercase;color:#1b6f91">◉ Evolution track</div></sc-if>\n<div style="margin-top:12px;padding-left:10px;border-left:2px solid #c5bdb0;font-size:14px;font-style:italic;line-height:1.65;color:#63615a">{{ w.note }}</div>\n<sc-for list="{{ w.meals }}" as="m" hint-placeholder-count="4">\n<div class="{{ m.cls }}">\n<span style="flex:none;width:18px;text-align:center"><sc-if value="{{ m.hasGlass }}" hint-placeholder-val="{{ true }}"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7 2h10l-1.5 9a3.5 3.5 0 01-7 0L7 2z" stroke="{{ m.color }}" stroke-width="1.5"/><path d="{{ m.fill }}" fill="{{ m.color }}" opacity="0.35"/><path d="M12 14v5M9 19h6" stroke="{{ m.color }}" stroke-width="1.5" stroke-linecap="round"/></svg></sc-if><sc-if value="{{ m.dash }}" hint-placeholder-val="{{ false }}">—</sc-if></span>\n<div style="min-width:0"><strong>{{ m.title }}</strong> <sc-if value="{{ m.conf }}" hint-placeholder-val="{{ true }}"><span class="{{ m.confCls }}">{{ m.conf }}</span></sc-if><div style="font-size:13px">{{ m.detail }}</div><sc-if value="{{ m.meta }}" hint-placeholder-val="{{ false }}"><div style="margin-top:4px;opacity:.8">{{ m.meta }}</div></sc-if></div>\n</div>\n</sc-for>\n</div>\n</section>\n</sc-for>'
CSS = ".wc{background:#fff;border:1px solid #dfd7ca;border-radius:8px;padding:20px 22px 18px}\n.wc.urg{border-left:4px solid #d9534f}.wc.spc{border-left:4px solid #325d88}.wc.evo{border-left:4px solid #29abe0}\n.bd{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;letter-spacing:.8px;text-transform:uppercase;padding:3px 10px;border-radius:99px;margin-bottom:12px}\n.b-red{background:#f5e8e8;color:#8b3a3a}.b-white{background:#f7f0dc;color:#7a5f14}.b-rose{background:#fce4ef;color:#b0205f}.b-sparkling{background:#e8f5fb;color:#1b6f91}\n.pr{display:flex;align-items:center;gap:10px;margin-top:10px;padding:8px 10px;border-radius:6px;font-size:12px;line-height:1.4}\n.pr.good{background:#e9f3db;border:1px solid #c5e09a;color:#3b4f1e}.pr.sommelier{background:#d6dfe7;border:1px solid #325d88;color:#142536}\n.pr.partial{background:#f0ece4;border:1px solid #dfd7ca;color:#63615a}\n.cb{display:inline-block;font-size:10px;font-weight:600;letter-spacing:.5px;text-transform:uppercase;padding:1px 6px;border-radius:3px;margin-left:6px;vertical-align:middle;background:#c5bdb0;color:#3e3f3a}\n.pr.good .cb.high{background:#3b4f1e;color:#e9f3db}.pr.good .cb.medium{background:#b8a468;color:#201c0e}\n.pr.sommelier .cb.high{background:#325d88;color:#fff}.pr.sommelier .cb.medium{background:#4f749a;color:#fff}"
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
<style>body{{margin:0;background:#f8f5f0}}a{{color:#325d88}}a:hover{{color:#1f3c5a}}
{CSS}</style>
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
{CARDS}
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
  state = {{ screen: 'home', filter: 'All', done: {{}}, changes: false }};
  renderVals() {{
    const s = this.state;
    const go = (screen, changes) => () => {{ this.setState({{ screen: screen, changes: !!changes }}); }};
    const nav = (k) => ({{ go: go(k), current: s.screen === k ? 'page' : 'false', line: s.screen === k ? '#325d88' : 'transparent', color: s.screen === k ? '#325d88' : '#63615a' }});
    const weeks = DATA.weeks;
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
