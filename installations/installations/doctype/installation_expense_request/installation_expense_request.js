frappe.ui.form.on("Installation Expense Request", {
        onload(frm) {
                if (!frm.is_new()) return;
                frappe.call("installations.installations.api.expense_requests.requester_options").then(({ message }) => {
                        if (!Array.isArray(message)) return;
                        frm.set_query("team_member", () => ({ filters: { name: ["in", message] } }));
                        if (message.length === 1 && !frm.doc.team_member) frm.set_value("team_member", message[0]);
                });
        },
        refresh(frm) {
                if (frm.is_new()) return;
                const supervisor = frappe.user.has_role("System Manager") || frappe.user.has_role("Installation Manager");
                const finance = ["System Manager", "Accounts Manager", "Accounts User"].some(role => frappe.user.has_role(role));
                if (frm.doc.status === "Pending Approval" && supervisor) {
                        frm.add_custom_button(__("Approve Expense"), () => review_expense(frm, "Approved"));
                        frm.add_custom_button(__("Reject Expense"), () => review_expense(frm, "Rejected"));
                }
                if (frm.doc.status === "Approved" && finance && frappe.model.can_create("Journal Entry")) {
                        frm.add_custom_button(__("Prepare Cash Disbursement"), () => {
                                frappe.model.open_mapped_doc({
                                        method: "installations.installations.api.expense_requests.make_disbursement",
                                        frm,
                                });
                        });
                }
                if (frm.doc.status !== "Pending Approval") frm.disable_save();
        },
});

function review_expense(frm, decision) {
        frappe.prompt({ fieldname: "notes", label: __("Review Notes"), fieldtype: "Small Text" }, (values) => {
                frappe.call({
                        method: "installations.installations.api.expense_requests.review",
                        type: "POST",
                        args: { request_name: frm.doc.name, decision, notes: values.notes },
                        callback: () => frm.reload_doc(),
                });
        }, __(decision === "Approved" ? "Approve Expense" : "Reject Expense"));
}
