"""The app's hooks, which Frappe reads: https://docs.frappe.io/framework/user/en/python-api/hooks"""

app_name = "haflinger_saddle"
app_title = "Haflinger Saddle"
app_publisher = "Interlusion"
app_description = "XRechnung and ZUGFeRD e-invoicing for ERPNext, built on Haflinger"
app_license = "gpl-3.0"

required_apps = ["frappe/erpnext"]

# The protection of attachments, the custom fields, the default e-invoice profile and the code
# lists (REQ-001-PRS-NF003, REQ-002-PRS-F001).
after_install = "haflinger_saddle.install.after_install"
after_migrate = "haflinger_saddle.install.after_migrate"

# A new invoice starts without kept e-invoices (REQ-001-PRS-F007); a sales invoice gets its
# profile, buyer reference and delivery date (REQ-002-PRS-F001, REQ-002-PRS-F008,
# REQ-002-PRS-F009); its form takes the customer's values.
doc_events = {
    "Sales Invoice": {
        "before_insert": "haflinger_saddle.kept.start_empty",
        "validate": "haflinger_saddle.invoice_fields.validate",
    },
    "Purchase Invoice": {"before_insert": "haflinger_saddle.kept.start_empty"},
}

doctype_js = {"Sales Invoice": "public/js/sales_invoice.js"}
