frappe.pages["installation-native-schedule"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Installation Schedule"),
		single_column: true,
	});
	frappe.require(
		[
			"/assets/installations/css/native_screens.css",
			"/assets/installations/css/leaflet.css",
			"/assets/installations/js/native_screens.js",
			"/assets/installations/js/leaflet.js",
		],
		() => render_schedule(page)
	);
};

function render_schedule(page) {
	const N = window.InstallationsNative;
	const root = $('<div class="inst-native inst-schedule"></div>').appendTo(page.main);
	const today = frappe.datetime.get_today();
	const query = new URLSearchParams(window.location.search || "");
	const views = ["map", "calendar", "grid", "timeline", "gantt", "board"];
	const state = {
		// Legacy pre-Studio default: Map first, unless the URL names a view.
		view: views.includes(query.get("view")) ? query.get("view") : "map",
		mode: ["day", "month", "range"].includes(query.get("mode")) ? query.get("mode") : "day",
		day: query.get("day") || today,
		month: query.get("month") || today.slice(0, 7),
		from: query.get("from") || query.get("day") || today,
		to: query.get("to") || query.get("from") || query.get("day") || today,
		status: query.get("status") || "",
		employee: query.get("employee") || query.get("member") || "",
		search: query.get("search") || "",
		events: [],
		resources: [],
		unlocated: [],
		context: {},
		can_reschedule: false,
		map: null,
		markers: {},
		selected_map_order: null,
		gantt_checked: null,
		gantt_search: "",
		gantt_collapsed: new Set(),
	};
	if (!/^\d{4}-\d{2}-\d{2}$/.test(state.day)) state.day = today;
	if (!/^\d{4}-\d{2}$/.test(state.month)) state.month = today.slice(0, 7);
	if (!/^\d{4}-\d{2}-\d{2}$/.test(state.from)) state.from = state.day;
	if (!/^\d{4}-\d{2}-\d{2}$/.test(state.to)) state.to = state.from;
	if (state.mode === "day") state.month = state.day.slice(0, 7);
	let load_marker = 0;
	let people = [];

	// Compact one-line top bar (approved mockup): title + date range +
	// navigation + filters share a single wrapping row, then the view
	// tabs, then the view itself. On phones the same filter controls
	// become the bottom-sheet panel (CSS only, same DOM/handlers).
	root.html(`
		<div class="inst-schedule-topbar">
			<div class="inst-schedule-titleblock">
				<h2 class="inst-native-title">${N.esc(__("Installation Schedule"))}</h2>
				<span class="inst-native-subtitle" data-subtitle></span>
			</div>
			<div class="inst-native-actions">
				<button type="button" class="btn btn-default" data-nav="-1">${N.esc(__("Previous"))}</button>
				<button type="button" class="btn btn-default" data-today>${N.esc(__("Today"))}</button>
				<button type="button" class="btn btn-default" data-nav="1">${N.esc(__("Next"))}</button>
			</div>
			<button type="button" class="btn btn-default inst-schedule-filters-btn" data-filters-btn>${N.esc(__("Filters"))}</button>
			</div>
		<div class="inst-tabs inst-schedule-tabs" role="tablist" aria-label="${N.esc(__("Schedule views"))}">
			${[["map", "Map"], ["calendar", "Calendar"], ["grid", "Grid"], ["timeline", "Team Timeline"], ["gantt", "Resource Gantt"], ["board","Kanban"]]
				.map(([view, label]) => `<button type="button" class="btn btn-default" data-view="${view}" role="tab">${N.esc(__(label))}</button>`)
				.join("")}
		</div>
		<div class="inst-schedule-load-status" data-load-status role="status"></div>
		<div data-body>
			${views.map((view) => `<div class="inst-schedule-pane" data-view-pane="${view}" hidden></div>`).join("")}
		</div>
	`);
	// Same-page view switching: every view keeps its own pane and is
	// re-rendered only when data/filters change, so Map <-> Calendar
	// (and the rest) switch instantly with state, scroll and the
	// already-loaded Leaflet map preserved. No reload, no refetch.
	const dirty_views = new Set(views);
	function pane(view) { return root.find(`[data-view-pane="${view}"]`); }
	function mark_all_dirty() { views.forEach((view) => dirty_views.add(view)); }

	function parse_date(value) { return new Date(`${value}T12:00:00`); }
	function iso(date) {
		return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
	}
	function add_days(value, days) {
		const date = typeof value === "string" ? parse_date(value) : new Date(value);
		date.setDate(date.getDate() + days);
		return iso(date);
	}
	function add_months(month, amount) {
		const [year, month_number] = month.split("-").map(Number);
		const date = new Date(year, month_number - 1 + amount, 1);
		return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
	}
	function last_day(month) {
		const [year, month_number] = month.split("-").map(Number);
		return iso(new Date(year, month_number, 0));
	}
	function display_month() { return state.mode === "month" ? state.month : state.day.slice(0, 7); }
	function effective_range() {
		if (state.mode === "month") return [`${state.month}-01`, last_day(state.month)];
		if (state.mode === "range") return [state.from, state.to];
		return [state.day, state.day];
	}
	function write_url() {
		const params = new URLSearchParams();
		params.set("view", state.view);
		params.set("mode", state.mode);
		params.set("day", state.day);
		if (state.mode === "month") params.set("month", state.month);
		if (state.mode === "range") { params.set("from", state.from); params.set("to", state.to); }
		if (state.employee) params.set("employee", state.employee);
		if (state.status) params.set("status", state.status);
		if (state.search) params.set("search", state.search);
		window.history.replaceState(null, "", `${window.location.pathname}?${params.toString()}`);
	}
	function update_filter_inputs() {
		const n = [state.search, state.status, state.employee].filter(Boolean).length;
		root.find("[data-filters-btn]").text(__("Filters") + (n ? " (" + n + ")" : ""));
	}
	function team_label(person) { return person.employee_label || person.employee_name || person.employee || ""; }
	function team_names(event) { return (event.team || []).map(team_label).filter(Boolean).join(", "); }
	function time_range(event) {
		if (!event.scheduled_start_time && !event.scheduled_end_time) return N.esc(__("Time not set"));
		return `<span class="inst-time-range" dir="ltr">${N.esc(event.scheduled_start_time || "")}${event.scheduled_end_time ? ` - ${N.esc(event.scheduled_end_time)}` : ""}</span>`;
	}
	function minutes(value) {
		const [hour, minute] = String(value || "09:00").split(":").map(Number);
		return hour * 60 + (minute || 0);
	}
	function time_label(value) {
		return `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;
	}
	function status_color(status, gantt) {
		if (gantt) {
			return { Open: "#d97706", Assigned: "#d97706", "In Progress": "#2563eb", "Done - Pending Approval": "#16a34a", Closed: "#16a34a", Cancelled: "#9ca3af" }[status] || "#2490ef";
		}
		return { Open: "#64748b", Assigned: "#2563eb", "In Progress": "#ea580c", "Done - Pending Approval": "#9333ea", Closed: "#16a34a", Cancelled: "#9ca3af" }[status] || "#2490ef";
	}
	function visible_events() {
		const term = state.search.trim().toLocaleLowerCase(frappe.boot.lang || undefined);
		return state.events.filter((event) => {
			if (event.status==="Cancelled" && state.view!=="map") return false;
			if (state.employee && !(event.team || []).some((person) => person.employee === state.employee)) return false;
			if (state.status === "active" && ["Closed", "Cancelled"].includes(event.status)) return false;
			if (state.status && state.status !== "active" && event.status !== state.status) return false;
			if (!term) return true;
			const haystack = [
				event.name, event.customer, event.customer_address, event.customer_phone,
				event.service_item_name, event.service_item, event.sales_order,
				...(event.team || []).flatMap((person) => [person.employee, person.employee_name, team_label(person)]),
			].join(" ").toLocaleLowerCase(frappe.boot.lang || undefined);
			return haystack.includes(term);
		});
	}
	function bind_open(scope) {
		(scope || root).find("[data-work-order]").off("click.instSchedule").on("click.instSchedule", function () {
			if ($(this).data("dragged")) return;
			N.open_work_order($(this).attr("data-work-order"));
		});
	}
	function legend_html(items) {
		return `<div class="inst-schedule-legend">${items.map(([color, label]) => `<span><i style="background:${color}"></i>${N.esc(label)}</span>`).join("")}</div>`;
	}
	function localize_leaflet_controls(container) {
		const zoom_in = container.querySelector(".leaflet-control-zoom-in");
		const zoom_out = container.querySelector(".leaflet-control-zoom-out");
		if (zoom_in) { zoom_in.title = __("Zoom in"); zoom_in.setAttribute("aria-label", __("Zoom in")); }
		if (zoom_out) { zoom_out.title = __("Zoom out"); zoom_out.setAttribute("aria-label", __("Zoom out")); }
	}

	async function reschedule(event, date, start, end) {
		const facts = [
			[__("Work Order"), event.name],
			[__("Customer"), event.customer || "-"],
			[__("Date"), date],
			[__("Time"), `${start} - ${end}`],
		];
		const message =
			`<p><strong>${N.esc(__("Reschedule this work order?"))}</strong></p><ul>` +
			facts.map(([label, value]) => `<li><strong>${N.esc(label)}:</strong> ${N.esc(value)}</li>`).join("") +
			"</ul>";
		const confirmed = await new Promise((resolve) =>
			frappe.confirm(message, () => resolve(true), () => resolve(false), __("Confirm"), __("Cancel"))
		);
		if (!confirmed) { dirty_views.add(state.view); render_view(); return; }
		const args = { work_order: event.name, scheduled_date: date, start_time: start, end_time: end };
		let response = await frappe.call({ method: `${N.api}.reschedule_work_order`, args });
		if (response.message && !response.message.ok) {
			const lines = (response.message.conflicts || []).map((conflict) => {
				const who = (conflict.members || [])
					.map((member) => `${team_label(member)} (${__(member.role || "")})`)
					.join(", ");
				return `${who} ${__("is already booked at this time")}: ${conflict.work_order} ${conflict.start_time || ""} - ${conflict.end_time || ""}`;
			});
			const overlap_confirmed = await new Promise((resolve) =>
				frappe.confirm(
					`${lines.join("<br>")}<br>${N.esc(__("Move anyway?"))}`,
					() => resolve(true),
					() => resolve(false),
					__("Confirm"),
					__("Cancel")
				)
			);
			if (!overlap_confirmed) { dirty_views.add(state.view); render_view(); return; }
			response = await frappe.call({
				method: `${N.api}.reschedule_work_order`,
				args: { ...args, allow_conflict: 1 },
			});
		}
		frappe.show_alert({ message: __("Work order moved"), indicator: "green" });
		load();
	}

	function map_list_item(event) {
		const located = Boolean(event.coordinates);
		return `<li data-map-order="${N.esc(event.name)}" tabindex="0" class="${located ? "inst-row-located" : "inst-row-unlocated"}">
			<div class="inst-schedule-wo-name">${located ? `<a class="inst-location-pin" href="https://www.google.com/maps/dir/?api=1&destination=${event.coordinates.lat},${event.coordinates.lng}" target="_blank" rel="noopener" data-location-link title="${N.esc(__("Open location"))}" aria-label="${N.esc(__("Open location"))}">` : `<span class="inst-location-missing" title="${N.esc(__("Without location"))}">`}${located ? "<svg viewBox='0 0 24 24' width='18' height='18' fill='currentColor' aria-hidden='true'><path d='M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z'/></svg>" : "✕"}${located ? "</a>" : "</span>"} ${N.esc(event.name)}</div>
			<div class="inst-schedule-wo-meta">${N.esc(event.customer || "")}${event.scheduled_date ? ` · ${N.esc(N.date_label(event.scheduled_date))}` : ""}</div>
			${event.customer_phone ? `<div class="inst-schedule-wo-meta" dir="ltr">${N.esc(event.customer_phone)}</div>` : ""}
			${event.customer_address ? `<div class="inst-schedule-wo-meta">${N.esc(event.customer_address)}</div>` : ""}
			${event.installation_count ? `<div class="inst-schedule-wo-meta">${N.esc(event.installation_count)} ${N.esc(__("air conditioners"))}</div>` : ""}
			${event.service_item_name ? `<div class="inst-schedule-wo-meta">${N.esc(event.service_item_name)}</div>` : ""}
			${team_names(event) ? `<div class="inst-schedule-wo-meta">${N.esc(team_names(event))}</div>` : ""}
			${N.status_pill(event.status)}
		</li>`;
	}

	function render_map() {
		const events = visible_events();
		const located = events.filter((event) => event.coordinates);
		const unlocated = events.filter((event) => !event.coordinates);
		const body = pane("map");
		if (state.map && state.syncPins && body.find("[data-map]")[0] === state.map.getContainer()) {
			state.syncPins(events);
			return;
		}
		body.html(`
			<div class="inst-schedule-map-wrap">
				<aside class="inst-schedule-map-panel">
					<div class="inst-schedule-map-panel-head">
						<strong>${N.esc(__("Work Orders"))}</strong>
						<span class="inst-schedule-count-badge">${events.length}</span>
					</div>
					${legend_html([...["Open", "Assigned", "In Progress", "Done - Pending Approval", "Closed","Cancelled"].map((status) => [status_color(status), __(status)]), ["#1a7f37", __("On the map")], ["#c0392b", __("Without location")]])}
					<ul class="inst-schedule-map-list">${events.map(map_list_item).join("")}</ul>
					${events.length ? "" : `<div class="inst-empty">${N.esc(__("No work orders in this range."))}</div>`}
				</aside>
				<div class="inst-schedule-map-stage">
					<div class="inst-map" data-map></div>
					${unlocated.length ? `<button type="button" class="inst-schedule-unlocated" data-unlocated data-unlocated-names="${N.esc(unlocated.map((event) => event.name).join(","))}" title="${N.esc(__("Show work orders without a location"))}">${unlocated.length} ${N.esc(__("work order(s) without location"))}</button>` : ""}
					<div class="inst-schedule-map-sheet">
						<ul data-map-sheet-list hidden>${events.map(map_list_item).join("")}</ul>
						<button type="button" data-map-sheet-toggle aria-expanded="false">${events.length} ${N.esc(__("work order(s)"))} ▾</button>
					</div>
				</div>
			</div>
		`);
		const sheet_list = body.find("[data-map-sheet-list]");
		const sheet_toggle = body.find("[data-map-sheet-toggle]");
		sheet_toggle.on("click", function (event) {
			event.stopPropagation();
			const open = sheet_list.prop("hidden");
			sheet_list.prop("hidden", !open);
			$(this).attr("aria-expanded", String(open));
		});
		if (!window.L) {
			body.find("[data-map]").html(`<div class="inst-empty">${N.esc(__("Map is unavailable."))}</div>`);
			return;
		}
		const saved_map_view = null;
		state.saved_map_view = null;
		if (state.map) { state.map.remove(); state.map = null; }
		// Online OpenStreetMap tiles, Cairo and Giza only. The frame is
		// slightly larger than the spread of all displayed pins.
		const cairo_giza_bounds = window.L.latLngBounds([29.8, 30.9], [30.25, 31.65]);
		// Empty-map default frame: Giza and 6th of October.
		const giza_october_bounds = window.L.latLngBounds([29.85, 30.85], [30.10, 31.25]);
		// Pan bounds are padded beyond Cairo/Giza so a pin near the
		// edge (e.g. October) can sit exactly at the screen center at
		// selection zoom. Framing and the default view stay clipped
		// to Cairo/Giza itself.
		const pan_bounds = cairo_giza_bounds.pad(0.3);
		const map = window.L.map(body.find("[data-map]")[0], {
			center: [29.975, 31.05],
			zoom: 11,
			minZoom: 9,
			maxZoom: 19,
			maxBounds: pan_bounds,
			maxBoundsViscosity: 1.0,
		});
		state.map = map;
		let tile_errors = 0;
		const tiles = window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
			minZoom: 9,
			maxZoom: 19,
			attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
		});
		tiles.on("tileerror", () => {
			tile_errors += 1;
			if (tile_errors === 3) {
				frappe.show_alert({
					message: __("Map tiles are unavailable; the list remains available."),
					indicator: "orange",
				});
			}
		});
		tiles.addTo(map);
		localize_leaflet_controls(body.find("[data-map]")[0]);
		state.markers = {};
		const pin_width = window.matchMedia("(max-width: 640px)").matches ? 42 : 36;
		const pin_height = window.matchMedia("(max-width: 640px)").matches ? 30 : 26;
		function iconFor(event) {
			const color = status_color(event.status);
			const icon = window.L.divIcon({
				className: "",
				html: `<div class="inst-schedule-pin-wrap">
					<div class="inst-schedule-pin" style="width:${pin_width}px;height:${pin_height}px" aria-hidden="true"><svg viewBox="0 0 36 26" width="${pin_width}" height="${pin_height}" focusable="false"><path d="M3 4c6-3 11 2.6 18 0 4-1.5 8-1.6 12 0v16c-7 3-12-2.6-19 0-4 1.5-7.6 1.6-11 0z" fill="${color}" stroke="#fff" stroke-width="2" stroke-linejoin="round"/></svg></div>
					<div class="inst-schedule-pin-label"><b>${N.esc(event.name)}</b><span>${N.esc(event.customer || "")}</span>${event.installation_count ? `<span class="inst-schedule-pin-ac">${N.esc(event.installation_count)} ${N.esc(__("air conditioners"))}</span>` : ""}</div>
				</div>`,
				iconSize: [180, pin_height + 48],
				iconAnchor: [90, pin_height],
			});
			return icon;
		}
		const last = new Map();
		state.syncPins = function (rows) {
			const current = new Set(rows.map(e => e.name));
			if (!current.has(state.selected_map_order)) state.selected_map_order = null;
			const pins = new Set(rows.filter(e => e.coordinates).map(e => e.name));
			for (const [name, marker] of Object.entries(state.markers)) {
				if (!pins.has(name)) { marker.remove(); delete state.markers[name]; }
			}
			const changed = new Set();
			for (const e of rows) {
				const key = JSON.stringify(e);
				if (last.get(e.name) === key) continue;
				last.set(e.name,key);
				changed.add(e.name);
				if (!e.coordinates) continue;
				const point = L.latLng(e.coordinates.lat, e.coordinates.lng);
				let marker = state.markers[e.name];
				const iconKey = JSON.stringify([e.status,e.customer,e.installation_count]);
				if (!marker) {
					marker = L.marker(point,{icon:iconFor(e)}).addTo(map);
					state.markers[e.name] = marker;
					marker.on("click", () => {
						if (state.selected_map_order !== e.name) return select_map_order(e.name,true);
						const pos = marker.getLatLng();
						window.open("https://www.google.com/maps/dir/?api=1&destination="+pos.lat+","+pos.lng+"&travelmode=driving&dir_action=navigate","_blank","noopener");
					});
				} else {
					if (!marker.getLatLng().equals(point)) marker.setLatLng(point);
					if (marker._instStyle !== iconKey) marker.setIcon(iconFor(e));
				}
				marker._instStyle = iconKey;
				marker.getElement()?.classList.toggle("selected",state.selected_map_order===e.name);
			}
			for (const name of last.keys()) if (!current.has(name)) last.delete(name);
			body.find(".inst-schedule-map-list,[data-map-sheet-list]").each(function(){
				const list = this;
				const old = new Map([...list.children].map(li=>[li.dataset.mapOrder,li]));
				for (const [name,li] of old) if (!current.has(name)) li.remove();
				rows.forEach((e,i)=>{
					let li = old.get(e.name);
					if (!li || changed.has(e.name)) {
						const node = $(map_list_item(e))[0];
						if (li) li.replaceWith(node);
						li=node;
					}
					if (list.children[i]!==li) list.insertBefore(li,list.children[i]||null);
					li.classList.toggle("selected",e.name===state.selected_map_order);
				});
			});
			body.find(".inst-schedule-count-badge").text(rows.length);
			sheet_toggle.text(rows.length+" "+__("work order(s)")+" ▾");
			const panel=body.find(".inst-schedule-map-panel");
			panel.find(".inst-empty").remove();
			if (!rows.length) $("<div class='inst-empty'>").text(__("No work orders in this range.")).appendTo(panel);
			const missing=rows.filter(e=>!e.coordinates).map(e=>e.name);
			let chip=body.find("[data-unlocated]");
			if (!missing.length) chip.remove();
			else {
				if (!chip.length) chip=$('<button type="button" class="inst-schedule-unlocated" data-unlocated></button>').appendTo(body.find(".inst-schedule-map-stage"));
				chip.attr("data-unlocated-names",missing.join(",")).text(missing.length+" "+__("work order(s) without location"));
			}
		};
		state.syncPins(events);
		const fit=L.control({position:"topright"});
		fit.onAdd=()=>{
			const btn=L.DomUtil.create("button","btn btn-default btn-sm");
			btn.type="button";btn.textContent=__("Show all pins");
			L.DomEvent.disableClickPropagation(btn);
			btn.onclick=()=>{
				const points=Object.values(state.markers).map(m=>m.getLatLng());
				map.fitBounds(points.length?L.latLngBounds(points):giza_october_bounds,{padding:[65,65],maxZoom:14});
			};
			return btn;
		};
		fit.addTo(map);
		// Incremented on every selection click so a still-pending
		// initial fit-all frame can never override the user's click.
		let map_frame_token = 0;
		// Fly so the pin itself ends up exactly at the screen center.
		// maxBounds is disabled during the flight: Leaflet otherwise
		// limits the center so the whole viewport stays inside the
		// bounds, which moves the final center away from an edge pin
		// (or snaps back after arrival). Restoring the padded pan
		// bounds after arrival does not move the map, and the padding
		// is wide enough that later zoom/setView keeps an in-bounds
		// pin centered at selection zoom.
		function fly_to_pin(latlng) {
			map_frame_token += 1;
			const token = map_frame_token;
			map.stop();
			map.options.maxBounds = null;
			let restored = false;
			const restore_bounds = () => {
				if (restored || token !== map_frame_token) return;
				restored = true;
				map.options.maxBounds = pan_bounds;
			};
			map.once("moveend", restore_bounds);
			// Fallback if no moveend fires (already at the pin).
			setTimeout(restore_bounds, 1200);
			map.flyTo(latlng, 14, { duration: 0.8 });
		}
		function select_map_order(name, fly) {
			state.selected_map_order = name;
			Object.entries(state.markers).forEach(([marker_name, marker]) => {
				const element = marker.getElement();
				if (element) element.classList.toggle("selected", marker_name === name);
			});
			body.find("[data-map-order]").removeClass("selected");
			body.find(`[data-map-order="${CSS.escape(name)}"]`).addClass("selected");
			const marker = state.markers[name];
			if (fly && marker) fly_to_pin(marker.getLatLng());
		}
		body.off(".instMap").on("click.instMap keydown.instMap","[data-map-order]",function(event) {
			if ($(event.target).closest("a").length) return;
			if (event.type === "keydown" && !["Enter", " "].includes(event.key)) return;
			event.preventDefault();
			select_map_order($(this).attr("data-map-order"), true);
			sheet_list.prop("hidden", true);
			sheet_toggle.attr("aria-expanded", "false");
		});
		// Highlight a previously selected order without moving the
		// frame: opening/returning to the map always shows every pin.
		if (state.selected_map_order && state.markers[state.selected_map_order]) {
			select_map_order(state.selected_map_order, false);
		}
		// Frame ALL displayed pins (including edge pins just outside
		// Cairo/Giza, e.g. 6th of October) tightly: bounds expanded
		// 8% plus 60x50px padding, so pins take almost the whole
		// map frame with only a small margin and labels stay visible.
		// No clipping to Cairo/Giza. Size first so the fit uses the
		// real map box. This initial frame is cancelled if the user
		// selects an order before it runs, and it never runs again
		// after a selection click or manual zoom/pan.
		const initial_frame_token = map_frame_token;
		requestAnimationFrame(() => {
			if (state.map !== map || map_frame_token !== initial_frame_token) return;
			map.invalidateSize({ pan: false });
			if (saved_map_view) {
				// Realtime refresh: keep the viewer's zoom/pan exactly;
				// only flag pins that landed outside the current view.
				map.setView(saved_map_view.center, saved_map_view.zoom, { animate: false });
				const outside = located.some((event) =>
					!saved_map_view.bounds.contains([event.coordinates.lat, event.coordinates.lng]));
				if (outside) {
					frappe.show_alert({
						message: __("A work order was updated outside the current map view."),
						indicator: "blue",
					});
				}
			} else if (located.length) {
				const framed = window.L.latLngBounds(
					located.map((event) => [event.coordinates.lat, event.coordinates.lng])
				).pad(0.08);
				map.fitBounds(framed, { padding: [60, 50], maxZoom: 14 });
			} else {
				// Nothing displayed: frame Giza and 6th of October.
				map.fitBounds(giza_october_bounds, { padding: [20, 20] });
			}
		});
	}

	function calendar_card(event) {
		return `<button type="button" class="inst-schedule-card" data-work-order="${N.esc(event.name)}">
			<strong>${N.esc(event.customer || event.name)}</strong>
			<small>${N.esc(event.name)} · ${time_range(event)} · ${N.esc(__(event.status))}</small>
			${team_names(event) ? `<small>${N.esc(team_names(event))}</small>` : ""}
		</button>`;
	}

	function render_calendar() {
		const events = visible_events();
		const month = display_month();
		const [year, month_number] = month.split("-").map(Number);
		const first = new Date(year, month_number - 1, 1);
		const language = frappe.boot.lang || undefined;
		const month_label = first.toLocaleDateString(language, { year: "numeric", month: "long" });
		const weekday = new Intl.DateTimeFormat(language, { weekday: "short" });
		const day_label = new Intl.DateTimeFormat(language, { weekday: "short", day: "numeric", month: "short" });
		const by_day = {};
		events.forEach((event) => {
			(by_day[event.scheduled_date] = by_day[event.scheduled_date] || []).push(event);
		});
		let cells = "";
		for (let i = 0; i < 7; i += 1) {
			cells += `<span class="inst-schedule-weekday">${N.esc(weekday.format(new Date(2026, 0, 3 + i)))}</span>`;
		}
		const leading_blanks = (first.getDay() + 1) % 7;
		for (let i = 0; i < leading_blanks; i += 1) cells += '<span class="inst-schedule-calendar-blank"></span>';
		const days = new Date(year, month_number, 0).getDate();
		for (let day = 1; day <= days; day += 1) {
			const key = `${month}-${String(day).padStart(2, "0")}`;
			const count = (by_day[key] || []).length;
			cells += `<button type="button" class="inst-schedule-calendar-day ${count ? "has-work" : ""} ${key === today ? "today" : ""} ${state.day === key ? "selected" : ""}" data-calendar-day="${key}" aria-pressed="${state.day === key}" aria-label="${N.esc(N.date_label(key))}${count ? ` · ${count} ${N.esc(__("work order(s)"))}` : ""}">
				<span class="inst-schedule-day-num">${day}</span>
				${count ? `<small class="inst-schedule-day-count">${new Intl.NumberFormat(language).format(count)}</small>` : ""}
			</button>`;
		}
		// Complete the final week so every row has seven equal cells.
		const trailing_blanks = (7 - ((leading_blanks + days) % 7)) % 7;
		for (let i = 0; i < trailing_blanks; i += 1) cells += '<span class="inst-schedule-calendar-blank"></span>';
		const selected = events.filter((event) => event.scheduled_date === state.day);
		pane(state.view).html(`
			<div class="inst-schedule-calendar-wrap">
				<aside class="inst-schedule-calendar-panel">
					<div class="inst-schedule-calendar-panel-head">
						<h3>${N.esc(day_label.format(parse_date(state.day)))}</h3>
						<span class="inst-schedule-count-badge">${selected.length}</span>
					</div>
					<div class="inst-schedule-card-list">
						${selected.length ? selected.map(calendar_card).join("") : `<p class="inst-empty">${N.esc(__("No work orders scheduled for this day"))}</p>`}
					</div>
				</aside>
				<div class="inst-schedule-calendar-main">
					<h3>${N.esc(month_label)}</h3>
					<div class="inst-schedule-calendar">${cells}</div>
				</div>
			</div>
		`);
		const body = pane(state.view);
		bind_open(body);
		body.find("[data-calendar-day]").on("click", function () {
			state.day = $(this).attr("data-calendar-day");
			if (state.mode === "day") {
				state.month = state.day.slice(0, 7);
				load();
			} else {
				write_url();
				update_filter_inputs();
				mark_all_dirty();
				render_view();
			}
		});
	}

	function render_grid() {
		const events = visible_events();
		if (!events.length) {
			pane(state.view).html(
				`<div class="inst-empty">${N.esc(__("No work orders available in this period"))}</div>`
			);
			return;
		}
		const day_format = new Intl.DateTimeFormat(frappe.boot.lang || undefined, {
			weekday: "short", day: "numeric", month: "short",
		});
		pane(state.view).html(`
			<div class="inst-table-wrap"><table class="table table-hover inst-schedule-grid">
				<thead><tr>
					<th>${N.esc(__("Date"))}</th><th>${N.esc(__("Work Order"))}</th>
					<th>${N.esc(__("Customer"))}</th><th>${N.esc(__("Scheduled Start Time"))}</th>
					<th>${N.esc(__("Status"))}</th><th>${N.esc(__("Team"))}</th>
				</tr></thead>
				<tbody>${events.map((event) => `<tr data-work-order="${N.esc(event.name)}">
					<td>${N.esc(day_format.format(parse_date(event.scheduled_date)))}</td>
					<td><strong>${N.esc(event.name)}</strong></td>
					<td>${N.esc(event.customer || "")}</td>
					<td>${time_range(event)}</td>
					<td>${N.status_pill(event.status)}</td>
					<td>${N.esc(team_names(event))}</td>
				</tr>`).join("")}</tbody>
			</table></div>
		`);
		bind_open(pane(state.view));
	}

	function grouped_team_events(events) {
		const grouped = new Map();
		events.forEach((event) => {
			const people = event.team && event.team.length
				? event.team
				: [{ employee: "", employee_name: __("Unassigned"), employee_label: __("Unassigned"), role: "" }];
			people.forEach((person) => {
				const id = person.employee || "";
				if (!grouped.has(id)) {
					grouped.set(id, {
						id,
						name: team_label(person),
						role: person.role || "",
						designation: person.designation || "",
						events: [],
					});
				}
				grouped.get(id).events.push(event);
			});
		});
		return [...grouped.values()];
	}

	function bind_pointer_drag(bar, track, on_move, on_drop, event) {
		if (!state.can_reschedule) {
			bar.addEventListener("click", () => N.open_work_order(event.name));
			return;
		}
		let dragging = false;
		let moved = false;
		let start_x = 0;
		bar.addEventListener("pointerdown", (pointer) => {
			pointer.preventDefault();
			bar.setPointerCapture(pointer.pointerId);
			dragging = true;
			moved = false;
			start_x = pointer.clientX;
		});
		bar.addEventListener("pointermove", (pointer) => {
			if (!dragging) return;
			const rtl = document.documentElement.dir === "rtl";
			const delta = rtl ? start_x - pointer.clientX : pointer.clientX - start_x;
			if (Math.abs(delta) > 3) moved = true;
			on_move(delta, track.getBoundingClientRect().width || 1);
		});
		bar.addEventListener("pointerup", () => {
			if (!dragging) return;
			dragging = false;
			if (!moved) N.open_work_order(event.name);
			else on_drop();
		});
		bar.addEventListener("pointercancel", () => {
			dragging = false;
			dirty_views.add(state.view);
			render_view();
		});
	}

	function timeline_legend() {
		return legend_html([
			["#ea580c", __("In Progress")],
			["#9333ea", __("Done - Pending Approval")],
			["#2563eb", __("Open")],
			["#16a34a", __("Closed")],
		]);
	}

	function railDate(date) {
		const day=parse_date(date);
		return '<b>'+day.getDate()+'</b><small>'+N.esc(day.toLocaleDateString(frappe.boot.lang || "en",{weekday:"short",month:"short"}))+'</small>';
	}
	function railLabel(event) {
		return '<strong dir="auto">'+N.esc(event.customer || event.name)+'</strong><small dir="ltr">'+N.esc(event.name.replace(/^WO-\d{4}-/,"#"))+' · '+N.esc((event.scheduled_start_time || "").slice(0,5))+'</small>';
	}
	function focusRail(body) {
		const box=body.find(".inst-schedule-gantt")[0];
		if (!box) return;
		const bars=[...box.querySelectorAll(".inst-schedule-gantt-bar")];
		const start=Math.min(...bars.map(b=>parseFloat(b.style.insetInlineStart)));
		if (isFinite(start)) {
			const width=box.querySelector(".inst-schedule-gantt-track")?.offsetWidth || 0;
			box.scrollLeft=(getComputedStyle(box).direction==="rtl"?-1:1)*Math.max(0,width*start/100);
		}
	}
	function render_timeline() {
		let events = visible_events();
		if (state.mode === "day") events = events.filter((event) => event.scheduled_date === state.day);
		if (!events.length) {
			pane(state.view).html(
				`<div class="inst-empty">${N.esc(__(state.mode === "day" ? "No work orders scheduled for this day" : "No work orders available in this period"))}</div>`
			);
			return;
		}
		if (state.mode !== "day") {
			render_timeline_days(events);
			return;
		}
		let low = 8 * 60;
		let high = 18 * 60;
		events.forEach((event) => {
			const start = minutes(event.scheduled_start_time);
			const end = minutes(event.scheduled_end_time);
			if (end > start) {
				low = Math.min(low, Math.floor(start / 60) * 60);
				high = Math.max(high, Math.ceil(end / 60) * 60);
			}
		});
		const span = high - low;
		const position = (value) => Math.max(0, Math.min(100, ((value - low) / span) * 100));
		const groups = grouped_team_events(events);
		let ruler = "";
		for (let hour = low; hour <= high; hour += 60) {
			ruler += `<span style="inset-inline-start:${position(hour)}%" dir="ltr">${time_label(hour)}</span>`;
		}
		const body = pane(state.view);
		body.html(`
			<div class="inst-schedule-gantt"><div class="inst-schedule-gantt-inner" style="min-width:${180+span*2.6}px">
				<div class="inst-schedule-gantt-row inst-schedule-gantt-head">
					<div class="inst-schedule-gantt-member">${N.esc(__("Team"))}</div>
					<div class="inst-schedule-gantt-ruler">${ruler}</div>
				</div>
				${groups.map((group) => `<div class="inst-schedule-gantt-row">
					<div class="inst-schedule-gantt-member">${N.esc(group.name)}${group.role ? `<small>${N.esc(__(group.role))}</small>` : ""}</div>
					<div class="inst-schedule-gantt-track" style="min-height:${group.events.length*58+16}px" data-timeline-track>
						${Array.from({ length: (high - low) / 60 + 1 }, (_, i) => `<i style="inset-inline-start:${position(low + i * 60)}%"></i>`).join("")}
						${group.events.map((event,slot) => {
							const start = minutes(event.scheduled_start_time);
							const end = minutes(event.scheduled_end_time);
							if (end <= start) return "";
							return `<div class="inst-schedule-gantt-bar" role="link" tabindex="0" data-timeline-bar="${N.esc(event.name)}"
								style="top:${8+slot*58}px;inset-inline-start:${position(Math.max(low, start))}%;width:${Math.max(2, position(Math.min(high, end)) - position(Math.max(low, start)))}%;--bar:${status_color(event.status)}"
								title="${N.esc([event.name, event.customer || "", `${event.scheduled_start_time} - ${event.scheduled_end_time}`, __(event.status)].join(" · "))}">${railLabel(event)}</div>`;
						}).join("")}
					</div>
				</div>`).join("")}
			</div></div>
			${timeline_legend()}
		`);
		body.find("[data-timeline-bar]").each(function () {
			const bar = this;
			const event = events.find((row) => row.name === bar.getAttribute("data-timeline-bar"));
			const track = bar.closest("[data-timeline-track]");
			const start = minutes(event.scheduled_start_time);
			const duration = Math.max(15, minutes(event.scheduled_end_time) - start);
			let moved_start = start;
			bind_pointer_drag(
				bar,
				track,
				(delta, width) => {
					moved_start = Math.max(
						low,
						Math.min(high - duration, Math.round((start + (delta / width) * span) / 15) * 15)
					);
					bar.style.insetInlineStart = `${position(moved_start)}%`;
				},
				() => {
					if (moved_start === start) { dirty_views.add(state.view); render_view(); }
					else reschedule(event, event.scheduled_date, time_label(moved_start), time_label(moved_start + duration));
				},
				event
			);
			bar.addEventListener("keydown", (keyboard) => {
				if (["Enter", " "].includes(keyboard.key)) {
					keyboard.preventDefault();
					N.open_work_order(event.name);
				}
			});
		});
	}

	function render_timeline_days(events) {
		const [from, to] = effective_range();
		const day_count = Math.round((parse_date(to) - parse_date(from)) / 86400000) + 1;
		const day_width = 100 / day_count;
		const day_index = (date) => Math.round((parse_date(date) - parse_date(from)) / 86400000);
		const groups = grouped_team_events(events);
		let ruler = "";
		for (let i = 0; i < day_count; i += 1) {
			const date = add_days(from, i);
			ruler += `<span style="inset-inline-start:${i * day_width}%" title="${N.esc(N.date_label(date))}">${railDate(date)}</span>`;
		}
		const body = pane(state.view);
		body.html(`
			<div class="inst-schedule-gantt"><div class="inst-schedule-gantt-inner" style="min-width:${Math.max(860, 180 + day_count * 158)}px">
				<div class="inst-schedule-gantt-row inst-schedule-gantt-head">
					<div class="inst-schedule-gantt-member">${N.esc(__("Team"))}</div>
					<div class="inst-schedule-gantt-ruler">${ruler}</div>
				</div>
				${groups.map((group) => {
					const by_day = {};
					group.events.forEach((event) => {
						(by_day[event.scheduled_date] = by_day[event.scheduled_date] || []).push(event);
					});
					const height = Math.max(1,...Object.values(by_day).map(day=>day.length))*58+14;
					const bars = Object.entries(by_day).flatMap(([date, day_events]) => {
						const index = day_index(date);
						if (index < 0 || index >= day_count) return [];
						const sorted = [...day_events].sort((a, b) =>
							`${a.scheduled_start_time}${a.name}`.localeCompare(`${b.scheduled_start_time}${b.name}`)
						);
						return sorted.map((event, offset) => {
							const width = day_width;
							return `<div class="inst-schedule-gantt-bar" role="link" tabindex="0" data-timeline-day-bar="${N.esc(event.name)}" data-day-index="${index}"
								style="inset-inline-start:${index * day_width}%;width:calc(${width}% - 6px);top:${8+offset*58}px;--bar:${status_color(event.status)}"
								title="${N.esc([event.name, event.customer || "", event.scheduled_date, __(event.status)].join(" · "))}">${railLabel(event)}</div>`;
						});
					}).join("");
					return `<div class="inst-schedule-gantt-row">
						<div class="inst-schedule-gantt-member">${N.esc(group.name)}${group.role ? `<small>${N.esc(__(group.role))}</small>` : ""}</div>
						<div class="inst-schedule-gantt-track" style="min-height:${height}px" data-timeline-track>
							${Array.from({ length: day_count }, (_, i) => `<i style="inset-inline-start:${i * day_width}%"></i>`).join("")}
							${bars}
						</div>
					</div>`;
				}).join("")}
			</div></div>
			${timeline_legend()}
		`);
		focusRail(body);
		body.find("[data-timeline-day-bar]").each(function () {
			const bar = this;
			const event = events.find((row) => row.name === bar.getAttribute("data-timeline-day-bar"));
			const track = bar.closest("[data-timeline-track]");
			const start_index = Number(bar.getAttribute("data-day-index"));
			const original_start = bar.style.insetInlineStart;
			let moved_index = start_index;
			bind_pointer_drag(
				bar,
				track,
				(delta, width) => {
					moved_index = Math.max(
						0,
						Math.min(day_count - 1, start_index + Math.round(delta / (width / day_count)))
					);
					bar.style.insetInlineStart = `${moved_index * day_width}%`;
				},
				() => {
					if (moved_index === start_index) {
						bar.style.insetInlineStart = original_start;
						dirty_views.add(state.view);
						render_view();
					} else {
						reschedule(event, add_days(from, moved_index), event.scheduled_start_time, event.scheduled_end_time);
					}
				},
				event
			);
			bar.addEventListener("keydown", (keyboard) => {
				if (["Enter", " "].includes(keyboard.key)) {
					keyboard.preventDefault();
					N.open_work_order(event.name);
				}
			});
		});
	}

	function conflict_orders(events) {
		const bad = new Set();
		const by_employee_day = new Map();
		events.forEach((event) => {
			(event.team || []).forEach((person) => {
				const key = `${person.employee}|${event.scheduled_date}`;
				if (!by_employee_day.has(key)) by_employee_day.set(key, []);
				by_employee_day.get(key).push(event);
			});
		});
		by_employee_day.forEach((orders) => {
			const sorted = [...orders].sort((a, b) => minutes(a.scheduled_start_time) - minutes(b.scheduled_start_time));
			for (let i = 0; i < sorted.length; i += 1) {
				for (let j = i + 1; j < sorted.length; j += 1) {
					if (minutes(sorted[j].scheduled_start_time) < minutes(sorted[i].scheduled_end_time)) {
						bad.add(sorted[i].name);
						bad.add(sorted[j].name);
					} else break;
				}
			}
		});
		return bad;
	}

	function gantt_resources(events) {
		const by_id = new Map();
		state.resources.forEach((resource) => {
			by_id.set(resource.name, {
				id: resource.name,
				name: resource.employee_label || resource.employee_name || resource.name,
				role: resource.role || (resource.roles || [])[0] || "",
				designation: resource.designation || "",
				count: 0,
			});
		});
		events.forEach((event) => {
			(event.team || []).forEach((person) => {
				if (!by_id.has(person.employee)) {
					by_id.set(person.employee, {
						id: person.employee,
						name: team_label(person),
						role: person.role || "",
						designation: person.designation || "",
						count: 0,
					});
				}
				by_id.get(person.employee).count += 1;
			});
		});
		return [...by_id.values()].sort((a, b) => a.name.localeCompare(b.name, frappe.boot.lang || undefined));
	}

	function show_gantt_popup(event, conflicts) {
		const overdue = !["Closed", "Cancelled"].includes(event.status) && event.scheduled_date < today;
		const conflict = conflicts.has(event.name);
		const rows = [
			[__("Customer"), event.customer],
			[__("Service"), event.service_item_name],
			[__("Job Type"), event.installation_job_type],
			[__("Date"), N.date_label(event.scheduled_date)],
			[__("Time"), `${event.scheduled_start_time || ""} - ${event.scheduled_end_time || ""}`],
			[__("Status"), __(event.status)],
			...["Technician", "Driver", "Assistant"].map((role) => [
				__(role),
				(event.team || []).filter((person) => person.role === role).map(team_label).join(", "),
			]),
			[__("Customer Phone"), event.customer_phone],
			[__("Address"), event.customer_address],
			[__("Notes"), event.notes],
		].filter(([, value]) => value);
		const dialog = new frappe.ui.Dialog({
			title: event.name,
			fields: [{
				fieldtype: "HTML",
				options: `
					<div class="text-muted" style="margin-bottom:12px">${N.esc(event.customer || "")} · ${N.esc(N.date_label(event.scheduled_date))}</div>
					${overdue || conflict ? `<div class="text-danger" style="margin-bottom:12px">${N.esc([overdue ? __("Overdue") : "", conflict ? __("Overlapping work orders for this member") : ""].filter(Boolean).join(" — "))}</div>` : ""}
					<dl class="inst-schedule-popup-list">
						${rows.map(([label, value]) => `<dt>${N.esc(label)}</dt><dd>${N.esc(value)}</dd>`).join("")}
					</dl>`,
			}],
			primary_action_label: __("Open Work Order"),
			primary_action() {
				dialog.hide();
				N.open_work_order(event.name);
			},
			secondary_action_label: __("Close"),
			secondary_action() { dialog.hide(); },
		});
		dialog.show();
	}

	function export_gantt_csv(events) {
		const rows = [
			[__("Work Order"), __("Customer"), __("Date"), __("Start"), __("End"), __("Status"), __("Team")],
			...events.map((event) => [
				event.name, event.customer || "", event.scheduled_date,
				event.scheduled_start_time || "", event.scheduled_end_time || "",
				__(event.status), team_names(event),
			]),
		];
		const csv = rows
			.map((row) => row.map((value) => `"${String(value || "").replace(/"/g, '""')}"`).join(","))
			.join("\n");
		const blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" });
		const link = document.createElement("a");
		link.href = URL.createObjectURL(blob);
		link.download = `resource-gantt-${today}.csv`;
		link.click();
		URL.revokeObjectURL(link.href);
	}

	function render_gantt() {
		const events = visible_events();
		const conflicts = conflict_orders(events);
		const resources = gantt_resources(events);
		const kpis = {
			total: events.length,
			done: events.filter((event) => ["Closed", "Done - Pending Approval"].includes(event.status)).length,
			progress: events.filter((event) => event.status === "In Progress").length,
			scheduled: events.filter((event) => ["Open", "Assigned"].includes(event.status)).length,
			overdue: events.filter((event) => !["Closed", "Cancelled"].includes(event.status) && event.scheduled_date < today).length,
			unassigned: events.filter((event) => !(event.team || []).length).length,
			conflicts: conflicts.size,
		};
		const term = state.gantt_search.trim().toLocaleLowerCase(frappe.boot.lang || undefined);
		const filtered_resources = term
			? resources.filter((resource) =>
					`${resource.name} ${resource.id} ${resource.designation} ${__(resource.role || "")}`
						.toLocaleLowerCase(frappe.boot.lang || undefined)
						.includes(term)
				)
			: resources;
		const panel_groups = ["Technician", "Driver", "Assistant"].map((role) => {
			const members = filtered_resources.filter((resource) => resource.role === role);
			if (!members.length) return "";
			const collapsed = state.gantt_collapsed.has(role);
			return `<div class="inst-schedule-rg-group">
				<button type="button" class="inst-schedule-rg-group-head" data-rg-group="${role}">
					<span>${collapsed ? "▸" : "▾"} ${N.esc(__(role))}</span><span>${members.length}</span>
				</button>
				${collapsed ? "" : members.map((resource) => `<label class="inst-schedule-rg-member">
					<input type="checkbox" data-rg-check="${N.esc(resource.id)}" ${state.gantt_checked === null || state.gantt_checked.has(resource.id) ? "checked" : ""}>
					<span class="inst-schedule-rg-name">${N.esc(resource.name)}</span>
					<span class="text-muted">${resource.count}</span>
				</label>`).join("")}
			</div>`;
		}).join("");
		const [from, to] = effective_range();
		const is_day = state.mode === "day";
		const day_count = is_day ? 1 : Math.round((parse_date(to) - parse_date(from)) / 86400000) + 1;
		const day_width = 100 / day_count;
		const day_index = (date) => Math.round((parse_date(date) - parse_date(from)) / 86400000);
		let low = 8 * 60;
		let high = 18 * 60;
		events.forEach((event) => {
			const start = minutes(event.scheduled_start_time);
			const end = minutes(event.scheduled_end_time);
			if (end > start) {
				low = Math.min(low, Math.floor(start / 60) * 60);
				high = Math.max(high, Math.ceil(end / 60) * 60);
			}
		});
		const span = high - low;
		const selected_resources = resources.filter(
			(resource) => state.gantt_checked === null || state.gantt_checked.has(resource.id)
		);
		const orders_by_employee = new Map();
		events.forEach((event) => {
			(event.team || []).forEach((person) => {
				if (!orders_by_employee.has(person.employee)) orders_by_employee.set(person.employee, []);
				orders_by_employee.get(person.employee).push(event);
			});
		});
		let ruler = "";
		if (is_day) {
			for (let hour = low; hour <= high; hour += 60) {
				ruler += `<span style="inset-inline-start:${((hour - low) / span) * 100}%" dir="ltr">${time_label(hour)}</span>`;
			}
		} else {
			for (let i = 0; i < day_count; i += 1) {
				const date = add_days(from, i);
				ruler += `<span class="${date === today ? "inst-schedule-today" : ""}" style="inset-inline-start:${i * day_width}%" title="${N.esc(N.date_label(date))}">${railDate(date)}</span>`;
			}
		}
		const now = new Date();
		const now_minutes = now.getHours() * 60 + now.getMinutes();
		const show_now = is_day && state.day === today && now_minutes >= low && now_minutes <= high;
		const rows_html = selected_resources.map((resource) => {
			const orders = orders_by_employee.get(resource.id) || [];
			if (!orders.length) return "";
			const items = orders.map((event) => ({
				event,
				start: parse_date(event.scheduled_date).getTime() + minutes(event.scheduled_start_time) * 60000,
				end: Math.max(
					parse_date(event.scheduled_date).getTime() + minutes(event.scheduled_end_time) * 60000,
					parse_date(event.scheduled_date).getTime() + (minutes(event.scheduled_start_time) + 15) * 60000
				),
			})).sort((a, b) => a.start - b.start);
			const lane_ends = [];
			items.forEach((item) => {
				let lane = 0;
				while (lane < lane_ends.length && lane_ends[lane] > item.start) lane += 1;
				if (lane === lane_ends.length) lane_ends.push(item.end);
				else lane_ends[lane] = item.end;
				if (!is_day) lane_ends[lane]=parse_date(add_days(item.event.scheduled_date,1)).getTime();
				item.lane = lane;
			});
			const bars = items.map(({ event, lane }) => {
				const start = minutes(event.scheduled_start_time);
				const end = minutes(event.scheduled_end_time);
				let left;
				let width;
				if (is_day) {
					left = ((start - low) / span) * 100;
					width = Math.max(1.5, ((end - start) / span) * 100);
				} else {
					const index = day_index(event.scheduled_date);
					if (index < 0 || index >= day_count) return "";
					left = index * day_width;
					width = day_width;
				}
				const overdue = !["Closed", "Cancelled"].includes(event.status) && event.scheduled_date < today;
				return `<div class="inst-schedule-gantt-bar inst-schedule-rg-bar ${overdue ? "is-overdue" : ""} ${conflicts.has(event.name) ? "is-conflict" : ""}"
					role="button" tabindex="0" data-rg-bar="${N.esc(event.name)}"
					style="inset-inline-start:${left}%;width:calc(${width}% - 6px);top:${8 + lane * 58}px;--bar:${status_color(event.status, true)}"
					title="${N.esc([event.name, event.customer || "", event.scheduled_date, `${event.scheduled_start_time} - ${event.scheduled_end_time}`, __(event.status), team_names(event)].join(" · "))}">${railLabel(event)}</div>`;
			}).join("");
			const today_index = day_index(today);
			return `<div class="inst-schedule-gantt-row">
				<div class="inst-schedule-gantt-member">${N.esc(resource.name)}<small>${N.esc(__(resource.role || ""))}</small></div>
				<div class="inst-schedule-gantt-track" style="min-height:${Math.max(1, lane_ends.length) * 58 + 16}px">
					${Array.from({ length: is_day ? (high - low) / 60 + 1 : day_count }, (_, i) => `<i style="inset-inline-start:${is_day ? (i * 60 * 100) / span : i * day_width}%"></i>`).join("")}
					${!is_day && today_index >= 0 && today_index < day_count ? `<span class="inst-schedule-today-band" style="inset-inline-start:${today_index * day_width}%;width:${day_width}%"></span>` : ""}
					${show_now ? `<span class="inst-schedule-now-line" style="inset-inline-start:${((now_minutes - low) / span) * 100}%"></span>` : ""}
					${bars}
				</div>
			</div>`;
		}).join("");
		const unassigned = events.filter((event) => !(event.team || []).length);
		pane(state.view).html(`
			<div class="inst-schedule-rg-kpis">
				${[
					[kpis.total, __("Total Work Orders"), "total"],
					[kpis.done, __("Completed"), "done"],
					[kpis.progress, __("In Progress"), "progress"],
					[kpis.scheduled, __("Scheduled"), "scheduled"],
					[kpis.overdue, __("Overdue"), "overdue"],
					[kpis.unassigned, __("Unassigned"), "unassigned"],
					[kpis.conflicts, __("Conflicts"), "conflict"],
				].map(([value, label, kind]) => `<div class="inst-schedule-rg-kpi is-${kind}"><strong>${value}</strong><span>${N.esc(label)}</span></div>`).join("")}
			</div>
			<div class="inst-schedule-rg-toolbar">
				<button type="button" class="btn btn-default" data-rg-export>${N.esc(__("Export CSV"))}</button>
			</div>
			<div class="inst-schedule-rg-layout">
				<aside class="inst-schedule-rg-panel">
					<h3>${N.esc(__("Resources"))}</h3>
					<div class="inst-schedule-rg-search">
						<input type="search" class="form-control" data-rg-search placeholder="${N.esc(__("Search resources"))}" value="${N.esc(state.gantt_search)}">
					</div>
					<div class="inst-schedule-rg-actions">
						<button type="button" class="btn btn-default btn-xs" data-rg-expand>${N.esc(__("Expand All"))}</button>
						<button type="button" class="btn btn-default btn-xs" data-rg-collapse>${N.esc(__("Collapse All"))}</button>
						<button type="button" class="btn btn-default btn-xs" data-rg-select>${N.esc(__("Select All"))}</button>
						<button type="button" class="btn btn-default btn-xs" data-rg-clear>${N.esc(__("Clear"))}</button>
					</div>
					<div class="inst-schedule-rg-list">
						${panel_groups || `<p class="inst-empty">${N.esc(__("No resources in this period"))}</p>`}
					</div>
				</aside>
				<div class="inst-schedule-rg-area">
					${rows_html ? `<div class="inst-schedule-gantt"><div class="inst-schedule-gantt-inner" style="min-width:${is_day ? 180 + span*2.6 : Math.max(860,180+day_count*158)}px">
						<div class="inst-schedule-gantt-row inst-schedule-gantt-head">
							<div class="inst-schedule-gantt-member">${N.esc(__("Resources"))}</div>
							<div class="inst-schedule-gantt-ruler">${ruler}</div>
						</div>
						${rows_html}
					</div></div>` : `<div class="inst-empty">${N.esc(__("No work orders available in this period"))}</div>`}
				</div>
			</div>
			${unassigned.length ? `<details class="inst-schedule-rg-unassigned">
				<summary>${N.esc(__("Unassigned Work Orders"))} (${unassigned.length})</summary>
				<ul>${unassigned.map((event) => `<li data-work-order="${N.esc(event.name)}"><span>${N.esc(event.name)} · ${N.esc(event.customer || "")}</span><span class="text-muted">${N.esc(N.date_label(event.scheduled_date))} · ${N.esc(__(event.status))}</span></li>`).join("")}</ul>
			</details>` : ""}
			${legend_html([
				["#d97706", __("Scheduled")],
				["#2563eb", __("In Progress")],
				["#16a34a", __("Completed")],
				["#9ca3af", __("Cancelled")],
			])}
			<div class="text-muted small">— ${N.esc(__("Overdue"))} / ${N.esc(__("Conflicts"))}</div>
		`);
		const body = pane(state.view);
		bind_open(body);
		body.find("[data-rg-export]").on("click", () => export_gantt_csv(events));
		body.find("[data-rg-search]").on("input", function () {
			state.gantt_search = $(this).val();
			const position = this.selectionStart;
			render_gantt();
			const input = root.find("[data-rg-search]")[0];
			if (input) {
				input.focus();
				input.setSelectionRange(position, position);
			}
		});
		focusRail(body);
		body.find("[data-rg-expand]").on("click", () => { state.gantt_collapsed.clear(); render_gantt(); });
		body.find("[data-rg-collapse]").on("click", () => {
			["Technician", "Driver", "Assistant"].forEach((role) => state.gantt_collapsed.add(role));
			render_gantt();
		});
		body.find("[data-rg-select]").on("click", () => { state.gantt_checked = null; render_gantt(); });
		body.find("[data-rg-clear]").on("click", () => { state.gantt_checked = new Set(); render_gantt(); });
		body.find("[data-rg-group]").on("click", function () {
			const role = $(this).attr("data-rg-group");
			if (state.gantt_collapsed.has(role)) state.gantt_collapsed.delete(role);
			else state.gantt_collapsed.add(role);
			render_gantt();
		});
		body.find("[data-rg-check]").on("change", function () {
			if (state.gantt_checked === null) {
				state.gantt_checked = new Set(resources.map((resource) => resource.id));
			}
			if (this.checked) state.gantt_checked.add($(this).attr("data-rg-check"));
			else state.gantt_checked.delete($(this).attr("data-rg-check"));
			render_gantt();
		});
		body.find("[data-rg-bar]").on("click keydown", function (keyboard) {
			if (keyboard.type === "keydown" && !["Enter", " "].includes(keyboard.key)) return;
			keyboard.preventDefault();
			const event = events.find((row) => row.name === $(this).attr("data-rg-bar"));
			if (event) show_gantt_popup(event, conflicts);
		});
	}

	function render_board() {
		const events = visible_events();
		const states = [...new Set(["Open","Assigned","In Progress","Done - Pending Approval","Closed",...events.map(e=>e.status)])];
		const board = $('<div class="inst-board"></div>').appendTo(pane("board").empty());
		for (const status of states) {
			const rows=events.filter(e=>e.status===status);
			const column=$('<section></section>').appendTo(board);
			$('<h5></h5>').text(__(status)+" · "+rows.length).appendTo(column);
			for (const event of rows) {
				const card=$('<button type="button" class="text-left"></button>').attr("data-work-order",event.name).appendTo(column);
				$("<strong>").text(event.customer||event.name).appendTo(card);
				$("<small>").text(event.name).appendTo(card);
				$("<span>").text([N.date_label(event.scheduled_date),[event.scheduled_start_time,event.scheduled_end_time].filter(Boolean).join(" – ")].filter(Boolean).join(" · ")).appendTo(card);
				$("<small>").text(team_names(event)).appendTo(card);
			}
		}
		bind_open(board);
	}
	function render_view() {
		root.find("[data-view]").removeClass("active").attr("aria-selected", "false");
		root.find(`[data-view="${state.view}"]`).addClass("active").attr("aria-selected", "true");
		const [from, to] = effective_range();
		root.find("[data-subtitle]").text(
			from === to ? N.date_label(from) : `${N.date_label(from)} - ${N.date_label(to)}`
		);
		update_filter_inputs();
		write_url();
		// Instant same-page switch: show the kept pane; re-render it
		// only when data/filters changed since it was last drawn.
		views.forEach((view) => pane(view).prop("hidden", view !== state.view));
		if (dirty_views.has(state.view)) {
			dirty_views.delete(state.view);
			({ map: render_map, calendar: render_calendar, grid: render_grid, timeline: render_timeline, gantt: render_gantt, board: render_board })[state.view]();
		} else if (state.view === "map" && state.map) {
			setTimeout(() => state.map.invalidateSize({ pan: false }), 0);
		}
	}

	function populate_employee_filter() {

		const options = new Map();
		state.resources.forEach((resource) => {
			options.set(resource.name, resource.employee_label || resource.employee_name || resource.name);
		});
		state.events.forEach((event) => {
			(event.team || []).forEach((person) => {
				if (!options.has(person.employee)) options.set(person.employee, team_label(person));
			});
		});
		people = [...options.entries()].sort((a,b) => a[1].localeCompare(b[1])).map(([value,label]) => ({label,value}));
		if (state.employee && !options.has(state.employee)) state.employee = "";
		update_filter_inputs();
	}

	async function load(silent) {
		if (silent && state.fetching) {refresh_pending=true; return;}
		const marker = ++load_marker;
		const [from, to] = effective_range();
		state.fetching=true;
		if (!silent) {
			root.find("[data-load-status]").text(__("Loading work orders"));
			views.forEach((view) => pane(view).prop("hidden", view !== state.view));
			if (state.view!=="map" || !state.map) pane(state.view).html(`<div class="inst-loading">${N.esc(__("Loading work orders"))}</div>`);
		}
		try {
			const response = await frappe.call({
				method: `${N.api}.get_schedule`,
				args: { from_date: from, to_date: to, include_cancelled: 1 },
			});
			if (marker !== load_marker) return;
			state.fetching=false;
			const data = response.message || {};
			const signature = JSON.stringify([from,to,data.events,data.resources,data.can_reschedule]);
			lastSync=Date.now();
			if (silent && state.signature===signature && !state.retryRender) return;
			state.retryRender=true;
			mark_all_dirty();
			state.events = data.events || [];
			state.resources = data.resources || [];
			state.unlocated = data.unlocated || [];
			state.context = data.context || {};
			state.can_reschedule = Boolean(data.can_reschedule);
			root.find("[data-load-status]").text("");
			populate_employee_filter();
			render_view();
			state.signature=signature;
			state.retryRender=false;

		} catch (error) {
			if (marker !== load_marker) return;
			state.fetching=false;
			if (silent) return;
			if (state.map && state.view==="map") {root.find("[data-load-status]").text(__("Could not load work orders"));return;}
			root.find("[data-load-status]").text(__("Could not load work orders"));
			pane(state.view).html(
				N.error_html(__("Only an installation manager can view the schedule."))
			);
		}
	}

	root.find("[data-filters-btn]").on("click", () => {
		const dialog = new frappe.ui.Dialog({
			title: __("Filters"),
			fields: [
				{fieldtype:"Select", fieldname:"mode", label:__("Period"), default:state.mode, options:[
					{value:"day",label:__("Day")},{value:"month",label:__("Month")},{value:"range",label:__("Date Range")}]},
				{fieldtype:"Date",fieldname:"day",label:__("Date"),default:state.day,depends_on:"eval:doc.mode=='day'"},
				{fieldtype:"Date",fieldname:"month",label:__("Month"),description:__("Select any day in the month"),default:state.month+"-01",depends_on:"eval:doc.mode=='month'"},
				{fieldtype:"Date",fieldname:"from_date",label:__("From Date"),default:state.from,depends_on:"eval:doc.mode=='range'"},
				{fieldtype:"Date",fieldname:"to_date",label:__("To Date"),default:state.to,depends_on:"eval:doc.mode=='range'"},
				{fieldtype:"Section Break"},
				{fieldtype:"Data",fieldname:"search",label:__("Search"),default:state.search},
				{fieldtype:"Select",fieldname:"status",label:__("Status"),default:state.status,options:[
					{value:"",label:__("All")},{value:"active",label:__("In Progress and Scheduled")},{value:"Closed",label:__("Closed")}]},
				{fieldtype:"Select",fieldname:"employee",label:__("Employee"),default:state.employee,options:[{value:"",label:__("All employees")},...people]}
			],
			primary_action_label:__("Apply"),
			primary_action(v) {
				if (v.mode==="range" && (!v.from_date || !v.to_date || v.from_date>v.to_date)) return frappe.msgprint(__("From date must be before or equal to To date."));
				if ((v.mode==="day" && !v.day) || (v.mode==="month" && !v.month)) return frappe.msgprint(__("Please select a date"));
				Object.assign(state,{mode:v.mode,search:v.search||"",employee:v.employee||"",status:v.status||""});
				if (v.mode==="range") {state.from=v.from_date;state.to=v.to_date;}
				if (v.mode==="day") state.day=v.day;
				if (v.mode==="month") state.month=v.month.slice(0,7);
				dialog.hide();
				load();
			},
			secondary_action_label:__("Reset"),
			secondary_action() {
				Object.assign(state,{mode:"day",day:today,month:today.slice(0,7),search:"",employee:"",status:""});
				dialog.hide();
				load();
			}
		});
		dialog.show();
	});
	root.find("[data-view]").on("click", function () {
		state.view = $(this).attr("data-view");
		render_view();
	});
	root.find("[data-today]").on("click", () => {
		state.mode = "day";
		state.day = today;
		state.month = today.slice(0, 7);
		load();
	});
	root.find("[data-nav]").on("click", function () {
		const direction = Number($(this).attr("data-nav"));
		if (state.mode === "day") {
			state.day = add_days(state.day, direction);
			state.month = state.day.slice(0, 7);
		} else if (state.mode === "month") {
			state.month = add_months(state.month, direction);
		} else {
			const length = Math.round((parse_date(state.to) - parse_date(state.from)) / 86400000) + 1;
			state.from = add_days(state.from, direction * length);
			state.to = add_days(state.to, direction * length);
		}
		load();
	});
	update_filter_inputs();

	// Realtime auto-refresh: any work order create/status/assign/
	// reschedule/collect change refetches silently, preserving
	// filters, view, map zoom/pan, selection and scroll.
	let refresh_timer = null;
	let refresh_pending = false;
	let lastSync=0;
	function schedule_refresh(data) {
		// Do not drop the event when the schedule is hidden behind
		// another Desk screen (e.g. saving the work order form in
		// the same tab): refresh as soon as it becomes visible.
		if (document.hidden || !root.is(":visible")) { refresh_pending = true; return; }
		clearTimeout(refresh_timer);
		refresh_timer = setTimeout(() => load(true), 250);
	}
	// Rebind if Desk replaces its Socket.IO client after a network change.
	let subscribed=null;
	function bindSocket() {
		const socket=frappe.realtime?.socket;
		if (socket===subscribed) return;
		for (const event of ["connect","installations_work_order_changed"]) {
			subscribed?.off(event,schedule_refresh);
			socket?.on(event,schedule_refresh);
		}
		subscribed=socket;
	}
	const resume=()=>{if (!document.hidden) schedule_refresh();};
	document.addEventListener("visibilitychange",resume);
	window.addEventListener("online",resume);
	window.addEventListener("pageshow",resume);
	bindSocket();
	const watch=setInterval(()=>{
		if (!root[0].isConnected) {
			clearInterval(watch);
			clearTimeout(refresh_timer);
			document.removeEventListener("visibilitychange",resume);
			window.removeEventListener("online",resume);
			window.removeEventListener("pageshow",resume);
			subscribed?.off("connect",schedule_refresh);
			subscribed?.off("installations_work_order_changed",schedule_refresh);
			return;
		}
		bindSocket();
		if (document.hidden || !root.is(":visible") || state.fetching || !navigator.onLine) return;
		const delay=subscribed?.connected ? 30000 : 5000;
		if (refresh_pending || Date.now()-lastSync>=delay) {
			refresh_pending=false;
			lastSync=Date.now();
			load(true);
		}
	},1000);
	load();
}
