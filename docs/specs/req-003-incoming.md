# REQ-003: Incoming Invoices — Requirement Specification

| Meta | Value |
| :- | :- |
| **Status** | Draft |
| **Version** | 0.1 |
| **Date** | 2026-12-15 |
| **Author** | loxy (drafted with Claude) |

## Intended Use

The app receives e-invoices by upload or by e-mail and reads them through Haflinger in the background. It shows what they say and what is wrong with them, and turns each into a purchase invoice draft that a person reviews and submits. Incoming invoices come from anyone: they are read only through Haflinger, in a background job, with a size limit, and the app never shows them inside ERPNext's pages. Read [REQ-001](req-001-core.md) first.

Out of scope: receiving through Peppol or a provider's interface; scanning for viruses, which the infrastructure does; linking to purchase orders and purchase receipts; linking a credit note to the purchase invoice it corrects; Skonto in a form other than XRechnung's (HAFL-REQ-001-PRS-F008), such as free text in the payment terms (BT-20), which the reviewer reads in the terms the intake shows; rendering the received XML as a readable invoice (HAFL-ITEM-005); answering or rejecting an invoice towards its supplier.

Key constraints: Haflinger reads CII, UBL and ZUGFeRD PDFs (HAFL-REQ-003), in the versions [ADR-002](../arc42/adr/ADR-002-toolchain.md) allows; the app runs in the bench with nothing else to host ([ADR-001](../arc42/adr/ADR-001-a-frappe-app.md)).

## User Stories

The personas are REQ-001's.

- REQ-003-P1-1. As the operator, I need e-invoices that arrive by e-mail or that I upload to become purchase invoice drafts, so that I don't type them.
- REQ-003-P1-2. As the operator, I need every file that arrives to be visible with its state, even when it can't be read or isn't an e-invoice, so that no invoice gets lost in the mailbox.
- REQ-003-P1-3. As the operator, I need the supplier, our company and the items recognized, never guessed, so that a draft books to the right accounts.
- REQ-003-P1-4. As the operator, I need to be warned of an invoice I already have and of bank details the supplier hasn't used before, so that I neither pay twice nor pay a fraudster.
- REQ-003-P1-5. As the operator, I need to see what is wrong with an e-invoice, and to confirm that I checked it before I book one with errors, so that input VAT isn't claimed from an invoice unknowingly.
- REQ-003-P2-1. As the administrator, I need received files handled so that none of them can harm the system or a user.

## Requirement Rules

- SHALL = mandatory · SHOULD = recommended · MAY = optional
- Every SHALL verifiable (test / benchmark / inspection / analysis)
- One requirement = one idea

## Terms

- **Intake**: the app's record of one received e-invoice, or of one e-mail or upload in which none was found. It holds the received files, the intake's status, what Haflinger read, its findings and the purchase invoice draft made from it.
- **Received file**: a file uploaded to an intake or attached to the e-mail it came from.
- **XML file, PDF**: an XML file is a received file whose content starts, after an optional byte order mark and white space, with `<?xml` or with `<` and a letter, but not with `<html` in any letter case; a PDF is a received file whose first 1,024 bytes hold `%PDF-`. A file's name doesn't count.
- **E-invoice file**: the XML file, or the PDF holding an XML, that an intake's e-invoice is read from.
- **Reading**: Haflinger's `read_invoice` and `validate` on an XML file or a PDF, and its German VAT check where REQ-001-PRS-F009 says; for a PDF, the rules and the check run on the XML it holds.
- **Recognized**: found by a rule of this spec as exactly one ERPNext record that isn't disabled; a rule that finds several or none hasn't recognized one. VAT identifiers and IBANs are compared as REQ-001-PRS-F010 says, tax numbers and names exactly as they are stored.
- **Reviewer**: the operator checking a draft before submitting it.
- **MB**: 1,048,576 bytes, as Frappe counts its own file size limit.

## URS — Functional

#### REQ-003-URS-F001: Received by upload and by e-mail

**Description**: The app SHALL take e-invoices as CII, UBL or ZUGFeRD PDF, both those the operator uploads and those that arrive in a mailbox ERPNext reads.

**Related User Stories**: REQ-003-P1-1 | **Rationale**: Since 2025 every business in Germany must be able to receive e-invoices, and e-mail is an accepted and common way to send them; uploading covers the rest, such as a supplier's portal.

#### REQ-003-URS-F002: Nothing lost

**Description**: The app SHALL show every received e-invoice, and every e-mail or upload without one, as an intake with its status, including the files it couldn't or wouldn't read. It SHALL leave no intake in a status the operator can't move it out of, other than Closed and Draft made.

**Related User Stories**: REQ-003-P1-2

#### REQ-003-URS-F003: Recognized, never guessed

**Description**: The app SHALL recognize our company, the supplier and the items from what the e-invoice states and ERPNext holds, and SHALL NOT choose or create any of them where it doesn't recognize them.

**Related User Stories**: REQ-003-P1-3 | **Rationale**: An invoice can come from anyone; a supplier created from it would make a forged invoice look known.

#### REQ-003-URS-F004: A draft to review

**Description**: The app SHALL turn a read e-invoice into a purchase invoice draft that holds the e-invoice's values and the e-invoice itself, and SHALL NOT submit the draft.

**Related User Stories**: REQ-003-P1-1 | **Rationale**: A person decides what is booked and paid.

#### REQ-003-URS-F005: Not paid twice

**Description**: The app SHALL NOT make a draft from an e-invoice it already has, and SHALL warn where a supplier's invoice number is already known or where the invoice is already paid or collected.

**Related User Stories**: REQ-003-P1-4

#### REQ-003-URS-F006: Bank details checked

**Description**: The app SHALL warn the reviewer where an e-invoice asks for payment to an account the supplier isn't known to have.

**Related User Stories**: REQ-003-P1-4 | **Rationale**: Changed bank details on a genuine-looking invoice are the common form of invoice fraud.

#### REQ-003-URS-F007: Findings shown and confirmed

**Description**: The app SHALL show what Haflinger finds in an e-invoice, and SHALL let a purchase invoice from an e-invoice with a blocking finding be submitted only once the reviewer has confirmed checking the findings.

**Related User Stories**: REQ-003-P1-5 | **Rationale**: Input VAT is deductible only from an invoice that meets §14 UStG (§15 UStG); an error of the official rules doesn't always mean the invoice falls short of it, so a person decides, and the confirmation records who.

#### REQ-003-URS-F008: Totals agree

**Description**: The app SHALL warn where the draft's totals, as ERPNext computes them, differ from the e-invoice's.

**Related User Stories**: REQ-003-P1-3 | **Rationale**: A tax template or a rounding that differs from the supplier's shows only in the totals.

## URS — Non-Functional

#### REQ-003-URS-NF001: Read safely

**Description**: The app SHALL read received files only through Haflinger, in the background, within a size limit and a time limit.

**Related User Stories**: REQ-003-P2-1 | **Rationale**: A crafted file can take many times its size in memory, and Haflinger doesn't bound the time of reading (HAFL-REQ-003, Assumptions).

#### REQ-003-URS-NF002: Not shown in ERPNext's pages

**Description**: The app SHALL NOT show a received file, or a file an e-invoice holds, inside ERPNext's pages; its own links SHALL offer such a file only for download. Text from an e-invoice SHALL NOT reach ERPNext's pages as markup.

**Related User Stories**: REQ-003-P2-1 | **Rationale**: A PDF, HTML or other XML file from outside can carry a script; downloaded, it opens in a viewer of the user's choice, outside ERPNext's session. Frappe's own links may still show a PDF, an image or text in the browser (Assumptions). Text from an e-invoice is the sender's, and ERPNext shows some fields, such as the bill number in a report, as HTML.

## PRS — Functional

#### REQ-003-PRS-F001: The intake

**Description**:

- **Statuses**: The app SHALL add an intake record with one of these statuses, each shown with its reason:
  - **Received**: not read yet.
  - **Draft made**: a purchase invoice draft was made from it, and is linked.
  - **Waiting**: read, and waiting for the operator, with the reason:
    - company or supplier not recognized,
    - a known invoice number,
    - a type of document the app doesn't make a draft of,
    - a PDF and an XML file that differ,
    - a unit to pick,
    - a code or value the draft can't take,
    - ERPNext's refusal of the draft with its message (REQ-003-PRS-F016),
    - a draft that couldn't be made, or one the reading's time ended before (REQ-003-PRS-F002),
    - or the draft deleted.
  - **Duplicate**: its e-invoice file is identical to another intake's (REQ-003-PRS-F013), with a link to that intake.
  - **Failed**: no e-invoice was read, for one of these causes:
    - Haflinger refused an XML file, a PDF or the XML a PDF holds, as a PDF it can't read or can't take the invoice out of, with Haflinger's reason;
    - an XML file or PDF, or the invoice a PDF holds, was too large or over the time limit, its own or Haflinger's;
    - or the reading stopped, or didn't start (REQ-003-PRS-F002).
  - **Not an e-invoice**: the intake has no XML file, and no PDF that holds an invoice under a name the standards give it; Haflinger's reason is shown for each PDF.
  - **Closed**: closed by the operator, with the operator's reason, as when the invoice is rejected.
- **List of intakes**: The list of intakes SHALL show an intake whose purchase invoice, or the last amendment of it, is submitted as booked, and SHALL list by default the intakes still to be worked on: neither booked nor closed.
- **Shown**: The intake SHALL show:
  - its received files;
  - the files the e-invoice holds (BT-125);
  - the e-mail's sender, subject and date, where it came by e-mail;
  - every business term Haflinger read (among them the parties, the invoice number, dates and type, the delivery date or period, the buyer reference and order, the lines, the totals, the amount due, the payment terms and instructions, the notes and the invoices a credit note corrects), in the groups of EN 16931, each by a plain name, each code of a code list the app brings (REQ-001-PRS-F008) with its name there, and each date as the site shows dates, a value that is no date as it came, and of each repeated group its first 500 entries with the number of further ones;
  - the findings (REQ-003-PRS-F006);
  - and a link to the draft.
- **What to do next**: The intake SHALL say at the top what the operator does next for its status and reason, such as:
  - to choose the company, and to enter the company's VAT identifier as its tax ID, so that the next e-invoice is recognized;
  - to choose the supplier or create it;
  - to pick a unit, and to link a code no unit carries to its unit in the code list, and, once each is picked, to create the draft;
  - to compare a PDF and an XML file that differ;
  - for files that hold no e-invoice, to enter an invoice they hold by hand, with its files attached to the purchase invoice, or to close the intake where they hold none, as an e-mail that is no invoice;
  - where the reading stopped, didn't start or the draft couldn't be made, to tell the administrator;
  - to review and submit the draft, or, to reject the invoice, to delete the draft and close the intake;
  - for a cancelled purchase invoice, to amend it or, to reject the invoice, to close the intake, which keeps the cancelled invoice on record;
  - once the purchase invoice is submitted, nothing.
- **Steps the user may not take**: The intake SHALL name no step the user may not take, such as entering the company's tax ID, linking a code in the code list, creating the supplier or deleting the draft, which it asks of someone who may, by role, or any step on the intake for a user who may only read it.

**Related URS**: REQ-003-URS-F002 | **Rationale**: For an e-invoice sent as XML alone, the intake is the only readable form of it until rendering comes (HAFL-ITEM-005).

**Definition of Done**:

- Statuses: each status, and each reason of Waiting and cause of Failed, is reached through its cause and shows its reason, in the cases of the requirement that names the cause
- Shown: an e-invoice with a payment term, a delivery period and a prepaid amount shows each on the intake
- Shown: an intake from an e-mail shows the e-mail's sender and subject
- Shown: an e-invoice holding a file shows it among the intake's files, linked for download (`test_the_intake_links_its_files_for_download`)
- What to do next: an intake waiting for its supplier, one Not an e-invoice, one Duplicate and one with its draft each say what to do next, a waiting one after the reason it waits for
- What to do next: an intake whose units are all picked says to click "Create draft"
- Shown: what was read shows the VAT ID, the payment means `58` and the VAT category `S` by their names, and the issue date as the site shows dates, a date of 0001-01-01 as stated and a value that is no date as it came
- What to do next: an intake whose purchase invoice is submitted says nothing
- List of intakes: an intake whose purchase invoice is submitted is listed as booked
- What to do next: an intake whose purchase invoice is cancelled says to amend it or close the intake
- What to do next: an intake Not an e-invoice says to enter an invoice with its files attached, or close the intake
- What to do next: an intake Failed, "reading stopped", says to tell the administrator
- What to do next: an intake waiting for its company says to choose it and to enter the company's VAT identifier as its tax ID
- What to do next: an intake whose PDF and XML file differ says to compare them (`test_a_pdf_holding_another_xml_than_the_one_beside_it_waits`)
- What to do next: an intake waiting for a unit no unit carries says to link the code
- Steps the user may not take: a user who may not create suppliers isn't told to, nor one who may not delete the draft to delete it; one who may not enter the company's tax ID, link a code or create a supplier is asked to ask someone who may, by role: an Accounts Manager, a System Manager or a Purchase Master Manager; an Accounts User is asked for all three, while an Accounts Manager enters the tax ID and is asked for the code (`test_a_user_is_asked_to_ask_for_steps_they_may_not_take`)
- Steps the user may not take: a user who may only read the intake is told nothing to do on it
- Shown: a list of 501 notes shows 500 and names 1 further
- `test_a_long_list_is_shown_in_part`, `test_intake`, `test_what_was_read_is_readable`, `test_what_was_read_shows_each_value_as_stated`, `test_each_intake_says_what_to_do_next`, `test_a_unit_several_units_carry_waits_for_the_operators_pick`, `test_the_next_step_follows_the_purchase_invoice`, `test_an_intake_whose_invoice_is_submitted_is_booked`, `test_a_user_who_may_not_delete_the_draft_is_not_told_to`, `test_the_intake_offers_only_what_its_user_may_do`, `test_a_user_who_may_only_read_an_intake_changes_nothing`, in a bench

