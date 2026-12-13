// Payment Entry: always offer the company's Default Technicians
// Custody Account in the Paid From / Paid To pickers, in addition to
// the standard account-type filter, and pre-fill it as Paid From when
// an Employee is chosen on a Receive entry.
//
// Why: the custody account (Company.custom_default_technician_
// collections_account) is a Receivable-type account, so the standard
// picker hides it exactly where it is needed most — a Receive entry
// with an Employee party (depositing a technician's collected cash
// to Accounts), whose Paid From filter only allows Payable
// accounts (the Employee party account type). The server already
// accepts the custody account there (validate_party_details exempts
// Employee), so only the picker needs widening. The account itself
// is resolved server-side from the Company setting — never hardcode
// an account number here (Osama, 2026-12-12).
//
// Pre-fill (Osama, 2026-12-12): choosing the Employee on a Receive
// entry should immediately show the custody account as Paid From,
// without searching. The standard party handler asynchronously sets
// Paid From to the party account (get_party_details), so this script
// waits for that to finish (frm.set_party_account_based_on_party)
// and only then applies the custody account. Setting Paid From via
// frm.set_value triggers the standard paid_from handler, which sets
// the account currency / balance / exchange rate exactly as a manual
// selection would. A later manual change of Paid From is respected:
// the pre-fill only re-applies when the Employee is (re)selected, the
// entry becomes Receive with an Employee already chosen, or — once
// per document/employee — on refresh while Paid From is still empty.
//
// The standard script sets its queries in `setup`; this script runs
// on `refresh` (after setup) and replaces both queries with ones
// that replicate the standard type logic and add the custody
// account as an OR condition on the server.

function installations_is_custody_deposit(frm) {
	return (
		frm.doc.docstatus === 0 &&
		frm.doc.payment_type === "Receive" &&
		frm.doc.party_type === "Employee" &&
		frm.doc.party &&
		frm.doc.company
	);
}

async function installations_autofill_custody_paid_from(frm, force) {
	if (!installations_is_custody_deposit(frm)) return;
	if (!force && frm.doc.paid_from) return;

	const party = frm.doc.party;
	const company = frm.doc.company;

	// Let the standard party handler finish first: it asynchronously
	// writes the party account into Paid From, and applying the
	// custody account before that would be overwritten.
	for (let i = 0; i < 100 && frm.set_party_account_based_on_party; i++) {
		await new Promise((resolve) => setTimeout(resolve, 100));
	}
	if (
		!installations_is_custody_deposit(frm) ||
		frm.doc.party !== party ||
		frm.doc.company !== company ||
		(!force && frm.doc.paid_from)
	) {
		return;
	}

	const r = await frappe.call({
		method: "installations.installations.api.collection_payments.get_technicians_collections_account",
		args: { company: company },
	});
	const account = r.message && r.message.account;
	if (
		!account ||
		!installations_is_custody_deposit(frm) ||
		frm.doc.party !== party ||
		frm.doc.company !== company ||
		(!force && frm.doc.paid_from)
	) {
		return;
	}

	// frm.set_value triggers the standard paid_from handler, which
	// sets paid_from_account_currency (and the exchange rate) from
	// the account, exactly as a manual selection would.
	await frm.set_value("paid_from", account);
	if (
		r.message.account_currency &&
		frm.doc.paid_from === account &&
		frm.doc.paid_from_account_currency !== r.message.account_currency
	) {
		await frm.set_value("paid_from_account_currency", r.message.account_currency);
	}
}


