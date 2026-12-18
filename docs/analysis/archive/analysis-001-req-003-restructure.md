# Analysis 001: REQ-003 restructure

| Meta | Value |
| :- | :- |
| **Date** | 2026-12-17 |
| **Status** | Archived |
| **Audience** | Maintainer, for the next amendment of REQ-003 |
| **Purpose** | What the restructure of REQ-003's PRS changed, how it was checked, and the defects of the spec it found |

Archived on 2026-12-18: every finding was carried into REQ-003. The contradictions were resolved as the code and its tests decide them; the SHALLs without a case got their Definition of Done cases and, where untested, their tests; the ambiguities and the mechanism (Gate 3) were settled as the code decides, the one open reading by the maintainer (REQ-003-PRS-F007, several files failing). The candidates for an ADR (3.3) stay as Rationale, by the maintainer's decision. A restructure of REQ-001 and REQ-002 stays optional.

______________________________________________________________________

## 1. Executive Summary

All 30 PRS requirements of [REQ-003](../../specs/req-003-incoming.md) (REQ-003-PRS-F001 to REQ-003-PRS-NF004) were restructured for readability: labelled bullets in the Description, one Definition of Done case per bullet, tests beside the cases they prove. The meaning is unchanged: for each batch an independent ledger listed everything the original says, and three refuters (completeness, validity, reliability) found no HIGH or MED problem caused by the restructure in the final round. The refuters and the restructurers also found defects the original already had, which a restructure may not fix: two contradictions (REQ-003-PRS-NF004, REQ-003-PRS-F009), many SHALLs without a Definition of Done case, about 25 ambiguities, and Rationale that is mechanism. They are listed in section 3.2 for an amendment.

______________________________________________________________________

## 2. Context / Motivation

REQ-003's PRS had paragraphs of up to 2,842 characters, with a Description and a Definition of Done each in one run-on paragraph. The restructure, a mode of the requirements skill, changes only the layout, so it counts as a documentation change with no decision-log entry (REQ-003 is Draft and has no log anyway). It ran on REQ-003-PRS-F013 as a trial, then on the other 29 requirements in five batches of about 3,000 words.

______________________________________________________________________

## 3. Findings

### 3.1 The restructure, per batch

| Batch | Requirements | Words before → after | Longest line before → after | Rounds | HIGH/MED caused, round 1 → final |
| -- | -- | -- | -- | -- | -- |
| trial | F013 | 126 → 139 | 268 → 223 | 1 | 0 → 0 |
| 1 | F001–F004 | 2,841 → ~3,140 | 2,842 → 608 | 2 | 1 MED (F004 tests) → 0 |
| 2 | F005–F012, F014 | 2,749 → ~3,010 | 2,063 → 536 | 2 | 1 HIGH (F014 "it"), 4 MED (tests F005/F007/F009, F008 label) → 0 |
| 3 | F015 | 2,896 → ~3,090 | 2,661 → 2,198 (a table row) | 1 | 0 → 0 |
| 4 | F016–F023 | 2,660 → ~2,920 | 2,020 → ~1,200 | 2 | 2 MED (F017 scope, F019 role) → 0 |
| 5 | F024–NF004 | 2,713 → ~2,890 | 1,414 → ~1,170 | 3 (round 3: reliability only, after a label-only fix) | 1 MED (NF001 tests), then 1 MED (NF002 labels) → 0 |

Whole spec: 16,349 → 17,529 words (labels and repeated subjects); PRS lines over 500 characters: 55 → 18. Mechanical check against `main`: no ID, test name, number or quoted text lost; added are only repeated subjects ("20 MB", "BT-48", "0.25 at 85.50") and labels. One SHALL repeated where a sentence was split (F015 Rate: "Otherwise, the rate SHALL be …"), judged meaning-preserving by the validity refuter.

Left at LOW (caused): pronouns that now open a bullet ("it", "Each", "its") with the antecedent in the bullet before; a few loose labels (F026 "shows no line" under Field lines; F025 "SHALL NOT set a discount" under What to enter; F004 plain-PDF case under Other attachments); `test_a_long_list_is_shown_in_part` (F001) and the F019 bank tests now in the final test bullet rather than beside their case; F002 Reject label carried by no case, scheduler-check case unlabelled.

