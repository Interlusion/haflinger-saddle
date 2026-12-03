#!/bin/bash
# Installs and uninstalls the app on a site of its own with ERPNext (REQ-001-PRS-NF003), in the
# bench container, with the checks of haflinger_saddle/tests/install_check.py before, between and
# after; run by scripts/check-install.sh. The site is made anew each time and dropped at the end;
# the test site is left as it is.
set -euo pipefail
cd /home/frappe/frappe-bench

SITE=install.localhost
PYTHON=$PWD/env/bin/python
# Dropped with the background jobs it queued, which no worker runs here and which count towards
# Frappe's limit of queued jobs for the whole bench; drop-site moves its files to an archive,
# removed in turn.
drop() {
  local archive
  archive=$(mktemp -d)
  bench purge-jobs --site "$SITE" > /dev/null 2>&1 || true
  bench drop-site "$SITE" --db-root-username root --db-root-password test-root --no-backup \
    --force --archived-sites-path "$archive" > /dev/null 2>&1 || true
  rm -rf "$archive"
}
check() {
  echo "Install check: $1"
  (cd sites && "$PYTHON" -m haflinger_saddle.tests.install_check "$SITE" "$1")
}

drop
trap drop EXIT
apps/haflinger_saddle/tests/site/new-site.sh "$SITE"
check before_install
bench --site "$SITE" install-app haflinger_saddle
check installed
bench --site "$SITE" uninstall-app haflinger_saddle --yes --no-backup
check uninstalled
echo "Install check: passed"
