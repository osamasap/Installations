frappe.ui.form.on("Installation Disbursement Permit", {
	refresh(frm) {
		// Only approved expense requests that have not been paid yet.
		frm.set_query("expense_request", "requests", () => ({
			filters: { status: "Approved", journal_entry: ["is", "not set"] },
		}));
	},
});

frappe.ui.form.on("Installation Disbursement Permit Request", {
	expense_request(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.expense_request) {
			return;
		}
		frappe.db
			.get_doc("Installation Expense Request", row.expense_request)
			.then((req) => {
				frappe.model.set_value(cdt, cdn, "category", req.category);
				frappe.model.set_value(cdt, cdn, "amount", req.amount);
				frappe.model.set_value(cdt, cdn, "team_member", req.team_member);
			});
	},
});
