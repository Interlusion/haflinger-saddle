"""Installing and uninstalling the app on a site with ERPNext (REQ-001-PRS-NF003), on a site of its
own: the checks tests/site/install.sh runs before the install, while the app is installed and
after it is uninstalled, with the bench's Python from its `sites` directory,
`python -m haflinger_saddle.tests.install_check SITE STEP` (`bench execute` refuses a module of an
app the site hasn't installed). What one step leaves for the next is kept in a file of the site; a
failed check raises, and the script stops.
"""

import json
import sys
from pathlib import Path

import frappe
from frappe import _
from frappe.desk.form.load import getdoc, getdoctype

from haflinger_saddle import code_lists, codes, invoice_fields, kept
from haflinger_saddle.install import MODULE
from haflinger_saddle.tests.test_kept import HANDED_OUT, purchase_invoice, sales_invoice

INVOICES = ("Sales Invoice", "Purchase Invoice")


class InstallCheckError(Exception):
    """A check failed."""


def _check(condition: object, failure: str) -> None:
    if not condition:
        raise InstallCheckError(failure)


def _state() -> Path:
    return Path(frappe.get_site_path("install-check.json"))


def _save(state: dict) -> None:
    _state().write_text(json.dumps(state))


def _load() -> dict:
    return json.loads(_state().read_text())


def _protected(doctype: str) -> bool:
    frappe.clear_cache(doctype=doctype)
    return bool(frappe.get_meta(doctype).protect_attached_files)


def _as_stored(doctype: str, name: str) -> str:
    """The invoice's values and rows, without the app's fields where they are empty, on the
    invoice and on its rows, as the install adds them, a check unticked too: a value it writes
    into one still counts."""

    def without_empty(values: dict) -> dict:
        return {
            key: [without_empty(row) for row in value] if isinstance(value, list) else value
            for key, value in values.items()
            if not (key.startswith("haflinger_") and value in (None, "", [], 0))
        }

    values = without_empty(frappe.get_doc(doctype, name).as_dict())
    return json.dumps(values, default=str, sort_keys=True)


def _code_lists() -> dict[str, list]:
    """The app's code lists there, each with its codes and the records they are linked to: what
    uninstalling leaves (REQ-001-PRS-F008)."""
    common_code = frappe.qb.DocType("Common Code")
    link = frappe.qb.DocType("Dynamic Link")
    return {
        name: sorted(
            map(
                list,
                frappe.qb.from_(common_code)
                .left_join(link)
                .on((link.parent == common_code.name) & (link.parenttype == "Common Code"))
                .select(common_code.common_code, link.link_doctype, link.link_name)
                .where(common_code.code_list == name)
                .run(),
            ),
            key=str,
        )
        for name in frappe.get_all(
            "Code List", filters={"canonical_uri": ["in", list(code_lists.FILES)]}, pluck="name"
        )
    }


def _link_unit(uom: str, code: str) -> None:
    """Link the unit of measure to its code in the list of units, as an administrator does."""
    unit_list = frappe.db.get_value("Code List", {"canonical_uri": codes.UNITS})
    common_code = frappe.get_doc("Common Code", {"code_list": unit_list, "common_code": code})
    common_code.append("applies_to", {"link_doctype": "UOM", "link_name": uom})
    common_code.save()


def _opens(doctype: str, name: str) -> None:
    """The document opens in the form: the document and its DocType's layout load."""
    frappe.response.docs = []
    getdoc(doctype, name)
    _check([doc.name for doc in frappe.response.docs] == [name], f"{doctype} {name} doesn't open")
    getdoctype(doctype)


# REQ-001-D086
def before_install() -> None:
    """A submitted sales and purchase invoice, and no protection yet, before the app is
    installed."""
    _check("haflinger_saddle" not in frappe.get_installed_apps(), "the app is already installed")
    for doctype in INVOICES:
        _check(not _protected(doctype), f"{doctype} protects its attachments before the install")
    existing = {
        invoice.doctype: (invoice.name, _as_stored(invoice.doctype, invoice.name))
        for invoice in (sales_invoice(submit=True), purchase_invoice(submit=True))
    }
    _save({"existing": existing})


