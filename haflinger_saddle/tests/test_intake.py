"""The intake of a received e-invoice: uploaded (REQ-003-PRS-F003), read through Haflinger in a
background job (REQ-003-PRS-F005) within its size and time limits (REQ-003-PRS-F007,
REQ-003-PRS-F008), shown with its status, what was read and its findings (REQ-003-PRS-F001,
REQ-003-PRS-F006), closed or read again, and found where its reading stopped
(REQ-003-PRS-F002); its files, and those its e-invoice holds, only for download
(REQ-003-PRS-F009); received by e-mail, one intake for each e-invoice (REQ-003-PRS-F004);
its company and supplier recognized or chosen, and a supplier created from it
(REQ-003-PRS-F010, REQ-003-PRS-F011, REQ-003-PRS-F012); the same file again a Duplicate, and a
known invoice number waiting (REQ-003-PRS-F013, REQ-003-PRS-F014); seen and deleted only by
those who may create and delete purchase invoices of its company (REQ-003-PRS-NF001). Until
the draft is made, a purchase invoice, at once where nothing makes the intake wait, else by the
operator; where ERPNext refuses it, the intake waits with ERPNext's message (REQ-003-PRS-F015,
REQ-003-PRS-F016). The tests of reading make no draft, and an e-invoice read waits, "no draft
made yet"; those of the draft do."""

import dataclasses
import json
import os
import sys
import time
from contextlib import ExitStack
from datetime import date, timedelta
from decimal import Decimal
from email.message import EmailMessage
from email.utils import format_datetime
from unittest.mock import patch
from xml.sax.saxutils import escape

import frappe
import redis.exceptions
from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice
from erpnext.stock.get_item_details import get_item_tax_map
from frappe.client import set_value
from frappe.core.doctype.file.file import File
from frappe.desk.form.save import savedocs
from frappe.email.receive import InboundMail
from frappe.locale import get_number_format
from frappe.model.document import Document
from frappe.utils import fmt_money, formatdate, now_datetime
from frappe.utils.number_format import NumberFormat
from frappe.utils.response import as_raw
from haflinger import (
    AllowanceCharge,
    DeliveryNote,
    LogisticsCharge,
    PaymentTerm,
    Totals,
    VatBreakdown,
    invoice_to_data,
)
from rq.timeouts import JobTimeoutException

from haflinger_saddle import codes, intake, kept, reading
from haflinger_saddle.intake import common as intake_common
from haflinger_saddle.intake import draft as intake_draft
from haflinger_saddle.intake import files as intake_files
from haflinger_saddle.intake import invoice_hooks as intake_invoice_hooks
from haflinger_saddle.intake import job as intake_job
from haflinger_saddle.intake import reasons as intake_reasons
from haflinger_saddle.intake import receiving as intake_receiving
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.tests.received_files import plain_pdf, plain_png, ubl_invoice
from haflinger_saddle.tests.test_codes import (
    ITEM_TAX,
    PURCHASE,
    PURCHASE_DOMESTIC,
    make_list,
    without_code_lists,
)
from haflinger_saddle.tests.test_gather import COMPANY, item, set_for_the_test
from haflinger_saddle.tests.test_submit import LEITWEG_ID, SubmitTestCase
from haflinger_saddle.tests.test_translations import in_language

DOCTYPE = "E-Invoice Intake"
NO_DRAFT_YET = "no draft made yet"
MB = 1_048_576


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


def padded(content: bytes, size: int) -> bytes:
    """An XML file of `size` bytes: `content` with white space before its root's end."""
    head, _, tail = content.rpartition(b"</")
    return head + b" " * (size - len(content)) + b"</" + tail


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


class TestUpload(IntakeTestCase):
    def test_the_purchase_invoice_list_leads_to_the_intakes(self):
        listed = frappe.get_hooks("doctype_list_js").get("Purchase Invoice") or []
        self.assertIn("public/js/purchase_invoice_list.js", listed)

    def test_upload(self):
        for name, content in [
            ("rechnung.xml", self.xrechnung_xml()),
            ("rechnung.pdf", self.zugferd_pdf()),
            ("invoice-ubl.xml", ubl_invoice()),
        ]:
            with self.subTest(name):
                doc = self.received((name, content))
                self.assertEqual(doc.status, "Received")
                doc = self.read(doc)
                # The app's own invoices are for a customer, not for a company of the site.
                self.assertEqual(doc.status, "Waiting")
                self.assertEqual(self.results(doc), {name: "E-invoice"})
        doc = self.read(self.received(("scan.pdf", plain_pdf())))
        self.assertEqual(doc.status, "Not an e-invoice")
        self.assertIn("scan.pdf", doc.reason)

    def test_an_uploaded_file_is_private_and_attached_to_its_intake(self):
        frappe.local.uploaded_file = ubl_invoice()
        frappe.local.uploaded_filename = "rechnung.xml"
        self.addCleanup(setattr, frappe.local, "uploaded_file", None)
        self.addCleanup(setattr, frappe.local, "uploaded_filename", None)
        name = intake.upload()
        (file,) = frappe.get_all(
            "File",
            filters={"attached_to_doctype": DOCTYPE, "attached_to_name": name},
            fields=["is_private", "file_name"],
        )
        self.assertEqual((file.is_private, file.file_name), (1, "rechnung.xml"))
        self.assertEqual(frappe.get_doc(DOCTYPE, name).status, "Received")

    def test_a_user_who_may_not_create_intakes_can_not_upload(self):
        frappe.local.uploaded_file = ubl_invoice()
        frappe.local.uploaded_filename = "rechnung.xml"
        self.addCleanup(setattr, frappe.local, "uploaded_file", None)
        self.addCleanup(setattr, frappe.local, "uploaded_filename", None)
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            intake.upload()


class TestReading(IntakeTestCase):
    def test_reading(self):
        with patch("frappe.enqueue") as enqueue:
            doc = self.received(("rechnung.xml", ubl_invoice()))
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["intake"], doc.name)
        self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
        doc.reload()
        self.assertEqual(doc.status, "Received")
        self.assertEqual(self.read(doc).status, "Waiting")

    def test_a_file_neither_xml_nor_pdf_stays_unread(self):
        with patch("haflinger_saddle.reading.read_file", wraps=reading.read_file) as read_file:
            doc = self.read(
                self.received(("rechnung.xml", ubl_invoice()), ("agb.docx", b"PK\x03\x04 Word"))
            )
        read_file.assert_called_once()
        self.assertEqual(doc.status, "Waiting")
        results = self.results(doc)
        self.assertEqual(results["rechnung.xml"], "E-invoice")
        self.assertIn("not read", results["agb.docx"])

    def test_files_the_job_has_no_time_left_for_are_named_unread(self):
        files = [(f"rechnung-{n}.xml", ubl_invoice(number=f"UBL-{n}")) for n in range(4)]
        doc = self.received(*files)
        with patch.object(intake_job, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        for name, _ in files:
            self.assertIn("not read in time", self.results(doc)[name])

    def test_files_after_the_jobs_time_are_named_unread_beside_the_one_read(self):
        files = [(f"rechnung-{n}.xml", ubl_invoice(number=f"UBL-{n}")) for n in range(4)]
        doc = self.received(*files)
        read_file = reading.read_file

        def read_then_spend_the_time(content, *, timeout):
            read = read_file(content, timeout=timeout)
            time.sleep(10)
            return read

        with (
            patch.object(intake_job, "JOB_TIME_LIMIT", 10),
            patch.object(reading, "read_file", read_then_spend_the_time),
        ):
            doc = self.read(doc)
        results = self.results(doc)
        self.assertEqual((doc.status, results["rechnung-0.xml"]), ("Waiting", "E-invoice"))
        for name, _ in files[1:]:
            self.assertIn("not read in time", results[name])


class TestIntake(IntakeTestCase):
    def test_intake(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(period=True, prepaid="100.00"))))
        self.assertEqual(
            (doc.seller_name, doc.invoice_number, str(doc.invoice_date)),
            ("Example Lieferant GmbH", "UBL-2026-001", "2026-11-02"),
        )
        shown = intake.read_values_html(doc)
        for value in (
            "Zahlbar innerhalb von 30 Tagen",
            formatdate("2026-10-01"),
            formatdate("2026-10-31"),
            "100.00",
        ):
            self.assertIn(value, shown)

    def test_what_was_read_is_shown_as_text(self):
        doc = self.read(
            self.received(("rechnung.xml", ubl_invoice(number="&lt;b&gt;R-1&lt;/b&gt;")))
        )
        shown = intake.read_values_html(doc)
        self.assertIn("&lt;b&gt;R-1&lt;/b&gt;", shown)
        self.assertNotIn("<b>R-1", shown)

    def test_an_xml_file_haflinger_refuses_fails_with_its_reason(self):
        doc = self.read(self.received(("rechnung.xml", b"<Rechnung/>")))
        self.assertEqual(doc.status, "Failed")
        self.assertIn("rechnung.xml", doc.reason)
        self.assertFalse(doc.read_values)

    def test_a_pdf_without_an_e_invoice_names_haflingers_reason(self):
        doc = self.read(self.received(("scan.pdf", plain_pdf())))
        self.assertEqual(doc.status, "Not an e-invoice")
        self.assertIn("scan.pdf", self.results(doc))
        self.assertTrue(self.results(doc)["scan.pdf"])

    def test_a_pdf_haflinger_can_not_read_fails_with_its_reason(self):
        # A name of its own, as Frappe refuses to store a broken PDF named so.
        doc = self.read(self.received(("kaputt.bin", b"%PDF-1.7\n broken")))
        self.assertEqual(doc.status, "Failed")
        self.assertIn("kaputt.bin", doc.reason)
        self.assertTrue(self.results(doc)["kaputt.bin"].startswith("refused: "))

    def test_a_pdf_too_large_once_unpacked_fails_too_large(self):
        xml = ubl_invoice().replace(b"</Invoice>", b" " * 20_000 + b"</Invoice>")
        pdf = plain_pdf(attachment=("factur-x.xml", xml), compressed=True)
        with patch.object(reading, "MAX_SIZE", 8000):
            doc = self.read(self.received(("rechnung.pdf", pdf)))
        self.assertEqual((doc.status, doc.reason), ("Failed", "too large"))
        result = self.results(doc)["rechnung.pdf"]
        self.assertTrue(result.startswith("too large: "), result)
        self.assertIn("factur-x.xml", result)

    def test_a_reading_that_stops_fails_with_the_reason(self):
        with (
            patch.object(reading, "CHILD", "haflinger_saddle.no_such_module"),
            patch("frappe.log_error"),
        ):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))


class TestWhatWasRead(IntakeTestCase):
    def test_a_long_list_is_shown_in_part(self):
        notes = [{"text": f"Example {number}"} for number in range(501)]
        doc = frappe._dict(read_values=json.dumps({"notes": notes}))
        shown = intake.read_values_html(doc)
        self.assertEqual(shown.count("<li>"), 500)
        self.assertIn("Example 499", shown)
        self.assertNotIn("Example 500", shown)
        self.assertIn("1 further", shown)

    def test_what_was_read_is_readable(self):
        make_list(codes.PAYMENT_MEANS, "2026-12-01", {"58": []})
        make_list(codes.VAT_CATEGORIES, "2026-12-01", {"S": []})
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        shown = intake.read_values_html(doc)
        for said in ("VAT ID", "Payment means", "58 (Name of 58)", "S (Name of S)"):
            self.assertIn(said, shown)
        self.assertIn(formatdate("2026-11-02"), shown)
        self.assertNotIn("Vat id", shown)
        # A code a list doesn't hold, as its markup, stays as it came, escaped.
        doc.db_set("read_values", json.dumps({"type_code": "<b>9</b>"}))
        self.assertIn("&lt;b&gt;9&lt;/b&gt;", intake.read_values_html(doc))

    def test_what_was_read_shows_each_value_as_stated(self):
        make_list(codes.UNITS, "2026-12-01", {"H87": [], "DAY": []})
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        unit = {"unit_code": "H87", "item_country_of_origin": "DE"}
        read = {
            "issue_date": "0001-01-01",
            "due_date": "2026-13-45",
            "lines": [unit] * 50,
            "payment_schedule": [{"discount": {"basis_period_unit": "DAY"}}],
        }
        doc.db_set("read_values", json.dumps(read))
        with patch.object(codes, "code_name", wraps=codes.code_name) as named:
            shown = intake.read_values_html(doc)
        # A date as stated, not today's for one Frappe takes for none; one that isn't a date as
        # it came.
        self.assertIn(formatdate(date(1, 1, 1)), shown)
        self.assertNotIn(formatdate(date.today()), shown)
        self.assertIn("2026-13-45", shown)
        for said in ("DAY (Name of DAY)", "DE (Germany)"):
            self.assertIn(said, shown)
        # Each code is named once, however many lines show it.
        self.assertEqual(named.call_count, 2)


class TestWhatTheFileSays(IntakeTestCase):
    def test_html_in_a_value_is_stored_as_text(self):
        name = "&lt;a href='https://example.invalid'&gt;Example&lt;/a&gt; &amp; Co"
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(seller=name))))
        self.assertEqual(
            doc.seller_name,
            "&lt;a href=&#39;https://example.invalid&#39;&gt;Example&lt;/a&gt; & Co",
        )

    def test_a_seller_with_an_ampersand_is_found_by_it(self):
        name = "Example Lieferant GmbH &amp; Co. KG"
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(seller=name))))
        found = frappe.get_all(DOCTYPE, filters={"seller_name": ["like", "%GmbH & Co%"]})
        self.assertEqual([row.name for row in found], [doc.name])

    def test_a_long_finding_is_cut_and_the_intake_still_read(self):
        long_terms = "Zweite Bedingung " + "&amp;" * 20000
        content = ubl_invoice(dropped=True).replace(b"Zweite Bedingung", long_terms.encode())
        doc = self.read(self.received(("rechnung.xml", content)))
        self.assertEqual(doc.status, "Waiting")
        (dropped,) = [row for row in doc.findings if row.list == "Reading"]
        # Cut before its markup is escaped, it stays well within the column's 64 KB.
        self.assertLess(len(dropped.text.encode()), 16000)
        self.assertTrue(dropped.text.endswith("…"))

    def test_a_long_invoice_number_is_cut_where_the_intake_shows_it(self):
        number = "R" * 200
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(number=number))))
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(doc.invoice_number, "R" * 139 + "…")
        self.assertIn(number, intake.read_values_html(doc))

    def test_an_error_the_job_does_not_expect_fails_the_intake(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        # Gone as only the database can lose it: Frappe deletes it only with the intake.
        frappe.db.delete("File", doc.files[0].file)
        with patch("frappe.log_error") as log_error:
            doc = self.read(doc)
        log_error.assert_called_once()
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.results(doc), {"rechnung.xml": "not read: reading stopped"})

    def test_a_reading_that_stops_is_logged_with_the_childs_error(self):
        with (
            patch.object(reading, "CHILD", "haflinger_saddle.no_such_module"),
            patch("frappe.log_error") as log_error,
        ):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        log_error.assert_called_once()
        self.assertIn(doc.name, log_error.call_args.kwargs["title"])
        self.assertIn("no_such_module", log_error.call_args.kwargs["message"])


class TestFindings(IntakeTestCase):
    def test_findings(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(dropped=True))))
        self.assertEqual(self.findings(doc, "Reading"), ["HAFL-DROPPED"])
        self.assertIn("BR-DE-TMP-32", self.findings(doc, "German VAT check"))
        (dropped,) = [row for row in doc.findings if row.list == "Reading"]
        self.assertEqual((dropped.flag, dropped.terms), ("warning", "BT-20"))
        self.assertIn("Zweite Bedingung", dropped.text)
        # Where in the e-invoice, as Haflinger gives it: the second payment terms' note.
        self.assertIn("PaymentTerms[2]", dropped.location)

    def test_a_finding_names_the_drafts_field(self):
        found = {"list": "Official rules", "flag": "error", "rule": "BR-CO-13", "text": "Example"}
        row = intake_job._finding({**found, "terms": ["BT-109", "BT-131"]})
        self.assertEqual(row["fields"], "Net Total, Amount (Purchase Invoice Item)")
        # As the draft's form labels them, a line's category in both templates that may hold it.
        fields = intake_job._finding({**found, "terms": ["BT-106", "BT-31", "BT-151"]})["fields"]
        self.assertEqual(
            fields,
            "Total, Tax Id, Item Tax Template (Purchase Invoice Item), "
            "Purchase Taxes and Charges Template",
        )
        # A term no field of the draft holds names none.
        self.assertFalse(intake_job._finding({**found, "terms": ["BT-24"]})["fields"])
        meta = frappe.get_meta("E-Invoice Intake Finding")
        self.assertTrue(meta.get_field("fields").in_list_view)

    def test_an_xrechnung_invoice_has_br_de_tmp_32_in_both_lists(self):
        xrechnung = ubl_invoice().replace(
            b"urn:cen.eu:en16931:2017</cbc:CustomizationID>",
            b"urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
            b"</cbc:CustomizationID>",
            1,
        )
        doc = self.read(self.received(("rechnung.xml", xrechnung)))
        # Once in each: XRechnung's official rules and the German check both have the rule.
        for listed in ("Official rules", "German VAT check"):
            self.assertEqual(self.findings(doc, listed).count("BR-DE-TMP-32"), 1, listed)

    def test_the_german_check_runs_only_for_a_seller_in_germany(self):
        french = ubl_invoice().replace(
            b"<cbc:IdentificationCode>DE</cbc:IdentificationCode>",
            b"<cbc:IdentificationCode>FR</cbc:IdentificationCode>",
            1,
        )
        doc = self.read(self.received(("facture.xml", french)))
        self.assertEqual(self.findings(doc, "German VAT check"), [])
        self.assertEqual(doc.status, "Waiting")

    def test_a_list_shows_500_findings_and_counts_the_rest(self):
        findings = [
            {"list": "Official rules", "flag": flag, "rule": f"R-{n}", "text": "Example"}
            for n, flag in enumerate(["warning"] * 499 + ["error"] * 100)
        ]
        findings.append({"list": "German VAT check", "flag": "warning", "rule": "DE-1"})
        read = reading.Read({"number": "R-1"}, tuple(findings))
        with patch.object(reading, "read_file", return_value=read):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(len(doc.findings), 502)
        self.assertEqual(doc.findings[499].rule, "R-499")
        # The row that counts the rest follows its own list.
        further = doc.findings[500]
        self.assertEqual(
            (further.list, further.flag, further.text),
            ("Official rules", "error", "99 further findings"),
        )
        self.assertEqual(doc.findings[501].list, "German VAT check")
        self.assertIn("600 findings (100 blocking)", intake_job._findings_note(doc.name)[0])

    def test_rules_without_a_verdict_say_so(self):
        with patch.object(reading, "CHECK_TIME_LIMIT", 0.001):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        for listed in ("Official rules", "German VAT check"):
            (row,) = [row for row in doc.findings if row.list == listed]
            self.assertEqual(row.flag, "no verdict")
        self.assertEqual(doc.status, "Waiting")


class TestSizeLimit(IntakeTestCase):
    def test_size_limit(self):
        with patch("haflinger_saddle.reading.read_file") as read_file:
            doc = self.read(self.received(("gross.xml", padded(ubl_invoice(), 20 * MB + 1))))
        read_file.assert_not_called()
        self.assertEqual((doc.status, doc.reason), ("Failed", "too large"))

    def test_a_file_of_the_limit_is_read(self):
        with patch(
            "haflinger_saddle.reading.read_file", side_effect=reading.Refused("refused")
        ) as read_file:
            self.read(self.received(("gross.xml", padded(ubl_invoice(), 20 * MB))))
        read_file.assert_called_once()
        self.assertEqual(len(read_file.call_args.args[0]), 20 * MB)

    def test_a_pdf_too_large_beside_an_e_invoice_is_named(self):
        large = plain_pdf(21 * MB)
        doc = self.read(self.received(("rechnung.xml", ubl_invoice()), ("anlage.pdf", large)))
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("too large", self.results(doc)["anlage.pdf"])

    def test_several_files_failing_give_the_first_ones_problem(self):
        refused = ("kaputt.xml", b"<Rechnung/>")
        large = ("gross.xml", padded(ubl_invoice(), 20 * MB + 1))
        doc = self.read(self.received(refused, large))
        self.assertEqual(doc.status, "Failed")
        self.assertTrue(doc.reason.startswith("kaputt.xml: "), doc.reason)
        results = self.results(doc)
        self.assertTrue(results["kaputt.xml"].startswith("refused: "), results)
        self.assertEqual(results["gross.xml"], "not read: too large")
        # The other order: the file too large fails first.
        doc = self.read(self.received(large, refused))
        self.assertEqual((doc.status, doc.reason), ("Failed", "too large"))
        self.assertTrue(self.results(doc)["kaputt.xml"].startswith("refused: "))


class TestTimeLimit(IntakeTestCase):
    def test_reading_time_limit(self):
        with patch.object(reading, "FILE_TIME_LIMIT", 0.001):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        self.assertFalse(doc.read_values)
        self.assertFalse(doc.seller_name)
        self.assertEqual(list(doc.findings), [])

    def test_a_pdf_haflinger_stops_looking_in_for_its_time_names_its_reason(self):
        reason = "the PDF takes more than 3 s to look for the invoice in"
        with patch.object(reading, "read_file", side_effect=reading.OutOfTime(reason)):
            doc = self.read(self.received(("rechnung.pdf", plain_pdf())))
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        self.assertEqual(self.results(doc), {"rechnung.pdf": f"not read: time limit: {reason}"})


