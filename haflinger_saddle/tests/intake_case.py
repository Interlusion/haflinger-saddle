"""What the tests of the intake share: their test cases, the users they act as, and the names of
the suppliers, companies and states they use. A test case here holds no test, so that a module
that imports it runs its own tests alone."""

import dataclasses
import json
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import frappe
from haflinger import PaymentTerm, invoice_to_data

from haflinger_saddle import intake
from haflinger_saddle.intake import job as intake_job
from haflinger_saddle.intake import receiving as intake_receiving
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.tests.received_files import ubl_invoice
from haflinger_saddle.tests.test_gather import COMPANY
from haflinger_saddle.tests.test_submit import LEITWEG_ID, SubmitTestCase
from haflinger_saddle.tests.test_translations import in_language

DOCTYPE = "E-Invoice Intake"
NO_DRAFT_YET = "no draft made yet"


def said(line) -> str:
    """A line of a form's box as the form writes it: its field, where it names one, then its
    message and hint (REQ-003-PRS-F026); a line of the intake's form is text already."""
    if isinstance(line, str):
        return line
    text = f"{line['field']}: {line['message']}" if line["field"] else line["message"]
    return f"{text} {line['hint']}" if line.get("hint") else text


READER = "einkauf-lesen@example.com"


def as_reader(case) -> None:
    """Acts as a user who may read purchase invoices but not change them, nor read intakes, as
    a Purchase User, until the test ends."""
    if not frappe.db.exists("User", READER):
        user = {"doctype": "User", "email": READER, "first_name": "Example"}
        frappe.get_doc(
            {**user, "send_welcome_email": 0, "roles": [{"role": "Purchase User"}]}
        ).insert(ignore_permissions=True)
    frappe.set_user(READER)
    case.addCleanup(frappe.set_user, "Administrator")


# The seller of `ubl_invoice`, a supplier of the site unless a test says otherwise.
SELLER = "Example Lieferant GmbH"
SELLER_VAT = "DE123456789"


class IntakeTestCase(SubmitTestCase):
    # Whether reading makes the draft at once, as it does; the tests of reading leave it out.
    DRAFTS = False

    def setUp(self):
        super().setUp()
        if not self.DRAFTS:
            leave_out = patch.object(intake_job, "_draft_at_once")
            leave_out.start()
            self.addCleanup(leave_out.stop)
        if not frappe.db.exists("Supplier", {"supplier_name": SELLER}):
            frappe.get_doc(
                {"doctype": "Supplier", "supplier_name": SELLER, "tax_id": SELLER_VAT}
            ).insert()

    def received(self, *files: tuple[str, bytes]):
        """A new intake of the files, not read yet."""
        return intake_receiving.create(list(files))

    def read(self, doc):
        """The intake once the background job read it; the job's commit of its reading mark is
        left out, so that the test's changes are rolled back."""
        with patch.object(frappe.db, "commit"):
            intake.read(doc.name)
        doc.reload()
        return doc

    def marked(self, doc, minutes_ago: float):
        """The intake, marked as being read since `minutes_ago`."""
        started = frappe.utils.now_datetime() - timedelta(minutes=minutes_ago)
        doc.db_set("reading_started", started)
        return doc

    def ago(self, doc, minutes: float) -> None:
        """The intake as last changed `minutes` ago."""
        changed = frappe.utils.now_datetime() - timedelta(minutes=minutes)
        frappe.db.set_value(DOCTYPE, doc.name, "modified", changed, update_modified=False)

    def next_step(self, doc) -> str:
        """What the intake's form says to do next, as it loads."""
        doc = frappe.get_doc(DOCTYPE, doc.name)
        doc.run_method("onload")
        return doc.get_onload().get("next_step") or ""

    def offered(self, doc) -> set[str]:
        """What the intake's form offers its user, as it loads: close, read_again, create_draft,
        create_supplier."""
        doc = frappe.get_doc(DOCTYPE, doc.name)
        doc.run_method("onload")
        return {name for name, offered in (doc.get_onload().get("offers") or {}).items() if offered}

    def in_language(self, lang: str) -> None:
        in_language(self, lang)

    def results(self, doc) -> dict[str, str]:
        """What became of each received file, by its name."""
        return {row.file_name: row.result for row in doc.files}

    def findings(self, doc, listed: str) -> list[str]:
        """The rules of the findings in one of the intake's lists."""
        return [row.rule for row in doc.findings if row.list == listed]

    def xrechnung_xml(self) -> bytes:
        """A CII invoice, as the app writes one in XRechnung."""
        self.profile("XRechnung", LEITWEG_ID)
        invoice = self.sales_invoice()
        invoice.submit()
        return self.kept_file(invoice)[1]

    def zugferd_pdf(self) -> bytes:
        """A ZUGFeRD PDF, as the app writes one in EN 16931."""
        self.profile("EN 16931")
        invoice = self.sales_invoice()
        invoice.submit()
        content = self.kept_file(invoice)[1]
        self.assertTrue(content.startswith(b"%PDF"))
        return content


# VAT identifiers of the form DE's, whose check digit is wrong, so that none is a company's.
OUR_VAT = "DE111222330"
OTHER_VAT = "DE987654329"
THIRD_VAT = "DE555666772"
OTHER_IBAN = "DE16000000002345678901"


