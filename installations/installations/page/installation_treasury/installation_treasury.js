frappe.pages["installation-treasury"].on_page_load = function (wrapper) {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Installation Treasury"), single_column: true });
        $("<iframe>", { src: "/installations/treasury", title: __("Installation Treasury") })
                .css({ width: "100%", height: "calc(100dvh - 130px)", minHeight: "480px", border: 0, display: "block" })
                .appendTo(page.main);
};
