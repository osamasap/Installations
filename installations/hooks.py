app_name = "installations"
app_title = "Installations"
app_publisher = "osamasap"
app_description = "Minimal installation work orders and reports for air conditioner installation."
app_email = "osamasap@users.noreply.github.com"
app_license = "mit"

# Apps
# ------------------

# ERPNext is a hard dependency: the module extends Company, Customer,
# Sales Order, Employee and the accounts DocTypes. A Frappe-only install
# is unsupported.
required_apps = ["erpnext"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "installations",
# 		"logo": "/assets/installations/logo.png",
# 		"title": "Installations",
# 		"route": "/installations",
# 		"has_permission": "installations.api.permission.has_app_permission",
# 	}
# ]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `installations/dock/installations/installations.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# Global navigation lockdown (technician + supervisor), 2026-11-30.
# Loads on EVERY Desk page via app_include_js — this is the backstop
# for SPA navigation: the Desk changes routes client-side (no full
# page load), so the server-side before_request guard never runs when
# the user clicks the module/app switcher. Without this, a technician
# who clicks the Accounts icon lands on the Chart of Accounts (they
# hold Account READ for the Collections tab) and can roam the Desk.
# The script waits for frappe.session/user (retry loop) because
# app_include_js loads in <head> before they exist. It only acts for
# a pure technician/driver or an Installations supervisor; everyone
# else is unaffected.
# A second file (2026-12-02) beeps when a system notification arrives:
# Frappe's Desk shows the bell but plays no sound, so it listens for
# the same realtime "notification" event the bell uses and beeps with
# the Web Audio API (no audio file). Same retry timing as above.
app_include_js = [
	"/assets/installations/js/tech_lockdown.js",
	"/assets/installations/js/notification_sound.js",
	# Egyptian mobile formatting on blur (server validates in
	# api/egyptian_mobile.py). Landline fields untouched.
	"/assets/installations/js/egyptian_mobile.js",
]
app_include_css = ["/assets/installations/css/native_screens.css"]

# include js, css files in header of web template
# web_include_css = "/assets/installations/css/installations.css"
# web_include_js = "/assets/installations/js/installations.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "installations/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# Payment Entry form: keep the company's technicians custody account
# selectable in the Paid From / Paid To pickers (it is Receivable-type,
# so the standard type filter hides it in the Receive/Employee deposit
# case). See public/js/payment_entry.js.
doctype_js = {
	"Payment Entry": "public/js/payment_entry.js",
	"Quotation": "public/js/sales_identity.js",
	"Sales Order": "public/js/sales_identity.js",
}

# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "installations/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Technician landing page: a pure Installation Technician lands on the
# Work Order list in the Desk. A method (not a Role home_page field),
# because the Administrator holds every role including Installation
# Technician and must NOT be redirected to the technician's list.
get_website_user_home_page = "installations.installations.api.schedule_access.technician_home_page"

# Root redirect: send a signed-in user visiting '/' to their home page
# (the Work Order list for a pure technician, /desk for everyone else).
# Needed because the website router only renders the Desk template for
# the root instead of redirecting, leaving the technician on an empty
# Desktop.
website_path_resolver = "installations.installations.api.schedule_access.root_home_redirect"

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "installations.utils.jinja_methods",
# 	"filters": "installations.utils.jinja_filters"
# }

# Installation
# ------------

after_install = "installations.installations.setup.install.after_install"

# Idempotent structure setup after fixtures and migrations: fixed
# designations, shipped Custom Fields, workflow action masters and
# additive permissions. It creates no employees, users, accounts or
# other master data.
after_sync = ["installations.installations.setup.install.ensure_structure"]
after_migrate = ["installations.installations.setup.install.ensure_structure"]

# Uninstallation
# ------------

# before_uninstall = "installations.uninstall.before_uninstall"
# after_uninstall = "installations.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "installations.utils.before_app_install"
# after_app_install = "installations.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "installations.utils.before_app_uninstall"
# after_app_uninstall = "installations.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "installations.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "installations.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "installations.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["installations.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
    "Timesheet": {
        "before_submit": "installations.installations.api.job_costing.validate_timesheet",
    },
    "Sales Invoice": {
        "after_insert": "installations.installations.api.activity_log.on_sales_invoice_insert",
        "before_validate": "installations.installations.api.job_costing.set_service_center",
        "before_submit": "installations.installations.api.billing.validate_invoice",
        "on_trash": "installations.installations.api.billing.on_invoice_trash",
    },
	"Sales Order": {
		# Auto-fill seller + branch from the logged-in user on a new
		# order (Osama, 2026-12-02); a manager editing a seller's
		# order never steals its seller.
		"validate": "installations.installations.api.sales_access.enforce_seller_branch",
		"on_submit": "installations.installations.api.sales_order.create_work_order",
		"on_cancel": "installations.installations.api.sales_order.cancel_work_orders"
	},
	"Quotation": {
		"validate": "installations.installations.api.sales_access.enforce_seller_branch"
	},
	"Customer": {
		# Mobile number mandatory on creation and unique across customers
		# (Osama, 2026-12-02). The mobile itself lives on the primary
		# Contact; Customer.mobile_no is a Read Only fetch from it.
		"validate": "installations.installations.api.customer_mobile.validate_customer_mobile"
	},
	"Contact": {
		# A Contact linked to a Customer must have a mobile number, and
		# it must not belong to another Customer (Osama, 2026-12-02).
		"validate": "installations.installations.api.customer_mobile.validate_contact_mobile"
	},
	"Installation Work Order": {
		"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles",
		# Department activity log (Osama, 2026-12-13): who opened,
		# started, collected, finished, approved and closed each work
		# order, and at what time. View-only; see api/activity_log.
		"after_insert": [
			"installations.installations.api.activity_log.on_work_order_insert",
			# Realtime: schedule/list auto-refresh (trial).
			"installations.installations.api.realtime.publish_work_order_changed",
		],
		"on_update": [
			"installations.installations.api.activity_log.on_work_order_update",
			"installations.installations.api.realtime.publish_work_order_changed",
		],
		"on_trash": "installations.installations.api.realtime.publish_work_order_changed",
	},
	# Egyptian mobile validation/normalisation on every mobile field
	# (Osama, 2026-12-15); landline phone fields are not touched.
	"Supplier": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"Employee": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"Driver": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"Lead": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"Prospect Lead": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"User": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"Warehouse": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"Opportunity": {"validate": "installations.installations.api.egyptian_mobile.validate_doc_mobiles"},
	"Payment Entry": {
		# The receipt of the money is approved when Accounts submits
		# the receipt Payment Entry (Osama, 2026-12-01) — the hook
		# notifies the work-order crew; payments with no installation
		# work order are ignored inside the handler.
		"on_submit": "installations.installations.api.technician_notifications.notify_money_receipt_approved",
	}
}

