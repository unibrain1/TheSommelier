# CLAUDE.md

## Project Overview

Personal wine cellar management project. It keeps a 52-week drinking plan in step with a live CellarTracker inventory and a Google Calendar menu plan. A scheduled pipeline (every 30 minutes, 06:00–22:00 Pacific) makes a new plan, adds tasting notes through Claude, and publishes a static web app. The app has a Cellar Insights page, which reads `insights.json`. The pipeline makes this file from the CellarTracker `Table=Bottles` and `Table=Inventory` exports.

The flow of a sync is in `docs/architecture.md`. The user docs start at `README.md`. `docs/plans/` and `data/` are gitignored.

## Commands

```bash
bash fetch.sh                                        # run the pipeline
.venv/bin/python -m pytest tests/ -v --tb=short      # run the tests
pre-commit run --all-files                           # lint
```

The system Python can be without `pytest`. See `docs/architecture.md`.

## Where the detail is

Each rule file loads when you read a file that it covers. Before you plan a change without such a read, open the file.

| File | Content |
| --- | --- |
| `.claude/rules/pipeline.md` | Pipeline contracts, exit codes, settings, plan rules, data sources, menu, pairing |
| `.claude/rules/container.md` | Compose files, image build and tags, CI, health check |
| `.claude/rules/security.md` | Security rules |
| `.claude/rules/image-review.md` | Review rules |

Production runs the published image on the owner's homelab server, from the HomeLab stack `services/the-sommelier/`. The commands for that server are in the local `deploy` skill, which is not in git.

## LLM vs Data Boundary

- **CellarTracker is the system of record** for all wine metadata: Type/badge, Varietal, Appellation, scores, drinking windows, quantity.
- **Scripted rules** handle: plan generation (scheduling, priority, seasonal fit, evolution, holidays), inventory comparison, food-wine pairing suggestions.
- **Claude (LLM)** handles: tasting note generation and menu enrichment. Notes are contextual 1-2 sentence descriptions augmented with CellarTracker notes and food tags. Menu enrichment extracts structured food features (protein, preparation, richness, etc.) for pairing. `generate_plan.py` copies each note from the live plan to a new week with the same vintage, name, `urgent`, `evolution` and `occasion` (`reuse_notes()`), so Claude writes only the notes of weeks that have no kept note. If Claude CLI is unavailable, the pipeline continues with the reused notes, the other notes empty, and falls back to keyword-based pairing for meals with no saved enrichment.

## Always apply

- Weeks begin on Monday.
- Do not duplicate `urgency_score`, `normalize`, `TYPE_TO_BADGE` or `CURRENT_YEAR`. They are in `scripts/wine_utils.py`.
- `scripts/settings.py` owns all env rules. Do not read `os.environ` for settings in other scripts.
- The pipeline makes the schedule again on each run. Do not edit `plan.json` by hand. The one permitted edit is to remove `note` values from the live `plan.json`, to get new notes.
- The optional `holidays.yaml` and `evolution_tracks.yaml` files hold personal data. Git ignores them.
- `CELLAR_HISTORY_START` is an optional setting for the Cellar Insights history start (`YYYY-MM-DD`). Set it on the server, not in the repo.
- `insights.json` is public. It holds no wine name, location, bin, price or store. `scripts/insights_data.py` gets the type badge from `TYPE_TO_BADGE`. Do not copy it.
- No file in `SITE_DIR` holds a bottle location or bin. `plan.json` and `pairing_suggestions.json` go there only through `scripts/public_json.py`.

## Deployment Gotchas

- Shell scripts must have executable permission in git: `chmod +x *.sh && git add`
- Pre-commit hooks (ruff format) may modify files on first commit — re-stage and commit again
- Claude Code CLI is version-pinned in the Dockerfile — update the pin deliberately when upgrading

<!-- flow:begin rev 5 -->
## Developer workflow (flow)

Branches: `main` ← `milestone/vX.Y.Z` ← `issue/NNN-slug`. One PR for each
issue, to the milestone branch. A hotfix branches from `main` (the
`flow:hotfix` skill).

```text
/flow:plan-milestone → /flow:start-milestone
  per issue: /flow:start-issue → /flow:execute-plan → /flow:review-pr → /flow:ship-issue
/flow:finish-milestone → /flow:ship-milestone
```

Hand-offs: start the next command through the Skill tool only when both
commands declare the same `model:`. Otherwise, tell the user to type it.
At an issue or milestone boundary, recommend `/clear` first. Between
commands of one issue, do not recommend `/clear`.

Commit messages: the first line is a short summary, in the imperative, of
exactly what changed. Then a blank line, then why it changed and the
context. Add one line that names anything you could not verify. Never write
"fix bug" or "update code".

Project facts for these commands are in `.claude/project.md`. The full
method is in the `flow:workflow` skill.
<!-- flow:end -->
