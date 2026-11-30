### Installations

Work orders, scheduling, warehouse custody, collections and expense
disbursement for air conditioner installation teams (Frappe/ERPNext).

- Work order cycle: Sales Order → work order → spare-parts custody →
  execution → supervisor approval → invoice → collection → close.
- Schedule / map / calendar / team timeline with offline map tiles.
- Collections: the technician records the cash taken on the work
  order; a draft Payment Entry is created from the customer to the
  collector's own custody account for Accounts to review and submit.
  Custody is per technician — there is no shared department account.
- Expense requests + Disbursement Permit: the treasurer pays approved
  requests from the main treasury.
- Role-based access: technicians and drivers see only their work
  orders; the supervisor sees only Installations.

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/osamasap/Installations.git --branch version-16
bench --site <your-site> install-app installations
```

After installing, open **Installation Settings** and set the company,
warehouses, expense accounts, cost center and the main treasury cash
account, then add the team (Installation Team Member) and link each
technician/driver to their own custody account. Map tiles are
downloaded from the Settings page with the **Update Maps** button.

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