#### REQ-003-PRS-F002: No intake stuck

**Description**:

- **Close**: The operator SHALL be able to close an intake in any status but Draft made, and one in Draft made whose purchase invoice, or the last amendment of it, is cancelled, giving a reason, which the intake shows with the user who closed it and keeps in its timeline, also once it is read again; a closed intake stays listed, shown once the list's default filter (REQ-003-PRS-F001) is cleared.
- **Several at once**: The operator SHALL be able to close several intakes at once from the list, with one reason; each that can't be closed is named with why, and the others are closed.
- **Reject**: To reject an invoice whose draft exists, the operator deletes the draft, which returns the intake to Waiting, and closes it.
- **Cancelled invoice**: Deleting the cancelled purchase invoice of a closed intake SHALL leave it closed, while submitting an amendment of it after all SHALL book the invoice: the intake is Draft made again, booked, with a note in its timeline.
- **Read again**: The form SHALL ask before reading a closed intake again, as that may make its draft at once. The operator SHALL be able to read again an intake that has no draft, nor a cancelled purchase invoice; reading it again replaces what was read and found, but keeps the intake's company and supplier.
- **Busy**: From the start of an intake's reading until the drafts reading makes at once are made, and for no more than 10 minutes from that start, it SHALL be neither closed nor read again, nor have its draft made by the operator; nor SHALL an e-mail's intake be closed or read again while the taking of the e-mail's attachments waits or runs, as the taking would give the e-mail an intake of its own again.
- **Draft deleted**: Deleting an intake's draft SHALL return the intake to Waiting, "draft deleted".
- **Reading stopped**: An intake whose reading started but neither ended nor failed, as when the worker is stopped for lack of memory, SHALL get Failed, "reading stopped", within 15 minutes of the start, unless an e-invoice was read; that intake then goes on as REQ-003-PRS-F015 says.
- **Reading not started**: An intake that stays Received without its reading starting, as when its job was lost, SHALL have its reading queued again, or for an e-mail's intake whose attachments weren't taken the taking of them, once 10 minutes have passed since it was made or last changed, and get Failed, "reading not started", where that reading, or that taking, still hasn't started 10 minutes after it was queued again; a taking that takes the attachments starts the 10 minutes again. An intake whose job still waits in the queue, or runs, SHALL be left to it, also where no worker for the `long` queue runs, so that it stays Received. A check that fails for one intake SHALL be logged and leave the checks of the others to run.
- **Error**: Where making the draft at once (REQ-003-PRS-F015) ends in an error, a deadlock of the database or the end of the job's time included, the intake SHALL keep what was read and wait, saying that the draft couldn't be made, and the files kept for the draft SHALL be gone; the drafts made at once of the e-mail's other e-invoices SHALL stay. Where the job's time ends, the e-mail's intakes whose draft wasn't started yet SHALL wait, saying so.

**Related URS**: REQ-003-URS-F002 | **Rationale**: Every status has a way out: a reading can fail for a passing cause, and a Haflinger update can read what an older version couldn't. A job may take its 7 minutes, 6 of them for reading (REQ-003-PRS-F005), and Frappe's scheduler checks every 4 minutes by default, so 15 minutes leave room for both; a reading that runs past its job's 7 minutes and the worker's grace to end it has stopped, so an intake is busy for 10 minutes at most. A database that ends a transaction for a deadlock takes its savepoints with it, so the reading is committed before the drafts are made, and each draft on its own. A job that still waits in the `long` queue, as at a month's end with many e-invoices, isn't lost.

**Definition of Done**:

- Close: an intake in Waiting, Failed and Not an e-invoice can each be closed, with a reason it then shows with the user who closed it, and not without one (`test_closing_needs_a_reason`)
- Close: an intake closed and read again keeps the reason in its timeline (`test_a_closed_intake_with_its_e_invoice_stays`)
- Close, Cancelled invoice: an intake in Draft made can't be closed, unless its purchase invoice is cancelled, and then it isn't read again, and stays closed when that invoice is deleted, and is Draft made again once an amendment of it is submitted (`test_an_intake_with_a_cancelled_invoice_is_closed`, `test_a_closed_intake_whose_invoice_is_booked_after_all`)
- Several at once: closing three intakes from the list with one reason, one of them with its draft, closes two, which show the reason, and names the third with why, as it does one the user may not change, and closes none without a reason (`test_several_intakes_are_closed_at_once`)
- Read again: reading a Failed intake again with the cause removed reaches Draft made
- Read again: an intake read again keeps the supplier and the company the operator chose (`test_reading_again_keeps_the_supplier_chosen`, `test_reading_again_keeps_the_company_chosen`)
- Read again: the form asks before reading a closed intake again (inspection)
- Draft deleted: deleting a draft gives Waiting, "draft deleted", and "Create draft" makes a new one
- Close, Read again, Busy: an intake in Received can be closed and read again, but not while it is being read, nor while the taking of its e-mail waits or runs, when the form offers neither (`test_an_email_being_taken_is_neither_closed_nor_read_again`)
- Reading stopped: an intake marked as reading 16 minutes ago with no job running gets Failed, "reading stopped", and one marked a minute ago stays as it is
- Reading not started: an intake Received 11 minutes ago and never marked has its reading queued again, an e-mail's whose attachments weren't taken the taking of them, and one whose attachments were taken its reading
- Reading not started: an intake queued again 11 minutes ago gets Failed, "reading not started", but not where its job still waits in the queue, nor where its attachments were taken since
- Reading stopped, Reading not started: a check that fails for one intake is logged and leaves the scheduler's checks of the others to run (`test_one_failing_check_leaves_the_others`)
- Error: a deadlock, and the end of the job's time, while the draft is made leave the intake Waiting with what was read, and no file of the draft on disk, also where the time ends before the file has a hash of its own
- Error: a deadlock in the second draft of an e-mail leaves the first, and the end of the job's time in the first leaves the second waiting, saying the time was up, without its draft tried
- Busy: while the draft is made at once, the intake can't be closed, read again or have its draft made
- Busy: an intake whose reading started 16 minutes ago can be closed without waiting for the scheduler (`test_an_intake_whose_reading_stopped_can_be_closed_without_the_scheduler`, `test_a_reading_counts_as_stopped_once_its_job_is_surely_ended`)
- `test_intake_lifecycle`, `TestDraft`, `test_a_reading_never_started_is_queued_again`, `test_a_job_still_queued_is_left_to_run`, `test_a_deadlock_in_the_draft_step_keeps_the_reading`, `test_a_deadlock_in_one_draft_keeps_the_others`, in a bench

#### REQ-003-PRS-F003: Upload

**Description**:

- **Upload**: The operator SHALL be able to create an intake by uploading a file, which is kept as a private file and read as REQ-003-PRS-F005 says.
- **Purchase invoice list**: The purchase invoice list SHALL lead to the intake list, where the upload is.

**Related URS**: REQ-003-URS-F001

**Definition of Done**:

- Upload: an uploaded CII, UBL and ZUGFeRD PDF each reach Draft made or Waiting
- Upload: an uploaded plain PDF reaches Not an e-invoice
- Upload: each uploaded file is private
- Purchase invoice list: the purchase invoice list has a button to the intakes
- `test_upload`, `test_the_purchase_invoice_list_leads_to_the_intakes`, in a bench

#### REQ-003-PRS-F004: E-mail

**Description**:

- **Append To**: The intake SHALL be selectable as the record an ERPNext e-mail account creates for each incoming e-mail ("Append To"), with the e-mail's attachments as its received files, kept as private files. Every e-mail an e-mail account receives SHALL give an intake once the account, or any one of its IMAP folders, has the intake as Append To, whatever the e-mail's own folder appends to.
- **Split**: Reading (REQ-003-PRS-F005) SHALL split the intake into one intake per e-invoice found, each holding its file. A PDF and an XML file with the same seller and invoice number (BT-1) count as one e-invoice: it is read from the XML file, and both files are kept on its intake. Any further file with that number is an e-invoice of its own.
- **PDF and XML differ**: Where the XML the PDF holds isn't the XML file byte for byte, that intake SHALL wait, "PDF and XML differ"; the operator MAY make the draft all the same, from the XML file, once they have compared the two.
- **Other attachments**: Attachments that are no e-invoice, and XML files that Haflinger refuses beside one that was read, SHALL stay on the first of the e-mail's intakes, the refused XML files named with Haflinger's reason.
- **Replies**: An e-mail that Frappe adds to an existing intake (as a reply, or by its subject) or files under another document (as a reply to a purchase order) SHALL give intakes of its own, as a new e-mail does. An e-mail added to an intake SHALL be shown on its own intakes.
- **Read again**: Where an intake of an e-mail holds no files, as when taking the e-mail failed, reading it again SHALL take the e-mail's attachments again.
- **One intake**: An e-mail's attachments SHALL go to one intake, however often the taking is queued, as when the operator reads its intake again where the first taking seemed lost and it then runs after all, and also where two takings run at once; taking it SHALL lock no intake of another e-mail or upload.
- **Retry**: A taking the database stops for a deadlock or a wait for a lock SHALL be retried, as Frappe retries a job, rather than fail its intake.
- **Limit**: An empty attachment holds nothing to read and is left out. An e-mail's first 50 attachments that hold anything SHALL be taken; any further ones SHALL be named in its intake's timeline, as the app's note, not taken.
- **Failed taking**: A taking that fails SHALL leave none of the files it wrote on disk.

**Related URS**: REQ-003-URS-F001, REQ-003-URS-F002 | **Rationale**: Frappe reads the mailbox, and the app needs no mail code of its own; but Frappe adds a reply to the record the first e-mail made, and a supplier's monthly invoice can arrive as such a reply. Frappe records no IMAP folder on an e-mail, so the app can't tell an e-mail's folder: an account that appends to the intake is one for invoices alone.

**Definition of Done**:

- Append To: an e-mail to an account that appends to the intake gives an intake holding its attachments as private files
- Append To: an e-mail to an account of which only an IMAP folder appends to the intake, received in a folder that appends to none, gives an intake (`test_an_account_whose_imap_folder_appends_to_the_intake_gives_intakes`)
- Split: an e-mail with two XML invoices gives two intakes
- Split: an e-mail with a ZUGFeRD PDF and its XML gives one intake holding both
- PDF and XML differ: an e-mail whose PDF holds an XML other than the attached one gives Waiting, "PDF and XML differ", and "Create draft" then makes the draft from the XML file
- Other attachments: an e-mail with a plain PDF gives one intake Not an e-invoice
- Other attachments: an e-mail with an XML and a terms-and-conditions PDF gives one intake holding both
- Other attachments: an e-mail with an XML invoice and an XML Haflinger refuses gives one intake, Draft made or Waiting, naming the refused file with Haflinger's reason (`test_other_attachments_stay_on_the_first_intake`)
- Other attachments: an `ATT00001.htm` beside an invoice stays unread
- Replies: a reply to an earlier e-mail, with a new invoice attached, gives a new intake, which the e-mail is shown on, and leaves the earlier one as it was (`test_a_reply_gives_intakes_of_its_own`)
- Replies: a reply Frappe files under another document, as a purchase order, gives an intake, and the e-mail stays with that document (`test_a_reply_frappe_files_under_another_document_gives_an_intake`)
- Split: two XML files with one number give two intakes
- Failed taking, Read again: an intake whose taking of the e-mail failed is Failed, with none of the files it wrote left on disk, and reading it again takes the e-mail
- Limit: with the limit lowered to two in a test, an e-mail with an empty attachment and three others gives an intake of the first two others, whose timeline names the third in a note of the app's (`test_an_email_with_more_attachments_than_the_limit`)
- Limit: the limit is 50 attachments (inspection)
- One intake: reading an e-mail's intake again before its attachments were taken gives one intake, whichever taking runs first
- Retry: a taking the database stops for a deadlock or a wait for a lock is left to Frappe to retry, and its intake stays as it was
- `test_email`, `test_an_email_taken_twice_gives_one_intake`, `test_a_taking_the_database_stops_is_retried`, in a bench
- One intake: two takings of one e-mail running at once give one intake, and lock no intake of another e-mail or upload (inspection; `test_records_are_found_by_an_index`)

#### REQ-003-PRS-F005: Reading in the background

**Description**:

- **Background job**: The app SHALL read an intake's received files in one background job, never while they are uploaded or while the e-mail is received, and store on the intake what Haflinger read and found.
- **XML files and PDFs**: The app SHALL read XML files and PDFs only, and only through Haflinger; other received files stay unread.
- **Time**: The job SHALL read within 6 minutes; files it hasn't read by then SHALL stay unread, and the intake SHALL name them as such. The drafts it then makes at once (REQ-003-PRS-F015) have the rest of the job's 7 minutes, after which the job ends (REQ-003-PRS-F002).
- **Memory**: Where the system runs out of memory, the reading of a file, and any process it starts, SHALL be the first processes it ends ([ADR-004](../arc42/adr/ADR-004-reading-in-a-child-process.md)).

