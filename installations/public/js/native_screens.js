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

	function custody_badge(context) {
		const custody = context && context.custody;
		if (!custody) return "";
		if (custody.setup_required) {
			return `<span class="inst-custody">${esc(__("Collections account setup required"))}</span>`;
		}
		return `<span class="inst-custody">${esc(__("Total custody with you"))}: ${money(custody.balance, custody.currency)}</span>`;
	}

	async function render_notifications(container, button) {
		const response = await frappe.call({ method: `${api}.get_my_notifications` });
		const data = response.message || { notifications: [], unread: 0 };
		if (button) {
			button.find(".inst-bell-count").remove();
			if (data.unread) button.append(`<span class="inst-bell-count">${esc(data.unread)}</span>`);
		}
		if (!container) return data;
		if (!data.notifications.length) {
			container.html(`<div class="inst-empty">${esc(__("No notifications"))}</div>`);
			return data;
		}
		container.html(
			data.notifications.map((row) => `
				<button type="button" class="inst-notification ${row.read ? "" : "unread"}" data-notification="${esc(row.name)}" data-work-order="${esc(row.document_name || "")}">
					<span>${esc(row.subject || "")}</span>
					<span class="text-muted">${esc(frappe.datetime.comment_when(row.creation))}</span>
				</button>`).join("")
		);
		container.find("[data-notification]").on("click", async function () {
			const name = $(this).attr("data-notification");
			const work_order = $(this).attr("data-work-order");
			try {
				await frappe.call({ method: `${api}.mark_notification_read`, args: { name } });
			} catch (e) {
				// Opening the order remains useful even if marking read fails.
			}
			open_work_order(work_order);
		});
		return data;
	}

	function bell_button(container) {
		const button = $(`<button type="button" class="btn btn-default inst-bell" title="${esc(__("Notifications"))}" aria-label="${esc(__("Notifications"))}">${frappe.utils.icon("bell", "sm")}</button>`);
		let loaded = false;
		button.on("click", async () => {
			container.toggle();
			if (!loaded || container.is(":visible")) {
				loaded = true;
				container.html(`<div class="inst-loading">${esc(__("Loading..."))}</div>`);
				try {
					await render_notifications(container, button);
				} catch (e) {
					container.html(`<div class="inst-error">${esc(__("Could not load notifications."))}</div>`);
				}
			}
		});
		render_notifications(null, button).catch(() => {});
		return button;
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
		custody_badge,
		bell_button,
		error_html,
	};
})();
