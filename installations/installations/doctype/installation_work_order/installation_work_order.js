// Installation Work Order form: paste a Google Maps link (or lat,lng) into
// "Location link" and press Enter - the pin is placed on the map.

frappe.ui.form.on("Installation Work Order", {
	onload(frm) {
		// Seed Employee title cache + name-only formatter BEFORE the
		// grids render, so team/collector cells never flash or keep
		// the HR-EMP code (owner, 2026-12-15).
		configure_employee_grid(frm);
	},
	refresh(frm) {
		configure_technician_options_menu(frm);
		configure_technician_readonly(frm);
		install_workflow_action_confirmations(frm);
		configure_installation_job_type(frm);
		const supervisor = frappe.user.has_role("System Manager") || frappe.user.has_role("Installation Manager");

		// Status action buttons FIRST: they must appear even if a summary
		// panel below fails to render, so they are added before any
		// rendering that could throw. The status field is read-only: the
		// Installation Work Order Workflow drives it, so every button
		// below runs a workflow action (frappe.model.workflow.apply_workflow)
		// instead of setting the status directly.
		// The Assign button is gone (Osama, 2026-12-01): saving an Open
		// order that already has a team moves it to Assigned by itself
		// (see auto_assign_on_team_save in the .py), so no button is
		// needed. The Assign workflow transition itself still exists.
		// Only the assigned technician/driver starts the work (owner
		// rule, 2026-12-13): the button is hidden for manager,
		// supervisor and assistant; the server enforces it too.
		// Invoice buttons only when service items were added that
		// will be calculated in the draft (owner, 2026-12-15):
		// manually added rows (not Sales Order rows, already on the
		// order invoice), or the main service of an external order.
		// Mirrors has_billable_service_items in api/billing.py.
		const has_billable_services = Boolean(
			(frm.doc.additional_services || []).some(
				(row) => row.service_item && row.source !== "Sales Order" && Number(row.qty || 0) > 0
			) || (!frm.doc.sales_order
				&& ["External Installation", "External Maintenance"].includes(frm.doc.installation_job_type)
				&& frm.doc.service_item)
		);
		const assigned_collector = Boolean(
			(frm.doc.__onload && frm.doc.__onload.collection_options || {}).is_assigned_collector
		);
		if (!frm.is_new() && ["Open", "Assigned"].includes(frm.doc.status) && assigned_collector) {
			frm.add_custom_button(__("Start Work"), () => {
				confirm_work_order_action(frm, "Start Work", () =>
					apply_workflow_action(frm, "Start Work")
				);
			});
		}
		// Finishing is likewise only for the assigned technician/
		// driver (owner rule, 2026-12-13): hidden for manager,
		// supervisor and assistant; the server enforces it too.
		if (!frm.is_new() && frm.doc.status === "In Progress" && assigned_collector) {
			frm.add_custom_button(__("Finish Work"), () => {
				confirm_work_order_action(frm, "Finish Work", () =>
					apply_workflow_action(frm, "Finish Work")
				);
			});
		}
		if (!frm.is_new() && frm.doc.status === "Done - Pending Approval" && supervisor && !frm.doc.work_approved) {
			frm.add_custom_button(__("Approve Work"), () => {
				confirm_work_order_action(frm, "Approve Work", () => {
					frm.set_value("work_approved", 1);
					frm.save();
				});
			});
		}
		if (!frm.is_new() && frm.doc.status === "Done - Pending Approval" && supervisor) {
			frm.add_custom_button(__("Return Work"), () => {
				confirm_work_order_action(frm, "Return Work", async () => {
					// apply_workflow reloads the document from the database,
					// discarding unsaved changes, so the approval reset is
					// saved first and the workflow action runs after it.
					// Only save when the form is actually dirty: frm.save()
					// with no changes never settles its promise (Frappe's
					// save.js "No changes" path never calls the callback),
					// so awaiting it here would hang the button forever
					// and the workflow action would never run.
					frm.set_value("work_approved", 0);
					if (frm.is_dirty()) {
						await frm.save();
					}
					apply_workflow_action(frm, "Return Work");
				});
			});
		}
		if (!frm.is_new() && frm.doc.status === "Done - Pending Approval" && supervisor && frm.doc.work_approved) {
			frm.add_custom_button(__("Close"), () => {
				confirm_work_order_action(frm, "Close", () =>
					apply_workflow_action(frm, "Close")
				);
			});
			if (has_billable_services) frm.add_custom_button(__("Close Without Invoice"), () => {
				confirm_work_order_action(frm, "Close Without Invoice", async () => {
					// The flag lives in the Close tab, which is easy to miss,
					// so this button ticks it and closes in one press (Osama,
					// 2026-11-30). apply_workflow reloads the document from
					// the database, discarding unsaved changes, so the flag
					// is saved first and the workflow action runs after it.
					// Only save when the form is actually dirty (see Return
					// Work above): frm.save() with no changes never settles.
					frm.set_value("close_without_invoice", 1);
					if (frm.is_dirty()) {
						await frm.save();
					}
					apply_workflow_action(frm, "Close");
				});
			});
		}
		if (!frm.is_new() && supervisor && frm.doc.work_approved && frm.doc.status !== "Cancelled" && !frm.doc.sales_invoice && has_billable_services && frappe.model.can_create("Sales Invoice")) {
			frm.add_custom_button(__("Create Invoice Draft"), () => {
				confirm_work_order_action(frm, "Create Invoice Draft", async () => {
					if (frm.is_dirty()) await frm.save();
					frappe.model.open_mapped_doc({
						method: "installations.installations.api.billing.make_invoice",
						source_name: frm.doc.name,
					});
				});
			});
		}
		if (!frm.is_new() && supervisor && frm.doc.sales_invoice && has_billable_services) {
			frm.add_custom_button(__("Create Invoice Draft"), () => {
				frappe.msgprint(__("Invoice draft {0} already exists for this work order. Delete it first if you want to create another draft.", [frm.doc.sales_invoice]));
			});
		}
		if (!frm.is_new() && supervisor && ["Open", "Assigned", "In Progress"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Cancel Work Order"), () => {
				confirm_work_order_action(frm, "Cancel", () =>
					apply_workflow_action(frm, "Cancel")
				);
			});
		}
		if (!frm.is_new() && supervisor && frm.doc.status === "Closed") {
			frm.add_custom_button(__("Reopen Work Order"), () => {
				confirm_work_order_action(frm, "Reopen", () =>
					apply_workflow_action(frm, "Reopen")
				);
			});
		}
		// Manual creation from a Sales Order the automatic trigger
		// skipped (owner, 2026-12-13): manager/supervisor only, on a
		// fresh unsaved Work Order. The picker lives in
		// native_screens.js and creates the Work Order server-side
		// with the automatic data, then opens it.
		if (frm.is_new() && supervisor) {
			frm.add_custom_button(__("From Sales Order"), () => {
				frappe.require("/assets/installations/js/native_screens.js", () => {
					window.InstallationsNative.create_from_sales_order();
				});
			});
		}
		// All Work Orders opens the native list in the same tab.
		frm.add_custom_button(__("All Work Orders"), () => {
			frappe.set_route("installation-native-work-orders");
		});

		bind_location_link(frm);
		bind_location_pin_navigation(frm);
		bind_employee_assignment_queries(frm);
		configure_native_detail(frm);
		bind_12h_time_fields(frm);
		// A fresh Work Order starts with its one crew row ready to fill.
		if (frm.is_new() && !(frm.doc.team || []).length) {
			frm.add_child("team");
		}
		// The team is the crew that executed the work. Only a
		// supervisor may change it — and once the work is finished
		// (Done - Pending Approval or Closed) not even a supervisor
		// may change it (Osama, 2026-11-30).
		frm.set_df_property("team", "read_only", !supervisor || ["Done - Pending Approval", "Closed", "Cancelled"].includes(frm.doc.status));
		frm.set_df_property("work_approved", "read_only", !supervisor);
		configure_collections_grid(frm);
		update_services_totals(frm);
		try {
			render_visit_summary(frm);
		} catch (e) {
			console.error("Installation Work Order: visit summary failed", e);
		}
		if (!frm.is_new()) {
			const name = frm.doc.name;
			frappe.call({
				method: "installations.installations.api.visit_summary.get_visit_panel",
				args: { work_order: name },
			}).then(({ message }) => {
				if (frm.doc.name !== name || !message) return;
				frm.doc.__onload = {
					...frm.doc.__onload,
					visit_summary: message.summary,
					collection_options: message.collection_options,
				};
				// After a grid save the server may have merged
				// same-type rows into one; sync the grid with the
				// saved rows so the merged-away row disappears at
				// once. Never while dirty — unsaved edits win.
				if (!frm.is_dirty()) {
					sync_collection_rows(frm, message.collections, message.modified);
				}
				render_visit_summary(frm);
				configure_collections_grid(frm);
			});
		}
	},
	// A new Collections row belongs to the person who is logged in and
	// adding it — fill their own Employee in automatically. The
	// Collector column is read-only in the grid (see
	// configure_collections_grid), so it cannot be changed to someone
	// else, and the server enforces the same rule in
	// validate_collections (and defaults a blank collector there too,
	// in case a stale form left it empty). set_value is used (not a
	// direct assignment) so the Link field's display name is fetched;
	// the grid is refreshed once that resolves, otherwise the cell
	// keeps showing the empty placeholder.
	collections_add(frm, cdt, cdn) {
		if (frm.doc.status !== "In Progress") {
			frm.doc.collections = (frm.doc.collections || []).filter((row) => row.name !== cdn);
			frm.refresh_field("collections");
			frappe.msgprint(__("Collections can only be recorded or changed while the work order is In Progress. Start the work first, and record collections before Finish Work."));
			return;
		}
		const current = (frm.doc.__onload && frm.doc.__onload.collection_options || {}).current_collector;
		if (current) {
			frappe.model.set_value(cdt, cdn, "collector", current).then(() => {
				frm.refresh_field("collections");
				// Re-lock the mode on the saved rows (the new row
				// stays editable so its mode can be chosen).
				lock_collection_mode(frm);
			});
		}
	},
	// Re-bind the pin navigation when the location changes (the control
	// may re-render the map, dropping the marker listener).
	location(frm) {
		localize_location_map(frm);
		apply_empty_location_map_default(frm);
		bind_location_pin_navigation(frm);
	},
	// The Services table totals update live as rows are added or removed.
	additional_services_add(frm) {
		update_services_totals(frm);
	},
	additional_services_remove(frm) {
		update_services_totals(frm);
	},
});

