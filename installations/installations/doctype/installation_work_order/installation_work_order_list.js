frappe.listview_settings["Installation Work Order"] = {
 add_fields: ["status","scheduled_date","work_approved"],
 get_indicator(doc) {
  const colors = {"Open":"gray","Assigned":"blue","In Progress":"orange","Done - Pending Approval":"purple","Closed":"green","Cancelled":"red"};
  const approved = doc.status === "Done - Pending Approval" && doc.work_approved;
  return [approved ? __("Approved") : __(doc.status || "Open"), approved ? "green" : colors[doc.status] || "gray", "status,=," + doc.status];
 },
 refresh(list) {
  list.fillInstallationRows?.();
 },
 onload(list) {
  const esc = frappe.utils.escape_html;
  const dropStart = () => {
   list.columns=list.columns.filter(col=>col.df?.fieldname!=="scheduled_start_time");
  };
  dropStart();
  const setup=list.setup_columns.bind(list);
  list.setup_columns=async (...args)=>{await setup(...args);dropStart();};
  const makeHeader=list.get_header_html.bind(list);
  list.get_header_html=()=>{dropStart();return makeHeader();};
  const left = list.get_left_html.bind(list);
  const header = list.get_header_html_skeleton.bind(list);
  list.get_header_html_skeleton = (cols, right) => header(cols +
   '<div class="inst-pin-col">'+esc(__("Map Location"))+'</div><div class="inst-crew-col">'+esc(__("Team"))+'</div>', right);
  list.get_left_html = doc => left(doc) +
   '<div class="inst-pin-col"></div><div class="inst-crew-col" data-crew-id="'+esc(doc.name)+'">…</div>';
  list.$result.addClass("inst-orders-list");
  list.$result[0].addEventListener("click", e => {
   if (e.target.closest("a.inst-route-pin")) e.stopPropagation();
  },true);
  let serial=0;
  const cache=new Map();
  function paint() {
   list.$result.find("[data-crew-id]").each(function(){
	const row=cache.get(this.dataset.crewId);
	if (!row) return;
	const names=[...new Map((row.team_people || []).map(x=>[x.employee,x.employee_name || x.employee_label])).values()].filter(Boolean);
	this.textContent=names.join(" · ") || "—";
	this.title=this.textContent;
	const pin=this.previousElementSibling;
	if (!pin) return;
	const url=row.location_url;
	if (url && /^https?:\/\//i.test(url)) {
     const link=document.createElement("a");
     link.href=url;link.target="_blank";link.rel="noopener noreferrer";
     link.className="inst-route-pin";link.title=__("Open location");link.setAttribute("aria-label",link.title);
     link.innerHTML='<svg width="21" height="21" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M12 23C9 19 4 14 4 9a8 8 0 1 1 16 0c0 5-5 10-8 14ZM12 6a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"/></svg>';
     pin.replaceChildren(link);
	} else {
     const cross=document.createElement("span");
     cross.className="inst-no-pin";cross.title=__("Without location");cross.textContent="×";cross.setAttribute("aria-label",cross.title);
     pin.replaceChildren(cross);
	}
   });
  }
  list.fillInstallationRows=async () => {
   const token=++serial;
   const ids=list.data.map(x=>x.name);
   paint();
   for(let i=0;i<ids.length;i+=100){
	const result=await frappe.xcall("installations.installations.api.native_screens.get_work_orders_list",{names:JSON.stringify(ids.slice(i,i+100)),limit:100});
	if (token!==serial) return;
	for(const row of result.rows) cache.set(row.name,row);
   }
   paint();
  };
  new MutationObserver(mutations=>{
   if (mutations.some(m=>[...m.addedNodes].some(n=>n.nodeType===1 && (n.matches("[data-crew-id]")||n.querySelector("[data-crew-id]"))))) paint();
  }).observe(list.$result[0],{childList:true,subtree:true});

  // Keep saved list settings, except a stale map selection when opening the main menu.
  if (sessionStorage.getItem("installations:open-all")) {
   sessionStorage.removeItem("installations:open-all");
   const filters = list.filter_area?.get() || [];
   if (!location.search && filters.length === 1 && filters[0][1] === "name" && filters[0][2] === "in") {
	list.filters = [];
	list.filter_area.clear(false);
   }
  }
  if (frappe.user.has_role("Installation Manager") || frappe.user.has_role("System Manager")) {
   const api="installations.installations.api.";
   let employee="", assigned=null;
   const getFilters=list.get_filters_for_args.bind(list);
   list.get_filters_for_args=(...args)=>{
	const filters=getFilters(...args);
	if (!assigned) return filters;
	return [...filters,["Installation Work Order","name","in",assigned.length ? assigned : [""]]];
   };
   const button=list.page.add_inner_button(__("Employee"),async ()=>{
	const data=await frappe.xcall(api+"native_screens.get_work_orders_list",{limit:1});
	const options=[{value:"",label:__("All employees")},...data.employees.map(e=>({value:e.name,label:e.employee_label || e.employee_name || e.name}))];
	const apply=async value=>{
     const ids=value ? await frappe.xcall(api+"schedule_access.get_work_orders_for_employee",{employee:value}) : null;
     employee=value;
     assigned=ids;
     button.text(value ? options.find(o=>o.value===value)?.label || value : __("Employee")).toggleClass("btn-primary",!!value);
     dialog.hide();
     list.start=0;
     list.refresh();
	};
	const dialog=new frappe.ui.Dialog({
     title:__("Employee"),
     fields:[{fieldname:"employee",fieldtype:"Select",label:__("Employee"),options,default:employee}],
     primary_action_label:__("Apply"),primary_action:v=>apply(v.employee || ""),
     secondary_action_label:__("Reset"),secondary_action:()=>apply("")
	});
	dialog.show();
   });
   list.page.add_inner_button(__("Installation Schedule"), () => frappe.set_route("installation-native-schedule"));
   list.page.add_inner_button(__("From Sales Order"), () => frappe.require("/assets/installations/js/native_screens.js", () => window.InstallationsNative.create_from_sales_order()));
  }
 }
};
