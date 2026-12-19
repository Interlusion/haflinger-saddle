"""The e-invoice made at submit: which sales invoices get one (REQ-002-PRS-F002), made and kept,
or the submit refused with every refusal and finding shown (REQ-002-PRS-F003,
REQ-001-PRS-F004), the cases the mapping refuses (REQ-002-PRS-F011), the German VAT check only
for a company in Germany (REQ-001-PRS-F009), the values other apps add (REQ-002-PRS-F013), an
invoice not subject to VAT (REQ-002-PRS-F017) and the time limit (REQ-002-PRS-NF001)."""

import dataclasses
import hashlib
import time
from typing import Any
from unittest.mock import patch

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from frappe.model.document import Document
from frappe.utils import getdate
from haflinger import (
    Finding,
    Identifier,
    Invoice,
    InvoiceWriteError,
    Party,
    PrecedingInvoice,
    read_invoice,
    write_cii,
)
from haflinger.pdf import extract_xml
from rq.timeouts import JobTimeoutException

from haflinger_saddle import codes, kept, submit
from haflinger_saddle.invoice_fields import (
    DEFAULT_MODE_OF_PAYMENT,
    DELIVERY_DATE_FOLLOWED,
    PROFILE,
    SETTINGS,
)
from haflinger_saddle.mapping.sales_invoice import BUYER_REFERENCE, DELIVERY_DATE, TAX_NUMBER
from haflinger_saddle.tests.test_code_lists import remove_files_written_since
from haflinger_saddle.tests.test_codes import DOMESTIC, EU_GOODS, EXPORT, ITEM_TAX, SALES, make_list
from haflinger_saddle.tests.test_gather import (
    COMPANY,
    CUSTOMER,
    DOMESTIC_TAXES,
    VAT_7,
    VAT_19,
    GatherTestCase,
    address,
)
from haflinger_saddle.tests.test_invoice_fields import fiscal_year
from haflinger_saddle.tests.test_translations import in_language

LEITWEG_ID = "04011000-12345-67"
HOOK = "haflinger_saddle_before_write"
# Made up, as are the court and the company.
REGISTER_NUMBER = "HRB 00000"


# Functions another app lists under the hook (REQ-002-PRS-F013).


def _seller(invoice: Invoice) -> Party:
    if invoice.seller is None:
        msg = "The invoice has no seller"
        raise ValueError(msg)
    return invoice.seller


def address_the_buyer_by_leitweg_id(doc, invoice: Invoice) -> Invoice:
    if invoice.buyer is None:
        msg = "The invoice has no buyer"
        raise ValueError(msg)
    buyer = dataclasses.replace(
        invoice.buyer, electronic_address=Identifier(value=LEITWEG_ID, scheme="0204")
    )
    return dataclasses.replace(invoice, buyer=buyer)


def add_register_number(doc, invoice: Invoice) -> Invoice:
    seller = dataclasses.replace(
        _seller(invoice), legal_registration_id=Identifier(value=REGISTER_NUMBER)
    )
    return dataclasses.replace(invoice, seller=seller)


def state_the_register_court(doc, invoice: Invoice) -> Invoice:
    """The register number the function before added, with its court; fails without it."""
    registration = _seller(invoice).legal_registration_id
    if registration is None:
        msg = "No register number"
        raise ValueError(msg)
    seller = dataclasses.replace(
        _seller(invoice),
        additional_legal_information=f"Amtsgericht Musterstadt, {registration.value}",
    )
    return dataclasses.replace(invoice, seller=seller)


def add_an_unknown_scheme(doc, invoice: Invoice) -> Invoice:
    seller = dataclasses.replace(
        _seller(invoice),
        electronic_address=Identifier(value="rechnung@example.com", scheme="XX"),
    )
    return dataclasses.replace(invoice, seller=seller)


def fail(doc, invoice: Invoice) -> Invoice:
    msg = "The register is unreachable"
    raise RuntimeError(msg)


def throw(doc, invoice: Invoice) -> Invoice:
    frappe.throw("The register is unreachable")
    return invoice


def meet_a_deadlock(doc, invoice: Invoice) -> Invoice:
    raise frappe.QueryDeadlockError("Example")


def lose_the_connection(doc, invoice: Invoice) -> Invoice:
    raise frappe.db.OperationalError(2013, "Lost connection to server during query")


def run_out_of_time(doc, invoice: Invoice) -> Invoice:
    raise JobTimeoutException("Example")


def wait_for_a_lock(doc, invoice: Invoice) -> Invoice:
    raise frappe.QueryTimeoutError("Example")


def name_an_unknown_column(doc, invoice: Invoice) -> Invoice:
    raise frappe.db.OperationalError(1054, "Unknown column 'custom_example'")


def note_the_check(doc, invoice: Invoice) -> Invoice:
    frappe.flags.haflinger_checked = doc.flags.get("haflinger_check")
    return invoice


def return_nothing(doc, invoice: Invoice) -> None:
    pass


def _hook(function) -> str:
    return f"{__name__}.{function.__name__}"