// A Collections row belongs to the person who is logged in. The
// collections_add handler above fills it when the row is created, but
// if the row is still blank when the user starts typing (a stale form,
// a missed event), fill it here as well — on the first field the user
// touches — so the collector is never left empty on save. The server
// defaults it too (validate_collections), so all three layers agree.
function fill_collection_collector(frm, cdt, cdn) {
	const row = frappe.model.get_doc(cdt, cdn);
	if (!row || row.collector) return;
	const current = (frm.doc.__onload && frm.doc.__onload.collection_options || {}).current_collector;
	if (!current) return;
	frappe.model.set_value(cdt, cdn, "collector", current).then(() => {
		frm.refresh_field("collections");
	});
}

frappe.ui.form.on("Installation Work Order Collection", {
	amount(frm, cdt, cdn) {
		fill_collection_collector(frm, cdt, cdn);
	},
	mode_of_payment(frm, cdt, cdn) {
		fill_collection_collector(frm, cdt, cdn);
	},
});

// The team is one or more rows, each with three columns: Technician,
// Driver and Assistant — so a Work Order can carry more than one
// Technician, Driver or Assistant when the job needs it. Each column's
// picker lists only members with that role, and a person picked anywhere
// on the team (any row, any column) is hidden from every other picker,
// so the same person cannot be added twice. Any one person on any row is
// enough. The server-side validate() is the backstop (a typed-in value
// bypasses the pickers), so both layers together make the rule airtight.
const TEAM_COLUMNS = [
	["technician", "Technician"],
	["driver", "Driver"],
	["assistant", "Assistant"],
];

// Collections tab: only a Technician/Driver assigned to this Work Order
// may add or change rows, and only while the order is In Progress
// (after Start Work, before Finish Work). Managers, accounts and
// everyone else see the grid
// read-only — the server-side validate_collections() is the backstop
// (a typed-in value bypasses the grid), so both layers together make
// the rule airtight.
//
// Each person records their own collections: the driver and the
// technician each have their own login, and no one can pick someone
// else as the collector. A new row gets the logged-in user's own
// Employee filled in automatically, and the Collector column is
// read-only in the grid, so the name cannot be changed to another
// person. (The banner collection form works the same way — the
// collector there is the logged-in user, locked.)
function configure_collections_grid(frm) {
	const options = (frm.doc.__onload && frm.doc.__onload.collection_options) || {};
	const can_edit = Boolean(options.can_record) && frm.doc.status === "In Progress";
	frm.set_df_property("collections", "read_only", !can_edit);
	const grid = frm.fields_dict.collections && frm.fields_dict.collections.grid;
	if (grid) {
		// The collector is the person who is logged in — never a
		// picker for someone else.
		grid.update_docfield_property("collector", "read_only", 1);
		// The payment method is set when the row is added and cannot
		// be changed after that (Osama, 2026-11-30, WO-41). Only the
		// amount can be corrected after adding. A new row (still
		// unsaved) keeps the mode editable so it can be chosen.
		lock_collection_mode(frm);
		// The collector name and payment method stay plain text so a
		// click does not take field staff away from the Work Order.
		disable_collection_links(frm);
	}
	const current = options.current_collector;
	frm.set_query("collector", "collections", function () {
		if (!current) return { filters: [["Employee", "name", "=", ""]] };
		return { filters: [["Employee", "name", "=", current]] };
	});
}

// Lock the payment method on saved Collections rows: a row that is
// already in the database keeps its mode — only the amount can be
// edited after adding. A brand-new row (still unsaved) keeps the
// mode editable so the technician can choose it. The server enforces
// the same rule in validate_collections, so this is the visible
// layer, not the only one.
function lock_collection_mode(frm) {
	const grid = frm.fields_dict.collections && frm.fields_dict.collections.grid;
	if (!grid || !grid.grid_rows) return;
	grid.grid_rows.forEach((grid_row) => {
		if (!grid_row || !grid_row.doc) return;
		const is_new = Boolean(grid_row.doc.__islocal);
		if (typeof grid_row.toggle_editable === "function") {
			grid_row.toggle_editable("mode_of_payment", is_new);
		}
	});
}

// The collector name and payment method in the Collections grid stay
// plain text. The click is stopped (delegated, so it survives grid
// re-renders) and the link styling is removed. The receipt-entry
// (Payment Entry) column is left as a link — Accounts opens it.
function disable_collection_links(frm) {
	const field = frm.fields_dict.collections;
	if (!field || !field.$wrapper) return;
	const wrapper = field.$wrapper;
	wrapper.off("click.collection-links").on(
		"click.collection-links",
		"[data-fieldname='collector'] a, [data-fieldname='mode_of_payment'] a, [data-fieldname='payment_entry'] a, [data-fieldname='journal_entry'] a",
		function (e) {
			e.preventDefault();
			e.stopPropagation();
			return false;
		}
	);
	if (!document.getElementById("collection-links-css")) {
		const style = document.createElement("style");
		style.id = "collection-links-css";
		style.textContent =
			"[data-fieldname='collections'] [data-fieldname='collector'] a, " +
			"[data-fieldname='collections'] [data-fieldname='mode_of_payment'] a, " +
			"[data-fieldname='collections'] [data-fieldname='payment_entry'] a, " +
			"[data-fieldname='collections'] [data-fieldname='journal_entry'] a " +
			"{ color: inherit !important; text-decoration: none !important; cursor: default !important; pointer-events: none; }";
		document.head.appendChild(style);
	}
}

// The Time picker is 24-hour only (a Frappe limitation), but typing a
// 12-hour time — "2:30 م", "2:30 PM", "12:00 ص" — converts it to 24-hour
// automatically for storage. A plain "2:30" with no marker keeps
// Frappe's own 24-hour handling (02:30), and the picker itself stays
// 24-hour.
function parse_12h_time(raw) {
	if (!raw) return null;
	const text = String(raw).trim();
	if (!text) return null;
	// Marker: م / مساء = PM, ص / صباح = AM (Arabic), PM / AM (English).
	let is_pm = null;
	if (/م/.test(text)) is_pm = true;
	else if (/ص/.test(text)) is_pm = false;
	else if (/PM/i.test(text)) is_pm = true;
	else if (/AM/i.test(text)) is_pm = false;
	if (is_pm === null) return null;
	// Strip the marker (longest words first, so "مساء" does not leave
	// "ساء" behind), then read H:MM, H, HMM or H.MM.
	const cleaned = text
		.replace(/مساء|صباحا|صباح|م|ص/gi, "")
		.replace(/PM|AM/gi, "")
		.trim()
		.replace(/\./g, ":")
		.replace(/\s+/g, "");
	let hour;
	let minute;
	let m = cleaned.match(/^(\d{1,2}):(\d{1,2})$/);
	if (m) {
		hour = parseInt(m[1], 10);
		minute = parseInt(m[2], 10);
	} else if ((m = cleaned.match(/^(\d{3,4})$/))) {
		const digits = m[1];
		if (digits.length === 3) {
			hour = parseInt(digits[0], 10);
			minute = parseInt(digits.slice(1), 10);
		} else {
			hour = parseInt(digits.slice(0, 2), 10);
			minute = parseInt(digits.slice(2), 10);
		}
	} else if ((m = cleaned.match(/^(\d{1,2})$/))) {
		hour = parseInt(m[1], 10);
		minute = 0;
	} else {
		return null;
	}
	if (hour < 1 || hour > 12 || minute < 0 || minute > 59) return null;
	if (is_pm) {
		if (hour !== 12) hour += 12;
	} else if (hour === 12) {
		hour = 0;
	}
	return `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:00`;
}

