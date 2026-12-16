// Global navigation lockdown for pure technicians/drivers AND
// Installations supervisors — runs on EVERY Desk page via
// app_include_js (unlike the WO doctype scripts, which only run on
// WO pages). This is the backstop for SPA navigation: the Desk is a
// Single Page App, so clicking the module/app switcher changes the
// route WITHOUT a full page load, and the server-side before_request
// guard never runs. Without this file, a technician who clicks the
// Accounts icon lands on the Chart of Accounts (they hold Account
// READ for the Collections tab) and can then roam the Desk freely.
//
// Role-based, NOT per-user:
// - Pure technician/driver (Installation Technician, NOT a manager):
//   hide ALL global navigation, add a fixed Logout button, guard
//   the router to the Work Order list/form.
// - Installations supervisor (Installation Manager, NOT System
//   Manager/Administrator): keep the Installations navigation, hide
//   the app switcher (other modules), guard the router to the
//   Installations section.
// - Everyone else (Administrator, System Manager, Accounts): untouched.
//
// Timing: app_include_js loads in <head> BEFORE frappe.session/user
// exist, so init retries until frappe.session.user + frappe.user
// .has_role are available (up to ~10s), then applies. A
// MutationObserver re-applies the body class if the SPA re-renders
// it away. This retry is the fix for the first build (d196ece),
// whose guard ran once too early and silently did nothing.
(function global_lockdown() {
	"use strict";

	function is_pure_technician() {
		if (!window.frappe || !frappe.session || !frappe.user) return false;
		var user = frappe.session.user;
		if (!user || user === "Guest" || user === "Administrator") return false;
		if (typeof frappe.user.has_role !== "function") return false;
		if (!frappe.user.has_role("Installation Technician")) return false;
		if (frappe.user.has_role("System Manager")) return false;
		if (frappe.user.has_role("Installation Manager")) return false;
		return true;
	}

	function is_supervisor() {
		if (!window.frappe || !frappe.session || !frappe.user) return false;
		var user = frappe.session.user;
		if (!user || user === "Guest" || user === "Administrator") return false;
		if (typeof frappe.user.has_role !== "function") return false;
		if (!frappe.user.has_role("Installation Manager")) return false;
		if (frappe.user.has_role("System Manager")) return false;
		return true;
	}

	function is_own_user_form(path) {
		// Own User form only: /app/user/<own email> (or /desk/user/...).
		// The User name IS the email. Compare the last segment
		// (URL-decoded) to the session user exactly.
		if (!window.frappe || !frappe.session) return false;
		var user = frappe.session.user;
		if (!user || user === "Guest" || user === "Administrator") return false;
		var p = "";
		try { p = decodeURIComponent(path || window.location.pathname || ""); } catch (e) { p = path || window.location.pathname || ""; }
		p = p.replace(/^\/+|\/+$/g, "");
		if (p.indexOf("app/user/") === 0) return p.slice("app/user/".length) === user;
		if (p.indexOf("desk/user/") === 0) return p.slice("desk/user/".length) === user;
		return false;
	}

	// Native screens only (every role): the standard DocType
	// list/view routes for this app's DocTypes, the child-table
	// routes, the Activity Log list/form and the module landing
	// route redirect to their native equivalent. The Work Order
	// FORM route (document name in the path) stays. This mirrors
	// legacy_route_redirect() in schedule_access.py; the client
	// copy matters because SPA navigation (e.g. the Schedule
	// unlocated chip, dashboard connection links) changes the
	// route without a server request.
	var CHILD_DOCTYPE_SLUGS = [
		"installation-work-order-team",
		"installation-work-order-collection",
		"installation-bundle-component",
		"installation-additional-service",
		"installation-sales-item",
		"installation-execution-quantity",
	];
	var LIST_VIEW_SEGMENTS = [
		"view", "list", "report", "calendar", "kanban", "gantt",
		"map", "tree", "dashboard", "inbox",
	];

	function route_slug_and_tail(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		try { p = decodeURIComponent(p); } catch (e) {}
		var prefixes = ["desk/installations/", "app/installations/", "desk/", "app/"];
		for (var i = 0; i < prefixes.length; i++) {
			if (p.indexOf(prefixes[i]) === 0) {
				var parts = p.slice(prefixes[i].length).split("/").filter(Boolean);
				return { slug: parts[0] || null, tail: parts.slice(1) };
			}
		}
		return { slug: null, tail: [] };
	}

	function names_from_name_filter() {
		var value = null;
		try {
			value = new URLSearchParams(window.location.search).get("name");
		} catch (e) {}
		if (!value) return [];
		value = value.trim();
		if (value.charAt(0) === "[") {
			try {
				var parsed = JSON.parse(value);
				if (Array.isArray(parsed) && parsed.length === 2 && Array.isArray(parsed[1])) {
					return parsed[1].filter(Boolean).map(String);
				}
				if (Array.isArray(parsed)) return parsed.filter(function (n) { return typeof n === "string" && n; });
			} catch (e) {}
			return [];
		}
		return [value];
	}

	function legacy_route_target(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		if ([
			"desk/installations", "app/installations",
			"desk/installations/installations", "app/installations/installations",
			"desk/workspace/installations", "app/workspace/installations",
		].indexOf(p) !== -1) {
			return "/desk/installations/installation-work-order";
		}
		var route0 = route_slug_and_tail(p);
		if (route0.slug === "installation-native-work-orders") {
			var names0 = new URLSearchParams(window.location.search).get("names");
			return "/desk/installations/installation-work-order" + (names0
				? "?name=" + encodeURIComponent(JSON.stringify(["in", names0.split(",").filter(Boolean)]))
				: "");
		}
		if (route0.slug === "installation-native-dashboard") {
			return is_pure_technician() ? "/desk/installations/installation-work-order" : "/desk/installations/installation-overview";
		}
		if (route0.slug === "installation-native-reports") {
			if (is_pure_technician()) return "/desk/installations/installation-work-order";
			var reportNames = { status: "Installation Order Status", performance: "Installation Team Performance", collections: "Installation Collections", revenue: "Installation Revenue", bundles: "Installation Bundles", maintenance: "Installation Maintenance", services: "Installation Services", activity: "Installation Activity" };
			return reportNames[route0.tail[0]]
				? "/desk/installations/query-report/" + encodeURIComponent(reportNames[route0.tail[0]])
				: "/desk/installations/installation-overview";
		}
		var route = route_slug_and_tail(p);
		if (route.slug === "installation-work-order") return null;
		if (CHILD_DOCTYPE_SLUGS.indexOf(route.slug) !== -1) {
			return "/desk/installations/installation-work-order";
		}
		if (route.slug === "installation-activity-log") {
			return is_pure_technician()
				? "/desk/installations/installation-work-order"
				: "/desk/installations/query-report/Installation%20Activity";
		}
		return null;
	}

	// Unlocated chip backstop (every role): intercept the click in
	// the capture phase so even a stale Schedule page script still
	// lands on the native list, never the standard DocType list.
	// Names ride on the chip itself (data-unlocated-names).
	if (!window.__inst_unlocated_chip_guard) {
		window.__inst_unlocated_chip_guard = true;
		document.addEventListener("click", function (event) {
			var chip = event.target && event.target.closest
				? event.target.closest("[data-unlocated]")
				: null;
			if (!chip) return;
			event.preventDefault();
			event.stopPropagation();
			var names = (chip.getAttribute("data-unlocated-names") || "")
				.split(",").filter(Boolean);
			window.location.href = "/desk/installations/installation-work-order" +
				(names.length
					? "?name=" + encodeURIComponent(JSON.stringify(["in", names]))
					: "");
		}, true);
	}


	function redirect_standard_work_order_list() {
		var target = legacy_route_target(window.location.pathname);
		if (!target) return false;
		window.location.replace(target);
		return true;
	}

	function is_allowed_tech_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		try { p = decodeURIComponent(p); } catch (e) {}
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		// Standard Work Order list + form only; nothing else.
		return (
			p === "desk/installations/installation-work-order" ||
			p === "desk/installation-work-order" ||
			p === "app/installation-work-order" ||
			p.indexOf("desk/installations/installation-work-order/") === 0 ||
			p.indexOf("desk/installation-work-order/") === 0 ||
			p.indexOf("app/installation-work-order/") === 0
		);
	}

	function is_allowed_supervisor_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		try { p = decodeURIComponent(p); } catch (e) {}
		if (is_own_user_form(p)) return true;
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		var allowed = [
			"desk/installations/installation-work-order",
			"desk/installation-work-order",
			"app/installation-work-order",
			"desk/installations/installation-overview",
			"desk/installation-overview",
			"desk/installations/installation-native-schedule",
			"app/installation-native-schedule",
		];
		if (allowed.indexOf(p) !== -1) return true;
		return (
			p.indexOf("desk/installations/installation-work-order/") === 0 ||
			p.indexOf("desk/installation-work-order/") === 0 ||
			p.indexOf("app/installation-work-order/") === 0 ||
			p.indexOf("desk/installations/query-report/") === 0 ||
			p.indexOf("desk/query-report/") === 0 ||
			p.indexOf("app/query-report/") === 0
		);
	}

	function go_to_work_orders() {
		if (is_allowed_tech_path(window.location.pathname)) return;
		window.location.href = "/desk/installations/installation-work-order";
	}

	function go_to_supervisor_home() {
		if (is_allowed_supervisor_path(window.location.pathname)) return;
		window.location.href = "/desk/installations/installation-work-order";
	}

	function inject_css() {
		if (document.getElementById("tech-lockdown-css")) return;
		var css = [
			// Pure technician/driver: NO main sidebar with all
			// modules, no Dock rail, no breadcrumbs. Only their
			// Work Orders list/form (plus logout/bell/custody).
			"body.tech-locked #desk-dock,",
			"body.tech-locked .dock,",
			"body.tech-locked .body-sidebar-container,",
			"body.tech-locked .body-sidebar,",
			"body.tech-locked .sidebar-panel,",
			"body.tech-locked .sidebar-collapse-arrow,",
			"body.tech-locked .desk-mobile-sheet,",
			"body.tech-locked .desk-mobile-sheet-dock,",
			"body.tech-locked .desk-mobile-sheet-sidebar,",
			"body.tech-locked .layout-side-section,",
			"body.tech-locked .navbar-breadcrumbs { display: none !important; }",
			"body.tech-locked .layout-main-section { width: 100% !important; max-width: 100% !important; margin-left: 0 !important; margin-right: 0 !important; }",
			"body.tech-locked .desk-page,",
			"body.tech-locked .page-container { margin-left: 0 !important; margin-right: 0 !important; }",
			// Supervisor: hide only the Dock (module rail); the
			// Installations sidebar stays.
			"body.supervisor-locked #desk-dock,",
			"body.supervisor-locked .dock { display: none !important; }",
			"#tech-lockdown-logout { position: fixed; top: 10px; right: 12px; z-index: 1050; padding: 6px 14px; font-size: 13px; font-weight: 600; color: #fff; background: #5e2b8a; border: 1px solid #5e2b8a; border-radius: 6px; cursor: pointer; }",
			"#tech-lockdown-logout:hover { background: #4c2270; }",
			"#tech-lockdown-bell { position: fixed; top: 10px; z-index: 1050; padding: 6px 10px; line-height: 0; color: #6c7680; background: #fff; border: 1px solid #d1d8dd; border-radius: 6px; cursor: pointer; }",
			"#tech-lockdown-bell:hover { background: #f5f7fa; }",
			"#tech-lockdown-bell.has-unread { color: #d92d20; background: #fef3f2; border-color: #d92d20; }",
			"#tech-lockdown-bell .tech-bell-badge { position: absolute; top: -7px; right: -7px; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; border: 2px solid #fff; background: #d92d20; color: #fff; font-size: 11px; font-weight: 700; line-height: 14px; text-align: center; }",
			"#tech-lockdown-custody { position: fixed; top: 10px; z-index: 1050; display: inline-flex; align-items: center; gap: 4px; min-height: 32px; max-width: calc(100vw - 190px); padding: 5px 12px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; border: 1px solid #f6d365; border-radius: 8px; background: #fff8e1; color: #7a5b00; font-size: 13px; font-weight: 600; }",
			"@media (max-width: 640px) { #tech-lockdown-custody { max-width: calc(100vw - 150px); padding: 5px 8px; font-size: 12px; } #tech-lockdown-custody .tech-custody-label { display: none; } }",
			"#tech-lockdown-notif-dropdown { position: fixed; top: 48px; right: 12px; z-index: 1051; width: min(360px, calc(100vw - 24px)); max-height: 60vh; overflow-y: auto; background: #fff; border: 1px solid #d1d8dd; border-radius: 10px; box-shadow: 0 8px 24px rgba(16,24,40,.18); padding: 14px 16px; }",
		].join("\n");
		var style = document.createElement("style");
		style.id = "tech-lockdown-css";
		style.textContent = css;
		document.head.appendChild(style);
	}

	function add_logout_button() {
		if (document.getElementById("tech-lockdown-logout")) return;
		var btn = document.createElement("button");
		btn.id = "tech-lockdown-logout";
		btn.type = "button";
		btn.textContent = __("Logout");
		btn.title = __("Logout");
		btn.addEventListener("click", function () {
			if (window.frappe && frappe.app && frappe.app.logout) {
				frappe.app.logout();
			} else {
				window.location.href = "/api/method/logout";
			}
		});
		document.body.appendChild(btn);
	}

	// Notification bell next to the Logout button (pure technicians
	// only, Osama 2026-12-01). The panel above the cash card took too
	// much space, so the bell is the whole UI: it shows the unread
	// count on it and turns red while there are new notifications;
	// opening it lists the notifications, and the technician can mark
	// them read there (per notification, or all at once).
	var BELL_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>';

	function escape_html(s) {
		return String(s == null ? "" : s)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;");
	}

	function notification_time(creation) {
		try {
			if (window.frappe && frappe.datetime && frappe.datetime.comment_when) {
				return frappe.datetime.comment_when(creation);
			}
		} catch (e) {}
		return creation || "";
	}

	function set_bell_count(unread) {
		var bell = document.getElementById("tech-lockdown-bell");
		if (!bell) return;
		var badge = bell.querySelector(".tech-bell-badge");
		if (!badge) return;
		unread = Number(unread) || 0;
		badge.textContent = unread > 99 ? "99+" : String(unread);
		badge.style.display = unread > 0 ? "" : "none";
		// The colours are set inline as well as by the .has-unread
		// class: the bell must look right even if the injected
		// stylesheet is the stale one (see the CSS note above).
		if (unread > 0) {
			bell.classList.add("has-unread");
			bell.style.color = "#d92d20";
			bell.style.background = "#fef3f2";
			bell.style.borderColor = "#d92d20";
		} else {
			bell.classList.remove("has-unread");
			bell.style.color = "#6c7680";
			bell.style.background = "#fff";
			bell.style.borderColor = "#d1d8dd";
		}
	}

	function refresh_notification_bell() {
		if (!window.frappe || !frappe.call) return;
		frappe
			.call({
				method: "installations.installations.api.technician_notifications.get_my_notifications",
			})
			.then(function (r) {
				set_bell_count(r && r.message ? r.message.unread || 0 : 0);
			})
			.catch(function () {});
	}

	function close_notification_dropdown() {
		var dd = document.getElementById("tech-lockdown-notif-dropdown");
		if (dd) dd.remove();
	}

	function open_notification_dropdown() {
		close_notification_dropdown();
		if (!window.frappe || !frappe.call) return;
		frappe
			.call({
				method: "installations.installations.api.technician_notifications.get_my_notifications",
			})
			.then(function (r) {
				var data = (r && r.message) || {};
				var notifications = data.notifications || [];
				var unread = data.unread || 0;
				var html = '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">'
					+ '<div style="font-size:13px;font-weight:700">' + __("Notifications")
					+ (unread ? ' <span style="background:#d92d20;color:#fff;border-radius:10px;padding:1px 7px;font-size:11px;font-weight:700">' + unread + '</span>' : '')
					+ '</div>'
					+ (unread
						? '<button type="button" class="tech-notif-mark-all btn btn-xs btn-default">' + __("Mark all as read") + '</button>'
						: '')
					+ '</div>';
				if (!notifications.length) {
					html += '<div style="font-size:12px;color:#6c7680">' + __("No notifications yet") + '</div>';
				} else {
					html += notifications
						.map(function (n) {
							var is_unread = !n.read;
							return '<div class="tech-notif-item" data-name="' + escape_html(n.name) + '" data-doc="' + escape_html(n.document_name || "") + '" style="display:flex;gap:8px;align-items:flex-start;padding:7px 8px;border-radius:6px;cursor:pointer;' + (is_unread ? 'background:#fef3f2;font-weight:700;' : '') + '">'
								+ '<span style="flex:none;width:8px;height:8px;border-radius:50%;margin-top:5px;background:' + (is_unread ? '#d92d20' : '#d1d8dd') + '"></span>'
								+ '<span style="flex:1;font-size:13px;line-height:1.5">' + escape_html(n.subject || "") + '</span>'
								+ '<span style="flex:none;font-size:11px;color:#6c7680;white-space:nowrap">' + notification_time(n.creation) + '</span>'
							// NOTE: the time is NOT escaped — comment_when
							// returns a trusted <span data-timestamp>
							// element (escaping it shows the raw tags).
								+ '</div>';
						})
						.join("");
				}
				var dd = document.createElement("div");
				dd.id = "tech-lockdown-notif-dropdown";
				// Critical layout inline (same reason as the bell):
				// the dropdown must open in the right place even if
				// the injected stylesheet is stale.
				dd.style.position = "fixed";
				dd.style.top = "48px";
				dd.style.right = "12px";
				dd.style.zIndex = "1051";
				dd.style.width = "min(360px, calc(100vw - 24px))";
				dd.style.maxHeight = "60vh";
				dd.style.overflowY = "auto";
				dd.style.background = "#fff";
				dd.style.border = "1px solid #d1d8dd";
				dd.style.borderRadius = "10px";
				dd.style.boxShadow = "0 8px 24px rgba(16,24,40,.18)";
				dd.style.padding = "14px 16px";
				dd.innerHTML = html;
				dd.addEventListener("click", function (e) {
					var mark_all = e.target.closest(".tech-notif-mark-all");
					if (mark_all) {
						frappe.call({
							method: "installations.installations.api.technician_notifications.mark_all_notifications_read",
						});
						set_bell_count(0);
						close_notification_dropdown();
						return;
					}
					var item = e.target.closest(".tech-notif-item");
					if (!item) return;
					var name = item.getAttribute("data-name");
					var doc = item.getAttribute("data-doc");
					if (name) {
						frappe.call({
							method: "installations.installations.api.technician_notifications.mark_notification_read",
							args: { name: name },
						});
					}
					// Update the count live: one fewer unread.
					var bell = document.getElementById("tech-lockdown-bell");
					var badge = bell && bell.querySelector(".tech-bell-badge");
					var current = badge ? parseInt(badge.textContent, 10) || 0 : 0;
					if (current > 0) set_bell_count(current - 1);
					close_notification_dropdown();
					if (doc && frappe.set_route) {
						frappe.set_route("Form", "Installation Work Order", doc);
					}
				});
				document.body.appendChild(dd);
			})
			.catch(function () {});
	}

	function add_notification_bell() {
		if (!is_pure_technician()) return;
		if (document.getElementById("tech-lockdown-bell")) return;
		var logout = document.getElementById("tech-lockdown-logout");
		if (!logout) {
			add_logout_button();
			logout = document.getElementById("tech-lockdown-logout");
		}
		var bell = document.createElement("button");
		bell.id = "tech-lockdown-bell";
		bell.type = "button";
		bell.title = __("Notifications");
		// Critical layout/appearance inline: the bell must sit next
		// to Logout and look like a button even if the injected
		// stylesheet is the stale one (the list lockdown file injects
		// the same style id and can win the race).
		bell.style.position = "fixed";
		bell.style.top = "10px";
		bell.style.zIndex = "1050";
		bell.style.padding = "6px 10px";
		bell.style.lineHeight = "0";
		bell.style.color = "#6c7680";
		bell.style.background = "#fff";
		bell.style.border = "1px solid #d1d8dd";
		bell.style.borderRadius = "6px";
		bell.style.cursor = "pointer";
		bell.innerHTML = BELL_SVG + '<span class="tech-bell-badge" style="display:none;position:absolute;top:-7px;right:-7px;min-width:18px;height:18px;padding:0 5px;border-radius:9px;border:2px solid #fff;background:#d92d20;color:#fff;font-size:11px;font-weight:700;line-height:14px;text-align:center">0</span>';
		bell.addEventListener("click", function (e) {
			e.stopPropagation();
			var dd = document.getElementById("tech-lockdown-notif-dropdown");
			if (dd) {
				close_notification_dropdown();
			} else {
				open_notification_dropdown();
			}
		});
		document.body.appendChild(bell);
		// Sit left of the Logout button (its width depends on the
		// language, so measure it instead of guessing an offset);
		// the custody badge then sits left of the bell.
		position_top_actions();
		// Close the dropdown on any click outside it.
		if (!window.__tech_bell_outside_installed) {
			window.__tech_bell_outside_installed = true;
			document.addEventListener("click", function (e) {
				var dd = document.getElementById("tech-lockdown-notif-dropdown");
				var b = document.getElementById("tech-lockdown-bell");
				if (!dd) return;
				if (b && b.contains(e.target)) return;
				if (dd.contains(e.target)) return;
				close_notification_dropdown();
			});
		}
		refresh_notification_bell();
		if (!window.__tech_bell_interval) {
			window.__tech_bell_interval = setInterval(function () {
				refresh_notification_bell();
				refresh_custody_badge();
			}, 60000);
		}
		if (!window.__tech_top_actions_resize) {
			window.__tech_top_actions_resize = true;
			window.addEventListener("resize", position_top_actions);
		}
	}

	// Custody amount next to the top bell (technician/driver only,
	// Osama 2026-12-13): the Work Orders page used to show the amount
	// with a second bell beside it; now there is ONE bell (this top
	// one) and the amount sits beside it. The balance is the live GL
	// balance from get_native_context (custody is null for managers/
	// supervisors and non-collectors, so no badge appears for them).
	function position_top_actions() {
		var logout = document.getElementById("tech-lockdown-logout");
		var bell = document.getElementById("tech-lockdown-bell");
		var custody = document.getElementById("tech-lockdown-custody");
		var right = 12;
		if (logout) right += (logout.offsetWidth || 0) + 8;
		if (bell) {
			bell.style.right = right + "px";
			right += (bell.offsetWidth || 40) + 8;
		}
		if (custody) custody.style.right = right + "px";
	}

	function format_custody_money(value, currency) {
		var amount = Number(value || 0).toLocaleString(undefined, {
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
		});
		return currency ? amount + " " + currency : amount;
	}

	function set_custody_badge(custody) {
		var badge = document.getElementById("tech-lockdown-custody");
		if (!custody) {
			if (badge) badge.remove();
			return;
		}
		if (!badge) {
			badge = document.createElement("span");
			badge.id = "tech-lockdown-custody";
			// Critical layout inline, same reason as the bell: the
			// list lockdown file injects the same style id and can
			// win the race with a stale stylesheet.
			badge.style.position = "fixed";
			badge.style.top = "10px";
			badge.style.zIndex = "1050";
			badge.style.display = "inline-flex";
			badge.style.alignItems = "center";
			badge.style.gap = "4px";
			badge.style.minHeight = "32px";
			badge.style.maxWidth = "calc(100vw - 190px)";
			badge.style.padding = "5px 12px";
			badge.style.overflow = "hidden";
			badge.style.whiteSpace = "nowrap";
			badge.style.border = "1px solid #f6d365";
			badge.style.borderRadius = "8px";
			badge.style.background = "#fff8e1";
			badge.style.color = "#7a5b00";
			badge.style.fontSize = "13px";
			badge.style.fontWeight = "600";
			document.body.appendChild(badge);
		}
		if (custody.setup_required) {
			badge.textContent = __("Collections account setup required");
			badge.title = badge.textContent;
		} else {
			var label = __("Total custody with you");
			var amount = format_custody_money(custody.balance, custody.currency);
			badge.innerHTML =
				'<span class="tech-custody-label">' + escape_html(label) + ":</span> " +
				"<span>" + escape_html(amount) + "</span>";
			badge.title = label + ": " + amount;
		}
		position_top_actions();
	}

	function refresh_custody_badge() {
		if (!is_pure_technician() || !window.frappe || !frappe.call) return;
		frappe
			.call({
				method: "installations.installations.api.native_screens.get_native_context",
			})
			.then(function (r) {
				set_custody_badge(r && r.message ? r.message.custody : null);
			})
			.catch(function () {});
	}

	function apply() {
		if (redirect_standard_work_order_list()) return;
		if (is_pure_technician()) {
			inject_css();
			document.body.classList.add("tech-locked");
			add_logout_button();
			add_notification_bell();
			refresh_custody_badge();
			if (!is_allowed_tech_path(window.location.pathname)) {
				go_to_work_orders();
			}
			return;
		}
		if (is_supervisor()) {
			set_custody_badge(null);
			inject_css();
			document.body.classList.add("supervisor-locked");
			add_logout_button();
			if (!is_allowed_supervisor_path(window.location.pathname)) {
				go_to_supervisor_home();
			}
		}
	}

	function install_route_guard() {
		if (window.__inst_legacy_route_guard) return;
		window.__inst_legacy_route_guard = true;
		// SPA navigation paths that bypass set_route (router links,
		// dashboard connections): watch the router and history.
		if (window.frappe && frappe.router && typeof frappe.router.on === "function") {
			frappe.router.on("change", function () {
				setTimeout(redirect_standard_work_order_list, 0);
			});
		}
		["pushState", "replaceState"].forEach(function (method) {
			var original = window.history[method];
			if (!original || original.__inst_guarded) return;
			var wrapped = function () {
				var result = original.apply(this, arguments);
				setTimeout(redirect_standard_work_order_list, 0);
				return result;
			};
			wrapped.__inst_guarded = true;
			window.history[method] = wrapped;
		});
		if (window.frappe && frappe.set_route && !frappe.set_route.__tech_guarded) {
			var original_set_route = frappe.set_route.bind(frappe);
			var guarded = function () {
				var result = original_set_route.apply(null, arguments);
				setTimeout(function () {
					if (redirect_standard_work_order_list()) {
						return;
					} else if (is_pure_technician() && !is_allowed_tech_path(window.location.pathname)) {
						go_to_work_orders();
					} else if (is_supervisor() && !is_allowed_supervisor_path(window.location.pathname)) {
						go_to_supervisor_home();
					}
				}, 50);
				return result;
			};
			guarded.__tech_guarded = true;
			frappe.set_route = guarded;
		}
		window.addEventListener("popstate", function () {
			setTimeout(function () {
				if (redirect_standard_work_order_list()) {
					return;
				} else if (is_pure_technician() && !is_allowed_tech_path(window.location.pathname)) {
					go_to_work_orders();
				} else if (is_supervisor() && !is_allowed_supervisor_path(window.location.pathname)) {
					go_to_supervisor_home();
				}
			}, 50);
		});
	}

	function init_when_ready(tries) {
		tries = tries || 0;
		// Wait until the session user and the role helper exist.
		if (
			window.frappe &&
			frappe.session &&
			frappe.session.user &&
			frappe.user &&
			typeof frappe.user.has_role === "function"
		) {
			apply();
			install_route_guard();
			if (window.MutationObserver && document.body) {
				var observer = new MutationObserver(function () {
					if (
						(is_pure_technician() && !document.body.classList.contains("tech-locked")) ||
						(is_supervisor() && !document.body.classList.contains("supervisor-locked"))
					) {
						apply();
					}
				});
				observer.observe(document.body, { attributes: true, attributeFilter: ["class"] });
			}
			return;
		}
		if (tries < 50) {
			setTimeout(function () { init_when_ready(tries + 1); }, 200);
		}
	}

	if (document.readyState === "loading") {
		document.addEventListener("DOMContentLoaded", function () { init_when_ready(); });
	} else {
		init_when_ready();
	}
	if (window.frappe && frappe.ready) {
		frappe.ready(function () { init_when_ready(); });
	}
})();
