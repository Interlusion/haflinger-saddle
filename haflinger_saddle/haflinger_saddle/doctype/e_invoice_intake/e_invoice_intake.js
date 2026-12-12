// What was read and the files with their links for download, as the server escaped them
// (REQ-003-PRS-F001, REQ-003-PRS-F009); closing an intake and reading it again, unless it has a
// draft or is being read (REQ-003-PRS-F002); creating the supplier from the e-invoice, and recording
// its tax ID, where the user may (REQ-003-PRS-F011, REQ-003-PRS-F012); creating the draft (REQ-003-PRS-F015); the
// payment warnings and the Skonto (REQ-003-PRS-F019, REQ-003-PRS-F024, REQ-003-PRS-F025).
frappe.ui.form.on("E-Invoice Intake", {
    refresh(frm) {
        frm.get_field("read_html").$wrapper.html(frm.doc.__onload?.read_html || "");
        frm.get_field("files_html").$wrapper.html(frm.doc.__onload?.files_html || "");
        frm.get_field("earlier_html").$wrapper.html(frm.doc.__onload?.earlier_html || "");
        frm.get_field("draft_html").$wrapper.html(frm.doc.__onload?.draft_html || "");
        // The warnings of an account the supplier doesn't hold, and of what is paid already, each
        // unknown account offered to be added to the supplier, and the Skonto (REQ-003-PRS-F019,
        // REQ-003-PRS-F024, REQ-003-PRS-F025).
        const notes = frm.doc.__onload?.haflinger_notes || [];
        const lines = [...notes, ...(frm.doc.__onload?.haflinger_skonto || [])];
        if (lines.length) {
            const shown = lines.map((line) => frappe.utils.escape_html(line)).join("<br>");
            frm.set_intro(shown, notes.length ? "orange" : "blue");
        }
        offer_bank_accounts(
            frm,
            frm.doc.__onload?.haflinger_unknown_accounts || [],
            frm.doc.__onload?.haflinger_banks || {},
        );
        // What to do next, at the top (REQ-003-PRS-F001).
        frm.haflinger_next?.remove();
        const next_step = frm.doc.__onload?.next_step;
        frm.haflinger_next = next_step
            ? frm.dashboard.set_headline_alert(frappe.utils.escape_html(next_step), "blue")
            : null;
        const being_read = frm.doc.__onload?.being_read;
        // One in Draft made is closed only with its purchase invoice cancelled.
        const cancelled = frm.doc.__onload?.cancelled_invoice;
        if (frm.is_new() || !frm.has_perm("write") || being_read) {
            return;
        }
        if (frm.doc.status === "Draft made" && !cancelled) {
            // Where a supplier found by name usually ends up (REQ-003-PRS-F011).
            offer_tax_id(frm);
            return;
        }
        if (frm.doc.status !== "Closed") {
            // With the reason, as why the invoice is rejected (REQ-003-PRS-F002).
            frm.add_custom_button(__("Close"), () => {
                // Asked before the reason is typed, which a save first would lose.
                if (!saved(frm)) {
                    return;
                }
                frappe.prompt(
                    { fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
                    ({ reason }) => call(frm, "close", { reason }),
                    __("Close the intake"),
                    __("Close"),
                );
            });
        }
        // Nor is one that keeps its purchase invoice read again.
        if (frm.doc.status === "Draft made" || frm.doc.purchase_invoice) {
            return;
        }
        // A closed intake read again may get its draft at once (REQ-003-PRS-F002).
        frm.add_custom_button(__("Read again"), () => {
            if (frm.doc.status !== "Closed") {
                call(frm, "read_again");
                return;
            }
            frappe.confirm(
                __(
                    "Read the closed intake again? Where its e-invoice is read, its draft may be made at once.",
                ),
                () => call(frm, "read_again"),
            );
        });
        // The draft made by the operator, with what was chosen or picked (REQ-003-PRS-F015).
        if (frm.doc.status === "Waiting" && frm.doc.company && frm.doc.supplier) {
            frm.add_custom_button(__("Create draft"), () => call(frm, "create_draft"));
        }
        // The supplier created from the e-invoice, or the tax ID it lacks recorded
        // (REQ-003-PRS-F011, REQ-003-PRS-F012).
        const supplier_wanted = !frm.doc.supplier && frm.doc.__onload?.may_create_supplier;
        if (frm.doc.status === "Waiting" && supplier_wanted && !frm.is_dirty()) {
            frm.add_custom_button(__("Create supplier"), () => call(frm, "create_supplier"));
        }
        offer_tax_id(frm);
    },
});

// The tax ID the intake's supplier lacks recorded, where the server offers it
// (REQ-003-PRS-F011).
function offer_tax_id(frm) {
    const tax_id = frm.doc.__onload?.tax_id_offer;
    if (tax_id && !frm.is_dirty()) {
        const label = __("Record tax ID {0}", [frappe.utils.escape_html(tax_id)]);
        frm.add_custom_button(label, () => call(frm, "record_tax_id"));
    }
}

// Whether the intake is saved: a company or supplier chosen but not saved would be lost.
function saved(frm) {
    if (frm.is_dirty()) {
        frappe.msgprint(__("Save the intake first."));
        return false;
    }
    return true;
}

function call(frm, method, args = {}) {
    if (!saved(frm)) {
        return;
    }
    frappe.call({
        method: `haflinger_saddle.intake.${method}`,
        args: { intake: frm.doc.name, ...args },
        freeze: true,
        callback: () => frm.reload_doc(),
    });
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
