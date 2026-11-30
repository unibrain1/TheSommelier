# CLAUDE.md

## Project Overview

Personal wine cellar management project. Maintains a multi-year wine drinking plan synchronized with a live CellarTracker inventory and a Google Calendar menu plan. A scheduled pipeline (every 30 minutes, 06:00–22:00 Pacific) generates a fresh plan, adds tasting notes via Claude, and publishes a web app.

The flow of a sync is in `docs/how-it-works.md`. The user docs start at `README.md`. `plans/` and `data/` are gitignored.

## Running the Pipeline

```bash
bash fetch.sh
```

## Running Tests

Tests run from the virtual environment in `.venv` (see `docs/running-from-a-checkout.md`). The system Python can be without `pytest`.

```bash
.venv/bin/python -m pytest tests/ -v --tb=short
```

## Docker Deployment

Production runs in Docker on the owner's homelab server. The commands to restart, rebuild, or read logs on that server are in a local `deploy` skill. That skill is not in git.

Two compose files:

- `examples/compose.yaml` is for a user with no checkout. It uses the image `ghcr.io/unibrain1/thesommelier:4.2` and lists every compose option and every env variable with a comment. A test keeps its variable list in step with the code.
- `docker-compose.yml` builds the image from a checkout (`build: .`). It is generic. Host settings (DNS, port, Traefik labels and network) go in the gitignored `docker-compose.override.yml`. The sample is `docker-compose.override.yml.sample`. Production does not use a checkout. It runs the published image from the HomeLab stack `services/applications/the-sommelier/`.

`.github/workflows/publish-image.yml` builds the image for amd64 and arm64. A `vX.Y.Z` tag pushes `X.Y.Z`, `X.Y` and `latest`. A push to `main` or to a `milestone/**` branch pushes `edge`. A manual run needs the workflow file on `main`, and a manual run on a branch also pushes `edge`. A manual run on a tag fails, because only a version tag push can write a release tag. A pull request that changes an image file builds only. A prerelease tag (with `-`) does not push `latest`.

`.github/workflows/ci.yml` (devkit Family B) runs on each pull request and on a push to `main` or `milestone/**`. Its `App` job runs the lint (`pre-commit run --all-files`, without the `test-quick` hook) and the full pytest suite. The `docker-tests` job builds the image and runs `tests/test_docker_image.py` with `SOMMELIER_DOCKER_TESTS=1`. `.github/workflows/secrets-scan.yml` runs the devkit trufflehog scan on each pull request and on a push to `main`.

The morning digest embeds `site/logo.png`. The script looks for it in the code folder, not in `SITE_DIR`. If the file is missing, the digest uses `SITE_URL` + `/logo.png`. If `SITE_URL` is not set, or is not an `http://` or `https://` URL, the digest has no logo and logs a warning. `SITE_URL` is optional and goes in `.env`.

The image holds the code. The container runs no `git` and no `pip install`. It does not update itself.
A code change needs a new image. With the published image, run `docker compose pull`, then `docker compose down` and `up`. From a checkout, rebuild with `docker compose build`, then `docker compose down` and `up`.
`docker compose restart` does NOT re-run the entrypoint — use `down/up` instead.
`restart` keeps the stored container config. `down/up` and `run-now` read both compose files when they run.

The build arg `APP_VERSION` (`X.Y.Z`, `X.Y.Z-rc.N`, `edge-<sha>`, or the default `dev`) goes into `/app/site/version.json`, and the site footer shows it.

The container root is read-only. The `sommelier-data` named volume is at `/data`. The `./config` folder is at `/config`, read-only. Every write goes to `/data` or `/tmp`.

The image has a `HEALTHCHECK` that runs `scripts/container_health.py`. The check passes when nginx serves `index.html` and the mtime of the published `plan.json` is recent. That mtime is the time of the last complete run. `HEALTH_MAX_AGE_MINUTES` sets the age limit. It is optional, and the default is 600. `settings.py` owns this rule. The `run-now` service disables the check.

## LLM vs Data Boundary

