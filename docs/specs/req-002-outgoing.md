# REQ-002: Outgoing Invoices — Requirement Specification

| Meta | Value |
| :- | :- |
| **Status** | Draft |
| **Version** | 0.1 |
| **Date** | 2026-12-05 |
| **Author** | loxy (drafted with Claude) |

## Intended Use

When the operator submits a sales invoice in ERPNext, the app makes its e-invoice, as XRechnung or as a ZUGFeRD PDF, checks it and keeps it with the invoice; an invoice whose e-invoice fails isn't submitted. Read [REQ-001](req-001-core.md) first.

Out of scope: sending the e-invoice through a portal or Peppol, and by e-mail beyond ERPNext's e-mail dialog; how the readable invoice looks, which ERPNext's print formats decide; payment by direct debit (BG-19), charges (BG-21) and allowances other than ERPNext's additional discount; sales invoices submitted before the app was installed.

Key constraints: the formats, the official rules and the embedding of the XML belong to Haflinger (HAFL-ADR-001), in the versions [ADR-002](../arc42/adr/ADR-002-toolchain.md) allows; Haflinger writes CII only, of the profiles EN 16931 and XRechnung (HAFL-REQ-004); the ZUGFeRD PDF needs Ghostscript, an optional system package, and without it the XML is the e-invoice ([ADR-001](../arc42/adr/ADR-001-a-frappe-app.md)).

## User Stories

The personas are REQ-001's.

- REQ-002-P1-1. As the operator, I need the e-invoice made when I submit a sales invoice, in the form its customer accepts, so that I never make it as a step of its own or send a different one.
- REQ-002-P1-2. As the operator, I need a sales invoice whose e-invoice fails kept from being submitted, with the reason on its fields, so that no invoice is booked that its customer's system rejects.
- REQ-002-P1-3. As the operator, I need to state when I delivered, where it isn't the invoice date, so that the e-invoice states the time of supply German law asks for.
- REQ-002-P1-4. As the operator, I need invoicing to go on as XML where the ZUGFeRD PDF can't be made, and to see why, so that a missing system package never stops it.
- REQ-002-P3-1. As the maintainer, I need values one company needs, such as a register number, added by that company's own app, so that they stay out of this app.

## Requirement Rules

- SHALL = mandatory · SHOULD = recommended · MAY = optional
- Every SHALL verifiable (test / benchmark / inspection / analysis)
- One requirement = one idea

## Terms

- **E-invoice profile**: the app's field on the customer and the sales invoice, and its setting "Default e-invoice profile", that say which e-invoice the customer accepts: EN 16931 (a ZUGFeRD PDF), XRechnung, or None (no e-invoice). EN 16931 and XRechnung name the profile the e-invoice's BT-24 claims; None is no profile.
- **Making the e-invoice**: everything from the start of the mapping until the e-invoice is kept (REQ-001-PRS-F005), during the submit.
- **Complete sales invoice**: one whose company, customer, addresses, tax templates, units of measure, modes of payment and bank account hold every stored value REQ-002-PRS-F010 reads, with a buyer reference for XRechnung, and which none of REQ-002-PRS-F011's cases and REQ-002-PRS-F016's refusals applies to.

## URS — Functional

#### REQ-002-URS-F001: The e-invoice made at submit

**Description**: The app SHALL make the e-invoice of a sales invoice when the operator submits it, once, in the invoice's e-invoice profile, and SHALL hand out that e-invoice for the invoice from then on.

**Related User Stories**: REQ-002-P1-1 | **Rationale**: What the customer received and what the books keep are the same file; made anew at each download, it would follow records changed since, such as the customer's address.

#### REQ-002-URS-F002: No submit with a failed e-invoice

**Description**: The app SHALL NOT let a sales invoice be submitted whose e-invoice can't be made or has a blocking finding, and SHALL show the reasons on the invoice (REQ-001-PRS-F004).

**Related User Stories**: REQ-002-P1-2

#### REQ-002-URS-F003: The profile the customer accepts

**Description**: The operator SHALL be able to record per customer which e-invoice profile it accepts, and to change it for one invoice.

**Related User Stories**: REQ-002-P1-1 | **Rationale**: The buyer decides what it accepts: public buyers require XRechnung, businesses must accept any e-invoice under EN 16931, and private customers need none.

#### REQ-002-URS-F004: The time of supply

**Description**: The e-invoice SHALL state only the delivery date and invoicing period held in the sales invoice's own fields, which the operator can see and change until submit.

**Related User Stories**: REQ-002-P1-3 | **Rationale**: §14(4) no. 6 UStG; ERPNext 16's sales invoice has no delivery date of its own.

