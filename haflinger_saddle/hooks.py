"""The app's hooks, which Frappe reads: https://docs.frappe.io/framework/user/en/python-api/hooks"""

app_name = "haflinger_saddle"
app_title = "Haflinger Saddle"
app_publisher = "Interlusion"
app_description = "XRechnung and ZUGFeRD e-invoicing for ERPNext, built on Haflinger"
app_license = "gpl-3.0"

required_apps = ["frappe/erpnext"]

# The code lists, fetched from the Commission (REQ-001-PRS-F008).
after_install = "haflinger_saddle.code_lists.after_install"
