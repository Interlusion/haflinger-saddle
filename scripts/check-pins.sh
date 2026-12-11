#!/bin/bash
# The packages the app adds to the test site's bench, beside those of ERPNext's image, against
# the app's dependencies in pyproject.toml, which pin each of them by exact version and no other
# (ADR-002): fails naming what to add, remove or change there, and any package of the image the
# app changed. Runs in the test site (scripts/test-site.sh up).
set -euo pipefail
cd "$(dirname "$0")/.."

# The test site of this checkout, as scripts/test-site.sh names it.
compose=(docker compose -p "haflinger-saddle-test-$(printf %s "$PWD" | sha256sum | cut -c1-8)"
  -f tests/site/compose.yml)
if [ -z "$("${compose[@]}" ps --status running --quiet bench 2>/dev/null)" ]; then
  echo "The test site isn't running: scripts/test-site.sh up" >&2
  exit 1
fi

"${compose[@]}" exec -T bench env/bin/python -I - <<'EOF'
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from packaging.version import InvalidVersion, Version

# The image's packages, as tests/site/Dockerfile notes them before it installs the app.
IMAGE = Path("/home/frappe/image-packages.txt")
PYPROJECT = Path("apps/haflinger_saddle/pyproject.toml")
# A requirement by exact version, with or without extras: `haflinger[pdf]==0.7.0`.
EXACT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*==\s*([^\s;,=]+)")


def canonical(name):
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def frozen(lines):
    """Each package `pip freeze` lists, by its name, with its version or the URL it came from;
    the app's own line left out."""
    found = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith(("#", "-e ")):
            continue
        name, _, url = line.partition(" @ ")
        if url:
            # Installed from a URL, as ERPNext's image has gunicorn.
            found[canonical(name)] = url.strip()
            continue
        name, _, version = line.partition("==")
        found[canonical(name)] = version.strip()
    found.pop("haflinger-saddle", None)
    return found


def same(pin, installed):
    """Whether the versions are equal as versions, `7.10` and `7.10.0` alike."""
    try:
        return Version(pin) == Version(installed)
    except InvalidVersion:
        return pin == installed


if not IMAGE.exists():
    sys.exit(f"{IMAGE} is missing: the test site's image is older than tests/site/Dockerfile")
image = frozen(IMAGE.read_text().splitlines())
freeze = subprocess.run(["env/bin/pip", "freeze"], capture_output=True, text=True, check=True)
bench = frozen(freeze.stdout.splitlines())
pinned = {}
for requirement in tomllib.loads(PYPROJECT.read_text())["project"]["dependencies"]:
    if not (match := EXACT.fullmatch(requirement.strip())):
        sys.exit(f"pyproject.toml: not by exact version: {requirement}")
    pinned[canonical(match[1])] = match[2]
added = {name: version for name, version in bench.items() if name not in image}
problems = [
    f"the app changed {name} of ERPNext's image from {image[name]} to {version}"
    for name, version in sorted(bench.items())
    if name in image and image[name] != version
]
problems += [
    f"pyproject.toml lacks {name}=={version}, which the app adds"
    for name, version in sorted(added.items())
    if name not in pinned
]
problems += [
    f"pyproject.toml has {name}, which the app doesn't add: remove it"
    for name in sorted(pinned)
    if name not in added
]


problems += [
    f"pyproject.toml has {name}=={pinned[name]}, the test site {version}"
    for name, version in sorted(added.items())
    if name in pinned and not same(pinned[name], version)
]
if problems:
    sys.exit("\n".join(problems))
print(f"pyproject.toml pins the {len(added)} packages the app adds")
EOF
