import frappe
from frappe import _
from . import native_screens as api
from .activity_log import get_activity_log_report


def run(key, filters):
    api._require_report_manager()
    start, end = api._report_dates(filters.get("from_date"), filters.get("to_date"))
    columns, summary = [], []

    def col(field, label, kind="Data", width=150, options=None):
        columns.append(dict(fieldname=field, label=_(label), fieldtype=kind, width=width, options=options))

    def order_columns():
        col("work_order", "Installation Work Order", "Link", 190, "Installation Work Order")
        col("customer", "Customer", width=190)

    if key == "activity":
        # Cap the standard report at the newest 1000 rows; narrow the
        # date/work-order/user/action filters for older events.
        batch = get_activity_log_report(start, end, filters.get("work_order"),
            filters.get("user"), filters.get("action"), 0, 1000)
        rows = batch["rows"]
        col("event_time", "Time", "Datetime", 165)
        order_columns()
        col("action", "Action", width=190)
        col("actor_name", "User")
        col("details", "Details", width=350)
        return columns, rows

    data = getattr(api, "get_" + key + "_report")(start, end)
    rows = data.get("rows", [])
    if key == "status":
        for status, count in data["counts"].items():
            summary.append(dict(label=_(status), value=count, datatype="Int"))
        rows = data["overdue"]
        order_columns()
        col("scheduled_date", "Scheduled Date", "Date")
        col("status", "Status", width=190)
        col("team", "Team", width=260)
        col("days_overdue", "Days overdue", "Int")
        summary.append(dict(label=_("Overdue work orders"), value=len(rows), datatype="Int", indicator="Red"))
    elif key == "revenue":
        rows = data["by_customer"]
        col("customer", "Customer", width=240)
        for name in ("invoiced", "collected", "outstanding"):
            col(name, name.title(), "Currency")
    elif key == "services":
        col("service_item", "Service", width=240)
        col("count", "Count", "Int")
        col("qty", "Quantity", "Float")
        col("total_amount", "Total amount", "Currency")
        col("approved", "Approved", "Int")
        col("approval_rate", "Approval rate", "Percent")
    else:
        col("employee_label", "Person", width=220)
        col("role", "Role")
        if key == "performance":
            col("completed", "Completed", "Int")
            col("on_time_rate", "On-time rate", "Percent")
            col("avg_completion_days", "Average completion days", "Float", 200)
        else:
            cash = key == "collections"
            kind = "Currency" if cash else "Int"
            for i, label in enumerate(data["modes" if cash else "columns"]):
                field = f"metric_{i}"
                col(field, label, kind)
                for row in rows:
                    row[field] = row["by_mode" if cash else "counts"].get(label, 0)
            col("total", "Total", kind)
            if not cash:
                col("commission", "Commission", "Currency")
            if cash:
                for k, label in [("amount_to_collect","Amount to collect"),("amount_received","Amount received")]:
                    summary.append(dict(label=_(label),value=data["summary"][k],datatype="Currency",currency=data["currency"]))
    for k, value in data.get("totals", {}).items():
        if k in ("total_amount", "invoiced", "collected", "outstanding"):
            summary.append(dict(label=_(k.replace("_"," ").capitalize()),value=value,datatype="Currency",currency=data["currency"]))
    if key in ("collections", "bundles", "maintenance"):
        summary.append(dict(label=_("Total"),value=data["totals"]["total"],datatype=kind,currency=data["currency"]))
    if key in ("bundles","maintenance"):
        summary.append(dict(label=_("Commission"),value=data["totals"]["commission"],datatype="Currency",currency=data["currency"]))
    return columns, rows, None, None, summary

