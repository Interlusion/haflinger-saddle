// The sales invoice takes the customer's e-invoice profile and buyer reference when the
// operator chooses the customer (REQ-002-PRS-F001, REQ-002-PRS-F009); an amendment starts
// with no delivery date of its own, so that one the operator gives before saving is kept
// (REQ-002-PRS-F008).
frappe.ui.form.on("Sales Invoice", {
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
