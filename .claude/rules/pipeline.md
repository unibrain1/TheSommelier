---
paths: ["*.sh", "scripts/**", "tests/**", "config/**", "site/**", ".env.sample"]
---

# Pipeline rules

## Pipeline contracts

- Pipeline step exit codes: 0 complete, 1 failed, 3 partial with the output written. `pipeline.sh` counts exit 3 as a warning in the success ping. `generate_notes.py`, `enrich_menu.py` and `fetch_community_notes.py` use 0, 3 and 1 (the fetch also 4), and `pipeline.sh` counts exit 1 from them as a warning too, not a stop. `fetch_community_notes.py` exits 4 for a corrupt `community_notes.json` (not UTF-8, not JSON, not a JSON object, or a note of the wrong shape) and does not write over it. An integer score outside 0 to 100 is read as `null`, not as corrupt. With the feature off, `pipeline.sh` runs `fetch_community_notes.py --check` and counts a run-level warning: exit 4 for a corrupt cache, exit 5 for a cache that cannot be read, and "check failed" for any other non-zero code. `pipeline.sh` counts exit 4 as the warning "Community notes cache is corrupt". A cache that cannot be read stays exit 1. `generate_plan.py` and `generate_notes.py` read the cache through `fetch_community_notes.load_cache`, which gives `{}` and a warning for a cache that cannot be read or is corrupt. `send_digest.py` uses 3 for a stale `digest.json`, 4 for a send that the SMTP server refused for some recipients, and 5 for a send whose sent date it could not save (5 wins over 4). For 4 and 5 it writes the ping text to the `--ping-message-file` file. On the scheduled run, `send_digest.sh` sends a fail ping for each non-zero exit. With the optional `HEALTHCHECK_DIGEST_URL`, the scheduled send pings that check (success on exit 0) instead of `HEALTHCHECK_URL`. `generate_digest.py` writes `digest.json` and `digest.html` to `DATA_DIR` through a temporary file and `replace()`. `send_digest.py` reads them there. They hold the bottle location, so they must not go to `SITE_DIR`. `sync.sh` maps the `flock` exit code 75 (a skipped run) to exit 0 after it logs the skip.
- `scripts/record_history.py` runs after the parse step and writes the cellar of the day to `$DATA_DIR/history.db`. The history cannot be made again, so do not delete or rebuild the file. A failure is a run-level warning, not a stop. It exits 1 when it cannot read the inventory or write the database, or when the inventory is empty or has a wine with no ID.
- Pairing scores: `"good"`, `"partial"`, `"poor"`, `"neutral"`
- `pipeline.sh` has all shared logic; `fetch.sh` and `fetch_docker.sh` are thin wrappers. In the container, `sync.sh` runs `fetch_docker.sh` under the lock `/tmp/sync.lock` for the scheduled and the first sync. It logs a skipped run and exits 0
- The schedule is regenerated from scratch every pipeline run, and notes carry over (`reuse_notes()`) — do not edit `plan.json` by hand. The one permitted edit is to remove `note` values from the live `plan.json`, to get new notes (see `docs/operations.md`)
- `scripts/run_status.py` writes `$SITE_DIR/status.json` for the site page `status.html` (the Status page). `pipeline.sh` collects events (`mark`, `warn_feature` and `step_result` for a feature, `add_warning` for a run-level warning) and gives them to the script on stdin. A failed step that belongs to one feature (`STEP_FEATURES` in `run_status.py`) marks that feature `failed`, when the feature is on. A failed write removes the old `status.json`. A complete run calls `run_status.py complete` before the success ping. The EXIT trap calls `run_status.py failed <step>` before the fail ping. The feature results are `ok`, `warning`, `failed`, `off` and `not run`. A bad event line stops the script with exit 1. The file holds feature names, reasons and warning text, never a value of a setting. The file also holds `next_run`, the next due time from `SYNC_SCHEDULE` as an ISO time. It is `null` when the time cannot be computed. The file never holds the cron text.
- Plan staged to `$DATA_DIR/plan.json`, only published to `$SITE_DIR` when the run completes. A week can have no note. `DATA_DIR` defaults to `/data`. `SITE_DIR` defaults to `$DATA_DIR/site`. `bash fetch.sh` sets them to the `data/` and `site/` folders of the repo. `docker-compose.yml` sets none of them. In the container the defaults `/data`, `/data/site` and `/config` apply.
- `DATA_DIR` holds the full `plan.json` and `pairing_suggestions.json`, with each bottle location. `pipeline.sh` makes each public copy with `stage_public`, which runs `scripts/public_json.py <file>`. It makes both copies first and publishes `plan.json` last. The script removes each `location` key at any depth. A failure logs `ERROR: Publish failed`, stops the sync and keeps the old published plan. `thisweek.py` and `today.py` read the public copies. `report.json` has no location, so `cp` publishes it.
- At the start of each sync, before the settings check, `pipeline.sh` deletes `digest.json`, `digest.html` and their temporary files from `SITE_DIR`. The first complete sync after an upgrade replaces the old plan, pairing and Home Assistant files.
- `parse_inventory.py` and `insights_data.py` read the exports with `read_export()` in `scripts/wine_utils.py`. A quote is an ordinary character. `read_export()` fails on a missing column, and on a row with more or fewer cells than the header. `parse_inventory.py` then prints `ERROR:` to stderr with the file name and no cell value, and exits 1 with no output. `pipeline.sh` logs `ERROR: Inventory parse failed`, and the old plan stays published.
- `scripts/settings.py` is the one place for env rules: required variables, defaults, `DATA_DIR`, `SITE_DIR`, `CONFIG_DIR` and the on/off rule of each feature. Do not read `os.environ` for settings in other scripts. Shell scripts use `settings.py check|enabled|get`. A feature turns on when all its settings are present and valid. Only `home_assistant` has a `<FEATURE>_ENABLED` flag. A flag set to false or to a value that is not valid turns the feature off. A feature with no settings (`home_assistant`) turns on only when its flag is a true value (`true`, `1` or `yes`). A flag in `settings.REMOVED_FLAGS` has no effect, and `check` warns. The `claude` feature has no flag. It turns on when exactly one of `ANTHROPIC_API_KEY` (API key mode) and `CLAUDE_CODE_OAUTH_TOKEN` (subscription mode) is set. With both set it is off, and `check` warns. `settings.claude_env()` is an allow list. It gives the `claude` subprocess only the system, locale, proxy and Claude CLI variables, plus the key of the chosen mode. No other secret reaches it. An `op://` value counts as not resolved.
- `scripts/page_data.py <inventory.json> <plan.json>` prints `cellar.json` (`held`, `due`, `changes`). `pipeline.sh` publishes it after `plan.json`, through a temporary file, also with the menu off. A failure gives no output and a non-zero exit. Then `pipeline.sh` removes the old `cellar.json`, adds a run-level warning and continues, so a failure of `page_data.py` leaves no old counts next to a new plan. The file is public and holds no location, value, price or setting.
- `diff_plans()` in `generate_plan.py` compares the dates of each wine, not the week numbers, because each Monday moves every week number. A week with no valid date uses its week number. A week before the first date of the new plan is not a removal, unless it is the first half of a move.
- `changes` in `cellar.json` counts the wines that entered or left the plan in the last 7 days. A move to another week does not count.
- `scripts/insights_data.py BOTTLES_TSV INVENTORY_TSV` prints `insights.json` for the Cellar Insights page. It exits non-zero and prints nothing when a column the page needs is missing from an export, when a row has more or fewer cells than the header, when `bottles.tsv` has no rows and the inventory has rows, when a date in `bottles.tsv` is not blank and is not `M/D/YYYY` or is before 1900 (only when both exports have rows), or when `CELLAR_HISTORY_START` is not valid. A removed bottle with a `PurchaseDate` and no `ConsumptionDate` counts as held and gives a warning. A bottle with no `PurchaseDate` is not in the history of bottles held or bought, and gives a warning. The script gives these two warnings only when the inventory has rows. An inventory with no rows gives exactly `{"schema": 1, "empty": true}`. A sync never publishes this marker, because an empty inventory stops the sync at the plan step. `pipeline.sh` publishes `insights.json` after `cellar.json`, through a temporary file, with mode 644. When `bottles.tsv` is missing, the publish step removes the old `insights.json` and adds no warning. A failed build removes the old file and adds a warning. The file is public. It holds counts, the total estimated value, and the names of grapes, regions and producers. It holds no wine name, location, bin, price or store.
- `CELLAR_HISTORY_START` (`YYYY-MM-DD`, from 1900, not in the future) is optional and sets the first day of the Cellar Insights history. The bottles held that day count as opening stock. Events count only after that day. With no value, the history starts at the first purchase. It changes only `insights.json`, not `history.db`. `settings.history_start()` reads it, and `check` warns when it is not valid.
- Composite scoring in `scripts/scoring.py` — `composite_score()` combines: window position (50%), seasonal fit (25%), diversity (10%), CT quality (10%), community signals (5%). Lower score = schedule sooner.
- Community signals use RSS note data: recent score drift, note velocity, text-based window drift detection
- Plan labels show best available critic score: WA → WS → BH → AG → JR → JS → JG → CT
- `scoring.py` also owns `seasonal_score()` and red-subtype helpers (moved from `generate_plan.py` to avoid circular imports)

