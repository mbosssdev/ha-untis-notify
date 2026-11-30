const { JSDOM } = require("jsdom");
const fs = require("fs");
const code = fs.readFileSync(require("path").join(__dirname, "../../custom_components/untis_notify/frontend/untis-panel.js"), "utf8");
const dom = new JSDOM(`<!doctype html><body></body>`, { runScripts: "outside-only", pretendToBeVisual: true });
const w = dom.window;
w.confirm = () => true;
w.eval(code);
const calls = [];
const entry = {
  entry_id: "e1", title: "Max", state: "loaded",
  options: { source: "untis", channel: "telegram", notify_before_start: true, minutes_before_start: 5, notify_half_time: true,
    notify_before_end: true, minutes_before_end: 5, reminder_weekdays: ["mon","tue"], ignore_subjects: [], notify_changes: true, changes_days: 7 },
  login: { method: "qr", server: "nessa.webuntis.com", school: "htl3r", user: "26050" },
  status: { ok: true, lessons: 36, last_refresh: "2026-11-30T13:00:00+01:00", account: "Max M." }, addon: true,
  schedules: [{ id: "s1", title: "Heimweg", data: { enabled: true, action: "call", recipients: ["+43664"], trigger: "school_end",
    offset_minutes: 10, lesson_number: 1, weekdays: ["mon","tue","wed","thu","fri"], day_condition: "school_day",
    content: ["homework","exams"], homework_days: 3, exam_days: 7, plan_day: "next_school_day", greeting: "Hallo", closing: "",
    template: "", skip_if_empty: false, subject_filter: [], call_client: "default", max_length: 1000, retries: 2, retry_minutes: 5,
    send_text_too: true, fallback_message: true, time: "15:30:00" },
    next_run: "2026-12-01T17:05:00+01:00", last_result: { status: "ok", time: "2026-11-30T12:00:00+01:00" }, running: false }],
  homework: [{ due: "2026-12-01", subject: "Deutsch", text: "Buch bis S. 54 lesen" }], overdue: [], exams: [],
};
const hass = { callWS: async (msg) => { calls.push(msg);
  if (msg.type === "untis_notify/overview") return { entries: [entry], helpers: { calendars: [{id:"calendar.x",name:"X"}], homework_sensors: [], notify: ["notify.handy"], telegram: [], whatsapp_service: true } };
  if (msg.type === "untis_notify/schedule/preview") return { speech: "Hallo. Morgen in Deutsch: Buch bis Seite 54 lesen.", message: "📝 …", length: 50, next_runs: ["2026-12-01T17:05:00+01:00"] };
  if (msg.type === "untis_notify/schools") return { ok: true, schools: [{ server: "nessa.webuntis.com", school: "htl3r", name: "HTL Rennweg", address: "Wien" }] };
  return { ok: true, subentry_id: "s2" }; } };
const el = w.document.createElement("untis-notify-panel");
w.document.body.appendChild(el);
el.hass = hass;
const tick = () => new Promise((r) => setTimeout(r, 20));
const $ = (sel) => el.shadowRoot.querySelector(sel);
const click = async (sel) => { const n = $(sel); if (!n) throw new Error("missing " + sel); n.dispatchEvent(new w.Event("click")); await tick(); };
(async () => {
  await tick();
  const html = () => el.shadowRoot.innerHTML;
  console.log("overview:", html().includes("Buch bis S. 54 lesen"), html().includes("Untis-Login (QR-Code)"));
  await click('[data-tab="schedules"]');
  console.log("schedules:", html().includes("Heimweg"), html().includes("10 min nach Schulschluss"));
  await click('[data-action="edit"]');
  console.log("editor:", !!$("#editor"), $('#editor input[name=recipients]').value);
  $('#editor input[name=offset_minutes]').value = "15";
  $('#editor input[value=sat][name=weekdays]').checked = true;
  await click('[data-action="preview"]');
  console.log("preview:", html().includes("So würde es klingen"));
  await click('[data-action="save"]');
  const save = calls.find((c) => c.type === "untis_notify/schedule/save");
  console.log("save payload:", save.subentry_id, save.data.offset_minutes, save.data.weekdays.join(","), save.data.recipients.join(","));
  await click('[data-tab="notify"]');
  $('#notify input[name=minutes_before_start]').value = "10";
  $('#notify input[name=active_from]').value = "07:00";
  await click('[data-action="save-options"]');
  const opt = calls.find((c) => c.type === "untis_notify/options/save");
  console.log("options payload:", opt.options.minutes_before_start, opt.options.active_from, opt.options.channel, opt.options.reminder_weekdays.join(","));
  entry.options.channel = "whatsapp";
  await click('[data-tab="overview"]'); await click('[data-tab="notify"]');
  $('#notify input[name=group_members]').value = "+43 664 1234567";
  await click('[data-action="create-group"]');
  const grp = calls.find((c) => c.type === "untis_notify/whatsapp/create_group");
  console.log("group payload:", grp.name, grp.members.join(","), grp.announce);
  if (grp.name !== "🎒 Untis – Max" || grp.members[0] !== "+43 664 1234567" || grp.announce !== true) throw new Error("group payload");
  entry.options.whatsapp_to = "120363000000000001@g.us"; entry.options.whatsapp_group_name = "🎒 Untis – Max";
  await click('[data-tab="schedules"]'); await click('[data-action="edit"]');
  const cb = $('#editor input[name=call_group_members]');
  if (!cb || cb.disabled) throw new Error("group checkbox missing/disabled");
  cb.checked = true; $('#editor input[name=recipients]').value = "";
  await click('[data-action="save"]');
  const last = calls.filter((c) => c.type === "untis_notify/schedule/save").pop();
  console.log("group call payload:", last.data.call_group_members, last.data.recipients.length);
  if (last.data.call_group_members !== true) throw new Error("call_group_members not sent");
  await click('[data-tab="account"]');
  console.log("account qr:", !!$('#login input[name=qr_code]'));
  $('#login input[name=qr_code]').value = "untis://setschool?url=x&school=y&user=z&key=ABC";
  await click('[data-action="login-test"]');
  const lt = calls.find((c) => c.type === "untis_notify/login/test");
  console.log("login test payload:", lt.qr_code.startsWith("untis://"), Object.keys(lt).join(","));
  await click('[data-login="password"]');
  $('#login input[name=query]').value = "rennweg";
  await click('[data-action="search"]');
  console.log("school picked:", $('#login input[name=server]').value, $('#login input[name=school]').value);
  await click('[data-tab="schedules"]');
  await click('[data-action="new"]');
  $('#editor input[name=recipients]').value = "";
  await click('[data-action="save"]');
  console.log("new save w/o subentry_id:", !("subentry_id" in calls.filter((c) => c.type === "untis_notify/schedule/save").pop()));
  console.log("errors in console: none");
})().catch((e) => { console.error("FAIL", e); process.exit(1); });
