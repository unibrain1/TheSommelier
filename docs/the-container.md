# The container

What the container does, which files it keeps, and how to keep them in a host folder.

[Back to the README](../README.md)

The container runs a sync on a schedule. A sync fetches your CellarTracker cellar, builds the plan, and updates the site. If the menu feature is on, the sync also fetches your menu and adds wine pairings. See [Scheduling](features.md#scheduling) for the times.

Your files:

- `sommelier-data` is a Docker volume. It keeps the plan, the saved notes and the site. Keep it to keep your history.
- The `config` folder next to `compose.yaml` holds your optional `holidays.yaml` and `evolution_tracks.yaml`.

To keep the data in a host folder instead of a volume, follow the comments in `compose.yaml`. Use the same folder for both services, and let user 1000 write to it.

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

The footer of the plan page, the pick list and the status page shows the version of the image. The same value is at `/version.json`, for example `{"version": "4.3.0"}`.

| Value | Build |
| --- | --- |
| `X.Y.Z` | A published GitHub release `vX.Y.Z`. A pre-release `vX.Y.Z-rc.N` gives `X.Y.Z-rc.N`. |
| `edge` | A build of a push to the `main` branch. |
| `dev` | A local build from a checkout (`docker compose build`). |

If the page cannot read `/version.json`, the footer shows `unknown`. A `bash fetch.sh` run with no Docker has no `version.json`, so its footer shows `unknown`.

For the health check, see [Container health check](features.md#container-health-check).
