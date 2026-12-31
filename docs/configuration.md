# Configuration

How The Sommelier reads its settings, and a table of the environment variables that you set.

[Back to the README](../README.md)

## How settings work

The Sommelier reads all settings from environment variables. In Docker, `compose.yaml` passes them to the container. For a run from a checkout, `.env.sample` lists the variables.

Two variables are required: `USERNAME` and `PASSWORD`. If one is missing, empty, starts with `op://`, or holds a control character (for example a line break), the run stops with an error that names the variable.

Each optional feature has its own section in [Optional features](features.md). Each sync logs the state of each feature.

A feature turns on when all its settings are present and valid. To turn a feature off, remove its settings. One feature also has an on/off flag: `HA_ENABLED`. The flag accepts `true`, `false`, `1`, `0`, `yes` and `no`. `false`, `0` and `no` turn the feature off. An empty value or any other value also turns it off and logs a warning. Home Assistant has no other setting, so it turns on only when `HA_ENABLED` is `true`, `1` or `yes`.

Claude has no flag. Set one of its two keys, or neither. The [choice table](features.md#claude-tasting-notes-and-menu-enrichment) shows the three choices.

In `compose.yaml`, a secret is a line with `${NAME}`. Compose reads its value from `.env` or the host environment. Edit every other optional value in `compose.yaml`. To use an optional line, remove the `# ` from it.

Choose how the values reach The Sommelier:

- Plain values in `.env`: run `bash fetch.sh`. The script reads `.env` only when `USERNAME` or `PASSWORD` is not in the shell. Then each value in `.env` replaces the same variable in the shell. When both are in the shell (for example with `op run`), the script does not read `.env`. Then a `GOOGLE_CALENDAR_ICS_URL` that is only in `.env` is not read, and the menu feature is off.
- Docker with `compose.yaml`: compose reads `.env` or the host environment for each `${NAME}`.
- Docker with `docker-compose.yml`: compose passes the values with `env_file: .env`, so `.env` must hold plain values.
- 1Password references: see [Keep secrets in 1Password](#keep-secrets-in-1password).

Do not commit `.env`. Git ignores it.

### Environment variables

The kind tells where the value goes when you use `compose.yaml`. Put a `secret` in `.env` or the host environment. Edit a `plain` value or a `flag` in `compose.yaml`.

| Name | Default | Required | Kind | Feature and use |
| --- | --- | --- | --- | --- |
| `USERNAME` | none | Yes | secret | CellarTracker user name. |
| `PASSWORD` | none | Yes | secret | CellarTracker password. |
| `GOOGLE_CALENDAR_ICS_URL` | none | No | secret | Menu pairing. Secret `.ics` URL (`http://` or `https://`) of the menu calendar. With `http://`, each sync logs a warning, because the URL holds a secret. |
| `TZ` | `America/Los_Angeles` in `compose.yaml` | No | plain | Time zone of the plan weeks and the schedules. |
| `SYNC_SCHEDULE` | `*/30 6-21 * * *;0 22 * * *` | No | plain | Cron expressions for the sync, separated by `;`. A line break or other control character, or an expression that is not valid, stops the container start. |
| `DIGEST_SEND_SCHEDULE` | `0 8 * * *` | No | plain | One cron expression for the morning digest email. A line break or other control character, more than one expression, or an expression that is not valid stops the container start. It must fire after the first `SYNC_SCHEDULE` run of the day. |
| `SMTP_USERNAME` | none | For the digest | secret | Digest email. On when `SMTP_USERNAME`, `SMTP_PASSWORD` and `DIGEST_RECIPIENTS` are set. |
| `SMTP_PASSWORD` | none | For the digest | secret | Digest email. SMTP password. |
| `DIGEST_RECIPIENTS` | none | For the digest | plain | Digest email. Comma-separated addresses. |
| `SMTP_HOST` | `smtp.gmail.com` | No | plain | Digest email. SMTP server. |
| `SMTP_PORT` | `587` | No | plain | Digest email. SMTP port. |
| `SMTP_FROM` | value of `SMTP_USERNAME` | No | plain | Digest email. Sender address. |
| `SITE_URL` | none | No | plain | Public URL of your site. The digest email may use it to show the logo. |
| `CLAUDE_CODE_OAUTH_TOKEN` | none | For notes | secret | Claude notes and menu enrichment with your Claude subscription. Set at most one Claude key. See [Claude login](features.md#claude-login). |
| `ANTHROPIC_API_KEY` | none | For notes | secret | Claude notes and menu enrichment on your API bill. Set at most one Claude key. See [Claude login](features.md#claude-login). |
| `CT_COMMUNITY_NOTES_RSS` | none | For community notes | secret | Community notes. RSS URL of the CellarTracker notes feed. It holds a token. |
| `HEALTHCHECK_URL` | none | For the ping | secret | Healthchecks.io. The full ping URL of the check. It holds the key. On when the URL is set. With `http://`, each sync logs a warning. |
| `HEALTHCHECK_DIGEST_URL` | none | No | secret | Healthchecks.io. The full ping URL of a second check for the scheduled digest send. It holds the key. When set, the digest send pings this check, not `HEALTHCHECK_URL`. With `http://`, each sync logs a warning. |
| `HA_ENABLED` | off | No | flag | Home Assistant. Only `true`, `1` or `yes` turns on the Home Assistant data. |
| `HEALTH_MAX_AGE_MINUTES` | `600` | No | plain | Container health check. Docker marks the container as unhealthy when the plan is older than this many minutes. See [Container health check](operations.md#container-health-check). |
| `CELLAR_HISTORY_START` | none | No | plain | Cellar Insights. First day of the history, as `YYYY-MM-DD`. Use a date from 1900 that is not in the future. Bottles held that day count as opening stock. With no value, the history starts at the first purchase. See [Cellar Insights](operations.md#cellar-insights). |

## Keep secrets in 1Password

Write `NAME=op://vault/item/field` lines in a file named `op.env`. The file holds references, not secrets. `op run` replaces each `op://` value in the environment of the command before the command starts.

```bash
op run --env-file=op.env -- docker compose up -d
```

- Compose reads the required variables in every command. Add the `op run` prefix to `logs`, `ps`, `down` and `run-now` also, for example `op run --env-file=op.env -- docker compose logs -f`. Without it, these commands stop with "required variable USERNAME is missing a value".
- This works with `compose.yaml`, which reads each `${NAME}` from the environment. It does not work with `docker-compose.yml`, which reads `env_file: .env`.
- For a run from a checkout, use `op run --env-file=op.env -- bash fetch.sh`. `op.env` must also hold the plain values, such as `SMTP_HOST`. With both required values resolved, `fetch.sh` does not read `.env`.
- A required value that still starts with `op://` stops the run with an error that names the variable. A folder path that starts with `op://` also stops the run. An optional feature that needs such a value is off, and the log shows a warning.
