// My Installation Work Orders Desk page: rendered exactly like the
// Installations workspace — a .widget-group with a 3-column grid of
// .widget links-widget-box groups, one group per status, each a bold
// heading with plain link rows (no bullets, no descriptions, no
// search, no date filters — the native Work Order list has its own
// filters). One row per work order, "WO number — customer", opening
// the full Work Order form. Same data as the phone www page
// (/installations/my-work-orders): a technician / driver / assistant
// sees only the Work Orders they are on the team of, a manager sees
// every Work Order (Cancelled never shown). Writing work done,
// materials and photos stays on the phone page.
frappe.pages["my-installation-work-orders"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("My Installation Work Orders"),
		single_column: true,
	});
	const body = $('<div class="my-installation-work-orders-page">').appendTo(page.main);

	const STATUS_ORDER = ["Open", "Assigned", "In Progress", "Done - Pending Approval", "Closed"];

	// Same markup Frappe's LinksWidget builds (widgets/links_widget.js).
	function links_widget(title, links) {
		const widget = $(`<div class="widget links-widget-box">
			<div class="widget-head"><div class="widget-label"><div class="widget-title"></div><div class="widget-subtitle"></div></div><div class="widget-control"></div></div>
			<div class="widget-body"></div><div class="widget-footer"></div>
		</div>`);
		widget.find(".widget-title").text(__(title));
		const widget_body = widget.find(".widget-body");
		links.forEach((link) => {
			$(`<a href="${link.route}" class="link-item" title="${link.label}"><span class="link-content"><span class="link-text">${link.label}</span></span></a>`).appendTo(widget_body);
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

	async function load() {
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading work orders…")));
		let orders = [];
		try {
			const response = await frappe.call({
				method: "installations.installations.api.my_work_orders.get_my_work_orders",
			});
			orders = response.message || [];
		} catch (e) {
			orders = [];
		}
		body.empty();
		if (!orders.length) {
			body.append($("<p>").addClass("text-muted").text(__("No work orders in this view.")));
			return;
		}
		const groups = STATUS_ORDER.map((status) => ({
			title: status,
			links: orders
				.filter((order) => order.status === status)
				.map((order) => ({
					label: order.customer ? `${order.name} — ${order.customer}` : order.name,
					route: `Form/${encodeURIComponent("Installation Work Order")}/${encodeURIComponent(order.name)}`,
				})),
		}));
		widget_group(groups).appendTo(body);
	}

	load();
};
