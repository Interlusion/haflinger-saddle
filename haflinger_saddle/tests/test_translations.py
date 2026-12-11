"""The app's texts in German (REQ-001-PRS-NF004): every text the app marks for translation, as
Frappe's extraction finds it, has German, or is Frappe's or ERPNext's, which translate it; the
app changes none of theirs; and a German user sees the app's texts in German."""

import io
import os
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import frappe
from babel.messages.catalog import Catalog
from babel.messages.pofile import read_po
from frappe.gettext import translate
from frappe.gettext.translate import compile_translations
from frappe.tests import IntegrationTestCase

APP = "haflinger_saddle"


def in_language(test: IntegrationTestCase, lang: str) -> None:
    """The current user's language, with the app's German compiled, for the test."""
    compile_translations("haflinger_saddle", "de", force=True)
    frappe.translate.clear_cache()
    test.addCleanup(frappe.translate.clear_cache)
    test.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
    frappe.local.lang = lang


def extracted() -> Catalog:
    """The texts the app marks for translation, as Frappe extracts them for its template."""
    caught: dict[str, Catalog] = {}

    def keep(app: str, catalog: Catalog, locale: str | None = None) -> Path:
        caught["catalog"] = catalog
        return Path(os.devnull)

    with patch.object(translate, "write_catalog", keep), redirect_stdout(io.StringIO()):
        translate.generate_pot(APP)
    return caught["catalog"]


def german(app: str) -> Catalog:
    with translate.get_po_path(app, "de").open("rb") as f:
        return read_po(f)


def theirs() -> set[str]:
    """The texts of Frappe and ERPNext without a context, translated into German or not: Frappe
    merges every app's German into one dictionary, so the app's German of such a text would be
    theirs too."""
    texts = set()
    for app in ("frappe", "erpnext"):
        with translate.get_pot_path(app).open("rb") as f:
            template = read_po(f)
        for catalog in (german(app), template):
            texts |= {m.id for m in catalog if m.id and not m.context}
    return texts


class TestTranslations(IntegrationTestCase):
    def test_every_text_has_german(self):
        ours = german(APP)
        taken = theirs()
        missing = []
        for message in extracted():
            if not message.id or (message.context is None and message.id in taken):
                continue
            found = ours.get(message.id, context=message.context)
            if found is None or not found.string:
                missing.append(message.id)
            elif translate._placeholder_fields(found.string) != translate._placeholder_fields(
                message.id
            ):
                missing.append(f"{message.id} (placeholders)")
        self.assertEqual(missing, [])

    def test_no_text_of_frappe_or_erpnext_is_changed(self):
        taken = theirs()
        changed = [m.id for m in german(APP) if m.id and not m.context and m.id in taken]
        self.assertEqual(changed, [])

    def test_a_german_user_sees_the_app_in_german(self):
        translate.compile_translations(APP, "de", force=True)
        frappe.translate.clear_cache()
        self.addCleanup(frappe.translate.clear_cache)
        lang = frappe.local.lang
        frappe.local.lang = "de"
        self.addCleanup(setattr, frappe.local, "lang", lang)
        self.assertEqual(frappe._("Download E-Invoice"), "E-Rechnung herunterladen")
        self.assertEqual(frappe._("Tax number"), "Steuernummer (Finanzamt)")
        self.assertEqual(frappe._("Duplicate", context="E-Invoice Intake"), "Duplikat")
        # The profile None as the profile's field shows it, in Frappe's German.
        self.assertEqual(frappe._("None"), "Keine")
        refusal = frappe._(
            "Correct what is named, then submit it again. An invoice that needs no e-invoice gets "
            "the E-invoice profile None."
        )
        self.assertTrue(refusal.endswith("das E-Rechnungsprofil Keine."), refusal)
        # Frappe's own text stays Frappe's.
        self.assertEqual(frappe._("Duplicate"), "Duplizieren")
