function refresh_total(frm) {
	let total = 0;
	(frm.doc.requests || []).forEach((row) => {
		total += flt(row.amount || 0);
	});
	frm.set_value("total_amount", total);
	refresh_balance_warning(frm);
}

function refresh_balance_warning(frm) {
	// Warn the treasurer right on the form when the permit total is
	// more than the funding cash account holds; submitting is blocked
	// server-side, so this is the early visible signal. Only warn when
	// a real request is on the permit (a row with an expense request
	// picked) — the grid always shows one empty row, and a total of
	// zero is not a shortfall. In Linked mode the funding account is
	// the main treasury, so the message names it.
	const total = flt(frm.doc.total_amount || 0);
	const balance = flt(frm.doc.treasury_balance || 0);
	const hasRequests = (frm.doc.requests || []).some((row) => row.expense_request);
	if (frm.doc.docstatus === 0 && hasRequests && total > balance) {
		const message = frm._disbursement_linked
			? __(
					"Main treasury balance is {0}, less than this permit total {1}. Fund the main treasury before submitting.",
					[format_currency(balance), format_currency(total)]
				)
			: __(
					"Installation treasury balance is {0}, less than this permit total {1}. Fund the treasury before submitting.",
					[format_currency(balance), format_currency(total)]
				);
		frm.dashboard.set_headline(message);
	} else if (frm.dashboard) {
		frm.dashboard.clear_headline();
	}
}

function refresh_treasury_balance(frm) {
	// Show the live balance of the cash account this permit will
	// disburse from (installation cash in Separate mode, main
	// treasury in Linked mode) next to the total, so the treasurer
	// sees it before saving or submitting.
	frappe.call({
		method: "installations.installations.api.installation_treasury.get_disbursement_cash_balance",
		callback: (r) => {
			if (r.message) {
				frm._disbursement_linked = !!r.message.linked;
				frm.set_value("treasury_balance", flt(r.message.balance, 2));
				refresh_balance_warning(frm);
			}
		},
	});
}

function add_requests(frm, picked) {
	// Add one row per picked expense request, skipping ones that are
	// already on this permit. The technician NAME (not the member
	// number) is stored in the row so it reads correctly at a glance.
	const existing = new Set((frm.doc.requests || []).map((r) => r.expense_request));
	const fresh = (picked || []).filter((row) => row && row.name && !existing.has(row.name));
	if (!fresh.length) {
		frappe.msgprint(__("All selected expense requests are already on this permit."));
		return;
	}
	fresh.forEach((row) => {
		frm.add_child("requests", {
			expense_request: row.name,
			team_member: row.team_member_name || row.team_member,
			category: row.category,
			amount: row.amount,
		});
		if (!frm.doc.company && row.company) {
			frm.set_value("company", row.company);
		}
	});
	frm.refresh_field("requests");
	refresh_total(frm);
}

function open_request_picker(frm) {
	const already = (frm.doc.requests || []).map((r) => r.expense_request).filter(Boolean);
	frappe.call({
		method: "installations.installations.api.expense_requests.get_approved_unpaid_requests",
		args: { exclude: already },
		callback: (r) => {
			const rows = r.message || [];
			if (!rows.length) {
				frappe.msgprint(__("There are no approved unpaid expense requests to add."));
				return;
			}
			const fmt_amount = (v) =>
				Number(v || 0).toLocaleString("en-US", {
					minimumFractionDigits: 2,
					maximumFractionDigits: 2,
				});
			const table_rows = rows
				.map(
					(row) => `
				<tr>
					<td><input type="checkbox" class="pick-request" data-name="${frappe.utils.escape_html(
						row.name
					)}"></td>
					<td>${frappe.utils.escape_html(row.name)}</td>
					<td>${frappe.utils.escape_html(
						frappe.datetime.str_to_user(row.request_date) || row.request_date || ""
					)}</td>
					<td>${frappe.utils.escape_html(row.team_member_name || "")}</td>
					<td>${frappe.utils.escape_html(row.category || "")}</td>
					<td style="text-align: right;">${fmt_amount(row.amount)}</td>
				</tr>`
				)
				.join("");
			const dialog = new frappe.ui.Dialog({
				title: __("Select Expense Requests"),
				fields: [
					{
						fieldtype: "HTML",
						fieldname: "requests_html",
						options: `
							<table class="table table-bordered" style="margin-bottom: 0;">
								<thead>
									<tr>
										<th style="width: 30px;"><input type="checkbox" class="pick-all"></th>
										<th>${__("Expense Request")}</th>
										<th>${__("Date")}</th>
										<th>${__("Team Member")}</th>
										<th>${__("Expense Category")}</th>
										<th style="text-align: right;">${__("Amount")}</th>
									</tr>
								</thead>
								<tbody>${table_rows}</tbody>
							</table>`,
					},
				],
				primary_action_label: __("Insert"),
				primary_action: () => {
					const selected = [];
					dialog.$wrapper.find(".pick-request:checked").each(function () {
						selected.push($(this).attr("data-name"));
					});
					if (!selected.length) {
						frappe.msgprint(__("Select at least one expense request."));
						return;
					}
					add_requests(
						frm,
						rows.filter((row) => selected.includes(row.name))
					);
					dialog.hide();
				},
			});
			// Select / deselect all rows at once.
			dialog.$wrapper.on("change", ".pick-all", function () {
				dialog.$wrapper.find(".pick-request").prop("checked", $(this).is(":checked"));
			});
			dialog.show();
		},
	});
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
		// One-tap way to add several requests at once: pick them in a
		// list and press Insert, instead of adding one row at a time.
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Add Expense Requests"), () => open_request_picker(frm));
		}
		refresh_treasury_balance(frm);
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
		// The name comes from the server: the client-side get_value
		// returns an object here (which showed as "[object Object]"),
		// and Accounts users cannot read Team Member directly.
		frappe.call({
			method: "installations.installations.api.expense_requests.get_expense_request_details",
			args: { request_name: row.expense_request },
			callback: (r) => {
				const req = r.message || {};
				frappe.model.set_value(cdt, cdn, "category", req.category);
				frappe.model.set_value(cdt, cdn, "amount", req.amount);
				// Show the technician's name, not the member number.
				frappe.model.set_value(cdt, cdn, "team_member", req.team_member_name || req.team_member);
				// Company comes from the requests; fill it live so the
				// treasurer sees it before saving (validate enforces it).
				if (!frm.doc.company && req.company) {
					frm.set_value("company", req.company);
				}
				refresh_total(frm);
			},
		});
	},
	amount(frm) {
		refresh_total(frm);
	},
	requests_remove(frm) {
		refresh_total(frm);
	},
});
