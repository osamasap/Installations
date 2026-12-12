frappe.pages["installation-native-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Dashboard"),
		single_column: true,
	});
	frappe.require(
		["/assets/installations/css/native_screens.css", "/assets/installations/js/native_screens.js"],
		() => render_dashboard(page)
	);
};

async function render_dashboard(page) {
	const N = window.InstallationsNative;
	const root = $('<div class="inst-native"></div>').appendTo(page.main);
	root.html(`<div class="inst-native-head"><div><h2 class="inst-native-title">${N.esc(__("Dashboard"))}</h2><div class="inst-native-subtitle">${N.esc(__("Installations overview"))}</div></div></div><div data-body><div class="inst-loading">${N.esc(__("Loading..."))}</div></div>`);
	try {
		const response = await frappe.call({ method: `${N.api}.get_dashboard_summary` });
		const data = response.message || { cards: {}, status_counts: {}, monthly: [] };
		const cards = [
			["Open Installation Work Orders", data.cards.open, "installation-native-work-orders"],
			["Completed Installation Work Orders", data.cards.completed, "installation-native-reports/status"],
			["Work Orders Due Today", data.cards.due_today, "installation-native-schedule"],
			["Work Orders In Progress", data.cards.in_progress, "installation-native-work-orders"],
			["Overdue work orders", data.cards.overdue, "installation-native-reports/status"],
			["Total Work Orders", data.cards.total, "installation-native-work-orders"],
		];
		const max_status = Math.max(1, ...Object.values(data.status_counts));
		const max_month = Math.max(1, ...data.monthly.map((row) => row.count));
		root.find("[data-body]").html(`
			<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;margin-bottom:22px">
				${cards.map(([label, value, route]) => `<button type="button" class="inst-chart" data-route="${N.esc(route)}" style="text-align:start"><div class="text-muted">${N.esc(__(label))}</div><div style="font-size:30px;font-weight:700;margin-top:6px">${N.esc(value || 0)}</div></button>`).join("")}
			</div>
			<div class="inst-report-grid">
				<div class="inst-chart"><h3>${N.esc(__("Installation Work Order by Status"))}</h3>${Object.entries(data.status_counts).map(([status, count]) => `<div class="inst-chart-row"><span>${N.status_pill(status)}</span><span class="inst-chart-track"><span class="inst-chart-bar" style="display:block;width:${(count / max_status) * 100}%"></span></span><strong>${N.esc(count)}</strong></div>`).join("")}</div>
				<div class="inst-chart"><h3>${N.esc(__("Installation Work Orders by Month"))}</h3>${data.monthly.map((row) => `<div class="inst-chart-row"><span>${N.esc(row.month)}</span><span class="inst-chart-track"><span class="inst-chart-bar role-driver" style="display:block;width:${(row.count / max_month) * 100}%"></span></span><strong>${N.esc(row.count)}</strong></div>`).join("")}</div>
			</div>
			<div class="inst-report-links">
				<button type="button" class="inst-report-row" data-route="installation-native-work-orders"><span>${N.esc(__("Work Orders"))}</span><span>‹</span></button>
				<button type="button" class="inst-report-row" data-route="installation-native-schedule"><span>${N.esc(__("Installation Schedule"))}</span><span>‹</span></button>
				<button type="button" class="inst-report-row" data-route="installation-native-reports"><span>${N.esc(__("Installation Reports"))}</span><span>‹</span></button>
			</div>`);
		root.find("[data-route]").on("click", function () {
			frappe.set_route(...$(this).attr("data-route").split("/"));
		});
	} catch (e) {
		root.find("[data-body]").html(N.error_html(__("Only installation managers can view the dashboard.")));
	}
}
