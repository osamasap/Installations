// Employee form: create a Cash custody account for this employee
// and link it (one person, one custody account). Shown only on a
// saved Employee that has no custody account yet.
frappe.ui.form.on("Employee", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.custody_account) return;
		frm.add_custom_button(__("Create Custody Account"), () => {
			frappe.call({
				method: "installations.installations.api.employee_custody.create_employee_custody_account",
				args: { employee: frm.doc.name },
				freeze: true,
				freeze_message: __("Creating custody account..."),
				callback(r) {
					if (r.message) {
						frm.set_value("custody_account", r.message);
						frm.save();
					}
				}
			});
		});
	}
});
