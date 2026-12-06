# Architecture Decision Records

Decisions about Haflinger Saddle. The architecture they shape is in the [arc42 overview](../README.md). Decisions about the library are [Haflinger's ADRs](https://github.com/Interlusion/haflinger/blob/main/docs/arc42/adr/README.md).

| ADR | Title | Status | Last changed |
| :- | :- | :- | :- |
| [ADR-001](ADR-001-a-frappe-app.md) | A Frappe app in the bench, with nothing else to host | Accepted | 2026-11-20 |
| [ADR-002](ADR-002-toolchain.md) | Toolchain: ERPNext 16, Haflinger within a minor version, the mapping tested without a bench | Accepted | 2026-12-04 |
| [ADR-003](ADR-003-licences-and-name.md) | GPL-3.0, what the app uses and ships, and a name without ERPNext or Frappe | Accepted | 2026-12-04 |
| [ADR-004](ADR-004-reading-in-a-child-process.md) | Received files read in a child process | Accepted | 2026-12-06 |
| [ADR-005](ADR-005-what-was-read-as-the-model.md) | What was read, rebuilt as Haflinger's model for the draft | Accepted | 2026-12-06 |

New ADRs take the highest number + 1 and start as Proposed. An ADR is Accepted when the maintainer accepts it; ADR-001 was accepted on 2026-11-20, ADR-002 and ADR-003 on 2026-12-01, ADR-004 and ADR-005 on 2026-12-06. Until the app's 1.0.0, Proposed and Accepted ADRs alike are edited in place; from then on, an Accepted ADR is no longer rewritten, a typo or a link aside: a change is a new ADR that supersedes it. An ADR's `Date` is the date of its last change; an edit updates it in the ADR and in its row above. Agent-drafted ADRs say so under Author.