function bind_12h_time_fields(frm) {
	// The Time picker is 24-hour only, but typing a 12-hour time is
	// converted here, inside Frappe's own parsing pipeline: the
	// control's parse() receives the raw typed text, so a 12-hour
	// marker ("2:30 م", "2:30 PM") is turned into 24-hour before
	// Frappe stores it. Overriding parse on the instance (not the
	// class) keeps the change local to these two fields. The override
	// is re-applied on every refresh because the control can be
	// re-created when the field re-renders; the flag stops the same
	// instance from being wrapped twice.
	for (const fieldname of ["scheduled_start_time", "scheduled_end_time"]) {
		const field = frm.fields_dict[fieldname];
		if (!field || field.__wo12h_patched) continue;
		const orig_parse = field.parse.bind(field);
		field.parse = function (value) {
			const parsed = parse_12h_time(value);
			if (parsed) return parsed;
			return orig_parse(value);
		};
		field.__wo12h_patched = true;
	}
}

// Every state-changing Work Order action asks first (owner rule,
	// 2026-12-13): Start, Finish, Collect, Return, Approve, Close,
	// Close Without Invoice, Cancel, Reopen, Create Invoice Draft and
	// Assign from the standard Workflow menu. The dialog shows the work
	// order and customer, plus amounts where money is involved. Plain
	// Save and navigation buttons do not confirm.
	function confirm_work_order_action(frm, action, on_confirm, extra_facts, on_cancel) {
		const prompts = {
			Assign: __("Assign this work order?"),
			"Start Work": __("Start work on this work order?"),
			"Finish Work": __("Finish work on this work order?"),
			"Approve Work": __("Approve the work on this work order?"),
			"Return Work": __("Return this work order to In Progress?"),
			Close: __("Close this work order?"),
			"Close Without Invoice": __("Close this work order without an invoice?"),
			"Create Invoice Draft": __("Create an invoice draft for this work order?"),
			Cancel: __("Cancel this work order?"),
			Reopen: __("Reopen this work order?"),
			Collect: __("Record this collection?"),
		};
		const summary = (frm.doc.__onload && frm.doc.__onload.visit_summary) || {};
		const facts = [
			[__("Work Order"), frm.doc.name],
			[__("Customer"), summary.customer_name || frm.doc.customer || "-"],
		];
		if (frm.doc.scheduled_date) {
			facts.push([__("Scheduled Date"), frm.doc.scheduled_date]);
		}
		const money_actions = [
			"Finish Work",
			"Approve Work",
			"Close",
			"Close Without Invoice",
			"Create Invoice Draft",
			"Cancel",
		];
		if (money_actions.includes(action) && summary.currency) {
			facts.push([
				__("Amount received"),
				format_currency(summary.amount_received || 0, summary.currency),
			]);
			// Fixed original amount, same as the summary bar headline:
			// collections do not decrease it (owner rule, 2026-12-14).
			const original_amount =
				summary.amount_to_collect_original ?? summary.amount_to_collect;
			facts.push([
				__("Amount to collect"),
				original_amount == null
					? __("Pending confirmation")
					: format_currency(original_amount, summary.currency),
			]);
		}
		for (const fact of extra_facts || []) facts.push(fact);
		const esc = (value) => frappe.utils.escape_html(String(value));
		const message =
			`<p><strong>${esc(prompts[action] || __("Are you sure?"))}</strong></p>` +
			"<ul>" +
			facts
				.map(([label, value]) => `<li><strong>${esc(label)}:</strong> ${esc(value)}</li>`)
				.join("") +
			"</ul>";
		frappe.confirm(message, on_confirm, on_cancel || null, "Confirm", "Cancel");
	}

	// Pure technician/driver options menu: only Reload, Remind Me and
	// Email remain. Toggle Sidebar, Jump to Field, Links/Connections,
	// Copy to Clipboard, Undo, Redo and every other standard item are
	// removed. Manager/supervisor keep the full standard menu.
	function is_pure_technician_form() {
		return (
			frappe.session.user !== "Administrator" &&
			frappe.user.has_role("Installation Technician") &&
			!frappe.user.has_role("Installation Manager") &&
			!frappe.user.has_role("System Manager")
		);
	}

	function configure_technician_options_menu(frm) {
		if (!frm.page || !is_pure_technician_form()) return;
		const keep = new Set([
			__("Reload"), __("Remind Me"), __("Email"),
			"Reload", "Remind Me", "Email",
		]);
		if (!frm.page.__inst_technician_menu) {
			const original_add_menu_item = frm.page.add_menu_item.bind(frm.page);
			frm.page.add_menu_item = function (label, click, standard, shortcut, show_parent, group) {
				if (!keep.has(label)) return $();
				return original_add_menu_item(label, click, standard, shortcut, show_parent, group);
			};
			frm.page.__inst_technician_menu = true;
		}
		if (frm.page.menu) {
			frm.page.menu.find("li").each(function () {
				const text = $(this).text().trim();
				let allowed = false;
				for (const label of keep) {
					if (text === label || text.startsWith(label + " ") || text.startsWith(label + "\t")) {
						allowed = true;
						break;
					}
				}
				if (!allowed) $(this).remove();
			});
		}
	}

	// Pure field staff are read-only except Start/Finish, collections,
	// the Technician's Work report/notes/photos, execution date and
	// execution quantities. Every linked document value (Customer,
	// Sales Order/Invoice, Employee, Item, Warehouse, vouchers, ...)
	// is plain text: no anchor, no hover card, no navigation, including
	// child-table row-edit dialogs.
	function configure_technician_readonly(frm) {
		if (!is_pure_technician_form()) return;
		document.body.classList.add("inst-technician-readonly");
		const readonly_fields = [
			"installation_job_type", "sales_order", "sales_invoice", "customer",
			"customer_phone", "customer_phone_2", "customer_address",
			"scheduled_date", "scheduled_start_time", "scheduled_end_time",
			"team", "location_link", "location", "notes", "sales_order_notes",
			"work_approved", "sales_items", "bundle_components",
			"additional_services", "company", "cost_center", "service_item",
			"status",
		];
		for (const fieldname of readonly_fields) {
			if (frm.fields_dict[fieldname]) frm.set_df_property(fieldname, "read_only", 1);
		}
		strip_technician_document_links();
		if (!window.__inst_technician_link_lock) {
			window.__inst_technician_link_lock = true;
			document.addEventListener("click", function (event) {
				const anchor = event.target.closest && event.target.closest("a");
				if (anchor && is_external_document_anchor(anchor)) {
					event.preventDefault();
					event.stopPropagation();
					return false;
				}
			}, true);
			const observer = new MutationObserver(() => strip_technician_document_links());
			observer.observe(document.body, { childList: true, subtree: true });
		}
		if (!document.getElementById("inst-technician-readonly-css")) {
			const style = document.createElement("style");
			style.id = "inst-technician-readonly-css";
			style.textContent = [
				"body.inst-technician-readonly .form-links,",
				"body.inst-technician-readonly .form-sidebar,",
				"body.inst-technician-readonly .layout-side-section { display:none !important; }",
				"body.inst-technician-readonly [data-fieldtype='Link'] a,",
				"body.inst-technician-readonly .grid-row a,",
				"body.inst-technician-readonly .modal-dialog a[data-doctype] {",
				"  color:inherit !important; text-decoration:none !important;",
				"  cursor:default !important; pointer-events:none !important; }",
				"body.inst-technician-readonly [data-fieldtype='Link'] .link-btn { display:none !important; }",
			].join("\n");
			document.head.appendChild(style);
		}
	}

	function is_external_document_anchor(anchor) {
		const doctype = anchor.getAttribute("data-doctype");
		if (doctype && doctype !== "Installation Work Order") return true;
		const href = anchor.getAttribute("href") || "";
		if (!href || href.startsWith("#") || href.startsWith("tel:") || href.startsWith("mailto:")) return false;
		if (href.includes("google.com/maps")) return false;
		const path = href.replace(/^https?:\/\/[^/]+/, "").replace(/^\/+/, "");
		if (
			path.startsWith("desk/installations/installation-native-work-orders") ||
			path.startsWith("desk/installations/installation-work-order") ||
			path.startsWith("desk/installation-work-order") ||
			path.startsWith("app/installation-native-work-orders") ||
			path.startsWith("app/installation-work-order")
		) return false;
		return path.startsWith("desk/") || path.startsWith("app/");
	}

	function strip_technician_document_links() {
		if (!is_pure_technician_form()) return;
		document.querySelectorAll("a").forEach((anchor) => {
			if (!is_external_document_anchor(anchor)) return;
			anchor.removeAttribute("href");
			anchor.removeAttribute("data-doctype");
			anchor.removeAttribute("data-name");
			anchor.removeAttribute("title");
			anchor.setAttribute("aria-disabled", "true");
			anchor.style.pointerEvents = "none";
			anchor.style.color = "inherit";
			anchor.style.textDecoration = "none";
			anchor.style.cursor = "default";
		});
		document.querySelectorAll("[data-doctype]").forEach((element) => {
			if (element.getAttribute("data-doctype") !== "Installation Work Order") {
				element.removeAttribute("data-doctype");
				element.removeAttribute("data-name");
				element.removeAttribute("title");
			}
		});
	}

	function install_workflow_action_confirmations(frm) {
		if (!frm.page || frm.page.__inst_action_confirmations) return;
		const original_add_action_item = frm.page.add_action_item.bind(frm.page);
		const workflow_actions = new Map(
			["Assign", "Start Work", "Finish Work", "Return Work", "Close", "Cancel", "Reopen"].map(
				(action) => [__(action), action]
			)
		);
		frm.page.add_action_item = function (label, action, standard) {
			const workflow_action = !standard && workflow_actions.get(label);
			// Start Work and Finish Work are only for the assigned
			// technician/driver: keep them out of the standard
			// Workflow menu for everyone else (manager, supervisor,
			// assistant, unassigned).
			if (
				["Start Work", "Finish Work"].includes(workflow_action) &&
				!((frm.doc.__onload && frm.doc.__onload.collection_options) || {}).is_assigned_collector
			) {
				return;
			}
			if (!workflow_action || typeof action !== "function") {
				return original_add_action_item(label, action, standard);
			}
			return original_add_action_item(
				label,
				() => confirm_work_order_action(frm, workflow_action, action),
				standard
			);
		};
		frm.page.__inst_action_confirmations = true;
	}

	// Run one Workflow action on this Work Order ("Assign", "Start Work",
