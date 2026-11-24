frappe.pages["my-installation-work-orders"].on_page_load = function (wrapper) {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("My Installation Work Orders"), single_column: true });
        $("<iframe>", {
                src: "/installations/my-work-orders",
                title: __("My Installation Work Orders"),
        }).css({
                width: "100%",
                height: "calc(100dvh - 130px)",
                minHeight: "480px",
                border: 0,
                display: "block",
        }).appendTo(page.main);
};