Agents: 5 ledgers, 5 restructurers (with their fixes), 15 + 12 + 1 refuters, plus the trial's 4: about 2.7 million agent tokens.

### 3.2 Defects of the original

Confirmed by refuters as MED "both" are marked (R); the rest were noted by the ledger or restructurer agents and not separately confirmed.

#### Must Fix

- REQ-003-PRS-NF004: contradiction. The Description says a bill number over 140 characters "makes the intake wait, naming BT-1 and the Supplier Invoice No"; the Definition of Done says it is "refused naming BT-1". (R)
- REQ-003-PRS-F009: "The end of the job's time SHALL end the reading as one the job doesn't expect, rather than list the file as not kept" against "no held file is kept" once the time is up, listed in one row as not kept; no case decides which. (R)
- REQ-003-PRS-F016: the permissions case requires ERPNext's reason and the supplier, but the SHALL only says the message names the user (case stricter than the requirement); unclear whether "each of these gives Waiting … and no draft" covers it.

The code and its tests already decide each of the three, so the amendment states what they do (read on 2026-12-18):

- REQ-003-PRS-NF004: the mapping refuses a bill number of 141 characters naming BT-1, and the intake then waits, saying the draft can't take it; "refused" in the Definition of Done is the mapping's refusal. The case should say the intake waits, naming BT-1.
- REQ-003-PRS-F009: two different ends. The reading's own time (6 minutes, REQ-003-PRS-F005), checked before each held file, keeps no further file and lists the rest in one row as not kept. The job's timeout, raised by the worker while a held file is being stored, ends the reading as one the job doesn't expect. The Description should name the two apart.
- REQ-003-PRS-F016: `test_a_draft_refused_for_permissions_says_why_and_whose` asserts Waiting, no draft, and a message naming the supplier and the user without the bare `PermissionError`. The SHALL should require what the case does.

#### Should Fix — SHALLs without a Definition of Done case

- REQ-003-PRS-F001: the BT-125 files and the findings shown; the steps to choose the company, choose the supplier, compare PDF and XML; "review and submit the draft".
- REQ-003-PRS-F002: the form asks before reading a closed intake again; reading again keeps company and supplier; the operator's name and timeline "also once it is read again"; several closed "with one reason". (R)
- REQ-003-PRS-F004: Append To account and IMAP folder; an e-mail added shown on its own intakes; an e-mail Frappe files under another document; the first-50 limit (tested only at 2); the lock wait as retry cause; a refused XML named "with Haflinger's reason". (R)
- REQ-003-PRS-F005: the drafts' share of the job's 7 minutes; storing what Haflinger read and found.
- REQ-003-PRS-F006: the check before submit counting all findings; the German check's "no verdict"; the finding's location.
- REQ-003-PRS-F007: Failed, "too large" for a PDF's invoice on an intake with no other e-invoice.
- REQ-003-PRS-F009: no received or held file in a page of its own; the time end ending the reading.
- REQ-003-PRS-F010: recognition by the buyer's name (BT-44).
- REQ-003-PRS-F011: "The e-mail's sender SHALL NOT count" (R); BT-32 as the offered tax ID; the account-found mismatch; "the last amendment of it".
- REQ-003-PRS-F012: a missing BT-35 or BT-40; the offer only while the intake waits for its supplier.
- REQ-003-PRS-F013: "and no draft" for a duplicate; the first intake in Waiting.
- REQ-003-PRS-F014: "also where the operator chooses the supplier"; a purchase invoice holding the number, "isn't cancelled"; "read earlier".
- REQ-003-PRS-F015: other codes REQ-001-PRS-F002 reports (R); "at once" for the draft; "A finding on a group's taxable amount SHALL name the lines' rate as its field"; a return's negative additional discount; a type code other than 380/381/384 and the operator's MAY; no unit carrying the code; "SHALL say to check the type code".
- REQ-003-PRS-F017: "has variants".
- REQ-003-PRS-F019: naming the payee (BG-10) (R); the payment-means exclusion (REQ-003-PRS-F024); amount due 0; both dialog texts; "last amendment of it".
- REQ-003-PRS-F020: `K`; "first in the e-invoice's order among groups with equal amounts"; "Disabled templates don't count"; the setting case checks the draft only, the SHALL says intake and draft.
- REQ-003-PRS-F021: "until the draft is submitted"; the signs for a return; "0 where it states none".
- REQ-003-PRS-F022: "read-only".
- REQ-003-PRS-F024: card means `48`, `54`, `55`.
- REQ-003-PRS-F025: the warning on the amendment of a cancelled purchase invoice.
- REQ-003-PRS-F026: the box's contents (R); a submitted or cancelled one with none shows no box; an amended purchase invoice; the REQ-003-PRS-F019 and REQ-003-PRS-F024 warnings in the box.
- REQ-003-PRS-NF001: delete permission by company; visibility while the intake has no company (R).
- REQ-003-PRS-NF002: the Administrator; a changed (not cleared) amended-from (R).
- REQ-003-PRS-NF003: inserts through a web form or an import.
- REQ-003-PRS-NF004: remarks, tax ID and address escaping; tax number lookup.

