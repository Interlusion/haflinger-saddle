"""The kept e-invoice of a sales invoice handed out: downloaded as kept, without being made
again, also once the invoice is cancelled (REQ-002-PRS-F007), and given to ERPNext's e-mail
dialog to select, with the print only beside the XML of an invoice whose ZUGFeRD PDF couldn't be
made (REQ-002-PRS-F015)."""

import json
import os
from unittest.mock import patch

import frappe
from frappe.core.doctype.communication.email import make

from haflinger_saddle import hand_out
from haflinger_saddle.tests.test_submit import LEITWEG_ID, SubmitTestCase


class HandOutTestCase(SubmitTestCase):
    def downloaded(self, invoice) -> frappe._dict:
        """The response to the download of the invoice's e-invoice."""
        frappe.local.response = frappe._dict()
        hand_out.download(invoice.name)
        return frappe.local.response

    def given(self, invoice) -> dict | None:
        """What the form is given for the e-mail dialog to select, as it loads the invoice."""
        return hand_out.email_selection(invoice.name)


class TestDownload(HandOutTestCase):
    # REQ-002-D031
    def test_download(self):
        invoice = self.sales_invoice()
        invoice.submit()
        name, content = self.kept_file(invoice)
        frappe.db.set_value("Address", self.customer_address, "address_line1", "Neuer Weg 9")
        with (
            patch("haflinger_saddle.submit.write_cii", side_effect=AssertionError("made again")),
            patch("haflinger_saddle.submit.zugferd_pdf", side_effect=AssertionError("made again")),
        ):
            response = self.downloaded(invoice)
            self.assertEqual(response.type, "download")
            self.assertEqual(response.filename, name)
            self.assertEqual(response.filecontent, content)
            invoice.reload()
            invoice.cancel()
            self.assertEqual(self.downloaded(invoice).filecontent, content)

    # REQ-001-D080
    # REQ-002-D032
    def test_a_user_who_may_not_read_the_invoice_gets_nothing(self):
        invoice = self.sales_invoice()
        invoice.submit()
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            self.downloaded(invoice)

    def test_an_invoice_without_an_e_invoice_offers_none(self):
        self.profile("None")
        invoice = self.sales_invoice()
        invoice.submit()
        with self.assertRaises(frappe.ValidationError):
            self.downloaded(invoice)

    def test_a_kept_e_invoice_gone_is_reported_and_nothing_handed_out(self):
        invoice = self.sales_invoice()
        invoice.submit()
        invoice.reload()
        (row,) = invoice.get("haflinger_kept_e_invoices")
        os.remove(frappe.get_doc("File", row.file).get_full_path())
        response = self.downloaded(invoice)
        self.assertNotEqual(response.get("type"), "download")
        self.assertIsNone(response.get("filecontent"))
        self.assertIn("missing", self.messages())