**Related URS**: REQ-003-URS-NF001

**Definition of Done**:

- Background job: with the queue not run, an uploaded intake stays Received, and after the job ran it is Draft made or Waiting, holding what was read and its findings (`test_intake`, `test_findings`)
- XML files and PDFs: a `.docx` attached beside an XML invoice stays unread on its intake
- Time: with the job's limit lowered in a test, an e-mail with four XML files ends with the unread files named, and where the time ends after the first, the first is read and the three others are named unread
- `test_reading`, `test_files_the_job_has_no_time_left_for_are_named_unread`, `test_files_after_the_jobs_time_are_named_unread_beside_the_one_read`, in a bench
- XML files and PDFs: the app's code opens no received file with an XML or PDF parser of its own (inspection)
- Memory: the process that reads a file, and the one it starts, are the first the system ends for memory (`test_the_reading_is_ended_first_for_memory`)
- Time: the job's limit is 7 minutes, and its reading's 6 (inspection)

#### REQ-003-PRS-F006: The findings

**Description**:

- **Lists**: The intake SHALL show the findings of reading, of the official rules and of the German VAT check, each in a list of its own, with the business terms Haflinger names, the labels of the draft's fields that may hold each, where one does, and the finding's location in the e-invoice (REQ-001-PRS-F004).
- **At most 500**: A list SHALL show at most 500 findings; where it has more, one further row, right after them, SHALL give the number of the others and SHALL be flagged as the most severe of them, and the draft's count and the check before submit (REQ-003-PRS-F022) SHALL count them all, the blocking ones among them included.
- **No verdict**: Where the official rules or the German check give no verdict, as when they pass their time limit (REQ-003-PRS-F008), their list SHALL say so, and the missing verdict SHALL count as a blocking finding.
- **Draft**: The draft SHALL show that the e-invoice has findings, how many are blocking, and a link to the intake.

**Related URS**: REQ-003-URS-F007

**Definition of Done**:

- Lists: a German supplier's invoice (BT-3 `380`) above 250 EUR without a delivery date shows `BR-DE-TMP-32` in the German check's list; one with a value Haflinger drops shows its `HAFL-DROPPED` finding in the reading list, with the business term and the location in the e-invoice Haflinger gives
- No verdict: with the rules' time limit lowered in a test, the rules' list and the German check's list each say "no verdict" (`test_rules_without_a_verdict_say_so`), and the draft counts it as blocking
- Draft: the draft shows the count and the link
- At most 500: a list of 499 warnings and 100 errors shows 500 findings and, before the next list, a row of 99 further findings flagged as an error, and the draft counts 600 findings, 100 of them blocking
- Lists: a finding naming BT-109 and BT-131 names the draft's Net Total and the Amount of its lines, and one naming BT-151 both templates that may hold a line's VAT category
- `test_findings`, `test_a_finding_names_the_drafts_field`, in a bench

#### REQ-003-PRS-F007: Size limit

**Description**:

- **20 MB**: The app SHALL pass an XML file or a PDF to Haflinger only up to 20 MB, and SHALL have Haflinger read an invoice a PDF holds only up to 20 MB once unpacked. A larger file or invoice SHALL stay unread.
- **6 MB**: What Haflinger read of an e-invoice SHALL be kept only up to 6 MB of text; an e-invoice of which more was read is too large as well.
- **Too large**: A file or the invoice a PDF holds over 20 MB, and an e-invoice of which more than 6 MB was read, SHALL give Failed, "too large", on an intake where no e-invoice was read and it is the first file that failed (Several files fail); beside an e-invoice that was read, it SHALL stay on that e-invoice's intake, its file named as too large, with Haflinger's reason where Haflinger found it too large.
- **Several files fail**: Where no e-invoice was read and several files fail, the intake's reason SHALL be the problem of the first file that failed, and each file SHALL name its own.

**Related URS**: REQ-003-URS-NF001 | **Rationale**: Haflinger's default of 100 MB is for files of any origin; 20 MB is several times a large invoice with attachments, and a crafted XML takes many times its size in memory ([ITEM-001](../backlog/item-001-invoices-in-erpnext.md)). A crafted XML under 20 MB can also be read as many times its size, as of notes; 6 MB, counted as the text the intake stores, holds an invoice of thousands of lines and stays below the 16 MB MariaDB lets a statement send by default, also where escaping it for the statement doubles every character.

**Definition of Done**:

- 20 MB: an XML file of 20 MB and one byte gets Failed, "too large", and Haflinger isn't called; one of 20 MB is passed to it
- Too large: a PDF of 21 MB beside an XML invoice is named as too large on that intake
- Too large: a PDF alone whose invoice unpacks beyond the limit gives Failed, "too large", naming the invoice on its file (`test_a_pdf_too_large_once_unpacked_fails_too_large`)
- `test_size_limit`, in a bench
- 20 MB: a PDF under the limit whose invoice unpacks beyond it is too large, with Haflinger's reason (`test_a_file_haflinger_finds_too_large_is_too_large`)
- 6 MB: with the limit lowered in a test, an XML invoice of which more was read is too large (`test_what_was_read_beyond_the_limit_is_too_large`)
- Several files fail: an XML file Haflinger refuses and then one over 20 MB give Failed with the refusal as the reason, the other order gives Failed, "too large", and each file names its own problem (`test_several_files_failing_give_the_first_ones_problem`)

#### REQ-003-PRS-F008: Time limit

**Description**:

- **Limits**: Reading a file, its official rules and German check included, SHALL end within 2 minutes; the rules and the check SHALL each end within 45 seconds.
- **Failed**: Where the 2 minutes end before the e-invoice is read, or Haflinger stops looking for the invoice in a PDF because of its own time limit, the intake SHALL get Failed, "time limit", where it is the first file that failed (REQ-003-PRS-F007), with Haflinger's reason where it gave one, and keep no partial result.
- **No verdict**: Where the 2 minutes end during the rules or the check, or either doesn't end within its 45 seconds, what was read SHALL be kept, and each check not done gives REQ-003-PRS-F006's "no verdict".

**Related URS**: REQ-003-URS-NF001 | **Rationale**: Haflinger's rules end within their own limit (HAFL-REQ-002-PRS-NF004), but its reading doesn't; 2 minutes is many times a normal reading and keeps a worker free for the rest.

**Definition of Done**:

- Limits, Failed: with the reading's limit lowered to a fraction of a second in a test, the intake gets Failed, "time limit", without read values (`test_reading_time_limit`, in a bench)
- Failed: a PDF Haflinger stops looking in for its time gives "time limit", with Haflinger's reason on its file (`test_a_pdf_haflinger_stops_looking_in_for_its_time_is_out_of_time`; `TestTimeLimit`, in a bench)
- Limits, No verdict: checks out of time give "no verdict", and where the 2 minutes end during a check, what was read is kept and the checks not done give "no verdict" (`test_checks_out_of_time_give_no_verdict`, `test_what_was_read_is_kept_where_the_time_ends_during_a_check`)

#### REQ-003-PRS-F009: Files only for download

**Description**:

- **Download**: The links the intake and the draft offer to received files, and to the files an e-invoice holds (BT-125), SHALL send them as attachments with the content type `application/octet-stream`.
- **Private**: The app SHALL store the files an e-invoice holds as private files of the intake, with names made only of ASCII letters, digits, `.`, `-` and `_`, and SHALL show no received or held file in a page of its own.
- **Extensions**: The app SHALL store received and held files, and the e-invoice files it keeps with a draft, under names ending in `.pdf`, `.xml`, `.png`, `.jpg`, `.jpeg`, `.csv`, `.txt`, `.xlsx`, `.ods`, `.docx`, `.odt` or `.bin`, in any letter case; any other name SHALL get `.bin` added.
- **File of its own**: Each SHALL be a file of its own on disk, under that name, also where the site holds the same bytes under another name, such as an e-mail's attachment, and also, once the site is migrated, where an earlier version of the app stored it there; it SHALL leave the disk with its record, also where the app keeps the same bytes in another file; and another File with the same bytes SHALL be stored and attached as any other. Where the migration can't copy a file, it SHALL leave that file as it was, log it, and go on.
- **Names**: A name SHALL be cut before its extension to 134 characters, and a received file's name SHALL hold no control character, each replaced by `_`; a download SHALL replace them too in the name of a file an earlier version stored.
- **Not kept**: A held file Frappe refuses to store, or can't check, as a PDF cut off, SHALL be listed on the intake as not kept, with the reason; the intake is still read.
- **Reading ended**: An error of the database, or the end of the job's 7 minutes (REQ-003-PRS-F005), while a held file is stored SHALL end the reading as one the job doesn't expect, which gives Failed, "reading stopped", rather than list the file as not kept.
- **At most 100**: The app SHALL keep at most 100 of the files an e-invoice holds, and none once the 6 minutes for reading are up (REQ-003-PRS-F005), as it checks before each file; those it doesn't keep for either reason SHALL be listed in one row as not kept, with their number and the reason.

**Related URS**: REQ-003-URS-NF002 | **Rationale**: Frappe's own links send files under these names as downloads, or show them as a PDF, an image or text (Assumptions). 134 characters leave room for what Frappe adds to a name already taken, within ERPNext's 140. A line break in a name breaks the file's download.

**Definition of Done**:

- Download: fetching a received PDF and a held HTML file through the intake's links gives `Content-Disposition: attachment` and `application/octet-stream`
- Private, Extensions: a held file named `../../evil<script>.html` is stored as `evil_script_.html.bin`, private, a held `Scan.PNG` as `Scan.PNG`, and a received `invoice.rdf` as `invoice.rdf.bin`, and an XML invoice received as `invoice.rdf` is kept with its draft under a name ending in `.bin`
- File of its own: an `invoice.rdf` whose bytes Frappe holds already under that name is stored with a URL ending in `.bin`
- Names: a received name of 143 characters is cut to 134
- Names: a received name with a line break is stored with `_` in its place, and downloads, and so does a file an earlier version stored under such a name (`test_a_name_with_a_line_break_is_stored_without_it`)
- File of its own: a draft's kept file leaves the disk with the draft, beside the intake's file of the same bytes (`test_a_drafts_kept_file_goes_from_disk_with_the_draft`), and so does one an earlier version of the app stored, once the site is migrated
- File of its own: a received file and a held file an earlier version stored on the file of an e-mail's attachment of the same bytes get a file of their own on disk once the site is migrated, a kept e-invoice's row then links to its own file, and a new File of those bytes is attached to another record
- File of its own: a file whose copy fails stays as it was, logged, and the migration goes on
- `test_files_stored_before_get_a_hash_of_their_own`
- Not kept: a held PDF with JavaScript, and one cut off after 100 bytes, is listed as not kept, and the intake is Waiting
- Reading ended: a database error, and the end of the job's time, as a held file is stored give Failed, "reading stopped"
- At most 100: of 101 held files, 100 are kept and one row lists 1 further file as not kept
- At most 100: with the 6 minutes for reading up, no held file is kept, and one row lists the 2 as not kept, the time being up (`test_no_held_file_is_kept_once_the_jobs_time_is_up`)
- Private: the app has no page that shows a received or held file (inspection)
- `test_files`, in a bench

#### REQ-003-PRS-F010: Our company recognized

**Description**: The app SHALL recognize the company the e-invoice is for.

- **BT-48**: Where the e-invoice states a buyer VAT identifier (BT-48), the company SHALL be recognized by it, against the companies' tax IDs.
- **No BT-48**: Where the e-invoice states none, the company SHALL be recognized by the buyer's name (BT-44) against the companies' names; failing that, on a site with one company, it SHALL be that company, with a warning on the intake and the draft that names the buyer.
- **Wait**: Otherwise, and also where BT-48 matches no company, the intake SHALL wait for the operator to choose one.

**Related URS**: REQ-003-URS-F003 | **Rationale**: A buyer VAT identifier that isn't ours marks an invoice sent to the wrong address, or a forged one, even on a site with one company.

**Definition of Done**:

- BT-48: on a site with two companies, a BT-48 recognizes its company
- Wait: on a site with two companies, a BT-48 that matches none gives Waiting even where the buyer's name matches
- No BT-48: on a site with one company, an e-invoice without BT-48 and with an unknown buyer name gets that company and the warning
- No BT-48: on a site with two companies, an e-invoice without BT-48 gets the company its buyer's name names, and one naming neither waits (`test_two_companies_are_told_apart_by_name`)
- Wait: on a site with one company, an e-invoice with another company's BT-48 gives Waiting
- `test_company`, in a bench

#### REQ-003-PRS-F011: The supplier recognized

**Description**:

- **Steps**: The app SHALL recognize the supplier by these steps in order, going to the next only where a step finds none:
  - the seller's VAT identifier (BT-31) against the suppliers' tax IDs;
  - the seller's tax number (BT-32) against the same;
  - the seller's name (BT-27) against the suppliers' names;
  - the account (BT-84) of each credit transfer against the suppliers' bank accounts that aren't disabled, as IBAN or account number, where the e-invoice names no payee (BG-10) other than the seller.
- **Wait**: Each of these SHALL make the intake wait, with the reason:
  - a step that finds several suppliers;
  - a supplier found by name or account whose tax ID is set and is neither BT-31 nor BT-32, where the e-invoice states either;
  - no supplier found.
