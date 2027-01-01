# Operations

How to run The Sommelier from day to day, and how to find the cause of a problem.

[Back to the README](../README.md)

The container runs a sync on a schedule. A sync fetches your CellarTracker cellar, builds the plan, and updates the site. If the menu feature is on, the sync also fetches your menu and adds wine pairings. [Architecture](architecture.md#sync-steps) lists the steps.

## Your files

- `sommelier-data` is a Docker volume. It keeps the plan, the saved notes, the [cellar history](architecture.md#cellar-history) and the site. Keep it to keep your history.
- The `config` folder next to `compose.yaml` holds your optional `holidays.yaml` and `evolution_tracks.yaml`.

To keep the data in a host folder instead of a volume, follow the comments in `compose.yaml`. Use the same folder for both services, and let user 1000 write to it.

## Schedules

The sync runs at the times in `SYNC_SCHEDULE`. The digest email has its own schedule, `DIGEST_SEND_SCHEDULE`. All cron times use `TZ`. The menu dates and the digest day always use Pacific time.

The container also runs a sync when it starts. A scheduled sync that starts while that first sync or another scheduled sync runs is skipped. The log shows `Skipping sync: another sync holds /tmp/sync.lock`, and the skipped run sends no ping. A `run-now` sync does not use this lock.

To change a schedule, remove the `# ` from its line in `compose.yaml` and edit the value. The `TZ` line is on already, so only edit its value. `SYNC_SCHEDULE` takes one or more cron expressions, separated by `;`. Then run `docker compose down && docker compose up -d`.

The [configuration table](configuration.md#environment-variables) gives the defaults.

If you change `SYNC_SCHEDULE`, change the Healthchecks.io check (see [Alerts](#alerts)) and the Home Assistant `scan_interval` (see [Home Assistant](home-assistant.md)) to match.

## Get new tasting notes

A sync gives the old notes to the weeks of the same wine and marks, lowest week first. So a note can move to an earlier week. A week that gets no old note gets a new one in that sync, if Claude is on. To get new notes, remove the `note` values from the live `/data/site/plan.json`. This is the one permitted hand edit of that file. To get new notes for one wine, remove all of the `note` values of that wine. To get all notes new, you can also delete `plan.json`. This also clears the changelog history, and until a sync completes, the site shows no plan and the container is unhealthy. After either change, start a sync with `docker compose run --rm run-now`.

## Image tags

The image is `ghcr.io/unibrain1/thesommelier`. It runs on amd64 and arm64.

| Tag | Content |
| --- | --- |
| `X.Y.Z` | One exact release, for example `4.3.0`. It never changes. |
| `X.Y.Z-rc.N` | One exact pre-release. |
| `X.Y` | The highest patch release of `X.Y`, for example `4.3`. |
| `latest` | The highest release. A pre-release does not move it. |
| `edge` | The latest build of a push to the `main` branch. It is not a release. |
| `sha-<commit>` | The build of one push to the `main` branch. `<commit>` is the full 40-character commit SHA. |

To keep a fixed version, use an `X.Y.Z` tag such as `4.3.0`. To get fixes, use an `X.Y` tag such as `4.3`. Do not use `edge` or a `sha-<commit>` tag in production.

### Which version runs

The footer of each page shows the version of the image. The same value is at `/version.json`, for example `{"version": "4.3.0"}`.

| Value | Build |
| --- | --- |
| `X.Y.Z` | A published GitHub release `vX.Y.Z`. A pre-release `vX.Y.Z-rc.N` gives `X.Y.Z-rc.N`. |
| `edge` | A build of a push to the `main` branch. |
| `dev` | A local build from a checkout (`docker compose build`). |

If the page cannot read `/version.json`, the footer shows `unknown`. A `bash fetch.sh` run with no Docker has no `version.json`, so its footer shows `unknown`.

## Status page

The **Status** link in the footer of each other page opens `status.html`. The page shows how the last sync went, and which features are on. Use it to check a run without the container logs or Healthchecks.io.

Each sync writes `status.json` to the site folder. A sync that stops, or that `kill` or Ctrl-C stops, also writes it, so the page shows a failed run too. For a signal, the file comes when the current step ends. Some stops write no file, so the page keeps the run before it. A container stop (`docker compose down`) does not signal the sync. A forced stop of the sync itself (`kill -9`, for example when memory runs out) ends it at once. A sync that stops at the settings check writes no file if the site folder does not exist yet. The page shows:

- The result of the run (`ok`, `warning` or `failed`), its time, and the step that stopped a failed run.
- One row for each feature: `digest`, `claude`, `community_notes`, `healthcheck`, `healthcheck_digest`, `menu` and `home_assistant`. A row has the on/off state, the reason, the result, and the warnings of the feature. The reason tells why a feature is off. For an on `claude` feature, it gives the login mode.
- The list of all warnings of the run. A warning of a core step, such as the CellarTracker notes fetch, shows only in this list.

The result of a feature is one of these values:

| Result | Meaning |
| --- | --- |
| `ok` | The feature ran with no warning. |
| `warning` | A part of the feature failed or did not run. The run went on. |
| `failed` | The run stopped in a step of the feature. For `menu`, a stop in the calendar fetch or the menu parse also counts. |
| `off` | The feature is off. |
| `not run` | The feature is on, but the sync did not run it. The run stopped before its step, or the feature does not run in the sync. |

The status covers the sync only. The digest row shows the result of the digest files that the sync writes, not of the email send. When they are on, the two Healthchecks.io rows always show `not run`, because the sync pings after it writes the status. Healthchecks.io shows the ping state.

The page shows the age of the last run next to the run time, for example `12 min ago` or `2 d ago`. It shows **Old** when the last run is late. A run is late 60 minutes after the next scheduled sync time that the last sync wrote. If the last sync wrote no such time, a run is late when it is more than 600 minutes old. On the two daylight saving nights, the next sync time can be wrong for some custom schedules. Then **Old** can show early or late. The default schedule is not affected.

If there is no `status.json`, for example before the first sync, the page shows "No run data".

The file holds no secret, URL or token. A reason names a setting, never its value. But the site has no login, so each visitor can see the status page. It shows which features are on, the Claude login mode, and the names of settings that are missing or not valid. Each visitor can also read `status.json`, which holds the time of the next scheduled sync.

### The Old mark

Home, Plan, Due soon, Pick List and Insights show the time of the last plan update in the header. They show **Old** in these cases:

- The last run failed.
- The last run is late, by the rule of the Status page.

If these pages cannot get a run time from `status.json`, they show **Old** for a plan older than 600 minutes.

## Cellar Insights

The Insights page reads `insights.json`. Each sync makes this file from two CellarTracker exports: `Table=Bottles` and the inventory. The sync fetches `Table=Bottles` with the other CellarTracker tables. It does not stop the run. A failed fetch or a failed build warns and removes `insights.json`. The page then has no data, and the plan still publishes.

The file is public. It holds counts, the total estimated value, and the names of grapes, regions and producers. It holds no wine name, location, bin, price or store.

To set the first day of the history, set `CELLAR_HISTORY_START` in the `environment` section of `compose.yaml`. With `docker-compose.yml`, or for `bash fetch.sh`, set it in `.env`. Use the form `YYYY-MM-DD`. Use a date from 1900 that is not in the future. In Docker, then run `docker compose down && docker compose up -d`. The next sync uses the new value. The setting changes only the Insights data. It does not change `history.db`.

- With the setting, the bottles held on that day count as opening stock. Only later events count as bought, removed or drunk.
- With no setting, the history starts at the first purchase.

## Container health check

Docker marks the container as unhealthy when the site stops responding or when the plan is old. `HEALTH_MAX_AGE_MINUTES` sets how many minutes old the plan may be. It is a plain value. The default is `600`.

The check runs every 60 s. In the first 15 minutes after the start, a failed check does not count until one check succeeds. After that, 3 failed checks in a row mark the container as unhealthy. `docker inspect` shows the `UNHEALTHY:` line of the last checks. The `run-now` service has no health check.

## Alerts

Alerts need [Healthchecks.io](features.md#healthchecksio-ping). The check schedule on Healthchecks.io must match `SYNC_SCHEDULE`. If it does not match, the check reports "down" when no run is due. For the default schedule, use these settings:

- Schedule type: Cron
- Expression: `*/30 6-21 * * *`
- Time zone: `America/Los_Angeles`
- Grace time: 45 minutes

Healthchecks.io accepts only one cron expression. The 22:00 run sends one extra ping, which has no effect. If you change `SYNC_SCHEDULE`, change the check schedule in the same change.

### Sync pings

The success ping body starts with `Pipeline completed successfully.` It has the `Bottles`, `Weeks planned` and `Time` lines. It has a line `Warnings: N`, where N is the number of warnings in the run. If N is greater than 0, the ping lists each warning line below the count. The warning lines hold no secret values.

The sync counts a warning when an optional step fails. It also counts each `WARNING:` line of the settings check. An example is a feature that is off because some of its settings are missing or not valid. In the settings check, a feature with no settings at all adds a warning only when its flag has a value that is not valid, or when a removed flag is set.

A failed run pings `HEALTHCHECK_URL` with `/fail` added. It sends the body `Pipeline failed at step: <step>. Check container logs for details.` The body holds no secret.

### Digest pings

The scheduled digest send (`DIGEST_SEND_SCHEDULE`) also pings Healthchecks.io. It sends a fail ping when the send fails, when `digest.json` in the data folder is not for today, when the SMTP server refuses some recipients, and when the sent date is not saved. The digest schedule must fire after the first sync of the day. The default schedules follow this rule.

When the SMTP server refuses some recipients, the others get the email. The ping body gives the number of refused recipients and no address. The log names the refused addresses.

When the email goes but the sent date is not saved, for example because `/data` is read-only, each later scheduled send of the day can send the email again. The ping body starts with `Digest sent, but the sent date was not saved. The next scheduled run can send it again.` When the SMTP server also refuses some recipients, the body adds the count.

Where the digest send pings depends on `HEALTHCHECK_DIGEST_URL`:

- **`HEALTHCHECK_DIGEST_URL` set.** Make a second check on Healthchecks.io for the digest, with the schedule of `DIGEST_SEND_SCHEDULE`. Each scheduled send pings this check. A send that exits 0 sends a success ping. This includes a run that has nothing to do ("Nothing to send", "already sent", "not configured"). The fail state stays until the next scheduled send.
- **`HEALTHCHECK_DIGEST_URL` not set.** A failed send sends a fail ping to `HEALTHCHECK_URL`. A good send sends no ping. The next successful sync sends a success ping to the same check, so the fail state of a digest ping lasts only until that sync, often 30 minutes or less. Healthchecks.io sends its alert when the check goes down, so you still get the alert.

A manual run with `--dry-run` or `--force` sends no ping.

## Symptoms and fixes

Read the log with `docker compose logs the-sommelier`. A step name, such as `fetch`, is the name that the fail ping and the status page give. A warning line in the log contains `WARNING:`.

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ERROR: Settings check failed`, step `settings` | A required variable is missing, starts with `op://` or holds a control character, or a folder path starts with `op://`. The line before it names the variable. | Set the variable that the log names. |
| `ERROR: CellarTracker rejected the login — check USERNAME and PASSWORD`, step `fetch` | CellarTracker answered with its "not logged in" page. The log shows this line for each table that got the page. For the inventory, the run stops. For notes, food tags, consumption history and bottles, the sync shows a warning and continues. | Correct `USERNAME` and `PASSWORD`. The next sync tries again. |
| `ERROR: CellarTracker inventory fetch failed`, step `fetch` | CellarTracker did not answer, it gave an HTTP error, or it rejected the login. | If the log shows that CellarTracker rejected the login, use the row for that error. If not, read the `curl` line in the log and check the network. The next sync tries again. |
| `ERROR: Google Calendar fetch failed — check GOOGLE_CALENDAR_ICS_URL`, step `fetch` | The calendar URL is wrong, or Google did not answer. | Copy the secret `.ics` address again. See [Menu plan](menu.md#getting-the-calendar-ics-url). |
| `ERROR: Inventory parse failed` or `ERROR: Menu parse failed`, step `parse` | The downloaded file could not be read. The lines before give the error. An inventory row with the wrong number of cells, or a missing `iWine`, `Vintage` or `Wine` column, also stops the sync. The old plan stays. | Read the error. If it contains `inventory.tsv has`, use the row for that message. For the menu, check the calendar URL. |
| `ERROR: Publish failed`, step `publish`. The line before it names `plan.json` or `pairing_suggestions.json`. | The sync could not make the public copy of `plan.json` or `pairing_suggestions.json`. The old published plan stays. | Read the error before the line. Check the disk space and the owner of the volume. Then start a sync with `docker compose run --rm run-now`. |
| `ERROR: Plan generation failed`, step `plan` | A plan file is not valid, or there are too few bottles for 52 weeks. | For a line `Error:` with a file and a field, fix that field. See [Plan configuration](plan-configuration.md). For `Ran out of schedulable bottles`, the cellar has too few bottles that the plan can use, or the download of the inventory was empty. Check `inventory.tsv` in the data folder. |
| `ERROR: Compare failed`, step `compare`, or `ERROR: Pairing failed`, step `pairing` | The script stopped with an error. | Read the error before the line. Report it if the next sync also fails. |
| Fail ping for step `history`, `community notes`, `notes`, `menu enrichment`, `publish`, `home assistant` or `digest` | A signal stopped the sync, or the step had an error that the sync does not expect, such as a full disk. | Read the log. Check the disk space and the volume. Then start a sync with `docker compose run --rm run-now`. |
| `ERROR: Status file write failed`, or the warning `Status file write failed` | The sync could not write `status.json`, and it removed the old file. | Check the disk space and the owner of the volume. |
| `WARNING: Next run not computed: SYNC_SCHEDULE not valid` or `WARNING: Next run not computed: time zone not valid` | The sync cannot calculate the next sync time. It does not support some schedules that the scheduler accepts, such as `@hourly`, 6 fields or `0 6 */2 * 1`. | Use 5-field cron expressions. If you set both the day and the weekday, do not start either one with `*`. Set `TZ` to a zone name, such as `America/Los_Angeles`. Without a next sync time, **Old** shows after 600 minutes. |
| `WARNING: <feature> is off. Missing or not valid: <names>` | Some settings of the feature are set, but not all are present and valid. | Set or correct the named settings, or remove all settings of the feature. |
| `WARNING: claude is off (both ANTHROPIC_API_KEY and CLAUDE_CODE_OAUTH_TOKEN are set. Set one of them, or neither).` | Both Claude keys are set. | Remove one key. |
| `WARNING: A value starts with op://. Resolve it before the start, for example with op run.` | A 1Password reference reached The Sommelier. | See [Keep secrets in 1Password](configuration.md#keep-secrets-in-1password). |
| `WARNING: <name> uses http. The value holds a secret. Use https.` | A secret URL starts with `http://`. | Use the `https://` URL. |
| `WARNING: HEALTH_MAX_AGE_MINUTES is not a positive integer. The health check uses 600.` | The value is not a whole number above 0. | Correct or remove the value. |
| `CellarTracker notes fetch failed`, `CellarTracker food tags fetch failed`, `CellarTracker consumed fetch failed` or `Consumed parse failed` | One optional CellarTracker download or parse failed. The sync continues without that data. | If the log shows that CellarTracker rejected the login, correct `USERNAME` and `PASSWORD`. If not, no action for one failure. If it repeats, read the error in the log. |
| `Cellar history was not recorded` | The inventory is empty or has a wine with no ID, or `history.db` could not be written. | Read the line `record_history:` in the log. Check the CellarTracker download and the data volume. Do not delete `history.db`. |
| `Community notes fetch failed — continuing without community notes` | The feed did not answer, is not valid XML or has no item that the sync can read. A token that stopped working gives a login page. A cache file that cannot be read also gives this warning. | Check `CT_COMMUNITY_NOTES_RSS`. If the log says that the file could not be read, check the file permissions and the data mount. Do not delete the file. |
| `Community notes incomplete — some feed items skipped` | The sync could not read some feed items. | No action for one failure. |
| `Community notes cache is corrupt — repair or delete community_notes.json` | The saved notes file is not valid. The sync does not write over it. | Repair or delete the file. A deleted file loses the notes collected before. |
| `Community notes cache could not be read — check the file permissions and the data mount`, or `Community notes cache check failed — check the container logs` | The feature is off, and the sync cannot check a file from an earlier run. | Check the file permissions and the data mount. |
| `Plan generation could not use the previous plan — changelog history or reused notes lost` | The live `plan.json` could not be read, has no usable week list, or has bad changelog entries. | No action if it shows once. If it repeats, check the data volume. |
| `Skipping note generation — claude CLI not available` or `Skipping menu enrichment — claude CLI not available` | The Claude feature is on, but there is no `claude` command. | In a checkout, install the Claude Code CLI. The published image includes it. |
| `Note generation incomplete — some new weeks have no note` or `Note generation failed — new weeks have no note` | Claude gave no note for some or all new weeks. An expired token is one cause. | Read the log. Make a new token if the old one expired. See [Claude login](features.md#claude-login). |
| `Menu enrichment incomplete — some meals use keyword matching only` or `Menu enrichment failed — some or all meals use keyword matching only` | Claude gave no usable details for some meals, or a file could not be written. | No action for one failure. See [Food-wine pairing](architecture.md#food-wine-pairing). |
| `thisweek.py failed (exit N) — removed thisweek.json` or `today.py failed (exit N) — removed today.json` | The sync could not make the Home Assistant file. | Read the error in the log. See [Home Assistant](home-assistant.md#troubleshooting). |
| `Digest generation failed` | The sync could not make the digest files in the data folder. | Read the error in the log. |
| `Cellar page data failed — removed cellar.json` | The sync could not make `cellar.json`. The **In cellar**, **Due soon** and **Changes** tiles show a dash. Due soon and the 7-day changes on Plan show that they are not available. | Read the error before this line in the log. The next sync tries again. Report it if it repeats. |
| `CellarTracker bottles fetch failed — continuing without Cellar Insights data` | The download of the `Table=Bottles` export failed. The sync removes `bottles.tsv` and continues. The Insights page has no data. | If the log shows that CellarTracker rejected the login, correct `USERNAME` and `PASSWORD`. If not, read the `curl` line in the log. The next sync tries again. |
| `Cellar Insights data failed — removed insights.json` | The sync could not make `insights.json`. The Insights page has no data. | Read the error before this line in the log. The next sync tries again. Report it if it repeats. |
| `ERROR: bottles.tsv has no column: <names>` or `ERROR: inventory.tsv has no column: <names>` | The CellarTracker export has no column that the sync needs. The names after the colon are the missing columns. The inventory parse step needs some columns of `inventory.tsv`. If one is missing, the sync stops and the old plan stays. If only the Insights page needs the column, the sync continues with no Insights data. | Check the export in the data folder. The file can be an error web page and not an export. Report it if the next sync also fails. |
| `ERROR: bottles.tsv has rows with a wrong number of cells. Number of rows: <count>` or `ERROR: inventory.tsv has rows with a wrong number of cells. Number of rows: <count>` | A row of the CellarTracker export has more or fewer cells than the header. A tab or a line break in a text field can cause this. A value could then be in the wrong column. For `inventory.tsv`, the sync stops at the parse step and the old plan stays. For `bottles.tsv`, only the Insights data is not made. The log shows this line. | The log gives no row number. Open the file in a spreadsheet and find the row with a shifted or missing value. Remove the tab or the line break from that bottle in CellarTracker. The next sync reads it. |
| `ERROR: bottles.tsv has no rows, but the inventory has rows.` | The `Table=Bottles` download has no bottle, but the cellar has bottles. The Insights data is not made. The log shows this line. | Check `bottles.tsv` in the data folder. The next sync tries again. Report it if it repeats. |
| `ERROR: bottles.tsv has a date in <column> that is not in the form M/D/YYYY.` | A bottle in the CellarTracker export has a purchase or consumption date that the script cannot read. The column is `PurchaseDate` or `ConsumptionDate`. The Insights data is not made. The log shows this line. | Check that column in `bottles.tsv` in the data folder. Correct the date in CellarTracker. Report it if CellarTracker shows a correct date. |
| `WARNING: bottles.tsv has removed bottles with no ConsumptionDate. Cellar Insights counts them as held. Number of bottles: <count>` | CellarTracker marks these bottles as removed, but the export has no removal date for them. The history charts show too many bottles. The Insights page still has data. The warning is in the log only. | Add the removal date of each bottle in CellarTracker. The next sync reads it. |
| `ERROR: bottles.tsv has a date in <column> that is before 1900.` | A purchase or consumption date in CellarTracker has a wrong year. The Insights data is not made. The log shows this line. | Check that column in `bottles.tsv` in the data folder. Correct the year in CellarTracker. |
| `WARNING: bottles.tsv has bottles with no PurchaseDate. The Cellar Insights history of bottles held and bought does not count them. Number of bottles: <count>` | The export has no purchase date for these bottles. The history charts show too few bottles. The warning is in the log only. | Add the purchase date of each bottle in CellarTracker. The next sync reads it. |
| `ERROR: CELLAR_HISTORY_START is not valid. Use a date in the form YYYY-MM-DD, from 1900, that is not in the future.` | The value of `CELLAR_HISTORY_START` is not a date in the form `YYYY-MM-DD`, or it is before 1900 or in the future. The Insights data is not made. | Set `CELLAR_HISTORY_START` to a date in the form `YYYY-MM-DD`, from 1900, that is not in the future. Or remove it. Then run `docker compose down && docker compose up -d`. |
| `WARNING: CELLAR_HISTORY_START is not a date in the form YYYY-MM-DD, or it is before 1900 or in the future. The Cellar Insights page has no data.` | The settings check found the same invalid value as the row above. | Follow the fix of the row above. |
| `menu feature is off — removing the pairings of an earlier run` | `GOOGLE_CALENDAR_ICS_URL` is gone or not valid. | Set the URL again, or ignore the warning if you turned the menu off. |
| `Skipping sync: another sync holds /tmp/sync.lock` | A sync was still running. | No action. If each sync is skipped, run `docker compose down && docker compose up -d`. |
| `UNHEALTHY: <url> did not respond (<reason>)` or `UNHEALTHY: <url> gave HTTP <status>` | The web server in the container does not serve the site. | Read the log. Run `docker compose down && docker compose up -d`. |
| `UNHEALTHY: <path> is missing. No run completed.`, `UNHEALTHY: cannot read <path> (<error>)` or `UNHEALTHY: <path> is not a file.` | No sync completed, or the plan file cannot be read. | Find the failed step in the log. Check the volume and its owner. |
| `UNHEALTHY: <path> is <age> minutes old. The limit is <limit>.` | No sync completed within the limit. | Find the failed step in the log. If your schedule has longer gaps, increase `HEALTH_MAX_AGE_MINUTES`. |
| `ERROR: Cannot create <data folder> or <site folder>. Check the volume and its owner.` at the start | The container cannot write to the data volume or folder. | Let user 1000 write to it. |
| `ERROR: The crontab is not valid. Check SYNC_SCHEDULE and DIGEST_SEND_SCHEDULE.`, `holds a control character` or `holds more than one cron expression` at the start | A schedule value is not valid. | Correct the value. Then run `docker compose up -d`. |
| `WARNING: Initial sync failed, serving stale plan` | The first sync after the start failed. | Find the failed step in the log. |
| Fail ping `Digest send failed. Check container logs for details.` | The email could not be sent, the digest settings are not complete, or a digest file in the data folder is missing or not valid. After an upgrade, the files are missing until the first sync completes. | Read the error in the log. Check the `SMTP_` settings and `DIGEST_RECIPIENTS`. |
| Fail ping `Digest not sent: digest.json is not for today. The last sync did not finish, or it did not make a new digest.` | The file in the data folder is old. The last sync failed, or `DIGEST_SEND_SCHEDULE` fires before the first sync of the day. | Fix the sync, or move the digest schedule after the first sync. |
| Fail ping `Digest sent, but the SMTP server refused N of M recipients. Check container logs for details.` | The SMTP server did not accept some addresses. | Correct the addresses that the log names in `DIGEST_RECIPIENTS`. |
| Fail ping `Digest sent, but the sent date was not saved. The next scheduled run can send it again.` | The send could not write the sent date. | Check that the data volume is writable. |
| The status page shows `No run data` | There is no `status.json`, the page could not get it, or the file is damaged. | Run a sync. If the text stays, read the log. |
| The status page shows `Status data not valid` or `Warnings not valid` | The page cannot show some content of `status.json`. | Run a sync. Report it if the text stays. |