// "Finish Work", "Return Work", "Close"). The Workflow drives the
// status field, which is read-only in the form. After the action the
// form reloads; a failed action (wrong state, missing role, or a
// validate() gate such as an unapproved or uninvoiced close) is shown
// by frappe.call.
function apply_workflow_action(frm, action) {
	frappe.call({
		method: "frappe.model.workflow.apply_workflow",
		args: { doc: frm.doc, action },
		callback() {
			frm.reload_doc();
		},
	});
}

function parse_location_link_js(value) {
	if (!value || typeof value !== "string") return null;
	const text = value.trim();
	if (!text) return null;

	const valid = (lat, lng) => {
		lat = parseFloat(lat);
		lng = parseFloat(lng);
		if (isNaN(lat) || isNaN(lng)) return null;
		if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return null;
		return { lat, lng };
	};

	// Plain "lat, lng"
	let m = text.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
	if (m) {
		const c = valid(m[1], m[2]);
		if (c) return c;
	}

	// Google Maps "@lat,lng" in a place URL
	m = text.match(/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/);
	if (m) {
		const c = valid(m[1], m[2]);
		if (c) return c;
	}

	// Google Maps data param "!3dLAT!4dLNG"
	m = text.match(/!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)/);
	if (m) {
		const c = valid(m[1], m[2]);
		if (c) return c;
	}

	// Google Maps search URL: /maps/search/<lat>,<lng> (also /maps/search/<lat>,+<lng>)
	m = text.match(/\/search\/(-?\d+(?:\.\d+)?),\+?(-?\d+(?:\.\d+)?)/);
	if (m) {
		const c = valid(m[1], m[2]);
		if (c) return c;
	}

	// Query parameters: q / query / destination / center / ll
	try {
		const url = new URL(text);
		for (const key of ["q", "query", "destination", "center", "ll"]) {
			const raw = url.searchParams.get(key);
			if (raw) {
				const mm = raw
					.trim()
					.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)/);
				if (mm) {
					const c = valid(mm[1], mm[2]);
					if (c) return c;
				}
			}
		}
	} catch (e) {
		// not a URL - nothing more to try
	}

	return null;
}

function location_geojson_js(lat, lng) {
	return JSON.stringify({
		type: "FeatureCollection",
		features: [
			{
				type: "Feature",
				properties: {},
				geometry: { type: "Point", coordinates: [lng, lat] },
			},
		],
	});
}

function set_location_from_coords(frm, lat, lng) {
	frm.set_value("location", location_geojson_js(lat, lng));
	// Move the map to the new location once the control redraws.
	setTimeout(() => {
		const ctrl = frm.fields_dict.location;
		if (ctrl && ctrl.map) ctrl.map.setView([lat, lng], 15);
	}, 400);
}

function apply_location_link(frm, raw_value) {
	const value = (raw_value || "").trim();
	if (!value) return;
	if (frm.__inst_last_applied_link === value) return;

	// Fast path: the value itself holds coordinates.
	const coords = parse_location_link_js(value);
	if (coords) {
		frm.__inst_last_applied_link = value;
		set_location_from_coords(frm, coords.lat, coords.lng);
		return;
	}

	// Short links (maps.app.goo.gl) need the server to follow the redirect.
	if (/^https?:\/\//i.test(value)) {
		frappe.call({
			method: "installations.installations.api.geocoding.resolve_location_link",
			args: { value },
			callback(r) {
				if (r.message && r.message.lat != null) {
					frm.__inst_last_applied_link = value;
					set_location_from_coords(frm, r.message.lat, r.message.lng);
				} else {
					frappe.msgprint(
						__("Could not understand the pasted location link. It will be tried again on save.")
					);
				}
			},
		});
	} else {
		frappe.msgprint(
			__("Could not understand the pasted location link. It will be tried again on save.")
		);
	}
}

function localize_location_map(frm, attempts) {
	const field = frm.fields_dict.location;
	const wrapper = field && field.$wrapper && field.$wrapper[0];
	if (!wrapper) return;
	const english_help = "Copy and share this link to open location in Google Maps";
	wrapper.querySelectorAll(".help-box, .text-muted, .small").forEach((node) => {
		if ((node.textContent || "").trim() === english_help) {
			node.textContent = __(english_help);
		}
	});
	const zoom_in = wrapper.querySelector(".leaflet-control-zoom-in");
	const zoom_out = wrapper.querySelector(".leaflet-control-zoom-out");
	if (zoom_in) { zoom_in.title = __("Zoom in"); zoom_in.setAttribute("aria-label", __("Zoom in")); }
	if (zoom_out) { zoom_out.title = __("Zoom out"); zoom_out.setAttribute("aria-label", __("Zoom out")); }
	if ((!zoom_in || !zoom_out) && (attempts || 0) < 5) {
		setTimeout(() => localize_location_map(frm, (attempts || 0) + 1), 400);
	}
}

function apply_empty_location_map_default(frm, attempts) {
	const field = frm.fields_dict.location;
	const wrapper = field && field.$wrapper && field.$wrapper[0];
	if (!wrapper) return;
	let note = wrapper.querySelector(".inst-location-empty-note");
	if (work_order_coords(frm)) {
		if (note) note.remove();
		return;
	}
	if (!note) {
		note = document.createElement("div");
		note.className = "inst-location-empty-note alert alert-info";
		note.style.margin = "8px 0";
		const map_node = wrapper.querySelector(".leaflet-container");
		if (map_node && map_node.parentNode) map_node.parentNode.insertBefore(note, map_node);
		else wrapper.appendChild(note);
	}
	note.textContent = __("No location set yet. Paste a Google Maps link above or choose a point on the map.");
	const map = field.map;
	if (!map || typeof map.setView !== "function") {
		if ((attempts || 0) < 5) {
			setTimeout(() => apply_empty_location_map_default(frm, (attempts || 0) + 1), 400);
		}
		return;
	}
	const bounds = frm.__inst_map_default_bounds;
	if (Array.isArray(bounds) && bounds.length === 2 && typeof map.fitBounds === "function") {
		// Nothing displayed: frame Giza and 6th of October.
		map.fitBounds(bounds, { padding: [20, 20] });
		return;
	}
	const center = frm.__inst_map_default_center;
	if (center && isFinite(center.lat) && isFinite(center.lng)) {
		map.setView([center.lat, center.lng], 11);
	} else {
		map.fitBounds([[29.85, 30.85], [30.10, 31.25]], { padding: [20, 20] });
	}
}

function bind_location_link(frm) {
	const field = frm.fields_dict.location_link;
	if (!field || !field.$input || field.__inst_location_link_bound) return;
	field.__inst_location_link_bound = true;
	field.$input.on("keydown", (e) => {
		if (e.which === 13) {
			e.preventDefault();
			apply_location_link(frm, field.$input.val());
		}
	});
	field.$input.on("change", () => apply_location_link(frm, field.$input.val()));
}

/* Tapping the pin on the Location field's map opens Google Maps
   navigation straight to that point (Osama, 2026-11-27). The tap must
   NOT move the pin: the marker click is stopped before it reaches the
   map, or the Geolocation control would treat it as "set a new
   location" at the tapped point. The control recreates the pin when
   the location changes, so new pins are bound through the map's
   layeradd event, and the binding is retried while the map is still
   rendering. */