- **CellarTracker is the system of record** for all wine metadata: Type/badge, Varietal, Appellation, scores, drinking windows, quantity.
- **Scripted rules** handle: plan generation (scheduling, priority, seasonal fit, evolution, holidays), inventory comparison, food-wine pairing suggestions.
- **Claude (LLM)** handles: tasting note generation and menu enrichment. Notes are contextual 1-2 sentence descriptions augmented with CellarTracker notes and food tags. Menu enrichment extracts structured food features (protein, preparation, richness, etc.) for pairing. `generate_plan.py` copies each note from the live plan to a new week with the same vintage, name, `urgent`, `evolution` and `occasion` (`reuse_notes()`), so Claude writes only the notes of new or changed weeks. If Claude CLI is unavailable, the pipeline continues with the reused notes, the other notes empty, and falls back to keyword-based pairing.

## Plan Generation Rules

Implemented in `scripts/generate_plan.py`:

- Cadence: 1 bottle/week, 52 weeks, starting current Monday
- Priority: past peak → expiring → peak window → entering window → long-agers (held)
- Long-ager hold: BeginConsume > current_year + 2, or hold back 2 if 3+ bottles
- Seasonal: sparkling/rosé/white for spring-summer, bold reds for fall-winter
- Holidays and evolution tracks come from two optional YAML files in `CONFIG_DIR`: `holidays.yaml` and `evolution_tracks.yaml`. `CONFIG_DIR` defaults to `/config`, and `bash fetch.sh` uses `config/`. Git ignores both files, because they hold personal data. `scripts/plan_file.py` loads and checks them. No holidays file gives the default holidays. No tracks file gives no tracks. A field that is not valid stops the run.
- Samples at `config/holidays.yaml.sample` and `config/evolution_tracks.yaml.sample`. `scripts/convert_plan_config.py` converts a v3 `plan_config.py` one time and writes both files

## CellarTracker Data Sources

- `Table=Inventory` — bottles, varietals, types, scores (CT community + pro critics: WA, WS, BH, AG, JR, JS, JG), purchase data, valuation (system of record)
- `Table=Notes` — user's tasting notes (augments Claude-generated notes)
- `Table=FoodTags` — user's food pairing tags (augments pairing suggestions)
- `Table=Consumed` — consumption history (non-fatal; continues without if fetch fails)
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
- Three outcomes: Pairs Well (green), Sommelier Pick (blue), No Match (muted) — each with confidence level (high/medium/low)
- Suggestions prioritize urgent bottles in their drinking window
- Each meal gets a unique suggestion
- Varietal-aware: looks up inventory varietal for planned wines to improve matching

## Home Assistant Integration

The Home Assistant pull (REST sensors, `HA_ENABLED`) and its troubleshooting steps are in `docs/home-assistant.md`. Steps for the owner's own server are in the local `deploy` skill, which is not in git.

## Deployment Gotchas

- Shell scripts must have executable permission in git: `chmod +x *.sh && git add`
- Pre-commit hooks (ruff format) may modify files on first commit — re-stage and commit again
- Claude Code CLI is version-pinned in the Dockerfile — update the pin deliberately when upgrading

## Important Conventions

