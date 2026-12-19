"""The intake's purchase invoice submitted, cancelled and amended; what was received, which only
the app changes (REQ-003-PRS-NF002); the intake seen and deleted only by those who may create and
delete purchase invoices of its company (REQ-003-PRS-NF001); and what the app writes on it in
German (REQ-001-PRS-NF004)."""

import json
import os
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from xml.sax.saxutils import escape

import frappe
from frappe.client import set_value
from frappe.desk.form.save import savedocs
from frappe.model.document import Document

from haflinger_saddle import codes, intake, kept, reading
from haflinger_saddle.intake import common as intake_common
from haflinger_saddle.intake import files as intake_files
from haflinger_saddle.intake import job as intake_job
from haflinger_saddle.intake import reasons as intake_reasons
from haflinger_saddle.tests.intake_case import (
    BUYER,
    DOCTYPE,
    DRAFT_MADE,
    MANAGER,
    OTHER_VAT,
    OUR_VAT,
    OUTSIDER,
    PURCHASE_INVOICE,
    SECOND_BUYER,
    SECOND_COMPANY,
    THIRD_VAT,
    DraftTestCase,
    RecognitionTestCase,
    as_reader,
    second_company_and_users,
    term,
)
from haflinger_saddle.tests.received_files import plain_pdf, ubl_invoice
from haflinger_saddle.tests.test_codes import make_list
from haflinger_saddle.tests.test_gather import COMPANY, item


class TestIntakePermissions(RecognitionTestCase):
    def setUp(self):
        super().setUp()
        second_company_and_users()
        self.addCleanup(frappe.set_user, "Administrator")

    # REQ-001-D038
    # REQ-003-D016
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

    # REQ-003-D253, REQ-003-D254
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

    # REQ-003-D258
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

    # REQ-003-D016, REQ-003-D104, REQ-003-D111, REQ-003-D112, REQ-003-D195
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

    # REQ-003-D104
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

    # REQ-001-D080
    # REQ-003-D017, REQ-003-D259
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

    # REQ-003-D254
    def test_a_user_who_may_not_create_purchase_invoices_sees_no_intake(self):
        ours, _, none = self.intakes()
        frappe.set_user(OUTSIDER)
        self.assertTrue(frappe.has_permission(DOCTYPE, "read"))
        self.assertFalse(frappe.has_permission("Purchase Invoice", "create"))
        self.assertEqual(self.listed() & {ours.name, none.name}, set())
        self.assertFalse(frappe.has_permission(DOCTYPE, "read", doc=ours.name))
        self.assertFalse(frappe.has_permission(DOCTYPE, "read", doc=none.name))

    # REQ-003-D253
    def test_the_files_of_an_intake_not_seen_are_not_handed_out(self):
        _, theirs, _ = self.intakes()
        frappe.set_user(BUYER)
        frappe.local.response = frappe._dict()
        self.addCleanup(setattr, frappe.local, "response", frappe._dict())
        with self.assertRaises(frappe.PermissionError):
            intake.download(theirs.name, theirs.files[0].file)
        file = frappe.get_doc("File", theirs.files[0].file)
        self.assertFalse(file.is_downloadable())

    # REQ-003-D255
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

    # REQ-003-D222, REQ-003-D223, REQ-003-D225, REQ-003-D226, REQ-003-D227, REQ-003-D245,
    # REQ-003-D250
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

    # REQ-003-D247
    def test_a_reader_is_told_who_may_tick_findings_checked(self):
        doc = self.intake_of(number=self.unique("R"), period=True, due_date="kein Datum")
        draft = self.draft(doc)
        as_reader(self)
        (tick,) = [line for line in self.lines(draft, "haflinger_notes") if line["target"]]
        self.leads_to(tick, draft, "haflinger_findings_checked")
        # No step the reader can't take: who may, by role.
        self.assertNotIn("tick it", tick["message"])
        self.assertIn("Accounts User", tick["hint"])

    # REQ-003-D005, REQ-003-D008, REQ-003-D010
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

    # REQ-003-D016
    def test_a_user_who_may_not_delete_the_draft_is_not_told_to(self):
        doc = self.intake_of(number=self.unique("R"), period=True)
        self.draft(doc)
        second_company_and_users()
        frappe.set_user(BUYER)
        self.addCleanup(frappe.set_user, "Administrator")
        step = self.next_step(doc)
        self.assertIn("submit", step)
        self.assertIn("ask someone who may delete purchase invoices", step)

    # REQ-003-D021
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

    # REQ-003-D021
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

    # REQ-003-D009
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

    # REQ-003-D224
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

    # REQ-003-D228, REQ-003-D229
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

    # REQ-003-D181, REQ-003-D182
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

    # REQ-003-D183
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

    # REQ-003-D173, REQ-003-D184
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

    # REQ-003-D183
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

    # REQ-003-D185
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

    # REQ-003-D183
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

    # REQ-003-D230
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

    # REQ-003-D260, REQ-003-D261, REQ-003-D267, REQ-003-D268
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

    # REQ-001-D043, REQ-001-D044, REQ-001-D045
    # REQ-003-D260, REQ-003-D263, REQ-003-D267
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

    # REQ-003-D262, REQ-003-D267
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

    # REQ-001-D050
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

    # REQ-003-D231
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

    # REQ-003-D231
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

    # REQ-003-D231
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

    # REQ-001-D091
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

    # REQ-001-D091
    def test_an_intake_read_in_german_waits_in_german(self):
        with patch.object(intake_job, "_draft_at_once"):
            doc = self.intake_of(number=self.unique("R"))
        self.assertEqual((doc.status, doc.reason), ("Waiting", "noch kein Entwurf erstellt"))
        intake.create_draft(doc.name)
        doc.reload()
        self.assertEqual(doc.status, DRAFT_MADE)

    # REQ-001-D091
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

    # REQ-001-D093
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
        doc, _ = self.drafted_with(payment_schedule=terms)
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
