# Installing and setting up

| Meta | Value |
| :- | :- |
| **Date** | 2026-12-06 |
| **Status** | Draft |

How to install Haflinger Saddle into an ERPNext 16 site and set up what it needs. The app is in development; this guide grows with it.

## Installing the app

```bash
bench get-app https://github.com/Interlusion/haflinger-saddle
bench --site <site> install-app haflinger_saddle
```

The app needs nothing else to host ([ADR-001](../arc42/adr/ADR-001-a-frappe-app.md)). Two things of the bench's own must run, as they do in a bench made by `bench init` or Frappe's images:

- **A worker for the `long` queue.** It reads received files in the background (REQ-003-PRS-F005).
- **The scheduler.** It fetches e-mails and finds a reading that stopped, as when the system ended a worker for lack of memory (REQ-003-PRS-F002).

### The ZUGFeRD PDF

The ZUGFeRD PDF of an outgoing invoice needs Ghostscript on the system, as the package `ghostscript` on Debian and Ubuntu. Without it, the invoice keeps its XML as the e-invoice, and shows why there is no ZUGFeRD PDF (REQ-002-PRS-F005).

## Taxes of purchase invoice drafts

ERPNext's German setup keeps its purchase taxes templates at 0 % and names seven accounts in each item tax template, all at its rate, such as `19% - EX`. With "Automatically add Taxes and Charges from Item Tax Template" on in the Accounts Settings, as it is unless set, ERPNext adds a tax row for each of them to an invoice, and charges 133 % on a line at 19 %: in the form, and in the drafts the app makes, which then say so (REQ-003-PRS-F020). With that setup, switch the setting off. A setup with a purchase taxes template per rate, whose item tax templates name only the account of another rate, needs it on.

## Receiving e-invoices by e-mail

Each e-mail that arrives in the mailbox becomes an intake, with one intake for each e-invoice it holds (REQ-003-PRS-F004). The app has no mail code of its own: an ERPNext e-mail account fetches the e-mails and creates the intake.

1. **Use a mailbox of its own for invoices**, such as `rechnungen@example.com`, which only ERPNext reads. An e-mail opened in a mail client first is marked as read, and ERPNext fetches only unread e-mails unless told otherwise.
2. **Create an Email Account** for it, with Enable Incoming ticked.
   - With IMAP (Use IMAP ticked): in the IMAP Folder table, add the folder, usually `INBOX`, with Append To set to **E-Invoice Intake**. Where people read the mailbox too, set Email Sync Option to **ALL**. The first fetch then takes the folder's existing e-mails too, up to Initial Sync Count, each as an intake: start with an empty folder, or lower the count.
   - Without IMAP: set Append To on the account to **E-Invoice Intake**.
3. **Let e-invoices of up to 20 MB through** (REQ-003-PRS-F007): set the account's Attachment Limit (MB) to at least 20, or leave it empty, and System Settings' Max File Size (MB) to at least 20, or leave it empty for 25. Frappe drops a larger attachment without a trace.
4. **Allow XML and PDF uploads**: where System Settings' Allowed File Extensions is set, it must name `XML` and `PDF`. Frappe applies it to uploads only, not to e-mails or the files an e-invoice holds.

An intake shows the e-mail's sender, subject and date. A reply to an earlier e-mail, an e-mail whose subject names an intake, and one Frappe files under another document, such as a reply to a purchase order, get intakes of their own; the earlier intake or document stays as it was. Where an intake shows no files, as when taking an e-mail failed, Read again takes its attachments again.

### Viruses

The app reads received files only through Haflinger, in a separate process, and offers them only for download (ADR-004, REQ-003-PRS-F009). It doesn't scan them for viruses: let the mail server or the infrastructure do that, as for any other mailbox.

## References

- [REQ-002: Outgoing invoices](../specs/req-002-outgoing.md), [REQ-003: Incoming invoices](../specs/req-003-incoming.md)
- [ADR-001: A Frappe app in the bench, with nothing else to host](../arc42/adr/ADR-001-a-frappe-app.md)
- [ADR-004: Received files read in a child process](../arc42/adr/ADR-004-reading-in-a-child-process.md)
