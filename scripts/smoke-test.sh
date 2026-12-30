#!/usr/bin/env bash
# Check the version file and the OCI labels of the image in IMAGE.
# publish-image.yml names this file in the smoke-test input of
# container-image.yml of unibrain1/ci, which runs it before the image gets a tag.
set -euo pipefail

: "${IMAGE:?IMAGE is not set. Set it to the image to test.}"
: "${VERSION:?VERSION is not set. Set it to X.Y.Z, X.Y.Z-rc.N, edge or pr.}"
: "${REVISION:?REVISION is not set. Set it to the full commit SHA.}"

fail() {
  echo "Smoke test failed: $1" >&2
  exit 1
}

check() { # <name> <actual> <expected>
  [[ "$2" == "$3" ]] || fail "$1 is '$2'. Expected '$3'."
}

# The footer of the site shows this file. On a push or a release, the workflow
# sets the version label itself, so only this file proves that the VERSION build
# arg reached the build. This run comes first, because it pulls a remote image
# that docker inspect then needs.
info="$(docker run --rm --network none --entrypoint cat "$IMAGE" /app/site/version.json)" ||
  fail "docker cannot read /app/site/version.json."
labels="$(docker inspect --format '{{json .Config.Labels}}' "$IMAGE")" ||
  fail "docker cannot read the image labels."
echo "Version file: $info"
echo "Labels: $labels"

app_version="$(jq -r '.version // ""' <<<"$info")" ||
  fail "/app/site/version.json is not valid JSON."
label() { jq -r --arg key "org.opencontainers.image.$1" '.[$key] // ""' <<<"$labels"; }
version_label="$(label version)" || fail "the image labels are not valid JSON."
revision_label="$(label revision)" || fail "the image labels are not valid JSON."

check "the version in version.json" "$app_version" "$VERSION"
check "the version label" "$version_label" "$VERSION"
check "the revision label" "$revision_label" "$REVISION"

echo "Smoke test passed."
