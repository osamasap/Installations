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

	function is_allowed_tech_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		if (is_own_user_form(p)) return true;
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		if (p === "app/installation-work-order") return true;
		if (p.indexOf("app/installation-work-order/") === 0) return true;
		if (p === "desk/installations/installation-work-order") return true;
		if (p.indexOf("desk/installations/installation-work-order/") === 0) return true;
		if (p === "desk/installation-work-order") return true;
		if (p.indexOf("desk/installation-work-order/") === 0) return true;
		return false;
	}

	function is_allowed_supervisor_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		if (is_own_user_form(p)) return true;
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		if (p.indexOf("installations/") === 0) return true;
		if (p.indexOf("app/installation-") === 0) return true;
		if (p === "app/dashboard-view/Installations") return true;
		if (p.indexOf("app/dashboard-view/Installations/") === 0) return true;
		if (p.indexOf("app/query-report/") === 0) return true;
		if (p.indexOf("app/report/") === 0) return true;
		if (p === "desk/installations") return true;
		if (p.indexOf("desk/installations/") === 0) return true;
		if (p === "app/installations") return true;
		if (p.indexOf("app/installations/") === 0) return true;
		if (p === "desk/installation-work-order") return true;
		if (p.indexOf("desk/installation-work-order/") === 0) return true;
		return false;
	}

	function go_to_work_orders() {
		if (is_allowed_tech_path(window.location.pathname)) return;
		if (window.frappe && frappe.set_route) {
			frappe.set_route("List", "Installation Work Order");
		} else {
			window.location.href = "/app/installation-work-order";
		}
	}

	function go_to_schedule() {
		if (is_allowed_supervisor_path(window.location.pathname)) return;
		window.location.href = "/installations/schedule";
	}

	function inject_css() {
		if (document.getElementById("tech-lockdown-css")) return;
		var css = [
			// Technician: hide everything.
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

	function apply() {
		if (is_pure_technician()) {
			inject_css();
			document.body.classList.add("tech-locked");
			add_logout_button();
			if (!is_allowed_tech_path(window.location.pathname)) {
				go_to_work_orders();
			}
			return;
		}
		if (is_supervisor()) {
			inject_css();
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