class TestIntakeLifecycle(IntakeTestCase):
    def test_intake_lifecycle(self):
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        failed = self.read(self.received(("rechnung.xml", b"<Rechnung/>")))
        not_one = self.read(self.received(("scan.pdf", plain_pdf())))
        statuses = [doc.status for doc in (waiting, failed, not_one)]
        self.assertEqual(statuses, ["Waiting", "Failed", "Not an e-invoice"])
        for doc in (waiting, failed, not_one):
            with self.subTest(doc.status):
                intake.close(doc.name, "Example reason")
                doc.reload()
                self.assertEqual(doc.status, "Closed")
                self.assertIn("closed", doc.reason)
        self.assertIn("Example reason", waiting.reason)
        self.assertIn(frappe.session.user, waiting.reason)
        closed = frappe.get_all(DOCTYPE, filters={"status": "Closed"}, pluck="name")
        self.assertTrue({waiting.name, failed.name, not_one.name} <= set(closed))
        with self.assertRaises(frappe.ValidationError):
            intake.close(waiting.name, "Example reason")

    def test_closing_needs_a_reason(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        for reason in (None, "", "  "):
            with self.subTest(reason=reason), self.assertRaises(frappe.ValidationError):
                intake.close(doc.name, reason)
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Waiting")
        # A long one is cut before it is escaped, which splits no escape.
        intake.close(doc.name, "'" * 9000)
        self.assertTrue(frappe.db.get_value(DOCTYPE, doc.name, "reason").endswith("&#39;…"))

    def test_a_closed_intake_with_its_e_invoice_stays(self):
        read = self.read(self.received(("rechnung.xml", ubl_invoice())))
        none = self.read(self.received(("scan.pdf", plain_pdf())))
        for doc in (read, none):
            intake.close(doc.name, "Example rejected")
        # Read again after a close by mistake, it keeps the reason in its timeline, and stays.
        with patch("frappe.enqueue"):
            intake.read_again(read.name)
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc(DOCTYPE, read.name)
        self.assertTrue(frappe.db.exists(DOCTYPE, read.name))
        comments = frappe.get_all(
            "Comment",
            filters={"reference_doctype": DOCTYPE, "reference_name": read.name},
            pluck="content",
        )
        self.assertTrue(any("Example rejected" in (comment or "") for comment in comments))
        frappe.delete_doc(DOCTYPE, none.name)
        self.assertFalse(frappe.db.exists(DOCTYPE, none.name))

    def test_an_intake_closed_before_stays(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        intake.close(doc.name, "Example rejected")
        # As version 0.1.0 closed it: without the mark.
        frappe.db.set_value(DOCTYPE, doc.name, "closed_with_e_invoice", 0)
        # As `bench migrate` runs the patch.
        frappe.get_attr("haflinger_saddle.patches.mark_closed_intakes.execute")()
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        with self.assertRaisesRegex(frappe.ValidationError, "stays on record"):
            frappe.delete_doc(DOCTYPE, doc.name)

    def test_each_intake_says_what_to_do_next(self):
        next_step = self.next_step
        unknown = self.read(
            self.received(
                ("rechnung.xml", ubl_invoice(seller="Example Unbekannt", seller_vat=None))
            )
        )
        self.assertIn("supplier", next_step(unknown))
        scan = self.read(self.received(("scan.pdf", plain_pdf())))
        for step in ("by hand", "attach", "close the intake"):
            self.assertIn(step, next_step(scan))
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(next_step(waiting), "Click Create draft.")
        # A unit row left without a pick asks for none once the intake waits for no unit.
        waiting.append("units", {"unit_code": "H87"}).db_insert()
        self.assertEqual(next_step(waiting), "Click Create draft.")
        # Each after the reason the intake waits for.
        reasons = {
            "a unit to pick for H87: Nos, Unit": "Pick the unit",
            "a unit to pick for H87: no unit carries it": "code list",
            "draft deleted": "for a new draft",
            "the draft couldn't be made; an administrator finds why in the Error Log": "Error Log",
            "the draft can't take: The credit note 381 has a negative net total": "by hand",
        }
        for reason, step in reasons.items():
            # Escaped, as the intake holds it.
            waiting.db_set("draft_reason", intake_common._text(reason))
            with self.subTest(reason):
                self.assertIn(step, next_step(waiting))
        waiting.db_set("draft_reason", None)
        duplicate = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(duplicate.status, "Duplicate")
        self.assertIn("close this intake", next_step(duplicate))
        # Once the earlier intake is closed, this one is read on its own.
        intake.close(waiting.name, "Example reason")
        self.assertIn("Read again", next_step(duplicate))
        # What only an administrator resolves says so.
        for reason in (intake_reasons.READING_STOPPED, intake_reasons.NOT_STARTED):
            stopped = self.received(("rechnung.xml", ubl_invoice()))
            stopped.db_set({"status": "Failed", "reason": reason})
            with self.subTest(reason):
                self.assertIn("administrator", next_step(stopped))
        # A company not recognized: its VAT identifier, as the company's tax ID, recognizes it.
        unknown.db_set("company", None)
        self.assertIn("Tax ID", next_step(unknown))
        self.assertIn("Choose the company", next_step(unknown))

    def test_the_next_step_is_the_same_in_any_of_the_apps_languages(self):
        # The reason stays in the language it was written in (REQ-001-PRS-NF004).
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        waiting.append("units", {"unit_code": "H87"}).db_insert()
        cases = {
            "en": {
                "Einheit zu wählen für H87: Stück, Einheit": "Pick the unit",
                "Einheit zu wählen für H87: keiner Einheit zugeordnet": "code list",
                "Entwurf gelöscht": "for a new draft",
                "die Zeit zum Lesen war abgelaufen, bevor der Entwurf erstellt war": (
                    "Click Create draft."
                ),
                "der Entwurf konnte nicht erstellt werden; ein Administrator findet den Grund im "
                "Fehlerprotokoll": "Error Log",
                "das kann der Entwurf nicht übernehmen: Der Typcode 389 ist keine Rechnung, von "
                "der die App sofort einen Entwurf erstellt; Entwurf erstellen macht eine Rechnung "
                "daraus (BT-3, Ist Rechnungskorrektur (Retoure))": "type code",
            },
            "de": {
                "a unit to pick for H87: Nos, Unit": "Maßeinheit für jeden Code",
                "a unit to pick for H87: no unit carries it": "Code-Liste",
                "draft deleted": "für einen neuen Entwurf",
                "the reading's time was up before the draft was made": (
                    "Klicken Sie auf Entwurf erstellen."
                ),
                "the draft couldn't be made; an administrator finds why in the Error Log": (
                    "Fehlerprotokoll"
                ),
                "the draft can't take: The type code 389 is no invoice the app makes a draft of at "
                "once; Create draft makes an invoice of it (BT-3, Is Return (Debit Note))": (
                    "Typcode"
                ),
            },
        }
        for lang, reasons in cases.items():
            self.in_language(lang)
            for reason, step in reasons.items():
                waiting.db_set("draft_reason", intake_common._text(reason))
                with self.subTest(lang=lang, reason=reason):
                    self.assertIn(step, self.next_step(waiting))

    def test_what_was_read_is_labelled_in_german(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.in_language("de")
        shown = intake.read_values_html(doc)
        for said in ("Rechnungsdatum", "Positionen", "Umsatzsteueraufschlüsselung"):
            self.assertIn(said, shown)
        self.assertNotIn("Issue date", shown)

    def test_several_intakes_are_closed_at_once(self):
        waiting = self.read(self.received(("rechnung.xml", ubl_invoice())))
        failed = self.read(self.received(("scan.pdf", plain_pdf())))
        drafted = self.read(self.received(("rechnung.xml", ubl_invoice(number="R-2"))))
        drafted.db_set("status", "Draft made")
        refused = intake.close_several([waiting.name, failed.name, drafted.name], "Werbung")
        self.assertEqual([name for name, _why in refused], [drafted.name])
        statuses = [frappe.db.get_value(DOCTYPE, doc.name, "status") for doc in (waiting, failed)]
        self.assertEqual(statuses, ["Closed", "Closed"])
        self.assertIn("Werbung", frappe.db.get_value(DOCTYPE, waiting.name, "reason"))
        self.assertEqual(frappe.db.get_value(DOCTYPE, drafted.name, "status"), "Draft made")
        with self.assertRaises(frappe.ValidationError):
            intake.close_several([waiting.name], "")
        # One the user may not change, named with why.
        other = self.read(self.received(("rechnung.xml", ubl_invoice(number="R-3"))))
        second_company_and_users()
        frappe.set_user(SECOND_BUYER)
        self.addCleanup(frappe.set_user, "Administrator")
        ((name, why),) = intake.close_several([other.name], "Werbung")
        self.assertEqual(name, other.name)
        self.assertTrue(why.strip())

    def test_an_intake_with_a_draft_can_not_be_closed_nor_read_again(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        doc.db_set("status", "Draft made")
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.ValidationError):
                action(doc.name)
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Draft made")

    def test_reading_again_replaces_what_was_read(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        with patch.object(intake_job, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "time limit"))
        intake.close(doc.name, "Example reason")
        with patch("frappe.enqueue") as enqueue:
            intake.read_again(doc.name)
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["intake"], doc.name)
        doc.reload()
        self.assertEqual((doc.status, doc.reason), ("Received", None))
        self.assertEqual(self.results(doc), {"rechnung.xml": None})
        doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        self.assertEqual(doc.seller_name, "Example Lieferant GmbH")

    def test_an_intake_being_read_can_not_be_closed_nor_read_again(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        self.marked(doc, minutes_ago=1)
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.ValidationError):
                action(doc.name)
        doc.db_set("reading_started", None)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        intake.close(doc.name, "Example reason")
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Closed")

    def test_the_form_knows_an_intake_is_being_read(self):
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=1)
        doc = frappe.get_doc(DOCTYPE, doc.name)
        doc.run_method("onload")
        self.assertTrue(doc.get_onload().get("being_read"))
        self.assertEqual(self.offered(doc), set())

    def test_an_intake_whose_reading_stopped_can_be_closed_without_the_scheduler(self):
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        intake.close(doc.name, "Example reason")
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Closed")
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertEqual(self.read(doc).status, "Waiting")

    def test_a_user_who_may_not_change_intakes_can_not_close_nor_read_again(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        for action in (intake.close, intake.read_again):
            with self.subTest(action.__name__), self.assertRaises(frappe.PermissionError):
                action(doc.name)

    def test_the_reading_is_marked_and_committed_while_it_runs(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        seen = []
        original = reading.read_file

        with patch.object(frappe.db, "commit") as commit:

            def read_file(content, *, timeout):
                marked = frappe.db.get_value(DOCTYPE, doc.name, "reading_started")
                seen.append((marked, commit.called))
                return original(content, timeout=timeout)

            with patch.object(reading, "read_file", read_file):
                intake.read(doc.name)
        ((marked, committed),) = seen
        self.assertIsNotNone(marked)
        self.assertTrue(committed)
        doc.reload()
        self.assertEqual(doc.status, "Waiting")
        self.assertIsNone(doc.reading_started)

    def test_a_reading_already_started_is_not_started_again(self):
        doc = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=1)
        with patch.object(reading, "read_file") as read_file:
            doc = self.read(doc)
        read_file.assert_not_called()
        self.assertEqual(doc.status, "Received")

    def test_a_reading_that_stopped_is_found(self):
        stopped = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        running = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=1)
        intake.find_stopped()
        stopped.reload()
        running.reload()
        self.assertEqual((stopped.status, stopped.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.results(stopped), {"rechnung.xml": "not read: reading stopped"})
        self.assertIsNone(stopped.reading_started)
        self.assertEqual(running.status, "Received")
        self.assertIsNotNone(running.reading_started)

    def test_a_reading_never_started_is_queued_again(self):
        lost = self.received(("rechnung.xml", ubl_invoice()))
        recent = self.received(("rechnung.xml", ubl_invoice()))
        self.ago(lost, 11)
        self.ago(recent, 9)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        self.assertEqual([call.kwargs["intake"] for call in enqueue.call_args_list], [lost.name])
        lost.reload()
        self.assertEqual(lost.status, "Received")
        # Queued again, and still not started 11 minutes later.
        self.ago(lost, 11)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        enqueue.assert_not_called()
        lost.reload()
        self.assertEqual((lost.status, lost.reason), ("Failed", "reading not started"))
        self.assertEqual(self.results(lost), {"rechnung.xml": "not read: reading not started"})
        self.assertEqual(frappe.db.get_value(DOCTYPE, recent.name, "status"), "Received")

    def test_a_job_still_queued_is_left_to_run(self):
        doc = self.received(("rechnung.xml", ubl_invoice()))
        self.ago(doc, 11)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        # Queued by a job ID of its own, once.
        kwargs = enqueue.call_args.kwargs
        self.assertTrue(kwargs["deduplicate"])
        self.assertIn(doc.name, kwargs["job_id"])
        # The queue is busy, as at a month's end: 11 minutes later, the job still waits.
        self.ago(doc, 11)
        with (
            patch("frappe.enqueue") as enqueue,
            patch.object(intake_receiving, "is_job_enqueued", return_value=True),
        ):
            intake.find_stopped()
        enqueue.assert_not_called()
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Received")

    def test_one_failing_check_leaves_the_others(self):
        failing = self.received(("rechnung.xml", ubl_invoice()))
        lost = self.received(("rechnung.xml", ubl_invoice()))
        stopped = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        self.ago(failing, 11)
        self.ago(lost, 11)
        queued = []

        def queue(name):
            if name == failing.name:
                raise RuntimeError("Example")
            queued.append(name)

        with (
            patch.object(intake_receiving, "_queue", queue),
            patch("frappe.log_error") as log_error,
        ):
            intake.find_stopped()
        log_error.assert_called_once()
        self.assertIn(lost.name, queued)
        self.assertIsNone(frappe.db.get_value(DOCTYPE, failing.name, "reason"))
        self.assertEqual(frappe.db.get_value(DOCTYPE, stopped.name, "status"), "Failed")

    def test_the_check_for_a_stopped_reading_is_scheduled(self):
        scheduled = frappe.get_hooks("scheduler_events")
        self.assertIn("haflinger_saddle.intake.find_stopped", scheduled.get("all", []))

    def test_a_reading_counts_as_stopped_once_its_job_is_surely_ended(self):
        with patch.object(frappe, "enqueue") as enqueue:
            intake_job._queue("INTAKE-EXAMPLE")
        # RQ's timeout for the job, and the minute and a half its worker takes at most to end a
        # job past it.
        self.assertGreater(intake_job.STOPPED_AFTER, enqueue.call_args.kwargs["timeout"] + 90)
        # Found within 15 minutes of the start, with Frappe's scheduler looking every 4.
        self.assertLessEqual(intake_job.STOPPED_AFTER + 4 * 60, 15 * 60)


EVIL = "../../evil<script>.html"
HTML = b"<script>alert('Example')</script>"


class TestFiles(IntakeTestCase):
    def download(self, doc, file: str):
        """The response of the intake's link to one of its files."""
        frappe.local.response = frappe._dict()
        self.addCleanup(setattr, frappe.local, "response", frappe._dict())
        intake.download(doc.name, file)
        return as_raw()

    def secret(self, content: bytes = b"SECRET") -> str:
        """A private file of the site that isn't the intake's."""
        return (
            frappe.get_doc(
                {"doctype": "File", "file_name": "geheim.xml", "is_private": 1, "content": content}
            )
            .insert()
            .name
        )

    def private_files(self) -> set[str]:
        return set(os.listdir(frappe.get_site_path("private", "files")))

    def held(self, doc) -> dict[str, tuple[str | None, str | None]]:
        """The files the intake's e-invoice holds, by their name: their File and what became of
        them."""
        return {row.file_name: (row.file, row.result) for row in doc.held_files}

    def test_files(self):
        pdf = plain_pdf()
        invoice = ubl_invoice(
            held=((EVIL, "text/html", HTML), ("lieferschein.pdf", "application/pdf", pdf))
        )
        doc = self.read(self.received(("rechnung.xml", invoice), ("scan.pdf", pdf)))
        self.assertEqual(doc.status, "Waiting")
        held = self.held(doc)
        self.assertEqual(list(held), ["evil_script_.html.bin", "lieferschein.pdf"])
        for name, content in (("evil_script_.html.bin", HTML), ("lieferschein.pdf", pdf)):
            file = frappe.get_doc("File", held[name][0])
            self.assertEqual(held[name][1], "kept")
            self.assertEqual(
                (file.is_private, file.attached_to_doctype, file.attached_to_name),
                (1, DOCTYPE, doc.name),
            )
            self.assertEqual(file.get_content(encodings=()), content)
        received = {row.file_name: row.file for row in doc.files}
        for file, content in (
            (received["scan.pdf"], pdf),
            (held["evil_script_.html.bin"][0], HTML),
        ):
            response = self.download(doc, file)
            self.assertEqual(response.mimetype, "application/octet-stream")
            self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
            self.assertEqual(response.data, content)
        self.assertIn("filename=evil_script_.html.bin", response.headers["Content-Disposition"])

    def test_a_file_frappe_would_show_as_a_page_is_stored_with_bin_added(self):
        held = (
            ("Scan.PNG", "image/png", plain_png()),
            ("bericht.atom", "application/atom+xml", b"<feed/>"),
        )
        doc = self.read(self.received(("invoice.rdf", ubl_invoice(held=held))))
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(list(self.held(doc)), ["Scan.PNG", "bericht.atom.bin"])
        (row,) = doc.files
        self.assertEqual(row.file_name, "invoice.rdf")
        stored = frappe.get_doc("File", row.file)
        self.assertEqual(stored.file_name, "invoice.rdf.bin")
        self.assertTrue(stored.file_url.endswith(".bin"), stored.file_url)
        held_file = self.held(doc)["bericht.atom.bin"][0]
        self.assertTrue(
            frappe.db.get_value("File", held_file, "file_url").endswith(".bin"), held_file
        )

    def test_a_file_frappe_holds_already_is_stored_as_one_of_its_own(self):
        # As Frappe stores an e-mail's attachment with the e-mail, under the name sent.
        invoice = ubl_invoice(held=(("bericht.atom", "application/atom+xml", b"<feed/>"),))
        for name, content in (("invoice.rdf", invoice), ("bericht.atom", b"<feed/>")):
            frappe.get_doc(
                {"doctype": "File", "file_name": name, "is_private": 1, "content": content}
            ).insert()
        doc = self.read(self.received(("invoice.rdf", invoice)))
        for file in (doc.files[0].file, doc.held_files[0].file):
            stored = frappe.get_doc("File", file)
            self.assertTrue(stored.file_url.endswith(".bin"), stored.file_url)

    def test_a_long_name_with_bin_added_is_cut_to_fit(self):
        name = "r" * 138 + ".xml_"
        doc = self.read(self.received((name, ubl_invoice())))
        self.assertEqual(doc.status, "Waiting")
        stored = frappe.db.get_value("File", doc.files[0].file, "file_name")
        self.assertTrue(stored.endswith(".bin") and len(stored) <= 134, stored)

    def test_at_most_100_held_files_are_kept(self):
        held = tuple((f"anlage-{n}.csv", "text/csv", f"{n}".encode()) for n in range(101))
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(held=held))))
        self.assertEqual(doc.status, "Waiting")
        rows = list(self.held(doc).items())
        self.assertEqual(len(rows), 101)
        self.assertTrue(all(result == "kept" for _, (_, result) in rows[:100]))
        self.assertEqual(rows[100], ("Further files: 1", (None, "not kept: more than 100 files")))

    def test_no_held_file_is_kept_once_the_jobs_time_is_up(self):
        # The job's clock runs on by its time limit while the file is read.
        clock = [0.0]
        read_file = reading.read_file

        def read_and_time_up(*args, **kwargs):
            read = read_file(*args, **kwargs)
            clock[0] += intake_job.JOB_TIME_LIMIT
            return read

        held = (("a.csv", "text/csv", b"a"), ("b.csv", "text/csv", b"b"))
        doc = self.received(("rechnung.xml", ubl_invoice(held=held)))
        with (
            patch.object(time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(reading, "read_file", side_effect=read_and_time_up),
        ):
            doc = self.read(doc)
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(
            self.held(doc), {"Further files: 2": (None, "not kept: the reading's time is up")}
        )

    def test_the_intake_links_its_files_for_download(self):
        invoice = ubl_invoice(held=((EVIL, "text/html", HTML),))
        doc = self.read(self.received(("rechnung<b>.xml", invoice)))
        shown = intake.files_html(doc)
        self.assertIn("haflinger_saddle.intake.download", shown)
        self.assertIn("evil_script_.html", shown)
        self.assertIn("rechnung&lt;b&gt;.xml", shown)
        self.assertNotIn("rechnung<b>", shown)

    def test_a_received_file_named_with_markup_is_read_and_stored_without_it(self):
        doc = self.read(self.received(("rechnung<b>.xml", ubl_invoice())))
        self.assertEqual(doc.status, "Waiting")
        (row,) = doc.files
        self.assertEqual(row.file_name, "rechnung&lt;b&gt;.xml")
        self.assertEqual(frappe.db.get_value("File", row.file, "file_name"), "rechnung_b_.xml")

    def test_a_held_pdf_frappe_refuses_is_listed_as_not_kept(self):
        invoice = ubl_invoice(held=(("anlage.pdf", "application/pdf", plain_pdf(script=True)),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        ((file, result),) = self.held(doc).values()
        self.assertIsNone(file)
        self.assertTrue(result.startswith("not kept: "), result)

    def test_a_held_pdf_cut_off_is_listed_as_not_kept(self):
        invoice = ubl_invoice(held=(("anlage.pdf", "application/pdf", plain_pdf()[:100]),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        ((file, result),) = self.held(doc).values()
        self.assertIsNone(file)
        self.assertTrue(result.startswith("not kept: "), result)

    def test_reading_again_replaces_the_held_files(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        ((before, _),) = self.held(doc).values()
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        doc = self.read(doc)
        ((after, _),) = self.held(doc).values()
        self.assertNotEqual(before, after)
        self.assertFalse(frappe.db.exists("File", before))

    def test_only_the_intakes_own_files_are_handed_out(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        other = self.read(self.received(("andere.xml", ubl_invoice(number="UBL-2"))))
        with self.assertRaises(frappe.ValidationError):
            self.download(doc, other.files[0].file)

    def test_a_user_who_may_not_read_the_intake_gets_no_file(self):
        doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            self.download(doc, doc.files[0].file)

    def test_a_file_not_the_intakes_is_neither_handed_out_nor_read(self):
        doc = self.read(
            self.received(("rechnung.xml", ubl_invoice(held=(("a.csv", "text/csv", b"a"),))))
        )
        secret = self.secret(ubl_invoice(seller="Geheime GmbH"))
        for row in (doc.files[0], doc.held_files[0]):
            with self.subTest(row.doctype):
                frappe.db.set_value(row.doctype, row.name, "file", secret)
                with self.assertRaises(frappe.ValidationError):
                    self.download(doc, secret)
        frappe.db.set_value(DOCTYPE, doc.name, "status", "Received")
        with patch("frappe.log_error"):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertNotIn("Geheime", doc.seller_name or "")

    def test_reading_again_deletes_only_the_intakes_own_files(self):
        doc = self.read(
            self.received(("rechnung.xml", ubl_invoice(held=(("a.csv", "text/csv", b"a"),))))
        )
        secret = self.secret()
        frappe.db.set_value("E-Invoice Intake Held File", doc.held_files[0].name, "file", secret)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertTrue(frappe.db.exists("File", secret))

    def test_an_empty_file_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            self.received(("geheim.xml", b""))
        # Haflinger leaves an empty held file out; one that came all the same isn't kept.
        read = reading.Read({"number": "R-1"}, (), (reading.Held("geheim.xml", "text/xml", b""),))
        with patch.object(reading, "read_file", return_value=read):
            doc = self.read(self.received(("rechnung.xml", ubl_invoice())))
        self.assertEqual(doc.status, "Waiting")
        ((file, result),) = self.held(doc).values()
        self.assertIsNone(file)
        self.assertTrue(result.startswith("not kept: "), result)

    def test_a_long_media_type_with_markup_is_kept_whole(self):
        invoice = ubl_invoice(held=(("a.csv", '"' * 140, b"a"),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        self.assertEqual(doc.status, "Waiting")
        self.assertTrue(doc.held_files[0].media_type.startswith("&quot;"))

    def test_held_files_of_a_reading_that_fails_leave_nothing_on_disk(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        doc = self.received(("rechnung.xml", invoice))
        before = self.private_files()
        with (
            patch.object(type(doc), "save", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.private_files() - before, set())

    def test_a_database_error_while_a_held_file_is_stored_ends_the_reading(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        # Frappe's for a deadlock, and the driver's, whichever Frappe uses.
        driver = sys.modules[frappe.db.OperationalError.__module__]
        errors = (
            frappe.QueryDeadlockError("Example"),
            frappe.db.OperationalError(2013),
            driver.IntegrityError(1048),
        )
        for error in errors:
            with self.subTest(type(error).__name__):
                doc = self.received(("rechnung.xml", invoice))
                with (
                    patch.object(intake_files, "_own_file_of", side_effect=error),
                    patch("frappe.log_error"),
                ):
                    doc = self.read(doc)
                self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
                self.assertEqual(doc.held_files, [])

    def test_records_are_found_by_an_index(self):
        # Each change of a File looks for the rows that name it, and Frappe for the Files of its
        # hash; taking an e-mail looks for its intake with a lock, which, without an index, holds
        # every intake.
        columns = (
            ("E-Invoice Intake File", "file"),
            ("E-Invoice Intake Held File", "file"),
            (kept.ROW, "file"),
            ("File", "content_hash"),
            (DOCTYPE, "communication"),
        )
        for doctype, column in columns:
            with self.subTest(doctype):
                self.assertTrue(frappe.db.get_column_index(f"tab{doctype}", column, unique=False))

    def test_the_jobs_timeout_while_a_held_file_is_stored_ends_the_reading(self):
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        doc = self.received(("rechnung.xml", invoice))
        with (
            patch(
                "frappe.core.doctype.file.file.File.save_file",
                side_effect=JobTimeoutException("Example"),
            ),
            patch("frappe.log_error"),
        ):
            doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))

    def test_a_name_with_a_line_break_is_stored_without_it(self):
        # As an e-mail's encoded name, `%0D%0A`, gives it.
        doc = self.read(self.received(("rech\r\nnung.xml", ubl_invoice())))
        stored = frappe.get_doc("File", doc.files[0].file)
        self.assertEqual(stored.file_name, "rech__nung.xml")
        response = self.download(doc, stored.name)
        self.assertIn("rech__nung.xml", response.headers["Content-Disposition"])
        # As an earlier version stored it.
        stored.db_set("file_name", "rech\r\nnung.xml")
        response = self.download(doc, stored.name)
        self.assertIn("rech__nung.xml", response.headers["Content-Disposition"])

    def test_a_name_with_umlauts_is_downloaded_as_it_is(self):
        doc = self.read(self.received(("Lieferschein_Müller.xml", ubl_invoice())))
        response = self.download(doc, doc.files[0].file)
        self.assertIn("Lieferschein_M%C3%BCller.xml", response.headers["Content-Disposition"])

    def test_a_held_file_is_downloaded_under_the_name_the_intake_shows(self):
        for content in (b"erste", b"zweite"):
            invoice = ubl_invoice(held=(("zeiten.csv", "text/csv", content),))
            doc = self.read(self.received(("rechnung.xml", invoice)))
        response = self.download(doc, doc.held_files[0].file)
        self.assertEqual(response.data, b"zweite")
        self.assertIn("filename=zeiten.csv", response.headers["Content-Disposition"])

    def test_a_held_pdf_is_checked_whatever_its_name(self):
        script = plain_pdf(script=True)
        held = ((".pdf", "application/pdf", script), ("anlage", "application/octet-stream", script))
        doc = self.read(self.received(("rechnung.xml", ubl_invoice(held=held))))
        held_files = self.held(doc)
        self.assertEqual(list(held_files), ["pdf.pdf", "anlage.pdf"])
        for file, result in held_files.values():
            self.assertIsNone(file)
            self.assertTrue(result.startswith("not kept: "), result)


ACCOUNT = "Example Rechnungen"
MAILBOX = "rechnungen@example.com"
SUPPLIER = "lieferant@example.com"


class TestEmail(IntakeTestCase):
    def setUp(self):
        super().setUp()
        if not frappe.db.exists("Email Account", ACCOUNT):
            frappe.get_doc(
                {
                    "doctype": "Email Account",
                    "email_account_name": ACCOUNT,
                    "email_id": MAILBOX,
                    "append_to": DOCTYPE,
                }
            ).insert()

    def message(
        self,
        *files: tuple[str, bytes],
        subject="Ihre Rechnung",
        reply_to=None,
        sender=SUPPLIER,
        account=ACCOUNT,
        append_to: str | None = DOCTYPE,
    ):
        """An e-mail from `sender` with `files` attached, as Frappe received it for `account`,
        in a folder that appends to `append_to`, before the app took it; and its Message-ID."""
        message = EmailMessage()
        message["From"] = f"Example Lieferant <{sender}>"
        message["To"] = MAILBOX
        message["Subject"] = subject
        message["Date"] = format_datetime(now_datetime().astimezone())
        message_id = f"<{frappe.generate_hash(length=12)}@example.com>"
        message["Message-ID"] = message_id
        if reply_to:
            message["In-Reply-To"] = reply_to
        message.set_content("Anbei die Rechnung.")
        for name, content in files:
            message.add_attachment(
                content, maintype="application", subtype="octet-stream", filename=name
            )
        email_account = frappe.get_doc("Email Account", account)
        with patch("frappe.enqueue") as enqueue:
            communication = InboundMail(
                message.as_bytes(), email_account, 1, 0, append_to
            ).process()
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["communication"], communication.name)
        return communication, message_id

    def take(self, communication: str, intake_name: str | None = None):
        """The intakes of the e-mail once the app took it and read them, in the order made."""
        with patch("frappe.enqueue") as enqueue, patch.object(frappe.db, "commit"):
            intake.receive(communication, intake_name)
        for doc in self.of(communication):
            if doc.status == "Received":
                self.assertEqual(enqueue.call_args.kwargs["intake"], doc.name)
                self.read(doc)
        return self.of(communication)

    def emailed(self, *files: tuple[str, bytes], **message):
        """The intakes of an e-mail from the supplier with `files` attached, once Frappe received
        it and the app took and read it, in the order made; and the e-mail's Message-ID."""
        communication, message_id = self.message(*files, **message)
        return self.take(communication.name), message_id

    def of(self, communication: str):
        names = frappe.get_all(
            DOCTYPE,
            filters={"communication": communication},
            order_by="creation, name",
            pluck="name",
        )
        return [frappe.get_doc(DOCTYPE, name) for name in names]

    def names(self, doc) -> list[str]:
        return [row.file_name for row in doc.files]

    def test_email(self):
        (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()), subject="Rechnung <b>R-1</b>")
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        self.assertEqual(doc.email_sender, SUPPLIER)
        self.assertEqual(doc.email_subject, "Rechnung &lt;b&gt;R-1&lt;/b&gt;")
        self.assertIsNotNone(doc.email_date)
        file = frappe.get_doc("File", doc.files[0].file)
        self.assertEqual((file.is_private, file.attached_to_name), (1, doc.name))

    def test_an_account_whose_imap_folder_appends_to_the_intake_gives_intakes(self):
        # Frappe records no folder on an e-mail: the account's folder that appends to the intake
        # makes each e-mail it receives an intake's, also one from a folder that appends to none.
        # An account of its own: the account's own Append To is empty, only a folder's is set.
        account = "Example Rechnungen IMAP"
        if not frappe.db.exists("Email Account", account):
            frappe.get_doc(
                {
                    "doctype": "Email Account",
                    "email_account_name": account,
                    "email_id": "rechnungen-imap@example.com",
                    "use_imap": 1,
                    "imap_folder": [
                        {"folder_name": "Rechnungen", "append_to": DOCTYPE},
                        {"folder_name": "INBOX"},
                    ],
                }
            ).insert()
        communication, _ = self.message(
            ("rechnung.xml", ubl_invoice()), account=account, append_to=None
        )
        # Frappe made no record of the e-mail: only the folder's Append To makes the intake.
        self.assertFalse(communication.reference_doctype)
        (doc,) = self.take(communication.name)
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))

    def test_two_invoices_give_two_intakes(self):
        intakes, _ = self.emailed(
            ("eins.xml", ubl_invoice(number="R-1")), ("zwei.xml", ubl_invoice(number="R-2"))
        )
        self.assertEqual([doc.invoice_number for doc in intakes], ["R-1", "R-2"])
        self.assertEqual([self.names(doc) for doc in intakes], [["eins.xml"], ["zwei.xml"]])
        self.assertEqual({doc.status for doc in intakes}, {"Waiting"})
        second = intakes[1]
        file = frappe.get_doc("File", second.files[0].file)
        self.assertEqual(file.attached_to_name, second.name)
        with patch("frappe.enqueue"):
            intake.read_again(second.name)
        self.assertEqual(self.read(second).invoice_number, "R-2")

    def test_a_zugferd_pdf_and_its_xml_give_one_intake(self):
        xml = ubl_invoice()
        (doc,), _ = self.emailed(
            ("rechnung.pdf", plain_pdf(attachment=("factur-x.xml", xml))), ("rechnung.xml", xml)
        )
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))
        self.assertEqual(self.names(doc), ["rechnung.pdf", "rechnung.xml"])

    def test_a_pdf_holding_another_xml_than_the_one_beside_it_waits(self):
        pdf = plain_pdf(attachment=("factur-x.xml", ubl_invoice(part_no="SP-PDF")))
        (doc,), _ = self.emailed(("rechnung.pdf", pdf), ("rechnung.xml", ubl_invoice()))
        self.assertEqual((doc.status, doc.reason), ("Waiting", "PDF and XML differ"))
        self.assertEqual(self.names(doc), ["rechnung.pdf", "rechnung.xml"])
        self.assertIn("Compare the PDF and the XML file", self.next_step(doc))
        # The operator compared them: the draft from the XML file.
        intake.create_draft(doc.name)
        doc.reload()
        self.assertEqual(doc.status, "Draft made")
        draft = frappe.get_doc("Purchase Invoice", doc.purchase_invoice)
        self.assertEqual(draft.items[0].haflinger_supplier_part_no, "SP-1")

    def test_an_email_without_an_e_invoice_gives_one_intake(self):
        (doc,), _ = self.emailed(("scan.pdf", plain_pdf()))
        self.assertEqual(doc.status, "Not an e-invoice")

    def test_other_attachments_stay_on_the_first_intake(self):
        intakes, _ = self.emailed(
            ("eins.xml", ubl_invoice(number="R-1")),
            ("agb.pdf", plain_pdf()),
            ("kaputt.xml", b"<Rechnung/>"),
            ("ATT00001.htm", b"<html><body>Signatur</body></html>"),
            ("zwei.xml", ubl_invoice(number="R-2")),
        )
        first, second = intakes
        self.assertEqual(first.status, "Waiting")
        self.assertEqual(self.names(first), ["eins.xml", "agb.pdf", "kaputt.xml", "ATT00001.htm"])
        self.assertEqual(self.names(second), ["zwei.xml"])
        results = self.results(first)
        self.assertTrue(results["kaputt.xml"].startswith("refused: "), results)
        self.assertIn("neither a CII invoice nor a UBL invoice", results["kaputt.xml"])
        self.assertIn("not read", results["ATT00001.htm"])

    def test_a_reply_gives_intakes_of_its_own(self):
        (first,), message_id = self.emailed(("eins.xml", ubl_invoice(number="R-1")))
        replies, _ = self.emailed(
            ("zwei.xml", ubl_invoice(number="R-2")),
            subject="Re: Ihre Rechnung",
            reply_to=message_id,
        )
        (reply,) = replies
        self.assertNotEqual(reply.name, first.name)
        self.assertEqual(reply.invoice_number, "R-2")
        before = first.modified
        first.reload()
        self.assertEqual((first.invoice_number, first.modified), ("R-1", before))
        self.assertEqual(self.names(first), ["eins.xml"])
        self.assertEqual(
            frappe.db.get_value("Communication", reply.communication, "reference_name"), reply.name
        )

    def test_an_email_whose_subject_names_an_intake_gives_intakes_of_its_own(self):
        (first,), _ = self.emailed(("eins.xml", ubl_invoice(number="R-1")))
        (other,), _ = self.emailed(
            ("zwei.xml", ubl_invoice(number="R-2")), subject=f"Korrektur (#{first.name})"
        )
        self.assertNotEqual(other.name, first.name)
        self.assertEqual(other.invoice_number, "R-2")

    def test_an_empty_attachment_is_left_out(self):
        (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()), ("leer.pdf", b""))
        self.assertEqual(self.names(doc), ["rechnung.xml"])

    def test_a_taking_that_fails_leaves_no_file(self):
        written: list[str] = []
        write_own = kept.write_own

        def write_then_fail(*args, **kwargs):
            # The first attachment written, the second refused.
            if written:
                raise RuntimeError("Example")
            file = write_own(*args, **kwargs)
            written.append(file.get_full_path())
            return file

        with (
            patch.object(kept, "write_own", side_effect=write_then_fail),
            patch("frappe.log_error"),
        ):
            (doc,), _ = self.emailed(("a.txt", b"Example a"), ("b.txt", b"Example b"))
        self.assertEqual((doc.status, self.names(doc)), ("Failed", []))
        self.assertEqual(len(written), 1)
        self.assertFalse(os.path.exists(written[0]))

    def test_an_email_with_more_attachments_than_the_limit(self):
        files = [(f"{name}.txt", f"Example {name}".encode()) for name in ("leer", "a", "b", "c")]
        content = File.get_content

        def empty_first(file, *args, **kwargs):
            # Frappe drops an empty attachment of an e-mail; one it kept may read as empty.
            if file.file_name == "leer.txt" and file.attached_to_doctype == "Communication":
                return b""
            return content(file, *args, **kwargs)

        communication, _ = self.message(*files)
        # An empty one holds nothing to take, and doesn't count.
        with (
            patch.object(intake_receiving, "_ATTACHMENTS", 2),
            patch.object(File, "get_content", autospec=True, side_effect=empty_first),
        ):
            (doc,) = self.take(communication.name)
        self.assertEqual(self.names(doc), ["a.txt", "b.txt"])
        # The app's note, not a user's comment.
        comments = frappe.get_all(
            "Comment",
            filters={
                "reference_doctype": DOCTYPE,
                "reference_name": doc.name,
                "comment_type": "Info",
            },
            pluck="content",
        )
        self.assertTrue(any("c.txt" in (comment or "") for comment in comments))

    def test_an_email_being_taken_is_neither_closed_nor_read_again(self):
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()))
        with patch.object(intake_receiving, "is_job_enqueued", return_value=True):
            for action, args in ((intake.read_again, ()), (intake.close, ("Example reason",))):
                with (
                    self.subTest(action.__name__),
                    patch("frappe.enqueue") as enqueue,
                    self.assertRaisesRegex(frappe.ValidationError, "being taken"),
                ):
                    action(doc.name, *args)
                enqueue.assert_not_called()
            self.assertEqual(self.offered(doc), set())
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Failed")
        self.assertEqual(self.offered(doc), {"close", "read_again"})
        # Without the queue, the form still opens, and leaves the check to the step.
        with patch.object(
            intake_receiving, "is_job_enqueued", side_effect=ConnectionError("Example")
        ):
            self.assertEqual(self.offered(doc), {"close", "read_again"})

    def test_several_intakes_are_closed_where_the_queue_does_not_answer(self):
        # The e-mail's intake, which asks the queue whether its e-mail is being taken, is named;
        # the others are closed (REQ-003-PRS-F002).
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            (emailed,), _ = self.emailed(("rechnung.xml", ubl_invoice()))
        uploaded = self.read(self.received(("rechnung.xml", ubl_invoice(number="R-2"))))
        with patch.object(
            intake_receiving,
            "is_job_enqueued",
            side_effect=redis.exceptions.ConnectionError("Example"),
        ):
            refused = intake.close_several([emailed.name, uploaded.name], "Werbung")
        self.assertEqual([name for name, _why in refused], [emailed.name])
        self.assertEqual(frappe.db.get_value(DOCTYPE, uploaded.name, "status"), "Closed")

    def test_the_intake_frappe_made_for_an_email_is_not_closed_before_it_is_taken(self):
        # Closed, the taking would give the e-mail an intake of its own, and read it.
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        name = communication.reference_name
        with (
            patch.object(intake_receiving, "is_job_enqueued", return_value=True),
            self.assertRaisesRegex(frappe.ValidationError, "being taken"),
        ):
            intake.close(name, "Example reason")
        self.assertEqual(frappe.db.get_value(DOCTYPE, name, "status"), "Received")

    def test_an_email_the_app_can_not_take_fails_its_intake(self):
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error") as log_error,
        ):
            (doc,), _ = self.emailed(("rechnung.xml", ubl_invoice()))
        log_error.assert_called_once()
        self.assertEqual((doc.status, doc.reason), ("Failed", "reading stopped"))
        self.assertEqual(self.names(doc), [])
        # Read again takes the e-mail's attachments again.
        with patch("frappe.enqueue") as enqueue:
            intake.read_again(doc.name)
        kwargs = enqueue.call_args.kwargs
        self.assertEqual((kwargs["communication"], kwargs["intake"]), (doc.communication, doc.name))
        (doc,) = self.take(doc.communication, doc.name)
        self.assertEqual((doc.status, self.names(doc)), ("Waiting", ["rechnung.xml"]))

    def test_an_email_never_taken_is_taken_again_by_the_scheduler(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        changed = now_datetime() - timedelta(minutes=11)
        frappe.db.set_value(DOCTYPE, made, "modified", changed, update_modified=False)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        kwargs = enqueue.call_args.kwargs
        self.assertEqual((kwargs["communication"], kwargs["intake"]), (communication.name, made))
        # Taken then: its reading has its 10 minutes again before it fails.
        with patch("frappe.enqueue"), patch.object(frappe.db, "commit"):
            intake.receive(communication.name, made)
        self.assertIsNone(frappe.db.get_value(DOCTYPE, made, "reason"))

    def test_a_taking_the_database_stops_is_retried(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        for error in (frappe.QueryDeadlockError("Example"), frappe.QueryTimeoutError("Example")):
            with (
                self.subTest(type(error).__name__),
                patch.object(intake_receiving, "_add_file", side_effect=error),
                patch("frappe.log_error"),
                self.assertRaises(type(error)),
            ):
                intake.receive(communication.name, made)
            doc = frappe.get_doc(DOCTYPE, made)
            self.assertEqual((doc.status, doc.communication), ("Received", None))

    def test_an_email_taken_has_its_reading_queued_again_by_the_scheduler(self):
        # Without attachments, its intake has no files once taken.
        communication, _ = self.message()
        made = communication.reference_name
        with patch("frappe.enqueue"), patch.object(frappe.db, "commit"):
            intake.receive(communication.name)
        self.assertEqual(frappe.db.get_value(DOCTYPE, made, "communication"), communication.name)
        changed = now_datetime() - timedelta(minutes=11)
        frappe.db.set_value(DOCTYPE, made, "modified", changed, update_modified=False)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        kwargs = enqueue.call_args.kwargs
        self.assertEqual(kwargs["intake"], made)
        self.assertNotIn("communication", kwargs)

    def test_an_email_taken_twice_gives_one_intake(self):
        for operator_first in (False, True):
            with self.subTest(operator_first=operator_first):
                communication, _ = self.message(("rechnung.xml", ubl_invoice()))
                made = communication.reference_name
                # The operator reads it again where Frappe's taking seemed lost; it runs after all.
                with patch("frappe.enqueue"):
                    intake.read_again(made)
                takings = [(communication.name, None), (communication.name, made)]
                if operator_first:
                    takings.reverse()
                before = frappe.db.count(DOCTYPE)
                with patch("frappe.enqueue"), patch.object(frappe.db, "commit"):
                    for taking in takings:
                        intake.receive(*taking)
                self.assertEqual(frappe.db.count(DOCTYPE), before)
                self.assertEqual([doc.name for doc in self.of(communication.name)], [made])

    def test_an_email_never_taken_is_taken_by_read_again(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        self.assertEqual(frappe.db.get_value(DOCTYPE, made, "status"), "Received")
        with patch("frappe.enqueue") as enqueue:
            intake.read_again(made)
        self.assertEqual(enqueue.call_args.kwargs["intake"], made)
        (doc,) = self.take(communication.name, made)
        self.assertEqual((doc.name, doc.status), (made, "Waiting"))

    def test_a_reply_the_app_can_not_take_leaves_the_earlier_intake_as_it_was(self):
        (first,), message_id = self.emailed(("eins.xml", ubl_invoice(number="R-1")))
        with (
            patch.object(intake_receiving, "_add_file", side_effect=RuntimeError("Example")),
            patch("frappe.log_error"),
        ):
            (reply,), _ = self.emailed(("zwei.xml", ubl_invoice(number="R-2")), reply_to=message_id)
        self.assertNotEqual(reply.name, first.name)
        self.assertEqual((reply.status, reply.reason), ("Failed", "reading stopped"))
        first.reload()
        self.assertEqual((first.status, first.invoice_number), ("Waiting", "R-1"))

    def test_two_xml_files_with_one_number_give_two_intakes(self):
        intakes, _ = self.emailed(
            ("rechnung.xml", ubl_invoice()), ("korrektur.xml", ubl_invoice(prepaid="100.00"))
        )
        self.assertEqual(
            [self.names(doc) for doc in intakes], [["rechnung.xml"], ["korrektur.xml"]]
        )
        first, second = intakes
        self.assertEqual((first.status, first.reason), ("Waiting", NO_DRAFT_YET))
        # The second names the first, as a known invoice number (REQ-003-PRS-F014).
        self.assertEqual((second.status, second.earlier), ("Waiting", first.name))

    def test_a_reply_frappe_files_under_another_document_gives_an_intake(self):
        todo = frappe.get_doc({"doctype": "ToDo", "description": "Bestellung"}).insert()
        frappe.get_doc(
            {
                "doctype": "Communication",
                "communication_type": "Communication",
                "sent_or_received": "Sent",
                "subject": "Bestellung",
                "reference_doctype": "ToDo",
                "reference_name": todo.name,
                "message_id": "bestellung@example.com",
            }
        ).insert(ignore_permissions=True)
        (doc,), _ = self.emailed(
            ("rechnung.xml", ubl_invoice()), reply_to="<bestellung@example.com>"
        )
        self.assertEqual(doc.status, "Waiting")
        email = frappe.db.get_value(
            "Communication", doc.communication, ["reference_doctype", "reference_name"]
        )
        self.assertEqual(tuple(email), ("ToDo", todo.name))

    def test_an_intake_closed_before_its_email_was_taken_stays_as_it_is(self):
        communication, _ = self.message(("rechnung.xml", ubl_invoice()))
        made = communication.reference_name
        intake.close(made, "Example reason")
        (doc,) = self.take(communication.name)
        self.assertNotEqual(doc.name, made)
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(frappe.db.get_value(DOCTYPE, made, "status"), "Closed")
        self.assertEqual(frappe.get_doc(DOCTYPE, made).files, [])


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


class TestCompany(RecognitionTestCase):
    def test_company(self):
        doc = self.intake_of()
        self.assertEqual((doc.company, doc.status, doc.reason), (COMPANY, "Waiting", NO_DRAFT_YET))
        self.assertFalse(doc.warnings)

    def test_the_only_company_takes_an_e_invoice_without_a_buyer_vat_identifier(self):
        doc = self.intake_of(buyer="Example Kunde AG")
        self.assertEqual((doc.company, doc.reason), (COMPANY, NO_DRAFT_YET))
        self.assertIn("Example Kunde AG", doc.warnings)

    def test_a_buyer_vat_identifier_recognizes_its_company(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", "DE 111 222 330")
        doc = self.intake_of(buyer="Example Kunde AG", buyer_vat=OUR_VAT)
        self.assertEqual((doc.company, doc.reason), (COMPANY, NO_DRAFT_YET))
        self.assertFalse(doc.warnings)

    def test_a_buyer_vat_identifier_of_no_company_waits_even_where_the_name_matches(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        doc = self.intake_of(buyer_vat=OTHER_VAT)
        self.assertIsNone(doc.company)
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("company not recognized", doc.reason)
        self.assertIn(OTHER_VAT, doc.reason)

    def test_reading_again_keeps_the_company_chosen(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        doc = self.intake_of(buyer_vat=OTHER_VAT)
        self.assertIsNone(doc.company)
        doc.company = COMPANY
        doc.save()
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        doc = self.read(doc)
        self.assertEqual((doc.company, doc.reason), (COMPANY, NO_DRAFT_YET))

    def test_two_companies_are_told_apart_by_name(self):
        frappe.get_doc(
            {
                "doctype": "Company",
                "company_name": "Example Zwei GmbH",
                "abbr": "EZG",
                "default_currency": "EUR",
                "country": "Germany",
            }
        ).insert()
        self.assertEqual(self.intake_of().company, COMPANY)
        self.assertEqual(self.intake_of(buyer="Example Zwei GmbH").company, "Example Zwei GmbH")
        doc = self.intake_of(buyer="Example Kunde AG")
        self.assertIsNone(doc.company)
        self.assertIn("company not recognized", doc.reason)

    def test_the_operator_chooses_the_company(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        doc = self.intake_of(buyer_vat=OTHER_VAT)
        doc.company = COMPANY
        doc.save()
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))


class TestSupplier(RecognitionTestCase):
    def test_supplier(self):
        name = self.supplier(self.unique("Example Werkstatt"), "DE 987 654 329")
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=OTHER_VAT)
        self.assertEqual((doc.supplier, doc.reason), (name, NO_DRAFT_YET))

    def test_a_tax_number_recognizes_its_supplier(self):
        number = f"12/345/{frappe.generate_hash(length=5)}"
        name = self.supplier(self.unique("Example Werkstatt"), number)
        doc = self.intake_of(
            seller=self.unique("Anders"), seller_vat=None, seller_tax_number=number
        )
        self.assertEqual(doc.supplier, name)

    def test_a_tax_number_recognizes_the_supplier_created_with_it(self):
        number = f"12<A/{frappe.generate_hash(length=5)}"
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller, purchase_invoice.no_tags(number))
        for found_by in ("tax number", "name"):
            with self.subTest(found_by):
                doc = self.intake_of(
                    seller=seller if found_by == "name" else self.unique("Anders"),
                    seller_vat=None,
                    seller_tax_number=escape(number),
                )
                self.assertEqual(doc.supplier, name, doc.supplier_reason)

    def test_a_name_recognizes_its_supplier_and_its_vat_identifier_is_offered(self):
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller)
        doc = self.intake_of(seller=seller, seller_vat=THIRD_VAT)
        self.assertEqual((doc.supplier, doc.reason), (name, NO_DRAFT_YET))
        self.assertEqual(intake.tax_id_offer(doc), THIRD_VAT)
        intake.record_tax_id(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", name, "tax_id"), THIRD_VAT)
        self.assertIsNone(intake.tax_id_offer(doc))

    def test_a_vat_identifier_with_spaces_is_recorded_without(self):
        doc = self.intake_of(seller=self.unique("Example Werkstatt"), seller_vat="DE 555 666 772")
        supplier = intake.create_supplier(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", supplier, "tax_id"), THIRD_VAT)
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller)
        doc = self.intake_of(seller=seller, seller_vat="de 987 654 329")
        self.assertEqual(intake.tax_id_offer(doc), OTHER_VAT)
        intake.record_tax_id(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", name, "tax_id"), OTHER_VAT)

    def test_a_change_of_company_or_supplier_is_kept(self):
        self.assertTrue(frappe.get_meta(DOCTYPE).track_changes)
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        self.assertEqual(doc.status, "Waiting")
        chosen = self.supplier(self.unique("Example Werkstatt"))
        doc.supplier = chosen
        # Frappe keeps no version in tests unless asked.
        doc.save(ignore_version=False)
        versions = frappe.get_all(
            "Version",
            filters={"ref_doctype": DOCTYPE, "docname": doc.name},
            fields=["data", "owner"],
        )
        changed = [version for version in versions if chosen in (version.data or "")]
        self.assertEqual([version.owner for version in changed], ["Administrator"])
        # The app's own saves keep none, as they would copy what was read; outside tests too.
        with patch.object(frappe, "in_test", False):
            doc.reload()
            doc.draft_reason = "Example"
            intake_common._save(doc)
        count = frappe.db.count("Version", {"ref_doctype": DOCTYPE, "docname": doc.name})
        self.assertEqual(count, len(versions))

    def test_an_iban_recognizes_its_supplier(self):
        name = self.supplier(self.unique("Example Werkstatt"))
        self.supplier_account(name, OTHER_IBAN)
        seller = self.unique("Anders")
        doc = self.intake_of(seller=seller, seller_vat=None, iban=OTHER_IBAN)
        self.assertEqual(doc.supplier, name)

    def test_an_account_number_recognizes_its_supplier(self):
        # As the IBAN warning counts it (REQ-003-PRS-F019).
        name = self.supplier(self.unique("Example Werkstatt"))
        self.supplier_account(name, None, bank_account_no=OTHER_IBAN.lower())
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None, iban=OTHER_IBAN)
        self.assertEqual(doc.supplier, name)

    def test_a_disabled_account_or_another_payee_recognizes_none(self):
        name = self.supplier(self.unique("Example Werkstatt"))
        self.supplier_account(name, OTHER_IBAN, disabled=1)
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None, iban=OTHER_IBAN)
        self.assertIsNone(doc.supplier)
        other = self.supplier(self.unique("Example Werkstatt"))
        self.supplier_account(other, "DE79000000001234567890")
        doc = self.intake_of(
            seller=self.unique("Anders"), seller_vat=None, payee="Example Factor AG"
        )
        self.assertIsNone(doc.supplier)
        self.assertIn("supplier not recognized", doc.reason)

    def test_two_suppliers_of_one_name_wait(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller)
        self.supplier(seller)
        doc = self.intake_of(seller=seller, seller_vat=None)
        self.assertIsNone(doc.supplier)
        self.assertIn("supplier not recognized", doc.reason)

    def test_a_supplier_found_by_name_with_another_tax_id_waits(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller, OTHER_VAT)
        doc = self.intake_of(seller=seller, seller_vat=THIRD_VAT)
        self.assertIsNone(doc.supplier)
        self.assertIn(OTHER_VAT, doc.reason)
        self.assertIn(THIRD_VAT, doc.reason)

    def test_a_disabled_supplier_is_not_recognized(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller, disabled=1)
        doc = self.intake_of(seller=seller, seller_vat=None)
        self.assertIsNone(doc.supplier)

    def test_the_operator_chooses_the_supplier(self):
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        self.assertIn("supplier not recognized", doc.reason)
        name = self.supplier(self.unique("Example Werkstatt"))
        doc.supplier = name
        doc.save()
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))

    def test_the_supplier_is_chosen_only_while_the_intake_waits(self):
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        intake.close(doc.name, "Example reason")
        doc.reload()
        doc.supplier = self.supplier(self.unique("Example Werkstatt"))
        with self.assertRaises(frappe.ValidationError):
            doc.save()

    def test_the_supplier_is_not_chosen_by_setting_the_intake_waiting_again(self):
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        intake.close(doc.name, "Example reason")
        doc.reload()
        doc.status = "Waiting"
        doc.supplier = self.supplier(self.unique("Example Werkstatt"))
        with self.assertRaises(frappe.ValidationError):
            doc.save()

    def test_reading_again_keeps_the_supplier_chosen(self):
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        name = self.supplier(self.unique("Example Werkstatt"))
        doc.supplier = name
        doc.save()
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        doc = self.read(doc)
        self.assertEqual((doc.supplier, doc.reason), (name, NO_DRAFT_YET))

    def test_the_e_mails_sender_does_not_count(self):
        sender = f"{frappe.generate_hash(length=8)}@example.com"
        self.supplier(self.unique("Example Werkstatt"), email_id=sender)
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        doc.db_set("email_sender", sender)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertIsNone(self.read(doc).supplier)

    def test_the_tax_number_is_offered_where_no_vat_identifier_is_stated(self):
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller)
        number = f"12/345/{frappe.generate_hash(length=5)}"
        doc = self.intake_of(seller=seller, seller_vat=None, seller_tax_number=number)
        self.assertEqual(doc.supplier, name)
        self.assertEqual(intake.tax_id_offer(doc), number)
        intake.record_tax_id(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", name, "tax_id"), number)


class TestSupplierFromIntake(RecognitionTestCase):
    def test_supplier_from_intake(self):
        seller = self.unique("Example Werkstatt")
        doc = self.intake_of(seller=seller, seller_vat=OTHER_VAT)
        self.assertIsNone(doc.supplier)
        name = intake.create_supplier(doc.name)
        doc.reload()
        self.assertEqual((doc.supplier, doc.reason), (name, NO_DRAFT_YET))
        supplier = frappe.get_doc("Supplier", name)
        self.assertEqual((supplier.supplier_name, supplier.tax_id), (seller, OTHER_VAT))
        self.assertFalse(frappe.db.exists("Bank Account", {"party": name}))
        (address,) = frappe.get_all(
            "Address",
            filters=[["Dynamic Link", "link_name", "=", name]],
            fields=["address_line1", "city", "pincode", "country"],
        )
        self.assertEqual(tuple(address.values()), ("Lieferweg 1", "Berlin", "10115", "Germany"))

    def test_no_supplier_is_offered_without_the_sellers_name(self):
        doc = self.intake_of(seller="", seller_vat=THIRD_VAT, number=self.unique("R"))
        self.assertEqual((doc.status, doc.supplier), ("Waiting", None))
        self.assertNotIn("create_supplier", self.offered(doc))
        # Where to create it, for a user who may, rather than whom to ask.
        step = self.next_step(doc)
        self.assertNotIn("Create supplier", step)
        self.assertIn("under Supplier", step)
        with self.assertRaises(frappe.ValidationError):
            intake.create_supplier(doc.name)

    def test_a_supplier_without_a_city_or_street_is_created_without_an_address(self):
        for missing, named in (("seller_city", "city"), ("seller_street", "street")):
            with self.subTest(named):
                doc = self.intake_of(
                    seller=self.unique("Example Werkstatt"), seller_vat=None, **{missing: None}
                )
                name = intake.create_supplier(doc.name)
                doc.reload()
                self.assertEqual(doc.supplier, name)
                self.assertFalse(
                    frappe.get_all("Address", filters=[["Dynamic Link", "link_name", "=", name]])
                )
                self.assertIn(named, doc.warnings)

    def test_a_supplier_of_a_name_taken_is_created_under_a_record_name_of_its_own(self):
        seller = self.unique("Example Werkstatt")
        frappe.get_doc(
            {"doctype": "Supplier", "supplier_name": seller, "tax_id": OTHER_VAT}
        ).insert()
        doc = self.intake_of(seller=seller, seller_vat=THIRD_VAT)
        self.assertIsNone(doc.supplier)
        name = intake.create_supplier(doc.name)
        self.assertNotEqual(name, seller)
        supplier = frappe.get_doc("Supplier", name)
        self.assertEqual((supplier.supplier_name, supplier.tax_id), (seller, THIRD_VAT))

    def test_a_country_code_in_lower_case_is_named(self):
        doc = self.intake_of(
            seller=self.unique("Example Werkstatt"), seller_vat=None, seller_country="de"
        )
        intake.create_supplier(doc.name)
        doc.reload()
        self.assertIn("no country for the code de", doc.warnings)

    def test_a_country_code_without_a_country_is_named(self):
        doc = self.intake_of(
            seller=self.unique("Example Werkstatt"), seller_vat=None, seller_country="QZ"
        )
        intake.create_supplier(doc.name)
        doc.reload()
        self.assertIn("QZ", doc.warnings)

    def test_a_supplier_is_created_with_its_name_as_text(self):
        seller = f'"<svg onload=alert(1)>" {self.unique("Example")}'
        doc = self.intake_of(seller=escape(seller), seller_vat=None)
        name = intake.create_supplier(doc.name)
        as_text = seller.replace("<svg", "&lt;svg")
        self.assertEqual(frappe.db.get_value("Supplier", name, "supplier_name"), as_text)
        self.assertNotIn("<", name + as_text.replace(">", ""))
        (address,) = frappe.get_all(
            "Address",
            filters=[["Dynamic Link", "link_name", "=", name]],
            fields=["name", "address_title", "city"],
        )
        self.assertNotIn(">", address.name + address.address_title)
        self.assertEqual(address.city, "Berlin")

    def test_a_suppliers_tax_id_and_address_are_written_as_text(self):
        number, street = "12<b>/345", "<img src=x onerror=alert(1)>"
        doc = self.intake_of(
            seller=self.unique("Example Werkstatt"),
            seller_vat=None,
            seller_tax_number=escape(number),
            seller_street=escape(street),
        )
        name = intake.create_supplier(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", name, "tax_id"), "12&lt;b>/345")
        (address,) = frappe.get_all(
            "Address",
            filters=[["Dynamic Link", "link_name", "=", name]],
            fields=["address_line1"],
        )
        self.assertEqual(address.address_line1, "&lt;img src=x onerror=alert(1)>")
        # Recorded for a supplier found by name, as for one created.
        seller = self.unique("Example Werkstatt")
        found = self.supplier(seller)
        doc = self.intake_of(seller=seller, seller_vat=None, seller_tax_number=escape("34<i>/567"))
        self.assertEqual(doc.supplier, found)
        intake.record_tax_id(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", found, "tax_id"), "34&lt;i>/567")

    def test_a_long_supplier_name_with_markup_is_cut_to_fit(self):
        seller = self.unique("Example <b>") + "e" * 130
        doc = self.intake_of(seller=escape(seller[:140]), seller_vat=None)
        name = intake.create_supplier(doc.name)
        supplier_name = frappe.db.get_value("Supplier", name, "supplier_name")
        self.assertTrue(supplier_name.startswith("Example &lt;b>"), supplier_name)
        self.assertLessEqual(len(supplier_name), 140)

    def test_a_supplier_named_by_naming_series_keeps_it(self):
        # As Buying Settings set it; the defaults are cached, which outlasts the rollback.
        frappe.db.set_default("supp_master_name", "Naming Series")
        self.addCleanup(frappe.clear_cache)
        seller = self.unique("Example > Werkstatt")
        doc = self.intake_of(seller=escape(seller), seller_vat=None)
        name = intake.create_supplier(doc.name)
        self.assertNotIn("Werkstatt", name)

    def test_a_supplier_is_created_only_for_an_intake_waiting_for_one(self):
        doc = self.intake_of()
        with self.assertRaises(frappe.ValidationError):
            intake.create_supplier(doc.name)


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


class TestIntakePermissions(RecognitionTestCase):
    def setUp(self):
        super().setUp()
        second_company_and_users()
        self.addCleanup(frappe.set_user, "Administrator")

    def test_a_user_is_asked_to_ask_for_steps_they_may_not_take(self):
        # Waiting for its company, for a unit no unit carries, and for a new supplier.
        no_company = self.intake_of(number=self.unique("R"))
        no_company.db_set("company", None)
        unit = self.intake_of(number=self.unique("R"))
        unit.append("units", {"unit_code": "H87"}).db_insert()
        unit.db_set(
            "draft_reason", intake_common._text("a unit to pick for H87: no unit carries it")
        )
        no_supplier = self.intake_of(
            number=self.unique("R"), seller=self.unique("Example Neu"), seller_vat=None
        )

        def step(doc) -> str:
            shown = frappe.get_doc(DOCTYPE, doc.name)
            return intake.next_step(shown, may_change=True, may_create_supplier=False) or ""

        def steps() -> tuple[str, str, str]:
            return step(no_company), step(unit), step(no_supplier)

        company, code, supplier = steps()
        self.assertIn("as its Tax ID", company)
        self.assertNotIn("ask someone", company)
        self.assertIn("Common Code", code)
        self.assertIn("as a Purchase Master Manager", supplier)
        # An Accounts Manager may change the company, but not the code list.
        frappe.set_user(MANAGER)
        company, code, _supplier = steps()
        self.assertNotIn("ask someone", company)
        self.assertIn("ask a System Manager", code)
        # An Accounts User may only read the company, and not open the code list.
        frappe.set_user(BUYER)
        company, code, supplier = steps()
        self.assertIn("ask someone who may change companies, as an Accounts Manager", company)
        self.assertNotIn("Common Code", code)
        self.assertIn("System Manager", code)
        self.assertIn("as a Purchase Master Manager", supplier)

    def intakes(self):
        """An intake for each company, and one for none."""
        ours = self.intake_of()
        theirs = self.intake_of(buyer=SECOND_COMPANY)
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        none = self.intake_of(buyer_vat=OTHER_VAT)
        frappe.db.set_value("Company", COMPANY, "tax_id", None)
        self.assertEqual(
            [ours.company, theirs.company, none.company], [COMPANY, SECOND_COMPANY, None]
        )
        return ours, theirs, none

    def listed(self) -> set[str]:
        return set(frappe.get_list(DOCTYPE, pluck="name"))

    def test_intake_permissions(self):
        ours, theirs, none = self.intakes()
        frappe.set_user(BUYER)
        listed = self.listed()
        self.assertTrue({ours.name, none.name} <= listed)
        self.assertNotIn(theirs.name, listed)
        self.assertTrue(frappe.has_permission(DOCTYPE, "read", doc=ours.name))
        self.assertFalse(frappe.has_permission(DOCTYPE, "read", doc=theirs.name))
        with self.assertRaises(frappe.PermissionError):
            frappe.get_doc(DOCTYPE, theirs.name).check_permission("read")

    def test_no_user_takes_over_another_companys_intake(self):
        ours, theirs, none = self.intakes()
        self.assertEqual(theirs.status, "Waiting")
        other = self.supplier(self.unique("Example Andere"))
        frappe.set_user(BUYER)
        # What the user may do: choose the company of an intake without one, and change their
        # own intake's supplier (REQ-003-PRS-NF002).
        set_value(DOCTYPE, none.name, "company", COMPANY)
        set_value(DOCTYPE, ours.name, "supplier", other)
        # Their own company, or none, which every user who makes purchase invoices sees.
        for company in (COMPANY, ""):
            with self.subTest(company=company), self.assertRaises(frappe.PermissionError):
                set_value(DOCTYPE, theirs.name, "company", company)
        # Nor the other way round.
        with self.assertRaises(frappe.PermissionError):
            set_value(DOCTYPE, ours.name, "company", SECOND_COMPANY)
        frappe.set_user("Administrator")
        self.assertEqual(frappe.db.get_value(DOCTYPE, theirs.name, "company"), SECOND_COMPANY)
        self.assertEqual(frappe.db.get_value(DOCTYPE, ours.name, "company"), COMPANY)
        self.assertEqual(frappe.db.get_value(DOCTYPE, none.name, "company"), COMPANY)
        self.assertEqual(frappe.db.get_value(DOCTYPE, ours.name, "supplier"), other)

    def test_the_intake_offers_only_what_its_user_may_do(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller)
        # Its supplier without a tax ID, and an IBAN the supplier doesn't hold.
        known = self.intake_of(seller=seller, seller_vat=THIRD_VAT)
        unknown = self.intake_of(seller=self.unique("Example Neu"), seller_vat=None)

        def offers(doc) -> tuple[bool, bool, bool]:
            doc = frappe.get_doc(DOCTYPE, doc.name)
            doc.run_method("onload")
            onload = doc.get_onload()
            return (
                bool(onload.get("tax_id_offer")),
                "create_supplier" in self.offered(doc),
                bool(onload.get("haflinger_unknown_accounts")),
            )

        # Creating a supplier only where it has none.
        self.assertEqual(offers(known), (True, False, True))
        self.assertTrue(offers(unknown)[1])
        self.assertIn("Create supplier", self.next_step(unknown))
        # An Accounts User may add bank accounts, but neither create nor change suppliers.
        frappe.set_user(BUYER)
        self.assertEqual(offers(known), (False, False, True))
        self.assertFalse(offers(unknown)[1])
        self.assertNotIn("Create supplier", self.next_step(unknown))

    def test_the_tax_id_is_offered_only_for_a_supplier_the_user_may_change(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller)
        doc = self.intake_of(seller=seller, seller_vat=THIRD_VAT)
        other = self.supplier(self.unique("Example Andere"))
        # A purchase manager for one supplier alone.
        user = "einkauf-leitung@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Example",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Accounts User"}, {"role": "Purchase Manager"}],
                }
            ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "User Permission",
                "user": user,
                "allow": "Supplier",
                "for_value": other,
                "apply_to_all_doctypes": 0,
                "applicable_for": "Supplier",
            }
        ).insert(ignore_permissions=True)
        frappe.set_user(user)
        shown = frappe.get_doc(DOCTYPE, doc.name)
        shown.run_method("onload")
        self.assertFalse(shown.get_onload().get("tax_id_offer"))

    def test_a_user_who_may_only_read_an_intake_changes_nothing(self):
        doc = self.intake_of(number=self.unique("R"))

        check_permission = Document.check_permission

        def read_only(document, permtype="read", *args, **kwargs):
            if document.doctype == DOCTYPE and permtype != "read":
                raise frappe.PermissionError(permtype)
            return check_permission(document, permtype, *args, **kwargs)

        actions = (
            intake.close,
            intake.read_again,
            intake.create_supplier,
            intake.record_tax_id,
            intake.create_draft,
        )
        with patch.object(Document, "check_permission", read_only), patch("frappe.enqueue"):
            for action in actions:
                with self.subTest(action.__name__), self.assertRaises(frappe.PermissionError):
                    action(doc.name)
        doc.reload()
        self.assertEqual((doc.status, doc.purchase_invoice), ("Waiting", None))
        # Nor is it told to do any of them.
        self.assertEqual(self.next_step(doc), "Click Create draft.")
        has_permission = Document.has_permission

        def may_read(document, permtype="read", *args, **kwargs):
            if document.doctype == DOCTYPE and permtype != "read":
                return False
            return has_permission(document, permtype, *args, **kwargs)

        with patch.object(Document, "has_permission", may_read):
            self.assertEqual(self.next_step(doc), "")

    def test_a_user_who_may_not_create_purchase_invoices_sees_no_intake(self):
        ours, _, none = self.intakes()
        frappe.set_user(OUTSIDER)
        self.assertTrue(frappe.has_permission(DOCTYPE, "read"))
        self.assertFalse(frappe.has_permission("Purchase Invoice", "create"))
        self.assertEqual(self.listed() & {ours.name, none.name}, set())
        self.assertFalse(frappe.has_permission(DOCTYPE, "read", doc=ours.name))
        self.assertFalse(frappe.has_permission(DOCTYPE, "read", doc=none.name))

    def test_the_files_of_an_intake_not_seen_are_not_handed_out(self):
        _, theirs, _ = self.intakes()
        frappe.set_user(BUYER)
        frappe.local.response = frappe._dict()
        self.addCleanup(setattr, frappe.local, "response", frappe._dict())
        with self.assertRaises(frappe.PermissionError):
            intake.download(theirs.name, theirs.files[0].file)
        file = frappe.get_doc("File", theirs.files[0].file)
        self.assertFalse(file.is_downloadable())

    def test_an_intake_is_deleted_only_by_who_may_delete_purchase_invoices_of_its_company(self):
        ours, theirs, _ = self.intakes()
        frappe.set_user(MANAGER)
        self.assertTrue(frappe.has_permission(DOCTYPE, "delete", doc=ours.name))
        self.assertFalse(frappe.has_permission(DOCTYPE, "delete", doc=theirs.name))
        frappe.set_user(OUTSIDER)
        self.assertTrue(frappe.has_permission(DOCTYPE, "delete"))
        self.assertFalse(frappe.has_permission(DOCTYPE, "delete", doc=ours.name))

    def test_a_user_of_another_than_the_default_company_uploads(self):
        frappe.set_user(SECOND_BUYER)
        doc = self.received(("rechnung.xml", ubl_invoice(buyer=SECOND_COMPANY)))
        self.assertEqual(doc.status, "Received")

    def test_the_files_of_an_intake_not_seen_are_not_listed(self):
        ours, theirs, _ = self.intakes()
        frappe.set_user(BUYER)
        listed = set(
            frappe.get_list(
                "File", filters={"attached_to_doctype": DOCTYPE}, pluck="attached_to_name"
            )
        )
        self.assertIn(ours.name, listed)
        self.assertNotIn(theirs.name, listed)

    def test_the_intakes_files_belong_to_no_user_who_made_them(self):
        frappe.set_user(BUYER)
        invoice = ubl_invoice(held=(("lieferschein.pdf", "application/pdf", plain_pdf()),))
        doc = self.read(self.received(("rechnung.xml", invoice)))
        files = [row.file for row in (*doc.files, *doc.held_files)]
        self.assertEqual(len(files), 2)
        owners = {frappe.db.get_value("File", file, "owner") for file in files}
        self.assertEqual(owners, {"Administrator"})

    def test_a_user_who_may_not_create_purchase_invoices_is_told_so_on_upload(self):
        frappe.local.uploaded_file = ubl_invoice()
        frappe.local.uploaded_filename = "rechnung.xml"
        self.addCleanup(setattr, frappe.local, "uploaded_file", None)
        self.addCleanup(setattr, frappe.local, "uploaded_filename", None)
        frappe.set_user(OUTSIDER)
        with self.assertRaises(frappe.PermissionError) as refused:
            intake.upload()
        self.assertIn("purchase invoices", str(refused.exception))