function bind_location_pin_navigation(frm, attempts) {
	const ctrl = frm.fields_dict.location;
	if (!ctrl || !ctrl.map) {
		if ((attempts || 0) < 5) {
			setTimeout(() => bind_location_pin_navigation(frm, (attempts || 0) + 1), 400);
		}
		return;
	}
	const map = ctrl.map;
	const bindMarker = (layer) => {
		if (!layer || typeof layer.getLatLng !== "function" || layer.__inst_nav_bound) return;
		layer.__inst_nav_bound = true;
		layer.on("click", (e) => {
			if (e && e.originalEvent && e.originalEvent.stopPropagation) {
				e.originalEvent.stopPropagation();
			}
			const ll = layer.getLatLng();
			if (!ll) return;
			window.open(
				"https://www.google.com/maps/dir/?api=1&destination=" + ll.lat + "," + ll.lng,
				"_blank",
				"noopener"
			);
		});
	};
	map.eachLayer((layer) => bindMarker(layer));
	if (!map.__inst_nav_layeradd_bound) {
		map.__inst_nav_layeradd_bound = true;
		map.on("layeradd", (e) => bindMarker(e.layer));
	}
}


// Fixed top banner: a summary card that stays visible above the tab bar on
// every tab. Frappe puts fields placed before the first Tab Break into an
// implicit "Details" tab, so a truly always-visible header cannot be a
// doctype field — it is injected here by JS and re-rendered on refresh.
// The visit_summary HTML field is hidden in the doctype; this banner is
// the only visible rendering of the summary (no duplicate).
function ensure_top_banner(frm) {
	let banner = frm.$wrapper.find(".inst-top-banner");
	if (banner.length) return banner;
	banner = $('<div class="inst-top-banner">');
	const layout = frm.$wrapper.find(".form-layout");
	if (layout.length) {
		layout.before(banner);
	} else {
		frm.$wrapper.prepend(banner);
	}
	return banner;
}

// Services table styling (Osama, 2026-12-01): the table must read like
// an invoice items table — full width, with columns wide enough that
// headers ("Service unit price", "Source") are not cut off, and the
// totals under it as a bold total bar. The layout fix (the totals in
// their own section) is what makes the table full-width; this CSS is
// the safety net that keeps it that way and keeps the columns readable.
function ensure_services_table_style() {
	if (document.getElementById("inst-services-table-style")) return;
	const style = document.createElement("style");
	style.id = "inst-services-table-style";
	style.textContent = [
		// The Services table spans the full form width, even if the
		// layout ever puts it in a column again.
		'[data-fieldname="additional_services"] { grid-column: 1 / -1 !important; }',
		// The grid may scroll horizontally on a narrow screen instead
		// of squeezing the columns until their headers are cut off.
		'[data-fieldname="additional_services"] .form-grid { overflow-x: auto; }',
		'[data-fieldname="additional_services"] .grid-col { min-width: 80px !important; }',
		'[data-fieldname="additional_services"] .grid-col[data-fieldname="service_item"] { min-width: 200px !important; }',
		'[data-fieldname="additional_services"] .grid-col[data-fieldname="unit_rate"],',
		'[data-fieldname="additional_services"] .grid-col[data-fieldname="line_amount"] { min-width: 120px !important; }',
		// Totals under the table: bold, like an invoice total.
		'[data-fieldname="services_total"] .control-value,',
		'[data-fieldname="manual_services_total"] .control-value { font-weight: 700 !important; font-size: 15px !important; }',
	].join("\n");
	document.head.appendChild(style);
}

// Location link + map (Osama, 2026-12-01): no "Location" label between
// the link input and the map, and a clear gap from the input down to
// the map. The Arabic label ("رابط الموقع") stays above the textbox
// and the English hint stays below it (Frappe's default position —
// it was moved above once, then moved back).
function ensure_location_compact(frm) {
	if (!document.getElementById("inst-location-compact")) {
		const style = document.createElement("style");
		style.id = "inst-location-compact";
		style.textContent = [
			// Hide the Geolocation field's "Location" label — it sits
			// between the link input and the map.
			'[data-fieldname="location"] .control-label { display: none !important; }',
			// The divider between team and location is the Section Break
			// section_break_location in the doctype (full-width by
			// nature), so no CSS border is needed on the link field.
			'[data-fieldname="location_link"].frappe-control { grid-column: 1 / -1 !important; margin-top: 0 !important; margin-bottom: 0 !important; padding-bottom: 0 !important; }',
			// No gap between the English hint and the map (Osama,
			// 2026-12-01): the map sits directly under the hint text
			// whose last words are "on save" — distance 0. Pulled up
			// 20px (25px clipped the bottom of "on save").
			'[data-fieldname="location"].frappe-control { margin-top: -20px !important; margin-bottom: 0 !important; padding-top: 0 !important; padding-bottom: 0 !important; }',
			'[data-fieldname="notes"].frappe-control { margin-top: 0 !important; padding-top: 0 !important; }',
		].join("\n");
		document.head.appendChild(style);
	}
}

// Distinctive section labels (Osama, 2026-12-01): the main labels on
// the Supervisor tab — Location link, Team, Services, Customer, Job
// Type — are bold, slightly larger and coloured so each block stands out.
function ensure_distinct_labels() {
	if (document.getElementById("inst-distinct-labels")) return;
	const style = document.createElement("style");
	style.id = "inst-distinct-labels";
	style.textContent = [
		'[data-fieldname="location_link"] .control-label,',
		'[data-fieldname="team"] .control-label,',
		'[data-fieldname="additional_services"] .control-label,',
		'[data-fieldname="customer"] .control-label,',
		'[data-fieldname="installation_job_type"] .control-label { font-weight: 700 !important; font-size: 15px !important; color: #1a5fb4 !important; }',
	].join("\n");
	document.head.appendChild(style);
}

// Services shown in the What to Do tab, under the bundle components
// (Osama, 2026-12-01): the services the supervisor adds are the required
// work, so the technician sees them here as-is, next to the bundle items.
// Read-only display — the supervisor edits them on the Supervisor tab.
// NOTE: an HTML field's content lives in df.options and is rendered by
// the control into its whole wrapper (label included), so the only
// reliable way to fill it is the control's own set_value() — writing
// into .control-value or .control-input leaves the field blank. The
// heading is part of the HTML because set_value replaces the label too.
function render_services_what_to_do(frm) {
	const field = frm.fields_dict.services_what_to_do;
	if (!field || typeof field.set_value !== "function") return;
	const rows = (frm.doc.additional_services || []).filter(r => r.service_item);
	let html = '<div style="font-weight:600; margin-bottom:8px;">' + __("Required Services") + "</div>";
	if (!rows.length) {
		html += '<div class="text-muted">' + __("No services added") + "</div>";
		field.set_value(html);
		return;
	}
	html += '<table class="table table-bordered table-sm" style="margin-bottom:0"><thead><tr><th>'
		+ __("Service") + "</th><th>" + __("Source") + "</th><th>" + __("Quantity")
		+ "</th><th>" + __("Service unit price") + "</th><th>" + __("Service amount")
		+ "</th></tr></thead><tbody>";
	for (const r of rows) {
		html += "<tr><td>" + frappe.utils.escape_html(r.service_item || "") + "</td><td>"
			+ frappe.utils.escape_html(__(r.source || "")) + "</td><td>" + (r.qty || "")
			+ "</td><td>" + (r.unit_rate || "") + "</td><td>" + (r.line_amount || "") + "</td></tr>";
	}
	html += "</tbody></table>";
	field.set_value(html);
}

// Compact Work Done editor: the Text Editor is far too tall and dominates
// the screen. Keep it a small writing area (~5 lines) instead of a huge one.
function ensure_work_done_compact() {
	if (document.getElementById("inst-work-done-compact")) return;
	const style = document.createElement("style");
	style.id = "inst-work-done-compact";
	style.textContent = '[data-fieldname="work_done"] .ql-editor{min-height:120px !important;height:120px !important;}';
	document.head.appendChild(style);
}

// Read the Work Order's coordinates from its Geolocation field
// (GeoJSON FeatureCollection, coordinates stored as [lng, lat]).
// Returns {lat, lng} or null when the order has no location.
function work_order_coords(frm) {
	const raw = frm.doc.location;
	if (!raw) return null;
	let geo = raw;
	if (typeof geo === "string") {
		try { geo = JSON.parse(geo); } catch (e) { return null; }
	}
	const feature = geo && geo.features && geo.features[0];
	const coords = feature && feature.geometry && feature.geometry.coordinates;
	if (!coords || coords.length < 2) return null;
	const lng = Number(coords[0]);
	const lat = Number(coords[1]);
	if (!isFinite(lat) || !isFinite(lng)) return null;
	return { lat, lng };
}

// Replace the Collections grid with the server's saved rows, in place.
// Same-type collections aggregate into the existing row server-side, so
// appending the returned row (the old behaviour) showed the aggregated
// total as a NEW row while the old row stayed visible until a manual
// refresh. Replacing the whole list shows one aggregated row in the
// same moment, and also drops rows the server merged away on a grid
// save. Direct assignment + refresh_field does not mark the form dirty.
function sync_collection_rows(frm, rows, modified) {
	if (!Array.isArray(rows)) return;
	const server_names = new Set(rows.map((row) => row.name));
	for (const row of frm.doc.collections || []) {
		if (row.name && !server_names.has(row.name) && locals["Installation Work Order Collection"]) {
			delete locals["Installation Work Order Collection"][row.name];
		}
	}
	frm.doc.collections = rows.map((row, index) => ({
		doctype: "Installation Work Order Collection",
		name: row.name,
		idx: row.idx || index + 1,
		parent: frm.doc.name,
		parenttype: "Installation Work Order",
		parentfield: "collections",
		collector: row.collector,
		collector_name: row.collector_name,
		amount: row.amount,
		mode_of_payment: row.mode_of_payment,
		payment_entry: row.payment_entry,
		journal_entry: row.journal_entry,
	}));
	for (const row of frm.doc.collections) {
		if (row.collector && row.collector_name) {
			frappe.utils.add_link_title("Employee", row.collector, row.collector_name);
		}
		if (locals["Installation Work Order Collection"]) {
			locals["Installation Work Order Collection"][row.name] = row;
		}
	}
	if (modified) frm.doc.modified = modified;
	frm.refresh_field("collections");
	configure_collections_grid(frm);
}

