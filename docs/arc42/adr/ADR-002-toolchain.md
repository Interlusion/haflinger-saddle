# ADR-002: Toolchain: ERPNext 16, Haflinger pinned exactly, the mapping tested without a bench

| Meta | Value |
| :- | :- |
| **Status** | Accepted |
| **Date** | 2026-12-12 |
| **Author** | loxy (drafted with Claude) |

## Context

The app installs into a bench ([ADR-001](ADR-001-a-frappe-app.md)): bench installs it with pip into the bench's Python environment, next to Frappe, ERPNext and Haflinger. It is maintained mostly by agents with a person reviewing, who need fast, strict checks that run the same everywhere, as Haflinger's do (HAFL-ADR-002).

What the versions allow (read from Frappe's and ERPNext's `pyproject.toml` on 2026-11-20):

- Frappe 16 requires Python `>=3.14,<3.15`, ERPNext 16 `>=3.14`; Frappe 15 accepts `>=3.10,<3.15`, ERPNext 15 `>=3.10`. Haflinger requires 3.14 (HAFL-ADR-002).
- An app names the Frappe versions it runs on in `[tool.bench.frappe-dependencies]`, which bench checks when it installs the app; ERPNext 16 names `frappe = ">=16.60.0,<17.0.0"`.
- Haflinger is at 0.x, where a minor version may change the API (HAFL-ADR-013).
- Frappe pins its own dependencies by exact version in its `pyproject.toml`, such as `pypdf==6.21.4` in Frappe 16.63 (read on 2026-12-11).
- bench installs an app's dependencies with pip, from its `pyproject.toml`, at `bench get-app` and at `bench update`, which migrates the sites and restarts the workers after it; so do the images built from a list of apps, as frappe_docker's `apps.json`, and Frappe Cloud. None of them takes a constraints file.
- On ERPNext 16.62's image, the app adds five packages to the bench: Haflinger, saxonche, factur-x, iso4217 and defusedxml; the others Haflinger needs, such as lxml and pypdf, are in the image already, at Frappe's pins (measured on 2026-12-11).

What `bench new-app` writes on Frappe 16:

- a `pyproject.toml` with `flit_core`, the version in the package's `__init__.py`, `requires-python = ">=3.14"`, `[tool.bench.dev-dependencies]`, Frappe Cloud's system packages in the older `[deploy.dependencies.apt]` table, and ruff with Frappe's style: tabs, lines of 110;
- a pre-commit configuration with ruff, prettier and eslint;
- a CI workflow that sets up a bench with MariaDB and Redis, installs the app into a new site and runs `bench run-tests`, and a linter workflow that runs Frappe's semgrep rules.

Frappe's tests need a site, with MariaDB and Redis, which takes minutes to set up.

Tried on 2026-12-01 with ERPNext's official image `frappe/erpnext:v16.55.0`, MariaDB and Valkey in Docker Compose, and a throwaway app mounted into the bench's `apps` and installed with the bench's pip, Haflinger with it:

- Frappe's runner ran the app's tests once the site allowed tests (`allow_tests`); the image needed no further packages. It runs Python 3.14.
- A new site with ERPNext took 45 s; ERPNext's setup wizard for `Example GmbH` (Germany, EUR), run once with `bench execute`, about 7 s; a test that created and submitted a sales invoice, under 2 s.
- ERPNext 16 makes its test data (`_Test Company` and the rest) for its own tests only; for another app's, the site has no company, fiscal year or warehouse types until the setup wizard has run.
- An image built on the official one installed Ghostscript 10.05.1 from Debian in 9 s.
- `as_dict()` gave the quantity `3` as the float `3.0`. The mapping between ERPNext's documents and Haflinger's model is where most of the app's errors would be ([ITEM-001](../../backlog/item-001-invoices-in-erpnext.md)).

## Decision

