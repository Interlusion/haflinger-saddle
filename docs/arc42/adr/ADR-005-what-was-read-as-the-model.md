# ADR-005: What was read, rebuilt as Haflinger's model for the draft

| Meta | Value |
| :- | :- |
| **Status** | Proposed |
| **Date** | 2026-12-06 |
| **Author** | loxy (drafted with Claude) |

## Context

The child process that reads a received file hands back what was read as JSON (ADR-004): the e-invoice's terms by the model's names, numbers and dates as text, missing terms left out, and the content of a file the e-invoice holds as its size only. The intake keeps that JSON and shows it.

The purchase invoice draft (REQ-003-PRS-F015) maps those terms to the fields of a purchase invoice, with rules for each: which number gives the rate, which type code gives a return, which amounts are negative. The outgoing mapping does the reverse on Haflinger's model, typed, in plain Python, tested without a bench (ADR-002). The draft's mapping needs the same footing, but the job holds no model, and the child can't map: the draft needs ERPNext's records, as units, items and tax templates, which the child doesn't reach.

## Decision

- **The mapping rebuilds Haflinger's `Invoice` from the intake's JSON**, in the module that also writes the JSON for the child, so that one file says how the model is JSON's data, by the model's own type annotations: each group as its class, each repeated group as a tuple, each amount as a `Decimal` and each date as a `date` from the text the child wrote, and each missing term as the model's default. The model's classes are plain frozen dataclasses: building them parses nothing from outside, as the JSON is the app's own, written by the child. A file an e-invoice holds comes back without its content, which the intake keeps as a file of its own (REQ-003-PRS-F009); a group whose every term is empty, which the JSON leaves out, comes back as missing, which states the same.
- **A JSON the rebuild can't take**, as one with a term the model doesn't have, after Haflinger changed its model, is refused as an error of the app, not of the e-invoice; reading the intake again writes it anew.
- **The purchase invoice mapping takes that `Invoice`** and what only ERPNext can look up, as the outgoing mapping does, and gives the draft's values: plain Python, tested without a bench.

## Alternatives Considered

### Alternative 1: Map from the JSON's dictionaries

- **Pros**: no rebuild.
- **Cons**: every amount a string, every group a dictionary that may lack any key; the mapping would parse and check what the model already types, and differ in kind from the outgoing one.
- **Why rejected**: the rebuild is a few lines; typed terms make the mapping's rules readable and checked.

### Alternative 2: Map in the child

- **Pros**: the model is at hand there.
- **Cons**: the draft needs ERPNext's records, which the child can't reach without Frappe, and ADR-004 keeps Frappe out of it.
- **Why rejected**: it would split the mapping across two processes.

### Alternative 3: Hand the model back as a pickle

- **Why rejected**: ADR-004 rejects it: a child that a crafted file took over could hand back code.

## Consequences

**Positive:**

- The draft's mapping is typed, and mirrors the outgoing one.
- Both are tested without a bench, with Haflinger's model as their common ground.

**Negative:**

- The rebuild depends on the child writing the model as the rebuild reads it; a test reads an e-invoice, writes its JSON as the child does, and rebuilds the same model.
- After an update of Haflinger that changes its model, an intake read before is read again before its draft is made.

## Reconsideration Triggers

- Haflinger offers a model that reads and writes its own JSON: `invoice_to_data` and `invoice_from_data`, planned for Haflinger 0.6.0 (HAFL-ITEM-016), replace `model_json`, with the held files' contents left out and their sizes kept by the app.

## Compliance

- `test_model_json.py` rebuilds the model of e-invoices read as UBL, as the CII Haflinger writes of it, and from a PDF holding one, from their JSON as the child writes it, and compares it with the one read.
- `test_purchase_invoice.py` tests the draft's mapping without a bench.

## References

- [ADR-002](ADR-002-toolchain.md), [ADR-004](ADR-004-reading-in-a-child-process.md)
- [REQ-003](../../specs/req-003-incoming.md): REQ-003-PRS-F015