function render_visit_summary(frm) {
	ensure_work_done_compact();
	ensure_services_table_style();
	ensure_location_compact(frm);
	ensure_distinct_labels();
	frm.fields_dict.customer_address?.$wrapper.find("textarea").attr("rows", 2)
		.css({ height: "3.2em", minHeight: "3.2em", overflowY: "auto" });
	// Notes (Osama, 2026-12-01): first shrunk to a quarter, then doubled
	// to two lines — a compact two-line box.
	frm.fields_dict.notes?.$wrapper.find("textarea").attr("rows", 2)
		.css({ height: "3.6em", minHeight: "3.6em", overflowY: "auto" });
	const banner = ensure_top_banner(frm);
	banner.empty();
	if (frm.is_new() || !frm.doc.customer) return;
	const summary = frm.doc.__onload && frm.doc.__onload.visit_summary;
	if (!summary) return;
	const options = frm.doc.__onload.collection_options;
	const safe = (value) => frappe.utils.escape_html(String(value));
	const money = (amount) => amount == null ? __("Pending confirmation") :
		format_currency(amount, summary.currency);
	const phone = (frm.doc.customer_phone || "").trim();
	const plain = new DOMParser().parseFromString(frm.doc.customer_address || "", "text/html");
	plain.querySelectorAll("br").forEach((br) => br.replaceWith(", "));
	const address = plain.body.textContent.trim();
	// Location pin + address as ONE tappable row: tapping the pin OR
	// the address opens Google Maps directions to the work order's
	// location (same behaviour as tapping a map pin). The pin comes
	// first, the address next to it. Shown as a link only when the
	// order has coordinates; otherwise the plain address text (or "–").
	const coords = work_order_coords(frm);
	let address_value;
	if (coords) {
		const dir_url = `https://www.google.com/maps/dir/?api=1&destination=${coords.lat},${coords.lng}`;
		const pin_svg = `<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" style="flex:none"><path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5c-1.38 0-2.5-1.12-2.5-2.5s1.12-2.5 2.5-2.5 2.5 1.12 2.5 2.5-1.12 2.5-2.5 2.5z"/></svg>`;
		const label = address ? safe(address) : safe(__("Open location"));
		address_value = `<a href="${dir_url}" target="_blank" rel="noopener" title="${safe(__("Open location"))}" style="display:inline-flex;align-items:center;gap:6px;color:#2490ef;text-decoration:none;line-height:1.4;font-size:15px">${pin_svg}<span>${label}</span></a>`;
	} else if (address) {
		address_value = `<div style="line-height:1.4;font-size:15px">${safe(address)}</div>`;
	} else {
		address_value = "&ndash;";
	}
	// Clean stat item: small caps muted label above a large bold value.
	const stat = (label, value, color) => `<div>
		<div style="font-size:11px;font-weight:700;letter-spacing:.05em;color:#6c7680;margin-bottom:4px">${safe(__(label))}</div>
		<div style="font-size:18px;font-weight:700;line-height:1.3;color:${color || "#1f272e"}">${value}</div>
	</div>`;
	const received = Number(summary.amount_received) || 0;
	// The received amount is shown read-only in the banner at all times
	// (even while the order is open). Collections are recorded through
	// the receipt entry form below (record_collection), where the
	// collector is specified — typing a total in the banner did not
	// record who collected the money.
	const received_value = money(summary.amount_received);
	const sales_order_notes = (frm.doc.sales_order_notes || "").trim();
	const card = $(`<div style="border:1px solid #d1d8dd;border-radius:10px;background:#fff;box-shadow:0 1px 3px rgba(16,24,40,.08);padding:18px 20px 16px;margin-bottom:16px">
		<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:16px 24px">
			${stat("Status", safe(__(frm.doc.status)), {"Open": "#d97706", "Assigned": "#d97706", "In Progress": "#2563eb", "Done - Pending Approval": "#7e22ce", "Closed": "#16a34a", "Cancelled": "#9ca3af"}[frm.doc.status] || "#1f272e")}
			${stat("Customer name", safe(summary.customer_name || frm.doc.customer || ""))}
			${stat("Customer address", address_value)}
			${stat("Customer phone", phone ? `<a href="tel:${safe(phone.replace(/[^+0-9]/g, ""))}" style="color:#2490ef;text-decoration:none">${safe(phone)}</a>` : "&ndash;")}
			${stat("Planned installations", safe(summary.installation_count))}
			${stat("Amount to collect", money(summary.amount_to_collect_original ?? summary.amount_to_collect), "#2490ef")}
			${stat("Amount received", received_value, received > 0 ? "#18794e" : "#6c7680")}
		</div>
		${sales_order_notes ? `<div style="margin-top:14px;padding-top:12px;border-top:1px solid #eef1f5">
			<div style="font-size:11px;font-weight:700;letter-spacing:.05em;color:#6c7680;margin-bottom:4px">${safe(__("Sales Order Notes"))}</div>
			<div style="font-size:15px;line-height:1.5;white-space:pre-wrap">${safe(sales_order_notes)}</div>
		</div>` : ""}
	</div>`);
	banner.append(card);
	if (!options?.is_assigned_collector && !options?.can_record) return;
	if (frm.doc.status !== "In Progress") {
		card.append(
			$("<div>")
				.addClass("small text-muted")
				.css({ marginTop: "14px", paddingTop: "14px", borderTop: "1px solid #eef1f5" })
				.text(__("Collections can only be recorded or changed while the work order is In Progress. Start the work first, and record collections before Finish Work."))
		);
		return;
	}
	const ready = options.collectors.length > 0 && options.modes.length > 0;
	const option = (value, label) => `<option value="${safe(value)}">${safe(label)}</option>`;
	const form = $(`<form style="display:flex;flex-wrap:wrap;align-items:end;gap:.65rem;margin-top:14px;padding-top:14px;border-top:1px solid #eef1f5">
		<label>${safe(__("Received from customer"))}<input class="form-control" name="amount" type="number" inputmode="decimal" min="0.01" step="0.01" required></label>
		<label>${safe(__("Payment method"))}<select class="form-control" name="mode_of_payment" required>${!options.default_mode ? option("", __("Choose payment method")) : ""}${options.modes.map((mode) => option(mode, __(mode))).join("")}</select></label>
		<label>${safe(__("Collector"))}<select class="form-control" name="collector" required>${options.collectors.length !== 1 ? option("", __("Choose collector")) : ""}${options.collectors.map((row) => option(row.value, row.label)).join("")}</select></label>
		<button type="submit" class="btn btn-primary" ${ready ? "" : "disabled"}>${safe(__("Record receipt"))}</button>
	</form>`);
	if (options.default_mode) form.find('[name="mode_of_payment"]').val(options.default_mode);
	// The collector is the person who is logged in and recording: show
	// their own name and do not let them change it. A disabled control
	// is not submitted, so the value also rides in a hidden input.
	const current = (options.collectors || []).find((row) => row.value === options.current_collector);
	if (current) {
		form.find('[name="collector"]').replaceWith(
			$(`<span><input class="form-control" value="${safe(current.label)}" disabled><input type="hidden" name="collector" value="${safe(current.value)}"></span>`)
		);
	}
	card.append(form);
	if (!ready) {
		const message = options.modes.length
			? __("Assign a technician or driver to this work order to record collection.")
			: __("Enable a payment method to record collection.");
		card.append($("<div>").addClass("small text-muted").text(message));
	}
	form.on("submit", async (event) => {
		event.preventDefault();
		const values = Object.fromEntries(new FormData(form[0]));
		const collector_label =
			(options.collectors || []).find((row) => row.value === values.collector)?.label ||
			values.collector;
		const confirmed = await new Promise((resolve) =>
			confirm_work_order_action(
				frm,
				"Collect",
				() => resolve(true),
				[
					[
						__("Amount"),
						format_currency(values.amount || 0, summary.currency),
					],
					[__("Payment method"), __(values.mode_of_payment || "")],
					[__("Collector"), collector_label],
				],
				() => resolve(false)
			)
		);
		if (!confirmed) return;
		const button = form.find("button").prop("disabled", true);
		try {
			const response = await frappe.call({
				method: "installations.installations.api.visit_summary.record_collection",
				args: { ...values, work_order: frm.doc.name },
			});
			frm.doc.__onload.visit_summary = response.message.summary;
			// Show the aggregated Collections rows in the grid right
			// away: replace the list with the server's saved rows so
			// a same-type collection grows the existing row in the
			// same moment instead of appearing as a new total row
			// next to the stale old row. The summary bar above
			// re-renders from the same response, so the received
			// amount updates instantly too.
			sync_collection_rows(
				frm,
				response.message.collections,
				response.message.modified
			);
			render_visit_summary(frm);
			frappe.show_alert({ message: __("Receipt recorded"), indicator: "green" });
		} finally {
			button.prop("disabled", false);
		}
	});
}

