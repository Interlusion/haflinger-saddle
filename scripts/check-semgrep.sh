#!/bin/bash
# Frappe's semgrep rules over the app (ADR-002): for what they find in Frappe apps, such as
# methods open to guests, methods that change data on a GET request, and SQL built from strings.
# The same locally and in CI; semgrep comes from its image, the rules from a commit of
# frappe/semgrep-rules, raised by hand to the one `git ls-remote <repository> HEAD` names.
set -euo pipefail
cd "$(dirname "$0")/.."

RULES_REPOSITORY=https://github.com/frappe/semgrep-rules.git
RULES_COMMIT=81a6e3d47a328249e8ddf04c586e493dd5553002

rules=$(mktemp -d)
trap 'rm -rf "$rules"' EXIT
git init -q "$rules"
git -C "$rules" fetch -q --depth 1 "$RULES_REPOSITORY" "$RULES_COMMIT"
git -C "$rules" checkout -q FETCH_HEAD

docker build -q -t haflinger-saddle-semgrep tool-images/semgrep >/dev/null
# As the caller, so files only their owner may read are readable.
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/repo:ro -v "$rules":/rules:ro -w /repo \
  -e HOME=/tmp haflinger-saddle-semgrep \
  semgrep scan --config /rules/rules --error --metrics=off --disable-version-check --quiet \
  haflinger_saddle
