"""Who sees and deletes an intake (REQ-003-PRS-NF001): its readers are those of the purchase
invoice it becomes. An intake, its files and findings are seen only by a user who may create
purchase invoices for its company, or for at least one company while it has none; it is deleted
only by one who may delete purchase invoices of its company. A user's User Permissions on
Company count as they count for purchase invoices. The intake's files are listed only with the
intake, and belong to no user who made them, so that only the intake decides who downloads them.
Frappe calls these functions through the app's hooks, on top of the intake's and File's own
rules; the Administrator passes them by Frappe's rule.
"""

import frappe
from frappe.model.document import Document

PURCHASE_INVOICE = "Purchase Invoice"
TABLE = "`tabE-Invoice Intake`"


def companies(user: str, ptype: str) -> list[str] | None:
    """The companies the user may `ptype` purchase invoices of: None for all of them, an empty
    list for none."""
    if not frappe.has_permission(PURCHASE_INVOICE, ptype, user=user):
        return []
    restrictions = frappe.permissions.get_user_permissions(user).get("Company") or []
    allowed = [
        row.doc
        for row in restrictions
        if not row.get("applicable_for") or row.applicable_for == PURCHASE_INVOICE
    ]
    return allowed or None


def query_conditions(user: str | None = None) -> str:
    """Frappe's `permission_query_conditions`: the intakes the user may see in lists."""
    allowed = companies(user or frappe.session.user, "create")
    if allowed is None:
        return ""
    if not allowed:
        return "1=0"
    names = ", ".join(frappe.db.escape(name) for name in allowed)
    return f"({TABLE}.`company` in ({names}) or ifnull({TABLE}.`company`, '') = '')"


def file_query_conditions(user: str | None = None) -> str:
    """Frappe's `permission_query_conditions` for File: an intake's files are listed only to the
    users who see the intake."""
    conditions = query_conditions(user)
    if not conditions:
        return ""
    # The conditions are `query_conditions`', whose company names `frappe.db.escape` quoted.
    return (
        "(ifnull(`tabFile`.`attached_to_doctype`, '') != 'E-Invoice Intake'"  # noqa: S608
        f" or `tabFile`.`attached_to_name` in (select `name` from {TABLE} where {conditions}))"
    )


def has_permission(doc: Document, ptype: str | None = None, user: str | None = None) -> bool:
    """Frappe's `has_permission`: whether the user may see the intake, or for `delete`, delete
    it. Of a saved intake, the company it holds decides too, as Frappe checks a save against the
    values it sends, so that no user takes over another company's intake by changing its company
    (REQ-003-PRS-NF001)."""
    allowed = companies(user or frappe.session.user, "delete" if ptype == "delete" else "create")
    if allowed is None:
        return True
    # A new intake holds Frappe's default company until it is recognized or chosen.
    if doc.is_new():
        return bool(allowed)
    stored = frappe.db.get_value(doc.doctype, doc.name, "company")
    # An intake without a company is open to every user who may make purchase invoices.
    return bool(allowed) and all(
        company in allowed for company in (stored, doc.get("company")) if company
    )
