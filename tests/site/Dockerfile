# The test site's image (ADR-002): ERPNext's official image, pinned by digest, with Ghostscript for
# the ZUGFeRD PDF, the Chromium Frappe prints with, in the version Frappe pins, with the library
# its x86 build needs and the image lacks (ATK's bridge; the ARM build needs none), and the app
# installed into the bench with its dependencies. The app's source is mounted over its copy when
# the site runs (compose.yml), so a change of code needs no new image; a change of pyproject.toml
# does, which `scripts/test-site.sh up` builds.
FROM frappe/erpnext:v16.55.0@sha256:15a1270f7d8d674de5facd16c3390665a12bd632f5abb846bdd67b61d7461d84

USER root
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ghostscript libatk-bridge2.0-0t64 \
    && rm -rf /var/lib/apt/lists/*
USER frappe

# Only what pip needs to install the app and its dependencies, so that the image is built again
# when they change, not when the code does.
WORKDIR /home/frappe/frappe-bench
# Frappe would download it on the first print otherwise (REQ-002-PRS-F004).
RUN bench setup-chrome
COPY --chown=frappe:frappe pyproject.toml README.md LICENSE apps/haflinger_saddle/
COPY --chown=frappe:frappe haflinger_saddle/__init__.py apps/haflinger_saddle/haflinger_saddle/
RUN env/bin/pip install --no-cache-dir --editable apps/haflinger_saddle