KNOWN = "a known invoice number"


class TestDuplicates(RecognitionTestCase):
    def test_duplicates(self):
        number = self.unique("R")
        first = self.intake_of(number=number)
        second = self.intake_of(number=number)
        self.assertEqual(first.status, "Waiting")
        self.assertEqual(second.status, "Duplicate")
        self.assertEqual((second.earlier_doctype, second.earlier), (DOCTYPE, first.name))
        self.assertIn(first.name, second.reason)
        # Its company decides who sees it (REQ-003-PRS-NF001).
        self.assertEqual((second.company, second.supplier), (first.company, first.supplier))
        self.assertIn(first.name, intake.earlier_html(second))

    def test_one_upload_or_e_mail_holding_a_file_twice_gives_a_duplicate(self):
        xml = ubl_invoice(number=self.unique("R"))
        first = self.read(self.received(("eins.xml", xml), ("zwei.xml", xml)))
        (second,) = frappe.get_all(
            DOCTYPE, filters={"e_invoice_sha256": first.e_invoice_sha256, "status": "Duplicate"}
        )
        self.assertEqual(first.status, "Waiting")
        self.assertEqual(frappe.db.get_value(DOCTYPE, second.name, "earlier"), first.name)

    def test_a_duplicate_keeps_no_copy_of_the_files_its_e_invoice_holds(self):
        xml = ubl_invoice(number=self.unique("R"), held=(("a.csv", "text/csv", b"a"),))
        self.intake_of_bytes(xml)
        doc = self.intake_of_bytes(xml)
        self.assertEqual((doc.status, list(doc.held_files)), ("Duplicate", []))

    def test_the_file_of_a_closed_intake_is_read_anew(self):
        number = self.unique("R")
        first = self.intake_of(number=number)
        intake.close(first.name, "Example reason")
        doc = self.intake_of(number=number)
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))

    def test_a_duplicate_is_read_anew_once_the_first_is_closed(self):
        number = self.unique("R")
        first = self.intake_of(number=number)
        doc = self.intake_of(number=number)
        self.assertEqual(doc.status, "Duplicate")
        intake.close(first.name, "Example reason")
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        doc = self.read(doc)
        self.assertEqual((doc.status, doc.reason, doc.earlier), ("Waiting", NO_DRAFT_YET, None))

    def test_other_received_files_do_not_count(self):
        terms = plain_pdf()
        for number in (self.unique("R"), self.unique("R")):
            doc = self.read(
                self.received(("rechnung.xml", ubl_invoice(number=number)), ("agb.pdf", terms))
            )
            self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))


