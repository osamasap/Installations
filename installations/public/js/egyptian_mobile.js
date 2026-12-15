// Egyptian mobile numbers (Osama, 2026-12-15): format on blur.
// Strips spaces/dashes/parentheses and normalises +20 / 0020 / 20 to
// the 11-digit local form (010/011/012/015...). Server validation in
// api/egyptian_mobile.py is authoritative; this is only convenience.
// Landline (phone) fields are never touched.
(function () {
	var MOBILE_FIELDS = {
		Customer: ["custom_mobile_1", "custom_mobile_2"],
		Supplier: ["mobile_no"],
		Contact: ["mobile_no"],
		Employee: ["cell_number"],
		Driver: ["cell_number"],
		Lead: ["mobile_no"],
		"Prospect Lead": ["mobile_no"],
		User: ["mobile_no"],
		Warehouse: ["mobile_no"],
		Opportunity: ["contact_mobile"],
		"Installation Work Order": ["customer_phone", "customer_phone_2"],
	};
	var PREFIXES = ["010", "011", "012", "015"];

	function normalize(value) {
		var raw = String(value || "").replace(/[\s\-().]+/g, "");
		if (!raw) return "";
		if (raw.indexOf("+20") === 0) raw = "0" + raw.slice(3);
		else if (raw.indexOf("0020") === 0) raw = "0" + raw.slice(4);
		else if (raw.indexOf("20") === 0 && raw.length === 12) raw = "0" + raw.slice(2);
		if (raw.length === 11 && /^\d+$/.test(raw) && PREFIXES.indexOf(raw.slice(0, 3)) !== -1) {
			return raw;
		}
		return null;
	}

	function isMobileInput(input) {
		var fieldname = input.getAttribute("data-fieldname");
		if (!fieldname || input.readOnly || input.disabled) return false;
		var frm = window.cur_frm;
		if (!frm || !frm.doc) return false;
		if ((MOBILE_FIELDS[frm.doctype] || []).indexOf(fieldname) !== -1) return true;
		// Contact Phone grid row: only when marked primary mobile.
		if (frm.doctype === "Contact" && fieldname === "phone") {
			var rowEl = input.closest("[data-name]");
			var name = rowEl && rowEl.getAttribute("data-name");
			var rows = frm.doc.phone_nos || [];
			for (var i = 0; i < rows.length; i++) {
				if (rows[i].name === name) return !!rows[i].is_primary_mobile_no;
			}
		}
		return false;
	}

	document.addEventListener(
		"focusout",
		function (event) {
			var input = event.target;
			if (!input || input.tagName !== "INPUT" || !isMobileInput(input)) return;
			var value = input.value;
			if (!value || !value.trim()) return;
			var normalized = normalize(value);
			if (normalized === null) {
				if (window.frappe && frappe.msgprint) {
					frappe.msgprint({
						title: __("Invalid mobile number"),
						message: __(
							"Mobile number {0} is invalid. Enter an Egyptian mobile: 11 digits starting with 010, 011, 012 or 015 (for example 01012345678).",
							[value.trim()]
						),
						indicator: "red",
					});
				}
				return;
			}
			if (normalized !== value) {
				input.value = normalized;
				input.dispatchEvent(new Event("change", { bubbles: true }));
			}
		},
		true
	);
})();