- **Choose**: The operator SHALL be able to choose an existing supplier on the waiting intake.
- **Tax ID**: Where the supplier recognized or chosen has no tax ID, the intake SHALL offer to record the e-invoice's BT-31, else BT-32, as its tax ID, to a user who may change that supplier and the intake, while the intake waits or has its draft; once it has its draft, only while that draft, or the last amendment of it, isn't cancelled and names that supplier; not while it waits with its draft deleted, nor where another supplier that isn't disabled holds that tax ID.
- **Sender**: The e-mail's sender SHALL NOT count.

**Related URS**: REQ-003-URS-F003 | **Rationale**: An e-mail's sender is easily forged; a stated identifier that contradicts the supplier found marks a forged invoice or a second supplier of the same name.

**Definition of Done**:

- Steps: BT-31, BT-32, the name and the account, as IBAN or as account number, each recognize their supplier (`test_an_account_number_recognizes_its_supplier`)
- Steps: a VAT identifier stored with spaces matches one stated without
- Wait: two suppliers with the same name give Waiting
- Steps: the IBAN of a disabled bank account, or of an e-invoice naming another payee, recognizes none
- Wait: a supplier found by name whose tax ID differs from BT-31 gives Waiting with both named
- Tax ID: a supplier found by name whose tax ID is empty is recognized and offered BT-31, also once its draft is made, but not once the draft names another supplier, is cancelled or deleted, nor on a closed intake, nor where another supplier holds it
- Steps: a disabled supplier isn't recognized
- Choose: the operator's choice of a supplier on a waiting intake lets it make the draft
- Tax ID: the tax ID is offered only to a user who may change the supplier
- Tax ID: once the draft is cancelled the tax ID isn't offered, and it is offered again for its amendment
- Tax ID: a supplier found by name without a tax ID, from an e-invoice that states a tax number (BT-32) and no BT-31, is offered the tax number, and recording it gives the supplier that tax ID (`test_the_tax_number_is_offered_where_no_vat_identifier_is_stated`)
- Sender: an e-invoice whose seller no step finds stays without a supplier, also where a supplier holds the e-mail's sender address (`test_the_e_mails_sender_does_not_count`)
- `test_supplier`, `test_the_intake_offers_only_what_its_user_may_do`, `test_the_tax_id_is_offered_also_once_the_draft_is_made`, `test_no_tax_id_is_offered_for_another_supplier_or_a_closed_intake`, `test_no_tax_id_is_offered_for_a_cancelled_draft_or_that_another_supplier_holds`, in a bench

#### REQ-003-PRS-F012: A supplier created by the operator

**Description**:

- **Not by the app**: The app SHALL NOT create a supplier itself.
- **Offer**: An intake waiting for its supplier, whose e-invoice names the seller (BT-27), SHALL offer an operator who may create suppliers to create one from the e-invoice: with the seller's name (BT-27) and address (BG-5), the seller's VAT identifier (BT-31), else tax number (BT-32), as tax ID, and no bank account.
- **Address**: Where the address lacks a part ERPNext requires of one — its first line (BT-35), city (BT-37) or country (BT-40) — or has a country code that REQ-001-PRS-F002 reports, the supplier SHALL be created without the address, and the intake SHALL say what is missing.

**Related URS**: REQ-003-URS-F003 | **Rationale**: A bank account taken from an invoice would silence REQ-003-PRS-F019 for the supplier's next forged one. The operator adds the address once its parts are known.

**Definition of Done**:

- Not by the app: no intake ends with a supplier the operator didn't save
- Offer, Address: the supplier created from an intake has its name, address and tax ID and no bank account, and is the intake's supplier; one whose e-invoice has no seller city (BT-37), or no street (BT-35), is created without an address, and the intake names the missing part, as it does a country code in lower case, which no code list holds
- Offer: the intake's "Create draft" then makes the draft
- Offer: creating the supplier is offered only to a user who may create suppliers, and not for an e-invoice without the seller's name
- Offer: an intake whose supplier is recognized offers no supplier to create, and creating one is refused (`test_a_supplier_is_created_only_for_an_intake_waiting_for_one`)
- `test_no_supplier_is_offered_without_the_sellers_name`, `test_supplier_from_intake`, `test_a_supplier_without_a_city_or_street_is_created_without_an_address`, `test_the_intake_offers_only_what_its_user_may_do`, in a bench

#### REQ-003-PRS-F013: The same file again

**Description**:

- **Duplicate**: An e-invoice file identical byte for byte to the e-invoice file of an intake in Draft made or Waiting SHALL give the status Duplicate, linked to that intake, and no draft.
- **Other files**: Received files other than the e-invoice file, such as the PDF beside the XML file the e-invoice was read from, or a terms-and-conditions PDF sent with each invoice, SHALL NOT count.

**Related URS**: REQ-003-URS-F005 | **Rationale**: A file of a failed or closed intake may be sent again on purpose, and is read anew; one sent again by mistake after a draft was made is stopped here or by REQ-003-PRS-F014.

**Definition of Done**:

- Duplicate: the same XML uploaded twice, with the first intake Waiting, gives Duplicate, linked
- Duplicate: the same XML uploaded again once the first intake's draft is made gives Duplicate, linked to it, and no draft (`test_a_duplicate_of_an_intake_with_its_draft_makes_no_draft`)
- Duplicate: after the first intake is closed, the same XML is read as a new one
- Other files: two e-mails with different invoices and the same terms-and-conditions PDF give two drafts
- `test_duplicates`, in a bench

#### REQ-003-PRS-F014: A known invoice number

**Description**: An e-invoice SHALL give Waiting, with a warning linking to the earlier intake, else to the purchase invoice, where its invoice number (BT-1) is already held by an intake of the same supplier that was read earlier and is in Draft made or Waiting, or by a purchase invoice of the same supplier that isn't cancelled. This holds also where the operator chooses the supplier; the operator MAY make the draft all the same.

**Related URS**: REQ-003-URS-F005 | **Rationale**: A second file with a known number may be a correction; only the operator can tell. ERPNext's own check of supplier invoice numbers is off by default; switched on, it refuses such a draft too, and REQ-003-PRS-F016 applies.

**Definition of Done**:

- a second file with the same number and supplier gives Waiting with the link, and the operator's "Create draft" makes the draft; with ERPNext's check switched on, that "Create draft" gives Waiting with ERPNext's message
- an intake doesn't name one read after it, and an older one read again names the newer one (`test_an_older_intake_read_again_names_a_newer_one`)
- a known number is found also once the operator chooses the supplier of both intakes (`test_a_number_is_known_once_the_operator_chooses_the_supplier`)
- a purchase invoice of the supplier with the number makes it known, and once cancelled no longer does (`test_a_purchase_invoice_with_the_number_makes_it_known`)
- `test_known_number`, `TestERPNextRefuses`, in a bench

#### REQ-003-PRS-F015: The draft

**Description**:

- **Draft**: Where an intake is read, its company and supplier are recognized and nothing else makes it wait, the app SHALL make the purchase invoice draft at once, and otherwise once the operator has resolved the reason and clicked "Create draft".
- **Values**: The draft SHALL hold the e-invoice files read, kept as REQ-001-PRS-F005 says, and these values, as REQ-001-PRS-F001 and REQ-001-PRS-NF001 say; for an e-invoice without lines, its lines, charges and additional discount are as REQ-003-PRS-F029 says:

| Purchase invoice | From | Where the term is absent |
| :- | :- | :- |
| Company, supplier | REQ-003-PRS-F010, REQ-003-PRS-F011 | The intake waits |
| Supplier invoice number, supplier invoice date | BT-1, BT-2 | Empty |
| Due date | BT-9, where ERPNext keeps it; where the supplier's payment terms give another date or ERPNext refuses it, ERPNext's date, with a warning on the intake and the draft naming BT-9; with a payment schedule of several rows, the latest row's, as ERPNext sets it | Not set by the app; ERPNext sets it as for a purchase invoice entered by hand |
| Currency | BT-5 | The intake waits |
| Return | The type code (BT-3) and the sign of the net total (BT-109), as REQ-003-PRS-F028 says | Not a return |
| Payment schedule | Where the e-invoice states several payment terms, or one with a partial amount (BT-X-275): a row per term, with its due date (BT-9), its partial amount as the row's payment amount, and its terms (BT-20) as the row's description, where each term has a due date and a partial amount, the due dates differ, and the amounts add up to the grand total (BT-112), which the amount due (BT-115) equals; otherwise, or where ERPNext refuses the rows, or their sum isn't exactly the draft's grand total, or rounded total, as ERPNext computes it, ERPNext's own schedule, with a warning on the draft naming the terms. A single term without a partial amount gives no rows and no warning: BT-9 and BT-20 say it. Never on a return, and never with a discount (REQ-003-PRS-F025) | ERPNext's own schedule |
| Remarks | Where any of these is stated, ERPNext's own "Against Supplier Invoice" with BT-1 and BT-2 first, which ERPNext writes only into empty remarks and its ledger entries take, then: the numbers of the invoices it names (BT-25), as those it corrects for a return and a corrected invoice (`384`), as those it refers to for any other, such as a debit note sent as an invoice; for any, the purchase order (BT-13) and the supplier's sales order (BT-14), each as stated, with its date (BT-X-147, BT-X-146) | Empty, for ERPNext to fill |
| Line: item | REQ-003-PRS-F017 | No item |
| Line: item name, description | BT-153, BT-154 | The intake waits; for the description, the item name |
| Line: supplier's part number, a field the app adds to the line | BT-155 | Empty |
| Line: the supplier's delivery note and its date, fields the app adds to the line | The line's delivery note (BG-X-83): its reference and date | Empty |
| Line: quantity | BT-129; a line of quantity 0 whose net amount (BT-131) is 0 or absent, a line of text, is left out, with a note on the draft naming the first 5 such lines by their item names and the number of further ones; an e-invoice of such lines alone makes the intake wait, naming that, as no line is left for the draft | The intake waits |
| Line: unit of measure | BT-130 (REQ-001-PRS-F002), as REQ-003-PRS-F027 says | The intake waits |
| Line: rate | As REQ-003-PRS-F027 says | — |
| Line: expense account of a line without an item | The company's "Default Cost of Goods Sold Account", with a note on the draft naming its row and the account, for the reviewer to set an item or another account | Empty |
| Line: item tax template | REQ-003-PRS-F020 | Empty |
| Charge, per document charge (BG-21) | A line without an item: item name from its reason (BT-104), else its reason code (BT-105); quantity 1; the "Default Stock UOM" of ERPNext's stock settings; rate its amount (BT-99) | — |
| Charge, per logistics charge (BG-X-42), which an EXTENDED invoice states beside its lines | As a document charge: item name from its description, else "Logistics charge"; rate its amount; its VAT category and rate give the item tax template | — |
| Additional discount | The sum of the document allowances (BT-107), on the net total | None |
| Taxes | REQ-003-PRS-F020 | — |

- **Other codes**: Any other code that REQ-001-PRS-F002 reports, other than a unit code, SHALL make the intake wait, naming the code, and the line where the code is a line's.
- **Notes**: The draft's notes and warnings, and the intake's warnings, SHALL be shown at the top of the draft until it is submitted, as of when it was made, and kept in its timeline; not on an amendment, which the reviewer made after them.
- **Submit**: The app SHALL NOT submit the draft.

**Related URS**: REQ-003-URS-F004 | **Rationale**: The company's "Default Cost of Goods Sold Account" gives a line without an item the account ERPNext requires; the reviewer corrects it.

**Definition of Done**:

- Values: for each row, a test reads an e-invoice that states the term and finds it on the draft, and with the term absent finds what the third column says.
- Values: a line of quantity 0 and net amount 0 beside a priced one is left out, with the note naming it
- Values: an e-invoice of lines of quantity 0 and net amount 0 alone waits
- Values: seven lines of quantity 0 and net amount 0 are named as five and 2 further
- `test_a_line_of_text_is_left_out`, `test_a_line_of_text_is_left_out_with_a_note`, `test_a_long_list_of_lines_left_out_is_named_in_part`, in a bench
- Values: a line without an item gives a note naming its row and the cost of goods sold account
- `test_a_line_without_an_item_is_noted`, in a bench
- Other codes: an e-invoice in a currency that isn't enabled waits, naming it, and no draft is made (`test_a_disabled_currency_waits`, in a bench)
- Values: two payment terms, each with its due date and a partial amount, adding up to the grand total, give two schedule rows with their due dates, amounts and terms, and no discount
- Values: terms whose amounts don't add up give ERPNext's schedule and a warning naming them, and so do rows ERPNext refuses and rows a cent off the draft's grand total
- Values: a single term with a Skonto and no partial amount gives no rows and no warning
- `test_payment_terms_give_the_payment_schedule`, `test_payment_terms_that_dont_add_up_leave_erpnexts_schedule`, `test_a_schedule_erpnext_refuses_leaves_erpnexts_own`, `test_a_schedule_a_cent_off_leaves_erpnexts_own`, in a bench
- Values: an e-invoice naming its purchase order and the supplier's sales order, with their dates, gives remarks starting with ERPNext's "Against Supplier Invoice" and naming both
- Values: a line's delivery note gives its reference and date on the line
- Values: an EXTENDED invoice's freight charge gives a line with the freight's amount and the item tax template of its VAT category, and the draft's totals match the e-invoice's
- `test_orders_delivery_notes_and_logistics_charges_reach_the_draft`, in a bench
- Values: a due date later than the supplier's payment terms allow gives ERPNext's due date and the warning naming BT-9
- Values: a freight charge gives a line named after its reason, in the Default Stock UOM, with the company's Default Cost of Goods Sold Account
- Notes: the draft's notes, as a line without an item, and the intake's warnings show at the top of the draft until it is submitted, as stated, and not on its amendment (`test_the_drafts_notes_show_at_its_top`, in a bench)
- Draft: an e-invoice whose company and supplier are recognized is Draft made once read, without "Create draft"
- Values: the draft has the e-invoice attached
- Submit: no draft is ever submitted by the app
- `test_draft`, in a bench

