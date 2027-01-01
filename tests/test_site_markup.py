"""Static checks of the HTML and the CSS of the site pages."""

import re
import subprocess
from html.parser import HTMLParser

import pytest

from tests.js_harness import SITE, page_scripts

PAGES = ("index.html", "plan.html", "due.html", "picklist.html", "insights.html")
CURRENT = ' aria-current="page"'
STYLE = (SITE / "style.css").read_text(encoding="utf-8")
COLORS = dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-f]{6});", STYLE))


def _page(page: str) -> str:
    return (SITE / page).read_text(encoding="utf-8")


def _part(page: str, tag: str) -> str:
    found = re.findall(rf"<{tag}[ >].*?</{tag}>", _page(page), re.S)
    assert len(found) == 1, f"{page}: {len(found)} <{tag}>"
    return found[0]


# ---- Header, navigation and footer ----


def _header(page: str) -> str:
    """Return the header without the tiles of Home and the mark of the current page."""
    header = re.sub(
        r'\s*<div class="tiles">.*?\n      </div>',
        "",
        _part(page, "header"),
        flags=re.S,
    )
    return header.replace(CURRENT, "")


@pytest.mark.parametrize("page", PAGES)
def test_each_page_has_the_same_header_and_footer(page):
    assert _header(page) == _header("index.html")
    assert _part(page, "footer") == _part("index.html", "footer")


def test_the_header_has_the_logo_the_name_and_the_two_lines():
    header = _part("index.html", "header")

    assert 'src="logo.png"' in header
    assert "<h1><em>The</em> Sommelier</h1>" in header
    assert ">Drink the right bottles at the right time.</div>" in header
    assert '<div class="header-sub">One bottle a week</div>' in header


@pytest.mark.parametrize(
    ("page", "current"),
    [
        ("index.html", ["Home"]),
        ("plan.html", ["Plan"]),
        ("picklist.html", ["Pick List"]),
        ("due.html", []),
        ("insights.html", ["Insights"]),
    ],
)
def test_the_navigation_has_four_links_and_marks_the_current_page(page, current):
    links = re.findall(r'<a href="([^"]+)"([^>]*)>([^<]+)</a>', _part(page, "nav"))

    assert [(href, text) for href, _, text in links] == [
        ("index.html", "Home"),
        ("plan.html", "Plan"),
        ("picklist.html", "Pick List"),
        ("insights.html", "Insights"),
    ]
    assert [text for _, attrs, text in links if attrs == CURRENT] == current


def test_the_status_page_has_no_tab_bar_and_no_link_to_insights():
    page = _page("status.html")

    assert "<nav" not in page
    assert "insights.html" not in page


def test_only_home_has_the_tiles_and_a_link_to_the_plan():
    assert [page for page in PAGES if 'class="tiles"' in _page(page)] == ["index.html"]
    assert '<a class="plan-link" href="plan.html">' in _part("index.html", "main")


@pytest.mark.parametrize("page", (*PAGES, "status.html"))
def test_each_local_link_and_file_exists(page):
    targets = re.findall(r'(?:href|src)="([^":]+)"', _page(page))

    assert targets
    for target in targets:
        name, _, anchor = target.partition("#")
        assert (SITE / name).is_file(), target
        assert not anchor or f'id="{anchor}"' in _page(name), target


# ---- Scripts ----


@pytest.mark.parametrize("page", PAGES)
def test_a_page_has_no_inline_script(page):
    tags = re.findall(r"<script[^>]*>[^<]*", _page(page), flags=re.IGNORECASE)

    assert tags == [
        '<script src="common.js">',
        f'<script src="{ {"index.html": "home.js"}.get(page, page[:-5] + ".js") }">',
    ]


@pytest.mark.parametrize(
    "path",
    sorted([*SITE.glob("*.html"), *SITE.glob("*.js")]),
    ids=lambda path: path.name,
)
def test_no_file_has_a_handler_attribute_or_a_script_url(path):
    text = path.read_text(encoding="utf-8")

    assert not re.search(r"<[^>]*\son\w+\s*=", text)
    assert "javascript:" not in text


# ---- Contrast ----


