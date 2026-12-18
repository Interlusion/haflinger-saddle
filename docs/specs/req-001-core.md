# REQ-001: Haflinger Saddle Core — Requirement Specification

| Meta | Value |
| :- | :- |
| **Status** | Draft |
| **Version** | 0.1 |
| **Date** | 2026-12-16 |
| **Author** | loxy (drafted with Claude) |

## Intended Use

Haflinger Saddle is a Frappe app that brings e-invoicing into ERPNext. It turns sales invoices into XRechnung or ZUGFeRD e-invoices, and incoming e-invoices into purchase invoice drafts, through the model of Haflinger, the library that holds the formats and the official rules.

This base spec holds what both directions share: the personas, stories and terms, how values and codes pass between ERPNext and the model, how Haflinger's refusals and findings are shown, how the e-invoice is kept, permissions, and installation. Outgoing invoices (REQ-002) and incoming invoices (REQ-003) build on it; the [specs index](README.md) says what goes where.

Out of scope: the formats, the official rules and the ZUGFeRD PDF's embedding (Haflinger, HAFL-ADR-001); sending and receiving through Peppol (a certified provider); bookkeeping decisions, which a person makes in ERPNext.

Key constraints: a Frappe app in the bench with nothing else to host ([ADR-001](../arc42/adr/ADR-001-a-frappe-app.md)); ERPNext 16, Frappe 16 and the mapping in plain Python ([ADR-002](../arc42/adr/ADR-002-toolchain.md)); Haflinger's public interface only (HAFL-ADR-012); GPL-3.0 (HAFL-ADR-009).

## Personas

### REQ-001-P1. The operator

- **Role**: Runs a company's books in ERPNext: sends invoices to customers, enters invoices from suppliers.
- **Expectations**: E-invoices from the documents as they stand in ERPNext, without leaving it.
- **Pain points**: Messages in the language of the formats (`BR-CO-15`, `BT-112`) that don't say which field in ERPNext to fix.
- **Underlying fear**: An amount, party or date changed on the way, so that the e-invoice says something the books don't.

### REQ-001-P2. The administrator

- **Role**: Installs and updates the bench, sets up users and their rights.
- **Expectations**: One app to install like any other, rights as ERPNext already grants them.
- **Pain points**: An app that needs a service of its own, or leaves ERPNext broken when it is removed.
- **Underlying fear**: E-invoices, with the customers' data in them, open to users who couldn't see the invoice itself.

### REQ-001-P3. The maintainer

- **Role**: Keeps the app current with ERPNext and Haflinger. Usually an agent, reviewed by a person.
- **Expectations**: Each value in an e-invoice traceable to the field it came from.
- **Pain points**: Codes and rules buried in the code, found only by reading it.
- **Underlying fear**: A value the app made up, which no test notices because it looks plausible.

## User Stories

- REQ-001-P1-1. As the operator, I need the e-invoice to carry exactly the values of the ERPNext document, so that it says what my books say.
- REQ-001-P1-2. As the operator, I need each problem shown on the document with the field it concerns, so that I can fix it without knowing the formats.
- REQ-001-P1-3. As the operator, I need each e-invoice I send or receive kept unchanged with its document, so that I can show it to a tax auditor.
- REQ-001-P1-4. As the operator, I need to know when an invoice lacks what German VAT law requires of it, so that I neither send such an invoice nor deduct input VAT from one unknowingly.
- REQ-001-P1-5. As the operator, I need the app's fields, buttons and messages in the language I work in ERPNext, so that I don't switch between ERPNext's German and the app's English.
- REQ-001-P2-1. As the administrator, I need the app to install and uninstall like any other app, and to follow the rights ERPNext grants, so that it adds no work and no exposure.
- REQ-001-P3-1. As the maintainer, I need codes set up in ERPNext's records rather than in the code, and the source of every value known, so that a wrong value can be traced to the field it came from.

## Requirement Rules

- SHALL = mandatory · SHOULD = recommended · MAY = optional
- Every SHALL verifiable (test / benchmark / inspection / analysis)
- One requirement = one idea
- The requirements of this spec apply to every spec listed in the [index](README.md). Another spec may tighten them but never loosen them; an exception is made only here, by naming the exception and the spec it applies to.

## Terms

General vocabulary (EN 16931, CIUS, XRechnung, ZUGFeRD, Leitweg-ID …): Haflinger's [E-Invoicing 101](https://github.com/Interlusion/haflinger/blob/main/docs/guides/e-invoicing-101.md). Business term, model and finding are used as HAFL-REQ-001 defines them.

- **E-invoice**: the invoice as XML (CII, or UBL as received), or as a ZUGFeRD PDF with the XML embedded, that the app hands out for a sales invoice or receives for a purchase invoice. The readable PDF ERPNext prints is not an e-invoice.
- **Stored value**: a value ERPNext has saved, on the document or on a record it links to (company, customer, supplier, address, item, tax template, unit of measure, mode of payment), or a code linked to such a record in a code list. A value the app computes is not a stored value.
- **Code list**: one of the lists of codes the European Commission publishes for EN 16931, imported into ERPNext 16's Code List and known there by its canonical URI: `urn:cef.eu:names:identifier:Unit` (units), `urn:cef.eu:names:identifier:5305` (VAT categories), `urn:cef.eu:names:identifier:VATEX` (exemption reasons), `urn:cef.eu:names:identifier:Payment` (payment means). Each of its codes (Common Code) is linked to the ERPNext records it applies to. Where ERPNext holds several versions of a list, a record's codes are those of the latest version that links the record, and a code belongs to the records whose code it is by that rule.
- **Refusal**: an error with a reason that Haflinger (as HAFL-REQ-001 defines it) or the app gives instead of a result.
- **Mapping**: the app's rules that fill the model's business terms from stored values, and stored values from the model.
- **Precision**: the number of decimal places ERPNext keeps for a field, taken from the field's own setting or from the system's settings for currency and other numbers.
- **Blocking finding**: a finding Haflinger flags `fatal` or `error`. A `warning` or `information` doesn't block.

