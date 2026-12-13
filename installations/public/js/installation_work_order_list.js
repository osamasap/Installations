// Installation Work Order LIST: navigation lockdown (role-based).
//
// This is the list-view counterpart of the lockdown IIFE in
// installation_work_order.js (the form script). The form script does
// NOT load on the list view, so without this file the navbar, sidebar,
// breadcrumbs and app switcher stay visible on the Work Order list
// and there is no Logout button there (browser test 2026-11-30).
//
// For a pure field technician/driver (Installation Technician role,
// NOT a manager): hides every global navigation element, adds a fixed
// Logout button and guards the router so the user stays inside the
// Work Order list/form.
//
// For an Installations supervisor (Installation Manager role, NOT
// System Manager, NOT Administrator): keeps the Installations
// sidebar/navigation (they need it) but hides the app switcher that
// lists other modules, and guards the router so the user stays
// inside the Installations section.
//
// Role-based, NOT per-user: any User with the Installation
// Technician role gets the technician lockdown; any User with the
// Installation Manager role gets the supervisor lockdown. Adding a
// new technician, driver or supervisor needs NO code change and NO
// custom permission — just create the User and give him the role.
//
// The server-side guards (technician_desk_guard before_request hook
// + root_home_redirect website_path_resolver) are the backstop for
// full page loads and direct URL entry; this covers the Desk chrome
// and in-app router navigation.

