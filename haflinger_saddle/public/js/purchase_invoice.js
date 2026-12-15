// A purchase invoice made from an intake shows its intake, the e-invoice's findings and the
// warnings of an account the supplier doesn't hold and of what is paid already
// (REQ-003-PRS-F006, REQ-003-PRS-F019, REQ-003-PRS-F024); the e-invoice's Skonto, and the warning
// while the payment schedule doesn't hold it (REQ-003-PRS-F025); and, until it is submitted, each
// of its totals that differs from the e-invoice's, with both values (REQ-003-PRS-F021). The
// server worked them out as it loaded; they show in the box of box.js, a line about a field of
// the invoice leading to it, and a draft with none of them says so (REQ-003-PRS-F026).
frappe.ui.form.on("Purchase Invoice", {
    refresh(frm) {
        haflinger_saddle.box.remove(frm);
        const onload = frm.doc.__onload || {};
        const intake = onload.haflinger_intake;
        if (!intake) {
            return;
        }
        offer_bank_accounts(
            frm,
            onload.haflinger_unknown_accounts || [],
            onload.haflinger_banks || {},
        );
        show_intake_box(frm, intake, onload);
    },
});

// The notes, then the Skonto, before the totals that differ, so that it doesn't read as one of
// them, and the intake; on a draft with none of them, that the e-invoice agrees.
function show_intake_box(frm, intake, onload) {
    const box = haflinger_saddle.box;
    const escape = frappe.utils.escape_html;
    const draft = frm.doc.docstatus === 0;
    const notes = onload.haflinger_notes || [];
    const skonto = (onload.haflinger_skonto || []).map((message) => ({ message }));
    const totals = draft ? onload.haflinger_totals || [] : [];
    if (!draft && !notes.length && !skonto.length) {
        return;
    }
    let html = "";
    if (notes.length || skonto.length) {
        html += box.list([...notes, ...skonto]);
    }
    if (totals.length) {
        html += `<div class="mt-2">${escape(__("The totals differ from the e-invoice's:"))}</div>`;
        html += box.list(totals, notes.length + skonto.length);
    }
    // Only as saved: a change since may make the totals differ.
    const agrees = !html && !frm.is_dirty();
    if (agrees) {
        const agree = __("The e-invoice has no findings, and its totals agree with the draft's.");
        html = `<strong>${escape(agree)}</strong>`;
    }
    // A link only for who may open the intake.
    const href = `/app/e-invoice-intake/${encodeURIComponent(intake)}`;
    const link = onload.haflinger_intake_readable
        ? `<a href="${href}">${escape(intake)}</a>`
        : escape(intake);
    html += `<div class="mt-2">${__("E-invoice intake: {0}", [link])}</div>`;
    const color = notes.length || totals.length ? "orange" : agrees ? "green" : "blue";
    box.show(frm, html, color, [...notes, ...skonto, ...totals]);
}

// Each account the e-invoice asks to be paid to that the supplier doesn't hold, offered to be
// added as the saved supplier's bank account, with the bank of its BIC, where the user may make
// one, once confirmed (REQ-003-PRS-F019).
function offer_bank_accounts(frm, accounts, banks) {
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
            const warning = __(
                "An invoice that asks for payment to an account the supplier never gave you is a common fraud. Add {0} only after checking it with the supplier by other means, such as a phone number you already have.",
                [frappe.utils.escape_html(account)],
            );
            // The bank of the BIC the e-invoice states, where ERPNext has it; else the user
            // chooses it, and a System Manager adds a missing one.
            const bank = banks[account];
            const text = bank
                ? warning
                : `${warning}<br><br>${__(
                      "Choose the account's bank in the form that opens; where it isn't listed, a System Manager adds it under Bank.",
                  )}`;
            frappe.confirm(text, () =>
                frappe.new_doc("Bank Account", {
                    account_name: account,
                    party_type: "Supplier",
                    party: frm.doc.supplier,
                    iban: account,
                    ...(bank ? { bank } : {}),
                }),
            );
        });
    }
}
