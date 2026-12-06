// What was read and the files with their links for download, as the server escaped them
// (REQ-003-PRS-F001, REQ-003-PRS-F009); closing an intake and reading it again, unless it has a
// draft or is being read (REQ-003-PRS-F002).
frappe.ui.form.on("E-Invoice Intake", {
	refresh(frm) {
		frm.get_field("read_html").$wrapper.html(frm.doc.__onload?.read_html || "");
		frm.get_field("files_html").$wrapper.html(frm.doc.__onload?.files_html || "");
		const being_read = frm.doc.__onload?.being_read;
		if (frm.is_new() || !frm.has_perm("write") || frm.doc.status === "Draft made" || being_read) {
			return;
		}
		if (frm.doc.status !== "Closed") {
			frm.add_custom_button(__("Close"), () => call(frm, "close"));
		}
		frm.add_custom_button(__("Read again"), () => call(frm, "read_again"));
	},
});

function call(frm, method) {
	frappe.call({
		method: `haflinger_saddle.intake.${method}`,
		args: { intake: frm.doc.name },
		freeze: true,
		callback: () => frm.reload_doc(),
	});
}
