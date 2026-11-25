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
		render_shortcuts();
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
