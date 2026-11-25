from collections import defaultdict

import frappe
from frappe.utils import flt, getdate

from installations.installations.api.schedule_access import _is_manager, date_conditions


ROLES = ("Technician", "Driver", "Assistant")

# Treasury reports (cash): installation managers AND Accounts roles.
# Every other report on this page is manager-only.
TREASURY_REPORTS = {"Account Settlement", "Treasury Movement", "Revenues and Expenses"}

# Script Report directory: (category, ((report name, description), ...)).
# Descriptions are English source strings; Arabic comes from ar.csv.
# Shared by the phone www page (www/installations/reports.py) and the
# Desk Reports page (page/installation_reports) so both list the same
# reports with the same gating.
REPORT_GROUPS = (
    (
        "Work Orders",
        (
            ("Work Order Report", "All work orders with status, area, team and dates."),
            ("Installations by Status", "Count of work orders by status."),
        ),
    ),
    (
        "Technicians",
        (
            ("Installations by Technician", "Work orders assigned to one team member."),
            (
                "Technician Performance",
                "Assigned, completed and open work per team member, with approved devices, closed devices and commission.",
            ),
        ),
    ),
    (
        "Treasury & Cash",
        (
            (
                "Account Settlement",
                "Per collector: collected, settled into custody, deposited to main cash, outstanding and not yet deposited.",
            ),
            (
                "Treasury Movement",
                "Chronological cash movements in the custody and main cash accounts, with running balance.",
            ),
            (
                "Revenues and Expenses",
                "Collections vs expenses per work order and collector.",
            ),
        ),
    ),
    (
        "Profitability",
        (
            (
                "Installation Job Profitability",
                "Invoiced revenue vs recorded direct cost per work order.",
            ),
        ),
    ),
)


@frappe.whitelist()
def get_report_groups():
    """Report directory for the Desk Reports page, with the same gating
    as the phone www page: managers see every report; Accounts roles see
    only the treasury reports; anyone else sees nothing. Job
    Profitability is System Manager only. Each Script Report enforces
    the same gate again in its own execute().
    """
    from installations.installations.api.expense_requests import finance

    is_manager = _is_manager(frappe.session.user)
    if not is_manager and not finance():
        frappe.throw(
            frappe._("Only installation managers or Accounts can view these reports."),
            frappe.PermissionError,
        )
    show_job_profitability = "System Manager" in frappe.get_roles()
    groups = []
    for title, reports in REPORT_GROUPS:
        items = []
        for name, description in reports:
            if name == "Installation Job Profitability" and not show_job_profitability:
                continue
            if name not in TREASURY_REPORTS and not is_manager:
                continue
            items.append({"name": name, "description": description})
        if items:
            groups.append({"title": title, "reports": items})
    return groups


def require_manager():
    if not _is_manager(frappe.session.user):
        frappe.throw(frappe._("Only installation managers can view these reports."), frappe.PermissionError)


def require_treasury():
    """Treasury reports: installation managers or Accounts roles."""
    from installations.installations.api.expense_requests import finance

    if not (_is_manager(frappe.session.user) or finance()):
        frappe.throw(
            frappe._("Only installation managers or Accounts can view treasury reports."),
            frappe.PermissionError,
        )


def performance(from_date=None, to_date=None, member=None, role=None, closed_only=False):
    wo = frappe.qb.DocType("Installation Work Order")
    qty = frappe.qb.DocType("Installation Execution Quantity")
    tm = frappe.qb.DocType("Installation Team Member")
    query = (
        frappe.qb.from_(wo)
        .join(qty).on((qty.parent == wo.name) & (qty.parenttype == "Installation Work Order"))
        .join(tm).on(tm.name == qty.team_member)
        .select(wo.name.as_("work_order"), wo.customer, wo.status, wo.name.as_("report"),
            wo.execution_date, qty.team_member, tm.member_name, qty.role, qty.qty,
            qty.commission_rate.as_("unit_rate"))
        .where((wo.work_approved == 1) & (wo.status != "Cancelled"))
        .orderby(wo.execution_date, wo.name)
    )
    for _, op, date in date_conditions("execution_date", from_date, to_date):
        query = query.where(wo.execution_date >= date if op == ">=" else wo.execution_date <= date)
    if member:
        query = query.where(qty.team_member == member)
    if role:
        query = query.where(qty.role == role)
    if closed_only:
        query = query.where(wo.status == "Closed")
    rows = query.run(as_dict=True)
    for row in rows:
        row.earned = flt(flt(row.qty) * flt(row.unit_rate), 2)
    return rows


