from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, today

from installations.installations.api.expense_requests import company_scope, finance
from installations.installations.api.schedule_access import _is_manager, team_members_for_user
from installations.installations.doctype.installation_settings.installation_settings import get_installation_settings


@frappe.whitelist()
def get_treasury():
    user=frappe.session.user
    accounts=finance(user)
    manager=_is_manager(user)
    members=team_members_for_user(user) if not (accounts or manager) else []
    if not (accounts or manager or members):
        return {"collectors":[],"can_prepare":False}
    readable=set(company_scope(user)) if accounts and not manager else None
    receipt=frappe.qb.DocType("Installation Field Receipt")
    mode=frappe.qb.DocType("Mode of Payment")
    order=frappe.qb.DocType("Installation Work Order")
    member=frappe.qb.DocType("Installation Team Member")
    payment=frappe.qb.DocType("Payment Entry")
    query=(frappe.qb.from_(receipt).join(mode).on(mode.name==receipt.mode_of_payment)
        .join(order).on(order.name==receipt.work_order).join(member).on(member.name==receipt.collector)
        .left_join(payment).on(payment.name==receipt.payment_entry)
        .select(receipt.name,receipt.collector,member.member_name,receipt.amount,receipt.docstatus,
            receipt.custody_cash_account,receipt.treasury_entry,payment.company.as_("payment_company"),
            order.installation_company,receipt.work_order,receipt.receipt_date)
        .where((receipt.docstatus<2)&(mode.type=="Cash")).orderby(receipt.receipt_date,receipt.name))
    if members:
        query=query.where(receipt.collector.isin(members))
    default_company=frappe.db.get_single_value("Installation Settings","company")
    groups={}
    for row in query.run(as_dict=True):
        company=row.payment_company or row.installation_company or default_company
        if readable is not None and company not in readable:
            continue
        key=(row.collector,company)
        group=groups.setdefault(key,dict(collector=row.collector,name=row.member_name,
            company=company,pending=0,due=0,deposited=0,previous=0,receipts=[],batches={}))
        amount=flt(row.amount,2)
        if row.docstatus==0:
            state="Unposted"
            group["pending"]+=amount
        elif row.treasury_entry:
            state="Deposited"
            group["deposited"]+=amount
        elif row.custody_cash_account:
            state="Due"
            group["due"]+=amount
            batches=group["batches"]
            batches[row.custody_cash_account]=flt(batches.get(row.custody_cash_account),2)+amount
        else:
            state="Previous Settlement"
            group["previous"]+=amount
        group["receipts"].append(dict(name=row.name,work_order=row.work_order,date=row.receipt_date,
            amount=amount,state=state))
    return {"collectors":list(groups.values()),"can_prepare":accounts,
        "installation_balance":installation_custody_balance(),
        "main_balance":account_balance(frappe.db.get_single_value("Installation Settings","main_cash_account")),
        "linked":(frappe.db.get_single_value("Installation Settings","treasury_mode") or "Separate") == "Linked"}


def installation_custody_balance():
    """Total cash sitting in installation custody: the shared
    installation cash account plus every team member's own custody
    account, so the Treasury page stays truthful once collectors
    settle into their own accounts."""
    accounts = set(frappe.get_all("Installation Team Member", pluck="custody_account"))
    accounts.discard(None)
    accounts.discard("")
    shared = frappe.db.get_single_value("Installation Settings", "installation_cash_account")
    if shared:
        accounts.add(shared)
    return sum(account_balance(account) for account in accounts)


def custody_account_for(collector, company=None):
    """Cash custody account for one collector (technician/driver).

    The member's own custody account when one is linked on their
    Installation Team Member record, else the linked Employee's
    custody account (one person, one account), else the shared
    installation cash account from Installation Settings. Cash
    receipts settle into this account, and the deposit moves it to
    the main treasury.
    """
    account = frappe.db.get_value("Installation Team Member", collector, "custody_account")
    if account:
        return account
    employee = frappe.db.get_value("Installation Team Member", collector, "employee")
    if employee:
        account = frappe.db.get_value("Employee", employee, "custody_account")
        if account:
            return account
    if company:
        settings = get_installation_settings(company)
        if settings:
            return settings.installation_cash_account
    return frappe.db.get_single_value("Installation Settings", "installation_cash_account")


def account_balance(account):
    if not account:
        return 0
    return flt(frappe.db.sql(
        "SELECT COALESCE(SUM(debit - credit), 0) FROM `tabGL Entry` WHERE account = %s AND docstatus = 1",
        account,
    )[0][0], 2)


@frappe.whitelist()
def get_disbursement_cash_balance():
    """Balance of the cash account a Disbursement Permit will pay
    from (installation cash in Separate mode, main treasury cash in
    Linked mode), plus whether the mode is Linked, so the permit
    form shows the right balance and warning."""
    from installations.installations.api.expense_requests import disbursement_cash_account

    settings = frappe.get_cached_doc("Installation Settings")
    linked = bool(settings) and (settings.get("treasury_mode") or "Separate") == "Linked"
    return {
        "balance": account_balance(disbursement_cash_account(settings)),
        "linked": linked,
    }


def cash_settings(company):
    settings=get_installation_settings(company)
    if not settings or not settings.main_cash_account:
        frappe.throw(_("Set the installation and main treasury cash accounts in Installation Settings."))
    return settings


def lock_receipts(names):
    rows=[]
    for name in sorted(set(names)):
        row=frappe.db.get_value("Installation Field Receipt",name,
            ["name","collector","amount","docstatus","payment_entry","treasury_entry","custody_cash_account"],
            as_dict=True,for_update=True)
        if (not row or row.docstatus!=1 or row.treasury_entry or not row.custody_cash_account):
            frappe.throw(_("Select posted cash receipts that have not been deposited."))
        rows.append(row)
    return rows


