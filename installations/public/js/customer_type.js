// Customer type controls the selling price list. Commercial groups and
// both price lists are Company settings chosen by the administrator; no
// customer-group or price-list name is hardcoded here. A bundle stays one
// line by name only (owner decision, 2026-11-24).
(function () {
	function stored_values(frm) {
		const field = frm.get_field("customer_type");
		const options = ((field && field.df.options) || "").split("\n").map((v) => v.trim()).filter(Boolean);
		// Legacy sites may still store translated option values. Keep using
		// whatever the field itself offers until a gated data conversion.
		if (options.includes("Commercial") && options.includes("Regular")) {
			return { commercial: "Commercial", regular: "Regular" };
		}
		return { commercial: options[1] || "Commercial", regular: options[0] || "Regular" };
	}

	function apply_price_list(frm, config, is_commercial) {
		const values = stored_values(frm);
		frm.set_value("customer_type", is_commercial ? values.commercial : values.regular);
		const price_list = is_commercial ? config.commercial_price_list : config.regular_price_list;
		if (price_list) frm.set_value("selling_price_list", price_list);
	}

	function refresh_from_customer(frm, customer) {
		if (!customer) return;
		frappe.call({
			method: "installations.installations.setup.config.get_customer_type_config",
			args: { company: frm.doc.company, customer },
			callback(r) {
				const config = r.message || {};
				frm.__installations_customer_type_config = config;
				apply_price_list(frm, config, !!config.is_commercial);
			},
		});
	}

	function customer_type_changed(frm) {
		const config = frm.__installations_customer_type_config;
		if (!config) return;
		const values = stored_values(frm);
		const price_list = frm.doc.customer_type === values.commercial
			? config.commercial_price_list
			: config.regular_price_list;
		if (price_list) frm.set_value("selling_price_list", price_list);
	}

	frappe.ui.form.on("Quotation", {
		party_name(frm) {
			if (frm.doc.quotation_to === "Customer") refresh_from_customer(frm, frm.doc.party_name);
		},
		customer_type: customer_type_changed,
	});

	frappe.ui.form.on("Sales Invoice", {
		customer(frm) {
			refresh_from_customer(frm, frm.doc.customer);
		},
		customer_type: customer_type_changed,
	});
})();
