import json

import frappe
from frappe import _
from frappe.utils import flt, now_datetime, today
from collections import defaultdict

from installations.installations.api.schedule_access import _is_manager, team_members_for_user


def linked_request_is_active(name):
    return name and frappe.db.get_value("Material Request", name, "docstatus") != 2


def validate_requested_parts(work):
    old = work.get_doc_before_save()
    previous = {row.name: row for row in old.get("requested_parts", [])} if old else {}
    current = {row.name: row for row in work.get("requested_parts", [])}
    for row in previous.values():
        if not linked_request_is_active(row.material_request):
            continue
        new = current.get(row.name)
        if not new or (new.item_code,new.qty,new.material_request) != (row.item_code,row.qty,row.material_request):
            frappe.throw(_("Cancel the posted material request before changing the requested parts."))
    for row in current.values():
        if row.material_request and not linked_request_is_active(row.material_request):
            row.material_request = None
        old_request = previous[row.name].material_request if row.name in previous else None
        if row.material_request and row.material_request != old_request:
            frappe.throw(_("Use the approval action to link a material request."))
        if not frappe.db.get_value("Item",row.item_code,"is_stock_item") or flt(row.qty)<=0:
            frappe.throw(_("Select a stock item and a positive requested quantity."))
    if not _is_manager(frappe.session.user):
        old_pairs = {key:(row.item_code,row.qty) for key,row in previous.items()}
        new_pairs = {key:(row.item_code,row.qty) for key,row in current.items()}
        if old_pairs != new_pairs:
            frappe.throw(_("Only installation supervisors can edit requested parts."),frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def approve_parts(work_order):
    if not _is_manager(frappe.session.user):
        frappe.throw(_("Only installation supervisors can approve requested parts."),frappe.PermissionError)
    frappe.db.get_value("Installation Work Order",work_order,"name",for_update=True)
    work=frappe.get_doc("Installation Work Order",work_order)
    work.check_permission("write")
    if work.status in ("Closed","Cancelled"):
        frappe.throw(_("Open the work order before approving requested parts."))
    waiting=[row for row in work.requested_parts if not linked_request_is_active(row.material_request)]
    if not waiting:
        last=next((row.material_request for row in reversed(work.requested_parts) if row.material_request),None)
        if last:
            return last
        frappe.throw(_("Add requested parts and save the work order first."))
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )

    technicians={row.team_member:row.member_name or row.team_member
                 for row in team_assignments(work) if row.role=="Technician" and row.team_member}
    if not technicians:
        frappe.throw(_("Assign at least one technician before approving requested parts."))
    from installations.installations.api.warehouse import warehouses

    source,custody,company=warehouses(work)
    request=frappe.get_doc(dict(doctype="Material Request",material_request_type="Material Transfer",
        company=company,transaction_date=today(),schedule_date=max(str(work.scheduled_date or today()),today()),
        set_from_warehouse=source,set_warehouse=custody,
        custom_installation_work_order=work.name,custom_installation_approved_by=frappe.session.user,
        custom_installation_technician_ids=json.dumps(list(technicians)),
        custom_installation_technician_names="\n".join(technicians.values())))
    for row in waiting:
        uom=frappe.db.get_value("Item",row.item_code,"stock_uom")
        request.append("items",dict(item_code=row.item_code,qty=row.qty,uom=uom,stock_uom=uom,
            conversion_factor=1,from_warehouse=source,warehouse=custody,schedule_date=request.schedule_date))
    if not all(frappe.has_permission("Material Request", perm) for perm in ("create","submit")):
        frappe.throw(_("Your role needs Material Request create and submit permissions."),frappe.PermissionError)
    if any(not frappe.has_permission("Item","read",row.item_code) for row in waiting):
        frappe.throw(_("Your role needs read permission for the requested items."),frappe.PermissionError)
    request.flags.installation_parts_approval=True
    request.insert()
    # The Material Request stays a DRAFT (Osama, 2026-11-27): the
    # manager's approval creates the request, and the storekeeper
    # opens it and presses approve (submit). Only then does the
    # cycle continue (transfer, receipt, consumption). The request
    # is NOT submitted here — the storekeeper's submit is the
    # approval step.
    for row in waiting:
        frappe.db.set_value("Installation Requested Part",row.name,"material_request",request.name)
    return request.name


def validate_managed_request(doc, method=None):
    # A Material Request carrying installation technician IDs must
    # come from the Work Order approval flow. It may be submitted
    # either by that flow (flag set) or by the storekeeper opening
    # the draft the flow created (the Work Order link is set) —
    # the storekeeper's submit IS the approval step (Osama,
    # 2026-11-27). A request with technician IDs but no Work Order
    # link and no approval flag was made by hand: block it.
    if (
        doc.get("custom_installation_technician_ids")
        and not doc.get("custom_installation_work_order")
        and not doc.flags.installation_parts_approval
    ):
        frappe.throw(_("Approve the spare parts from the installation work order."))


def get_dispatches(work_order):
    stock=frappe.qb.DocType("Stock Entry")
    detail=frappe.qb.DocType("Stock Entry Detail")
    mr=frappe.qb.DocType("Material Request")
    rows=(frappe.qb.from_(stock).join(detail).on(detail.parent==stock.name)
        .join(mr).on(detail.material_request==mr.name)
        .select(stock.name,stock.posting_date,stock.from_warehouse,stock.to_warehouse,
            stock.custom_installation_received_by.as_("received_by"),
            stock.custom_installation_received_at.as_("received_at"),mr.name.as_("material_request"),
            mr.custom_installation_technician_names.as_("technicians"),
            mr.custom_installation_technician_ids.as_("technician_ids"))
        .where((stock.docstatus==1)&(stock.custom_installation_work_order==work_order)
            &(stock.custom_installation_movement=="Custody Issue")
            &mr.custom_installation_technician_ids.isnotnull()).distinct()).run(as_dict=True)
    return [row for row in rows if row.technician_ids]


