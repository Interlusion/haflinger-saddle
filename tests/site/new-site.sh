#!/bin/bash
# Makes a new site with ERPNext and the setup wizard's company `Example GmbH` in Germany, without
# the app, in the bench container: the test site (tests/site/setup.sh) and the site the install is
# checked on (tests/site/install.sh).
#   tests/site/new-site.sh SITE
set -euo pipefail
cd /home/frappe/frappe-bench

SITE=$1
# Its progress bars only in the log, unless it fails.
log=$(mktemp)
trap 'rm -f "$log"' EXIT
if ! bench new-site "$SITE" --mariadb-user-host-login-scope=% \
  --db-root-username root --db-root-password test-root \
  --admin-password admin --install-app erpnext > "$log" 2>&1; then
  tail -n 30 "$log" >&2
  exit 1
fi
# The encryption key before anything else: made on first use, two processes may each make
# one, and what was encrypted with the one overwritten can't be read again.
bench --site "$SITE" execute frappe.utils.password.get_encryption_key > /dev/null
# The year in the site's timezone, not the container's UTC.
year=$(TZ=Europe/Berlin date +%Y)
bench --site "$SITE" execute frappe.desk.page.setup_wizard.setup_wizard.setup_complete \
  --kwargs "{\"args\": {\"language\": \"English\", \"country\": \"Germany\",
    \"timezone\": \"Europe/Berlin\", \"currency\": \"EUR\", \"company_name\": \"Example GmbH\",
    \"company_abbr\": \"EX\", \"chart_of_accounts\": \"Standard with Numbers\",
    \"fy_start_date\": \"$year-01-01\", \"fy_end_date\": \"$year-12-31\",
    \"enable_telemetry\": 0}}" > /dev/null
