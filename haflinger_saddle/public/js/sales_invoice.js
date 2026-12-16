// The sales invoice takes the customer's e-invoice profile and buyer reference when the
// operator chooses the customer (REQ-002-PRS-F001, REQ-002-PRS-F009); an amendment starts
// with no delivery date of its own, so that one the operator gives before saving is kept
// (REQ-002-PRS-F008); a draft shows at the top whether its e-invoice can be made, leading to
// each field that stops it (REQ-002-PRS-F018), and a submitted or cancelled one the messages of
// the last attempt to make it (REQ-001-PRS-F004); a submitted or cancelled one offers its kept
// e-invoice for download (REQ-002-PRS-F007), and ERPNext's e-mail dialog selects it
// (REQ-002-PRS-F015).
frappe.ui.form.on("Sales Invoice", {
    refresh(frm) {
        offer_download(frm);
        ask_email_selection(frm);
        // Only the answer to the latest refresh is shown, in place of the block shown before.
        const asked = (frm.haflinger_asked || 0) + 1;
        frm.haflinger_asked = asked;
        // The box's lines unfolded each time the form shows the invoice, as the user left them
        // only across a save (REQ-002-PRS-F018).
        if (!frm.haflinger_saved) {
            frm.haflinger_folded = false;
        }
        frm.haflinger_saved = false;
        haflinger_saddle.box.remove(frm);
        if (frm.is_new()) {
            return;
        }
        if (frm.doc.docstatus === 0) {
            check_e_invoice(frm, asked);
            return;
        }
        frappe
            .call("haflinger_saddle.submit.last_attempt", { name: frm.doc.name })
            .then(({ message }) => {
                if (message && frm.haflinger_asked === asked) {
                    haflinger_saddle.box.show(
                        frm,
                        message.message,
                        message.refused ? "red" : "orange",
                    );
                }
            });
    },
    // Before the request, so that the refresh after the save finds it, whenever Frappe runs it.
    before_save(frm) {
        frm.haflinger_saved = true;
    },
    before_submit(frm) {
        // A new attempt replaces the messages of the last.
        haflinger_saddle.box.remove(frm);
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

// Whether the draft's e-invoice can be made as it is saved (`haflinger_saddle.submit.check`),
// asked once the form is shown, after loading and after each save; "None" makes none.
function check_e_invoice(frm, asked) {
    if (frm.doc.haflinger_e_invoice_profile === "None") {
        return;
    }
    const box = haflinger_saddle.box;
    box.show(frm, frappe.utils.escape_html(__("Checking the e-invoice…")), "blue");
    frappe.call({
        method: "haflinger_saddle.submit.check",
        type: "GET",
        args: { name: frm.doc.name },
        callback({ message }) {
            if (frm.haflinger_asked !== asked) {
                return;
            }
            if (!message) {
                box.remove(frm);
                return;
            }
            const { problems, notes } = message;
            const lines = [...problems, ...notes];
            if (problems.length) {
                const heading =
                    problems.length === 1
                        ? __("The e-invoice can't be made yet: one thing stops it.")
                        : __("The e-invoice can't be made yet: {0} things stop it.", [
                              problems.length,
                          ]);
                box.show(frm, box_html(frm, heading, problems, notes), "orange", lines);
            } else {
                const heading = message.address
                    ? __("The e-invoice can be made: {0}; the customer's electronic address: {1}", [
                          message.profile,
                          message.address,
                      ])
                    : __("The e-invoice can be made: {0}", [message.profile]);
                box.show(frm, box_html(frm, heading, [], notes), "green", lines);
            }
        },
        // A check that failed says nothing, rather than that it is checking.
        error() {
            if (frm.haflinger_asked === asked) {
                box.remove(frm);
            }
        },
    });
}

// The heading, the lines that stop the submit, and the other findings, folded under the heading
// (REQ-002-PRS-F018).
function box_html(frm, heading, problems, notes) {
    const escape = frappe.utils.escape_html;
    const strong = `<strong>${escape(heading)}</strong>`;
    let lines = "";
    if (problems.length) {
        lines += haflinger_saddle.box.list(problems);
    }
    if (notes.length) {
        lines += `<div class="mt-2">${escape(__("Other findings, which don't stop the submit:"))}</div>`;
        lines += haflinger_saddle.box.list(notes, problems.length);
    }
    return lines ? haflinger_saddle.box.foldable(frm, strong, lines) : strong;
}

function offer_download(frm) {
    const kept = frm.doc.haflinger_kept_e_invoices || [];
    if (frm.doc.docstatus === 0 || !kept.length) {
        return;
    }
    frm.add_custom_button(__("Download E-Invoice"), () => {
        const url = "/api/method/haflinger_saddle.hand_out.download?name=";
        window.open(frappe.urllib.get_full_url(url + encodeURIComponent(frm.doc.name)));
    });
}

// What ERPNext's e-mail dialog selects (`haflinger_saddle.hand_out.email_selection`), asked
// at each refresh, so also after a workflow action: the kept e-invoice, checked as it is handed
// out, and the newly printed PDF only beside the XML of an EN 16931 invoice whose ZUGFeRD PDF
// couldn't be made.
function ask_email_selection(frm) {
    const asked = (frm.haflinger_email_asked || 0) + 1;
    frm.haflinger_email_asked = asked;
    frm.haflinger_email = null;
    const kept = frm.doc.haflinger_kept_e_invoices || [];
    if (frm.doc.docstatus !== 1 || !kept.length) {
        return;
    }
    frappe
        .call("haflinger_saddle.hand_out.email_selection", { name: frm.doc.name })
        .then(({ message }) => {
            if (frm.haflinger_email_asked === asked) {
                frm.haflinger_email = message || null;
            }
        });
}

// The dialog has no option for the files it selects; its setup is extended once, for the
// dialogs of a sales invoice other than replies. The print is left unselected only where the
// kept e-invoice is among the dialog's files and so is selected instead.
(function select_kept_e_invoice() {
    const Composer = frappe.views.CommunicationComposer;
    if (!Composer || Composer.prototype.haflinger_selects_kept_e_invoice) {
        return;
    }
    const prepare = Composer.prototype.prepare;
    Composer.prototype.prepare = function () {
        const given =
            this.frm?.doctype === "Sales Invoice" && !this.is_a_reply && this.frm.haflinger_email;
        const offered =
            given && this.get_available_attachments().some((file) => file.name === given.file);
        if (offered && !given.attach_print) {
            this.attach_document_print = false;
        }
        prepare.call(this);
        if (offered) {
            this.selected_attachments = this.selected_attachments || new Set();
            this.selected_attachments.add(given.file);
            this.render_attachment_rows();
        }
    };
    Composer.prototype.haflinger_selects_kept_e_invoice = true;
})();
