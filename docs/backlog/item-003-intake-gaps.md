# ITEM-003: Intake gaps

| Meta | Value |
| :- | :- |
| **Status** | CANDIDATE |
| **Type** | bug |
| **Origin** | The improvement pipeline's third full code run, 2026-12-13; each point confirmed by its verifier |
| **Created** | 2026-12-14 |
| **Author** | loxy (drafted with Claude) |

## Summary

Three gaps of the intake, found by the third code run: cases where an intake loses a note or a link. Each needs an unusual sequence of steps, and none hits a bookkeeper in normal use, so they wait until a user has the case, or until the intake is worked on for another reason. While this item is in the backlog, `harness/suppressions.jsonl` names it for the three findings, so the pipeline's runs don't report them again; archived, they come back.

## Read again on an e-mail filed under another document

`read_again` clears `communication`, which for an e-mail that Frappe filed under another document, as a reply to a purchase order, is the intake's only link to it. After the click, `_email_to_take` no longer finds the e-mail, so the close guard and the scheduler's `_queue_again` treat the intake as one with files: Close goes through while the attachments are being taken, and a stopped taking is followed by a reading of no files, which ends "Not an e-invoice" (REQ-003-PRS-F002, REQ-003-PRS-F004).

Change: keep `communication` in `read_again`; have `_untouched` accept the intake's own e-mail, and `_take` skip the intake being taken again in its "taken already" lookup. Test (bench): such an e-mail whose taking failed once, Read again, then `_email_to_take` still names it, and `find_stopped` queues the taking, not a reading.

Related: the backlog line on such an e-mail whose taking was lost, which gives no intake at all.

## Read again erases Create supplier's note

`_settle` sets `warnings` to the company recognition's warning wherever the intake has no company. On an intake whose company wasn't recognized, and whose supplier was created with Create supplier, the note that the supplier lacks an address, and what the e-invoice lacked, is in `warnings` too, so Read again erases it, and the draft no longer names the missing address (REQ-003-PRS-F012).

Change: replace only the company's own line, by keeping it apart from Create supplier's note or by having `_settle` keep the lines it didn't write. Test (bench): an e-invoice without the seller's city whose BT-48 matches no company; Create supplier; set the company's Tax ID to BT-48; Read again; `warnings` still names the missing city.

## An unread file beside an e-invoice drafted at once

In an e-mail of two e-invoices, where one is read and gets its draft at once while the other runs past the time limit, is too large or its reading stops, the failure stays a row of the first intake. Once its draft is submitted, the intake leaves the default list and Read again is refused, so nothing points to the second invoice (REQ-003-PRS-F005).

Change, the smaller one: add the unread files to the first intake's warnings, so that the draft's notes name them. The larger one moves such rows to an intake of their own, Failed, as `_split_off` moves rows, which changes REQ-003-PRS-F005's text and Definition of Done.
