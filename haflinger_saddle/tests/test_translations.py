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

from haflinger_saddle.intake import reasons
from haflinger_saddle.mapping import purchase_invoice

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


# The texts an intake stores and the app reads back, in English and German (`_written` and the
# matching of the unit and type code reasons in haflinger_saddle/intake/). A stored text stays as
# it was written, so a release that rewords one leaves the intakes holding the old words
# unrecognized: their next step turns general, and an intake whose draft was deleted offers to
# record its supplier's tax ID or account again. To change one, keep its old words recognized, or
# rewrite the stored texts in a patch, then change it here.
STORED = {
    "no draft made yet": "noch kein Entwurf erstellt",
    "reading stopped": "Lesen abgebrochen",
    "queued again": "erneut eingereiht",
    "reading not started": "Lesen nicht begonnen",
    "the reading's time was up before the draft was made": (
        "die Zeit zum Lesen war abgelaufen, bevor der Entwurf erstellt war"
    ),
    "the draft couldn't be made; an administrator finds why in the Error Log": (
        "der Entwurf konnte nicht erstellt werden; ein Administrator findet den Grund im "
        "Fehlerprotokoll"
    ),
    "draft deleted": "Entwurf gelöscht",
    "a unit to pick for {0}": "Einheit zu wählen für {0}",
    "no unit carries it": "keiner Einheit zugeordnet",
    "the draft can't take: {0}": "das kann der Entwurf nicht übernehmen: {0}",
    "The type code {0} is no invoice the app makes a draft of at once; Create draft makes an "
    "invoice of it": (
        "Der Typcode {0} ist keine Rechnung, von der die App sofort einen Entwurf erstellt; "
        "Entwurf erstellen macht eine Rechnung daraus"
    ),
    "The type code {0} is no invoice the app makes a draft of at once; Create draft makes an "
    "invoice of it. It corrects {1} (BT-25): check that it isn't booked": (
        "Der Typcode {0} ist keine Rechnung, von der die App sofort einen Entwurf erstellt; "
        "Entwurf erstellen macht eine Rechnung daraus. Sie korrigiert {1} (BT-25): Prüfen Sie, "
        "dass sie nicht gebucht ist"
    ),
}
# A file's result as reading stored it, in English, before files read as an e-invoice were
# marked so: the app still takes such a file for the intake's e-invoice by its result
# (`_is_e_invoice`), which keeps it on the draft.
E_INVOICE = "E-invoice"


class TestTranslations(IntegrationTestCase):
    # REQ-001-D087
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

    # REQ-001-D088
    def test_no_text_of_frappe_or_erpnext_is_changed(self):
        taken = theirs()
        changed = [m.id for m in german(APP) if m.id and not m.context and m.id in taken]
        self.assertEqual(changed, [])

    # REQ-001-D089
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

    def test_the_texts_an_intake_stores_keep_their_words(self):
        # Reworded, the app no longer recognizes what intakes stored before (`STORED`).
        written = [
            reasons.NO_DRAFT_YET,
            reasons.READING_STOPPED,
            reasons.QUEUED_AGAIN,
            reasons.NOT_STARTED,
            reasons.TIME_UP,
            reasons.DRAFT_STOPPED,
            reasons.DRAFT_DELETED,
            reasons._unit_template("en"),
            reasons._no_unit("en"),
            *purchase_invoice.TYPE_CODE_REFUSALS,
        ]
        self.assertEqual([text for text in written if text not in STORED], [])
        self.assertEqual(reasons.E_INVOICE, E_INVOICE)
        marked = {message.id for message in extracted()}
        ours = german(APP)
        self.assertEqual([text for text in STORED if text not in marked], [])
        self.assertEqual(
            {text: found.string for text in STORED if (found := ours.get(text))}, STORED
        )
