"""The intake's draft, a purchase invoice, made at once where nothing makes the intake wait, else
by the operator; where ERPNext refuses it, the intake waits with ERPNext's message
(REQ-003-PRS-F015, REQ-003-PRS-F016); and the draft's items, taxes, totals, payment warnings and
Skonto."""

import dataclasses
import json
import os
from contextlib import ExitStack
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from xml.sax.saxutils import escape

import frappe
from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice
from erpnext.stock.get_item_details import get_item_tax_map
from frappe.core.doctype.file.file import File
from frappe.locale import get_number_format
from frappe.model.document import Document
from frappe.utils import fmt_money, formatdate
from frappe.utils.number_format import NumberFormat
from haflinger import AllowanceCharge, DeliveryNote, LogisticsCharge, Totals, VatBreakdown
from rq.timeouts import JobTimeoutException

from haflinger_saddle import codes, intake, kept, reading
from haflinger_saddle.intake import draft as intake_draft
from haflinger_saddle.intake import invoice_hooks as intake_invoice_hooks
from haflinger_saddle.intake import job as intake_job
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.tests.intake_case import (
    DOCTYPE,
    DRAFT_MADE,
    KNOWN,
    NO_DRAFT_YET,
    OTHER_IBAN,
    OTHER_VAT,
    PURCHASE_INVOICE,
    SELLER,
    THIRD_VAT,
    DraftTestCase,
    as_reader,
    said,
    term,
)
from haflinger_saddle.tests.received_files import ubl_invoice
from haflinger_saddle.tests.test_codes import (
    ITEM_TAX,
    PURCHASE,
    PURCHASE_DOMESTIC,
    make_list,
    without_code_lists,
)
from haflinger_saddle.tests.test_gather import COMPANY, item, set_for_the_test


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

    # REQ-003-D032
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

    # REQ-003-D033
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

    # REQ-003-D033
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

    # REQ-003-D034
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

    # REQ-003-D083, REQ-003-D084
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

    # REQ-003-D085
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

    # REQ-003-D266
    def test_a_file_is_checked_without_the_files_of_its_bytes(self):
        # A logo in every e-mail's signature: thousands of Files of the same bytes.
        file = frappe.get_doc(
            {"doctype": "File", "file_name": "logo.png", "content_hash": "0" * 32}
        )
        with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
            intake.refuse_file_moving(file)
        self.assertEqual(sql.call_count, 0)

    # REQ-001-D054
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

    # REQ-001-D052
    # REQ-003-D264, REQ-003-D267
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

    # REQ-001-D053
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

    # REQ-003-D083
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

    # REQ-003-D032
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

    # REQ-003-D127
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

    # REQ-003-D128
    def test_payment_terms_that_dont_add_up_leave_erpnexts_schedule(self):
        terms = (
            term(None, date(2099, 1, 15), Decimal("100.00")),
            term(None, date(2099, 2, 15), Decimal("100.00")),
        )
        doc, draft = self.drafted_with(payment_schedule=terms)
        self.assertEqual(len(draft.payment_schedule), 1)
        self.assertIn("BT-X-275", doc.draft_warnings)

    # REQ-003-D128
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

    # REQ-003-D128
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

    # REQ-003-D130, REQ-003-D131, REQ-003-D132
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
            sales_order_date=date(2026, 10, 2),
            lines=(noted,),
            logistics_charges=(freight,),
            totals=totals,
        )
        # ERPNext's own first, which its ledger entries take.
        self.assertTrue(draft.remarks.startswith("Against Supplier Invoice"), draft.remarks)
        for named in ("PO-4711", "2026-10-01", "AB-9", "2026-10-02"):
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

    # REQ-003-D156
    def test_a_corrected_invoice_names_what_it_corrects(self):
        doc = self.intake_of(number=self.unique("R"), type_code="384", corrects="R-1")
        self.assertEqual(doc.status, "Waiting")
        for named in ("384", "R-1", "Create draft"):
            self.assertIn(named, doc.reason)
        draft = self.draft(self.create_draft(doc))
        self.assertIn("R-1", draft.remarks)

    # REQ-003-D103, REQ-003-D157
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

    # REQ-003-D101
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

    # REQ-003-D101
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

    # REQ-003-D101, REQ-003-D105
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

    # REQ-003-D125
    def test_a_line_without_an_item_is_noted(self):
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"))
        self.assertFalse(self.draft(doc).items[0].item_code)
        account = frappe.get_cached_value("Company", COMPANY, "default_expense_account")
        for named in ("line 1", account):
            self.assertIn(named, doc.draft_warnings)

    # REQ-003-D148
    def test_the_sites_rounding_decides_the_draft_rate(self):
        # 0.5 at 85.25 is 42.625, which Banker's Rounding rounds to 42.62: the rate from 42.63.
        set_for_the_test(self, "System Settings", "rounding_method", "Banker's Rounding")
        invoice = {"quantity": "0.5", "unit_code": "HUR", "price": "85.25", "line_amount": "42.63"}
        draft = self.draft(self.intake_of(number=self.unique("R"), **invoice))
        self.assertEqual((draft.items[0].rate, draft.items[0].amount), (85.26, 42.63))

    # REQ-003-D149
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

    # REQ-003-D122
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

    # REQ-003-D124
    def test_a_long_list_of_lines_left_out_is_named_in_part(self):
        names = tuple(f"Lieferschein {number}" for number in range(1, 8))
        (note,) = intake_draft.left_out_notes(names)
        self.assertIn("Lieferschein 5", note)
        self.assertNotIn("Lieferschein 6", note)
        self.assertIn("2 further", note)
        self.assertEqual(intake_draft.left_out_notes(()), [])

    # REQ-003-D154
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

    # REQ-003-D135, REQ-003-D250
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

    # REQ-003-D001, REQ-003-D136, REQ-003-D137, REQ-003-D138
    # REQ-003-D121: BT-1, BT-2, BT-3, BT-5, BT-9, BT-129, BT-130, BT-153, BT-154, BT-155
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

    # REQ-003-D269
    def test_text_as_text(self):
        number = '"<img src=x onerror=alert(1)>"'
        xml = ubl_invoice(number=escape(number)).replace(
            b"<cbc:Name>Sattelpflege</cbc:Name>",
            b"<cbc:Name>Kabel &lt;b&gt;rot&lt;/b&gt;</cbc:Name>",
        )
        draft = self.draft(self.intake_of_bytes(xml))
        self.assertEqual(draft.bill_no, '"&lt;img src=x onerror=alert(1)>"')
        self.assertEqual(draft.items[0].item_name, "Kabel &lt;b>rot&lt;/b>")

    # REQ-003-D079
    def test_an_e_invoice_received_under_a_name_frappe_would_show_is_kept_with_bin_added(self):
        xml = ubl_invoice(number=self.unique("R"))
        draft = self.draft(self.read(self.received(("invoice.rdf", xml))))
        (row,) = draft.haflinger_kept_e_invoices
        file = frappe.get_doc("File", row.file)
        # Frappe adds to the name of a copy of a file before its extension.
        self.assertTrue(file.file_name.endswith(".bin"), file.file_name)
        self.assertEqual(file.get_content(encodings=()), xml)

    # REQ-003-D270
    def test_a_less_than_sign_that_starts_no_tag_stays(self):
        xml = ubl_invoice(number=self.unique("R")).replace(
            b"<cbc:Name>Sattelpflege</cbc:Name>", b"<cbc:Name>Kabel &lt; 2 m</cbc:Name>"
        )
        draft = self.draft(self.intake_of_bytes(xml))
        self.assertEqual(draft.items[0].item_name, "Kabel < 2 m")

    # REQ-003-D276
    def test_a_due_date_erpnext_refuses_gives_erpnexts_with_a_warning(self):
        doc = self.intake_of(number=self.unique("R"), due_date="2020-01-31")
        draft = self.draft(doc)
        self.assertNotEqual(str(draft.due_date), "2020-01-31")
        self.assertIn("BT-9", doc.draft_warnings)

    # REQ-003-D153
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

    # REQ-003-D134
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

    # REQ-003-D159
    def test_a_credit_note_gives_a_return_naming_what_it_corrects(self):
        doc = self.intake_of(number=self.unique("G"), type_code="381", corrects="RE-1001")
        draft = self.draft(doc)
        self.assertEqual((draft.is_return, draft.return_against, draft.items[0].qty), (1, None, -3))
        self.assertIn("RE-1001", draft.remarks)

    # REQ-003-D140
    def test_a_rate_that_had_to_be_rounded_is_reported(self):
        doc = self.intake_of(number=self.unique("R"), price="3.33", line_amount="10.00")
        self.assertEqual(self.draft(doc).items[0].rate, 3.33)
        self.assertIn("BT-131", doc.draft_warnings)

    # REQ-003-D158
    def test_another_type_code_waits_and_the_operator_makes_the_draft(self):
        doc = self.intake_of(number=self.unique("R"), type_code="389")
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("389", doc.reason)
        self.assertFalse(self.draft(self.create_draft(doc)).is_return)

    # REQ-003-D006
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

    # REQ-003-D151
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

    # REQ-003-D117
    def test_a_known_number_waits_and_the_operator_makes_the_draft(self):
        number = self.unique("R")
        first = self.intake_of(number=number)
        self.draft(first)
        doc = self.intake_of(number=number, prepaid="1.00")
        self.assertIn(KNOWN, doc.reason)
        self.draft(self.create_draft(doc))

    # REQ-003-D110
    def test_a_supplier_created_from_the_intake_lets_it_make_the_draft(self):
        doc = self.intake_of(
            number=self.unique("R"), seller=self.unique("Example Werkstatt"), seller_vat=OTHER_VAT
        )
        self.assertEqual(doc.status, "Waiting")
        intake.create_supplier(doc.name)
        self.draft(self.create_draft(doc))

    # REQ-003-D023
    def test_a_failed_intake_read_again_with_its_cause_gone_makes_the_draft(self):
        doc = self.received(("rechnung.xml", ubl_invoice(number=self.unique("R"))))
        with patch.object(intake_job, "JOB_TIME_LIMIT", 0):
            doc = self.read(doc)
        self.assertEqual(doc.status, "Failed")
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.draft(self.read(doc))

    # REQ-003-D026
    def test_a_draft_deleted_returns_its_intake_to_waiting(self):
        doc = self.intake_of(number=self.unique("R"))
        frappe.delete_doc(PURCHASE_INVOICE, self.draft(doc).name)
        doc.reload()
        self.assertEqual((doc.status, doc.purchase_invoice, doc.earlier), ("Waiting", None, None))
        # Not a known invoice number of the draft deleted.
        self.assertEqual(doc.reason, "draft deleted")
        self.draft(self.create_draft(doc))

    # REQ-003-D265, REQ-003-D267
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

    # REQ-003-D256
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
    # REQ-003-D114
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
    # REQ-003-D169
    def test_erpnext_refuses(self):
        frappe.db.set_value("Company", COMPANY, "default_expense_account", None)
        number = self.unique("R")
        doc = self.intake_of(number=number)
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("ERPNext", doc.reason)
        self.assertFalse(frappe.db.exists(PURCHASE_INVOICE, {"bill_no": number}))
        self.assertFalse(doc.purchase_invoice)

    # REQ-003-D171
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

    # REQ-003-D117, REQ-003-D170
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

    # REQ-003-D152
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

    # REQ-003-D126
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

    # REQ-003-D172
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

    # REQ-003-D172
    def test_the_buyers_item_identifier_recognizes_its_item(self):
        code = self.an_item("Example Lederfett")
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=code)
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    # REQ-003-D172
    def test_a_gtin_recognizes_its_item_by_its_barcode(self):
        gtin = GTIN[:-4] + frappe.generate_hash(length=4)
        code = self.an_item("Example Bürste", barcodes=[{"barcode": gtin}])
        doc = self.intake_of(number=self.unique("R"), part_no=self.unique("SP"), gtin=gtin)
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    # REQ-003-D174, REQ-003-D175, REQ-003-D176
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

    # REQ-003-D179
    def test_a_step_that_finds_only_a_disabled_item_goes_on_to_the_next(self):
        part_no = self.unique("SP")
        rows = [{"supplier": self.seller(), "supplier_part_no": part_no}]
        disabled = self.an_item("Example Alt", supplier_items=rows)
        frappe.db.set_value("Item", disabled, "disabled", 1)
        gtin = GTIN[:-4] + frappe.generate_hash(length=4)
        code = self.an_item("Example Neu", barcodes=[{"barcode": gtin}])
        doc = self.intake_of(number=self.unique("R"), part_no=part_no, gtin=gtin)
        self.assertEqual(self.draft(doc).items[0].item_code, code)

    # REQ-003-D173, REQ-003-D177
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

    # REQ-003-D178
    def test_an_item_that_has_variants_is_not_recognized(self):
        template = self.an_item("Example Vorlage")
        frappe.db.set_value("Item", template, "has_variants", 1)
        doc = self.intake_of(
            number=self.unique("R"), part_no=self.unique("SP"), buyer_item_id=template
        )
        self.assertIsNone(self.draft(doc).items[0].item_code)

    # REQ-003-D180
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

    # REQ-003-D151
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

    # REQ-003-D151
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

    # REQ-003-D201
    def test_taxes(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)]})
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.assertEqual(draft.taxes_and_charges, PURCHASE_DOMESTIC)
        self.assertEqual(draft.items[0].item_tax_template, VAT_19)
        self.assertEqual(draft.total_taxes_and_charges, 57)

    # REQ-003-D163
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
        doc, draft = self.drafted_with(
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

    # REQ-003-D202, REQ-003-D207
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

    # REQ-003-D206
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

    # REQ-003-D211, REQ-003-D212, REQ-003-D213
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

    # REQ-003-D214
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

    # REQ-003-D203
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

    # REQ-003-D204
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

    # REQ-003-D205
    def test_a_line_beside_reverse_charge_ones_is_named_for_the_reviewer(self):
        self.link({"S": [(ITEM_TAX, VAT_19)], "AE": [(PURCHASE, BUILDING)]})
        doc = self.intake_of(
            number=self.unique("R"), vat=("AE", "0"), extra_line=("S", "19", "100.00")
        )
        draft = self.draft(doc)
        self.assertEqual(draft.taxes_and_charges, BUILDING)
        self.assertEqual(draft.items[1].item_tax_template, VAT_19)
        self.assertIn("mixes VAT the buyer owes, in AE (Name of AE),", doc.draft_warnings)

    # REQ-003-D207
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

    # REQ-003-D209
    def test_a_disabled_template_does_not_count(self):
        self.link({"AE": [(PURCHASE, BUILDING)]})
        frappe.db.set_value(PURCHASE, BUILDING, "disabled", 1)
        doc = self.intake_of(number=self.unique("R"), vat=("AE", "0"))
        self.assertFalse(self.draft(doc).taxes_and_charges)
        self.assertIn("AE", doc.draft_warnings)

    # REQ-003-D208
    def test_a_category_without_a_template_says_so(self):
        self.link({"S": [(PURCHASE, PURCHASE_DOMESTIC)]})
        doc = self.intake_of(number=self.unique("R"), vat=("Z", "0"))
        draft = self.draft(doc)
        self.assertFalse(draft.taxes_and_charges)
        for noted in (doc.draft_warnings, self.comments(draft)):
            self.assertIn("Z at 0 %", noted)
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

    # REQ-003-D215
    def test_totals(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.assertEqual((draft.net_total, draft.total_taxes_and_charges), (300, 57))
        self.assertEqual(self.differences(draft), [])

    # REQ-003-D249
    def test_a_draft_that_agrees_without_findings_shows_no_line(self):
        self.supplier_account(self.seller(), IBAN)
        code = item(self.unique("Example Sattelpflege"), "Nos")
        doc = self.intake_of(
            number=self.unique("R"), period=True, part_no=self.unique("SP"), buyer_item_id=code
        )
        self.assertEqual(list(doc.findings), [])
        shown = self.onload(self.draft(doc))
        # Neither: the form then shows its green line alone.
        self.assertEqual((shown["haflinger_notes"], shown["haflinger_totals"]), ([], []))

    # REQ-003-D216, REQ-003-D250
    def test_a_tax_template_changed_by_the_reviewer_shows_the_totals_that_differ(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        row = draft.items[0]
        row.item_tax_template = VAT_7
        row.item_tax_rate = get_item_tax_map(doc=draft.as_dict(), tax_template=VAT_7)
        draft.save()
        self.assert_shown(draft, "BT-110", 21, 57)
        self.assert_shown(draft, "BT-112", 321, 357)
        self.assertNotIn("BT-109", " ".join(self.differences(draft)))

    # REQ-003-D220
    def test_the_totals_that_differ_show_only_until_the_draft_is_submitted(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        row = draft.items[0]
        row.item_tax_template = VAT_7
        row.item_tax_rate = get_item_tax_map(doc=draft.as_dict(), tax_template=VAT_7)
        draft.save()
        self.assertTrue(self.differences(draft))
        draft.submit()
        self.assertEqual(self.differences(draft), [])

    # REQ-003-D218
    def test_a_rounding_erpnext_doesnt_make_is_shown(self):
        xml = ubl_invoice(number=self.unique("R")).replace(
            b'<cbc:PayableAmount currencyID="EUR">357.00</cbc:PayableAmount>',
            b'<cbc:PayableRoundingAmount currencyID="EUR">0.40</cbc:PayableRoundingAmount>'
            b'<cbc:PayableAmount currencyID="EUR">357.40</cbc:PayableAmount>',
        )
        draft = self.draft(self.intake_of_bytes(xml))
        self.assertEqual(draft.rounding_adjustment, 0)
        self.assert_shown(draft, "BT-114", 0, 0.4)

    # REQ-003-D219
    def test_a_credit_notes_totals_are_compared_in_erpnexts_signs(self):
        draft = self.draft(self.intake_of(number=self.unique("G"), type_code="381"))
        self.assertEqual(draft.grand_total, -357)
        self.assertEqual(self.differences(draft), [])

    # REQ-003-D217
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

    # REQ-003-D244
    def test_a_total_that_differs_leads_to_its_field(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.taxed_at_seven_percent(draft)
        lines = {line["field"]: line for line in self.lines(draft, "haflinger_totals")}
        self.leads_to(lines["Total Taxes and Charges"], draft, "total_taxes_and_charges")
        self.leads_to(lines["Grand Total"], draft, "grand_total")
        self.assertIsNone(lines["Grand Total"]["hint"])

    # REQ-003-D247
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

    # REQ-003-D248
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

    # REQ-003-D251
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
    # REQ-003-D196, REQ-003-D198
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

    # REQ-003-D197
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

    # REQ-003-D186, REQ-003-D189, REQ-003-D194, REQ-003-D250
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

    # REQ-003-D187, REQ-003-D188
    def test_an_iban_only_on_a_disabled_account_or_another_one_warns(self):
        self.supplier_account(self.seller(), IBAN, disabled=1)
        self.supplier_account(self.seller(), OTHER_IBAN)
        doc = self.intake_of(number=self.unique("R"))
        for shown in (self.notes(doc), self.notes(self.draft(doc))):
            self.assertIn(IBAN, shown)

    # REQ-003-D192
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

    # REQ-003-D200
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

    # REQ-003-D195
    def test_the_account_is_offered_only_to_a_user_who_may_create_bank_accounts(self):
        draft = self.draft(self.intake_of(number=self.unique("R")))
        self.assertEqual(self.onload(draft)["haflinger_unknown_accounts"], [IBAN])
        as_reader(self)
        self.assertFalse(frappe.has_permission("Bank Account", "create"))
        self.assertEqual(self.onload(draft)["haflinger_unknown_accounts"], [])
        # The warning stays.
        self.assertIn(IBAN, self.notes(draft))

    # REQ-003-D193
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

    # REQ-003-D232, REQ-003-D233, REQ-003-D234, REQ-003-D250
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

    # REQ-003-D191, REQ-003-D236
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

    # REQ-003-D065, REQ-003-D066, REQ-003-D250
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

    # REQ-003-D133
    def test_a_due_date_later_than_the_suppliers_terms_gives_erpnexts_with_a_warning(self):
        self.supplier_terms(2)
        doc = self.intake_of(number=self.unique("R"), due_date="2099-01-31")
        draft = self.draft(doc)
        # 30 days after the invoice date, as the terms say.
        self.assertEqual(str(draft.due_date), "2026-12-02")
        for named in ("BT-9", "2099-01-31", str(draft.due_date)):
            self.assertIn(named, doc.draft_warnings)

    # REQ-003-D247
    def test_a_reader_is_told_who_may_enter_the_skonto(self):
        draft = self.draft(self.intake_of(number=self.unique("R"), terms=TEN_DAYS))
        as_reader(self)
        (warning,) = [
            line for line in self.lines(draft, "haflinger_notes") if "BT-20" in line["message"]
        ]
        self.leads_to(warning, draft, "payment_schedule")
        self.assertNotIn("enter the", warning["message"])
        self.assertIn("Accounts User", warning["hint"])

    # REQ-003-D237, REQ-003-D243, REQ-003-D246, REQ-003-D250, REQ-003-D251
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

    # REQ-003-D238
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

    # REQ-003-D239
    def test_a_skonto_after_the_due_date_says_to_move_it(self):
        today = frappe.utils.getdate()
        issued = today.isoformat()
        doc = self.intake_of(number=self.unique("R"), terms=TEN_DAYS, issued=issued, due_date=None)
        draft = self.draft(doc)
        last_day = frappe.utils.add_days(today, 10)
        self.warns(draft, "2.00", last_day)
        self.assertIn("move", self.warning(draft))

    # REQ-003-D240
    def test_of_two_the_one_ending_first(self):
        terms = "#SKONTO#TAGE=8#PROZENT=3.00#\n#SKONTO#TAGE=14#PROZENT=2.00#"
        draft = self.draft(self.intake_of(number=self.unique("R"), terms=terms))
        self.shows(draft, "3.00", 8, "2026-11-10")
        self.shows(draft, "2.00", 14, "2026-11-16")
        self.warns(draft, "3.00", "2026-11-10")
        self.assertNotIn(formatdate("2026-11-16"), self.warning(draft))

    # REQ-003-D240
    def test_a_past_skonto_shows_without_a_warning(self):
        terms = "#SKONTO#TAGE=8#PROZENT=3.00#\n#SKONTO#TAGE=14#PROZENT=2.00#"
        draft = self.draft(self.intake_of(number=self.unique("R"), terms=terms))
        with patch.object(intake_invoice_hooks, "_today", return_value=date(2026, 11, 11)):
            self.warns(draft, "2.00", "2026-11-16")
        with patch.object(intake_invoice_hooks, "_today", return_value=date(2026, 11, 17)):
            self.shows(draft, "3.00", 8, "2026-11-10")
            self.assertEqual(self.warning(draft), "")

    # REQ-003-D241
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

    # REQ-003-D242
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
