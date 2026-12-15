# ITEM-004: The e-invoice checked on the draft

| Meta | Value |
| :- | :- |
| **Status** | DONE |
| **Type** | feature |
| **Origin** | The maintainer, 2026-12-15, after the staging trial's refusal of an XRechnung invoice without the buyer's e-mail address, and a competing product's checklist in the draft |
| **Created** | 2026-12-15 |
| **Author** | loxy (drafted with Claude) |

## Summary

A sales invoice's e-invoice is checked only when the invoice is submitted: what is missing comes as a refusal, after the bookkeeper thought the invoice done (REQ-002-PRS-F003). The draft should say, while it is being written, whether its e-invoice can be made, and where each missing value is entered, so that the submit goes through the first time. The checks exist: the mapping's refusals, Haflinger's official rules and the German VAT check, whose messages name the field since REQ-001-PRS-F004; what is missing is running them on a draft, and showing the result as feedback the bookkeeper can act on.

## What the bookkeeper sees

- **Where:** at the top of the draft, in the box where the refused last attempt shows today (REQ-001-PRS-F004), one box for both.
- **When:** as the draft is opened, and after each save, fetched after the form has loaded, so that saving isn't slower; "Checking the e-invoice…" meanwhile. Not on each keystroke: the official rules take up to a second.
- **Ready:** one green line, "Ready for submit: XRechnung (or ZUGFeRD EN 16931)", and the German VAT check's information, if any.
- **Not ready:** an orange box, "The e-invoice can't be made yet: 2 things are missing", then one line per thing, in plain words first and the rule after, as "The customer's e-mail address: add one to Email IDs of the contact person Example Contact (PEPPOL-EN16931-R010)".
- **Each line a link:** a field of the invoice scrolls to it; a field of another record, as the contact, the customer, the company or the code list, opens that record. Where the user may not change that record, the line names who may, by role (AGENTS.md: a step on another record names who may take it).
- **Profile None:** no box.

The submit still checks as now: the box is a help, not the guard.

## Not a fixed checklist

A product with its own format code can show a fixed list ("company data, contact, customer's e-mail, address, bank account: 5 of 5"). The app holds no format knowledge (AGENTS.md); the official rules decide what is missing, and differ by profile and case. The box lists what the checks find, and only a green line where they find nothing.

## What it needs

- A whitelisted method that maps the draft and runs the rules without keeping anything, for a user who may read the invoice; its lines follow AGENTS.md's rule on offers and hints.
- A target for each finding beside its label: the doctype, the record and the field, which `term_labels` gives only as a label today. The mapping knows the records it reads (`Records`), so this is its work, not Haflinger's.
- The ZUGFeRD PDF isn't printed for the check: printing takes seconds, and its problems (Ghostscript, Chromium) are the site's, which Haflinger Saddle Settings show.
- A requirement in REQ-002 (or REQ-001-PRS-F004 widened), with its Definition of Done, before the code.

## The purchase invoice's box

A draft purchase invoice made from an intake already shows a box at its top: the reading's notes, the Skonto, each total that differs from the e-invoice's, and the intake (REQ-003-PRS-F006, REQ-003-PRS-F019, REQ-003-PRS-F021, REQ-003-PRS-F024, REQ-003-PRS-F025). There the e-invoice is the supplier's, and the reviewer checks the draft rather than fills it in, so it needs no check of its own. Once the sales invoice's box exists, the purchase invoice's takes its look and its links: a line naming a field of the draft, as a total that differs, scrolls to it, and a draft without a note says so in one green line.

## Open

- Whether a user without the right to submit sees the box too (it helps who prepares invoices for another to submit).
- Whether the list view shows a draft's state as an indicator, later.

## Resolution

Done on 2026-12-15: the sales invoice's box as REQ-002-PRS-F018, shown to anyone who may read the draft, each line beginning with its field as a link; the purchase invoice's box in its look as REQ-003-PRS-F026. A draft's state as an indicator in the list view wasn't asked for, and stays out until a user misses it.