## URS — Functional

#### REQ-001-URS-F001: Values from what ERPNext stores

**Description**: The mapping SHALL fill a business term only from a stored value or by a derivation that the spec owning the term names. A term with neither SHALL be left empty, never filled with a default or a guess.

**Related User Stories**: REQ-001-P1-1, REQ-001-P3-1 | **Rationale**: Quality goal 1, correctness ([arc42 §1](../arc42/README.md#1-introduction-and-goals)); Haflinger's official rules decide whether an empty term is acceptable.

#### REQ-001-URS-F002: Codes from ERPNext's records

**Description**: The codes an e-invoice carries for currency, country, unit, VAT category and payment means SHALL come from ERPNext's records or from what the operator assigned to them, and SHALL NOT be inferred from other values.

**Related User Stories**: REQ-001-P3-1 | **Rationale**: A VAT rate of 0 % may be zero-rated, exempt, reverse charge, intra-community or an export; only the operator knows which.

#### REQ-001-URS-F003: Problems shown in ERPNext's terms

**Description**: The app SHALL show the operator each refusal, Haflinger's and its own, and each of Haflinger's findings on the ERPNext document concerned, with the ERPNext field concerned where the mapping knows that field.

**Related User Stories**: REQ-001-P1-2

#### REQ-001-URS-F004: The e-invoice kept with its document

**Description**: The app SHALL keep every e-invoice it hands out or receives with its ERPNext document, unchanged.

**Related User Stories**: REQ-001-P1-3 | **Rationale**: GoBD requires the original of an e-invoice, the XML, to be kept unchanged and readable for the retention period.

#### REQ-001-URS-F005: Checked under German VAT law

**Description**: Where German invoicing law governs an invoice, outgoing or incoming, the app SHALL check the invoice for what §14(4) UStG requires beyond the official rules, and show what is missing.

**Related User Stories**: REQ-001-P1-4 | **Rationale**: The official rules for an invoice between businesses don't check the time of supply or the parties' city and post code; input VAT is deductible only from an invoice that meets §14 UStG (§15).

## URS — Non-Functional

#### REQ-001-URS-NF001: Exact numbers

**Description**: A number SHALL pass between ERPNext and the model with the value and decimal places ERPNext keeps for it, neither rounded nor extended on the way. A value ERPNext can't keep as it is SHALL be reported.

**Related User Stories**: REQ-001-P1-1 | **Rationale**: ERPNext hands numbers to Python as floats; `0.1` as a float is not `0.1` as a decimal.

#### REQ-001-URS-NF002: ERPNext's permissions

**Description**: The app SHALL let a user do with an e-invoice only what ERPNext lets that user do with its document.

**Related User Stories**: REQ-001-P2-1

#### REQ-001-URS-NF003: Installed like any app

**Description**: The app SHALL install into and uninstall from an ERPNext site like any other Frappe app, and uninstalling SHALL leave ERPNext's documents working.

**Related User Stories**: REQ-001-P2-1 | **Rationale**: [ADR-001](../arc42/adr/ADR-001-a-frappe-app.md).

#### REQ-001-URS-NF004: The app's texts in the user's language

**Description**: The app's own texts, such as its labels, buttons, field descriptions and messages, SHALL be shown in the user's language, as ERPNext's are, where the app has that language; the app SHALL have German.

**Related User Stories**: REQ-001-P1-5 | **Rationale**: The companies the app serves work in ERPNext's German; English texts among German ones slow the operator down and are misread. What an e-invoice states, and the texts of the official rules, aren't the app's texts.

## PRS — Functional

#### REQ-001-PRS-F001: Stored values only

**Description**: Each business term the mapping fills SHALL come either from a stored value, unchanged except by REQ-001-PRS-F002, REQ-001-PRS-F010 and REQ-001-PRS-NF001, or from a derivation that the spec owning the term names together with its inputs. A term with neither SHALL be left empty. A number ERPNext keeps as zero is a stored value; the owning spec says where a zero leaves the term empty. The same holds in the other direction: a stored value the mapping sets from the model SHALL come from a business term or from a derivation named in the same way. Exception, for REQ-002: this requirement doesn't cover a term another app sets through REQ-002-PRS-F013; that app answers for it.

**Related URS**: REQ-001-URS-F001

**Definition of Done**:

- For each business term the mapping fills, a test sets its stored value or the inputs of its derivation and finds them in the model; with the stored value empty, the term is empty (tests, in REQ-002 and REQ-003 for their terms).
- No business term is filled from a constant, apart from codes a spec names as fixed for the app, such as BT-24's profile (inspection).

#### REQ-001-PRS-F002: Codes

**Description**:

- **Codes**: The mapping SHALL take these codes from these records, in each direction a spec maps the term:

| Code | Business terms | Taken from |
| :- | :- | :- |
| Currency, ISO 4217 | BT-5, BT-6 | The currency's name in ERPNext, which is its ISO code |
| Country, ISO 3166-1 alpha-2 | BT-40, BT-55, BT-80 | The country's code in ERPNext, in capital letters |
| Unit, UN/ECE Recommendation 20 or 21 | BT-130 | The code linked to the unit of measure in the code list of units; for a unit of measure that no code links, its own Common Code field, where the list holds that code and no unit of measure is linked to it |
| VAT category, UNTDID 5305 | BT-95, BT-102, BT-118, BT-151 | REQ-001-PRS-F003 |
| Payment means, UNTDID 4461 | BT-81 | The code linked to the mode of payment in the code list of payment means |

- **Refusal**: A record without its code SHALL stop the mapping with a refusal naming the record (unit of measure "Kiste" has no code in the list of units nor in its Common Code field) and, where its own field holds a code that the list doesn't, that code too; and so SHALL a record with several codes in the list, naming the record and its codes.
- **Report**: Where a code from the model, compared exactly, is the code of no enabled record, or of several enabled records, the mapping SHALL report it, naming the code; what happens next is for the owning spec to say.

**Related URS**: REQ-001-URS-F002 | **Rationale**: The code lists are ERPNext's own mechanism: the operator picks a code from the official list rather than typing it, and a company that has set up European e-Invoice, which also reads its codes from these lists, already has its codes in place. ERPNext fills the unit of measure's own Common Code field for its standard units, such as `C62` for Nos and `HUR` for Hour, so that outgoing invoices need no setup for them. ERPNext gives `C62` to both Nos and Unit, though, so an incoming `C62` belongs to both, and the intake asks which one for each line whose item doesn't settle it (REQ-003-PRS-F027), until `C62` is linked in the code list of units to one of them; but a few of its codes, such as `BX` for Box, aren't in the list, and an XRechnung invoice would only be warned about them (`BR-CL-23`). A code linked in the list wins, for the unit and for the code, so that a company that links its codes keeps them in one place.

**Definition of Done**:

- Codes: tests map each code in each direction a spec maps it, for a record that has it
- Refusal: a unit of measure without a code gets the refusal naming it
- Refusal: a unit of measure linked to two codes gets the refusal naming it and both codes (`test_a_unit_of_measure_linked_to_two_codes_is_refused_naming_them`)
- Codes: a unit of measure whose code is only in its own Common Code field gets that code, both ways
- Codes: a unit of measure linked to a code keeps the linked one beside another in its own field
- Refusal: a code in the own field that the list doesn't hold is refused, naming it
- Codes: a code linked to one unit of measure isn't carried by another's own field
- Report: a unit code from the model is reported, naming the code, where two units of measure carry it
- Report: a unit code from the model is reported, naming the code, where none carries it
- Report: a unit code from the model is reported, naming the code, where it is in small letters
- Report: a unit code from the model is reported, naming the code, where only a disabled unit of measure carries it
- Report: a unit code from the model is reported, naming the code, where an older version of the list links it to a unit of measure whose code is now another

(tests)

#### REQ-001-PRS-F003: VAT category from the tax setup

**Description**:

- **Link**: A System Manager, the only role ERPNext lets edit a Common Code, SHALL be able to link to each sales and purchase taxes and charges template and each item tax template a VAT category code from the code list of VAT categories and, where the category requires one, an exemption reason code from the code list of exemption reasons (BT-121, with its name in the list as BT-120, unless the invoice states its own text, REQ-002-PRS-F010).
- **Category**: A line's VAT category (BT-151) SHALL come from its item tax template where one of that template's tax accounts is among the invoice's tax rows, as ERPNext then charges the template's rate, or where the invoice has no taxes and charges template; else from the invoice's taxes and charges template. The categories of the VAT breakdown (BT-118) and of an allowance (BT-95) SHALL come from the same setup; an outgoing invoice states no charge (BT-102).
- **Refusal**: A template without a category, and a line with no item tax template on an invoice with no taxes and charges template, SHALL stop the mapping with a refusal naming the template or the invoice's taxes field.
- **Rate**: The rate SHALL NOT decide the category.

**Related URS**: REQ-001-URS-F002

**Definition of Done**:

- Link, Category: tests with templates linked to categories `S`, `Z`, `E`, `AE` and `K` map each line to its template's category, with the exemption reason where one is assigned
- Link: a System Manager links a VAT category and an exemption reason to a template, and an Accounts Manager may not (`test_a_system_manager_links_a_category_to_a_template`)
- Link: an exemption reason linked to a template gives its code and its name in the list (BT-121, BT-120) (`test_the_exemption_reason_comes_with_its_name_where_one_is_assigned`, `test_an_exemption_reason_reaches_its_group`)
- Link: an invoice's own exemption text replaces the name in the list, as REQ-002-PRS-F010 says (`test_the_invoices_own_exemption_text_is_its_groups_exemption_reason`)
- Rate: two templates of 0 % with different categories give different categories
- Category: a line at 19 % by its item tax template on an invoice whose tax rows hold none of that template's accounts, as an intra-community supply under a template without rows, takes the invoice template's category, and on an invoice without a taxes and charges template its item tax template's (`test_an_item_tax_template_the_invoice_doesnt_apply`)
- Category: an invoice whose lines take `S` and `E` from their item tax templates has VAT breakdown groups (BT-118) of `S` and of `E` (`test_an_invoice_of_two_categories`)
- Category: an additional discount on lines of `S` gives their allowance at 19 % the category `S` (BT-95) (`test_the_additional_discount_gives_one_allowance_per_rate`)
- Refusal: a template without a category gets the refusal naming it
- Refusal: a line without an item tax template on an invoice without a taxes and charges template gets the refusal naming that field and the line's row (`test_a_line_without_a_template_on_an_invoice_without_one_is_refused`)

(tests)

#### REQ-001-PRS-F004: Problems on the document

**Description**:

- **Shown**: The app SHALL show each refusal, Haflinger's and its own, and each of Haflinger's findings on the form of the ERPNext document concerned (for an incoming e-invoice, the intake of REQ-003) as a message holding the rule ID or business term, the finding's severity, Haflinger's text and, for an outgoing invoice, where the mapping knows them, the label of the ERPNext field and, for a line, the row number; for an incoming e-invoice, the business terms Haflinger names, the labels of the draft's fields that may hold each, where one does, and the finding's location in the e-invoice.
- **Field**: The mapping knows the field's label and the row for its own refusals. For a finding of Haflinger's, it knows them from the business terms Haflinger names the finding as concerning (HAFL-REQ-002-PRS-F016), where the mapping filled one of those terms from a field; where a term is empty because ERPNext proposes no record for it, as no bank account, the message SHALL name where ERPNext looks for one.
- **Separate**: The app SHALL show the findings of Haflinger's German VAT check separately from those of the official rules, as on an XRechnung invoice both report the same KoSIT rules.
- **Summary**: Haflinger's summary of a refusal, in English, SHALL be shown only where no findings follow, as they name the same rules.
- **Traceback**: The app SHALL NOT show a traceback in place of a message.
- **Last attempt**: The operator SHALL be able to see the messages of the last attempt until the next one, except on a draft sales invoice, which shows the draft's check instead (REQ-002-PRS-F018).
- **Role**: A message that names a step on another record, such as linking a code in the code list, SHALL name it as the user's own only to a user who may take it, and otherwise name who may, by role; a refusal, which the app may store and show to whoever opens the record, SHALL name the role, as a System Manager for the code list and an Item Manager for a unit of measure's own code.
- **Exception, for REQ-002**: Haflinger hands out the official rules' findings only with a refusal, so on an outgoing invoice whose CII passes the official rules, their findings that don't block aren't available to show (REQ-002-PRS-F003).
- **Exception, for REQ-002**: a draft's check gives one line per field, says where a field is empty, and shows no severity (REQ-002-PRS-F018).
- **Exception, for REQ-003**: an intake's list shows at most the number of findings REQ-003-PRS-F006 names, with one row counting the others, flagged as the most severe of them; the draft's count and the check before submit count them all.

**Related URS**: REQ-001-URS-F003

**Definition of Done**:

- Shown: a finding of Haflinger's, as `BR-CO-15`, is shown with its rule, severity and text
- Shown, Field: a test with a missing unit code on the second line finds the field's label and row 2
- Shown, Field: a finding for which Haflinger names BT-110 is shown with the label of the field the mapping filled BT-110 from
- Shown, Field: a refusal or finding from Haflinger without a term the mapping filled is shown with Haflinger's text alone
- Shown: a finding on an incoming e-invoice holds the business terms Haflinger names, the labels of the draft's fields that may hold them, none for a term that no field holds, and the finding's location in the e-invoice as Haflinger gives it, as REQ-003-PRS-F006 says (`TestFindings.test_findings`, `test_a_finding_names_the_drafts_field`)
- Field: for BT-84 and BG-17, which stay empty where ERPNext proposes no bank account, the label a finding on them names says where ERPNext looks for one (`test_a_credit_transfer_without_a_bank_account_names_where_erpnext_takes_it`, a test outside the bench)
- Shown, Field, Summary: on an XRechnung invoice whose Customer Address has no e-mail address and whose customer has no primary contact, the finding of `PEPPOL-EN16931-R010`, for which Haflinger names BT-49 (HAFL-ITEM-020), names Email Address (Customer Address), without Haflinger's summary above the findings
- Shown, Field, Summary: on an XRechnung invoice whose company has no e-mail address, the finding of `PEPPOL-EN16931-R020`, for which Haflinger names BT-34, names Email (Company), without Haflinger's summary above the findings
- Summary: a refusal of Haflinger's without findings shows its summary (`test_haflingers_summary_is_shown_where_no_findings_follow`)
- Shown, Separate: on an incoming XRechnung invoice without a delivery date, `BR-DE-TMP-32` appears once in the official rules' list and once in the German check's, each with its severity
- Traceback: a refused submit shows no traceback, also where another app's function raises (`test_a_function_that_raises_refuses_the_submit_with_its_message`, and each refusal checked through `assert_refused`)
- Last attempt: the messages of an attempt are kept until the next one, which replaces them, a submit without validation too (`test_the_messages_of_a_refused_submit_stay_until_the_next_attempt`, `test_a_submit_without_validation_replaces_the_last_attempts_messages`)
- Role: the refusal of a unit without a code names a System Manager as who links one, and an Item Manager as who corrects the unit's own code
- Role: a step on another record is named as the user's own to a user who may take it, and to one who may not with who may, by role (`test_a_record_the_user_may_not_change_names_who_may`, `test_a_user_is_asked_to_ask_for_steps_they_may_not_take`)

(tests in a bench)

#### REQ-001-PRS-F005: The e-invoice kept

**Description**: The app SHALL attach every e-invoice it hands out, and every e-invoice it receives, to its ERPNext document as a private file, byte for byte as handed out or received. It SHALL NOT overwrite or change a kept e-invoice; a new e-invoice for the same document is a new file.

**Related URS**: REQ-001-URS-F004

**Definition of Done**: tests compare the SHA-256 of the file attached with the bytes handed out, and with the bytes received; the file is private; attaching another file to a document with a kept e-invoice leaves the kept file and its bytes as they were (tests in a bench).

#### REQ-001-PRS-F006: The kept e-invoice protected

**Description**:

- **Draft**: Before its document is submitted, a kept e-invoice (REQ-001-PRS-F005) SHALL be deletable only with the document.
- **Submitted**: Once the document is submitted, the e-invoice SHALL NOT be deletable, except, after the document is cancelled, by users who may delete the document. From the submit on, the app SHALL provide this protection with Frappe's "Protect Attached Files", switched on for Sales Invoice and Purchase Invoice; the setting protects every attachment of a submitted invoice in this way. An administrator who switches the setting off in Customize Form takes the protection away; the app doesn't prevent it.
- **Attached**: Whether its document is a draft, submitted or cancelled, a kept e-invoice SHALL stay attached to it, private and under its file URL: a change to its File that attaches it elsewhere, makes it public, points it at other bytes or changes its hash SHALL be refused, for the Administrator too, and so SHALL another File that takes its hash, also for the Administrator, as Frappe moves every File of one hash with the one made public.
- **Disk**: Nor SHALL another File share its file on disk:
  - one that Frappe points at it, as at the kept e-invoice for an e-mail's copy of it once another File has its bytes, SHALL get a file of its own, so that deleting that File or making it public leaves the kept e-invoice as it is;
  - a change that points another File at it SHALL be refused;
  - the upgrade SHALL give a File that shared it before a file of its own;
  - checking a File SHALL take no longer however many Files share its URL.
- **Rename**: Neither its File nor its document SHALL be renamed, also where Frappe's API forces it: the document's name is the invoice number its e-invoice states.

**Related URS**: REQ-001-URS-F004 | **Rationale**: Neither ERPNext 16 nor European e-Invoice protects an invoice's attachments (read on 2026-11-20); ALYF's ERPNext Germany switches the same setting on. A document that belongs to a booked invoice stays with it. The company's process documentation under GoBD covers what no app can stop: access to the server or the database.

**Definition of Done**:

- Draft: deleting the kept e-invoice of a draft purchase invoice is refused, except together with the draft (`test_files_are_deleted_only_with_their_record`)
- Attached: attaching the kept e-invoice of a draft purchase invoice to another record is refused (`test_files_are_deleted_only_with_their_record`)
- Attached: making the kept e-invoice of a draft purchase invoice public is refused (`test_files_are_deleted_only_with_their_record`)
- Submitted: deleting the kept e-invoice of a submitted sales invoice and of a submitted purchase invoice is refused, for the Administrator too (`test_the_kept_e_invoice_of_a_submitted_invoice_cant_be_deleted_by_anyone`)
- Submitted: once the sales invoice is cancelled, a user without delete permission on it is refused (`test_once_cancelled_only_who_may_delete_the_invoice_may_delete_it`)
- Submitted: once the sales invoice is cancelled, a user with delete permission on it may delete the file (`test_once_cancelled_only_who_may_delete_the_invoice_may_delete_it`)
- Submitted: Sales Invoice and Purchase Invoice have "Protect Attached Files" switched on (`test_the_invoices_protect_their_attachments`)
- Attached: making the kept e-invoice of a submitted or cancelled purchase invoice public, attaching it to a draft, pointing it at another file or changing its hash is refused, also on a submitted one with "Protect Attached Files" switched off, and so is giving another File its hash, each for the Administrator (the test's user) too (`test_a_kept_e_invoice_stays_with_its_submitted_or_cancelled_invoice`)
- Disk: a sales invoice e-mailed twice gives each e-mail's copy a file of its own, and deleting both copies leaves the kept e-invoice on disk (`test_an_invoice_e_mailed_twice_keeps_its_e_invoice_to_itself`)
- Disk: pointing another File at a kept e-invoice's file is refused (`test_no_other_file_takes_a_held_files_file_on_disk`)
- Disk: the upgrade gives a File that shared a kept e-invoice's file one of its own (`test_the_upgrade_gives_a_file_sharing_a_held_one_its_own`)
- Disk: a File whose file on disk thousands of other Files share, as a logo in every e-mail's signature, is checked by reading at most a few of them (`test_a_file_is_checked_without_the_files_of_its_url`)
- Rename: renaming the kept file or its submitted sales invoice, also forced, is refused (`test_a_kept_e_invoice_and_its_invoice_keep_their_names`)

(tests in a bench)

#### REQ-001-PRS-F007: The kept e-invoice's checksum

**Description**: When the app keeps an e-invoice (REQ-001-PRS-F005), it SHALL record the e-invoice's SHA-256 on its document, in a field that no user can edit, neither in the form nor through Frappe's API. When the app hands out a kept e-invoice whose bytes no longer match the recorded SHA-256, it SHALL report this on the document.

**Related URS**: REQ-001-URS-F004 | **Rationale**: REQ-001-PRS-F006 stops a deletion or a change of the file record through Frappe, not a change on the server or in the database, such as of the file on disk; the checksum makes such a change visible.

**Definition of Done**: tests find the SHA-256 of the bytes handed out, and of the bytes received, recorded on the document, and the field read-only in the form for a System Manager; a save that changes or drops a row of that field is refused; a test that changes the kept file on disk and downloads it gets the report on the document (tests in a bench).

#### REQ-001-PRS-F008: The code lists fetched at install

**Description**:

- **Import**: Installing the app SHALL import into ERPNext the code lists that REQ-001-PRS-F002 and REQ-001-PRS-F003 read (units, VAT categories, exemption reasons, payment means), each list only where ERPNext has no version of it yet, from the European Commission's genericode files of the release the app names, fetched from the Commission and imported only when their SHA-256 is the one the app holds for them.
- **Not shipped**: The app SHALL NOT ship the lists.
- **Missing**: Where the lists can't be fetched or their SHA-256 differs, the install SHALL complete, and the app's settings SHALL show which lists are missing and the cause and offer to import them under the same check, either fetched again or from the Commission's file uploaded by the administrator.
- **Uninstall**: Uninstalling the app SHALL leave the lists and their links in place.
- **Timeout**: Fetching SHALL wait at most 10 seconds for each of the Commission's addresses to take the connection, so that an install on a site without access to the internet isn't held up for minutes.

**Related URS**: REQ-001-URS-F002, REQ-001-URS-NF003 | **Rationale**: Without the lists the operator has nothing to pick a code from; importing them by hand is a step the administrator can be spared. The United Nations' terms allow no redistribution of their lists, so the app doesn't ship them ([ADR-003](../arc42/adr/ADR-003-licences-and-name.md)); the checksum makes the imported lists the ones the app was tested with. A list already there, from European e-Invoice or imported by hand, keeps its version and its links.

**Definition of Done**:

- Import: on a new site with ERPNext, installing the app imports the four lists with their codes and names from the release's file
- Import: on a site that already has a version of the list of units with links, installing leaves that version and its links as they were and imports the other three
- Import, Missing: with the Commission unreachable, and with a file whose SHA-256 differs, the install completes, imports nothing, and the settings name the missing lists and the cause; importing from the settings then imports them, fetched and uploaded alike, and refuses an uploaded file whose SHA-256 differs (`test_an_uploaded_file_with_another_sha256_is_refused`)
- Not shipped: the app's package holds none of the Commission's code lists (inspection)
- Uninstall: after uninstalling, the lists and links are still there
- Timeout: a fetch waits at most 10 seconds for the connection (`test_a_fetch_waits_10_seconds_for_a_connection`)

(tests in a bench; the Commission's file is served by the test)

#### REQ-001-PRS-F009: Where the German VAT check runs

**Description**: The app SHALL run Haflinger's German VAT check on an outgoing invoice whose company's country is Germany, and on an incoming invoice whose seller's country (BT-40) is Germany, and on no other invoice, and SHALL show the check's findings (REQ-001-PRS-F004).

**Related URS**: REQ-001-URS-F005 | **Rationale**: German invoicing law governs an invoice whose place of supply is in Germany and, under reverse charge or for a supply outside the EU, the invoice of a supplier established in Germany (Art. 219a of the VAT Directive). For a German company, that is nearly every invoice it writes; a foreign supplier's reverse-charge invoice falls under the law of the supplier's own country. Two cases are left out knowingly, both rare and both needing a VAT registration abroad: a German company invoicing under another country's law, and a foreign supplier charging German VAT. Selling through the One-Stop Shop is no such case: its invoices fall under the law of the country of registration.

**Definition of Done**: the check runs on an outgoing invoice of a company in Germany and not on one of a company in Austria; it runs on an incoming invoice whose BT-40 is `DE` and not on one whose BT-40 is `FR`; an outgoing invoice of more than 250 EUR without a delivery date or period shows `BR-DE-TMP-32` from the check (tests in a bench).

#### REQ-001-PRS-F010: Identifiers written one way

**Description**: VAT identifiers and IBANs SHALL pass between ERPNext and the model without white space and in capital letters, and SHALL be compared in that form. A tax ID that ERPNext holds SHALL count as a VAT identifier where, without white space and in capital letters, it has this form: two letters, then 2 to 12 letters, digits, `+` or `*`.

**Related URS**: REQ-001-URS-F001 | **Rationale**: ERPNext stores both as typed, often with spaces, while the e-invoice and the official rules expect them without. One rule for both directions keeps an identifier the same going out and coming in. The official rules check whether the two letters are an ISO 3166-1 alpha-2 code or `EL` (BR-CO-9), so the app holds no list of countries. Ireland's older VAT identifiers, still valid, hold `+` or `*`.

**Definition of Done**: a tax ID `DE 123 456 789` and an IBAN stored in groups of four reach the model without spaces; `de123456789` and `IE1+23456X` are VAT identifiers and `12/345/67890` isn't; an incoming VAT identifier with spaces matches the same one stored without (tests); a supplier created from an e-invoice, and a tax ID recorded from one, get BT-31 without its spaces (`test_a_vat_identifier_with_spaces_is_recorded_without`, in a bench).

#### REQ-001-PRS-F011: Addresses

**Description**: The mapping SHALL take the parts of the seller's, the buyer's and the deliver-to address from ERPNext's Address record, in both directions:

| Address | Seller | Buyer | Deliver to |
| :- | :- | :- | :- |
| Address Line 1 | BT-35 | BT-50 | BT-75 |
| Address Line 2 | BT-36 | BT-51 | BT-76 |
| City/Town | BT-37 | BT-52 | BT-77 |
| Postal Code | BT-38 | BT-53 | BT-78 |
| State/Province | BT-39 | BT-54 | BT-79 |
| Country (REQ-001-PRS-F002) | BT-40 | BT-55 | BT-80 |

The model's third address line (BT-162, BT-163, BT-165), which ERPNext's Address lacks, SHALL go into Address Line 2 after the second line and a comma, or alone where the second line is empty.

**Related URS**: REQ-001-URS-F001 | **Rationale**: REQ-002 writes these addresses from ERPNext's records and REQ-003 creates a supplier's address from them; which record an address comes from is for the owning spec to say. Adding the third line to the second keeps an incoming address whole; ERPNext never fills the third line going out.

**Definition of Done**: an address with every field set gives each term of its column, and an address read from the model gives each field back; an address with the lines `Hinterhaus` and `3. OG` gives Address Line 2 `Hinterhaus, 3. OG`; an empty field, or one of white space only, gives an empty term (tests).

## PRS — Non-Functional

#### REQ-001-PRS-NF001: Numbers with ERPNext's precision

**Description**: A number SHALL reach the model as a `Decimal` with the value ERPNext keeps for it, at the field's precision (`19.99` as `Decimal("19.99")`, not the float's binary expansion; `2.5` in a quantity field of three places as `Decimal("2.500")`). A float SHALL be taken as ERPNext's number columns keep it, at nine places, rounded half away from zero as the database rounds them: a float ERPNext computed without rounding, such as `190.19999999999993`, as `190.2`. A number from the model SHALL be stored only when the field's precision keeps its value as it is (`1.0000` is kept as `1`). A number from the model whose value the field can't keep, by its precision or by the 12 digits before the decimal point that ERPNext's number columns hold, SHALL be reported, naming the business term and the field, and SHALL NOT be stored rounded without that report.

**Related URS**: REQ-001-URS-NF001

**Definition of Done**: tests map amounts such as `0.1`, `19.99` and `1234567.89` and a quantity of `2.5` to the model and compare them as strings; a unit price of `1.2345` in the model, for a rate field that keeps two places, is reported with its business term and field, and so is an amount of `1000000000000.00`; an allocated amount of `190.19999999999993` reaches the model as `190.20`, and one of `1e-14` as `0.00`; a float of `1.2345678901234567e19` is reported, naming its business term and field (tests).

#### REQ-001-PRS-NF002: Permissions

**Description**: Every action the app offers on a document, such as creating, downloading or receiving an e-invoice, SHALL first check the user's ERPNext permission on that document and SHALL refuse the action without that permission: reading the document to download its e-invoice, submitting a sales invoice to create one, creating a purchase invoice to receive one. The kept e-invoice is readable only through the document's permissions (REQ-001-PRS-F005).

**Related URS**: REQ-001-URS-NF002

**Definition of Done**: for each action, a test with a user without the permission gets a permission error and no e-invoice, submitting a sales invoice too (`test_a_user_who_may_not_submit_gets_no_e_invoice`; tests in a bench); each method the app offers to the browser checks the permission on the document it acts on before anything else (inspection).

#### REQ-001-PRS-NF003: Install and uninstall

**Description**: Installing the app on a site with ERPNext SHALL change no existing document and SHALL switch on the protection of attachments that REQ-001-PRS-F006 names. [ADR-001](../arc42/adr/ADR-001-a-frappe-app.md) decides that the app needs nothing beside the bench. Uninstalling the app SHALL leave ERPNext's sales and purchase invoices working, the kept e-invoices attached (REQ-001-PRS-F005) and the protection of attachments switched on, and SHALL leave none of the app's tasks scheduled to run periodically.

**Related URS**: REQ-001-URS-NF003

**Definition of Done**: in CI, the app is installed into a new site with ERPNext, a sales invoice is created and submitted, the app is uninstalled, and the sales invoice opens and a new one is submitted, with the kept e-invoice still attached; "Protect Attached Files" is on for Sales Invoice and Purchase Invoice while the app is installed, and still on after it is uninstalled; the app's periodic task is scheduled while the app is installed and gone after the uninstall (tests in a bench).

#### REQ-001-PRS-NF004: German

**Description**: The app SHALL bring a German translation, in the form Frappe reads, of each text it marks for translation, including the labels and descriptions of the fields it adds to ERPNext's documents, with the placeholders of the English text. Where ERPNext's German has a term, the translation SHALL use it. As Frappe merges the German of every app into one dictionary for the site, the app SHALL NOT bring German for a text that Frappe or ERPNext have without a context, translated or not; where the app means such a text otherwise, and for words as common as the labels of what an intake read, it SHALL mark the text with a context of its own. A text the app stores, such as an intake's reason, is in the language of the user that writes it, which for a background job is the user who queued it, and for the scheduler's the Administrator, each with the site's language where they have none, and SHALL stay as written; what the app shows for such a text, such as the next step for an intake's reason, SHALL be the same whichever of the app's languages it was written in. The mapping's refusals and notes (REQ-002, REQ-003) and the code lists' are the app's texts: each SHALL be translated where it is shown or stored, with the values it names, such as an amount, a code or a record's name, as they stand, and ERPNext's field labels in ERPNext's German. Haflinger's reasons and findings, and the official rules, are outside this requirement; the app's own words around them, such as those naming the PDF's embedded invoice, are not.

**Related URS**: REQ-001-URS-NF004

**Definition of Done**: every text the app marks for translation, as Frappe's extraction finds them, has a German translation with the same placeholders; none of them is a text Frappe or ERPNext have without a context; for a user whose language is German, the download button reads "E-Rechnung herunterladen", the field "Tax number" added to Company its German label, and an intake's status "Duplicate" "Duplikat" (`test_translations`, in a bench); an intake shows the labels of what was read, such as Issue date, in German, and the same next step for a reason written in German and read in English, and the reverse; an intake read for a user whose language is German gets its reason, such as "no draft made yet", and its files' results in German, and so does one whose reading the scheduler finds stopped (`test_intake`, in a bench); for a user whose language is German, a submit the mapping refuses names its refusal and field in German, such as "Zusätzlicher Rabattbetrag" for a negative discount, and a code missing from a code list is named in German (`test_submit`, in a bench); an intake whose draft the mapping refuses waits with the refusal in German (`test_intake`, in a bench); the German terms match ERPNext's, such as Ausgangsrechnung, Eingangsrechnung and Lieferant (inspection).

## Acceptance Criteria

- Every business term comes from a stored value or a derivation a spec names; none from a guess or a default. VAT identifiers and IBANs pass without spaces, and addresses field by field.
- Currency, country, unit, VAT category and payment means codes come from ERPNext's records and the codes the operator linked to them in ERPNext's code lists, which the app imports from the Commission at install; a VAT category never comes from the rate.
- Haflinger's German VAT check runs on the invoices of a German company and on those of a German supplier, and its findings are shown.
- Numbers pass with ERPNext's precision, neither rounded nor extended; what ERPNext can't keep is reported.
- Every refusal and finding, Haflinger's and the app's, is shown on its document, with the field and row where the mapping knows them.
- Every e-invoice handed out or received is attached to its document, private and byte for byte, never overwritten, not deletable once the invoice is submitted, and has its checksum recorded, so that a change shows.
- No user gets or creates an e-invoice for a document that ERPNext doesn't let them use in that way.
- The app installs and uninstalls like any app, and ERPNext's invoices work after it is removed.
- A user working in German sees the app's fields, buttons and messages in German, in ERPNext's terms.

## Assumptions

- Linking VAT categories to templates covers the companies the app serves; a company whose VAT category depends on the customer rather than the template chooses the invoice's taxes and charges template by the customer, by hand or by ERPNext's tax category, as it does for the rates; the invoice's tax rows then decide whether a line's item tax template applies, as they decide its rate. A company coming from European e-Invoice keeps the codes it linked to units of measure, tax templates and modes of payment; the app doesn't read codes the company linked to a tax category, an income account or a payment terms template, and the company links those codes instead to the records that REQ-001-PRS-F002 and REQ-001-PRS-F003 name.
- Importing a newer version of a code list into ERPNext leaves its codes unlinked until a System Manager links them, so until then the mapping keeps reading the links of the older version (Terms, Code list). The app brings a list only to a site without one (REQ-001-PRS-F008), and importing a newer version is the administrator's choice.
- The checks of an invoice's content under German VAT law that the official rules leave to XRechnung (§14(4) UStG), such as the time of supply (BT-72, BG-14), come from Haflinger's German VAT check, `check_german_vat`. The check was decided in HAFL-ADR-014 and released in Haflinger 0.3.0. It runs KoSIT's German rules on the XML, for an outgoing invoice as `write_cii` wrote it and for an incoming one beside `validate`, and returns findings as `validate` does. The app decides which invoices the check runs on (REQ-001-PRS-F009), as Haflinger doesn't guess whether German law governs an invoice. The values the check examines come from the mapping (REQ-002, REQ-003). REQ-002 says what a finding means for an outgoing invoice, and REQ-003 for an incoming one. The time-of-supply rule `BR-DE-TMP-32` is information only and fires on many correct invoices, so holding an invoice back on it is a choice to make knowingly.
- Frappe's checks of an attachment apply to a kept e-invoice too (REQ-001-PRS-F005). A site that allows only some file types in its System Settings allows XML and PDF, and a site that limits the attachments of a sales or purchase invoice leaves room for its e-invoices; where a site doesn't, Frappe refuses to keep the e-invoice, with its own message. Frappe refuses a PDF that holds JavaScript as unsafe; REQ-003 says what an intake does with such a received file.
- Haflinger hands out no code lists: its official rules carry the allowed codes without their names. The operator picks the codes of REQ-001-PRS-F002 and REQ-001-PRS-F003 by name from the lists the app brings (REQ-001-PRS-F008). The official rules still check these codes when Haflinger writes or validates the invoice, so a code the profile doesn't allow reaches the operator as a finding (REQ-001-PRS-F004) where it blocks, and on an incoming invoice also as a warning; on XRechnung it is sometimes only a warning, as KoSIT lowers the severity of some code checks, and on an outgoing invoice such a warning isn't shown.
- Haflinger's findings carry the rule, the severity, the place in the XML, the text and the business terms they concern, where Haflinger knows them; a finding without terms is shown without a field. The app doesn't turn the place in the XML into a field, as that would be format knowledge, so a finding on a line is shown without its row.
- A failed submit rolls back the database, so the messages of the last attempt (REQ-001-PRS-F004) are kept in Frappe's cache, one entry per document. The rollback leaves these entries as they are, and Frappe's clearing of its cache keeps them. Where the cache server loses them, as when it restarts, the messages are gone until the next attempt shows them anew; the attempt can always be made again. The messages of an attempt that completed, such as the German VAT check's information on a submitted invoice, are kept for 7 days, as there is no next attempt to replace them.

## Open Questions

None at present.
