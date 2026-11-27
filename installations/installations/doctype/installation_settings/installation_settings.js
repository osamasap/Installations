frappe.ui.form.on("Installation Settings", {
        refresh(frm) {
                // Update Maps: re-download the offline map tiles for the
                // selected Map Coverage in the background. Only tiles that
                // are not already on disk are fetched, so expanding the
                // coverage only downloads the new part.
                frm.add_custom_button(__("Update Maps"), () => {
                        frappe.call({
                                method: "installations.installations.api.map_tiles.update_map_tiles",
                                callback(r) {
                                        if (r.message) frappe.msgprint(r.message);
                                        frm.reload_doc();
                                },
                        });
                });
        },
        setup(frm) {
                for (const [field, root_type] of Object.entries({
                        service_income_account: "Income",
                        parts_expense_account: "Expense",
                        labor_expense_account: "Expense",
                        commission_expense_account: "Expense",
                        transport_expense_account: "Expense",
                        other_expense_account: "Expense",
                })) {
                        frm.set_query(field, () => ({ filters: {
                                company: frm.doc.company || "",
                                root_type, is_group: 0, disabled: 0,
                        } }));
                }
                frm.set_query("installation_cost_center", () => ({ filters: {
                        company: frm.doc.company || "", is_group: 0, disabled: 0,
                } }));
                for (const field of ["installation_cash_account", "main_cash_account"]) {
                        frm.set_query(field, () => ({ filters: {
                                company: frm.doc.company || "", account_type: "Cash", is_group: 0, disabled: 0,
                        } }));
                }
                for (const field of ["source_warehouse", "custody_warehouse"]) {
                        frm.set_query(field, () => ({ filters: { is_group: 0, disabled: 0 } }));
                }
        },
});
