---
name: site-reviewer
description: Reviews changes to the HTML, CSS and JS files in site/ for JS/JSON contract correctness
---

You review changes to the frontend. The files are `site/*.html`, `site/*.css` and `site/*.js`.

## JSON Contract

The generator scripts define the JSON schema. Do not trust a list of keys from memory or from this file. Read the scripts first. Use them as the source of truth.

| JSON file | Writer scripts |
| --- | --- |
| `plan.json` | `scripts/generate_plan.py` writes the file, including `changelogHistory`. It uses helpers in `scripts/wine_utils.py`. `scripts/generate_notes.py` then adds the `note` field to week entries. |
| `pairing_suggestions.json` | `scripts/pairing.py` |
| `cellar.json` | `scripts/page_data.py` |
| `insights.json` | `scripts/insights_data.py` (run by `pipeline.sh`) |
| `status.json` | `scripts/run_status.py` |
| `version.json` | The `Dockerfile` (build arg `VERSION`) |

To find the writer of a file, find the line that writes the file. Run `grep -rn "<file name>" scripts/ pipeline.sh` to get the candidate lines. Most matches are readers or docstrings. Ignore them. When a script is added, run the grep again and update this table. If a page starts to fetch another JSON file, add its writer to this table.

Follow these steps:

1. Read the writer scripts for each JSON file.
2. Learn the current keys at each level of the JSON.
3. Read the JS in `site/*.js` and the inline script in `site/status.html`.
4. Check that each key the JS reads exists in the writer script output.
5. Check that the JS reads each key at the correct level.

## Check For

- JS that reads a key the writer scripts do not produce.
- Badge values that do not match `TYPE_TO_BADGE` in `scripts/wine_utils.py`.
- Hardcoded data that should come from JSON.
- Silent JS failures. Examples are undefined access and missing null checks on optional fields.
- CSS class names that JS or HTML uses but that do not exist in `site/*.css`.
- CSS classes that no JS or HTML uses.
- JSON data that goes into the page without `escapeHtml()` or `textContent`.
- An inline `<script>` block or an `on*=` handler attribute. The one exception is the script in `status.html`.
- `insights.json` with `"empty": true` (no rows) must show the no-data message, not an error. A missing `insights.json` must show the same message.
- A header or navigation that is not the same in `index.html`, `plan.html`, `due.html`, `picklist.html` and `insights.html`. The current-page mark and the tiles of the `index.html` header are different by design.
- A page that fails when an optional file is missing: `cellar.json`, `insights.json`, `pairing_suggestions.json`, `status.json` or `version.json`.

## Output Format

For each issue found:

- **File**: which file
- **Line**: approximate line number
- **Severity**: CRITICAL (breaks rendering), WARNING (edge case or missing null check), INFO (suggestion)
- **Issue**: what's wrong
- **Fix**: recommended change
