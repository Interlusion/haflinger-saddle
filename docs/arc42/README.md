# Haflinger Saddle architecture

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
| ERPNext 16 and Frappe 16, Python 3.14; Haflinger within one minor version while at 0.x | [ADR-002](adr/ADR-002-toolchain.md) |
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
    gs["Ghostscript, Chromium<br/>(system programs, optional)"]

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

A Frappe app in the bench, with nothing else to host; XML everywhere, the ZUGFeRD PDF where Ghostscript and Frappe's Chromium are installed ([ADR-001](adr/ADR-001-a-frappe-app.md)). The mapping between ERPNext's documents and Haflinger's model in plain Python, tested without a bench; a thin Frappe layer around it, tested in one ([ADR-002](adr/ADR-002-toolchain.md)). For the draft of an incoming invoice, Haflinger rebuilds the model from what the child read, and the mapping maps it ([ADR-005](adr/ADR-005-what-was-read-as-the-model.md)).

## 5. Building block view

```mermaid
flowchart TB
    subgraph frappe["Frappe layer: tested in a bench"]
        submit["submit, zugferd, hand_out<br/>(outgoing)"]
        intake["intake, recognition,<br/>intake_permissions (incoming)"]
        reading["reading"]
        shared["gather, codes, code_lists, kept,<br/>invoice_fields, install"]
    end
    subgraph plain["Plain Python: tested without a bench"]
        mapping["mapping: sales_invoice, purchase_invoice,<br/>addresses, decimals, identifiers, errors"]
        child["reading_child<br/>(a process of its own)"]
    end
    lib["Haflinger"]
    submit --> shared --> mapping --> lib
    intake --> reading -. "file's bytes in, JSON out" .-> child --> lib
    intake --> shared
```

| Block | Does |
| :- | :- |
| `mapping` | Maps a sales invoice, as `gather` hands it over, to Haflinger's model, and what was read of an incoming e-invoice to the values of a purchase invoice draft; refuses with the business term, field and row. Imports nothing of Frappe or ERPNext. |
| `gather`, `codes`, `code_lists` | Read the invoice and the records it names from ERPNext; turn ERPNext's records into codes and back (REQ-001-PRS-F002); fetch the Commission's code lists (REQ-001-PRS-F008). |
| `submit`, `zugferd`, `hand_out` | Make the e-invoice at submit, as XML or ZUGFeRD PDF, show its problems, and hand the kept file out by download and e-mail (REQ-002). |
| `kept` | Keeps an e-invoice with its document, with its SHA-256, and guards the file (REQ-001-PRS-F005 to REQ-001-PRS-F007). |
| `intake`, `recognition`, `intake_permissions` | The E-Invoice Intake: upload and e-mail, the job that reads it, the company, supplier and items recognized, the draft, and who sees what (REQ-003). |
| `reading`, `reading_child` | Read one received file through Haflinger in a child process with a time limit ([ADR-004](adr/ADR-004-reading-in-a-child-process.md)). |
| `invoice_fields`, `install` | The app's fields and settings, and what installing and migrating set up (REQ-001-PRS-NF003). |

## 6. Runtime view

**A sales invoice submitted** (REQ-002-PRS-F003): before the submit writes anything, `submit` gathers the invoice, maps it, lets other apps change the model through `haflinger_saddle_before_write`, and has Haflinger write the CII and check it; a refusal or a blocking finding refuses the submit. Once submitted, the CII is made again only where the invoice changed since, `zugferd` prints the invoice and makes the ZUGFeRD PDF where it can, else the XML stays the e-invoice, or a setting refuses the submit, and `kept` attaches the file. All of it within one time limit (REQ-002-PRS-NF001).

**An e-invoice received** (REQ-003): an upload, or an e-mail an e-mail account appends to the intake, gives an intake, Received, and queues its reading in the `long` queue. The job marks the intake, reads each file in a child process, stores what was read and found, splits off an intake for each further e-invoice, and commits; then it makes the draft of each intake nothing makes wait, each committed on its own. The scheduler finds a reading that stopped or never started (REQ-003-PRS-F002).

## 7. Deployment view

One bench, as any Frappe app: the web workers make outgoing e-invoices at submit, a worker for the `long` queue reads incoming ones, the scheduler fetches e-mails and finds stopped readings. Ghostscript and Frappe's Chromium are system programs the ZUGFeRD PDF needs; Haflinger starts Saxon in a process of its own beside each process that checks an e-invoice. The [install guide](../guides/install.md) has the setup, the memory and the site-wide settings.

## 8. Crosscutting concepts

- **Amounts as `Decimal`**, at the precision ERPNext keeps them, without float arithmetic (REQ-001-PRS-NF001).
- **Received content is text:** each value from a received file is escaped and cut before a field the desk shows holds it; received and held files are only downloaded (REQ-003-PRS-F009).
- **The app's records are the app's:** what was read, the kept e-invoices and their files are written by the app alone, and a save that changes them is refused (REQ-001-PRS-F007, REQ-003-PRS-NF002).
- **Problems in the user's words:** each refusal and finding names its rule or term, severity and, where known, the field and row (REQ-001-PRS-F004).
- **Specs first:** a changed behaviour starts in a spec, then its test, then the code ([development guide](../guides/development.md)).

## 9. Architecture decisions

The [ADR index](adr/README.md).

## 10. Quality requirements

The quality goals of section 1 are measured by the specs' non-functional requirements: correctness by REQ-001-PRS-NF001 and the official rules Haflinger runs on every e-invoice, both ways; safety with incoming files by REQ-003-PRS-F007 to REQ-003-PRS-F009 and REQ-003-PRS-NF001; the time a submit may take by REQ-002-PRS-NF001; installing by REQ-001-PRS-NF003, which CI checks on a new site.

## 11. Risks and technical debt

| Risk | Where it is followed |
| :- | :- |
| `saxonche`'s licence beside the GPL-3.0 app is unsettled | [ITEM-002](../backlog/item-002-saxonche-licence.md) |
| Frappe Cloud may not install Ghostscript for an app from its Marketplace | [ITEM-001](../backlog/item-001-invoices-in-erpnext.md) |
| `saxonche` under Frappe's workers is untested under load | [Backlog](../backlog/backlog.md) |

## 12. Glossary

The terms of e-invoicing are in Haflinger's [E-Invoicing 101](https://github.com/Interlusion/haflinger/blob/main/docs/guides/e-invoicing-101.md).