class TestKnownNumber(RecognitionTestCase):
    def purchase_invoice(self, supplier: str, number: str):
        return frappe.get_doc(
            {
                "doctype": "Purchase Invoice",
                "company": COMPANY,
                "supplier": supplier,
                "bill_no": number,
                "items": [{"item_code": item("Example Sattelpflege", "Nos"), "qty": 1, "rate": 10}],
            }
        ).insert()

    def test_known_number(self):
        number = self.unique("R")
        first = self.intake_of(number=number)
        doc = self.intake_of(number=number, prepaid="100.00")
        self.assertEqual(doc.status, "Waiting")
        self.assertIn(KNOWN, doc.reason)
        self.assertIn(first.name, doc.reason)
        self.assertEqual((doc.earlier_doctype, doc.earlier), (DOCTYPE, first.name))
        first.reload()
        first.save()
        self.assertEqual(first.reason, NO_DRAFT_YET)

    def test_one_upload_or_e_mail_holding_two_files_with_one_number_names_it(self):
        number = self.unique("R")
        first = self.read(
            self.received(
                ("eins.xml", ubl_invoice(number=number)),
                ("zwei.xml", ubl_invoice(number=number, prepaid="1.00")),
            )
        )
        (second,) = frappe.get_all(
            DOCTYPE,
            filters={"invoice_number": number, "name": ["!=", first.name]},
            fields=["name", "reason", "earlier"],
        )
        self.assertEqual(first.reason, NO_DRAFT_YET)
        self.assertIn(KNOWN, second.reason)
        self.assertEqual(second.earlier, first.name)

    def test_an_older_intake_read_again_names_a_newer_one(self):
        number = self.unique("R")
        older = self.intake_of(number=number)
        intake.close(older.name, "Example reason")
        newer = self.intake_of(number=number, prepaid="1.00")
        self.assertEqual(newer.reason, NO_DRAFT_YET)
        with patch("frappe.enqueue"):
            intake.read_again(older.name)
        older = self.read(older)
        self.assertIn(KNOWN, older.reason)
        self.assertEqual(older.earlier, newer.name)
        newer.reload()
        newer.save()
        self.assertEqual(newer.reason, NO_DRAFT_YET)

    def test_an_earlier_intake_named_can_be_deleted(self):
        number = self.unique("R")
        first = self.intake_of(number=number)
        doc = self.intake_of(number=number, prepaid="1.00")
        self.assertEqual(doc.earlier, first.name)
        frappe.delete_doc(DOCTYPE, first.name)
        intake.close(doc.name, "Example reason")
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "status"), "Closed")

    def test_numbers_differing_in_case_are_not_the_same(self):
        number = self.unique("R-1a")
        self.intake_of(number=number)
        doc = self.intake_of(number=number.upper(), prepaid="1.00")
        self.assertEqual(doc.reason, NO_DRAFT_YET)

    def test_another_suppliers_number_is_not_known(self):
        number = self.unique("R")
        self.intake_of(number=number)
        other = self.unique("Example Werkstatt")
        self.supplier(other, OTHER_VAT)
        doc = self.intake_of(number=number, seller=other, seller_vat=OTHER_VAT)
        self.assertEqual(doc.reason, NO_DRAFT_YET)

    def test_a_purchase_invoice_with_the_number_makes_it_known(self):
        number = self.unique("R")
        supplier = frappe.db.get_value("Supplier", {"supplier_name": SELLER})
        invoice = self.purchase_invoice(supplier, number)
        doc = self.intake_of(number=number)
        self.assertIn(KNOWN, doc.reason)
        self.assertEqual((doc.earlier_doctype, doc.earlier), ("Purchase Invoice", invoice.name))
        invoice.db_set("docstatus", 2)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertEqual(self.read(doc).reason, NO_DRAFT_YET)

    def test_a_purchase_invoice_saved_with_markup_in_its_number_makes_it_known(self):
        # As a draft made before the app wrote `&lt;` for a tag's start (REQ-003-PRS-NF004).
        number = self.unique("R<B")
        supplier = frappe.db.get_value("Supplier", {"supplier_name": SELLER})
        invoice = self.purchase_invoice(supplier, number)
        self.assertEqual(invoice.bill_no, number)
        doc = self.intake_of(number=escape(number))
        self.assertEqual((doc.earlier_doctype, doc.earlier), ("Purchase Invoice", invoice.name))

    def test_a_number_is_known_once_the_operator_chooses_the_supplier(self):
        number, seller = self.unique("R"), self.unique("Anders")
        supplier = self.supplier(self.unique("Example Werkstatt"))
        first = self.intake_of(number=number, seller=seller, seller_vat=None)
        first.supplier = supplier
        first.save()
        self.assertEqual(first.reason, NO_DRAFT_YET)
        doc = self.intake_of(number=number, seller=seller, seller_vat=None, prepaid="1.00")
        doc.supplier = supplier
        doc.save()
        self.assertIn(KNOWN, doc.reason)
        self.assertEqual(doc.earlier, first.name)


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