function update_additional_service_total(cdt, cdn) {
        const row = locals[cdt][cdn];
        return frappe.model.set_value(cdt, cdn, "line_amount", flt(row.qty) * flt(row.unit_rate));
}

// Services table totals (Osama, 2026-12-01): the total of all services
// and the manual part (not from the Sales Order), shown live under the
// table as the supervisor adds services. The server recomputes the same
// totals on save (set_services_totals), so this is the live display,
// not the only source. Values are only written when they changed, so
// calling this on refresh never marks the form dirty.
function update_services_totals(frm) {
	if (!frm.fields_dict.services_total) return;
	let total = 0;
	let manual = 0;
	for (const row of frm.doc.additional_services || []) {
		const amount = flt(row.line_amount);
		total += amount;
		if (row.source !== "Sales Order") manual += amount;
	}
	if (flt(frm.doc.services_total) !== total) frm.set_value("services_total", total);
	if (flt(frm.doc.manual_services_total) !== manual) frm.set_value("manual_services_total", manual);
	render_services_what_to_do(frm);
}

// Rows whose rate is being set from the price list right now, so the
// unit_rate handler does not mistake that for a manual override.
const applying_service_price = new Set();

frappe.ui.form.on("Installation Additional Service", {
        qty(frm, cdt, cdn) {
                return update_additional_service_total(cdt, cdn).then(() => update_services_totals(frm));
        },
        async unit_rate(frm, cdt, cdn) {
                const row = locals[cdt][cdn];
                // A typed rate is a manual override (Osama, 2026-12-15);
                // the price list only fills it again when the service
                // itself changes or the rate is left empty/zero on save.
                if (row && !applying_service_price.has(cdn) && flt(row.unit_rate)) {
                        await frappe.model.set_value(cdt, cdn, "manual_price", 1);
                }
                await update_additional_service_total(cdt, cdn);
                update_services_totals(frm);
        },
        async service_item(frm, cdt, cdn) {
                const row = locals[cdt][cdn];
                if (!row || !row.service_item || row.source === "Sales Order") return;
                const item = row.service_item;
                // Works before the first save too: the server resolves
                // the price list from the Sales Order / Selling
                // Settings / Standard Selling without a saved order.
                const response = await frappe.call({
                        method: "installations.installations.api.visit_summary.get_service_price",
                        args: {
                                item,
                                work_order: frm.is_new() ? null : frm.doc.name,
                                sales_order: frm.doc.sales_order || null,
                                customer: frm.doc.customer || null,
                                company: frm.doc.company || null,
                        },
                });
                if (locals[cdt][cdn]?.service_item !== item) return;
                const rate = response.message.rate;
                applying_service_price.add(cdn);
                try {
                        await frappe.model.set_value(cdt, cdn, {
                                qty: flt(row.qty) || 1,
                                unit_rate: rate ?? 0,
                                currency: response.message.currency,
                                manual_price: 0,
                                line_amount: (flt(row.qty) || 1) * flt(rate),
                        });
                } finally {
                        applying_service_price.delete(cdn);
                }
                update_services_totals(frm);
                if (rate === null || rate === undefined) {
                        frappe.show_alert({
                                message: __("Set a manual price for row {0}; no selling price was found.", [row.idx]),
                                indicator: "orange",
                        });
                }
        },
});


function configure_installation_job_type(frm) {
        const linked = Boolean(frm.doc.sales_order);
        frm.set_df_property("installation_job_type", "read_only", linked ? 1 : 0);
        frm.set_df_property("installation_job_type", "options", linked
                ? "Sales Installation"
                : "\nExternal Installation\nExternal Maintenance");
        if (frm.is_new() && !linked &&
                (!frm.doc.installation_job_type || frm.doc.installation_job_type === "Sales Installation")) {
                frm.set_value("installation_job_type", "External Installation");
        }
}



// Native detail: Employee assignment pickers by mapped designation. The
// server determines eligibility from the slot, Company and Active status;
// already-selected employees are excluded across rows and columns.
const EMPLOYEE_TEAM_COLUMNS = [
	["technician", "Technician"],
	["driver", "Driver"],
	["assistant", "Assistant"],
];

function native_company(frm) {
	return frm.doc.company || frappe.defaults.get_user_default("Company") || frappe.defaults.get_default("company");
}

function bind_employee_assignment_queries(frm) {
	for (const [field, slot] of EMPLOYEE_TEAM_COLUMNS) {
		frm.set_query(field, "team", function (doc, cdt, cdn) {
			const current = cdn && locals[cdt] && locals[cdt][cdn] ? locals[cdt][cdn][field] : null;
			const exclude = [];
			for (const row of doc.team || []) {
				for (const [other_field] of EMPLOYEE_TEAM_COLUMNS) {
					if (row[other_field] && row[other_field] !== current) exclude.push(row[other_field]);
				}
			}
			return {
				query: "installations.installations.api.native_screens.search_assignment_candidates",
				filters: { slot: slot.toLowerCase(), company: native_company(frm), exclude },
			};
		});
	}
}

function configure_employee_grid(frm) {
	const pure_technician = is_pure_technician_form();
	// Employee values show the employee NAME only, once, with no code:
	// supervisor/manager team cells (technician/driver/assistant) and
	// pure field staff alike. ERPNext registers its own Employee link
	// formatter (which looks for doc.employee_name and therefore fell
	// back to the HR-EMP code for team rows carrying technician_name /
	// driver_name / assistant_name), so wrap it instead of only
	// registering when absent. The stored link value is unchanged and
	// the assignment picker still searches by name and code.
	if (!frappe.form.link_formatters.Employee?.__inst_name_only) {
		const previous_employee_formatter = frappe.form.link_formatters.Employee;
		const employee_name_formatter = function (value, doc, df) {
			if (doc && df) {
				const name =
					doc[df.fieldname + "_name"] ||
					doc.employee_name ||
					doc.collector_name ||
					"";
				if (name && name !== value) return name;
			}
			const title = frappe.utils.get_link_title("Employee", value);
			if (title && title !== value) return title;
			if (previous_employee_formatter) {
				const previous = previous_employee_formatter(value, doc, df);
				if (previous && previous !== value) return previous;
			}
			return title || value;
		};
		employee_name_formatter.__inst_name_only = true;
		frappe.form.link_formatters.Employee = employee_name_formatter;
	}

	// The grid cell uses the formatter above (name), but clicking the
	// cell opens the inline Link input, which shows the raw stored
	// value (HR-EMP code) because Employee is not a title-link
	// DocType (show_title_field_in_link = 0) -- and after blur the
	// code stayed. Enable title display for Employee on this form
	// and seed the title cache from the row *_name fields, so the
	// input shows the NAME on focus, while editing, and after blur.
	// get_input_value() maps the displayed name back to the stored
	// code, and picker search by name/code is unchanged.
	if (frappe.boot) {
		frappe.boot.link_title_doctypes = frappe.boot.link_title_doctypes || [];
		if (!frappe.boot.link_title_doctypes.includes("Employee")) {
			frappe.boot.link_title_doctypes.push("Employee");
		}
	}
	for (const row of frm.doc.team || []) {
		for (const field of ["technician", "driver", "assistant"]) {
			if (row[field] && row[field + "_name"]) {
				frappe.utils.add_link_title("Employee", row[field], row[field + "_name"]);
			}
		}
	}
	for (const row of frm.doc.collections || []) {
		if (row.collector && row.collector_name) {
			frappe.utils.add_link_title("Employee", row.collector, row.collector_name);
		}
	}
	for (const row of frm.doc.execution_quantities || frm.doc.executed_quantities || []) {
		if (row.employee && row.employee_name) {
			frappe.utils.add_link_title("Employee", row.employee, row.employee_name);
		}
	}

	function set_grid_columns(grid, columns) {
		if (!grid) return;
		for (const [field, label, hidden, in_list_view, read_only] of columns) {
			grid.update_docfield_property(field, "hidden", hidden);
			grid.update_docfield_property(field, "in_list_view", in_list_view);
			grid.update_docfield_property(field, "read_only", read_only);
			if (label) grid.update_docfield_property(field, "label", __(label));
			// Rebuild the visible-column layout: update_docfield_property
			// alone leaves the already-built columns in place, which
			// showed e.g. both the Employee code column and the
			// employee-name column in Executed Quantities.
			if (typeof grid.set_column_disp_in_list_view === "function") {
				grid.set_column_disp_in_list_view(field, Boolean(in_list_view && !hidden));
			}
		}
		if (typeof grid.refresh === "function") grid.refresh();
	}

	const team = frm.fields_dict.team && frm.fields_dict.team.grid;
	if (pure_technician) {
		set_grid_columns(team, [
			["technician", "Technician", 1, 0, 1],
			["technician_name", "Technician", 0, 1, 1],
			["driver", "Driver", 1, 0, 1],
			["driver_name", "Driver", 0, 1, 1],
			["assistant", "Assistant", 1, 0, 1],
			["assistant_name", "Assistant", 0, 1, 1],
		]);
	} else if (team) {
		// Supervisor/manager: the editable Link column itself displays
		// the employee name (formatter above); the fetched *_name
		// fields stay hidden so the name is never shown twice and the
		// code never appears in the grid or row-edit dialog.
		set_grid_columns(team, [
			["technician", "Technician", 0, 1, 0],
			["technician_name", "Technician", 1, 0, 1],
			["driver", "Driver", 0, 1, 0],
			["driver_name", "Driver", 1, 0, 1],
			["assistant", "Assistant", 0, 1, 0],
			["assistant_name", "Assistant", 1, 0, 1],
		]);
	}

	const collections = frm.fields_dict.collections && frm.fields_dict.collections.grid;
	if (pure_technician) {
		set_grid_columns(collections, [
			["collector", "Collector", 1, 0, 1],
			["collector_name", "Collector", 0, 1, 1],
			["payment_entry", "Receipt Entry", 1, 0, 1],
			["journal_entry", "Journal Entry", 1, 0, 1],
		]);
	} else if (collections) {
		set_grid_columns(collections, [
			["collector", "Collector", 0, 1, 1],
			["collector_name", "Collector", 1, 0, 1],
		]);
	}

	// Technician's Work / Executed Quantities: employee NAME only for
	// pure field staff, plain text in grid and row-edit dialog.
	const execution = frm.fields_dict.execution_quantities && frm.fields_dict.execution_quantities.grid;
	if (pure_technician) {
		set_grid_columns(execution, [
			["employee", "Employee", 1, 0, 1],
			["employee_name", "Employee", 0, 1, 1],
			["role", "Role", 0, 1, 1],
			["commission_rate", "Compensation per Device", 1, 0, 1],
		]);
	} else if (execution) {
		set_grid_columns(execution, [
			["employee", "Employee", 0, 1, 1],
			["employee_name", "Employee", 1, 0, 1],
		]);
	}

	if (pure_technician) {
		// Item/Warehouse/UOM values are names/plain text only. Hiding
		// the Link columns also removes them from row-edit dialogs;
		// any remaining link anchor is stripped by the link lock.
		set_grid_columns(frm.fields_dict.sales_items && frm.fields_dict.sales_items.grid, [
			["item_code", "Item", 1, 0, 1],
			["item_name", "Item", 0, 1, 1],
			["uom", "UOM", 0, 1, 1],
			["warehouse", "Warehouse", 0, 1, 1],
		]);
		set_grid_columns(frm.fields_dict.bundle_components && frm.fields_dict.bundle_components.grid, [
			["bundle_item", "Bundle", 1, 0, 1],
			["bundle_item_name", "Bundle", 0, 1, 1],
			["item_code", "Component", 1, 0, 1],
			["item_name", "Component", 0, 1, 1],
			["uom", "Stock UOM", 0, 1, 1],
		]);
		set_grid_columns(frm.fields_dict.additional_services && frm.fields_dict.additional_services.grid, [
			["service_item", "Service", 1, 0, 1],
			["service_item_name", "Service", 0, 1, 1],
			["currency", "Currency", 1, 0, 1],
		]);
		strip_technician_document_links();
	}
}

