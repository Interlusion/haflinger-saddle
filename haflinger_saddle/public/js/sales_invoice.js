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
        remove_last_attempt(frm);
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
                    show_box(frm, message.message, message.refused ? "red" : "orange");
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

// The box at the top, in place of the one shown before; a line's link leads to its field.
function show_box(frm, html, color, lines = []) {
    remove_last_attempt(frm);
    const box = frm.dashboard.set_headline_alert(html, color);
    frm.haflinger_last_attempt = box;
    box.on("click", "a[data-haflinger-line]", (event) => {
        event.preventDefault();
        go_to(frm, lines[Number(event.currentTarget.dataset.haflingerLine)].target);
    });
}

// Whether the draft's e-invoice can be made as it is saved (`haflinger_saddle.submit.check`),
// asked once the form is shown, after loading and after each save; "None" makes none.
function check_e_invoice(frm, asked) {
    if (frm.doc.haflinger_e_invoice_profile === "None") {
        return;
    }
    show_box(frm, frappe.utils.escape_html(__("Checking the e-invoice…")), "blue");
    frappe.call({
        method: "haflinger_saddle.submit.check",
        type: "GET",
        args: { name: frm.doc.name },
        callback({ message }) {
            if (frm.haflinger_asked !== asked) {
                return;
            }
            if (!message) {
                remove_last_attempt(frm);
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
                show_box(frm, box_html(heading, problems, notes), "orange", lines);
            } else {
                const heading = __("The e-invoice can be made: {0}", [message.profile]);
                show_box(frm, box_html(heading, [], notes), "green", lines);
            }
        },
        // A check that failed says nothing, rather than that it is checking.
        error() {
            if (frm.haflinger_asked === asked) {
                remove_last_attempt(frm);
            }
        },
    });
}

// The heading, the lines that stop the submit, and the other findings, each line beginning
// with its field, as a link where it leads to one, then the message and its hint.
function box_html(heading, problems, notes) {
    const escape = frappe.utils.escape_html;
    const list = (lines, offset) => {
        const items = lines.map((line, index) => {
            let field = line.field ? escape(line.field) : "";
            if (field && line.target) {
                field = `<a href="#" data-haflinger-line="${offset + index}">${field}</a>`;
            }
            const hint = line.hint
                ? `<br><span class="text-muted">${escape(line.hint)}</span>`
                : "";
            return `<li>${field ? `${field}: ` : ""}${escape(line.message)}${hint}</li>`;
        });
        return `<ul class="mb-0">${items.join("")}</ul>`;
    };
    let html = `<strong>${escape(heading)}</strong>`;
    if (problems.length) {
        html += list(problems, 0);
    }
    if (notes.length) {
        html += `<div class="mt-2">${escape(__("Other findings, which don't stop the submit:"))}</div>`;
        html += list(notes, problems.length);
    }
    return html;
}

// The invoice's field, scrolled to, with a row of a table opened; another record opened, then
// scrolled to its field.
function go_to(frm, target) {
    if (target.doctype === frm.doctype && target.name === frm.docname) {
        frm.scroll_to_field(target.field);
        const grid = frm.fields_dict[target.field]?.grid;
        if (grid && target.row) {
            grid.grid_rows[target.row - 1]?.toggle_view(true);
        }
        return;
    }
    frappe.set_route("Form", target.doctype, target.name).then(() => {
        // Once the record's form has loaded.
        frappe.after_ajax(() => {
            const form = window.cur_frm;
            if (form && form.doctype === target.doctype && form.docname === target.name) {
                form.scroll_to_field(target.field);
            }
        });
    });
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
