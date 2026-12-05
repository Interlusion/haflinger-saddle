// What was read, as the server escaped it (REQ-003-PRS-F001).
frappe.ui.form.on("E-Invoice Intake", {
	refresh(frm) {
		frm.get_field("read_html").$wrapper.html(frm.doc.__onload?.read_html || "");
	},
});