#### REQ-003-PRS-F027: Units and rates of the lines

**Description**:

- **Unit**: The unit of measure SHALL be the one that carries the unit code in the code list; where several do, the one among them that is the recognized item's stock unit or one of its conversion units. Where none is left, or several still are, the intake SHALL wait, and the operator SHALL be able to pick the unit for that code on the intake, which names the code by its name in the list of units.
- **Stock unit**: A line without an item, and a charge, SHALL have its unit of measure as its stock unit, at a conversion factor of 1, so that ERPNext takes a quantity the unit allows, such as 1.5 hours.
- **No conversion**: Where a recognized item has neither the line's unit as its stock unit nor a conversion for it, and ERPNext counts one of the unit as one of the stock unit, the draft SHALL say so, naming its row, the unit and the stock unit.
- **Rate**: The rate SHALL be the net price (BT-146) divided by its base quantity (BT-149, else 1), where that rate times the quantity, with the sign ERPNext stores it with, rounded to the precision of ERPNext's line amounts by the site's rounding method, as ERPNext then computes the line's amount, gives the line's net amount (BT-131). Otherwise, the rate SHALL be the net amount divided by the quantity, at the rate field's precision, and reported as REQ-001-PRS-NF001 says where it had to be rounded.
- **ERPNext's amount**: Where ERPNext's amount of a line whose rate isn't reported, as ERPNext computed it on the draft, differs from the line's net amount all the same, the draft SHALL say so, naming its row and both amounts.
- **Rows**: While the intake waits, it SHALL name a line by its place among the e-invoice's lines, lines of text included, as the intake shows them. On the draft, its notes SHALL name a line by its row there, which leaves out the lines of text, so that the same line can have two numbers.

**Related URS**: REQ-003-URS-F004 | **Rationale**: A supplier rounds each line's net amount, so that a price times a quantity of a fraction, as 0.25 hours, is rarely the net amount exactly. ERPNext rounds a line's amount by the site's rounding method: its default rounds a half cent up, and a negative one toward 0, where the supplier rounds away from it; Banker's Rounding, which Frappe's setup wizard sets, rounds a half cent to the even cent. ERPNext multiplies the rate by the quantity in floating point, so that with Commercial Rounding or Banker's Rounding a half cent can come out a cent off the exact result, as 0.7 at 10.45 gives 7.31 with Commercial Rounding; the amount ERPNext computed on the draft shows it. ERPNext counts a unit its item has no conversion for as one of its stock unit, refusing it only for a stock item, so that a service item's quantity can be off by the factor the conversion would have.

**Definition of Done**:

- Rate: a line of 3 at a net price of 250.00 per 100, net amount 7.50, gives the rate 2.50
- Rate: a line of 3 at 3.33, net amount 10.00, gives the rate 3.33 and the report naming BT-131 and the field
- Rate: a line of 0.25 at 85.50, net amount 21.38, gives the rate 85.50 and no report
- Rate: a line of 0.25 at 85.50, net amount 21.38, gives on a credit note the rate 85.52, its net amount per the quantity, as ERPNext's default rounding rounds the negative half cent toward 0
- Rate: with Banker's Rounding, which Frappe's setup wizard sets, a line of 0.5 at 85.25, net amount 42.63, gives the rate 85.26, its net amount per the quantity
- Rate: with Banker's Rounding, a line of 1.75 at 85.50, net amount 149.63, gives the rate rounded with the report naming BT-131
- Rate: with Banker's Rounding, a credit note of 0.25 at 85.50, net amount 21.38, gives the rate 85.50
- Rate: with Banker's Rounding, an invoice of −0.25 at 85.50 with a net total of −21.38 gives the rate 85.50
- Rate: with Commercial Rounding, the credit note of 0.25 at 85.50, net amount 21.38, gives the rate 85.50 too
- `test_a_price_times_a_fraction_keeps_the_price`, `test_the_sites_rounding_decides_the_rate`
- Rate: with Banker's Rounding set on the site, a line of 0.5 at 85.25, net amount 42.63, gives the draft the rate 85.26
- Rate, ERPNext's amount: with Commercial Rounding, a line of 0.7 at 10.45, net amount 7.32, keeps the rate 10.45, and ERPNext's amount of 7.31 gives the note naming the line and both amounts
- `test_the_sites_rounding_decides_the_draft_rate`, `test_a_line_erpnext_computes_otherwise_is_noted`, in a bench
- Rows: an e-invoice whose second line, after a line of quantity 0 and net amount 0, has no unit code waits naming row 2
- `test_a_line_of_text_is_left_out`
- Unit: with "Nos" and "Stk" both carrying `H87`, a line of an item whose stock unit is "Stk" gets "Stk", and a line without an item gives Waiting, naming `H87` by its name in the reason and the row to pick in; the operator's pick of "Nos" then makes the draft (`test_the_unit_to_pick_is_named`, in a bench)
- Unit: a line whose code no unit carries waits, and the operator's pick of a unit makes the draft (`test_a_unit_code_from_the_file_is_escaped_and_cut`, in a bench)
- Stock unit: a line of 1.5 `HUR` without an item gives a line of 1.5 hours whose stock unit is the hour, at a conversion factor of 1
- No conversion: a line of hours of a recognized service item whose stock unit is "Nos" and that has no conversion for the hour gives the note naming the line, the hour and "Nos" (`test_a_unit_the_item_has_no_conversion_for_is_noted`, in a bench)

#### REQ-003-PRS-F028: Type of document

**Description**:

- **Invoice**: An e-invoice with the type code (BT-3) `380` SHALL give an invoice.
- **Return**: A credit note, that is an e-invoice whose type code Haflinger reports as a credit note (HAFL-REQ-001-PRS-F007), SHALL give a return against no purchase invoice, with its quantities and its additional discount negative, as ERPNext stores them. An e-invoice of type `380` or `384` whose net total (BT-109) is negative SHALL also give such a return, with its quantities as stated.
- **Negative credit note**: A credit note whose net total is negative already SHALL make the intake wait, naming its type code and net total, as the app can't tell which sign the supplier meant.
- **Other type code**: Any other type code SHALL make the intake wait, naming the code and that "Create draft" makes an invoice of it; the operator MAY make the draft all the same, as an invoice, with "Create draft" while the intake's reason names the code. Where the intake waited for something else first, or its draft was deleted, the operator's first "Create draft" SHALL make it wait naming the code, as above, and the intake SHALL say to check the type code; the next "Create draft" makes the invoice. A corrected invoice (`384`) with a positive net total SHALL wait in the same way, also naming the invoices it corrects (BT-25), to be checked for being booked already.

**Related URS**: REQ-003-URS-F004 | **Rationale**: ERPNext refuses a return against an invoice whose items, quantities or exchange rate differ, as they do for a credit note for a price reduction; the corrected invoice's number in the remarks lets the reviewer find that invoice. German suppliers often correct an invoice with a negative one rather than a credit note. The operator's word on the type code is the reason that names it: where a later wait, as a unit to pick, replaces that reason, the next "Create draft" names the type code again, one click more for a rare invoice.

**Definition of Done**:

- Negative credit note: a credit note with a negative net total waits, naming its type code and net total (`test_a_credit_note_with_a_negative_net_total_waits`)
- Other type code: a corrected invoice (`384`) correcting R-1 waits, naming R-1 and "Create draft", whose draft's remarks name R-1
- `test_a_corrected_invoice_names_what_it_corrects`, in a bench
- Other type code: a corrected invoice (`384`) correcting R-1 from a supplier not recognized, with the supplier then chosen, waits at the operator's first "Create draft", naming `384` and R-1, and saying to check the type code, and the next makes an invoice of it; once that draft is deleted, the next "Create draft" names them again, and the one after makes the invoice anew (`test_create_draft_names_the_type_code_first`, in a bench)
- Other type code: an e-invoice of type `389` waits naming `389`, and "Create draft" makes an invoice of it (`test_another_type_code_waits_and_the_operator_makes_the_draft`, in a bench)
- Return: a credit note `381` naming invoice `RE-1001` gives a return against no purchase invoice, with negative quantities, an allowance of 20.00 as an additional discount of −20.00, and `RE-1001` in its remarks (the mapping's `test_a_credit_note_gives_a_return_with_negative_quantities_naming_what_it_corrects`)
- Invoice: an invoice `380` naming `RE-1001` gives an invoice that refers to `RE-1001` in its remarks
- Return: an invoice `384` with a negative net total gives a return
- Other type code: an invoice `384` with a positive net total gives Waiting naming the code

#### REQ-003-PRS-F029: E-invoice without lines

**Description**: An e-invoice without lines, as Factur-X MINIMUM and BASIC WL allow, SHALL give a draft of one line per group of its VAT breakdown (BG-23), in the e-invoice's order, at the group's taxable amount (BT-116), with the group's VAT category and rate (BT-118, BT-119) for its item tax template (REQ-003-PRS-F020); and, without a breakdown, of one line at its total without VAT (BT-109). Such a line SHALL have no item, quantity 1 (−1 on a return), ERPNext's "Default Stock UOM", and an item name naming the invoice number (BT-1) and, from a group, its VAT category and rate. The document allowances and charges (BG-20, BG-21) SHALL then give neither an additional discount nor lines, as the groups' taxable amounts hold them. The draft SHALL say that the e-invoice states no lines, so that the reviewer checks it against the e-invoice's readable copy, such as the PDF. An e-invoice with neither lines nor a total without VAT SHALL make the intake wait, naming both, and so SHALL an e-invoice without lines whose VAT breakdown has a group without its taxable amount, naming the group, as the draft can't tell that group's share of the net total. A finding on a group's taxable amount SHALL name the lines' rate as its field (REQ-003-PRS-F006).

**Related URS**: REQ-003-URS-F004 | **Rationale**: Which codes mean a credit note is format knowledge, which belongs in Haflinger, and so is which profile allows an e-invoice without lines: the app goes by the lines it reads. Factur-X MINIMUM and BASIC WL state an invoice's totals without its lines; in Germany, a supplier may send such an invoice, as an invoice other than an e-invoice, during the transition to e-invoices, and Haflinger's German VAT check reports it so (`HAFL-DE-PROFILE`), a blocking finding the reviewer confirms (REQ-003-PRS-F022).

**Definition of Done**:

- an e-invoice without lines whose VAT breakdown holds `S` at 19 % on 200.00 and `S` at 7 % on 100.00, with a document allowance, gives two lines of 200.00 and 100.00 named after the invoice number, the category and the rate, with the item tax template of their rate, no additional discount, the note that the e-invoice states no lines, and the draft's totals matching the e-invoice's
- an e-invoice without lines and without a breakdown gives one line at its total without VAT
- a credit note without lines gives a return of −1
- an e-invoice with neither lines nor a total without VAT waits, naming both, and one with a group without its taxable amount waits, naming the group and no row
- an invoice number holding `<` is written into the line's name and description as their fields keep text, once
- a finding naming BT-116 names the Rate of the draft's lines where the e-invoice states no lines, and no field where it does (the mapping's `test_a_finding_on_a_groups_taxable_amount_names_the_rate_without_lines`)
- `test_an_e_invoice_without_lines_gives_a_draft_of_its_totals`, in a bench; the mapping's, `tests/test_purchase_invoice.py`

#### REQ-003-PRS-F016: What ERPNext refuses

**Description**:

- **Refused**: Where ERPNext refuses to save a draft the app makes, the intake SHALL wait with ERPNext's message, and no draft SHALL remain.
- **Permissions**: Where it refuses the draft for the permissions of the user it is made for, as a draft the reading makes for the user who queued it, the uploader or the operator who clicked Read again, the message SHALL give ERPNext's reason where ERPNext gives one, such as the supplier the user may not make it for, and SHALL name that user.

**Related URS**: REQ-003-URS-F004 | **Rationale**: ERPNext checks more than this spec lists, such as a missing expense account and its own check of invoice numbers. It does save a draft with a negative line among positive ones; the totals check and the reviewer see that line (read in ERPNext 16 on 2026-12-06). Where the cause is in ERPNext, the operator fixes it and creates the draft again; where it is in the e-invoice, the operator enters the invoice by hand and closes the intake. Named, the user can be given the right, or one who has it creates the draft.

**Definition of Done**: each of these gives Waiting with ERPNext's message and no draft:

- Refused: a line without an item for a company without a Default Cost of Goods Sold Account
- Refused: with ERPNext's check of supplier invoice numbers switched on, a known invoice number the operator makes the draft of
- Permissions: a draft a user may not make for its supplier names the supplier and the user, not only that permission is refused
- `test_erpnext_refuses`, `test_a_draft_refused_for_permissions_says_why_and_whose`, in a bench

