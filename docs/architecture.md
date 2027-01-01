# Architecture

How the sync builds the plan, how it ranks wines, how it pairs wine with food, and how to work on the code.

[Back to the README](../README.md)

## Sync steps

`pipeline.sh` runs these steps in order:

1. Check the settings.
2. Fetch your CellarTracker inventory, notes, food tags, consumption history and bottle export. If the menu feature is on, also fetch your Google Calendar menu. If it is off, remove the menu and pairing suggestion files of earlier runs.
3. Read the inventory, the consumption history and the menu into JSON files.
4. Save a snapshot of the cellar for the day in `history.db` in the data folder, so that the [cellar history](#cellar-history) grows over time.
5. If the community notes feature is on, fetch the CellarTracker community notes. If it is off, check the saved notes file.
6. Build a 52-week plan from drinking windows, seasons, evolution tracks and holidays. Copy the tasting note of each week from the last plan when the week holds the same wine with the same urgent, evolution and occasion marks.
7. If Claude is on, ask Claude for a note for each other week.
8. Compare the plan with your inventory.
9. If the menu and Claude features are on, ask Claude for the food details of each new meal.
10. If the menu feature is on, suggest a pairing for each meal.
11. Publish the plan, the comparison report and the pairings to the site. The public copies of the plan and the pairings hold no bottle location or bin. If the sync cannot make a public copy, the run stops, and the old published file stays. Then make `cellar.json`, the counts and lists for the pages. If this fails, remove the old `cellar.json`, add a warning and continue. Then make `insights.json` from the bottle export and the inventory. If the bottle export is missing, remove the old `insights.json`. If the build fails, remove it and add a warning. The run continues in both cases.
12. If Home Assistant is on (`HA_ENABLED`), write `thisweek.json` and `today.json` from the public copies. If it is off, remove them.
13. Write the morning digest files to the data folder. The site does not serve them.
14. Write `status.json` for the [status page](operations.md#status-page).
15. If `HEALTHCHECK_URL` is set, ping Healthchecks.io.

A step that the sync needs stops the run when it fails. If the run stops before step 11, the site keeps the last plan. If it stops after step 11 copies the plan, the site already has the new plan. An optional step that fails adds a warning, and the run continues. When a step stops the run, the sync writes `status.json` if the site folder exists. If `HEALTHCHECK_URL` is set, it then sends the fail ping.

The digest email is not a sync step. `send_digest.sh` sends it on its own schedule.

The sync builds the schedule again from scratch each time. CellarTracker is the source of all wine data. New data does not change a kept tasting note. The sync does not keep a note when the data changes the wine's urgent, evolution or occasion mark. Scripts with fixed rules do the planning.

## Cellar history

`history.db` is a SQLite database. Its `snapshot` table has one row for each wine for each day, with the quantity, estimated value, drinking window and CellarTracker score. The last sync of a day replaces the earlier rows of that day. CellarTracker cannot give this history again, so include the data folder in your backups. If the sync cannot save the snapshot, it shows a warning and continues.

`CELLAR_HISTORY_START` does not change `history.db`. It sets the first day of the Cellar Insights data only. See [Cellar Insights](operations.md#cellar-insights).

## Data sources

| Source | Data | Without it |
| --- | --- | --- |
| CellarTracker inventory | Bottles, varieties, scores, drinking windows, quantities | The run stops. |
| CellarTracker notes and food tags | Your tasting notes and food pairings | The run continues with a warning. |
| CellarTracker consumption history | The bottles that you drank | The run continues with a warning. |
| CellarTracker bottle export (`Table=Bottles`) | Purchase and removal dates, for the Cellar Insights page | The run continues with a warning. The Insights page has no data. |
| CellarTracker community notes feed | Notes of other users | With the feature on, the run continues with a warning. |
| Google Calendar `.ics` URL | Your menu | With the feature off, no pairings. With the feature on, a failed fetch stops the run. |
| Claude | Tasting notes and food details | No new notes, and keyword matching for new meals. |

CellarTracker answers a rejected login with a "not logged in" page, not with an HTTP error. The sync finds this page, and the fetch of that table fails.

## Scripts and published files

The shell scripts:

- `pipeline.sh` holds the sync steps. `fetch.sh` (checkout) and `fetch_docker.sh` (container) run it.
- `entrypoint.sh` starts the web server and the schedules in the container. `sync.sh` runs one sync under a lock.
- `send_digest.sh` sends the digest email.
- `scripts/smoke-test.sh` checks a new image before it gets a tag. `scripts/check-release-notes.sh` checks the release notes before a release.

The Python scripts in `scripts/`:

| Script | Job |
| --- | --- |
| `settings.py` | All environment rules. |
| `parse_inventory.py`, `parse_consumed.py`, `parse_menu.py` | Read the downloaded files. |
| `record_history.py` | Save the daily snapshot of the cellar. |
| `fetch_community_notes.py` | Fetch and save the community notes. |
| `generate_plan.py`, `scoring.py`, `plan_file.py` | Build the plan. |
| `generate_notes.py` | Ask Claude for tasting notes. |
| `compare.py` | Compare the plan with the inventory. |
| `insights_data.py` | Make `insights.json` for the Cellar Insights page. |
| `public_json.py` | Make a public copy of a JSON file, with no `location` key. |
| `enrich_menu.py`, `pairing.py`, `wine_keywords.py` | Pair wine with food. |
| `thisweek.py`, `today.py` | Make the Home Assistant files. |
| `generate_digest.py`, `send_digest.py` | Make and send the digest email. |
| `page_data.py` | Make `cellar.json` for the site pages. |
| `run_status.py`, `healthcheck.py`, `container_health.py` | Report the run state. |
| `wine_utils.py` | Shared helpers, for example the strict reader of the CellarTracker exports. |

The site serves the pages from the `site/` folder of the code. The pages have no build step:

- `common.js` holds the shared code, for example the header, the **Old** rule and the pick list.
- `index.html`, `plan.html`, `due.html`, `picklist.html` and `insights.html` each load `common.js` and one script of their own. `insights.html` also loads `insights.css`.
- `status.html` loads `common.js` and keeps its own inline script.
- The header and the navigation are static HTML in each page. `tests/test_site_markup.py` keeps them the same. Only the header of `index.html` also has the tiles.

[Pages](features.md#pages) tells what each page shows.

The sync writes these files to the site folder:

| File | Content |
| --- | --- |
| `plan.json` | The 52-week plan. It holds no bottle location or bin. |
| `report.json` | The comparison of the plan and the inventory. |
| `cellar.json` | The bottles held, the wines due soon and the plan changes of the last 7 days. It is public. |
| `insights.json` | The data of the Cellar Insights page. It is public. It holds no wine name, location, bin, price or store. |
| `pairing_suggestions.json` | The pairings, with the menu feature on. It holds no bottle location or bin. |
| `thisweek.json`, `today.json` | The Home Assistant data, with Home Assistant on. |
| `status.json` | The result of the last sync. |

The data folder keeps the full `plan.json` and `pairing_suggestions.json`, with the bottle locations. It also keeps `digest.json` and `digest.html`, the next digest email. The site does not serve the data folder.

## How wines are ranked

The sync ranks the bottles in your cellar and schedules one wine for each of 52 weeks. The rank has five parts:

| Part | Weight |
| --- | --- |
| Drinking window | 50% |
| Seasonal fit | 25% |
| Diversity | 10% |
| CellarTracker rating | 10% |
| Community signals | 5% |

### Drinking window

This part matters most. It compares the current year with the drinking window from CellarTracker.

- **Past peak.** The wine is fading. This part ranks it first, and more so for each year past its window, up to 6 years.
- **In the window.** The rank from this part rises to the middle of the window and then falls. The [scheduling order](#scheduling-order) gives the first 16 weeks to wines that are past peak or expire soon. If there are more of these wines than free weeks, some come later.
- **Before the window.** The wine is not ready. This part ranks it low, and lowest when it is 3 or more years from its window.

When CellarTracker gives a wine no window at all, the plan uses a default window:

| Wine | Default window |
| --- | --- |
| No vintage, or a vintage before 2000 or after this year | This year to 2 years from now |
| Sparkling | Vintage to 5 years after |
| Sweet or dessert | Vintage to 20 years after |
| Rosé | Vintage to 3 years after |
| White | Vintage to 5 years after |
| Red | 2 to 8 years after the vintage |
| Other | Vintage to 5 years after |

### Seasonal fit

In spring and summer, sparkling, rosé and white wines and light reds rank best. Bold reds, such as Cabernet Sauvignon or Syrah, rank low, and other reds rank in the middle. In fall and winter, all reds rank best, sparkling and white wines rank in the middle, and rosé ranks low. The light reds are Pinot Noir, Bardolino, Barbera, Dolcetto and Gamay.

### Diversity

The plan avoids the same wine, producer or variety in close weeks. A match with a wine from the last 4 weeks lowers the score. The penalty is largest for the same wine, smaller for the same producer, and smallest for the same variety. It fades each week.

### CellarTracker rating

A higher community rating gives a small boost. A wine without a rating counts as 88 points. This part has little weight, so urgency and season matter far more than ratings.

### Community signals

The CellarTracker community notes add a small signal. It uses recent score changes, how fast new notes arrive, and notes that suggest the drinking window has moved. Without the [community notes feature](features.md#cellartracker-community-notes) and without saved notes from an earlier run, this part has no effect.

### Scheduling order

The sync fills the plan in three stages, so the most urgent bottles get a place first:

1. **Weeks 1–8** — Past-peak and expiring wines.
2. **Weeks 9–16** — Wines that expire soon also join.
3. **Weeks 17–52** — All other wines, ranked by score.

A week with no bottle for its stage takes the best other wine.

Evolution tracks and holidays reserve their weeks first. See [Plan configuration](plan-configuration.md).

### Bottles that the plan holds back

The plan never schedules some bottles, even if they score well:

- **Long-agers.** A wine that is more than 2 years from its drinking window waits.
- **Far end year.** A wine with no start year and an end year more than 2 years ahead waits.
- **Many bottles.** If you have 3 or more bottles of one wine, the plan holds back 2 of them.

## Food-wine pairing

The sync compares your meal plan with your cellar. For each meal, it scores the wine that the plan has for that week. If that wine does not match, or matches only in part, the sync looks for a better bottle. The sync uses the variety of the planned wine to improve the match.

Home shows one of these for each meal of this week and next week:

- **The Sommelier suggests:** a better bottle from your cellar.
- **planned wine pairs well**, when the planned wine matches the meal.
- **enjoy the planned wine**, in all other cases.

For a suggested bottle:

- Bottles that need drinking soon come first. Then the higher CellarTracker rating counts.
- Each meal gets a different suggested bottle.
- The sync does not suggest dessert or sweet wines, wines whose window starts after next year, or wines with no drinking window in CellarTracker.

Each pairing shows a confidence level: high, medium or low. With Claude details, 4 or more scored details give high, 2 or 3 give medium, and 1 gives low. Keyword matching gives medium. A meal with no food words and no details is low.

If Claude is on, it reads the menu title of each new meal for details such as the protein, the preparation and the richness. The sync saves the details by the title, so a meal with the same title needs no new call. Without Claude, a new meal uses keyword matching of the title and description. A meal that Claude read before keeps those details while its date and title stay the same.

Some meals have nothing to pair, for example a meal out. When Claude answers for a meal but gives no usable detail, the sync saves a marker for the title. On the marker date and the day after it, the sync does not send that meal to Claude again. On the second day after the marker date, it tries again. To clear all markers, delete `menu_enriched.json` from the data folder. The next sync then sends each meal on the menu to Claude again.

To write meal entries that pair well, see [Write menu entries](menu.md#write-menu-entries).

## Develop and test

Use a checkout to develop, or to build the image yourself. To run the published image, use [Run with Docker](../README.md#run-with-docker).

### Prerequisites

- Python 3.14, the version that CI and the image use
- `curl` and `jq`, which the sync scripts run
- [Node.js](https://nodejs.org) (`node`) — required for the tests of the site pages. These tests run the page scripts in `node`. Without `node`, they fail. They do not skip.
- A [CellarTracker](https://www.cellartracker.com) account
- A Google Calendar with meal plans — optional, for menu pairing, see [Menu plan](menu.md)
- [1Password CLI](https://developer.1password.com/docs/cli/) (`op`) — optional, only to run `op run` with secret references, see [Keep secrets in 1Password](configuration.md#keep-secrets-in-1password)
- [Paprika](https://www.paprikaapp.com) — optional, syncs meal plans to Google Calendar
- [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code) (`claude`) — optional, for tasting notes. Set `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`, see [Claude login](features.md#claude-login). `bash fetch.sh` also gets the variables that your shell exports. An `ANTHROPIC_API_KEY` in your shell profile turns the notes on and puts the runs on your API bill. If `.env` also sets `CLAUDE_CODE_OAUTH_TOKEN` and `fetch.sh` reads `.env`, both keys are set and the feature is off. `fetch.sh` reads `.env` when `USERNAME` or `PASSWORD` is not in the shell. Then each value in `.env` replaces the same variable in the shell.

### Set up and run

The scripts run `python3`. Make a virtual environment in `.venv`, so that `python3` finds the packages when the environment is active:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt pytest
cp .env.sample .env
cp config/holidays.yaml.sample config/holidays.yaml
cp config/evolution_tracks.yaml.sample config/evolution_tracks.yaml
# Edit .env with your values (see docs/configuration.md)
# Edit config/holidays.yaml and config/evolution_tracks.yaml for your cellar
```

```bash
bash fetch.sh
# Serve the site:
python3 -m http.server -d site 8080
```

### Run the tests

```bash
.venv/bin/python -m pytest tests/ -q --tb=short
```

The tests in `tests/test_docker_image.py` build and run the image. They take minutes, so they run only when you set `SOMMELIER_DOCKER_TESTS=1` and Docker is running:

```bash
SOMMELIER_DOCKER_TESTS=1 .venv/bin/python -m pytest tests/test_docker_image.py -q --tb=short
```

CI runs both on each pull request and on each push to `main` and to a `milestone/**` branch (`.github/workflows/ci.yml`). The test that needs `SOMMELIER_CLAUDE_TEST_TOKEN` stays skipped in CI.

### Build the image

Build and run the image from the checkout. `docker-compose.yml` has `build: .` and `env_file: .env`:

```bash
docker compose build
docker compose down && docker compose up -d
docker compose run --rm run-now
```

### Settings for your host

`docker-compose.yml` is generic. It publishes no port. Put the settings for your host in `docker-compose.override.yml`, which git ignores. To start, copy the sample:

```bash
cp docker-compose.override.yml.sample docker-compose.override.yml
```

Then replace the placeholders: DNS servers, the reverse proxy host name, and the published port. The sample also sets Traefik labels and joins an external network, `traefik_proxy`. Without Traefik, remove the `labels` and both `networks` entries. Compose adds `dns` and `ports` to the lists in the base file, so set them in the override only.
