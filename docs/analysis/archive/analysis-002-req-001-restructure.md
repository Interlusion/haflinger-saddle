# Analysis 002: REQ-001 restructure

| Meta | Value |
| :- | :- |
| **Date** | 2026-12-18 |
| **Status** | Archived |
| **Audience** | Maintainer, for the next amendment of REQ-001 |
| **Purpose** | What the restructure of five of REQ-001's requirements changed, how it was checked, and the defects of the spec it found |

Archived on 2026-12-18: every finding was carried into REQ-001. The SHALLs without a case got their Definition of Done cases, citing the tests that already proved them, and three new tests where none did; the readings the code decides are worded as it decides them, and the two places of mechanism by what a caller sees. The maintainer decided the rest: REQ-001-PRS-F004's exceptions stay limits that point to the requirements of REQ-002 and REQ-003 that state them; its case for two rules is two cases; REQ-001-PRS-F003 says that an outgoing invoice states no charge (BT-102). REQ-001-PRS-F006 was laid out in labelled bullets with these changes.

______________________________________________________________________

## 1. Executive Summary

Four requirements of [REQ-001](../../specs/req-001-core.md), REQ-001-PRS-F002, F003, F004 and F008, were restructured for readability: labelled bullets in the Description, one Definition of Done case per bullet, tests where the original tied them. Their meaning is unchanged: an independent ledger listed everything the original says, and three refuters (completeness, validity, reliability) found no HIGH or MED problem caused by the restructure in them in the final round. REQ-001-PRS-F006, restructured in the same batch, stays as it was, as a MED remained there after the two fix rounds the restructure allows. The refuters also found defects the original already had, which a restructure may not fix: five SHALLs without a Definition of Done case, ambiguities, and two places of mechanism (section 3.2).

______________________________________________________________________

## 2. Context / Motivation

REQ-001 is the spec everyone reads first. Most of its 24 requirements are short; five held a Description of 160 to 410 words in one paragraph and a Definition of Done in one sentence, with lines of up to 2,401 characters. The restructure, a mode of the specifying-requirements skill (1.14.1), changes only the layout, so it counts as a documentation change with no decision-log entry (REQ-001 is Draft and has no log). It ran on those five in one batch of about 2,450 words.

______________________________________________________________________

## 3. Findings

### 3.1 The restructure

One batch: REQ-001-PRS-F002, F003, F004, F006 and F008, 2,456 words.

| The four applied (F002, F003, F004, F008) | Before | After |
| :- | -: | -: |
| Words | 1,916 | 2,085 |
| Longest line | 2,401 | 976 |
| Labelled bullets | 0 | 22 |

The text grew because split sentences and split cases repeat the original's own words, as the rules require.

Refuters' counts of problems the restructure caused:

| Round | HIGH | MED | LOW | Fixed after the round |
| :- | -: | -: | -: | :- |
| 1 | 0 | 0 | 12 | F003's 19 % case back to one case, word for word: its split had settled an ambiguity of the original |
| 2 | 0 | 2 | 8 | Evidence for a whole Definition of Done back to a parenthesised line after the list; F008's two failure cases back to one, so that "then" spans both |
| 3 | 0 | 1 | 3 | None: the limit of two fix rounds was reached |

The round-3 MED is F006's: its two test names that closed runs of cases stand as bullets of their own, tied to no case. As the skill says, that part wasn't applied. At the maintainer's choice, F002, F003, F004 and F008, which round 3 found free of caused HIGH and MED problems, were applied, and F006 stays as it was.

Left at LOW in the applied four: F004's three "Exception, for REQ-002/REQ-003" labels, two of them the same and none on a case (their cases are in REQ-002 and REQ-003); the label "Link" on a case that presupposes the link.

Cost: about 780,000 agent tokens (ledger 60,000, restructurer 73,000, refuters about 645,000 over three rounds), against the skill's estimate of 525,000 for a batch.

### 3.2 Defects of the original

#### Must Fix

None.

#### Should Fix