## Plan Generation Rules

Implemented in `scripts/generate_plan.py`:

- Cadence: 1 bottle/week, 52 weeks, starting current Monday
- Plan order: evolution tracks, then holidays, reserve their weeks first. Weeks 1–8 take past-peak and expiring wines. Weeks 9–16 also take wines that expire soon. Weeks 17–52 use the composite score. Inside a stage, the best composite score wins. A week with no bottle for its stage takes the best other wine.
- Long-ager hold: BeginConsume > current_year + 2, or hold back 2 if 3+ bottles
- Seasonal: sparkling/rosé/white for spring-summer, bold reds for fall-winter
- Holidays and evolution tracks come from two optional YAML files in `CONFIG_DIR`: `holidays.yaml` and `evolution_tracks.yaml`. `CONFIG_DIR` defaults to `/config`, and `bash fetch.sh` uses `config/`. Git ignores both files, because they hold personal data. `scripts/plan_file.py` loads and checks them. No holidays file gives the default holidays. No tracks file gives no tracks. A field that is not valid stops the run.
- Samples at `config/holidays.yaml.sample` and `config/evolution_tracks.yaml.sample`.

## CellarTracker Data Sources

- `Table=Inventory` — bottles, varietals, types, scores (CT community + pro critics: WA, WS, BH, AG, JR, JS, JG), purchase data, valuation (system of record)
- `Table=Notes` — user's tasting notes (augments Claude-generated notes)
- `Table=FoodTags` — user's food pairing tags (augments pairing suggestions)
- `Table=Consumed` — consumption history (non-fatal; continues without if fetch fails)
- `Table=Bottles` — one row for each bottle, past and present, with the purchase and removal dates and the valuation. It feeds only `insights.json` (non-fatal; the fetch warns and removes `bottles.tsv`)
- CellarTracker answers a rejected login with HTTP 200, so `curl -f` does not catch it. `ct_fetch` treats a reply that holds `not logged into CellarTracker` and has no tab in its first line as a failed fetch, and removes the file. This applies to all five tables. `Inventory` stops the run. `Notes`, `FoodTags`, `Consumed` and `Bottles` warn and continue
- `rssnote.asp` RSS feed — community tasting notes for wines in your cellar (up to 200 items per fetch, cumulative cache at `$DATA_DIR/community_notes.json`). Needs `CT_COMMUNITY_NOTES_RSS` (the URL holds the `CK` token). Non-fatal; continues without if unavailable.

