# Cellar Insights mockup

The approved design for the Cellar Insights page. The site page follows its
sections, charts and look. Do not design it again.

- JavaScript draws the charts on the site (`site/insights.js`). This mockup
  draws them as inline SVG in `build.py`.
- `style.css` holds the layout and the animations.
- `page.js` holds the count-up numbers, the scroll trigger and the tooltips.

No cellar data is in this folder, because the repo is public.

```bash
python3 build.py bottles.tsv inventory.tsv cellar-insights.html
```

- `bottles.tsv`: the `Table=Bottles` export (tab format).
- `inventory.tsv`: the `Table=Inventory` export with `Location=1`.

The start date of the history is a setting on the site, not a fixed value.
Set `CELLAR_HISTORY_START` to the first day of the history, as `YYYY-MM-DD`.
With no setting, the history starts at the first purchase. See
[configuration](../../configuration.md#environment-variables). The mockup
has its own fixed start date, so do not copy it to the site.
