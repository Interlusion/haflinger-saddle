// The intakes' statuses, a booked one as booked, by default the intakes still to be worked on, the
// upload of an e-invoice, and closing several at once (REQ-003-PRS-F001, REQ-003-PRS-F002,
// REQ-003-PRS-F003).
const STATUS_COLOURS = {
	Received: "blue",
	"Draft made": "blue",
	Waiting: "orange",
	Duplicate: "gray",
	Failed: "red",
	"Not an e-invoice": "gray",
	Closed: "darkgrey",
};

frappe.listview_settings["E-Invoice Intake"] = {
	add_fields: ["booked"],
	filters: [
		["booked", "=", 0],
		["status", "!=", "Closed"],
	],
	get_indicator(doc) {
		if (doc.booked) {
			return [__("Booked"), "green", "booked,=,1"];
		}
		return [__(doc.status), STATUS_COLOURS[doc.status] || "gray", `status,=,${doc.status}`];
	},
	onload(listview) {
		if (frappe.perm.has_perm("E-Invoice Intake", 0, "write")) {
			listview.page.add_actions_menu_item(__("Close"), () => close_several(listview), false);
		}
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

// The intakes chosen, closed with one reason; those that can't be, named with why.
function close_several(listview) {
	const intakes = listview.get_checked_items(true);
	if (!intakes.length) {
		return;
	}
	frappe.prompt(
		{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
		({ reason }) =>
			frappe.call({
				method: "haflinger_saddle.intake.close_several",
				args: { intakes, reason },
				freeze: true,
				callback({ message }) {
					listview.refresh();
					if (message?.length) {
						const lines = message.map(
							([name, why]) =>
								`${frappe.utils.escape_html(name)}: ${frappe.utils.escape_html(why)}`,
						);
						frappe.msgprint(lines.join("<br>"), __("Not closed"));
					}
				},
			}),
		__("Close the intakes"),
		__("Close"),
	);
}
