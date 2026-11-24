frappe.pages["installation-reports"].on_page_load = function (wrapper) {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Installation Reports"), single_column: true });
        $("<iframe>", { src: "/installations/reports", title: __("Installation Reports") })
                .css({ width: "100%", height: "calc(100dvh - 130px)", minHeight: "480px", border: 0, display: "block" })
                .appendTo(page.main);
};