#### Should Fix — cases without a SHALL, or obligations without a modal

- REQ-003-PRS-F001: "a date of 0001-01-01 as stated" has no rule.
- REQ-003-PRS-F002: "one failing check leaves the scheduler's other checks to run"; Reject, cancelled-invoice outcomes, Busy and "left to it … stays Received" are indicative.
- REQ-003-PRS-F005: "the intake names them as such"; DoD "and the one it starts" (child process) not in the Description.
- REQ-003-PRS-F006: "flagged as the most severe"; "the missing verdict counts as a blocking finding".
- REQ-003-PRS-F007: "Haflinger SHALL read … only up to 20 MB" puts a SHALL on the library.
- REQ-003-PRS-F009: "a file whose copy fails stays as it was, logged"; Failed, "reading stopped" only in the DoD.
- REQ-003-PRS-F010: BT-48 recognition and the one-company fallback indicative.
- REQ-003-PRS-F011: "a disabled supplier isn't recognized"; "nor on a closed intake" only in the DoD.
- REQ-003-PRS-F012: "Create draft then makes the draft".
- REQ-003-PRS-F014: the ERPNext-check case rests on the Rationale only.
- REQ-003-PRS-F015: "an e-invoice of such lines alone waits" (may clash with the rule for an e-invoice without lines); "waits naming row 2" (row rule only in the Rationale).
- REQ-003-PRS-F019: "while the warning stays"; "which a System Manager adds where it is missing".
- REQ-003-PRS-F024: "for cash, to check whether it was paid already" has no verb.
- REQ-003-PRS-NF001: "which keeps the reason in its timeline".
- REQ-003-PRS-NF002: the Files sentence; "a file a user attached … beside them can be deleted".
- REQ-003-PRS-NF004: "kept whole in the description"; "cut to 140".

#### Suggestions — ambiguities (both readings in the original)

