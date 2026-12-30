# Optional features

What each optional feature does, how to turn it on, and the keys that it uses.

[Back to the README](../README.md)

Each section lists what the feature does, how to turn it on, and its keys. The flag rules and the secret rule are in [Configuration](configuration.md). The [table](configuration.md#environment-variables) lists every key.

## Scheduling

The sync runs at the times in `SYNC_SCHEDULE`. The digest email has its own schedule. All cron times use `TZ`. The menu dates and the digest day always use Pacific time.

A scheduled sync that starts while another sync runs is skipped. The log shows `Skipping sync: another sync holds /tmp/sync.lock`, and the skipped run sends no ping.

To change a schedule, remove the `# ` from its line in `compose.yaml` and edit the value. All three keys are plain values.

| Key | Default |
| --- | --- |
| `SYNC_SCHEDULE` | `*/30 6-21 * * *;0 22 * * *` (one or more cron expressions, separated by `;`) |
| `DIGEST_SEND_SCHEDULE` | `0 8 * * *` |
| `TZ` | `America/Los_Angeles` in `compose.yaml` |

If you change `SYNC_SCHEDULE`, change the Healthchecks.io check and the Home Assistant `scan_interval` (see [Home Assistant](home-assistant.md)) to match.

## Menu pairing

The sync reads your meal plan from a Google Calendar and suggests a wine from your cellar for each meal. See [Menu plan setup](menu-plan.md).

It turns on when `GOOGLE_CALENDAR_ICS_URL` is set to a valid `http://` or `https://` URL. It has no flag. To turn it off, remove the setting. A `webcal://` URL does not work. Use the `https://` URL that Google gives. A space or a line break before or after the URL makes it not valid.

If the key is not set, or its value is not valid, the feature is off. The sync logs `menu: off` with the reason. If the value is not valid, the sync also logs a warning. The sync continues, and it publishes the plan as usual.

When the feature is off:

- The sync makes no pairings. The site shows 0 pairings.
- `today.json` has `"meal": null`.
- The sync removes the old `pairing_suggestions.json` from the site. If the site had one, the sync logs a warning.
- The morning digest has nothing to send.

When the feature is on, a calendar fetch that fails stops the run with an error.

| Key | Kind | Default |
| --- | --- | --- |
| `GOOGLE_CALENDAR_ICS_URL` | secret (the URL holds a token) | none |

## Morning digest email

The digest is a morning email that names the wine to open with today's meal. The email goes out at `DIGEST_SEND_SCHEDULE`, and only when the menu has an entry for today.

It turns on when `SMTP_USERNAME`, `SMTP_PASSWORD` and `DIGEST_RECIPIENTS` are all set. To stop the email, remove these settings.

The digest needs the menu feature. When the menu feature is off, the digest has nothing to send, so no digest email goes out.

| Key | Kind | Default |
| --- | --- | --- |
| `SMTP_USERNAME` | secret | none |
| `SMTP_PASSWORD` | secret | none |
| `DIGEST_RECIPIENTS` | plain, comma-separated addresses | none |
| `SMTP_HOST` | plain | `smtp.gmail.com` |
| `SMTP_PORT` | plain | `587` |
| `SMTP_FROM` | plain | value of `SMTP_USERNAME` |
| `SITE_URL` | plain, optional | none |

`SITE_URL` is the public URL of your site. The email embeds `site/logo.png` from the code in the image or the checkout, not from the run output. If that file is missing, the email uses `SITE_URL` + `/logo.png`. If `SITE_URL` is not set, or is not an `http://` or `https://` URL, the email has no logo, and the digest logs a warning.

## Claude tasting notes and menu enrichment

Claude writes a short tasting note for each bottle. It also reads the menu text to improve the pairings. A sync keeps a note while the wine and its marks (urgent, evolution and occasion) stay the same. A new score, window, CellarTracker note or community note does not change a kept note. Claude writes a note only for a week that has no kept note. Without Claude, a week keeps the note of the last plan if it has one. Other weeks have no note. Without Claude, a new meal uses keyword matching. A meal that Claude read before keeps those details while its date and name stay the same.

A sync gives the old notes to the weeks of the same wine and marks, lowest week first. So a note can move to an earlier week. A week that gets no old note gets a new one in that sync, if Claude is on. To get new notes, remove the `note` values from the live `/data/site/plan.json`. This is the one permitted hand edit of that file. To get new notes for one wine, remove all of the `note` values of that wine. Or delete that file. This also clears the changelog history, and until a sync completes, the site shows no plan and the container is unhealthy. After either change, start a sync with `docker compose run --rm run-now`.

There are three choices. Set at most one key.

| Choice | Key to set | Keys to leave unset |
| --- | --- | --- |
| No Claude | none | `CLAUDE_CODE_OAUTH_TOKEN` and `ANTHROPIC_API_KEY` |
| Subscription | `CLAUDE_CODE_OAUTH_TOKEN` | `ANTHROPIC_API_KEY` |
| API | `ANTHROPIC_API_KEY` | `CLAUDE_CODE_OAUTH_TOKEN` |

If you set both keys, the feature is off. The sync writes no new notes and logs a warning that names both keys. Each sync logs the choice: `claude: on (subscription)`, `claude: on (API key)` or `claude: off` with the reason.

| Key | Kind | Default |
| --- | --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | secret | none |
| `ANTHROPIC_API_KEY` | secret | none |

### Claude login

For the subscription, the container logs in with a token. The runs use your Claude subscription.

1. On a computer where you are logged in to Claude Code, run `claude setup-token`.
2. Put the token in `.env` as `CLAUDE_CODE_OAUTH_TOKEN`. Remove the `# ` from its line in `compose.yaml`.
3. Run `docker compose down && docker compose up -d`.

The token expires one year after you make it. After that, the sync continues with no new notes. Make a new token and replace the value.

For the API, put your Anthropic API key in `.env` as `ANTHROPIC_API_KEY`. Remove the `# ` from its line in `compose.yaml`. Then run `docker compose down && docker compose up -d`. The runs go on your API bill.

## CellarTracker community notes

The sync reads the CellarTracker RSS feed of community notes for the wines in your cellar. The plan uses the notes for score drift, note velocity and drinking-window drift. If the feed is not available, the sync continues without it.

It turns on when `CT_COMMUNITY_NOTES_RSS` is set. To turn it off, remove the setting.

| Key | Kind | Default |
| --- | --- | --- |
| `CT_COMMUNITY_NOTES_RSS` | secret (the URL holds a token) | none |

## Healthchecks.io ping

Each sync pings Healthchecks.io at the end. A successful run pings `HEALTHCHECK_URL`. A failed run pings the same URL with `/fail` added.

Copy the ping URL from the page of the check on Healthchecks.io. Each form of the URL works: the UUID form, the ping key and slug form, and a self-hosted server. The URL must start with `https://` or `http://`. It must have no query (`?`), no fragment (`#`), no user name (`@`), no backslash, no space, and no control or non-ASCII character. If the URL is not valid, the ping is off and the log names `HEALTHCHECK_URL`.

It turns on when `HEALTHCHECK_URL` is set. To turn it off, remove the setting.

| Key | Kind | Default |
| --- | --- | --- |
| `HEALTHCHECK_URL` | secret (the URL holds the key) | none |
| `HEALTHCHECK_DIGEST_URL` | secret (the URL holds the key) | none |

The check schedule on Healthchecks.io must match `SYNC_SCHEDULE`. If it does not match, the check reports "down" when no run is due. For the default schedule, use these settings:

- Schedule type: Cron
- Expression: `*/30 6-21 * * *`
- Time zone: `America/Los_Angeles`
- Grace time: 45 minutes

Healthchecks.io accepts only one cron expression. The 22:00 run sends one extra ping, which has no effect. If you change `SYNC_SCHEDULE`, change the check schedule in the same change.

The success ping body starts with `Pipeline completed successfully.` It has the `Bottles`, `Weeks planned` and `Time` lines. It has a line `Warnings: N`, where N is the number of warnings in the run.

The sync counts a warning when an optional step fails. Examples are community notes, tasting notes, menu enrichment, the Home Assistant JSON files and digest generation. The sync also counts each `WARNING:` line of the settings check. An example is a feature that is off because some of its settings are missing or not valid. A feature with no settings at all adds a warning only when its flag has a value that is not valid.

If N is greater than 0, the ping lists each warning line below the count. The warning lines hold no secret values.

When some weeks get no tasting note, the log names those weeks, and the run counts a warning. When no note is made, the note step fails, the run counts a warning, and the sync publishes the plan with no new notes.

When the live `plan.json` cannot be read, has no usable week list, or has changelog history entries with a bad shape, the sync builds the plan without that data. Then the changelog history or the reused notes are lost, and the run counts the warning "Plan generation could not use the previous plan". No live plan at all is a first run, and it adds no warning.

When Claude enriches some menu entries but not all, the run counts the warning "Menu enrichment incomplete". When Claude enriches no entry that needs it, or the enrichment files cannot be written, the run counts the warning "Menu enrichment failed". In both cases, pairing uses keyword matching for each meal that has no enrichment. A menu with all entries in the cache needs no Claude call and adds no warning.

Some meals have nothing to pair, for example a meal out. When Claude answers for a meal but gives no usable feature, the cache keeps a marker for that meal, and the log shows one warning for each such meal. The warning names the hash of the meal text. That run counts the usual "Menu enrichment failed" or "Menu enrichment incomplete" warning. On the marker date and the day after it, the sync does not send that meal to Claude again and adds no warning for it. On the second day after the marker date, the sync tries the meal again, so one bad reply does not stop the enrichment of a meal that comes back each week. To clear all markers at once, delete `menu_enriched.json` from the data folder. The next sync then sends each meal on the menu to Claude again.

When the community notes feed has some items that the sync cannot read, the run counts the warning "Community notes incomplete". When the feed is not valid XML (for example a login page after the token in `CT_COMMUNITY_NOTES_RSS` stops working), or the sync can read no item, the run counts the warning "Community notes fetch failed". A valid feed with no items adds no warning. When `community_notes.json` is corrupt (not UTF-8, not valid JSON, not a JSON object, or a note of the wrong shape), the sync does not write over it and counts the warning "Community notes cache is corrupt" on each run. The sync checks the file before it fetches the feed, so this warning replaces the feed warnings above, also when the feed is down, has no items or has no readable item. For a note field of the wrong shape, the log names the iWine key and the field. The plan continues without community notes. With the community notes feature off, the plan still reads a file from an earlier run, so the sync checks the file and counts the same warning. Repair or delete the file to stop the warning. A deleted file loses the community notes collected before, and the sync starts a new file from the feed. When the sync cannot read `community_notes.json` (for example because of a permission error), it also keeps the file and counts the warning "Community notes fetch failed". The log then says that the file could not be read. With the feature off, the warning is "Community notes cache could not be read". Check the file permissions and the data mount. Do not delete the file.

A failed run sends the body `Pipeline failed at step: <step>. Check container logs for details.` The step name is one of a fixed set, such as `settings`, `fetch`, `parse`, `plan`, `compare`, `pairing` or `publish`. The body holds no secret.

The scheduled digest send (`DIGEST_SEND_SCHEDULE`) also pings Healthchecks.io. It sends a fail ping with the cause in these cases:

- The send fails.
- `digest.json` is stale. The file is stale when it is not for today. There are two causes. The last sync did not finish, or it did not make a new digest. Or `DIGEST_SEND_SCHEDULE` fires before the first `SYNC_SCHEDULE` run of the day. The digest schedule must fire after the first sync of the day. The default schedules follow this rule.
- The SMTP server refuses some recipients. The others get the email. The ping body names how many recipients the server refused, for example `Digest sent, but the SMTP server refused 1 of 2 recipients.` It names no address. The log names the refused addresses.
- The email goes, but the sent date is not saved, for example because `/data` is read-only. Then each later scheduled send of the day can send the email again. The ping body starts with `Digest sent, but the sent date was not saved. The next scheduled run can send it again.` When the SMTP server also refuses some recipients, the body adds the count. When both happen, the send reports this case (exit 5).

Where the digest send pings depends on `HEALTHCHECK_DIGEST_URL`:

- **`HEALTHCHECK_DIGEST_URL` set.** Make a second check on Healthchecks.io for the digest, with the schedule of `DIGEST_SEND_SCHEDULE`. Each scheduled send pings this check. A send that exits 0 sends a success ping. This includes a run that has nothing to do ("Nothing to send", "already sent", "not configured"). Each case in the list above sends a fail ping. The fail state stays until the next scheduled send.
- **`HEALTHCHECK_DIGEST_URL` not set.** A failed send sends a fail ping to `HEALTHCHECK_URL`. A good send sends no ping. The next successful sync sends a success ping to the same check, so the fail state of a digest ping lasts only until that sync, often 30 minutes or less. Healthchecks.io sends its alert when the check goes down, so you still get the alert.

A manual run with `--dry-run` or `--force` sends no ping.

## Status page

The site has a **Status** tab (`status.html`). It shows how the last sync went, and which features are on. Use it to check a run without the container logs or Healthchecks.io.

Each sync writes `status.json` to the site folder. A sync that stops, or that `kill` or Ctrl-C stops, also writes it, so the page shows a failed run too. For a signal, the file comes when the current step ends. There are two exceptions. A container stop (`docker compose down`) does not signal the sync, so the page keeps the run before it. A sync that stops at the settings check before the site folder exists (for example a first `run-now` on a new volume) writes no file. If the sync cannot write the file, it removes the old file and logs "Status file write failed". The page then shows "No run data", not an older run. The page shows:

- The result of the run (`ok`, `warning` or `failed`), its time, and the step that stopped a failed run.
- One row for each feature: `digest`, `claude`, `community_notes`, `healthcheck`, `healthcheck_digest`, `menu` and `home_assistant`. A row has the on/off state, the reason, the result, and the warnings of the feature. The reason tells why a feature is off. For an on `claude` feature, it gives the login mode.
- The list of all warnings of the run. A warning of a core step, such as the CellarTracker notes fetch, shows only in this list.

The result of a feature is one of these values:

| Result | Meaning |
| --- | --- |
| `ok` | The feature ran with no warning. |
| `warning` | The feature ran, but a part of it failed. The run went on. |
| `failed` | The run stopped in a step of the feature. For `menu`, a stop in the calendar fetch or the menu parse also counts. |
| `off` | The feature is off. |
| `not run` | The feature is on, but the sync did not run it. The run stopped before its step, or the feature does not run in the sync. |

The status covers the sync only. The digest row shows the result of the digest files that the sync writes, not of the email send. When they are on, the two Healthchecks.io rows always show `not run`, because the sync pings after it writes the status. Healthchecks.io shows the ping state.

The file holds no secret, URL or token. A reason names a setting, never its value. If `status.json` is missing, for example before the first sync, the page shows "No run data".

The site has no login, so each visitor can see the status page. It shows which features are on, the Claude login mode, and the names of settings that are missing or not valid. Each visitor can also read `status.json`, which holds the time of the next scheduled sync (`next_run`).

### Age of the last run

The page shows the age of the last run next to the run time. The browser computes the age from `run_time`. The age text is one of these:

| Age | Text |
| --- | --- |
| Under 1 min | `just now` |
| 12 min | `12 min ago` |
| 3 h 5 min | `3 h 5 min ago` |
| 2 days | `2 d ago` |

From 24 h, the text shows full days only.

A `run_time` that is more than 5 min in the future, or that is not valid, shows no age and no badge.

### The Old badge

The page shows **Old** when the last run is late. The browser compares its clock with `next_run`.

- If `next_run` is valid, **Old** shows when the browser clock is more than 60 minutes after `next_run`.
- If `next_run` is missing or not valid, **Old** shows when the age is more than 600 minutes.

With a valid `next_run`, a normal night does not show **Old**. With no `next_run`, a normal gap of more than 10 hours between syncs shows **Old**. A changed `SYNC_SCHEDULE` applies after the next sync. The 60 and 600 minute limits are fixed in the page. They are not settings.

### next_run

Each sync writes `next_run` to `status.json` as an ISO time. It is the first time after `run_time` that any expression in `SYNC_SCHEDULE` fires. The sync uses the `TZ` time zone and its daylight saving time rules.

`next_run` is `null` when any expression is not valid, does not have 5 fields, or never fires. Some expressions that the sync scheduler accepts are not supported and also give `null`, for example `@hourly` and `0 6 */2 * 1`. It is also `null` when the time zone cannot be used. In these cases, the sync logs "Next run not computed: ..." and still writes the file. The file never holds the cron text.

On the two nights each year when daylight saving time changes, `next_run` can be wrong for some custom schedules. **Old** can then show early or late until a later sync writes a new `next_run`. The default schedule is not affected.

### Refresh on an open page

An open page fetches `status.json` again every 60 s. It updates the age every minute, without a reload.

- HTTP 404, or JSON with no feature list: the page shows "No run data".
- Network error, any other HTTP error or bad JSON: the page keeps the last data. The age keeps growing. If the first fetch fails, the page shows "No run data".
- Render error: the page shows "Status data not valid".

The page keeps polling after each of these cases.

## Container health check

Docker marks the container as unhealthy when the site stops responding or when the plan is old. `HEALTH_MAX_AGE_MINUTES` sets how many minutes old the plan may be. It is a plain value. The default is `600`.