class SubmitTestCase(GatherTestCase):
    def setUp(self):
        # Files written stay on disk when the database is rolled back: removed after the
        # rollback, which the base registers later and so runs first, those no File names.
        self.addCleanup(remove_files_written_since, time.time())
        super().setUp()
        fiscal_year(2026)
        frappe.db.set_single_value(SETTINGS, DEFAULT_MODE_OF_PAYMENT, "Wire Transfer")
        frappe.db.set_value("Company", COMPANY, "country", "Germany")
        self.profile("EN 16931")
        frappe.clear_messages()
        # The cache outlasts the rollback that ends each test, and names repeat in the next.
        submit.forget_all_attempts()
        # So do the callbacks for after a commit, which a full rollback drops: a test that
        # stops a submit leaves its note for the next test's commit otherwise.
        frappe.db.after_commit.reset()
        self.addCleanup(frappe.db.after_commit.reset)
        self.addCleanup(submit.forget_all_attempts)

    def without_post_code(self) -> str:
        """A customer address without a post code, which BR-DE-9 requires above 250 EUR."""
        return address(
            "Example Gather AG Lager",
            ("Customer", CUSTOMER),
            address_line1="Beispielweg 3",
            city="Wien",
            country="Austria",
        )

    def profile(self, profile: str, buyer_reference: str | None = None) -> None:
        """The customer's e-invoice profile and buyer reference, which its invoices take."""
        frappe.db.set_value(
            "Customer", CUSTOMER, {PROFILE: profile, BUYER_REFERENCE: buyer_reference}
        )

    def kept_files(self, invoice) -> list[str]:
        return frappe.get_all(
            "File",
            filters={"attached_to_doctype": "Sales Invoice", "attached_to_name": invoice.name},
            pluck="name",
        )

    def kept_file(self, invoice) -> tuple[str, bytes]:
        """The name and bytes of the one e-invoice kept with the invoice, as kept."""
        invoice.reload()
        (row,) = invoice.get(kept.TABLE)
        file = frappe.get_doc("File", row.file)
        content = file.get_content(encodings=())
        self.assertEqual(hashlib.sha256(content).hexdigest(), row.sha256)
        return file.file_name, content

    def kept_e_invoice(self, invoice) -> bytes:
        """The CII of the one e-invoice kept with the invoice: the XML, or the one a ZUGFeRD PDF
        holds."""
        _, content = self.kept_file(invoice)
        return extract_xml(content) if content.startswith(b"%PDF") else content

    def messages(self) -> str:
        """The messages shown since the test began."""
        return "\n".join(str(message.get("message")) for message in frappe.get_message_log())

    def assert_refused(self, invoice, *expected: str) -> str:
        """The submit fails with a message holding each of `expected`; the invoice stays a draft
        without an e-invoice. The message."""
        frappe.db.savepoint("submit")
        with self.assertRaises(frappe.ValidationError) as refused:
            invoice.submit()
        # What Frappe does with the transaction of a request or job that fails, with what it
        # would have done once it is committed.
        frappe.db.rollback(save_point="submit")
        frappe.db.after_commit.reset()
        message = str(refused.exception)
        # The app's refusal, not one of ERPNext's own validations.
        self.assertTrue("e-invoice" in message or "E-Rechnung" in message, message)
        for text in expected:
            self.assertIn(text, message)
        self.assertNotIn("Traceback", message)
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 0)
        self.assertEqual(self.kept_files(invoice), [])
        return message


class TestWhichInvoices(SubmitTestCase):
    # REQ-002-D008
    def test_an_invoice_with_none_gets_no_e_invoice(self):
        self.profile("None")
        invoice = self.sales_invoice()
        invoice.submit()
        self.assertEqual(invoice.get(PROFILE), "None")
        self.assertEqual(self.kept_files(invoice), [])
        self.assertNotIn("e-invoice", self.messages().lower())

    # REQ-002-D008
    def test_an_opening_invoice_gets_no_e_invoice(self):
        # A balance carried over: against the temporary opening account, as ERPNext requires.
        opening = frappe.get_all(
            "Account",
            filters={"company": COMPANY, "account_type": "Temporary", "is_group": 0},
            pluck="name",
        )[0]
        invoice = self.sales_invoice(
            is_opening="Yes",
            items=[
                {
                    "item_code": self.services,
                    "qty": 2,
                    "rate": 150,
                    "item_tax_template": VAT_19,
                    "income_account": opening,
                }
            ],
        )
        invoice.submit()
        self.assertEqual(invoice.get(PROFILE), "EN 16931")
        self.assertEqual(self.kept_files(invoice), [])
        self.assertNotIn("e-invoice", self.messages().lower())

    # REQ-002-D008
    def test_a_consolidated_invoice_gets_no_e_invoice(self):
        # As ERPNext's POS closing makes it, of the POS invoices handed out at the till.
        # ERPNext takes a consolidated invoice's line amounts as given, so it is made as any.
        invoice = self.sales_invoice()
        invoice.is_consolidated = 1
        # Since version 16.60, ERPNext keeps the field only with the flag its POS closing sets.
        invoice.flags.is_consolidated = True
        invoice.submit()
        self.assertEqual(invoice.get(PROFILE), "EN 16931")
        self.assertEqual(self.kept_files(invoice), [])
        self.assertNotIn("e-invoice", self.messages().lower())