#### REQ-003-PRS-F017: The items recognized

**Description**:

- **Steps**: The app SHALL recognize a line's item by these steps in order, going to the next only where a step finds none: the seller's item identifier (BT-155) against the items' supplier part numbers for that supplier; the buyer's item identifier (BT-156) against the item codes; the standard identifier (BT-157) against the items' barcodes. Each step SHALL compare exactly, letter case and spaces included.
- **Items that count**: An item that is disabled, isn't a purchase item or has variants doesn't count: a step that finds only such items finds none.
- **Several**: A step that finds several items that count SHALL leave the line without an item.
- **None recognized**: A line without a recognized item SHALL have none.
- **Rate**: A line with a recognized item SHALL keep the e-invoice's rate, whatever ERPNext's price lists and pricing rules say.

**Related URS**: REQ-003-URS-F003

**Definition of Done**:

- Steps: each of the three identifiers recognizes its item
- Steps: an item code, and a supplier part number, in another letter case recognize no item (`test_an_item_erpnext_does_not_buy_or_a_code_in_other_case_is_not_recognized`, `test_a_part_number_another_item_has_in_other_case_is_learnt`)
- None recognized: an unknown one leaves the line without an item
- Several: a supplier part number two items carry leaves the line without an item
- Items that count: the barcode of a disabled item leaves the line without an item
- Items that count: the code of an item that isn't a purchase item leaves the line without an item
- Items that count: the code of an item that has variants leaves the line without an item (`test_an_item_that_has_variants_is_not_recognized`)
- Items that count: a supplier part number of a disabled item, with the line's barcode on another item, gives that item
- Rate: a recognized item with a buying price of its own keeps the e-invoice's rate
- `test_items`, in a bench

#### REQ-003-PRS-F018: Supplier part numbers learnt

**Description**:

- **Record**: When a purchase invoice made from an intake is submitted, the app SHALL record the supplier's item number that each line with an item keeps (REQ-003-PRS-F015) as that item's supplier part number for the supplier, where:
  - the item has none for the supplier yet,
  - no other item that counts (REQ-003-PRS-F017) has that number for the supplier, and
  - the submitting user may edit the item.
- **Note**: Where it records one, it SHALL note the purchase invoice on the item.

**Related URS**: REQ-003-URS-F003 | **Rationale**: The reviewer who sets an item on a line teaches the app the supplier's number for it; the note shows where an item's part number came from. A number two items that count had for one supplier would recognize neither (REQ-003-PRS-F017); one a disabled item has, as one replaced, recognizes none, so the new item learns it.

**Definition of Done**:

- Record, Note: after the reviewer sets an item on a line without one and submits, the next e-invoice with that identifier recognizes it, and the item notes the purchase invoice
- Record: an item with a part number for the supplier keeps it
- Record: a number another item has for the supplier stays with that item alone, unless that item is disabled, also where that item, or the line, holds it as received, with a `<` before a letter (REQ-003-PRS-NF004)
- Record: a number another item holds only in another case, which doesn't recognize it, is learnt (`test_a_part_number_another_item_has_in_other_case_is_learnt`)
- Record: a user who may not edit the item submits without the number recorded
- `test_part_numbers`, in a bench

#### REQ-003-PRS-F019: The IBAN warning

**Description**:

- **Warning**: Where an e-invoice asks for payment by credit transfer to an account (BT-84) that none of the supplier's bank accounts that aren't disabled holds, as IBAN or account number, its payment means isn't one that REQ-003-PRS-F024 names, and it asks for a payment, being no credit note and with an amount due (BT-115) above 0, the intake and the draft SHALL show a warning naming the account, and naming the payee (BG-10) where the payee isn't the seller.
- **Add**: The warning SHALL offer an operator who may create bank accounts to add the account to the supplier, once the operator has confirmed — on the intake while it waits or has its draft, but not while it waits with its draft deleted, nor once its draft, or the last amendment of it, is cancelled or names another supplier; on the purchase invoice made from the intake and on each amendment of it, until that one is cancelled, and on none of them while the intake is closed — in a dialog that says why an account changed by an invoice is to be checked with the supplier by other means; adding it ends the warning for this and later e-invoices.
- **Bank**: The bank account SHALL come with the bank whose BIC is the one the e-invoice states for the account (BT-86), where there is one; else the dialog SHALL say to choose the bank, and that a System Manager adds a bank that is missing.

**Related URS**: REQ-003-URS-F006

**Definition of Done**:

- Warning: an e-invoice with an IBAN the supplier has shows no warning
- Warning: one with another IBAN shows it on intake and draft
- Warning: one whose IBAN is only on a disabled bank account shows it on intake and draft
- Warning: one for a supplier without bank accounts shows it on intake and draft
- Warning: one with two accounts, one unknown, names that one
- Warning: a credit note with an unknown IBAN shows none, nor does an invoice with an amount due of 0 (the mapping's `test_a_credit_note_asks_for_no_payment`)
- Warning: one paid to a payee other than the seller names the payee on the intake (`test_the_warning_names_another_payee`)
- Warning: one with the payment means `59` warns of the direct debit alone, not of the IBAN (`test_an_invoice_collected_warns_only_of_that`)
- Add: after the operator adds the account from the warning, on the intake or the draft, the next e-invoice with it shows none
- Add: adding the account is offered only to a user who may create bank accounts
- Add: it is offered on an intake in Draft made, but not once its draft names another supplier, nor on a closed intake, nor on a cancelled draft or an amendment of it while the intake is closed, while the warning stays
- Add: it is offered on a waiting intake, but not once it is closed or its draft deleted
- Add: on an intake whose draft is cancelled, it is offered again once an amendment of the draft names the supplier
- `test_no_bank_account_is_offered_for_another_supplier_or_a_rejected_invoice`, `test_a_waiting_intake_offers_the_account_until_rejected`, in a bench
- Add, Bank: the dialog says why an account changed by an invoice is to be checked with the supplier by other means, and, without the bank of the BIC, to choose the bank, which a System Manager adds (inspection)
- Bank: the account comes with the bank of its BIC, also written in 8 characters, and none where no bank has it
- `test_the_bank_of_the_bic_is_offered`, `test_iban_warning`, `test_the_intake_offers_only_what_its_user_may_do`, in a bench; the mapping's `test_accounts_the_supplier_doesnt_hold_are_named_with_another_payee`

#### REQ-003-PRS-F020: The taxes

**Description**:

- **Purchase template**: The draft's purchase taxes and charges template SHALL be the company's template linked (REQ-001-PRS-F003) to the VAT category of the VAT breakdown group (BG-23) with the largest taxable amount (BT-116), the first in the e-invoice's order among groups with equal amounts; where several templates are linked and the category is `S`, the one holding the group's rate (BT-119).
- **Default**: Where several are linked and the category isn't `S`, the purchase template SHALL be the company's default template ("Default" ticked) among them, whatever rates they hold; within `S`, where none or several of them hold the rate, it SHALL be the default among those holding the rate, or, where none holds it, among those that hold no rate other than 0.
- **Item tax templates**: Each line and charge whose category (BT-151, BT-102) differs from that group's, or, within `S`, whose rate (BT-152, BT-103) that template doesn't hold, SHALL get the company's item tax template that is linked to its category and, within `S`, holds its rate.
- **`AE` or `K`**: A line in `AE` or `K`, whose VAT the buyer owes at a rate the e-invoice doesn't state, SHALL get no item tax template where the purchase template holds no rate other than 0; the intake and the draft SHALL then say that the reviewer chooses the item tax template.
- **Other categories**: Where an e-invoice has lines in `AE` or `K` and lines in other categories, the intake and the draft SHALL say that the reviewer checks each line's item tax template.
- **Item's own template**: Where ERPNext sets a recognized item's own item tax template, or its rates, over the one this requirement chose, the intake and the draft SHALL say so for that line.
- **Setting**: Where ERPNext adds tax rows for the accounts of the lines' item tax templates ("Automatically add Taxes and Charges from Item Tax Template" in the Accounts Settings, on unless set), and the draft's VAT then differs from the e-invoice's, the intake and the draft SHALL say so, naming the setting.
- **No template**: Where no template fits, or several do and none of them is the default, the field SHALL stay empty, and the intake and the draft SHALL say why, naming the category, with its name, and rate.

Disabled templates SHALL NOT count.

**Related URS**: REQ-003-URS-F004 | **Rationale**: The same links the outgoing direction reads (REQ-001-PRS-F003), read the other way. The rate decides only within `S`: a reverse-charge invoice (`AE`) states 0 %, while the buyer's templates hold 19 % and −19 %; one purchase template books either that VAT or the other, so that an invoice mixing them needs the reviewer. ERPNext's German setup names seven accounts in each item tax template, all at its rate, so that the setting's rows charge 133 % on a line at 19 % and 49 % on one at 7 %; the [install guide](../guides/install.md) has it switched off there. A setup with a purchase template per rate needs it on, as it books the other rates through it. ERPNext's form adds the setting's rows too, as it inserts the invoice; and ERPNext fills a recognized item's own item tax template in where it has one. ERPNext's German setup keeps its rates in item tax templates and its purchase templates at 0 % (read in ERPNext 16 on 2026-12-06); other setups have a purchase template per rate; both fit. The German setup has several purchase templates of one category, as for domestic supplies and for other services, none holding a rate; the company's default is the one the user chose for an invoice entered by hand.

**Definition of Done**:

- Purchase template, Item tax templates: with ERPNext's German setup, an e-invoice at 19 % `S` gets the purchase template linked to `S` and on its line the item tax template linked to `S` holding 19 %, and ERPNext computes its VAT
- Item tax templates: with a purchase template holding 19 %, one with lines at 19 % and 7 % gets that template, and only the 7 % line and a 7 % charge get the item tax template holding 7 %
- `AE` or `K`: one at 0 % `AE`, and one at 0 % `K`, gets the template linked to its category and, with ERPNext's German setup, the note that the reviewer chooses the item tax template (`test_reverse_charge_gets_the_template_linked_to_its_category`)
- Other categories: an `AE` line beside lines at 19 % `S` gets the note that the reviewer checks each line, whatever templates are linked
- Other categories: an `S` line beside lines in `AE` gets the note that the reviewer checks each line, whatever templates are linked
- Item's own template: an item whose own template is the one for 19 %, on a line at 7 %, gets the note naming its row
- Setting: with the setting on, ERPNext's German setup's 133 % makes the intake and the draft name the setting (`test_taxes_erpnext_adds_from_the_item_templates_are_named`), and with it off they don't; with it on and a purchase template per rate, a draft whose VAT agrees with the e-invoice's doesn't name it, also where the e-invoice has a rounding amount (BT-114) the draft doesn't make (`test_a_template_per_rate_leaves_only_other_rates_to_item_templates`)
- No template: one at `Z` with no linked template gets none and the reason, naming `Z` by its name, on the intake and the draft
- No template: a disabled purchase template linked to `AE` doesn't count, and the intake says why (`test_a_disabled_template_does_not_count`)
- Purchase template: of two groups of equal taxable amount, the first in the e-invoice's order gives the template (the mapping's `test_the_main_vat_group_has_the_largest_taxable_amount`)
- Default: of two purchase templates linked to `S`, both at 0 %, the default one
- No template: of two purchase templates linked to `S`, both at 0 %, without a default neither, naming both
- Default: at 16 %, neither of a default one holding 19 % and one at 0 %
- Default: of two purchase templates linked to `AE`, the default holding 19 % and −19 % and the other at 0 %, the default (`test_outside_s_the_default_is_taken_whatever_its_rates`)
- `test_taxes`, `test_a_category_without_a_template_says_so`, `test_of_several_templates_the_default`, in a bench

#### REQ-003-PRS-F021: The totals check

**Description**: Once ERPNext has computed the draft, the app SHALL compare the following and show each difference on the draft with both values, until the draft is submitted:

- the draft's net total, total taxes and grand total with BT-109, BT-110 and BT-112, for a return in the signs ERPNext stores;
- where the e-invoice states its VAT in the company's currency (BT-6, BT-111), the draft's total taxes in the company's currency with BT-111; and
- where it states its amount due (BT-115), the draft's rounding adjustment with its rounding amount (BT-114), 0 where it states none.

**Related URS**: REQ-003-URS-F008 | **Rationale**: In another currency ERPNext converts at its own exchange rate, while the VAT the supplier owes and the buyer deducts is the one BT-111 states. ERPNext's outstanding amount is its rounded total, the grand total plus its rounding adjustment, while the amount due is the grand total plus BT-114 (less BT-113, which REQ-003-PRS-F024 warns of): their roundings differing, the two differ.

**Definition of Done**:

