# Installing and setting up

| Meta | Value |
| :- | :- |
| **Date** | 2026-12-12 |
| **Status** | Draft |
| **Author** | loxy (drafted with Claude) |

How to install Haflinger Saddle into an ERPNext 16 site and set up what it needs. The app is in development; this guide grows with it.

## Installing the app

```bash
bench get-app https://github.com/Interlusion/haflinger-saddle
bench --site <site> install-app haflinger_saddle
```

bench takes `main`, which may hold changes not yet released. An image built from a list of apps, as frappe_docker's `apps.json`, names a release by its tag instead, `vX.Y.Z`, as the [changelog](../../CHANGELOG.md) lists them. From the release after 0.5.0, Haflinger, and the packages it needs that ERPNext lacks, come in the exact versions the app's tests ran with (ADR-002). Another app that needs other versions of them may install over them; afterwards, and after each update, `bench pip check` lists any such conflict.

The app needs nothing else to host ([ADR-001](../arc42/adr/ADR-001-a-frappe-app.md)). Three things of the bench's own must run, as they do in a bench made by `bench init` or Frappe's images:

- **A worker for the `long` queue.** It reads received files in the background (REQ-003-PRS-F005).
- **Workers for the `default` and `short` queues.** A worker for the `short` queue fetches the e-mails, and one for the `default` queue runs the app's check for a reading that stopped.
- **The scheduler.** It queues the fetching of e-mails and the check for a reading that stopped, as when the system ended a worker for lack of memory, or whose job was lost: such an intake gets Failed within about half an hour (REQ-003-PRS-F002). An intake whose job still waits in the queue stays Received: where every new intake does, no worker for the `long` queue runs.

Installing the app also sets up what the whole site then has:

- **"Protect Attached Files" on Sales Invoice and Purchase Invoice** (REQ-001-PRS-F006). No attachment of a submitted invoice can be changed or deleted then, the app's or not, and after the cancel only by users who may delete the invoice. Uninstalling the app leaves the setting on.
- **One "Default e-invoice profile"** in Haflinger Saddle Settings, for the customers of every company of the site that have no profile of their own and whose Customer Type isn't Individual; an Individual without a profile of its own gets None (REQ-002-PRS-F001). Where the companies of a site send different e-invoices, set the profile on each customer.

### Memory

Haflinger checks each e-invoice with the official rules in Saxon, which runs in a process of its own beside the process that asked (HAFL-ADR-010): about 220 MB, measured on 2026-12-07. It ends after 5 minutes without a check, and the next check starts it again, which takes less than a second. A process starts it whenever it checks an e-invoice: a web worker each time a draft sales invoice with an e-invoice profile is opened or saved, and at its submit (REQ-002-PRS-F018), a worker for the `short` queue for a bulk submit, and one for the `long` queue for Auto Repeat. So plan for about 220 MB more for each web worker, and for each worker of the `short` and `long` queues that submits invoices: a bench with four web workers needs up to about 900 MB more than without the app while all four are in use. The environment variable `HAFLINGER_WORKER_IDLE`, set in the bench's environment, gives the seconds instead, and `0` keeps the process as long as the worker lives. Received files are read in a child process for each file, which ends with it (ADR-004). A large XML file can take many times its size in memory as it is read; where the system runs out of memory, it ends that reading first, and the intake gets Failed, "reading stopped".

### The ZUGFeRD PDF

The ZUGFeRD PDF of an outgoing invoice needs two programs on the system. Without either, the invoice keeps its XML as the e-invoice, and shows why there is no ZUGFeRD PDF; where the setting **Refuse the submit without the ZUGFeRD PDF** is on, the submit is refused instead (REQ-002-PRS-F005).

- **Ghostscript**, as the package `ghostscript` on Debian and Ubuntu.
- **The Chromium Frappe prints with**, where the print format prints with Chrome, as ERPNext's do. Run `bench setup-chrome` in the bench once, which downloads it, about 300 MB. Without it, the app doesn't let Frappe download it during a submit: the invoice keeps its XML, and says to run the command. On x86-64 Debian and Ubuntu, Chromium also needs ATK's bridge, the package `libatk-bridge2.0-0t64` (`libatk-bridge2.0-0` before Debian 13 and Ubuntu 24.04), which ERPNext's official image lacks.

