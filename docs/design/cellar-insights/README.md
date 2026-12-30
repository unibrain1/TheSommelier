# Cellar Insights mockup

The approved design for the Cellar Insights page. Build the page from this
code. Do not design it again.

- `build.py` makes the charts as inline SVG from two CellarTracker exports.
- `style.css` holds the layout and the animations.
- `page.js` holds the count-up numbers, the scroll trigger and the tooltips.

No cellar data is in this folder, because the repo is public.

```bash
python3 build.py bottles.tsv inventory.tsv cellar-insights.html
```

- `bottles.tsv`: the `Table=Bottles` export (tab format).
- `inventory.tsv`: the `Table=Inventory` export with `Location=1`.

History starts on 2022-04-04. The cellar started over with a bulk import on
that date, so earlier records are not used.