def custody(from_date=None, to_date=None, work_order=None, item_code=None):
    wo = frappe.qb.DocType("Installation Work Order")
    se = frappe.qb.DocType("Stock Entry")
    detail = frappe.qb.DocType("Stock Entry Detail")
    query = (
        frappe.qb.from_(se).join(wo).on(wo.name == se.custom_installation_work_order)
        .join(detail).on(detail.parent == se.name)
        .select(se.name.as_("stock_entry"), se.posting_date, wo.name.as_("work_order"),
            wo.customer, se.custom_installation_movement.as_("movement"), detail.item_code,
            detail.item_name, detail.transfer_qty.as_("qty"), detail.stock_uom.as_("uom"),
            detail.s_warehouse, detail.t_warehouse, detail.material_request, detail.serial_and_batch_bundle,
            se.custom_installation_received_by.as_("received_by"),se.custom_installation_received_at.as_("received_at"))
        .where((se.docstatus == 1) & se.custom_installation_movement.isin(
            ("Custody Issue", "Consumption", "Custody Return")))
        .orderby(se.posting_date, se.posting_time, se.name, detail.idx)
    )
    # Compute balances across the whole custody history; date filters slice the displayed movements.
    if work_order:
        query = query.where(wo.name == work_order)
    if item_code:
        query = query.where(detail.item_code == item_code)
    dates = date_conditions("posting_date", from_date, to_date)
    balances = defaultdict(float)
    output = []
    for row in query.run(as_dict=True):
        issue = row.movement == "Custody Issue"
        key = (row.work_order, row.item_code, row.t_warehouse if issue else row.s_warehouse)
        balances[key] += flt(row.qty) if issue else -flt(row.qty)
        row.balance = flt(balances[key], 6)
        if any(row.posting_date < date if op == ">=" else row.posting_date > date for _, op, date in dates):
            continue
        output.append(row)
    attach_supply_references(output)
    return output


def attach_supply_references(rows):
    bundle_names = {row.serial_and_batch_bundle for row in rows if row.serial_and_batch_bundle}
    if not bundle_names:
        return
    entry = frappe.qb.DocType("Serial and Batch Entry")
    bundle = frappe.qb.DocType("Serial and Batch Bundle")
    stock = frappe.qb.DocType("Stock Entry")
    tracking = defaultdict(set)
    serials, batches = set(), set()
    for parent, serial, batch in (
        frappe.qb.from_(entry).select(entry.parent, entry.serial_no, entry.batch_no)
        .where(entry.parent.isin(list(bundle_names))).run()
    ):
        if serial:
            tracking[parent].add(("serial", serial))
            serials.add(serial)
        elif batch:
            tracking[parent].add(("batch", batch))
            batches.add(batch)
    if not serials and not batches:
        return
    match = entry.serial_no.isin(list(serials)) if serials else entry.batch_no.isin(list(batches))
    if serials and batches:
        match |= entry.batch_no.isin(list(batches))
    origins = defaultdict(list)
    query = (
        frappe.qb.from_(entry).join(bundle).on(entry.parent == bundle.name)
        .left_join(stock).on((bundle.voucher_type == "Stock Entry") & (bundle.voucher_no == stock.name))
        .select(entry.serial_no, entry.batch_no, bundle.item_code, bundle.voucher_type,
                bundle.voucher_no, bundle.posting_datetime)
        .where(match & (bundle.type_of_transaction == "Inward") & (bundle.docstatus == 1)
               & (bundle.voucher_type.isin(("Purchase Receipt", "Purchase Invoice"))
                  | (stock.purpose == "Material Receipt")))
    )
    for serial, batch, item, kind, voucher, posted in query.run():
        if serial:
            origins["serial", serial].append((item, kind, voucher, posted))
        if batch:
            origins["batch", batch].append((item, kind, voucher, posted))
    for row in rows:
        matches = {(kind, voucher) for key in tracking[row.serial_and_batch_bundle]
            for item, kind, voucher, posted in origins[key]
            if item == row.item_code and posted and getdate(posted) <= row.posting_date}
        row.supply_references = [{"doctype": kind, "name": voucher} for kind, voucher in sorted(matches)]


