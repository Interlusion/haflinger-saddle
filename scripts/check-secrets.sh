#!/bin/bash
# Secrets in the commits: gitleaks over the commits after BASE, or over all of HEAD's without
# one. A BASE this clone doesn't have, as after a force push, is scanned as all of HEAD:
# gitleaks would scan nothing and pass. The same locally and in CI.
set -euo pipefail
cd -P "$(dirname "$0")/.."

base=${1:-}
range=HEAD
if [ -n "$base" ] && [ "$base" != 0000000000000000000000000000000000000000 ]; then
  if git rev-parse --verify --quiet "$base^{commit}" >/dev/null; then
    range="$base..HEAD"
  else
    echo "::notice::$base isn't in this clone; scanning all commits of HEAD"
  fi
fi
docker build -q -t haflinger-saddle-gitleaks tool-images/gitleaks >/dev/null
# The checkout and its Git directory at their own paths: in a worktree or a submodule, .git is
# a file that names a directory outside the checkout.
history=$(git rev-parse --path-format=absolute --git-common-dir)
run=(docker run --rm -v "$PWD":"$PWD":ro -v "$history":"$history":ro -w "$PWD")
# gitleaks passes where Git can't read the commits, so Git reads them first and fails.
"${run[@]}" --entrypoint git haflinger-saddle-gitleaks rev-list --quiet "$range"
"${run[@]}" haflinger-saddle-gitleaks git --redact --no-banner --log-opts="$range" .
