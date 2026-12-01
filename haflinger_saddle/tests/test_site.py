"""The test site the Frappe layer's tests run in (ADR-002): the app installed beside ERPNext,
Haflinger and Ghostscript available, and the company the setup made."""

import shutil

import frappe
from frappe.tests import IntegrationTestCase


class TestSite(IntegrationTestCase):
    def test_the_app_is_installed_beside_erpnext(self):
        self.assertIn("erpnext", frappe.get_installed_apps())
        self.assertIn("haflinger_saddle", frappe.get_installed_apps())

    def test_haflinger_is_importable_with_its_pdf_extra(self):
        import haflinger
        import haflinger.pdf

        self.assertTrue(callable(haflinger.read_invoice))
        self.assertTrue(callable(haflinger.pdf.embed))

    def test_ghostscript_is_installed(self):
        self.assertIsNotNone(shutil.which("gs"))

    def test_the_setup_made_a_german_company_in_euros(self):
        company = frappe.get_doc("Company", "Example GmbH")
        self.assertEqual((company.country, company.default_currency), ("Germany", "EUR"))
