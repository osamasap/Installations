// Installation Field Receipt form: one-click settlement.
//
// "Settle this receipt" creates a Payment Entry DRAFT pre-filled with
// the customer, amount, account and references from the Work Order and
// the receipt, and links it back here. The cashier reviews and submits
// the Payment Entry, then submits this receipt (the receipt cannot be
// submitted while its payment is still a draft).

frappe.ui.form.on("Installation Field Receipt", {
	refresh(frm) {
		if (!frm.is_new() && !frm.doc.payment_entry && frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Settle this receipt"), () => {
				frappe.call({
					method: "installations.installations.doctype.installation_field_receipt.installation_field_receipt.settle_receipt",
					args: { receipt_name: frm.doc.name },
				}).then(({ message }) => {
					if (message && message.payment_entry) {
						frappe.msgprint(
							__("Payment Entry {0} created as a draft. Review and submit it, then submit this receipt.", [
								message.payment_entry,
							])
						);
						frm.reload_doc();
					}
				});
			});
		}
		if (!frm.is_new() && frm.doc.payment_entry) {
			frm.add_custom_button(__("Open Settlement Payment"), () => {
				frappe.set_route("Form", "Payment Entry", frm.doc.payment_entry);
			});
		}
	},
});