class TestMessages(SubmitTestCase):
    """REQ-001-PRS-F004: each refusal and finding with the field its term came from, kept until
    the next attempt."""

    # REQ-001-D027, REQ-001-D035
    def test_a_finding_names_the_field_its_term_came_from(self):
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        self.assert_refused(invoice, "BR-DE-9 (fatal), Postal Code (Customer Address):")
        self.profile("XRechnung")
        self.assert_refused(self.sales_invoice(), "BR-DE-15 (fatal), Buyer reference:")

    # REQ-001-D031
    # REQ-002-D057
    def test_xrechnungs_finding_of_a_missing_buyer_e_mail_names_the_address(self):
        # PEPPOL-EN16931-R010, whose text names no term: Haflinger names BT-49 (HAFL-ITEM-020).
        self.profile("XRechnung", buyer_reference="Example reference")
        frappe.db.set_value("Address", self.customer_address, "email_id", None)
        invoice = self.sales_invoice()
        message = self.assert_refused(
            invoice, "PEPPOL-EN16931-R010 (fatal), Email Address (Customer Address):"
        )
        # Without Haflinger's summary above the findings, which name the same rules.
        self.assertNotIn("the invoice is not valid", message)
        # The e-mail added where the refusal says: the same draft is submitted.
        frappe.db.set_value("Address", self.customer_address, "email_id", "eingang@example.com")
        invoice.reload()
        invoice.submit()
        self.assertTrue(self.kept_e_invoice(invoice))

    # REQ-001-D032
    def test_xrechnungs_finding_of_a_missing_seller_e_mail_names_the_companys_field(self):
        # PEPPOL-EN16931-R020, for which Haflinger names BT-34 (HAFL-ITEM-020).
        self.profile("XRechnung", buyer_reference="Example reference")
        frappe.db.set_value("Company", COMPANY, "email", None)
        message = self.assert_refused(
            self.sales_invoice(), "PEPPOL-EN16931-R020 (fatal), Email (Company):"
        )
        self.assertNotIn("the invoice is not valid", message)

    # REQ-001-D028, REQ-001-D033
    def test_haflingers_summary_is_shown_where_no_findings_follow(self):
        # As Haflinger refuses an invoice it can't write before any rule runs.
        refusal = InvoiceWriteError("Example summary of the refusal")
        with patch.object(submit, "write_cii", side_effect=refusal):
            self.assert_refused(self.sales_invoice(), "Example summary of the refusal")

    # REQ-001-D025, REQ-001-D028
    def test_a_finding_without_a_term_the_mapping_filled_shows_haflingers_text_alone(self):
        finding = Finding(rule="BR-CO-15", flag="error", location="/", text="Totals differ")
        self.assertEqual(submit.finding_message(finding, {}), "BR-CO-15 (error): Totals differ")
        named = dataclasses.replace(finding, terms=("BT-112", "BT-106"))
        self.assertEqual(
            submit.finding_message(named, {"BT-112": "Grand Total"}),
            "BR-CO-15 (error), Grand Total: Totals differ",
        )

    # REQ-001-D036
    def test_the_messages_of_a_refused_submit_stay_until_the_next_attempt(self):
        missing = self.without_post_code()
        invoice = self.sales_invoice(customer_address=missing)
        self.assert_refused(invoice, "BR-DE-9")
        # After the rollback, as when the form is opened again.
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertTrue(attempt["refused"])
        self.assertIn("BR-DE-9 (fatal), Postal Code (Customer Address):", attempt["message"])
        # The next attempt replaces them: submitted, with the German check's information.
        frappe.db.set_value("Address", missing, "pincode", "1010")
        invoice.reload()
        invoice.set(DELIVERY_DATE, None)
        invoice.save()
        invoice.submit()
        # Kept once the submit is committed, which a test doesn't do.
        self.assertIsNone(submit.last_attempt(invoice.name))
        frappe.db.after_commit.run()
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertFalse(attempt["refused"])
        self.assertNotIn("BR-DE-9", attempt["message"])
        self.assertIn("BR-DE-TMP-32 (information), Delivery date:", attempt["message"])

    def test_an_attempt_without_messages_leaves_none(self):
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        self.assert_refused(invoice, "BR-DE-9")
        invoice.reload()
        invoice.set(PROFILE, "None")
        invoice.save()
        invoice.submit()
        self.assertIsNone(submit.last_attempt(invoice.name))

    def test_the_messages_of_a_completed_submit_are_kept_for_seven_days(self):
        invoice = self.sales_invoice()
        invoice.set(DELIVERY_DATE, None)
        invoice.save()
        invoice.submit()
        frappe.db.after_commit.run()
        self.assertIsNotNone(submit.last_attempt(invoice.name))
        key = frappe.cache.make_key(f"haflinger_saddle:last_attempt:{invoice.name}")
        self.assertTrue(6 * 24 * 3600 < frappe.cache.ttl(key) <= 7 * 24 * 3600)

    def test_a_deleted_invoice_leaves_no_messages_for_one_given_its_name(self):
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        self.assert_refused(invoice, "BR-DE-9")
        name = invoice.name
        invoice.delete()
        # Frappe gives a deleted invoice's name, the last of its series, to the next.
        self.assertEqual(self.sales_invoice().name, name)
        self.assertIsNone(submit.last_attempt(name))

    def test_an_invoice_refused_as_it_is_inserted_leaves_no_messages_for_the_next(self):
        # Inserted and submitted at once, as through the REST API: the rollback frees the name.
        frappe.db.savepoint("inserted")
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        with self.assertRaises(frappe.ValidationError):
            invoice.submit()
        frappe.db.rollback(save_point="inserted")
        self.assertEqual(self.sales_invoice().name, invoice.name)
        self.assertIsNone(submit.last_attempt(invoice.name))

    def test_frappes_clearing_of_its_cache_keeps_the_messages(self):
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        self.assert_refused(invoice, "BR-DE-9")
        # As on every migrate.
        frappe.clear_cache()
        self.assertIsNotNone(submit.last_attempt(invoice.name))

    # REQ-001-D080
    def test_the_messages_need_the_invoices_permission(self):
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        self.assert_refused(invoice, "BR-DE-9")
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            submit.last_attempt(invoice.name)


