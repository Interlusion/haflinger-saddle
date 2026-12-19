"""The app's fields on the customer and the sales invoice, and its settings for them: the
e-invoice profile (REQ-002-PRS-F001), the delivery date (REQ-002-PRS-F008), the buyer reference
(REQ-002-PRS-F009) and the default mode of payment (REQ-002-PRS-F014)."""

from typing import Any
from unittest.mock import patch

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, nowdate

from haflinger_saddle import invoice_fields
from haflinger_saddle.mapping.sales_invoice import BUYER_REFERENCE, DELIVERY_DATE

COMPANY = "Example GmbH"
SETTINGS = "Haflinger Saddle Settings"
PROFILE = invoice_fields.PROFILE
DEFAULT_PROFILE = invoice_fields.DEFAULT_PROFILE
SERVICE = "Example service"
LEITWEG_ID = "04011000-12345-67"


def customer(name: str, customer_type: str = "Company", **values: Any) -> str:
    if frappe.db.exists("Customer", name):
        frappe.db.set_value("Customer", name, {"customer_type": customer_type, **values})
    else:
        frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": name,
                "customer_type": customer_type,
                **values,
            }
        ).insert()
    return name


def service() -> str:
    if not frappe.db.exists("Item", SERVICE):
        frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": SERVICE,
                "item_group": "Services",
                "stock_uom": "Nos",
                "is_stock_item": 0,
            }
        ).insert()
    return SERVICE


def sales_invoice(customer_name: str, **values: Any):
    return frappe.get_doc(
        {
            "doctype": "Sales Invoice",
            "company": COMPANY,
            "customer": customer_name,
            "items": [{"item_code": service(), "qty": 1, "rate": 100}],
            **values,
        }
    ).insert()


def fiscal_year(year: int) -> None:
    """The company's fiscal year of the dates the tests give, which a site made in another year
    lacks."""
    start, end = f"{year}-01-01", f"{year}-12-31"
    if not frappe.get_all(
        "Fiscal Year", filters={"year_start_date": ["<=", start], "year_end_date": [">=", end]}
    ):
        frappe.get_doc(
            {
                "doctype": "Fiscal Year",
                "year": f"{year} (tests)",
                "year_start_date": start,
                "year_end_date": end,
                "companies": [{"company": COMPANY}],
            }
        ).insert()


def submitted(invoice):
    invoice.submit()
    return invoice


class FieldsTestCase(IntegrationTestCase):
    def setUp(self):
        frappe.db.savepoint("fields")
        # A cleanup, unlike tearDown, runs also where setUp fails after this point.
        self.addCleanup(frappe.db.rollback, save_point="fields")
        frappe.set_user("Administrator")
        frappe.db.set_single_value(SETTINGS, DEFAULT_PROFILE, "None")
        fiscal_year(2026)
        # These invoices hold too little for an e-invoice, which isn't what is tested here.
        for handler in ("before_submit", "on_submit"):
            skipped = patch(f"haflinger_saddle.submit.{handler}", lambda doc, method=None: None)
            skipped.start()
            self.addCleanup(skipped.stop)


