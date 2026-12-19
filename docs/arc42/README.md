# Haflinger Saddle architecture

| Meta | Value |
| :- | :- |
| **Author** | loxy (drafted with Claude) |

Compact [arc42](https://arc42.org/): all twelve sections in this file, until one of them outgrows it. It describes the design that the [ADRs](adr/README.md) set out. Where the code disagrees, the code wins and this file is fixed.

**State:** outgoing e-invoices (REQ-002) and the intake of incoming ones with their purchase invoice drafts (REQ-003), as the [specs](../specs/README.md) describe.

## 1. Introduction and goals

Haflinger Saddle is a Frappe app that brings e-invoicing into ERPNext, built on the [Haflinger](https://github.com/Interlusion/haflinger) library. It writes sales invoices as XRechnung or ZUGFeRD and turns incoming invoices into purchase invoice drafts that a person reviews. Haflinger holds the model of the EN 16931 business terms, the formats and the official rules; the app maps ERPNext's documents to and from that model ([ITEM-001](../backlog/item-001-invoices-in-erpnext.md)).

### Quality goals

| # | Goal | Meaning |
| :- | :- | :- |
| 1 | **Correctness** | An invoice says what the ERPNext document says: no amount, party or date lost, changed or guessed on the way. |
| 2 | **Easy to install** | It installs like any other app, on one's own server, in Docker or on Frappe Cloud, with nothing else to host ([ADR-001](adr/ADR-001-a-frappe-app.md)). |
| 3 | **Safety with incoming files** | Incoming invoices come from anyone; they are read only through Haflinger, in a background job, with a size limit, each file in a child process with a time limit, its checks included ([ADR-004](adr/ADR-004-reading-in-a-child-process.md)). |

### Stakeholders

| Who | Expects |
| :- | :- |
| Operator (runs the books in ERPNext) | Invoices sent in the format the customer needs, and incoming ones as drafts to check, without leaving ERPNext |
| Administrator (installs and updates the bench) | One app to install, and a plain message where something is missing |
| Maintainer (keeps the app current, usually an agent with a person reviewing) | Format knowledge in Haflinger, the ERPNext side testable on its own |

## 2. Constraints

| Constraint | Why |
| :- | :- |
| GPL-3.0 | The app imports ERPNext ([ADR-003](adr/ADR-003-licences-and-name.md)) |
| Runs in a Frappe bench | [ADR-001](adr/ADR-001-a-frappe-app.md) |
| ERPNext 16 and Frappe 16, Python 3.14; Haflinger, and each package it needs that ERPNext's image lacks, pinned exactly; those ERPNext's image has come in the bench's versions | [ADR-002](adr/ADR-002-toolchain.md) |
| Haflinger's public API only, `haflinger` and `haflinger.pdf` | HAFL-ADR-012 |
| No format knowledge of its own | It lives in Haflinger (HAFL-ADR-001) |
| "ERPNext" and "Frappe" not in the name | Frappe's trademark policy |

## 3. Context and scope

```mermaid
flowchart LR
    operator(["Operator"])
    supplier(["Suppliers"])
    customer(["Customers,<br/>public authorities"])
    subgraph bench["Frappe bench"]
        erpnext["ERPNext"]
        app["Haflinger Saddle"]
        lib["Haflinger"]
    end
    gs["Ghostscript (system program),<br/>Frappe's Chromium in the bench<br/>(optional)"]

    operator --> erpnext
    erpnext -- "sales invoice, its PDF" --> app
    app -- "model in, XML or ZUGFeRD PDF out" --> lib
    app -- "print, PDF/A" --> gs
    app -- "e-invoice" --> erpnext
    erpnext -- "e-mail" --> customer
    supplier -- "XML or PDF:<br/>e-mail, upload" --> erpnext
```

**Out of scope:** the formats and the official rules (Haflinger); Peppol, which goes through a certified provider; bookkeeping decisions, which a person makes in ERPNext.

## 4. Solution strategy

A Frappe app in the bench, with nothing else to host; XML everywhere: XRechnung as the XML, and an invoice with the profile EN 16931 as the ZUGFeRD PDF where Ghostscript is installed, with Frappe's Chromium where the print format prints with Chrome, as ERPNext's do, else as the XML ([ADR-001](adr/ADR-001-a-frappe-app.md)). The mapping between ERPNext's documents and Haflinger's model in plain Python, tested without a bench; a thin Frappe layer around it, tested in one ([ADR-002](adr/ADR-002-toolchain.md)). For the draft of an incoming invoice, Haflinger rebuilds the model from what the child read, and the mapping maps it ([ADR-005](adr/ADR-005-what-was-read-as-the-model.md)).

## 5. Building block view

```mermaid
flowchart TB
    subgraph frappe["Frappe layer: tested in a bench"]
        submit["submit, zugferd, hand_out<br/>(outgoing)"]
        intake["intake, recognition, read_labels,<br/>intake_permissions (incoming)"]
        shared["gather, codes, code_lists, kept,<br/>invoice_fields, install, database"]
        patches["patches"]
    end
    subgraph plain["Plain Python: tested without a bench"]
        mapping["mapping: sales_invoice, purchase_invoice,<br/>addresses, decimals, identifiers, errors"]
        reading["reading"]
        child["reading_child<br/>(a process of its own)"]
        texts["texts"]
    end
    lib["Haflinger"]
    submit --> shared --> mapping --> lib
    submit -- "CII written and checked,<br/>PDF embedded" --> lib
    intake --> reading -. "file's bytes in, JSON out" .-> child --> lib
    intake --> shared
    intake --> mapping
```

| Block | Does |
| :- | :- |
| `mapping` | Maps a sales invoice, as `gather` hands it over, to Haflinger's model, and what was read of an incoming e-invoice to the values of a purchase invoice draft; refuses with the business term, field and row. Imports nothing of Frappe or ERPNext. |
| `gather`, `codes`, `code_lists` | Read the invoice and the records it names from ERPNext; turn ERPNext's records into codes and back (REQ-001-PRS-F002); fetch the Commission's code lists (REQ-001-PRS-F008). |
| `submit`, `zugferd`, `hand_out` | Make the e-invoice at submit, as XML or ZUGFeRD PDF, having Haflinger write and check the CII and embed it in the PDF; check a draft's the same way, without keeping anything; show its problems, and hand the kept file out by download and e-mail (REQ-002). |
| `kept` | Keeps an e-invoice with its document, with its SHA-256, and guards the file (REQ-001-PRS-F005, REQ-001-PRS-F006, REQ-001-PRS-F007). |
| `intake`, `recognition`, `read_labels`, `intake_permissions` | The E-Invoice Intake: upload and e-mail, the job that reads it, the company, supplier and items recognized, the labels of the terms it shows, the draft, and who sees what (REQ-003). |
| `reading`, `reading_child` | Read one received file through Haflinger in a child process with a time limit; neither imports Frappe, and pytest tests both without a bench ([ADR-004](adr/ADR-004-reading-in-a-child-process.md)). |
| `texts` | The app's words, marked for translation, which the modules without Frappe use (REQ-001-PRS-NF004). |
| `invoice_fields`, `install`, `database` | The app's fields and settings, what installing sets up and migrating adds where it is missing (REQ-001-PRS-NF003), and the database errors that end the work at hand. |
| `patches` | What a new version changes on sites installed before, run once by `bench migrate` (`patches.txt`): a changed custom field, which migrating leaves as it is (`install.after_migrate` creates only missing fields), and data an earlier version stored otherwise. |

## 6. Runtime view

**A sales invoice submitted** (REQ-002-PRS-F003): before the submit writes anything, `submit` gathers the invoice, maps it, lets other apps change the model through `haflinger_saddle_before_write`, and has Haflinger write the CII and check it; a refusal or a blocking finding refuses the submit. Once submitted, the CII is made again only where the invoice changed since, and for EN 16931 `zugferd` prints the invoice and makes the ZUGFeRD PDF where it can, else the XML stays the e-invoice, or a setting refuses the submit, and `kept` attaches the file. All of it within one time limit (REQ-002-PRS-NF001).

**A draft checked** (REQ-002-PRS-F018): the draft's form asks `submit.check` once it has loaded and after each save; the check takes the submit's steps up to and with the German VAT check, without printing and without keeping anything, and answers with each refusal and finding and the record and field it leads to.

**An e-invoice received** (REQ-003): an upload gives an intake, Received, and queues its reading in the `long` queue. An e-mail an e-mail account appends to the intake (Frappe makes that intake) queues a job in the `long` queue that takes its first 50 attachments onto the intake, or onto a new one where Frappe added the e-mail to an earlier intake, and then queues the reading; a taking that fails gives the intake Failed (REQ-003-PRS-F004). The job marks the intake, reads each file in a child process, stores what was read and found, splits off an intake for each further e-invoice, and commits; then it makes the draft of each intake nothing makes wait, each committed on its own. The scheduler finds a reading that stopped, and queues again a reading or a taking that never started (REQ-003-PRS-F002).

## 7. Deployment view

One bench, as any Frappe app: the e-invoice is made in the process that submits the sales invoice, a web worker for the form and the REST API, a worker for the `short` queue for a bulk submit of 20 invoices or more, and a worker for the `long` queue for Auto Repeat. A worker for the `long` queue also takes a received e-mail's attachments and reads incoming e-invoices. The scheduler queues the fetching of e-mails, which a worker for the `short` queue runs, the app's `received_email` with it, which only queues the taking; and the app's check for stopped readings, every tick, which a worker for the `default` queue runs. So incoming e-invoices need workers for `default`, `short` and `long`, as a standard bench runs them. Ghostscript, and Frappe's Chromium where the print format prints with Chrome, which the ZUGFeRD PDF needs, are needed wherever invoices are submitted; Haflinger starts Saxon in a process of its own beside each process that checks an e-invoice. The [install guide](../guides/install.md) has the setup, the memory and the site-wide settings.

## 8. Crosscutting concepts

- **Amounts as `Decimal`**, at the precision ERPNext keeps them, without float arithmetic (REQ-001-PRS-NF001).
- **Received content is text:** each name, number and text from a received file is cut, and its markup escaped, before an intake's own fields hold it; what was read is kept whole, as JSON in the hidden field `read_values`, and escaped value by value where it is shown. Text written into ERPNext's records, as the draft's bill number, item names, part numbers and remarks, and a supplier the app creates or records a tax ID for, has each `<` that starts a tag written as `&lt;`; item names, part numbers and the supplier's values are then cut to ERPNext's 140 characters, while a longer bill number makes the intake wait, naming BT-1 (REQ-003-PRS-NF004). The intake's links send received and held files as downloads (REQ-003-PRS-F009); the e-invoice kept with the purchase invoice opens through Frappe's own link, a PDF in the browser.
- **The app's records are the app's:** what was read, the kept e-invoices and their files are written by the app alone, and a save that changes them is refused (REQ-001-PRS-F007, REQ-003-PRS-NF002).
- **Problems in the user's words:** each refusal and finding names its rule or term, severity and, where known, the field and row (REQ-001-PRS-F004).
- **Specs first:** a changed behaviour starts in a spec, then its test, then the code ([development guide](../guides/development.md)).

## 9. Architecture decisions

The [ADR index](adr/README.md).

## 10. Quality requirements

The quality goals of section 1 are measured by the specs' non-functional requirements: correctness by REQ-001-PRS-NF001 and the official rules Haflinger runs on every e-invoice, both ways; safety with incoming files by REQ-003-PRS-F007, REQ-003-PRS-F008, REQ-003-PRS-F009 and REQ-003-PRS-NF001; the time a submit may take by REQ-002-PRS-NF001; installing by REQ-001-PRS-NF003, which CI checks on a new site.

## 11. Risks and technical debt

| Risk | Where it is followed |
| :- | :- |
| `saxonche`'s licence beside the GPL-3.0 app is unsettled | [ITEM-002](../backlog/item-002-saxonche-licence.md) |
| Frappe Cloud may not install Ghostscript for an app from its Marketplace | [ITEM-001](../backlog/item-001-invoices-in-erpnext.md) |
| `saxonche` under Frappe's workers is untested under load | [Backlog](../backlog/backlog.md) |

## 12. Glossary

The terms of e-invoicing are in Haflinger's [E-Invoicing 101](https://github.com/Interlusion/haflinger/blob/main/docs/guides/e-invoicing-101.md).