- a draft that matches shows no difference
- one whose tax template the reviewer changes to another rate shows the differing totals with both values
- a USD invoice whose BT-111 differs from ERPNext's converted tax shows that difference
- one with a rounding amount of 0.40 that ERPNext doesn't round shows the rounding adjustment with both values
- a credit note that matches shows no difference, its totals compared in ERPNext's signs (`test_a_credit_notes_totals_are_compared_in_erpnexts_signs`)
- once submitted, a draft whose totals differ shows no difference (`test_the_totals_that_differ_show_only_until_the_draft_is_submitted`)
- an amount due without a rounding amount is compared with a rounding adjustment of 0, and none is compared without an amount due (the mapping's `test_the_rounding_is_checked_where_the_amount_due_is_stated`)
- `test_totals`, `test_a_rounding_erpnext_doesnt_make_is_shown`, in a bench

#### REQ-003-PRS-F022: Findings confirmed before submit

**Description**:

- **Tick**: A purchase invoice made from an intake with a blocking finding, in any of REQ-003-PRS-F006's lists, SHALL be submitted only once a user has ticked "Findings checked" on it, which its top and the refusal say, naming the tab "E-Invoice".
- **Record**: The app SHALL record that user and the time, read-only.
- **Amendment**: An amendment of such a purchase invoice SHALL need the tick again.

**Related URS**: REQ-003-URS-F007

**Definition of Done**:

- Tick: submitting such a draft without the tick is refused with the reason, naming the tab, which the draft's top names too
- Tick, Record: with it, the submit completes and shows the user and time, in fields that are read-only
- Record: a user and time a save sends are replaced by the app's, and clearing the tick clears them (`test_the_user_and_time_are_the_apps_to_record`)
- Tick: a draft from an e-invoice with only warnings submits without the tick
- Tick: one with a `HAFL-VALUE` error, or with "no verdict", needs it
- Amendment: the amendment of a cancelled one needs it anew
- `test_findings_checked`, in a bench

#### REQ-003-PRS-F023: Submitted with its e-invoice

**Description**:

- **Submit**: A purchase invoice made from an intake SHALL be submitted only while its kept e-invoice is attached and matches its checksum (REQ-001-PRS-F007).
- **Attach**: The app SHALL attach the intake's e-invoice to an amendment of the purchase invoice as REQ-001-PRS-F005 says.
- **Amend another**: A purchase invoice that is made to amend another, as it is inserted or by a later change, SHALL be refused unless its user may read the invoice it amends; one that amends an invoice leading to an intake SHALL be refused on any save where the two aren't of the same company.

**Related URS**: REQ-003-URS-F004 | **Rationale**: Through Frappe, a draft's kept e-invoice is deleted only with the draft (REQ-001-PRS-F006); outside Frappe, on the server or in the database, the e-invoice can still go missing or change. ERPNext doesn't copy it to an amendment. Frappe checks neither that a user may read the invoice a new one says it amends, nor its company, so an amendment made through Frappe's API could otherwise take another company's e-invoice, what its intake read and the name of its amendment. Checking every amendment, not only those leading to an intake, keeps the refusal from telling which invoices came from an e-invoice.

**Definition of Done**:

- Submit: a draft whose e-invoice went missing outside Frappe is refused at submit, saying it is missing, and one whose file was changed on disk, saying it changed since it was kept
- Attach: the amendment of a cancelled one has the e-invoice attached and submits
- Attach: one whose intake's e-invoice is gone, as its record or its bytes on disk, or is no longer the intake's own private file, is made without it and refused at submit (`test_an_amendment_without_the_intakes_e_invoice_is_refused_at_submit`, in a bench)
- Amend another: an amendment, made through Frappe's API, of another company's cancelled purchase invoice, or of one of the same company the user may not read, is refused and keeps no e-invoice, and so is a saved draft made to amend one later, and an amendment whose company is changed
- `test_submit_with_einvoice`, `test_an_amendment_of_an_invoice_elsewhere_is_refused`, in a bench

#### REQ-003-PRS-F024: Paid or collected already

**Description**: Where the e-invoice states an amount paid (BT-113) above 0, or, where it asks for a payment (REQ-003-PRS-F019), the payment means (BT-81) is a direct debit (`49`, `59`), a card (`48`, `54`, `55`) or cash (`10`), the intake and the draft SHALL show a warning naming the amount paid or the payment means, with its name, and, for cash, SHALL say to check whether it was paid already.

**Related URS**: REQ-003-URS-F005 | **Rationale**: ERPNext shows the grand total as outstanding; an invoice the supplier collects by direct debit, or that was paid in advance or in cash, would otherwise be paid a second time. A credit note asks for no payment, so the supplier collects nothing by it. The difference between the grand total and the amount due also holds the rounding amount (BT-114), so it doesn't tell what was paid.

**Definition of Done**:

- an e-invoice with a prepaid amount, and one with the means `59`, each show the warning on intake and draft, the latter naming `59` by its name
- one with the means `58` and nothing prepaid shows none
- one with the means `10` warns to check whether it was paid in cash
- one with a card's means, `48`, `54` or `55`, warns that the supplier collects it, and of no account to pay to (the mapping's `test_a_card_payment_is_collected_already`)
- a credit note with the means `59` shows none
- `test_paid_warning`, `test_a_credit_note_asks_for_no_payment`, in a bench

#### REQ-003-PRS-F025: Skonto

**Description**:

- **Discounts**: Where the payment terms (BT-20), of any of the e-invoice's payment terms, state a discount for early payment in XRechnung's form, as Haflinger reads it (HAFL-REQ-001-PRS-F008), the intake and the purchase invoice made from it SHALL show each such discount: its percentage, its base amount where stated, its days, and, where the invoice date (BT-2) plus the days gives a date, that date as its last day.
- **Warning**: The draft, including the amendment of a cancelled purchase invoice, SHALL show a warning until it is submitted, naming BT-20 and the percentage and last day of the discount that ends first among those whose last day isn't past, while all of these hold:
  - each such discount has a last day, a percentage above 0, and no base amount or one equal to the amount due (BT-115);
  - the amount due equals the grand total (BT-112);
  - the draft isn't marked as paid and has a payment schedule;
  - no row of the schedule has the discount type "Percentage", that percentage as the discount and that day as the discount date;
  - and that day isn't past.
- **What to enter**: The warning SHALL say what to enter: the discount type "Percentage", the percentage as the discount and the last day as the discount date. Where no row is due on that day or later, it SHALL also say to move a row's due date there. The app SHALL NOT set a discount on the payment schedule itself.

**Related URS**: REQ-003-URS-F004 | **Rationale**: ERPNext takes a schedule row's discount off a payment made from the invoice by the row's discount date, as a percentage of the grand total. That discount is the supplier's Skonto only where the Skonto applies to the whole amount due and nothing was paid in advance (BT-113) or rounded off; the reviewer takes other discounts at payment, from what the purchase invoice shows. A row holds one discount, so where there are several, the warning names the first; ERPNext keeps no discount date on a row whose discount is 0. The reviewer sees whether the discount fits and enters it, as for an invoice entered by hand; the warning keeps a Skonto from being forgotten, even where ERPNext's form makes the schedule anew after a change of dates or payment terms. ERPNext refuses a discount date after the row's due date, which is the posting date where neither BT-9 nor the supplier's payment terms give one. A return and an opening purchase invoice have no schedule; a purchase invoice marked as paid has a schedule that ERPNext makes anew, without a discount, each time it is saved (read in ERPNext 16.55.0 on 2026-12-06).

**Definition of Done**:

- Discounts, Warning, What to enter: An e-invoice dated 2026-11-02, due 2026-12-02, with `#SKONTO#TAGE=10#PROZENT=2.00#` shows 2 %, 10 days and 2026-11-12 on the intake and the draft; the draft's schedule has no discount, and the draft shows the warning naming BT-20, 2 % and 2026-11-12, as the discount and the discount date to enter; once the reviewer enters "Percentage", 2 and 2026-11-12 on the row, the warning is gone, and the submitted purchase invoice and its amendment show the Skonto; with `#BASISBETRAG=` set to the amount due, the same.
- Warning: With the supplier's payment terms template, once the schedule is replaced by the template's rows, as ERPNext's form does on a change of the posting date, the warning is back, unless the template's rows give 2 % and 2026-11-12; where they give 3 %, the warning shows.
- What to enter: One dated today, without BT-9, from a supplier without payment terms, shows the warning saying to move the due date.
- Discounts, Warning: One with `#SKONTO#TAGE=8#PROZENT=3.00#` and `#SKONTO#TAGE=14#PROZENT=2.00#` shows both, and the warning names 3 % and the eighth day; after the eighth day, 2 % and the fourteenth; after that, none (`test_a_past_skonto_gives_no_warning`, `test_a_past_skonto_shows_without_a_warning`, in a bench).
- Discounts, Warning: Each of these shows its discounts and no warning:
  - a base amount less than the amount due;
  - an amount paid in advance;
  - a credit note;
  - a draft marked as paid;
  - `TAGE=999999999`, shown without a last day.
- Discounts, Warning: One without such a line shows no Skonto and no warning, even where the supplier's payment terms give a discount (`test_skonto`, in a bench).
- Warning: The amendment of a cancelled one shows the warning again once its row's discount is cleared (`test_skonto`, in a bench).

#### REQ-003-PRS-F026: The purchase invoice's box

**Description**:

- **Box**: A purchase invoice made from an intake, or amended from one, SHALL show what the app says of it in one box at the top of its form, in the look of the sales invoice's (REQ-002-PRS-F018):
  - the e-invoice's findings and the note to tick "Findings checked" (REQ-003-PRS-F006, REQ-003-PRS-F022);
  - the draft's notes and the intake's warnings (REQ-003-PRS-F015);
  - the warnings of REQ-003-PRS-F019 and REQ-003-PRS-F024;
  - the Skonto and its warning (REQ-003-PRS-F025);
  - the totals that differ (REQ-003-PRS-F021);
  - and the intake, as a link where the user may read it.
- **Field lines**: A line about a field of the purchase invoice SHALL begin with that field, as a link that leads to it, on its tab, or to its section where the form hides it, as ERPNext does a total it doesn't use: each total that differs; "Findings checked"; and the payment schedule, in the warning of a Skonto it doesn't hold. Where the user may not change the purchase invoice, such a line SHALL say what is missing rather than the step, and name who may take it, by role; a field the site lacks gives the line without a link.
- **Colours**: The box SHALL be orange where it shows a finding, a note or a warning, and blue where it shows only the Skonto.
- **Green line**: A draft with none of these SHALL say in one green line, as it is saved, that the e-invoice has no findings and that its totals agree with the draft's, with the intake; a submitted or cancelled one with none shows no box.

**Related URS**: REQ-003-URS-F004, REQ-003-URS-F007, REQ-003-URS-F008 | **Rationale**: The e-invoice is the supplier's, and the reviewer checks the draft rather than fills it in, so the box needs no check of its own, as the sales invoice's runs. A line that leads to its field saves looking for it among the form's tabs; the green line tells a draft that was checked from a form where the check didn't show.

**Definition of Done**:

- Field lines: a draft whose tax template the reviewer changes to another rate shows Total Taxes and Charges and Grand Total, each leading to its field of the draft
- Field lines: a draft from an e-invoice with a blocking finding names "Findings checked", leading to it
- Field lines: the Skonto's warning leads to the payment schedule
- Box, Field lines: for a Purchase User, who may read the draft but neither change it nor read the intake, each such line names the role Accounts User, the tick and the Skonto's warning say what is missing without the step, and the intake has no link
- Field lines: a field the site lacks gives the line without a link
- Field lines: a matching draft from an e-invoice without findings shows no line about a field, only the green line
- Box: a draft shows its findings and the note to tick "Findings checked", its notes, the warnings of the IBAN and of what was paid already, the Skonto and its warning, the totals that differ and the intake (`test_the_drafts_notes_show_at_its_top`, `test_iban_warning`, `test_paid_warning`)
- Box: the amendment of a cancelled one shows its totals that differ and its Skonto (`test_an_amendment_is_checked_against_its_intake`)
- `test_a_total_that_differs_leads_to_its_field`, `test_findings_checked`, `test_skonto`, `test_a_reader_who_may_not_change_the_draft_is_told_who_may`, `test_a_reader_is_told_who_may_tick_findings_checked`, `test_a_reader_is_told_who_may_enter_the_skonto`, `test_a_field_the_site_lacks_gives_a_line_without_a_link`, `test_totals`, in a bench
- Box, Colours, Green line, Field lines: one box, its colours, the green line, no box on a submitted or cancelled one with none of these, and a hidden total leading to its section (inspection)

## PRS — Non-Functional

#### REQ-003-PRS-NF001: Who sees intakes

**Description**:

- **Visible**: An intake, its files and its findings SHALL be visible only to users who may create purchase invoices for its company, or, while the intake has no company, for at least one company.
- **Deletable**: An intake SHALL be deletable only by users who may delete purchase invoices of its company, and by no one, the Administrator included, while a purchase invoice made from it exists, nor once it was closed holding an e-invoice it read, also after it is read again, and also where an earlier version of the app closed it and it is still closed when the site is migrated: a rejected invoice stays on record.
- **Permission to change**: Closing it, reading it again, creating its supplier, recording its tax ID and making its draft SHALL need permission to change it.
- **Company**: Whether a user may change an intake SHALL be decided by the company it holds and, where the change gives it another or none, by that too, so that no user takes over another company's intake by changing its company.

**Related URS**: REQ-001-URS-NF002 | **Rationale**: An intake holds a supplier's invoice before it is a purchase invoice; its readers are those of the purchase invoice it becomes, and it is kept as long as a purchase invoice made from it exists.

**Definition of Done**:

