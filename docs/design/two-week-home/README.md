# Two-week home page mockup

The design for the home page, the Due soon list, the Plan page and the Pick
List of issue #249. Build the pages from this code. Do not design them again.

`build.py` holds the layout, the colors and the screen logic. It writes one
Design canvas file (`.dc.html`), which runs in a Claude Design canvas. It does
not open on its own in a browser. `logo.png` is `site/logo.png`.

No cellar data is in this folder, because the repo is public.

```bash
python3 build.py ../../../site ../../../data Main.dc.html
```

The input files are `plan.json` and `pairing_suggestions.json` from the site
folder, and `inventory.json` from the data folder.

The mockup differs from #249 in these places:

- The "Changes" tile counts the changes of the last sync, not of the last 7 days.
- Past days of this week are not dimmed.
- The update time is fixed text.
- The year for "Due soon" is fixed at 2026.
- A pairing with no confidence value in the data shows a sample one.
- The Insights and Status screens are placeholders.
