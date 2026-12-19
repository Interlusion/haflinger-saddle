"""Codes from ERPNext's records (REQ-001-PRS-F002) and the VAT category from the tax setup
(REQ-001-PRS-F003). Each test makes the code lists it needs, as the app's own lists come from the
Commission at install (REQ-001-PRS-F008)."""

import frappe
from frappe.tests import IntegrationTestCase

from haflinger_saddle import codes
from haflinger_saddle.mapping.errors import MappingError

COMPANY = "Example GmbH"
SALES = "Sales Taxes and Charges Template"
PURCHASE = "Purchase Taxes and Charges Template"
ITEM_TAX = "Item Tax Template"
DOMESTIC = "Lieferung oder sonstige Leistung im Inland - EX"
EU_GOODS = "Lieferung an Unternehmen in der EU - EX"
EU_SERVICES = "Sonstige Leistung an Unternehmen in der EU - EX"
EXPORT = "Lieferung in Drittland - EX"
BUILDING = "Bauleistungen nach § 13b UStG - EX"
ZERO = "Nullsteuersatz nach § 12 Abs. 3 UStG - EX"
PURCHASE_DOMESTIC = "Lieferung aus dem Inland - EX"


def without_code_lists() -> None:
    """A site without code lists, and without the codes ERPNext gives its units of measure in
    their own Common Code field, so that a test's own codes are the only ones, whatever the
    install brought; rolled back with the test."""
    for name in frappe.get_all("Code List", pluck="name"):
        frappe.db.delete("Common Code", {"code_list": name})
        frappe.db.delete("Code List", name)
    frappe.db.set_value("UOM", {"common_code": ["is", "set"]}, "common_code", None)


def make_list(
    uri: str,
    version: str,
    links: dict[str, list[tuple[str, str]]],
    *,
    name: str | None = None,
    title: str = "Name of",
) -> str:
    """A version of a code list, with each code linked to the records given."""
    name = name or f"{uri}-{version}"
    frappe.get_doc(
        {
            "doctype": "Code List",
            "name": name,
            "title": uri.rpartition(":")[2],
            "canonical_uri": uri,
            "version": version,
        }
    ).insert()
    for code, records in links.items():
        frappe.get_doc(
            {
                "doctype": "Common Code",
                "code_list": name,
                "common_code": code,
                "title": f"{title} {code}",
                "applies_to": [{"link_doctype": d, "link_name": n} for d, n in records],
            }
        ).insert()
    return name


class CodesTestCase(IntegrationTestCase):
    def setUp(self):
        frappe.db.savepoint("codes")
        # A cleanup, unlike tearDown, runs also where setUp fails after this point.
        self.addCleanup(frappe.db.rollback, save_point="codes")
        without_code_lists()


class TestCurrencyAndCountry(CodesTestCase):
    # REQ-001-D003
    def test_a_currency_is_its_name(self):
        self.assertEqual(codes.currency_code("EUR"), "EUR")
        self.assertEqual(codes.currency_for("EUR"), "EUR")

    def test_a_currency_code_without_an_enabled_record_is_reported(self):
        frappe.db.set_value("Currency", "USD", "enabled", 0)
        for code in ["XXY", "eur", "EUR ", "USD"]:
            with self.subTest(code=code), self.assertRaises(MappingError) as reported:
                codes.currency_for(code)
            self.assertIn(code, reported.exception.reason)

    # REQ-001-D003
    def test_a_country_is_its_code_in_capitals(self):
        self.assertEqual(codes.country_code("Germany"), "DE")
        self.assertEqual(codes.country_for("DE"), "Germany")

    def test_a_country_without_its_code_is_refused_naming_it(self):
        frappe.db.set_value("Country", "Germany", "code", "")
        with self.assertRaises(MappingError) as refused:
            codes.country_code("Germany")
        self.assertIn("Germany", refused.exception.reason)

    def test_a_country_code_of_no_country_or_several_is_reported(self):
        with self.assertRaises(MappingError) as reported:
            codes.country_for("QQ")
        self.assertIn("QQ", reported.exception.reason)
        frappe.db.set_value("Country", "Austria", "code", "de")
        with self.assertRaises(MappingError) as reported:
            codes.country_for("DE")
        self.assertIn("DE", reported.exception.reason)

    def test_a_country_code_names_the_country_the_supplier_gets(self):
        # The intake shows the country `country_for` gives the new supplier, or none.
        self.assertEqual(codes.country_name("DE"), codes.country_for("DE"))
        self.assertIsNone(codes.country_name("QQ"))
        self.assertIsNone(codes.country_name("de"))
        frappe.db.set_value("Country", "Austria", "code", "de")
        self.assertIsNone(codes.country_name("DE"))


