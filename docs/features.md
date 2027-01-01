# Pages and features

What each page shows, what each optional feature does, and how to turn it on.

[Back to the README](../README.md)

## Pages

| Page | File | Content | How to open it |
| --- | --- | --- | --- |
| Home | `index.html` | Four tiles, this week and next week | The **Home** link |
| Plan | `plan.html` | The 52 weeks and What Changed | The **Plan** link |
| Due soon | `due.html` | Wines with a drinking window that ends soon | The **Due soon** tile |
| Pick List | `picklist.html` | The bottles to pull | The **Pick List** link or the **To pull** tile |
| Insights | `insights.html` | The cellar over time, the value and the drinking windows | The **Insights** tab |
| Status | `status.html` | The result of the last sync | The **Status** link in the footer |

The header of Home, Plan, Due soon, Pick List and Insights shows the time of the last plan update. It shows **Old** when the last run failed or is late. See [the Old mark](operations.md#the-old-mark).

### Home

Home has four tiles:

| Tile | Count | Link |
| --- | --- | --- |
| **To pull** | The bottles on the Pick List for this week and next week | Pick List |
| **In cellar** | The bottles that you hold | None |
| **Due soon** | The bottles with a drinking window that ends in one of the next two calendar years | Due soon |
| **Changes** | The wines that entered or left the plan in the last 7 days | What Changed on Plan |

A window that ends this year or earlier does not count as due soon. A wine with no drinking window in CellarTracker does not count either. A wine that only moves to another week does not count as a change. A wine whose planned week passed does not count as a wine that left the plan.

Below the tiles are **This week** and **Next week**. A week starts on Monday. Each card shows the data that the plan has for the bottle:

- The week number and the date
- The type, the wine and the appellation
- The drinking window and the score
- The occasion, urgent and evolution marks
- The tasting note

With the menu feature on, a card also has one row for each meal of that week. The row shows the pairing and its confidence. Home dims the meals of past days.

### Plan

Plan lists the 52 weeks, one row for each week. The filters are **All**, **Urgent**, **Red**, **White**, **Rosé** and **Sparkling**.

**What Changed** is below the list. It shows the wines that entered or left the plan in the last 7 days. It also shows the change history of the last 90 days.

### Due soon

Due soon lists each wine that the **Due soon** tile counts. Each wine shows:

- The number of bottles
- The year that its drinking window ends
- Each plan week that uses it

The mark **Not in the plan** shows that no week uses the wine. The mark **N more not in the plan** shows that you have more bottles than planned weeks.

### Pick List

The Pick List starts with this week and next week. You can also show 4 weeks, 8 weeks or all weeks. It lists the planned bottle of each week. With the menu feature on, it also lists the bottles that The Sommelier suggests. A suggestion for a past meal is not on the list.

The page keeps your ticks only until you close or reload it.

### Insights

Insights shows what the cellar holds and how it changed. Each sync makes `insights.json` from the inventory and the CellarTracker `Table=Bottles` export. JavaScript in the browser draws the charts from this file. The top of the page shows these counts:

- The bottles that you hold, and the bottles not yet delivered
- The estimated value, with the number of bottles that have a value
- The bottles drunk in the last 12 months
- The bottles with a drinking window that ends in the next two years

The sections below the counts are:

- **The life of the cellar**: the bottles held on the start date, at each month end and today
- **Your grape**: the most common grape, as a share of all bottles
- **Over time**: the bottles held, by type and by region
- **When to drink them**: the bottles, by the last year of their drinking window
- **Regions**: the bottles held now, by region
- **What came in, what went out**: the bottles bought and removed, by year
- **What you drank**: the bottles drunk, by year and type
- **Top producers**: the five producers with the most bottles
- **Seasons**: the bottles drunk, by month

The history starts on the date in `CELLAR_HISTORY_START`. The bottles held that day count as opening stock, not as purchases. With no setting, the history starts at the first purchase. See [Configuration](configuration.md#environment-variables).

With no data, the page says so. The sync did not make `insights.json`. See [Cellar Insights](operations.md#cellar-insights).

### When the menu feature is off

- Home shows the two week cards with no meal rows.
- The Pick List and the **To pull** tile have the planned bottles only.

### Public data

The site has no login. The pages read `cellar.json`, so each visitor can read that file, as with `plan.json`. It holds wine names, bottle counts, years and plan weeks. It holds no location, value, price or setting.

The Insights page reads `insights.json`, which each visitor can also read. It holds counts, the total estimated value, and the names of grapes, regions and producers. It holds no wine name, location, bin, price or store.

No public file holds a bottle location or bin. The sync removes the location from the public `plan.json` and `pairing_suggestions.json`. It makes `thisweek.json` and `today.json` from these copies. Only the [digest email](#morning-digest-email) shows the location. The digest files are in the data folder, and the site does not serve them. After an upgrade, an old file can hold the location until the first complete sync replaces it.

## Optional features

Each section below tells what a feature does and how to turn it on. The flag rules and the secret rule are in [Configuration](configuration.md). Its [table](configuration.md#environment-variables) lists the keys that you set, with the default and the kind. To run the container from day to day, see [Operations](operations.md).

## Menu pairing

The sync reads your meal plan from a Google Calendar and suggests a wine from your cellar for each meal. See [Menu plan](menu.md).

It turns on when `GOOGLE_CALENDAR_ICS_URL` is set to a valid `http://` or `https://` URL. It has no flag. To turn it off, remove the setting. A `webcal://` URL does not work. Use the `https://` URL that Google gives. A space or a line break before or after the URL makes it not valid.

If the key is not set, or its value is not valid, the feature is off. The sync logs `menu: off` with the reason. If the value is not valid, the sync also logs a warning. The sync continues, and it publishes the plan as usual.

When the feature is off:

- The sync makes no pairings. Home shows no meal rows.
- With Home Assistant on, `today.json` has `"meal": null`. With Home Assistant off, the sync removes `today.json`.
- The sync removes the old `pairing_suggestions.json` from the site. If the site had one, the sync logs a warning.
- The morning digest has nothing to send.

When the feature is on, a calendar fetch that fails stops the run with an error.

See `GOOGLE_CALENDAR_ICS_URL` in the [configuration table](configuration.md#environment-variables).

## Morning digest email

The digest is a morning email that names the wine to open with today's meal. The email goes out at `DIGEST_SEND_SCHEDULE`, and only when the menu has an entry for today.

It turns on when `SMTP_USERNAME`, `SMTP_PASSWORD` and `DIGEST_RECIPIENTS` are all set. To stop the email, remove these settings.

The digest needs the menu feature. When the menu feature is off, the digest has nothing to send, so no digest email goes out.

The [configuration table](configuration.md#environment-variables) lists the `SMTP_` keys, `DIGEST_RECIPIENTS` and `SITE_URL`, with their defaults.

`SITE_URL` is the public URL of your site. The email embeds `site/logo.png` from the code in the image or the checkout, not from the run output. If that file is missing, the email uses `SITE_URL` + `/logo.png`. If the file is missing, and `SITE_URL` is not set or is not an `http://` or `https://` URL, the email has no logo, and the digest logs a warning.

## Claude tasting notes and menu enrichment

Claude writes a short tasting note for each bottle. It also reads the menu text to improve the pairings. A sync keeps a note while the wine and its marks (urgent, evolution and occasion) stay the same. New data does not change a kept note. The sync does not keep a note when the data changes one of these marks. Claude writes a note only for a week that has no kept note. Without Claude, a week keeps the note of the last plan if it has one. Other weeks have no note. Without Claude, a new meal uses keyword matching. A meal that Claude read before keeps those details while its date and name stay the same.

To replace kept notes, see [Get new tasting notes](operations.md#get-new-tasting-notes).

There are three choices. Set at most one key.

| Choice | Key to set | Keys to leave unset |
| --- | --- | --- |
| No Claude | none | `CLAUDE_CODE_OAUTH_TOKEN` and `ANTHROPIC_API_KEY` |
| Subscription | `CLAUDE_CODE_OAUTH_TOKEN` | `ANTHROPIC_API_KEY` |
| API | `ANTHROPIC_API_KEY` | `CLAUDE_CODE_OAUTH_TOKEN` |

If you set both keys, the feature is off. The sync writes no new notes and logs a warning that names both keys. Each sync logs the choice: `claude: on (subscription)`, `claude: on (API key)` or `claude: off` with the reason.

See both keys in the [configuration table](configuration.md#environment-variables).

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

For the warnings of this feature, see [Symptoms and fixes](operations.md#symptoms-and-fixes). See `CT_COMMUNITY_NOTES_RSS` in the [configuration table](configuration.md#environment-variables).

## Healthchecks.io ping

Healthchecks.io can alert you when a sync fails or does not run. A successful run pings `HEALTHCHECK_URL`. A failed run pings the same URL with `/fail` added.

Copy the ping URL from the page of the check on Healthchecks.io. Each form of the URL works: the UUID form, the ping key and slug form, and a self-hosted server. The URL must start with `https://` or `http://`. It must have no query (`?`), no fragment (`#`), no user name (`@`), no backslash, no space, and no control or non-ASCII character. If the URL is not valid, the ping is off and the log names `HEALTHCHECK_URL`.

It turns on when `HEALTHCHECK_URL` is set. To turn it off, remove the setting.

See `HEALTHCHECK_URL` and `HEALTHCHECK_DIGEST_URL` in the [configuration table](configuration.md#environment-variables).

For the check settings, the ping text and the digest pings, see [Alerts](operations.md#alerts).

## Status page

The footer of each other page has a link to the Status page (`status.html`). It shows how the last sync went, and which features are on. The site has no login, so each visitor can see this page. See [Status page](operations.md#status-page).
