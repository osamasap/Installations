// Installation Schedule Desk page: embeds the www schedule page
// (/installations/schedule — Map / Calendar / Grid / Team Timeline)
// so it can be opened from the Installations sidebar. Same scoping
// as the www page: managers see every Work Order, team members only
// the ones they are on the team of.
frappe.pages["installation-schedule"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Schedule"),
		single_column: true,
	});
	$('<iframe src="/installations/schedule" style="width:100%;height:calc(100dvh - 130px);min-height:420px;border:0;background:white"></iframe>').appendTo(page.main);
};
