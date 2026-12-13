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
	const root = $('<div class="inst-native"></div>').appendTo(page.main);
	const today = frappe.datetime.get_today();
	const state = {
		view: "map",
		date: today,
		mode: "day",
		events: [],
		resources: [],
		unlocated: [],
		map_default_center: null,
		map: null,
		markers: [],
	};
	let timer = null;

	root.html(`
		<div class="inst-native-head">
			<div><h2 class="inst-native-title">${N.esc(__("Installation Schedule"))}</h2><div class="inst-native-subtitle" data-subtitle></div></div>
			<div class="inst-native-actions"><button type="button" class="btn btn-default" data-nav="-1">${N.esc(__("Previous"))}</button><button type="button" class="btn btn-default" data-today>${N.esc(__("Today"))}</button><button type="button" class="btn btn-default" data-nav="1">${N.esc(__("Next"))}</button></div>
		</div>
		<div class="inst-tabs" data-views>
			${[["map", "Map"], ["calendar", "Calendar"], ["grid", "Grid"], ["timeline", "Team Timeline"], ["gantt", "Resource Gantt"]].map(([view, label]) => `<button type="button" class="btn btn-default" data-view="${view}">${N.esc(__(label))}</button>`).join("")}
		</div>
		<div class="inst-toolbar">
			<div class="inst-filter"><label>${N.esc(__("Date"))}</label><input class="form-control" type="date" data-date value="${state.date}" lang="${N.esc(frappe.boot.lang || "en")}" aria-label="${N.esc(__("Date"))}"></div>
			<div class="inst-filter"><label>${N.esc(__("Range"))}</label><select class="form-control" data-mode><option value="day">${N.esc(__("Day"))}</option><option value="week">${N.esc(__("Week"))}</option><option value="month">${N.esc(__("Month"))}</option></select></div>
			<div class="inst-filter"><label>${N.esc(__("Status"))}</label><select class="form-control" data-status><option value="">${N.esc(__("All"))}</option>${["Open", "Assigned", "In Progress", "Done - Pending Approval", "Closed", "Cancelled"].map((status) => `<option value="${N.esc(status)}">${N.esc(__(status))}</option>`).join("")}</select></div>
			<div class="inst-filter"><label>${N.esc(__("Employee"))}</label><select class="form-control" data-employee><option value="">${N.esc(__("All employees"))}</option></select></div>
			<div class="inst-filter" style="flex:1"><label>${N.esc(__("Search"))}</label><input class="form-control" type="search" data-search></div>
		</div>
		<div data-body><div class="inst-loading">${N.esc(__("Loading..."))}</div></div>
	`);

	function parse_date(value) { return new Date(`${value}T12:00:00`); }
	function iso(date) { return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-"); }
	function add_days(value, days) { const date = parse_date(value); date.setDate(date.getDate() + days); return iso(date); }
	function range() {
		if (state.view === "calendar" || state.mode === "month") {
			const date = parse_date(state.date);
			return [iso(new Date(date.getFullYear(), date.getMonth(), 1)), iso(new Date(date.getFullYear(), date.getMonth() + 1, 0))];
		}
		if (state.mode === "week" || state.view === "gantt") return [state.date, add_days(state.date, 6)];
		return [state.date, state.date];
	}
	function team_names(event) { return (event.team || []).map((person) => person.employee_label || person.employee_name).join(", "); }
	function time_range(event) {
		return `<span class="inst-time-range" dir="ltr">${N.esc(event.scheduled_start_time)} - ${N.esc(event.scheduled_end_time)}</span>`;
	}
	function localize_leaflet_controls(container) {
		const zoom_in = container.querySelector(".leaflet-control-zoom-in");
		const zoom_out = container.querySelector(".leaflet-control-zoom-out");
		if (zoom_in) { zoom_in.title = __("Zoom in"); zoom_in.setAttribute("aria-label", __("Zoom in")); }
		if (zoom_out) { zoom_out.title = __("Zoom out"); zoom_out.setAttribute("aria-label", __("Zoom out")); }
	}
	function event_button(event, extra = "") {
		return `<button type="button" class="inst-job" data-work-order="${N.esc(event.name)}"><strong>${N.esc(event.name)}</strong> ${N.esc(event.customer || "")}<br><span class="text-muted">${time_range(event)} ${extra}</span></button>`;
	}
	function bind_open(scope) {
		(scope || root).find("[data-work-order]").off("click.inst").on("click.inst", function () {
			if ($(this).data("dragged")) return;
			N.open_work_order($(this).attr("data-work-order"));
		});
	}
	function status_color(status) {
		return { Open: "#d97706", Assigned: "#7c3aed", "In Progress": "#2563eb", "Done - Pending Approval": "#9333ea", Closed: "#16a34a", Cancelled: "#9ca3af" }[status] || "#2490ef";
	}
	function minutes(value) { const [h, m] = String(value || "09:00").split(":").map(Number); return h * 60 + (m || 0); }
	function time_label(value) { return `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`; }
	function timeline_axis(start_hour, end_hour) {
		const labels = [];
		for (let hour = start_hour; hour <= end_hour; hour += 1) {
			labels.push(`<span dir="ltr">${time_label(hour * 60)}</span>`);
		}
		return `<div class="inst-timeline-row inst-axis-row"><div class="inst-resource">${N.esc(__("Time"))}</div><div class="inst-axis-lane inst-hour-axis">${labels.join("")}</div></div>`;
	}
	function gantt_axis(from, days) {
		const labels = [];
		for (let offset = 0; offset < days; offset += 1) {
			const date = parse_date(add_days(from, offset));
			const label = date.toLocaleDateString(frappe.boot.lang || undefined, { weekday: "short", day: "numeric", month: "short" });
			labels.push(`<span>${N.esc(label)}</span>`);
		}
		return `<div class="inst-timeline-row inst-axis-row"><div class="inst-resource">${N.esc(__("Date"))}</div><div class="inst-axis-lane inst-date-axis" style="grid-template-columns:repeat(${days},minmax(0,1fr))">${labels.join("")}</div></div>`;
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
			frappe.confirm(message, () => resolve(true), () => resolve(false), "Confirm", "Cancel")
		);
		if (!confirmed) { load(); return; }
		const args = { work_order: event.name, scheduled_date: date, start_time: start, end_time: end };
		let response = await frappe.call({ method: `${N.api}.reschedule_work_order`, args });
		if (response.message && !response.message.ok) {
			const names = (response.message.conflicts || []).map((row) => row.work_order).join(", ");
			const overlap_confirmed = await new Promise((resolve) => frappe.confirm(__("This overlaps {0}. Reschedule anyway?", [names]), () => resolve(true), () => resolve(false), "Confirm", "Cancel"));
			if (!overlap_confirmed) { load(); return; }
			response = await frappe.call({ method: `${N.api}.reschedule_work_order`, args: { ...args, allow_conflict: 1 } });
		}
		frappe.show_alert({ message: __("Work order rescheduled"), indicator: "green" });
		load();
	}

	function render_map() {
		const body = root.find("[data-body]");
		body.html(`
			<div class="inst-map-layout">
				<div class="inst-map" data-map></div>
				<div>
					<div class="inst-side-list">${state.events.length ? state.events.map((event) => `<button type="button" class="inst-side-item" data-work-order="${N.esc(event.name)}"><strong>${N.esc(event.name)}</strong><br>${N.status_pill(event.status)}<div class="text-muted">${N.esc(event.customer || "")} · ${time_range(event)}${team_names(event) ? ` · ${N.esc(team_names(event))}` : ""}</div></button>`).join("") : `<div class="inst-empty">${N.esc(__("No work orders in this range."))}</div>`}</div>
					${state.unlocated.length ? `<div class="alert alert-info" style="margin-top:12px">${N.esc(__("{0} work order(s) without location", [state.unlocated.length]))}</div>` : ""}
				</div>
			</div>`);
		bind_open(body);
		if (!window.L) {
			body.find("[data-map]").html(`<div class="inst-empty">${N.esc(__("Map is unavailable."))}</div>`);
			return;
		}
		if (state.map) { state.map.remove(); state.map = null; }
		// Online OpenStreetMap tiles, defaulting to Cairo and Giza only:
		// center 30.0444, 31.2357 at zoom 11, panning bounded to
		// lat 29.80-30.25 / lng 30.90-31.65.
		const cairo_giza_bounds = window.L.latLngBounds([29.80, 30.90], [30.25, 31.65]);
		const map = window.L.map(body.find("[data-map]")[0], {
			center: [30.0444, 31.2357],
			zoom: 11,
			minZoom: 10,
			maxZoom: 19,
			maxBounds: cairo_giza_bounds,
			maxBoundsViscosity: 1.0,
		});
		state.map = map;
		let tile_errors = 0;
		const tiles = window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
			minZoom: 10,
			maxZoom: 19,
			attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
		});
		tiles.on("tileerror", () => {
			tile_errors += 1;
			if (tile_errors === 3) frappe.show_alert({ message: __("Map tiles are unavailable; the list remains available."), indicator: "orange" });
		});
		tiles.addTo(map);
		localize_leaflet_controls(body.find("[data-map]")[0]);
		const located = state.events.filter((event) => event.coordinates);
		located.forEach((event) => {
			const marker = window.L.circleMarker([event.coordinates.lat, event.coordinates.lng], {
				radius: 9, color: "#fff", weight: 2, fillColor: status_color(event.status), fillOpacity: 1,
			}).addTo(map);
			marker.bindPopup(`<strong>${N.esc(event.name)}</strong><br>${N.esc(event.customer || "")}<br>${N.esc(__(event.status))}`);
			marker.on("click", () => N.open_work_order(event.name));
		});
		const located_inside = located.filter((event) =>
			cairo_giza_bounds.contains([event.coordinates.lat, event.coordinates.lng])
		);
		if (located_inside.length) {
			// Frame slightly larger than the spread of all displayed
			// pins: pad their bounds by 25% on each side (plus 60px
			// screen padding), clamped inside Cairo/Giza.
			const pin_bounds = window.L.latLngBounds(
				located_inside.map((event) => [event.coordinates.lat, event.coordinates.lng])
			).pad(0.25);
			const framed = window.L.latLngBounds(
				[
					Math.max(pin_bounds.getSouth(), cairo_giza_bounds.getSouth()),
					Math.max(pin_bounds.getWest(), cairo_giza_bounds.getWest()),
				],
				[
					Math.min(pin_bounds.getNorth(), cairo_giza_bounds.getNorth()),
					Math.min(pin_bounds.getEast(), cairo_giza_bounds.getEast()),
				]
			);
			map.fitBounds(framed, { padding: [60, 60], maxZoom: 14 });
		} else {
			map.setView([30.0444, 31.2357], 11);
		}
		setTimeout(() => map.invalidateSize(), 100);
	}

	function render_calendar() {
		const date = parse_date(state.date);
		const first = new Date(date.getFullYear(), date.getMonth(), 1);
		const start = new Date(first); start.setDate(first.getDate() - first.getDay());
		const by_day = {};
		state.events.forEach((event) => { (by_day[event.scheduled_date] = by_day[event.scheduled_date] || []).push(event); });
		let html = '<div class="inst-calendar">';
		for (let i = 0; i < 42; i += 1) {
			const day = new Date(start); day.setDate(start.getDate() + i);
			const key = iso(day);
			const events = by_day[key] || [];
			html += `<div class="inst-day ${day.getMonth() !== date.getMonth() ? "muted" : ""} ${key === today ? "today" : ""}"><div class="inst-day-head"><span>${day.getDate()}</span><span class="text-muted">${events.length || ""}</span></div>${events.slice(0, 4).map((event) => event_button(event)).join("")}${events.length > 4 ? `<div class="text-muted">${N.esc(__("+{0} more", [events.length - 4]))}</div>` : ""}</div>`;
		}
		root.find("[data-body]").html(`${html}</div>`);
		bind_open(root.find("[data-body]"));
	}

	function render_grid() {
		if (!state.events.length) { root.find("[data-body]").html(`<div class="inst-empty">${N.esc(__("No work orders in this range."))}</div>`); return; }
		root.find("[data-body]").html(`<div class="inst-table-wrap"><table class="table table-hover"><thead><tr><th>${N.esc(__("Date"))}</th><th>${N.esc(__("Customer"))}</th><th>${N.esc(__("Time"))}</th><th>${N.esc(__("Status"))}</th><th>${N.esc(__("Team"))}</th></tr></thead><tbody>${state.events.map((event) => `<tr data-work-order="${N.esc(event.name)}"><td>${N.esc(N.date_label(event.scheduled_date))}</td><td><strong>${N.esc(event.name)}</strong><br>${N.esc(event.customer || "")}</td><td>${time_range(event)}</td><td>${N.status_pill(event.status)}</td><td>${N.esc(team_names(event) || "-")}</td></tr>`).join("")}</tbody></table></div>`);
		bind_open(root.find("[data-body]"));
	}

	function resources_with_events() {
		const map = new Map();
		state.resources.forEach((resource) => map.set(resource.name, { ...resource, events: [] }));
		state.events.forEach((event) => {
			if (!(event.team || []).length) {
				if (!map.has("")) map.set("", { name: "", employee_name: __("Unassigned"), designation: "", events: [] });
				map.get("").events.push(event);
			}
			(event.team || []).forEach((person) => {
				const id = person.employee;
				if (!map.has(id)) map.set(id, { name: id, employee_name: person.employee_label || person.employee_name, designation: person.designation, role: person.role, events: [] });
				map.get(id).events.push(event);
			});
		});
		return [...map.values()].filter((resource) => resource.name || resource.events.length);
	}

	function render_timeline() {
		const day_events = state.events.filter((event) => event.scheduled_date === state.date);
		const resources = resources_with_events()
			.map((resource) => ({ ...resource, events: resource.events.filter((event) => event.scheduled_date === state.date) }))
			.filter((resource) => resource.name || resource.events.length);
		if (!day_events.length) { root.find("[data-body]").html(`<div class="inst-empty">${N.esc(__("No work orders on this day."))}</div>`); return; }
		const start_hour = 6, end_hour = 20, span = (end_hour - start_hour) * 60;
		root.find("[data-body]").html(`<div class="inst-timeline">${timeline_axis(start_hour, end_hour)}${resources.map((resource) => {
			const sorted = [...resource.events].sort((a, b) => minutes(a.scheduled_start_time) - minutes(b.scheduled_start_time));
			let lane_end = -1, lane = 0;
			const jobs = sorted.map((event) => {
				const start = Math.max(start_hour * 60, minutes(event.scheduled_start_time));
				const end = Math.min(end_hour * 60, Math.max(start + 30, minutes(event.scheduled_end_time)));
				lane = start < lane_end ? lane + 1 : 0;
				lane_end = Math.max(lane_end, end);
				return `<button type="button" class="inst-lane-job" draggable="true" data-work-order="${N.esc(event.name)}" data-start="${start}" data-end="${end}" style="inset-inline-start:${((start - start_hour * 60) / span) * 100}%;width:${((end - start) / span) * 100}%;top:${8 + lane * 42}px;background:${status_color(event.status)}" title="${N.esc(event.customer || "")}">${N.esc(event.name)} ${N.esc(event.scheduled_start_time)}</button>`;
			}).join("");
			return `<div class="inst-timeline-row"><div class="inst-resource">${N.esc(resource.employee_name)}<div class="text-muted small">${N.esc(resource.designation || "")}</div></div><div class="inst-lane inst-hour-lane" style="min-height:${54 + lane * 42}px;background-size:calc(100% / ${end_hour - start_hour}) 100%">${jobs}</div></div>`;
		}).join("")}</div>`);
		const body = root.find("[data-body]");
		bind_open(body);
		body.find(".inst-lane-job").on("dragstart", function (event) {
			event.originalEvent.dataTransfer.setData("text/plain", $(this).attr("data-work-order"));
			$(this).data("dragged", true);
		});
		body.find(".inst-lane").on("dragover", (event) => event.preventDefault()).on("drop", function (event) {
			event.preventDefault();
			const name = event.originalEvent.dataTransfer.getData("text/plain");
			const work = state.events.find((row) => row.name === name);
			if (!work) return;
			const rect = this.getBoundingClientRect();
			const rtl = document.documentElement.dir === "rtl";
			const ratio = rtl ? (rect.right - event.originalEvent.clientX) / rect.width : (event.originalEvent.clientX - rect.left) / rect.width;
			const duration = Math.max(30, minutes(work.scheduled_end_time) - minutes(work.scheduled_start_time));
			let start = Math.round((start_hour * 60 + ratio * span) / 30) * 30;
			start = Math.max(start_hour * 60, Math.min(end_hour * 60 - duration, start));
			reschedule(work, state.date, time_label(start), time_label(start + duration));
		});
	}

	function render_gantt() {
		const [from, to] = range();
		const days = Math.round((parse_date(to) - parse_date(from)) / 86400000) + 1;
		const resources = resources_with_events();
		if (!state.events.length) { root.find("[data-body]").html(`<div class="inst-empty">${N.esc(__("No work orders in this range."))}</div>`); return; }
		const grouped = {};
		resources.forEach((resource) => {
			const group = resource.role || resource.designation || __("Unassigned");
			(grouped[group] = grouped[group] || []).push(resource);
		});
		let html = `<div class="inst-timeline">${gantt_axis(from, days)}`;
		Object.entries(grouped).forEach(([group, rows]) => {
			const only_unassigned = group === __("Unassigned") && rows.length === 1 && !rows[0].name;
			if (!only_unassigned) {
				html += `<div class="inst-timeline-row inst-group-row"><div class="inst-resource">${N.esc(__(group))}</div><div class="inst-lane" style="background-size:calc(100% / ${days}) 100%"></div></div>`;
			}
			rows.forEach((resource) => {
				const jobs = resource.events.map((event) => {
					const offset = Math.round((parse_date(event.scheduled_date) - parse_date(from)) / 86400000);
					const overdue = event.scheduled_date < today && !["Closed", "Cancelled"].includes(event.status);
					return `<button type="button" class="inst-gantt-job" draggable="true" data-work-order="${N.esc(event.name)}" style="inset-inline-start:${(offset / days) * 100}%;width:${100 / days}%;background:${overdue ? "#dc2626" : status_color(event.status)}" title="${N.esc(event.customer || "")}">${N.esc(event.name)}</button>`;
				}).join("");
				html += `<div class="inst-timeline-row"><div class="inst-resource">${N.esc(resource.employee_name)}</div><div class="inst-lane" data-gantt-lane style="background-size:calc(100% / ${days}) 100%">${jobs}</div></div>`;
			});
		});
		root.find("[data-body]").html(`${html}</div>`);
		const body = root.find("[data-body]");
		bind_open(body);
		body.find(".inst-gantt-job").on("dragstart", function (event) {
			event.originalEvent.dataTransfer.setData("text/plain", $(this).attr("data-work-order"));
			$(this).data("dragged", true);
		});
		body.find("[data-gantt-lane]").on("dragover", (event) => event.preventDefault()).on("drop", function (event) {
			event.preventDefault();
			const name = event.originalEvent.dataTransfer.getData("text/plain");
			const work = state.events.find((row) => row.name === name);
			if (!work) return;
			const rect = this.getBoundingClientRect();
			const rtl = document.documentElement.dir === "rtl";
			const ratio = rtl ? (rect.right - event.originalEvent.clientX) / rect.width : (event.originalEvent.clientX - rect.left) / rect.width;
			const offset = Math.max(0, Math.min(days - 1, Math.floor(ratio * days)));
			reschedule(work, add_days(from, offset), work.scheduled_start_time, work.scheduled_end_time);
		});
	}

	function render_view() {
		root.find("[data-view]").removeClass("active").filter(`[data-view="${state.view}"]`).addClass("active");
		const [from, to] = range();
		root.find("[data-subtitle]").text(from === to ? N.date_label(from) : `${N.date_label(from)} - ${N.date_label(to)}`);
		({ map: render_map, calendar: render_calendar, grid: render_grid, timeline: render_timeline, gantt: render_gantt })[state.view]();
	}

	async function load() {
		root.find("[data-body]").html(`<div class="inst-loading">${N.esc(__("Loading..."))}</div>`);
		const [from, to] = range();
		try {
			const response = await frappe.call({
				method: `${N.api}.get_schedule`,
				args: {
					from_date: from, to_date: to,
					search: root.find("[data-search]").val() || null,
					status: root.find("[data-status]").val() || null,
					employee: root.find("[data-employee]").val() || null,
				},
			});
			const data = response.message || {};
			state.events = data.events || [];
			state.resources = data.resources || [];
			state.unlocated = data.unlocated || [];
			state.map_default_center = data.map_default_center || null;
			const select = root.find("[data-employee]");
			const current = select.val();
			select.empty().append(`<option value="">${N.esc(__("All employees"))}</option>`);
			state.resources.forEach((resource) => select.append(`<option value="${N.esc(resource.name)}">${N.esc(resource.employee_label || resource.employee_name)}</option>`));
			select.val(current || "");
			render_view();
		} catch (e) {
			root.find("[data-body]").html(N.error_html(__("Only an installation manager can view the schedule.")));
		}
	}

	root.find("[data-view]").on("click", function () { state.view = $(this).attr("data-view"); load(); });
	root.find("[data-date]").on("change", function () { state.date = $(this).val() || today; load(); });
	root.find("[data-mode]").on("change", function () { state.mode = $(this).val(); load(); });
	root.find("[data-status], [data-employee]").on("change", load);
	root.find("[data-search]").on("input", () => { clearTimeout(timer); timer = setTimeout(load, 300); });
	root.find("[data-today]").on("click", () => { state.date = today; root.find("[data-date]").val(today); load(); });
	root.find("[data-nav]").on("click", function () {
		const direction = Number($(this).attr("data-nav"));
		const step = state.view === "calendar" || state.mode === "month" ? 30 : state.mode === "week" || state.view === "gantt" ? 7 : 1;
		state.date = add_days(state.date, direction * step);
		root.find("[data-date]").val(state.date);
		load();
	});
	load();
}
