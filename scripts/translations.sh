#!/bin/bash
# Brings the German translation, haflinger_saddle/locale/de.po, up to the code, in the test site
# (scripts/test-site.sh up): texts new to the code come in without German, texts gone leave, and
# texts Frappe or ERPNext translate stay theirs (REQ-001-PRS-NF004). Translate the new ones by
# hand; the development guide says how.
set -euo pipefail
cd "$(dirname "$0")/.."

# The test site of this checkout, as scripts/test-site.sh names it.
compose=(docker compose -p "haflinger-saddle-test-$(printf %s "$PWD" | sha256sum | cut -c1-8)"
  -f tests/site/compose.yml)
po=haflinger_saddle/locale/de.po

if [ -z "$("${compose[@]}" ps --status running --quiet bench 2>/dev/null)" ]; then
  echo "The test site isn't running: scripts/test-site.sh up" >&2
  exit 1
fi

# The checkout is mounted read-only in the bench: the file comes back on standard output, into a
# file outside the package until it is whole.
new=$(mktemp)
trap 'rm -f "$new"' EXIT
"${compose[@]}" exec -T bench bash -c 'cd sites && ../env/bin/python -I -' >"$new" <<'EOF'
import io
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import frappe
from babel.messages.pofile import read_po, write_po
from frappe.gettext import translate

APP = "haflinger_saddle"
frappe.init(site="test.localhost")
frappe.connect()


def german(app):
    path = translate.get_po_path(app, "de")
    if not path.exists():
        return translate.new_catalog(app, "de")
    with path.open("rb") as f:
        return read_po(f)


caught = {}


def keep(app, catalog, locale=None):
    caught["catalog"] = catalog
    return Path(os.devnull)


with patch.object(translate, "write_catalog", keep), redirect_stdout(io.StringIO()):
    translate.generate_pot(APP)
template = caught["catalog"]
# Frappe merges every app's German into one dictionary: a text of Frappe's or ERPNext's without a
# context, translated or not, stays theirs.
taken = set()
for app in ("frappe", "erpnext"):
    with translate.get_pot_path(app).open("rb") as f:
        template_of_app = read_po(f)
    for each in (german(app), template_of_app):
        taken |= {m.id for m in each if m.id and not m.context}
for message in list(template):
    if message.id and message.context is None and message.id in taken:
        template.delete(message.id)

catalog = german(APP)
# A changed text comes in anew, without the German of the text it was.
catalog.update(template, no_fuzzy_matching=True, update_creation_date=False)
catalog.fuzzy = False
out = io.BytesIO()
write_po(out, catalog, sort_output=True, ignore_obsolete=True, width=None, include_lineno=False)
sys.stdout.buffer.write(out.getvalue())
missing = sum(1 for m in catalog if m.id and not m.string)
print(f"{missing} text(s) without German", file=sys.stderr)
EOF
cp "$new" "$po"
