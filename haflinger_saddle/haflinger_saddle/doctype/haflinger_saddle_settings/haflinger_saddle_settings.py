"""The app's settings: the defaults of outgoing invoices (REQ-002-PRS-F001, REQ-002-PRS-F014)
and the code lists fetched at install (REQ-001-PRS-F008)."""

import frappe
from frappe import _
from frappe.model.document import Document

from haflinger_saddle import code_lists, zugferd


class HaflingerSaddleSettings(Document):
    @property
    def code_list_source(self) -> str:
        return _("{0}, from the European Commission: {1}").format(
            code_lists.RELEASE, code_lists.URL
        )

    @property
    def zugferd_programs(self) -> str:
        return zugferd.programs()

    @property
    def missing_code_lists(self) -> str:
        return ", ".join(_(name) for name in code_lists.missing())

    def _check_code_list_permissions(self) -> None:
        """The permissions the import needs, before anything is fetched or read."""
        self.check_permission("write")
        for doctype in ("Code List", "Common Code"):
            frappe.has_permission(doctype, "create", throw=True)

    # POST only: the buttons change data, and Frappe checks CSRF only on such requests.
    @frappe.whitelist(methods=["POST"])
    def fetch_code_lists(self) -> None:
        self._check_code_list_permissions()
        code_lists.fetch_and_import()
        self.reload()  # the form takes over the document the button returns

    @frappe.whitelist(methods=["POST"])
    def import_code_list_file(self) -> None:
        self._check_code_list_permissions()
        code_lists.import_uploaded(self.code_list_file)
        self.reload()
