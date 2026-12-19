"""A sales invoice gathered from ERPNext for the mapping (REQ-002-PRS-F010): the records it reads,
the codes only ERPNext can look up (REQ-001-PRS-F002, REQ-001-PRS-F003), the mode of payment
(REQ-002-PRS-F014), the bank account and the precision of each number field
(REQ-001-PRS-NF001). Each kind of invoice is made through ERPNext, mapped and written by
Haflinger in both profiles, and passes Haflinger's German VAT check without a blocking finding
(REQ-002-PRS-F012)."""

from typing import Any

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, get_fullname, getdate
from haflinger import Identifier, Invoice, check_german_vat, read_skonto, write_cii

from haflinger_saddle import codes
from haflinger_saddle.gather import sales_invoice_records
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    DEFAULT_MODE_OF_PAYMENT,
    DELIVERY_DATE,
    NUMBER_FIELDS,
    LineCodes,
    Records,
    to_invoice,
)
from haflinger_saddle.tests.test_codes import (
    DOMESTIC,
    EU_GOODS,
    ITEM_TAX,
    SALES,
    make_list,
    without_code_lists,
)

COMPANY = "Example GmbH"
CUSTOMER = "Example Gather AG"
# The item tax templates of the German setup, which hold the rates; the invoice's template holds
# rows of 0 %, as the form fetches them.
VAT_19, VAT_7, VAT_EXEMPT = "19% - EX", "7% - EX", "0 % - EX"
DOMESTIC_TAXES = [
    {
        "charge_type": "On Net Total",
        "account_head": account,
        "description": account,
        "rate": 0,
    }
    for account in ("2320 - Umsatzsteuer 19 % - EX", "2321 - Umsatzsteuer 7 % - EX")
]
# A made-up IBAN with right check digits, and a made-up BIC.
IBAN, BIC = "DE79 0000 0000 1234 5678 90", "EXAMDEFFXXX"
OTHER_IBAN = "DE16 0000 0000 2345 6789 01"
PROFILES = ("EN 16931", "XRechnung")


def insert(values: dict[str, Any]):
    return frappe.get_doc(values).insert()


def item(name: str, uom: str) -> str:
    if not frappe.db.exists("Item", name):
        insert(
            {
                "doctype": "Item",
                "item_code": name,
                "item_group": "Services",
                "stock_uom": uom,
                "is_stock_item": 0,
            }
        )
    return name


def bank_account(name: str, iban: str, *, is_default: int) -> str:
    """A bank account of the company, at the bank with the made-up BIC."""
    if not frappe.db.exists("Bank", "Example Bank"):
        insert({"doctype": "Bank", "bank_name": "Example Bank", "swift_number": BIC})
    # Its ledger account, under the chart's bank accounts.
    account = insert(
        {
            "doctype": "Account",
            "account_name": name,
            "parent_account": "1200 - Bank Accounts - EX",
            "company": COMPANY,
            "account_type": "Bank",
        }
    ).name
    return insert(
        {
            "doctype": "Bank Account",
            "account_name": name,
            "bank": "Example Bank",
            "is_company_account": 1,
            "company": COMPANY,
            "account": account,
            "iban": iban,
            "is_default": is_default,
        }
    ).name


def address(title: str, link: tuple[str, str], **values: Any) -> str:
    return insert(
        {
            "doctype": "Address",
            "address_title": title,
            "address_type": "Billing",
            "links": [{"link_doctype": link[0], "link_name": link[1]}],
            **values,
        }
    ).name


def with_app_fields(records: Records) -> Records:
    """The buyer reference XRechnung requires (BR-DE-15) and the delivery date an
    intra-community supply requires (BR-IC-11), in the fields the submit's change of the sales
    invoice adds (REQ-002-PRS-F008, REQ-002-PRS-F009)."""
    invoice = dict(records["invoice"])
    invoice[BUYER_REFERENCE] = "04011000-12345-67"
    invoice[DELIVERY_DATE] = invoice["posting_date"]
    return {**records, "invoice": invoice}


