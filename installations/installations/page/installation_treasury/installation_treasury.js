// Installation Treasury Desk page: rendered exactly like the Installations
// workspace — a .widget-group with a 3-column grid of .widget
// links-widget-box groups, each a bold heading with plain link rows
// (no bullets, no descriptions). Every link opens the native Frappe
// form, list or report with its own filters. Roles are unchanged
// (see installation_treasury.json). Treasury actions (funding the
// installation treasury, preparing a disbursement permit) are plain
// link rows inside their group (an action, not a navigation), same
// as before. No person's name is ever shown on a treasury movement
// in this page — the disbursement permit is a single general link
// with nothing next to it; picking the requests happens inside the
// permit form. Filtering by person lives in the reports.
frappe.pages["installation-treasury"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Treasury"),
		single_column: true,
	});
	const body = $('<div class="installation-treasury-page">').appendTo(page.main);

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
		.installation-treasury-page{padding:24px 32px 40px}
		@media(min-width:769px){.installation-treasury-page .widget-group .grid-col-3{grid-template-columns:repeat(3,minmax(0,1fr));align-items:start}}
		@media(max-width:768px){.installation-treasury-page{padding:16px 16px 24px}}
	`).appendTo(page.main);

	const money = (amount) => format_currency(amount || 0);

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
			route: frappe.utils.generate_route({ type: "DocType", name: doctype, doc_view: "List" }),
			on_click: () => {
				// Always reset route_options: a previous filtered click
				// would otherwise leak its filters into this list.
				frappe.route_options = filters || {};
				frappe.set_route("List", doctype);
			},
		};
	}

	async function load() {
		body.empty().append($("<p>").addClass("text-muted").text(__("Loading treasury balances…")));
		const response = await frappe.call({
			method: "installations.installations.api.installation_treasury.get_treasury",
		});
		const data = response.message || {};
		body.empty();

		const groups = [
			{
				title: "Treasury Reports",
				links: [
					report_link("Account Settlement", "Account Settlement"),
					report_link("Treasury Movement", "Treasury Movement"),
					report_link("Revenues and Expenses", "Revenues and Expenses"),
				],
			},
			{
				title: "Field Receipts",
				links: [
					list_link("All Field Receipts", "Installation Field Receipt"),
					list_link("Draft Field Receipts", "Installation Field Receipt", { docstatus: ["=", 0] }),
					// Cash awaiting deposit is shown per collector in the
					// Account Settlement report.
					report_link("Cash Awaiting Deposit", "Account Settlement"),
				],
			},
			{
				title: "Settlement and Deposit",
				links: [
					// Expense requests live here (not on the sidebar):
					// the manager reviews/approves them, then pays the
					// approved ones through the Disbursement Permit.
					list_link("Expense Requests", "Installation Expense Request"),
					list_link("Journal Entry", "Journal Entry"),
					list_link("Payment Entry", "Payment Entry"),
				],
			},
		];

		if (data.can_prepare) {
			// Funding transfer is a Separate-mode action only (Osama,
			// 2026-11-27): in Linked mode the disbursement comes
			// straight from the main treasury, so there is no
			// installation treasury to fund. The link is hidden when
			// the mode is Linked.
			if (!data.linked) {
			// Funding transfer: a company-level action (no collector
			// name — a person's name is never shown on a treasury
			// movement in this page; filtering by person lives in
			// the reports). Prompts for the amount, prepares a draft
			// Contra Entry (main treasury -> installation treasury)
			// and opens it in the standard Journal Entry form.
			groups[2].links.push({
				label: __("Fund Installation Treasury"),
				on_click: () => {
					frappe.prompt(
						{
							label: __("Amount"),
							fieldname: "amount",
							fieldtype: "Currency",
							reqd: 1,
						},
						(values) => {
							frappe
								.call({
									type: "POST",
									method: "installations.installations.api.installation_treasury.prepare_funding_transfer",
									args: { amount: values.amount },
								})
								.then((result) => {
									if (result.message) frappe.set_route("Form", "Journal Entry", result.message);
								})
								.catch(() => {
									frappe.msgprint(__("Could not prepare the funding transfer. Check the cash account settings."));
								});
						},
						__("Fund Installation Treasury"),
						__("Prepare")
					);
				},
			});
			}
			// A single general disbursement permit: nothing next to the label.
			// It opens a new permit form where the treasurer picks one or
			// more approved expense requests, saves, then submits (posts);
			// submitting creates the Journal Entries automatically.
			groups[2].links.push({
				label: __("Disbursement Permit"),
				on_click: () => {
					frappe.new_doc("Installation Disbursement Permit");
				},
			});
		}

		// Current treasury balance (no person names). In Linked mode
		// (Osama, 2026-11-27) the installation treasury is only a
		// custody/transit account, so its balance is hidden and only
		// the main treasury shows. In Separate mode both show, so
		// Accounts can see at a glance when the installation
		// treasury needs funding from the main treasury.
		if (data.main_balance !== undefined || (!data.linked && data.installation_balance !== undefined)) {
			$("<p>")
				.addClass("text-muted")
				.text(
					data.linked
						? `${__("Main Treasury")}: ${money(data.main_balance)}`
						: `${__("Installation Treasury")}: ${money(data.installation_balance)} · ${__("Main Treasury")}: ${money(data.main_balance)}`
				)
				.appendTo(body);
		}

		widget_group(groups).appendTo(body);
	}

	load();
};
