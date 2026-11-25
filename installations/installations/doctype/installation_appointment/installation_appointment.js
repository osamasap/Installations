// Installation Appointment form: picking a Work Order copies its schedule
// into the appointment when the times are still empty (the team is copied
// on save by the controller).

frappe.ui.form.on("Installation Appointment", {
	work_order(frm) {
		if (!frm.doc.work_order) return;
		frappe.db.get_value("Installation Work Order", frm.doc.work_order,
			["scheduled_date", "scheduled_start_time", "scheduled_end_time"]).then(({ message }) => {
			if (!message || !message.scheduled_date) return;
			if (!frm.doc.starts_on) {
				const start = message.scheduled_start_time || "09:00:00";
				frm.set_value("starts_on", `${message.scheduled_date} ${start}`);
			}
			if (!frm.doc.ends_on) {
				const end = message.scheduled_end_time || "10:00:00";
				frm.set_value("ends_on", `${message.scheduled_date} ${end}`);
			}
		});
	},
});
