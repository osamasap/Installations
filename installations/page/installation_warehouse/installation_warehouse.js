// Installation Warehouse Desk page: rendered exactly like the Installations
// workspace — a .widget-group with a 3-column grid of .widget
// links-widget-box groups, each a bold heading with plain link rows
// (no bullets, no descriptions). Every link opens the native Frappe
// form, list or report with its own filters. Spare-parts tracking was
// removed (Osama, 2026-11-30): stock is handled in standard ERPNext,
// so this page is plain navigation to the standard stock lists and
// reports. No API call.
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
			route: frappe.utils.generate_route({ type: "DocType", name, doc_view: "List" }),
			on_click: () => {
				// Always reset route_options: a previous filtered click
				// would otherwise leak its filters into this list.
				frappe.route_options = filters || {};
				frappe.set_route("List", doctype);
			},
		};
	}

	const groups = [
		{
			title: "Stock",
			links: [
				list_link("Warehouse", "Warehouse"),
				list_link("Item", "Item"),
				report_link("Stock Balance", "Stock Balance"),
				report_link("Stock Ledger", "Stock Ledger"),
			],
		},
		{
			title: "Stock Entries",
			links: [
				list_link("Stock Entry", "Stock Entry"),
				list_link("Material Request", "Material Request"),
				list_link("Delivery Note", "Delivery Note"),
			],
		},
		{
			title: "Purchasing",
			links: [
				list_link("Purchase Receipt", "Purchase Receipt"),
				list_link("Purchase Order", "Purchase Order"),
				list_link("Purchase Invoice", "Purchase Invoice"),
			],
		},
	];

	widget_group(groups).appendTo(body);
};
