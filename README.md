### Installations

Installations for ERPNext manages field installation and maintenance work
orders for companies that sell, deliver, install, and maintain equipment.

The app provides four native Desk areas only:

- **Work Orders** — the module landing screen: list and detail, team
  assignment, execution, collections, approval, invoicing, and closing.
- **Schedule** — online OpenStreetMap map (Giza and 6th of October by default when empty, framed
  slightly wider than the displayed work orders), calendar, grid, team
  timeline, and resource Gantt, with Day/Month/Date Range filters.
- **Reports** — hub plus bundles, maintenance, collections, status,
  revenue, performance, additional-services, and a view-only
  activity log (who did what, and when) reports.
- **Dashboard** — work-order cards and charts.

Work Orders start from a submitted Sales Order or an external
installation/maintenance request, never from a Sales Invoice. A Sales
Order containing a product bundle creates a Work Order automatically only
for customers in the Consumer Customer Group chosen on the Company
Installations tab; other groups are created manually, and while the
setting is empty nothing auto-creates. Bundles remain one named line in
Quotation and Sales Invoice.

People are standard ERPNext Employees. The app creates four Designation
records as ready choices (Installation Supervisor, Installation
Technician, Installation Assistant, and Installation Driver, stored with
their approved Arabic master-data names). On the Company Installations
tab the administrator maps which Designation represents the Technician,
Driver, and Assistant team slots; assignment eligibility and collection
rights follow that mapping (technicians and drivers collect, assistants
and supervisors do not). Collections can only be recorded or changed
while a Work Order is In Progress — after Start Work and before Finish
Work. Login and permissions use standard User roles.

Only the assigned technician or driver can start and finish a work
order; managers and supervisors do not see those actions. Technicians
and drivers are locked to their assigned Work Orders only: they cannot
open or navigate to any other document, links inside the Work Order
are plain text, employee names show without codes, and their options
menu keeps only Reload, Remind Me, and Email. Every
state-changing action asks for confirmation first. A view-only
activity log records who opened, assigned, started, collected,
finished, approved, invoiced, closed, cancelled, reopened, or
rescheduled each work order, with the exact time; nobody can edit or
delete log rows. On Payment Entry, when the party is an Employee and
Paid From is the collections account, the employee's custody balance
shows above the Paid Amount.

Accounting remains standard ERPNext. The app adds an **Installations tab**
to Company holding the Consumer Customer Group, the three designation
mappings, and exactly one account field, **Default Technicians
Collections Account**. The administrator selects the account from the
company's own chart of accounts. The app never creates, renames, or modifies accounts
and contains no fixed account numbers or names. Cash collections post at
Finish Work as a submitted Journal Entry debiting that account with the
collecting Employee as party and crediting the receivable account with the
Customer as party. Non-cash collections become draft Payment Entries to the
selected Mode of Payment's own company default account when one is set,
otherwise to the Company default bank account, for Accounts review.

There is no workspace landing page, separate Installations settings
screen, team-member DocType, treasury surface, warehouse page, or Studio
dependency. Opening the module lands on Work Orders, with Schedule, Reports,
and Dashboard after it in the sidebar. The Company
Accounts tab carries no app-added fields; pricing and service items use
standard ERPNext defaults and document values.

### Installation

ERPNext is required; a Frappe-only install is unsupported.

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/osamasap/Installations.git --branch version-16
bench --site <your-site> install-app installations
```

After installation, an administrator:

1. On the Company Installations tab, chooses the Consumer Customer
   Group, maps the Technician / Driver / Assistant Designations, and
   chooses the Default Technicians Collections Account. The account
   must be a Receivable-type account in the company chart, because cash
   collections carry the collecting Employee as party.
2. Optionally sets a company default account on a non-cash Mode of
   Payment; without one, non-cash collections post to the Company
   default bank account from the setup wizard. Payment methods are
   otherwise untouched.
3. Creates Employees with the mapped designations and links
   login Users where needed.
4. Assigns Installation Manager / Installation Technician roles as needed.

A read-only health check reports missing setup without creating accounts or
master data:

```text
installations.installations.setup.health.get_installations_health
```

Optional deployment configuration lives in site config, never in code:
`installations_fcm_service_account_path` for mobile push and
`installations_sales_privileged_roles` /
`installations_sales_manager_roles` / `installations_sales_user_roles`
to map a site's own sales role names. The Schedule map uses online
OpenStreetMap tiles with a Giza–6th of October default view when empty; if tiles cannot load,
core Work Orders, Schedule lists, Reports, and Dashboard still work.

Arabic UI text is an overlay through the canonical translation file;
source strings are English and layouts are RTL-aware.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please
[install pre-commit](https://pre-commit.com/#installation) and enable it
for this repository:

```bash
cd apps/installations
pre-commit install
```

### License

mit
