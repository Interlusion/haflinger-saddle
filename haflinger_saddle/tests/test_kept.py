"""The e-invoice kept with its document (REQ-001-PRS-F005), protected once the document is
submitted (REQ-001-PRS-F006), readable only through the document's permissions
(REQ-001-PRS-NF002), with its checksum recorded and checked when it is handed out
(REQ-001-PRS-F007)."""

import hashlib
import os
import time

import frappe
from frappe.tests import IntegrationTestCase

from haflinger_saddle import kept
from haflinger_saddle.tests.test_code_lists import remove_files_written_since

COMPANY = "Example GmbH"
INVOICES = ("Sales Invoice", "Purchase Invoice")
# An e-invoice as handed out: UTF-8 XML.
HANDED_OUT = b'<?xml version="1.0" encoding="UTF-8"?>\n<rsm:CrossIndustryInvoice/>\n'
# An e-invoice as received: a byte order mark, CRLF and a byte that isn't UTF-8, all kept.
RECEIVED = b'\xef\xbb\xbf<?xml version="1.0"?>\r\n<Invoice>M\xfcller</Invoice>\r\n'


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def private_files() -> set[str]:
    return set(os.listdir(frappe.get_site_path("private", "files")))


def on_disk(file: str) -> bytes:
    with open(frappe.get_doc("File", file).get_full_path(), "rb") as stored:
        return stored.read()


def record(doctype: str, name: str, values: dict) -> str:
    if not frappe.db.exists(doctype, name):
        frappe.get_doc({"doctype": doctype, **values}).insert()
    return name


def sales_invoice(*, submit: bool = False):
    invoice = frappe.get_doc(
        {
            "doctype": "Sales Invoice",
            "company": COMPANY,
            "customer": record("Customer", "Example AG", {"customer_name": "Example AG"}),
            "items": [{"item_code": item(), "qty": 1, "rate": 100}],
        }
    ).insert()
    if submit:
        invoice.submit()
    return invoice


def purchase_invoice(*, submit: bool = False):
    invoice = frappe.get_doc(
        {
            "doctype": "Purchase Invoice",
            "company": COMPANY,
            "supplier": record("Supplier", "Example KG", {"supplier_name": "Example KG"}),
            "items": [{"item_code": item(), "qty": 1, "rate": 100}],
        }
    ).insert()
    if submit:
        invoice.submit()
    return invoice


def item() -> str:
    return record(
        "Item",
        "Example service",
        {
            "item_code": "Example service",
            "item_group": "Services",
            "stock_uom": "Nos",
            "is_stock_item": 0,
        },
    )


def user(email: str, role: str) -> str:
    return record(
        "User",
        email,
        {
            "email": email,
            "first_name": role,
            "send_welcome_email": 0,
            "roles": [{"role": role}],
        },
    )


