#!/bin/bash
# The test site for the Frappe layer's tests (tests/site/compose.yml, ADR-002).
#   scripts/test-site.sh up     build the image, start the site or keep the one running, set it up
#   scripts/test-site.sh down   remove it with its data
# Then scripts/test.sh runs the Frappe layer's tests in it too.
set -euo pipefail
cd "$(dirname "$0")/.."

# Docker's own builder of the current context, which builds on the images Docker holds: a builder
# of the docker-container driver, where one is chosen with `docker buildx use`, copies ERPNext's
# image of about 7 GB into a store of its own for each build. BUILDX_BUILDER, where set, chooses
# another.
export BUILDX_BUILDER="${BUILDX_BUILDER:-$(docker context show)}"

# One test site per checkout, named after its path: a worktree or a second clone gets its own.
compose=(docker compose -p "haflinger-saddle-test-$(printf %s "$PWD" | sha256sum | cut -c1-8)"
  -f tests/site/compose.yml)
case "${1:-}" in
  up)
    "${compose[@]}" up --build --detach --wait
    "${compose[@]}" exec -T bench apps/haflinger_saddle/tests/site/setup.sh
    ;;
  down)
    "${compose[@]}" down --volumes
    ;;
  *)
    echo "usage: $0 up|down" >&2
    exit 2
    ;;
esac