class TestProfile(FieldsTestCase):
    # REQ-002-D001
    def test_the_customers_profile_is_the_invoices(self):
        name = customer("Example Amt", **{PROFILE: "XRechnung"})
        self.assertEqual(submitted(sales_invoice(name)).get(PROFILE), "XRechnung")
        frappe.db.set_single_value(SETTINGS, DEFAULT_PROFILE, "EN 16931")
        self.assertEqual(submitted(sales_invoice(name)).get(PROFILE), "XRechnung")

    # REQ-002-D002
    def test_a_company_without_a_profile_gets_the_settings(self):
        name = customer("Example Firma", **{PROFILE: "", BUYER_REFERENCE: LEITWEG_ID})
        self.assertEqual(submitted(sales_invoice(name)).get(PROFILE), "None")
        frappe.db.set_single_value(SETTINGS, DEFAULT_PROFILE, "EN 16931")
        # Also with a buyer reference: the app never chooses XRechnung itself.
        self.assertEqual(submitted(sales_invoice(name)).get(PROFILE), "EN 16931")

    # REQ-002-D003
    def test_an_individual_without_a_profile_gets_none(self):
        frappe.db.set_single_value(SETTINGS, DEFAULT_PROFILE, "EN 16931")
        name = customer("Erika Musterkundin", "Individual", **{PROFILE: ""})
        self.assertEqual(submitted(sales_invoice(name)).get(PROFILE), "None")

    def test_the_settings_profile_is_none_at_install(self):
        meta = frappe.get_meta(SETTINGS)
        self.assertEqual(meta.get_field(DEFAULT_PROFILE).default, "None")
        self.assertEqual(meta.get_field(DEFAULT_PROFILE).options.split("\n"), ["None", "EN 16931"])

    # REQ-002-D004
    def test_an_invoice_inserted_without_a_profile_gets_it_at_submit(self):
        # As through the REST API: the rule applies as the customer and the setting are then.
        name = customer("Example Firma", **{PROFILE: ""})
        invoice = sales_invoice(name)
        self.assertFalse(invoice.get(PROFILE))
        frappe.db.set_single_value(SETTINGS, DEFAULT_PROFILE, "EN 16931")
        invoice.save()
        self.assertFalse(invoice.get(PROFILE))
        invoice.submit()
        self.assertEqual(invoice.get(PROFILE), "EN 16931")

    def test_a_copy_follows_the_customer_as_it_is_then(self):
        name = customer("Example Amt", **{PROFILE: "XRechnung", BUYER_REFERENCE: LEITWEG_ID})
        invoice = submitted(sales_invoice(name))
        frappe.db.set_value(
            "Customer", name, {PROFILE: "EN 16931", BUYER_REFERENCE: "04011000-99999-03"}
        )
        # As Auto Repeat copies its template.
        copy = frappe.copy_doc(invoice, ignore_no_copy=False)
        copy.docstatus = 0
        copy.insert()
        self.assertEqual(copy.get(BUYER_REFERENCE), "04011000-99999-03")
        self.assertEqual(submitted(copy).get(PROFILE), "EN 16931")

    # REQ-002-D005
    def test_the_operator_changes_the_invoices_profile_alone(self):
        name = customer("Example Amt", **{PROFILE: "XRechnung"})
        invoice = sales_invoice(name)
        invoice.set(PROFILE, "EN 16931")
        invoice.save()
        self.assertEqual(invoice.get(PROFILE), "EN 16931")
        self.assertEqual(frappe.db.get_value("Customer", name, PROFILE), "XRechnung")

    # REQ-002-D006
    def test_the_profile_is_read_only_once_submitted(self):
        invoice = sales_invoice(customer("Example Amt", **{PROFILE: "XRechnung"}))
        invoice.submit()
        invoice.set(PROFILE, "None")
        with self.assertRaises(frappe.UpdateAfterSubmitError):
            invoice.save()

    def test_choosing_the_customer_in_the_form_gives_its_values(self):
        name = customer("Example Amt", **{PROFILE: "XRechnung", BUYER_REFERENCE: LEITWEG_ID})
        self.assertEqual(
            invoice_fields.customer_values(name),
            {PROFILE: "XRechnung", BUYER_REFERENCE: LEITWEG_ID},
        )
        individual = customer("Erika Musterkundin", "Individual", **{PROFILE: ""})
        self.assertEqual(
            invoice_fields.customer_values(individual), {PROFILE: "None", BUYER_REFERENCE: None}
        )

    def test_the_customers_values_need_its_permission(self):
        name = customer("Example Amt", **{PROFILE: "XRechnung"})
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            invoice_fields.customer_values(name)


