frappe.query_reports["Account Settlement"] = {
	onload: function(report) {
		report.page.add_inner_button(__("Reconcile Collector"), function() {
			open_reconcile_dialog(report);
		});
	}
};

function open_reconcile_dialog(report) {
	const dialog = new frappe.ui.Dialog({
		title: __("Reconcile Collector Cash"),
		fields: [
			{
				fieldname: "collector",
				fieldtype: "Link",
				options: "Installation Team Member",
				label: __("Collector"),
				reqd: 1,
				onchange: function() {
					load_outstanding(dialog);
				}
			},
			{
				fieldname: "receipts_html",
				fieldtype: "HTML",
				label: __("Outstanding Receipts")
			},
			{
				fieldname: "total",
				fieldtype: "Currency",
				label: __("Total to Receive"),
				read_only: 1
			}
		],
		primary_action_label: __("Receive Cash and Settle All"),
		primary_action: async function(values) {
			const collector = values.collector;
			if (!collector) {
				frappe.msgprint(__("Select a collector first."));
				return;
			}
			const button = dialog.get_primary_btn();
			button.prop("disabled", true);
			try {
				const response = await frappe.call({
					method: "installations.installations.api.collector_reconciliation.reconcile_collector",
					args: { collector: collector }
				});
				const result = response.message;
				dialog.hide();
				let message = __("Received {0} from {1} and settled {2} receipt(s).", [
					format_currency(result.total),
					result.collector_name,
					result.count
				]);
				if (result.deposit_entry) {
					message += "<br>" + __("Deposited {0} to the main treasury ({1}).", [
						format_currency(result.deposit_total),
						result.deposit_entry
					]);
				} else if (result.deposit_error) {
					message += "<br>" + __("The deposit to the main treasury did not run automatically: {0}. Deposit it manually from the Treasury page.", [
						result.deposit_error
					]);
				}
				frappe.msgprint({
					title: __("Reconciliation Done"),
					message: message,
					indicator: result.deposit_entry || !result.deposit_error ? "green" : "orange"
				});
				report.refresh();
			} finally {
				button.prop("disabled", false);
			}
		}
	});
	dialog.show();
	dialog.get_primary_btn().prop("disabled", true);
}

async function load_outstanding(dialog) {
	const collector = dialog.get_value("collector");
	if (!collector) return;
	const response = await frappe.call({
		method: "installations.installations.api.collector_reconciliation.get_outstanding",
		args: { collector: collector }
	});
	const data = response.message;
	const rows = data.receipts.map((r) => `<tr><td>${frappe.utils.escape_html(r.name)}</td><td>${frappe.utils.escape_html(r.work_order || "")}</td><td>${frappe.utils.escape_html(r.receipt_date || "")}</td><td style="text-align:right">${format_currency(r.amount)}</td></tr>`).join("");
	const html = data.receipts.length
		? `<table class="table table-sm"><thead><tr><th>${__("Receipt")}</th><th>${__("Work Order")}</th><th>${__("Date")}</th><th style="text-align:right">${__("Amount")}</th></tr></thead><tbody>${rows}</tbody></table>`
		: `<div class="text-muted">${__("No outstanding receipts for this collector.")}</div>`;
	dialog.set_value("receipts_html", html);
	dialog.set_value("total", data.total);
	dialog.get_primary_btn().prop("disabled", data.receipts.length === 0);
}
