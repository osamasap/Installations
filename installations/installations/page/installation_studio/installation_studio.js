// Installations Desk shell: one persistent Studio iframe inside Desk.
//
// The real Desk sidebar stays visible. Sidebar items point at this Page
// with a sub-route (schedule / work-orders / reports); this page creates
// the Studio iframe once in on_page_load and then asks the already-loaded
// Studio app to route internally (postMessage -> Vue Router replace), so
// switching sections does not re-bootstrap Studio. Frappe keeps Desk
// pages alive while hidden, so going to the Dashboard and back keeps the
// same iframe and Studio state.
//
// URL mapping (Desk sub-route <-> Studio route):
//   schedule            <-> /schedule
//   work-orders         <-> /work-orders
//   work-orders/<name>  <-> /work-order/<name>   (plural in Desk so the
//   work-orders/new     <-> /work-order/new       Work Orders sidebar
//                                                  item stays lit by prefix)
//   reports[/<slug>]    <-> /reports[/<slug>]
//
// History: sidebar clicks are Desk history entries and Studio answers
// with router.replace; navigation inside Studio pushes an iframe history
// entry and this shell mirrors it into the Desk URL with replaceState.
// Back/Forward therefore traverse joint entries whose Desk and Studio
// URLs already agree.
(function () {
	"use strict";

	var PAGE_NAME = "installation-studio";
	var MESSAGE_SOURCE = "installations-desk-shell";
	var STUDIO_SOURCE = "installations-studio";

	function decode_segment(segment) {
		try {
			return decodeURIComponent(segment);
		} catch (e) {
			return segment;
		}
	}

	function desk_subpath_from_location() {
		var segments = window.location.pathname.split("/").filter(Boolean).map(decode_segment);
		var at = segments.indexOf(PAGE_NAME);
		if (at === -1) return "work-orders";
		return segments.slice(at + 1).join("/") || "work-orders";
	}

	function studio_path_from_desk_subpath(subpath) {
		var clean = String(subpath || "work-orders").replace(/^\/+|\/+$/g, "");
		if (!clean) clean = "work-orders";
		if (clean.indexOf("work-orders/") === 0) {
			return "/work-order/" + clean.slice("work-orders/".length);
		}
		return "/" + clean;
	}

	function desk_subpath_from_studio_path(path) {
		var clean = String(path || "/work-orders").split(/[?#]/)[0].replace(/^\/+|\/+$/g, "");
		if (clean.indexOf("fsm/") === 0) clean = clean.slice(4);
		if (!clean) clean = "work-orders";
		if (clean.indexOf("work-order/") === 0) {
			return "work-orders/" + clean.slice("work-order/".length);
		}
		return clean;
	}

	function title_for_subpath(subpath) {
		if (subpath === "schedule") return __("Installation Schedule");
		if (subpath === "reports" || subpath.indexOf("reports/") === 0) {
			return __("Installation Reports");
		}
		return __("Installation Work Order");
	}

	function inject_css() {
		if (document.getElementById("installations-studio-shell-css")) return;
		var style = document.createElement("style");
		style.id = "installations-studio-shell-css";
		style.textContent = [
			"#page-installation-studio .layout-main-section { padding: 0 !important; }",
			"#page-installation-studio .page-content { padding-bottom: 0 !important; }",
			".installations-studio-shell { position: relative; height: calc(100dvh - 132px); min-height: 420px; background: #fff; }",
			".installations-studio-shell iframe { display: block; width: 100%; height: 100%; border: 0; background: #fff; }",
			".installations-studio-loading { position: absolute; inset: 0; z-index: 2; display: flex; align-items: center; justify-content: center; gap: 10px; background: #fff; color: #6b7280; font-size: 14px; }",
			".installations-studio-spinner { width: 22px; height: 22px; border-radius: 50%; border: 3px solid #dbeafe; border-top-color: #2490ef; animation: installations-studio-spin 0.8s linear infinite; }",
			"@keyframes installations-studio-spin { to { transform: rotate(360deg); } }",
			"@media (max-width: 768px) { .installations-studio-shell { height: calc(100dvh - 118px); min-height: 360px; } }",
		].join("\n");
		document.head.appendChild(style);
	}

	function highlight_sidebar() {
		window.setTimeout(function () {
			if (frappe.app && frappe.app.sidebar && frappe.app.sidebar.highlight_active_item) {
				frappe.app.sidebar.highlight_active_item();
			}
		}, 0);
	}

	function post_to_studio(state, message) {
		if (!state.iframe || !state.iframe.contentWindow) return;
		message.source = MESSAGE_SOURCE;
		state.iframe.contentWindow.postMessage(message, window.location.origin);
	}

	function sync_parent_url(state, studio_full_path) {
		var parts = String(studio_full_path || "/work-orders").match(/^([^?#]*)(\?[^#]*)?(#.*)?$/);
		var subpath = desk_subpath_from_studio_path(parts[1]);
		var url =
			"/desk/installations/" +
			PAGE_NAME +
			"/" +
			subpath.split("/").map(encodeURIComponent).join("/") +
			(parts[2] || "") +
			(parts[3] || "");
		if (window.location.pathname + window.location.search + window.location.hash !== url) {
			window.history.replaceState(window.history.state, "", url);
		}
		state.page.set_title(title_for_subpath(subpath));
		highlight_sidebar();
	}

	function sync_from_route(state) {
		var subpath = desk_subpath_from_location();
		var studio_path = studio_path_from_desk_subpath(subpath);
		state.page.set_title(title_for_subpath(subpath));
		highlight_sidebar();

		if (!state.ready) {
			// The iframe is still bootstrapping. Remember the latest
			// target; the ready handler routes there with replace.
			state.pending_path = studio_path;
			return;
		}
		if (studio_path !== state.last_studio_path) {
			state.pending_path = studio_path;
			post_to_studio(state, { type: "navigate", path: studio_path, mode: "replace" });
		} else {
			// Returning from the Dashboard (or another Desk page): the
			// iframe stayed alive; let Studio/Leaflet recalculate size.
			post_to_studio(state, { type: "shown" });
		}
	}

	frappe.pages[PAGE_NAME].on_page_load = function (wrapper) {
		inject_css();
		var page = frappe.ui.make_app_page({
			parent: wrapper,
			title: title_for_subpath(desk_subpath_from_location()),
			single_column: true,
		});

		var initial_subpath = desk_subpath_from_location();
		var initial_studio_path = studio_path_from_desk_subpath(initial_subpath);

		var container = document.createElement("div");
		container.className = "installations-studio-shell";

		var loading = document.createElement("div");
		loading.className = "installations-studio-loading";
		loading.setAttribute("role", "status");
		loading.setAttribute("aria-live", "polite");
		var spinner = document.createElement("span");
		spinner.className = "installations-studio-spinner";
		var loading_text = document.createElement("span");
		loading_text.textContent = __("Loading...");
		loading.append(spinner, loading_text);

		var iframe = document.createElement("iframe");
		iframe.title = __("Installations");
		iframe.setAttribute("allow", "geolocation; clipboard-write");
		iframe.setAttribute("loading", "eager");
		if ("fetchPriority" in iframe) iframe.fetchPriority = "high";
		// Only carry the Desk query/hash into Studio when this page was
		// created from a shell URL. When the shell is preloaded in the
		// background from another Desk page, that page's query/hash must
		// not leak into the Studio route.
		var on_shell_route =
			window.location.pathname.indexOf("/" + PAGE_NAME) !== -1;
		iframe.src =
			"/fsm" +
			initial_studio_path +
			(on_shell_route ? window.location.search + window.location.hash : "");

		container.append(loading, iframe);
		page.main.append(container);

		var state = {
			page: page,
			wrapper: wrapper,
			iframe: iframe,
			loading: loading,
			ready: false,
			last_studio_path: null,
			pending_path: initial_studio_path,
		};
		wrapper._installations_studio_shell = state;

		iframe.addEventListener("load", function () {
			// If the session expired, Studio redirects the iframe to
			// /login; lift that to the parent instead of showing a
			// login form inside the content area.
			try {
				var path = iframe.contentWindow.location.pathname;
				if (path === "/login" || path.indexOf("/login/") === 0) {
					window.location.href = "/login";
				}
			} catch (e) {
				// Same-origin expected; ignore if the browser blocks it.
			}
		});

		window.addEventListener("message", function (event) {
			if (event.origin !== window.location.origin) return;
			if (!iframe.contentWindow || event.source !== iframe.contentWindow) return;
			var data = event.data || {};
			if (data.source !== STUDIO_SOURCE) return;

			if (data.type === "ready" || data.type === "route-changed" || data.type === "navigated") {
				var was_ready = state.ready;
				state.ready = true;
				loading.style.display = "none";
				if (data.path) {
					state.last_studio_path = String(data.path).split(/[?#]/)[0];
				}
				var route = frappe.get_route ? frappe.get_route() : [];
				var shell_visible =
					(route && route.indexOf(PAGE_NAME) !== -1) ||
					window.location.pathname.indexOf("/" + PAGE_NAME + "/") !== -1 ||
					window.location.pathname.endsWith("/" + PAGE_NAME);
				if (shell_visible && data.fullPath) {
					sync_parent_url(state, data.fullPath);
				}
				if (!was_ready && state.pending_path && state.pending_path !== state.last_studio_path) {
					var target = state.pending_path;
					state.pending_path = null;
					post_to_studio(state, { type: "navigate", path: target, mode: "replace" });
				} else if (state.pending_path === state.last_studio_path) {
					state.pending_path = null;
				}
				return;
			}

			if (data.type === "parent-navigate" && data.path) {
				var target = String(data.path);
				if (target === "/login" || target.indexOf("/login/") === 0 || target.indexOf("/login?") === 0) {
					window.location.href = target;
				} else if (target.indexOf("/desk/") === 0 || target.indexOf("/app/") === 0) {
					frappe.set_route(target);
				}
			}
		});
	};

	frappe.pages[PAGE_NAME].on_page_show = function (wrapper) {
		var state = wrapper._installations_studio_shell;
		if (state) sync_from_route(state);
	};

	frappe.pages[PAGE_NAME].refresh = function (wrapper) {
		var state = wrapper._installations_studio_shell;
		if (state) sync_from_route(state);
	};
})();
