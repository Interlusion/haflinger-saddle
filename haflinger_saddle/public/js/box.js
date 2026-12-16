// The box at the top of a sales or a purchase invoice's form (REQ-002-PRS-F018,
// REQ-003-PRS-F026): a heading, and lines that each begin with their field, as a link that leads
// to it where the server gave one, then the message, its references and its hint. A line is
// `{field, message, references, target, hint}`; a target, `{doctype, name, field, row}`.
frappe.provide("haflinger_saddle.box");

// The box, in place of the one shown before; a line's link leads to its field. `lines` are the
// box's lines in the order `list` numbered them.
haflinger_saddle.box.show = function (frm, html, color, lines = []) {
    haflinger_saddle.box.remove(frm);
    const box = frm.dashboard.set_headline_alert(html, color);
    frm.haflinger_box = box;
    // The toggle event doesn't bubble, so it is bound on the element itself.
    box.find("details.haflinger-fold").on("toggle", (event) => {
        frm.haflinger_folded = !event.currentTarget.open;
    });
    box.on("click", "a[data-haflinger-line]", (event) => {
        event.preventDefault();
        const line = lines[Number(event.currentTarget.dataset.haflingerLine)];
        haflinger_saddle.box.go_to(frm, line.target);
    });
};

// The heading, with the lines folded under it at the user's click, as `frm.haflinger_folded`
// says: the form's script unfolds them each time the form shows an invoice, and keeps them as the
// user left them across a save.
haflinger_saddle.box.foldable = function (frm, heading, lines) {
    const open = frm.haflinger_folded ? "" : " open";
    return `<details class="haflinger-fold"${open}><summary>${heading}</summary>${lines}</details>`;
};

haflinger_saddle.box.remove = function (frm) {
    if (frm.haflinger_box) {
        frm.haflinger_box.remove();
        frm.haflinger_box = null;
    }
};

// The lines as a list, numbered from `offset` among the box's lines.
haflinger_saddle.box.list = function (lines, offset = 0) {
    const escape = frappe.utils.escape_html;
    const items = lines.map((line, index) => {
        let field = line.field ? escape(line.field) : "";
        if (field && line.target) {
            field = `<a href="#" data-haflinger-line="${offset + index}">${field}</a>`;
        }
        // The rules a line stands for, smaller, as the reference.
        const references = (line.references || [])
            .map((reference) => `<br><small class="text-muted">${escape(reference)}</small>`)
            .join("");
        const hint = line.hint ? `<br><span class="text-muted">${escape(line.hint)}</span>` : "";
        return `<li>${field ? `${field}: ` : ""}${escape(line.message)}${references}${hint}</li>`;
    });
    return `<ul class="mb-0">${items.join("")}</ul>`;
};

// The form's own field, scrolled to, on its tab, with a row of a table opened, or, where the form
// hides it, as ERPNext does a total it doesn't use, its section; another record opened, then
// scrolled to its field.
haflinger_saddle.box.go_to = function (frm, target) {
    if (target.doctype === frm.doctype && target.name === frm.docname) {
        const field = frm.get_field(target.field);
        if (field && field.df.hidden && field.section) {
            field.tab?.set_active();
            field.section.collapse?.(false);
            frappe.utils.scroll_to(field.section.wrapper, true, 15, $(".main-section"));
            return;
        }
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
};
