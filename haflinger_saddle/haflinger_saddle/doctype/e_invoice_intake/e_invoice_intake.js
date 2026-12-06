// What was read and the files with their links for download, as the server escaped them
// (REQ-003-PRS-F001, REQ-003-PRS-F009); closing an intake and reading it again, unless it has a
// draft or is being read (REQ-003-PRS-F002); creating the supplier from the e-invoice, and recording
// its tax ID (REQ-003-PRS-F011, REQ-003-PRS-F012); creating the draft (REQ-003-PRS-F015).
frappe.ui.form.on("E-Invoice Intake", {
	refresh(frm) {
		frm.get_field("read_html").$wrapper.html(frm.doc.__onload?.read_html || "");
		frm.get_field("files_html").$wrapper.html(frm.doc.__onload?.files_html || "");
		frm.get_field("earlier_html").$wrapper.html(frm.doc.__onload?.earlier_html || "");
		frm.get_field("draft_html").$wrapper.html(frm.doc.__onload?.draft_html || "");
		const being_read = frm.doc.__onload?.being_read;
		if (frm.is_new() || !frm.has_perm("write") || frm.doc.status === "Draft made" || being_read) {
			return;
		}
		if (frm.doc.status !== "Closed") {
			frm.add_custom_button(__("Close"), () => call(frm, "close"));
		}
		frm.add_custom_button(__("Read again"), () => call(frm, "read_again"));
		// The draft made by the operator, with what was chosen or picked (REQ-003-PRS-F015).
		if (frm.doc.status === "Waiting" && frm.doc.company && frm.doc.supplier) {
			frm.add_custom_button(__("Create draft"), () => call(frm, "create_draft"));
		}
		// The supplier created from the e-invoice, or the tax ID it lacks recorded
		// (REQ-003-PRS-F011, REQ-003-PRS-F012).
		if (frm.doc.status === "Waiting" && !frm.doc.supplier && !frm.is_dirty()) {
			frm.add_custom_button(__("Create supplier"), () => call(frm, "create_supplier"));
		}
		const tax_id = frm.doc.__onload?.tax_id_offer;
		if (tax_id && !frm.is_dirty()) {
			const label = __("Record tax ID {0}", [frappe.utils.escape_html(tax_id)]);
			frm.add_custom_button(label, () => call(frm, "record_tax_id"));
		}
	},
});

function call(frm, method) {
	// A company or supplier chosen but not saved would be lost.
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the intake first."));
		return;
	}
	frappe.call({
		method: `haflinger_saddle.intake.${method}`,
		args: { intake: frm.doc.name },
		freeze: true,
		callback: () => frm.reload_doc(),
	});
}
