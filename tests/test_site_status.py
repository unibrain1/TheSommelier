"""Static checks of site/status.html and its link in the footer of the other pages.

These checks read the page source, and the "Status page" section of docs/operations.md.
The behavior of the fetch, the run age and the "Old" badge is in test_site_status_js.py,
which runs the page script in node.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
STATUS = REPO / "site" / "status.html"
PAGES = ("index.html", "plan.html", "picklist.html", "due.html", "insights.html")
OPERATIONS_DOC = REPO / "docs" / "operations.md"

RESULTS = ("ok", "warning", "failed", "off", "not run")


def _script(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    blocks = re.findall(r"<script[^>]*>(.*?)</script[^>]*>", text, re.S | re.I)
    assert blocks, f"no <script> in {path}"
    return "\n".join(blocks)


def _function(script: str, name: str) -> str:
    """Return the source of a top-level function, up to its closing brace."""
    start = script.index(f"function {name}(")
    return script[start : script.index("\n}\n", start) + 2]


def test_the_run_age_and_the_old_badge_are_next_to_the_run_time():
    # The node tests make any element that the script asks for, so only this
    # test sees a missing element or a badge that starts visible.
    page = STATUS.read_text(encoding="utf-8")
    assert re.search(
        r'<span id="run-time"></span>\s*'
        r'<span[^>]*id="run-age"[^>]*></span>\s*'
        r'<span[^>]*id="run-old" hidden>Old</span>\s*</dd>',
        page,
    )
    css = (REPO / "site" / "status.css").read_text(encoding="utf-8")
    assert ".status-page [hidden] { display: none !important; }" in css


@pytest.mark.parametrize(
    "sink", ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write")
)
def test_status_page_has_no_html_write(sink):
    assert sink not in STATUS.read_text(encoding="utf-8")


def test_the_failed_step_row_shows_only_for_a_failed_step():
    render = _function(_script(STATUS), "renderStatus")

    assert (
        "document.querySelectorAll('.failed-step-row').forEach(function(el) "
        "{ el.hidden = !hasFailedStep; });"
    ) in render


def test_each_run_warning_is_written_as_text():
    render = _function(_script(STATUS), "renderStatus")
    loop = render[render.index("runWarnings.forEach(function(text) {") :]
    loop = loop[: loop.index("});")]

    assert "li.textContent = asText(text);" in loop


def test_a_feature_entry_that_is_not_an_object_is_skipped():
    render = _function(_script(STATUS), "renderStatus")
    loop = render[render.index("data.features.forEach(function(f) {") :]

    assert loop.index("if (!f || typeof f !== 'object') return;") < loop.index("f.name")


def test_a_run_time_that_is_not_a_string_shows_unknown():
    fmt = _function(_script(STATUS), "formatRunTime")

    assert fmt.index("if (typeof value !== 'string') return 'unknown';") < fmt.index(
        "new Date(value)"
    )


def test_warnings_that_are_not_an_array_show_warnings_not_valid():
    script = _script(STATUS)
    render = _function(script, "renderStatus")

    assert "var WARNINGS_NOT_VALID = 'Warnings not valid';" in script
    assert "} else if (f.warnings !== undefined) {" in render
    assert (
        "var warningsValid = data.warnings === undefined || Array.isArray(data.warnings);"
        in render
    )
    assert render.count("WARNINGS_NOT_VALID") == 2


def test_the_status_message_is_a_live_region():
    tag = re.search(
        r'<p [^>]*id="status-message"[^>]*>', STATUS.read_text(encoding="utf-8")
    )

    assert tag, "no #status-message element"
    assert 'role="status"' in tag.group(0)


def test_the_badge_class_comes_from_a_fixed_map():
    script = _script(STATUS)
    table = re.search(r"var RESULT_CLASS = \{(.*?)\};", script, re.S)

    assert table, "no RESULT_CLASS map"
    keys = re.findall(r"'([^']+)':\s*'status-[a-z]+'", table.group(1))
    assert sorted(keys) == sorted(RESULTS)
    assert "return 'status-muted';" in script
    # Each className is a literal or the map lookup, never a JSON value.
    for line in re.findall(r"\.className = (.*);", script):
        assert line.startswith("'"), line
        assert re.fullmatch(r"'[a-z -]*'( \+ resultClass\(value\))?", line), line


@pytest.mark.parametrize("page", PAGES)
def test_the_footer_of_each_page_links_to_the_status_page(page):
    text = (REPO / "site" / page).read_text(encoding="utf-8")
    footer = text[text.index("<footer>") : text.index("</footer>")]

    assert '<a href="status.html">Status</a>' in footer
    assert text.count("status.html") == 1


def test_the_status_page_links_back_to_home():
    text = STATUS.read_text(encoding="utf-8")

    assert '<a href="index.html" class="back-link">&larr; Back to home</a>' in text


def test_the_late_rule_comes_from_common_js():
    script = _script(STATUS)

    assert '<script src="common.js"></script>' in STATUS.read_text(encoding="utf-8")
    for name in ("isOld", "parseTime", "showVersion"):
        assert f"function {name}(" not in script, name


def _status_doc() -> str:
    text = OPERATIONS_DOC.read_text(encoding="utf-8")
    start = text.index("\n## Status page\n")
    return text[start : text.index("\n## ", start + 1)]


def test_the_status_doc_names_the_run_age():
    assert "min ago" in _status_doc()


def test_the_status_doc_names_the_old_badge():
    assert re.search(r'"Old"|\*\*Old\*\*', _status_doc())
