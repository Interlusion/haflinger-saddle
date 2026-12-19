# AGENTS.md

Instructions for coding agents working on Haflinger Saddle. `CLAUDE.md` imports this file; edit the rules here.

## Project

Haflinger Saddle: XRechnung and ZUGFeRD e-invoicing for ERPNext, a Frappe app built on the [Haflinger](https://github.com/Interlusion/haflinger) library. It maps ERPNext's sales and purchase invoices to and from Haflinger's model of the EN 16931 business terms, and renders the readable PDF of an outgoing invoice with ERPNext's print formats. See `README.md` and the [docs](docs/README.md).

## Rules

- **Format knowledge lives in Haflinger.** The elements of CII and UBL, the official rules and how XML goes into a ZUGFeRD PDF belong to the library; this app holds none of them. What the library lacks is changed there, in its own repository (HAFL-ADR-001); a spec that waits for it cites Haflinger's backlog item by its ID, such as `HAFL-ITEM-005`.
- **Easy to install, for anyone.** The app installs into a bench like any other app, with nothing else to host. What needs more than pip, such as Ghostscript for the ZUGFeRD PDF, is optional, and the app says plainly where it is missing; it never hands out a PDF that only looks like ZUGFeRD.
- **Incoming invoices are outside input.** They are read only through Haflinger, in a background job, with a size limit.
- **An offer or a hint names only what its user may do, in the record's current state.** A button, or a next step, for a user without the right, or on a closed, rejected or moved record, is a bug; a step on another record, in a text the app stores or shows to whoever opens the record, names who may take it, by role. Check both, the user and the state, wherever a change adds or moves one.
- **Amounts are `Decimal`, exactly as ERPNext keeps them.** ERPNext hands numbers to Python as floats; the mapping turns each into a `Decimal` at its field's precision, with no float arithmetic and no rounding on the way, except that a float is first taken at the nine places ERPNext's number columns keep (REQ-001-PRS-NF001).
- **GPL-3.0**, as the app imports ERPNext. Code from other apps comes in only under a licence compatible with it, and with attribution ([ADR-003](docs/arc42/adr/ADR-003-licences-and-name.md)).
- The project is **Haflinger Saddle** in prose, `haflinger_saddle` as the app and package, `haflinger-saddle` as the repository, and `SADL` as the project code that others use for its documents (`SADL-ADR-001`).
- The names "ERPNext" and "Frappe" don't go into the project or package name (Frappe's trademark policy); descriptions may say "for ERPNext".
- Nothing specific to one company goes into this repository: examples use placeholders such as `Example GmbH`, and no real VAT identifiers, IBANs or BICs.

## Docs

Start at `docs/README.md`; how to work on the app, its tests and the test site: the [development guide](docs/guides/development.md). Decisions are ADRs, the specs are the contract: a changed behaviour starts there, then tests, then code. Read REQ-001 first, then the spec the placement map in the [specs index](docs/specs/README.md) names.

- **Tests first** where a spec's Definition of Done describes the behaviour: write the failing test from it, run it red, then write the code. Commit the tests before the code (`test:` then `feat:`).
- Write requirement IDs in full (`REQ-003-PRS-F015`, not `PRS-F015`), each by name, never as a range, so that a search finds every mention, and business terms by their EN 16931 ID (`BT-110`, `BG-23`).
- In a spec whose header has a `Next case key` (REQ-001, REQ-003), a test names the cases it proves by their keys in a comment above it (`# REQ-003-D042`), and the spec names no test ([specs index](docs/specs/README.md#ids)).
- **ADRs and specs state the rule, not the current version.** Version bounds and pins live where the tools read them, such as `pyproject.toml`; a version stays in a document only as a dated fact ("measured with ERPNext 16.55.0 on 2026-11-20").
- **Analyses are temporary.** `docs/analysis/analysis-NNN-*.md` hold reviews and research; once their findings are carried into ADRs, specs, guides or the backlog, they move to `docs/analysis/archive/`. ADRs, specs and guides never link to an analysis: they state the facts they rely on.

Haflinger's documents are named by their ID with Haflinger's project code in front, `HAFL-ADR-010`, `HAFL-REQ-004-PRS-F007`, mostly without a link: IDs never change, paths and headings may. Haflinger knows next to nothing of this app; references run from here to there.

## Conventions

- Conventional Commits: `feat`, `fix`, `docs`, `ci`, `chore`, `refactor`, `test`.
- Keep scripts and agents off `api.github.com`: use `git ls-remote`, `raw.githubusercontent.com`, `releases.atom`.
- Markdown: one line per paragraph, no hard wrapping. The README's links are absolute (`https://github.com/Interlusion/haflinger-saddle/blob/main/<path>`); the few links into Haflinger are absolute, to its `main` branch; everywhere else they are relative.
- Checks: `uv run ruff check`, `uv run ruff format --check`, `uv run mdformat --check .`, `uv run basedpyright`, `scripts/test.sh`, and with Docker `scripts/check-install.sh`, `scripts/check-pdfa.sh`, `scripts/check-links.sh`, `scripts/check-workflows.sh`, `scripts/check-js.sh`, `scripts/check-secrets.sh`, `scripts/check-semgrep.sh` and `scripts/check-pins.sh`; CI runs them, with `uv audit --locked`. `scripts/test.sh` runs the Frappe layer's tests only where the test site runs (`scripts/test-site.sh up`), and `scripts/check-install.sh`, `scripts/check-pdfa.sh` and `scripts/check-pins.sh` fail without it; a change to the Frappe layer is tested there ([development guide](docs/guides/development.md)).
- Commit or push only when the maintainer asks.