## Google Calendar Integration

- Optional. The `menu` feature turns on when `GOOGLE_CALENDAR_ICS_URL` is set and valid (http/https URL). No `_ENABLED` flag
- Menu data from Paprika-managed calendar via secret .ics URL
- `GOOGLE_CALENDAR_ICS_URL` in `.env`
- Menu off: no fetch, parse, enrichment or pairing. The run removes old `menu.ics`, `menu.json` and `pairing_suggestions.json`. `today.json` has `meal: null`. The digest sends no mail
- Menu on: a failed fetch stops the run
- UTC timestamps converted to Pacific time (`America/Los_Angeles`)
- Keywords extracted using `wine_keywords.py`

## Wine-Food Pairing Engine ("The Sommelier")

- `wine_keywords.py`: single source of truth for keyword rules + enriched feature rules (protein, preparation, richness, spice, acidity, cuisine)
- `enrich_menu.py`: LLM extracts 13-field structured food features from menu text, cached by text hash
- A meal that Claude answers with no usable field gets the marker `{"not_enriched_on": "YYYY-MM-DD"}` in `menu_enriched.json`. The marker stops a new Claude call on the marker date and the day after it. It expires `MARKER_MAX_AGE_DAYS` (2) calendar days after the marker date. Then `load_cache` drops it and the meal goes to Claude again. A marked meal has `"enriched": null` in `menu_enriched_full.json`, so pairing uses keywords
- Enriched-first fallback: try enriched features, fall back to keyword matching, fall back to neutral
- Home shows "The Sommelier suggests: …" for a suggested bottle, else "planned wine pairs well" for score `good`, else "enjoy the planned wine". Each pairing has a confidence level (high/medium/low)
- Suggestions prioritize urgent bottles in their drinking window
- Each meal gets a unique suggestion
- Varietal-aware: looks up inventory varietal for planned wines to improve matching

## Home Assistant Integration

The Home Assistant pull (REST sensors, `HA_ENABLED`) and its troubleshooting steps are in `docs/home-assistant.md`. Steps for the owner's own server are in the local `deploy` skill, which is not in git.
