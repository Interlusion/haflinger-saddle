#!/bin/bash
# The app's JavaScript, the forms' scripts: prettier's format (.prettierrc.json) and eslint's
# rules (tool-images/javascript/eslint.config.mjs) (ADR-002). The same locally and in CI; both
# come from their image.
#   scripts/check-js.sh          checks
#   scripts/check-js.sh format   formats the scripts, as `ruff format` does the Python
set -euo pipefail
cd "$(dirname "$0")/.."

scripts='haflinger_saddle/**/*.js'
docker build -q -t haflinger-saddle-javascript tool-images/javascript >/dev/null
# As the caller, so files only their owner may read are readable, and formatted files stay theirs.
run=(docker run --rm --user "$(id -u):$(id -g)")
case "${1:-check}" in
  check)
    "${run[@]}" -v "$PWD":/repo:ro haflinger-saddle-javascript sh -c \
      "prettier --check '$scripts' && eslint --config /tools/eslint.config.mjs haflinger_saddle"
    ;;
  format)
    "${run[@]}" -v "$PWD":/repo haflinger-saddle-javascript prettier --write --log-level warn "$scripts"
    ;;
  *)
    echo "usage: scripts/check-js.sh [check | format]" >&2
    exit 2
    ;;
esac
