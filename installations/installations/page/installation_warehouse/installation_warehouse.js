// Installation Warehouse Desk page: native Frappe page (no iframe).
// Managers see every movement, delivery, waiting request and balance;
// technicians see only their own deliveries and balances. The phone
// www page (/installations/warehouse) is kept for mobile.
frappe.pages["installation-warehouse"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Warehouse"),
		single_column: true,
	});
	const body = $('<div class="installation-warehouse-page">').appendTo(page.main);

	// Shortcuts row (same on every Installations page): Dashboard, map,
	// Work Order list (with live open-count badge), Reports.
	let open_work_order_count = null;
	let open_work_order_count_loading = false;
	function render_shortcuts() {
		const wrap = $("<div>").addClass("installation-shortcuts mb-3");
		wrap.append($("<h5>").addClass("text-muted mb-2").text(__("My shortcuts")));
		const row = $("<div>").addClass("d-flex flex-wrap").css("gap", "8px").appendTo(wrap);
		function add_shortcut(label, on_click, with_count) {
			const btn = $("<button>", { type: "button" }).addClass("btn btn-default").appendTo(row);
			btn.append($("<span>").text(label));
			if (with_count) {
				const badge = $("<span>").addClass("badge badge-success ml-2 installation-open-count");
				if (open_work_order_count !== null) badge.text(open_work_order_count);
				btn.append(badge);
			}
			btn.on("click", on_click);
		}
		add_shortcut(__("Dashboard"), () => frappe.set_route("dashboard-view", "Installations"));
		add_shortcut(__("Detailed Map"), () => { window.location.href = "/installations/schedule"; });
		add_shortcut(__("Installation Work Order"), () => frappe.set_route("List", "Installation Work Order"), true);
		add_shortcut(__("Installation Reports"), () => frappe.set_route("installation-reports"));
		body.append(wrap);
		if (open_work_order_count === null && !open_work_order_count_loading) {
			open_work_order_count_loading = true;
			frappe.call({
				method: "installations.installations.api.work_order.get_open_work_order_count",
			}).then((r) => {
				open_work_order_count = r.message || 0;
				$(".installation-open-count").text(open_work_order_count);
			}).catch(() => {
				$(".installation-open-count").hide();
			});
		}
	}

	const filters = {};
	filters.work_order = page.add_field({
		fieldtype: "Link", options: "Installation Work Order",
		label: __("Work Order"), fieldname: "work_order",
		change: () => load(),
	});
	filters.item_code = page.add_field({
		fieldtype: "Link", options: "Item",
		label: __("Item"), fieldname: "item_code",
		change: () => load(),
	});
	filters.from_date = page.add_field({
		fieldtype: "Date", label: __("From Date"), fieldname: "from_date",
		change: () => load(),
	});
	filters.to_date = page.add_field({
		fieldtype: "Date", label: __("To Date"), fieldname: "to_date",
		change: () => load(),
	});

	function section(title) {
		return $("<h4>").addClass("mt-4 mb-2").text(title).appendTo(body);
	}

	function table(headers, rows) {
		const wrap = $("<div>").addClass("table-responsive");
		const el = $("<table>").addClass("table table-bordered table-sm mb-0");
		const head = $("<tr>").appendTo($("<thead>").appendTo(el));
		headers.forEach((label) => $("<th>").text(__(label)).appendTo(head));
		const tbody = $("<tbody>").appendTo(el);
		rows.forEach((cells) => {
			const tr = $("<tr>").appendTo(tbody);
			cells.forEach((value) => {
				const td = $("<td>").appendTo(tr);
				if (value && value.jquery) td.append(value);
				else td.text(value == null ? "" : value);
			});
		});
		wrap.append(el);
		return wrap;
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

	function in_range(date, from_date, to_date) {
		if (!date) return true;
		if (from_date && date < from_date) return false;
		if (to_date && date > to_date) return false;
		return true;
	}

	function matches_item(parts, item_code) {
		return !item_code || (parts || []).some((p) => p.item_code === item_code);
	}

	async function load() {
		const work_order = filters.work_order.get_value();
		const item_code = filters.item_code.get_value();
		const from_date = filters.from_date.get_value();
		const to_date = filters.to_date.get_value();
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading warehouse data…")));
		const [overview, team] = await Promise.all([
			frappe.call({
				method: "installations.installations.api.warehouse_overview.get_warehouse_overview",
				args: { from_date, to_date },
			}),
			frappe.call({
				method: "installations.installations.api.warehouse.get_team_custody",
			}),
		]);
		const data = overview.message || {};
		body.empty();
		render_shortcuts();

		// Shared team custody: what is already in the custody warehouse
		// (received for any work order), before requesting more.
		section(__("Team custody now"));
		const team_rows = (team.message || []).filter((row) => !item_code || row.item_code === item_code);
		if (!team_rows.length) {
			body.append($("<p>").addClass("text-muted").text(__("No parts in team custody.")));
		} else {
			body.append(table(
				["Part", "Qty", "UOM"],
				team_rows.map((row) => [row.item_name || row.item_code, row.qty, row.uom]),
			));
		}

		// Per work order custody balances.
		section(__("Work Order Custody Balances"));
		const orders = (data.orders || []).filter((row) =>
			(!work_order || row.work_order === work_order) && matches_item(row.parts, item_code));
		if (!orders.length) {
			body.append($("<p>").addClass("text-muted").text(__("No custody balances in this view.")));
		} else {
			orders.forEach((row) => {
				body.append($("<h5>").addClass("mt-3 mb-1").append(work_order_link(row.work_order, row.customer)));
				body.append(table(
					["Part", "Issued", "Used", "Returned", "Remaining"],
					(row.parts || []).map((part) => [
						part.name || part.code, part.issued, part.used, part.returned, part.remaining,
					]),
				));
			});
		}

		// Deliveries to the custody warehouse.
		const deliveries = (data.deliveries || []).filter((row) =>
			(!work_order || row.work_order === work_order) &&
			in_range(row.posting_date, from_date, to_date) &&
			matches_item(row.parts, item_code));

		// Deliveries still waiting for the technician to confirm
		// receipt — the action needed first, before the full list.
		section(__("Deliveries Waiting for Receipt Confirmation"));
		const waiting = deliveries.filter((row) => !row.received_by);
		if (!waiting.length) {
			body.append($("<p>").addClass("text-muted").text(__("No deliveries waiting for receipt confirmation.")));
		} else {
			body.append(table(
				["Stock Entry", "Work Order", "Posting Date", "Parts", ""],
				waiting.map((row) => [
					row.name,
					work_order_link(row.work_order, row.customer),
					row.posting_date,
					(row.parts || []).map((p) => `${p.item_name || p.item_code} · ${p.transfer_qty} ${p.stock_uom || ""}`).join(", "),
					row.can_accept ? confirm_button(row) : "",
				]),
			));
		}

		// All deliveries to the custody warehouse.
		section(__("All Deliveries"));
		if (!deliveries.length) {
			body.append($("<p>").addClass("text-muted").text(__("No deliveries in this view.")));
		} else {
			body.append(table(
				["Stock Entry", "Work Order", "Posting Date", "Status", "Parts", ""],
				deliveries.map((row) => [
					row.name,
					work_order_link(row.work_order, row.customer),
					row.posting_date,
					row.received_by ? __("Received by {0}", [row.received_by]) : __("Awaiting Technician Receipt"),
					(row.parts || []).map((p) => `${p.item_name || p.item_code} · ${p.transfer_qty} ${p.stock_uom || ""}`).join(", "),
					row.can_accept ? confirm_button(row) : "",
				]),
			));
		}

		// Material requests not yet dispatched (managers only).
		if (data.requests_waiting) {
			section(__("Requests Waiting"));
			const waiting = data.requests_waiting.filter((row) =>
				(!work_order || row.work_order === work_order) &&
				in_range(row.transaction_date, from_date, to_date) &&
				matches_item(row.parts, item_code));
			if (!waiting.length) {
				body.append($("<p>").addClass("text-muted").text(__("No requests waiting.")));
			} else {
				body.append(table(
					["Material Request", "Work Order", "Date", "Parts"],
					waiting.map((row) => [
						row.name,
						work_order_link(row.work_order, row.customer),
						row.transaction_date,
						(row.parts || []).map((p) => `${p.item_name || p.item_code} · ${p.transfer_qty} ${p.stock_uom || ""}`).join(", "),
					]),
				));
			}
		}

		// Chronological stock movements (managers only).
		if (data.movements) {
			section(__("Movements"));
			const movements = data.movements.filter((row) =>
				(!work_order || row.work_order === work_order) &&
				(!item_code || row.item_code === item_code) &&
				in_range(row.posting_date, from_date, to_date));
			if (!movements.length) {
				body.append($("<p>").addClass("text-muted").text(__("No movements in this view.")));
			} else {
				body.append(table(
					["Date", "Stock Entry", "Work Order", "Movement", "Part", "Qty", "From Warehouse", "To Warehouse"],
					movements.map((row) => [
						row.posting_date, row.name,
						work_order_link(row.work_order, row.customer),
						row.movement, row.item_name || row.item_code, row.transfer_qty,
						row.s_warehouse, row.t_warehouse,
					]),
				));
			}
		}
	}

	function confirm_button(row) {
		const button = $("<button>", { type: "button", text: __("Confirm Spare Parts Receipt") })
			.addClass("btn btn-primary btn-xs");
		button.on("click", async () => {
			button.prop("disabled", true);
			try {
				await frappe.call({
					type: "POST",
					method: "installations.installations.api.parts_handover.accept_delivery",
					args: { work_order: row.work_order, stock_entry: row.name },
				});
				frappe.show_alert({ message: __("Spare parts receipt confirmed."), indicator: "green" });
				await load();
			} finally {
				button.prop("disabled", false);
			}
		});
		return button;
	}

	load();
};
