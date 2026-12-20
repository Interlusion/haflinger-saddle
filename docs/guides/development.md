# Development

| Meta | Value |
| :- | :- |
| **Date** | 2026-12-01 |
| **Author** | loxy (drafted with Claude) |
| **Status** | Current |

How to work on the app: its layout, the checks, and the two kinds of tests with the test site the second needs ([ADR-002](../arc42/adr/ADR-002-toolchain.md)).

## Repository layout

The repository is the app, as `bench get-app` expects it.

```
haflinger_saddle/           the app's package
  mapping/                  ERPNext's documents to and from Haflinger's model, in plain
                            Python, importing nothing of Frappe or ERPNext
  intake/                   the incoming e-invoices: upload and e-mail, the reading's job, the
                            draft, the intake's actions, and the guards of the files it holds
  tests/                    the Frappe layer's tests, run by Frappe's runner in the test site,
                            and the install check's steps (install_check.py)
  haflinger_saddle/         the app's Frappe module and its DocTypes
  hooks.py                  what Frappe reads of the app
  modules.txt, patches.txt  Frappe's lists of the app's modules and patches
  public/js/                the forms' scripts, which `hooks.py` names
  patches/                  the app's patches, which patches.txt names, run at `bench migrate`
  pdfa/                     Ghostscript's PDF/A-3 definition and the colour profile of the
                            ZUGFeRD PDF
  locale/                   the German translation, de.po
  config/, templates/       as `bench new-app` writes them
tests/                      pytest: the mapping's and the reading's tests, and the repository's
  site/                     the test site: compose.yml, Dockerfile, setup.sh, new-site.sh;
                            the install check's site: install.sh
scripts/
  test.sh                   both kinds of tests
  test-site.sh              the test site up or down
  translations.sh           de.po brought up to the code, in the test site
  check-install.sh          install and uninstall on a site of their own
  check-pdfa.sh             veraPDF over the ZUGFeRD PDFs the test site makes
  check-links.sh            the Markdown link check
  check-workflows.sh        actionlint and zizmor
  check-js.sh               prettier and eslint over the forms' scripts; `format` formats them
  check-secrets.sh          gitleaks over the commits
  check-semgrep.sh          Frappe's semgrep rules
  check-pins.sh             the packages the app adds to the test site, as pyproject.toml pins them
tool-images/                the images of the checks' tools, each a Dockerfile pinned by digest,
                            which Dependabot raises: actionlint, gitleaks, javascript (Node,
                            with prettier and eslint in its package-lock.json), lychee, semgrep,
                            verapdf; outside .github/, where GitHub refused Dependabot's pull
                            request for them on 2026-12-11
docs/                       specs, architecture, ADRs, guides, backlog
AGENTS.md                   rules for coding agents; CLAUDE.md imports it
pyproject.toml, uv.lock, .python-version
CHANGELOG.md                what each release brings
```

## Setup

