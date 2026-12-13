window.InstallationsNative = window.InstallationsNative || {};

(function () {
	const api = "installations.installations.api.native_screens";

	function esc(value) {
		return frappe.utils.escape_html(value == null ? "" : String(value));
	}

	function status_class(status) {
		return {
			Open: "inst-status-open",
			Assigned: "inst-status-assigned",
			"In Progress": "inst-status-in-progress",
			"Done - Pending Approval": "inst-status-done",
			Closed: "inst-status-closed",
			Cancelled: "inst-status-cancelled",
		}[status] || "";
	}

	function status_pill(status) {
		return `<span class="inst-status ${status_class(status)}">${esc(__(status || ""))}</span>`;
	}

	function money(value, currency) {
		const amount = Number(value || 0).toLocaleString(undefined, {
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
		});
		return currency ? `${amount} ${esc(currency)}` : amount;
	}

	function date_label(value) {
		if (!value) return __("Not scheduled");
		return frappe.datetime.str_to_user(value);
	}

	function open_work_order(name) {
		if (name) frappe.set_route("Form", "Installation Work Order", name);
	}

	// «From Sales Order»: pick a submitted Sales Order that has no
	// Work Order yet (the automatic trigger skipped it) and create
	// the Work Order with the same data automatic creation pulls.
	// Manager/supervisor only — the server enforces it too.
	function create_from_sales_order() {
		const dialog = new frappe.ui.Dialog({
			title: __("From Sales Order"),
			fields: [
				{
					fieldname: "search",
					fieldtype: "Data",
					label: __("Search by sales order or customer"),
				},
				{ fieldname: "results", fieldtype: "HTML" },
			],
		});
		const box = dialog.fields_dict.results.$wrapper;
		let timer = null;

		async function load() {
			box.html(`<div class="text-muted">${esc(__("Loading..."))}</div>`);
			try {
				const response = await frappe.call({
					method: "installations.installations.api.sales_order.get_sales_orders_without_work_order",
					args: { search: dialog.get_value("search") || null, limit: 20 },
				});
				const rows = response.message || [];
				if (!rows.length) {
					box.html(`<div class="text-muted">${esc(__("No submitted sales orders without a work order."))}</div>`);
					return;
				}
				box.html(
					rows
						.map(
							(row) => `
						<div class="inst-so-pick" data-sales-order="${esc(row.name)}"
							style="padding:8px 4px;border-bottom:1px solid var(--border-color);cursor:pointer">
							<strong>${esc(row.name)}</strong>
							<span class="text-muted"> · ${esc(row.customer_name || row.customer || "")}</span>
							<div class="text-muted">${esc(money(row.grand_total, row.currency))}${row.delivery_date ? " · " + esc(date_label(row.delivery_date)) : ""}</div>
						</div>`
						)
						.join("")
				);
				box.find("[data-sales-order]").on("click", function () {
					const name = $(this).attr("data-sales-order");
					const row = rows.find((item) => item.name === name) || {};
					frappe.confirm(
						__("Create a work order from sales order {0} for {1}?", [
							name,
							row.customer_name || row.customer || "",
						]),
						async () => {
							const created = await frappe.call({
								method: "installations.installations.api.sales_order.create_work_order_manually",
								args: { sales_order: name },
								freeze: true,
								freeze_message: __("Creating work order..."),
							});
							dialog.hide();
							open_work_order(created.message && created.message.work_order);
						}
					);
				});
			} catch (e) {
				box.html(error_html(__("Could not load sales orders.")));
			}
		}

		dialog.fields_dict.search.$input.on("input", () => {
			clearTimeout(timer);
			timer = setTimeout(load, 300);
		});
		dialog.show();
		load();
	}

	function error_html(message) {
		return `<div class="inst-error">${esc(message || __("Could not load this screen."))}</div>`;
	}

	window.InstallationsNative = {
		api,
		esc,
		status_pill,
		money,
		date_label,
		open_work_order,
		create_from_sales_order,
		error_html,
	};
})();
