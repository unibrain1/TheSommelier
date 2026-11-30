"""Static checks of site/status.html and its link in site/index.html.

The site has no JS test runner. These checks read the page source.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
STATUS = REPO / "site" / "status.html"
INDEX = REPO / "site" / "index.html"

RESULTS = ("ok", "warning", "failed", "off", "not run")
SHOW_NO_DATA = "showNoData();"


def _script(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    blocks = re.findall(r"<script[^>]*>(.*?)</script[^>]*>", text, re.S | re.I)
    assert blocks, f"no <script> in {path}"
    return "\n".join(blocks)


def _status_fetch(script: str) -> str:
    """Return the statement that starts with fetch('status.json'."""
    start = script.index("fetch('status.json'")
    end = script.index("});\n", script.index(".catch(", start))
    return script[start : end + len("});")]


def _not_ok_branch(fetch: str) -> str:
    start = fetch.index("if (!r.ok) {")
    return fetch[start : fetch.index("}", start) + 1]


def _catch(fetch: str) -> str:
    return fetch[fetch.rindex(".catch(") :]


def _function(script: str, name: str) -> str:
    """Return the source of a top-level function, up to its closing brace."""
    start = script.index(f"function {name}(")
    return script[start : script.index("\n}\n", start) + 2]


@pytest.mark.parametrize(
    "sink", ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write")
)
def test_status_page_has_no_html_write(sink):
    assert sink not in STATUS.read_text(encoding="utf-8")


def test_status_fetch_skips_the_cache():
    fetch = _status_fetch(_script(STATUS))

    assert fetch.startswith("fetch('status.json', { cache: 'no-store' })")


def test_a_missing_status_file_shows_no_run_data_and_warns():
    script = _script(STATUS)
    branch = _not_ok_branch(_status_fetch(script))

    assert SHOW_NO_DATA in branch
    assert "console.warn(" in branch
    assert "showMessage('No run data');" in _function(script, "showNoData")


def test_a_fetch_or_json_error_shows_no_run_data_and_warns():
    catch = _catch(_status_fetch(_script(STATUS)))

    assert SHOW_NO_DATA in catch
    assert "console.warn(" in catch


def test_data_with_no_features_array_shows_no_run_data():
    fetch = _status_fetch(_script(STATUS))
    check = fetch[fetch.index("if (!data || !Array.isArray(data.features))") :]

    assert check.index(SHOW_NO_DATA) < check.index("renderStatus(data)")


def test_a_render_error_shows_status_data_not_valid_and_logs_an_error():
    script = _script(STATUS)
    fetch = _status_fetch(script)
    check = fetch[fetch.index("if (!data || !Array.isArray(data.features))") :]
    guarded = check[check.index("try {") : check.index("});")]
    handler = _function(script, "showRenderError")

    # The render runs in its own try, so its error does not reach the fetch catch.
    assert re.search(
        r"try \{\s*renderStatus\(data\);\s*\} catch \(e\) \{\s*showRenderError\(e\);\s*\}",
        guarded,
    )
    assert "showMessage('Status data not valid');" in handler
    assert "console.error(" in handler
    assert "No run data" not in handler
    assert "Status data not valid" not in _function(script, "showNoData")
    assert "showRenderError" not in _catch(fetch)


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


def test_index_links_to_the_status_page_as_a_tab():
    text = INDEX.read_text(encoding="utf-8")
    tabs = text[text.index('<div class="year-tabs">') :]
    tabs = tabs[: tabs.index("</div>")]

    assert re.search(r'<a href="status\.html" class="year-tab"[^>]*>Status</a>', tabs)
