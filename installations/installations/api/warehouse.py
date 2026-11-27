import json

import frappe
from frappe import _
from frappe.utils import flt, today

from installations.installations.api.custody import get_balance, get_team_custody_balance


def work_for(source_name, target):
    work = frappe.get_doc("Installation Work Order", source_name)
    work.check_permission("read")
    frappe.has_permission(target, "create", throw=True)
    if work.status in ("Closed", "Cancelled"):
        frappe.throw(_("Open the work order before making stock movements."))
    return work


def warehouses(work):
    source, custody = work.parts_source_warehouse, work.parts_custody_warehouse
    if not source or not custody or source == custody:
        frappe.throw(_("Set the source and custody warehouses in Installation Settings before requesting parts."))
    company = frappe.db.get_value("Warehouse", source, "company")
    if not company or company != frappe.db.get_value("Warehouse", custody, "company"):
        frappe.throw(_("Both warehouses must belong to the same company."))
    return source, custody, company


@frappe.whitelist()
def make_request(source_name):
    work = work_for(source_name, "Material Request")
    source, custody, company = warehouses(work)
    return frappe.get_doc({
        "doctype": "Material Request", "material_request_type": "Material Transfer",
        "company": company, "custom_installation_work_order": work.name,
        "set_from_warehouse": source, "set_warehouse": custody,
        "transaction_date": today(), "schedule_date": work.scheduled_date or today(),
    })


def posted_rows(work_order):
    # Used-parts rows already posted as consumption. The normal path is a
    # consumption entry created by make_consumption, which links each line
    # to its used-parts row via custom_installation_usage_row. A consumption
    # entry created manually (not from the Prepare button) has no such
    # link, but it is still tagged to this work order — so match its
    # quantities to the used-parts rows by item, in order, and treat a row
    # as posted when the consumed quantity covers it. Without this, a
    # correctly consumed row looks "pending", the close validation throws
    # "Not in custody" (custody is 0 precisely because the part was
    # consumed), and the summary shows a phantom "Pending usage".
    entry = frappe.qb.DocType("Stock Entry")
    item = frappe.qb.DocType("Stock Entry Detail")
    linked = set(
        frappe.qb.from_(entry)
        .join(item)
        .on(item.parent == entry.name)
        .select(item.custom_installation_usage_row)
        .where(
            (entry.docstatus == 1)
            & (entry.custom_installation_work_order == work_order)
            & item.custom_installation_usage_row.isnotnull()
        )
        .run(pluck=True)
    )
    work = frappe.get_doc("Installation Work Order", work_order)
    if not work.used_parts:
        return linked
    # Total consumed qty per item, from every submitted consumption entry
    # for this order (linked or manual).
    consumed = {}
    for code, qty in (
        frappe.qb.from_(entry)
        .join(item)
        .on(item.parent == entry.name)
        .select(item.item_code, item.transfer_qty)
        .where(
            (entry.docstatus == 1)
            & (entry.custom_installation_work_order == work_order)
            & (entry.custom_installation_movement == "Consumption")
        )
        .run()
    ):
        consumed[code] = consumed.get(code, 0) + flt(qty)
    # Qty already claimed by linked rows, per item — the rest of the
    # consumed qty is what can cover the unlinked rows.
    claimed = {}
    for row in work.used_parts:
        if row.name in linked:
            claimed[row.item_code] = claimed.get(row.item_code, 0) + flt(row.qty)
    remaining = {
        code: consumed.get(code, 0) - claimed.get(code, 0) for code in consumed
    }
    posted = set(linked)
    for row in work.used_parts:
        if row.name in posted:
            continue
        avail = remaining.get(row.item_code, 0)
        if flt(row.qty) > 0 and avail >= flt(row.qty):
            posted.add(row.name)
            remaining[row.item_code] = avail - flt(row.qty)
    return posted


