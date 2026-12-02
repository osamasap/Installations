// Play a short beep when a system notification arrives (Osama, 2026-12-02).
// Frappe's Desk shows the notification in the bell but plays NO sound, so
// this listens for the same realtime "notification" event the bell uses
// (frappe/ui/notifications/notifications.js) and beeps with the Web Audio
// API — an oscillator, no audio file needed. It beeps for system
// notifications generally, which is fine for this team.
//
// Timing: app_include_js loads in <head> BEFORE the Desk starts, and
// frappe.realtime.on() is a no-op until realtime.init() creates the
// socket (desk.js), so init retries until frappe.realtime.socket exists
// (up to ~10s), then binds once.
//
// Autoplay policy: a page the user never interacted with may keep the
// AudioContext suspended — the beep resumes the context and is wrapped
// in try/catch, so a blocked beep never breaks the Desk.
(function notification_sound() {
	"use strict";

	var BOUND = false;

	function beep() {
		try {
			var AC = window.AudioContext || window.webkitAudioContext;
			if (!AC) return;
			var ctx = window.__installations_beep_ctx;
			if (!ctx) {
				ctx = new AC();
				window.__installations_beep_ctx = ctx;
			}
			if (ctx.state === "suspended") ctx.resume();

			function tone(freq, start, dur) {
				var osc = ctx.createOscillator();
				var gain = ctx.createGain();
				osc.type = "sine";
				osc.frequency.value = freq;
				gain.gain.setValueAtTime(0.0001, ctx.currentTime + start);
				gain.gain.exponentialRampToValueAtTime(0.2, ctx.currentTime + start + 0.02);
				gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + start + dur);
				osc.connect(gain);
				gain.connect(ctx.destination);
				osc.start(ctx.currentTime + start);
				osc.stop(ctx.currentTime + start + dur + 0.05);
			}

			tone(880, 0, 0.18);
			tone(1174.66, 0.22, 0.25);
		} catch (e) {
			// A blocked beep must never break the Desk.
		}
	}

	function bind() {
		if (BOUND) return true;
		if (!window.frappe || !frappe.realtime || !frappe.realtime.socket) return false;
		if (typeof frappe.realtime.on !== "function") return false;
		frappe.realtime.on("notification", beep);
		BOUND = true;
		return true;
	}

	var tries = 0;
	var timer = setInterval(function () {
		tries += 1;
		if (bind() || tries >= 50) clearInterval(timer);
	}, 200);
})();
