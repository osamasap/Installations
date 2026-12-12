### Installations

Work orders, scheduling, collections and reports for installation teams
on ERPNext.

- Work order cycle: Sales Order → work order → execution → supervisor
  approval → invoice → collection → close.
- People are ERPNext Employees. Assignment eligibility uses the fixed
  installation designations created with the app; technicians and
  drivers collect, assistants and supervisors do not.
- Cash collections post to the one Default Technicians Collections
  Account chosen by the administrator on the Company, with the
  collecting employee as party. Non-cash collections post to the Mode
  of Payment's own default account. The app never creates accounts.

### Installation

ERPNext is required; a Frappe-only install is unsupported.

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/osamasap/Installations.git --branch version-16
bench --site <your-site> install-app installations
```

After installing, the administrator chooses on the Company: the Default
Technicians Collections Account (the only account field the app adds),
commercial customer groups, regular/commercial price lists, the default
service item and service item group. Each non-cash Mode of Payment needs
its own default account. Employees are then created with the fixed
installation designations.

Optional deployment configuration lives in site config, never in code:
`installations_fcm_service_account_path` for mobile push,
`installations_map_coverage_boxes` /
`installations_map_context_boxes` /
`installations_map_tile_url_template` for offline map tiles, and
`installations_sales_privileged_roles` /
`installations_sales_manager_roles` / `installations_sales_user_roles`
to map a site's own sales role names.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/installations
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