@frappe.whitelist()
def get_reports(from_date=None, to_date=None, member=None, role=None, work_order=None, item_code=None):
    require_manager()
    if role and role not in ROLES:
        frappe.throw(frappe._("Choose a valid installation role."))
    rows = performance(from_date, to_date, member, role)
    people = {}
    for row in rows:
        person = people.setdefault((row.team_member, row.role), dict(
            team_member=row.team_member, member_name=row.member_name, role=row.role,
            devices=0, earned=0, cash_pending=0))
        person["devices"] += row.qty
        person["earned"] += row.earned
    receipt = frappe.qb.DocType("Installation Field Receipt")
    team = frappe.qb.DocType("Installation Work Order Team")
    tm = frappe.qb.DocType("Installation Team Member")
    from pypika import Case

    # The team is one row with three columns; the collector's role is
    # whichever column holds them.
    collector_role = (
        Case()
        .when(team.technician == receipt.collector, "Technician")
        .when(team.driver == receipt.collector, "Driver")
        .else_("Assistant")
    )
    cash = (
        frappe.qb.from_(receipt).join(team)
        .on((team.parent == receipt.work_order)
            & ((team.technician == receipt.collector)
               | (team.driver == receipt.collector)
               | (team.assistant == receipt.collector))
            & (team.parenttype == "Installation Work Order"))
        .join(tm).on(tm.name == receipt.collector)
        .select(receipt.collector, collector_role.as_("role"), tm.member_name, receipt.amount)
        .where(receipt.docstatus == 0)
    )
    for _, op, date in date_conditions("receipt_date", from_date, to_date):
        cash = cash.where(receipt.receipt_date >= date if op == ">=" else receipt.receipt_date <= date)
    for row in cash.run(as_dict=True):
        if (member and row.collector != member) or (role and row.role != role):
            continue
        person = people.setdefault((row.collector, row.role), dict(
            team_member=row.collector, member_name=row.member_name, role=row.role,
            devices=0, earned=0, cash_pending=0))
        person["cash_pending"] += flt(row.amount)
    closed = performance(from_date, to_date, member, role, closed_only=True)
    totals = {role: sum(row.qty for row in closed if row.role == role) for role in ROLES}
    expense_filters = date_conditions("request_date",from_date,to_date)
    if work_order:
        expense_filters.append(("work_order","=",work_order))
    if member:
        expense_filters.append(("team_member","=",member))
    if role:
        expense_filters.append(("requester_role","=",role))
    expenses = frappe.get_all("Installation Expense Request",filters=expense_filters,fields=[
        "name","request_date","team_member","requester_role","work_order","category",
        "amount","details","status","journal_entry"],order_by="request_date desc, name desc")
    names = dict(frappe.get_all("Installation Team Member",fields=["name","member_name"],as_list=True))
    for row in expenses:
        row.member_name = names.get(row.team_member) or row.team_member
    expense_totals = {}
    for row in expenses:
        expense_totals[row.status] = flt(expense_totals.get(row.status)) + flt(row.amount)
    return {"expenses":expenses,"expense_totals":expense_totals,"performance": rows, "people": sorted(people.values(), key=lambda row: (row["role"], row["member_name"])),
            "totals": totals, "custody": custody(from_date, to_date, work_order, item_code),
            "members": frappe.get_all("Installation Team Member", fields=["name", "member_name"], order_by="member_name")}
