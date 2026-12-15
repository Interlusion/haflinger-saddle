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
# No task of the app stays scheduled (REQ-001-PRS-NF003).
before_uninstall = "haflinger_saddle.install.before_uninstall"

# A new invoice starts without kept e-invoices, and a save changes or drops none of their rows
# (REQ-001-PRS-F007); a sales invoice gets its
# profile, buyer reference and delivery date (REQ-002-PRS-F001, REQ-002-PRS-F008,
# REQ-002-PRS-F009), and at submit its e-invoice, made before the submit writes anything and
# kept once it has (REQ-002-PRS-F003); an amendment drops the kept e-invoices Frappe copies from
# the invoice it amends; the form takes the customer's values and shows the messages of the last
# attempt to make the e-invoice (REQ-001-PRS-F004); a file e-mailed from a sales invoice with
# its kept e-invoice's bytes takes its name (REQ-002-PRS-F015). An e-mail an e-mail account
# received for an intake has its reading queued (REQ-003-PRS-F004); a purchase invoice draft
# deleted returns its intake to Waiting (REQ-003-PRS-F002), and its form shows where its totals
# differ from the e-invoice's (REQ-003-PRS-F021); a purchase invoice made from an intake keeps
# what it amends (REQ-003-PRS-NF002) and who ticked "Findings checked", is submitted only with
# the tick where a finding blocks and with its kept e-invoice, which an amendment keeps anew
# (REQ-003-PRS-F022, REQ-003-PRS-F023), and at submit teaches its items the supplier's part
# numbers (REQ-003-PRS-F018), and marks its intake booked while it is submitted
# (REQ-003-PRS-F001); one is made to amend another only where its user may read that
# one, and stays in the company of one made from an intake (REQ-003-PRS-F023). An intake's
# files, and a draft's kept e-invoice, are deleted only with their record; they, and the kept
# e-invoice of a submitted or cancelled invoice, stay attached, private, with their bytes and
# hash, which no other File takes, nor their file on disk (REQ-003-PRS-NF002,
# REQ-001-PRS-F006). Neither those files, an invoice that keeps an e-invoice, an intake, its
# draft nor a purchase invoice it names is renamed, also by force (REQ-001-PRS-F006,
# REQ-003-PRS-NF002).
doc_events = {
    "Sales Invoice": {
        "before_insert": "haflinger_saddle.kept.start_empty",
        "before_rename": "haflinger_saddle.kept.refuse_rename",
        "on_update": "haflinger_saddle.kept.drop_copies",
        "validate": [
            "haflinger_saddle.kept.unchanged_rows",
            "haflinger_saddle.invoice_fields.validate",
        ],
        "before_submit": "haflinger_saddle.submit.before_submit",
        "on_submit": "haflinger_saddle.submit.on_submit",
    },
    "Purchase Invoice": {
        "before_insert": "haflinger_saddle.kept.start_empty",
        "validate": [
            "haflinger_saddle.kept.unchanged_rows",
            "haflinger_saddle.intake.amends_the_same",
            "haflinger_saddle.intake.record_findings_checked",
        ],
        # The copies dropped first, then the intake's e-invoice kept anew (REQ-003-PRS-F023).
        "on_update": [
            "haflinger_saddle.kept.drop_copies",
            "haflinger_saddle.intake.keep_for_amendment",
        ],
        "before_submit": "haflinger_saddle.intake.before_draft_submit",
        "on_submit": [
            "haflinger_saddle.intake.learn_part_numbers",
            "haflinger_saddle.intake.mark_booked",
        ],
        "on_cancel": "haflinger_saddle.intake.mark_booked",
        "after_delete": "haflinger_saddle.intake.draft_deleted",
        "before_rename": [
            "haflinger_saddle.kept.refuse_rename",
            "haflinger_saddle.intake.refuse_draft_rename",
        ],
        "onload": "haflinger_saddle.intake.draft_onload",
    },
    "File": {
        # A File of its own first, which the name is then given to.
        "after_insert": [
            "haflinger_saddle.intake.own_file",
            "haflinger_saddle.hand_out.name_copy",
        ],
        "before_validate": "haflinger_saddle.intake.refuse_file_moving",
        "on_trash": "haflinger_saddle.intake.refuse_file_deletion",
        "before_rename": "haflinger_saddle.intake.refuse_file_rename",
    },
    "Communication": {"after_insert": "haflinger_saddle.intake.received_email"},
}

# Both invoices' forms show the box of box.js (REQ-002-PRS-F018, REQ-003-PRS-F026).
doctype_js = {
    "Sales Invoice": ["public/js/box.js", "public/js/sales_invoice.js"],
    "Purchase Invoice": ["public/js/box.js", "public/js/purchase_invoice.js"],
}
# The purchase invoice list leads to the intakes (REQ-003-PRS-F003).
doctype_list_js = {"Purchase Invoice": "public/js/purchase_invoice_list.js"}

# The messages of the last attempt to make a sales invoice's e-invoice outlast Frappe's clearing
# of its cache, as on every migrate (REQ-001-PRS-F004).
persistent_cache_keys = ["haflinger_saddle:last_attempt:*"]

# An intake whose reading stopped without a trace, as by a worker the system ended, is found at
# each of the scheduler's looks and gets Failed, "reading stopped"; one whose reading never
# started, and whose job neither waits nor runs, is queued again, once, then gets Failed,
# "reading not started" (REQ-003-PRS-F002).
scheduler_events = {"all": ["haflinger_saddle.intake.find_stopped"]}

# An intake and its files are seen only by who may create purchase invoices for its company, and
# the intake deleted only by who may delete them (REQ-003-PRS-NF001).
permission_query_conditions = {
    "E-Invoice Intake": "haflinger_saddle.intake_permissions.query_conditions",
    "File": "haflinger_saddle.intake_permissions.file_query_conditions",
}
has_permission = {"E-Invoice Intake": "haflinger_saddle.intake_permissions.has_permission"}
