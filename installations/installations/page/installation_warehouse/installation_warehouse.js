// Installation Warehouse Desk page: rendered exactly like the Installations
// workspace — a .widget-group with a 3-column grid of .widget
// links-widget-box groups, each a bold heading with plain link rows
// (no bullets, no descriptions). Every link opens the native Frappe
// form, list or report with its own filters. Roles are unchanged
// (see installation_warehouse.json). One exception: deliveries waiting
// for the technician to confirm receipt stay as plain link rows here,
// because confirming receipt is an action, not a navigation — same
// pattern as the treasury deposit rows.
frappe.pages["installation-warehouse"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Warehouse"),
		single_column: true,
	});
	const body = $('<div class="installation-warehouse-page">').appendTo(page.main);

	// One unified virtual table: exactly 3 equal columns (like the
	// Installations workspace), top-aligned, so the same grid lands in
	// the same places on every page. Frappe's .grid-col-3 is auto-fill,
	// which is why the columns drifted per page. The 3-column rule is
	// desktop-only (min-width 769px) so phones fall back to Frappe's
	// auto-fill and stack to one column. Comfortable breathing room
	// around the content on all four sides (start/end + top/bottom).
	// (Appended to page.main, not body, so load()'s body.empty()
	// never removes it.)
	$("<style>").text(`
		.installation-warehouse-page{padding:24px 32px 40px}
		@media(min-width:769px){.installation-warehouse-page .widget-group .grid-col-3{grid-template-columns:repeat(3,minmax(0,1fr));align-items:start}}
		@media(max-width:768px){.installation-warehouse-page{padding:16px 16px 24px}}
	`).appendTo(page.main);

	// Same markup Frappe's LinksWidget builds (widgets/links_widget.js).
	function links_widget(title, links) {
		const widget = $(`<div class="widget links-widget-box">
			<div class="widget-head"><div class="widget-label"><div class="widget-title"></div><div class="widget-subtitle"></div></div><div class="widget-control"></div></div>
			<div class="widget-body"></div><div class="widget-footer"></div>
		</div>`);
		widget.find(".widget-title").text(__(title));
		const widget_body = widget.find(".widget-body");
		links.forEach((link) => {
			const anchor = $(`<a href="${link.route || "#"}" class="link-item" title="${link.label}"><span class="link-content"><span class="link-text">${link.label}</span></span></a>`);
			if (link.on_click) {
				anchor.on("click", (e) => {
					e.preventDefault();
					link.on_click();
				});
			}
			anchor.appendTo(widget_body);
		});
		return widget;
	}

	// Same container Frappe's WidgetGroup builds (widgets/widget_group.js).
	function widget_group(groups) {
		const area = $(`<div class="widget-group">
			<div class="widget-group-head"><div class="widget-group-title"></div><div class="widget-group-control"></div></div>
			<div class="widget-group-body grid-col-3"></div>
		</div>`);
		const group_body = area.find(".widget-group-body");
		groups.forEach((group) => {
			if (group.links && group.links.length) links_widget(group.title, group.links).appendTo(group_body);
		});
		return area;
	}

	function report_link(label, name) {
		return {
			label: __(label),
			route: frappe.utils.generate_route({ type: "Report", name, is_query_report: 1 }),
		};
	}

	// generate_route builds list routes eagerly and sets
	// frappe.route_options as a side effect, so filtered lists get
	// their filters applied on click instead (the router reads
	// frappe.route_options at navigation time).
	function list_link(label, doctype, filters) {
		return {
			label: __(label),
			route: frappe.utils.generate_route({ type: "DocType", name: doctype, doc_view: "List" }),
			on_click: () => {
				// Always reset route_options: a previous filtered click
				// would otherwise leak its filters into this list.
				frappe.route_options = filters || {};
				frappe.set_route("List", doctype);
			},
		};
	}

	function form_link(label, doctype, name) {
		return {
			label,
			route: `Form/${encodeURIComponent(doctype)}/${encodeURIComponent(name)}`,
		};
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

		const groups = [
			{
				title: "Custody Balances",
				links: [
					report_link("Stock Balance", "Stock Balance"),
					list_link("All Stock Entries", "Stock Entry", { docstatus: ["=", 1], custom_installation_movement: ["in", INSTALLATION_MOVEMENTS] }),
				],
			},
			{
				title: "Deliveries Waiting for Receipt Confirmation",
				links: [],
			},
			{
				title: "All Deliveries",
				links: [
					list_link("Stock Entry", "Stock Entry", { docstatus: ["=", 1], custom_installation_movement: "Custody Issue" }),
				],
			},
		];

		// Deliveries still waiting for the technician to confirm receipt:
		// one plain link row opens the Stock Entry form, a second plain
		// link row confirms receipt (technician only, via can_accept).
		const waiting = (data.deliveries || []).filter((row) => !row.received_by);
		waiting.forEach((row) => {
			groups[1].links.push(form_link(row.name, "Stock Entry", row.name));
			if (row.can_accept) {
				groups[1].links.push({
					label: `${__("Confirm Spare Parts Receipt")} · ${row.name}`,
					on_click: async () => {
						try {
							await frappe.call({
								type: "POST",
								method: "installations.installations.api.parts_handover.accept_delivery",
								args: { work_order: row.work_order, stock_entry: row.name },
							});
							frappe.show_alert({ message: __("Spare parts receipt confirmed."), indicator: "green" });
							await load();
						} catch (err) {
							frappe.msgprint(__("Could not confirm the spare parts receipt."));
						}
					},
				});
			}
		});

		// Material requests not yet dispatched (managers only:
		// get_warehouse_overview returns requests_waiting for
		// supervisors only).
		if (data.requests_waiting !== undefined) {
			groups.push({
				title: "Requests Waiting",
				links: [
					list_link("Material Request", "Material Request", { docstatus: ["=", 1], material_request_type: "Material Transfer", custom_installation_work_order: ["is", "set"], status: ["!=", "Stopped"] }),
				],
			});
		}

		// Chronological stock movements (managers only:
		// get_warehouse_overview returns movements for supervisors only).
		if (data.movements !== undefined) {
			groups.push({
				title: "Movements",
				links: [report_link("Stock Ledger", "Stock Ledger")],
			});
		}

		widget_group(groups).appendTo(body);
	}

	load();
};