class TestSubmit(SubmitTestCase):
    # REQ-002-D010
    def test_a_refusal_leaves_a_draft_also_where_the_caller_goes_on(self):
        # As Auto Repeat catches the error and commits what is there.
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        with self.assertRaises(frappe.ValidationError):
            invoice.submit()
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 0)
        self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": invoice.name}))
        self.assertEqual(self.kept_files(invoice), [])

    # REQ-001-D055
    def test_a_kept_e_invoice_and_its_invoice_keep_their_names(self):
        # The invoice number its e-invoice states, and the file its row names (REQ-001-PRS-F006).
        self.profile("XRechnung", LEITWEG_ID)
        invoice = self.sales_invoice()
        invoice.submit()
        (row,) = invoice.get(kept.TABLE)
        for doctype, name in (("Sales Invoice", invoice.name), ("File", row.file)):
            with (
                self.subTest(doctype),
                self.assertRaisesRegex(frappe.ValidationError, "keeps its name"),
            ):
                frappe.rename_doc(doctype, name, "PROBE-RENAMED", force=True)
        self.assertTrue(frappe.db.exists("Sales Invoice", invoice.name))
        self.assertTrue(frappe.db.exists("File", row.file))

    # REQ-002-D069
    def test_a_discount_on_the_grand_total(self):
        # 249.50 at 19 % less 2 % of the grand total, ERPNext's default: it keeps the grand
        # total a cent below the net total plus the taxes (REQ-002-PRS-F022).
        invoice = self.sales_invoice(
            items=[
                {"item_code": self.services, "qty": 1, "rate": 249.5, "item_tax_template": VAT_19}
            ],
            apply_discount_on="Grand Total",
            additional_discount_percentage=2,
        )
        stored = (invoice.net_total, invoice.total_taxes_and_charges, invoice.grand_total)
        self.assertEqual(stored, (244.51, 46.46, 290.96))
        invoice.submit()
        xml = self.kept_e_invoice(invoice)
        for amount in (
            b"<ram:GrandTotalAmount>290.97</ram:GrandTotalAmount>",  # BT-112
            b"<ram:RoundingAmount>-0.01</ram:RoundingAmount>",  # BT-114
            b"<ram:DuePayableAmount>290.96</ram:DuePayableAmount>",  # BT-115
        ):
            self.assertIn(amount, xml)

    def test_the_e_invoice_is_made_once(self):
        with patch("haflinger_saddle.submit.write_cii", wraps=write_cii) as writing:
            invoice = self.sales_invoice()
            invoice.submit()
        self.assertEqual(writing.call_count, 1)
        self.assertTrue(self.kept_e_invoice(invoice))

    def test_an_invoice_changed_after_its_e_invoice_was_made_gets_it_anew(self):
        # As a Server Script or another app's handler that runs later before the submit.
        make = submit.before_submit

        def then_change(doc, method=None):
            make(doc, method)
            doc.po_no = "PO-CHANGED"

        with patch("haflinger_saddle.submit.before_submit", then_change):
            invoice = self.sales_invoice(po_no="PO-4711")
            invoice.submit()
        self.assertIn(b"PO-CHANGED", self.kept_e_invoice(invoice))  # BT-13

    def test_an_invoice_submitted_without_validation_still_gets_its_e_invoice(self):
        invoice = self.sales_invoice(**{PROFILE: "EN 16931"})
        invoice.flags.ignore_validate = True
        invoice.submit()
        self.assertTrue(self.kept_e_invoice(invoice))

    # REQ-002-D004
    def test_an_invoice_submitted_without_validation_gets_its_profile(self):
        # Its fields empty, as an insert without validation leaves them (REQ-002-PRS-F001,
        # REQ-002-PRS-F009).
        self.profile("XRechnung", LEITWEG_ID)
        run_method = Document.run_method

        def changes_of(invoice) -> int:
            """How often the invoice's submit runs the handlers of a change."""
            changes = []

            def counted(doc, method, *args, **kwargs):
                if doc.name == invoice.name and method == "on_change":
                    changes.append(method)
                return run_method(doc, method, *args, **kwargs)

            with patch.object(Document, "run_method", counted):
                invoice.submit()
            return len(changes)

        validated = changes_of(self.sales_invoice())
        invoice = self.sales_invoice()
        frappe.db.set_value("Sales Invoice", invoice.name, BUYER_REFERENCE, None)
        invoice.reload()
        self.assertFalse(invoice.get(PROFILE))
        invoice.flags.ignore_validate = True
        # Not again by the app, which fills the fields.
        self.assertEqual(changes_of(invoice), validated)
        stored = frappe.db.get_value(
            "Sales Invoice", invoice.name, [PROFILE, BUYER_REFERENCE], as_dict=True
        )
        self.assertEqual((stored[PROFILE], stored[BUYER_REFERENCE]), ("XRechnung", LEITWEG_ID))
        self.assertIn(LEITWEG_ID.encode(), self.kept_e_invoice(invoice))

    # REQ-002-D040
    def test_an_invoice_submitted_without_validation_gets_its_delivery_date(self):
        invoice = self.sales_invoice()
        # As an insert without validation leaves it (REQ-002-PRS-F008).
        frappe.db.set_value(
            "Sales Invoice",
            invoice.name,
            {DELIVERY_DATE: None, DELIVERY_DATE_FOLLOWED: None},
        )
        invoice.reload()
        invoice.flags.ignore_validate = True
        invoice.submit()
        stored = frappe.db.get_value("Sales Invoice", invoice.name, DELIVERY_DATE)
        # Not `getdate(None)`, which is today.
        self.assertIsNotNone(stored)
        self.assertEqual(getdate(stored), getdate(invoice.posting_date))

    # REQ-002-D014
    def test_a_refusal_once_written_says_the_invoice_is_submitted(self):
        # Submitted without validation, the e-invoice is made once the submit is written.
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        invoice.flags.ignore_validate = True
        with self.assertRaises(frappe.ValidationError):
            invoice.submit()
        # The caller, as Auto Repeat, commits what is there.
        frappe.db.after_commit.run()
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 1)
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertIn("submitted without an e-invoice", attempt["message"])
        self.assertIn("BR-DE-9", attempt["message"])

    # REQ-002-D014
    def test_a_file_not_kept_once_written_says_the_invoice_is_submitted(self):
        # The site's folder can't be written: neither a refusal nor the database's error.
        denied = PermissionError(13, "Permission denied")
        invoice = self.sales_invoice()
        with (
            patch("haflinger_saddle.kept.write_own", side_effect=denied),
            self.assertRaises(PermissionError),
        ):
            invoice.submit()
        # The caller, as Auto Repeat, commits what is there.
        frappe.db.after_commit.run()
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 1)
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertIn("submitted without an e-invoice", attempt["message"])
        self.assertIn("Permission denied", attempt["message"])

    def test_a_submit_rolled_back_to_a_savepoint_leaves_no_note(self):
        # As Frappe's automation runs a step: rolled back to its savepoint, then committed.
        denied = PermissionError(13, "Permission denied")
        invoice = self.sales_invoice()
        frappe.db.savepoint("haflinger_step")
        with (
            patch("haflinger_saddle.kept.write_own", side_effect=denied),
            self.assertRaises(PermissionError),
        ):
            invoice.submit()
        frappe.db.rollback(save_point="haflinger_step")
        frappe.db.after_commit.run()
        self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 0)
        self.assertIsNone(submit.last_attempt(invoice.name))

    def test_an_error_after_the_e_invoice_is_kept_leaves_no_note(self):
        keep = kept.keep

        def keep_then_fail(*args, **kwargs):
            keep(*args, **kwargs)
            raise OSError("after keeping")

        invoice = self.sales_invoice()
        with (
            patch("haflinger_saddle.kept.keep", side_effect=keep_then_fail),
            self.assertRaises(OSError),
        ):
            invoice.submit()
        frappe.db.after_commit.run()
        self.assertTrue(frappe.get_doc("Sales Invoice", invoice.name).get(kept.TABLE))
        self.assertIsNone(submit.last_attempt(invoice.name))

    # REQ-001-D036
    def test_a_submit_without_validation_replaces_the_last_attempts_messages(self):
        missing = self.without_post_code()
        invoice = self.sales_invoice(customer_address=missing)
        self.assert_refused(invoice, "BR-DE-9")
        frappe.db.set_value("Address", missing, "pincode", "1010")
        invoice.reload()
        invoice.flags.ignore_validate = True
        invoice.submit()
        frappe.db.after_commit.run()
        attempt = submit.last_attempt(invoice.name)
        self.assertFalse(attempt and attempt["refused"])

    # REQ-002-D089
    def test_xrechnung_without_a_mode_of_payment_fails_br_de_1(self):
        self.profile("XRechnung", LEITWEG_ID)
        frappe.db.set_single_value(SETTINGS, DEFAULT_MODE_OF_PAYMENT, None)
        self.assert_refused(self.sales_invoice(), "BR-DE-1 (fatal)")

    # REQ-002-D009
    def test_a_complete_invoice_is_submitted_with_its_e_invoice_kept(self):
        for profile, buyer_reference in (("EN 16931", None), ("XRechnung", LEITWEG_ID)):
            with self.subTest(profile=profile):
                self.profile(profile, buyer_reference)
                invoice = self.sales_invoice()
                invoice.submit()
                self.assertEqual(invoice.docstatus, 1)
                # EN 16931 as a ZUGFeRD PDF, XRechnung as XML (REQ-002-PRS-F004).
                name, content = self.kept_file(invoice)
                self.assertEqual(len(self.kept_files(invoice)), 1)  # nothing else attached
                extension = "pdf" if profile == "EN 16931" else "xml"
                self.assertEqual(name, f"{invoice.name}.{extension}")
                self.assertTrue(content.startswith(b"%PDF" if extension == "pdf" else b"<?xml"))
                cii = self.kept_e_invoice(invoice)
                self.assertIn(f"<ram:ID>{invoice.name}</ram:ID>".encode(), cii)  # BT-1

    # REQ-001-D066
    # REQ-002-D010
    def test_a_blocking_finding_of_the_german_vat_check_refuses_the_submit(self):
        # More than 250 EUR, to a customer address without a post code.
        without_post_code = address(
            "Example Gather AG Lager",
            ("Customer", CUSTOMER),
            address_line1="Beispielweg 3",
            city="Wien",
            country="Austria",
        )
        invoice = self.sales_invoice(customer_address=without_post_code)
        self.assertGreater(invoice.grand_total, 250)
        # The rule, its severity and Haflinger's text, apart from the official rules.
        self.assert_refused(invoice, "German VAT check", "BR-DE-9 (fatal)", "(BT-53)")

    # REQ-001-D066
    def test_the_german_vat_check_runs_only_for_a_company_in_germany(self):
        frappe.db.set_value("Company", COMPANY, "country", "Austria")
        without_post_code = address(
            "Example Gather AG Lager",
            ("Customer", CUSTOMER),
            address_line1="Beispielweg 3",
            city="Wien",
            country="Austria",
        )
        invoice = self.sales_invoice(customer_address=without_post_code)
        invoice.submit()
        self.assertTrue(self.kept_e_invoice(invoice))
        self.assertNotIn("BR-DE-9", self.messages())

    # REQ-002-D011
    def test_xrechnung_without_a_buyer_reference_refuses_the_submit(self):
        self.profile("XRechnung")
        invoice = self.sales_invoice()
        self.assertFalse(invoice.get(BUYER_REFERENCE))
        self.assert_refused(invoice, "Official rules", "BR-DE-15 (fatal)")

    # REQ-001-D068
    # REQ-002-D012
    def test_the_german_vat_checks_other_findings_are_shown(self):
        # More than 250 EUR, its delivery date cleared by the operator.
        invoice = self.sales_invoice()
        invoice.set(DELIVERY_DATE, None)
        invoice.save()
        invoice.submit()
        self.assertTrue(self.kept_e_invoice(invoice))
        self.assertIn("BR-DE-TMP-32 (information)", self.messages())

    # REQ-001-D026
    def test_a_refusal_of_the_mapping_names_its_field_and_row(self):
        invoice = self.sales_invoice(
            items=[
                {"item_code": self.services, "qty": 1, "rate": 50, "item_tax_template": VAT_19},
                {"item_code": self.services, "qty": 1, "rate": 50, "uom": "Box"},
            ]
        )
        label = frappe.get_meta("Sales Invoice Item").get_label("uom")
        self.assert_refused(invoice, "BT-130", label, "Row 2", "Box")

    # REQ-001-D037
    # REQ-002-D013
    def test_a_refusal_says_what_to_do(self):
        message = self.assert_refused(
            self.sales_invoice(customer_address=self.without_post_code()), "BR-DE-9"
        )
        self.assertIn("submit it again", message)
        self.assertIn("None", message)
        # A unit without a code: where to link one.
        invoice = self.sales_invoice(
            items=[{"item_code": self.services, "qty": 1, "rate": 50, "uom": "Box"}]
        )
        self.assert_refused(
            invoice, "Box", "Applies To", "Common Code", "System Manager", "Item Manager"
        )

    # REQ-001-D080
    def test_a_user_who_may_not_submit_gets_no_e_invoice(self):
        user = "example-no-submit@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Example",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Sales User"}],
                }
            ).insert(ignore_permissions=True)
        invoice = self.sales_invoice()
        self.addCleanup(frappe.set_user, "Administrator")
        frappe.set_user(user)
        with (
            patch.object(submit, "_attempt") as attempt,
            self.assertRaises(frappe.PermissionError),
        ):
            invoice.submit()
        frappe.set_user("Administrator")
        attempt.assert_not_called()
        self.assertEqual(self.kept_files(invoice), [])


