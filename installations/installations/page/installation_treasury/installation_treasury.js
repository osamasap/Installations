// Installation Treasury Desk page: native Frappe page (no iframe).
// Same data as the phone www page (/installations/treasury): cash
// per collector, receipt details, and the treasury deposit action
// for Accounts. Roles are unchanged (see installation_treasury.json).
frappe.pages["installation-treasury"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Treasury"),
		single_column: true,
	});
	const body = $('<div class="installation-treasury-page">').appendTo(page.main);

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

	const filters = {};
	filters.collector = page.add_field({
		fieldtype: "Link", options: "Installation Team Member",
		label: __("Collector"), fieldname: "collector",
		change: () => load(),
	});
	filters.from_date = page.add_field({
		fieldtype: "Date", label: __("From Date"), fieldname: "from_date",
		change: () => load(),
	});
	filters.to_date = page.add_field({
		fieldtype: "Date", label: __("To Date"), fieldname: "to_date",
		change: () => load(),
	});

	const money = (amount) => format_currency(amount || 0);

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

	function receipt_link(name) {
		const link = $("<a>").text(name);
		link.on("click", (e) => {
			e.preventDefault();
			frappe.set_route("Form", "Installation Field Receipt", name);
		});
		return link;
	}

	function work_order_link(name) {
		const link = $("<a>").text(name);
		link.on("click", (e) => {
			e.preventDefault();
			frappe.set_route("Form", "Installation Work Order", name);
		});
		return link;
	}

	async function load() {
		const collector = filters.collector.get_value();
		const from_date = filters.from_date.get_value();
		const to_date = filters.to_date.get_value();
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading treasury balances…")));
		const response = await frappe.call({
			method: "installations.installations.api.installation_treasury.get_treasury",
		});
		const data = response.message || {};
		body.empty();
		render_shortcuts();

		body.append($("<p>").addClass("text-muted").text(
			__("Cash awaiting posting is shown separately. Only posted custody balances are ready for treasury deposit.")));

		// Links to the three treasury reports, same as the phone page.
		section(__("Treasury Reports"));
		const reports = $("<ul>");
		[
			["Account Settlement", "Per collector: collected, settled into custody, deposited to main cash, outstanding and not yet deposited."],
			["Treasury Movement", "Chronological cash movements in the custody and main cash accounts, with running balance."],
			["Revenues and Expenses", "Collections vs expenses per work order and collector."],
		].forEach(([report, description]) => {
			const item = $("<li>").appendTo(reports);
			const link = $("<a>").text(__(report));
			link.on("click", (e) => {
				e.preventDefault();
				frappe.set_route("query-report", report);
			});
			item.append(link).append(" — " + __(description));
		});
		body.append(reports);

		const groups = (data.collectors || []).filter((group) => {
			if (collector && group.collector !== collector) return false;
			if (!from_date && !to_date) return true;
			return (group.receipts || []).some((receipt) =>
				(!from_date || receipt.date >= from_date) && (!to_date || receipt.date <= to_date));
		});
		if (!groups.length) {
			body.append($("<p>").addClass("text-muted").text(__("No cash collections available.")));
			return;
		}
		section(__("Per-Collector Summary"));
		groups.forEach((group) => {
			const receipts = (group.receipts || []).filter((receipt) =>
				(!from_date || receipt.date >= from_date) && (!to_date || receipt.date <= to_date));
			body.append($("<h4>").addClass("mt-4 mb-1").text(group.name));
			if (group.company) body.append($("<p>").addClass("text-muted").text(group.company));
			body.append(table(
				["Cash Recorded With Collector", "Cash Awaiting Posting", "Cash Due to Main Treasury", "Deposited to Main Treasury", "Previous Settlements"],
				[[money(group.pending + group.due), money(group.pending), money(group.due), money(group.deposited), money(group.previous)]],
			));
			if (data.can_prepare) {
				Object.entries(group.batches || {}).forEach(([custody, total]) => {
					const button = $("<button>", { type: "button", text: `${__("Prepare Treasury Deposit")} · ${money(total)}` })
						.addClass("btn btn-primary btn-sm mt-2");
					button.on("click", async () => {
						button.prop("disabled", true);
						try {
							const result = await frappe.call({
								type: "POST",
								method: "installations.installations.api.installation_treasury.prepare_deposit",
								args: { collector: group.collector, company: group.company, custody },
							});
							if (result.message) frappe.set_route("Form", "Journal Entry", result.message);
						} catch (e) {
							frappe.msgprint(__("Could not prepare the treasury deposit. Check the cash account settings."));
						} finally {
							button.prop("disabled", false);
						}
					});
					body.append(button);
				});
			}
			if (!receipts.length) {
				body.append($("<p>").addClass("text-muted mt-2").text(__("No receipts in this view.")));
				return;
			}
			body.append($("<h5>").addClass("mt-3 mb-1").text(__("Cash Receipt Details")));
			body.append(table(
				["Installation Field Receipt", "Receipt Date", "Work Order", "Amount", "Status"],
				receipts.map((receipt) => [
					receipt_link(receipt.name), receipt.date,
					work_order_link(receipt.work_order), money(receipt.amount),
					__(receipt.state),
				]),
			));
		});
	}

	load();
};