def set_for_the_test(case: IntegrationTestCase, doctype: str, field: str, value: Any) -> None:
    """Set a setting for the test: it is cached, which outlasts the rollback that ends it."""
    before = frappe.db.get_single_value(doctype, field)
    case.addCleanup(frappe.clear_cache)
    case.addCleanup(frappe.db.set_single_value, doctype, field, before)
    frappe.db.set_single_value(doctype, field, value)
    frappe.clear_cache()


class GatherTestCase(IntegrationTestCase):
    """The codes, addresses, bank account and items of a complete sales invoice of the company,
    for a customer in Austria."""

    def setUp(self):
        frappe.db.savepoint("gather")
        # A cleanup, unlike tearDown, runs also where setUp fails after this point.
        self.addCleanup(frappe.db.rollback, save_point="gather")
        frappe.set_user("Administrator")
        # The invoices these tests submit get no e-invoice, unless their customer has a profile.
        frappe.db.set_single_value("Haflinger Saddle Settings", "default_e_invoice_profile", "None")
        # On, ERPNext adds a row for each account of a line's item tax template, and the German
        # setup's templates name seven accounts at 19 %: ERPNext then charges 133 %.
        frappe.db.set_single_value("Accounts Settings", "add_taxes_from_item_tax_template", 0)
        without_code_lists()
        make_list(codes.UNITS, "2026-11-15", {"H87": [("UOM", "Nos")], "HUR": [("UOM", "Hour")]})
        make_list(
            codes.VAT_CATEGORIES,
            "2026-11-15",
            {
                "S": [(SALES, DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)],
                "K": [(SALES, EU_GOODS)],
            },
        )
        make_list(codes.EXEMPTION_REASONS, "2026-11-15", {"VATEX-EU-IC": [(SALES, EU_GOODS)]})
        make_list(
            codes.PAYMENT_MEANS,
            "2026-11-15",
            {"58": [("Mode of Payment", "Wire Transfer")], "10": [("Mode of Payment", "Cash")]},
        )
        frappe.db.set_value(
            "Company",
            COMPANY,
            {
                "email": "rechnung@example.com",
                "phone_no": "+49 30 1234567",
                "tax_id": "DE123456789",
            },
        )
        if not frappe.db.exists("Customer", CUSTOMER):
            insert({"doctype": "Customer", "customer_name": CUSTOMER, "customer_type": "Company"})
        frappe.db.set_value("Customer", CUSTOMER, "tax_id", "ATU12345678")
        self.company_address = address(
            "Example GmbH",
            ("Company", COMPANY),
            address_line1="Musterstraße 1",
            city="Berlin",
            pincode="10115",
            country="Germany",
            is_your_company_address=1,
        )
        self.customer_address = address(
            CUSTOMER,
            ("Customer", CUSTOMER),
            address_line1="Beispielweg 2",
            city="Wien",
            pincode="1010",
            country="Austria",
            # The buyer's electronic address, which XRechnung requires (PEPPOL-EN16931-R010).
            email_id="einkauf@example.com",
        )
        self.bank_account = bank_account("Example Giro", IBAN, is_default=1)
        self.services = item("Example service", "Nos")
        self.hours = item("Example hours", "Hour")

    def sales_invoice(self, **values: Any):
        """A draft sales invoice of two lines at 19 %: 2 at 50.00 and 1.5 hours at 80.00."""
        invoice: dict[str, Any] = {
            "doctype": "Sales Invoice",
            "company": COMPANY,
            "customer": CUSTOMER,
            "customer_address": self.customer_address,
            "shipping_address_name": self.customer_address,
            "company_address": self.company_address,
            "taxes_and_charges": DOMESTIC,
            "taxes": DOMESTIC_TAXES,
            "items": [
                {"item_code": self.services, "qty": 2, "rate": 50, "item_tax_template": VAT_19},
                {"item_code": self.hours, "qty": 1.5, "rate": 80, "item_tax_template": VAT_19},
            ],
        }
        invoice.update(values)
        return insert(invoice)

    def gather(self, invoice, profile: str = "EN 16931", default: str | None = "Wire Transfer"):
        return sales_invoice_records(invoice, profile=profile, default_mode_of_payment=default)


