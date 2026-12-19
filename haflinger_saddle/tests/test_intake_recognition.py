"""The intake's company and supplier recognized or chosen, and a supplier created from it
(REQ-003-PRS-F010, REQ-003-PRS-F011, REQ-003-PRS-F012); the same file again a Duplicate, and a
known invoice number waiting (REQ-003-PRS-F013, REQ-003-PRS-F014). These tests make no draft,
and an e-invoice read waits, "no draft made yet"."""

from unittest.mock import patch
from xml.sax.saxutils import escape

import frappe

from haflinger_saddle import intake
from haflinger_saddle.intake import common as intake_common
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.tests.intake_case import (
    DOCTYPE,
    KNOWN,
    NO_DRAFT_YET,
    OTHER_IBAN,
    OTHER_VAT,
    OUR_VAT,
    SECOND_COMPANY,
    SELLER,
    THIRD_VAT,
    RecognitionTestCase,
    second_company_and_users,
)
from haflinger_saddle.tests.received_files import plain_pdf, ubl_invoice
from haflinger_saddle.tests.test_gather import COMPANY, item


class TestCompany(RecognitionTestCase):
    # REQ-003-D094
    def test_company(self):
        doc = self.intake_of()
        self.assertEqual((doc.company, doc.status, doc.reason), (COMPANY, "Waiting", NO_DRAFT_YET))
        self.assertFalse(doc.warnings)

    # REQ-003-D093
    def test_the_only_company_takes_an_e_invoice_without_a_buyer_vat_identifier(self):
        doc = self.intake_of(buyer="Example Kunde AG")
        self.assertEqual((doc.company, doc.reason), (COMPANY, NO_DRAFT_YET))
        self.assertIn("Example Kunde AG", doc.warnings)

    # REQ-003-D091
    def test_a_buyer_vat_identifier_recognizes_its_company(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", "DE 111 222 330")
        doc = self.intake_of(buyer="Example Kunde AG", buyer_vat=OUR_VAT)
        self.assertEqual((doc.company, doc.reason), (COMPANY, NO_DRAFT_YET))
        self.assertFalse(doc.warnings)

    # REQ-003-D095
    def test_a_buyer_vat_identifier_of_no_company_waits_even_where_the_name_matches(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        doc = self.intake_of(buyer_vat=OTHER_VAT)
        self.assertIsNone(doc.company)
        self.assertEqual(doc.status, "Waiting")
        self.assertIn("company not recognized", doc.reason)
        self.assertIn(OTHER_VAT, doc.reason)

    # REQ-003-D024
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

    # REQ-003-D094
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

    # REQ-003-D091, REQ-003-D092
    def test_of_two_companies_the_buyer_vat_identifier_decides(self):
        second_company_and_users()
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        frappe.db.set_value("Company", SECOND_COMPANY, "tax_id", OTHER_VAT)
        # The buyer's name is the first company's in both.
        doc = self.intake_of(buyer_vat=OTHER_VAT)
        self.assertEqual((doc.company, doc.reason), (SECOND_COMPANY, NO_DRAFT_YET))
        doc = self.intake_of(buyer_vat=THIRD_VAT)
        self.assertEqual((doc.company, doc.status), (None, "Waiting"))
        self.assertIn("company not recognized", doc.reason)

    def test_the_operator_chooses_the_company(self):
        frappe.db.set_value("Company", COMPANY, "tax_id", OUR_VAT)
        doc = self.intake_of(buyer_vat=OTHER_VAT)
        doc.company = COMPANY
        doc.save()
        self.assertEqual((doc.status, doc.reason), ("Waiting", NO_DRAFT_YET))


class TestSupplier(RecognitionTestCase):
    # REQ-003-D096, REQ-003-D097
    def test_supplier(self):
        name = self.supplier(self.unique("Example Werkstatt"), "DE 987 654 329")
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=OTHER_VAT)
        self.assertEqual((doc.supplier, doc.reason), (name, NO_DRAFT_YET))

    # REQ-003-D096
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

    # REQ-003-D096, REQ-003-D101
    def test_a_name_recognizes_its_supplier_and_its_vat_identifier_is_offered(self):
        seller = self.unique("Example Werkstatt")
        name = self.supplier(seller)
        doc = self.intake_of(seller=seller, seller_vat=THIRD_VAT)
        self.assertEqual((doc.supplier, doc.reason), (name, NO_DRAFT_YET))
        self.assertEqual(intake.tax_id_offer(doc), THIRD_VAT)
        intake.record_tax_id(doc.name)
        self.assertEqual(frappe.db.get_value("Supplier", name, "tax_id"), THIRD_VAT)
        self.assertIsNone(intake.tax_id_offer(doc))

    # REQ-001-D072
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

    # REQ-003-D261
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

    # REQ-003-D096
    def test_an_iban_recognizes_its_supplier(self):
        name = self.supplier(self.unique("Example Werkstatt"))
        self.supplier_account(name, OTHER_IBAN)
        seller = self.unique("Anders")
        doc = self.intake_of(seller=seller, seller_vat=None, iban=OTHER_IBAN)
        self.assertEqual(doc.supplier, name)

    # REQ-003-D096
    def test_an_account_number_recognizes_its_supplier(self):
        # As the IBAN warning counts it (REQ-003-PRS-F019).
        name = self.supplier(self.unique("Example Werkstatt"))
        self.supplier_account(name, None, bank_account_no=OTHER_IBAN.lower())
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None, iban=OTHER_IBAN)
        self.assertEqual(doc.supplier, name)

    # REQ-003-D099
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

    # REQ-003-D098
    def test_two_suppliers_of_one_name_wait(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller)
        self.supplier(seller)
        doc = self.intake_of(seller=seller, seller_vat=None)
        self.assertIsNone(doc.supplier)
        self.assertIn("supplier not recognized", doc.reason)

    # REQ-003-D100
    def test_a_supplier_found_by_name_with_another_tax_id_waits(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller, OTHER_VAT)
        doc = self.intake_of(seller=seller, seller_vat=THIRD_VAT)
        self.assertIsNone(doc.supplier)
        self.assertIn(OTHER_VAT, doc.reason)
        self.assertIn(THIRD_VAT, doc.reason)

    # REQ-003-D102
    def test_a_disabled_supplier_is_not_recognized(self):
        seller = self.unique("Example Werkstatt")
        self.supplier(seller, disabled=1)
        doc = self.intake_of(seller=seller, seller_vat=None)
        self.assertIsNone(doc.supplier)

    # REQ-003-D103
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

    # REQ-003-D024
    def test_reading_again_keeps_the_supplier_chosen(self):
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        name = self.supplier(self.unique("Example Werkstatt"))
        doc.supplier = name
        doc.save()
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        doc = self.read(doc)
        self.assertEqual((doc.supplier, doc.reason), (name, NO_DRAFT_YET))

    # REQ-003-D107
    def test_the_e_mails_sender_does_not_count(self):
        sender = f"{frappe.generate_hash(length=8)}@example.com"
        self.supplier(self.unique("Example Werkstatt"), email_id=sender)
        doc = self.intake_of(seller=self.unique("Anders"), seller_vat=None)
        doc.db_set("email_sender", sender)
        with patch("frappe.enqueue"):
            intake.read_again(doc.name)
        self.assertIsNone(self.read(doc).supplier)

    # REQ-003-D106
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
    # REQ-003-D108, REQ-003-D109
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

    # REQ-003-D111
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

    # REQ-003-D109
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

    # REQ-003-D109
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

    # REQ-003-D271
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

    # REQ-003-D274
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

    # REQ-003-D112
    def test_a_supplier_is_created_only_for_an_intake_waiting_for_one(self):
        doc = self.intake_of()
        with self.assertRaises(frappe.ValidationError):
            intake.create_supplier(doc.name)


class TestDuplicates(RecognitionTestCase):
    # REQ-003-D001, REQ-003-D113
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

    # REQ-003-D115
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

    # REQ-003-D116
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

    # REQ-003-D117, REQ-003-D118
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

    # REQ-003-D118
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

    # REQ-003-D120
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

    # REQ-003-D272
    def test_a_purchase_invoice_saved_with_markup_in_its_number_makes_it_known(self):
        # As a draft made before the app wrote `&lt;` for a tag's start (REQ-003-PRS-NF004).
        number = self.unique("R<B")
        supplier = frappe.db.get_value("Supplier", {"supplier_name": SELLER})
        invoice = self.purchase_invoice(supplier, number)
        self.assertEqual(invoice.bill_no, number)
        doc = self.intake_of(number=escape(number))
        self.assertEqual((doc.earlier_doctype, doc.earlier), ("Purchase Invoice", invoice.name))

    # REQ-003-D119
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
