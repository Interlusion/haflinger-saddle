#!/bin/bash
# Makes the test site in the bench container, or brings a kept one up to date; run by
# scripts/test-site.sh. A new site gets ERPNext, the setup wizard's company `Example GmbH` in
# Germany, and the app; a kept one is migrated when the image brings other versions or the app
# changed what migrating installs, and one whose making didn't finish is refused.
set -euo pipefail
cd /home/frappe/frappe-bench

SITE=test.localhost
bench set-config -g db_host db
bench set-config -gp db_port 3306
for key in redis_cache redis_queue redis_socketio; do
  bench set-config -g "$key" redis://valkey:6379
done
# The image's apps.txt ends without a newline.
grep -qx haflinger_saddle sites/apps.txt || printf '\nhaflinger_saddle\n' >> sites/apps.txt

# What a kept site is migrated for: other versions of Frappe and ERPNext, or a change of the app
# outside its tests, which may change what migrating installs (DocTypes, custom fields, patches).
versions=$(env/bin/python -c 'import erpnext, frappe; print(frappe.__version__, erpnext.__version__)')
app=$(cd apps/haflinger_saddle/haflinger_saddle \
  && find . -path ./tests -prune -o -type f \( -name '*.py' -o -name '*.json' -o -name '*.txt' \) \
    -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)
versions="$versions $app"
stamp=sites/$SITE/test-site-versions
if [ ! -d "sites/$SITE" ]; then
  # Its progress bars only in the log, unless it fails.
  log=$(mktemp)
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
  bench --site "$SITE" install-app haflinger_saddle
  bench --site "$SITE" set-config allow_tests true
elif [ ! -f "$stamp" ]; then
  echo "sites/$SITE is incomplete: scripts/test-site.sh down, then up" >&2
  exit 1
elif [ "$(cat "$stamp")" != "$versions" ]; then
  bench --site "$SITE" migrate
fi
echo "$versions" > "$stamp"
