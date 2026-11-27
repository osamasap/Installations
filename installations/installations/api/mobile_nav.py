"""Shared mobile navigation for the Installations www pages.

A slim top bar ("Installations" + a hamburger button) with a dropdown
menu of the section pages. The menu lists ONLY the pages the current
user is allowed to open (role / DocType-read checks), so a technician
sees the map, his work orders, the warehouse, the treasury, expense
requests and the workflow guide — but never the Disbursement Permit or
Settings, which his role cannot read.

The dropdown closes when a menu item is tapped (so the page is clear
again), when tapping anywhere outside it, and on Escape.

Usage (in a www page's get_context):
    from installations.installations.api.mobile_nav import mobile_nav_html
    context.mobile_nav = mobile_nav_html("schedule")
and in the page template, right after <body>:
    {{ mobile_nav | safe }}
"""

import frappe
from frappe import _

# (key, label, url, roles | doctype) — roles = at least one role required,
# doctype = read permission on this DocType required.
NAV_ITEMS = [
	{
		"key": "schedule",
		"label": "Map",
		"url": "/installations/schedule",
		"roles": {"System Manager", "Installation Manager", "Installation Technician"},
		"icon": '<path d="M12 21s-7-5.5-7-11a7 7 0 1 1 14 0c0 5.5-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
	},
	{
		"key": "my-work-orders",
		"label": "My Work Orders",
		"url": "/installations/my-work-orders",
		"roles": {"System Manager", "Installation Manager", "Installation Technician"},
		"icon": '<rect x="6" y="4" width="12" height="17" rx="2"/><path d="M9 4a3 3 0 0 1 6 0"/><path d="M9 10h6M9 14h6"/>',
	},
	{
		"key": "warehouse",
		"label": "Warehouse",
		"url": "/installations/warehouse",
		"roles": {"System Manager", "Installation Manager", "Installation Technician"},
		"icon": '<path d="M3 8l9-4 9 4v8l-9 4-9-4V8z"/><path d="M3 8l9 4 9-4M12 12v8"/>',
	},
	{
		"key": "treasury",
		"label": "Treasury",
		"url": "/installations/treasury",
		"roles": {"System Manager", "Installation Manager", "Installation Technician", "Accounts User", "Accounts Manager"},
		"icon": '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><path d="M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
	},
	{
		"key": "expense-requests",
		"label": "Expense Requests",
		"url": "/app/installation-expense-request",
		"doctype": "Installation Expense Request",
		"icon": '<path d="M6 3h12v18l-2-1.5L14 21l-2-1.5L10 21l-2-1.5L6 21V3z"/><path d="M9 8h6M9 12h6"/>',
	},
	{
		"key": "workflow",
		"label": "Workflow Guide",
		"url": "/installations/workflow",
		"doctype": "Installation Work Order",
		"icon": '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/><rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M12 12H6v4M12 12h6v4"/>',
	},
]


def _can_see(item):
	# Technicians see ONLY their work orders — nothing else in the system.
	roles = set(frappe.get_roles())
	if "Installation Technician" in roles and not roles & {"System Manager", "Installation Manager"}:
		return item.get("key") == "my-work-orders"
	roles = item.get("roles")
	if roles:
		return bool(set(frappe.get_roles()) & roles)
	doctype = item.get("doctype")
	if doctype:
		return bool(frappe.has_permission(doctype, "read"))
	return True


def nav_items():
	"""The section pages the current user is allowed to open."""
	return [it for it in NAV_ITEMS if _can_see(it)]


def mobile_nav_html(active_key=None):
	"""The nav bar + dropdown HTML (bar, menu, CSS, JS) for a www page."""
	items = nav_items()
	links = []
	for it in items:
		active = ' class="active" aria-current="page"' if it["key"] == active_key else ""
		icon = (
			'<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" '
			'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
			+ it["icon"]
			+ "</svg>"
		)
		links.append(
			'<a href="{url}"{active}>{icon}<span>{label}</span></a>'.format(
				url=it["url"], active=active, icon=icon, label=_(it["label"])
			)
		)
	return """
<div class="inst-nav-wrap">
<header class="inst-nav">
<span class="inst-nav-title">{title}</span>
<button class="inst-nav-toggle" type="button" aria-expanded="false" aria-controls="inst-nav-menu" aria-label="{menu_label}">&#9776;</button>
</header>
<div class="inst-nav-menu" id="inst-nav-menu" hidden>
{links}
</div>
</div>
<style>
.inst-nav-wrap{{position:sticky;top:0;z-index:1100}}
.inst-nav{{display:flex;align-items:center;justify-content:space-between;background:#fff;border-bottom:1px solid #e5e7eb;padding:8px 14px}}
.inst-nav-title{{font-size:20px;font-weight:700;color:#1f2937}}
.inst-nav-toggle{{background:none;border:none;font-size:24px;line-height:1;cursor:pointer;padding:6px 10px;min-height:44px;min-width:44px;color:#1f2937}}
.inst-nav-menu{{position:absolute;top:calc(100% + 8px);inset-inline:12px;background:#fff;border:1px solid #e5e7eb;border-radius:14px;box-shadow:0 10px 28px rgba(0,0,0,.18);padding:10px}}
.inst-nav-menu a{{display:flex;align-items:center;gap:12px;padding:13px 14px;border-radius:10px;text-decoration:none;color:#1f2937;font-size:17px;font-weight:600}}
.inst-nav-menu a svg{{flex:none;color:#6b7280}}
.inst-nav-menu a.active{{background:#7e22ce;color:#fff}}
.inst-nav-menu a.active svg{{color:#fff}}
.inst-nav-menu a:active{{background:#f3e8ff}}
.inst-nav-menu a.active:active{{background:#7e22ce}}
</style>
<script>
(function(){{
var btn=document.querySelector(".inst-nav-toggle");
var menu=document.getElementById("inst-nav-menu");
if(!btn||!menu)return;
function closeMenu(){{menu.hidden=true;btn.setAttribute("aria-expanded","false");}}
btn.addEventListener("click",function(e){{
e.stopPropagation();
var open=menu.hidden;
menu.hidden=!open;
btn.setAttribute("aria-expanded",String(open));
}});
menu.querySelectorAll("a").forEach(function(a){{
a.addEventListener("click",function(){{closeMenu();}});
}});
document.addEventListener("click",function(e){{
if(!menu.hidden&&!menu.contains(e.target)&&e.target!==btn)closeMenu();
}});
document.addEventListener("keydown",function(e){{
if(e.key==="Escape")closeMenu();
}});
}})();
</script>
""".format(
		title=_("Installations"),
		menu_label=_("Menu"),
		links="\n".join(links),
	)
