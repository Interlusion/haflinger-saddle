// A purchase invoice made from an intake shows its intake, the e-invoice's findings and the
// warnings of an account the supplier doesn't hold and of what is paid already
// (REQ-003-PRS-F006, REQ-003-PRS-F019, REQ-003-PRS-F024); and, until it is submitted, each of its
// totals that differs from the e-invoice's, with both values (REQ-003-PRS-F021). The server
// worked them out as it loaded.
frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		const onload = frm.doc.__onload || {};
		const intake = onload.haflinger_intake;
		if (!intake) {
			return;
		}
		offer_bank_accounts(frm, onload.haflinger_unknown_accounts || []);
		const lines = (onload.haflinger_notes || []).map((note) => frappe.utils.escape_html(note));
		const differences = frm.doc.docstatus === 0 ? onload.haflinger_totals || [] : [];
		if (differences.length) {
			lines.push(__("The totals differ from the e-invoice's:"));
			lines.push(...differences.map((line) => frappe.utils.escape_html(line)));
		}
		if (!lines.length) {
			return;
		}
		const href = `/app/e-invoice-intake/${encodeURIComponent(intake)}`;
		const link = `<a href="${href}">${frappe.utils.escape_html(intake)}</a>`;
		lines.push(__("E-invoice intake: {0}", [link]));
		frm.set_intro(lines.join("<br>"), "orange");
	},
});

// Each account the e-invoice asks to be paid to that the supplier doesn't hold, offered to be
// added as the saved supplier's bank account, where the user may make one (REQ-003-PRS-F019).
function offer_bank_accounts(frm, accounts) {
	if (!frm.doc.supplier || !frappe.model.can_create("Bank Account")) {
		return;
	}
	for (const account of accounts) {
		const label = __("Add bank account {0}", [frappe.utils.escape_html(account)]);
		frm.add_custom_button(label, () => {
			// A supplier chosen but not saved isn't the one the warning was worked out for.
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the form first."));
				return;
			}
			frappe.new_doc("Bank Account", {
				account_name: account,
				party_type: "Supplier",
				party: frm.doc.supplier,
				iban: account,
			});
		});
	}
}
