import frappe
from frappe import _
from frappe.utils import flt

from installations.installations.api.schedule_access import _is_manager
from installations.installations.doctype.installation_settings.installation_settings import get_installation_settings


FINANCE_ROLES = {"Accounts User","Accounts Manager","System Manager"}
TRANSPORT = {"Fuel","Vehicle Maintenance","Vehicle Spare Parts","External Transport"}


def finance(user=None):
    return bool(FINANCE_ROLES.intersection(frappe.get_roles(user or frappe.session.user)))


def company_scope(user=None):
    return frappe.get_list("Company", pluck="name", user=user or frappe.session.user)


def query_permissions(user=None):
    user = user or frappe.session.user
    if _is_manager(user):
        return ""
    if finance(user):
        companies = company_scope(user)
        if not companies:
            return "1 = 0"
        return "`tabInstallation Expense Request`.`company` in (" + ", ".join(frappe.db.escape(c) for c in companies) + ")"
    return "`tabInstallation Expense Request`.`owner` = " + frappe.db.escape(user)


def document_permission(doc, user=None, **kwargs):
    user = user or frappe.session.user
    if _is_manager(user):
        return True
    if finance(user):
        return doc.company in company_scope(user)
    return doc.owner == user


@frappe.whitelist()
def get_expense_request_details(request_name):
    """Details of one expense request for the Disbursement Permit
    form, including the technician NAME (not the member number).
    The name is resolved server-side so Accounts users see it even
    though they cannot read Installation Team Member directly.
    (The client-side get_value returns an object here, which is why
    the row used to show the literal text "[object Object]".)"""
    req = frappe.get_doc("Installation Expense Request", request_name)
    req.check_permission("read")
    member_name = (
        frappe.db.get_value("Installation Team Member", req.team_member, "member_name")
        if req.team_member
        else None
    )
    return {
        "name": req.name,
        "category": req.category,
        "amount": req.amount,
        "company": req.company,
        "team_member": req.team_member,
        "team_member_name": member_name or req.team_member,
    }


@frappe.whitelist()
def get_approved_unpaid_requests(exclude=None):
    """Approved expense requests that have not been paid yet, for the
    picker on a Disbursement Permit. Returns the technician NAME
    (not the member number) so the treasurer can tell the requests
    apart at a glance. Managers see every company; finance sees
    their companies only."""
    exclude = frappe.parse_json(exclude) if isinstance(exclude, str) else (exclude or [])
    if not _is_manager(frappe.session.user) and not finance():
        return []
    filters = {"status": "Approved", "journal_entry": ["is", "not set"]}
    if exclude:
        filters["name"] = ["not in", list(exclude)]
    if not _is_manager(frappe.session.user):
        companies = company_scope()
        if not companies:
            return []
        filters["company"] = ["in", companies]
    rows = frappe.get_all(
        "Installation Expense Request",
        filters=filters,
        fields=["name", "request_date", "team_member", "category", "amount", "company"],
        order_by="request_date asc, name asc",
    )
    names = {r.team_member for r in rows if r.team_member}
    member_names = {}
    if names:
        for m in frappe.get_all(
            "Installation Team Member",
            filters={"name": ["in", sorted(names)]},
            fields=["name", "member_name"],
        ):
            member_names[m.name] = m.member_name
    for r in rows:
        r["team_member_name"] = member_names.get(r.team_member) or r.team_member
    return rows


@frappe.whitelist()
def requester_options():
    from installations.installations.api.schedule_access import team_members_for_user

    if _is_manager(frappe.session.user):
        return None
    return frappe.get_all("Installation Team Member",filters={
        "name":["in",team_members_for_user(frappe.session.user)],
        "role":["in",["Technician","Driver"]]},pluck="name")


@frappe.whitelist(methods=["POST"])
def review(request_name, decision, notes=None):
    if not _is_manager(frappe.session.user):
        frappe.throw(_("Only installation supervisors can review expense requests."), frappe.PermissionError)
    if decision not in ("Approved","Rejected"):
        frappe.throw(_("Choose Approve or Reject."))
    status = frappe.db.get_value("Installation Expense Request", request_name, "status", for_update=True)
    if status != "Pending Approval":
        frappe.throw(_("This expense request is already reviewed."))
    frappe.db.set_value("Installation Expense Request",request_name,{
        "status":decision,"reviewed_by":frappe.session.user,"review_notes":notes,
    })
    return decision


