/* Technician / Driver navigation lockdown (Installations app).
 *
 * For a pure field technician/driver (Installation Technician role,
 * NOT a manager) this hides every global navigation element and
 * keeps the user inside the existing Installation Work Order
 * interface only. Managers, accountants and the Administrator are
 * completely unaffected — the script does nothing for them.
 *
 * What it does, and only for a pure technician/driver:
 *  1. Adds `tech-locked` to <body>, which the companion CSS uses to
 *     hide the navbar, the Desk sidebar, the global search, the
 *     breadcrumbs and the user/app menus.
 *  2. Adds a fixed Logout button (the user menu is hidden, so there
 *     would otherwise be no way to sign out).
 *  3. Guards navigation: any `frappe.set_route` call or browser
 *     Back/Forward that would leave the Work Order list/form is
 *     sent back to the Work Order list instead.
 *
 * It does NOT touch business logic, accounting, workflows, DocTypes
 * or permissions. The server-side guard in
 * installations/installations/api/schedule_access.py
 * (root_home_redirect) is the backstop for full page loads and
 * direct URL entry; this script covers in-app router navigation.
 * No new DocType, no schema change, no core Frappe file touched.
 */

(function () {
	"use strict";

	// True only for a field technician/driver. The Administrator holds
	// ALL roles including Installation Technician, so the manager
	// check must exclude them (and Installation Managers) first.
	function is_pure_technician() {
		if (!window.frappe || !frappe.user) return false;
		var user = frappe.session && frappe.session.user;
		if (!user || user === "Guest" || user === "Administrator") return false;
		if (!frappe.user.has_role("Installation Technician")) return false;
		if (frappe.user.has_role("System Manager")) return false;
		if (frappe.user.has_role("Installation Manager")) return false;
		return true;
	}

	// The only Desk paths a pure technician/driver may be on.
	function is_allowed_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		if (p === "app/installation-work-order") return true;
		if (p.indexOf("app/installation-work-order/") === 0) return true;
		if (p === "desk/installations/installation-work-order") return true;
		if (p.indexOf("desk/installations/installation-work-order/") === 0) return true;
		return false;
	}

	// Send the user back to the Work Order list (no-op if already there).
	function go_to_work_orders() {
		if (is_allowed_path(window.location.pathname)) return;
		if (window.frappe && frappe.set_route) {
			frappe.set_route("List", "Installation Work Order");
		} else {
			window.location.href = "/app/installation-work-order";
		}
	}

	// After any programmatic or browser navigation, re-check the URL.
	function check_after_navigation() {
		setTimeout(function () {
			if (is_pure_technician() && !is_allowed_path(window.location.pathname)) {
				go_to_work_orders();
			}
		}, 50);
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
		if (!is_pure_technician()) return;
		document.body.classList.add("tech-locked");
		add_logout_button();
		// If this page load landed somewhere unauthorised (the server
		// guard should have caught it, but be safe), bounce back.
		if (!is_allowed_path(window.location.pathname)) {
			go_to_work_orders();
		}
	}

	function install_route_guard() {
		if (!is_pure_technician()) return;
		// Programmatic navigation (links, buttons, keyboard shortcuts
		// that call frappe.set_route): re-check the URL right after.
		if (window.frappe && frappe.set_route && !frappe.set_route.__tech_guarded) {
			var original_set_route = frappe.set_route.bind(frappe);
			var guarded = function () {
				var result = original_set_route.apply(null, arguments);
				check_after_navigation();
				return result;
			};
			guarded.__tech_guarded = true;
			frappe.set_route = guarded;
		}
		// Browser Back / Forward.
		window.addEventListener("popstate", check_after_navigation);
		// Re-apply the body class if the Desk re-renders it away.
		if (window.MutationObserver && !install_route_guard._observer) {
			var observer = new MutationObserver(function () {
				if (is_pure_technician() && !document.body.classList.contains("tech-locked")) {
					apply_lockdown();
				}
			});
			observer.observe(document.body, { attributes: true, attributeFilter: ["class"] });
			install_route_guard._observer = observer;
		}
	}

	// Run once the Desk is ready. `app_include_js` files load in the
	// <head> BEFORE frappe.session/frappe.user are populated, so an
	// early init() sees no user and silently does nothing. Wait until
	// the session and roles are actually available, retrying briefly,
	// then apply the lockdown and the route guard.
	function init_when_ready(tries) {
		tries = tries || 0;
		var ready =
			window.frappe &&
			frappe.session &&
			frappe.session.user &&
			frappe.user &&
			typeof frappe.user.has_role === "function";
		if (ready) {
			apply_lockdown();
			install_route_guard();
			return;
		}
		if (tries < 50) {
			setTimeout(function () {
				init_when_ready(tries + 1);
			}, 200);
		}
	}

	function init() {
		init_when_ready(0);
	}

	if (document.readyState === "loading") {
		document.addEventListener("DOMContentLoaded", init);
	} else {
		init();
	}
	// frappe.ready fires once the Desk boot finishes; use it when
	// available, and fall back to the retry loop above.
	if (window.frappe && typeof frappe.ready === "function") {
		frappe.ready(init);
	} else {
		setTimeout(init, 300);
	}
})();