def stock_draft(work, purpose, movement, company, source, target=None):
    return frappe.get_doc({
        "doctype": "Stock Entry", "stock_entry_type": purpose, "purpose": purpose,
        "company": company, "from_warehouse": source, "to_warehouse": target,
        "custom_installation_work_order": work.name, "custom_installation_movement": movement,
    })


def append_stock_item(doc, item_code, qty, usage=None):
    uom = frappe.db.get_value("Item", item_code, "stock_uom")
    doc.append("items", {
        "item_code": item_code, "qty": qty, "transfer_qty": qty,
        "uom": uom, "stock_uom": uom, "conversion_factor": 1,
        "s_warehouse": doc.from_warehouse, "t_warehouse": doc.to_warehouse,
        "custom_installation_usage_row": usage,
    })


@frappe.whitelist()
def make_consumption(source_name):
    work = work_for(source_name, "Stock Entry")
    _source, custody, company = warehouses(work)
    complete = posted_rows(work.name)
    pending = [row for row in work.used_parts if row.name not in complete]
    if not pending:
        if not work.used_parts:
            frappe.throw(_("Add the parts actually used to Parts Used During Work and save before preparing consumption."))
        frappe.throw(_("There are no new used parts to post."))
    # Custody is per work order: only parts issued for this order are
    # available to consume. The Stock Entry keeps
    # custom_installation_work_order = this order, so job costing
    # charges the consumption to it.
    balance = get_balance(work.name)
    doc = stock_draft(work, "Material Issue", "Consumption", company, custody)
    for row in pending:
        key = (row.item_code, custody)
        balance[key] -= flt(row.qty)
        if flt(row.qty) <= 0 or flt(balance[key], 6) < 0:
            frappe.throw(_("Check the used quantity and available custody for {0}.").format(row.item_code))
        append_stock_item(doc, row.item_code, row.qty, row.name)
    return doc


@frappe.whitelist()
def make_return(source_name):
    work = work_for(source_name, "Stock Entry")
    source, custody, company = warehouses(work)
    complete = posted_rows(work.name)
    if any(row.name not in complete for row in work.used_parts):
        frappe.throw(_("Post the recorded used parts before returning the remainder."))
    doc = stock_draft(work, "Material Transfer", "Custody Return", company, custody, source)
    # Custody is per work order: return this order's own remaining
    # balance only. The entry stays tagged to the work order it is
    # prepared from.
    for (item, warehouse), qty in get_balance(work.name).items():
        if warehouse == custody and flt(qty, 6) > 0:
            append_stock_item(doc, item, qty)
    if not doc.items:
        frappe.throw(_("No remaining parts to return from the selected custody warehouse."))
    return doc


@frappe.whitelist()
def get_team_custody():
    """Parts currently in the team custody warehouse — READ-ONLY
    reporting view for the Desk warehouse page.

    [{item_code, item_name, qty, uom}] — received Custody Issues for
    any work order, minus consumption and returns. It must NOT gate
    any posting: custody is per work order, so availability for a
    given order is checked against that order's own balance.
    """
    settings = frappe.get_cached_doc("Installation Settings")
    custody = settings.custody_warehouse if settings else None
    if not custody:
        return []
    rows = []
    for (item_code, warehouse), qty in get_team_custody_balance().items():
        if warehouse != custody or flt(qty, 6) <= 0:
            continue
        item = frappe.db.get_value("Item", item_code, ["item_name", "stock_uom"], as_dict=True) or {}
        rows.append({
            "item_code": item_code,
            "item_name": item.get("item_name") or item_code,
            "qty": flt(qty, 6),
            "uom": item.get("stock_uom") or "",
        })
    return sorted(rows, key=lambda row: row["item_code"])


