frappe.pages["installation-warehouse"].on_page_load = function (wrapper) {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Installation Warehouse"), single_column: true });
        $("<iframe>", { src: "/installations/warehouse", title: __("Installation Warehouse") })
                .css({ width: "100%", height: "calc(100dvh - 130px)", minHeight: "480px", border: 0, display: "block" })
                .appendTo(page.main);
};
