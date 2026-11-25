// Installation Treasury Desk page: workspace-style groups of simple links,
// treasury only (no shared shortcuts row). Every link opens the native
// Frappe form, list or report with its own filters. Roles are unchanged
// (see installation_treasury.json).
frappe.pages["installation-treasury"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Treasury"),
		single_column: true,
	});
	const body = $('<div class="installation-treasury-page">').appendTo(page.main);

	const money = (amount) => format_currency(amount || 0);

	function section(title) {
		return $("<h4>").addClass("mt-4 mb-2").text(title).appendTo(body);
	}

	function link_list(items) {
		const list = $("<ul>");
		items.forEach(([label, description, on_click]) => {
			const item = $("<li>").appendTo(list);
			const link = $("<a>").text(label);
			link.on("click", (e) => {
				e.preventDefault();
				on_click();
			});
			item.append(link);
			if (description) item.append(" — " + description);
		});
		body.append(list);
		return list;
	}

	function open_report(report) {
		return () => frappe.set_route("query-report", report);
	}

	function open_list(doctype, filters) {
		return () => frappe.set_route("List", doctype, filters);
	}

	async function load() {
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading treasury balances…")));
		const response = await frappe.call({
			method: "installations.installations.api.installation_treasury.get_treasury",
		});
		const data = response.message || {};
		body.empty();

		body.append($("<p>").addClass("text-muted").text(
			__("Cash awaiting posting is shown separately. Only posted custody balances are ready for treasury deposit.")));

		// Treasury reports, same as the phone page.
		section(__("Treasury Reports"));
		link_list([
			[__("Account Settlement"), __("Per collector: collected, settled into custody, deposited to main cash, outstanding and not yet deposited."), open_report("Account Settlement")],
			[__("Treasury Movement"), __("Chronological cash movements in the custody and main cash accounts, with running balance."), open_report("Treasury Movement")],
			[__("Revenues and Expenses"), __("Collections vs expenses per work order and collector."), open_report("Revenues and Expenses")],
		]);

		// Field receipts: native lists with their own filters.
		section(__("Field Receipts"));
		link_list([
			[__("All Field Receipts"), "", open_list("Installation Field Receipt")],
			[__("Draft Field Receipts"), __("Receipts not submitted yet."), open_list("Installation Field Receipt", { docstatus: ["=", 0] })],
			[__("Cash Awaiting Deposit"), __("Collected cash not yet deposited to the main treasury — see the Account Settlement report per collector."), open_report("Account Settlement")],
		]);

		// Settlement and deposit: native Journal Entry / Payment Entry lists,
		// plus one deposit button per collector batch (Accounts only).
		section(__("Settlement and Deposit"));
		link_list([
			[__("Journal Entry"), __("Treasury deposits and other journal entries."), open_list("Journal Entry")],
			[__("Payment Entry"), __("Payments from collectors into custody."), open_list("Payment Entry")],
		]);
		if (data.can_prepare) {
			(data.collectors || []).forEach((group) => {
				Object.entries(group.batches || {}).forEach(([custody, total]) => {
					const item = $("<li>");
					const button = $("<a>", { href: "#" }).text(`${__("Prepare Treasury Deposit")} · ${group.name} · ${money(total)}`);
					button.on("click", async (e) => {
						e.preventDefault();
						button.css("pointer-events", "none");
						try {
							const result = await frappe.call({
								type: "POST",
								method: "installations.installations.api.installation_treasury.prepare_deposit",
								args: { collector: group.collector, company: group.company, custody },
							});
							if (result.message) frappe.set_route("Form", "Journal Entry", result.message);
						} catch (err) {
							frappe.msgprint(__("Could not prepare the treasury deposit. Check the cash account settings."));
						} finally {
							button.css("pointer-events", "");
						}
					});
					item.append(button);
					body.find("ul").last().append(item);
				});
			});
		}
	}

	load();
};