# REQ-001-D083, REQ-001-D084, REQ-001-D085, REQ-001-D086
def installed() -> None:
    """The invoices made before are as they were, the protection is on, the periodic task is
    scheduled and the code lists are there; an e-invoice is kept on a new sales invoice and a
    unit linked to its code, for after the uninstall."""
    state = _load()
    for doctype, (name, stored) in state["existing"].items():
        _check(_as_stored(doctype, name) == stored, f"installing changed {doctype} {name}")
    for doctype in INVOICES:
        _check(_protected(doctype), f"{doctype} doesn't protect its attachments")
    for doctype, fields in invoice_fields.CUSTOM_FIELDS.items():
        meta = frappe.get_meta(doctype)
        for field in fields:
            _check(meta.has_field(field["fieldname"]), f"{doctype} lacks {field['fieldname']}")
    _check(
        frappe.db.get_single_value(invoice_fields.SETTINGS, invoice_fields.DEFAULT_PROFILE)
        == invoice_fields.NO_E_INVOICE,
        "the default e-invoice profile isn't None after the install",
    )
    _check(
        not code_lists.missing(),
        f"the code lists weren't imported ({', '.join(code_lists.missing())}), so what the "
        "uninstall leaves of them can't be checked: "
        f"{frappe.db.get_single_value(code_lists.SETTINGS, 'code_lists_problem')}",
    )
    _check(
        frappe.db.exists("Scheduled Job Type", {"method": "haflinger_saddle.intake.find_stopped"}),
        "the app's periodic task isn't scheduled",
    )
    _link_unit("Nos", "C62")
    invoice = sales_invoice(submit=True)
    file = kept.keep(invoice, HANDED_OUT, "invoice.xml")
    state.update(
        invoice=invoice.name, file=file.name, file_url=file.file_url, code_lists=_code_lists()
    )
    _save(state)


# REQ-001-D064, REQ-001-D083, REQ-001-D084, REQ-001-D085
def uninstalled() -> None:
    """Nothing of the app is left on the invoices, nor a periodic task of it scheduled; they open
    and new ones are submitted; the kept e-invoice is still attached and protected; the code
    lists and their links stay."""
    state = _load()
    _check("haflinger_saddle" not in frappe.get_installed_apps(), "the app is still installed")
    for kind in ("Custom Field", "Property Setter"):
        left = frappe.get_all(kind, filters={"module": MODULE}, pluck="name")
        _check(not left, f"the uninstall left the app's {kind} records: {', '.join(left)}")
    left = frappe.get_all(
        "Custom Field", filters={"fieldname": ["like", "haflinger%"]}, pluck="name"
    )
    _check(not left, f"the uninstall left the app's custom fields: {', '.join(left)}")
    left = frappe.get_all(
        "Scheduled Job Type", filters={"method": ["like", "haflinger_saddle.%"]}, pluck="name"
    )
    _check(not left, f"the uninstall left the app's tasks scheduled: {', '.join(left)}")
    for doctype, (name, _stored) in state["existing"].items():
        _opens(doctype, name)
    _opens("Sales Invoice", state["invoice"])
    file = frappe.db.get_value(
        "File",
        state["file"],
        ["attached_to_doctype", "attached_to_name", "file_url"],
        as_dict=True,
    )
    _check(
        file
        and (file.attached_to_doctype, file.attached_to_name, file.file_url)
        == ("Sales Invoice", state["invoice"], state["file_url"]),
        "the kept e-invoice is no longer attached to its sales invoice",
    )
    _check(
        frappe.get_doc("File", state["file"]).get_content(encodings=()) == HANDED_OUT,
        "the kept e-invoice's bytes changed",
    )
    for doctype in INVOICES:
        _check(_protected(doctype), f"{doctype} no longer protects its attachments")
    try:
        frappe.delete_doc("File", state["file"])
    except frappe.ValidationError as error:
        frappe.db.rollback()
        # Frappe's message, before version 16.60 and since, in the user's language: Frappe's
        # texts, passed to `_` by name, so that they don't go into the app's translation.
        messages = (
            "This file is attached to a protected document and cannot be deleted.",
            "This file is attached to a protected document and cannot be changed or deleted.",
        )
        protected = tuple(_(message) for message in messages)
        _check(
            str(error) in protected,
            f"deleting the kept e-invoice was refused, not as protected: {error}",
        )
    else:
        raise InstallCheckError("the kept e-invoice of a submitted invoice could be deleted")
    sales_invoice(submit=True)
    purchase_invoice(submit=True)
    _check(_code_lists() == state["code_lists"], "uninstalling changed the code lists")


STEPS = {step.__name__: step for step in (before_install, installed, uninstalled)}


def main(site: str, step: str) -> None:
    frappe.init(site)
    try:
        frappe.connect()
        STEPS[step]()
        frappe.db.commit()
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main(*sys.argv[1:])
