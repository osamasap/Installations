// Installation Reports Desk page: native Frappe page (no iframe).
// Same report directory and gating as the phone www page
// (/installations/reports): managers see every report, Accounts roles
// see only the treasury reports, Job Profitability is System Manager
// only. Reports are grouped under section headers with a one-line
// description each, and a search box filters the list.
frappe.pages["installation-reports"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Reports"),
		single_column: true,
	});
	const body = $('<div class="installation-reports-page">').appendTo(page.main);

	const search = page.add_field({
		fieldtype: "Data",
		label: __("Search reports"),
		fieldname: "search",
		change: () => render(),
	});

	let groups = [];

	function section(title) {
		return $("<h4>").addClass("mt-4 mb-2").text(title).appendTo(body);
	}

	function render() {
		const query = (search.get_value() || "").trim().toLowerCase();
		body.empty();
		if (!groups.length) {
			body.append($("<p>").addClass("text-muted").text(__("No reports available.")));
			return;
		}
		let shown = 0;
		groups.forEach((group) => {
			const items = (group.reports || []).filter((report) =>
				!query ||
				report.name.toLowerCase().includes(query) ||
				(report.description || "").toLowerCase().includes(query)
			);
			if (!items.length) return;
			shown += items.length;
			section(__(group.title));
			const list = $("<ul>");
			items.forEach((report) => {
				const item = $("<li>").appendTo(list);
				const link = $("<a>").text(__(report.name));
				link.on("click", (e) => {
					e.preventDefault();
					frappe.set_route("query-report", report.name);
				});
				item.append(link).append(" — " + __(report.description));
			});
			body.append(list);
		});
		if (!shown) {
			body.append($("<p>").addClass("text-muted").text(__("No reports match your search.")));
		}
	}

	async function load() {
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading reports…")));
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
		render();
	}

	load();
};