def disbursement_cash_account(settings=None):
    """Cash account a disbursement is paid from. Separate mode pays
    from the installation cash account; Linked mode pays straight
    from the main treasury cash account. Defaults to Separate when
    the setting is not set (older settings rows)."""
    settings = settings or frappe.get_cached_doc("Installation Settings")
    if not settings:
        return None
    if (settings.get("treasury_mode") or "Separate") == "Linked":
        return settings.main_cash_account
    return settings.installation_cash_account


def posting_accounts(request):
    settings = get_installation_settings(request.company)
    field = "transport_expense_account" if request.category in TRANSPORT else "other_expense_account"
    expense = settings.get(field) if settings else None
    if not expense:
        frappe.throw(_("Set the expense account for this category in Installation Settings."))
    center = frappe.db.get_value("Installation Work Order",request.work_order,"installation_cost_center") if request.work_order else None
    center = center or settings.installation_cost_center
    if not center:
        frappe.throw(_("Set the installation cost center before disbursement."))
    cash = disbursement_cash_account(settings)
    if not cash:
        if settings and (settings.get("treasury_mode") or "Separate") == "Linked":
            frappe.throw(_("Set the main treasury cash account in Installation Settings."))
        frappe.throw(_("Set the installation cash account in Installation Settings."))
    return expense, center, cash


@frappe.whitelist(methods=["POST"])
def make_disbursement(source_name):
    if not finance():
        frappe.throw(_("Only Accounts can prepare a disbursement."),frappe.PermissionError)
    request=frappe.get_doc("Installation Expense Request",source_name)
    request.check_permission("read")
    frappe.has_permission("Journal Entry","create",throw=True)
    if request.status!="Approved" or request.journal_entry:
        frappe.throw(_("Approve the expense request before disbursement."))
    expense,center,cash=posting_accounts(request)
    entry=frappe.get_doc(dict(doctype="Journal Entry",voucher_type="Cash Entry",company=request.company,
        posting_date=frappe.utils.today(),custom_installation_expense_request=request.name,
        user_remark=f"{request.name} - {request.category}"))
    entry.append("accounts",dict(account=expense,cost_center=center,debit_in_account_currency=request.amount))
    entry.append("accounts",dict(account=cash,credit_in_account_currency=request.amount))
    return entry


@frappe.whitelist(methods=["POST"])
def prepare_disbursement(request_name):
    """Prepare a disbursement permit (Journal Entry) for an approved
    expense request and return its name. The caller opens it in the
    standard Journal Entry form for review and submit. The entry
    debits the configured expense and credits the installation cash
    account (see make_disbursement). If a draft permit already exists
    for this request it is returned instead of creating a duplicate."""
    existing = frappe.get_all("Journal Entry", filters={
        "custom_installation_expense_request": request_name,
        "docstatus": 0,
    }, pluck="name", limit_page_length=1)
    if existing:
        entry = frappe.get_doc("Journal Entry", existing[0])
        entry.check_permission("read")
        return entry.name
    entry = make_disbursement(request_name)
    return entry.insert().name


def validate_disbursement(doc, method=None):
    name=doc.get("custom_installation_expense_request")
    if not name:
        return
    if not finance():
        frappe.throw(_("Only Accounts can post an installation disbursement."),frappe.PermissionError)
    frappe.db.get_value("Installation Expense Request",name,"name",for_update=True)
    request=frappe.get_doc("Installation Expense Request",name)
    request.check_permission("read")
    if request.status!="Approved" or request.journal_entry or doc.company!=request.company:
        frappe.throw(_("Disbursement requires an approved unpaid request for the same company."))
    expense,center,cash=posting_accounts(request)
    debits=[row for row in doc.accounts if flt(row.debit)>0]
    credits=[row for row in doc.accounts if flt(row.credit)>0]
    if (len(doc.accounts)!=2 or len(debits)!=1 or len(credits)!=1
            or debits[0].account!=expense or debits[0].cost_center!=center
            or flt(debits[0].debit,2)!=flt(request.amount,2) or flt(credits[0].credit,2)!=flt(request.amount,2)
            or credits[0].account!=cash):
        frappe.throw(_("The entry must debit the configured expense and credit the installation cash account for the approved amount."))


def sync_disbursement(doc, method=None):
    name=doc.get("custom_installation_expense_request")
    if not name:
        return
    frappe.db.get_value("Installation Expense Request",name,"name",for_update=True)
    if method=="on_cancel":
        if frappe.db.get_value("Installation Expense Request",name,"journal_entry")==doc.name:
            frappe.db.set_value("Installation Expense Request",name,{"status":"Approved","journal_entry":None})
    else:
        frappe.db.set_value("Installation Expense Request",name,{"status":"Paid","journal_entry":doc.name})
