# ADR-005: What was read, rebuilt as Haflinger's model for the draft

| Meta | Value |
| :- | :- |
| **Status** | Accepted |
| **Date** | 2026-12-06 |
| **Author** | loxy (drafted with Claude) |

## Context

The child process that reads a received file hands back what was read as JSON (ADR-004): the e-invoice's terms by the model's names, numbers and dates as text, missing terms left out, and the content of a file the e-invoice holds left out, as the child hands that file back of its own. The intake keeps that JSON and shows it.

The purchase invoice draft (REQ-003-PRS-F015) maps those terms to the fields of a purchase invoice, with rules for each: which number gives the rate, which type code gives a return, which amounts are negative. The outgoing mapping does the reverse on Haflinger's model, typed, in plain Python, tested without a bench (ADR-002). The draft's mapping needs the same footing, but the job holds no model, and the child can't map: the draft needs ERPNext's records, as units, items and tax templates, which the child doesn't reach.

## Decision

- **Haflinger writes the model as JSON's data and reads it back**: the child writes it with `invoice_to_data`, leaving the content of a file the e-invoice holds out, which the intake keeps as a file of its own (REQ-003-PRS-F009), and with it the file's size, which the JSON showed before, and the mapping rebuilds the `Invoice` with `invoice_from_data` (HAFL-ITEM-016). The model's classes are plain frozen dataclasses: building them parses nothing from outside, as the JSON is the app's own, written by the child; a group whose every term is empty comes back as missing, which states the same.
- **A JSON Haflinger can't read back**, as one written by an older version of the app or of Haflinger, is refused as an error of the app, not of the e-invoice: the intake waits, and reading it again writes it anew.
- **The purchase invoice mapping takes that `Invoice`** and what only ERPNext can look up, as the outgoing mapping does, and gives the draft's values: plain Python, tested without a bench.

## Alternatives Considered

### Alternative 1: Map from the JSON's dictionaries

- **Pros**: no rebuild.
- **Cons**: every amount a string, every group a dictionary that may lack any key; the mapping would parse and check what the model already types, and differ in kind from the outgoing one.
- **Why rejected**: Haflinger rebuilds the model; typed terms make the mapping's rules readable and checked.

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

- After an update of Haflinger that changes its model or its JSON, an intake read before is read again before its draft is made.

## Reconsideration Triggers

- The draft needs what the JSON leaves out, as the content of a file the e-invoice holds.

## Compliance

- `test_what_was_read_is_rebuilt_as_the_model` rebuilds the model of an e-invoice from the JSON the child writes and compares it with the one Haflinger reads; an intake whose JSON Haflinger can't read back waits, naming reading it again (`test_what_was_read_in_an_older_form_waits_to_be_read_again`, in a bench).
- `test_purchase_invoice.py` tests the draft's mapping without a bench.

## References

- [ADR-002](ADR-002-toolchain.md), [ADR-004](ADR-004-reading-in-a-child-process.md)
- [REQ-003](../../specs/req-003-incoming.md): REQ-003-PRS-F015
