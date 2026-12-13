window.InstallationsNative = window.InstallationsNative || {};

(function () {
	const api = "installations.installations.api.native_screens";

	function esc(value) {
		return frappe.utils.escape_html(value == null ? "" : String(value));
	}

	function status_class(status) {
		return {
			Open: "inst-status-open",
			Assigned: "inst-status-assigned",
			"In Progress": "inst-status-in-progress",
			"Done - Pending Approval": "inst-status-done",
			Closed: "inst-status-closed",
			Cancelled: "inst-status-cancelled",
		}[status] || "";
	}

	function status_pill(status) {
		return `<span class="inst-status ${status_class(status)}">${esc(__(status || ""))}</span>`;
	}

	function money(value, currency) {
		const amount = Number(value || 0).toLocaleString(undefined, {
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
		});
		return currency ? `${amount} ${esc(currency)}` : amount;
	}

	function date_label(value) {
		if (!value) return __("Not scheduled");
		return frappe.datetime.str_to_user(value);
	}

	function open_work_order(name) {
		if (name) frappe.set_route("Form", "Installation Work Order", name);
	}

	function error_html(message) {
		return `<div class="inst-error">${esc(message || __("Could not load this screen."))}</div>`;
	}

	window.InstallationsNative = {
		api,
		esc,
		status_pill,
		money,
		date_label,
		open_work_order,
		error_html,
	};
})();
