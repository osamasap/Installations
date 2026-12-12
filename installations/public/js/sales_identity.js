// Auto-fill seller + branch from the logged-in user and carry the
// customer's mobiles onto Quotation / Sales Order. Server validate
// enforces the same identity values; this is only the UI side.
(function () {
	function fill_customer_mobiles(frm, customer) {
		if (!customer) {
			frm.set_value("custom_customer_mobile", "");
			frm.set_value("custom_customer_mobile_2", "");
			return;
		}
		frappe.call({
			method: "installations.installations.api.customer_mobile.get_customer_mobiles",
			args: { customer },
			callback(r) {
				const mobiles = r.message || {};
				// Sales Order shows one Customer Mobile directly above
				// Location: Mobile 1, falling back to Mobile 2. Quotation
				// keeps Mobile 1 in its first field as before.
				frm.set_value(
					"custom_customer_mobile",
					frm.doctype === "Sales Order"
						? mobiles.mobile_1 || mobiles.mobile_2 || ""
						: mobiles.mobile_1 || ""
				);
				frm.set_value("custom_customer_mobile_2", mobiles.mobile_2 || "");
				if (mobiles.primary_contact && !frm.doc.contact_person) {
					frm.set_value("contact_person", mobiles.primary_contact);
				}
				if (mobiles.mobile_1 && !frm.doc.contact_mobile) {
					frm.set_value("contact_mobile", mobiles.mobile_1);
				}
			},
		});
	}

	function fill_identity(frm) {
		frappe.call({
			method: "installations.installations.api.sales_access.get_my_sales_identity",
			callback(r) {
				const identity = r.message || {};
				if (!identity.sales_person) return;
				if (frm.is_new()) {
					if (!frm.doc.custom_seller) frm.set_value("custom_seller", identity.sales_person);
					if (!frm.doc.custom_branch && identity.branch) {
						frm.set_value("custom_branch", identity.branch);
					}
				}
				frm.set_df_property("custom_seller", "read_only", 1);
				frm.set_df_property("custom_branch", "read_only", 1);
			},
		});
	}

	frappe.ui.form.on("Quotation", {
		refresh(frm) {
			fill_identity(frm);
			if (frm.doc.party_type === "Customer" || frm.doc.quotation_to === "Customer") {
				fill_customer_mobiles(frm, frm.doc.party_name);
			}
		},
		party_name(frm) {
			if (frm.doc.quotation_to === "Customer") fill_customer_mobiles(frm, frm.doc.party_name);
		},
	});

	frappe.ui.form.on("Sales Order", {
		refresh(frm) {
			fill_identity(frm);
			fill_customer_mobiles(frm, frm.doc.customer);
		},
		customer(frm) {
			fill_customer_mobiles(frm, frm.doc.customer);
		},
	});
})();