(function work_order_list_lockdown() {
	"use strict";

	function user_roles() {
		if (!window.frappe || !frappe.session || !frappe.user) return [];
		if (typeof frappe.user.get_roles === "function") {
			try {
				return frappe.user.get_roles() || [];
			} catch (e) {
				return [];
			}
		}
		return [];
	}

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

	function is_allowed_tech_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		// No other document at all for pure field staff, not even User.
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		if (p === "app/installation-work-order") return true;
		if (p.indexOf("app/installation-work-order/") === 0) return true;
		if (p === "desk/installations/installation-work-order") return true;
		if (p.indexOf("desk/installations/installation-work-order/") === 0) return true;
		if (p === "desk/installation-work-order") return true;
		if (p.indexOf("desk/installation-work-order/") === 0) return true;
		if (p === "app/installation-native-work-orders") return true;
		if (p === "desk/installations/installation-native-work-orders") return true;
		return false;
	}

	function is_allowed_supervisor_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		if (is_own_user_form(p)) return true;
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		var allowed = [
			"desk/installations/installation-native-work-orders",
			"desk/installations/installation-native-schedule",
			"desk/installations/installation-native-reports",
			"desk/installations/installation-native-dashboard",
			"app/installation-native-work-orders",
			"app/installation-native-schedule",
			"app/installation-native-reports",
			"app/installation-native-dashboard",
			"desk/installation-work-order",
			"desk/installations/installation-work-order",
			"app/installation-work-order",
		];
		if (allowed.indexOf(p) !== -1) return true;
		return p.indexOf("desk/installations/installation-native-reports/") === 0 ||
			p.indexOf("app/installation-native-reports/") === 0 ||
			p.indexOf("desk/installation-work-order/") === 0 ||
			p.indexOf("desk/installations/installation-work-order/") === 0 ||
			p.indexOf("app/installation-work-order/") === 0;
	}

	function go_to_work_orders() {
		if (is_allowed_tech_path(window.location.pathname)) return;
		if (window.frappe && frappe.set_route) {
			frappe.set_route("installation-native-work-orders");
		} else {
			window.location.href = "/desk/installations/installation-native-work-orders";
		}
	}

	function go_to_schedule() {
		if (is_allowed_supervisor_path(window.location.pathname)) return;
		window.location.href = "/desk/installations/installation-native-schedule";
	}

	function inject_lockdown_css() {
		if (document.getElementById("tech-lockdown-css")) return;
		var css = [
						// New Desk (v16): the navigation is the Dock (vertical rail),
			// not a horizontal .navbar. Hide the whole Dock (rail +
			// search + notifications + settings + module buttons +
			// user menu), the body sidebar, and the breadcrumbs.
			"body.tech-locked #desk-dock,",
			"body.tech-locked .dock { display: none !important; }",
			"body.tech-locked .body-sidebar,",
			"body.tech-locked .layout-side-section { display: none !important; }",
			"body.tech-locked .navbar-breadcrumbs { display: none !important; }",
			"body.tech-locked .layout-main-section { width: 100% !important; max-width: 100% !important; margin-left: 0 !important; }",
			"body.tech-locked .desk-page,",
			"body.tech-locked .page-container { margin-left: 0 !important; }",
			// Supervisor: hide only the Dock (module rail). The
			// Installations sidebar stays visible (they need it).
			"body.supervisor-locked #desk-dock,",
			"body.supervisor-locked .dock { display: none !important; }",
"#tech-lockdown-logout { position: fixed; top: 10px; right: 12px; z-index: 1050; padding: 6px 14px; font-size: 13px; font-weight: 600; color: #fff; background: #5e2b8a; border: 1px solid #5e2b8a; border-radius: 6px; cursor: pointer; }",
			"#tech-lockdown-logout:hover { background: #4c2270; }",
			// Notification bell next to the Logout button (technician
			// only, Osama 2026-12-01). Both lockdown files inject the
			// same "tech-lockdown-css" id, so this MUST stay identical
			// to tech_lockdown.js — whichever file injects first wins,
			// and the bell (created by tech_lockdown.js) needs these
			// rules to be positioned and coloured. Without them the
			// bell is an unstyled static button at the bottom of the
			// page.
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

	function apply_lockdown() {
		if (is_pure_technician()) {
			inject_lockdown_css();
			document.body.classList.add("tech-locked");
			add_logout_button();
			if (!is_allowed_tech_path(window.location.pathname)) {
				go_to_work_orders();
			}
			return;
		}
		if (is_supervisor()) {
			inject_lockdown_css();
			document.body.classList.add("supervisor-locked");
			add_logout_button();
			if (!is_allowed_supervisor_path(window.location.pathname)) {
				go_to_schedule();
			}
		}
	}

	function install_route_guard() {
		if (!is_pure_technician() && !is_supervisor()) return;
		if (window.frappe && frappe.set_route && !frappe.set_route.__tech_guarded) {
			var original_set_route = frappe.set_route.bind(frappe);
			var guarded = function () {
				var result = original_set_route.apply(null, arguments);
				setTimeout(function () {
					if (is_pure_technician() && !is_allowed_tech_path(window.location.pathname)) {
						go_to_work_orders();
					} else if (is_supervisor() && !is_allowed_supervisor_path(window.location.pathname)) {
						go_to_schedule();
					}
				}, 50);
				return result;
			};
			guarded.__tech_guarded = true;
			frappe.set_route = guarded;
		}
		window.addEventListener("popstate", function () {
			setTimeout(function () {
				if (is_pure_technician() && !is_allowed_tech_path(window.location.pathname)) {
					go_to_work_orders();
				} else if (is_supervisor() && !is_allowed_supervisor_path(window.location.pathname)) {
					go_to_schedule();
				}
			}, 50);
		});
	}

	// The list script loads after the Desk boot, so frappe.session
	// and frappe.user are already populated. Apply immediately, and
	// re-apply if the Desk re-renders the body class away.
	apply_lockdown();
	install_route_guard();
	if (window.MutationObserver) {
		var observer = new MutationObserver(function () {
			if (
				(is_pure_technician() && !document.body.classList.contains("tech-locked")) ||
				(is_supervisor() && !document.body.classList.contains("supervisor-locked"))
			) {
				apply_lockdown();
			}
		});
		observer.observe(document.body, { attributes: true, attributeFilter: ["class"] });
	}
})();
