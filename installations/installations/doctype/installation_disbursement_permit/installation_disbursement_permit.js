function refresh_total(frm) {
	let total = 0;
	(frm.doc.requests || []).forEach((row) => {
		total += flt(row.amount || 0);
	});
	frm.set_value("total_amount", total);
}

frappe.ui.form.on("Installation Disbursement Permit", {
	refresh(frm) {
		// Only approved expense requests that have not been paid yet.
		frm.set_query("expense_request", "requests", () => ({
			filters: { status: "Approved", journal_entry: ["is", "not set"] },
		}));
		// Company is read-only and derived from the requests, so it is
		// empty (and hidden) on a new form until a request is picked.
		// Default it from Installation Settings so it is always visible.
		if (!frm.doc.company) {
			frappe.db
				.get_single_value("Installation Settings", "company")
				.then((company) => {
					if (company && !frm.doc.company) {
						frm.set_value("company", company);
					}
				});
		}
		refresh_total(frm);
	},
});

frappe.ui.form.on("Installation Disbursement Permit Request", {
	expense_request(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.expense_request) {
			refresh_total(frm);
			return;
		}
		frappe.db
			.get_doc("Installation Expense Request", row.expense_request)
			.then((req) => {
				frappe.model.set_value(cdt, cdn, "category", req.category);
				frappe.model.set_value(cdt, cdn, "amount", req.amount);
				frappe.model.set_value(cdt, cdn, "team_member", req.team_member);
				// Company comes from the requests; fill it live so the
				// treasurer sees it before saving (validate enforces it).
				if (!frm.doc.company && req.company) {
					frm.set_value("company", req.company);
				}
				refresh_total(frm);
			});
	},
	amount(frm) {
		refresh_total(frm);
	},
	requests_remove(frm) {
		refresh_total(frm);
	},
});