class TestFieldTexts(FieldsTestCase):
    # REQ-002-D007
    def test_the_customers_fields_are_on_a_tab_of_their_own(self):
        fields = frappe.get_meta("Customer").fields
        names = [field.fieldname for field in fields]
        for name in (PROFILE, BUYER_REFERENCE):
            tab = next(
                field
                for field in reversed(fields[: names.index(name)])
                if field.fieldtype == "Tab Break"
            )
            self.assertEqual((tab.fieldname, tab.label), ("haflinger_e_invoice_tab", "E-Invoice"))

    def test_the_apps_fields_say_what_they_hold(self):
        fields = (
            ("Customer", PROFILE, "XRechnung"),
            ("Sales Invoice", PROFILE, "XRechnung"),
            ("Sales Invoice", DELIVERY_DATE, "posting date"),
            ("Purchase Invoice", "haflinger_findings_checked", "intake"),
        )
        for doctype, fieldname, said in fields:
            with self.subTest(doctype=doctype, fieldname=fieldname):
                description = frappe.get_meta(doctype).get_field(fieldname).description or ""
                self.assertIn(said, description)

    def test_a_site_installed_before_gets_them_and_keeps_its_own(self):
        name = f"Sales Invoice-{PROFILE}"
        for stored, kept in (("", False), ("Example description of our own", True)):
            with self.subTest(stored=stored):
                frappe.db.set_value("Custom Field", name, "description", stored)
                # As `bench migrate` runs the patch.
                frappe.get_attr("haflinger_saddle.patches.field_descriptions.execute")()
                after = frappe.db.get_value("Custom Field", name, "description")
                if kept:
                    self.assertEqual(after, stored)
                else:
                    self.assertIn("XRechnung", after)

    def test_a_site_with_an_earlier_text_of_the_app_gets_the_current_one(self):
        name = f"Sales Invoice-{DELIVERY_DATE}"
        earlier = (
            "The date of supply the e-invoice states. Until you change it, the latest posting date "
            "of the delivery notes the lines come from, else the posting date."
        )
        frappe.db.set_value("Custom Field", name, "description", earlier)
        # As `bench migrate` runs the patch.
        frappe.get_attr("haflinger_saddle.patches.field_descriptions.execute")()
        after = frappe.db.get_value("Custom Field", name, "description")
        self.assertIn("debit note", after)


class TestBuyerReference(FieldsTestCase):
    # REQ-002-D041
    def test_the_customers_buyer_reference_is_the_invoices(self):
        name = customer("Example Amt", **{BUYER_REFERENCE: LEITWEG_ID})
        self.assertEqual(sales_invoice(name).get(BUYER_REFERENCE), LEITWEG_ID)

    # REQ-002-D042
    def test_the_operator_changes_the_invoices_buyer_reference_alone(self):
        name = customer("Example Amt", **{BUYER_REFERENCE: LEITWEG_ID})
        invoice = sales_invoice(name, **{BUYER_REFERENCE: "04011000-99999-03"})
        self.assertEqual(invoice.get(BUYER_REFERENCE), "04011000-99999-03")
        invoice.set(BUYER_REFERENCE, "04011000-88888-22")
        invoice.save()
        self.assertEqual(invoice.get(BUYER_REFERENCE), "04011000-88888-22")
        self.assertEqual(frappe.db.get_value("Customer", name, BUYER_REFERENCE), LEITWEG_ID)

    # REQ-002-D044
    def test_a_copy_takes_the_customers_and_an_amendment_keeps_its_own(self):
        name = customer("Example Amt", **{BUYER_REFERENCE: LEITWEG_ID})
        invoice = sales_invoice(name)
        invoice.submit()
        frappe.db.set_value("Customer", name, BUYER_REFERENCE, "04011000-88888-22")
        # As the form's Duplicate copies it, without the fields a copy leaves out.
        copy = frappe.copy_doc(invoice, ignore_no_copy=False).insert()
        self.assertEqual(copy.get(BUYER_REFERENCE), "04011000-88888-22")
        invoice.cancel()
        # As the form's Amend copies it, with them.
        amendment = frappe.copy_doc(invoice)
        amendment.amended_from, amendment.docstatus = invoice.name, 0
        amendment.insert()
        self.assertEqual(amendment.get(BUYER_REFERENCE), LEITWEG_ID)

    # REQ-002-D045
    def test_an_invoice_inserted_without_validation_gets_it_at_submit(self):
        name = customer("Example Amt", **{BUYER_REFERENCE: LEITWEG_ID})
        invoice = sales_invoice(name)
        # As ERPNext's bulk transactions insert it.
        frappe.db.set_value("Sales Invoice", invoice.name, BUYER_REFERENCE, None)
        invoice.reload()
        invoice.submit()
        self.assertEqual(invoice.get(BUYER_REFERENCE), LEITWEG_ID)

    # REQ-002-D043
    def test_the_buyer_reference_is_read_only_once_submitted(self):
        invoice = sales_invoice(customer("Example Amt", **{BUYER_REFERENCE: LEITWEG_ID}))
        invoice.submit()
        invoice.set(BUYER_REFERENCE, "04011000-99999-03")
        with self.assertRaises(frappe.UpdateAfterSubmitError):
            invoice.save()