class TestGather(GatherTestCase):
    def assert_written(self, invoice) -> dict[str, Invoice]:
        """The invoice mapped and written by Haflinger, without a refusal, in both profiles, and
        without a blocking finding of the German VAT check."""
        mapped = {}
        for profile in PROFILES:
            with self.subTest(profile=profile):
                records = with_app_fields(self.gather(invoice, profile))
                mapped[profile] = to_invoice(records)
                written = write_cii(mapped[profile], timeout=60)
                blocking = [
                    f"{finding.rule}: {finding.text}"
                    for finding in check_german_vat(written, timeout=60)
                    if finding.flag in {"fatal", "error"}
                ]
                self.assertEqual(blocking, [])
        return mapped

    # What is gathered

    def test_the_records_the_mapping_reads(self):
        invoice = self.sales_invoice()
        records = self.gather(invoice, "XRechnung")
        self.assertEqual(records["profile"], "XRechnung")
        self.assertEqual(records["invoice"]["name"], invoice.name)
        self.assertEqual(records["company"]["email"], "rechnung@example.com")
        self.assertEqual(records["customer"]["name"], CUSTOMER)
        company_address, customer_address = records["company_address"], records["customer_address"]
        self.assertIsNotNone(company_address)
        self.assertIsNotNone(customer_address)
        self.assertEqual(company_address["address"]["city"], "Berlin")
        self.assertEqual(company_address["country_code"], "DE")
        self.assertEqual(customer_address["country_code"], "AT")
        self.assertIsNone(records["company_contact"])
        self.assertIsNone(records["returned_invoice"])

    # REQ-002-D054
    def test_the_user_who_submits(self):
        invoice = self.sales_invoice()
        # The Administrator, as whom a scheduled job submits, gives way to the company's name.
        self.assertIsNone(self.gather(invoice)["submitted_by"])
        user = frappe.get_doc(
            {
                "doctype": "User",
                "email": "max.mustermann@example.com",
                "first_name": "Max",
                "last_name": "Mustermann",
                "send_welcome_email": 0,
            }
        ).insert()
        frappe.set_user(user.name)
        self.addCleanup(frappe.set_user, "Administrator")
        self.assertEqual(self.gather(invoice)["submitted_by"], get_fullname(user.name))

    def test_each_lines_codes(self):
        records = self.gather(self.sales_invoice())
        self.assertEqual(
            list(records["line_codes"]),
            [
                LineCodes(
                    unit_code="H87",
                    vat_category="S",
                    exemption_reason_code=None,
                    exemption_reason=None,
                    from_item_template=True,
                ),
                LineCodes(
                    unit_code="HUR",
                    vat_category="S",
                    exemption_reason_code=None,
                    exemption_reason=None,
                    from_item_template=True,
                ),
            ],
        )

    def test_a_line_without_its_unit_code_is_refused_naming_its_row(self):
        invoice = self.sales_invoice(
            items=[
                {"item_code": self.services, "qty": 1, "rate": 50, "item_tax_template": VAT_19},
                {"item_code": self.services, "qty": 1, "rate": 50, "uom": "Box"},
            ]
        )
        with self.assertRaises(MappingError) as refused:
            self.gather(invoice)
        self.assertEqual((refused.exception.term, refused.exception.row), ("BT-130", 2))
        self.assertIn("Box", refused.exception.reason)

    def test_the_precision_of_each_number_field(self):
        precisions = self.gather(self.sales_invoice())["precisions"]
        self.assertEqual(
            {table: set(fields) for table, fields in precisions.items()},
            {table: set(fields) for table, fields in NUMBER_FIELDS.items()},
        )
        self.assertEqual(precisions["invoice"]["grand_total"], 2)
        self.assertEqual(precisions["invoice"]["conversion_rate"], 9)
        self.assertEqual(precisions["items"]["qty"], 3)

    # REQ-002-D057
    def test_the_buyers_electronic_address_is_its_billing_addresss(self):
        person = insert(
            {
                "doctype": "Contact",
                "first_name": "Eva",
                "email_ids": [{"email_id": "eva@example.com", "is_primary": 1}],
                "links": [{"link_doctype": "Customer", "link_name": CUSTOMER}],
            }
        )
        frappe.db.set_value("Address", self.customer_address, "email_id", None)
        invoice = self.sales_invoice(contact_person=person.name)
        # Added after the invoice was saved, as the address holds it at the submit.
        frappe.db.set_value("Address", self.customer_address, "email_id", "eingang@example.com")
        buyer = to_invoice(self.gather(invoice)).buyer
        self.assertIsNotNone(buyer)
        address = buyer.electronic_address
        self.assertEqual(address.value if address else None, "eingang@example.com")
        # The contact person is the buyer's contact.
        self.assertEqual(buyer.contact.email if buyer.contact else None, "eva@example.com")

    # REQ-002-D057
    def test_the_customers_primary_contact_where_the_address_has_no_e_mail(self):
        frappe.db.set_value("Address", self.customer_address, "email_id", None)
        contact = insert(
            {
                "doctype": "Contact",
                "first_name": "Example",
                "links": [{"link_doctype": "Customer", "link_name": CUSTOMER}],
            }
        )
        customer = frappe.get_doc("Customer", CUSTOMER)
        customer.customer_primary_contact = contact.name
        customer.save()
        invoice = self.sales_invoice()
        # Added after the customer was saved, which ERPNext's copy on the customer doesn't see.
        contact.reload()
        contact.add_email("zentrale@example.com", is_primary=True)
        contact.save()
        invoice.contact_person = None
        records = self.gather(invoice)
        self.assertIsNone(records["buyer_contact"])
        customer_contact = records["customer_contact"]
        self.assertIsNotNone(customer_contact)
        self.assertEqual(customer_contact["email_id"], "zentrale@example.com")
        self.assertFalse(records["customer"]["email_id"])
        buyer = to_invoice(records).buyer
        self.assertIsNotNone(buyer)
        address = buyer.electronic_address
        self.assertEqual(address.value if address else None, "zentrale@example.com")

    # REQ-002-D051, REQ-002-D056
    def test_the_supplier_number_at_the_customer(self):
        customer = frappe.get_doc("Customer", CUSTOMER)
        customer.append("supplier_numbers", {"company": COMPANY, "supplier_number": "L-4711"})
        customer.save()
        frappe.db.set_single_value("Selling Settings", "cust_master_name", "Naming Series")
        invoice = self.sales_invoice()
        self.assertEqual(self.gather(invoice)["customer_naming"], "Naming Series")
        mapped = self.assert_written(invoice)
        for invoice in mapped.values():
            self.assertIsNotNone(invoice.seller)
            self.assertEqual(invoice.seller.identifiers, (Identifier(value="L-4711"),))  # BT-29

    def test_the_contact_person_and_the_returned_invoice(self):
        contact = insert(
            {
                "doctype": "Contact",
                "first_name": "Erika",
                "last_name": "Mustermann",
                "email_ids": [{"email_id": "erika.mustermann@example.com", "is_primary": 1}],
                "phone_nos": [{"phone": "+49 30 7654321", "is_primary_phone": 1}],
                "links": [{"link_doctype": "Company", "link_name": COMPANY}],
            }
        )
        invoice = self.sales_invoice(company_contact_person=contact.name)
        invoice.submit()
        returned = make_return_doc("Sales Invoice", invoice.name)
        returned.insert()
        records = self.gather(returned)
        company_contact = records["company_contact"]
        self.assertIsNotNone(company_contact)
        self.assertEqual(company_contact["email_id"], "erika.mustermann@example.com")
        self.assertEqual(
            records["returned_invoice"], {"posting_date": getdate(invoice.posting_date)}
        )

    # The payment

    # REQ-002-D087
    # REQ-002-D059: BT-81, BT-84, BT-86
    def test_the_default_mode_of_payment_gives_its_code_and_the_bank_account(self):
        records = self.gather(self.sales_invoice())
        self.assertEqual(records["means_code"], "58")
        bank = records["bank_account"]
        self.assertIsNotNone(bank)
        self.assertEqual((bank["account"]["iban"], bank["swift_number"]), (IBAN, BIC))

    # REQ-002-D059: BT-84
    def test_the_customers_company_bank_account_comes_first(self):
        other = bank_account("Example Tagesgeld", OTHER_IBAN, is_default=0)
        frappe.db.set_value("Customer", CUSTOMER, "default_bank_account", other)
        bank = self.gather(self.sales_invoice())["bank_account"]
        self.assertIsNotNone(bank)
        self.assertEqual(bank["account"]["iban"], OTHER_IBAN)
        # Disabled, it gives way to the company's default.
        frappe.db.set_value("Bank Account", other, "disabled", 1)
        bank = self.gather(self.sales_invoice())["bank_account"]
        self.assertIsNotNone(bank)
        self.assertEqual(bank["account"]["iban"], IBAN)

    def test_without_a_mode_of_payment_there_is_no_code(self):
        self.assertIsNone(self.gather(self.sales_invoice(), default=None)["means_code"])

    def test_a_mode_of_payment_without_its_code_is_refused_naming_it(self):
        with self.assertRaises(MappingError) as refused:
            self.gather(self.sales_invoice(), default="Cheque")
        self.assertEqual(
            (refused.exception.term, refused.exception.field, refused.exception.row),
            ("BT-81", DEFAULT_MODE_OF_PAYMENT, None),
        )
        self.assertIn("Cheque", refused.exception.reason)

    # Each kind of invoice, gathered and written

    # REQ-002-D078
    def test_an_invoice_of_one_rate(self):
        mapped = self.assert_written(self.sales_invoice())["XRechnung"]
        self.assertEqual([line.vat_rate for line in mapped.lines], [19, 19])
        instructions = mapped.payment_instructions
        self.assertIsNotNone(instructions)
        self.assertEqual(instructions.means_code, "58")
        self.assertEqual(
            [transfer.account_id for transfer in instructions.credit_transfers],
            ["DE79000000001234567890"],
        )

    # REQ-002-D078
    def test_an_invoice_of_two_rates(self):
        invoice = self.sales_invoice(
            items=[
                {"item_code": self.services, "qty": 2, "rate": 50, "item_tax_template": VAT_19},
                {"item_code": self.services, "qty": 1, "rate": 30, "item_tax_template": VAT_7},
            ]
        )
        mapped = self.assert_written(invoice)["EN 16931"]
        self.assertEqual(
            {(group.rate, str(group.tax_amount)) for group in mapped.vat_breakdown},
            {(19, "19.00"), (7, "2.10")},
        )

    # REQ-001-D021
    # REQ-002-D078
    def test_an_invoice_of_two_categories(self):
        # Lines at 19 % and lines exempt, with their exemption reason.
        make_list(
            codes.VAT_CATEGORIES,
            "2026-11-16",
            {
                "S": [(SALES, DOMESTIC), (ITEM_TAX, VAT_19), (ITEM_TAX, VAT_7)],
                "K": [(SALES, EU_GOODS)],
                "E": [(ITEM_TAX, VAT_EXEMPT)],
            },
        )
        make_list(
            codes.EXEMPTION_REASONS,
            "2026-11-16",
            {"VATEX-EU-IC": [(SALES, EU_GOODS)], "VATEX-EU-132-1I": [(ITEM_TAX, VAT_EXEMPT)]},
        )
        invoice = self.sales_invoice(
            items=[
                {"item_code": self.services, "qty": 2, "rate": 50, "item_tax_template": VAT_19},
                {"item_code": self.services, "qty": 1, "rate": 30, "item_tax_template": VAT_EXEMPT},
            ]
        )
        mapped = self.assert_written(invoice)["EN 16931"]
        self.assertEqual(
            {(group.category_code, str(group.tax_amount)) for group in mapped.vat_breakdown},
            {("S", "19.00"), ("E", "0.00")},
        )

    # REQ-001-D020
    def test_an_item_tax_template_the_invoice_doesnt_apply(self):
        # An intra-community supply under a template without rows: ERPNext charges no 19 %, and
        # the lines take the template's category, not their item tax template's.
        invoice = self.sales_invoice(taxes_and_charges=EU_GOODS, taxes=[])
        self.assertEqual(invoice.total_taxes_and_charges, 0)
        records = self.gather(invoice)
        self.assertEqual([codes["vat_category"] for codes in records["line_codes"]], ["K", "K"])
        mapped = self.assert_written(invoice)["EN 16931"]
        (group,) = mapped.vat_breakdown
        self.assertEqual((group.category_code, group.exemption_reason_code), ("K", "VATEX-EU-IC"))
        # On the domestic invoice, whose rows hold its accounts, the item tax template's; and on
        # one without a taxes and charges template, which has nothing else to go by.
        for invoice in (
            self.sales_invoice(),
            self.sales_invoice(taxes_and_charges=None, taxes=[]),
        ):
            records = self.gather(invoice)
            categories = [codes["vat_category"] for codes in records["line_codes"]]
            self.assertEqual(categories, ["S", "S"])

    def assert_vat_per_rate_as_tax_rows(self, invoice):
        """BT-117 as ERPNext's tax rows, one per rate in its German setup; their amounts."""
        rows = sorted(row.tax_amount for row in invoice.taxes if row.tax_amount)
        groups = self.assert_written(invoice)["EN 16931"].vat_breakdown
        self.assertEqual(sorted(float(group.tax_amount or 0) for group in groups), rows)
        return rows

    # REQ-002-D070
    def test_vat_per_rate_as_erpnext_rounds_its_tax_rows(self):
        # 17.50 at 7 % is 1.225: the site's rounding method rounds it as ERPNext's tax row.
        items = [
            {"item_code": self.services, "qty": 2, "rate": 50, "item_tax_template": VAT_19},
            {"item_code": self.services, "qty": 1, "rate": 17.5, "item_tax_template": VAT_7},
        ]
        methods = ("Banker's Rounding", "Commercial Rounding", "Banker's Rounding (legacy)")
        for method in methods:
            with self.subTest(method=method):
                set_for_the_test(self, "System Settings", "rounding_method", method)
                rows = self.assert_vat_per_rate_as_tax_rows(self.sales_invoice(items=items))
                self.assertIn(1.22 if method == "Banker's Rounding" else 1.23, rows)

    # REQ-002-D071
    def test_vat_per_rate_as_erpnext_rounds_its_tax_rows_line_by_line(self):
        # Two lines of 17.50 at 7 %: 1.23 each, rounded line by line; 2.45 together.
        set_for_the_test(self, "System Settings", "rounding_method", "Commercial Rounding")
        items = [
            {"item_code": self.services, "qty": 2, "rate": 50, "item_tax_template": VAT_19},
            {"item_code": self.services, "qty": 1, "rate": 17.5, "item_tax_template": VAT_7},
            {"item_code": self.services, "qty": 1, "rate": 17.5, "item_tax_template": VAT_7},
        ]
        for row_wise in (1, 0):
            with self.subTest(row_wise=row_wise):
                set_for_the_test(self, "Accounts Settings", "round_row_wise_tax", row_wise)
                rows = self.assert_vat_per_rate_as_tax_rows(self.sales_invoice(items=items))
                self.assertIn(2.46 if row_wise else 2.45, rows)

    # REQ-002-D066, REQ-002-D078
    def test_an_additional_discount(self):
        # 10 % of the grand total takes as much off the lines' net amounts as 10 % of the net.
        for apply_on in ("Net Total", "Grand Total"):
            with self.subTest(apply_on=apply_on):
                invoice = self.sales_invoice(
                    items=[
                        {
                            "item_code": self.services,
                            "qty": 2,
                            "rate": 50,
                            "item_tax_template": VAT_19,
                        },
                        {
                            "item_code": self.services,
                            "qty": 1,
                            "rate": 30,
                            "item_tax_template": VAT_7,
                        },
                    ],
                    apply_discount_on=apply_on,
                    additional_discount_percentage=10,
                )
                totals = self.assert_written(invoice)["EN 16931"].totals
                self.assertIsNotNone(totals)
                self.assertEqual(str(totals.allowance_total), "13.00")  # BT-107

    # REQ-002-D078
    def test_a_rounding_adjustment(self):
        # Rounded to whole euros, as to a currency's smallest coin.
        frappe.db.set_value("Currency", "EUR", "smallest_currency_fraction_value", 1)
        invoice = self.sales_invoice(disable_rounded_total=0)
        self.assertEqual(invoice.rounding_adjustment, 0.2)
        totals = self.assert_written(invoice)["EN 16931"].totals
        self.assertIsNotNone(totals)
        self.assertEqual((str(totals.rounding_amount), str(totals.amount_due)), ("0.20", "262.00"))

    # REQ-002-D047, REQ-002-D078
    def test_a_return(self):
        invoice = self.sales_invoice()
        invoice.submit()
        returned = make_return_doc("Sales Invoice", invoice.name)
        returned.insert()
        mapped = self.assert_written(returned)["EN 16931"]
        self.assertEqual(mapped.type_code, "381")
        self.assertEqual([str(line.quantity) for line in mapped.lines], ["2.000", "1.500"])

    # REQ-002-D078
    def test_a_foreign_currency(self):
        frappe.db.set_value("Currency", "USD", "enabled", 1)
        # Against the customer's receivable account in euros.
        frappe.db.set_single_value(
            "Accounts Settings", "allow_multi_currency_invoices_against_single_party_account", 1
        )
        invoice = self.sales_invoice(currency="USD", conversion_rate=0.9)
        mapped = self.assert_written(invoice)["EN 16931"]
        self.assertEqual((mapped.currency_code, mapped.tax_currency_code), ("USD", "EUR"))

    # REQ-002-D078
    def test_an_intra_community_supply(self):
        invoice = self.sales_invoice(
            taxes_and_charges=EU_GOODS,
            taxes=[],
            items=[{"item_code": self.services, "qty": 2, "rate": 50}],
        )
        mapped = self.assert_written(invoice)["EN 16931"]
        (group,) = mapped.vat_breakdown
        self.assertEqual((group.category_code, group.exemption_reason_code), ("K", "VATEX-EU-IC"))

    # REQ-002-D078, REQ-002-D085, REQ-002-D098
    def test_skonto(self):
        term = insert(
            {
                "doctype": "Payment Term",
                "payment_term_name": "Example 2 % in 10 days, net in 30",
                "description": "Zahlbar innerhalb von 30 Tagen",
                "invoice_portion": 100,
                "mode_of_payment": "Wire Transfer",
                "due_date_based_on": "Day(s) after invoice date",
                "credit_days": 30,
                "discount_type": "Percentage",
                "discount": 2,
                "discount_validity_based_on": "Day(s) after invoice date",
                "discount_validity": 10,
            }
        )
        template = insert(
            {
                "doctype": "Payment Terms Template",
                "template_name": "Example Skonto",
                "terms": [{"payment_term": term.name, "invoice_portion": 100}],
            }
        )
        invoice = self.sales_invoice(payment_terms_template=template.name)
        self.assertEqual(
            getdate(invoice.payment_schedule[0].discount_date),
            getdate(add_days(invoice.posting_date, 10)),
        )
        mapped = self.assert_written(invoice)["XRechnung"]
        self.assertEqual([skonto.days for skonto in read_skonto(mapped.payment_terms)], [10])

    # REQ-002-D072, REQ-002-D078
    def test_an_advance(self):
        # Received from the customer before the invoice, into the company's bank account.
        bank = frappe.db.get_value("Bank Account", self.bank_account, "account")
        advance = insert(
            {
                "doctype": "Payment Entry",
                "payment_type": "Receive",
                "company": COMPANY,
                "party_type": "Customer",
                "party": CUSTOMER,
                "paid_to": bank,
                "paid_amount": 100,
                "received_amount": 100,
                "reference_no": "Example advance",
                "reference_date": frappe.utils.today(),
            }
        )
        advance.submit()
        # Inserted as submitted, as through the REST API: ERPNext allocates the advance after it
        # has summed its "Total Advance", and books what it allocated.
        invoice = self.sales_invoice(allocate_advances_automatically=1, docstatus=1)
        invoice.reload()
        self.assertEqual(invoice.outstanding_amount, 161.8)
        totals = self.assert_written(invoice)["EN 16931"].totals
        self.assertIsNotNone(totals)
        self.assertEqual((str(totals.prepaid_amount), str(totals.amount_due)), ("100.00", "161.80"))

    # REQ-002-D078, REQ-002-D086
    def test_a_pos_invoice(self):
        invoice = self.sales_invoice(
            is_pos=1,
            payments=[{"mode_of_payment": "Cash", "amount": 261.8}],
        )
        mapped = self.assert_written(invoice)["EN 16931"]
        instructions, totals = mapped.payment_instructions, mapped.totals
        self.assertIsNotNone(instructions)
        self.assertIsNotNone(totals)
        self.assertEqual((instructions.means_code, instructions.credit_transfers), ("10", ()))
        self.assertEqual(str(totals.prepaid_amount), "261.80")
