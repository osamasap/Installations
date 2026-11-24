// Installation Work Order list: filter by team member name.
//
// A "Team Member" picker sits in the list toolbar. The Link shows the
// member's NAME (Installation Team Member has title_field=member_name).
// Picking one filters the list to Work Orders whose team contains that
// member; clearing it removes the filter again.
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
				listview.filter_area.remove("team_member");
				if (value) {
					listview.filter_area.add(
						"Installation Work Order Team",
						"team_member",
						"=",
						value
					);
				}
			},
		});
	},
};
