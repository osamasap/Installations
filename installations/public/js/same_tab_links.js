// Same-tab navigation for Installations Workspace shortcuts.
//
// The sidebar now uses native Desk Page links to the Installations
// Desk shell (/desk/installations/installation-studio/...), so it needs
// no interception. Workspace Shortcut widgets, however, still call
// window.open(url, "_blank") for URL-type shortcuts, and a Workspace
// Shortcut cannot carry a Page sub-route. The three section shortcuts
// therefore store the Desk shell URL, and this script turns their
// ordinary click into a Desk router navigation in the same tab.
//
// Scope is deliberately narrow: only this site's Installations Desk
// shell URLs. Ctrl/Cmd/Shift/middle-click still open a new tab.
(function installations_same_tab_links() {
	"use strict";

	if (window.__installations_same_tab_links) return;
	window.__installations_same_tab_links = true;

	var last_modified_click_at = 0;

	function shell_route(raw_url) {
		if (!raw_url) return null;
		var parsed;
		try {
			parsed = new URL(raw_url, window.location.href);
		} catch (e) {
			return null;
		}
		if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
		if (parsed.origin !== window.location.origin && parsed.hostname !== "fsm.itceg.net") {
			return null;
		}
		var prefix = "/desk/installations/installation-studio";
		if (parsed.pathname !== prefix && parsed.pathname.indexOf(prefix + "/") !== 0) {
			return null;
		}
		return parsed.pathname + parsed.search + parsed.hash;
	}

	function has_modifier(event) {
		return !!(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey);
	}

	document.addEventListener(
		"click",
		function (event) {
			if (has_modifier(event) || event.button !== 0) {
				last_modified_click_at = Date.now();
			}
		},
		true
	);

	document.addEventListener(
		"auxclick",
		function () {
			last_modified_click_at = Date.now();
		},
		true
	);

	var original_open = window.open;
	window.open = function (url, target, features) {
		var route = target === "_blank" ? shell_route(url) : null;
		if (!route) return original_open.call(window, url, target, features);

		var modifier_intent =
			Date.now() - last_modified_click_at < 1000 ||
			(window.frappe && window.frappe.open_in_new_tab);
		if (modifier_intent) {
			if (window.frappe) window.frappe.open_in_new_tab = false;
			return original_open.call(window, url, target, features);
		}
		if (window.frappe && frappe.set_route) {
			frappe.set_route(route);
		} else {
			window.location.href = route;
		}
		return window;
	};

	// ---- Background preload of the Installations Desk shell ----
	var SHELL_PAGE = "installation-studio";
	var preload_started = false;

	function can_preload_shell() {
		var f = window.frappe;
		if (!f || !f.boot || !f.session || !f.session.user) return false;
		if (f.session.user === "Guest") return false;
		var roles = f.boot.user_roles || f.user_roles || [];
		if (
			roles.indexOf("System Manager") === -1 &&
			roles.indexOf("Installation Manager") === -1
		) {
			return false;
		}
		if (f.pages && f.pages[SHELL_PAGE]) return false;
		if (
			window.location.pathname.indexOf("/desk/installations/" + SHELL_PAGE) === 0
		) {
			return false;
		}
		return !!(
			f.views &&
			f.views.Page &&
			f.model &&
			f.model.with_doctype &&
			f.container &&
			f.call
		);
	}

	function create_shell_page() {
		if (frappe.pages[SHELL_PAGE]) return;
		if (
			window.locals &&
			locals.Page &&
			locals.Page[SHELL_PAGE] &&
			locals.Page[SHELL_PAGE].script
		) {
			try {
				new frappe.views.Page(SHELL_PAGE);
			} catch (e) {
				// Preload is best-effort; a normal click still loads it.
			}
		}
	}

	function preload_shell() {
		if (preload_started || !can_preload_shell()) return;
		preload_started = true;
		try {
			frappe.model.with_doctype("Page", function () {
				if (!can_preload_shell()) return;
				create_shell_page();
				if (frappe.pages[SHELL_PAGE]) return;
				// Mirror pageview.with_page's localStorage cache, but fetch
				// without its freeze overlay so Desk stays usable.
				try {
					var cached = localStorage["_page:" + SHELL_PAGE];
					if (cached && frappe.boot.developer_mode != 1) {
						frappe.model.sync(JSON.parse(cached));
						create_shell_page();
						if (frappe.pages[SHELL_PAGE]) return;
					}
				} catch (e) {
					// fall through to the network fetch
				}
				frappe.call({
					method: "frappe.desk.desk_page.getpage",
					args: { name: SHELL_PAGE },
					callback: function (r) {
						if (r && r.docs && !r.docs._dynamic_page) {
							try {
								localStorage["_page:" + SHELL_PAGE] = JSON.stringify(r.docs);
							} catch (e) {
								// cache is optional
							}
						}
						create_shell_page();
					},
				});
			});
		} catch (e) {
			// best-effort only
		}
	}

	function schedule_preload() {
		var run = function () {
			if (document.visibilityState === "hidden") {
				document.addEventListener("visibilitychange", function on_visible() {
					if (document.visibilityState !== "hidden") {
						document.removeEventListener("visibilitychange", on_visible);
						schedule_preload();
					}
				});
				return;
			}
			preload_shell();
		};
		if (window.requestIdleCallback) {
			window.requestIdleCallback(run, { timeout: 4000 });
		} else {
			window.setTimeout(run, 2000);
		}
	}

	// app_include_js loads in <head>, before frappe.boot exists; poll
	// briefly until Desk is ready, then preload at idle time.
	var preload_tries = 0;
	var preload_timer = window.setInterval(function () {
		preload_tries += 1;
		if (can_preload_shell()) {
			window.clearInterval(preload_timer);
			schedule_preload();
		} else if (preload_tries > 60) {
			window.clearInterval(preload_timer);
		}
	}, 500);
})();
