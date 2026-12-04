#!/bin/bash
# Makes the test site in the bench container, or brings a kept one up to date; run by
# scripts/test-site.sh. A new site gets ERPNext, the setup wizard's company `Example GmbH` in
# Germany (tests/site/new-site.sh), and the app; a kept one is migrated when the image brings
# other versions or the app changed what migrating installs, and one whose making didn't finish
# is refused.
set -euo pipefail
cd /home/frappe/frappe-bench

SITE=test.localhost
bench set-config -g db_host db
bench set-config -gp db_port 3306
for key in redis_cache redis_queue redis_socketio; do
  bench set-config -g "$key" redis://valkey:6379
done
# The image keeps the built assets beside the sites, where a site that prints looks for them.
[ -e sites/assets ] || ln -s ../assets sites/assets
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
  apps/haflinger_saddle/tests/site/new-site.sh "$SITE"
  bench --site "$SITE" install-app haflinger_saddle
  bench --site "$SITE" set-config allow_tests true
elif [ ! -f "$stamp" ]; then
  echo "sites/$SITE is incomplete: scripts/test-site.sh down, then up" >&2
  exit 1
elif [ "$(cat "$stamp")" != "$versions" ]; then
  bench --site "$SITE" migrate
fi
echo "$versions" > "$stamp"