class TestRefusedCases(SubmitTestCase):
    def expense_account(self) -> str:
        return frappe.get_all(
            "Account",
            filters={"company": COMPANY, "root_type": "Expense", "is_group": 0},
            pluck="name",
            limit=1,
        )[0]

    # REQ-001-D035
    # REQ-002-D077
    def test_each_case_refuses_the_submit_naming_its_field_or_row(self):
        original = self.sales_invoice(**{PROFILE: "None"})
        original.submit()
        account = self.expense_account()
        cost_center = frappe.get_cached_value("Company", COMPANY, "cost_center")
        cases: dict[str, tuple[str, dict[str, Any]]] = {
            "a debit note naming no invoice": ("Adjustment Against", {"is_debit_note": 1}),
            "a line of quantity 0": (
                "Quantity",
                {
                    "is_debit_note": 1,
                    "return_against": original.name,
                    "items": [
                        {
                            "item_code": self.services,
                            "qty": 0,
                            "rate": 10,
                            "item_tax_template": VAT_19,
                        }
                    ],
                },
            ),
            "a tax row not on the net total": (
                "Actual",
                {
                    "taxes": [
                        {
                            "charge_type": "Actual",
                            "account_head": DOMESTIC_TAXES[0]["account_head"],
                            "description": "Pauschale",
                            "tax_amount": 5,
                        }
                    ]
                },
            ),
            "a tax included in the rate": (
                "included",
                {"taxes": [{**row, "included_in_print_rate": 1} for row in DOMESTIC_TAXES]},
            ),
            "a cash or non-trade discount": (
                "Cash or Non Trade Discount",
                {
                    "is_cash_or_non_trade_discount": 1,
                    "additional_discount_account": account,
                    "discount_amount": 10,
                },
            ),
            "a write-off": (
                "Write Off",
                {
                    "is_pos": 1,
                    "payments": [{"mode_of_payment": "Cash", "amount": 260.8}],
                    "write_off_amount": 1,
                    "write_off_account": account,
                    "write_off_cost_center": cost_center,
                },
            ),
            "a negative additional discount": ("Discount", {"discount_amount": -10}),
        }
        for case, (named, values) in cases.items():
            with self.subTest(case=case):
                self.assert_refused(self.sales_invoice(**values), named)