def _luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(one: str, two: str) -> float:
    low, high = sorted((_luminance(one), _luminance(two)))
    return (high + 0.05) / (low + 0.05)


def _color(value: str) -> str:
    name = re.fullmatch(r"var\((--[\w-]+)\)", value)
    return COLORS[name.group(1)] if name else value


def _rules(css: str) -> list[tuple[str, dict[str, str]]]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [
        (selector.strip(), dict(re.findall(r"([\w-]+):\s*([^;]+);", body)))
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    ]


def test_the_contrast_function_knows_the_limits():
    assert _contrast("#000000", "#ffffff") == pytest.approx(21)
    assert _contrast("#767676", "#ffffff") == pytest.approx(4.54, abs=0.01)


@pytest.mark.parametrize("surface", ["--bg", "--surface", "--surface-alt"])
def test_the_gray_of_small_text_is_readable_on_each_surface(surface):
    assert _contrast(COLORS["--muted"], COLORS[surface]) >= 4.5


@pytest.mark.parametrize(
    "name", ["style.css", "picklist.css", "status.css", "insights.css"]
)
def test_each_text_color_is_readable(name):
    checked = 0
    for selector, rule in _rules((SITE / name).read_text(encoding="utf-8")):
        if "color" not in rule or rule["color"] == "inherit":
            continue
        # A rule with no background is on the page, or on a white card.
        backgrounds = [rule.get("background", "")]
        if not re.match(r"#|var\(", backgrounds[0]):
            backgrounds = ["var(--bg)", "var(--surface)"]
        for background in backgrounds:
            pair = _color(rule["color"]), _color(background)
            assert _contrast(*pair) >= 4.5, (selector, pair)
            checked += 1
    assert checked


def test_a_dim_or_pulled_row_uses_no_opacity_on_text():
    for name in ("style.css", "picklist.css"):
        faded = [
            selector
            for selector, rule in _rules((SITE / name).read_text(encoding="utf-8"))
            if "opacity" in rule
        ]
        assert faded == ([".pairing-row.past svg"] if name == "style.css" else [])


# ---- Hidden elements ----

# One part of a compound selector: tag or *, #id, .class, [attr], or :pseudo.
SIMPLE = re.compile(r"(\*|[a-z][\w-]*)|([#.:]+)([\w-]+)|\[([\w-]+)[^\]]*\]")


class _Elements(HTMLParser):
    """Collect each element of a page as (attributes, ancestors)."""

    VOID = frozenset({"area", "br", "hr", "img", "input", "link", "meta"})

    def __init__(self):
        super().__init__()
        self.found, self.open = [], []

    def handle_starttag(self, tag, attrs):
        element = {"tag": tag, **dict(attrs)}
        self.found.append((element, list(self.open)))
        if tag not in self.VOID:
            self.open.append(element)

    def handle_endtag(self, tag):
        assert self.open.pop()["tag"] == tag


def _matches(element: dict, compound: str) -> bool:
    """Return False only when a part of the compound selector cannot match."""
    for tag, mark, name, attr in SIMPLE.findall(compound):
        if tag not in ("", "*", element["tag"]):
            return False
        if mark == "#" and name != element.get("id"):
            return False
        if mark == "." and name not in (element.get("class") or "").split():
            return False
        # A script can set or remove [hidden] and [open] at any time.
        if attr and attr not in ("hidden", "open") and attr not in element:
            return False
    return True


def _specificity(selector: str) -> tuple[int, int, int]:
    parts = SIMPLE.findall(selector)
    ids = sum(mark == "#" for _, mark, _, _ in parts)
    classes = sum(mark in (".", ":") or bool(attr) for _, mark, _, attr in parts)
    return ids, classes, sum(tag not in ("", "*") for tag, _, _, _ in parts)


def _hides(selector: str, element: dict, ancestors: list[dict]) -> bool:
    """Tell if a [hidden] selector matches. Only descendant selectors count."""
    *upper, last = selector.split()
    if "[hidden]" not in last or re.search(r"[>+~]", selector):
        return False
    return _matches(element, last) and all(
        any(_matches(up, part) for up in ancestors) for part in upper
    )