function render_native_dirty(frm) {
	let badge = frm.$wrapper.find(".inst-native-dirty");
	if (!badge.length) {
		badge = $('<span class="inst-native-dirty" style="display:none;margin-inline-start:8px;padding:3px 9px;border-radius:999px;background:#fff3cd;color:#7a5b00;font-size:12px;font-weight:700"></span>');
		const title = frm.$wrapper.find(".title-text, .page-title .title-text").first();
		if (title.length) title.after(badge); else frm.$wrapper.prepend(badge);
	}
	const dirty = Boolean(frm.is_dirty && frm.is_dirty());
	badge.text(__("Unsaved")).toggle(dirty);
	if (frm.page && frm.page.btn_primary) {
		frm.page.btn_primary.text(dirty ? `${__("Save")} •` : __("Save"));
	}
}

function configure_native_detail(frm) {
	render_native_dirty(frm);
	if (frm.__inst_native_dirty_timer) clearInterval(frm.__inst_native_dirty_timer);
	frm.__inst_native_dirty_timer = setInterval(() => {
		if (!document.body.contains(frm.$wrapper[0])) {
			clearInterval(frm.__inst_native_dirty_timer);
			return;
		}
		render_native_dirty(frm);
	}, 700);
	configure_employee_grid(frm);
	if (frm.is_new()) {
		frappe.call({
			method: "installations.installations.api.native_screens.get_native_context",
		}).then(({ message }) => {
			if (!message || !frm.is_new()) return;
			frm.__inst_map_default_center = message.map_default_center || null;
			frm.__inst_map_default_bounds = message.map_default_bounds || null;
			apply_empty_location_map_default(frm);
		}).catch(() => {});
		return;
	}
	const name = frm.doc.name;
	frappe.call({
		method: "installations.installations.api.native_screens.get_work_order_native_context",
		args: { work_order: name },
	}).then(({ message }) => {
		if (!message || frm.doc.name !== name) return;
		frm.doc.__onload = { ...frm.doc.__onload, native_context: message };
		frm.__inst_map_default_center = message.context && message.context.map_default_center || null;
		frm.__inst_map_default_bounds = message.context && message.context.map_default_bounds || null;
		apply_empty_location_map_default(frm);
		configure_employee_grid(frm);
	}).catch(() => {});
}

/* ------------------------------------------------------------------ */
/* Technician / Driver navigation lockdown (role-based, 2026-11-30).   */
/*                                                                      */
/* This runs on the Work Order LIST and FORM (the doctype script loads */
/* on both). For a pure field technician/driver — Installation         */
/* Technician role, NOT a manager — it hides every global navigation  */
/* element, adds a fixed Logout button and guards the router so the   */
/* user stays inside the Work Order list/form. Managers, accountants  */
/* and the Administrator are completely unaffected.                     */
/*                                                                      */
/* Role-based, NOT per-user: any User with the Installation           */
/* Technician role gets this automatically. Adding a new technician   */
/* or driver needs NO code change and NO custom permission — just     */
/* create the User, give him the Installation Technician role and    */
/* link the User to an Employee with a fixed installation designation.                           */
/*                                                                      */
/* The server-side guard (technician_desk_guard, before_request hook) */
/* is the backstop for full page loads and direct URL entry; this    */
/* covers the Desk chrome and in-app router navigation.                */
/* ------------------------------------------------------------------ */
(function tech_lockdown() {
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

	function is_allowed_path(path) {
		var p = (path || window.location.pathname || "").replace(/^\/+|\/+$/g, "");
		// No other document at all for pure field staff, not even User.
		if (p === "" || p === "index" || p === "login" || p === "logout") return true;
		if (p.indexOf("app/installation-work-order/") === 0) return true;
		if (p.indexOf("desk/installation-work-order/") === 0) return true;
		if (p.indexOf("desk/installations/installation-work-order/") === 0) return true;
		if (p === "app/installation-native-work-orders") return true;
		if (p === "desk/installations/installation-native-work-orders") return true;
		return false;
	}

	function go_to_work_orders() {
		if (is_allowed_path(window.location.pathname)) return;
		if (window.frappe && frappe.set_route) {
			frappe.set_route("installation-native-work-orders");
		} else {
			window.location.href = "/desk/installations/installation-native-work-orders";
		}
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
		];
		if (allowed.indexOf(p) !== -1) return true;
		return p.indexOf("desk/installations/installation-native-reports/") === 0 ||
			p.indexOf("app/installation-native-reports/") === 0 ||
			p.indexOf("desk/installation-work-order/") === 0 ||
			p.indexOf("desk/installations/installation-work-order/") === 0 ||
			p.indexOf("app/installation-work-order/") === 0;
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
			if (!is_allowed_path(window.location.pathname)) {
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
					if (is_pure_technician() && !is_allowed_path(window.location.pathname)) {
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
				if (is_pure_technician() && !is_allowed_path(window.location.pathname)) {
					go_to_work_orders();
				} else if (is_supervisor() && !is_allowed_supervisor_path(window.location.pathname)) {
					go_to_schedule();
				}
			}, 50);
		});
	}

	// The doctype script loads after the Desk boot, so frappe.session
	// and frappe.user are already populated. Apply immediately, and
	// re-apply on every form/list refresh (the Desk is a SPA).
	apply_lockdown();
	install_route_guard();
	if (window.frappe && frappe.ui && frappe.ui.form) {
		// Re-apply when the Work Order form/list re-renders.
		var _orig = apply_lockdown;
		// (No-op hook point: the form refresh below re-runs this file's
		// top-level code only on load; the MutationObserver keeps the
		// body class if the Desk re-renders it away.)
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
	}
})();