class TestDraft(DraftTestCase):
    def deadlocks(self) -> ExitStack:
        """The database ending the transaction for a deadlock, its savepoints too, while a draft is
        made: a commit is a savepoint here, and a rollback of the whole transaction goes back to
        it."""
        rollback = frappe.db.rollback

        def roll_back(save_point=None, **kwargs):
            if save_point == "haflinger_intake_draft_step":
                raise frappe.QueryDeadlockError("Example")
            return rollback(save_point=save_point or "committed")

        stack = ExitStack()
        stack.enter_context(
            patch.object(frappe.db, "commit", lambda: frappe.db.savepoint("committed"))
        )
        stack.enter_context(patch.object(frappe.db, "rollback", roll_back))
        stack.enter_context(patch("frappe.log_error"))
        return stack

    def by_number(self, number: str):
        return frappe.get_doc(DOCTYPE, {"invoice_number": number})

    def test_a_deadlock_in_the_draft_step_keeps_the_reading(self):
        keep = kept.keep
        written: list[str] = []

        def keep_then_deadlock(*args, **kwargs):
            written.append(keep(*args, **kwargs).get_full_path())
            raise frappe.QueryDeadlockError("Example")

        doc = self.received(("rechnung.xml", ubl_invoice(number=self.unique("R"))))
        with self.deadlocks(), patch.object(kept, "keep", side_effect=keep_then_deadlock):
            intake.read(doc.name)
        doc.reload()
        self.assertEqual(doc.status, "Waiting")
        self.assertTrue(doc.read_values)
        self.assertIn("Error Log", doc.draft_reason)
        self.assertIsNone(doc.reading_started)
        (path,) = written
        self.assertFalse(os.path.exists(path))

    def test_a_deadlock_in_one_draft_keeps_the_others(self):
        first, second = self.unique("R"), self.unique("R")
        doc = self.received(
            ("eins.xml", ubl_invoice(number=first)), ("zwei.xml", ubl_invoice(number=second))
        )
        make_draft = intake_draft.make_draft

        def second_deadlocks(each, **kwargs):
            if each.invoice_number == second:
                raise frappe.QueryDeadlockError("Example")
            make_draft(each, **kwargs)

        with self.deadlocks(), patch.object(intake_job, "make_draft", second_deadlocks):
            intake.read(doc.name)
        self.assertEqual(self.by_number(first).status, DRAFT_MADE)
        self.assertTrue(frappe.db.exists(PURCHASE_INVOICE, self.by_number(first).purchase_invoice))
        self.assertIn("Error Log", self.by_number(second).draft_reason)

    def test_the_jobs_time_ending_in_one_draft_leaves_the_others_waiting(self):
        numbers = self.unique("R"), self.unique("R")
        doc = self.received(
            ("eins.xml", ubl_invoice(number=numbers[0])),
            ("zwei.xml", ubl_invoice(number=numbers[1])),
        )
        tried = []

        def time_up(each, **kwargs):
            tried.append(each.invoice_number)
            raise JobTimeoutException("Example")

        with (
            patch.object(intake_job, "make_draft", side_effect=time_up),
            patch("frappe.log_error"),
            self.assertRaises(JobTimeoutException),
        ):
            self.read(doc)
        # The first's draft was tried; the second's wasn't, and says why.
        (first,) = tried
        second = next(number for number in numbers if number != first)
        self.assertIn("Error Log", self.by_number(first).draft_reason)
        self.assertIn("time was up", self.by_number(second).draft_reason)
        for number in numbers:
            each = self.by_number(number)
            self.assertEqual(each.status, "Waiting")
            self.assertIsNone(each.reading_started)

    def test_the_intake_is_being_read_while_its_draft_is_made(self):
        doc = self.received(("rechnung.xml", ubl_invoice(number=self.unique("R"))))
        make_draft = intake_draft.make_draft
        refused = []

        def try_then_make(each, **kwargs):
            for action in (intake.close, intake.read_again, intake.create_draft):
                with self.assertRaises(frappe.ValidationError):
                    action(each.name)
                refused.append(action.__name__)
            # Nor does the form offer or name a step meanwhile.
            self.assertEqual(self.offered(each), set())
            self.assertIn("being read", self.next_step(each))
            make_draft(each, **kwargs)

        with patch.object(intake_job, "make_draft", try_then_make), patch("frappe.enqueue"):
            doc = self.read(doc)
        self.assertEqual(refused, ["close", "read_again", "create_draft"])
        self.assertEqual(doc.status, DRAFT_MADE)
        self.assertIsNone(doc.reading_started)

    def test_files_stored_before_get_a_hash_of_their_own(self):
        drafts = [self.draft(self.intake_of(number=self.unique("R"))) for _ in range(2)]
        rows = [draft.get(kept.TABLE)[0] for draft in drafts]
        # As version 0.1.0 kept them: the hash is the SHA-256 alone.
        for row in rows:
            frappe.db.set_value("File", row.file, "content_hash", row.sha256)
        # A File that points at the second's file on disk as well, as Frappe's copy does.
        shared = frappe.get_doc(
            {
                "doctype": "File",
                "file_url": frappe.db.get_value("File", rows[1].file, "file_url"),
                "is_private": 1,
                "content_hash": "Example",
            }
        )
        shared.flags.copy_from_existing_file = True
        shared.insert(ignore_permissions=True)
        # As version 0.1.0 stored an intake's received and held files: as Frappe does, on the
        # file on disk of an e-mail's attachment of the same bytes, with its MD5.
        invoice = ubl_invoice(
            number=self.unique("R"), held=(("zeiten.csv", "text/csv", b"Example times"),)
        )
        doc = self.read(self.received(("rechnung.xml", invoice)))
        stored = [doc.files[0].file, doc.held_files[0].file]
        attachments = []
        for name in stored:
            file = frappe.get_doc("File", name)
            content = file.get_content(encodings=())
            attachment = frappe.get_doc(
                {"doctype": "File", "file_name": file.file_name, "is_private": 1}
            )
            attachment.content = content
            attachment.insert(ignore_permissions=True)
            os.remove(file.get_full_path())
            frappe.db.set_value(
                "File",
                name,
                {"file_url": attachment.file_url, "content_hash": attachment.content_hash},
                update_modified=False,
            )
            attachments.append((attachment, content))
        # As `bench migrate` runs the patch.
        frappe.get_attr("haflinger_saddle.patches.own_file_hashes.execute")()
        hashes = [frappe.db.get_value("File", row.file, "content_hash") for row in rows]
        self.assertEqual(hashes, [f"{row.sha256}-{row.file}" for row in rows])
        moved = frappe.db.get_value("File", rows[1].file, "file_url")
        self.assertNotEqual(moved, shared.file_url)
        # The row links to the kept e-invoice's own file.
        self.assertEqual(frappe.db.get_value(kept.ROW, rows[1].name, "file_url"), moved)
        self.assertEqual(
            frappe.get_doc("File", rows[1].file).get_content(encodings=()),
            shared.get_content(encodings=()),
        )
        for name, (attachment, content) in zip(stored, attachments, strict=True):
            file = frappe.get_doc("File", name)
            self.assertEqual(file.content_hash, f"{kept.sha256(content)}-{name}")
            self.assertNotEqual(file.file_url, attachment.file_url)
            # The attachment's file leaves the disk with it, the intake's stays.
            attachment._delete_file_on_disk()
            self.assertEqual(file.get_content(encodings=()), content)
            # Another File of those bytes is stored and attached as any other.
            note = frappe.get_doc({"doctype": "Note", "title": self.unique("Example")}).insert()
            frappe.get_doc(
                {
                    "doctype": "File",
                    "file_name": "anhang.bin",
                    "attached_to_doctype": "Note",
                    "attached_to_name": note.name,
                    "is_private": 1,
                    "content": content,
                }
            ).insert()

    def test_a_file_the_upgrade_can_not_copy_stays_as_it_was(self):
        drafts = [self.draft(self.intake_of(number=self.unique("R"))) for _ in range(2)]
        rows = sorted((draft.get(kept.TABLE)[0] for draft in drafts), key=lambda row: row.file)
        for row in rows:
            # As version 0.1.0 kept it, beside a File on the same file on disk.
            frappe.db.set_value("File", row.file, "content_hash", row.sha256)
            shared = frappe.get_doc(
                {
                    "doctype": "File",
                    "file_url": frappe.db.get_value("File", row.file, "file_url"),
                    "is_private": 1,
                    "content_hash": "Example",
                }
            )
            shared.flags.copy_from_existing_file = True
            shared.insert(ignore_permissions=True)
        write = File.write_file

        def refuse_first(file):
            # As Frappe's check of a PDF refuses one it once took.
            if file.name == rows[0].file:
                raise frappe.ValidationError("Example")
            return write(file)

        with (
            patch.object(File, "write_file", autospec=True, side_effect=refuse_first),
            patch("frappe.log_error") as log_error,
        ):
            frappe.get_attr("haflinger_saddle.patches.own_file_hashes.execute")()
        log_error.assert_called_once()
        hashes = [frappe.db.get_value("File", row.file, "content_hash") for row in rows]
        self.assertEqual(hashes, [rows[0].sha256, f"{rows[1].sha256}-{rows[1].file}"])

    def test_a_file_is_checked_without_the_files_of_its_bytes(self):
        # A logo in every e-mail's signature: thousands of Files of the same bytes.
        file = frappe.get_doc(
            {"doctype": "File", "file_name": "logo.png", "content_hash": "0" * 32}
        )
        with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
            intake.refuse_file_moving(file)
        self.assertEqual(sql.call_count, 0)

    def test_a_file_is_checked_without_the_files_of_its_url(self):
        # A logo in every e-mail's signature: thousands of Files on one file on disk.
        file = frappe.get_doc(
            {"doctype": "File", "file_url": "/private/files/logo.png", "content_hash": "0" * 32}
        )
        file.name = "Example"
        with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
            intake.own_file(file)
        # One query of Files, for a few of the URL, as a file the app holds is the only one of
        # its file on disk; Frappe looks up the table's columns once.
        (query,) = [str(call.args[0]) for call in sql.call_args_list if "tabFile" in call.args[0]]
        self.assertIn("limit 3", query.lower())

    def test_no_other_file_takes_a_held_files_file_on_disk(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        doc = frappe.get_doc(DOCTYPE, {"purchase_invoice": draft.name})
        (row,) = draft.get(kept.TABLE)
        for held in (doc.files[0].file, row.file):
            other = frappe.get_doc(
                {
                    "doctype": "File",
                    "file_name": "notiz.txt",
                    "content": b"Example",
                    "is_private": 1,
                }
            ).insert()
            url = frappe.db.get_value("File", held, "file_url")
            # Also as Frappe would write it otherwise.
            for taken in (url, url.replace("/files/", "/files/./")):
                with self.subTest(taken=taken):
                    other = frappe.get_doc("File", other.name)
                    other.file_url = taken
                    with self.assertRaisesRegex(frappe.ValidationError, "file on disk"):
                        other.save()
                    # Not the held file's, which a rollback of the File would delete.
                    self.assertNotEqual(other.file_url, url)

    def test_the_upgrade_gives_a_file_sharing_a_held_one_its_own(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        (row,) = draft.get(kept.TABLE)
        kept_file = frappe.get_doc("File", row.file)
        content = kept_file.get_content(encodings=())
        # As an earlier version left the second e-mail's copy: on the kept e-invoice's file.
        copy = frappe.get_doc(
            {"doctype": "File", "file_name": "copy.xml", "content": content, "is_private": 1}
        ).insert()
        # Marked public, as Frappe's older Files may be on a private file on disk.
        frappe.db.set_value("File", copy.name, {"file_url": kept_file.file_url, "is_private": 0})
        # As `bench migrate` runs the patch.
        frappe.get_attr("haflinger_saddle.patches.unshared_files.execute")()
        copy = frappe.get_doc("File", copy.name)
        self.assertNotEqual(copy.file_url, kept_file.file_url)
        self.assertTrue(copy.file_url.startswith("/private/files/"), copy.file_url)
        self.assertEqual(copy.get_content(encodings=()), content)
        frappe.delete_doc("File", copy.name)
        copy._delete_file_on_disk()
        self.assertEqual(frappe.get_doc("File", row.file).get_content(encodings=()), content)

    def test_a_drafts_kept_file_goes_from_disk_with_the_draft(self):
        # The intake keeps the same bytes; Frappe keeps a file on disk that another record's
        # hash names.
        draft = self.draft(self.intake_of(number=self.unique("R")))
        (row,) = draft.get(kept.TABLE)
        file = frappe.get_doc("File", row.file)
        frappe.delete_doc(PURCHASE_INVOICE, draft.name)
        # What Frappe does once the deletion is committed, which a test never is.
        file._delete_file_on_disk()
        self.assertFalse(os.path.exists(file.get_full_path()))

    def test_the_jobs_time_ending_in_the_draft_step_keeps_the_reading(self):
        keep = kept.keep
        written: list[str] = []

        def keep_then_time_up(doc, *args, **kwargs):
            file = keep(doc, *args, **kwargs)
            written.append(file.get_full_path())
            # Before the file has a hash of its own: the intake's file has the same bytes.
            file.content_hash = frappe.db.get_value("File", intake_file, "content_hash")
            raise JobTimeoutException("Example")

        doc = self.received(("rechnung.xml", ubl_invoice(number=self.unique("R"))))
        intake_file = doc.files[0].file
        with (
            patch.object(kept, "keep", side_effect=keep_then_time_up),
            patch("frappe.log_error"),
            self.assertRaises(JobTimeoutException),
        ):
            # The job ends, once what it read and the reason are kept.
            self.read(doc)
        doc.reload()
        self.assertEqual(doc.status, "Waiting")
        self.assertTrue(doc.read_values)
        self.assertFalse(doc.purchase_invoice)
        (path,) = written
        self.assertFalse(os.path.exists(path))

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

    def test_payment_terms_give_the_payment_schedule(self):
        half = Decimal("150.00")
        terms = (
            term("Erste Hälfte", date(2099, 1, 15), half),
            term("Zweite Hälfte", date(2099, 2, 15), half),
        )
        _, draft = self.drafted_with(payment_schedule=terms)
        rows = [
            (str(row.due_date), row.payment_amount, row.description, row.discount)
            for row in draft.payment_schedule
        ]
        self.assertEqual(
            rows,
            [
                ("2099-01-15", 150, "Erste Hälfte", 0),
                ("2099-02-15", 150, "Zweite Hälfte", 0),
            ],
        )
        self.assertEqual(str(draft.due_date), "2099-02-15")

    def test_payment_terms_that_dont_add_up_leave_erpnexts_schedule(self):
        terms = (
            term(None, date(2099, 1, 15), Decimal("100.00")),
            term(None, date(2099, 2, 15), Decimal("100.00")),
        )
        doc, draft = self.drafted_with(payment_schedule=terms)
        self.assertEqual(len(draft.payment_schedule), 1)
        self.assertIn("BT-X-275", doc.draft_warnings)

    def test_a_schedule_erpnext_refuses_leaves_erpnexts_own(self):
        # The terms add up to the e-invoice's 357.00, the draft without VAT to 300.00.
        half = Decimal("178.50")
        totals = dataclasses.replace(
            purchase_invoice.invoice_of_read(
                json.loads(self.read(self.received(("r.xml", ubl_invoice()))).read_values)
            ).totals
        )
        doc, draft = self.drafted_with(
            payment_schedule=(
                term(None, date(2099, 1, 15), half),
                term(None, date(2099, 2, 15), half),
            ),
            totals=totals,
        )
        self.assertEqual(doc.status, DRAFT_MADE)
        self.assertEqual(len(draft.payment_schedule), 1)
        self.assertIn("payment schedule", doc.draft_warnings)

    def test_a_schedule_a_cent_off_leaves_erpnexts_own(self):
        # ERPNext lets rows 0.10 off its grand total through; the draft totals 300.00.
        totals = dataclasses.replace(
            purchase_invoice.invoice_of_read(
                json.loads(self.read(self.received(("r.xml", ubl_invoice()))).read_values)
            ).totals,
            vat_total=Decimal("0.00"),
            total_with_vat=Decimal("300.01"),
            amount_due=Decimal("300.01"),
        )
        terms = (
            term(None, date(2099, 1, 15), Decimal("150.00")),
            term(None, date(2099, 2, 15), Decimal("150.01")),
        )
        doc, draft = self.drafted_with(payment_schedule=terms, totals=totals)
        self.assertEqual([row.payment_amount for row in draft.payment_schedule], [300])
        self.assertIn("payment schedule", doc.draft_warnings)

    def test_orders_delivery_notes_and_logistics_charges_reach_the_draft(self):
        model = purchase_invoice.invoice_of_read(
            json.loads(self.read(self.received(("r.xml", ubl_invoice()))).read_values)
        )
        noted = dataclasses.replace(
            model.lines[0],
            delivery_note=DeliveryNote(reference="LS-17", line_id=None, date=date(2026, 10, 30)),
        )
        freight = LogisticsCharge(
            description="Fracht",
            amount=Decimal("10.00"),
            vat_category_code="S",
            vat_rate=Decimal("19"),
        )
        # The totals with the freight, as an EXTENDED invoice states them, at 19 %, which the
        # templates linked to its category give the draft too.
        without_code_lists()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos")]})
        links = {"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19)]}
        make_list(codes.VAT_CATEGORIES, "2026-12-01", links)
        totals = dataclasses.replace(
            model.totals,
            total_without_vat=Decimal("310.00"),
            vat_total=Decimal("58.90"),
            total_with_vat=Decimal("368.90"),
            amount_due=Decimal("368.90"),
        )
        _, draft = self.drafted_with(
            purchase_order_reference="PO-4711",
            purchase_order_date=date(2026, 10, 1),
            sales_order_reference="AB-9",
            lines=(noted,),
            logistics_charges=(freight,),
            totals=totals,
        )
        # ERPNext's own first, which its ledger entries take.
        self.assertTrue(draft.remarks.startswith("Against Supplier Invoice"), draft.remarks)
        for named in ("PO-4711", "2026-10-01", "AB-9"):
            self.assertIn(named, draft.remarks)
        self.assertEqual(
            (
                draft.items[0].haflinger_delivery_note,
                str(draft.items[0].haflinger_delivery_note_date),
            ),
            ("LS-17", "2026-10-30"),
        )
        freight_line = draft.items[-1]
        self.assertEqual(
            (freight_line.item_name, freight_line.rate, freight_line.item_tax_template),
            ("Fracht", 10, VAT_19),
        )
        self.assertEqual((draft.net_total, draft.grand_total), (310, 368.9))
        # The totals check finds nothing that differs (REQ-003-PRS-F021).
        self.assertNotIn("BT-109", self.notes(draft))

    def test_a_corrected_invoice_names_what_it_corrects(self):
        doc = self.intake_of(number=self.unique("R"), type_code="384", corrects="R-1")
        self.assertEqual(doc.status, "Waiting")
        for named in ("384", "R-1", "Create draft"):
            self.assertIn(named, doc.reason)
        draft = self.draft(self.create_draft(doc))
        self.assertIn("R-1", draft.remarks)

    def test_create_draft_names_the_type_code_first(self):
        doc = self.intake_of(
            number=self.unique("R"),
            seller=self.unique("Anders"),
            seller_vat=None,
            iban=OTHER_IBAN,
            type_code="384",
            corrects="R-1",
        )
        doc.supplier = self.seller()
        doc.save()
        self.assertEqual(doc.reason, NO_DRAFT_YET)
        # Named at the first Create draft, also once a draft made after it is deleted.
        for _turn in range(2):
            doc = self.create_draft(doc)
            self.assertEqual(doc.status, "Waiting")
            for named in ("384", "R-1"):
                self.assertIn(named, doc.reason)
            self.assertIn("type code", self.next_step(doc))
            draft = self.draft(self.create_draft(doc))
            self.assertFalse(draft.is_return)
            frappe.delete_doc(PURCHASE_INVOICE, draft.name)
            doc.reload()
        # Before the step for the files that differ, which Create draft went to already.
        doc = self.create_draft(doc)
        doc.db_set("differ", 1)
        self.assertIn("type code", self.next_step(doc))

    def test_the_tax_id_is_offered_also_once_the_draft_is_made(self):
        # A supplier found by name with no tax ID: nothing to wait for, so the draft is made.
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller)
        doc = self.intake_of(
            number=self.unique("R"), seller=seller, seller_vat=THIRD_VAT, iban=OTHER_IBAN
        )
        self.draft(doc)
        shown = frappe.get_doc(DOCTYPE, doc.name)
        shown.run_method("onload")
        self.assertEqual(shown.get_onload().get("tax_id_offer"), THIRD_VAT)
        intake.record_tax_id(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", name, "tax_id"), THIRD_VAT)

    def test_no_tax_id_is_offered_for_another_supplier_or_a_closed_intake(self):
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller)
        doc = self.intake_of(
            number=self.unique("R"), seller=seller, seller_vat=THIRD_VAT, iban=OTHER_IBAN
        )
        draft = self.draft(doc)
        # The operator moved the draft to another supplier: the e-invoice isn't that one's.
        other = self.supplier(self.unique("Example Andere"))
        frappe.db.set_value(PURCHASE_INVOICE, draft.name, "supplier", other)
        self.assertIsNone(intake.tax_id_offer(doc))
        with self.assertRaises(frappe.ValidationError):
            intake.record_tax_id(doc.name)
        frappe.db.set_value(PURCHASE_INVOICE, draft.name, "supplier", name)
        self.assertEqual(intake.tax_id_offer(doc), THIRD_VAT)
        # Rejected: the draft deleted and the intake closed.
        frappe.delete_doc(PURCHASE_INVOICE, draft.name)
        doc.reload()
        self.assertIsNone(intake.tax_id_offer(doc))
        intake.close(doc.name, "Example reason")
        doc.reload()
        self.assertEqual(doc.status, "Closed")
        self.assertIsNone(intake.tax_id_offer(doc))
        self.assertIsNone(frappe.db.get_value("Supplier", name, "tax_id"))

    def test_no_tax_id_is_offered_for_a_cancelled_draft_or_that_another_supplier_holds(self):
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller)
        doc = self.intake_of(
            number=self.unique("R"), seller=seller, seller_vat=THIRD_VAT, iban=OTHER_IBAN
        )
        draft = self.draft(doc)
        draft.submit()
        self.assertEqual(intake.tax_id_offer(doc), THIRD_VAT)
        draft.cancel()
        self.assertIsNone(intake.tax_id_offer(doc))
        # Its amendment names the supplier again.
        amended = frappe.copy_doc(draft)
        amended.docstatus, amended.amended_from = 0, draft.name
        amended.insert()
        self.assertEqual(intake.tax_id_offer(doc), THIRD_VAT)
        # A supplier created since holds it: a second one would make both wait.
        self.supplier(self.unique("Example Werkstatt GmbH"), "DE 555 666 772")
        self.assertIsNone(intake.tax_id_offer(doc))
        with self.assertRaises(frappe.ValidationError):
            intake.record_tax_id(doc.name)
        self.assertIsNone(frappe.db.get_value("Supplier", name, "tax_id"))

    def test_a_line_without_an_item_is_noted(self):
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"))
        self.assertFalse(self.draft(doc).items[0].item_code)
        account = frappe.get_cached_value("Company", COMPANY, "default_expense_account")
        for named in ("line 1", account):
            self.assertIn(named, doc.draft_warnings)

    def test_the_sites_rounding_decides_the_draft_rate(self):
        # 0.5 at 85.25 is 42.625, which Banker's Rounding rounds to 42.62: the rate from 42.63.
        set_for_the_test(self, "System Settings", "rounding_method", "Banker's Rounding")
        invoice = {"quantity": "0.5", "unit_code": "HUR", "price": "85.25", "line_amount": "42.63"}
        draft = self.draft(self.intake_of(number=self.unique("R"), **invoice))
        self.assertEqual((draft.items[0].rate, draft.items[0].amount), (85.26, 42.63))

    def test_a_line_erpnext_computes_otherwise_is_noted(self):
        # 0.7 at 10.45 is 7.315, which ERPNext's floats round to 7.31 with Commercial Rounding.
        set_for_the_test(self, "System Settings", "rounding_method", "Commercial Rounding")
        invoice = {"quantity": "0.7", "unit_code": "HUR", "price": "10.45", "line_amount": "7.32"}
        doc = self.intake_of(number=self.unique("R"), **invoice)
        row = self.draft(doc).items[0]
        self.assertEqual((row.rate, row.amount), (10.45, 7.31))
        for named in ("line 1", "7.31", "7.32", "BT-131"):
            self.assertIn(named, doc.draft_warnings)
        # A line ERPNext computes as the e-invoice states it gives no such note.
        doc = self.intake_of(number=self.unique("R"))
        self.assertEqual(self.draft(doc).items[0].amount, 300)
        self.assertNotIn("BT-131", doc.draft_warnings or "")

    def test_a_line_of_text_is_left_out_with_a_note(self):
        text = b"""
  <cac:InvoiceLine>
    <cbc:ID>2</cbc:ID>
    <cbc:InvoicedQuantity unitCode="H87">0</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">0.00</cbc:LineExtensionAmount>
    <cac:Item>
      <cbc:Name>Lieferung frei Haus</cbc:Name>
      <cac:ClassifiedTaxCategory>
        <cbc:ID>S</cbc:ID>
        <cbc:Percent>19</cbc:Percent>
        <cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme>
      </cac:ClassifiedTaxCategory>
    </cac:Item>
    <cac:Price><cbc:PriceAmount currencyID="EUR">0.00</cbc:PriceAmount></cac:Price>
  </cac:InvoiceLine>"""
        xml = ubl_invoice(number=self.unique("R"))
        xml = xml.replace(b"</cac:InvoiceLine>", b"</cac:InvoiceLine>" + text, 1)
        doc = self.intake_of_bytes(xml)
        self.assertEqual([row.item_name for row in self.draft(doc).items], ["Sattelpflege"])
        self.assertIn("Lieferung frei Haus", doc.draft_warnings)

    def test_a_long_list_of_lines_left_out_is_named_in_part(self):
        names = tuple(f"Lieferschein {number}" for number in range(1, 8))
        (note,) = intake_draft.left_out_notes(names)
        self.assertIn("Lieferschein 5", note)
        self.assertNotIn("Lieferschein 6", note)
        self.assertIn("2 further", note)
        self.assertEqual(intake_draft.left_out_notes(()), [])

    def test_a_unit_the_item_has_no_conversion_for_is_noted(self):
        code = item(self.unique("Example Beratung"), "Nos")
        invoice = {"part_no": self.unique("SP"), "buyer_item_id": code, "unit_code": "HUR"}
        doc = self.intake_of(number=self.unique("R"), **invoice)
        (line,) = self.draft(doc).items
        self.assertEqual((line.item_code, line.uom, line.conversion_factor), (code, "Hour", 1))
        for named in ("line 1", "Hour", "Nos"):
            self.assertIn(named, doc.draft_warnings or "")
        own = frappe.get_doc("Item", code)
        own.append("uoms", {"uom": "Hour", "conversion_factor": 8})
        own.save()
        doc = self.intake_of(number=self.unique("R"), **invoice)
        self.assertEqual(self.draft(doc).items[0].conversion_factor, 8)
        self.assertNotIn("Hour", doc.draft_warnings or "")

    def test_the_drafts_notes_show_at_its_top(self):
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"))
        doc.db_set("warnings", "Example &lt;b&gt;warning&lt;/b&gt; Kabel&notes &amp;amp;")
        draft = self.draft(doc)
        shown = self.notes(draft)
        self.assertIn("line 1 has no item", shown)
        # As text, which the form escapes, and as stated.
        self.assertIn("Example <b>warning</b> Kabel&notes &amp;amp;", shown)
        draft.submit()
        for each in (draft, self.amendment(draft)):
            shown = self.notes(each)
            self.assertNotIn("line 1 has no item", shown)
            self.assertNotIn("Example", shown)

    def amendment(self, draft):
        """The amendment of the submitted draft, cancelled."""
        draft = frappe.get_doc(PURCHASE_INVOICE, draft.name)
        draft.cancel()
        amended = frappe.copy_doc(draft)
        amended.docstatus = 0
        amended.amended_from = draft.name
        return amended.insert()

    def test_draft(self):
        xml = ubl_invoice(number=self.unique("R"), due_date="2099-01-31")
        doc = self.intake_of_bytes(xml)
        draft = self.draft(doc)
        supplier = frappe.db.get_value("Supplier", {"supplier_name": SELLER})
        self.assertEqual(
            (draft.company, draft.supplier, draft.bill_no, str(draft.bill_date)),
            (COMPANY, supplier, doc.invoice_number, "2026-11-02"),
        )
        self.assertEqual(
            (str(draft.due_date), draft.currency, draft.is_return, draft.docstatus),
            ("2099-01-31", "EUR", 0, 0),
        )
        (row,) = draft.items
        account = frappe.get_cached_value("Company", COMPANY, "default_expense_account")
        self.assertEqual(
            (row.item_code, row.item_name, row.description, row.qty, row.uom, row.rate),
            (None, "Sattelpflege", "Sattelpflege", 3, "Nos", 100),
        )
        self.assertEqual((row.expense_account, row.haflinger_supplier_part_no), (account, "SP-1"))
        (kept,) = draft.haflinger_kept_e_invoices
        self.assertEqual(frappe.get_doc("File", kept.file).get_content(encodings=()), xml)
        self.assertIn(draft.name, intake.draft_html(doc))

    def test_text_as_text(self):
        number = '"<img src=x onerror=alert(1)>"'
        xml = ubl_invoice(number=escape(number)).replace(
            b"<cbc:Name>Sattelpflege</cbc:Name>",
            b"<cbc:Name>Kabel &lt;b&gt;rot&lt;/b&gt;</cbc:Name>",
        )
        draft = self.draft(self.intake_of_bytes(xml))
        self.assertEqual(draft.bill_no, '"&lt;img src=x onerror=alert(1)>"')
        self.assertEqual(draft.items[0].item_name, "Kabel &lt;b>rot&lt;/b>")

    def test_an_e_invoice_received_under_a_name_frappe_would_show_is_kept_with_bin_added(self):
        xml = ubl_invoice(number=self.unique("R"))
        draft = self.draft(self.read(self.received(("invoice.rdf", xml))))
        (row,) = draft.haflinger_kept_e_invoices
        file = frappe.get_doc("File", row.file)
        # Frappe adds to the name of a copy of a file before its extension.
        self.assertTrue(file.file_name.endswith(".bin"), file.file_name)
        self.assertEqual(file.get_content(encodings=()), xml)

    def test_a_less_than_sign_that_starts_no_tag_stays(self):
        xml = ubl_invoice(number=self.unique("R")).replace(
            b"<cbc:Name>Sattelpflege</cbc:Name>", b"<cbc:Name>Kabel &lt; 2 m</cbc:Name>"
        )
        draft = self.draft(self.intake_of_bytes(xml))
        self.assertEqual(draft.items[0].item_name, "Kabel < 2 m")

    def test_a_due_date_erpnext_refuses_gives_erpnexts_with_a_warning(self):
        doc = self.intake_of(number=self.unique("R"), due_date="2020-01-31")
        draft = self.draft(doc)
        self.assertNotEqual(str(draft.due_date), "2020-01-31")
        self.assertIn("BT-9", doc.draft_warnings)

    def test_a_line_without_an_item_takes_a_part_of_its_unit(self):
        # Its unit is its stock unit, which "Nos", whole numbers only, would refuse.
        doc = self.intake_of(
            number=self.unique("R"), quantity="1.5", unit_code="HUR", line_amount="150.00"
        )
        (line,) = self.draft(doc).items
        self.assertEqual(
            (line.item_code, line.qty, line.uom, line.stock_uom, line.conversion_factor),
            (None, 1.5, "Hour", "Hour", 1),
        )

    def test_a_charge_gives_a_line_in_the_default_stock_uom(self):
        doc = self.intake_of(number=self.unique("R"), charge=("Fracht", "12.50"))
        _, freight = self.draft(doc).items
        stock_uom = frappe.db.get_single_value("Stock Settings", "stock_uom")
        account = frappe.get_cached_value("Company", COMPANY, "default_expense_account")
        self.assertEqual(
            (freight.item_name, freight.qty, freight.rate, freight.uom, freight.expense_account),
            ("Fracht", 1, 12.5, stock_uom, account),
        )
        self.assertEqual((freight.stock_uom, freight.conversion_factor), (stock_uom, 1))

    def test_a_credit_note_gives_a_return_naming_what_it_corrects(self):
        doc = self.intake_of(number=self.unique("G"), type_code="381", corrects="RE-1001")
        draft = self.draft(doc)
        self.assertEqual((draft.is_return, draft.return_against, draft.items[0].qty), (1, None, -3))
        self.assertIn("RE-1001", draft.remarks)

    def test_a_rate_that_had_to_be_rounded_is_reported(self):
        doc = self.intake_of(number=self.unique("R"), price="3.33", line_amount="10.00")
        self.assertEqual(self.draft(doc).items[0].rate, 3.33)
        self.assertIn("BT-131", doc.draft_warnings)

    def test_another_type_code_waits_and_the_operator_makes_the_draft(self):
        doc = self.intake_of(number=self.unique("R"), type_code="389")
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("389", doc.reason)
        self.assertFalse(self.draft(self.create_draft(doc)).is_return)

    def test_a_unit_several_units_carry_waits_for_the_operators_pick(self):
        if not frappe.db.exists("UOM", "Stk"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "Stk"}).insert()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos"), ("UOM", "Stk")]})
        doc = self.intake_of(number=self.unique("R"))
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("H87", doc.reason)
        (unit,) = doc.units
        self.assertEqual((unit.unit_code, unit.uom), ("H87", None))
        unit.uom = "Stk"
        doc.save()
        self.assertEqual(self.next_step(doc), "The units are picked: click Create draft.")
        self.assertEqual(self.draft(self.create_draft(doc)).items[0].uom, "Stk")

    def test_the_unit_to_pick_is_named(self):
        if not frappe.db.exists("UOM", "Stk"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "Stk"}).insert()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos"), ("UOM", "Stk")]})
        doc = self.intake_of(number=self.unique("R"))
        self.assertIn("H87 (Name of H87): Nos, Stk", doc.reason)
        (unit,) = doc.units
        self.assertEqual((unit.unit_code, unit.unit_name), ("H87", "Name of H87"))
        meta = frappe.get_meta("E-Invoice Intake Unit")
        self.assertTrue(meta.get_field("unit_name").in_list_view)
        # Room for a long name, its markup escaped.
        self.assertEqual(meta.get_field("unit_name").fieldtype, "Small Text")
        # A row from before the name was shown gets it when the unit step runs again.
        unit.db_set("unit_name", None)
        doc = self.create_draft(frappe.get_doc(DOCTYPE, doc.name))
        self.assertEqual(doc.units[0].unit_name, "Name of H87")

    def test_a_known_number_waits_and_the_operator_makes_the_draft(self):
        number = self.unique("R")
        first = self.intake_of(number=number)
        self.draft(first)
        doc = self.intake_of(number=number, prepaid="1.00")
        self.assertIn(KNOWN, doc.reason)
        self.draft(self.create_draft(doc))

    def test_a_supplier_created_from_the_intake_lets_it_make_the_draft(self):
        doc = self.intake_of(
            number=self.unique("R"), seller=self.unique("Example Werkstatt"), seller_vat=OTHER_VAT
        )
        self.assertEqual(doc.status, "Waiting")
        intake.create_supplier(doc.name)
        self.draft(self.create_draft(doc))

    def test_a_failed_intake_read_again_with_its_cause_gone_makes_the_draft(self):
        doc = self.received(("rechnung.xml", ubl_invoice(number=self.unique("R"))))
        with patch.object(intake_job, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual(doc.status, "Failed")
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.draft(self.read(doc))

    def test_a_draft_deleted_returns_its_intake_to_waiting(self):
        doc = self.intake_of(number=self.unique("R"))
        frappe.delete_doc(PURCHASE_INVOICE, self.draft(doc).name)
        doc.reload()
        self.assertEqual((doc.status, doc.purchase_invoice, doc.earlier), ("Waiting", None, None))
        # Not a known invoice number of the draft deleted.
        self.assertEqual(doc.reason, "draft deleted")
        self.draft(self.create_draft(doc))

    def test_intakes_and_their_drafts_keep_their_names(self):
        doc = self.intake_of(number=self.unique("R"))
        draft = self.draft(doc)
        # As Frappe's API lets a user who may change them force it.
        new = "PROBE-RENAMED"
        renames = (
            lambda: frappe.get_doc(PURCHASE_INVOICE, draft.name).rename(new, force=True),
            lambda: frappe.rename_doc(PURCHASE_INVOICE, draft.name, new, force=True),
            lambda: frappe.get_doc(DOCTYPE, doc.name).rename(new, force=True),
        )
        for number, rename in enumerate(renames):
            with self.subTest(number), self.assertRaisesRegex(frappe.ValidationError, "its name"):
                rename()
        with self.assertRaisesRegex(frappe.ValidationError, "discarded"):
            frappe.get_doc(DOCTYPE, doc.name).discard()
        # Nor a file it received.
        received = doc.files[0].file
        with self.assertRaisesRegex(frappe.ValidationError, "its name"):
            frappe.rename_doc("File", received, new, force=True)
        # Nor a purchase invoice it names as earlier, entered by hand.
        other = frappe.copy_doc(draft).insert()
        doc.db_set({"earlier_doctype": PURCHASE_INVOICE, "earlier": other.name})
        with self.assertRaisesRegex(frappe.ValidationError, "its name"):
            frappe.rename_doc(PURCHASE_INVOICE, other.name, new, force=True)
        # Nor another purchase invoice merged into the draft.
        doc.db_set({"earlier_doctype": None, "earlier": None})
        with self.assertRaisesRegex(frappe.ValidationError, "made from an intake"):
            frappe.rename_doc(PURCHASE_INVOICE, other.name, draft.name, merge=True, force=True)
        self.assertTrue(frappe.db.exists(PURCHASE_INVOICE, draft.name))
        self.assertTrue(frappe.db.exists(PURCHASE_INVOICE, other.name))
        self.assertTrue(frappe.db.exists("File", received))
        self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "docstatus"), 0)

    def test_an_intake_with_its_purchase_invoice_can_not_be_deleted(self):
        doc = self.intake_of(number=self.unique("R"))
        self.draft(doc)
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc(DOCTYPE, doc.name)
        self.assertTrue(frappe.db.exists(DOCTYPE, doc.name))

    def test_a_draft_is_made_only_for_an_intake_waiting_with_its_company_and_supplier(self):
        doc = self.intake_of(number=self.unique("R"), seller=self.unique("Anders"), seller_vat=None)
        with self.assertRaises(frappe.ValidationError):
            intake.create_draft(doc.name)


class TestDuplicateDrafts(DraftTestCase):
    def test_a_duplicate_of_an_intake_with_its_draft_makes_no_draft(self):
        # The same invoice e-mailed twice: the second gives no second draft to pay.
        xml = ubl_invoice(number=self.unique("R"))
        first = self.intake_of_bytes(xml)
        draft = self.draft(first)
        second = self.intake_of_bytes(xml)
        self.assertEqual(second.status, "Duplicate")
        self.assertEqual((second.earlier_doctype, second.earlier), (DOCTYPE, first.name))
        self.assertFalse(second.purchase_invoice)
        drafts = frappe.get_all(PURCHASE_INVOICE, filters={"bill_no": draft.bill_no}, pluck="name")
        self.assertEqual(drafts, [draft.name])


