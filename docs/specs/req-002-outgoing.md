# REQ-002: Outgoing Invoices — Requirement Specification

| Meta | Value |
| :- | :- |
| **Status** | Draft |
| **Version** | 0.1 |
| **Date** | 2026-12-16 |
| **Author** | loxy (drafted with Claude) |

## Intended Use

When the operator submits a sales invoice in ERPNext, the app makes its e-invoice, as XRechnung or as a ZUGFeRD PDF, checks it and keeps it with the invoice. An invoice whose e-invoice fails isn't submitted. Read [REQ-001](req-001-core.md) first.

Out of scope: sending the e-invoice through a portal or Peppol, or by e-mail beyond ERPNext's e-mail dialog; how the readable invoice looks, which ERPNext's print formats decide; payment by direct debit (BG-19), charges (BG-21) and allowances other than ERPNext's additional discount; sales invoices submitted before the app was installed.

Key constraints: the formats, the official rules and the embedding of the XML belong to Haflinger (HAFL-ADR-001), in the versions [ADR-002](../arc42/adr/ADR-002-toolchain.md) allows; Haflinger writes only CII, in the profiles EN 16931 and XRechnung (HAFL-REQ-004); the ZUGFeRD PDF needs Ghostscript, an optional system package, and without it the XML is the e-invoice, unless a setting refuses the submit (REQ-002-PRS-F005) ([ADR-001](../arc42/adr/ADR-001-a-frappe-app.md)).

## User Stories

The personas are REQ-001's.

- REQ-002-P1-1. As the operator, I need the e-invoice made, in the form the customer accepts, when I submit a sales invoice, so that I never make it in a separate step or send a different one.
- REQ-002-P1-2. As the operator, I need a sales invoice whose e-invoice fails kept from being submitted, with the reason shown on its fields, so that no invoice is booked that its customer's system rejects.
- REQ-002-P1-3. As the operator, I need to state the delivery date where it isn't the invoice date, so that the e-invoice states the time of supply German law requires.
- REQ-002-P1-4. As the operator, I need invoicing to go on as XML where the ZUGFeRD PDF can't be made, and to see why, so that a missing system package never stops invoicing.
- REQ-002-P1-5. As the operator, I need a draft sales invoice to tell me, while I write it, whether its e-invoice can be made, and to lead me to each value that is missing, so that the submit goes through the first time.
- REQ-002-P3-1. As the maintainer, I need values specific to one company, such as the legal details of its business letters, added by that company's own app, so that they stay out of this app.

## Requirement Rules

- SHALL = mandatory · SHOULD = recommended · MAY = optional
- Every SHALL verifiable (test / benchmark / inspection / analysis)
- One requirement = one idea

## Terms

- **E-invoice profile**: the app's field on the customer and on the sales invoice, and its setting "Default e-invoice profile", which say which e-invoice the customer accepts: EN 16931 (a ZUGFeRD PDF), XRechnung, or None (no e-invoice). EN 16931 and XRechnung name the profile the e-invoice's BT-24 claims; None is no profile.
- **Making the e-invoice**: everything during the submit from the start of the mapping until the e-invoice is kept (REQ-001-PRS-F005).
- **Complete sales invoice**: a sales invoice whose company, customer, addresses, tax templates, units of measure, modes of payment and bank account hold every stored value REQ-002-PRS-F010, REQ-002-PRS-F019, REQ-002-PRS-F020, REQ-002-PRS-F021 and REQ-002-PRS-F022 read, whose amounts REQ-002-PRS-F010 can state with two decimal places, which, where its profile is XRechnung, has a buyer reference, and to which none of REQ-002-PRS-F011's cases or REQ-002-PRS-F016's refusals applies.

## URS — Functional

#### REQ-002-URS-F001: The e-invoice made at submit

**Description**: When the operator submits a sales invoice, the app SHALL make its e-invoice once, in the invoice's e-invoice profile, and SHALL hand out that e-invoice for the invoice from then on.

**Related User Stories**: REQ-002-P1-1 | **Rationale**: The file the customer received is the file the books keep. An e-invoice made anew at each download would follow records changed since, such as the customer's address.

#### REQ-002-URS-F002: No submit with a failed e-invoice

**Description**: The app SHALL NOT let a sales invoice be submitted if its e-invoice can't be made or has a blocking finding, and SHALL show the reasons on the invoice (REQ-001-PRS-F004).

**Related User Stories**: REQ-002-P1-2

#### REQ-002-URS-F003: The profile the customer accepts

**Description**: The operator SHALL be able to record, per customer, which e-invoice profile the customer accepts, and to change the profile for a single invoice.

**Related User Stories**: REQ-002-P1-1 | **Rationale**: The buyer decides what it accepts: public buyers require XRechnung, businesses must accept any e-invoice under EN 16931, and private customers need none.

#### REQ-002-URS-F004: The time of supply

**Description**: The e-invoice SHALL state as the delivery date only the date held in the sales invoice's own field, which the operator can see and change until submit, and as the invoicing period the invoice's From Date and To Date where both are set, else the span of the posting dates of the delivery notes its lines come from (REQ-002-PRS-F008); an operator who wants another period, or none from the delivery notes, sets both From Date and To Date.

**Related User Stories**: REQ-002-P1-3 | **Rationale**: §14(4) no. 6 UStG; ERPNext 16's sales invoice has no delivery date of its own.

#### REQ-002-URS-F005: The sales invoice mapped

**Description**: The mapping SHALL fill the seller, the buyer, the lines, VAT, the additional discount, the totals, the payment instructions and the payment terms with their Skonto from the sales invoice and its records, as REQ-001-URS-F001 allows; other terms are left to other apps (REQ-002-URS-F006).

