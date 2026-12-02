# Backlog

Quick items. Items with detail have their own file (`item-NNN-*.md`); done or rejected ones move to `archive/`.

- [ ] Is about 105 MB of Saxon acceptable in a bench, and does any target run on musl, for which there is no wheel (HAFL-ADR-006)? Haflinger's backlog keeps the question for HAFL-ADR-006; the app answers it, from the benches it runs in.
- [ ] Saxon in Frappe's workers: `factur-x` dropped `saxonche` 13.0.0 after it aborted inside Odoo with "Failed to enter the specified IsolateThread context" ([ITEM-002](item-002-saxonche-licence.md)). With `saxonche` 13.1.1 on Linux, `validate` gave the same findings in children forked before Saxon started and after it had compiled the rules, and in 8 threads at a time, new ones each round (checked by hand on 2026-11-01). Since 2026-11-02 Saxon runs in a worker process (HAFL-ADR-010), which a crash or a fork no longer shares with the host; Haflinger's suite tests forks, also during another thread's call, and threads (HAFL-REQ-002-PRS-NF005). Untested: gunicorn's and RQ's workers under load, in a bench with the app ([ITEM-001](item-001-invoices-in-erpnext.md)). Haflinger's backlog keeps the question for HAFL-ADR-010; the app runs the check in a bench.
- [ ] Before a spec is Baselined, once its first feature works: a pass that tightens its wording, checked before and after for every requirement ID, SHALL, SHOULD and MAY, business term, code value, number, test name and link, and by a review that compares the meaning.
- [ ] Once the first version of the app works: archive [ITEM-001](item-001-invoices-in-erpnext.md), keeping the measurements the ADRs link to.
- [ ] A Swiss customer's UID as BT-48: `CHE-123.456.789 MWST` isn't a VAT identifier by REQ-001-PRS-F010's form, so it stays out of the e-invoice, which an export invoice doesn't need. Taking it means a format of its own, with its check digit, as European e-Invoice has ([ITEM-001](item-001-invoices-in-erpnext.md)); a format per country is Haflinger's, so ask there first.
- [ ] Before the first release: `CHANGELOG.md`, a releasing guide and a release workflow; the pull request template then asks for the changelog entry.
- [ ] The logo and the social preview, once the image exists.
- [ ] `THIRD-PARTY-NOTICES`, if code from another app comes in, with its attribution ([ADR-003](../arc42/adr/ADR-003-licences-and-name.md)).
- [ ] Before the app ships the European Commission's code lists (REQ-001-PRS-F008): check the terms under which the Commission publishes them, and record them next to the files ([ADR-003](../arc42/adr/ADR-003-licences-and-name.md)).