class TestKept(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        # Files written stay on disk when the database is rolled back (as in test_code_lists).
        self.addCleanup(remove_files_written_since, time.time())
        frappe.db.savepoint("kept")
        self.addCleanup(frappe.db.rollback, save_point="kept")
        self.addCleanup(frappe.set_user, frappe.session.user)
        # A report asks the request to commit; no test leaves that behind.
        self.addCleanup(frappe.local.flags.pop, "commit", None)
        # The invoices submitted here hold too little for an e-invoice (REQ-002-PRS-F002).
        frappe.db.set_single_value("Haflinger Saddle Settings", "default_e_invoice_profile", "None")

    # REQ-001-PRS-F005

    # REQ-001-D039, REQ-001-D040
    def test_the_e_invoice_handed_out_is_kept_as_a_private_file_byte_for_byte(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "ACC-SINV-1.xml")
        self.assertEqual(sha256(on_disk(file.name)), sha256(HANDED_OUT))
        self.assertTrue(file.is_private)
        self.assertEqual(
            (file.attached_to_doctype, file.attached_to_name), (invoice.doctype, invoice.name)
        )

    # REQ-001-D039, REQ-001-D040
    def test_the_e_invoice_received_is_kept_as_a_private_file_byte_for_byte(self):
        invoice = purchase_invoice()
        file = kept.keep(invoice, RECEIVED, "invoice.xml")
        self.assertEqual(sha256(on_disk(file.name)), sha256(RECEIVED))
        self.assertTrue(file.is_private)
        self.assertEqual(
            (file.attached_to_doctype, file.attached_to_name), (invoice.doctype, invoice.name)
        )

    def test_the_e_invoice_is_written_to_disk_once(self):
        before = private_files()
        file = kept.keep(purchase_invoice(), RECEIVED, "invoice.xml")
        self.assertEqual(private_files() - before, {os.path.basename(file.file_url)})

    def test_an_e_invoice_kept_in_a_transaction_rolled_back_leaves_no_file(self):
        file = kept.keep(purchase_invoice(), RECEIVED, "invoice.xml")
        # What Frappe runs once a transaction is rolled back.
        frappe.db.after_rollback.run()
        self.assertFalse(os.path.exists(file.get_full_path()))

    def test_a_file_name_with_a_slash_is_kept_without_it(self):
        file = kept.keep(purchase_invoice(), RECEIVED, "Rechnung 05/2026.xml")
        self.assertEqual(file.file_name, "Rechnung 052026.xml")
        self.assertEqual(on_disk(file.name), RECEIVED)

    # REQ-001-D041
    def test_another_file_attached_leaves_the_kept_one_as_it_was(self):
        invoice = purchase_invoice()
        file = kept.keep(invoice, RECEIVED, "invoice.xml")
        other = frappe.get_doc(
            {
                "doctype": "File",
                "file_name": "invoice.xml",
                "content": b"<Invoice>another</Invoice>",
                "is_private": 1,
                "attached_to_doctype": invoice.doctype,
                "attached_to_name": invoice.name,
            }
        ).insert()
        self.assertNotEqual(other.file_url, frappe.db.get_value("File", file.name, "file_url"))
        self.assertEqual(on_disk(file.name), RECEIVED)

    def test_the_kept_e_invoice_has_a_file_of_its_own_where_another_has_the_same_bytes(self):
        other = frappe.get_doc(
            {"doctype": "File", "file_name": "mail.xml", "content": RECEIVED, "is_private": 1}
        ).insert()
        file = kept.keep(purchase_invoice(), RECEIVED, "invoice.xml")
        self.assertNotEqual(file.file_url, other.file_url)
        # The other made public moves its own file only.
        other.is_private = 0
        other.save()
        file.reload()
        self.assertTrue(file.is_private)
        self.assertEqual(on_disk(file.name), RECEIVED)

    # REQ-001-D042
    def test_a_new_e_invoice_for_the_same_document_is_a_new_file(self):
        invoice = purchase_invoice()
        first = kept.keep(invoice, RECEIVED, "invoice.xml")
        second = kept.keep(invoice, HANDED_OUT, "invoice.xml")
        self.assertNotEqual(first.file_url, second.file_url)
        self.assertEqual(on_disk(first.name), RECEIVED)
        self.assertEqual(on_disk(second.name), HANDED_OUT)

    # REQ-001-PRS-F006

    # REQ-001-D049
    def test_the_invoices_protect_their_attachments(self):
        for doctype in INVOICES:
            self.assertTrue(frappe.get_meta(doctype).protect_attached_files, doctype)

    # REQ-001-D046
    def test_the_kept_e_invoice_of_a_submitted_invoice_cant_be_deleted_by_anyone(self):
        frappe.set_user("Administrator")
        for invoice in (sales_invoice(submit=True), purchase_invoice(submit=True)):
            file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
            with self.assertRaises(frappe.ValidationError):
                frappe.delete_doc("File", file.name)
            self.assertTrue(frappe.db.exists("File", file.name), invoice.doctype)

    # REQ-001-D047, REQ-001-D048
    def test_once_cancelled_only_who_may_delete_the_invoice_may_delete_it(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
        invoice.cancel()
        accounts_user = user("accounts-user@example.com", "Accounts User")
        accounts_manager = user("accounts-manager@example.com", "Accounts Manager")
        frappe.set_user(accounts_user)
        with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
            frappe.delete_doc("File", file.name)
        self.assertTrue(frappe.db.exists("File", file.name))
        frappe.set_user(accounts_manager)
        frappe.delete_doc("File", file.name)
        self.assertFalse(frappe.db.exists("File", file.name))

    # REQ-001-PRS-NF002

    # REQ-001-D082
    def test_whoever_kept_the_e_invoice_reads_it_only_through_the_invoice(self):
        invoice = sales_invoice(submit=True)
        accounts_user = user("accounts-user@example.com", "Accounts User")
        frappe.set_user(accounts_user)
        file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
        frappe.set_user("Administrator")
        frappe.get_doc("User", accounts_user).remove_roles("Accounts User")
        self.assertFalse(frappe.has_permission("File", "read", doc=file.name, user=accounts_user))

    # REQ-001-PRS-F007

    # REQ-001-D056
    def test_the_checksum_of_the_e_invoice_handed_out_and_received_is_recorded(self):
        for invoice, data in (
            (sales_invoice(submit=True), HANDED_OUT),
            (purchase_invoice(), RECEIVED),
        ):
            file = kept.keep(invoice, data, "invoice.xml")
            invoice.reload()
            rows = invoice.get(kept.TABLE)
            self.assertEqual(len(rows), 1, invoice.doctype)
            self.assertEqual(rows[0].file, file.name)
            self.assertEqual(rows[0].sha256, sha256(data))

    def test_the_row_kept_on_a_submitted_invoice_is_submitted_with_it(self):
        invoice = sales_invoice(submit=True)
        kept.keep(invoice, HANDED_OUT, "invoice.xml")
        self.assertEqual(
            frappe.get_all(kept.ROW, filters={"parent": invoice.name}, pluck="docstatus"), [1]
        )

    def test_the_kept_e_invoices_are_on_a_tab_of_their_own_before_the_connections(self):
        for doctype in INVOICES:
            fields = [field.fieldname for field in frappe.get_meta(doctype).fields]
            meta = frappe.get_meta(doctype)
            tab = fields.index(kept.TABLE) - 1
            self.assertEqual(meta.fields[tab].fieldtype, "Tab Break", doctype)
            # The next tab is Connections, after the tick of REQ-003-PRS-F022 on a purchase invoice.
            following = [
                field for field in meta.fields[tab + 1 :] if field.fieldtype == "Tab Break"
            ]
            self.assertEqual(following[0].fieldname, "connections_tab", doctype)

    # REQ-001-D058
    def test_the_rows_are_the_apps(self):
        invoice = sales_invoice()
        kept.keep(invoice, HANDED_OUT, "invoice.xml")
        for change in (
            lambda doc: setattr(doc.get(kept.TABLE)[0], "sha256", "0" * 64),
            lambda doc: doc.set(kept.TABLE, []),
        ):
            doc = frappe.get_doc(invoice.doctype, invoice.name)
            change(doc)
            with self.assertRaisesRegex(frappe.ValidationError, "Kept e-invoices"):
                doc.save()
        # A save that leaves them as they are goes through.
        frappe.get_doc(invoice.doctype, invoice.name).save()

    # REQ-001-D057
    def test_the_checksum_is_read_only_in_the_form(self):
        frappe.set_user(user("system-manager@example.com", "System Manager"))
        for doctype in INVOICES:
            self.assertTrue(frappe.get_meta(doctype).get_field(kept.TABLE).read_only, doctype)
        for field in frappe.get_meta(kept.ROW).fields:
            self.assertTrue(field.read_only or field.hidden, field.fieldname)

    def test_a_copy_or_amendment_of_the_invoice_has_no_kept_e_invoice(self):
        invoice = sales_invoice(submit=True)
        kept.keep(invoice, HANDED_OUT, "invoice.xml")
        invoice.reload()
        copy = frappe.copy_doc(invoice).insert()
        self.assertEqual(copy.get(kept.TABLE), [])
        invoice.cancel()
        # The form's Amend copies the table as it stands.
        amendment = frappe.copy_doc(invoice)
        amendment.amended_from = invoice.name
        amendment.docstatus = 0
        amendment.insert()
        self.assertEqual(amendment.get(kept.TABLE), [])

    def test_an_amendment_takes_over_the_other_attachments_but_no_kept_e_invoice(self):
        for doctype, make in zip(INVOICES, (sales_invoice, purchase_invoice), strict=True):
            with self.subTest(doctype=doctype):
                invoice = make()
                note = frappe.get_doc(
                    {
                        "doctype": "File",
                        "file_name": "note.txt",
                        "content": b"A note",
                        "is_private": 1,
                        "attached_to_doctype": doctype,
                        "attached_to_name": invoice.name,
                    }
                ).insert()
                invoice.submit()
                file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
                invoice.reload()
                invoice.cancel()
                # The form's Amend; Frappe's insert copies the attachments of the original.
                amendment = frappe.copy_doc(invoice)
                amendment.amended_from = invoice.name
                amendment.docstatus = 0
                amendment.insert()
                attached = frappe.get_all(
                    "File",
                    filters={"attached_to_doctype": doctype, "attached_to_name": amendment.name},
                    pluck="file_url",
                )
                self.assertEqual(attached, [note.file_url])
                # The original's kept e-invoice stays, on disk too, once the deletion commits.
                frappe.db.after_commit.run()
                self.assertTrue(frappe.db.exists("File", file.name))
                self.assertEqual(on_disk(file.name), HANDED_OUT)

    def test_the_kept_e_invoice_is_handed_out_as_kept(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
        self.assertEqual(kept.hand_out(invoice, file.name), HANDED_OUT)
        self.assertFalse(self.reports(invoice))

    # REQ-001-D059
    def test_a_kept_e_invoice_changed_on_disk_is_reported_on_the_document(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
        with open(file.get_full_path(), "wb") as stored:
            stored.write(b"<rsm:CrossIndustryInvoice>changed</rsm:CrossIndustryInvoice>")
        kept.hand_out(invoice, file.name)
        kept.hand_out(invoice, file.name)
        # Reported once, however often it is handed out.
        reports = self.reports(invoice)
        self.assertEqual(len(reports), 1)
        self.assertIn(file.file_name, reports[0])
        self.assertIn(sha256(HANDED_OUT), reports[0])

    def test_a_change_is_reported_once_whatever_the_file_is_called(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "Rechnung 'Mai' \"5\".xml")
        with open(file.get_full_path(), "wb") as stored:
            stored.write(b"<changed/>")
        kept.hand_out(invoice, file.name)
        kept.hand_out(invoice, file.name)
        self.assertEqual(len(self.reports(invoice)), 1)

    def test_a_file_name_in_the_report_is_shown_as_text(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "<img src=x>.xml")
        with open(file.get_full_path(), "wb") as stored:
            stored.write(b"<changed/>")
        kept.hand_out(invoice, file.name)
        self.assertNotIn("<img", self.reports(invoice)[0])

    def test_a_kept_e_invoice_missing_on_disk_is_reported_on_the_document(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
        os.remove(file.get_full_path())
        self.assertIsNone(kept.hand_out(invoice, file.name))
        self.assertIsNone(kept.hand_out(invoice, file.name))
        reports = self.reports(invoice)
        self.assertEqual(len(reports), 1)
        self.assertIn(sha256(HANDED_OUT), reports[0])
        # The report stays when the request ends.
        self.assertTrue(frappe.local.flags.commit)

    def test_a_kept_e_invoice_whose_file_record_is_gone_is_reported_on_the_document(self):
        invoice = sales_invoice(submit=True)
        file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
        frappe.db.delete("File", file.name)
        self.assertIsNone(kept.hand_out(invoice, file.name))
        self.assertEqual(len(self.reports(invoice)), 1)

    def test_a_file_that_is_no_kept_e_invoice_is_named_as_text(self):
        invoice = sales_invoice(submit=True)
        with self.assertRaises(frappe.ValidationError) as refused:
            kept.hand_out(invoice, "<img src=x>")
        self.assertNotIn("<img", str(refused.exception))

    def reports(self, invoice) -> list[str]:
        return frappe.get_all(
            "Comment",
            filters={
                "reference_doctype": invoice.doctype,
                "reference_name": invoice.name,
                "comment_type": "Info",
            },
            pluck="content",
        )