// Custody badge (Osama, 2026-12-13): when an Employee party is chosen
// on a Payment Entry AND Paid From is the Company's Default
// Technicians Collections Account, show the custody amount he holds
// above the Paid Amount field, so Accounts sees what he should hand
// over before typing the amount. Any other Paid From hides the badge.
// Read-only display; posting and account selection are untouched.
async function installations_update_custody_badge(frm) {
	const wrapper = frm.fields_dict.paid_amount && frm.fields_dict.paid_amount.$wrapper;
	if (!wrapper) return;
	frm.$wrapper.find(".installations-custody-badge").remove();
	if (
		frm.doc.party_type !== "Employee" ||
		!frm.doc.party ||
		!frm.doc.company ||
		!frm.doc.paid_from
	)
		return;

	const party = frm.doc.party;
	const company = frm.doc.company;
	const r = await frappe.call({
		method: "installations.installations.api.collection_payments.get_employee_custody_balance",
		args: { company: company, employee: party },
	});
	if (
		frm.doc.party_type !== "Employee" ||
		frm.doc.party !== party ||
		frm.doc.company !== company ||
		!r.message ||
		r.message.balance === undefined ||
		frm.doc.paid_from !== r.message.account
	) {
		return;
	}
	frm.$wrapper.find(".installations-custody-badge").remove();
	const amount = format_currency(r.message.balance, r.message.currency);
	$(
		`<div class="installations-custody-badge" style="display:inline-block;margin:0 0 8px;padding:2px 10px;border-radius:10px;background:#fff3cd;color:#664d03;font-weight:600;">${__(
			"Total custody held"
		)}: ${amount}</div>`
	).insertBefore(wrapper);
}

frappe.ui.form.on("Payment Entry", {
	refresh(frm) {
		frm.set_query("paid_from", function (doc) {
			frm.events.validate_company(frm);
			const account_types = ["Pay", "Internal Transfer"].includes(doc.payment_type)
				? ["Bank", "Cash"]
				: [frappe.boot.party_account_types[doc.party_type]];
			if (doc.party_type == "Shareholder") {
				account_types.push("Equity");
			}
			return {
				query: "installations.installations.api.collection_payments.payment_entry_account_query",
				filters: {
					company: doc.company,
					account_types: account_types,
					exclude_account:
						doc.payment_type == "Internal Transfer" ? doc.paid_to : null,
				},
			};
		});

		frm.set_query("paid_to", function (doc) {
			frm.events.validate_company(frm);
			const account_types = ["Receive", "Internal Transfer"].includes(doc.payment_type)
				? ["Bank", "Cash"]
				: [frappe.boot.party_account_types[doc.party_type]];
			if (doc.party_type == "Shareholder") {
				account_types.push("Equity");
			}
			return {
				query: "installations.installations.api.collection_payments.payment_entry_account_query",
				filters: {
					company: doc.company,
					account_types: account_types,
					exclude_account:
						doc.payment_type == "Internal Transfer" ? doc.paid_from : null,
				},
			};
		});

		installations_update_custody_badge(frm);

		// Employee already chosen (e.g. duplicated / routed entry) and
		// Paid From still empty: pre-fill once per document + employee,
		// so a later manual clear is not fought on every refresh.
		if (installations_is_custody_deposit(frm) && !frm.doc.paid_from) {
			const key = [frm.doc.name, frm.doc.party, frm.doc.company].join("|");
			if (frm.__installations_custody_autofill_key !== key) {
				frm.__installations_custody_autofill_key = key;
				installations_autofill_custody_paid_from(frm, false);
			}
		}
	},

	party(frm) {
		installations_update_custody_badge(frm);
		// (Re)selecting the Employee (re)applies the custody default.
		if (installations_is_custody_deposit(frm)) {
			frm.__installations_custody_autofill_key = [
				frm.doc.name,
				frm.doc.party,
				frm.doc.company,
			].join("|");
			return installations_autofill_custody_paid_from(frm, true);
		}
	},

	payment_type(frm) {
		// Employee chosen first, then switched to Receive: the standard
		// handler re-runs the party logic, so apply the default after it.
		if (installations_is_custody_deposit(frm)) {
			return installations_autofill_custody_paid_from(frm, true);
		}
	},

	company(frm) {
		installations_update_custody_badge(frm);
		// Only fill an empty Paid From for the new company's custody
		// account; never override an account already chosen.
		if (installations_is_custody_deposit(frm) && !frm.doc.paid_from) {
			return installations_autofill_custody_paid_from(frm, false);
		}
	},

	party_type(frm) {
		installations_update_custody_badge(frm);
	},

	paid_from(frm) {
		installations_update_custody_badge(frm);
	},
});
