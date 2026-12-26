# The test site's image (ADR-002): ERPNext's official image, pinned by digest, with Ghostscript for
# the ZUGFeRD PDF, the Chromium Frappe prints with, in the version Frappe pins, with the library
# its x86 build needs and the image lacks (ATK's bridge; the ARM build needs none), and the app
# installed into the bench with its dependencies. The app's source is mounted over its copy when
# the site runs (compose.yml), so a change of code needs no new image; a change of pyproject.toml
# does, which `scripts/test-site.sh up` builds.
FROM frappe/erpnext:v16.62.0@sha256:142d881a520427c78bade094e4598a7cc183d0d0d6918f34cabfd9548e32ce64

USER root
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ghostscript libatk-bridge2.0-0t64 \
    && rm -rf /var/lib/apt/lists/*
USER frappe

# Only what pip needs to install the app and its dependencies, so that the image is built again
# when they change, not when the code does.
WORKDIR /home/frappe/frappe-bench
# The mounted checkout belongs to the host's user, which in CI isn't frappe's uid: Git refuses
# such a repository, and Frappe's extraction of the texts to translate asks Git what it ignores
# (REQ-001-PRS-NF004).
RUN git config --global --add safe.directory /home/frappe/frappe-bench/apps/haflinger_saddle
# Frappe would download it on the first print otherwise (REQ-002-PRS-F004).
RUN bench setup-chrome
# The image's packages, before the app's: scripts/check-pins.sh compares what the app adds with
# the exact versions in pyproject.toml.
RUN env/bin/pip freeze > /home/frappe/image-packages.txt
COPY --chown=frappe:frappe pyproject.toml README.md LICENSE apps/haflinger_saddle/
COPY --chown=frappe:frappe haflinger_saddle/__init__.py apps/haflinger_saddle/haflinger_saddle/
RUN env/bin/pip install --no-cache-dir --editable apps/haflinger_saddle