class TestHook(SubmitTestCase):
    # REQ-002-D079
    def test_another_app_adds_a_value(self):
        with self.patch_hooks({HOOK: [_hook(add_register_number)]}):
            invoice = self.sales_invoice()
            invoice.submit()
        self.assertIn(REGISTER_NUMBER.encode(), self.kept_e_invoice(invoice))  # BT-30

    # REQ-002-D080
    def test_the_functions_run_in_order_each_seeing_the_one_before(self):
        hooks = [_hook(add_register_number), _hook(state_the_register_court)]
        with self.patch_hooks({HOOK: hooks}):
            invoice = self.sales_invoice()
            invoice.submit()
        self.assertIn(
            f"Amtsgericht Musterstadt, {REGISTER_NUMBER}".encode(),
            self.kept_e_invoice(invoice),
        )  # BT-33

    # REQ-002-D081
    def test_what_another_app_adds_is_checked(self):
        with self.patch_hooks({HOOK: [_hook(add_an_unknown_scheme)]}):
            self.assert_refused(self.sales_invoice(), "BR-CL-25")

    # REQ-001-D035
    # REQ-002-D082
    def test_a_function_that_raises_refuses_the_submit_with_its_message(self):
        with self.patch_hooks({HOOK: [_hook(fail)]}):
            self.assert_refused(self.sales_invoice(), _hook(fail), "The register is unreachable")

    # REQ-002-D082
    def test_a_deadlock_in_a_function_stops_the_submit(self):
        # As without the app, not a refusal the bookkeeper corrects, as for printing
        # (REQ-002-PRS-F013, REQ-002-PRS-F005).
        for function, raised in (
            (meet_a_deadlock, frappe.QueryDeadlockError),
            (lose_the_connection, frappe.db.OperationalError),
            (run_out_of_time, JobTimeoutException),
        ):
            invoice = self.sales_invoice()
            with (
                self.subTest(function.__name__),
                self.patch_hooks({HOOK: [_hook(function)]}),
                self.assertRaises(raised),
            ):
                invoice.submit()
            self.assertIsNone(submit.last_attempt(invoice.name))

    # REQ-002-D082
    def test_a_query_error_in_a_function_refuses_the_submit(self):
        # After an unknown column, the transaction goes on.
        with self.patch_hooks({HOOK: [_hook(name_an_unknown_column)]}):
            self.assert_refused(self.sales_invoice(), "custom_example")

    # REQ-002-D083
    def test_a_wait_for_a_lock_once_written_says_the_invoice_is_submitted(self):
        # Submitted without validation, the e-invoice is made once the submit is written.
        invoice = self.sales_invoice()
        invoice.flags.ignore_validate = True
        with (
            self.patch_hooks({HOOK: [_hook(wait_for_a_lock)]}),
            self.assertRaises(frappe.QueryTimeoutError),
        ):
            invoice.submit()
        # The caller, as Auto Repeat, commits what is there.
        frappe.db.after_commit.run()
        attempt = submit.last_attempt(invoice.name)
        self.assertIsNotNone(attempt)
        self.assertIn("submitted without an e-invoice", attempt["message"])

    def test_a_message_a_function_shows_itself_is_shown_once(self):
        with self.patch_hooks({HOOK: [_hook(throw)]}):
            self.assert_refused(self.sales_invoice(), _hook(throw), "The register is unreachable")
        self.assertEqual(self.messages().count("The register is unreachable"), 1)

    def test_a_function_that_returns_no_invoice_is_named(self):
        with self.patch_hooks({HOOK: [_hook(return_nothing)]}):
            self.assert_refused(self.sales_invoice(), _hook(return_nothing), "None")

    # REQ-002-D084
    def test_the_drafts_check_calls_the_functions_with_the_flag(self):
        # REQ-002-PRS-F018: the check takes the submit's steps, the functions' too.
        self.addCleanup(frappe.flags.pop, "haflinger_checked", None)
        with self.patch_hooks({HOOK: [_hook(note_the_check)]}):
            submit.check(self.sales_invoice().name)
        self.assertTrue(frappe.flags.haflinger_checked)


def said(line: dict[str, Any]) -> str:
    """All a line of the draft's check says: its message and its references."""
    return " ".join([line["message"], *line["references"]])


EMPTY = "is empty; the e-invoice needs a value"


