// Installation Work Order list: filter by team member name.
//
// A "Team Member" picker sits in the list toolbar. The Link shows the
// member's NAME (Installation Team Member has title_field=member_name).
// Picking one filters the list to Work Orders whose team contains that
// member in any of the three columns (Technician, Driver or Assistant);
// clearing it removes the filter again.
//
// A technician/driver also sees a top section above the list: a
// notifications panel (every important event about HIS work orders —
// a new order assigned to him, a reassignment, a payment received, or
// the receipt of the money approved) ABOVE a custody balance card —
// the total on the shared Default Technicians Custody Account (1117)
// for their Employee party, the money they hold until they deliver it
// as a total (Osama, 2026-11-30). Managers and accounts see no
// top section.
function is_pure_technician() {
	if (!window.frappe || !frappe.session || !frappe.user) return false;
	const user = frappe.session.user;
	if (!user || user === "Guest" || user === "Administrator") return false;
	if (typeof frappe.user.has_role !== "function") return false;
	if (!frappe.user.has_role("Installation Technician")) return false;
	if (frappe.user.has_role("System Manager")) return false;
	if (frappe.user.has_role("Installation Manager")) return false;
	return true;
}

function notification_time(creation) {
	try {
		if (frappe.datetime && frappe.datetime.comment_when) {
			return frappe.datetime.comment_when(creation);
		}
	} catch (e) {}
	return creation || "";
}

function render_notifications_panel(data) {
	const notifications = (data && data.notifications) || [];
	const unread = (data && data.unread) || 0;
	const badge = unread
		? `<span class="technician-notif-badge" style="background:#d92d20;color:#fff;border-radius:10px;padding:1px 7px;font-size:11px;font-weight:700;margin-inline-start:6px">${unread}</span>`
		: "";
	const mark_all = unread
		? `<button type="button" class="technician-notif-mark-all btn btn-xs btn-default">${__(
				"Mark all as read"
		  )}</button>`
		: "";
	let items = "";
	if (!notifications.length) {
		items = `<div style="font-size:12px;color:#6c7680">${__("No notifications yet")}</div>`;
	} else {
		items = notifications
			.map((n) => {
				const is_unread = !n.read;
				return `<div class="technician-notif-item" data-name="${n.name}" data-doc="${_.escape(
					n.document_name || ""
				)}" style="display:flex;gap:8px;align-items:flex-start;padding:7px 8px;border-radius:6px;cursor:pointer;${
					is_unread ? "background:#fef3f2;font-weight:700;" : ""
				}">
				<span style="flex:none;width:8px;height:8px;border-radius:50%;margin-top:5px;background:${
					is_unread ? "#d92d20" : "#d1d8dd"
				}"></span>
				<span style="flex:1;font-size:13px;line-height:1.5">${_.escape(n.subject || "")}</span>
				<span style="flex:none;font-size:11px;color:#6c7680;white-space:nowrap">${_.escape(
					notification_time(n.creation)
				)}</span>
			</div>`;
			})
			.join("");
	}
	const $panel = $(`<div class="technician-notifications" style="border:1px solid #d1d8dd;border-radius:10px;background:#fff;box-shadow:0 1px 3px rgba(16,24,40,.08);padding:14px 18px;margin-bottom:12px;max-width:480px">
			<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
				<div style="font-size:13px;font-weight:700">${__("Notifications")}${badge}</div>
				${mark_all}
			</div>
			<div class="technician-notif-list" style="max-height:220px;overflow-y:auto">${items}</div>
		</div>`);
	// Opening a notification marks it read and opens its work order.
	$panel.on("click", ".technician-notif-item", function () {
		const $item = $(this);
		const name = $item.data("name");
		const doc = $item.data("doc");
		if (name) {
			frappe.call({
				method: "installations.installations.api.technician_notifications.mark_notification_read",
				args: { name: name },
			});
		}
		$item.css({ "background": "", "font-weight": "" });
		$item.find("span").first().css("background", "#d1d8dd");
		if (doc) {
			frappe.set_route("Form", "Installation Work Order", doc);
		}
	});
	$panel.on("click", ".technician-notif-mark-all", function () {
		frappe.call({
			method: "installations.installations.api.technician_notifications.mark_all_notifications_read",
		});
		$panel.find(".technician-notif-badge").remove();
		$panel.find(".technician-notif-mark-all").remove();
		$panel.find(".technician-notif-item").css({ "background": "", "font-weight": "" });
		$panel.find(".technician-notif-item span").first().css("background", "#d1d8dd");
	});
	return $panel;
}

