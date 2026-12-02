#!/bin/bash
# The app's tests (ADR-002): the mapping's and the repository's with pytest, without a bench, then
# the Frappe layer's with Frappe's runner in the test site, where it runs (scripts/test-site.sh up).
#   scripts/test.sh [all] [pytest options]   both; the options go to pytest
#   scripts/test.sh pytest [pytest options]  pytest only
#   scripts/test.sh site [runner options]    the Frappe layer's only, with Frappe's runner
set -euo pipefail
cd "$(dirname "$0")/.."

# The test site of this checkout, as scripts/test-site.sh names it.
compose=(docker compose -p "haflinger-saddle-test-$(printf %s "$PWD" | sha256sum | cut -c1-8)"
  -f tests/site/compose.yml)

case "${1:-}" in
  all | pytest | site)
    what=$1
    shift
    ;;
  "" | -*) what=all ;;
  *)
    sed -n '4,6s/^# *//p' "$0" >&2
    exit 2
    ;;
esac

if [ "$what" != site ]; then
  uv run pytest "$@"
fi
if [ "$what" != pytest ]; then
  if [ -z "$("${compose[@]}" ps --status running --quiet bench 2>/dev/null)" ]; then
    if [ "$what" = site ]; then
      echo "The test site isn't running: scripts/test-site.sh up" >&2
      exit 1
    fi
    echo "Skipped the Frappe layer's tests: the test site isn't running (scripts/test-site.sh up)." >&2
    exit 0
  fi
  if [ "$what" = site ]; then
    "${compose[@]}" exec -T bench bench --site test.localhost run-tests --app haflinger_saddle "$@"
  else
    "${compose[@]}" exec -T bench bench --site test.localhost run-tests --app haflinger_saddle
  fi
fi