class TestLinkedCodes(CodesTestCase):
    # REQ-001-D003
    def test_a_unit_of_measure_gives_its_linked_code_and_back(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")], "XBX": [("UOM", "Box")]})
        self.assertEqual(codes.unit_code("Nos"), "H87")
        self.assertEqual(codes.uom_for("XBX"), "Box")

    # REQ-001-D003
    def test_a_mode_of_payment_gives_its_linked_code_and_back(self):
        make_list(codes.PAYMENT_MEANS, "2026-05-15", {"58": [("Mode of Payment", "Wire Transfer")]})
        self.assertEqual(codes.payment_means_code("Wire Transfer"), "58")
        self.assertEqual(codes.mode_of_payment_for("58"), "Wire Transfer")

    # REQ-001-D004
    def test_a_unit_of_measure_without_a_code_is_refused_naming_it(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]})
        with self.assertRaises(MappingError) as refused:
            codes.unit_code("Box")
        self.assertIn("Box", refused.exception.reason)
        # The field that would do as well.
        self.assertIn("Common Code", refused.exception.reason)

    # REQ-001-D006
    def test_a_unit_no_code_links_gives_its_own_common_code_and_back(self):
        # The list holds the code, linked to nothing.
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")], "XBX": []})
        frappe.db.set_value("UOM", "Box", "common_code", "XBX")
        self.assertEqual(codes.unit_code("Box"), "XBX")
        self.assertEqual(codes.uom_for("XBX"), "Box")

    # REQ-001-D008
    def test_an_own_code_the_list_doesnt_hold_is_refused_naming_it(self):
        # As ERPNext gives Box: the list's code for a box is XBX.
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")], "XBX": []})
        frappe.db.set_value("UOM", "Box", "common_code", "BX")
        with self.assertRaises(MappingError) as refused:
            codes.unit_code("Box")
        for named in ("Box", '"BX"', "Common Code"):
            self.assertIn(named, refused.exception.reason)
        with self.assertRaises(MappingError):
            codes.uom_for("BX")

    # REQ-001-D007
    def test_a_linked_code_wins_over_the_units_own(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")], "C62": []})
        frappe.db.set_value("UOM", "Nos", "common_code", "C62")
        self.assertEqual(codes.unit_code("Nos"), "H87")
        with self.assertRaises(MappingError) as reported:
            codes.uom_for("C62")
        self.assertIn("C62", reported.exception.reason)

    # REQ-001-D009
    def test_a_code_linked_to_one_unit_isnt_carried_by_anothers_own_field(self):
        # As a site that linked C62 to Nos, where ERPNext gives Unit C62 too.
        make_list(codes.UNITS, "2026-05-15", {"C62": [("UOM", "Nos")]})
        frappe.db.set_value("UOM", "Unit", "common_code", "C62")
        self.assertEqual(codes.uoms_for("C62"), ["Nos"])
        with self.assertRaises(MappingError) as refused:
            codes.unit_code("Unit")
        self.assertIn("Unit", refused.exception.reason)

    # REQ-001-D005
    def test_a_unit_of_measure_linked_to_two_codes_is_refused_naming_them(self):
        name = make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]})
        # ERPNext's own validation refuses a second link; data that bypassed it is refused here.
        second = frappe.get_doc(
            {
                "doctype": "Common Code",
                "code_list": name,
                "common_code": "C62",
                "title": "Name of C62",
                "applies_to": [{"link_doctype": "UOM", "link_name": "Nos"}],
            }
        )
        second.flags.ignore_validate = True
        second.insert()
        with self.assertRaises(MappingError) as refused:
            codes.unit_code("Nos")
        self.assertIn("Nos", refused.exception.reason)
        self.assertIn("C62", refused.exception.reason)
        self.assertIn("H87", refused.exception.reason)
        self.assertIn("several codes in the list of units", refused.exception.reason)

    # REQ-001-D010, REQ-001-D011
    def test_a_unit_code_two_units_carry_or_none_carries_is_reported(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos"), ("UOM", "Box")]})
        with self.assertRaises(MappingError) as reported:
            codes.uom_for("H87")
        self.assertIn("H87", reported.exception.reason)
        with self.assertRaises(MappingError) as reported:
            codes.uom_for("KGM")
        self.assertIn("KGM", reported.exception.reason)

    # REQ-001-D012
    def test_a_unit_code_is_compared_exactly(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]})
        with self.assertRaises(MappingError) as reported:
            codes.uom_for("h87")
        self.assertIn("h87", reported.exception.reason)

    # REQ-001-D013
    def test_a_disabled_unit_of_measure_doesnt_carry_its_code(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos"), ("UOM", "Box")]})
        frappe.db.set_value("UOM", "Box", "enabled", 0)
        self.assertEqual(codes.uom_for("H87"), "Nos")
        frappe.db.set_value("UOM", "Nos", "enabled", 0)
        with self.assertRaises(MappingError):
            codes.uom_for("H87")

    # REQ-001-D014
    def test_an_older_versions_code_no_longer_finds_a_unit_whose_code_is_now_another(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]})
        make_list(codes.UNITS, "2026-11-15", {"C62": [("UOM", "Nos")]})
        self.assertEqual(codes.unit_code("Nos"), "C62")
        self.assertEqual(codes.uom_for("C62"), "Nos")
        with self.assertRaises(MappingError) as reported:
            codes.uom_for("H87")
        self.assertIn("H87", reported.exception.reason)

    def test_lists_of_one_version_that_name_a_code_differently_give_one_code(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]})
        make_list(
            codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]}, name="units-de", title="Name für"
        )
        self.assertEqual(codes.unit_code("Nos"), "H87")

    def test_versions_that_sort_alike_count_together(self):
        make_list(codes.UNITS, "1.0", {"H87": [("UOM", "Nos")]})
        make_list(codes.UNITS, "1.00", {"H87": [("UOM", "Box")]})
        with self.assertRaises(MappingError) as reported:
            codes.uom_for("H87")
        self.assertIn("Box", reported.exception.reason)
        self.assertIn("Nos", reported.exception.reason)

    def test_an_empty_record_is_refused_and_a_refusal_names_where_it_is(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]})
        for uom in [None, "", "Box"]:
            with self.subTest(uom=uom), self.assertRaises(MappingError) as refused:
                codes.unit_code(uom, term="BT-130", field="UOM", row=2)
            error = refused.exception
            self.assertEqual((error.term, error.field, error.row), ("BT-130", "UOM", 2))

    def test_without_the_list_a_record_is_refused(self):
        with self.assertRaises(MappingError) as refused:
            codes.unit_code("Nos")
        self.assertIn("Nos", refused.exception.reason)

    def test_the_latest_version_that_links_the_record_counts(self):
        make_list(codes.UNITS, "2026-05-15", {"H87": [("UOM", "Nos")]})
        # A newer version, imported but not linked yet, leaves the older one's links in force.
        make_list(codes.UNITS, "2026-11-15", {"C62": []})
        self.assertEqual(codes.unit_code("Nos"), "H87")
        self.assertEqual(codes.uom_for("H87"), "Nos")
        # Once the newer version links the record, it counts.
        make_list(codes.UNITS, "2027-05-15", {"C62": [("UOM", "Nos")]})
        self.assertEqual(codes.unit_code("Nos"), "C62")
        self.assertEqual(codes.uom_for("C62"), "Nos")

    def test_versions_are_compared_as_numbers(self):
        make_list(codes.PAYMENT_MEANS, "9", {"30": [("Mode of Payment", "Wire Transfer")]})
        make_list(codes.PAYMENT_MEANS, "10", {"58": [("Mode of Payment", "Wire Transfer")]})
        self.assertEqual(codes.payment_means_code("Wire Transfer"), "58")


