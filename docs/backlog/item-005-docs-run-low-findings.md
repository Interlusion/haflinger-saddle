# ITEM-005: Low findings of a docs run

| Meta | Value |
| :- | :- |
| **Status** | CANDIDATE |
| **Type** | tech-debt |
| **Origin** | The improvement pipeline's full docs run, 2026-12-19; each point confirmed by its verifier |
| **Created** | 2026-12-19 |
| **Author** | loxy (drafted with Claude) |

## Summary

Seven places where a document says less than the code does, or something it no longer does, found by the full docs run of 2026-12-19 and each weighed low: a reader who follows the text loses time, but no invoice goes wrong. The run's medium findings were fixed at once; these wait for other work on the same document, or for a reader who trips over one. One of them, the draft's download, is a gap between REQ-003 and the code, where the maintainer decides which of the two changes.

## The draft's kept e-invoice opens in the browser

REQ-003-PRS-F009 says the links the intake and the draft offer to received files send them as attachments, `application/octet-stream`. The draft's only link to its kept copy of the received e-invoice is the Attach column of its "Kept e-invoices" table, on the E-Invoice tab, which Frappe serves itself: a supplier's PDF opens inline as `application/pdf` at ERPNext's origin, and an XML downloads as `application/xml`, as Frappe sends `.xml` but not `.pdf` as a download. The spec's assumption on Frappe's own links names only the sidebar and the file's own form, and the Definition of Done tests only the intake's links.

Change, either: give the purchase invoice form a download through the app, which checks read permission on the invoice and responds as the intake's download does, and keep the column from linking on a purchase invoice; test (bench) that the draft's kept PDF comes as an attachment, `application/octet-stream`. Or change the spec: "The links the intake offers", and the draft's Kept e-invoices table among Frappe's own links in the Assumptions.

## The architecture's `kept` row and the file guards

The building block view's row `kept` says it guards the kept e-invoice's file. The guards are in `intake.files`, hooked on File: a File the app holds, an intake's or any kept e-invoice's, a sales invoice's too, is deleted only with its record and isn't moved, made public, renamed or pointed at another file on disk (REQ-001-PRS-F006, REQ-003-PRS-NF002). `kept` keeps the e-invoice with its SHA-256 and checks it when it is handed out. Change: say so in the rows `kept` and `intake`.

## The architecture's runtime view after the draft

Section 6 ends the incoming flow once the draft is made. The app hooks the purchase invoice from then on: each save records who ticked "Findings checked", and an amendment stays with the invoice it amends and keeps the intake's e-invoice anew; the submit is refused while a finding blocks and no one ticked it, or while the kept e-invoice isn't attached as kept (REQ-003-PRS-F022, REQ-003-PRS-F023); once submitted, the items learn the supplier's part numbers (REQ-003-PRS-F018) and the intake is booked, until a cancel (REQ-003-PRS-F001); deleting the draft returns its intake to Waiting (REQ-003-PRS-F002). Change: a flow "A draft reviewed and submitted" with these steps.

## What stays after uninstalling

The install guide's Uninstalling section names the kept e-invoices, "Protect Attached Files" and the intakes' files. The code lists stay too, with the links the administrator made (REQ-001-PRS-F008, checked by the install check), and so do the e-mails received for intakes, as Communications with their attachments, which are the received e-invoices: the app copies them onto the intake and leaves the originals. Change: add both, and how to delete the e-mails, in the Communication list filtered by their Email Account.

## The time limit in `submit.py`'s docstring

The module docstring says a step that ends past the time limit refuses the submit. Past the CII written and checked it doesn't: the ZUGFeRD PDF is dropped and the XML kept, unless the setting asks otherwise (REQ-002-PRS-NF001, REQ-002-PRS-F005; `test_an_embed_past_the_time_limit`). Change: say both.

## The pitfall on `hooks.py` in the development guide

The test site's pitfalls say a change to `hooks.py` reaches a kept site only after `bench --site test.localhost clear-cache`. Frappe's runner clears the whole cache, the hooks included, at the start of each run, and `scripts/test-site.sh up` migrates a kept site after any change to the app's Python files; the test site serves no web requests. Change: drop the pitfall.

## `analysis/` in the docs index

The docs index introduces `analysis/` with "This one comes with its first document", while `analysis/archive/` holds two analyses. Change: list it with the other directories, and say that a new analysis takes the highest number in `analysis/` or `analysis/archive/` plus one.