@frappe.whitelist()
def get_handover(work_order):
    work=frappe.get_doc("Installation Work Order",work_order)
    work.check_permission("read")
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )

    members=set(team_members_for_user(frappe.session.user))
    current={row.team_member for row in team_assignments(work) if row.role=="Technician"}
    dispatches=get_dispatches(work.name)
    by_entry={}
    if dispatches:
        details=frappe.get_all("Stock Entry Detail",filters={"parent":["in",[row.name for row in dispatches]],
            "parenttype":"Stock Entry"},fields=["parent","item_code","item_name","transfer_qty","stock_uom"],order_by="idx asc")
        for item in details:
            by_entry.setdefault(item.parent,[]).append(item)
    for row in dispatches:
        row.parts=by_entry.get(row.name,[])
        eligible=set(json.loads(row.pop("technician_ids")))
        row.can_accept=not row.received_by and bool(members & current & eligible)
        if row.received_by:
            row.received_by=frappe.db.get_value("Installation Team Member",row.received_by,"member_name") or row.received_by
    requests=frappe.get_all("Material Request",filters={"custom_installation_work_order":work.name,"docstatus":1},
        fields=["name","status","custom_installation_technician_names"],order_by="creation desc")
    return {"dispatches":dispatches,"requests":requests}


@frappe.whitelist(methods=["POST"])
def accept_delivery(work_order,stock_entry):
    work=frappe.get_doc("Installation Work Order",work_order)
    work.check_permission("read")
    frappe.db.get_value("Stock Entry",stock_entry,"name",for_update=True)
    records=[row for row in get_dispatches(work.name) if row.name==stock_entry]
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )

    current={row.team_member for row in team_assignments(work) if row.role=="Technician"}
    users=set(team_members_for_user(frappe.session.user))&current
    for row in records:
        users &= set(json.loads(row.technician_ids))
    if not records or not users:
        frappe.throw(_("Only the assigned technician can confirm receipt."),frappe.PermissionError)
    if records[0].received_by:
        return records[0].received_by
    member=sorted(users)[0]
    frappe.db.set_value("Stock Entry",stock_entry,{"custom_installation_received_by":member,
        "custom_installation_received_at":now_datetime()})
    return member


def require_receipt(work_order):
    if any(not row.received_by for row in get_dispatches(work_order)):
        frappe.throw(_("The technician must confirm receiving the spare parts first."))


def validate_dispatch(doc, method=None):
    requests={row.material_request for row in doc.items if row.get("material_request")}
    managed={name for name in requests if frappe.db.get_value(
        "Material Request",name,"custom_installation_technician_ids")}
    if not managed:
        return
    if len(managed)!=1 or any(row.material_request not in managed for row in doc.items):
        frappe.throw(_("Post each installation material request in a separate stock entry."))
    request=frappe.get_doc("Material Request",next(iter(managed)))
    if any(row.s_warehouse!=request.set_from_warehouse or row.t_warehouse!=request.set_warehouse for row in doc.items):
        frappe.throw(_("The transfer warehouses must match the approved material request."))
    frappe.db.get_value("Installation Work Order",request.custom_installation_work_order,"name",for_update=True)
    planned={row.name:row for row in request.items}
    issued=defaultdict(float)
    previous=frappe.get_all("Stock Entry Detail",filters={"docstatus":1,"material_request":request.name},
        fields=["material_request_item","transfer_qty"])
    for row in previous:
        issued[row.material_request_item]+=flt(row.transfer_qty)
    for row in doc.items:
        ref=row.material_request_item
        target=planned.get(ref)
        issued[ref]+=flt(row.transfer_qty)
        if not target or row.item_code!=target.item_code or flt(issued[ref]-flt(target.stock_qty),6)>0:
            frappe.throw(_("The dispatched items and quantities must match the approved material request."))
    doc.custom_installation_received_by=None
    doc.custom_installation_received_at=None


@frappe.whitelist()
def get_my_warehouse():
    members=set(team_members_for_user(frappe.session.user))
    if not members:
        return {"deliveries":[],"orders":[]}
    orders=frappe.get_all("Installation Work Order Team",filters={
        "parenttype":"Installation Work Order","parentfield":"team",
        "technician":["in",list(members)],
    },fields=["parent","technician"])
    assigned=defaultdict(set)
    for row in orders:
        assigned[row.parent].add(row.technician)
    deliveries=[]
    balances=[]
    from installations.installations.api.warehouse import stock_summary

    for name, technicians in assigned.items():
        work=frappe.get_doc("Installation Work Order",name)
        if not work.has_permission("read"):
            continue
        dispatches=get_dispatches(name)
        visible={row.name for row in dispatches
            if technicians & set(json.loads(row.technician_ids))
            and (not row.received_by or row.received_by in members)}
        if not visible:
            continue
        data=get_handover(name)
        for row in data["dispatches"]:
            if row.name in visible:
                row.work_order=work.name
                row.customer=work.customer
                deliveries.append(row)
        summary=stock_summary(work.name)
        if summary:
            balances.append({"work_order":work.name,"customer":work.customer,"parts":summary})
    deliveries.sort(key=lambda row: (bool(row.received_by), str(row.posting_date), row.name))
    return {"deliveries":deliveries,"orders":balances}
