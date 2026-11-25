// Installation Reports Desk page: rendered exactly like the Installations
// workspace — a .widget-group with a 3-column grid of .widget
// links-widget-box groups, each a bold heading with plain link rows
// (no bullets, no descriptions, no search). Every report opens its
// native query-report. Gating is unchanged (see
// api/management_reports.py get_report_groups): managers see every
// report, Accounts roles see only the treasury reports, Job
// Profitability is System Manager only.
frappe.pages["installation-reports"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Reports"),
		single_column: true,
	});
	const body = $('<div class="installation-reports-page">').appendTo(page.main);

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
		.installation-reports-page{padding:24px 32px 40px}
		@media(min-width:769px){.installation-reports-page .widget-group .grid-col-3{grid-template-columns:repeat(3,minmax(0,1fr));align-items:start}}
		@media(max-width:768px){.installation-reports-page{padding:16px 16px 24px}}
	`).appendTo(page.main);

	// Same markup Frappe's LinksWidget builds (widgets/links_widget.js):
	// .widget.links-widget-box > .widget-head/.widget-title + .widget-body
	// of <a class="link-item"><span class="link-content"><span class="link-text">.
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

	// Same container Frappe's WidgetGroup builds (widgets/widget_group.js):
	// .widget-group > .widget-group-body.grid-col-3.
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
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading reports…")));
		let groups = [];
		try {
			const response = await frappe.call({
				method: "installations.installations.api.management_reports.get_report_groups",
			});
			groups = response.message || [];
		} catch (e) {
			body.empty().append($("<p>").addClass("text-muted").text(
				__("Only installation managers or Accounts can view these reports.")));
			return;
		}
		body.empty();
		if (!groups.length) {
			body.append($("<p>").addClass("text-muted").text(__("No reports available.")));
			return;
		}
		widget_group(groups.map((group) => ({
			title: group.title,
			links: (group.reports || []).map((report) => ({
				label: __(report.name),
				route: frappe.utils.generate_route({ type: "Report", name: report.name, is_query_report: 1 }),
			})),
		}))).appendTo(body);
	}

	load();
};
