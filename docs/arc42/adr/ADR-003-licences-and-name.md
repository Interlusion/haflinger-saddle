# ADR-003: GPL-3.0, what the app uses and ships, and a name without ERPNext or Frappe

| Meta | Value |
| :- | :- |
| **Status** | Accepted |
| **Date** | 2026-12-12 |
| **Author** | loxy (drafted with Claude) |

## Context

The app imports ERPNext, which is licensed under GPL-3.0; code that imports it is bound by it. Haflinger chose its own licence for that reason, Apache-2.0, and left the app's to the app (HAFL-ADR-009).

What the app uses, and how it gets there:

| Material | Licence | How it reaches a bench |
| :- | :- | :- |
| ERPNext | GPL-3.0 | Installed by the administrator; the app imports it |
| Frappe | MIT | Installed by the administrator; the app imports it |
| Haflinger | Its own code Apache-2.0, which the Free Software Foundation counts as compatible with GPL-3.0; it ships third-party files unchanged, CEN's EN 16931 validation stylesheets under EUPL-1.2, OASIS's and UN/CEFACT's XML Schemas under their notices, W3C's XML Signature schema and SchXslt under MIT, and two copies of ETSI's XAdES schemas, as OASIS's UBL 2.1 ships them, with no notice and no known licence, so its package declares `Apache-2.0 AND EUPL-1.2 AND MIT AND W3C-19980720 AND LicenseRef-OASIS AND LicenseRef-UN-CEFACT` (read from Haflinger 0.7.0 on 2026-12-12) | Pinned in the app's `pyproject.toml` ([ADR-002](ADR-002-toolchain.md)) and installed by pip; the app imports it |
| Haflinger's own dependencies: `defusedxml`, `lxml`, `factur-x`, `pypdf`, and `iso4217`, which `factur-x` needs | PSF, BSD, BSD-3-Clause; `iso4217` Public Domain | Installed by pip with Haflinger; those ERPNext's image lacks are pinned in the app's `pyproject.toml` (ADR-002) |
| `saxonche` | Mostly MPL-2.0, its files marked "Incompatible With Secondary Licenses" | Pinned by exact version in the app's `pyproject.toml` (ADR-002) and installed by pip; Haflinger runs it in a worker process of its own (HAFL-ADR-010); whether that suffices beside GPL-3.0 is open ([ITEM-002](../../backlog/item-002-saxonche-licence.md)) |
| Ghostscript | AGPL-3.0 | A system package the administrator installs, or Frappe Cloud from the app's declaration ([ADR-001](ADR-001-a-frappe-app.md)); the app runs the `gs` program with files in and out |
| The code lists for EN 16931, as the European Commission publishes them | Units (UN/ECE Recommendations 20 and 21), VAT categories (UNTDID 5305) and payment means (UNTDID 4461): the United Nations', "all rights reserved"; exemption reasons (VATEX): the Commission's, CC BY 4.0 | Fetched from the Commission at install and imported (REQ-001-PRS-F008); the app doesn't ship them |
| ALYF's European e-Invoice (`alyf-de/eu_einvoice`) | GPL-3.0 | Prior work the app may reuse ([ITEM-001](../../backlog/item-001-invoices-in-erpnext.md)) |
| The sRGB colour profile `sRGB2014.icc` of the International Color Consortium | The ICC's terms for its profiles: "may be copied, distributed, embedded, made, used, and sold without restriction"; an altered version loses the ICC's identification and copyright | Shipped unchanged in the app, for Ghostscript's PDF/A conversion (REQ-002-PRS-F006), with a README naming its source and terms |
| veraPDF | GPL-3.0-or-later or MPL-2.0 | Runs in CI only, to check the ZUGFeRD PDF ([ADR-002](ADR-002-toolchain.md)) |

GPL-3.0 governs conveying, not running (GPL-3.0, sections 2 and 9): a company that runs ERPNext, the app and their dependencies on its own servers conveys nothing. The questions arise when the app is published, and when someone conveys an image or installer that holds the app with its dependencies.

The code lists' terms, as read on 2026-12-02: UNECE publishes its code lists free of charge, and the UN's terms for its websites allow downloading and copying "for the User's personal, non-commercial use, without any right to resell or redistribute them"; the UNTDID directory's page of the VAT categories (5305) says "Copyright United Nations, all rights reserved". The Commission redistributes them in its genericode files, whose pages state no licence; its legal notice licenses the EU's own content under CC BY 4.0 and leaves content the EU doesn't own to its rightholders. European e-Invoice ships the files, assuming them public domain.

Frappe's trademark policy doesn't allow "ERPNext" or "Frappe" in the name of a third-party product; a description may say "for ERPNext".

## Decision

