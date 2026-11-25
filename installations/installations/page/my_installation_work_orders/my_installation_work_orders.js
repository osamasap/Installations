// My Installation Work Orders Desk page: native Frappe page (no
// iframe). Same data as the phone www page
// (/installations/my-work-orders): a technician / driver / assistant
// sees only the Work Orders they are on the team of, a manager sees
// every Work Order (Cancelled never shown). Here the orders are
// grouped under one section per status, soonest first, and clicking
// an order opens the full Work Order form. Writing work done,
// materials and photos stays on the phone page.
frappe.pages["my-installation-work-orders"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("My Installation Work Orders"),
		single_column: true,
	});
	const body = $('<div class="my-installation-work-orders-page">').appendTo(page.main);

	const filters = {};
	filters.from_date = page.add_field({
		fieldtype: "Date", label: __("From Date"), fieldname: "from_date",
		change: () => load(),
	});
	filters.to_date = page.add_field({
		fieldtype: "Date", label: __("To Date"), fieldname: "to_date",
		change: () => load(),
	});
	filters.search = page.add_field({
		fieldtype: "Data", label: __("Search work orders"), fieldname: "search",
		change: () => render(),
	});

	const STATUS_ORDER = ["Open", "Assigned", "In Progress", "Done - Pending Approval", "Closed"];
	let orders = [];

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

	function work_order_link(name) {
		const link = $("<a>").text(name);
		link.on("click", (e) => {
			e.preventDefault();
			frappe.set_route("Form", "Installation Work Order", name);
		});
		return link;
	}

	function render() {
		const query = (filters.search.get_value() || "").trim().toLowerCase();
		body.empty();
		if (!orders.length) {
			body.append($("<p>").addClass("text-muted").text(__("No work orders in this view.")));
			return;
		}
		let shown = 0;
		STATUS_ORDER.forEach((status) => {
			const rows = orders.filter((order) =>
				order.status === status &&
				(!query ||
					(order.name || "").toLowerCase().includes(query) ||
					(order.customer || "").toLowerCase().includes(query) ||
					(order.service_area || "").toLowerCase().includes(query) ||
					(order.service_item_name || "").toLowerCase().includes(query))
			);
			if (!rows.length) return;
			shown += rows.length;
			section(__(status));
			body.append(table(
				["Work Order", "Customer", "Service Area", "Service Item", "Scheduled Date"],
				rows.map((order) => [
					work_order_link(order.name),
					order.customer,
					order.service_area,
					order.service_item_name,
					order.scheduled_date,
				]),
			));
		});
		if (!shown) {
			body.append($("<p>").addClass("text-muted").text(__("No work orders match your search.")));
		}
	}

	async function load() {
		const from_date = filters.from_date.get_value();
		const to_date = filters.to_date.get_value();
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading work orders…")));
		try {
			const response = await frappe.call({
				method: "installations.installations.api.my_work_orders.get_my_work_orders",
				args: { from_date, to_date },
			});
			orders = response.message || [];
		} catch (e) {
			orders = [];
		}
		render();
	}

	load();
};