def attach_request(doc, method=None):
    requests = {row.material_request for row in doc.items if row.get("material_request")}
    orders = {frappe.db.get_value("Material Request", name, "custom_installation_work_order")
              for name in requests}
    orders.discard(None)
    if not orders:
        return
    if len(orders) != 1 or (doc.get("custom_installation_work_order") and doc.custom_installation_work_order not in orders):
        frappe.throw(_("Create a separate custody transfer for each installation work order."))
    doc.custom_installation_work_order = orders.pop()
    doc.custom_installation_movement = "Custody Issue"


@frappe.whitelist()
def stock_summary(work_order):
    work = frappe.get_doc("Installation Work Order", work_order)
    work.check_permission("read")
    entry = frappe.qb.DocType("Stock Entry")
    item = frappe.qb.DocType("Stock Entry Detail")
    rows = frappe.qb.from_(entry).join(item).on(item.parent == entry.name).select(
        entry.custom_installation_movement, item.item_code, item.item_name,
        item.stock_uom, item.transfer_qty).where(
        (entry.docstatus == 1) & (entry.custom_installation_work_order == work.name)
    ).run()
    totals = {}
    keys = {"Custody Issue": "issued", "Consumption": "used", "Custody Return": "returned"}
    for movement, code, name, uom, qty in rows:
        if movement not in keys:
            continue
        row = totals.setdefault(code, {"code": code, "name": name, "uom": uom,
            "issued": 0, "used": 0, "returned": 0, "pending": 0})
        row[keys[movement]] += flt(qty)
    complete = posted_rows(work.name)
    for item in work.used_parts:
        row = totals.setdefault(item.item_code, {"code": item.item_code, "name": item.item_code,
            "uom": "", "issued": 0, "used": 0, "returned": 0, "pending": 0})
        if item.name not in complete:
            row["pending"] += flt(item.qty)
    for row in totals.values():
        row["remaining"] = flt(row["issued"] - row["used"] - row["returned"], 6)
        row["expected_return"] = max(flt(row["remaining"] - row["pending"], 6), 0)
    return list(totals.values())


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_custody_items(doctype, txt, searchfield, start, page_len, filters, as_dict=False):
	"""Link query for the Used Materials picker: only items that have stock
	in the team custody warehouse.

	The picker passes the work order's custody warehouse in `filters`
	(`warehouse`); when it is empty the Settings custody warehouse is used.
	The server-side validate() in InstallationWorkOrder is the backstop
	(a value typed in directly bypasses the picker), so both layers
	together make the rule airtight.
	"""
	warehouse = _filter_value(filters, "warehouse")
	if not warehouse:
		warehouse = frappe.get_cached_doc("Installation Settings").custody_warehouse
	if not warehouse:
		return []
	conditions = [
		"b.warehouse = %(warehouse)s",
		"b.actual_qty > 0",
		"i.is_stock_item = 1",
		"i.disabled = 0",
	]
	params = {"warehouse": warehouse, "start": start, "page_len": page_len}
	txt = (txt or "").strip()
	if txt:
		conditions.append("(i.name LIKE %(txt)s OR i.item_name LIKE %(txt)s)")
		params["txt"] = (
			"%" + txt.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
		)
	rows = frappe.db.sql(
		"""SELECT DISTINCT i.name, i.item_name
		FROM `tabItem` i
		INNER JOIN `tabBin` b ON b.item_code = i.name
		WHERE {conditions}
		ORDER BY i.name
		LIMIT %(start)s, %(page_len)s""".format(
			conditions=" AND ".join(conditions)
		),
		params,
	)
	return [[row[0], row[1]] for row in rows]


def _filter_value(filters, key):
	"""Read one value out of the filters a Link query receives, whether it
	arrives as a dict, a JSON string, or a list of filter tuples."""
	if isinstance(filters, str):
		try:
			filters = json.loads(filters)
		except Exception:
			return None
	if isinstance(filters, dict):
		return filters.get(key)
	if isinstance(filters, list):
		for row in filters:
			if len(row) >= 4 and row[1] == key:
				return row[3]
	return None