### Coming from eu_einvoice

eu_einvoice, another app for e-invoices, keeps each received e-invoice on its E Invoice Import, which goes when the app is uninstalled. Before uninstalling it, attach each import's E-Invoice file to its purchase invoice where the purchase invoice doesn't hold it already, and upload the e-invoices of imports not yet booked again in the E-Invoice Intake list, once Haflinger Saddle is installed.

Uninstalling eu_einvoice leaves its custom fields on the forms. One of them, Purchase Invoice's "E Invoice Import", links to a DocType that went with that app, and installing Haflinger Saddle then fails with `WrongOptionsDoctypeLinkError`, as would any other change to the Purchase Invoice form (seen with eu_einvoice 16.4.0 on 2026-12-10). Delete that field after the uninstall, before the install:

```bash
bench --site <site> uninstall-app eu_einvoice
bench --site <site> execute frappe.delete_doc --args '["Custom Field", "Purchase Invoice-e_invoice_import"]'
bench --site <site> install-app haflinger_saddle
```

The app reads none of eu_einvoice's other fields, which are on its "E Invoicing" tab and named without the app's `haflinger_` in front; the app's own are on the customer's "E-Invoice" tab, and on the sales invoice under Tax Id on its first tab. Carry over, for each customer:

- **Its buyer reference**: copy eu_einvoice's Buyer Reference (`buyer_reference`), a public buyer's Leitweg-ID or another customer's reference, into the app's Buyer reference (`haflinger_buyer_reference`).
- **Its profile**, from eu_einvoice's E Invoice Profile: XRECHNUNG gives XRechnung; an empty one, which gave no e-invoice, gives None; the others give EN 16931. Set it where it isn't the app's default, or where the customer's type is Individual ([The company and its customers](#the-company-and-its-customers)).

A sales invoice takes the customer's Buyer reference, at the latest at the submit. Where a draft sales invoice or an open sales order holds another one in eu_einvoice's field, such as a Leitweg-ID for one office, enter it in the invoice's Buyer reference, under Tax Id on its first tab. The app doesn't read eu_einvoice's Electronic Address of the company or the customer either: it states the company's e-mail address as the seller's and the billing address's as the buyer's (BT-34, BT-49).

eu_einvoice's fields can then be deleted, logged in as Administrator, who created them, in the Custom Field list, or with `frappe.delete_doc` as above.

## Setting up

What the app reads from ERPNext, and where to set it. A record that lacks what it needs refuses the submit, naming the record and the field (REQ-001-PRS-F004); a draft says so at the top of its form before, with a link to the field (REQ-002-PRS-F018).

### Codes

An e-invoice states its units, VAT categories and payment means as codes from official lists. Installing the app fetches these lists into ERPNext's Code List; Haflinger Saddle Settings shows any that are missing, and fetches or imports them (REQ-001-PRS-F008); where System Settings' Allowed File Extensions is set, that needs `GC`, and an uploaded file `ZIP`. A code applies to a record where its Common Code lists the record under Applies To:

- **Units of measure** (UN/ECE Recommendation 20): ERPNext gives its standard units their code in their own Common Code field, such as `C62` for Nos and `HUR` for Hour, and the app takes it. ERPNext gives `C62` to both Nos and Unit, so an incoming `C62` waits for a unit to be picked wherever the line's item doesn't settle it: link `C62` in the code list of units to the one the company means. The other unit then no longer takes `C62` from its own field, and an outgoing invoice with a line in it is refused, naming the unit: link another code to it, such as `H87` for a piece, or move its items to the linked unit. Give any other unit an invoice uses its code there, or link the code to it in the code list of units, which wins over the field (REQ-001-PRS-F002). A code the list doesn't hold, as ERPNext's `BX` for Box (the list's is `XBX`), is refused, naming it: correct it, or link the right code.
- **Taxes** (VAT categories, UNTDID 5305): link a VAT category code to each sales and purchase taxes and charges template and each item tax template, such as `S` for standard rate, `AE` for reverse charge, `K` for an intra-community supply, `G` for an export; for a category that needs one, also an exemption reason code (BT-121) from the VATEX list (REQ-001-PRS-F003). A line takes its item tax template's category only where the invoice's tax rows hold one of that template's accounts, as ERPNext then charges its rate; on an invoice whose taxes template has no rows, as one for an export or an intra-community supply, the lines take that template's category, whatever their item tax templates, unless "Automatically add Taxes and Charges from Item Tax Template" adds their rows; on an invoice without a taxes template, the item tax template's.
- **Modes of payment** (UNTDID 4461): link a payment means code to each mode of payment an invoice names, such as `58` for a SEPA credit transfer and `59` for a SEPA direct debit.

### The app's settings

In Haflinger Saddle Settings: the **Default e-invoice profile** for customers without one of their own whose Customer Type isn't Individual, None until set (REQ-002-PRS-F001); the **Default mode of payment** for invoices that name none (REQ-002-PRS-F014); whether the programs the ZUGFeRD PDF needs are there; and whether to **refuse the submit without the ZUGFeRD PDF**, off unless set (REQ-002-PRS-F005). With ERPNext Germany installed, an invoice's "Tax Exemption Reason" is stated as the exemption reason (BT-120) of each VAT group (BG-23) whose exemption reason code comes from the invoice's taxes and charges template (REQ-002-PRS-F022).

### The company and its customers

- **The company**: its tax ID, which is its VAT identifier (BT-31); its tax number, the Steuernummer, in the app's field "Tax number" (BT-32); with ERPNext Germany, its register type and number (BT-30); its address on the invoices, with a post code; its e-mail address, the seller's electronic address (BT-34), which XRechnung requires; and the phone and e-mail address of a contact (BT-42, BT-43), the invoice's company contact person's, else the company's own; a contact person without a phone gives their mobile number, else the first number listed, else the company's phone, and one without an e-mail address the company's. A company bank account with an IBAN, as ERPNext's default for the customer or the company, gives the payment instructions (BG-16).
- **Each customer**: its e-invoice profile, where it isn't the default, and for a business ERPNext has as Individual, such as a sole trader, whatever it is; for a public buyer, its Leitweg-ID as Buyer reference (BT-10); an address with a post code; and an e-mail address, which XRechnung requires as the buyer's electronic address (BT-49): the mailbox where the customer receives invoices, entered as the Email Address of its billing address, the address ticked Preferred Billing Address, which ERPNext proposes as each invoice's Customer Address; where that address has none, the e-mail address of the customer's primary contact (Customer Primary Contact, on the customer) is taken. The invoice's Contact Person is stated as the buyer's contact (BG-9), whom to ask about the invoice. Large customers often ask for the number they know the company by, entered in the customer's Supplier Numbers for the company (BT-29), and for the customer number, which the e-invoice states as the customer's ID (BT-46) where the site names customers by naming series (Selling Settings, Customer Naming By), not by their name.

### Roles

| Who | Needs |
| :- | :- |
| Uploads and reads intakes, makes and submits drafts | Accounts User for the company's purchase invoices |
| Deletes a draft, to reject the invoice | Accounts Manager |
| Creates a supplier from an intake | Accounts User and Purchase Master Manager |
| Records a supplier's tax ID | Accounts User and Purchase Manager |
| Adds an IBAN to a supplier | Accounts User; the bank, where ERPNext doesn't have it yet, a System Manager adds |
| Teaches an item its supplier part number at submit | Item Manager, else the number isn't recorded |
| Links codes in the code lists, changes the app's settings | System Manager |
| Enters or corrects a unit's code in its own Common Code field | Item Manager |

An intake is opened only by a user who may create its company's purchase invoices, as Accounts Users and Accounts Managers, and by the Administrator; a System Manager needs one of those roles too, and a Purchase Master Manager without Accounts User creates suppliers in the supplier list, not from an intake. The intake hides a button its user may not use. The Purchase Invoice list leads to the intake list, where e-invoices are uploaded.

## Customers abroad

German law owes an e-invoice to a business in Germany, not to a buyer abroad. Give such a customer the e-invoice profile None, unless it asks for an e-invoice: KoSIT's German check, which every e-invoice of a company in Germany passes (REQ-001-PRS-F009), requires a post code of the buyer (`BR-DE-9`), which a buyer in a country without post codes can't give.

An invoice for a supply not subject to German VAT, such as a service to a business outside the EU, takes a taxes and charges template whose VAT category is `O`, and all its lines with it. Such an e-invoice states no VAT identifier, neither the company's nor the customer's; it states the company's tax number and register number instead, and the submit is refused without them (REQ-002-PRS-F017). The register number comes from ERPNext Germany; a company without a register entry, as a sole trader, needs a seller identifier (BT-29): its supplier number at the customer, where the customer gave one, or one that another app adds through the hook `haflinger_saddle_before_write`, to the seller's identifiers rather than in place of them.

## Taxes of purchase invoice drafts

ERPNext's German setup keeps its purchase taxes templates at 0 % and names seven accounts in each item tax template, all at its rate, such as `19% - EX`. With "Automatically add Taxes and Charges from Item Tax Template" on in the Accounts Settings, as it is unless set, ERPNext adds a tax row for each of them to an invoice, and charges 133 % on a line at 19 %: in the form, and in the drafts the app makes, which then say so (REQ-003-PRS-F020). With that setup, switch the setting off. A setup with a purchase taxes template per rate, whose item tax templates name only the account of another rate, needs it on.

The German setup has several purchase taxes templates for one VAT category, such as for domestic supplies and for other services; linked to the category, the draft takes the company's default one (REQ-003-PRS-F020). Tick "Default" on the one to take, or link only one.

The drafts follow System Settings' Rounding Method: a line keeps the supplier's price where ERPNext, rounding by that method, computes the line's net amount from it, and otherwise takes the net amount per the quantity (REQ-003-PRS-F027). With "Banker's Rounding", which Frappe's setup wizard sets, ERPNext rounds a line's amount that ends in half a cent to the even cent, where the supplier rounds it up, so that such a line, as 1.75 hours at 85.50, gets a rate rounded from its net amount, which the draft names. ERPNext multiplies in floating point, so that with "Banker's Rounding" or "Commercial Rounding" a line can still come out a cent off the e-invoice; the draft then names the line and both amounts. With the default, "Banker's Rounding (legacy)", ERPNext's amounts are the exact ones.

## Skonto

A draft shows the e-invoice's Skonto, and warns until the payment schedule holds it (REQ-003-PRS-F025). Paying with the discount is ERPNext's:

- ERPNext books the discount of every payment, received or granted, to the company's "Default Payment Discount Account", without which a payment with a discount can't be saved. Set one; ERPNext keeps no second account for the other direction, as SKR03 and SKR04 do.
- ERPNext corrects the VAT on the discount (§ 17 UStG) only with "Book tax loss on early payment discount" in the Accounts Settings, which is off unless set. With it on, a payment with a discount can't be submitted for an invoice with an additional discount, or with a tax row that deducts, as reverse charge has (read in ERPNext 16.55.0 on 2026-12-05). Whether to switch it on is the accountant's decision.

## Receiving e-invoices by e-mail

Each e-mail that arrives in the mailbox becomes an intake, with one intake for each e-invoice it holds (REQ-003-PRS-F004). The app has no mail code of its own: an ERPNext e-mail account fetches the e-mails and creates the intake.

1. **Use a mailbox of its own for invoices**, such as `rechnungen@example.com`, which only ERPNext reads, and an e-mail account of its own for it. Frappe records no IMAP folder on an e-mail, so once the account, or any one of its IMAP folders, has E-Invoice Intake as Append To, every e-mail the account receives becomes an intake, whatever its own folder appends to, and its attachments are seen by who may create purchase invoices for the intake's company (REQ-003-PRS-NF001). An e-mail opened in a mail client first is marked as read, and ERPNext fetches only unread e-mails unless told otherwise.
2. **Create an Email Account** for it, with Enable Incoming ticked.
   - With IMAP (Use IMAP ticked): in the IMAP Folder table, add the folder, usually `INBOX`, with Append To set to **E-Invoice Intake**. Where people read the mailbox too, set Email Sync Option to **ALL**. The first fetch then takes the folder's existing e-mails too, up to Initial Sync Count, each as an intake: start with an empty folder, or lower the count.
   - Without IMAP: set Append To on the account to **E-Invoice Intake**.
3. **Let e-invoices of up to 20 MB through** (REQ-003-PRS-F007): set the account's Attachment Limit (MB) to at least 20, or leave it empty, and System Settings' Max File Size (MB) to at least 20, or leave it empty for 25. Frappe drops a larger attachment without a trace.
4. **Allow the file types the app stores**: where System Settings' Allowed File Extensions is set, it must name `XML` and `PDF`, and, for fetching or importing the code lists in Haflinger Saddle Settings, `GC`, and `ZIP` for the uploaded file ([Codes](#codes)). Frappe applies it to each file stored while the desk asks, as an upload, a submit or a button in the settings, not to e-mails, the install or the background reading.

Frappe drops an attachment it refuses to store, such as a PDF with JavaScript, and logs "Unable to save email attachment" in the Error Log; the e-mail's intake then lacks it (measured with Frappe 16.63.1 on 2026-12-08).

An intake shows the e-mail's sender, subject and date, and at the top what to do next. To reject an invoice, close its intake with the reason; where its draft exists, delete the draft first. A closed intake that holds an e-invoice stays on record and can't be deleted; a supplier created from a rejected invoice therefore can't be deleted either: disable it. A reply to an earlier e-mail, an e-mail whose subject names an intake, and one Frappe files under another document, such as a reply to a purchase order, get intakes of their own; the earlier intake or document stays as it was. Where an intake shows no files, as when taking an e-mail failed, Read again takes its attachments again.

### Uploads

Upload e-invoices from the E-Invoice Intake list (REQ-003-PRS-F003). Purchase Invoice's "Upload First" in its list, a workflow of Frappe's that ERPNext switches on for Purchase Invoice (measured with ERPNext 16.62.0 on 2026-12-08), attaches a PDF or an image to a purchase invoice typed by hand: the e-invoice is neither read, nor checked, nor kept (REQ-001-PRS-F005). Where scanned paper invoices don't need it, switch "Enable Upload First Workflow" off for Purchase Invoice in Customize Form.

### Viruses

The app reads received files only through Haflinger, in a separate process, and its intake offers them only for download (ADR-004, REQ-003-PRS-F009); the PDF kept with a purchase invoice opens in the browser, as any PDF attached in ERPNext does. The app doesn't scan received files for viruses: let the mail server or the infrastructure do that, as for any other mailbox.

## Updating

```bash
bench update --apps haflinger_saddle
```

An image names the release's tag and is built again. The [changelog](../../CHANGELOG.md) says what each release brings, and under "Upgrading" any step it needs beyond the update.

An update that brings a newer Haflinger may read more of an e-invoice, as Haflinger 0.7 reads the payment terms, delivery notes and logistics charges of a CII. An intake read before keeps what was read then: read again each intake that still waits, before making its draft, so that the draft has what the newer Haflinger reads.

## Uninstalling

```bash
bench --site <site> uninstall-app haflinger_saddle
```

First, set the Append To of each Email Account, or each of its IMAP folders, that names E-Invoice Intake to another DocType, or clear it: once the intake is gone, Frappe can't create a record for their e-mails. The kept e-invoices stay attached to their invoices, and "Protect Attached Files" stays on (REQ-001-PRS-NF003); the records of their SHA-256, and the intakes, go with the app. The intakes' files stay, as private files that belong to the Administrator: logged in as Administrator, delete them in the File list, filtered by Attached To DocType "E-Invoice Intake". Other users, System Managers too, neither see nor delete them once the intake is gone.

## References

- [REQ-002: Outgoing Invoices](../specs/req-002-outgoing.md), [REQ-003: Incoming Invoices](../specs/req-003-incoming.md)
- [ADR-001: A Frappe app](../arc42/adr/ADR-001-a-frappe-app.md)
- [ADR-004: Reading in a child process](../arc42/adr/ADR-004-reading-in-a-child-process.md)
