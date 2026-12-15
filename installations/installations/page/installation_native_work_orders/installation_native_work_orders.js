frappe.pages["installation-native-work-orders"].on_page_show = function () {
	if (window.__inst_work_orders_reload) window.__inst_work_orders_reload();
};

frappe.pages["installation-native-work-orders"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Work Orders"),
		single_column: true,
	});
	frappe.require(
		[
			"/assets/installations/css/native_screens.css",
			"/assets/installations/js/native_screens.js",
		],
		() => render(page)
	);
};

function render(page) {
	const N = window.InstallationsNative;
	const root = $('<div class="inst-native"></div>').appendTo(page.main);
	const state = { rows: [], total: 0, employees: [], context: null, loading: false, names: null };
	let timer = null;

	root.html(`
		<div class="inst-native-head">
			<div>
				<h2 class="inst-native-title">${N.esc(__("Work Orders"))}</h2>
				<div class="inst-native-subtitle" data-subtitle></div>
			</div>
			<div class="inst-native-actions" data-actions></div>
		</div>
		<div class="inst-filters">
			<div class="inst-filter"><label>${N.esc(__("Search by work order or customer"))}</label><input class="form-control" data-filter="search" type="search"></div>
			<div class="inst-filter"><label>${N.esc(__("Status"))}</label><select class="form-control" data-filter="status"><option value="">${N.esc(__("All"))}</option>${["Open", "Assigned", "In Progress", "Done - Pending Approval", "Closed", "Cancelled"].map((status) => `<option value="${N.esc(status)}">${N.esc(__(status))}</option>`).join("")}</select></div>
			<div class="inst-filter"><label>${N.esc(__("Employee"))}</label><select class="form-control" data-filter="employee"><option value="">${N.esc(__("All employees"))}</option></select></div>
			<div class="inst-filter"><label>${N.esc(__("From date"))}</label><input class="form-control" data-filter="from_date" type="date" lang="${N.esc(frappe.boot.lang || "en")}" aria-label="${N.esc(__("From date"))}"></div>
			<div class="inst-filter"><label>${N.esc(__("To date"))}</label><input class="form-control" data-filter="to_date" type="date" lang="${N.esc(frappe.boot.lang || "en")}" aria-label="${N.esc(__("To date"))}"></div>
			<button type="button" class="btn btn-default" data-clear>${N.esc(__("Clear filters"))}</button>
		</div>
		<div data-body><div class="inst-loading">${N.esc(__("Loading..."))}</div></div>
		<div class="inst-footer"><span data-showing></span><button type="button" class="btn btn-default" data-more style="display:none">${N.esc(__("Load more"))}</button></div>
	`);

	function url_names() {
		try {
			return new URLSearchParams(window.location.search).get("names") || null;
		} catch (e) {
			return null;
		}
	}

	function filters() {
		const values = {};
		root.find("[data-filter]").each(function () {
			values[$(this).attr("data-filter")] = $(this).val() || null;
		});
		// ?names=WO-1,WO-2 arrives from the Schedule unlocated chip
		// and from redirected legacy list links; it filters the
		// native list to exactly those orders until filters clear.
		values.names = state.names || null;
		return values;
	}

	function render_actions() {
		const actions = root.find("[data-actions]").empty();
		// No bell or custody amount here: the single notification
		// bell lives at the top next to Logout (tech_lockdown.js)
		// with the custody amount beside it.
		if (state.context && state.context.can_create_work_order) {
			$('<button type="button" class="btn btn-default"></button>')
				.text(__("From Sales Order"))
				.on("click", () => N.create_from_sales_order())
				.appendTo(actions);
			$('<button type="button" class="btn btn-primary"></button>')
				.text(__("New Work Order"))
				.on("click", () => frappe.new_doc("Installation Work Order"))
				.appendTo(actions);
		}
	}

	function render_employees() {
		const select = root.find('[data-filter="employee"]');
		// Pure field staff see only their assigned orders and no
		// employee directory/filter.
		select.closest(".inst-filter").toggle(!(state.context && state.context.is_pure_technician));
		const current = select.val();
		select.empty().append(`<option value="">${N.esc(__("All employees"))}</option>`);
		state.employees.forEach((employee) => {
			select.append(`<option value="${N.esc(employee.name)}">${N.esc(employee.employee_label || employee.employee_name || employee.name)}</option>`);
		});
		select.val(current || "");
	}

	function render_rows() {
		root.find("[data-subtitle]").text(__("{0} work orders", [state.total]));
		root.find("[data-showing]").text(__("Showing {0} of {1}", [state.rows.length, state.total]));
		root.find("[data-more]").toggle(state.rows.length < state.total);
		if (state.context && state.context.setup_required) {
			root.find("[data-body]").html(`<div class="inst-empty">${N.esc(__("Your user is not linked to an employee. Ask an administrator to complete the setup."))}</div>`);
			return;
		}
		if (!state.rows.length) {
			root.find("[data-body]").html(`<div class="inst-empty">${N.esc(__("No work orders found."))}</div>`);
			return;
		}
		root.find("[data-body]").html(`
			<div class="inst-table-wrap"><table class="table table-hover">
				<thead><tr>
					<th>${N.esc(__("Work Order"))}</th><th>${N.esc(__("Status"))}</th><th>${N.esc(__("Customer"))}</th>
					<th>${N.esc(__("Service Item"))}</th><th>${N.esc(__("Scheduled Date"))}</th><th>${N.esc(__("Job Type"))}</th><th>${N.esc(__("Map Location"))}</th><th>${N.esc(__("Team"))}</th>
				</tr></thead>
				<tbody>${state.rows.map((row) => `
					<tr data-work-order="${N.esc(row.name)}" class="${row.has_location ? "inst-row-located" : "inst-row-unlocated"}">
						<td><strong>${N.esc(row.name)}</strong></td>
						<td>${N.status_pill(row.status)}</td>
						<td>${N.esc(row.customer || "-")}</td>
						<td>${N.esc(row.service_item_display || "-")}</td>
						<td>${N.esc(N.date_label(row.scheduled_date))}</td>
						<td>${N.esc(row.installation_job_type ? __(row.installation_job_type) : "-")}</td>
						<td class="inst-location-cell">${row.has_location && row.location_url
							? `<a class="inst-location-pin" href="${N.esc(row.location_url)}" target="_blank" rel="noopener" data-location-link title="${N.esc(__("Open location"))}" aria-label="${N.esc(__("Open location"))}"><svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true"><path d="M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z"/></svg></a>`
							: `<span class="inst-location-missing" title="${N.esc(__("No location"))}" aria-label="${N.esc(__("No location"))}">✕</span>`}</td>
						<td>${N.esc(row.team || "-")}</td>
					</tr>`).join("")}</tbody>
			</table></div>`);
		root.find("tr[data-work-order]").on("click", function () {
			N.open_work_order($(this).attr("data-work-order"));
		});
		// Pin opens the external map only; it must not also open
		// the work order row (technician/driver lockdown).
		root.find("[data-location-link]").on("click", (event) => event.stopPropagation());
	}

	async function load(reset, silent) {
		if (state.loading) return;
		state.loading = true;
		const scroll_y = window.scrollY;
		if (reset && !silent) root.find("[data-body]").html(`<div class="inst-loading">${N.esc(__("Loading..."))}</div>`);
		try {
			const response = await frappe.call({
				method: `${N.api}.get_work_orders_list`,
				args: { ...filters(), limit_start: reset ? 0 : state.rows.length, limit: 20 },
			});
			const data = response.message || {};
			state.rows = reset ? data.rows || [] : state.rows.concat(data.rows || []);
			state.total = data.total || 0;
			state.employees = data.employees || [];
			state.context = data.context || null;
			render_actions();
			render_employees();
			render_rows();
			if (silent) window.scrollTo(0, scroll_y);
		} catch (e) {
			root.find("[data-body]").html(N.error_html(__("Could not load work orders.")));
		} finally {
			state.loading = false;
		}
	}

	root.find("[data-filter]").on("input change", () => {
		clearTimeout(timer);
		timer = setTimeout(() => load(true), 300);
	});
	root.find("[data-clear]").on("click", () => {
		root.find("[data-filter]").val("");
		state.names = null;
		if (window.history && window.history.replaceState) {
			window.history.replaceState(null, "", window.location.pathname);
		}
		load(true);
	});
	window.__inst_work_orders_reload = () => {
		state.names = url_names();
		load(true);
	};
	state.names = url_names();
	root.find("[data-more]").on("click", () => load(false));
	// Realtime auto-refresh, same event as the schedule.
	let refresh_timer = null;
	let refresh_pending = false;
	setInterval(() => {
		if (refresh_pending && root.is(":visible")) {
			refresh_pending = false;
			load(true, true);
		}
	}, 1000);
	(function subscribe() {
		if (!window.frappe || !frappe.realtime || !frappe.realtime.socket) {
			setTimeout(subscribe, 1000);
			return;
		}
		frappe.realtime.on("installations_work_order_changed", () => {
			if (!root.is(":visible")) { refresh_pending = true; return; }
			clearTimeout(refresh_timer);
			refresh_timer = setTimeout(() => load(true, true), 800);
		});
	})();
	setInterval(() => {
		if (root.is(":visible") && !document.querySelector(".modal.show")) load(true, true);
	}, 30000);
	load(true);
}
