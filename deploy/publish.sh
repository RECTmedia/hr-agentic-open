#!/bin/sh
# Build the three images for linux/amd64 + linux/arm64 and push them to GHCR, tagged with the git short SHA and latest.
#   podman login ghcr.io   (a token with write:packages), then from the repo root:  sh deploy/publish.sh
# The web image is built with placeholder addresses; web/docker-entrypoint.sh puts SUPABASE_URL, SUPABASE_ANON_KEY and
# API_URL in at start, so one image serves any domain (docker-compose.yml, deploy/docker-compose.yml).
# PUSH=0 builds in local Podman storage for one platform:
#   PUSH=0 PLATFORM=linux/arm64 sh deploy/publish.sh
set -eu
cd "$(dirname "$0")/.."
if [ -n "$(git status --porcelain)" ]; then
  echo "commit first: the tag must name the code in the image" >&2
  exit 1
fi
sha=$(git rev-parse --short HEAD)
platforms=$(printf '%s' "${PLATFORM:-linux/amd64,linux/arm64}" | tr , ' ')
if [ "${PUSH:-1}" = 0 ]; then
  case "${PLATFORM:-}" in
    ""|*,*) echo "PUSH=0 needs one PLATFORM, such as linux/arm64" >&2; exit 1 ;;
  esac
fi

build() (
  name=$1
  shift
  ref="ghcr.io/rectmedia/hr-agentic-$name"
  if [ "${PUSH:-1}" = 0 ]; then
    podman build --platform "$PLATFORM" -t "$ref:$sha" -t "$ref:latest" "$@"
    exit 0
  fi

  manifest="localhost/hr-agentic-$name:publish-$sha-$$"
  podman manifest create "$manifest"
  trap 'podman manifest rm "$manifest" >/dev/null || true' 0
  # Build one platform at a time so the two web builds fit in a 4 GB VM.
  for platform in $platforms; do
    platform_tag=$(printf '%s' "${platform#linux/}" | tr / -)
    platform_ref="$ref:$sha-$platform_tag"
    podman build --platform "$platform" -t "$platform_ref" "$@"
    podman manifest add "$manifest" "containers-storage:$platform_ref"
    podman push "$platform_ref" "docker://$platform_ref"
  done
  podman manifest push --all "$manifest" "docker://$ref:$sha"
  podman manifest push --all "$manifest" "docker://$ref:latest"
)

build api -f api/Dockerfile .
build mcp-cv mcp-cv
build web \
  --build-arg NEXT_PUBLIC_SUPABASE_URL=https://supabase.placeholder.invalid \
  --build-arg NEXT_PUBLIC_SUPABASE_ANON_KEY=placeholder-anon-key \
  --build-arg NEXT_PUBLIC_API_URL=https://api.placeholder.invalid \
  web
echo "done: $sha and latest"