class TestERPNextRefuses(DraftTestCase):
    def test_erpnext_refuses(self):
        frappe.db.set_value("Company", COMPANY, "default_expense_account", None)
        number = self.unique("R")
        doc = self.intake_of(number=number)
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("ERPNext", doc.reason)
        self.assertFalse(frappe.db.exists(PURCHASE_INVOICE, {"bill_no": number}))
        self.assertFalse(doc.purchase_invoice)

    def test_a_draft_refused_for_permissions_says_why_and_whose(self):
        doc = self.intake_of(
            number=self.unique("R"),
            seller=self.unique("Anders"),
            seller_vat=None,
            iban=OTHER_IBAN,
        )
        doc.supplier = self.seller()
        doc.save()
        # A bookkeeper whose purchase invoices are for another supplier alone.
        user = "einkauf-andere@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Example",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Accounts User"}],
                }
            ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "User Permission",
                "user": user,
                "allow": "Supplier",
                "for_value": self.supplier(self.unique("Example Andere")),
                "apply_to_all_doctypes": 0,
                "applicable_for": PURCHASE_INVOICE,
            }
        ).insert(ignore_permissions=True)
        self.addCleanup(frappe.set_user, "Administrator")
        frappe.set_user(user)
        intake_draft.make_draft(doc, by_operator=True)
        self.assertEqual(doc.status, "Waiting")
        self.assertFalse(doc.purchase_invoice)
        self.assertNotIn("PermissionError", doc.draft_reason)
        # ERPNext's reason: the supplier the user may not book for, not only a missing right.
        self.assertIn(self.seller(), doc.draft_reason)
        self.assertIn(user, doc.draft_reason)
        self.assertNotIn("., with", doc.draft_reason)

    def test_erpnexts_check_of_supplier_invoice_numbers_refuses_a_known_one(self):
        frappe.db.set_single_value("Accounts Settings", "check_supplier_invoice_uniqueness", 1)
        number = self.unique("R")
        self.draft(self.intake_of(number=number))
        doc = self.intake_of(number=number, prepaid="1.00")
        self.assertIn(KNOWN, doc.reason)
        doc = self.create_draft(doc)
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("ERPNext", doc.reason)
        self.assertEqual(frappe.db.count(PURCHASE_INVOICE, {"bill_no": doc.invoice_number}), 1)

    def test_a_unit_code_from_the_file_is_escaped_and_cut(self):
        code = "<a href='https://example.com'>X</a>" + "X" * 200
        doc = self.intake_of(number=self.unique("R"), unit_code=code)
        self.assertEqual(doc.status, "Waiting")
        (unit,) = doc.units
        self.assertNotIn("<a", unit.unit_code)
        self.assertTrue(unit.unit_code.endswith("…"))
        unit.uom = "Nos"
        doc.save()
        self.assertEqual(self.draft(self.create_draft(doc)).items[0].uom, "Nos")

    def test_many_rounded_rates_give_one_warning_however_often_the_draft_is_made(self):
        to_draft = purchase_invoice.to_draft

        def many(*args, **kwargs):
            reports = tuple(
                MappingError("rounded", term="BT-131", field="Rate", row=row)
                for row in range(1, 901)
            )
            return dataclasses.replace(to_draft(*args, **kwargs), reports=reports)

        with patch.object(purchase_invoice, "to_draft", many):
            doc = self.intake_of(number=self.unique("R"))
            self.draft(doc)
            frappe.delete_doc(PURCHASE_INVOICE, doc.purchase_invoice)
            doc = self.create_draft(doc.reload())
        self.draft(doc)
        self.assertIn("900", doc.draft_warnings)
        self.assertLess(len(doc.draft_warnings), 1000)

    def test_an_error_making_the_draft_keeps_what_was_read(self):
        def broken(*args, **kwargs):
            raise RuntimeError("Example")

        number = self.unique("R")
        doc = self.received(("rechnung.xml", ubl_invoice(number=number)))
        before = set(os.listdir(frappe.get_site_path("private", "files")))
        with (
            patch.object(PurchaseInvoice, "add_comment", broken),
            patch("frappe.log_error") as log_error,
        ):
            # Frappe comments on the draft as its e-invoice is kept, once the file is written.
            doc = self.read(doc)
        log_error.assert_called_once()
        self.assertEqual(doc.status, "Waiting")
        self.assertTrue(doc.read_values)
        self.assertIn("Error Log", doc.reason)
        self.assertFalse(frappe.db.exists(PURCHASE_INVOICE, {"bill_no": number}))
        self.assertEqual(set(os.listdir(frappe.get_site_path("private", "files"))) - before, set())

    def test_the_draft_of_the_only_company_carries_its_warning(self):
        doc = self.intake_of(number=self.unique("R"), buyer="Example Kunde AG")
        draft = self.draft(doc)
        comments = frappe.get_all(
            "Comment",
            filters={"reference_doctype": PURCHASE_INVOICE, "reference_name": draft.name},
            pluck="content",
        )
        self.assertTrue(any("Example Kunde AG" in comment for comment in comments), comments)

    def test_a_disabled_currency_waits(self):
        frappe.db.set_value("Currency", "PLN", "enabled", 0)
        number = self.unique("R")
        doc = self.intake_of(number=number, currency="PLN")
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("PLN", doc.reason)
        self.assertFalse(frappe.db.exists(PURCHASE_INVOICE, {"bill_no": number}))

    def test_an_error_that_is_no_refusal_keeps_the_due_date(self):
        insert = Document.insert

        def failing(self, *args, **kwargs):
            if self.doctype == PURCHASE_INVOICE:
                raise RuntimeError("Example")
            return insert(self, *args, **kwargs)

        number = self.unique("R")
        with patch.object(Document, "insert", failing), patch("frappe.log_error"):
            doc = self.intake_of(number=number, due_date="2099-01-31")
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("Error Log", doc.reason)
        self.assertNotIn("BT-9", doc.draft_warnings or "")

    def test_what_was_read_in_an_older_form_waits_to_be_read_again(self):
        doc = self.intake_of(number=self.unique("R"), seller=self.unique("Anders"), seller_vat=None)
        doc.supplier = self.supplier(self.unique("Example Werkstatt"))
        doc.save()
        values = json.loads(doc.read_values)
        values["supporting_documents"] = [{"attachment": {"content": "3 bytes"}}]
        doc.db_set("read_values", json.dumps(values))
        doc = self.create_draft(doc)
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("read the intake again", doc.reason)


GTIN = "2001234567893"
BUILDING = "Bauleistungen nach § 13b UStG - EX"
VAT_19, VAT_7 = "19% - EX", "7% - EX"


class TestItems(DraftTestCase):
    def seller(self) -> str:
        return frappe.db.get_value("Supplier", {"supplier_name": SELLER})

    def an_item(self, name: str, **tables) -> str:
        code = item(self.unique(name), "Nos")
        doc = frappe.get_doc("Item", code)
        for table, rows in tables.items():
            for row in rows:
                doc.append(table, row)
        doc.save()
        return code

    def test_items(self):
        part_no = self.unique("SP")
        code = self.an_item(
            "Example Sattelpflege",
            supplier_items=[{"supplier": self.seller(), "supplier_part_no": part_no}],
        )
        doc = self.intake_of(number=self.unique("R"), part_no=part_no)
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    def test_a_part_number_saved_with_markup_recognizes_its_item(self):
        # As learnt before the app wrote `&lt;` for a tag's start (REQ-003-PRS-NF004).
        part_no = self.unique("SP<B")
        code = self.an_item(
            "Example Sattelpflege",
            supplier_items=[{"supplier": self.seller(), "supplier_part_no": part_no}],
        )
        doc = self.intake_of(number=self.unique("R"), part_no=escape(part_no))
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    def test_the_buyers_item_identifier_recognizes_its_item(self):
        code = self.an_item("Example Lederfett")
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=code)
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    def test_a_gtin_recognizes_its_item_by_its_barcode(self):
        gtin = GTIN[:-4] + frappe.generate_hash(length=4)
        code = self.an_item("Example Bürste", barcodes=[{"barcode": gtin}])
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"), gtin=gtin)
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    def test_an_unknown_ambiguous_or_disabled_item_leaves_the_line_without_one(self):
        part_no = self.unique("SP")
        rows = [{"supplier": self.seller(), "supplier_part_no": part_no}]
        self.an_item("Example Eins", supplier_items=rows)
        self.an_item("Example Zwei", supplier_items=rows)
        gtin = GTIN[:-4] + frappe.generate_hash(length=4)
        disabled = self.an_item("Example Alt", barcodes=[{"barcode": gtin}])
        frappe.db.set_value("Item", disabled, "disabled", 1)
        for identifiers in ({"part_no": part_no}, {"gtin": gtin}, {"buyer_item_id": "Unbekannt"}):
            with self.subTest(identifiers):
                doc = self.intake_of(number=self.unique("R"), **identifiers)
                self.assertIsNone(self.draft(doc).items[0].item_code)

    def test_a_step_that_finds_only_a_disabled_item_goes_on_to_the_next(self):
        part_no = self.unique("SP")
        rows = [{"supplier": self.seller(), "supplier_part_no": part_no}]
        disabled = self.an_item("Example Alt", supplier_items=rows)
        frappe.db.set_value("Item", disabled, "disabled", 1)
        gtin = GTIN[:-4] + frappe.generate_hash(length=4)
        code = self.an_item("Example Neu", barcodes=[{"barcode": gtin}])
        doc = self.intake_of(number=self.unique("R"), part_no=part_no, gtin=gtin)
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    def test_an_item_erpnext_does_not_buy_or_a_code_in_other_case_is_not_recognized(self):
        sold = self.an_item("Example Verkauf")
        frappe.db.set_value("Item", sold, "is_purchase_item", 0)
        bought = self.an_item("Example Kauf")
        for buyer_item_id in (sold, bought.upper() if bought != bought.upper() else bought.lower()):
            with self.subTest(buyer_item_id):
                doc = self.intake_of(
                    number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=buyer_item_id
                )
                self.assertIsNone(self.draft(doc).items[0].item_code)

    def test_an_item_that_has_variants_is_not_recognized(self):
        template = self.an_item("Example Vorlage")
        frappe.db.set_value("Item", template, "has_variants", 1)
        doc = self.intake_of(
            number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=template
        )
        self.assertIsNone(self.draft(doc).items[0].item_code)

    def test_a_recognized_item_keeps_the_e_invoices_rate(self):
        code = self.an_item("Example Preis")
        frappe.get_doc(
            {
                "doctype": "Item Price",
                "item_code": code,
                "price_list": "Standard Buying",
                "price_list_rate": 12,
            }
        ).insert()
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=code)
        row = self.draft(doc).items[0]
        self.assertEqual((row.item_code, row.rate), (code, 100))

    def test_a_unit_picked_for_one_line_leaves_the_unit_an_item_settled(self):
        if not frappe.db.exists("UOM", "Stk"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "Stk"}).insert()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos"), ("UOM", "Stk")]})
        code = item(self.unique("Example Stück"), "Stk")
        doc = self.intake_of(
            number=self.unique("R"),
            part_no=self.unique("SP"),
            buyer_item_id=code,
            extra_line=("S", "19", "100.00"),
        )
        self.assertEqual(doc.status, "Waiting")
        (unit,) = doc.units
        unit.uom = "Nos"
        doc.save()
        draft = self.draft(self.create_draft(doc))
        self.assertEqual([row.uom for row in draft.items], ["Stk", "Nos"])

    def test_the_items_unit_is_taken_among_several_carrying_the_code(self):
        if not frappe.db.exists("UOM", "Stk"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "Stk"}).insert()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos"), ("UOM", "Stk")]})
        code = item(self.unique("Example Stück"), "Stk")
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=code)
        self.assertEqual(self.draft(doc).items[0].uom, "Stk")


class TestTaxes(DraftTestCase):
    def link(self, links: dict[str, list[tuple[str, str]]]) -> None:
        """Code lists of the test's own: the units, and the VAT categories linked as given."""
        without_code_lists()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos")]})
        make_list(codes.VAT_CATEGORIES, "2026-12-01", links)

    def test_taxes(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)]})
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.assertEqual(draft.taxes_and_charges, PURCHASE_DOMESTIC)
        self.assertEqual(draft.items[0].item_tax_template, VAT_19)
        self.assertEqual(draft.total_taxes_and_charges, 57)

    def test_an_e_invoice_without_lines_gives_a_draft_of_its_totals(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)]})
        # As Factur-X BASIC WL states it: the VAT breakdown, whose taxable amounts hold the
        # document allowance.
        groups = (
            VatBreakdown(
                taxable_amount=Decimal("200.00"),
                tax_amount=Decimal("38.00"),
                category_code="S",
                rate=Decimal("19.00"),
            ),
            VatBreakdown(
                taxable_amount=Decimal("100.00"),
                tax_amount=Decimal("7.00"),
                category_code="S",
                rate=Decimal("7.00"),
            ),
        )
        totals = Totals(
            allowance_total=Decimal("10.00"),
            total_without_vat=Decimal("300.00"),
            vat_total=Decimal("45.00"),
            total_with_vat=Decimal("345.00"),
            amount_due=Decimal("345.00"),
        )
        doc, draft = TestDraft.drafted_with(
            self,
            lines=(),
            vat_breakdown=groups,
            allowances=(AllowanceCharge(amount=Decimal("10.00"), reason="Rabatt"),),
            totals=totals,
        )
        number = draft.bill_no
        self.assertEqual(
            [(row.item_name, row.qty, row.rate, row.item_tax_template) for row in draft.items],
            [
                (f"Invoice {number}, VAT S 19 %", 1, 200, VAT_19),
                (f"Invoice {number}, VAT S 7 %", 1, 100, VAT_7),
            ],
        )
        self.assertEqual(draft.discount_amount, 0)
        self.assertEqual((draft.net_total, draft.total_taxes_and_charges), (300, 45))
        self.assertEqual(draft.grand_total, 345)
        self.assertIn("states no lines", doc.draft_warnings)
        # The totals check finds nothing that differs (REQ-003-PRS-F021).
        self.assertNotIn("BT-109", self.notes(draft))

    def comments(self, draft) -> str:
        return " ".join(
            frappe.get_all(
                "Comment",
                filters={"reference_doctype": PURCHASE_INVOICE, "reference_name": draft.name},
                pluck="content",
            )
        )

    def test_a_template_per_rate_leaves_only_other_rates_to_item_templates(self):
        frappe.db.set_single_value("Accounts Settings", "add_taxes_from_item_tax_template", 1)
        holding = frappe.get_doc(
            {
                "doctype": PURCHASE,
                "title": self.unique("Example Vorsteuer 19"),
                "company": COMPANY,
                "taxes": [
                    {
                        "charge_type": "On Net Total",
                        "account_head": "1520 - Abziehbare Vorsteuer 19 % - EX",
                        "description": "Vorsteuer 19 %",
                        "rate": 19,
                    }
                ],
            }
        ).insert()
        seven = frappe.get_doc(
            {
                "doctype": ITEM_TAX,
                "title": self.unique("Example Vorsteuer 7"),
                "company": COMPANY,
                # The 19 % account at 0 %, so that the template's row doesn't tax these lines.
                "taxes": [
                    {"tax_type": "1520 - Abziehbare Vorsteuer 19 % - EX", "tax_rate": 0},
                    {"tax_type": "1521 - Abziehbare Vorsteuer 7 % - EX", "tax_rate": 7},
                ],
            }
        ).insert()
        self.link({"S": [(PURCHASE, holding.name), (ITEM_TAX, seven.name)]})
        doc = self.intake_of(
            number=self.unique("R"),
            extra_line=("S", "7", "100.00"),
            charge=("Fracht", "10.00"),
            charge_rate="7",
        )
        draft = self.draft(doc)
        self.assertEqual(draft.taxes_and_charges, holding.name)
        templates = [row.item_tax_template for row in draft.items]
        self.assertEqual(templates, [None, seven.name, seven.name])
        self.assertEqual(draft.total_taxes_and_charges, 64.7)
        # A rounding that differs is no VAT that differs: a 7 % line of 0.00 adds its row, and
        # the VAT is the e-invoice's 57.00.
        xml = ubl_invoice(number=self.unique("R"), extra_line=("S", "7", "0.00")).replace(
            b'<cbc:PayableAmount currencyID="EUR">357.00</cbc:PayableAmount>',
            b'<cbc:PayableRoundingAmount currencyID="EUR">0.40</cbc:PayableRoundingAmount>'
            b'<cbc:PayableAmount currencyID="EUR">357.40</cbc:PayableAmount>',
        )
        doc = self.intake_of_bytes(xml)
        draft = self.draft(doc)
        self.assertTrue(any(row.set_by_item_tax_template for row in draft.taxes))
        self.assertEqual(draft.total_taxes_and_charges, 57)
        self.assertNotIn("Accounts Settings", doc.draft_warnings or "")

    def test_an_items_own_template_erpnext_sets_instead_is_named(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)]})
        code = item(self.unique("Example Futter"), "Nos")
        own = frappe.get_doc("Item", code)
        own.append("taxes", {"item_tax_template": VAT_19})
        own.save()
        doc = self.intake_of(
            number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=code, vat=("S", "7")
        )
        draft = self.draft(doc)
        (line,) = draft.items
        self.assertEqual(line.item_code, code)
        # ERPNext sets the item's own template, or its rates, over the one for 7 %.
        replaced = line.item_tax_template != VAT_7 or json.loads(line.item_tax_rate) != json.loads(
            get_item_tax_map(doc={"company": COMPANY, "taxes": []}, tax_template=VAT_7)
        )
        self.assertTrue(replaced, line.item_tax_rate)
        self.assertIn(
            "line 1: ERPNext set the item tax template or rates of its item",
            doc.draft_warnings or "",
        )

    def test_an_item_template_must_hold_the_lines_rate(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19)]})
        doc = self.intake_of(number=self.unique("R"), extra_line=("S", "7", "100.00"))
        draft = self.draft(doc)
        self.assertEqual([row.item_tax_template for row in draft.items], [VAT_19, None])
        self.assertIn("7", doc.draft_warnings)

    def test_of_several_templates_the_default(self):
        # ERPNext's German setup: both at 0 %, the one for domestic supplies the default.
        other = "Sonstige Leistung aus dem Inland - EX"
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC), (PURCHASE, other), (ITEM_TAX, VAT_19)]})
        doc = self.intake_of(number=self.unique("R"))
        draft = self.draft(doc)
        self.assertEqual(draft.taxes_and_charges, PURCHASE_DOMESTIC)
        self.assertEqual(draft.items[0].item_tax_template, VAT_19)
        self.assertEqual(draft.total_taxes_and_charges, 57)
        self.assertNotIn(other, doc.draft_warnings or "")
        # Without a default, neither, naming both.
        frappe.db.set_value(PURCHASE, PURCHASE_DOMESTIC, "is_default", 0)
        doc = self.intake_of(number=self.unique("R"))
        self.assertFalse(self.draft(doc).taxes_and_charges)
        for name in (PURCHASE_DOMESTIC, other):
            self.assertIn(name, doc.draft_warnings)
        # A default holding another rate isn't the one for a rate none holds.
        holding = frappe.get_doc(
            {
                "doctype": PURCHASE,
                "title": self.unique("Example Vorsteuer 19"),
                "company": COMPANY,
                "is_default": 1,
                "taxes": [
                    {
                        "charge_type": "On Net Total",
                        "account_head": "1520 - Abziehbare Vorsteuer 19 % - EX",
                        "description": "Vorsteuer 19 %",
                        "rate": 19,
                    }
                ],
            }
        ).insert()
        make_list(
            codes.VAT_CATEGORIES, "2026-12-02", {"S": [(PURCHASE, holding.name), (PURCHASE, other)]}
        )
        doc = self.intake_of(number=self.unique("R"), vat=("S", "16"))
        self.assertFalse(self.draft(doc).taxes_and_charges)
        for name in (holding.name, other):
            self.assertIn(name, doc.draft_warnings)

    def test_outside_s_the_default_is_taken_whatever_its_rates(self):
        # The rate decides only within `S`: of two templates linked to `AE`, the default, though
        # it holds the 19 % the buyer owes and deducts, beside one at 0 %.
        owed = frappe.get_doc(
            {
                "doctype": PURCHASE,
                "title": self.unique("Example Steuerschuldnerschaft"),
                "company": COMPANY,
                "is_default": 1,
                "taxes": [
                    {
                        "charge_type": "On Net Total",
                        "account_head": "1520 - Abziehbare Vorsteuer 19 % - EX",
                        "description": "Vorsteuer 19 %",
                        "rate": 19,
                    },
                    {
                        "charge_type": "On Net Total",
                        "account_head": "2320 - Umsatzsteuer 19 % - EX",
                        "description": "Umsatzsteuer 19 %",
                        "rate": -19,
                    },
                ],
            }
        ).insert()
        self.link({"AE": [(PURCHASE, BUILDING), (PURCHASE, owed.name)]})
        draft = self.draft(self.intake_of(number=self.unique("R"), vat=("AE", "0")))
        self.assertEqual(draft.taxes_and_charges, owed.name)

    def test_reverse_charge_gets_the_template_linked_to_its_category(self):
        # `K`, a supply from another EU country, as `AE`: the buyer owes the VAT.
        for category in ("AE", "K"):
            with self.subTest(category):
                self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC)], category: [(PURCHASE, BUILDING)]})
                doc = self.intake_of(number=self.unique("R"), vat=(category, "0"))
                draft = self.draft(doc)
                self.assertEqual(draft.taxes_and_charges, BUILDING)
                # Its rows are at 0 %: the rate the buyer owes is the reviewer's to choose.
                self.assertIsNone(draft.items[0].item_tax_template)
                self.assertIn("reviewer", doc.draft_warnings)
                self.assertIn("reviewer", self.comments(draft))

    def test_a_reverse_charge_line_beside_others_is_named_for_the_reviewer(self):
        # The purchase template, for the 19 % lines, books no VAT the buyer owes.
        owed = frappe.get_doc(
            {
                "doctype": ITEM_TAX,
                "title": self.unique("Example Steuerschuldnerschaft"),
                "company": COMPANY,
                "taxes": [{"tax_type": "1520 - Abziehbare Vorsteuer 19 % - EX", "tax_rate": 19}],
            }
        ).insert()
        self.link(
            {
                "S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19)],
                "AE": [(ITEM_TAX, owed.name)],
            }
        )
        doc = self.intake_of(number=self.unique("R"), extra_line=("AE", "0", "100.00"))
        draft = self.draft(doc)
        self.assertEqual(draft.taxes_and_charges, PURCHASE_DOMESTIC)
        # The template linked to AE, which keeps the 19 % off the line; the reviewer checks it.
        self.assertEqual([row.item_tax_template for row in draft.items], [VAT_19, owed.name])
        self.assertIn("mixes VAT the buyer owes, in AE (Name of AE),", doc.draft_warnings)

    def test_a_line_beside_reverse_charge_ones_is_named_for_the_reviewer(self):
        self.link({"S": [(ITEM_TAX, VAT_19)], "AE": [(PURCHASE, BUILDING)]})
        doc = self.intake_of(
            number=self.unique("R"), vat=("AE", "0"), extra_line=("S", "19", "100.00")
        )
        draft = self.draft(doc)
        self.assertEqual(draft.taxes_and_charges, BUILDING)
        self.assertEqual(draft.items[1].item_tax_template, VAT_19)
        self.assertIn("mixes VAT the buyer owes, in AE (Name of AE),", doc.draft_warnings)

    def test_taxes_erpnext_adds_from_the_item_templates_are_named(self):
        # ERPNext's default: a row for each account the line's item tax template names.
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19)]})
        setting = "Automatically add Taxes and Charges from Item Tax Template"
        for on in (1, 0):
            with self.subTest(on=on):
                frappe.db.set_single_value(
                    "Accounts Settings", "add_taxes_from_item_tax_template", on
                )
                doc = self.intake_of(number=self.unique("R"))
                draft = self.draft(doc)
                said = (doc.draft_warnings or "", self.comments(draft))
                if on:
                    # Each of the template's seven accounts at 19 %, as the VAT differs.
                    self.assertTrue(any(row.set_by_item_tax_template for row in draft.taxes))
                    for text in said:
                        self.assertIn(setting, text)
                else:
                    for text in said:
                        self.assertNotIn(setting, text)

    def test_a_disabled_template_does_not_count(self):
        self.link({"AE": [(PURCHASE, BUILDING)]})
        frappe.db.set_value(PURCHASE, BUILDING, "disabled", 1)
        doc = self.intake_of(number=self.unique("R"), vat=("AE", "0"))
        self.assertFalse(self.draft(doc).taxes_and_charges)
        self.assertIn("AE", doc.draft_warnings)

    def test_a_category_without_a_template_says_so(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC)]})
        doc = self.intake_of(number=self.unique("R"), vat=("Z", "0"))
        draft = self.draft(doc)
        self.assertFalse(draft.taxes_and_charges)
        for said in (doc.draft_warnings, self.comments(draft)):
            self.assertIn("Z at 0 %", said)
        # By its name, where a list holds it.
        make_list(codes.VAT_CATEGORIES, "2026-12-02", {"Z": []})
        doc = self.intake_of(number=self.unique("R"), vat=("Z", "0"))
        self.assertIn("Z (Name of Z) at 0 %", doc.draft_warnings)

    def test_a_vat_category_from_the_file_is_escaped_in_the_notes(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC)]})
        doc = self.intake_of(
            number=self.unique("R"), vat=("<a href='https://example.com'>Z</a>", "0")
        )
        self.assertNotIn("<a", doc.draft_warnings or "")


