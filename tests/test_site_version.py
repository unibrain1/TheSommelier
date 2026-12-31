"""Checks of the version footer of the site pages."""

import re
from datetime import datetime, timezone

import pytest

from tests.js_harness import SITE, json_file, page_scripts, run_page

NOW = datetime(2026, 4, 15, 17, 0, tzinfo=timezone.utc)
# The harness has no fake for the DOM calls of status.html. For that page, the static
# checks below apply, and the function is the same.
PAGES = ("index.html", "plan.html", "due.html", "picklist.html", "insights.html")
ALL_PAGES = (*PAGES, "status.html")
VERSION = "return page.texts('#app-version')[0];"


def _page(page: str) -> str:
    return (SITE / page).read_text(encoding="utf-8")


@pytest.mark.parametrize("page", ALL_PAGES)
def test_the_footer_shows_unknown_until_the_version_loads(page):
    footer = re.search(r"<footer>(.*?)</footer>", _page(page), re.S)

    assert footer, page
    assert '<span id="app-version">unknown</span>' in footer.group(1)


@pytest.mark.parametrize("page", ALL_PAGES)
def test_the_footer_comes_before_the_script_that_fills_it(page):
    text = _page(page)

    # A footer after the script can be missing when the fetch resolves.
    assert text.index('id="app-version"') < text.index("<script")


@pytest.mark.parametrize("page", ALL_PAGES)
def test_only_common_js_loads_the_version(page):
    common, *rest = page_scripts(page)

    assert common.count("fetchOptional('version.json')") == 1
    assert "version.json" not in "".join(rest)


def test_the_status_page_calls_show_version():
    assert re.search(r"^showVersion\(\);$", page_scripts("status.html")[-1], re.M)


@pytest.mark.parametrize("page", PAGES)
def test_the_footer_shows_the_version(page):
    files = {"version.json": json_file({"version": "9.8.7"})}

    assert run_page(page, files, VERSION, now=NOW) == "9.8.7"


@pytest.mark.parametrize(
    "response",
    [
        None,
        {"reject": True},
        {"body": "{not json"},
        json_file(None),
        json_file({}),
        json_file({"version": ""}),
        json_file({"version": 4}),
        json_file({"version": "9.8.7"}, status=500),
    ],
)
def test_a_missing_or_bad_version_keeps_unknown(response):
    files = {} if response is None else {"version.json": response}

    assert run_page("plan.html", files, VERSION, now=NOW) == "unknown"
