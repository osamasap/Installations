frappe.pages["installation-calendar"].on_page_load = function (wrapper) {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Installation Calendar"), single_column: true });
        $("<iframe>", {
                src: "/installations/schedule?view=calendar",
                title: __("Installation Calendar"),
        }).css({
                width: "100%",
                height: "calc(100dvh - 130px)",
                minHeight: "480px",
                border: 0,
                display: "block",
        }).appendTo(page.main);
};
