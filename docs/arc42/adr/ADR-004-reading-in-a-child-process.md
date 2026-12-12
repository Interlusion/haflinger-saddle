# ADR-004: Received files read in a child process

| Meta | Value |
| :- | :- |
| **Status** | Accepted |
| **Date** | 2026-12-12 |
| **Author** | loxy (drafted with Claude) |

## Context

An intake's received files come from anyone (REQ-003-URS-NF001). REQ-003-PRS-F008 bounds the reading of one file to 2 minutes, and its official rules and German VAT check to 45 seconds each. Haflinger's `read_invoice` and `haflinger.pdf.extract_xml` take a size limit, and run in the caller's process; their only time limit is Haflinger's own on looking for the invoice in a PDF, a few seconds, which the app shows as "time limit" (HAFL-ITEM-015), not on parsing the XML (HAFL-REQ-003, Assumptions). `validate` and `check_german_vat` take a time limit, but it bounds only Saxon, which runs in a worker process of its own (HAFL-ADR-010): they parse the XML, check it against the XML Schema and read it again in the caller's process first.

The app reads in Frappe's background job (REQ-003-PRS-F005). The job's own timeout, which RQ enforces, ends the whole job: the files after the one that took too long stay unread, and the intake keeps its "reading" mark until REQ-003-PRS-F002's check finds it within 15 minutes. A crafted file that crashes the reading, or takes so much memory that the system ends the process, takes the job down the same way.

## Decision

- **All of Haflinger's work on a file runs in a child process**, one per file: a new Python interpreter in isolated mode (`python -I`), so that neither the working directory nor `PYTHON*` variables change what it imports, which imports Haflinger and nothing of Frappe, started with `subprocess` and given the file's bytes on its standard input. It reads the e-invoice, the XML file or the one a PDF holds, then has the official rules and, for a seller in Germany, the German check run on it, each with the time that remains of the file's 2 minutes, at most 45 seconds, as Haflinger bounds them; a check left without time gives "no verdict".
- **The job ends the child** once the file's 2 minutes are spent, or sooner where less is left of the job's 6 minutes (REQ-003-PRS-F005), with its whole process group, which it starts in a group of its own, so that Saxon's worker ends with it. Once the 6 minutes are spent, it reads no further file, which the intake names unread. As a backstop, should the job itself die, the child limits its CPU time, which Saxon's worker inherits, to a multiple of its 2 minutes.
- **What the child read comes back as JSON** on its standard output, a line as each part is done: the terms read, with the model's names, and the reading's findings first, then each check's findings. Where the job ends the child during a check, it keeps what was read, and each check not done gives "no verdict". The job needs no model of its own, and a child that a crafted file took over can hand it only data, never code, as a pickle could.
- A child that is ended before it read the file, crashes or exits with an error gives that file "time limit" or "reading stopped" at once, and the intake Failed where no other file held an e-invoice; its exit code and error output go to Frappe's error log.

## Alternatives Considered

### Alternative 1: Only the job's timeout

- **Pros**: no code of the app's own around Haflinger.
- **Cons**: one file ends the whole job; the intake waits up to 15 minutes for "reading stopped", and REQ-003-PRS-F008's "time limit" can't be told apart.
- **Why rejected**: it doesn't meet REQ-003-PRS-F008.

### Alternative 2: A signal in the job's process

- **Pros**: no second process.
- **Cons**: RQ times the job with `SIGALRM` itself; a signal reaches Python only between its own steps, not inside a long call into lxml; a crash or an exhausted memory still ends the job.
- **Why rejected**: it bounds less than it seems to.

### Alternative 3: Only `read_invoice` in the child, the checks in the job

- **Pros**: Saxon's worker started once per job, not once per file.
- **Cons**: the checks parse and read the file again in the job's process, unbounded in time and memory; the model has to come back as a pickle.
- **Why rejected**: it leaves the part of the checks that a crafted file can exploit in the job.

### Alternative 4: `multiprocessing`

- **Pros**: the standard library's own process pool.
- **Cons**: `fork` copies the job's process with its database connection, which a child must never touch; `spawn` and `forkserver` import the parent's main module again, which is Frappe's or RQ's runner.
- **Why rejected**: a plain interpreter with `subprocess` shares nothing with the job.

## Consequences

**Positive:**

- A file that hangs, crashes or exhausts memory ends its child only; the job goes on with the next file, and the intake shows why at once. The child, and Saxon's worker it starts, ask the system to end them first where memory runs out, so that it ends the reading rather than the database or a web worker.
- Each file's checks are bounded by its own 2 minutes and by what remains of the job's 6: a file that hangs costs the files after it no more than its 2 minutes.
- The child imports Haflinger only, so what it touches is what the file needs.

**Negative:**

- Each file starts an interpreter, imports Haflinger and starts Saxon's worker, a few seconds; reading runs in the background, where that doesn't matter.
- What a later step needs of the model, such as the draft, comes from the JSON or from a child of its own; the files an e-invoice holds (BT-125) come back in it as Base64.
- Frappe reads a PDF as it stores it, also one an e-invoice holds, in the job, as it does at upload; only the job's own timeout bounds that.
- The bench's Python must be able to run the app's module as `python -m`, which it can wherever the app is installed.

## Reconsideration Triggers

- Haflinger bounds the time of reading and of the checks' own parsing, in a process of its own.
- Frappe's workers can no longer start a process, as on a host that forbids it.

## Compliance

- `test_reading_time_limit` (REQ-003-PRS-F008) has the child ended and the intake Failed, "time limit".
- The child's module imports nothing of Frappe, which ruff and a test check; a test has a module in the working directory that the child must not load.

## References

- [REQ-003](../../specs/req-003-incoming.md): REQ-003-PRS-F005, REQ-003-PRS-F008
- HAFL-ADR-010, Haflinger's worker process for Saxon
