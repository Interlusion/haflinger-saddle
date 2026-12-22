# Changelog

What changed in each release of Haflinger Saddle, newest first. Each release is a tag, `vX.Y.Z` ([installing](docs/guides/install.md#installing-the-app)). `bench update` runs the migration and builds the assets each release needs; a bench built another way runs `bench migrate` and `bench build` after the update. How a release is made: the [releasing guide](docs/guides/releasing.md).

## Unreleased

## 0.8.1 (2026-12-22)

### Changed

- The descriptions of two fields say what the app does: a sales invoice's "Delivery date" says that a return or a debit note takes the delivery date of the invoice it is against (REQ-002-PRS-F008), and the setting "Refuse the submit without the ZUGFeRD PDF" that an invoice Auto Repeat submits keeps the XML as its e-invoice (REQ-002-PRS-F005). A site installed before gets the new delivery date's description at the migration, unless an administrator wrote one of their own.

### Fixed

- Haflinger 0.7.2: a received PDF that gives its invoice's file name, embedded file, filter or decode parameter as `null`, or as a reference to an object that isn't there, is read, where its intake failed as holding no e-invoice (REQ-003-PRS-F001); and an order date (BT-X-147, BT-X-146) left out of a received CII invoice, because another order document gives the reference (BT-13, BT-14) or a date before it, shows its `HAFL-DROPPED` finding in the reading list, where it was left out silently (REQ-003-PRS-F006).

## 0.8.0 (2026-12-16)

### Changed

- A draft sales invoice's box gives one line per field to correct: the official rules that report the same gap, such as a missing VAT identifier, are one line, counted once, with a note on the same field in it; where the field is empty, the line says so in the user's language, the rules following smaller as the reference, without their severity; a missing customer or company address leads to the invoice's address field, and a line's VAT rate to its Item Tax Template. The lines fold under the heading at a click, unfolded on each invoice opened, and the green box names the customer's electronic address. A label ERPNext translates with a space around it is shown without (REQ-002-PRS-F018).
- The buyer's electronic address in a sales invoice's e-invoice (BT-49) is the Email Address of the invoice's Customer Address, the billing address ERPNext proposes from the one ticked Preferred Billing Address, where the customer receives its invoices; where that address has none, the e-mail address of the customer's primary contact, as before. The invoice's Contact Person is no longer where the e-invoice goes, but is stated as the buyer's contact, with name, phone and e-mail address (BG-9). A missing address now names Email Address (Customer Address) (REQ-002-PRS-F010).

### Upgrading

- Before the update, give the billing address of each customer that gets e-invoices the e-mail address that receives its invoices, where it isn't the primary contact's: an XRechnung invoice without one is refused, and an EN 16931 invoice goes out without it.

## 0.7.0 (2026-12-15)

### Added

- A sales invoice's e-invoice states the references ERPNext holds, which large customers ask for: the company's supplier number at the customer, from the customer's Supplier Numbers for the invoice's company, or without a company (BT-29); the customer's ID as the customer number, where the site names customers by naming series (Selling Settings, Customer Naming By) (BT-46); and the sales order its lines come from, where they come from one (BT-14) (REQ-002-PRS-F010).
- A draft sales invoice says at the top of its form whether its e-invoice can be made, checked as it is opened and after each save: green with the profile where it can, orange with each thing that stops it where it can't, each beginning with the field to correct as a link to it, on the invoice or on the record it belongs to, such as the customer's contact or the company, and naming who may change that record where the user may not. It takes the place of a refused submit's messages on the draft (REQ-002-PRS-F018).

### Changed

- Haflinger 0.7.1, whose findings of a missing electronic address of the buyer (BT-49, `PEPPOL-EN16931-R010`) or of the seller (BT-34, `PEPPOL-EN16931-R020`) name their terms: an XRechnung invoice's refusal names the field to fill, the Email IDs of the invoice's Contact Person or of the customer's primary contact, the customer's Customer Primary Contact where it has no contact, or Email (Company) (REQ-001-PRS-F004).
- The functions other apps list under `haflinger_saddle_before_write` run for the draft's check too, each time a user who may read a draft sales invoice opens or saves it, with the invoice's flag `haflinger_check` set: there they must change nothing outside the model, as the check keeps nothing, and the messages they show aren't shown (REQ-002-PRS-F013).
- A refusal for the official rules lists their findings without Haflinger's summary in English above them, which named the same rules (REQ-001-PRS-F004).
- A purchase invoice made from an intake shows its findings, notes, warnings, Skonto and differing totals in a box of the sales invoice's look: a total that differs, "Findings checked" and, in a Skonto's warning, the payment schedule begin with the field, as a link to it, naming who may change the invoice where the user may not; a draft with nothing to note says in a green line that the e-invoice has no findings and its totals agree (REQ-003-PRS-F026).

### Fixed

- A sales invoice's buyer's electronic address (BT-49) is the e-mail address its Contact Person holds at the submit, else that of the customer's primary contact, and where a contact has several, none of them primary, the first it lists: an address added to the contact after the invoice or the customer was saved wasn't seen, as ERPNext doesn't update its copies of it on the invoice and the customer, so that an XRechnung invoice stayed refused after the e-mail address was entered, and one removed from the contact was still stated. ERPNext's copies are read only where there is no contact (REQ-002-PRS-F010).
- A sales invoice with a kept e-invoice can be e-mailed with a text file attached, as the XML of an XRechnung invoice, or of an EN 16931 invoice whose ZUGFeRD PDF couldn't be made: the e-mail failed with "Strings must be encoded before hashing", as Frappe hands on the copy of a text file as text (REQ-002-PRS-F015).
- An invoice e-mailed a second time no longer shares its kept e-invoice's file with the e-mail: Frappe pointed the second e-mail's copy at the kept file, so that deleting the e-mails' attachments deleted the kept e-invoice from disk, and making that copy public moved it to the public files. The copy gets a file of its own, and so does each such copy already on the site, at `bench migrate`; pointing a File at a kept e-invoice's or an intake's file is refused (REQ-001-PRS-F006, REQ-003-PRS-NF002).

## 0.6.1 (2026-12-14)

### Fixed

- A sales invoice paid by SEPA or other credit transfer (`58`, `30`) for which ERPNext proposes no bank account is refused naming where ERPNext takes the account from, the customer's Company Bank Account or the company's account marked Is Default Account and Is Company Account, not the IBAN of an account that isn't there (REQ-002-PRS-F010).
- An intake whose draft ERPNext refuses for a user's permissions, as a draft made at once for the user who queued its reading, says ERPNext's reason, as the supplier the user may not book for, and whose permissions it was, not only "PermissionError" (REQ-003-PRS-F016).
- A finding on BT-120 names the invoice's Tax Exemption Reason only where its VAT group took that text, not for a group whose lines come partly from an item tax template (REQ-002-PRS-F010).
- A deadlock, a wait for a lock or a lost connection to the database in another app's function under `haflinger_saddle_before_write`, and the end of a background job's time, stop the submit as they would without the app, instead of refusing it as something the bookkeeper corrects; a lost connection is recognized as such while printing too. Where the submit was written already and the caller goes on, as Auto Repeat, the invoice says it is submitted without an e-invoice (REQ-002-PRS-F013).
- The amendment of a cancelled purchase invoice whose intake's e-invoice can't be read, as its bytes gone from disk with its record kept, or is no longer the intake's own private file, is made without it and refused at submit, saying so, instead of failing with a server error (REQ-003-PRS-F023).
- A supplier part number another item holds as received or escaped, with a `<` before a letter, stays with that item: a second item no longer learns it, which left both unrecognized; and one another item holds only in another case, which recognition doesn't match, is learnt (REQ-003-PRS-F018).
- A received e-invoice's line keeps the supplier's price only where ERPNext, rounding by the site's rounding method, computes the line's net amount from it: on a site with Banker's Rounding, which Frappe's setup wizard sets, a price that lands on half a cent now gives the line its rate from the net amount, which the draft names, instead of a line a cent off the e-invoice. Where ERPNext's amount of a line still differs from the e-invoice's, as ERPNext's floating point arithmetic can round a half cent the other way, the draft names the line and both amounts (REQ-003-PRS-F015).
- An e-mail's intake can't be closed while the taking of the e-mail's attachments waits or runs, as for reading it again: closed, the taking gave the e-mail an intake of its own, read it and could make its draft, so the rejection didn't hold (REQ-003-PRS-F002).
- A supplier whose bank account holds the e-invoice's account as Bank Account No, not as IBAN, is recognized by it, as the IBAN warning already counted it (REQ-003-PRS-F011).
- The intake's form offers Close, Read again, Create draft and Create supplier only where the server then takes the step; Create supplier, and the next step naming it, are no longer offered for an e-invoice without the seller's name, which the server refused (REQ-003-PRS-F012).
- The ZUGFeRD PDF is printed with the default print format also where that format is restricted to roles the submitting user lacks: Frappe printed Standard for that user instead, so the customer's PDF depended on who submitted, and the check for Chromium judged a format that wasn't printed (REQ-002-PRS-F004).
- A finding of a missing payment means (BG-16, as XRechnung's BR-DE-1) names where the invoice's mode of payment comes from: its payment schedule, or on a POS invoice its payments, and the app's default mode of payment, which alone a return or an opening invoice takes, as ERPNext clears their schedule; one of a missing exemption reason (BT-120, BT-121) names, for each VAT group without one, the template its category comes from, the Sales Taxes and Charges Template or the line's Item Tax Template, and the invoice's own Tax Exemption Reason where the group would take it (REQ-001-PRS-F004).
- A received e-invoice's refusal names the Purchase Invoice's fields as the form labels them, Accepted Qty and Is Return (Debit Note), not Quantity and Is Return (REQ-001-PRS-F004).
- Closing several intakes from the list, where the job queue doesn't answer whether an e-mail's intake is being taken, names that intake with why and closes the others, instead of failing with none closed (REQ-003-PRS-F002).
- A sales invoice whose e-invoice can't be kept once the submit is written, as where the site's files can't be written or another app's hook on writing a file fails, says it is submitted without an e-invoice, with the cause, where the caller goes on, as Auto Repeat; before, only a refusal, the database's errors that end the transaction and the end of a job's time left that note, and the invoice was booked with nothing on it saying the e-invoice was missing (REQ-002-PRS-F003).

## 0.6.0 (2026-12-12)

### Added

- A received e-invoice without lines, as Factur-X MINIMUM and BASIC WL send them, gives a draft of its totals: a line per VAT category and rate, or one at the net total, with a note to check it against the PDF; the German VAT check's finding that it is no e-invoice stays, for "Findings checked" (REQ-003-PRS-F015).

### Changed

- Haflinger, and the packages it needs that ERPNext lacks (saxonche, factur-x, iso4217, defusedxml), are required in the exact versions the app's tests ran with, so that every bench and image installs what was tested (ADR-002).

### Fixed

- "Create draft" no longer makes an invoice of a type code the draft doesn't take at once, such as a corrected invoice (`384`), before the intake has named it: where the intake waited for its supplier or more, or its draft was deleted, the first click names the type code and the invoices it corrects, and the next makes the invoice; the intake then says to check them (REQ-003-PRS-F015).
- The intake's "Record tax ID" button shows also once the draft is made, the usual case for a supplier recognized by name without a tax ID; it was hidden there. It is offered only while the intake waits or has its draft, not once the draft is deleted or cancelled or names another supplier, and not where another supplier holds the tax ID, so that a rejected or misread e-invoice's tax ID doesn't reach a supplier, and no two suppliers share one (REQ-003-PRS-F011).
- "Add bank account" is offered by the same rule: not on a closed intake, nor once its draft is deleted or cancelled or names another supplier, and not on a cancelled draft, nor on its amendment while the intake is closed, so that the account of a rejected e-invoice doesn't reach a supplier; the warning stays (REQ-003-PRS-F019).
- The intake no longer tells a user to enter the company's tax ID or to link a code in the code list where they may not: it says to ask an Accounts Manager or a System Manager; a refusal of a record without a code names a System Manager as who links one (REQ-001-PRS-F004, REQ-003-PRS-F001).

## 0.5.0 (2026-12-11)

### Added

- The app in German, for a user whose language is German, in ERPNext's terms: its fields on ERPNext's documents, the intake and the settings, its buttons, hints and messages (REQ-001-URS-NF004).
- What an intake writes, such as its reasons and the result of each file, in the language of the user it writes for, and read the same whichever language it was written in.
- The mapping's refusals and notes, and those of the code lists, in German, with ERPNext's German for the fields they name, also beside a finding of the official rules.

## 0.4.0 (2026-12-10)

### Added

- Debit notes, sent as an invoice that names the invoice it adjusts, and received as such (REQ-002, REQ-003).
- The company's tax number and register number in the e-invoice, and invoices not subject to VAT, category `O` (REQ-002-PRS-F017).

### Fixed

- The e-mail dialog selects only the kept e-invoices.
- The seller's phone and e-mail address fall back to the contact's other numbers and the company's, as XRechnung requires them (BR-DE-6, BR-DE-7).
- A Skonto whose last day is before the posting date is refused naming both dates.

## 0.3.0 (2026-12-10)

### Fixed

- Incoming drafts: the purchase tax template among several that fit, line rates, lines of quantity and amount 0 left out, the draft's notes at its top until it is submitted, and no payment warning on a credit note.
- Outgoing invoices: a line's VAT category from its item tax template only where ERPNext applies it, the invoice's own exemption text in each group that takes it, the VAT total as ERPNext books it, and the IBAN for payment means 42.
- Reading received files: under memory pressure, with size limits on what was read, and with odd file names and many attachments.
- The update from 0.1.0 (two patches), locks while an e-mail is taken, and the uninstall.
- The intake's next steps, its list (booked and open intakes, several closed at once), and the customer's e-invoice fields on a tab of their own.

## 0.2.1 (2026-12-09)

### Fixed

- No intake is taken over, renamed or discarded by a user who may not change it.

## 0.2.0 (2026-12-08)

### Added

- The payment reference, the invoice's own exemption text, and a setting that refuses the submit without the ZUGFeRD PDF.
- What Haflinger 0.7 reads, on the draft: the payment schedule, the order references, the delivery notes and the logistics charges.
- The intake in plain words, and help with setting the app up.

### Fixed

- Draft lines, taxes, totals and VAT per rate as ERPNext books them.
- Intakes recover from lost jobs and failed draft steps; kept e-invoices stay with their invoice; received text never shows as markup.
- Running the app in production, on ERPNext 16.62.

### Upgrading

- Haflinger 0.7 reads more of an e-invoice: read again each intake that still waits, before making its draft, so that the draft has the payment terms, delivery notes and logistics charges.

## 0.1.0 (2026-12-07)

### Added

- Outgoing: the e-invoice of a sales invoice, XRechnung or ZUGFeRD, made and checked at submit, or the submit refused with every problem shown on the invoice; kept with the invoice, protected and with its checksum, and offered in the e-mail dialog (REQ-002).
- Incoming: e-invoices uploaded or received by e-mail, read in the background with their limits, the company and supplier recognized, and a purchase invoice draft made, with its findings and warnings (REQ-003).
- Codes from ERPNext's records and the code lists, fetched at install (REQ-001).