- REQ-003-PRS-F001: what "(among them the parties, …)" refers to; who "asked to ask an Accounts Manager" applies to; whether "each status is reached through its cause" covers every reason.
- REQ-003-PRS-F002: "a closed intake stays listed" against F001's default list; "where it still hasn't started" (intake or reading).
- REQ-003-PRS-F006: whether "where it has more" also conditions the draft's count.
- REQ-003-PRS-F007: "it" in "On an intake with no other e-invoice, it SHALL give Failed".
- REQ-003-PRS-F011: "change suppliers" (Description) against "change the supplier" (DoD).
- REQ-003-PRS-F013: "Other received files" (other than what).
- REQ-003-PRS-F014: "it" in the ERPNext-check case (the second file, or the operator's "Create draft"); the earlier record of "a second file".
- REQ-003-PRS-F015: "SHALL make it wait so" / "SHALL wait so too"; "so SHALL one whose VAT breakdown has a group without its taxable amount" (without lines only, or any); "so does one whose draft was deleted"; "waits, naming it"; "naming its row" against "naming the line".
- REQ-003-PRS-F017: "each compared exactly" (all three steps or the barcodes).
- REQ-003-PRS-F019: "while the intake is closed" (the cancelled draft, the amendment, or both); which tests run "in a bench".
- REQ-003-PRS-F020: several templates linked outside `S`; "with ERPNext's German setup" carried to the mixed-line cases; the scope of "nor, with a purchase template per rate, does a rounding amount".
- REQ-003-PRS-F023: "and so is one whose file was changed on disk" (with the reason?).
- REQ-003-PRS-F026: "a matching draft … shows no line" against the green-line rule.
- REQ-003-PRS-NF001: "for the Administrator too" in the Description only on closed intakes, in the DoD also on "purchase invoice exists".
- REQ-003-PRS-NF002: "any of these" (Refused); "also where Frappe's API forces it" (discarding only, or all); "naming the field" against "naming what it changes".
- REQ-003-PRS-NF004: "found by it".

#### Gate 3 (mechanism in the text)

- REQ-003-PRS-F002: "within the time its job may take".
- REQ-003-PRS-F004: the inspection case (locking read, index); "Frappe records no IMAP folder on an e-mail, so …" (rationale in the Description).
- REQ-003-PRS-F007: "as the intake stores it".
- REQ-003-PRS-F009: "which Frappe's own links send as downloads …", "so that Frappe can add to a name taken", "as it holds an e-mail's attachments", "as a line break would break its download".
- REQ-003-PRS-F012, REQ-003-PRS-F016: rationale inside the Description ("so that the operator can add the address", "so that one who may make it creates the draft").
- REQ-003-PRS-F020: "as the form does".
- REQ-003-PRS-NF002: the Checking case tests "looks up no other File by its bytes", not the SHALL.
- REQ-003-PRS-NF003: the e-mail flags case.

### 3.3 Candidates for an ADR (Rationale that is mechanism; all stayed in the spec)

- REQ-003-PRS-F002: "A database that ends a transaction for a deadlock takes its savepoints with it, so the reading is committed before the drafts are made, and each draft on its own."; possibly "A job may take its 7 minutes, 6 of them for reading (REQ-003-PRS-F005), and Frappe's scheduler checks every 4 minutes by default, so 15 minutes leave room for both."
- REQ-003-PRS-F007: "A crafted XML under 20 MB can also be read as many times its size, as of notes; 6 MB holds an invoice of thousands of lines and stays below the 16 MB MariaDB lets a statement send by default, also where escaping it for the statement doubles every character."
- REQ-003-PRS-F015: "ERPNext rounds a line's amount by the site's rounding method: … the amount ERPNext computed on the draft shows it."
- REQ-003-PRS-F025: the Rationale, mostly ERPNext's internals.

### 3.4 Hygiene gates 1–10

1 Reimplementation PASS · 2 No conventions PASS · 3 No mechanism FAIL (original's, above) · 4 No CI gates PASS · 5 Cross-reference PASS · 6 Every SHALL verifiable FAIL (original's untested SHALLs, above) · 7 No ambiguous terms FAIL (original's ambiguities, above) · 8 PRS coverage PASS · 9 Current state only PASS · 10 Decision log N/A (REQ-003 is Draft, no log).

No FAIL was caused by the restructure.

______________________________________________________________________

## 4. Recommendations

- Fix the three Must Fix items first, as the code and its tests decide them (3.2): wording only.
- Then amend REQ-003 for the untested SHALLs, requirement by requirement, together with the tests they lack (tests first); the ambiguities can be settled in the same amendments.
- Decide per candidate in 3.3 whether it becomes an ADR or stays as Rationale.
- REQ-001 and REQ-002 may follow the same layout; that is a separate restructure with its own cost.

______________________________________________________________________

## 5. Open Questions

None at present. Answered on 2026-12-18:

- Should the Description's labelled-bullet layout become the norm for new requirements in all specs? Yes, as the requirements skill's template already says: labelled bullets where a Description holds more than one group of obligations, and one Definition of Done case per bullet. The project adds no rule of its own; the gaps this run found in the skill's Restructure rules were fixed there.
- May a table stay in a labelled bullet? Yes, indented under it, which makes the list loose (a blank line between its bullets); the formatter keeps it as written when it runs with the project's `.mdformat.toml`. REQ-003-PRS-F015's table stays after its bullet, unindented, so that its list stays tight.
