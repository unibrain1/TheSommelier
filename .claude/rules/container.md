---
paths: ["Dockerfile", ".dockerignore", "docker-compose*", "examples/**", "*.sh", ".github/workflows/**", "nginx.conf", "scripts/container_health.py", "scripts/send_digest.py", "scripts/generate_digest.py", "tests/test_docker*", "tests/test_*workflow.py", "tests/test_compose.py"]
---

# Container, CI and image rules

## Docker Deployment

Production runs in Docker on the owner's homelab server. The commands to restart, rebuild, or read logs on that server are in a local `deploy` skill. That skill is not in git.

Two compose files:

- `examples/compose.yaml` is for a user with no checkout. It uses the image `ghcr.io/unibrain1/thesommelier:4.2` and lists every compose option and every env variable with a comment. A test keeps its variable list in step with the code.
- `docker-compose.yml` builds the image from a checkout (`build: .`). It is generic. Host settings (DNS, port, Traefik labels and network) go in the gitignored `docker-compose.override.yml`. The sample is `docker-compose.override.yml.sample`. Production does not use a checkout. It runs the published image from the HomeLab stack `services/the-sommelier/`.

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
