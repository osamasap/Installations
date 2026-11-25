// Installation Warehouse Desk page: workspace-style groups of simple links,
// warehouse only (no shared shortcuts row). Every link opens the native
// Frappe form, list or report with its own filters. Roles are unchanged
// (see installation_warehouse.json). The phone www page
// (/installations/warehouse) is kept for mobile.
// One exception: deliveries waiting for the technician to confirm receipt
// stay as compact link items here, because confirming receipt is an
// action, not a navigation — same pattern as the treasury deposit items.
frappe.pages["installation-warehouse"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Warehouse"),
		single_column: true,
	});
	const body = $('<div class="installation-warehouse-page">').appendTo(page.main);

	function section(title) {
		return $("<h4>").addClass("mt-4 mb-2").text(title).appendTo(body);
	}

	function link_list(items) {
		const list = $("<ul>");
		items.forEach(([label, description, on_click]) => {
			const item = $("<li>").appendTo(list);
			const link = $("<a>").text(label);
			link.on("click", (e) => {
				e.preventDefault();
				on_click();
			});
			item.append(link);
			if (description) item.append(" — " + description);
		});
		body.append(list);
		return list;
	}

	function open_report(report, filters) {
		return () => frappe.set_route("query-report", report, filters);
	}

	function open_list(doctype, filters) {
		return () => frappe.set_route("List", doctype, filters);
	}

	function stock_entry_link(name) {
		const link = $("<a>").text(name);
		link.on("click", (e) => {
			e.preventDefault();
			frappe.set_route("Form", "Stock Entry", name);
		});
		return link;
	}

	function work_order_link(name, customer) {
		if (!name) return "";
		const link = $("<a>").text(customer ? `${name} · ${customer}` : name);
		link.on("click", (e) => {
			e.preventDefault();
			frappe.set_route("Form", "Installation Work Order", name);
		});
		return link;
	}

	// Installation stock movements only: custody issue, consumption,
	// custody return. The movement is a custom field on Stock Entry
	// (see api/warehouse_overview.py).
	const INSTALLATION_MOVEMENTS = ["Custody Issue", "Consumption", "Custody Return"];

	async function load() {
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading warehouse data…")));
		let data;
		try {
			const response = await frappe.call({
				method: "installations.installations.api.warehouse_overview.get_warehouse_overview",
			});
			data = response.message || {};
		} catch (e) {
			body.empty().append($("<p>").addClass("text-muted").text(
				__("Could not load warehouse data.")));
			return;
		}
		body.empty();

		// Custody balances: the native stock reports and the
		// installation stock entries (replaces the team custody and
		// per-work-order balance tables).
		section(__("Custody Balances"));
		link_list([
			[__("Stock Balance"), __("Balances per item in each warehouse — filter by the custody warehouse."), open_report("Stock Balance")],
			[__("All Stock Entries"), __("Installation stock movements: custody issue, consumption and custody return."), open_list("Stock Entry", { docstatus: ["=", 1], custom_installation_movement: ["in", INSTALLATION_MOVEMENTS] })],
		]);

		// Deliveries still waiting for the technician to confirm
		// receipt — the action needed first, before the full list.
		section(__("Deliveries Waiting for Receipt Confirmation"));
		const waiting = (data.deliveries || []).filter((row) => !row.received_by);
		if (!waiting.length) {
			body.append($("<p>").addClass("text-muted").text(__("No deliveries waiting for receipt confirmation.")));
		} else {
			const list = $("<ul>");
			waiting.forEach((row) => {
				const item = $("<li>").appendTo(list);
				item.append(stock_entry_link(row.name));
				const details = [
					row.work_order,
					row.customer,
					row.posting_date,
					(row.parts || []).map((p) => `${p.item_name || p.item_code} · ${p.transfer_qty} ${p.stock_uom || ""}`).join(", "),
				].filter(Boolean).join(" · ");
				if (details) item.append(" — " + details);
				if (row.can_accept) {
					const confirm = $("<a>", { href: "#" }).text(__("Confirm Spare Parts Receipt"));
					confirm.on("click", async (e) => {
						e.preventDefault();
						confirm.css("pointer-events", "none");
						try {
							await frappe.call({
								type: "POST",
								method: "installations.installations.api.parts_handover.accept_delivery",
								args: { work_order: row.work_order, stock_entry: row.name },
							});
							frappe.show_alert({ message: __("Spare parts receipt confirmed."), indicator: "green" });
							await load();
						} finally {
							confirm.css("pointer-events", "");
						}
					});
					item.append(" — ").append(confirm);
				}
			});
			body.append(list);
		}

		// All deliveries to the custody warehouse.
		section(__("All Deliveries"));
		link_list([
			[__("Stock Entry"), __("Submitted custody-issue stock entries for installation work orders."), open_list("Stock Entry", { docstatus: ["=", 1], custom_installation_movement: "Custody Issue" })],
		]);

		// Material requests not yet dispatched (managers only:
		// get_warehouse_overview returns requests_waiting for
		// supervisors only).
		if (data.requests_waiting !== undefined) {
			section(__("Requests Waiting"));
			link_list([
				[__("Material Request"), __("Material-transfer requests for installation work orders, not yet dispatched."), open_list("Material Request", { docstatus: ["=", 1], material_request_type: "Material Transfer", custom_installation_work_order: ["is", "set"], status: ["!=", "Stopped"] })],
			]);
		}

		// Chronological stock movements (managers only:
		// get_warehouse_overview returns movements for supervisors only).
		if (data.movements !== undefined) {
			section(__("Movements"));
			link_list([
				[__("Stock Ledger"), __("Chronological stock movements with running balance — filter by warehouse or item."), open_report("Stock Ledger")],
			]);
		}
	}

	load();
};