class TestCheck(SubmitTestCase):
    """REQ-002-PRS-F018: the draft says whether its e-invoice can be made, leading to each field
    that stops it."""

    def problems(self, invoice, rule: str) -> list[dict[str, Any]]:
        """The lines of the draft's check that stop the submit for the rule."""
        checked = submit.check(invoice.name)
        self.assertIsNotNone(checked)
        return [line for line in checked["problems"] if rule in said(line)]

    def as_accounts_user(self) -> None:
        """The session's user from here on: an Accounts User, who may change sales invoices and
        contacts, but not the company or the customer."""
        user = frappe.get_doc(
            {
                "doctype": "User",
                "email": "buchhaltung@example.com",
                "first_name": "Erika",
                "send_welcome_email": 0,
                "roles": [{"role": "Accounts User"}],
            }
        ).insert()
        frappe.set_user(user.name)
        self.addCleanup(frappe.set_user, "Administrator")

    # REQ-002-D114
    def test_a_complete_draft_is_ready(self):
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        checked = submit.check(self.sales_invoice().name)
        self.assertIsNotNone(checked)
        self.assertEqual((checked["profile"], checked["problems"]), ("XRechnung", []))

    # REQ-002-D114
    def test_the_german_checks_other_findings_are_shown_on_a_ready_draft(self):
        invoice = self.sales_invoice()
        invoice.set(DELIVERY_DATE, None)
        invoice.save()
        checked = submit.check(invoice.name)
        self.assertIsNotNone(checked)
        self.assertEqual((checked["profile"], checked["problems"]), ("EN 16931", []))
        self.assertIn("BR-DE-TMP-32", " ".join(said(note) for note in checked["notes"]))

    # REQ-002-D115, REQ-002-D118
    def test_a_missing_e_mail_leads_to_the_billing_address(self):
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        frappe.db.set_value("Address", self.customer_address, "email_id", None)
        (line,) = self.problems(self.sales_invoice(), "PEPPOL-EN16931-R010")
        self.assertEqual(line["field"], "Email Address (Customer Address)")
        # What is wrong first, then the rule as the reference, without its severity.
        self.assertEqual(line["message"], EMPTY)
        self.assertEqual(
            line["references"],
            [
                "PEPPOL-EN16931-R010: [PEPPOL-EN16931-R010]-Buyer electronic address MUST be"
                " provided"
            ],
        )
        target = {
            "doctype": "Address",
            "name": self.customer_address,
            "field": "email_id",
            "row": None,
        }
        self.assertEqual(line["target"], target)
        self.assertIsNone(line["hint"])

    # REQ-002-D115
    def test_a_missing_buyer_reference_leads_to_the_invoices_field(self):
        self.profile("XRechnung")
        invoice = self.sales_invoice()
        (line,) = self.problems(invoice, "BR-DE-15")
        self.assertEqual(line["field"], "Buyer reference")
        self.assertEqual(line["message"], EMPTY)
        target = {"doctype": "Sales Invoice", "name": invoice.name, "field": BUYER_REFERENCE}
        self.assertEqual(line["target"], target | {"row": None})

    # REQ-002-D124, REQ-002-D125
    def test_a_refusal_of_the_mapping_leads_to_the_field_it_names(self):
        # The invoice's Company Tax ID, which ERPNext copies from the company.
        frappe.db.set_value(
            "Company", COMPANY, {"tax_id": "DE123.456.789", TAX_NUMBER: "12/345/67890"}
        )
        invoice = self.sales_invoice()
        checked = submit.check(invoice.name)
        self.assertIsNotNone(checked)
        (line,) = checked["problems"]
        self.assertEqual(line["field"], "Company Tax ID")
        self.assertIn("BT-31", line["message"])
        target = {"doctype": "Company", "name": COMPANY, "field": "tax_id", "row": None}
        self.assertEqual(line["target"], target)
        # Copied when the invoice is saved: corrected on the company, it is saved again.
        self.assertIn("save the invoice", line["hint"])

    # REQ-002-D124
    def test_a_refusal_while_the_records_are_read_leads_to_the_row(self):
        invoice = self.sales_invoice(
            items=[
                {"item_code": self.services, "qty": 1, "rate": 50, "item_tax_template": VAT_19},
                {"item_code": self.services, "qty": 1, "rate": 50, "uom": "Box"},
            ]
        )
        (line,) = self.problems(invoice, "BT-130")
        target = {"doctype": "Sales Invoice", "name": invoice.name, "field": "items", "row": 2}
        self.assertEqual(line["target"], target)

    # REQ-002-D123
    def test_a_finding_that_doesnt_block_is_listed_apart(self):
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        invoice.set(DELIVERY_DATE, None)
        invoice.save()
        checked = submit.check(invoice.name)
        self.assertIsNotNone(checked)
        (line,) = checked["problems"]
        self.assertIn("BR-DE-9", said(line))
        self.assertIn("BR-DE-TMP-32", " ".join(said(note) for note in checked["notes"]))

    # REQ-002-D116, REQ-002-D118
    def test_one_gap_several_rules_report_is_one_line(self):
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        frappe.db.set_value("Company", COMPANY, {"tax_id": None, TAX_NUMBER: None})
        checked = submit.check(self.sales_invoice().name)
        self.assertIsNotNone(checked)
        (line,) = checked["problems"]
        self.assertEqual(line["target"]["field"], "tax_id")
        self.assertEqual(line["message"], EMPTY)
        rules = {reference.split(":")[0] for reference in line["references"]}
        self.assertEqual(rules, {"BR-S-02", "BR-CO-26", "BR-DE-16"})
        # Each rule's text once, without its severity.
        self.assertEqual(len(line["references"]), len(set(line["references"])))
        self.assertNotIn("(fatal)", said(line))

    # REQ-002-D117
    def test_a_note_on_the_field_of_a_blocking_line_is_part_of_it(self):
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        frappe.db.set_value("Company", COMPANY, "phone_no", None)
        checked = submit.check(self.sales_invoice().name)
        self.assertIsNotNone(checked)
        (line,) = checked["problems"]
        self.assertEqual(line["target"], self.company_field("phone_no"))
        self.assertIn("BR-DE-6", said(line))
        self.assertIn("BR-DE-27", said(line))
        self.assertNotIn("BR-DE-27", " ".join(said(note) for note in checked["notes"]))

    # REQ-002-D119
    def test_a_cleared_customer_address_is_one_line_on_the_invoices_field(self):
        # XRechnung: an EN 16931 invoice adds Factur-X's finding on the element, which names no
        # term.
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        invoice = self.sales_invoice()
        # As a user clearing it: ERPNext fills it in when the invoice is made.
        frappe.db.set_value("Sales Invoice", invoice.name, "customer_address", None)
        checked = submit.check(invoice.name)
        self.assertIsNotNone(checked)
        (line,) = checked["problems"]
        target = {"doctype": "Sales Invoice", "name": invoice.name, "field": "customer_address"}
        self.assertEqual(line["target"], target | {"row": None})
        self.assertEqual(line["message"], EMPTY)
        self.assertIn("BR-10", said(line))
        self.assertIn("BR-11", said(line))

    # REQ-002-D120
    def test_a_line_without_a_vat_rate_leads_to_the_items(self):
        items = [{"item_code": self.services, "qty": 1, "rate": 50, "item_tax_template": None}]
        invoice = self.sales_invoice(items=items)
        (line,) = self.problems(invoice, "BR-S-05")
        self.assertEqual(line["target"]["field"], "items")

    # REQ-002-D121
    def test_the_ready_box_names_the_buyers_e_mail_address(self):
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        checked = submit.check(self.sales_invoice().name)
        self.assertIsNotNone(checked)
        self.assertEqual((checked["problems"], checked["address"]), ([], "einkauf@example.com"))

    # REQ-002-D122
    def test_a_note_on_an_empty_field_gives_its_rule(self):
        # The e-invoice can be made: an empty field that doesn't block needs no value.
        invoice = self.sales_invoice()
        invoice.set(DELIVERY_DATE, None)
        invoice.save()
        checked = submit.check(invoice.name)
        self.assertIsNotNone(checked)
        (note,) = checked["notes"]
        self.assertEqual(note["field"], "Delivery date")
        self.assertTrue(note["message"].startswith("BR-DE-TMP-32: "))

    # REQ-002-D121
    def test_the_ready_box_names_the_address_the_e_invoice_states(self):
        # Another app's, as for a public buyer that receives its invoices by Peppol.
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        with self.patch_hooks({HOOK: [_hook(address_the_buyer_by_leitweg_id)]}):
            checked = submit.check(self.sales_invoice().name)
        self.assertIsNotNone(checked)
        self.assertEqual(checked["address"], LEITWEG_ID)

    def company_field(self, field: str) -> dict[str, Any]:
        return {"doctype": "Company", "name": COMPANY, "field": field, "row": None}

    # REQ-001-D038
    # REQ-002-D126
    def test_a_record_the_user_may_not_change_names_who_may(self):
        self.profile("XRechnung", buyer_reference=LEITWEG_ID)
        frappe.db.set_value("Company", COMPANY, "email", None)
        invoice = self.sales_invoice()
        (line,) = self.problems(invoice, "PEPPOL-EN16931-R020")
        self.assertIsNone(line["hint"])
        self.as_accounts_user()
        (line,) = self.problems(invoice, "PEPPOL-EN16931-R020")
        self.assertEqual(line["target"]["doctype"], "Company")
        self.assertIn("Accounts Manager", line["hint"])

    # REQ-002-D128
    def test_a_refused_submit_leaves_the_check(self):
        # Not the refusal's messages, so that a correction on another record shows at once.
        invoice = self.sales_invoice(customer_address=self.without_post_code())
        self.assert_refused(invoice, "BR-DE-9")
        self.assertEqual(len(self.problems(invoice, "BR-DE-9")), 1)

    # REQ-002-D129
    def test_nothing_is_kept(self):
        for invoice in (
            self.sales_invoice(),
            self.sales_invoice(customer_address=self.without_post_code()),
        ):
            modified = frappe.db.get_value("Sales Invoice", invoice.name, "modified")
            submit.check(invoice.name)
            self.assertEqual(self.kept_files(invoice), [])
            self.assertIsNone(submit.last_attempt(invoice.name))
            self.assertEqual(
                frappe.db.get_value("Sales Invoice", invoice.name, "modified"), modified
            )

    # REQ-002-D130
    def test_an_invoice_without_a_draft_e_invoice_gets_no_box(self):
        self.profile("None")
        self.assertIsNone(submit.check(self.sales_invoice().name))
        self.profile("EN 16931")
        invoice = self.sales_invoice()
        invoice.submit()
        self.assertIsNone(submit.check(invoice.name))
        invoice.cancel()
        self.assertIsNone(submit.check(invoice.name))

    # REQ-001-D080
    # REQ-002-D131
    def test_a_user_who_may_not_read_the_invoice_gets_nothing(self):
        invoice = self.sales_invoice()
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            submit.check(invoice.name)


