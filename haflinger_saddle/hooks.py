"""The app's hooks, which Frappe reads: https://docs.frappe.io/framework/user/en/python-api/hooks"""

app_name = "haflinger_saddle"
app_title = "Haflinger Saddle"
app_publisher = "Interlusion"
app_description = "XRechnung and ZUGFeRD e-invoicing for ERPNext, built on Haflinger"
app_license = "gpl-3.0"

required_apps = ["frappe/erpnext"]

# The protection of attachments, the custom fields and the code lists (REQ-001-PRS-NF003).
after_install = "haflinger_saddle.install.after_install"
after_migrate = "haflinger_saddle.install.after_migrate"

# A new invoice starts without kept e-invoices (REQ-001-PRS-F007).
doc_events = {
    doctype: {"before_insert": "haflinger_saddle.kept.start_empty"}
    for doctype in ("Sales Invoice", "Purchase Invoice")
}