**Related User Stories**: REQ-002-P1-1 | **Rationale**: Quality goal 1, correctness ([arc42 §1](../arc42/README.md#1-introduction-and-goals)).

#### REQ-002-URS-F006: Values added by other apps

**Description**: Other apps SHALL be able to add values to an e-invoice before it is written, without changing the app, and what they add SHALL be checked like the rest.

**Related User Stories**: REQ-002-P3-1

#### REQ-002-URS-F007: The kept e-invoice sent

**Description**: When the operator e-mails a sales invoice from ERPNext, the app SHALL select its kept e-invoice as the attachment by default, instead of a newly printed PDF.

**Related User Stories**: REQ-002-P1-1 | **Rationale**: By default, ERPNext's e-mail dialog attaches a newly printed PDF, which holds no XML, so the customer would get an ordinary PDF instead of the e-invoice. A newly printed PDF beside the XML of an XRechnung isn't kept either, and may differ from it once the records it prints change; an XRechnung customer reads the XML with software, and a ZUGFeRD PDF is itself readable. Where the ZUGFeRD PDF couldn't be made and its XML is kept instead (REQ-002-PRS-F005), the customer expects a readable invoice, which then only the print gives.

#### REQ-002-URS-F008: The e-invoice checked on the draft

**Description**: A draft sales invoice SHALL show, as it is saved, whether its e-invoice can be made, and for each thing that stops it, the field to correct, leading to that field.

**Related User Stories**: REQ-002-P1-5 | **Rationale**: Before, what was missing came only as the submit's refusal, after the operator thought the invoice done, as on the staging trial for an XRechnung invoice whose customer had no e-mail address.

## URS — Non-Functional

#### REQ-002-URS-NF001: Without the ZUGFeRD PDF

**Description**: Where the ZUGFeRD PDF can't be made, the app SHALL make the e-invoice as XML and state on the invoice why; it SHALL NOT hand out a ZUGFeRD PDF that doesn't declare PDF/A.

**Related User Stories**: REQ-002-P1-4 | **Rationale**: [ADR-001](../arc42/adr/ADR-001-a-frappe-app.md); the XML is the e-invoice, and the PDF a convenience for readers without e-invoicing software.

#### REQ-002-URS-NF002: Submit within a bound

**Description**: Making the e-invoice SHALL end within a time limit. A submit that reaches the limit before the XML is written and checked SHALL be refused with a reason; one that reaches it later SHALL go on as REQ-002-URS-NF001 says.

**Related User Stories**: REQ-002-P1-2 | **Rationale**: The official rules run in Saxon and may take seconds. The submit waits for them, and a web request has a time limit of its own.

#### REQ-002-URS-NF003: Outside programs run safely

**Description**: A program the app runs outside Python SHALL read only the files the app made for it, in the program's safe mode, within a time limit.

**Related User Stories**: REQ-002-P1-4 | **Rationale**: Ghostscript's interpreter has had many security holes ([ITEM-001](../backlog/item-001-invoices-in-erpnext.md#pdfa-from-erpnext)).

## PRS — Functional

#### REQ-002-PRS-F001: The e-invoice profile

**Description**: The app SHALL add a field "E-invoice profile", with the values EN 16931, XRechnung and None, to the customer, on a tab "E-Invoice" of its own with the buyer reference (REQ-002-PRS-F009), and to the sales invoice, and a setting "Default e-invoice profile" with the values None and EN 16931, which is None when the app is installed. When the operator chooses the customer in the form, the sales invoice's field SHALL take the customer's value, or, where the customer's field is empty, None for a customer of the type Individual and the setting's value for any other customer. A sales invoice whose field is still empty at submit, such as one made before the app was installed or through the REST API, Data Import or Auto Repeat, SHALL get its value by the same rule at submit, also where the submit skips validation (`ignore_validate`). The operator SHALL be able to change the invoice's field until the invoice is submitted. BT-24 SHALL follow the invoice's field. The app SHALL NOT choose XRechnung on its own, such as from a buyer reference.

**Related URS**: REQ-002-URS-F003 | **Rationale**: Every customer that exists at install has an empty field. The setting lets the administrator switch e-invoices on for these customers once units, tax templates and bank details are set up, rather than at install. The customer type ERPNext records keeps private customers' invoices from needing an e-invoice they don't want.

**Definition of Done**: a sales invoice for a customer with XRechnung gets XRechnung and BT-24 `urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0`, even with the setting at None; a company customer with an empty field gets None with the setting at None, and with the setting at EN 16931 gets EN 16931 and BT-24 `urn:cen.eu:en16931:2017`, even where it has a buyer reference; an individual with an empty field gets None; an invoice inserted through the REST API with the field empty gets it at submit, and so does one submitted without validation; changing the invoice's field leaves the customer's as it was; the field is read-only once the invoice is submitted; the customer's field and buyer reference are on its tab "E-Invoice" (`test_the_customers_fields_are_on_a_tab_of_their_own`, `TestProfile`, `test_an_invoice_submitted_without_validation_gets_its_profile`, in a bench).

#### REQ-002-PRS-F002: Which sales invoices get one

**Description**: The app SHALL make an e-invoice for every sales invoice submitted with the profile EN 16931 or XRechnung, and none for an invoice with the profile None, an opening invoice ("Is Opening Entry") or a consolidated invoice ("Is Consolidated").

**Related URS**: REQ-002-URS-F001 | **Rationale**: An opening invoice carries over a balance from an earlier system, where it was invoiced. A consolidated invoice, which ERPNext's POS closing makes, books the day's POS invoices, which were handed out at the till. Neither goes to anybody.

**Definition of Done**: a sales invoice with None, an opening invoice with EN 16931 and a consolidated invoice with EN 16931 are submitted without an e-invoice and without a message about one (`TestWhichInvoices`, in a bench).

#### REQ-002-PRS-F003: Made at submit, or no submit

**Description**: The app SHALL make the e-invoice while the sales invoice is being submitted, before the submit completes. Where the mapping or Haflinger refuses, or the German VAT check has a blocking finding, the submit SHALL fail and the invoice stay a draft, with every refusal shown with the findings it carries (REQ-001-PRS-F004), and with no e-invoice kept. The refusal SHALL say what to do: correct what it names and submit again, or, for an invoice that needs no e-invoice, set its profile to None; and, where a record has no code in a code list, where in ERPNext to link one. Where the refusal, or any other error in making or keeping the e-invoice, comes once the submit has written the invoice, as for one submitted without validation, and the caller doesn't roll back, as Auto Repeat, the invoice SHALL say that it is submitted without an e-invoice, with the cause, and that cancelling and amending it makes one. The German VAT check's other findings SHALL be shown and the submit complete.

**Related URS**: REQ-002-URS-F001, REQ-002-URS-F002 | **Rationale**: Haflinger hands out the official rules' findings only with a refusal; when an invoice passes, writing it gives no warnings to show.

**Definition of Done**: a complete sales invoice is submitted with its e-invoice kept; an EN 16931 invoice of more than 250 EUR whose customer address has no post code fails with `BR-DE-9` from the German VAT check and stays a draft without an e-invoice; an XRechnung invoice without a buyer reference fails with `BR-DE-15`; an invoice of more than 250 EUR whose delivery date the operator cleared is submitted, with `BR-DE-TMP-32` shown; a refusal says to correct and submit again or set the profile to None, and one for a unit without a code says to add it under "Applies To" of the code's Common Code; a refusal once the invoice is written, by a caller that doesn't roll back, says it is submitted without an e-invoice, and so does a file that can't be kept once it is written (`TestSubmit`, `test_a_refusal_says_what_to_do`, `test_a_refusal_once_written_says_the_invoice_is_submitted`, `test_a_file_not_kept_once_written_says_the_invoice_is_submitted`, in a bench).

#### REQ-002-PRS-F004: The ZUGFeRD PDF

**Description**: For the profile EN 16931, the e-invoice SHALL be a PDF/A-3 file that holds the written CII byte for byte as its embedded invoice, and whose pages are the sales invoice as submitted, as ERPNext prints it with its default print format, letter head and print language, whoever submits it, also where that format is restricted to roles the user lacks, so that every customer gets the same print. Printing the invoice SHALL leave it unchanged.

**Related URS**: REQ-002-URS-F001 | **Rationale**: [ADR-001](../arc42/adr/ADR-001-a-frappe-app.md) names how: Ghostscript converts ERPNext's PDF, and `haflinger.pdf.embed` embeds the XML. XRechnung goes out as XML, because `embed` takes only CII in the profile EN 16931.

**Definition of Done**: the ZUGFeRD PDF of a sales invoice, of one page and of several pages with a logo in its letter head, passes veraPDF as PDF/A-3 (`scripts/check-pdfa.sh`, on PDFs the test site makes); `haflinger.pdf.extract_xml` gives back the written CII byte for byte; its text is the text of ERPNext's print of the invoice, except for the characters Chromium maps twice (Assumptions); it is printed in the invoice's language and shows what a step after the check changed; a default print format restricted to a role the submitting user lacks is the one printed (`test_the_default_print_format_whoever_submits`); an invoice that groups the lines of an item keeps its lines and can be cancelled (`test_zugferd_pdf`, `TestZugferdPdf`, in a bench with Ghostscript).

#### REQ-002-PRS-F005: Without the ZUGFeRD PDF, the XML

**Description**: Where Ghostscript is missing, the print format prints with Chrome and Frappe's Chromium isn't installed, printing or Ghostscript fails, the files of the conversion can't be written, Ghostscript exceeds its time limit, `haflinger.pdf.embed` refuses, the PDF is larger than the site's file size limit, or the time limit is reached after the CII is written and checked (REQ-002-PRS-NF001), the app SHALL keep the written CII as the e-invoice of an EN 16931 invoice, complete the submit, and show on the invoice that there is no ZUGFeRD PDF, naming the step and its cause. That XML stays the invoice's e-invoice. Where the app's setting "Refuse the submit without the ZUGFeRD PDF" is on, off unless set, the app SHALL instead refuse the submit, naming the step, its cause and the setting, with the German VAT check's other findings. It SHALL refuse a missing program before the invoice is submitted, so that a caller that doesn't roll back, as Auto Repeat, keeps a draft; for a cause met only after the submit, it SHALL keep the XML and then refuse, so that a caller that rolls back, as the form, keeps a draft without a file, and one that doesn't keeps the XML; the invoice SHALL then say which happened: the form's draft that it isn't submitted, and the submitted invoice of a caller that doesn't roll back that it is submitted with the XML and why there is no ZUGFeRD PDF. A refusal before the submit writes anything leaves a draft, which says so also where the caller doesn't roll back. A deadlock, a wait for a lock or a lost connection to the database while printing, and the end of a background job's time, SHALL stop the submit as they would without the app, rather than leave the invoice without the ZUGFeRD PDF; any other error of the print, a query of its own too, leaves it without the ZUGFeRD PDF. Where only a missing program is the cause, Ghostscript or Chromium, the invoice SHALL show it at the top of its form, saying to tell the administrator, without a pop-up at each submit, and the app's settings SHALL show whether each program is there, and how to install one that isn't.

**Related URS**: REQ-002-URS-NF001

**Definition of Done**: with Ghostscript unavailable, a sales invoice with EN 16931 is submitted with the CII kept and the message naming Ghostscript; without Chromium, the same, the message naming `bench setup-chrome`, and Chromium isn't downloaded; with a Ghostscript that exits with an error, with a print format that raises, with a printed PDF `embed` refuses, without the app's files for the conversion, with a PDF over the site's file size limit, and with an `embed` that runs past the time limit, the same, each naming its step and a cause even where the error has no text or holds HTML, and leaving the messages shown before; without Ghostscript, the submit shows no pop-up, the invoice's message says to tell the administrator, and the settings name the missing program; with the setting on and Ghostscript unavailable, the submit is refused naming Ghostscript and the German check's warning, and the invoice stays a draft without a kept file, also without a rollback; with the setting on and a Ghostscript that exits with an error, the submit is refused, and without a rollback the invoice is submitted, keeps its XML and says so, while without Ghostscript the draft says it isn't submitted (`test_a_draft_the_setting_refuses_says_so_where_the_caller_goes_on`); a deadlock while printing stops the submit with it, while a print format whose query names a column that doesn't exist leaves the invoice without the ZUGFeRD PDF (`test_a_deadlock_while_printing_stops_the_submit`, `test_a_print_format_whose_query_fails`, `TestWithoutZugferdPdf`, `test_the_settings_show_the_programs_of_the_zugferd_pdf`, `test_the_setting_refuses_the_submit_without_the_zugferd_pdf`, `test_the_setting_keeps_the_xml_where_the_caller_goes_on`, in a bench).

#### REQ-002-PRS-F006: Ghostscript run safely

**Description**: The app SHALL run Ghostscript only on the PDF it printed for the invoice, with the PDF/A definition and colour profile the app ships, with Ghostscript's SAFER mode on, and stop it after 30 seconds or the time REQ-002-PRS-NF001 leaves, whichever is shorter, and also where the submit itself is stopped while Ghostscript runs.

**Related URS**: REQ-002-URS-NF003 | **Rationale**: One page took 60 ms (ITEM-001); 30 seconds leaves room for long invoices with images within REQ-002-PRS-NF001's 60 seconds.

**Definition of Done**: inspection of the code shows the printed PDF, the PDF/A definition and the colour profile as Ghostscript's only inputs, and SAFER mode never switched off; a Ghostscript that sleeps past the limit leads to REQ-002-PRS-F005, and with 10 seconds left of REQ-002-PRS-NF001's limit it is stopped after 10, the message naming the time limit; a submit stopped while Ghostscript runs stops it too (inspection; `TestGhostscriptLimit`, in a bench).

#### REQ-002-PRS-F007: The kept e-invoice handed out

**Description**: A submitted or cancelled sales invoice SHALL offer the operator its kept e-invoice for download, exactly as kept (REQ-001-PRS-F005); the app SHALL NOT make it again for the download.

**Related URS**: REQ-002-URS-F001

**Definition of Done**: after the customer's address changes, the download of a submitted invoice's e-invoice still gives the bytes kept at submit, without the e-invoice made again, and so does the download after the invoice is cancelled; a user who may not read the invoice gets nothing (`test_download`, in a bench).

#### REQ-002-PRS-F008: The delivery date

**Description**: The app SHALL add a field "Delivery date" to the sales invoice. Until the operator changes or clears the field, it SHALL hold, for a return or a debit note, the delivery date of the invoice it returns against or adjusts, where that invoice has one; else the latest posting date of the delivery notes the invoice's lines come from; else the invoice's posting date, as these dates stand at each save and at submit. The operator SHALL be able to change or clear it until submit; a date given when the invoice is inserted, such as through the REST API or Data Import, counts as the operator's. A copy, an amendment or an invoice Auto Repeat makes SHALL NOT take over a date the operator set on the original. BT-72 SHALL come from this field alone; where it is empty, the e-invoice has no BT-72. The invoice's "From Date" and "To Date", where both are set, SHALL be the invoicing period (BG-14); where they aren't, and the delivery notes the lines come from have different posting dates, their earliest and latest SHALL be. An invoice submitted without validation, as one inserted through the database, SHALL get the field as at a save.

**Related URS**: REQ-002-URS-F004 | **Rationale**: The operator sees the date on the invoice and corrects it where the delivery was on another day; a return or a debit note changes the amount of a supply made with the invoice it names, whose time of supply it states (§14(4) no. 6 UStG); a print format may show it on the readable invoice. ERPNext moves the posting date to the day of the save unless "Edit Posting Date and Time" is ticked, so a date filled once would go stale. The field is the stored value BT-72 comes from (REQ-001-PRS-F001); what fills it is this requirement's derivation.

**Definition of Done**: an invoice created from delivery notes of 3 and 5 November has 5 November; one created without them has its posting date, and a draft of 28 November submitted on 2 December gives BT-72 2 December; one changed to 3 November gives BT-72 3 November, and its copy has its own posting date; one cleared gives no BT-72; "From Date" and "To Date" give BG-14, "From Date" alone none; delivery notes of 3 and 5 November give BG-14 from 3 to 5 November beside BT-72 5 November, and From and To Date take precedence; a debit note against an invoice with 3 November has 3 November; an invoice inserted without validation and submitted has the field (`TestDeliveryDate`, `test_an_invoice_submitted_without_validation_gets_its_delivery_date`, in a bench).

#### REQ-002-PRS-F009: The buyer reference

**Description**: The app SHALL add a field "Buyer reference" to the customer and to the sales invoice. The invoice's field SHALL take the customer's value when the operator chooses the customer in the form, when the invoice is inserted with the field empty, as a copy or one made by Auto Repeat is, which take the customer's value at that time, and at submit where it is still empty, as for an invoice inserted without validation by ERPNext's bulk transactions. An amendment SHALL keep the value of the invoice it amends. The operator SHALL be able to change it until submit, and BT-10 SHALL come from it.

**Related URS**: REQ-002-URS-F005 | **Rationale**: For a public buyer, the field holds the Leitweg-ID, which may differ per office or order. That XRechnung requires a buyer reference is KoSIT's rule `BR-DE-15`, which Haflinger runs; the app doesn't check it again.

**Definition of Done**: the customer's buyer reference reaches BT-10; one changed on the invoice reaches BT-10 and leaves the customer's as it was; the field is read-only once the invoice is submitted; a copy takes the customer's value as it is then, and an amendment keeps the one of the invoice it amends; an invoice inserted without validation gets the customer's at submit (`TestBuyerReference`, in a bench).

#### REQ-002-PRS-F010: The mapping, and the invoice and its references

**Description**: The mapping SHALL fill the business terms of this requirement and of REQ-002-PRS-F019, REQ-002-PRS-F020, REQ-002-PRS-F021 and REQ-002-PRS-F022 from the stored values and derivations they name, each as REQ-001-PRS-F001 and REQ-001-PRS-NF001 say, and no other term apart from those other apps add (REQ-002-PRS-F013). An amount SHALL be stated with at most two decimal places, as EN 16931 allows (CEN's `BR-DEC` rules): an amount field whose precision has more places SHALL give its value with two where that keeps it, and the mapping SHALL stop with a refusal naming the field where it doesn't. Prices, quantities, rates and percentages keep their field's precision. For a return, which ERPNext stores with negative quantities and amounts, the mapping SHALL reverse the signs of quantities and amounts, but not of rates or prices, as a credit note states them positive. The invoice's own terms and its references come from these:

| Business terms | From |
| :- | :- |
| BT-1, BT-2 | The invoice's name, its posting date |
| BT-3 | `380`, also for a debit note ("Is Rate Adjustment Entry (Debit Note)"); `381` for a return ("Is Return (Credit Note)") |
| BT-5; BT-6, BT-111 | The invoice's currency; where it isn't the company's currency, the company's currency and the sum of the invoice's tax rows in it, as ERPNext books them |
| BT-10, BT-13, BT-14 | REQ-002-PRS-F009; the customer's purchase order; the sales order the invoice's lines come from, where each line that names one names the same |
| BT-23 | For XRechnung, the fixed code `urn:fdc:peppol.eu:2017:poacc:billing:01:1.0` |
| BT-24 | REQ-002-PRS-F001 |
| BT-25, BT-26 | For a return or a debit note, the invoice it returns against or adjusts ("Return Against", on a debit note "Adjustment Against"), and that invoice's posting date |

**Related URS**: REQ-002-URS-F005 | **Rationale**: A debit note charges more on an invoice already issued and holds only the amounts added, which ERPNext keeps positive; XRechnung's types leave out the debit note (`383`, KoSIT's `BR-DE-17`), and a buyer's books know an invoice, so a debit note is an invoice naming the one it adds to.

**Definition of Done**:

- For each row, a test sets the stored values and finds them in the model, and with them empty, finds the terms empty (REQ-001-PRS-F001).
- A return of two lines gives a credit note with positive quantities and amounts and its rates unchanged, naming the returned invoice.
- A debit note gives an invoice (`380`) naming the invoice it adjusts, with that invoice's posting date; in a bench, one is submitted with that e-invoice kept (`TestReturn`).
- With amounts at three places, an invoice whose amounts end in 0 gives them with two places; a line amount of 261.805 is refused, naming the line's amount.
- On a site of three places, an advance of 100.00 in the company's currency, at an exchange rate of 1.5, is refused naming the advances' allocated amount, as its 66.667 has a third place.
- An invoice whose lines come from one sales order, for a customer with a supplier number for the invoice's company and an ID from the naming series, gives the sales order as BT-14, the supplier number as BT-29 and the customer's ID as BT-46, in both profiles; a supplier number of a row without a company is BT-29 too; lines from two sales orders give no BT-14, a supplier number for another company no BT-29, and a customer whose ID is its name, or a site that names customers by their name, no BT-46; a finding on BT-29 names the customer's Supplier Numbers only where the invoice states one; the invoice's project gives no BT-11, which is the buyer's project, not ERPNext's (`test_the_references_erpnext_holds`, `test_references_erpnext_doesnt_hold_for_this_invoice_are_left_out`, `test_the_references_are_written_in_both_profiles`, `test_the_supplier_number_at_the_customer`).

#### REQ-002-PRS-F019: Seller, buyer and delivery

**Description**: The seller's and the buyer's business terms, and those of the delivery, SHALL come from these stored values and derivations, as REQ-002-PRS-F010 says:

| Business terms | From |
| :- | :- |
| BG-4, BG-5 (seller) | The company's name; its register number as BT-30 (REQ-002-PRS-F017); the invoice's company tax ID as BT-31 where it is a VAT identifier (REQ-001-PRS-F010); the company's tax number as BT-32, else the company tax ID where it isn't a VAT identifier (REQ-002-PRS-F017); the company's supplier number at the customer as BT-29, from the customer's Supplier Numbers, the row of the invoice's company, else a row that names no company; the company address the invoice names (REQ-001-PRS-F011) |
| BT-34 | The company's e-mail, with scheme `EM` |
| BG-6 (seller contact) | The invoice's "Company Contact Person": its full name (BT-41), phone (BT-42), else its mobile number, else the first number it lists, else the company's phone, and e-mail (BT-43), else the company's; where none is set, the full name of the user who submits, or the company's name where that user is the Administrator, and the company's phone and e-mail |
| BG-7, BG-8 (buyer) | The invoice's customer name; the customer's ID as BT-46, where the site names customers by naming series (Selling Settings, Customer Naming By) and the ID isn't the customer name; its tax ID as BT-48 where it is a VAT identifier (REQ-001-PRS-F010), but not on an invoice not subject to VAT (REQ-002-PRS-F017); the customer address it names (REQ-001-PRS-F011) |
| BT-49 | The Email Address of the address the invoice names as its Customer Address, else the e-mail address of the customer's Customer Primary Contact, with scheme `EM`: a contact's primary address in its Email IDs, else the first it lists, the first where the address holds several, read from the address and the contact at the submit, as ERPNext's copy on the customer (Email Id) isn't updated when the contact changes; the copy is read only where the customer has no primary contact. A finding on a missing BT-49 names the Email Address of the invoice's Customer Address, or the invoice's Customer Address where it names none |
| BG-9 (buyer contact) | The invoice's Contact Person, where it names one: its full name (BT-56), its phone, else its mobile number, else the first number it lists (BT-57), and its primary e-mail address in its Email IDs, else the first it lists (BT-58) |
| BT-72, BG-14 | REQ-002-PRS-F008 |
| BG-15 | The shipping address the invoice names, where it isn't the customer address; for an invoice with VAT category `K` and no other shipping address, the customer address (REQ-001-PRS-F011) |

**Related URS**: REQ-002-URS-F005 | **Rationale**: A company with a tax number and no VAT identifier needs a register number or another seller identifier (CEN's `BR-CO-26`), which ERPNext Germany's register number gives (REQ-002-PRS-F017) or another app adds (REQ-002-PRS-F013). A scheduled job, such as Auto Repeat's "Submit on Creation" or a subscription, submits as the Administrator, whose name means nothing to the customer; an operator who wants a person named sets the "Company Contact Person", which Auto Repeat copies to each invoice it makes. BT-49 is where the buyer receives its e-invoices, commonly a mailbox for invoices rather than a person; ERPNext keeps it on the billing address, which it proposes for each invoice from the address ticked Preferred Billing Address, and which the operator can change for one invoice. The Contact Person is whom to ask about the invoice, which is BG-9, so it doesn't decide where the e-invoice goes. The primary contact stays as the fallback, so that a customer whose primary contact held the e-mail address before still has it stated; one whose e-mail address came only from the invoice's Contact Person needs it on its billing address.

**Definition of Done**:

- For each row, a test sets the stored values and finds them in the model, and with them empty, finds the terms empty (REQ-001-PRS-F001).
- A company tax ID `DE 123 456 789` gives BT-31 `DE123456789` and `12/345/67890` BT-32; a customer tax ID `12/345/67890` gives no BT-48.
- An invoice with a "Company Contact Person" gives that contact as BG-6; one without gives the submitting user, and the company's name where the Administrator submits.
- An intra-community supply (`K`) without a shipping address gives the customer address as BG-15.
- The supplier number at the customer (BT-29) and the customer's ID (BT-46), as the case of the references in REQ-002-PRS-F010 says.
- The Email Address added to the invoice's Customer Address after the invoice was saved is BT-49, also where the invoice names a Contact Person with another e-mail address; a Customer Address without one gives the e-mail address added to the customer's primary contact after the customer was saved; without either, an XRechnung invoice's finding of `PEPPOL-EN16931-R010` names Email Address (Customer Address) (`test_the_buyers_electronic_address_is_its_billing_addresss`, `test_the_customers_primary_contact_where_the_address_has_no_e_mail`, `test_xrechnungs_finding_of_a_missing_buyer_e_mail_names_the_address`).
- The invoice's Contact Person gives BG-9, with its full name, phone and e-mail address; an invoice without one gives no BG-9 (`test_the_contact_person_is_the_buyers_contact`).

#### REQ-002-PRS-F020: Payment terms and instructions

**Description**: The terms of the payment SHALL come from these stored values and derivations, as REQ-002-PRS-F010 says:

| Business terms | From |
| :- | :- |
| BT-9, BT-20 | The due date; the descriptions of the payment schedule's terms, then the Skonto of REQ-002-PRS-F016 |
| BT-81 | REQ-001-PRS-F002, from the mode of payment REQ-002-PRS-F014 names |
| BT-83 | The invoice's name, where the e-invoice states a payment means and isn't a credit note |
| BT-84, BT-86 | For the means codes `30`, `42` and `58`: the IBAN (REQ-001-PRS-F010) of the bank account ERPNext itself proposes for the customer: the customer's "Company Bank Account" where it is the company's and isn't disabled, else the company's default bank account that isn't disabled; and its bank's SWIFT number, without white space and in capital letters, as REQ-001-PRS-F010 writes an IBAN |

**Related URS**: REQ-002-URS-F005 | **Rationale**: The invoice's name as the payment reference lets the customer's bank match the payment to the invoice, as German practice is; it is stated only beside a payment means, which payment instructions need (CEN's `BR-49`), and not on a credit note, which the customer doesn't pay.

**Definition of Done**:

- For each row, a test sets the stored values and finds them in the model, and with them empty, finds the terms empty (REQ-001-PRS-F001).
- An invoice with the payment means `58` gives its name as BT-83, a credit note none, and one without a payment means no payment instructions.
- An invoice with the payment means `42` states the IBAN as `58` does, and a SWIFT number `examdeff xxx` gives BT-86 `EXAMDEFFXXX` (`test_a_bic_is_stated_without_spaces_in_capitals`), and where ERPNext proposes no bank account at all, the official rules' findings on BT-84 and BG-17 name the customer's Company Bank Account and the account's Is Default Account and Is Company Account, where ERPNext takes it from (`test_a_credit_transfer_without_a_bank_account_names_where_erpnext_takes_it`).

#### REQ-002-PRS-F021: The lines

**Description**: The lines' business terms SHALL come from these stored values and derivations, as REQ-002-PRS-F010 says:

| Business terms | From |
| :- | :- |
| BG-25 (lines) | Per line: its row number (BT-126), quantity and unit (BT-129, BT-130), amount and rate, before the additional discount (BT-131, BT-146), item name (BT-153), description as plain text, with its HTML tags removed, entities decoded, and paragraphs and line breaks kept as line breaks (BT-154), item code (BT-155), VAT category (REQ-001-PRS-F003) and rate (BT-151, BT-152), the rate being the sum of the rates of the invoice's tax rows as they apply to the line, its item tax template's included |

A line whose rate is negative, such as a discount entered as a line, SHALL be stated with a positive price, its quantity's sign reversed and its amount unchanged, as an item price can't be negative (CEN's `BR-27`).

**Related URS**: REQ-002-URS-F005

**Definition of Done**:

- For each row, a test sets the stored values and finds them in the model, and with them empty, finds the terms empty (REQ-001-PRS-F001).
- A line of quantity 1 at −10.00 gives BT-129 −1 and BT-146 10.00, and BT-131 −10.00.
- A line description `<p>Repair &amp; service</p><p>Heater</p>` gives `Repair & service` and `Heater` on two lines.

#### REQ-002-PRS-F022: Allowances, totals and VAT breakdown

**Description**: The allowances, the totals and the VAT breakdown SHALL come from these stored values and derivations, as REQ-002-PRS-F010 says:

| Business terms | From |
| :- | :- |
| BG-20 | Per VAT category and rate whose lines ERPNext's additional discount reduced, one allowance: the sum of those lines' amounts less their net amounts (BT-92), the reason code `95` (BT-98), the lines' category and rate (BT-95, BT-96) |
| BG-22 | BT-106 the sum of the lines' amounts; BT-107 the sum of the allowances; BT-109 the net total; BT-110 the total taxes; BT-112 BT-109 plus BT-110; BT-113 the advances allocated, the sum of the allocated amounts of the invoice's advances, in the invoice's currency: as stored where the customer's receivable account is in that currency, else divided by the invoice's exchange rate and rounded half up to the grand total field's precision, then stated with two places as above; with "Include Payment (POS)", plus the paid amount less the change amount, which ERPNext keeps in the invoice's currency; BT-114 the rounding adjustment, plus the grand total less BT-112, a cent ERPNext leaves where an additional discount applies to the grand total; BT-115 as BT-112 less BT-113 plus BT-114, which is the grand total less BT-113 plus the rounding adjustment. BT-107, BT-113 and BT-114 are left empty where they are zero |
| BG-23 | Per VAT category and rate: the sum of the lines' net amounts (BT-116); the rate (BT-119) as on the lines; BT-116 times BT-119 ÷ 100, rounded at the currency's precision as ERPNext rounds a tax row (BT-117): by the site's rounding method, and line by line where ERPNext's "Round Tax Amount Row-wise" is on, the group with the largest BT-116 among those whose rate isn't zero taking the difference to ERPNext's total taxes; the exemption reason of REQ-001-PRS-F003 (BT-120, BT-121), BT-120 being the invoice's own "Tax Exemption Reason", the field ERPNext Germany adds, where it has one, the group's category is one that states an exemption reason (`E`, `AE`, `K`, `G`, `O`), and its lines take their category from the invoice's taxes and charges template, whose text that field takes, with or without a linked exemption reason code |

The mapping SHALL stop with a refusal naming the lines or field concerned where the lines of one VAT category and rate have different exemption reasons, where ERPNext's total taxes differ from the groups' BT-117 and no group's rate is above zero, and where an advance is in another currency than the invoice and the exchange rate is zero.

**Related URS**: REQ-002-URS-F005 | **Rationale**: The allowances are what ERPNext took off the lines, whether it applies the additional discount to the net or the grand total, so their sum is BT-107 and the totals add up. ERPNext books the allocated amounts of the advances. It sums "Total Advance" before it allocates the advances as it validates the invoice, so on an invoice submitted in one step, such as through the REST API, "Total Advance" falls short of the allocated amounts. A printed invoice shows ERPNext Germany's exemption text, so the e-invoice states the same.

**Definition of Done**:

- For each row, a test sets the stored values and finds them in the model, and with them empty, finds the terms empty (REQ-001-PRS-F001).
- An additional discount on lines of 19 % and 7 %, once on the net total and once on the grand total, gives one allowance per rate whose sum is BT-107, and totals that add up.
- An invoice with lines at 19 % whose taxes round one cent away from BT-116 × 19 % gives BT-117 so that BT-110 is ERPNext's total taxes. Where the largest group is exempt, the largest group with a rate takes the cent, and the exempt group's BT-117 stays zero.
- An invoice without an additional discount, advance or rounding adjustment gives no BT-107, BT-113 or BT-114.
- A line of 249.50 at 19 % with an additional discount of 2 % on the grand total, which ERPNext stores as net total 244.51, total taxes 46.46 and grand total 290.96, gives BT-112 290.97, BT-114 −0.01 and BT-115 290.96, and is submitted with its e-invoice (`test_a_discount_on_the_grand_total`, in a bench).
- Under banker's rounding, lines of 100.00 at 19 % and 17.50 at 7 % give BT-117 19.00 and 1.22, as ERPNext's tax rows; under commercial rounding and under Frappe's default, banker's rounding (legacy), 19.00 and 1.23; a return of them under the legacy method, which rounds ERPNext's −1.225 to −1.22, 19.00 and 1.22.
- With "Round Tax Amount Row-wise" on and commercial rounding, lines of 100.00 at 19 % and twice 17.50 at 7 % give BT-117 19.00 and 2.46, as ERPNext's tax rows; with it off, 19.00 and 2.45.
- An invoice whose advances allocate 100.00 gives BT-113 100.00, even where its "Total Advance" is 0.00.
- An exempt line under a taxes and charges template gives the invoice's "Tax Exemption Reason" as BT-120, beside the code's BT-121 where the template is linked to one, and the code's name without that text or under an item tax template, while a group of `S` or `Z` beside it states no exemption reason.
- A foreign-currency invoice with an advance gives BT-113 and BT-115 in the invoice's currency; a POS invoice paid in cash with change gives BT-113 the amount paid less the change (`test_sales_invoice_totals`).
- A group of category `E` whose lines come one from the invoice's taxes and charges template and one from an item tax template states no exemption text of the invoice's own, and a finding on BT-120 names no field, as the group took none from one (`test_a_group_partly_from_an_item_template_names_no_own_reason`).

#### REQ-002-PRS-F011: Cases refused

**Description**: The mapping SHALL stop with a refusal that names the field or row for a sales invoice that is a debit note naming no invoice it adjusts ("Adjustment Against"), has a line of quantity 0 whose amount isn't 0, has a tax row whose type isn't "On Net Total" or whose tax is included in the basic rate, has a cash or non-trade discount ("Is Cash or Non Trade Discount"), has a write-off amount, or has a negative additional discount.

**Related URS**: REQ-002-URS-F002, REQ-002-URS-F005 | **Rationale**: In each case, the e-invoice would state totals that the official rules reject or the books don't hold. A debit note that names no invoice reads as an ordinary invoice. A line of quantity 0 is how ERPNext adjusts a rate on a debit note or a return, billing the rate as the amount, where an e-invoice's line amount is its quantity times its price (Peppol's `PEPPOL-EN16931-R120`, a warning in XRechnung). A tax included in the rate or a cash discount changes the grand total apart from the lines. A write-off makes the amount due differ from the totals. A negative additional discount adds to the lines, a charge that the discount's allowances can't state.

**Definition of Done**: the mapping refuses one invoice per case, naming its field or row (`test_sales_invoice_invoice`); one invoice per case fails at submit with that refusal and stays a draft (`TestRefusedCases`, in a bench).

#### REQ-002-PRS-F012: Common invoices written

**Description**: For a complete sales invoice of each of these kinds, making the e-invoice SHALL end without a refusal or blocking finding, in both profiles: a single VAT rate; several VAT categories and rates; a return; a foreign currency; the additional discount on the net total and on the grand total; a rounding adjustment; an advance allocated; a payment included (POS); an intra-community supply (`K`); Skonto.

**Related URS**: REQ-002-URS-F005 | **Rationale**: Haflinger itself refuses an invalid invoice; what the app answers for is that ordinary invoices aren't refused.

**Definition of Done**: one test per kind makes the e-invoice in both profiles, with no refusal: `write_cii` writes it, which it does only where the official rules find nothing blocking, and `check_german_vat` finds no blocking finding in it (`TestGather`, in a bench).

#### REQ-002-PRS-F013: Values added by other apps

**Description**: Before the model is written, the app SHALL call each function that other apps list under the hook `haflinger_saddle_before_write`, in the order the apps are installed, with the sales invoice and the model, and write the model the last function returns. What the functions add or change is written, checked and kept like the rest (REQ-002-PRS-F003). The functions SHALL be called for the draft's check too (REQ-002-PRS-F018), with the invoice's flag `haflinger_check` set, and SHALL then change nothing outside the model. A function that raises SHALL fail the submit with its message; a deadlock, a wait for a lock or a lost connection to the database in it, and the end of a background job's time, SHALL stop the submit as they would without the app, as for printing (REQ-002-PRS-F005).

**Related URS**: REQ-002-URS-F006 | **Rationale**: REQ-001-PRS-F001 leaves the values a function sets to its app.

**Definition of Done**: a test app's function adds the register number (BT-30) and finds it in the e-invoice; two functions run in install order, the second seeing the first's result; one that adds an electronic address with an unknown scheme fails the submit with the finding; one that raises fails the submit with its message, one that meets a deadlock, a lost connection or the end of the job's time stops the submit with it, keeping no attempt, while one whose query names an unknown column is refused with its message; and where the submit is written already and the caller goes on, as Auto Repeat, a wait for a lock leaves the note that the invoice is submitted without an e-invoice; the draft's check calls the functions with the flag set (`TestHook`, in a bench).

#### REQ-002-PRS-F014: The mode of payment

**Description**: The app SHALL have a setting "Default mode of payment". The mode of payment of an e-invoice (REQ-002-PRS-F020, BT-81) SHALL be the one the rows of the invoice's payment schedule name, where they name one; with "Include Payment (POS)", the one named by its payments rows that have an amount; else the setting's. Rows that name different modes SHALL stop the mapping with a refusal naming them.

**Related URS**: REQ-002-URS-F005 | **Rationale**: XRechnung requires payment instructions (`BR-DE-1`). ERPNext leaves the mode empty in a payment schedule made without a template's mode, and clears the schedule of a return. A POS invoice lists each mode of its POS profile, with those not used at zero. An e-invoice holds one payment means.

**Definition of Done**: a schedule with "Bank transfer" gives its code; a POS invoice paid by "Cash", with a row of "Credit Card" at zero, gives Cash's code; a return, with no schedule, gives the setting's; two rows with different modes get the refusal; with no mode in the schedule and none in the settings, an XRechnung invoice fails with `BR-DE-1` (`TestModeOfPayment`, `test_xrechnung_without_a_mode_of_payment_fails_br_de_1`, in a bench).

#### REQ-002-PRS-F015: The e-mail dialog

**Description**: For a submitted sales invoice with a kept e-invoice, ERPNext's e-mail dialog, except for a reply, SHALL have the kept e-invoice selected as an attachment, and the newly printed PDF not selected, except beside the XML kept for an EN 16931 invoice whose ZUGFeRD PDF couldn't be made; the operator MAY change both selections. The app SHALL check the kept e-invoice when the invoice's form loads, as it does when handing it out (REQ-001-PRS-F007), select none that is gone, and send it under the name it was kept with.

**Related URS**: REQ-002-URS-F007

**Definition of Done**: for a submitted invoice with EN 16931, the form is given its ZUGFeRD PDF for the e-mail dialog to select and the print not to, and the e-mail sent with that selection, also by an Accounts User, holds the kept bytes under the kept name; for an XRechnung invoice, the XML and not the print, and the e-mail sent with it holds the kept XML under the kept name; for an EN 16931 invoice whose ZUGFeRD PDF couldn't be made, the XML and the print, and the e-mail sent holds the kept XML; an error in giving the copy its name leaves the e-mail sent, under Frappe's name for the copy, and the error in the Error Log; for an invoice without an e-invoice, a draft and a cancelled one, nothing, so the dialog is as ERPNext has it; a kept e-invoice changed on disk is reported, and one gone is reported and not given; a user who may not read the invoice gets nothing (`TestEmailDialog`, in a bench); the form script asks for the selection as the form loads and makes the dialog select it where the kept e-invoice is among its files, except for a reply, and only then leaves the print unselected where it isn't to be selected (inspection).

#### REQ-002-PRS-F016: Skonto stated

**Description**: For the row of the sales invoice's payment schedule that grants a discount for early payment, the mapping SHALL add to BT-20, in both profiles, the line of XRechnung's form for Skonto that Haflinger writes (HAFL-REQ-001-PRS-F008): the days from the invoice's posting date to the row's discount date, the row's discount as the percentage, and ERPNext's grand total as the base amount where it isn't the amount due (BT-115); where nothing is due, it SHALL add no such line. The mapping SHALL stop with a refusal: naming the payment schedule where the schedule has more than one row and one of them grants a discount; else naming the row where its discount is an amount rather than a percentage or has more than two decimal places, or the row has no discount date or one before the posting date, which the refusal names with the posting date as a Skonto whose last day has passed; and naming the grand total where it is the base amount and has more than two decimal places.

**Related URS**: REQ-002-URS-F005 | **Rationale**: XRechnung states Skonto only in this form, which KoSIT's `BR-DE-18` checks; the form is Haflinger's, the values are ERPNext's. ERPNext stores the discount date it derives from the payment term, counted from the invoice date or from the end of its month, so the days from the invoice date can state either. When a payment is made from the invoice by a row's discount date, ERPNext takes the row's discount off it as a percentage of the grand total, even where part of the grand total was paid in advance or it was rounded; the base amount states this, so that the customer's payment settles the invoice. ERPNext takes no discount where nothing is owed. Of a schedule of several rows, it takes the discount of each row still in time, which XRechnung's form can't state. XRechnung has no form for a discount as an amount, and turning one into a percentage would round it. A refusal for a passed discount date asks for a later one, not for the discount to be cleared, as ERPNext fetches the discount from the payment term again when the invoice is saved. Dropping Skonto silently is a known bug of European e-Invoice ([ITEM-001](../backlog/item-001-invoices-in-erpnext.md)).

**Definition of Done**: a row granting 2 % until 10 days after the posting date gives BT-20 its term's description, then `#SKONTO#TAGE=10#PROZENT=2.00#`; a discount valid until 10 days after the end of the invoice month gives the days to that date; with an advance allocated, and with a rounding adjustment, it gives that line with the grand total as `BASISBETRAG`; with an advance of the whole grand total, no such line; a schedule of two rows of 50 %, the first granting 3 %, gets the refusal naming the payment schedule; in a currency of three decimal places, an advance allocated gets the refusal naming the grand total; a row granting an amount, one without a discount date, one with a discount date before the posting date and one granting 2.125 % each get the refusal naming the row, the one before the posting date with both dates and that the Skonto's last day has passed; a schedule without a discount gives no such line (`test_sales_invoice_payment`; the currency of three decimal places in `test_a_grand_total_with_a_third_place_is_refused_naming_it`).

#### REQ-002-PRS-F017: Tax number, register number, and invoices not subject to VAT

**Description**: The app SHALL add a field "Tax number" to the company. The mapping SHALL state the company's tax number as BT-32, beside a VAT identifier as BT-31 (REQ-002-PRS-F019); and, where the company has ERPNext Germany's "Register Number", that number, after its "Register Type" where one is set and the number doesn't start with it, as BT-30. Where the company's Tax ID is neither empty, nor a VAT identifier, nor the tax number, and the tax number is set, the mapping SHALL stop with a refusal naming the Tax ID. Where every line of a sales invoice has the VAT category `O` (not subject to VAT), the mapping SHALL leave out the seller's and the buyer's VAT identifiers (BT-31, BT-48) and the lines' VAT rate (BT-152), and SHALL state the group's rate (BT-119) as 0. After other apps have added their values (REQ-002-PRS-F013), the app SHALL refuse such an invoice where it states no tax number (BT-32), naming the company's field, or neither a register number (BT-30) nor another seller identifier (BT-29), naming ERPNext Germany's field and saying that another app may add one. A sales invoice with lines of `O` and lines of another category SHALL be refused, naming the first row whose category differs from the first line's.

**Related URS**: REQ-002-URS-F005 | **Rationale**: A German invoice states the tax number or the VAT identifier (§14(4) no. 2 UStG), and German companies print both; ERPNext's company has one Tax ID, which mostly holds the VAT identifier. An invoice not subject to VAT, such as for a service to a business outside the EU, mustn't state a VAT identifier (CEN's `BR-O-02`), a line's rate (`BR-O-05`) or lines and groups of other categories (`BR-O-12`, `BR-O-11`), while XRechnung requires the group's rate (KoSIT's `BR-DE-14`), and still needs a seller identifier such as the register number (`BR-CO-26`), which the company's supplier number at the customer (BT-29, REQ-002-PRS-F019) also is, for that customer's invoices, while German law then needs the tax number. ALYF's ERPNext Germany adds the register to the company; the app reads its "Tax Exemption Reason" in the same way (REQ-002-PRS-F022). A company without a register entry, as a sole trader, gets its seller identifier from another app, which adds it to those the mapping states. A Tax ID beside the tax number that isn't a VAT identifier, as one mistyped, would otherwise drop out of the e-invoice unseen.

**Definition of Done**: a company with Tax ID `DE 123 456 789` and Tax number `12/345/67890` gives BT-31 `DE123456789` and BT-32 `12/345/67890`; Register Type `HRB` and Register Number `12345` give BT-30 `HRB 12345`, as does `HRB 12345` as the number, and the number alone `12345`; a Tax ID `DE123.456.789` beside the tax number is refused naming the Tax ID and an Accounts Manager as who corrects it on the company; an invoice of two `O` lines gives BT-32 and BT-30, and no BT-31 or BT-48; one without the tax number is refused naming "Tax number (Company)", one without the register number naming "Register Number (Company)", and one with a seller identifier instead is not; lines of `S`, `K` and `O` are refused naming row 2; an invoice of `O` lines is written in both profiles (`test_sales_invoice_parties`); the company form has the field, and in a bench without ERPNext Germany, an invoice of `O` lines fails at submit naming the register number and stays a draft, and is submitted where another app adds a seller identifier (`TestNotSubjectToVat`, in a bench).

#### REQ-002-PRS-F018: The e-invoice checked on the draft

**Description**: A draft sales invoice that gets an e-invoice (REQ-002-PRS-F002) SHALL show at the top of its form, to every user who may read it, whether its e-invoice can be made from the invoice as it is saved. The app SHALL check it when the form loads and after each save, once the form is shown, with a line saying that it is checking meanwhile, by making the e-invoice as the submit does up to and with the German VAT check (REQ-002-PRS-F003), the functions of other apps included (REQ-002-PRS-F013), without the messages they show, without printing the ZUGFeRD PDF and without keeping anything. Where nothing stops the submit, the box SHALL be green and say that the e-invoice can be made, naming the profile and, where the e-invoice states one, the buyer's electronic address (BT-49), as other apps' functions left it (REQ-002-PRS-F013). Where something does, the box SHALL be orange, say how many things stop it, and list each refusal and blocking finding, and for EN 16931, where the settings refuse the submit without the ZUGFeRD PDF, a program the PDF lacks (REQ-002-PRS-F005). Either box SHALL list the findings that don't block apart, without counting them. The box SHALL give one line per field: the refusals and findings that name the same field and lead to the same record's field SHALL be one line, and a finding that doesn't block and names the field of a blocking line SHALL be part of that line, not listed apart; the count is of lines. Where the field a line that stops the submit leads to is empty, on the invoice as checked or on another record as saved, the line SHALL say, in the user's language, that it is empty and the e-invoice needs a value, and give the rules' IDs and texts after it, as their reference; otherwise it gives the messages, those that stop the submit first. The box SHALL NOT show the findings' severity, as it lists the blocking ones and the others apart. A finding on the seller's or the buyer's postal address (BG-5, BG-8), and one on a field of it where the invoice names no such address, SHALL name the invoice's Company Address or Customer Address; one on a line's VAT rate (BT-152) the Item Tax Template of the invoice's Items. Each line SHALL begin with the field the message names (REQ-001-PRS-F004) and, where the app knows the record and the field, SHALL lead to it: a field of the invoice by scrolling to it, a row's field to its table, and a field of another record, such as the customer, its contact, the company, an address or a bank account, by opening that record at the field; a field the invoice copies from another record, such as the company's Tax ID or the customer's name, leads to that record's field, and the line SHALL say to save the invoice after correcting it, as the invoice copies it only then. Where the user may not change that record, the line SHALL name who may, by role, and where the user may not read it, SHALL NOT lead to it; a line whose message names no field, or several, any of which would do, shows the message alone. The draft shows the check rather than the messages of a refused submit (REQ-001-PRS-F004), which the submit showed, so that a correction on another record shows at once. A box with lines SHALL fold them under its heading, and unfold them, at the user's click: unfolded when the form shows the invoice, and as the user left them at the checks after each save, until the form shows another invoice. An invoice that gets no e-invoice, such as one with the profile None, SHALL show no box. The submit SHALL check as before.

**Related URS**: REQ-002-URS-F008, REQ-001-URS-NF002 | **Rationale**: The check takes the submit's steps, so that its answer is the submit's, except for printing the ZUGFeRD PDF, which takes seconds and whose problems are the site's (the settings show them), and for the time limit. It runs on the saved invoice, not on each change, as the official rules take up to a second. It lists what the checks find rather than a fixed list of things to fill in: what an e-invoice needs is decided by the official rules, which differ by profile and case, and are Haflinger's (HAFL-ADR-001). For the same reason, the app gives no text of its own for a rule: where the field a line leads to is empty, it says so, which the app reads from the record, and keeps the rules' texts, in English where Haflinger gives them so, as the reference. One gap that several rules report, such as a missing VAT identifier, is one thing to correct, and so one line. On the staging trial of 2026-12-16, the rules' texts alone, one line per rule, each with its severity in English, left the operator unsure what to do. The lines fold so that a long box doesn't push the form away while the operator corrects it, and unfold on each new invoice so that none is missed. The box helps whoever prepares invoices for another to submit, so it is shown to each user who may read the invoice.

**Definition of Done**: a complete XRechnung draft is ready, naming XRechnung, and an EN 16931 draft of a German company lists the German VAT check's other findings; a draft whose Customer Address has no e-mail address and whose customer has no primary contact gives one line, saying that Email Address (Customer Address) is empty, followed by `PEPPOL-EN16931-R010`, leading to the address's field, and one without a buyer reference `BR-DE-15`, saying that the invoice's field is empty and leading to it; a company without a VAT identifier and tax number gives one line, counted once, on the company's Tax ID, with `BR-S-02`, `BR-CO-26` and `BR-DE-16`; a company without a phone and without a company contact person one line on its phone, with `BR-DE-6` and `BR-DE-27`, the latter not listed apart; no line shows a severity; a draft whose Customer Address is cleared gives one line, leading to the invoice's field, with `BR-10` and `BR-11`; `BR-S-05` on a line without a VAT rate leads to the invoice's Items; the green box names the buyer's e-mail address, and the address another app's function gives instead; a draft without a delivery date lists `BR-DE-TMP-32` apart with its text, as the e-invoice can be made; a finding that doesn't block, as `BR-DE-TMP-32` beside `BR-DE-9`, is listed apart and not counted; a refusal of the mapping leads to the record and field it names, a line's to the invoice's table and row, also one refused while the records are read, as for a mode of payment that differs between rows of the payment schedule; one on the Company Tax ID leads to the company's and says to save the invoice after correcting it; an Accounts User, who may not change the company, gets the line on its e-mail naming who may, by role; a draft whose settings refuse the submit without the ZUGFeRD PDF and which lacks Ghostscript lists the program; after a refused submit, the draft shows the check; nothing is kept: no file, no attempt's messages, the invoice unchanged; an invoice with the profile None, a submitted one and a cancelled one get no box; a user who may not read the invoice gets nothing (`TestCheck`, in a bench; the targets in `test_sales_invoice_sources`); the form shows "Checking the e-invoice…" while it checks, then the box, after loading and after each save, and the lines' links scroll to the invoice's field and open another record at its field; the lines fold and unfold at a click, are unfolded each time an invoice is opened, also the same one again, and stay as left after a save (inspection).

## PRS — Non-Functional

#### REQ-002-PRS-NF001: Time limit

**Description**: Making the e-invoice SHALL end within 60 seconds in total, counting the app's work both before and after the submit is written: each of Haflinger's calls SHALL get the time that remains, and Ghostscript the time REQ-002-PRS-F006 says. Where the limit is reached before the CII is written and checked, the submit SHALL fail with a reason that names the time limit; where it is reached after, REQ-002-PRS-F005 applies, and a ZUGFeRD PDF finished after the limit SHALL NOT be used.

**Related URS**: REQ-002-URS-NF002 | **Rationale**: The limit is below the 120 seconds a Frappe bench gives a web request by default, so that the operator gets the reason rather than a timeout page. An EN 16931 invoice runs the official rules three times (`write_cii`, the German VAT check, `embed`).

**Definition of Done**: with the limit lowered to a fraction of a second in a test, the submit fails with the reason naming the time limit and the invoice stays a draft; with the limit reached while `embed` runs, the submit completes with the CII kept and the message of REQ-002-PRS-F005; with the e-invoice made again after a later step changed the invoice, the ZUGFeRD PDF gets only what both attempts left (`TestTimeLimit`, `test_an_embed_past_the_time_limit`, `test_one_time_limit_for_the_whole_submit`, in a bench).

## Acceptance Criteria

- A sales invoice with EN 16931 or XRechnung is submitted only with its e-invoice made and kept; with None, or as an opening or consolidated invoice, without one.
- The profile comes from the customer, else from the customer's type and the app's setting (None when installed), also for an invoice that reaches submit without a profile; it can be changed for a single invoice; the app never picks XRechnung itself.
- A refusal or a blocking finding stops the submit, with the reasons on the invoice; the German VAT check's other findings are shown and don't stop it.
- The delivery date is the invoice's own field, which the operator sees and can change; a cleared one is shown as missing, not filled in.
- Where the ZUGFeRD PDF can't be made, the XML is the e-invoice and the invoice says why, or, where the setting asks, the submit is refused; no PDF that doesn't declare PDF/A goes out as ZUGFeRD.
- Every row of the mapping is filled from its stored value or derivation, the buyer's e-mail address from the invoice's billing address, Skonto is stated in XRechnung's form, an invoice not subject to VAT states the tax and register numbers instead of VAT identifiers, returns become credit notes, debit notes invoices naming the invoice they adjust, the cases the e-invoice can't state are refused by name, and the common kinds of invoice are written without a refusal or blocking finding.
- The download and ERPNext's e-mail dialog give the kept e-invoice, not a new one.
- Other apps add values through the hook, checked like the rest.
- A draft says, as it is saved, whether its e-invoice can be made, in one line per field that stops it, saying where the field is empty, and leads to it.
- Making the e-invoice ends within 60 seconds. A submit that reaches the limit before the XML is written and checked fails with a reason naming the time limit; one that reaches it after goes on with the XML.

## Assumptions

- The addresses are taken as their records stand at submit, and kept so in the e-invoice. The readable PDF prints the address text the invoice holds, which ERPNext copied when the address was chosen; if the record changed in between, the two differ, as they do in ERPNext's own print.
- A submit outside the form, through the REST API, Auto Repeat or Data Import, fails the same way, with the reasons in the error the submit raises.
- The companies the app serves state VAT as a percentage of the net total, excluded from the rate, and invoice shipping and other charges as lines.
- XRechnung doesn't say from which date Skonto's days count; the app counts them from the invoice date (BT-2), as German payment terms commonly do.
- The platforms on which public buyers receive XRechnung accept the buyer's e-mail as its electronic address (BT-49); a buyer that requires another address, such as its Leitweg-ID under scheme `0204`, gets it through the hook (REQ-002-PRS-F013).
- A small business without a VAT identifier, which needn't issue e-invoices, sets its customers to None or adds a seller identifier through the hook.
- Haflinger's `timeout` arguments bound each of its calls, so that REQ-002-PRS-NF001 holds. The app doesn't bound printing: Frappe's Chromium generator, by its own limits, waits up to 60 seconds for the page and 30 for the PDF, which with a hung printer can take the submit past the web request's 120 seconds.
- A buyer in a country without post codes fails KoSIT's `BR-DE-9` from the German VAT check (HAFL-REQ-002-PRS-F015), so its invoices above 250 EUR can't be made as e-invoices. A buyer abroad isn't owed an e-invoice under German law; its customer record gets the profile None, and the install guide says so.
- XRechnung requires the card of a card payment (BG-18) and the mandate of a direct debit (BG-19), neither of which ERPNext holds, so a sales invoice whose mode of payment has the code of either fails as XRechnung with the official rules' finding. Such payments are rare where XRechnung is required: a public buyer pays by credit transfer, and a customer who pays by card at the counter gets EN 16931.
- Chromium before version 139 maps a character that the font draws as a variant, such as Inter's hyphen, colon and brackets between capitals or digits, twice in the PDF's text: first to no character, then to itself. Ghostscript keeps the first, so the ZUGFeRD PDF shows such characters but leaves them out of the text that copying and search read; the embedded XML is untouched. Measured on 2026-12-04 with Chromium 133, which Frappe installs by default; with Chromium 158 the text is whole. Version 139 is the first whose PDF writer (Skia's `SkPDFMakeToUnicodeCmap.cpp`) maps such a character once, as read in its source on 2026-12-04. A bench chooses its Chromium with `chromium_version` or `chromium_path` in `common_site_config.json`.
- At run time, REQ-002-URS-NF001 rests on `embed`'s check that the PDF declares PDF/A; veraPDF shows in the tests that the PDF is PDF/A (REQ-002-PRS-F004).

## Open Questions

None at present.