- **The app is GPL-3.0**, as it imports ERPNext. A contribution is licensed under the same terms, with no separate agreement and no sign-off line ([CONTRIBUTING.md](../../../CONTRIBUTING.md)).
- **Code from other apps comes in with attribution**, and only under GPL-3.0 or a licence compatible with it, such as GPL-3.0-or-later, LGPL-3.0, MIT, BSD or Apache-2.0; GPL-2.0-only code doesn't come in. A file that takes such code keeps the source's copyright notice, and `THIRD-PARTY-NOTICES` names the source, its repository and commit, and its licence. ALYF's European e-Invoice is the first candidate.
- **Python dependencies of the app's own** need a licence compatible with GPL-3.0; any other needs an ADR. `saxonche` is named in the app's `pyproject.toml` only so that a bench installs the version the tests ran with ([ADR-002](ADR-002-toolchain.md)); the app never imports it, and it runs only in Haflinger's worker process (HAFL-ADR-010). Whether that suffices beside GPL-3.0 is settled before the app is published ([ITEM-002](../../backlog/item-002-saxonche-licence.md)), and so is whether Haflinger's third-party files, which the app requires but doesn't ship, ETSI's XAdES schemas among them, whose licence is unknown, pass this rule; until then `saxonche` is the rule's one exception.
- **Programs the app runs, such as Ghostscript**, are installed by the administrator, not shipped with the app; the app runs them as separate programs with files in and out, and changes nothing of them. Ghostscript's AGPL-3.0 then asks nothing of the app: its network clause (AGPL-3.0, section 13) binds those who modify Ghostscript. This is a reading, not legal advice.
- **The code lists are fetched, not shipped.** The app holds the address and SHA-256 of one release of the Commission's genericode files and imports the lists from it at install (REQ-001-PRS-F008); each company gets them from their publisher, and the app passes none of them on. The UN's terms allow no redistribution; the Commission's own list of exemption reasons comes in the same way, so that all four have one way in.
- **Files the app ships but didn't write** keep their own terms: each set comes from its publisher's source, with a README naming the source, the version and the terms, and the terms are checked before the files come in.
- **Tools that run only in CI**, such as veraPDF, are neither shipped nor installed with the app.
- **The name**: Haflinger Saddle in prose, `haflinger_saddle` as the app and package, `haflinger-saddle` as the repository; the project code `SADL`. "ERPNext" and "Frappe" are not in the project or package name; descriptions may say "for ERPNext", and the README says the app is not affiliated with Frappe Technologies.

## Alternatives Considered

### Alternative 1: A permissive licence, as Haflinger's

**Rejected because**: the app imports ERPNext; a licence other than GPL-3.0 would not hold for the combined work.

### Alternative 2: Only the Frappe Framework, MIT, and none of ERPNext's code

**Rejected because**: the app works on ERPNext's sales and purchase invoices, their taxes and their print formats ([ITEM-001](../../backlog/item-001-invoices-in-erpnext.md)), so it imports ERPNext.

### Alternative 3: A name with ERPNext in it

**Rejected because**: Frappe's trademark policy.

## Consequences

### Positive

- Code from other GPL-3.0 apps for ERPNext, such as ALYF's, can come in with attribution.
- What the app ships of others' work is visible next to it, with its terms.

### Negative

- The app can't be published until the question on `saxonche` is settled ([ITEM-002](../../backlog/item-002-saxonche-licence.md)).
- Licences of reused code and shipped files are tracked by hand.
- Installing the app fetches the code lists from `ec.europa.eu`; without access, the administrator imports them later (REQ-001-PRS-F008). A new release of the lists is a change of the address and the checksum.

## Reconsideration Triggers

1. A lawyer's answer on `saxonche` beside the GPL-3.0 app ([ITEM-002](../../backlog/item-002-saxonche-licence.md)).
2. UNECE licenses its code lists for redistribution, or the Commission stops publishing them in genericode; the app could then ship them, or would need another source.
3. The app is to be conveyed with Ghostscript or `saxonche` in one image or installer, which brings their licence texts and notices with it.
4. Frappe changes its trademark policy.

## Compliance

- The app SHALL NOT contain code under a licence incompatible with GPL-3.0.
- Code taken from another project SHALL keep its copyright notice and be listed in `THIRD-PARTY-NOTICES`.
- Every set of files the app ships but didn't write SHALL state its source, version and terms next to it.
- The app SHALL NOT ship the code lists of UNECE.
- The project and package names SHALL NOT contain "ERPNext" or "Frappe".

## References

- Affects: arc42 [§2](../README.md#2-constraints), [§11](../README.md#11-risks-and-technical-debt)
- [ADR-001](ADR-001-a-frappe-app.md), [ADR-002](ADR-002-toolchain.md), [ITEM-001](../../backlog/item-001-invoices-in-erpnext.md), [ITEM-002](../../backlog/item-002-saxonche-licence.md), [AGENTS.md](../../../AGENTS.md)
- HAFL-ADR-009, HAFL-ADR-010, among [Haflinger's ADRs](https://github.com/Interlusion/haflinger/blob/main/docs/arc42/adr/README.md)
- [GNU General Public License v3.0](https://www.gnu.org/licenses/gpl-3.0.html), [GNU Affero General Public License v3.0](https://www.gnu.org/licenses/agpl-3.0.html)
- [GNU licences: compatibility with GPL-3.0](https://www.gnu.org/licenses/license-list.html)
