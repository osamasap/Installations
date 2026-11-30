// Installation Work Order list: filter by team member name.
//
// A "Team Member" picker sits in the list toolbar. The Link shows the
// member's NAME (Installation Team Member has title_field=member_name).
// Picking one filters the list to Work Orders whose team contains that
// member in any of the three columns (Technician, Driver or Assistant);
// clearing it removes the filter again.
//
// The team is one or more rows with three Link columns, so the filter
// cannot be a single child-table field filter (that would only match one
// column). Instead the picker asks the server for the matching Work Order
// names and filters the list by name.
//
// A technician/driver also sees a custody balance card at the top of
// the list: the total on the shared Default Technicians Custody Account
// (1117) for their Employee party — the money they hold until they
// deliver it as a total (Osama, 2026-11-30). Managers and accounts
// see no card.
function is_pure_technician() {
	if (!window.frappe || !frappe.session || !frappe.user) return false;
	const user = frappe.session.user;
	if (!user || user === "Guest" || user === "Administrator") return false;
	if (typeof frappe.user.has_role !== "function") return false;
	if (!frappe.user.has_role("Installation Technician")) return false;
	if (frappe.user.has_role("System Manager")) return false;
	if (frappe.user.has_role("Installation Manager")) return false;
	return true;
}

function show_technician_custody_card(listview) {
	if (!is_pure_technician()) return;
	frappe
		.call({
			method: "installations.installations.api.collection_payments.get_my_custody_balance",
		})
		.then(({ message }) => {
			if (!message || message.balance == null) return;
			const amount = Number(message.balance) || 0;
			const currency = message.currency || "EGP";
			// A plain number + "ج.م" — format_currency renders the EGP
			// symbol as "£" and the label came out mixed ("£ or ج.م").
			const formatted =
				amount.toLocaleString("en-US", {
					minimumFractionDigits: 2,
					maximumFractionDigits: 2,
				}) +
				" " +
				(currency === "EGP" ? "ج.م" : currency);
			const color = amount > 0 ? "#b54708" : "#18794e";
			const $card = $(`<div class="technician-custody-card" style="border:1px solid #d1d8dd;border-radius:10px;background:#fff;box-shadow:0 1px 3px rgba(16,24,40,.08);padding:14px 18px;margin-bottom:12px;max-width:480px">
				<div style="font-size:12px;color:#6c7680">${__("Total custody with you")}</div>
				<div style="font-size:22px;font-weight:700;color:${color}">${formatted}</div>
				<div style="font-size:12px;color:#6c7680">${__("Until it is delivered as a total")}</div>
			</div>`);
			// Drop a stale card first (the list re-renders on filter
			// changes), then put the card at the top of the list.
			listview.page.main.find(".technician-custody-card").remove();
			listview.page.main.prepend($card);
		});
}

frappe.listview_settings["Installation Work Order"] = {
	onload: function (listview) {
		listview.page.add_field({
			fieldtype: "Link",
			fieldname: "team_member",
			options: "Installation Team Member",
			label: __("Team Member"),
			onchange: function () {
				const value = this.get_value();
				// Drop any previous team-member filter, then apply the new one.
				listview.filter_area.remove("name");
				if (!value) return;
				frappe.call({
					method: "installations.installations.api.schedule_access.get_work_orders_for_member",
					args: { member: value },
				}).then(({ message }) => {
					const names = message || [];
					listview.filter_area.add(
						"Installation Work Order",
						"name",
						"in",
						names.length ? names : ["__no_such_work_order__"]
					);
				});
			},
		});
		show_technician_custody_card(listview);
	},
};