You need [uv](https://docs.astral.sh/uv/) at the version `pyproject.toml` pins (`required-version`), and Docker for the test site and the link, workflow, JavaScript, secrets and semgrep checks.

```sh
uv sync --locked            # Python 3.14, Haflinger, the tools
scripts/test-site.sh up     # the test site, about 2.5 minutes the first time
scripts/test.sh             # all tests
```

## Messages

Each text a user sees is a whole sentence, or a whole phrase, in `_()` (`__()` in JavaScript), with its values as placeholders, so that it can be translated as it stands: a text isn't put together from pieces, such as a clause added where a value is present; each variant is a text of its own.

The German translation is `haflinger_saddle/locale/de.po` (REQ-001-PRS-NF004). After a text changes, `scripts/translations.sh`, with the test site running, brings the file up to the code: new texts come in without German, texts gone leave. Translate the new ones in ERPNext's terms, which the bench has in `apps/erpnext/erpnext/locale/de.po`. Frappe merges the German of every installed app into one dictionary, so a text Frappe or ERPNext have without a context, translated or not, is theirs and stays out of the file, and a word as common as "Allowances" would change another app's text: where the app means such a text otherwise, or uses a common word, the text carries a context of the app's (`_("Duplicate", context="E-Invoice Intake")`), as the labels of what an intake read do. A label in Python that Frappe translates where it shows it, such as a custom field's, is marked with `N_()`, which only marks it. A text the app stores, such as an intake's reason, stays in the language it was written in, so where the app reads it back it compares it in each of its languages (`_written` in `intake/reasons.py`). Such a text keeps its words, in English and in German, from one release to the next, as `test_translations` checks: reworded, it leaves the intakes that hold the old words unrecognized, so to change one, keep its old words recognized, or rewrite the stored texts in a patch. A module that runs without Frappe, such as the reading's child process, marks its texts with `N_()` too, and the Frappe layer translates them as it stores them. The mapping and the code lists raise a refusal as a `MappingError` of a text marked with `N_()` and its values; a value that is itself a text to translate, such as a field label or a list's name, is a `Text`, and one that is a refusal stays one. The Frappe layer shows it with `error.said(_)`, which translates the text and those values; `str(error)` stays English, for logs and tests. `test_translations` fails on a text without German. Frappe compiles the file when the bench builds its assets (`bench build`).

## Checks

What CI runs, and what to run before a pull request:

```sh
uv run ruff check
uv run ruff format --check
uv run mdformat --check .
uv run basedpyright
scripts/test.sh
scripts/check-install.sh    # install and uninstall (REQ-001-PRS-NF003)
scripts/check-pdfa.sh       # veraPDF over the ZUGFeRD PDFs (REQ-002-PRS-F004)
scripts/check-links.sh
scripts/check-workflows.sh
scripts/check-js.sh         # prettier and eslint; `scripts/check-js.sh format` formats
scripts/check-secrets.sh
scripts/check-semgrep.sh    # Frappe's semgrep rules
scripts/check-pins.sh       # the packages the app adds, as pyproject.toml pins them
uv audit --locked           # known vulnerabilities in uv.lock
```

## Tests

|  | The mapping, the reading and the repository | The Frappe layer |
| :- | :- | :- |
| Where | `tests/` | `haflinger_saddle/tests/`, files named `test_*.py` |
| Runner | pytest, without a bench | Frappe's runner, in the test site |
| Style | pytest functions | `frappe.tests.IntegrationTestCase` classes |
| Run alone | `scripts/test.sh pytest` | `scripts/test.sh site` |

`scripts/test.sh` runs both; without the test site it runs pytest and says that it skipped the rest. Further arguments go to the runner: `scripts/test.sh pytest -k docs`.

The mapping's tests take plain data, as a document's `as_dict()` gives it: numbers as floats, as ERPNext hands them over (`3.0` for a quantity of three). That the mapping and the reading of received files (`reading.py`, `reading_child.py`) import nothing of Frappe is checked twice (ADR-002, ADR-004): ruff refuses such an import in `haflinger_saddle/mapping/`, `reading.py` and `reading_child.py`, and a test imports them where stand-ins for Frappe and ERPNext would notice.

The repository's tests check that the ADR and specs indexes match their documents, that every requirement ID and case key the repository cites exists, that a test cites each case of the specs' Definitions of Done, and each business term of a table such a case is about ([IDs](../specs/README.md#ids)), and that no file holds a company's host, e-mail address, IBAN or German VAT ID. A new public site or placeholder goes on the list in `tests/test_no_company_data.py`.

## The test site

ERPNext's official image, pinned by digest in `tests/site/Dockerfile`, with Ghostscript, the Chromium Frappe prints with and the app installed; MariaDB and Valkey beside it (`tests/site/compose.yml`). The repository is mounted into the bench, read-only, as the app, so a change of code needs no new image; `scripts/test-site.sh up` rebuilds it when `pyproject.toml` changes, with Docker's own builder of the current context, which builds on the images Docker holds rather than copying ERPNext's image of about 7 GB into a builder of its own (`BUILDX_BUILDER` chooses another). The bench runs as the image's user `frappe`, uid 1000: a checkout it can't read, private to another uid, can't be tested there. Each checkout, a worktree too, has a test site of its own, named after its path.

`up` makes the site `test.localhost` once: ERPNext, then ERPNext's setup wizard for `Example GmbH` in Germany, in euros, with this year in Berlin as its fiscal year, then the app, whose install fetches the code lists from the European Commission (REQ-001-PRS-F008). Without access to `ec.europa.eu` the site has none, which the tests don't need: they make their own. A kept site is migrated when the image brings other versions of Frappe or ERPNext, or the app changed outside its tests, as that may change what migrating installs; `down` removes it with its data. CI makes a new site on each run.

Test data beyond the company is made by the tests themselves, through ERPNext, with placeholders only.

`scripts/check-install.sh` checks the install and the uninstall (REQ-001-PRS-NF003) in the test site's bench, on a site of its own, `install.localhost`, made anew each time in about a minute: ERPNext and the company as above, without the app; then the steps in `haflinger_saddle/tests/install_check.py` before the install, while the app is installed and after it is uninstalled. The site is dropped at the end; `test.localhost` is left as it is.

`scripts/check-pdfa.sh` has the tests of the ZUGFeRD PDF in `test.localhost` write theirs, of one page and of several pages with a logo, copies them out of the bench and checks each with veraPDF, from its image pinned in `tool-images/verapdf/Dockerfile`, as PDF/A-3b (REQ-002-PRS-F004). veraPDF needs network access, without which it doesn't finish.

Known pitfalls of such a site, handled in `tests/site/`:

- MariaDB 11.8 needs `--innodb-snapshot-isolation=OFF` for Frappe, and the site `--mariadb-user-host-login-scope=%`, as the bench connects from another container.
- The site's encryption key is made right after the site, before any other process: Frappe makes it on first use, two processes may each make one, and secrets saved under the one overwritten can't be read again, such as an Email Account's password.
- The image's `sites/apps.txt` ends without a newline.
- The image keeps its built assets in `frappe-bench/assets`, not in the sites folder where a site that prints looks for them; `setup.sh` links `sites/assets` to them.
- Frappe downloads the Chromium it prints with on the first print; the test image has it already (`bench setup-chrome`).
- On x86, the Chromium Frappe downloads needs ATK's bridge library (`libatk-bridge2.0-0t64`), which ERPNext's image lacks; without it Chromium ends at once and Frappe reports "Chromium took too long to start". The test image installs it; the ARM build needs none, so a test site on ARM doesn't show the lack.
- The unit `Nos` takes whole quantities only; a fractional quantity needs a unit that allows it.
- A kept site made in one year lacks the next year's fiscal year; `scripts/test-site.sh down` and `up` make a new one.
- No worker runs the background jobs a site queues, and Frappe refuses new jobs once its limit is queued, counted for the whole bench; the install check drops its site with the jobs it queued.
- `bench execute` refuses a module of an app the site hasn't installed; the install check runs its steps with the bench's Python.
- A change to `hooks.py` reaches a kept site after `bench --site test.localhost clear-cache` in the bench container, as Frappe keeps the hooks in its cache.
- What only the app's install sets up, such as "Protect Attached Files" on the invoices (REQ-001-PRS-F006), a kept site gets only when it is made anew: migrating doesn't run the install; `scripts/test-site.sh down` and `up`.
- Migrating adds the custom fields a site lacks but changes none it has (`after_migrate` in `haflinger_saddle/install.py`), so a change to one of the app's existing custom fields reaches installed sites, and a kept test site, only through a patch in `haflinger_saddle/patches/`, named in `patches.txt`, as `field_descriptions.py` does. CI's new site gets the field as the code has it and shows no missing patch.

Pitfalls of the invoices tests make through ERPNext, which each such test handles itself, as `haflinger_saddle/tests/test_gather.py` does:

- The German setup's item tax templates, such as `19% - EX`, name seven accounts at 19 %, purchase accounts among them. With "Automatically add Taxes and Charges from Item Tax Template" on in the Accounts Settings (`add_taxes_from_item_tax_template`), its default, a sales invoice gets a tax row for each of the template's accounts, and ERPNext charges 133 %. A test switches it off and gives the invoice the two rows of its taxes template, as the form fetches them.
- An invoice in another currency than its customer's receivable account needs "Allow multi-currency invoices against single party account" in the Accounts Settings.
- An opening invoice ("Is Opening Entry") refuses an income account of the profit and loss; a test books its lines to the temporary opening account, as ERPNext's Opening Invoice Creation Tool does.
- ERPNext rounds the grand total to the currency's smallest fraction, 0.01 for euros, so an invoice has a rounding adjustment only where the test sets a larger one.

## Updating

- **ERPNext's image:** Dependabot proposes each new version 16 in `tests/site/Dockerfile`, after a cooldown of 14 days. The app's lower bounds in `pyproject.toml` stay at the versions it was first tested on; ERPNext 17 is a change of the bounds and of this guide (ADR-002). Once the test site runs on the new image, `docker image prune` and `docker builder prune` remove what the one before left, about 7 GB, which nothing uses then; `docker system df` shows what each holds.
- **Haflinger and what it brings:** pinned by exact version in `pyproject.toml` (ADR-002). Dependabot raises them within Haflinger's minor version, after a week; Haflinger's next minor version is raised by hand after reading its changelog, then `uv lock`, and `scripts/check-pins.sh` in the rebuilt test site names any package it needs anew, to pin too ([releasing](releasing.md#the-tested-versions)).
- **The code lists:** `RELEASE`, `URL` and `SHA256` in `haflinger_saddle/code_lists.py`, raised by hand when the Commission publishes a release on its [registry of artefacts for EN 16931](https://ec.europa.eu/digital-building-blocks/sites/spaces/DIGITAL/pages/467108974/Registry+of+supporting+artefacts+to+implement+EN16931): `sha256sum` of the downloaded file, then the tests, and a site's import from the settings.
- **Frappe's semgrep rules:** `RULES_COMMIT` in `scripts/check-semgrep.sh`, raised by hand to the commit `git ls-remote https://github.com/frappe/semgrep-rules.git HEAD` names; semgrep's image by Dependabot.
