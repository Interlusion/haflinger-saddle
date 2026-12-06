// A draft made from an intake shows, until it is submitted, each of its totals that differs from
// the e-invoice's, with both values, as the server worked them out as it loaded
// (REQ-003-PRS-F021).
frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		const differences = frm.doc.__onload?.haflinger_totals || [];
		if (frm.doc.docstatus !== 0 || !differences.length) {
			return;
		}
		const lines = differences.map((line) => frappe.utils.escape_html(line));
		frm.set_intro(
			`${__("The totals differ from the e-invoice's:")}<br>${lines.join("<br>")}`,
			"orange",
		);
	},
});
