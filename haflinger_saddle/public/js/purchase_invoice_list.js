// The way from the purchase invoices to the intakes, where e-invoices are uploaded
// (REQ-003-PRS-F003): a button beside ERPNext's own, for a user who may see intakes.
(() => {
    const settings = (frappe.listview_settings["Purchase Invoice"] ||= {});
    const erpnext_onload = settings.onload;
    settings.onload = function (listview) {
        erpnext_onload?.call(this, listview);
        if (frappe.model.can_read("E-Invoice Intake")) {
            listview.page.add_inner_button(__("E-Invoice Intakes"), () =>
                frappe.set_route("List", "E-Invoice Intake"),
            );
        }
    };
})();