class TestCodeNames(CodesTestCase):
    def test_a_code_is_named_by_its_latest_list(self):
        make_list(codes.UNITS, "2026-11-01", {"H87": []}, title="Old")
        self.assertEqual(codes.named(codes.UNITS, "H87"), "H87 (Old H87)")
        # Of two lists of one version, as in two languages, always the same; one without a name
        # doesn't count.
        for name, title in (("German", "Stück"), ("English", "piece"), ("Empty", "")):
            make_list(codes.UNITS, "2026-12-01", {"H87": []}, name=name, title=title)
        frappe.db.set_value("Common Code", {"code_list": "Empty"}, "title", "")
        self.assertEqual(codes.code_name(codes.UNITS, "H87"), "Stück H87")
        self.assertEqual(codes.named(codes.UNITS, "h87"), "h87")
        self.assertIsNone(codes.code_name(codes.UNITS, "XYZ"))


class TestVatCategory(CodesTestCase):
    def setUp(self):
        super().setUp()
        make_list(
            codes.VAT_CATEGORIES,
            "2026-05-15",
            {
                "S": [(SALES, DOMESTIC), (PURCHASE, PURCHASE_DOMESTIC), (ITEM_TAX, "19% - EX")],
                "Z": [(SALES, ZERO)],
                "E": [(ITEM_TAX, "0 % - EX")],
                "AE": [(SALES, BUILDING)],
                "K": [(SALES, EU_GOODS)],
                "G": [(SALES, EXPORT)],
            },
        )
        make_list(
            codes.EXEMPTION_REASONS,
            "2026-05-15",
            {"VATEX-EU-IC": [(SALES, EU_GOODS)], "VATEX-EU-AE": [(SALES, BUILDING)]},
        )

    # REQ-001-D003, REQ-001-D015
    def test_each_template_gives_its_category(self):
        for doctype, template, category in [
            (SALES, DOMESTIC, "S"),
            (SALES, ZERO, "Z"),
            (ITEM_TAX, "0 % - EX", "E"),
            (SALES, BUILDING, "AE"),
            (SALES, EU_GOODS, "K"),
            (PURCHASE, PURCHASE_DOMESTIC, "S"),
        ]:
            with self.subTest(template=template):
                self.assertEqual(codes.vat_category(doctype, template), category)

    # REQ-001-D019
    def test_two_templates_of_zero_percent_give_different_categories(self):
        self.assertEqual(codes.vat_category(SALES, EU_GOODS), "K")
        self.assertEqual(codes.vat_category(SALES, EXPORT), "G")

    # REQ-001-D015, REQ-001-D017
    def test_the_exemption_reason_comes_with_its_name_where_one_is_assigned(self):
        self.assertEqual(
            codes.exemption_reason(SALES, EU_GOODS), ("VATEX-EU-IC", "Name of VATEX-EU-IC")
        )
        self.assertIsNone(codes.exemption_reason(SALES, DOMESTIC))

    # REQ-001-D016
    def test_a_system_manager_links_a_category_to_a_template(self):
        # The only role ERPNext lets edit a Common Code (REQ-001-PRS-F003).
        self.addCleanup(frappe.set_user, "Administrator")
        for role, may in (("Accounts Manager", False), ("System Manager", True)):
            email = f"{role.lower().replace(' ', '-')}-codes@example.com"
            if not frappe.db.exists("User", email):
                frappe.get_doc(
                    {
                        "doctype": "User",
                        "email": email,
                        "first_name": role,
                        "send_welcome_email": 0,
                        "roles": [{"role": role}],
                    }
                ).insert()
            linked = ((codes.VAT_CATEGORIES, "AE"), (codes.EXEMPTION_REASONS, "VATEX-EU-AE"))
            for uri, code in linked:
                with self.subTest(role=role, code=code):
                    frappe.set_user(email)
                    doc = frappe.get_doc(
                        "Common Code", {"code_list": f"{uri}-2026-05-15", "common_code": code}
                    )
                    doc.append("applies_to", {"link_doctype": SALES, "link_name": EU_SERVICES})
                    if may:
                        doc.save()
                    else:
                        with self.assertRaises(frappe.PermissionError):
                            doc.save()
                    frappe.set_user("Administrator")
        self.assertEqual(codes.vat_category(SALES, EU_SERVICES), "AE")
        self.assertEqual(
            codes.exemption_reason(SALES, EU_SERVICES), ("VATEX-EU-AE", "Name of VATEX-EU-AE")
        )

    # REQ-001-D015
    def test_a_line_takes_its_item_tax_templates_category_else_the_invoices(self):
        self.assertEqual(
            codes.line_tax_template("Sales Invoice", DOMESTIC, "0 % - EX"), (ITEM_TAX, "0 % - EX")
        )
        self.assertEqual(
            codes.line_tax_template("Sales Invoice", DOMESTIC, None), (SALES, DOMESTIC)
        )
        self.assertEqual(
            codes.line_tax_template("Purchase Invoice", PURCHASE_DOMESTIC, None),
            (PURCHASE, PURCHASE_DOMESTIC),
        )

    # REQ-001-D023
    def test_a_template_without_a_category_is_refused_naming_it(self):
        with self.assertRaises(MappingError) as refused:
            codes.vat_category(SALES, EU_SERVICES)
        self.assertIn(EU_SERVICES, refused.exception.reason)

    # REQ-001-D024
    def test_a_line_without_a_template_on_an_invoice_without_one_is_refused(self):
        with self.assertRaises(MappingError) as refused:
            codes.line_tax_template("Sales Invoice", None, None, row=3)
        self.assertEqual(refused.exception.field, "Sales Taxes and Charges Template")
        self.assertEqual(refused.exception.row, 3)
