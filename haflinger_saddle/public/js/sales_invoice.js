// The sales invoice takes the customer's e-invoice profile and buyer reference when the
// operator chooses the customer (REQ-002-PRS-F001, REQ-002-PRS-F009); an amendment starts
// with no delivery date of its own, so that one the operator gives before saving is kept
// (REQ-002-PRS-F008); the messages of the last attempt to make its e-invoice are shown at the
// top (REQ-001-PRS-F004).
frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		// Only the answer to the latest refresh is shown, in place of the block shown before.
		const asked = (frm.haflinger_asked || 0) + 1;
		frm.haflinger_asked = asked;
		remove_last_attempt(frm);
		if (frm.is_new()) {
			return;
		}
		frappe
			.call("haflinger_saddle.submit.last_attempt", { name: frm.doc.name })
			.then(({ message }) => {
				if (message && frm.haflinger_asked === asked) {
					remove_last_attempt(frm);
					frm.haflinger_last_attempt = frm.dashboard.set_headline_alert(
						message.message,
						message.refused ? "red" : "orange",
					);
				}
			});
	},
	before_submit(frm) {
		// A new attempt replaces the messages of the last.
		remove_last_attempt(frm);
	},
	onload(frm) {
		if (frm.is_new() && frm.doc.amended_from) {
			frm.doc.haflinger_delivery_date = null;
			frm.doc.haflinger_delivery_date_followed = null;
		}
	},
	customer(frm) {
		const customer = frm.doc.customer;
		if (!customer || frm.doc.docstatus !== 0) {
			return;
		}
		frappe
			.call("haflinger_saddle.invoice_fields.customer_values", { customer })
			.then(({ message }) => {
				// Not where the operator has chosen another customer since.
				if (message && frm.doc.customer === customer) {
					frm.set_value(message);
				}
			});
	},
});

function remove_last_attempt(frm) {
	if (frm.haflinger_last_attempt) {
		frm.haflinger_last_attempt.remove();
		frm.haflinger_last_attempt = null;
	}
}
