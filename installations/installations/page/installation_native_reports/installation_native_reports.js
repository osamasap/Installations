frappe.pages["installation-native-reports"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Reports"),
		single_column: true,
	});
	frappe.require(
		["/assets/installations/css/native_screens.css", "/assets/installations/js/native_screens.js"],
		() => render_reports(page)
	);
};
frappe.pages["installation-native-reports"].on_page_show = function () {
	if (window.__inst_native_reports_render) window.__inst_native_reports_render();
};

function render_reports(page) {
	const N = window.InstallationsNative;
	const root = $('<div class="inst-native inst-reports"></div>').appendTo(page.main);
	const reports = {
		status: { title: "Work Orders by Status", method: "get_status_report", group: "Operations", description: "Counts by status and overdue work orders" },
		performance: { title: "Technician Performance", method: "get_performance_report", group: "Operations", description: "Completed work, on-time rate and average completion time per person" },
		activity: { title: "Activity Log", group: "Operations", activity: true, description: "Who did what on each work order, and when - view only" },
		collections: { title: "Collections", method: "get_collections_report", group: "Collections and Revenue", description: "Amounts collected per person by payment method, and what remains to collect" },
		revenue: { title: "Revenue", method: "get_revenue_report", group: "Collections and Revenue", description: "Invoiced, collected and outstanding amounts per customer" },
		bundles: { title: "Bundles per technician and driver", method: "get_bundles_report", group: "Products and Services", description: "Finished bundle installations per technician and driver" },
		maintenance: { title: "Maintenance Services", method: "get_maintenance_report", group: "Products and Services", description: "Finished maintenance services per technician and driver" },
		services: { title: "Additional Services", method: "get_services_report", group: "Products and Services", description: "Additional services count, amount and approval rate" },
	};

	function slug() {
		const route = frappe.get_route() || [];
		return reports[route[1]] ? route[1] : null;
	}
	function header(title, subtitle, back) {
		return `<div class="inst-native-head"><div><h2 class="inst-native-title">${N.esc(__(title))}</h2><div class="inst-native-subtitle">${N.esc(__(subtitle || ""))}</div></div><div class="inst-native-actions">${back ? `<button type="button" class="btn btn-default" data-back>${N.esc(__("Installation Reports"))}</button>` : ""}<button type="button" class="btn btn-default" data-work-orders>${N.esc(__("All Work Orders"))}</button></div></div>`;
	}
	function bind_header() {
		root.find("[data-back]").on("click", () => frappe.set_route("installation-native-reports"));
		root.find("[data-work-orders]").on("click", () => frappe.set_route("installation-native-work-orders"));
	}
	function table(headers, rows, footer) {
		if (!rows.length) return `<div class="inst-empty">${N.esc(__("No data for this period."))}</div>`;
		return `<div class="inst-table-wrap"><table class="table table-hover"><thead><tr>${headers.map((head) => `<th>${N.esc(__(head))}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody>${footer ? `<tfoot><tr>${footer}</tr></tfoot>` : ""}</table></div>`;
	}
	function role_label(row) { return row.designation || __(row.role || ""); }

	async function render_hub() {
		root.html(`${header("Installation Reports", "All installation reports in one place")}<div data-body><div class="inst-loading">${N.esc(__("Loading..."))}</div></div>`);
		bind_header();
		try {
			const response = await frappe.call({ method: `${N.api}.get_reports_hub` });
			const data = response.message || { rows: [], total: 0 };
			const max = Math.max(1, ...data.rows.map((row) => row.total || 0));
			const chart = data.rows.length ? `<div class="inst-chart"><h3>${N.esc(__("Total installations per person"))}</h3><div class="inst-chart-columns">${data.rows.map((row) => `
				<div class="inst-chart-column"><div class="inst-chart-value">${N.esc(row.total)}</div><div class="inst-chart-column-bar role-${N.esc(String(row.role || "").toLowerCase())}" style="height:${Math.max(4, (row.total / max) * 190)}px"></div><div class="inst-chart-label">${N.esc(row.employee_label || row.employee_name)}</div><div class="text-muted small">${N.esc(role_label(row))}</div></div>`).join("")}</div></div>` : `<div class="inst-empty">${N.esc(__("No finished bundle installations yet."))}</div>`;
			const groups = ["Operations", "Collections and Revenue", "Products and Services"].map((group) => `
				<div class="inst-report-group"><h3>${N.esc(__(group))}</h3>${Object.entries(reports).filter(([, report]) => report.group === group).map(([key, report]) => `<button type="button" class="inst-report-row" data-report="${key}"><span class="inst-report-text"><span class="inst-report-name">${N.esc(__(report.title))}</span><span class="inst-report-description">${N.esc(__(report.description))}</span></span><span class="inst-report-chevron" aria-hidden="true">‹</span></button>`).join("")}</div>`).join("");
			root.find("[data-body]").html(`${chart}<div class="inst-report-links inst-report-grid">${groups}</div>`);
			root.find("[data-report]").on("click", function () {
				frappe.set_route("installation-native-reports", $(this).attr("data-report"));
			});
		} catch (e) {
			root.find("[data-body]").html(N.error_html(__("Only installation managers can view these reports.")));
		}
	}

	function pivot_table(data) {
		const columns = data.columns || [];
		const rows = (data.rows || []).map((row) => `<tr><td><strong>${N.esc(row.employee_label || row.employee_name)}</strong></td><td>${N.esc(role_label(row))}</td>${columns.map((column) => `<td>${N.esc(row.counts[column] || 0)}</td>`).join("")}<td><strong>${N.esc(row.total)}</strong></td><td>${N.money(row.commission, data.currency)}</td></tr>`);
		const footer = `<td><strong>${N.esc(__("Total"))}</strong></td><td></td>${columns.map((column) => `<td><strong>${N.esc(data.totals[column] || 0)}</strong></td>`).join("")}<td><strong>${N.esc(data.totals.total || 0)}</strong></td><td>${N.money(data.totals.commission || 0, data.currency)}</td>`;
		return table(["Person", "Role", ...columns, "Total", "Commission"], rows, footer);
	}

	function report_table(key, data) {
		if (key === "bundles" || key === "maintenance") return pivot_table(data);
		if (key === "collections") {
			const modes = data.modes || [];
			const rows = (data.rows || []).map((row) => `<tr><td><strong>${N.esc(row.employee_label || row.employee_name)}</strong></td><td>${N.esc(role_label(row))}</td>${modes.map((mode) => `<td>${N.money(row.by_mode[mode] || 0, data.currency)}</td>`).join("")}<td><strong>${N.money(row.total, data.currency)}</strong></td></tr>`);
			const footer = `<td><strong>${N.esc(__("Total"))}</strong></td><td></td>${modes.map((mode) => `<td><strong>${N.money(data.totals.by_mode[mode] || 0, data.currency)}</strong></td>`).join("")}<td><strong>${N.money(data.totals.total, data.currency)}</strong></td>`;
			return `<div class="alert alert-info">${N.esc(__("Amount to collect"))}: <strong>${N.money(data.summary.amount_to_collect, data.currency)}</strong> · ${N.esc(__("Amount received"))}: <strong>${N.money(data.summary.amount_received, data.currency)}</strong></div>${table(["Person", "Role", ...modes, "Total"], rows, footer)}`;
		}
		if (key === "status") {
			const counts = Object.entries(data.counts || {}).map(([status, count]) => `<tr><td>${N.status_pill(status)}</td><td>${N.esc(count)}</td></tr>`);
			const overdue = (data.overdue || []).map((row) => `<tr data-work-order="${N.esc(row.work_order)}"><td><strong>${N.esc(row.work_order)}</strong></td><td>${N.esc(row.customer)}</td><td>${N.esc(N.date_label(row.scheduled_date))}</td><td>${N.status_pill(row.status)}</td><td>${N.esc(row.team || "-")}</td><td>${N.esc(row.days_overdue)}</td></tr>`);
			return `${table(["Status", "Count"], counts, `<td><strong>${N.esc(__("Total"))}</strong></td><td><strong>${N.esc(data.total)}</strong></td>`)}<h3 style="margin-top:24px">${N.esc(__("Overdue work orders"))}</h3>${table(["Work Order", "Customer", "Scheduled Date", "Status", "Team", "Days overdue"], overdue)}`;
		}
		if (key === "revenue") {
			const rows = (data.by_customer || []).map((row) => `<tr><td>${N.esc(row.customer)}</td><td>${N.money(row.invoiced, data.currency)}</td><td>${N.money(row.collected, data.currency)}</td><td>${N.money(row.outstanding, data.currency)}</td></tr>`);
			return table(["Customer", "Invoiced", "Collected", "Outstanding"], rows, `<td><strong>${N.esc(__("Total"))}</strong></td><td><strong>${N.money(data.totals.invoiced, data.currency)}</strong></td><td><strong>${N.money(data.totals.collected, data.currency)}</strong></td><td><strong>${N.money(data.totals.outstanding, data.currency)}</strong></td>`);
		}
		if (key === "performance") {
			const rows = (data.rows || []).map((row) => `<tr><td><strong>${N.esc(row.employee_label || row.employee_name)}</strong></td><td>${N.esc(role_label(row))}</td><td>${N.esc(row.completed)}</td><td>${row.on_time_rate == null ? "-" : `${N.esc(row.on_time_rate)}%`}</td><td>${row.avg_completion_days == null ? "-" : N.esc(row.avg_completion_days)}</td></tr>`);
			return table(["Person", "Role", "Completed", "On-time rate", "Average completion days"], rows);
		}
		if (key === "services") {
			const rows = (data.rows || []).map((row) => `<tr><td>${N.esc(row.service_item)}</td><td>${N.esc(row.count)}</td><td>${N.esc(row.qty)}</td><td>${N.money(row.total_amount, data.currency)}</td><td>${N.esc(row.approved)}</td><td>${row.approval_rate == null ? "-" : `${N.esc(row.approval_rate)}%`}</td></tr>`);
			return table(["Service", "Count", "Quantity", "Total amount", "Approved", "Approval rate"], rows, `<td><strong>${N.esc(__("Total"))}</strong></td><td><strong>${N.esc(data.totals.count)}</strong></td><td></td><td><strong>${N.money(data.totals.total_amount, data.currency)}</strong></td><td></td><td></td>`);
		}
		return N.error_html();
	}


	function action_badge(action) {
		const classes = {
			"Work Order Opened": "inst-status-open",
			"Team Assigned": "inst-status-assigned",
			"Work Started": "inst-status-in-progress",
			"Collection Recorded": "inst-status-closed",
			"Collection Updated": "inst-status-done",
			"Collection Removed": "inst-status-cancelled",
			"Work Finished": "inst-status-done",
			"Work Returned": "inst-status-in-progress",
			"Work Approved": "inst-status-closed",
			"Invoice Draft Created": "inst-status-assigned",
			"Work Order Closed": "inst-status-closed",
			"Closed Without Invoice": "inst-status-closed",
			"Work Order Cancelled": "inst-status-cancelled",
			"Work Order Reopened": "inst-status-open",
			"Work Order Rescheduled": "inst-status-assigned",
			"Status Changed": "",
		};
		return `<span class="inst-status ${classes[action] || ""}">${N.esc(__(action || ""))}</span>`;
	}

	async function render_activity() {
		const today = frappe.datetime.get_today();
		const month_start = `${today.slice(0, 8)}01`;
		let start = 0;
		const page_size = 100;
		root.html(`${header("Activity Log", "Who did what, and when - view only", true)}
			<div class="inst-toolbar">
				<div class="inst-filter"><label>${N.esc(__("From"))}</label><input class="form-control" type="date" data-from value="${month_start}" aria-label="${N.esc(__("From"))}"></div>
				<div class="inst-filter"><label>${N.esc(__("To"))}</label><input class="form-control" type="date" data-to value="${today}" aria-label="${N.esc(__("To"))}"></div>
				<div class="inst-filter"><label>${N.esc(__("Work Order"))}</label><input class="form-control" type="text" data-work-order placeholder="WO-" aria-label="${N.esc(__("Work Order"))}"></div>
				<div class="inst-filter"><label>${N.esc(__("Who"))}</label><select class="form-control" data-user aria-label="${N.esc(__("Who"))}"><option value="">${N.esc(__("All users"))}</option></select></div>
				<div class="inst-filter"><label>${N.esc(__("Action"))}</label><select class="form-control" data-action aria-label="${N.esc(__("Action"))}"><option value="">${N.esc(__("All actions"))}</option></select></div>
				<button type="button" class="btn btn-primary" data-show>${N.esc(__("Show"))}</button>
			</div><div data-body></div><div data-more style="margin-top:12px"></div>`);
		bind_header();
		async function load(append) {
			if (!append) { start = 0; root.find("[data-body]").html(`<div class="inst-loading">${N.esc(__("Loading..."))}</div>`); }
			try {
				const response = await frappe.call({
					method: "installations.installations.api.activity_log.get_activity_log_report",
					args: {
						from_date: root.find("[data-from]").val() || null,
						to_date: root.find("[data-to]").val() || null,
						work_order: root.find("[data-work-order]").val() || null,
						user: root.find("[data-user]").val() || null,
						action: root.find("[data-action]").val() || null,
						start: start,
						limit: page_size,
					},
				});
				const data = response.message || { rows: [], total: 0, actions: [], users: [] };
				const user_select = root.find("[data-user]");
				const chosen_user = user_select.val();
				user_select.html(`<option value="">${N.esc(__("All users"))}</option>` + (data.users || []).map((row) => `<option value="${N.esc(row.actor)}">${N.esc(row.actor_name || row.actor)}</option>`).join(""));
				user_select.val(chosen_user || "");
				const action_select = root.find("[data-action]");
				const chosen_action = action_select.val();
				action_select.html(`<option value="">${N.esc(__("All actions"))}</option>` + (data.actions || []).map((action) => `<option value="${N.esc(action)}">${N.esc(__(action))}</option>`).join(""));
				action_select.val(chosen_action || "");
				const rows = (data.rows || []).map((row) => `<tr data-work-order="${N.esc(row.work_order)}"><td style="white-space:nowrap">${N.esc(String(row.event_time || "").slice(0, 16))}</td><td><strong>${N.esc(row.work_order)}</strong></td><td>${N.esc(row.customer || "-")}</td><td>${action_badge(row.action)}</td><td>${N.esc(row.actor_type === "System" ? __("System") : (row.actor_name || row.actor || "-"))}</td><td>${N.esc(row.details || "")}${row.source === "History reconstruction" ? ` <span class="text-muted small">(${N.esc(__("History reconstruction"))})</span>` : ""}</td></tr>`);
				if (append && rows.length) {
					root.find("[data-body] tbody").append(rows.join(""));
				} else if (!append) {
					root.find("[data-body]").html(table(["Time", "Work Order", "Customer", "Action", "Who", "Details"], rows));
				}
				start += (data.rows || []).length;
				root.find("[data-more]").html(start < data.total ? `<button type="button" class="btn btn-default" data-load-more>${N.esc(__("Load more"))} (${N.esc(start)} / ${N.esc(data.total)})</button>` : "");
				root.find("[data-load-more]").on("click", () => load(true));
				root.find("tr[data-work-order]").off("click").on("click", function () { N.open_work_order($(this).attr("data-work-order")); });
			} catch (e) {
				root.find("[data-body]").html(N.error_html(__("Only installation managers can view these reports.")));
			}
		}
		root.find("[data-show]").on("click", () => load(false));
		load(false);
	}

	async function render_report(key) {
		const report = reports[key];
		const today = frappe.datetime.get_today();
		const month_start = `${today.slice(0, 8)}01`;
		root.html(`${header(report.title, "Finished orders only, filtered by scheduled date", true)}
			<div class="inst-toolbar">
				<div class="inst-filter"><label>${N.esc(__("From"))}</label><input class="form-control" type="date" data-from value="${month_start}" lang="${N.esc(frappe.boot.lang || "en")}" aria-label="${N.esc(__("From"))}"></div>
				<div class="inst-filter"><label>${N.esc(__("To"))}</label><input class="form-control" type="date" data-to value="${today}" lang="${N.esc(frappe.boot.lang || "en")}" aria-label="${N.esc(__("To"))}"></div>
				<button type="button" class="btn btn-primary" data-show>${N.esc(__("Show"))}</button>
			</div><div data-body></div>`);
		bind_header();
		async function load() {
			root.find("[data-body]").html(`<div class="inst-loading">${N.esc(__("Loading..."))}</div>`);
			try {
				const response = await frappe.call({
					method: `${N.api}.${report.method}`,
					args: { from_date: root.find("[data-from]").val() || null, to_date: root.find("[data-to]").val() || null },
				});
				root.find("[data-body]").html(report_table(key, response.message || {}));
				root.find("tr[data-work-order]").on("click", function () { N.open_work_order($(this).attr("data-work-order")); });
			} catch (e) {
				root.find("[data-body]").html(N.error_html(__("Could not load this report.")));
			}
		}
		root.find("[data-show]").on("click", load);
		load();
	}

	function render_current() {
		const key = slug();
		if (key === "activity") render_activity();
		else if (key) render_report(key);
		else render_hub();
	}
	window.__inst_native_reports_render = render_current;
	render_current();
}