- REQ-001-PRS-F003: no case for the categories of the VAT breakdown (BT-118) and of an allowance or charge (BT-95, BT-102); every case maps a line's category (BT-151).
- REQ-001-PRS-F004: no case for what a message holds for an incoming e-invoice: the business terms Haflinger names, the labels of the draft's fields that may hold each, its location in the e-invoice. REQ-003 may prove it, but REQ-001 doesn't point there.
- REQ-001-PRS-F004: no case for "The app SHALL NOT show a traceback in place of a message".
- REQ-001-PRS-F008: no case or inspection for "The app SHALL NOT ship the lists".
- REQ-001-PRS-F006: no case that "Protect Attached Files" is switched on for Sales Invoice and Purchase Invoice; nor for "changes its hash" and "for the Administrator too" under another File taking the hash; nor for making a draft's kept e-invoice public.

#### Suggestions

- REQ-001-PRS-F002 Refusal: "and naming a code in its own field that the list doesn't hold" reads two ways: a further part of the refusal of a record without its code, or a second refusal. The several-codes case doesn't check that the refusal names the codes.
- REQ-001-PRS-F003: no case that a System Manager can link, nor for BT-120 and "unless the invoice states its own text"; the refusal for a line without an item tax template "names it" (the invoice) in the case, "the invoice's taxes field" in the Description.
- REQ-001-PRS-F004: statements without a modal that read as obligations: "the message names where ERPNext looks for one" (no bank account, no case), "a draft sales invoice shows the draft's check instead", and the three exceptions. Summary is checked only where findings follow, Role only for a stored refusal; the Role case names an Item Manager the Description doesn't. "its location in the e-invoice": the finding's, the term's or the field's. "also a submit without validation": replaces the messages, or the messages are shown after one. The `PEPPOL-EN16931-R020` case: do the customer conditions and "without Haflinger's summary" apply to it.
- REQ-001-PRS-F006: what `test_a_kept_e_invoice_stays_with_its_submitted_or_cancelled_invoice` covers (the submitted sales invoice cases too, or only the purchase invoice's); whether "in a bench" holds for all its tests or the rename test alone; whether "and so SHALL another File that takes its hash" carries "for the Administrator too".
- REQ-001-PRS-F008: the settings' import "under the same check" has no case with a wrong SHA-256; "which lists are missing and why" against "the cause" in the case; the timeout says "at most 10 seconds for each of the Commission's addresses", the case "a fetch waits 10 seconds for a connection".
- Gate 3: F004 names Haflinger's `write_cii` where REQ-002-PRS-F003 would carry the reason; F006's case "checking a File looks up no other File of its URL but the app's" tests how the check works, where the SHALL states that it takes no longer.

### 3.3 Candidates for an ADR

None: the Rationales give reasons or facts, not mechanism a caller doesn't see.

### 3.4 Hygiene gates 1–10 on the applied requirements

01. Reimplementation test: PASS
02. No conventions as requirements: PASS
03. No file paths, code identifiers or wiring: FAIL in the original too (F004 `write_cii`, F006's file check)
04. No CI gates: PASS
05. Cross-reference, don't duplicate: PASS
06. Every SHALL verifiable: FAIL in the original too (the SHALLs without a case above)
07. No ambiguous terms: FAIL in the original too (the readings above)
08. PRS coverage: PASS (unchanged)
09. The body states only the current state: PASS
10. Decision log shape: N/A (REQ-001 is a draft)

______________________________________________________________________

## 4. Recommendations

- Carry the Should Fix items into REQ-001, each with its Definition of Done case and, where untested, its test, as REQ-003's were (tests first).
- Settle the Suggestions where the code decides them, and ask the maintainer where it doesn't.
- Restructure REQ-001-PRS-F006 again once the skill settles how a test that closes a run of cases is laid out: the allowed changes put a test list that closes a run of cases in a bullet of its own after the run, while the refuters rated that very layout LOW in one round and MED in the next (F006, and the whole-requirement evidence in F004 and F008). Either rule changes, or the refuters are told the layout is allowed.
- The other 19 requirements of REQ-001 are short and need no restructure.

______________________________________________________________________

## 5. Open Questions

- Whether the three exceptions of REQ-001-PRS-F004 and its other statements without a modal are obligations of REQ-001, or descriptions of what REQ-002 and REQ-003 require.
