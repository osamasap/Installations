### Installations

Installations for ERPNext manages field installation and maintenance work
orders for companies that sell, deliver, install, and maintain equipment.

The app provides four native Desk areas only:

- **Schedule** — the module landing screen: map, calendar, grid, team
  timeline, and resource Gantt.
- **Work Orders** — list and detail, team assignment, execution,
  collections, approval, invoicing, and closing.
- **Reports** — hub plus bundles, maintenance, collections, status,
  revenue, performance, and additional-services reports.
- **Dashboard** — work-order cards and charts.

Work Orders start from a submitted Sales Order or an external
installation/maintenance request, never from a Sales Invoice. A regular
customer Sales Order containing a product bundle creates a Work Order
automatically; a commercial-customer order can still receive one manually.
Bundles remain one named line in Quotation and Sales Invoice.

People are standard ERPNext Employees. The app creates four fixed
Designations: Installation Supervisor, Installation Technician,
Installation Assistant, and Installation Driver (stored with their approved
Arabic master-data names). Assignment eligibility follows Designation;
technicians and drivers collect, assistants and supervisors do not. Login
and permissions use standard User roles.

Accounting remains standard ERPNext. The app adds exactly one account field
to Company, **Default Technicians Collections Account**, among the standard
default accounts. The administrator selects the account from the company's
own chart of accounts. The app never creates, renames, or modifies accounts
and contains no fixed account numbers or names. Cash collections post at
Finish Work as a submitted Journal Entry debiting that account with the
collecting Employee as party and crediting the receivable account with the
Customer as party. Non-cash collections become draft Payment Entries to the
selected Mode of Payment's own company default account when one is set,
otherwise to the Company default bank account, for Accounts review.

There is no workspace landing page, separate Installations settings
screen, team-member DocType, treasury surface, warehouse page, or Studio
dependency. Opening the module lands on the Schedule. Non-account
installation choices live on Company: commercial customer groups,
regular/commercial price lists, default service item, service item group,
and work-report suggestions.

### Installation

ERPNext is required; a Frappe-only install is unsupported.

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/osamasap/Installations.git --branch version-16
bench --site <your-site> install-app installations
```

After installation, an administrator:

1. Chooses the Default Technicians Collections Account and the other
   Company installation settings. The collections account must be a
   Receivable-type account in the company chart, because cash
   collections carry the collecting Employee as party.
2. Optionally sets a company default account on a non-cash Mode of
   Payment; without one, non-cash collections post to the Company
   default bank account from the setup wizard. Payment methods are
   otherwise untouched.
3. Creates Employees with the fixed installation designations and links
   login Users where needed.
4. Assigns Installation Manager / Installation Technician roles as needed.

A read-only health check reports missing setup without creating accounts or
master data:

```text
installations.installations.setup.health.get_installations_health
```

Optional deployment configuration lives in site config, never in code:
`installations_fcm_service_account_path` for mobile push,
`installations_map_coverage_boxes` /
`installations_map_context_boxes` /
`installations_map_tile_url_template` / `installations_map_default_center`
for offline map tiles and the empty-map center, and
`installations_sales_privileged_roles` /
`installations_sales_manager_roles` / `installations_sales_user_roles`
to map a site's own sales role names. Missing FCM or map tiles warn only;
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
