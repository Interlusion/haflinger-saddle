#!/bin/bash
# veraPDF over the ZUGFeRD PDFs the test site makes (REQ-002-PRS-F004, ADR-002): the tests of the
# ZUGFeRD PDF write theirs, of one page and of several pages with a logo, and veraPDF from its
# image checks each as PDF/A-3b. Needs the test site (scripts/test-site.sh up). veraPDF runs with
# network access, without which it doesn't finish.
set -euo pipefail
cd "$(dirname "$0")/.."

# The test site of this checkout, as scripts/test-site.sh names it.
compose=(docker compose -p "haflinger-saddle-test-$(printf %s "$PWD" | sha256sum | cut -c1-8)"
  -f tests/site/compose.yml)
if [ -z "$("${compose[@]}" ps --status running --quiet bench 2>/dev/null)" ]; then
  echo "The test site isn't running: scripts/test-site.sh up" >&2
  exit 1
fi

inside=/tmp/haflinger-saddle-pdfa
samples=$(mktemp -d)
trap 'rm -rf "$samples"' EXIT
"${compose[@]}" exec -T bench rm -rf "$inside"
"${compose[@]}" exec -T -e HAFLINGER_SADDLE_PDFA_SAMPLES="$inside" bench \
  bench --site test.localhost run-tests --module haflinger_saddle.tests.test_zugferd \
  --test test_zugferd_pdf --test test_several_pages_with_a_logo
"${compose[@]}" cp bench:"$inside"/. "$samples"
for sample in one-page.pdf several-pages.pdf; do
  if [ ! -f "$samples/$sample" ]; then
    echo "The test site made no $sample" >&2
    exit 1
  fi
done

docker build -q -t haflinger-saddle-verapdf tool-images/verapdf >/dev/null
report=$(docker run --rm --user "$(id -u):$(id -g)" -v "$samples":/samples:ro \
  haflinger-saddle-verapdf --flavour 3b --format text /samples/one-page.pdf \
  /samples/several-pages.pdf </dev/null 2>"$samples/verapdf.err") || true
echo "$report"
# One line per file, PASS or FAIL; anything else, such as no report, fails too.
if [ "$(grep -c '^PASS ' <<<"$report")" -ne 2 ]; then
  tail -20 "$samples/verapdf.err" >&2
  echo "veraPDF didn't pass both ZUGFeRD PDFs as PDF/A-3b" >&2
  exit 1
fi
