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
frappe.listview_settings["Installation Work Order"] = {
	onload: function (listview) {
		// The sidebar link must open the list WITHOUT a filter (Osama,
		// 2026-11-27: it kept opening filtered on customer Gereral
		// Customer2). The link itself is clean (no URL, no saved List
		// Filter) — the filter was restored from the browser's stored
		// list state. Drop any customer filter on load so the list
		// always opens unfiltered; the user can re-apply one by hand.
		listview.filter_area.remove("customer");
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
	},
};
