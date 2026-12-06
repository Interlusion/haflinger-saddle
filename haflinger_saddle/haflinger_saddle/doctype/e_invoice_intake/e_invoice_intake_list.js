// The intakes' statuses, and the upload of an e-invoice (REQ-003-PRS-F001, REQ-003-PRS-F003).
const STATUS_COLOURS = {
	Received: "blue",
	"Draft made": "green",
	Waiting: "orange",
	Duplicate: "gray",
	Failed: "red",
	"Not an e-invoice": "gray",
	Closed: "darkgrey",
};

frappe.listview_settings["E-Invoice Intake"] = {
	get_indicator(doc) {
		return [__(doc.status), STATUS_COLOURS[doc.status] || "gray", `status,=,${doc.status}`];
	},
	onload(listview) {
		// Intakes aren't made in the form ("in_create"), so Frappe's can_create is false; an intake
		// becomes a purchase invoice, which the user must be able to create (REQ-003-PRS-NF001).
		if (
			!frappe.perm.has_perm("E-Invoice Intake", 0, "create") ||
			!frappe.perm.has_perm("Purchase Invoice", 0, "create")
		) {
			return;
		}
		listview.page.add_inner_button(__("Upload e-invoice"), () => {
			new frappe.ui.FileUploader({
				method: "haflinger_saddle.intake.upload",
				allow_multiple: false,
				make_attachments_public: false,
				disable_file_browser: true,
				allow_web_link: false,
				allow_take_photo: false,
				// The method answers with the intake's name, which isn't a File.
				on_success(_file, response) {
					frappe.set_route("Form", "E-Invoice Intake", response.message);
				},
			});
		});
	},
};
