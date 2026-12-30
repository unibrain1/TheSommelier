---
paths: ["Dockerfile", ".dockerignore", "docker-compose*", "examples/**", "*.sh", "scripts/smoke-test.sh", ".github/workflows/**", "nginx.conf", "scripts/container_health.py", "scripts/send_digest.py", "scripts/generate_digest.py", "tests/test_docker*", "tests/test_*workflow.py", "tests/test_compose.py", "tests/test_smoke_test.py"]
---

# Container, CI and image rules

## Docker Deployment

Production runs in Docker on the owner's homelab server. The commands to restart, rebuild, or read logs on that server are in a local `deploy` skill. That skill is not in git.

Two compose files:

- `examples/compose.yaml` is for a user with no checkout. It uses the image `ghcr.io/unibrain1/thesommelier:X.Y.Z` and lists every compose option and every user setting with a comment. A test keeps its variable list in step with the code.
- `docker-compose.yml` builds the image from a checkout (`build: .`). It is generic. Host settings (DNS, port, Traefik labels and network) go in the gitignored `docker-compose.override.yml`. The sample is `docker-compose.override.yml.sample`. Production does not use a checkout. It runs the published image from the HomeLab stack `services/the-sommelier/`.

`.github/workflows/publish-image.yml` calls the shared workflow `container-image.yml` of `unibrain1/ci` (v1.14.1, pinned by commit SHA). The shared workflow runs hadolint, builds the image and runs `scripts/smoke-test.sh`. It builds for amd64 and arm64.

- A pull request builds and tests the image with `VERSION=pr`. It pushes nothing.
- A push to `main` pushes `edge` and `sha-<full 40-character commit SHA>`, with `VERSION=edge`.
- A published GitHub release `vX.Y.Z` pushes `X.Y.Z`, `X.Y` and `latest`. `latest` moves only for the highest stable release, and `X.Y` only for the highest patch release of that line.
- A published pre-release `vX.Y.Z-rc.N` pushes `X.Y.Z-rc.N` only.
- A push to a milestone branch or a tag push publishes nothing. A draft release publishes nothing until you publish it. There is no manual run.

The release commit must be on `main`. The run fails if the version tag exists. If the smoke test fails, the image gets no tag.

`.github/workflows/ci.yml` (devkit Family B) runs on each pull request and on a push to `main` or `milestone/**`. Its `App` job runs the lint (`pre-commit run --all-files`, without the `test-quick` hook) and the full pytest suite. The `docker-tests` job builds the image and runs `tests/test_docker_image.py` with `SOMMELIER_DOCKER_TESTS=1`. `.github/workflows/secrets-scan.yml` runs the devkit trufflehog scan on each pull request and on a push to `main`.

The morning digest embeds `site/logo.png`. The script looks for it in the code folder, not in `SITE_DIR`. If the file is missing, the digest uses `SITE_URL` + `/logo.png`. If `SITE_URL` is not set, or is not an `http://` or `https://` URL, the digest has no logo and logs a warning. `SITE_URL` is optional. It is a plain value: set it in `compose.yaml`, or in `.env` for `docker-compose.yml` and `fetch.sh`.

The image holds the code. The container runs no `git` and no `pip install`. It does not update itself.
A code change needs a new image. With the published image, change the image tag, then run `docker compose pull`, then `docker compose down` and `up`. From a checkout, rebuild with `docker compose build`, then `docker compose down` and `up`.
`docker compose restart` does NOT re-run the entrypoint — use `down/up` instead.
`restart` keeps the stored container config. `down/up` and `run-now` read both compose files when they run.

The build arg `VERSION` (`X.Y.Z`, `X.Y.Z-rc.N`, `edge`, `pr`, or the default `dev`) goes into `/app/site/version.json`, and the site footer shows it. The build args `REVISION` and `CREATED` go into the OCI labels of the image. Keep `CREATED` as the last `ARG`, with no `RUN` after it.

The container root is read-only. The `sommelier-data` named volume is at `/data`. The `./config` folder is at `/config`, read-only. Every write goes to `/data` or `/tmp`.

The image has a `HEALTHCHECK` that runs `scripts/container_health.py`. The check passes when nginx serves `index.html` and the mtime of the published `plan.json` is recent. That mtime is the time of the last complete run. `HEALTH_MAX_AGE_MINUTES` sets the age limit. It is optional, and the default is 600. `settings.py` owns this rule. The `run-now` service disables the check.
