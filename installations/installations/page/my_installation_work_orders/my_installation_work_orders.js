// My Installation Work Orders Desk page: redirects to the native
// Installation Work Order list — same shape, filters and design as
// opening "Installation Work Order" from the sidebar. The list is
// row-scoped by permission_query_conditions
// (installations.installations.api.schedule_access.order_query): a
// manager sees every Work Order, a team member sees only the Work
// Orders they are on the team of, anyone else sees none. The
// sidebar/workspace links keep pointing at this page; the redirect
// lands on the native list. Writing work done, materials and photos
// stays on the phone page (/installations/my-work-orders).
frappe.pages["my-installation-work-orders"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("My Installation Work Orders"),
		single_column: true,
	});
	$("<p>").addClass("text-muted").text(__("Loading work orders…")).appendTo(page.main);
	const redirect = () => frappe.set_route("List", "Installation Work Order");
	redirect();
	// Fallback: if the first call is swallowed while the router is still
	// processing this page's own navigation (seen as a stuck loading note
	// on a slower browser), retry once the page is shown.
	setTimeout(redirect, 500);
};