def validate_receipt_set(rows,company):
    if not rows or len({(row.collector,row.custody_cash_account) for row in rows})!=1:
        frappe.throw(_("A treasury deposit must cover one collector and one custody account."))
    for row in rows:
        payment=frappe.db.get_value("Payment Entry",row.payment_entry,
            ["company","docstatus","paid_to","received_amount"],as_dict=True)
        if (not payment or payment.company!=company or payment.docstatus!=1
                or payment.paid_to!=row.custody_cash_account or flt(payment.received_amount,2)!=flt(row.amount,2)):
            frappe.throw(_("One of the cash receipts no longer matches its posted payment."))
    settings=cash_settings(company)
    source=rows[0].custody_cash_account
    if source==settings.main_cash_account:
        frappe.throw(_("The custody account must be different from the main treasury account."))
    return source,settings.main_cash_account,flt(sum(flt(row.amount,2) for row in rows),2)


def require_finance(company):
    if not finance() or (not _is_manager(frappe.session.user) and company not in company_scope()):
        frappe.throw(_("Only Accounts can prepare and post treasury deposits for this company."),frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def prepare_deposit(collector,company,custody):
    require_finance(company)
    frappe.has_permission("Journal Entry","create",throw=True)
    candidates=frappe.get_all("Installation Field Receipt",filters={"collector":collector,
        "custody_cash_account":custody,"docstatus":1,"treasury_entry":["is","not set"]},pluck="name")
    if not candidates:
        frappe.throw(_("There are no posted receipts to deposit for this collector."))
    rows=lock_receipts(candidates)
    source,target,total=validate_receipt_set(rows,company)
    existing=frappe.get_all("Installation Treasury Receipt",filters={
        "parenttype":"Journal Entry","parentfield":"custom_installation_treasury_receipts",
        "docstatus":0,"receipt":["in",candidates]},pluck="parent",limit_page_length=1)
    if existing:
        entry=frappe.get_doc("Journal Entry",existing[0])
        entry.check_permission("read")
        return entry.name
    entry=frappe.get_doc(dict(doctype="Journal Entry",company=company,posting_date=today(),
        voucher_type="Contra Entry",user_remark=_("Installation cash deposit for {0}").format(collector)))
    entry.append("accounts",dict(account=target,debit_in_account_currency=total))
    entry.append("accounts",dict(account=source,credit_in_account_currency=total))
    for row in rows:
        entry.append("custom_installation_treasury_receipts",{"receipt":row.name})
    return entry.insert().name


@frappe.whitelist(methods=["POST"])
def prepare_funding_transfer(amount, company=None):
    """Fund the installation treasury from the main treasury.

    Creates a draft Contra Entry Journal Entry: debit the installation
    cash account, credit the main cash account. The caller reviews and
    submits it in the standard Journal Entry form. Once submitted it
    shows in the Treasury Movement report as money in to the
    installation treasury (and out of the main treasury), so the
    treasury can then disburse expense requests from its own balance.
    """
    company = company or frappe.db.get_single_value("Installation Settings", "company")
    if not company:
        frappe.throw(_("Set the company in Installation Settings."))
    require_finance(company)
    frappe.has_permission("Journal Entry", "create", throw=True)
    amount = flt(amount)
    if amount <= 0:
        frappe.throw(_("Enter an amount greater than zero."))
    settings = cash_settings(company)
    target = settings.installation_cash_account
    source = settings.main_cash_account
    if not target:
        frappe.throw(_("Set the installation cash account in Installation Settings."))
    if source == target:
        frappe.throw(_("The main treasury and installation cash accounts must be different."))
    entry = frappe.get_doc(dict(doctype="Journal Entry", company=company, posting_date=today(),
        voucher_type="Contra Entry",
        user_remark=_("Installation treasury funding transfer from main treasury")))
    entry.append("accounts", dict(account=target, debit_in_account_currency=amount))
    entry.append("accounts", dict(account=source, credit_in_account_currency=amount))
    return entry.insert().name


def validate_deposit(doc, method=None):
    lines=doc.get("custom_installation_treasury_receipts") or []
    if not lines:
        return
    require_finance(doc.company)
    if doc.get("custom_installation_expense_request") or len({row.receipt for row in lines})!=len(lines):
        frappe.throw(_("Use a separate treasury deposit with unique receipt references."))
    rows=lock_receipts([row.receipt for row in lines])
    source,target,total=validate_receipt_set(rows,doc.company)
    debits=[row for row in doc.accounts if flt(row.debit)>0]
    credits=[row for row in doc.accounts if flt(row.credit)>0]
    if (doc.voucher_type!="Contra Entry" or len(doc.accounts)!=2 or len(debits)!=1 or len(credits)!=1
            or debits[0].account!=target or credits[0].account!=source
            or flt(debits[0].debit,2)!=total or flt(credits[0].credit,2)!=total):
        frappe.throw(_("The deposit must transfer the receipt total from installation custody to the main treasury."))


def sync_deposit(doc, method=None):
    for row in doc.get("custom_installation_treasury_receipts",[]):
        linked=frappe.db.get_value("Installation Field Receipt",row.receipt,"treasury_entry",for_update=True)
        if method=="on_cancel":
            if linked==doc.name:
                frappe.db.set_value("Installation Field Receipt",row.receipt,"treasury_entry",None)
        else:
            frappe.db.set_value("Installation Field Receipt",row.receipt,"treasury_entry",doc.name)