def _script_targets(script: str) -> set[str]:
    """Return the #id or .class of each element that a script writes .hidden on."""
    targets = set()
    for write in re.finditer(r"([\w$]+|\))\.hidden\s*=(?!=)", script):
        before, name = script[: write.end(1)], write.group(1)
        if name == ")":
            found = re.findall(r"getElementById\('([\w-]+)'\)$", before)
            mark = "#"
        else:
            found = re.findall(
                rf"\b{name} = document\.getElementById\('([\w-]+)'\)", before
            )
            mark = "#"
            if not found:
                found = re.findall(
                    rf"querySelectorAll\('\.([\w-]+)'\)\.forEach\(function\({name}\)",
                    before,
                )
                mark = "."
        assert found, (
            f"unknown target of .hidden: {script[write.start() - 60 : write.end()]}"
        )
        targets.add(mark + found[-1])
    return targets


def _hidden_elements(page: str) -> list[tuple[str, dict, list[dict]]]:
    parser = _Elements()
    parser.feed(_page(page))
    targets = set().union(*map(_script_targets, page_scripts(page)))
    hidden = []
    for element, ancestors in parser.found:
        names = {f"#{element.get('id')}"}
        names |= {f".{c}" for c in (element.get("class") or "").split()}
        if "hidden" in element or names & targets:
            label = element.get("id") or element.get("class")
            hidden.append((label, element, ancestors))
    return hidden


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("index.html", {"updated-old"}),
        ("plan.html", {"updated-old", "filters", "changes"}),
        ("due.html", {"updated-old"}),
        ("picklist.html", {"updated-old", "ranges"}),
        ("insights.html", {"updated-old"}),
        (
            "status.html",
            {
                "status-content",
                "run-old",
                "failed-step-row",
                "failed-step",
                "run-warnings",
                "run-warnings-empty",
            },
        ),
    ],
)
def test_no_css_rule_shows_a_hidden_element(page, expected):
    hidden = _hidden_elements(page)
    sheets = re.findall(r'<link rel="stylesheet" href="([^":]+)">', _page(page))
    rules = [
        (selector.strip(), rule["display"])
        for sheet in sheets
        for selectors, rule in _rules((SITE / sheet).read_text(encoding="utf-8"))
        if "display" in rule
        for selector in selectors.split(",")
    ]

    assert {label for label, _, _ in hidden} == expected
    assert rules
    for label, element, ancestors in hidden:
        for selector, display in rules:
            if display.startswith("none") or not _matches(
                element, selector.split()[-1]
            ):
                continue
            assert any(
                value.startswith("none")
                and _hides(other, element, ancestors)
                and (
                    "!important" in value
                    or _specificity(other) > _specificity(selector)
                )
                for other, value in rules
            ), f"{label}: '{selector}' sets display: {display}"


# ---- Phone ----


def test_the_tiles_go_below_the_name_and_the_weeks_stack_on_a_phone():
    rules = dict(_rules(STYLE))

    assert rules[".header-inner"]["flex-wrap"] == "wrap"
    assert rules[".header-side"]["min-width"] == "min(100%, 340px)"
    assert rules[".weeks"]["flex-wrap"] == "wrap"
    assert rules[".week"]["min-width"] == "0"
    assert rules[".filters"]["flex-wrap"] == "wrap"


def test_a_list_row_wraps_long_text_and_has_no_table():
    rules = dict(_rules(STYLE))

    assert rules[".rows"]["overflow-wrap"] == "anywhere"
    assert "<table" not in _page("picklist.html")
    assert "<table" not in (SITE / "picklist.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("page", (*PAGES, "status.html"))
def test_each_page_sets_the_viewport(page):
    assert 'content="width=device-width, initial-scale=1.0"' in _page(page)


# ---- Data ----


def test_git_has_no_json_file_of_the_site():
    proc = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "site"],
        cwd=SITE.parent,
        capture_output=True,
        text=True,
        check=True,
    )
    files = proc.stdout.split()

    assert "site/index.html" in files
    assert not [name for name in files if name.endswith(".json")]


def test_a_past_day_looks_dim():
    past = dict(_rules(STYLE))[".pairing-row.past"]

    assert past["border-style"] == "dashed"
    assert past["color"] == "var(--muted)"