- **ERPNext 16 and Frappe 16**, named in `[tool.bench.frappe-dependencies]` with an upper bound below 17; the lower bounds are the versions the app is first tested on. ERPNext 17 comes as a change of these bounds, tested like any other.
- **Python 3.14**, `requires-python = ">=3.14"` as bench writes it, and `.python-version`.
- **Haflinger, and each package it needs that ERPNext's image lacks, pinned by exact version** in `pyproject.toml`, as Frappe pins its own: a bench, an image and Frappe Cloud install the versions the tests ran with, pytest's and the test site's alike, and `scripts/check-pins.sh` keeps the list to what the app adds to the test site's bench. The packages Haflinger needs that ERPNext's image has, such as pypdf, come in the bench's versions, which pytest's may differ from. Dependabot raises the pins after its cooldown, within Haflinger's patch versions while it is at 0.x; Haflinger's next minor version, which may change the API, is raised by hand after reading its changelog, as a change of its own. From Haflinger 1.0.0, Dependabot raises it within its major version too, and its ignore rule for Haflinger's minor versions goes. The pins are in `pyproject.toml`, not in this ADR.
- **The mapping in plain Python**: the modules that turn ERPNext's documents into Haflinger's model and back take and return plain data, such as a document's `as_dict()`, and import nothing of Frappe or ERPNext. pytest tests them with uv, without a bench, in seconds, and basedpyright checks them strictly.
- **A thin Frappe layer**: hooks, custom fields, buttons, background jobs and database access, tested with Frappe's runner in the test site below; the ZUGFeRD PDF there with Ghostscript, checked with veraPDF from its image, pinned by digest, on PDFs the test site makes ([ADR-001](ADR-001-a-frappe-app.md)).
- **The test site from ERPNext's official image**, the same on a developer's machine and in CI: Docker Compose with `frappe/erpnext` pinned by digest, MariaDB and Valkey, and an image built on the official one that adds Ghostscript and the Chromium Frappe prints with, in the version Frappe pins. The app is mounted into the bench and installed with its pip. The site is created once, with ERPNext's setup wizard for `Example GmbH` in Germany and the test data the app's tests need, made by the app's own code; a developer's site is kept between runs, CI makes a new one for each run. Dependabot proposes each new image as a change of its own; the image pinned when the app's tests first run gives ERPNext's lower bound.
- **What bench writes, kept where Frappe needs it**: `flit_core` and the version in `__init__.py`; Frappe's semgrep rules in CI, pinned to a commit, for what they find in Frappe apps, such as methods open to guests, methods that change data on a GET request, and SQL built from strings; they don't find a missing permission check, which the app's tests and review cover. Frappe Cloud's system packages go into the current `[tool.frappe-cloud]` table ([ADR-001](ADR-001-a-frappe-app.md)), not the older one.
- **ruff as in Haflinger**: 4 spaces, lines of 100 and Haflinger's strict rule set, which catches mistakes such as a bare `except` or SQL built from strings before review. Files Frappe generates in tabs are reformatted once. The app doesn't set Frappe's `export_python_type_annotations` hook, so Frappe writes no type hints into its DocTypes' controllers; should it be set, Frappe's exporter keeps the file's indentation. Two settings for Frappe: `typing-modules = ["frappe.types.DF"]`, so that ruff would read `DF.Literal["Draft", "Sent"]` in such hints as `Literal`, and the pytest rules off for the Frappe layer's tests, which are unittest classes.
- **uv beside bench**: uv locks the development tools and the dependencies the mapping's tests need, and runs mdformat, ruff, basedpyright, zizmor and `uv audit` of the lock, as in Haflinger. The checks whose tools aren't on PyPI (the links with lychee, the secrets with gitleaks, the workflows with actionlint, Frappe's semgrep rules, veraPDF and the JavaScript check) run from Docker images under `tool-images/`, each pinned by digest, which Dependabot raises. `pyproject.toml` is the one `bench new-app` writes, merged with the checks' tools: the app's project, its pins and Frappe's tables beside uv's dependency groups and the tools' settings.
- **JavaScript** for the buttons in ERPNext's forms: prettier and eslint, from an image of their own as the other checks' tools (`scripts/check-js.sh`), with the app's own settings rather than bench's: 4 spaces and lines of 100, as its Python, and eslint's recommended rules with the globals Frappe's desk provides.

## Alternatives Considered

### Alternative 1: Frappe's tooling alone

Every test with `bench run-tests` in a site, checks through pre-commit, no uv.

**Rejected because**: every test, the mapping's included, would wait for a site that takes minutes to set up, and the mapping changes most often. Agents need checks that run in seconds.

### Alternative 2: ERPNext 15 too

**Rejected because**: Haflinger needs Python 3.14, at the top of what Frappe 15 accepts; supporting 15 means a second bench in CI and a second set of versions for every change, for benches that would have to move to Python 3.14 first.

### Alternative 3: Frappe's style, tabs, lines of 110 and Frappe's loose rule set

As `bench new-app` configures ruff, with about 20 rules off, among them unused imports and `raise` without `from`.

**Rejected because**: the code is written mostly by agents, whom strict rules help most, and one style across Haflinger and the app carries code, reviews and configuration over; the formatter turns what Frappe generates, and what Frappe's developers contribute, into it.

### Alternative 4: Haflinger without an upper bound

**Rejected because**: while Haflinger is at 0.x, a minor version may change the API, and an update in the bench would break the app without a change of its own.

### Alternative 4a: Haflinger within one minor version, the tested versions in a constraints file

The requirement a range below Haflinger's next minor version, as the app had it until 0.5.0, and the versions the tests ran with in a `constraints.txt` that a release carries and the operator installs.

**Rejected because**: images built from a list of apps and Frappe Cloud can't apply a constraints file, and `bench update` migrates and restarts before the operator could; a site would run versions no test ran with.

### Alternative 5: A bench built in CI, as `bench new-app`'s workflow does

CI installs Frappe and ERPNext from their repositories into a new bench, with MariaDB and Redis as services, on each run.

**Rejected because**: it builds what the official image already holds, for minutes on each run, and a developer needs a bench of their own to run the same tests; its versions follow branches rather than one pinned image that Dependabot updates.

### Alternative 6: ERPNext's own test data

ERPNext's tests make `_Test Company` and the records around it.

**Rejected because**: ERPNext makes them for its own tests only, and they don't describe a German company; the app's tests need one with German taxes and addresses.

## Consequences

### Positive

- The mapping, where most errors would be, is tested in seconds, without a bench.
- The app installs like a Frappe app for bench and Frappe Cloud, and its code reads like Haflinger's.
- An update of Haflinger, or of a package it needs, reaches a site only when the app is tested with it, however the site installs the app, unless another app in the bench requires another version.

### Negative

- Two test runners, pytest and Frappe's, and Docker for the Frappe layer's tests, locally and in CI.
- The official image is built to run ERPNext, not to test apps; a change in it can break the test site, which shows in Dependabot's change of the image.
- The app makes and keeps its own test data in step with ERPNext's setup.
- Files Frappe generates, and code taken from Frappe or ERPNext, are reformatted to spaces.
- Haflinger's pin is raised by hand to each of its minor versions while it is at 0.x.
- Another app in the same bench that needs another version of a pinned package gets its way where bench installs it after the app: pip installs over the pin with no more than a warning, and `bench pip check` shows the conflict.
- A fixed version of a pinned package, as for a vulnerability in what reads received invoices, reaches a site only with a release of the app; such a fix gets a patch release at once ([releasing](../../guides/releasing.md)).

## Reconsideration Triggers

1. ERPNext 17 is released, or Frappe changes the Python version it requires.
2. Haflinger reaches 1.0.0: Dependabot then raises its minor versions too.
3. The mapping can't be kept free of Frappe without copying what Frappe computes, such as taxes or rounding.
4. ERPNext's official image no longer runs Frappe's test runner, or is no longer published.

## Compliance

- The mapping's modules SHALL NOT import Frappe or ERPNext.
- The app's dependencies in `pyproject.toml` SHALL pin, by exact version, each package the app adds to the test site's bench, and no other.
- CI SHALL run the mapping's tests without a bench, and the Frappe layer's in a site of ERPNext's official image, pinned by digest.

## References

- [ADR-001](ADR-001-a-frappe-app.md), [ITEM-001](../../backlog/item-001-invoices-in-erpnext.md)
- HAFL-ADR-002, HAFL-ADR-013, among [Haflinger's ADRs](https://github.com/Interlusion/haflinger/blob/main/docs/arc42/adr/README.md)
