---
name: pipeline-test
description: Run the full pipeline locally and validate all generated JSON outputs
disable-model-invocation: true
---

# Pipeline Test

Run the full pipeline end-to-end and validate all generated outputs.

## Workflow

1. **Run the pipeline**:

   ```bash
   bash fetch.sh
   ```

   Capture the exit code and full output.

2. **Validate the outputs**:

   ```bash
   python3 .claude/skills/pipeline-validate/validate.py
   # The validator does not check cellar.json. This command does.
   python3 -c 'import json; d = json.load(open("site/cellar.json")); print(sorted(d))'
   ```

   The second command must print `['changes', 'due', 'held']`.

   ```bash
   # The validator does not check insights.json. This command does.
   python3 -c 'import json; d = json.load(open("site/insights.json")); print(sorted(d))'
   ```

   The third command prints `['empty', 'schema']` when the cellar has no bottle rows. Otherwise it prints `['drunk', 'flow', 'grape', 'history', 'opening', 'producers', 'regions', 'schema', 'start', 'stats', 'today', 'types', 'windows']`. A missing `site/insights.json` is not a failure when the log shows the warning `CellarTracker bottles fetch failed`. Any other missing file is a failure.

3. **Launch Playwright** to verify the site renders (if Playwright MCP is available):

   - Run `python3 -m http.server -d site 8080` in the background. The pages cannot fetch JSON from a `file://` URL.
   - Navigate to `http://localhost:8080/index.html`.
   - Take a snapshot of Home. Verify that the four tiles show numbers, and that **This week** and **Next week** show.
   - Open `plan.html`. Verify that the list has 52 rows.
   - Open `due.html`, `picklist.html` and `status.html`. Verify that each page shows its content.
   - Open `insights.html` from the **Insights** tab. Verify that the counts and the charts show, or that the page says there is no data. It must show no error.
   - Verify that the navigation links work.
   - Verify that the console has no JavaScript errors. A 404 for `version.json` is expected, because only the image has that file. With the menu off, a 404 for `pairing_suggestions.json` is also expected. A 404 for `insights.json` is expected when the Bottles fetch failed.

4. **Report results**:

   - Pipeline exit code and any errors from stdout/stderr
   - The validation result
   - Site rendering result (if Playwright was used)
   - Overall: PASS or FAIL with details
   - Stop the HTTP server