- Weeks begin on Monday
- Pipeline step exit codes: 0 complete, 1 failed, 3 partial with the output written. `pipeline.sh` counts exit 3 as a warning in the success ping. `generate_notes.py`, `enrich_menu.py` and `fetch_community_notes.py` use 0, 3 and 1, and `pipeline.sh` counts exit 1 from them as a warning too, not a stop. `fetch_community_notes.py` exits 1 for a corrupt `community_notes.json` and does not write over it. `send_digest.py` uses 3 for a stale `digest.json` and 4 for a send that the SMTP server refused for some recipients. On the scheduled run, `send_digest.sh` sends a fail ping for each non-zero exit. With the optional `HEALTHCHECK_DIGEST_URL`, the scheduled send pings that check (success on exit 0) instead of `HEALTHCHECK_URL`. `generate_digest.py` writes `digest.json` and `digest.html` through a temporary file and `replace()`. `sync.sh` maps the `flock` exit code 75 (a skipped run) to exit 0 after it logs the skip.
- Pairing scores: `"good"`, `"partial"`, `"poor"`, `"neutral"`
- `pipeline.sh` has all shared logic; `fetch.sh` and `fetch_docker.sh` are thin wrappers. In the container, `sync.sh` runs `fetch_docker.sh` under the lock `/tmp/sync.lock` for the scheduled and the first sync. It logs a skipped run and exits 0
- The schedule is regenerated from scratch every pipeline run, and notes carry over (`reuse_notes()`) — no manual editing of `plan.json`
- `scripts/run_status.py` writes `$SITE_DIR/status.json` for the site page `status.html` (the Status tab). `pipeline.sh` collects events (`mark`, `warn_feature` and `step_result` for a feature, `add_warning` for a run-level warning) and gives them to the script on stdin. A failed step that belongs to one feature (`STEP_FEATURES` in `run_status.py`) marks that feature `failed`. A failed write removes the old `status.json`. A complete run calls `run_status.py complete` before the success ping. The EXIT trap calls `run_status.py failed <step>` before the fail ping. The feature results are `ok`, `warning`, `failed`, `off` and `not run`. A bad event line stops the script with exit 1. The file holds feature names, reasons and warning text, never a value of a setting.
- Plan staged to `$DATA_DIR/plan.json`, only published to `$SITE_DIR` when the run completes. A week can have no note. `DATA_DIR` defaults to `/data`. `SITE_DIR` defaults to `$DATA_DIR/site`. `bash fetch.sh` sets them to the `data/` and `site/` folders of the repo. `docker-compose.yml` sets none of them. In the container the defaults `/data`, `/data/site` and `/config` apply.
- `scripts/settings.py` is the one place for env rules: required variables, defaults, `DATA_DIR`, `SITE_DIR`, `CONFIG_DIR` and the on/off rule of each feature. Do not read `os.environ` for settings in other scripts. Shell scripts use `settings.py check|enabled|get`. A feature turns on when all its settings are present and valid. Only `home_assistant` has a `<FEATURE>_ENABLED` flag. A flag set to false or to a value that is not valid turns the feature off. A feature with no settings (`home_assistant`) turns on only when its flag is a true value (`true`, `1` or `yes`). A flag in `settings.REMOVED_FLAGS` has no effect, and `check` warns. The `claude` feature has no flag. It turns on when exactly one of `ANTHROPIC_API_KEY` (API key mode) and `CLAUDE_CODE_OAUTH_TOKEN` (subscription mode) is set. With both set it is off, and `check` warns. `settings.claude_env()` is an allow list. It gives the `claude` subprocess only the system, locale, proxy and Claude CLI variables, plus the key of the chosen mode. No other secret reaches it. An `op://` value counts as not resolved.
- Shared utilities in `scripts/wine_utils.py` — do not duplicate `urgency_score`, `normalize`, `TYPE_TO_BADGE`, or `CURRENT_YEAR` in individual scripts
- Composite scoring in `scripts/scoring.py` — `composite_score()` combines: window position (50%), seasonal fit (25%), diversity (10%), CT quality (10%), community signals (5%). Lower score = schedule sooner.
- Community signals use RSS note data: recent score drift, note velocity, text-based window drift detection
- Plan labels show best available critic score: WA → WS → BH → AG → JR → JS → JG → CT
- `scoring.py` also owns `seasonal_score()` and red-subtype helpers (moved from `generate_plan.py` to avoid circular imports)

<!-- flow:begin rev 1 -->
## Developer workflow (flow)

Branches: `main` ← `milestone/vX.Y.Z` ← `issue/NNN-slug`. One PR for each
issue, to the milestone branch. A hotfix branches from `main` (the
`flow:hotfix` skill).

```text
/flow:plan-milestone → /flow:start-milestone
  per issue: /flow:start-issue → /flow:execute-plan → /commit → /flow:review-pr
             → /flow:commit-push-pr → /flow:address-pr-comments → /flow:finish-issue
/flow:finish-milestone → /flow:review-milestone → /flow:release-milestone
```

Hand-offs: start the next command through the Skill tool only when both
commands declare the same `model:`. Otherwise, tell the user to type it.
At an issue or milestone boundary, recommend `/clear` first.

Project facts for these commands are in `.claude/project.md`. The full
method is in the `flow:workflow` skill.
<!-- flow:end -->
