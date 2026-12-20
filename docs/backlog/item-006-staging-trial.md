# ITEM-006: Staging trial

| Meta | Value |
| :- | :- |
| **Status** | CANDIDATE |
| **Type** | improvement |
| **Origin** | The maintainer, 2026-12-20: REQ-002 and REQ-003 are baselined only after a person has worked with the app on a staging site |
| **Created** | 2026-12-20 |
| **Author** | loxy (drafted with Claude) |

## Summary

A person works through the app's everyday steps in a browser, on a staging site with the company's real setup. The tests prove what the server does; they open no browser, and can't tell whether a bookkeeper understands what the app says. What the trial shows may still change requirements, so REQ-002 and REQ-003 stay Draft until part 1 is done.

For each step, note what was wrong, and also what was unclear, slow or a click too many. Tick a step once it went as described, or once what went wrong is written down.

## Before the start

- [ ] Staging runs version 0.8.0 or later, with `bench migrate` run and the assets built.
- [ ] Haflinger Saddle Settings shows no missing code lists, and under "Programs for the ZUGFeRD PDF" that each program is there.
- [ ] The company, the tax templates, the modes of payment and the bank account are set up as the [install guide](../guides/install.md#setting-up) says. With ERPNext's German setup, "Automatically add Taxes and Charges from Item Tax Template" is off.
- [ ] Two users: one with the roles the steps need, one with Accounts User alone, at least one of them with German as the language.
- [ ] A few e-invoices from real suppliers, at least one XML file and one ZUGFeRD PDF. They stay on staging and never come into this repository.

## Part 1: the everyday way, before baselining

Incoming:

- [ ] **From upload to booking.** Upload an e-invoice in the E-Invoice Intake list, let it become a draft, review it and submit it. The line at the top of the intake always says what to do next, and the list shows the intake as booked at the end (REQ-003-PRS-F001, REQ-003-PRS-F003, REQ-003-PRS-F015).
- [ ] **A new supplier.** Upload an e-invoice of a supplier ERPNext doesn't have. The intake waits and says why; "Create supplier", then "Create draft" lead to the draft (REQ-003-PRS-F012).
- [ ] **What was read.** Compare the intake with the invoice's PDF. Everything needed to check the invoice is there, in words a bookkeeper uses (REQ-003-PRS-F001).
- [ ] **Items and taxes.** The draft has the right tax template and item tax templates. Set an item on a line without one and submit: the supplier's next e-invoice finds the item by itself (REQ-003-PRS-F017, REQ-003-PRS-F018, REQ-003-PRS-F020).
- [ ] **The draft's box.** A clean draft shows one green line. Change its tax template and save: the box turns orange, and each total that differs leads to its field (REQ-003-PRS-F021, REQ-003-PRS-F026).
- [ ] **An unknown IBAN.** The draft warns. "Add bank account" first asks to check the account with the supplier, and after adding it the warning is gone (REQ-003-PRS-F019).
- [ ] **Rejecting an invoice.** Delete the draft, then close the intake with a reason. The intake shows the reason, and the list no longer shows the intake by default (REQ-003-PRS-F002).
- [ ] **By e-mail.** Send an e-invoice to the mailbox set up for invoices. It becomes an intake with sender, subject and date, and its files download instead of opening (REQ-003-PRS-F004, REQ-003-PRS-F009).

Outgoing:

- [ ] **A draft that isn't ready.** Open an XRechnung draft whose customer has no e-mail address, neither on the billing address nor on the primary contact. The orange box says what is missing, and its link leads to the field. Correct it and come back: the box is green and names the address (REQ-002-PRS-F018).
- [ ] **The box itself.** It folds at a click, stays folded after a save, and is open again on the next invoice (REQ-002-PRS-F018).
- [ ] **XRechnung from submit to e-mail.** Submit, download the e-invoice, and open the e-mail dialog: the XML is ticked, the print isn't (REQ-002-PRS-F003, REQ-002-PRS-F007, REQ-002-PRS-F015).
- [ ] **ZUGFeRD from submit to e-mail.** The same with an EN 16931 customer: the kept file is one PDF that looks like the company's usual invoice. Note how long the submit takes (REQ-002-PRS-F004).
- [ ] **A customer outside the EU, not subject to VAT.** With a tax template linked to category `O`, the draft's box names the company's tax number or register number where one is missing, and the submit goes through once both are there (REQ-002-PRS-F017).

Both:

- [ ] **As an Accounts User.** No button or hint asks for a step this user can't take; it names the role that can (REQ-003-PRS-F001, REQ-002-PRS-F018).
- [ ] **In German.** The bookkeepers read the forms, hints and messages, and write down each word they would say differently (REQ-001-PRS-NF004).

## Part 2: cases that come up less often

These don't hold up baselining. Each can wait for a real invoice that has the case.

- [ ] **Skonto received.** The draft shows it and warns until the payment schedule holds it (REQ-003-PRS-F025).
- [ ] **Skonto given.** An invoice whose payment terms grant a discount submits, and the e-invoice states it (REQ-002-PRS-F016).
- [ ] **A credit note**, received and sent. The received one becomes a return (REQ-003-PRS-F028).
- [ ] **The same invoice twice.** The same file gives Duplicate; another file with the same invoice number waits. Both link to the earlier one (REQ-003-PRS-F013, REQ-003-PRS-F014).
- [ ] **A blocking finding.** The draft can't be submitted until "Findings checked" is ticked, and it is clear what to check (REQ-003-PRS-F022).
- [ ] **A unit to pick.** An e-invoice in a unit code ERPNext doesn't match waits, and picking the unit leads to the draft (REQ-003-PRS-F027).
- [ ] **Reverse charge**, received and sent (REQ-003-PRS-F020, REQ-002-PRS-F022).
- [ ] **Cancel and amend** a purchase invoice made from an intake. The amendment keeps the e-invoice and submits (REQ-003-PRS-F023).
- [ ] **An invoice from delivery notes** of several days. The delivery date and the period are right (REQ-002-PRS-F008).
- [ ] **Closing several intakes** at once from the list, one of them with its draft: that one is named with why, the others are closed (REQ-003-PRS-F002).
- [ ] **No e-invoice.** A plain PDF gives "Not an e-invoice", and the hint says how to go on (REQ-003-PRS-F001).

## After the trial

1. What went wrong is fixed. A changed behaviour starts in its spec.
2. REQ-002 and REQ-003 are baselined, as the [specs index](../specs/README.md#changes) says, once part 1 is ticked and its fixes are in. Whether REQ-001, which both build on, is baselined with them is the maintainer's decision.
3. What is left of part 2 moves to a line in the [backlog](backlog.md) or is dropped, and this item is archived.