# Fixtures
# ---------
# No Workspace fixture: the module has no workspace landing page; the
# Work Orders is the landing screen (first sidebar item), followed
# by Schedule, Reports and Dashboard.
fixtures = [
	{"dt": "Workflow", "filters": [["document_type", "=", "Installation Work Order"]]},
	{"dt": "Workflow State", "filters": [["name", "in", ["Open", "Assigned", "In Progress", "Done - Pending Approval", "Closed", "Cancelled"]]]},
	{"dt": "Role", "filters": [["name", "in", ["Installation Manager", "Installation Technician"]]]},
	# All shipped Custom Fields (see setup/custom_fields.py). Cash uses
	# the one Company collections account and non-cash modes use their own
	# Mode of Payment default account.
	{"dt": "Custom Field", "filters": [["module", "=", "Installations"]]},
	{"dt": "Workflow Action Master", "filters": [["name", "in", ["Assign", "Start Work", "Finish Work", "Return Work", "Close", "Cancel", "Reopen"]]]},
	# No Custom DocPerm fixture: a partial fixture would strip standard
	# Accounts permissions on a fresh site. Additive permissions are
	# ensured in setup/permissions.py via add_permission.
]

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"installations.tasks.all"
# 	],
# 	"daily": [
# 		"installations.tasks.daily"
# 	],
# 	"hourly": [
# 		"installations.tasks.hourly"
# 	],
# 	"weekly": [
# 		"installations.tasks.weekly"
# 	],
# 	"monthly": [
# 		"installations.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "installations.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "installations.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "installations.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# A draft Sales Invoice linked to a work order must delete on its own:
# the work order keeps the invoice name as a plain Data reference (not a
# Link), so Frappe never offers to delete the work order / activity log
# with it. Workflow Action rows pointing at a deleted draft are stale
# workflow bookkeeping, never a reason to block the deletion. (ToDo and
# Communication are already ignored by Frappe core.)
ignore_links_on_delete = ["Workflow Action"]

# Request Events
# ----------------
# Technician/driver navigation lockdown (2026-11-30): catches Desk
# routes (/app/..., /desk...) that bypass the website_path_resolver
# hook. Redirects a pure technician/driver from any Desk page other
# than the Work Order list/form back to the list. API calls, assets
# and login/logout are never redirected.
before_request = ["installations.installations.api.schedule_access.technician_desk_guard"]
# after_request = ["installations.utils.after_request"]

# Job Events
# ----------
# before_job = ["installations.utils.before_job"]
# after_job = ["installations.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"installations.auth.validate"
# ]

# on_social_login = "installations.auth.on_social_login"

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []



_external_locked = [
    "Customer", "Payment Entry", "Journal Entry", "Employee", "Company",
    "Item", "Account", "Cost Center", "Warehouse", "Contact", "Address",
    "Installation Activity Log", "User",
]
permission_query_conditions = {
    "Installation Work Order": "installations.installations.api.schedule_access.order_query",
    "Mode of Payment": "installations.installations.api.schedule_access.mode_of_payment_query",
    **{
        doctype: "installations.installations.api.schedule_access.external_document_query"
        for doctype in _external_locked
    },
    # Role-based sales scoping (Osama, 2026-12-02): a branch manager
    # sees only his branch's orders (his Sales Person subtree), a
    # seller only his own. Rules attach to ROLES, not people.
    "Sales Order": "installations.installations.api.sales_access.sales_order_query",
    "Quotation": "installations.installations.api.sales_access.quotation_query",
    "Sales Invoice": "installations.installations.api.sales_access.sales_invoice_query",
    "Delivery Note": "installations.installations.api.sales_access.delivery_note_query",
}
has_permission = {
    "Installation Work Order": "installations.installations.api.schedule_access.order_permission",
    **{
        doctype: "installations.installations.api.schedule_access.external_document_permission"
        for doctype in _external_locked
    },
    # Role-based sales scoping (Osama, 2026-12-02) — see above.
    "Sales Order": "installations.installations.api.sales_access.sales_order_permission",
    "Quotation": "installations.installations.api.sales_access.quotation_permission",
    "Sales Invoice": "installations.installations.api.sales_access.sales_invoice_permission",
    "Delivery Note": "installations.installations.api.sales_access.delivery_note_permission",
}