class TestTotals(DraftTestCase):
    def setUp(self):
        super().setUp()
        without_code_lists()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos")]})
        make_list(
            codes.VAT_CATEGORIES,
            "2026-12-01",
            {"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)]},
        )

    def differences(self, draft) -> list[str]:
        """What the draft's form shows of the totals check, as it loads (REQ-003-PRS-F021)."""
        return [said(line) for line in self.lines(draft, "haflinger_totals")]

    def line(self, draft, term: str) -> str:
        """The one line of the check that names the business term."""
        (line,) = [line for line in self.differences(draft) if f"({term})" in line]
        return line

    def assert_shown(self, draft, term: str, erpnext: float, stated: float, currency="EUR"):
        line = self.line(draft, term)
        self.assertIn(f"ERPNext {fmt_money(erpnext, currency=currency)}", line)
        self.assertIn(f"({term}) {fmt_money(stated, currency=currency)}", line)

    def test_totals(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.assertEqual((draft.net_total, draft.total_taxes_and_charges), (300, 57))
        self.assertEqual(self.differences(draft), [])

    def test_a_tax_template_changed_by_the_reviewer_shows_the_totals_that_differ(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        row = draft.items[0]
        row.item_tax_template = VAT_7
        row.item_tax_rate = get_item_tax_map(doc=draft.as_dict(), tax_template=VAT_7)
        draft.save()
        self.assert_shown(draft, "BT-110", 21, 57)
        self.assert_shown(draft, "BT-112", 321, 357)
        self.assertNotIn("BT-109", " ".join(self.differences(draft)))

    def test_the_totals_that_differ_show_only_until_the_draft_is_submitted(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        row = draft.items[0]
        row.item_tax_template = VAT_7
        row.item_tax_rate = get_item_tax_map(doc=draft.as_dict(), tax_template=VAT_7)
        draft.save()
        self.assertTrue(self.differences(draft))
        draft.submit()
        self.assertEqual(self.differences(draft), [])

    def test_a_rounding_erpnext_doesnt_make_is_shown(self):
        xml = ubl_invoice(number=self.unique("R")).replace(
            b'<cbc:PayableAmount currencyID="EUR">357.00</cbc:PayableAmount>',
            b'<cbc:PayableRoundingAmount currencyID="EUR">0.40</cbc:PayableRoundingAmount>'
            b'<cbc:PayableAmount currencyID="EUR">357.40</cbc:PayableAmount>',
        )
        draft = self.draft(self.intake_of_bytes(xml))
        self.assertEqual(draft.rounding_adjustment, 0)
        self.assert_shown(draft, "BT-114", 0, 0.4)

    def test_a_credit_notes_totals_are_compared_in_erpnexts_signs(self):
        draft = self.draft(self.intake_of(number=self.unique("G"), type_code="381"))
        self.assertEqual(draft.grand_total, -357)
        self.assertEqual(self.differences(draft), [])

    def test_the_vat_in_the_companys_currency_is_compared_with_bt_111(self):
        frappe.db.set_value("Currency", "USD", "enabled", 1)
        frappe.get_doc(
            {
                "doctype": "Currency Exchange",
                "date": "2026-01-01",
                "from_currency": "USD",
                "to_currency": "EUR",
                "exchange_rate": 0.9,
                "for_buying": 1,
                "for_selling": 1,
            }
        ).insert()
        # ERPNext books an invoice in USD to a payable account in USD.
        payable = frappe.get_doc(
            {
                "doctype": "Account",
                "account_name": self.unique("Kreditoren USD"),
                "parent_account": frappe.db.get_value(
                    "Account", "2110 - Creditors - EX", "parent_account"
                ),
                "company": COMPANY,
                "account_type": "Payable",
                "account_currency": "USD",
            }
        ).insert()
        seller = self.unique("Example Supplies Inc")
        self.supplier(
            seller,
            OTHER_VAT,
            default_currency="USD",
            accounts=[{"company": COMPANY, "account": payable.name}],
        )
        doc = self.intake_of(
            number=self.unique("R"),
            seller=seller,
            seller_vat=OTHER_VAT,
            currency="USD",
            tax_currency=("EUR", "50.00"),
        )
        draft = self.draft(doc)
        self.assertEqual(draft.base_total_taxes_and_charges, 51.3)
        self.assert_shown(draft, "BT-111", 51.3, 50, currency="EUR")
        self.assertNotIn("BT-110", " ".join(self.differences(draft)))

    def test_a_total_that_differs_leads_to_its_field(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.taxed_at_seven_percent(draft)
        lines = {line["field"]: line for line in self.lines(draft, "haflinger_totals")}
        self.leads_to(lines["Total Taxes and Charges"], draft, "total_taxes_and_charges")
        self.leads_to(lines["Grand Total"], draft, "grand_total")
        self.assertIsNone(lines["Grand Total"]["hint"])

    def test_a_reader_who_may_not_change_the_draft_is_told_who_may(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.taxed_at_seven_percent(draft)
        self.assertTrue(self.onload(draft)["haflinger_intake_readable"])
        as_reader(self)
        self.assertTrue(frappe.has_permission(PURCHASE_INVOICE, "read", draft.name))
        self.assertFalse(frappe.has_permission(PURCHASE_INVOICE, "write", draft.name))
        lines = self.lines(draft, "haflinger_totals")
        self.assertTrue(lines)
        for line in lines:
            self.assertIn("Accounts User", line["hint"])
            self.assertTrue(line["target"])
        # The intake's name, without a link the reader can't follow.
        self.assertFalse(self.onload(draft)["haflinger_intake_readable"])

    def test_a_field_the_site_lacks_gives_a_line_without_a_link(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.taxed_at_seven_percent(draft)
        meta = frappe.get_meta(PURCHASE_INVOICE)
        with patch.object(meta, "get_field", return_value=None):
            lines = self.lines(draft, "haflinger_totals")
        self.assertTrue(lines)
        self.assertEqual({(line["field"], line["target"]) for line in lines}, {(None, None)})

    def taxed_at_seven_percent(self, draft) -> None:
        """The draft's line taxed at 7 % by the reviewer, where the e-invoice states 19 %."""
        row = draft.items[0]
        row.item_tax_template = VAT_7
        row.item_tax_rate = get_item_tax_map(doc=draft.as_dict(), tax_template=VAT_7)
        draft.save()

    def test_a_credit_notes_difference_shows_the_e_invoices_value_as_written(self):
        draft = self.draft(self.intake_of(number=self.unique("G"), type_code="381"))
        draft.items[0].rate = 110
        draft.save()
        self.assert_shown(draft, "BT-109", -330, 300)

    def test_a_check_that_fails_says_so_and_leaves_the_form_working(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        with patch.object(purchase_invoice, "checked_totals", side_effect=RuntimeError("Example")):
            (line,) = self.differences(draft)
        self.assertIn("couldn't be checked", line)
        intake_name = frappe.db.get_value(DOCTYPE, {"purchase_invoice": draft.name})
        values = json.loads(frappe.db.get_value(DOCTYPE, intake_name, "read_values"))
        values["totals"]["total_without_vat"] = "300,00"
        frappe.db.set_value(DOCTYPE, intake_name, "read_values", json.dumps(values))
        (line,) = self.differences(draft)
        self.assertIn("couldn't be checked", line)

    def test_an_amendment_is_checked_against_its_intake(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        draft.submit()
        draft.reload()
        draft.cancel()
        amended = frappe.copy_doc(draft)
        amended.docstatus = 0
        amended.amended_from = draft.name
        amended.items[0].rate = 110
        amended.insert()
        self.assert_shown(amended, "BT-109", 330, 300)


IBAN = "DE79000000001234567890"


class TestWarnings(DraftTestCase):
    def test_no_bank_account_is_offered_for_another_supplier_or_a_rejected_invoice(self):
        doc = self.intake_of(number=self.unique("R"))
        draft = self.draft(doc)

        def offered(record) -> list[str]:
            record = frappe.get_doc(record.doctype, record.name)
            record.run_method("onload")
            return record.get_onload().get("haflinger_unknown_accounts") or []

        self.assertEqual(offered(doc), [IBAN])
        # The draft moved to another supplier: the intake's isn't the one to add it to.
        frappe.db.set_value(PURCHASE_INVOICE, draft.name, "supplier", self.supplier("Andere"))
        self.assertEqual(offered(doc), [])
        self.assertIn(IBAN, self.notes(doc))
        frappe.db.set_value(PURCHASE_INVOICE, draft.name, "supplier", self.seller())
        # Booked, then cancelled, as a rejected invoice: the warning stays, the offer goes.
        draft.reload()
        draft.submit()
        draft.cancel()
        self.assertEqual((offered(draft), offered(doc)), ([], []))
        self.assertIn(IBAN, self.notes(doc))
        self.assertIn(IBAN, self.notes(draft))
        # Its amendment names the supplier again: offered once more, until it is gone.
        amendment = frappe.copy_doc(draft)
        amendment.docstatus, amendment.amended_from = 0, draft.name
        amendment.insert()
        self.assertEqual(offered(doc), [IBAN])
        frappe.delete_doc(PURCHASE_INVOICE, amendment.name)
        intake.close(doc.name, "Example reason")
        self.assertEqual(offered(doc), [])
        # Its amendment, made after the intake was closed as rejected.
        amended = frappe.copy_doc(draft)
        amended.docstatus, amended.amended_from = 0, draft.name
        amended.insert()
        self.assertEqual(offered(amended), [])

    def test_a_waiting_intake_offers_the_account_until_rejected(self):
        def offered(doc) -> list[str]:
            doc = frappe.get_doc(DOCTYPE, doc.name)
            doc.run_method("onload")
            return doc.get_onload().get("haflinger_unknown_accounts") or []

        # Waiting for its supplier, then chosen: offered; closed: not.
        waiting = self.intake_of(
            number=self.unique("R"), seller=self.unique("Anders"), seller_vat=None
        )
        waiting.supplier = self.seller()
        waiting.save()
        self.assertEqual((waiting.status, offered(waiting)), ("Waiting", [IBAN]))
        intake.close(waiting.name, "Example reason")
        self.assertEqual(offered(waiting), [])
        # Its draft deleted, as to reject the invoice: not.
        drafted = self.intake_of(number=self.unique("R"))
        frappe.delete_doc(PURCHASE_INVOICE, self.draft(drafted).name)
        self.assertEqual(offered(drafted), [])

    def test_iban_warning(self):
        doc = self.intake_of(number=self.unique("R"))
        for shown in (self.notes(doc), self.notes(self.draft(doc))):
            self.assertIn(IBAN, shown)
        doc.run_method("onload")
        self.assertEqual(doc.get_onload().get("haflinger_unknown_accounts"), [IBAN])
        # Added as the warning offers: the next e-invoice with it shows none.
        self.supplier_account(self.seller(), "DE79 0000 0000 1234 5678 90")
        doc = self.intake_of(number=self.unique("R"))
        for shown in (self.notes(doc), self.notes(self.draft(doc))):
            self.assertNotIn(IBAN, shown)

    def test_an_iban_only_on_a_disabled_account_or_another_one_warns(self):
        self.supplier_account(self.seller(), IBAN, disabled=1)
        self.supplier_account(self.seller(), OTHER_IBAN)
        doc = self.intake_of(number=self.unique("R"))
        for shown in (self.notes(doc), self.notes(self.draft(doc))):
            self.assertIn(IBAN, shown)

    def test_the_warning_names_another_payee(self):
        doc = self.intake_of(number=self.unique("R"), payee="Example Factor AG")
        self.assertIn("Example Factor AG", self.notes(doc))

    def test_an_account_number_the_supplier_holds_counts(self):
        if not frappe.db.exists("Bank", "Example Bank"):
            frappe.get_doc({"doctype": "Bank", "bank_name": "Example Bank"}).insert()
        frappe.get_doc(
            {
                "doctype": "Bank Account",
                "account_name": self.unique("Konto"),
                "bank": "Example Bank",
                "party_type": "Supplier",
                "party": self.seller(),
                "bank_account_no": "12345678",
            }
        ).insert()
        doc = self.intake_of(number=self.unique("R"), iban="12345678")
        self.assertNotIn("12345678", self.notes(doc))

    def test_the_bank_of_the_bic_is_offered(self):
        if not frappe.db.exists("Bank", "Example Bank"):
            frappe.get_doc({"doctype": "Bank", "bank_name": "Example Bank"}).insert()
        frappe.db.set_value("Bank", "Example Bank", "swift_number", "EXAMDEFFXXX")
        branch = (
            "<cac:FinancialInstitutionBranch><cbc:ID>{}</cbc:ID></cac:FinancialInstitutionBranch>"
        )
        for bic, bank in (
            ("EXAMDEFF", "Example Bank"),
            ("EXAMDEFFXXX", "Example Bank"),
            (None, None),
        ):
            with self.subTest(bic):
                xml = ubl_invoice(number=self.unique("R"))
                if bic:
                    xml = xml.replace(
                        f"<cbc:ID>{IBAN}</cbc:ID></cac:PayeeFinancialAccount>".encode(),
                        f"<cbc:ID>{IBAN}</cbc:ID>{branch.format(bic)}</cac:PayeeFinancialAccount>".encode(),
                    )
                doc = self.intake_of_bytes(xml)
                for each in (doc, self.draft(doc)):
                    each = frappe.get_doc(each.doctype, each.name)
                    each.run_method("onload")
                    self.assertEqual(each.get_onload().get("haflinger_banks"), {IBAN: bank})

    def test_the_draft_offers_to_add_the_account(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        draft = frappe.get_doc(PURCHASE_INVOICE, draft.name)
        draft.run_method("onload")
        self.assertEqual(draft.get_onload().get("haflinger_unknown_accounts"), [IBAN])

    def test_an_invoice_collected_warns_only_of_that(self):
        shown = self.notes(self.intake_of(number=self.unique("R"), means="59"))
        self.assertIn("59", shown)
        self.assertNotIn(IBAN, shown)

    def test_one_failure_leaves_the_other_note(self):
        doc = self.intake_of(number=self.unique("R"), dropped=True)
        draft = self.draft(doc)
        with patch.object(
            intake_invoice_hooks, "payment_notes", side_effect=RuntimeError("Example")
        ):
            shown = self.notes(draft)
            self.assertIn(self.counted(doc), shown)
            self.assertIn("couldn't be worked out", shown)
            self.assertIn("couldn't be worked out", self.notes(doc))

    def test_a_clean_check_counts_no_blocking_finding(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        verdicts = [row.flag for row in doc.findings if row.flag == "no verdict"]
        self.assertEqual(verdicts, [])

    def test_paid_warning(self):
        # An amount the e-invoice states nowhere else.
        doc = self.intake_of(number=self.unique("R"), prepaid="12.34")
        for shown in (self.notes(doc), self.notes(self.draft(doc))):
            self.assertIn(fmt_money(12.34, currency="EUR"), shown)
        make_list(codes.PAYMENT_MEANS, "2026-12-01", {"59": []})
        doc = self.intake_of(number=self.unique("R"), means="59")
        for shown in (self.notes(doc), self.notes(self.draft(doc))):
            self.assertIn("59 (Name of 59)", shown)
        doc = self.intake_of(number=self.unique("R"))
        self.assertNotIn("BT-81", self.notes(doc))
        self.assertNotIn("BT-113", self.notes(doc))
        make_list(codes.PAYMENT_MEANS, "2026-12-02", {"10": []})
        doc = self.intake_of(number=self.unique("R"), means="10")
        for shown in (self.notes(doc), self.notes(self.draft(doc))):
            self.assertIn("10 (Name of 10)", shown)
            self.assertIn("paid already", shown)

    def test_a_credit_note_asks_for_no_payment(self):
        for means in ("58", "59"):
            with self.subTest(means):
                doc = self.intake_of(number=self.unique("G"), type_code="381", means=means)
                for shown in (self.notes(doc), self.notes(self.draft(doc))):
                    self.assertNotIn(IBAN, shown)
                    self.assertNotIn("BT-81", shown)

    def counted(self, doc) -> str:
        """The intake's findings as the draft counts them: blocking are `fatal`, `error` and "no
        verdict"."""
        blocking = sum(row.flag in ("fatal", "error", "no verdict") for row in doc.findings)
        found = "1 finding" if len(doc.findings) == 1 else f"{len(doc.findings)} findings"
        return f"{found} ({blocking} blocking): intake {doc.name}"

    def test_findings(self):
        doc = self.intake_of(number=self.unique("R"), dropped=True)
        self.assertIn("HAFL-DROPPED", [row.rule for row in doc.findings])
        self.assertIn(self.counted(doc), self.notes(self.draft(doc)))
        with patch.object(reading, "CHECK_TIME_LIMIT", 0.001):
            doc = self.intake_of(number=self.unique("R"))
        # No verdict doesn't stop the draft; it is for the reviewer to check before submitting.
        verdicts = [row.flag for row in doc.findings if row.list != "Reading"]
        self.assertEqual(verdicts, ["no verdict", "no verdict"])
        self.assertIn(self.counted(doc), self.notes(self.draft(doc)))


TEN_DAYS = "#SKONTO#TAGE=10#PROZENT=2.00#"


class TestSkonto(DraftTestCase):
    def setUp(self):
        super().setUp()
        # The invoices' date, so that their Skonto isn't past.
        today = patch.object(intake_invoice_hooks, "_today", return_value=date(2026, 11, 2))
        today.start()
        self.addCleanup(today.stop)

    def skonto(self, doc) -> str:
        """What the intake's or purchase invoice's form shows of the e-invoice's Skonto."""
        doc = frappe.get_doc(doc.doctype, doc.name)
        doc.run_method("onload")
        return " ".join(doc.get_onload().get("haflinger_skonto") or [])

    def written(self, number: str) -> str:
        """A number as the forms write the e-invoice's: as stated, with the decimal separator."""
        return number.replace(".", get_number_format().decimal_separator or ".")

    def shows(self, doc, percent: str, days: int, last_day: str | None) -> None:
        shown = self.skonto(doc)
        self.assertIn(f"{self.written(percent)} %", shown)
        self.assertIn(f"{days} ", shown)
        if last_day:
            self.assertIn(formatdate(last_day), shown)

    def warning(self, draft) -> str:
        """The draft's warning of a Skonto its payment schedule doesn't hold, or ""."""
        draft = frappe.get_doc(draft.doctype, draft.name)
        draft.run_method("onload")
        notes = [said(line) for line in draft.get_onload().get("haflinger_notes") or []]
        return " ".join(note for note in notes if "BT-20" in note)

    def warns(self, draft, percent: str, last_day: str) -> None:
        warning = self.warning(draft)
        self.assertIn("BT-20", warning)
        self.assertIn(f"{self.written(percent)} %", warning)
        self.assertIn(formatdate(last_day), warning)

    def supplier_terms(self, percent: int) -> str:
        """Payment terms for the seller: due in 30 days, `percent` off within 10 days."""
        term = {
            "invoice_portion": 100,
            "due_date_based_on": "Day(s) after invoice date",
            "credit_days": 30,
            "discount_type": "Percentage",
            "discount": percent,
            "discount_validity_based_on": "Day(s) after invoice date",
            "discount_validity": 10,
        }
        name = frappe.get_doc(
            {"doctype": "Payment Term", "payment_term_name": self.unique("Skonto"), **term}
        ).insert()
        template = frappe.get_doc(
            {
                "doctype": "Payment Terms Template",
                "template_name": self.unique("Skonto"),
                "terms": [{"payment_term": name.name, **term}],
            }
        ).insert()
        frappe.db.set_value("Supplier", self.seller(), "payment_terms", template.name)
        return template.name

    def test_a_reader_is_told_who_may_enter_the_skonto(self):
        draft = self.draft(self.intake_of(number=self.unique("R"), terms=TEN_DAYS))
        as_reader(self)
        (warning,) = [
            line for line in self.lines(draft, "haflinger_notes") if "BT-20" in line["message"]
        ]
        self.leads_to(warning, draft, "payment_schedule")
        self.assertNotIn("enter the", warning["message"])
        self.assertIn("Accounts User", warning["hint"])

    def test_skonto(self):
        for terms in (TEN_DAYS, "#SKONTO#TAGE=10#PROZENT=2.00#BASISBETRAG=357.00#"):
            doc = self.intake_of(number=self.unique("R"), terms=terms)
            draft = self.draft(doc)
            for shown in (doc, draft):
                self.shows(shown, "2.00", 10, "2026-11-12")
            self.assertEqual([row.discount for row in draft.payment_schedule], [0])
            self.warns(draft, "2.00", "2026-11-12")
            self.assertNotIn("move", self.warning(draft))
            for named in ("Percentage", "discount date"):
                self.assertIn(named, self.warning(draft))
            (warning,) = [
                line for line in self.lines(draft, "haflinger_notes") if "BT-20" in line["message"]
            ]
            self.leads_to(warning, draft, "payment_schedule")
            row = draft.payment_schedule[0]
            row.discount_type, row.discount, row.discount_date = "Percentage", 2, "2026-11-12"
            draft.save()
            self.assertEqual(self.warning(draft), "")
        draft.submit()
        self.shows(draft, "2.00", 10, "2026-11-12")
        draft.cancel()
        amended = frappe.copy_doc(draft)
        amended.docstatus = 0
        amended.amended_from = draft.name
        amended.insert()
        self.shows(amended, "2.00", 10, "2026-11-12")
        self.assertEqual(self.warning(amended), "")
        amended.payment_schedule[0].discount = 0
        amended.save()
        self.warns(amended, "2.00", "2026-11-12")

    def test_the_schedule_made_anew_from_the_supplier_terms(self):
        for percent in (2, 3):
            template = self.supplier_terms(percent)
            draft = self.draft(self.intake_of(number=self.unique("R"), terms=TEN_DAYS))
            # As ERPNext's form does on a change of the posting date.
            draft.payment_terms_template = template
            draft.payment_schedule = []
            draft.save()
            self.assertEqual([row.discount for row in draft.payment_schedule], [percent])
            if percent == 2:
                self.assertEqual(self.warning(draft), "")
            else:
                self.warns(draft, "2.00", "2026-11-12")

    def test_a_skonto_after_the_due_date_says_to_move_it(self):
        today = frappe.utils.getdate()
        issued = today.isoformat()
        doc = self.intake_of(number=self.unique("R"), terms=TEN_DAYS, issued=issued, due_date=None)
        draft = self.draft(doc)
        last_day = frappe.utils.add_days(today, 10)
        self.warns(draft, "2.00", last_day)
        self.assertIn("move", self.warning(draft))

    def test_of_two_the_one_ending_first(self):
        terms = "#SKONTO#TAGE=8#PROZENT=3.00#\n#SKONTO#TAGE=14#PROZENT=2.00#"
        draft = self.draft(self.intake_of(number=self.unique("R"), terms=terms))
        self.shows(draft, "3.00", 8, "2026-11-10")
        self.shows(draft, "2.00", 14, "2026-11-16")
        self.warns(draft, "3.00", "2026-11-10")
        self.assertNotIn(formatdate("2026-11-16"), self.warning(draft))

    def test_a_past_skonto_shows_without_a_warning(self):
        terms = "#SKONTO#TAGE=8#PROZENT=3.00#\n#SKONTO#TAGE=14#PROZENT=2.00#"
        draft = self.draft(self.intake_of(number=self.unique("R"), terms=terms))
        with patch.object(intake_invoice_hooks, "_today", return_value=date(2026, 11, 11)):
            self.warns(draft, "2.00", "2026-11-16")
        with patch.object(intake_invoice_hooks, "_today", return_value=date(2026, 11, 17)):
            self.shows(draft, "3.00", 8, "2026-11-10")
            self.assertEqual(self.warning(draft), "")

    def test_a_skonto_the_schedule_cant_hold_shows_without_a_warning(self):
        cases = (
            ({"terms": "#SKONTO#TAGE=10#PROZENT=2.00#BASISBETRAG=300.00#"}, "2026-11-12"),
            ({"terms": TEN_DAYS, "prepaid": "100.00"}, "2026-11-12"),
            ({"terms": TEN_DAYS, "type_code": "381"}, "2026-11-12"),
            ({"terms": "#SKONTO#TAGE=999999999#PROZENT=2.00#"}, None),
        )
        for invoice, last_day in cases:
            with self.subTest(**invoice):
                draft = self.draft(self.intake_of(number=self.unique("R"), **invoice))
                self.shows(draft, "2.00", 999999999 if last_day is None else 10, last_day)
                if last_day is None:
                    self.assertNotIn(formatdate("2026-11-02")[-4:], self.skonto(draft))
                self.assertEqual(self.warning(draft), "")
        draft = self.draft(self.intake_of(number=self.unique("R"), terms=TEN_DAYS))
        draft.is_paid = 1
        draft.cash_bank_account = frappe.db.get_value(
            "Account", {"company": draft.company, "account_type": "Cash", "is_group": 0}
        )
        draft.save()
        self.shows(draft, "2.00", 10, "2026-11-12")
        self.assertEqual(self.warning(draft), "")

    def test_without_a_skonto_none_shows(self):
        self.supplier_terms(2)
        doc = self.intake_of(number=self.unique("R"))
        draft = self.draft(doc)
        self.assertEqual(draft.payment_schedule[0].discount, 2)
        for shown in (doc, draft):
            self.assertEqual(self.skonto(shown), "")
            self.assertNotIn("couldn't be worked out", self.notes(shown))
        self.assertEqual(self.warning(draft), "")

    def test_a_skonto_is_shown_as_stated(self):
        long = "1234567890123456789012345678901.50"
        terms = f"#SKONTO#TAGE=10#PROZENT=2.50#\n#SKONTO#TAGE=10#PROZENT={long}#BASISBETRAG={long}#"
        doc = self.intake_of(number=self.unique("R"), terms=terms)
        shown = self.skonto(doc)
        self.assertIn(f"{self.written(long)} %", shown)
        self.assertIn(f"{self.written(long)} EUR", shown)
        self.assertIn(IBAN, self.notes(doc))
        whole = NumberFormat.from_string("#.###")
        with patch.object(intake_invoice_hooks, "get_number_format", return_value=whole):
            self.assertIn("2.50 %", self.skonto(doc))

    def test_a_skonto_that_cant_be_worked_out_leaves_the_payment_warnings(self):
        doc = self.intake_of(number=self.unique("R"), terms=TEN_DAYS)
        draft = self.draft(doc)
        with patch.object(purchase_invoice, "skontos", side_effect=RuntimeError("Example")):
            for shown in (doc, draft):
                notes = self.notes(shown)
                self.assertIn(IBAN, notes)
                self.assertIn("Example", notes)
            draft = frappe.get_doc(PURCHASE_INVOICE, draft.name)
            draft.run_method("onload")
            self.assertEqual(draft.get_onload().get("haflinger_unknown_accounts"), [IBAN])


ACCOUNTANT = "buchhaltung@example.com"


class TestSubmit(DraftTestCase):
    def blocking(self, doc) -> list[str]:
        return [row.rule for row in doc.findings if row.flag in ("fatal", "error", "no verdict")]

    def refused(self, draft, reason: str) -> None:
        with self.assertRaisesRegex(frappe.ValidationError, reason):
            frappe.get_doc(PURCHASE_INVOICE, draft.name).submit()

    def checked(self, draft):
        draft = frappe.get_doc(PURCHASE_INVOICE, draft.name)
        draft.haflinger_findings_checked = 1
        draft.save()
        return draft

    def amend(self, draft):
        draft.cancel()
        amended = frappe.copy_doc(draft)
        amended.docstatus = 0
        amended.amended_from = draft.name
        return amended.insert()

    def test_findings_checked(self):
        # Warnings alone don't need the tick: a clean e-invoice, with a warning of the rules.
        doc = self.intake_of(number=self.unique("R"), period=True)
        self.assertEqual([row.rule for row in doc.findings], [])
        warning = {"list": "Official rules", "flag": "warning", "rule": "BR-1", "text": "Example"}
        doc.append("findings", warning).db_insert()
        self.assertEqual(self.blocking(frappe.get_doc(DOCTYPE, doc.name)), [])
        self.draft(doc).submit()
        unreadable = self.intake_of(number=self.unique("R"), period=True, due_date="kein Datum")
        self.assertIn("HAFL-VALUE", self.blocking(unreadable))
        with patch.object(reading, "CHECK_TIME_LIMIT", 0.001):
            unchecked = self.intake_of(number=self.unique("R"), period=True)
        self.assertTrue(self.blocking(unchecked))
        for doc in (unreadable, unchecked):
            draft = self.draft(doc)
            self.refused(draft, "Findings checked")
            # Where it is ticked: on the draft's tab, which its top names too.
            self.refused(draft, "E-Invoice")
            self.assertIn("E-Invoice", self.notes(draft))
            (tick,) = [line for line in self.lines(draft, "haflinger_notes") if line["target"]]
            self.leads_to(tick, draft, "haflinger_findings_checked")
            draft = self.checked(draft)
            self.assertEqual(draft.haflinger_findings_checked_by, "Administrator")
            self.assertTrue(draft.haflinger_findings_checked_on)
            draft.submit()
        meta = frappe.get_meta(PURCHASE_INVOICE)
        for field in ("haflinger_findings_checked_by", "haflinger_findings_checked_on"):
            self.assertTrue(meta.get_field(field).read_only)
        # The amendment needs the tick anew.
        amended = self.amend(draft)
        self.assertFalse(amended.haflinger_findings_checked)
        self.assertFalse(amended.haflinger_findings_checked_by)
        self.refused(amended, "Findings checked")
        self.checked(amended).submit()

    def test_a_reader_is_told_who_may_tick_findings_checked(self):
        doc = self.intake_of(number=self.unique("R"), period=True, due_date="kein Datum")
        draft = self.draft(doc)
        as_reader(self)
        (tick,) = [line for line in self.lines(draft, "haflinger_notes") if line["target"]]
        self.leads_to(tick, draft, "haflinger_findings_checked")
        # No step the reader can't take: who may, by role.
        self.assertNotIn("tick it", tick["message"])
        self.assertIn("Accounts User", tick["hint"])

    def test_the_next_step_follows_the_purchase_invoice(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        self.assertIn("delete the draft", self.next_step(doc))
        draft.submit()
        self.assertEqual(self.next_step(doc), "")
        draft.cancel()
        self.assertIn("cancelled", self.next_step(doc))
        self.assertIn("close the intake", self.next_step(doc))
        self.assertNotIn("delete", self.next_step(doc))
        amended = frappe.copy_doc(draft)
        amended.docstatus, amended.amended_from = 0, draft.name
        amended.insert()
        self.assertIn(amended.name, self.next_step(doc))
        self.assertNotIn("delete the draft", self.next_step(doc))
        amended.submit()
        self.assertEqual(self.next_step(doc), "")

    def test_a_user_who_may_not_delete_the_draft_is_not_told_to(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        self.draft(doc)
        second_company_and_users()
        frappe.set_user(BUYER)
        self.addCleanup(frappe.set_user, "Administrator")
        step = self.next_step(doc)
        self.assertIn("submit", step)
        self.assertIn("ask someone who may delete purchase invoices", step)

    def test_an_intake_with_a_cancelled_invoice_is_closed(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        draft.submit()
        with self.assertRaises(frappe.ValidationError):
            intake.close(doc.name, "Example rejected")
        draft.cancel()
        # The form offers Close for it, and not to read it again.
        self.assertEqual(self.offered(doc), {"close"})
        intake.close(doc.name, "Example rejected")
        doc.reload()
        self.assertEqual((doc.status, doc.purchase_invoice), ("Closed", draft.name))
        with self.assertRaisesRegex(frappe.ValidationError, draft.name):
            intake.read_again(doc.name)
        # Deleted after all, where ERPNext deletes its ledger entries with it, it leaves the
        # intake closed.
        frappe.db.set_single_value("Accounts Settings", "delete_linked_ledger_entries", 1)
        frappe.delete_doc(PURCHASE_INVOICE, draft.name)
        doc.reload()
        self.assertEqual((doc.status, doc.purchase_invoice), ("Closed", None))

    def test_a_closed_intake_whose_invoice_is_booked_after_all(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        draft.submit()
        draft.cancel()
        intake.close(doc.name, "Example rejected")
        amended = frappe.copy_doc(draft)
        amended.docstatus, amended.amended_from = 0, draft.name
        amended.insert()
        amended.submit()
        doc.reload()
        self.assertEqual((doc.status, doc.booked), ("Draft made", 1))
        comments = frappe.get_all(
            "Comment",
            filters={"reference_doctype": DOCTYPE, "reference_name": doc.name},
            pluck="content",
        )
        self.assertTrue(any(amended.name in (comment or "") for comment in comments))

    def test_an_intake_whose_invoice_is_submitted_is_booked(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        self.assertFalse(frappe.db.get_value(DOCTYPE, doc.name, "booked"))
        draft.submit()
        self.assertTrue(frappe.db.get_value(DOCTYPE, doc.name, "booked"))
        draft.cancel()
        self.assertFalse(frappe.db.get_value(DOCTYPE, doc.name, "booked"))
        amended = frappe.copy_doc(draft)
        amended.docstatus, amended.amended_from = 0, draft.name
        amended.insert()
        amended.submit()
        self.assertTrue(frappe.db.get_value(DOCTYPE, doc.name, "booked"))
        # As `bench migrate` marks an intake booked before.
        frappe.db.set_value(DOCTYPE, doc.name, "booked", 0)
        frappe.get_attr("haflinger_saddle.patches.mark_booked_intakes.execute")()
        self.assertTrue(frappe.db.get_value(DOCTYPE, doc.name, "booked"))

    def test_the_user_and_time_are_the_apps_to_record(self):
        draft = self.draft(self.intake_of(number=self.unique("R"), due_date="kein Datum"))
        draft.haflinger_findings_checked = 1
        draft.haflinger_findings_checked_by = "Guest"
        draft.haflinger_findings_checked_on = "2026-01-01 00:00:00"
        draft.save()
        self.assertEqual(draft.haflinger_findings_checked_by, "Administrator")
        self.assertNotEqual(str(draft.haflinger_findings_checked_on), "2026-01-01 00:00:00")
        draft.haflinger_findings_checked = 0
        draft.save()
        self.assertFalse(draft.haflinger_findings_checked_by)

    def test_submit_with_einvoice(self):
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        (row,) = draft.get(kept.TABLE)
        # Gone as only the database can lose it: Frappe deletes it only with the draft.
        frappe.db.delete("File", row.file)
        self.refused(draft, "is missing")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        (row,) = draft.get(kept.TABLE)
        with open(frappe.get_doc("File", row.file).get_full_path(), "ab") as changed:
            changed.write(b" ")
        self.refused(draft, "has changed since it was kept")
        # The amendment of a cancelled one keeps the intake's e-invoice anew, and submits.
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        draft.submit()
        amended = self.amend(draft)
        (row,) = amended.get(kept.TABLE)
        self.assertEqual(row.sha256, doc.e_invoice_sha256)
        attached = frappe.get_doc("File", row.file)
        self.assertEqual((attached.attached_to_name, attached.is_private), (amended.name, 1))
        self.assertEqual(kept.sha256(attached.get_content(encodings=())), row.sha256)
        amended.submit()

    def accountant(self) -> None:
        if not frappe.db.exists("User", ACCOUNTANT):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": ACCOUNTANT,
                    "first_name": "Example",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Accounts User"}],
                }
            ).insert(ignore_permissions=True)
        frappe.set_user(ACCOUNTANT)
        self.addCleanup(frappe.set_user, "Administrator")

    def test_part_numbers(self):
        part_no = self.unique("SP")
        code = item(self.unique("Example Sattelseife"), "Nos")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True, part_no=part_no))
        self.assertFalse(draft.items[0].item_code)
        draft.items[0].item_code = code
        draft.save()
        draft.submit()
        rows = frappe.get_doc("Item", code).supplier_items
        self.assertEqual(
            [(row.supplier, row.supplier_part_no) for row in rows], [(self.seller(), part_no)]
        )
        comments = frappe.get_all(
            "Comment",
            filters={"reference_doctype": "Item", "reference_name": code},
            pluck="content",
        )
        self.assertTrue(any(draft.name in comment and part_no in comment for comment in comments))
        doc = self.intake_of(number=self.unique("R"), period=True, part_no=part_no)
        self.assertEqual(self.draft(doc).items[0].item_code, code)
        # An item with a part number for the supplier keeps it.
        draft = self.draft(
            self.intake_of(number=self.unique("R"), period=True, part_no="SP-ANDERS")
        )
        draft.items[0].item_code = code
        draft.save()
        draft.submit()
        rows = frappe.get_doc("Item", code).supplier_items
        self.assertEqual([row.supplier_part_no for row in rows], [part_no])

    def test_a_part_number_held_as_received_stays_with_its_item(self):
        # As an earlier version stored it, and Frappe keeps a typed one (REQ-003-PRS-NF004).
        part_no = f"X<Y{frappe.generate_hash(length=6)}"
        old = frappe.get_doc("Item", item(self.unique("Example Alt"), "Nos"))
        old.append("supplier_items", {"supplier": self.seller(), "supplier_part_no": part_no})
        old.save()
        self.assertEqual(old.supplier_items[0].supplier_part_no, part_no)
        code = item(self.unique("Example Neu"), "Nos")
        doc = self.intake_of(number=self.unique("R"), period=True, part_no=escape(part_no))
        draft = self.draft(doc)
        self.assertEqual(draft.items[0].item_code, old.name)
        draft.items[0].item_code = code
        draft.save()
        draft.submit()
        self.assertEqual(frappe.get_doc("Item", code).supplier_items, [])
        doc = self.intake_of(number=self.unique("R"), period=True, part_no=escape(part_no))
        self.assertEqual(self.draft(doc).items[0].item_code, old.name)
        # Held escaped, with the line holding it as received, as the reviewer typed it.
        part_no = f"X<Z{frappe.generate_hash(length=6)}"
        escaped = frappe.get_doc("Item", item(self.unique("Example Alt"), "Nos"))
        escaped.append(
            "supplier_items",
            {"supplier": self.seller(), "supplier_part_no": part_no.replace("<", "&lt;")},
        )
        escaped.save()
        code = item(self.unique("Example Neu"), "Nos")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        draft.items[0].haflinger_supplier_part_no = part_no
        draft.items[0].item_code = code
        draft.save()
        draft.submit()
        self.assertEqual(frappe.get_doc("Item", code).supplier_items, [])

    def test_a_part_number_another_item_has_in_other_case_is_learnt(self):
        # Recognition compares exactly: another item's `abc-1` doesn't recognize `ABC-1`.
        part_no = self.unique("sp").upper()
        other = frappe.get_doc("Item", item(self.unique("Example Alt"), "Nos"))
        other.append(
            "supplier_items", {"supplier": self.seller(), "supplier_part_no": part_no.lower()}
        )
        other.save()
        code = item(self.unique("Example Neu"), "Nos")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True, part_no=part_no))
        self.assertFalse(draft.items[0].item_code)
        draft.items[0].item_code = code
        draft.save()
        draft.submit()
        rows = frappe.get_doc("Item", code).supplier_items
        self.assertEqual([row.supplier_part_no for row in rows], [part_no])

    def test_a_part_number_only_a_disabled_item_has_is_learnt(self):
        part_no = self.unique("SP")
        old = frappe.get_doc("Item", item(self.unique("Example Alt"), "Nos"))
        old.append("supplier_items", {"supplier": self.seller(), "supplier_part_no": part_no})
        old.disabled = 1
        old.save()
        code = item(self.unique("Example Neu"), "Nos")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True, part_no=part_no))
        self.assertFalse(draft.items[0].item_code)
        draft.items[0].item_code = code
        draft.save()
        draft.submit()
        rows = frappe.get_doc("Item", code).supplier_items
        self.assertEqual([row.supplier_part_no for row in rows], [part_no])

    def test_a_user_who_may_not_edit_the_item_submits_without_recording(self):
        code = item(self.unique("Example Sattelseife"), "Nos")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True, part_no="SP-1"))
        draft.items[0].item_code = code
        draft.save()
        self.accountant()
        frappe.get_doc(PURCHASE_INVOICE, draft.name).submit()
        frappe.set_user("Administrator")
        self.assertEqual(frappe.get_doc("Item", code).supplier_items, [])

    def test_each_file_kept_is_known_at_once(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        invoice = self.draft(doc)
        (row,) = [row for row in doc.files if row.result == intake_reasons.E_INVOICE]
        doc.append("files", {"file": row.file, "result": intake_reasons.E_INVOICE})
        kept_files = []
        real = kept.keep
        calls = iter((real, None))

        def keep_once(*args, **kwargs):
            if next(calls) is None:
                raise RuntimeError("Example")
            return real(*args, **kwargs)

        with patch.object(kept, "keep", side_effect=keep_once), self.assertRaises(RuntimeError):
            intake_files._keep_e_invoices(doc, invoice, kept_files)
        self.assertEqual(len(kept_files), 1)

    def test_a_part_number_another_item_has_stays_with_it(self):
        part_no = self.unique("SP")
        first = item(self.unique("Example Sattelseife"), "Nos")
        holder = frappe.get_doc("Item", first)
        holder.append("supplier_items", {"supplier": self.seller(), "supplier_part_no": part_no})
        holder.save()
        second = item(self.unique("Example Sattelfett"), "Nos")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True, part_no=part_no))
        self.assertEqual(draft.items[0].item_code, first)
        draft.items[0].item_code = second
        draft.save()
        draft.submit()
        self.assertEqual(frappe.get_doc("Item", second).supplier_items, [])
        doc = self.intake_of(number=self.unique("R"), period=True, part_no=part_no)
        self.assertEqual(self.draft(doc).items[0].item_code, first)

    def test_a_part_number_not_recorded_leaves_no_message(self):
        code = item(self.unique("Example Sattelseife"), "Nos")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True, part_no="SP-2"))
        draft.items[0].item_code = code
        draft.save()
        frappe.clear_messages()

        def refuse(*args, **kwargs):
            frappe.throw("Example refusal")

        with patch("erpnext.stock.doctype.item.item.Item.validate", refuse):
            draft.submit()
        self.assertEqual(draft.docstatus, 1)
        self.assertNotIn("Example refusal", json.dumps(frappe.local.message_log, default=str))
        self.assertEqual(frappe.get_doc("Item", code).supplier_items, [])

    def test_an_amendment_without_the_intakes_e_invoice_is_refused_at_submit(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        draft.submit()
        (row,) = [row for row in doc.files if row.result == intake_reasons.E_INVOICE]
        frappe.db.delete("File", row.file)
        amended = self.amend(draft)
        self.assertEqual(amended.get(kept.TABLE), [])
        self.refused(amended, "has no kept e-invoice")
        # Its record kept, its bytes gone from disk, as a site restored without its files.
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        draft.submit()
        (row,) = [row for row in doc.files if row.result == intake_reasons.E_INVOICE]
        os.remove(frappe.get_doc("File", row.file).get_full_path())
        amended = self.amend(draft)
        self.assertEqual(amended.get(kept.TABLE), [])
        self.refused(amended, "has no kept e-invoice")
        # Or no longer one of the intake's own private files.
        doc = self.intake_of(number=self.unique("R"), period=True)
        draft = self.draft(doc)
        draft.submit()
        (row,) = [row for row in doc.files if row.result == intake_reasons.E_INVOICE]
        frappe.db.set_value("File", row.file, "is_private", 0)
        amended = self.amend(draft)
        self.assertEqual(amended.get(kept.TABLE), [])
        self.refused(amended, "has no kept e-invoice")


class TestWhatWasReceived(DraftTestCase):
    def refused(self, name: str, change, label: str) -> None:
        doc = frappe.get_doc(DOCTYPE, name)
        change(doc)
        with self.assertRaisesRegex(frappe.ValidationError, label):
            doc.save()

    def test_what_was_received_is_the_apps(self):
        drafted = self.intake_of(number=self.unique("R"), period=True, due_date="kein Datum")
        self.assertTrue(drafted.findings and drafted.purchase_invoice)
        changes = (
            (lambda doc: doc.set("findings", []), "Findings"),
            (lambda doc: setattr(doc.findings[0], "flag", "warning"), "Findings"),
            (lambda doc: doc.set("purchase_invoice", None), "Purchase invoice"),
            (lambda doc: doc.set("status", "Closed"), "Status"),
            (lambda doc: doc.set("read_values", "{}"), "What was read"),
            (lambda doc: doc.set("files", []), "Files"),
        )
        for change, label in changes:
            with self.subTest(label):
                self.refused(drafted.name, change, label)
        if not frappe.db.exists("UOM", "Stk"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "Stk"}).insert()
        make_list(codes.UNITS, "2026-12-01", {"H87": [("UOM", "Nos"), ("UOM", "Stk")]})
        waiting = self.intake_of(number=self.unique("R"))
        self.assertEqual([unit.unit_code for unit in waiting.units], ["H87"])
        self.refused(waiting.name, lambda doc: setattr(doc.units[0], "unit_code", "C62"), "Units")
        self.refused(waiting.name, lambda doc: doc.set("units", []), "Units")
        # What the user decides saves, sent as the form sends it, its dates as text.
        sent = json.loads(frappe.as_json(frappe.get_doc(DOCTYPE, waiting.name).as_dict()))
        sent["units"][0]["uom"] = "Stk"
        sent["supplier"] = self.supplier(self.unique("Example Werkstatt"))
        savedocs(json.dumps(sent), "Save")
        self.assertEqual(frappe.get_doc(DOCTYPE, waiting.name).units[0].uom, "Stk")
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        unknown = self.intake_of(number=self.unique("R"), buyer_vat=OTHER_VAT)
        self.assertIsNone(unknown.company)
        sent = json.loads(frappe.as_json(frappe.get_doc(DOCTYPE, unknown.name).as_dict()))
        sent["company"] = COMPANY
        savedocs(json.dumps(sent), "Save")
        self.assertEqual(frappe.get_doc(DOCTYPE, unknown.name).company, COMPANY)
        # Once it doesn't wait, the pick is the app's too.
        intake.close(waiting.name, "Example reason")
        self.refused(waiting.name, lambda doc: setattr(doc.units[0], "uom", "Nos"), "Units")
        # Intakes are made by upload and e-mail alone (REQ-003-PRS-NF003).
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc({"doctype": DOCTYPE, "status": "Received"}).insert()
        made = frappe.get_doc({"doctype": DOCTYPE, "email_sender": "lieferant@example.com"})
        made.read_values = "{}"
        made.flags.ignore_mandatory = True
        with self.assertRaisesRegex(frappe.ValidationError, "What was read"):
            made.insert(ignore_permissions=True)

    def test_files_are_deleted_only_with_their_record(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        doc = self.intake_of(number=self.unique("R"), buyer_vat=OTHER_VAT)
        (row,) = [row for row in doc.files if row.result == intake_reasons.E_INVOICE]
        with self.assertRaisesRegex(frappe.ValidationError, "intake"):
            frappe.delete_doc("File", row.file)
        # Attached to another record, it is still the intake's, and so are its bytes.
        with self.assertRaisesRegex(frappe.ValidationError, "intake"):
            frappe.client.set_value("File", row.file, "attached_to_doctype", "Company")
        frappe.db.set_value(
            "File", row.file, {"attached_to_doctype": "ToDo", "attached_to_name": None}
        )
        with self.assertRaisesRegex(frappe.ValidationError, "intake"):
            frappe.delete_doc("File", row.file)
        frappe.db.set_value(
            "File", row.file, {"attached_to_doctype": DOCTYPE, "attached_to_name": doc.name}
        )
        # A file a user attached beside the intake's is the user's to delete.
        beside = frappe.get_doc(
            {
                "doctype": "File",
                "file_name": "notiz.txt",
                "content": b"Example",
                "is_private": 1,
                "attached_to_doctype": DOCTYPE,
                "attached_to_name": doc.name,
            }
        ).insert()
        frappe.delete_doc("File", beside.name)
        frappe.delete_doc(DOCTYPE, doc.name)
        self.assertFalse(frappe.db.exists("File", row.file))
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        (row,) = draft.get(kept.TABLE)
        with self.assertRaisesRegex(frappe.ValidationError, "kept e-invoice"):
            frappe.delete_doc("File", row.file)
        with self.assertRaisesRegex(frappe.ValidationError, "kept e-invoice"):
            frappe.client.set_value("File", row.file, "attached_to_name", "Example")
        # Nor is it made public (REQ-001-PRS-F006).
        with self.assertRaisesRegex(frappe.ValidationError, "kept e-invoice"):
            frappe.client.set_value("File", row.file, "is_private", 0)
        self.assertEqual(frappe.db.get_value("File", row.file, "is_private"), 1)
        frappe.delete_doc(PURCHASE_INVOICE, draft.name)
        self.assertFalse(frappe.db.exists("File", row.file))

    def test_what_an_amendment_amends_stays(self):
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        draft.submit()
        draft.cancel()
        amended = frappe.copy_doc(draft)
        amended.docstatus = 0
        amended.amended_from = draft.name
        amended.insert()
        with self.assertRaisesRegex(frappe.ValidationError, "Amended From"):
            frappe.client.set_value(PURCHASE_INVOICE, amended.name, "amended_from", "")
        # Nor to another cancelled invoice, whose intake's e-invoice it would take.
        other = self.draft(self.intake_of(number=self.unique("R"), period=True))
        other.submit()
        other.cancel()
        with self.assertRaisesRegex(frappe.ValidationError, "Amended From"):
            frappe.client.set_value(PURCHASE_INVOICE, amended.name, "amended_from", other.name)

    def test_a_kept_e_invoice_stays_with_its_submitted_or_cancelled_invoice(self):
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        draft.submit()
        (row,) = draft.get(kept.TABLE)
        other = self.draft(self.intake_of(number=self.unique("R"), period=True))
        (other_row,) = other.get(kept.TABLE)
        changes = (
            ("is_private", 0),
            ("attached_to_name", other.name),
            ("file_url", other_row.file_url),
            ("content_hash", frappe.db.get_value("File", other_row.file, "content_hash")),
        )
        meta = frappe.get_meta(PURCHASE_INVOICE)
        # Since version 16.60, Frappe refuses it first for a submitted invoice that protects its
        # attachments; the app also where an administrator switched that off.
        for stage in ("submitted", "unprotected", "cancelled"):
            if stage == "cancelled":
                draft.cancel()
            protected = 0 if stage == "unprotected" else meta.protect_attached_files
            refused = "kept e-invoice" if stage == "unprotected" else "kept e-invoice|protected"
            for field, value in changes:
                with (
                    self.subTest(stage=stage, field=field),
                    patch.object(meta, "protect_attached_files", protected),
                    self.assertRaisesRegex(frappe.ValidationError, refused),
                ):
                    # As the form sends it, a 0 too.
                    frappe.client.set_value("File", row.file, {field: value})
        stored = frappe.get_doc("File", row.file)
        self.assertEqual((stored.attached_to_name, stored.is_private), (draft.name, 1))
        # Frappe moves every File of one hash with the one made public: none takes its hash. On
        # insert, Frappe gives a File the hash of its bytes.
        mine = frappe.get_doc(
            {"doctype": "File", "file_name": "notiz.txt", "content": b"Example", "is_private": 1}
        ).insert()
        held = frappe.db.get_value("File", row.file, "content_hash")
        # The database compares hashes without regard to letter case.
        for taken in (held, held.upper()):
            with (
                self.subTest(taken=taken),
                self.assertRaisesRegex(frappe.ValidationError, "kept e-invoice"),
            ):
                frappe.client.set_value("File", mine.name, {"content_hash": taken})

    def test_an_amendment_of_an_invoice_elsewhere_is_refused(self):
        second_company_and_users()
        self.addCleanup(frappe.set_user, "Administrator")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        draft.submit()
        draft.cancel()
        # As though another company's: its user may read it, the buyer of the first may not.
        draft.db_set("company", SECOND_COMPANY)
        for user in ("Administrator", BUYER):
            with self.subTest(user=user):
                frappe.set_user(user)
                amendment = frappe.copy_doc(draft)
                amendment.update({"docstatus": 0, "amended_from": draft.name, "company": COMPANY})
                with self.assertRaisesRegex(frappe.ValidationError, "amends"):
                    amendment.insert()
        # Nor is a saved draft made to amend it later.
        frappe.set_user("Administrator")
        code = item("Example Sattelpflege", "Nos")
        frappe.set_user(BUYER)
        plain = frappe.get_doc(
            {
                "doctype": PURCHASE_INVOICE,
                "company": COMPANY,
                "supplier": draft.supplier,
                "items": [{"item_code": code, "qty": 1, "rate": 10}],
            }
        ).insert()
        with self.assertRaisesRegex(frappe.ValidationError, "amends"):
            frappe.client.set_value(PURCHASE_INVOICE, plain.name, "amended_from", draft.name)
        frappe.set_user("Administrator")
        self.assertFalse(frappe.db.exists(PURCHASE_INVOICE, {"amended_from": draft.name}))

    def test_an_amendment_of_an_invoice_its_user_may_not_read_is_refused(self):
        second_company_and_users()
        self.addCleanup(frappe.set_user, "Administrator")
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        draft.submit()
        draft.cancel()
        # Of the buyer's company, but of a supplier the buyer may not see.
        allowed = self.supplier(self.unique("Example Erlaubt"))
        frappe.get_doc(
            {
                "doctype": "User Permission",
                "user": BUYER,
                "allow": "Supplier",
                "for_value": allowed,
                "apply_to_all_doctypes": 0,
                "applicable_for": PURCHASE_INVOICE,
            }
        ).insert(ignore_permissions=True)
        frappe.set_user(BUYER)
        amendment = frappe.copy_doc(draft)
        amendment.update({"docstatus": 0, "amended_from": draft.name, "supplier": allowed})
        with self.assertRaisesRegex(frappe.ValidationError, "amends"):
            amendment.insert()

    def test_an_amendment_stays_in_the_company_of_the_invoice_it_amends(self):
        second_company_and_users()
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        draft.submit()
        draft.cancel()
        amendment = frappe.copy_doc(draft)
        amendment.update({"docstatus": 0, "amended_from": draft.name})
        amendment.insert()
        # ERPNext may refuse another company's accounts first; the app refuses the company.
        amendment.company = SECOND_COMPANY
        with self.assertRaisesRegex(frappe.ValidationError, "amends"):
            intake.amends_the_same(amendment)

    def test_the_drafts_kept_rows_are_the_apps(self):
        draft = self.draft(self.intake_of(number=self.unique("R"), period=True))
        draft.get(kept.TABLE)[0].sha256 = "0" * 64
        with self.assertRaisesRegex(frappe.ValidationError, "Kept e-invoices"):
            draft.save()


class TestGerman(DraftTestCase):
    """What the app writes on an intake, in the language of whoever writes it: for a background
    job, Frappe's language for the user who queued it (REQ-001-PRS-NF004)."""

    def setUp(self):
        super().setUp()
        self.in_language("de")

    def test_an_intake_read_in_german_gets_its_draft_with_its_e_invoice(self):
        doc = self.intake_of(number=self.unique("R"))
        self.assertEqual(self.results(doc), {"rechnung.xml": "E-Rechnung"})
        self.assertEqual(len(self.draft(doc).get(kept.TABLE)), 1)

    def test_the_e_invoice_is_kept_whatever_its_result_says(self):
        # As where the German of "E-invoice" changed since the intake was read.
        with patch.object(intake_job, "_draft_at_once"):
            doc = self.intake_of(number=self.unique("R"))
        doc.files[0].db_set("result", "E-Rechnungsdatei")
        self.assertEqual(len(self.draft(self.create_draft(doc)).get(kept.TABLE)), 1)
        # A file read before files were marked, its result in English.
        with patch.object(intake_job, "_draft_at_once"):
            earlier = self.intake_of(number=self.unique("R"))
        earlier.files[0].db_set("e_invoice", 0)
        earlier.files[0].db_set("result", "E-invoice")
        self.assertEqual(len(self.draft(self.create_draft(earlier)).get(kept.TABLE)), 1)

    def test_a_reason_is_recognized_as_stored_escaped_or_not(self):
        for stored in (
            intake_reasons.TIME_UP,
            intake_common._text(intake_reasons.TIME_UP),
            "die Zeit zum Lesen war abgelaufen, bevor der Entwurf erstellt war",
        ):
            with self.subTest(stored):
                self.assertTrue(intake_reasons._written(stored, intake_reasons.TIME_UP))
        self.assertFalse(intake_reasons._written(None, intake_reasons.TIME_UP))

    def test_an_intake_read_in_german_waits_in_german(self):
        with patch.object(intake_job, "_draft_at_once"):
            doc = self.intake_of(number=self.unique("R"))
        self.assertEqual((doc.status, doc.reason), ("Waiting", "noch kein Entwurf erstellt"))
        intake.create_draft(doc.name)
        doc.reload()
        self.assertEqual(doc.status, DRAFT_MADE)

    def test_the_scheduler_writes_in_german(self):
        stopped = self.marked(self.received(("rechnung.xml", ubl_invoice())), minutes_ago=16)
        lost = self.received(("rechnung.xml", ubl_invoice()))
        self.ago(lost, 11)
        with patch("frappe.enqueue"):
            intake.find_stopped()
        stopped.reload()
        self.assertEqual((stopped.status, stopped.reason), ("Failed", "Lesen abgebrochen"))
        said = {"rechnung.xml": "nicht gelesen: Lesen abgebrochen"}
        self.assertEqual(self.results(stopped), said)
        self.assertEqual(frappe.db.get_value(DOCTYPE, lost.name, "reason"), "erneut eingereiht")
        # Queued again in German, and still not started 11 minutes later.
        self.ago(lost, 11)
        with patch("frappe.enqueue") as enqueue:
            intake.find_stopped()
        enqueue.assert_not_called()
        lost.reload()
        self.assertEqual((lost.status, lost.reason), ("Failed", "Lesen nicht begonnen"))
        # Read in English, the next step is the one for a reading that stopped.
        self.in_language("en")
        for doc in (stopped, lost):
            self.assertIn("The reading stopped or didn't start", self.next_step(doc))

    def test_a_draft_the_mapping_refuses_waits_in_german(self):
        doc = self.intake_of(number=self.unique("R"), currency="XXX")
        self.assertEqual(doc.status, "Waiting")
        self.assertEqual(
            doc.draft_reason,
            "das kann der Entwurf nicht übernehmen: Keine aktivierte Währung hat den Code "
            "„XXX“ (BT-5, Währung)",
        )

    def test_the_mappings_notes_on_a_draft_are_german(self):
        doc = self.intake_of(number=self.unique("R"), price="3.33", line_amount="10.00")
        self.assertIn(
            "Der Einzelpreis 3.33 ist der Nettobetrag 10.00 je Menge 3.000, gerundet (BT-131, "
            "Einzelpreis, Zeile 1)",
            doc.draft_warnings,
        )
        terms = (
            term(None, date(2099, 1, 15), Decimal("100.00")),
            term(None, date(2099, 2, 15), Decimal("100.00")),
        )
        doc, _ = TestDraft.drafted_with(self, payment_schedule=terms)
        self.assertIn(
            "Die Zahlungsbedingungen (BT-9, BT-X-275) sind nicht der Zahlungsplan, da sie sich "
            "zu 200.00 summieren, nicht zum Gesamtbetrag (BT-112) 300.00",
            doc.draft_warnings,
        )

    def test_the_readings_own_words_are_german(self):
        # Haflinger's reason stays as Haflinger wrote it.
        reason = "Example reason"
        for error, said in (
            (
                reading.Refused(f"the PDF's embedded invoice: {reason}"),
                f"abgelehnt: die in der PDF eingebettete Rechnung: {reason}",
            ),
            (
                reading.Refused("the PDF's embedded invoice is a PDF itself"),
                "abgelehnt: die in der PDF eingebettete Rechnung ist selbst eine PDF",
            ),
            (
                reading.TooLarge("what was read is larger than 4 MB"),
                "zu groß: das Gelesene ist größer als 4 MB",
            ),
            (reading.OutOfTime(reason), f"nicht gelesen: Zeitlimit: {reason}"),
        ):
            with self.subTest(said), patch.object(reading, "read_file", side_effect=error):
                doc = self.read(self.received(("rechnung.pdf", plain_pdf())))
                self.assertEqual(self.results(doc), {"rechnung.pdf": said})
                self.assertEqual(doc.status, "Failed")
                self.assertNotIn(doc.reason, ("too large", "time limit"))
        for text, said in (
            ("no time was left for it", "dafür blieb keine Zeit"),
            ("the time limit ended it", "vom Zeitlimit beendet"),
        ):
            found = {"list": "Official rules", "flag": "no verdict", "text": text}
            self.assertTrue(intake_job._finding(found)["text"].endswith(f": {said}"))
