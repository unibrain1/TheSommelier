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
   ```

3. **Launch Playwright** to verify the site renders (if Playwright MCP is available):

   - Run `python3 -m http.server -d site 8080` in the background. The pages cannot fetch JSON from a `file://` URL.
   - Navigate to `http://localhost:8080/index.html`.
   - Take a snapshot and verify:
     - The plan table has rows
     - The tab navigation works
     - No JavaScript errors in the console

4. **Report results**:

   - Pipeline exit code and any errors from stdout/stderr
   - The validation result
   - Site rendering result (if Playwright was used)
   - Overall: PASS or FAIL with details
   - Stop the HTTP server