class TestDeliveryDate(FieldsTestCase):
    def delivery_note(self, posting_date: str):
        note = frappe.get_doc(
            {
                "doctype": "Delivery Note",
                "company": COMPANY,
                "customer": customer("Example Firma"),
                "posting_date": posting_date,
                "set_posting_time": 1,
                "items": [{"item_code": service(), "qty": 1, "rate": 100}],
            }
        )
        note.insert()
        note.submit()
        return note

    # REQ-002-D033
    def test_the_latest_delivery_notes_date(self):
        notes = [self.delivery_note("2026-11-03"), self.delivery_note("2026-11-05")]
        invoice = sales_invoice(
            customer("Example Firma"),
            items=[
                {
                    "item_code": SERVICE,
                    "qty": 1,
                    "rate": 100,
                    "delivery_note": note.name,
                    "dn_detail": note.items[0].name,
                }
                for note in notes
            ],
        )
        self.assertEqual(getdate(invoice.get(DELIVERY_DATE)), getdate("2026-11-05"))

    # REQ-002-D038
    def test_delivery_notes_of_several_days_give_a_period(self):
        notes = [self.delivery_note("2026-11-05"), self.delivery_note("2026-11-03")]
        items = [
            {
                "item_code": SERVICE,
                "qty": 1,
                "rate": 100,
                "delivery_note": note.name,
                "dn_detail": note.items[0].name,
            }
            for note in notes
        ]
        invoice = sales_invoice(customer("Example Firma"), items=items)
        self.assertEqual(
            invoice_fields.delivery_period(invoice),
            (getdate("2026-11-03"), getdate("2026-11-05")),
        )
        # Of one day, none.
        invoice = sales_invoice(customer("Example Firma"), items=items[:1])
        self.assertIsNone(invoice_fields.delivery_period(invoice))

    # REQ-002-D038
    def test_the_date_and_the_period_take_the_same_delivery_notes(self):
        # The latest is cancelled: both leave it out.
        notes = [self.delivery_note(day) for day in ("2026-11-03", "2026-11-05", "2026-11-04")]
        notes[1].cancel()
        invoice = frappe.get_doc(
            {
                "doctype": "Sales Invoice",
                "posting_date": "2026-11-10",
                "items": [{"delivery_note": note.name} for note in notes],
            }
        )
        period = invoice_fields.delivery_period(invoice)
        self.assertEqual(period, (getdate("2026-11-03"), getdate("2026-11-04")))
        self.assertEqual(invoice_fields._derived_delivery_date(invoice), period[1])

    # REQ-002-D034
    def test_without_delivery_notes_the_posting_date_also_at_submit(self):
        invoice = sales_invoice(
            customer("Example Firma"),
            posting_date="2026-11-28",
            set_posting_time=1,
            # After any posting date the test moves to.
            due_date=add_days(nowdate(), 30),
        )
        self.assertEqual(getdate(invoice.get(DELIVERY_DATE)), getdate("2026-11-28"))
        # Submitted on another day, ERPNext moves the posting date there, and the delivery date
        # follows.
        invoice.set_posting_time = 0
        invoice.submit()
        self.assertEqual(getdate(invoice.posting_date), getdate(nowdate()))
        self.assertEqual(getdate(invoice.get(DELIVERY_DATE)), getdate(nowdate()))

    # REQ-002-D039
    def test_a_return_or_debit_note_takes_the_date_of_the_invoice_it_names(self):
        original = sales_invoice(
            customer("Example Firma"),
            posting_date="2026-11-03",
            set_posting_time=1,
            due_date=add_days(nowdate(), 30),
        )
        original.submit()
        debit_note = sales_invoice(
            customer("Example Firma"),
            is_debit_note=1,
            return_against=original.name,
            due_date=add_days(nowdate(), 30),
        )
        self.assertEqual(getdate(debit_note.get(DELIVERY_DATE)), getdate("2026-11-03"))
        returned = make_return_doc("Sales Invoice", original.name)
        returned.insert()
        self.assertEqual(getdate(returned.get(DELIVERY_DATE)), getdate("2026-11-03"))

    # REQ-002-D035
    def test_a_date_the_operator_changes_stays_and_isnt_copied(self):
        invoice = sales_invoice(
            customer("Example Firma"),
            posting_date="2026-11-28",
            set_posting_time=1,
            # After any posting date the test moves to.
            due_date=add_days(nowdate(), 30),
        )
        invoice.set(DELIVERY_DATE, "2026-11-03")
        invoice.save()
        invoice.posting_date = "2026-11-29"
        invoice.save()
        self.assertEqual(getdate(invoice.get(DELIVERY_DATE)), getdate("2026-11-03"))
        copy = frappe.copy_doc(invoice)
        copy.insert()
        self.assertEqual(getdate(copy.get(DELIVERY_DATE)), getdate(copy.posting_date))
        invoice.submit()
        self.assertEqual(getdate(invoice.get(DELIVERY_DATE)), getdate("2026-11-03"))
        # The form's Amend copies every field, the hidden one too.
        invoice.cancel()
        amendment = frappe.copy_doc(invoice)
        amendment.amended_from = invoice.name
        amendment.docstatus = 0
        amendment.insert()
        self.assertEqual(getdate(amendment.get(DELIVERY_DATE)), getdate(amendment.posting_date))

    # REQ-002-D036
    def test_a_date_the_operator_clears_stays_empty(self):
        invoice = sales_invoice(customer("Example Firma"))
        invoice.set(DELIVERY_DATE, None)
        invoice.save()
        invoice.submit()
        self.assertIsNone(invoice.get(DELIVERY_DATE))

    # REQ-002-D035
    def test_a_date_given_at_insert_is_the_operators(self):
        invoice = sales_invoice(customer("Example Firma"), **{DELIVERY_DATE: "2026-11-03"})
        self.assertEqual(getdate(invoice.get(DELIVERY_DATE)), getdate("2026-11-03"))
        invoice.save()
        self.assertEqual(getdate(invoice.get(DELIVERY_DATE)), getdate("2026-11-03"))
        # A copy in code, which takes every field over, doesn't take it.
        copy = frappe.copy_doc(invoice)
        copy.insert()
        self.assertEqual(getdate(copy.get(DELIVERY_DATE)), getdate(copy.posting_date))


class TestModeOfPayment(FieldsTestCase):
    # REQ-002-D087
    def test_the_settings_default_mode_of_payment(self):
        field = frappe.get_meta(SETTINGS).get_field(invoice_fields.DEFAULT_MODE_OF_PAYMENT)
        self.assertEqual((field.fieldtype, field.options), ("Link", "Mode of Payment"))
        frappe.db.set_single_value(
            SETTINGS, invoice_fields.DEFAULT_MODE_OF_PAYMENT, "Wire Transfer"
        )
        self.assertEqual(invoice_fields.default_mode_of_payment(), "Wire Transfer")
