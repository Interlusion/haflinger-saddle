#!/bin/bash
# Installs and uninstalls the app on a new site with ERPNext and checks what the install changes
# and what the uninstall leaves (REQ-001-PRS-NF003): tests/site/install.sh in the test site's
# bench, which runs (scripts/test-site.sh up). The site it makes is its own; the test site's is
# left as it is.
set -euo pipefail
cd "$(dirname "$0")/.."

# The test site of this checkout, as scripts/test-site.sh names it.
compose=(docker compose -p "haflinger-saddle-test-$(printf %s "$PWD" | sha256sum | cut -c1-8)"
  -f tests/site/compose.yml)
if [ -z "$("${compose[@]}" ps --status running --quiet bench 2>/dev/null)" ]; then
  echo "The test site isn't running: scripts/test-site.sh up" >&2
  exit 1
fi
"${compose[@]}" exec -T bench apps/haflinger_saddle/tests/site/install.sh