class TestTimeLimit(SubmitTestCase):
    # REQ-002-D134
    def test_past_the_time_limit_the_submit_is_refused_naming_it(self):
        with patch("haflinger_saddle.submit.TIME_LIMIT", 0.001):
            self.assert_refused(self.sales_invoice(), "time limit")

    # REQ-002-D134
    def test_a_check_that_ends_past_the_time_limit_refuses_the_submit(self):
        # The German VAT check, the last step, returns only after the time left.
        def slow_check(content: bytes, *, timeout: float) -> tuple[Finding, ...]:
            time.sleep(timeout + 0.1)
            return ()

        with (
            patch("haflinger_saddle.submit.TIME_LIMIT", 2.0),
            patch("haflinger_saddle.submit.check_german_vat", slow_check),
        ):
            self.assert_refused(self.sales_invoice(), "time limit")


class TestNotSubjectToVat(SubmitTestCase):
    # REQ-002-D113
    def test_the_company_has_a_tax_number(self):
        self.assertTrue(frappe.get_meta("Company").has_field(TAX_NUMBER))

    # REQ-002-D113
    def test_without_a_register_number_the_submit_is_refused_until_another_app_adds_one(self):
        frappe.db.set_value("Company", COMPANY, TAX_NUMBER, "12/345/67890")
        # Category O, not subject to VAT, for a service outside the EU in this test.
        make_list(
            codes.VAT_CATEGORIES,
            "2026-11-16",
            {
                "S": [(SALES, DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)],
                "K": [(SALES, EU_GOODS)],
                "O": [(SALES, EXPORT)],
            },
        )
        make_list(codes.EXEMPTION_REASONS, "2026-11-16", {"VATEX-EU-O": [(SALES, EXPORT)]})
        values: dict[str, Any] = {
            "taxes_and_charges": EXPORT,
            "taxes": [],
            "items": [{"item_code": self.services, "qty": 2, "rate": 50}],
        }
        self.assert_refused(
            self.sales_invoice(**values), "Register Number (Company)", "ERPNext Germany"
        )
        # A seller identifier, here a register number, another app adds.
        invoice = self.sales_invoice(**values)
        with self.patch_hooks({HOOK: [_hook(add_register_number)]}):
            invoice.submit()
        self.assertIn(REGISTER_NUMBER.encode(), self.kept_e_invoice(invoice))  # BT-30


class TestReturn(SubmitTestCase):
    # REQ-002-D047
    def test_a_return_is_submitted_with_its_credit_note_kept(self):
        invoice = self.sales_invoice()
        invoice.submit()
        returned = make_return_doc("Sales Invoice", invoice.name)
        returned.insert()
        returned.submit()
        self.assertIn(b"<ram:TypeCode>381</ram:TypeCode>", self.kept_e_invoice(returned))

    # REQ-002-D048
    def test_a_debit_note_is_submitted_naming_the_invoice_it_adjusts(self):
        invoice = self.sales_invoice(set_posting_time=1, posting_date="2026-11-03")
        invoice.submit()
        debit_note = self.sales_invoice(is_debit_note=1, return_against=invoice.name)
        debit_note.submit()
        stated = read_invoice(self.kept_e_invoice(debit_note)).invoice
        self.assertEqual(stated.type_code, "380")
        self.assertEqual(
            stated.preceding_invoices,
            (PrecedingInvoice(number=invoice.name, issue_date=getdate(invoice.posting_date)),),
        )


class TestGerman(SubmitTestCase):
    """The mapping's refusals and the code lists' in the user's language, with ERPNext's German
    for the fields they name (REQ-001-PRS-NF004)."""

    def setUp(self):
        super().setUp()
        in_language(self, "de")

    # REQ-001-D092
    def test_a_refusal_of_the_mapping_is_german(self):
        message = self.assert_refused(
            self.sales_invoice(discount_amount=-10),
            "BT-107 (Zusätzlicher Rabattbetrag): Zusätzlicher Rabattbetrag ist negativ",
        )
        self.assertNotIn("surcharge", message)

    def test_a_refusal_naming_a_row_is_german(self):
        original = self.sales_invoice(**{PROFILE: "None"})
        original.submit()
        line = {"item_code": self.services, "qty": 0, "rate": 10, "item_tax_template": VAT_19}
        invoice = self.sales_invoice(is_debit_note=1, return_against=original.name, items=[line])
        self.assert_refused(
            invoice, "BT-129 (Menge, Zeile 1): Position 1 hat die Menge 0 und den Betrag"
        )

    # REQ-001-D092
    def test_a_code_missing_from_a_code_list_is_german(self):
        invoice = self.sales_invoice(
            items=[{"item_code": self.services, "qty": 1, "rate": 50, "uom": "Box"}]
        )
        message = self.assert_refused(
            invoice, "Einheit „Box“ hat keinen Code in der Liste der Einheiten", "„Gilt für“"
        )
        self.assertNotIn("has no code", message)