class TestEmailDialog(HandOutTestCase):
    def setUp(self):
        super().setUp()
        # Where e-mails go out from; in a test, Frappe queues them without connecting.
        frappe.get_doc(
            {
                "doctype": "Email Account",
                "email_account_name": "Example Outgoing",
                "email_id": "rechnung@example.com",
                "enable_outgoing": 1,
                "default_outgoing": 1,
                "smtp_server": "smtp.example.com",
            }
        ).insert()

    def sent(self, invoice, attachments: list[str]) -> list[bytes]:
        """The bytes of the files attached to the e-mail queued from the invoice's dialog."""
        sent = make(
            doctype="Sales Invoice",
            name=invoice.name,
            recipients="einkauf@example.com",
            subject=f"Sales Invoice: {invoice.name}",
            content="Example message",
            send_email=True,
            attachments=attachments,
        )
        (queued,) = frappe.get_all(
            "Email Queue", filters={"communication": sent["name"]}, pluck="attachments"
        )
        files = [frappe.get_doc("File", a["fid"]) for a in json.loads(queued)]
        self.sent_files = [file.name for file in files]
        self.sent_names = [file.file_name for file in files]
        return [file.get_content(encodings=()) for file in files]

    # REQ-002-D090
    def test_an_accounts_user_sends_it_under_its_name(self):
        invoice = self.sales_invoice()
        invoice.submit()
        name, content = self.kept_file(invoice)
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
        self.assertEqual(self.sent(invoice, [self.given(invoice)["file"]]), [content])
        self.assertEqual(self.sent_names, [name])

    # REQ-002-D090
    def test_en_16931_selects_the_zugferd_pdf_and_not_the_print(self):
        invoice = self.sales_invoice()
        invoice.submit()
        name, content = self.kept_file(invoice)
        given = self.given(invoice)
        self.assertEqual(given["attach_print"], False)
        self.assertEqual(frappe.db.get_value("File", given["file"], "file_name"), name)
        self.assertEqual(self.sent(invoice, [given["file"]]), [content])
        self.assertEqual(self.sent_names, [name])

    # REQ-002-D091
    def test_xrechnung_selects_the_xml_and_not_the_print(self):
        # The print isn't kept, and the customer reads the XML with software.
        self.profile("XRechnung", LEITWEG_ID)
        invoice = self.sales_invoice()
        invoice.submit()
        name, content = self.kept_file(invoice)
        given = self.given(invoice)
        self.assertEqual(given["attach_print"], False)
        self.assertEqual(frappe.db.get_value("File", given["file"], "file_name"), name)
        # Frappe hands the copy of a text file on as text, not as bytes.
        self.assertEqual(self.sent(invoice, [given["file"]]), [content])
        self.assertEqual(self.sent_names, [name])

    # REQ-002-D092
    def test_en_16931_without_its_zugferd_pdf_selects_the_xml_and_the_print(self):
        # The customer expects a readable invoice, which then only the print gives.
        invoice = self.sales_invoice()
        with patch("haflinger_saddle.zugferd.GHOSTSCRIPT", "haflinger-saddle-no-such-program"):
            invoice.submit()
        name, content = self.kept_file(invoice)
        self.assertTrue(name.endswith(".xml"))
        given = self.given(invoice)
        self.assertEqual(given["attach_print"], True)
        self.assertEqual(frappe.db.get_value("File", given["file"], "file_name"), name)
        self.assertEqual(self.sent(invoice, [given["file"]]), [content])
        self.assertEqual(self.sent_names, [name])

    # REQ-001-D051
    def test_an_invoice_e_mailed_twice_keeps_its_e_invoice_to_itself(self):
        # Frappe points a copy at the file it was made from where another File has its bytes,
        # as the first e-mail's copy has.
        self.profile("XRechnung", LEITWEG_ID)
        invoice = self.sales_invoice()
        invoice.submit()
        name, content = self.kept_file(invoice)
        invoice.reload()
        (row,) = invoice.get("haflinger_kept_e_invoices")
        kept_url = frappe.db.get_value("File", row.file, "file_url")
        copies = []
        for _ in range(2):
            self.assertEqual(self.sent(invoice, [row.file]), [content])
            self.assertEqual(self.sent_names, [name])
            copies += self.sent_files
        self.assertEqual(len(set(copies)), 2)
        for name in copies:
            copy = frappe.get_doc("File", name)
            self.assertNotEqual(copy.file_url, kept_url)
            frappe.delete_doc("File", name)
            # What Frappe does once the deletion is committed, which a test never is.
            copy._delete_file_on_disk()
        self.assertEqual(frappe.get_doc("File", row.file).get_content(encodings=()), content)

    # REQ-002-D093
    def test_an_error_in_naming_the_copy_leaves_the_e_mail_sent(self):
        invoice = self.sales_invoice()
        invoice.submit()
        name, content = self.kept_file(invoice)
        given = self.given(invoice)

        def refuse(*args):
            frappe.throw("Example failure")

        with patch("haflinger_saddle.kept.sha256", side_effect=refuse):
            self.assertEqual(self.sent(invoice, [given["file"]]), [content])
        self.assertNotEqual(self.sent_names, [name])
        # Not shown, as the e-mail went out; logged, naming the copy.
        self.assertNotIn("Example failure", self.messages())
        logged = {"error": ("like", "%Example failure%"), "reference_doctype": "File"}
        self.assertTrue(frappe.db.exists("Error Log", logged))

    # REQ-002-D094
    def test_without_an_e_invoice_the_dialog_is_as_erpnext_has_it(self):
        self.profile("None")
        invoice = self.sales_invoice()
        invoice.submit()
        self.assertIsNone(self.given(invoice))
        draft = self.sales_invoice()
        self.assertIsNone(self.given(draft))

    # REQ-002-D095
    def test_a_kept_e_invoice_changed_on_disk_is_reported(self):
        invoice = self.sales_invoice()
        invoice.submit()
        invoice.reload()
        (row,) = invoice.get("haflinger_kept_e_invoices")
        with open(frappe.get_doc("File", row.file).get_full_path(), "ab") as kept_file:
            kept_file.write(b"% changed")
        self.assertEqual(self.given(invoice)["file"], row.file)
        self.assertIn("changed", self.messages())

    # REQ-002-D095
    def test_a_kept_e_invoice_gone_is_reported_and_not_given(self):
        invoice = self.sales_invoice()
        invoice.submit()
        invoice.reload()
        (row,) = invoice.get("haflinger_kept_e_invoices")
        os.remove(frappe.get_doc("File", row.file).get_full_path())
        self.assertIsNone(self.given(invoice))
        self.assertIn("missing", self.messages())

    # REQ-001-D080
    # REQ-002-D096
    def test_a_user_who_may_not_read_the_invoice_gets_nothing(self):
        invoice = self.sales_invoice()
        invoice.submit()
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            self.given(invoice)

    # REQ-002-D094
    def test_a_cancelled_invoice_gives_nothing(self):
        invoice = self.sales_invoice()
        invoice.submit()
        invoice.cancel()
        self.assertIsNone(self.given(invoice))