#### REQ-002-URS-F005: The sales invoice mapped

**Description**: The mapping SHALL fill the seller, the buyer, the lines, VAT, the additional discount, the totals, the payment instructions and the payment terms with their Skonto from the sales invoice and its records, as REQ-001-URS-F001 allows; other terms are left to other apps (REQ-002-URS-F006).

**Related User Stories**: REQ-002-P1-1 | **Rationale**: Quality goal 1, correctness ([arc42 §1](../arc42/README.md#1-introduction-and-goals)).

#### REQ-002-URS-F006: Values added by other apps

**Description**: Other apps SHALL be able to add values to an e-invoice before it is written, without changing the app, and what they add SHALL be checked like the rest.

**Related User Stories**: REQ-002-P3-1

#### REQ-002-URS-F007: The kept e-invoice sent

**Description**: When the operator e-mails a sales invoice from ERPNext, the app SHALL select its kept e-invoice as the attachment by default, instead of a newly printed PDF.

**Related User Stories**: REQ-002-P1-1 | **Rationale**: ERPNext's e-mail dialog attaches a newly printed PDF by default, which holds no XML; the customer would get an ordinary PDF instead of the e-invoice.

## URS — Non-Functional

#### REQ-002-URS-NF001: Without the ZUGFeRD PDF

**Description**: Where the ZUGFeRD PDF can't be made, the app SHALL make the e-invoice as XML and say on the invoice why; it SHALL NOT hand out a ZUGFeRD PDF that doesn't declare PDF/A.

**Related User Stories**: REQ-002-P1-4 | **Rationale**: [ADR-001](../arc42/adr/ADR-001-a-frappe-app.md); the XML is the e-invoice, the PDF a convenience for readers without e-invoicing software.

#### REQ-002-URS-NF002: Submit within a bound

**Description**: Making the e-invoice SHALL end within a time limit; a submit that reaches it before the XML is written and checked SHALL be refused with a reason, and one that reaches it later SHALL go on as REQ-002-URS-NF001 says.

**Related User Stories**: REQ-002-P1-2 | **Rationale**: The official rules run in Saxon and may take seconds; the submit waits for them, and a web request has a time limit of its own.

#### REQ-002-URS-NF003: Outside programs run safely

**Description**: A program the app runs outside Python SHALL read only the files the app made for it, in the program's safe mode, within a time limit.

**Related User Stories**: REQ-002-P1-4 | **Rationale**: Ghostscript's interpreter has had many security holes ([ITEM-001](../backlog/item-001-invoices-in-erpnext.md#pdfa-from-erpnext)).

## PRS — Functional

#### REQ-002-PRS-F001: The e-invoice profile

**Description**: The app SHALL add a field "E-invoice profile" with the values EN 16931, XRechnung and None to the customer and to the sales invoice, and a setting "Default e-invoice profile" with the values None and EN 16931, None when the app is installed. The sales invoice's field SHALL take the customer's value when the operator chooses the customer in the form; where the customer's is empty, None for a customer of the type Individual and the setting's value for any other. A sales invoice whose field is still empty at submit, as one made before the app was installed or through the REST API, Data Import or Auto Repeat, SHALL get it by the same rule then. The operator SHALL be able to change it until the invoice is submitted. BT-24 SHALL follow the invoice's field. The app SHALL NOT choose XRechnung itself, as from a buyer reference.

**Related URS**: REQ-002-URS-F003 | **Rationale**: Every customer existing at install has an empty field; the setting lets the administrator switch e-invoices on for them once units, tax templates and bank details are set up, rather than at install, and the customer type ERPNext records keeps private customers' invoices from needing an e-invoice they don't want.

**Definition of Done**: a sales invoice for a customer with XRechnung gets XRechnung and BT-24 `urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0`, also with the setting at None; a company customer with an empty field gets None with the setting at None, and with the setting at EN 16931 gets EN 16931 and BT-24 `urn:cen.eu:en16931:2017`, also where it has a buyer reference; an individual with an empty field gets None; an invoice inserted through the REST API with the field empty gets it at submit; changing the invoice's field leaves the customer's as it was; the field is read-only once the invoice is submitted (`test_profile`, in a bench).

#### REQ-002-PRS-F002: Which sales invoices get one

**Description**: The app SHALL make an e-invoice for every sales invoice submitted with the profile EN 16931 or XRechnung, and none for one with None, for an opening invoice ("Is Opening Entry") or for a consolidated invoice ("Is Consolidated").

**Related URS**: REQ-002-URS-F001 | **Rationale**: An opening invoice carries a balance over from an earlier system, where it was invoiced; a consolidated invoice, which ERPNext's POS closing makes, books the day's POS invoices, which were handed out at the till. Neither goes to anybody.

**Definition of Done**: a sales invoice with None, an opening invoice with EN 16931 and a consolidated invoice with EN 16931 are submitted without an e-invoice and without a message about one (`test_which_invoices`, in a bench).

#### REQ-002-PRS-F003: Made at submit, or no submit

**Description**: The app SHALL make the e-invoice while the sales invoice is being submitted, before the submit completes. Where the mapping or Haflinger refuses, or the German VAT check has a blocking finding, the submit SHALL fail and the invoice stay a draft, with every refusal and the findings it carries shown (REQ-001-PRS-F004), and no e-invoice kept. The German VAT check's other findings SHALL be shown and the submit complete.

**Related URS**: REQ-002-URS-F001, REQ-002-URS-F002 | **Rationale**: Haflinger hands out the official rules' findings only with a refusal; writing an invoice that passes gives no warnings to show.

**Definition of Done**: a complete sales invoice is submitted with its e-invoice kept; an EN 16931 invoice of more than 250 EUR whose customer address has no post code fails with `BR-DE-9` from the German VAT check and stays a draft without an e-invoice; an XRechnung invoice without a buyer reference fails with `BR-DE-15`; an invoice of more than 250 EUR whose delivery date the operator cleared is submitted, with `BR-DE-TMP-32` shown (`test_submit`, in a bench).

#### REQ-002-PRS-F004: The ZUGFeRD PDF

**Description**: For the profile EN 16931, the e-invoice SHALL be a PDF/A-3 file whose pages are the sales invoice as submitted, as ERPNext prints it with its default print format, letter head and print language, and which holds the written CII byte for byte as its embedded invoice. Printing it SHALL leave the invoice as it is.

**Related URS**: REQ-002-URS-F001 | **Rationale**: [ADR-001](../arc42/adr/ADR-001-a-frappe-app.md) names how: Ghostscript converts ERPNext's PDF, and `haflinger.pdf.embed` embeds the XML. XRechnung goes out as XML, as `embed` takes only CII of the profile EN 16931.

**Definition of Done**: the ZUGFeRD PDF of a sales invoice, of one page and of several pages with a logo in its letter head, passes veraPDF as PDF/A-3 (`scripts/check-pdfa.sh`, on PDFs the test site makes); `haflinger.pdf.extract_xml` gives back the written CII byte for byte; its text is the text of ERPNext's print of the invoice, but for the characters Chromium maps twice (Assumptions); it is printed in the invoice's language and shows what a step after the check changed; an invoice that groups the lines of an item keeps its lines and can be cancelled (`test_zugferd_pdf`, `TestZugferdPdf`, in a bench with Ghostscript).

#### REQ-002-PRS-F005: Without the ZUGFeRD PDF, the XML

**Description**: Where Ghostscript is missing, printing or Ghostscript fails, the files of the conversion can't be written, Ghostscript exceeds its time limit, `haflinger.pdf.embed` refuses, the PDF is larger than the site lets a file be, or the time limit is reached after the CII is written and checked (REQ-002-PRS-NF001), the app SHALL keep the written CII as the e-invoice of an EN 16931 invoice, complete the submit, and show on the invoice that there is no ZUGFeRD PDF, naming the step and its cause. That XML stays the invoice's e-invoice.

**Related URS**: REQ-002-URS-NF001

**Definition of Done**: with Ghostscript unavailable, a sales invoice with EN 16931 is submitted with the CII kept and the message naming Ghostscript; with a Ghostscript that exits with an error, with a print format that raises, with a printed PDF `embed` refuses, without the app's files for the conversion, with a PDF over the site's file size limit, and with an `embed` that runs past the time limit, the same, each naming its step and a cause also where the error has no text or holds HTML, and leaving the messages shown before (`TestWithoutZugferdPdf`, in a bench).

#### REQ-002-PRS-F006: Ghostscript run safely

**Description**: The app SHALL run Ghostscript only on the PDF it printed for the invoice, with the PDF/A definition and colour profile the app ships, with Ghostscript's SAFER mode on, and stop it after 30 seconds or the time REQ-002-PRS-NF001 leaves, whichever is less.

**Related URS**: REQ-002-URS-NF003 | **Rationale**: One page took 60 ms (ITEM-001); 30 seconds leaves room for long invoices with images inside REQ-002-PRS-NF001's 60 seconds.

**Definition of Done**: inspection of the code shows the printed PDF, the PDF/A definition and the colour profile as Ghostscript's only inputs and SAFER mode never switched off; a Ghostscript that sleeps past the limit leads to REQ-002-PRS-F005, and with 10 seconds left of REQ-002-PRS-NF001's limit it is stopped after 10, the message naming the time limit (inspection; `TestGhostscriptLimit`, in a bench).

#### REQ-002-PRS-F007: The kept e-invoice handed out

**Description**: A submitted or cancelled sales invoice SHALL offer the operator its kept e-invoice for download, as kept (REQ-001-PRS-F005); the app SHALL NOT make it again for that.

**Related URS**: REQ-002-URS-F001

**Definition of Done**: after the customer's address changes, the download of a submitted invoice's e-invoice still gives the bytes kept at submit, without the e-invoice made again, and so does the download after the invoice is cancelled; a user who may not read the invoice gets nothing (`test_download`, in a bench).

#### REQ-002-PRS-F008: The delivery date

**Description**: The app SHALL add a field "Delivery date" to the sales invoice. Until the operator changes or clears it, it SHALL hold the latest posting date of the delivery notes its lines come from, else the invoice's posting date, as they stand at each save and at submit. The operator SHALL be able to change or clear it until submit; a date given when the invoice is inserted, as through the REST API or Data Import, counts as the operator's. A copy, an amendment or an invoice Auto Repeat makes SHALL NOT take over a date the operator set on the original. BT-72 SHALL come from this field alone; where it is empty, the e-invoice has no BT-72. The invoice's "From Date" and "To Date", where both are set, SHALL be the invoicing period (BG-14).

**Related URS**: REQ-002-URS-F004 | **Rationale**: The operator sees the date on the invoice and corrects it where the delivery was on another day; a print format may show it on the readable invoice. ERPNext moves the posting date to the day of the save unless "Edit Posting Date and Time" is ticked, so a date filled once would go stale. The field is the stored value BT-72 comes from (REQ-001-PRS-F001); what fills it is this requirement's derivation.

**Definition of Done**: an invoice created from delivery notes of 3 and 5 November has 5 November; one created without has its posting date, and a draft of 28 November submitted on 2 December gives BT-72 2 December; one changed to 3 November gives BT-72 3 November, and its copy has its own posting date; one cleared gives no BT-72; "From Date" and "To Date" give BG-14, "From Date" alone none (`test_delivery_date`, in a bench).

#### REQ-002-PRS-F009: The buyer reference

**Description**: The app SHALL add a field "Buyer reference" to the customer and to the sales invoice; the invoice's field SHALL take the customer's value when the operator chooses the customer in the form, and when the invoice is inserted with it empty; the operator SHALL be able to change it until submit, and BT-10 SHALL come from it.

**Related URS**: REQ-002-URS-F005 | **Rationale**: For a public buyer it holds the Leitweg-ID, which may differ per office or order. That XRechnung requires it is KoSIT's rule `BR-DE-15`, which Haflinger runs; the app doesn't check it again.

**Definition of Done**: the customer's buyer reference reaches BT-10; one changed on the invoice reaches BT-10 and leaves the customer's as it was; the field is read-only once the invoice is submitted (`test_buyer_reference`, in a bench).

#### REQ-002-PRS-F010: The mapping

**Description**: The mapping SHALL fill these business terms from these stored values and derivations, each as REQ-001-PRS-F001 and REQ-001-PRS-NF001 say, and no other term apart from what other apps add (REQ-002-PRS-F013):

| Business terms | From |
| :- | :- |
| BT-1, BT-2 | The invoice's name, its posting date |
| BT-3 | `380`; `381` for a return ("Is Return (Credit Note)") |
| BT-5; BT-6, BT-111 | The invoice's currency; where it isn't the company's currency, the company's currency and the invoice's taxes in it |
| BT-9, BT-20 | The due date; the descriptions of the payment schedule's terms, then the Skonto of REQ-002-PRS-F016 |
| BT-10, BT-13 | REQ-002-PRS-F009; the customer's purchase order |
| BT-23 | For XRechnung, the fixed code `urn:fdc:peppol.eu:2017:poacc:billing:01:1.0` |
| BT-24 | REQ-002-PRS-F001 |
| BT-25, BT-26 | For a return, the invoice it returns against, and that invoice's posting date |
| BG-4, BG-5 (seller) | The company's name; the invoice's company tax ID as BT-31 where it is a VAT identifier (REQ-001-PRS-F010), else as BT-32; the company address the invoice names (REQ-001-PRS-F011) |
| BT-34 | The company's e-mail, with scheme `EM` |
| BG-6 (seller contact) | The invoice's "Company Contact Person": its full name (BT-41), phone (BT-42) and e-mail (BT-43); where none is set, the full name of the user who submits, or the company's name where that is the Administrator, and the company's phone and e-mail |
| BG-7, BG-8 (buyer) | The invoice's customer name; its tax ID as BT-48 where it is a VAT identifier (REQ-001-PRS-F010); the customer address it names (REQ-001-PRS-F011) |
| BT-49 | The invoice's contact e-mail, else the customer's e-mail, with scheme `EM` |
| BT-72, BG-14 | REQ-002-PRS-F008 |
| BG-15 | The shipping address the invoice names, where it isn't the customer address; for an invoice with VAT category `K` and no other shipping address, the customer address (REQ-001-PRS-F011) |
| BT-81 | REQ-001-PRS-F002, from the mode of payment REQ-002-PRS-F014 names |
| BT-84, BT-86 | For the means codes `30` and `58`: the IBAN (REQ-001-PRS-F010) of the bank account ERPNext itself proposes for the customer, the customer's "Company Bank Account" where it is the company's and isn't disabled, else the company's default bank account that isn't disabled; and its bank's SWIFT number |
| BG-25 (lines) | Per line: its row number (BT-126), quantity and unit (BT-129, BT-130), amount and rate, before the additional discount (BT-131, BT-146), item name (BT-153), description as plain text, its HTML tags removed, entities decoded and paragraphs and line breaks kept as line breaks (BT-154), item code (BT-155), VAT category (REQ-001-PRS-F003) and rate (BT-151, BT-152), the rate as the sum of the rates of the invoice's tax rows as they apply to the line, its item tax template's included |
| BG-20 | Per VAT category and rate whose lines ERPNext's additional discount reduced, one allowance: the sum of those lines' amounts less their net amounts (BT-92), the reason code `95` (BT-98), the lines' category and rate (BT-95, BT-96) |
| BG-22 | BT-106 the sum of the lines' amounts; BT-107 the sum of the allowances; BT-109 the net total; BT-110 the total taxes; BT-112 the grand total; BT-113 the advances allocated, the sum of the allocated amounts of the invoice's advances, in the invoice's currency: as stored where the customer's receivable account is in that currency, else divided by the invoice's exchange rate and rounded half up to the grand total's precision; with "Include Payment (POS)", plus the paid amount less the change amount, which ERPNext keeps in the invoice's currency; BT-114 the rounding adjustment; BT-115 as BT-112 less BT-113 plus BT-114. BT-107, BT-113 and BT-114 are left empty where they are zero |
| BG-23 | Per VAT category and rate: the sum of the lines' net amounts (BT-116); the rate (BT-119) as on the lines; BT-116 times BT-119 ÷ 100, rounded half up at the currency's precision (BT-117), the group with the largest BT-116 among those whose rate isn't zero taking the difference to ERPNext's total taxes; the exemption reason of REQ-001-PRS-F003 (BT-120, BT-121) |

For a return, which ERPNext stores with negative quantities and amounts, the mapping SHALL reverse the signs of quantities and amounts, and of no rate or price, as a credit note states them positive. A line whose rate is negative, such as a discount entered as a line, SHALL be stated with its price positive and its quantity's sign reversed, its amount as it is, as an item price can't be negative (CEN's `BR-27`). The mapping SHALL stop with a refusal naming them where the lines of one VAT category and rate have different exemption reasons, where ERPNext's total taxes differ from the groups' BT-117 and no group's rate is above zero, and where an advance is in another currency than the invoice and the exchange rate is zero.

**Related URS**: REQ-002-URS-F005 | **Rationale**: The allowances are what ERPNext took off the lines, whether it applies the additional discount to the net or the grand total, so their sum is BT-107 and the totals add up. A company with a tax number and no VAT identifier needs a register number or another seller identifier (CEN's `BR-CO-26`), which another app adds (REQ-002-PRS-F013). A scheduled job, such as Auto Repeat's "Submit on Creation" or a subscription, submits as the Administrator, whose name means nothing to the customer; an operator who wants a person named sets the "Company Contact Person", which Auto Repeat copies to each invoice it makes. ERPNext books the allocated amounts of the advances; its "Total Advance" is summed before it allocates them as it validates the invoice, so on an invoice submitted in one step, as through the REST API, it falls short of them.

**Definition of Done**:

- For each row, a test sets the stored values and finds them in the model, and with them empty, the terms empty (REQ-001-PRS-F001).
- A return of two lines gives a credit note with positive quantities and amounts and its rates unchanged, naming the returned invoice.
- An additional discount on lines of 19 % and 7 %, once on the net total and once on the grand total, gives one allowance per rate whose sum is BT-107, and totals that add up.
- A company tax ID `DE 123 456 789` gives BT-31 `DE123456789` and `12/345/67890` BT-32; a customer tax ID `12/345/67890` gives no BT-48.
- An invoice with a "Company Contact Person" gives that contact as BG-6; one without gives the submitting user, and the company's name where the Administrator submits.
- An intra-community supply (`K`) without a shipping address gives the customer address as BG-15.
- An invoice with lines at 19 % whose taxes round one cent away from BT-116 × 19 % gives BT-117 so that BT-110 is ERPNext's total taxes. Where the largest group is exempt, the largest group with a rate takes the cent, and the exempt group's BT-117 stays zero.
- A line of quantity 1 at −10.00 gives BT-129 −1 and BT-146 10.00, and BT-131 −10.00.
- An invoice without an additional discount, advance or rounding adjustment gives no BT-107, BT-113 or BT-114.
- An invoice whose advances allocate 100.00 gives BT-113 100.00, also where its "Total Advance" is 0.00.
- A line description `<p>Repair &amp; service</p><p>Heater</p>` gives `Repair & service` and `Heater` on two lines.
- A foreign-currency invoice with an advance gives BT-113 and BT-115 in the invoice's currency; a POS invoice paid in cash with change gives BT-113 the amount paid less the change (`test_mapping`).

#### REQ-002-PRS-F011: Cases refused

**Description**: The mapping SHALL stop with a refusal that names the field or row for a sales invoice that is a debit note ("Is Rate Adjustment Entry (Debit Note)"), has a tax row whose type isn't "On Net Total" or whose tax is included in the basic rate, has a cash or non-trade discount ("Is Cash or Non Trade Discount"), has a write-off amount, has a negative additional discount, or has a line whose VAT category is `O` (not subject to VAT).

**Related URS**: REQ-002-URS-F002, REQ-002-URS-F005 | **Rationale**: For each, the e-invoice would state totals or a type the official rules reject or the books don't hold: a debit note has no type of its own here; a tax included in the rate or a cash discount changes the grand total apart from the lines; a write-off makes the amount due differ from the totals; a negative additional discount adds to the lines, a charge that the discount's allowances can't state; `O` forbids the VAT identifiers the mapping always writes (CEN's `BR-O-02`), and an invoice not subject to VAT is rare among the companies the app serves.

**Definition of Done**: the mapping refuses one invoice per case, naming its field or row (`test_mapping`); one invoice per case fails at submit with that refusal and stays a draft (`test_refused_cases`, in a bench).

#### REQ-002-PRS-F012: Common invoices written

**Description**: For a complete sales invoice of each of these kinds, making the e-invoice SHALL end without a refusal or blocking finding, in both profiles: a single VAT rate; several VAT categories and rates; a return; a foreign currency; the additional discount on the net total and on the grand total; a rounding adjustment; an advance allocated; a payment included (POS); an intra-community supply (`K`); Skonto.

**Related URS**: REQ-002-URS-F005 | **Rationale**: Haflinger refuses an invalid invoice itself; what the app answers for is that ordinary invoices aren't refused.

**Definition of Done**: one test per kind makes the e-invoice in both profiles, with no refusal: `write_cii` writes it, which it does only where the official rules find nothing blocking, and `check_german_vat` finds no blocking finding in it (`TestGather`, in a bench).

#### REQ-002-PRS-F013: Values added by other apps

**Description**: Before the model is written, the app SHALL call each function other apps list under the hook `haflinger_saddle_before_write`, in the order the apps are installed, with the sales invoice and the model, and write the model the last one returns; what they add or change is written, checked and kept like the rest (REQ-002-PRS-F003). A function that raises SHALL fail the submit with its message.

**Related URS**: REQ-002-URS-F006 | **Rationale**: REQ-001-PRS-F001 leaves the values a function sets to its app.

**Definition of Done**: a test app's function adds the register number (BT-30) and finds it in the e-invoice; two functions run in install order, the second seeing the first's result; one that adds an electronic address with an unknown scheme fails the submit with the finding; one that raises fails the submit with its message (`test_hook`, in a bench).

#### REQ-002-PRS-F014: The mode of payment

**Description**: The app SHALL have a setting "Default mode of payment". The mode of payment of an e-invoice (REQ-002-PRS-F010, BT-81) SHALL be the one the rows of the invoice's payment schedule name, where they name one; with "Include Payment (POS)", the one its payments rows with an amount name; else the setting's. Rows that name different modes SHALL stop the mapping with a refusal naming them.

**Related URS**: REQ-002-URS-F005 | **Rationale**: XRechnung requires payment instructions (`BR-DE-1`), and ERPNext leaves the mode empty in a payment schedule made without a template's mode and clears the schedule of a return; a POS invoice lists each mode of its POS profile, those not used at zero; an e-invoice holds one payment means.

**Definition of Done**: a schedule with "Bank transfer" gives its code; a POS invoice paid by "Cash", with a row of "Credit Card" at zero, gives Cash's code; a return, with no schedule, gives the setting's; two rows with different modes get the refusal; with neither, an XRechnung invoice fails with `BR-DE-1` (`test_mode_of_payment`, in a bench).

#### REQ-002-PRS-F015: The e-mail dialog

**Description**: For a submitted sales invoice with a kept e-invoice, ERPNext's e-mail dialog, other than for a reply, SHALL have the kept e-invoice selected as an attachment, and the newly printed PDF not selected where the kept e-invoice is a ZUGFeRD PDF; the operator MAY change both. The app SHALL check the kept e-invoice as it hands it out (REQ-001-PRS-F007) when the invoice's form loads, select none that is gone, and send it under the name it was kept with.

**Related URS**: REQ-002-URS-F007

**Definition of Done**: for a submitted invoice with EN 16931, the form is given its ZUGFeRD PDF for the e-mail dialog to select and the print not to, and the e-mail sent with that selection, also by an Accounts User, holds the kept bytes under the kept name; for an XRechnung invoice, the XML and the print; for an invoice without an e-invoice, a draft and a cancelled one, nothing, so the dialog is as ERPNext has it; a kept e-invoice changed on disk is reported, and one gone is reported and not given; a user who may not read the invoice gets nothing (`TestEmailDialog`, in a bench); the form script asks for the selection as the form loads and makes the dialog select it where the kept e-invoice is among its files, other than for a reply, and only then leaves the print unselected (inspection).

#### REQ-002-PRS-F016: Skonto stated

**Description**: For the row of the sales invoice's payment schedule that grants a discount for early payment, the mapping SHALL add to BT-20 the line of XRechnung's form for Skonto that Haflinger writes (HAFL-REQ-001-PRS-F008), in both profiles: the days from the invoice's posting date to the row's discount date, the row's discount as the percentage, and the grand total (BT-112) as the base amount where it isn't the amount due (BT-115); where nothing is due, it SHALL add no such line. It SHALL stop with a refusal naming the payment schedule where it has more than one row and one of them grants a discount; else naming the row where the discount is an amount rather than a percentage, has no discount date or one before the posting date, or has more than two decimal places; and naming the grand total where it is the base amount and has more than two decimal places.

**Related URS**: REQ-002-URS-F005 | **Rationale**: XRechnung states Skonto only in this form, which KoSIT's `BR-DE-18` checks; the form is Haflinger's, the values are ERPNext's. ERPNext stores the discount date it derives from the payment term, after the invoice date or after the end of its month, so the days from the invoice date state either. ERPNext takes a row's discount off a payment made from the invoice by its discount date as a percentage of the grand total, also where part of it was paid in advance or it was rounded, which the base amount states, so that the customer's payment settles the invoice; it takes none where nothing is owed; of a schedule of several rows it takes the discount of each row still in time, which XRechnung's form can't state. XRechnung has no form for a discount as an amount, and turning one into a percentage would round it. Dropping Skonto silently is a known bug of European e-Invoice ([ITEM-001](../backlog/item-001-invoices-in-erpnext.md)).

**Definition of Done**: a row granting 2 % until 10 days after the posting date gives BT-20 its term's description, then `#SKONTO#TAGE=10#PROZENT=2.00#`; a discount valid until 10 days after the end of the invoice month gives the days to that date; with an advance allocated, and with a rounding adjustment, it gives that line with the grand total as `BASISBETRAG`; with an advance of the whole grand total, no such line; a schedule of two rows of 50 %, the first granting 3 %, gets the refusal naming the payment schedule; in a currency of three decimal places, an advance allocated gets the refusal naming the grand total; a row granting an amount, one without a discount date, one with a discount date before the posting date and one granting 2.125 % each get the refusal naming the row; a schedule without a discount gives no such line (`test_mapping`).

## PRS — Non-Functional

#### REQ-002-PRS-NF001: Time limit

**Description**: Making the e-invoice SHALL end within 60 seconds in all, the app's work before the submit is written and after counted together: each of Haflinger's calls SHALL get the time that remains, and Ghostscript as REQ-002-PRS-F006 says. Where the limit is reached before the CII is written and checked, the submit SHALL fail with a reason that names the time limit; after, REQ-002-PRS-F005 applies, and a ZUGFeRD PDF finished after the limit SHALL NOT be used.

**Related URS**: REQ-002-URS-NF002 | **Rationale**: Below the 120 seconds a Frappe bench gives a web request by default, so that the operator gets the reason rather than a timeout page; an EN 16931 invoice runs the official rules three times (`write_cii`, the German VAT check, `embed`).

**Definition of Done**: with the limit lowered to a fraction of a second in a test, the submit fails with the reason naming the time limit and the invoice stays a draft; with the limit reached while `embed` runs, the submit completes with the CII kept and the message of REQ-002-PRS-F005; with the e-invoice made again after a later step changed the invoice, the ZUGFeRD PDF gets only what both attempts left (`TestTimeLimit`, `test_an_embed_past_the_time_limit`, `test_one_time_limit_for_the_whole_submit`, in a bench).

## Acceptance Criteria

- A sales invoice with EN 16931 or XRechnung is submitted only with its e-invoice made and kept; with None, or as an opening or consolidated invoice, without one.
- The profile comes from the customer, else from its type and the app's setting, None when installed, also for an invoice that reaches submit with none; it can be changed for one invoice; the app never picks XRechnung itself.
- A refusal or a blocking finding stops the submit, with the reasons on the invoice; the German VAT check's other findings are shown and don't stop it.
- The delivery date is the invoice's own field, which the operator sees and can change; a cleared one is shown as missing, not filled in.
- Where the ZUGFeRD PDF can't be made, the XML is the e-invoice and the invoice says why; no PDF that doesn't declare PDF/A goes out as ZUGFeRD.
- Every row of the mapping is filled from its stored value or derivation, Skonto is stated in XRechnung's form, returns become credit notes, the cases ERPNext can't state are refused by name, and the common kinds of invoice are written without a refusal or blocking finding.
- The download, and ERPNext's e-mail dialog, give the kept e-invoice, not a new one.
- Other apps add values through the hook, checked like the rest.
- Making the e-invoice ends within 60 seconds; past it, the submit fails with that reason before the XML is written and checked, and goes on with the XML after.

## Assumptions

- The addresses are taken as their records stand at submit, and kept so in the e-invoice. The readable PDF prints the address text the invoice holds, which ERPNext copied when the address was chosen; should the record change in between, the two differ, as they do in ERPNext's own print.
- A submit outside the form, through the REST API, Auto Repeat or Data Import, fails the same way, with the reasons in the error the submit raises.
- The companies the app serves state VAT as a percentage of the net total, excluded from the rate, and invoice shipping and other charges as lines.
- XRechnung doesn't say from which date Skonto's days count; the app counts them from the invoice date (BT-2), as German payment terms commonly do.
- The platforms public buyers receive XRechnung on accept the buyer's e-mail as its electronic address (BT-49); a buyer that requires another, such as its Leitweg-ID under scheme `0204`, gets it through the hook (REQ-002-PRS-F013).
- A small business without a VAT identifier, which needn't issue e-invoices, sets its customers to None or adds a seller identifier through the hook.
- Haflinger's `timeout` arguments bound each of its calls, so that REQ-002-PRS-NF001 holds. Printing isn't bound by the app: Frappe's Chromium generator waits up to 60 seconds for the page and 30 for the PDF by its own limits, which on a hung printer can take the submit past the web request's 120 seconds.
- A buyer in a country without post codes fails KoSIT's `BR-DE-9` from the German VAT check (HAFL-REQ-002-PRS-F015), so its invoices above 250 EUR can't be made as e-invoices. A buyer abroad isn't owed an e-invoice under German law; its customer gets the profile None, and the user guide says so.
- XRechnung requires the card of a card payment (BG-18) and the mandate of a direct debit (BG-19), which ERPNext doesn't hold, so a sales invoice whose mode of payment has the code of either fails as XRechnung with the official rules' finding. Such payments are rare where XRechnung is required: a public buyer pays by credit transfer; a customer who pays by card at the counter gets EN 16931.
- Chromium before version 139 maps a character that the font draws as a variant, such as Inter's hyphen, colon and brackets between capitals or digits, twice in the PDF's text: first to no character, then to itself. Ghostscript keeps the first, so the ZUGFeRD PDF shows such characters but leaves them out of the text that copying and search read; the embedded XML is untouched. Measured on 2026-12-04 with Chromium 133, which Frappe installs by default; with Chromium 158 the text is whole. Version 139 is the first whose PDF writer (Skia's `SkPDFMakeToUnicodeCmap.cpp`) maps such a character once, as read in its source on 2026-12-04. A bench chooses its Chromium with `chromium_version` or `chromium_path` in `common_site_config.json`.
- At run time, `embed`'s check that the PDF declares PDF/A stands behind REQ-002-URS-NF001; that it is PDF/A is shown by veraPDF in the tests (REQ-002-PRS-F004).

## Open Questions

None at present.