class RecognitionTestCase(IntakeTestCase):
    def unique(self, name: str) -> str:
        """A name of its own for this test: the class's records outlive it."""
        return f"{name} {frappe.generate_hash(length=6)}"

    def supplier(self, name: str, tax_id: str | None = None, **fields) -> str:
        """A supplier of the name, under a record name of its own, as ERPNext would give a second
        supplier of one name."""
        doc = frappe.get_doc(
            {"doctype": "Supplier", "supplier_name": name, "tax_id": tax_id, **fields}
        )
        return doc.insert(set_name=self.unique(name)).name

    def supplier_account(
        self, supplier: str, iban: str | None, disabled: int = 0, **fields
    ) -> None:
        if not frappe.db.exists("Bank", "Example Bank"):
            frappe.get_doc({"doctype": "Bank", "bank_name": "Example Bank"}).insert()
        frappe.get_doc(
            {
                "doctype": "Bank Account",
                "account_name": self.unique("Konto"),
                "bank": "Example Bank",
                "party_type": "Supplier",
                "party": supplier,
                "iban": iban,
                "disabled": disabled,
                **fields,
            }
        ).insert()

    def intake_of(self, **invoice):
        return self.intake_of_bytes(ubl_invoice(**invoice))

    def intake_of_bytes(self, xml: bytes):
        return self.read(self.received(("rechnung.xml", xml)))


SECOND_COMPANY = "Example Zwei GmbH"

# Users of the site: one who may create purchase invoices for the first company alone, one who
# may also delete them, and one who may do neither.
BUYER = "einkauf@example.com"
MANAGER = "buchhaltung@example.com"
OUTSIDER = "verwaltung@example.com"

# One who may create purchase invoices for the second company alone, not the site's default.
SECOND_BUYER = "einkauf-zwei@example.com"


def second_company_and_users() -> None:
    """The second company, and the users of the site the permission tests act as."""
    if not frappe.db.exists("Company", SECOND_COMPANY):
        frappe.get_doc(
            {
                "doctype": "Company",
                "company_name": SECOND_COMPANY,
                "abbr": "EZG",
                "default_currency": "EUR",
                "country": "Germany",
            }
        ).insert()
    for user, role, company in (
        (BUYER, "Accounts User", COMPANY),
        (MANAGER, "Accounts Manager", COMPANY),
        (OUTSIDER, "System Manager", None),
        (SECOND_BUYER, "Accounts User", SECOND_COMPANY),
    ):
        if frappe.db.exists("User", user):
            continue
        frappe.get_doc(
            {
                "doctype": "User",
                "email": user,
                "first_name": "Example",
                "send_welcome_email": 0,
                "roles": [{"role": role}],
            }
        ).insert(ignore_permissions=True)
        if company:
            # For purchase invoices alone, which Frappe doesn't apply to the intake itself.
            frappe.get_doc(
                {
                    "doctype": "User Permission",
                    "user": user,
                    "allow": "Company",
                    "for_value": company,
                    "apply_to_all_doctypes": 0,
                    "applicable_for": "Purchase Invoice",
                }
            ).insert(ignore_permissions=True)


KNOWN = "a known invoice number"
DRAFT_MADE = "Draft made"
PURCHASE_INVOICE = "Purchase Invoice"


def term(description: str | None, due_date: date | None, amount: Decimal | None) -> PaymentTerm:
    """A payment term without a discount: its terms (BT-20), due date (BT-9) and partial
    amount (BT-X-275)."""
    return PaymentTerm(description=description, due_date=due_date, partial_amount=amount)


class DraftTestCase(RecognitionTestCase):
    DRAFTS = True

    def draft(self, doc):
        """The intake's purchase invoice draft."""
        self.assertEqual(doc.status, DRAFT_MADE, doc.reason)
        return frappe.get_doc(PURCHASE_INVOICE, doc.purchase_invoice)

    def create_draft(self, doc):
        intake.create_draft(doc.name)
        doc.reload()
        return doc

    def notes(self, doc) -> str:
        """What the intake's or draft's form shows of its warnings, as it loads."""
        doc = frappe.get_doc(doc.doctype, doc.name)
        doc.run_method("onload")
        return " ".join(said(line) for line in doc.get_onload().get("haflinger_notes") or [])

    def onload(self, draft) -> dict:
        """What the server gives the draft's form as it loads."""
        draft = frappe.get_doc(PURCHASE_INVOICE, draft.name)
        draft.run_method("onload")
        return draft.get_onload()

    def lines(self, draft, key: str) -> list[dict]:
        """The lines of the draft's box the server gives under `key` as the form loads."""
        return self.onload(draft).get(key) or []

    def leads_to(self, line: dict, draft, field: str) -> None:
        """The line begins with the draft's field and leads to it (REQ-003-PRS-F026)."""
        label = frappe.get_meta(PURCHASE_INVOICE).get_field(field).label
        self.assertEqual(line["field"], label)
        target = {"doctype": PURCHASE_INVOICE, "name": draft.name, "field": field}
        self.assertEqual(line["target"], target)

    def seller(self) -> str:
        return frappe.db.get_value("Supplier", {"supplier_name": SELLER})

    def drafted_with(self, **changes):
        """The intake, and the draft the operator makes, of an e-invoice whose model has
        `changes`, as Haflinger reads them from a CII: 3 at 100.00, without VAT, as the test
        site links no purchase taxes template to its category."""
        with patch.object(intake_job, "_draft_at_once"):
            doc = self.received(("rechnung.xml", ubl_invoice(number=self.unique("R"), period=True)))
            doc = self.read(doc)
        model = purchase_invoice.invoice_of_read(json.loads(doc.read_values))
        totals = dataclasses.replace(
            model.totals,
            vat_total=Decimal("0.00"),
            total_with_vat=Decimal("300.00"),
            amount_due=Decimal("300.00"),
        )
        model = dataclasses.replace(model, **{"totals": totals, **changes})
        read_values = json.dumps(invoice_to_data(model, contents="omit"))
        frappe.db.set_value(DOCTYPE, doc.name, "read_values", read_values)
        intake.create_draft(doc.name)
        doc.reload()
        return doc, self.draft(doc)