- Visible: a user without that permission can neither list nor open an intake nor download its files
- Visible: an intake without a company is listed for a user who may create purchase invoices for one company, and not for one who may for none (`test_a_user_who_may_not_create_purchase_invoices_sees_no_intake`)
- Deletable: a user who may delete purchase invoices of one company may delete its intakes but not another company's, and one who may delete none may delete none (`test_an_intake_is_deleted_only_by_who_may_delete_purchase_invoices_of_its_company`)
- Deletable: deleting an intake whose purchase invoice exists is refused, for the Administrator too, and so is deleting a closed one that holds an e-invoice, also once it is read again, which keeps the reason in its timeline, while one closed without an e-invoice can be deleted (`test_a_closed_intake_with_its_e_invoice_stays`)
- Deletable: one an earlier version closed holding an e-invoice stays too once the site is migrated, also once it is read again (`test_an_intake_closed_before_stays`)
- Company: a user who changes the company of another company's intake to their own, or clears it, is refused, and the intake keeps its company, while the same user may choose the company of an intake that has none and change the supplier of their own (`test_no_user_takes_over_another_companys_intake`)
- Permission to change: a user who may only read it can neither close it, read it again, create its supplier, record its tax ID nor make its draft
- `test_intake_permissions`, `TestDraft`, `test_a_user_who_may_only_read_an_intake_changes_nothing`, in a bench

#### REQ-003-PRS-NF002: What was received, as the app recorded it

**Description**:

- **While it waits**: A user SHALL change an intake only while it waits, and then only in its company, its supplier and the unit picked for each code; each such change SHALL be kept in the intake's timeline, with who made it and when; the app's own saves keep none, as they would copy what was read.
- **The app alone**: The app alone SHALL write the intake's other values and rows, such as what was read, its findings, its files and its purchase invoice.
- **Files**: The files its rows name SHALL be deleted only with the intake, or by the app as it replaces what was read, and SHALL stay attached to the intake; no other File SHALL take their file on disk, as REQ-001-PRS-F006 says of a kept e-invoice. A file a user attaches to the intake beside them SHALL stay theirs to delete.
- **Amend, rename, merge, discard**: Nor SHALL a user change which purchase invoice a saved purchase invoice amends, where that leads to an intake, nor rename such a purchase invoice, an intake, a file its rows name or a purchase invoice it names as earlier, nor merge a purchase invoice into one made from an intake, also where Frappe's API forces the rename or merge, nor discard an intake.
- **Refused**: Each change these bullets forbid, through the form or Frappe's API, SHALL be refused, for the Administrator too, naming the fields it changes, or what it may not delete, move, rename, merge or discard.
- **Checking**: Checking a File of the site against these files SHALL take no longer however many Files hold the same bytes, as a logo in every e-mail's signature.

**Related URS**: REQ-003-URS-F007, REQ-003-URS-F002 | **Rationale**: The form shows these values read-only, but Frappe doesn't enforce that on the server. The purchase invoice relies on them: its findings decide whether it needs "Findings checked" (REQ-003-PRS-F022), its intake is the one that names it or the invoice it amends, and its e-invoice comes from the intake's files (REQ-003-PRS-F023).

**Definition of Done**:

- The app alone, While it waits, Files, Refused: saving an intake with its findings cleared, its purchase invoice, status or what was read changed, or a unit's code changed, is refused, naming the field; so are changing a unit's pick once the intake doesn't wait, and deleting one of the files its rows name, other than with the intake, or attaching such a file to another record
- While it waits: changing its company, supplier or a unit's pick while it waits saves, as the form sends it, and the timeline shows the change and its user, while a save of the app's keeps none
- Amend, rename, merge, discard: clearing, or changing to another purchase invoice, what an amendment of a purchase invoice made from an intake amends is refused (`test_what_an_amendment_amends_stays`)
- Files: a file a user attached to the intake beside them can be deleted
- Files: pointing another File at one of their files on disk is refused (`test_no_other_file_takes_a_held_files_file_on_disk`)
- Amend, rename, merge, discard: renaming an intake, its purchase invoice draft, a file it received or a purchase invoice it names as earlier, also forced, merging another purchase invoice into the draft, and discarding an intake are refused
- Checking: a File stored with bytes that other Files hold, such as a logo in every e-mail's signature, is checked without reading those Files, so that the check takes no longer however many there are (`test_a_file_is_checked_without_the_files_of_its_bytes`)
- Refused: these tests run as the Administrator, for whom each of the refusals holds
- `test_what_was_received_is_the_apps`, `test_a_change_of_company_or_supplier_is_kept`, `test_files_are_deleted_only_with_their_record`, `test_intakes_and_their_drafts_keep_their_names`, in a bench

#### REQ-003-PRS-NF003: Intakes made only by upload and e-mail

**Description**: An intake SHALL be made only by upload (REQ-003-PRS-F003) and by e-mail (REQ-003-PRS-F004); an insert through Frappe's API or an import SHALL be refused, and so SHALL one through a web form, unless it holds no value but a sender and a subject, as the intake an e-mail account makes for each e-mail does.

**Related URS**: REQ-003-URS-F001 | **Rationale**: An intake made otherwise would hold values the app never read, and could name a purchase invoice as its own (REQ-003-PRS-NF002). Frappe's e-mail account inserts the intake without the checks of mandatory fields and permissions, as a web form can; such an insert holds nothing the app read.

**Definition of Done**:

- inserting an intake through the API is refused, and so is inserting one as an e-mail account does that holds a value other than the sender and the subject
- `test_what_was_received_is_the_apps`, in a bench

#### REQ-003-PRS-NF004: Text from an e-invoice as text

**Description**:

- **Tags**: Where the app writes text from an e-invoice into ERPNext's records — the draft's bill number, item names, supplier part numbers and remarks, and the name, tax ID and address of a supplier it creates or records a tax ID for — a `<` followed by a letter, `/`, `!` or `?`, which a browser reads as the start of a tag, SHALL be written as `&lt;`.
- **Cut**: Item names, supplier part numbers and the supplier's name, tax ID and address SHALL then be cut to the 140 characters of ERPNext's fields, a line without a description (BT-154) keeping its item name whole in the description, while a bill number (BT-1) longer than 140 characters once so written SHALL make the intake wait, naming BT-1 and the Supplier Invoice No, as a cut number would no longer find a known one (REQ-003-PRS-F014).
- **Record names**: Where ERPNext names suppliers by their name, a supplier's record name, and an address's, which Frappe takes from such text, SHALL have `_` for each `<` and `>` left, as Frappe refuses them in a record name.
- **Saved before**: A bill number, supplier part number, tax number or supplier name saved before as received, with its `<`, SHALL still be found by the same value in a later e-invoice (REQ-003-PRS-F011, REQ-003-PRS-F014, REQ-003-PRS-F017).

**Related URS**: REQ-003-URS-NF002 | **Rationale**: Frappe cleans the markup out of text it saves, but passes over text shaped as JSON, such as `"<img src=x onerror=alert(1)>"` with its quotes; ERPNext's reports show a bill number as HTML. A `<` that starts no tag, as in `Kabel < 2 m`, stays as it is.

**Definition of Done**:

- Tags: an e-invoice whose invoice number is `"<img src=x onerror=alert(1)>"` and whose item name is `Kabel <b>rot</b>` gives a draft with the bill number `"&lt;img src=x onerror=alert(1)>"` and the item name `Kabel &lt;b>rot&lt;/b>`
- Tags: an item name `Kabel < 2 m` stays as it is
- Tags, Record names: a supplier created from a seller named `"<svg onload=alert(1)>"` is named `"&lt;svg onload=alert(1)>"`, with its address, whose record name holds no `<` or `>`
- Saved before: a purchase invoice whose bill number is `R<B` makes an e-invoice numbered `R<B` known
- Tags: a sales order numbered `AB-<b>9` is named in the remarks as `AB-&lt;b>9` (the mapping's `test_the_orders_are_named_in_the_remarks`)
- Tags: a supplier created from a seller whose tax number is `12<b>/345` and whose street is `<img src=x onerror=alert(1)>` gets the tax ID `12&lt;b>/345` and the address line `&lt;img src=x onerror=alert(1)>`, and the tax number recorded for a supplier found is written so too (`test_a_suppliers_tax_id_and_address_are_written_as_text`)
- `test_text_as_text`, `test_a_supplier_is_created_with_its_name_as_text`, `test_a_purchase_invoice_saved_with_markup_in_its_number_makes_it_known`, in a bench
- Cut: a long item name is cut, kept whole in the description, and an invoice number of 141 characters is one the draft can't take, naming BT-1, so the intake waits as REQ-003-PRS-F001 says (`test_a_long_item_name_is_cut_and_kept_whole_in_the_description`)

## Acceptance Criteria

- An e-invoice uploaded or received by e-mail, as CII, UBL or ZUGFeRD PDF, becomes an intake, and a draft where its company and supplier are recognized.
- Every received e-mail and file shows as an intake with its status and reason; none is lost silently, and none is stuck in a status.
- Received files are read only in the background, up to 20 MB and within 2 minutes, and the app's links offer them only for download; text from an e-invoice reaches ERPNext's records without markup.
- Our company, the supplier and the items are recognized by the stated rules or left for the operator; no supplier is created without the operator.
- Duplicates make no draft; a known invoice number waits with a warning; a credit note becomes a return naming the invoice it corrects.
- The draft's taxes come from the templates linked to the e-invoice's VAT categories, or are left empty with the reason.
- Bank details the supplier hasn't got, an invoice paid or collected already, and totals that differ from the e-invoice's show as warnings on the draft.
- The purchase invoice's box leads from each line about one of its fields to that field, and a draft with nothing to note says so in a green line.
- A Skonto the e-invoice states in XRechnung's form shows on the intake and the purchase invoice; where ERPNext's payment schedule can hold it, the draft warns until it does.
- The findings show in three lists; a purchase invoice from an e-invoice with a blocking finding is submitted only after "Findings checked" and with its e-invoice attached, and the app never submits one itself.
- Only users who may create purchase invoices for the company see its intakes.

## Assumptions

- Who sees an intake follows its company alone (REQ-003-PRS-NF001): a restriction of a user's purchase invoices by supplier, cost center or project doesn't narrow which intakes the user sees, as an intake's supplier may still be unknown or wrong.
- An ERPNext e-mail account can create a record of the app's doctype per incoming e-mail ("Append To"); Frappe attaches the e-mail's attachments to the e-mail, from where the app takes them (read in Frappe 16).
- Either the mailbox is read only by ERPNext, or its e-mail account fetches all e-mails: Frappe's default fetches only unread ones, so an e-mail first read in a mail client is never fetched. The [install guide](../guides/install.md) requires one of the two.
- Frappe drops, without a trace, an e-mail attachment larger than the e-mail account's attachment limit or the site's "Max File Size" (25 MB unless set), and refuses such an upload; such an e-mail shows as Not an e-invoice. The install guide sets both limits to at least 20 MB, so that REQ-003-PRS-F007 decides.
- Frappe reads every PDF it saves (at upload, when it fetches an e-mail, and as the app stores a file an e-invoice holds) without a size or time limit of its own, and refuses one holding JavaScript. From an e-mail, such an attachment is dropped with only an entry in the error log, so the e-mail shows as Not an e-invoice; REQ-003-URS-F002 doesn't hold for it.
- Frappe refuses an e-mail whose sender's address fails its check, such as one with a domain of other than ASCII letters, and keeps it as an Unhandled Email, with an entry in the error log; REQ-003-URS-F002 doesn't hold for it.
- A mail program may send an XML file with line endings other than those it had; a ZUGFeRD PDF and such an XML file then wait, "PDF and XML differ", and the operator compares them.
- Two workers that read, at the same moment, the same e-invoice file, or two files with one supplier and invoice number, may each pass REQ-003-PRS-F013 and REQ-003-PRS-F014, as neither sees the other's reading before it ends. For that to happen, the same invoice would have to arrive by two ways within seconds.
- ERPNext's purchase invoice line has no field for the supplier's part number (read in ERPNext 16 on 2026-12-06); the app adds one.
- Frappe's own links to a file, in a form's sidebar or the file's own form, choose by the file's extension: they show a PDF in the browser's PDF viewer, an image or text in the browser, and send HTML, SVG and XML files as downloads, but show other XML types, such as `.rdf` or `.atom`, as pages, where a script in them runs (read in Frappe 16 on 2026-12-07). The app doesn't change them; its names keep its files to the first kinds (REQ-003-PRS-F009), and received files are private, so only users with access reach them. Frappe keeps an e-mail's attachments with the e-mail under the names sent, as private files, outside the app's reach.
- ERPNext spreads the additional discount over the lines in proportion to their amounts, and replaces an item tax template with the item's own where the item or its group has taxes; where the supplier's e-invoice differs, the totals check shows it (REQ-003-PRS-F021).
- The mail server or the infrastructure scans incoming e-mails for viruses; the install guide recommends it.
- XRechnung doesn't say from which date Skonto's days count; the app counts them from the invoice date (BT-2), as it does for outgoing invoices (REQ-002).
- ERPNext books the Skonto of a payment, received or granted, to the company's single "Default Payment Discount Account", without which a payment with a discount can't be saved; charts of accounts such as SKR03 and SKR04 keep received and granted Skonto apart, but ERPNext doesn't. ERPNext corrects the VAT on the discount (§17 UStG) only with "Book tax loss on early payment discount", which is off unless set. It then takes the loss on the lines from the total before the additional discount, and the loss on each tax row alike, also on a row that deducts, as reverse charge has. So a payment with a discount from an invoice with an additional discount or such a row can't be submitted (read in ERPNext 16.55.0 on 2026-12-05). The install guide says so and leaves the setting to the accountant.

## Open Questions

None at present.