function show_technician_top(listview) {
	if (!is_pure_technician()) return;
	// One wrapper, notifications above the cash card, prepended once —
	// so the order is fixed even though the two calls resolve apart.
	const $wrap = $(`<div class="technician-top"></div>`);
	const $panel_slot = $(
		`<div class="technician-notifications" style="border:1px solid #d1d8dd;border-radius:10px;background:#fff;box-shadow:0 1px 3px rgba(16,24,40,.08);padding:14px 18px;margin-bottom:12px;max-width:480px"><div style="font-size:12px;color:#6c7680">${__(
			"Loading notifications"
		)}…</div></div>`
	);
	const $card_slot = $(
		`<div class="technician-custody-card" style="border:1px solid #d1d8dd;border-radius:10px;background:#fff;box-shadow:0 1px 3px rgba(16,24,40,.08);padding:14px 18px;margin-bottom:12px;max-width:480px"><div style="font-size:12px;color:#6c7680">${__(
			"Loading"
		)}…</div></div>`
	);
	$wrap.append($panel_slot).append($card_slot);
	// Drop a stale top section first (the list re-renders on filter
	// changes), then put the section at the top of the list.
	listview.page.main.find(".technician-top").remove();
	listview.page.main.prepend($wrap);

	frappe
		.call({
			method: "installations.installations.api.technician_notifications.get_my_notifications",
		})
		.then(({ message }) => {
			const $panel = render_notifications_panel(message || {});
			$panel_slot.replaceWith($panel);
		})
		.catch(() => {
			$panel_slot.remove();
		});

	frappe
		.call({
			method: "installations.installations.api.collection_payments.get_my_custody_balance",
		})
		.then(({ message }) => {
			if (!message || message.balance == null) {
				$card_slot.remove();
				return;
			}
			const amount = Number(message.balance) || 0;
			const currency = message.currency || "EGP";
			// A plain number + "ج.م" — format_currency renders the EGP
			// symbol as "£" and the label came out mixed ("£ or ج.م").
			const formatted =
				amount.toLocaleString("en-US", {
					minimumFractionDigits: 2,
					maximumFractionDigits: 2,
				}) +
				" " +
				(currency === "EGP" ? "ج.م" : currency);
			const color = amount > 0 ? "#b54708" : "#18794e";
			const $card = $(`<div class="technician-custody-card" style="border:1px solid #d1d8dd;border-radius:10px;background:#fff;box-shadow:0 1px 3px rgba(16,24,40,.08);padding:14px 18px;margin-bottom:12px;max-width:480px">
				<div style="font-size:12px;color:#6c7680">${__("Total custody with you")}</div>
				<div style="font-size:22px;font-weight:700;color:${color}">${formatted}</div>
				<div style="font-size:12px;color:#6c7680">${__("Until it is delivered as a total")}</div>
			</div>`);
			$card_slot.replaceWith($card);
		})
		.catch(() => {
			$card_slot.remove();
		});
}

frappe.listview_settings["Installation Work Order"] = {
	onload: function (listview) {
		listview.page.add_field({
			fieldtype: "Link",
			fieldname: "team_member",
			options: "Installation Team Member",
			label: __("Team Member"),
			onchange: function () {
				const value = this.get_value();
				// Drop any previous team-member filter, then apply the new one.
				listview.filter_area.remove("name");
				if (!value) return;
				frappe.call({
					method: "installations.installations.api.schedule_access.get_work_orders_for_member",
					args: { member: value },
				}).then(({ message }) => {
					const names = message || [];
					listview.filter_area.add(
						"Installation Work Order",
						"name",
						"in",
						names.length ? names : ["__no_such_work_order__"]
					);
				});
			},
		});
		show_technician_top(listview);
	},
};
