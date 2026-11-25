from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, getdate


def date_range(from_date=None,to_date=None):
    start=getdate(from_date) if from_date else None
    end=getdate(to_date) if to_date else None
    if start and end and start>end:
        frappe.throw(_("From date must be before or equal to To date."))
    return start,end


def in_range(value,start,end):
    date=getdate(value)
    return (not start or start<=date) and (not end or date<=end)


def stock_lines(order_names,end):
    if not order_names:
        return []
    entry=frappe.qb.DocType("Stock Entry")
    item=frappe.qb.DocType("Stock Entry Detail")
    query=(frappe.qb.from_(entry).join(item).on(item.parent==entry.name)
        .select(entry.name,entry.custom_installation_work_order.as_("work_order"),
            entry.posting_date,entry.custom_installation_movement.as_("movement"),
            item.item_code,item.item_name,item.stock_uom,item.transfer_qty,
            item.material_request,item.s_warehouse,item.t_warehouse)
        .where((entry.docstatus==1)&entry.custom_installation_work_order.isin(list(order_names))
            &entry.custom_installation_movement.isin(("Custody Issue","Consumption","Custody Return")))
        .orderby(entry.posting_date,entry.posting_time,entry.name,item.idx))
    if end:
        query=query.where(entry.posting_date<=end)
    return query.run(as_dict=True)


def summarize_balances(lines,work_orders,start):
    totals={}
    keys={"Custody Issue":"issued","Consumption":"used","Custody Return":"returned"}
    for row in lines:
        key=(row.work_order,row.item_code)
        values=totals.setdefault(key,dict(code=row.item_code,name=row.item_name,
            uom=row.stock_uom,opening=0,issued=0,used=0,returned=0))
        qty=flt(row.transfer_qty)
        if start and getdate(row.posting_date)<start:
            values["opening"] += qty if row.movement=="Custody Issue" else -qty
        else:
            values[keys[row.movement]] += qty
    orders={}
    for (name,item),values in totals.items():
        values["remaining"]=flt(values["opening"]+values["issued"]-values["used"]-values["returned"],6)
        if values["opening"]==0 and not any(values[key] for key in keys.values()):
            continue
        group=orders.setdefault(name,dict(work_order=name,customer=work_orders.get(name),parts=[]))
        group["parts"].append(values)
    return list(orders.values())


def requests_waiting(start,end):
    filters=[("custom_installation_work_order","is","set"),("docstatus","=",1),
        ("material_request_type","=","Material Transfer"),("status","!=","Stopped")]
    if start:
        filters.append(("transaction_date",">=",start))
    if end:
        filters.append(("transaction_date","<=",end))
    records=frappe.get_all("Material Request",filters=filters,
        fields=["name","custom_installation_work_order","custom_installation_technician_names",
            "transaction_date","set_from_warehouse","set_warehouse"],order_by="transaction_date desc, name desc")
    if not records:
        return []
    grouped=defaultdict(list)
    for row in frappe.get_all("Material Request Item",filters={"parent":["in",[r.name for r in records]]},
            fields=["parent","item_code","item_name","stock_uom","stock_qty","ordered_qty"],order_by="idx asc"):
        left=flt(flt(row.stock_qty)-flt(row.ordered_qty),6)
        if left>0:
            grouped[row.parent].append(dict(item_name=row.item_name,item_code=row.item_code,
                stock_uom=row.stock_uom,transfer_qty=left))
    for row in records:
        row.work_order=row.pop("custom_installation_work_order")
        row.technicians=row.pop("custom_installation_technician_names")
        row.parts=grouped[row.name]
    return [row for row in records if row.parts]


def supervisor_overview(start,end):
    from installations.installations.api.parts_handover import get_handover
    from installations.installations.api.schedule_access import _is_manager

    if not _is_manager(frappe.session.user):
        frappe.throw(_("Only installation supervisors can view all warehouse movements."),frappe.PermissionError)
    orders={row.name:row.customer for row in frappe.get_all("Installation Work Order",fields=["name","customer"])}
    lines=stock_lines(orders,end)
    requests=requests_waiting(start,end)
    for row in requests:
        row.customer=orders.get(row.work_order)
    movements=[row for row in lines if in_range(row.posting_date,start,end)]
    names={row.work_order for row in movements if row.movement=="Custody Issue" and row.material_request}
    deliveries=[]
    for name in sorted(names):
        for row in get_handover(name)["dispatches"]:
            if in_range(row.posting_date,start,end):
                row.work_order=name
                row.customer=orders.get(name)
                deliveries.append(row)
    deliveries.sort(key=lambda row: (not bool(row.received_by),str(row.posting_date),row.name),reverse=True)
    for row in movements:
        row.customer=orders.get(row.work_order)
    return {"deliveries":deliveries,"orders":summarize_balances(lines,orders,start),
            "requests_waiting":requests,"movements":movements,"supervisor":True}


@frappe.whitelist()
def get_warehouse_overview(from_date=None, to_date=None):
    """Desk Installation Warehouse page data.

    Managers see every movement, delivery, waiting request and balance;
    technicians see only their own deliveries and the balances of the
    orders they work on (get_my_warehouse).
    """
    from installations.installations.api.schedule_access import _is_manager

    if _is_manager(frappe.session.user):
        return supervisor_overview(from_date, to_date)
    from installations.installations.api.parts_handover import get_my_warehouse

    return get_my_warehouse()
