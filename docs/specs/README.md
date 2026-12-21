# Requirement Specifications

REQ-001 is the base spec: the personas, stories and terms, and the rules both directions follow, such as how values and codes pass between ERPNext and Haflinger's model and how problems are shown. REQ-002 and REQ-003 hold the two directions an invoice travels, as Haflinger's specs do (HAFL-ADR-004): they change at different rates, are read for different tasks, and incoming invoices, which come from anyone, carry a risk outgoing ones don't. Every spec has an intended use, user stories, its requirement rules, user requirements (URS, what is needed), product requirements (PRS, what is built, each with a Definition of Done), acceptance criteria, assumptions and open questions (kept when empty), and always shows the current state.

| Spec | Title | Area | Status |
| :- | :- | :- | :- |
| [REQ-001](req-001-core.md) | Haflinger Saddle Core | Personas, stories and terms, values and codes between ERPNext and the model, problems shown, where the German VAT check runs, the e-invoice kept, permissions, installing, the app's texts in German | Draft |
| [REQ-002](req-002-outgoing.md) | Outgoing Invoices | A sales invoice written as XRechnung or ZUGFeRD at submit | Draft |
| [REQ-003](req-003-incoming.md) | Incoming Invoices | An invoice received, turned into a purchase invoice draft a person reviews | Draft |

Requirements on Haflinger itself go into Haflinger's specs, in its repository (HAFL-ADR-001); a spec here cites them by ID.

## Reading and writing

- **For any task, read REQ-001 first**, then the spec the map below names.
- **Mapping a field of a sales invoice:** REQ-002; **of a purchase invoice, or matching a supplier or item:** REQ-003; **a code both use, such as a unit or a VAT category:** REQ-001.
- **The map below decides** where a requirement goes, by its main subject. For a subject not yet in it: if one spec uses it, that spec; if several do, the spec where it is maintained; otherwise REQ-001. Add the new entry to the map first.

| Spec | Main subjects |
| :- | :- |
| REQ-001 Haflinger Saddle Core | Values passed between ERPNext's documents and the model, their precision included; codes taken from ERPNext's records (currency, country, unit, VAT category and exemption reason, payment means) and the code lists the app brings; VAT identifiers and IBANs, and the parts of an address; how Haflinger's refusals and findings are shown; where Haflinger's German VAT check runs; the e-invoice file kept with its document; permissions; installing and uninstalling; the app's texts in the user's language and the German translation it brings, for both directions |
| REQ-002 Outgoing Invoices | A sales invoice turned into an e-invoice: the profile chosen and its default setting, when it is made and what stops the submit, the cases refused, the delivery date and buyer reference fields, the default mode of payment, values other apps add, the e-invoice attached in ERPNext's e-mail dialog, the mapping of the sales invoice (the company as seller, the customer, lines, taxes, Skonto, rounding, delivery date, payment), the ZUGFeRD PDF, optional system packages such as Ghostscript and how their absence is shown, what is handed out and what is refused |
| REQ-003 Incoming Invoices | An invoice received: the intake by e-mail or upload and its statuses, its size and time limits, the background job, scanning left to the infrastructure, how received files are offered, matching the company as buyer, the supplier and the items, duplicates, the IBAN warning and the warning of an invoice paid already, the purchase invoice draft, its taxes, Skonto and totals check, the findings shown on the intake and their confirmation, its review and submit, and who sees an intake |

## IDs

Requirement, user story and persona IDs always carry the spec's ID: `REQ-002-PRS-F004`, `REQ-001-P1-2`, `REQ-001-P1`, never a bare `PRS-F004`, and each is cited by name, never as a range, so that a search finds every mention. This holds in the specs, the other docs, code comments, tests and commit messages. EN 16931 business terms keep their own IDs (`BT-1`, `BG-23`), and Haflinger's IDs carry its code (`HAFL-REQ-004-PRS-F001`).

The cases of a Definition of Done have keys: `D001` in the spec itself, `REQ-003-D001` everywhere else. A new case takes the header's `Next case key`, which then moves up one; a reworded case keeps its key, and a dropped case's key is never given again, in a Draft too, as tests cite it. The spec names no test: each test names the cases it proves in a comment above it, and a case no test can prove is marked "(inspection)" at its end. A case over a table says "for each row"; a test that cites it names the business terms and groups it proves, as `# REQ-002-D046: BT-5, BT-6`, and the tests together name each one the requirement's table holds, so that a term added without a test shows.

The project code is **SADL**. Outside this repository, IDs carry it: `SADL-REQ-002-PRS-F004`, or `SADL-REQ-002` for a whole spec. The code never changes, since other repositories cite it.

The specs and docs cite the IDs of these projects, with their code in front:

| Code | Project | Repository |
| :- | :- | :- |
| HAFL | Haflinger | https://github.com/Interlusion/haflinger |

A code goes into this table before its first citation, and its row goes when nothing cites it any more.

## Changes

A **substantive change** adds, removes or rewords a requirement, or changes a term so that a requirement covers other cases; a typo, a link, formatting or clearer wording keeps the meaning and isn't one. A spec's `Date` is the date of its last change.

- **Draft:** edited in place.
- **Baselined, until the app's 1.0.0:** still edited in place; a substantive change raises the spec's `Version`.
- **From the app's 1.0.0 on:** a substantive change is folded into the body, and a sibling `req-NNN-name.history.md` records the dated reason, most recent first; the `Version` goes up with each entry. A change that keeps the meaning is made in the body only.

From baseline on, requirement IDs are never renumbered or reused: a removed requirement's ID stays retired, as tests, code comments and commit messages cite it.
