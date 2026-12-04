// Untis Benachrichtigungen – side panel. Plain web component, no build step.
// Talks to the integration through the websocket commands "untis_notify/*".

const WEEKDAYS = [["mon", "Mo"], ["tue", "Di"], ["wed", "Mi"], ["thu", "Do"], ["fri", "Fr"], ["sat", "Sa"], ["sun", "So"]];
const TRIGGERS = [
  ["school_end", "Nach Schulschluss (letzte Stunde)"], ["time", "Feste Uhrzeit"],
  ["school_start", "Vor/nach Schulbeginn"], ["lesson_end", "Nach Ende von Stunde Nr."],
  ["lesson_start", "Vor/nach Beginn von Stunde Nr."],
];
const DAY_CONDITIONS = [
  ["school_day", "nur an Schultagen"], ["always", "an allen gewählten Tagen"],
  ["free_day", "nur an schulfreien Tagen"], ["school_tomorrow", "nur wenn morgen Schule ist"],
];
const ACTIONS = [["call", "📞 Anruf (vorlesen)"], ["message", "📝 Nur Nachricht"], ["both", "📞 + 📝 Anruf und Nachricht"]];
const BLOCKS = [["homework", "Hausübungen"], ["exams", "Prüfungen"], ["overdue", "Überfällige"],
  ["plan", "Stundenplan"], ["changes", "Änderungen (24 h)"]];
const CHANNELS = [["telegram", "Telegram"], ["whatsapp", "WhatsApp"], ["notify", "Notify / Handy-App"], ["none", "Keine Nachrichten"]];
const ERRORS = {
  invalid_qr: "Das ist kein gültiger Untis-QR-Code (muss mit untis:// beginnen).",
  incomplete_login: "Bitte alle Felder ausfüllen.",
  invalid_auth: "Anmeldung abgelehnt – Daten prüfen (QR-Code evtl. neu erzeugen).",
  cannot_connect: "WebUntis ist nicht erreichbar oder liefert keinen Stundenplan.",
  recipient_required: "Für Anrufe mindestens eine Telefonnummer angeben oder „Alle Mitglieder der Gruppe anrufen“ wählen.",
  weekday_required: "Mindestens einen Wochentag wählen.",
  content_required: "Mindestens einen Inhalt wählen oder einen eigenen Text eingeben.",
  addon_missing: "Das WhatsApp-Add-on wurde nicht gefunden – Gruppen gehen nur mit dem Add-on „Untis Benachrichtigungen + WhatsApp“.",
  invalid_number: "Bitte gültige Nummern mit Ländervorwahl angeben, z. B. +43 664 1234567.",
  recipient_not_allowed: "Diese Nummer zuerst im WhatsApp-Add-on unter „Anrufe → Erlaubte Rufnummern → Ausgehend“ freigeben.",
  not_connected: "WhatsApp ist im Add-on gerade nicht verbunden.",
};
const WA_STATE = { connected: "✅ verbunden", pairing: "❌ neu koppeln", logged_out: "❌ abgemeldet", reconnecting: "⏳ verbindet neu",
  connecting: "⏳ verbindet", restarting: "⏳ startet neu", disconnected: "❌ getrennt", unreachable: "❌ Add-on läuft nicht",
  no_addon: "❌ kein Add-on", unknown: "?" };
const STATUS = { ok: "✅ OK", error: "❌ Fehler", unanswered: "📵 Nicht abgehoben", skipped: "⏭️ Übersprungen", running: "⏳ Läuft" };

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const markup = (v) => esc(v).replace(/\*\*(.+?)\*\*/gs, "<b>$1</b>").replace(/~~(.+?)~~/gs, "<s>$1</s>");
const hhmm = (v) => (v ? String(v).slice(0, 5) : "");
const fmtDate = (iso) => {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleString("de-AT", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
};
const fmtDay = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("de-AT", { weekday: "short", day: "2-digit", month: "2-digit" });

function describeWhen(d) {
  const off = Number(d.offset_minutes || 0);
  const offTxt = off === 0 ? "" : off > 0 ? `${off} min nach ` : `${-off} min vor `;
  const t = {
    time: `um ${hhmm(d.time)}`,
    school_end: `${offTxt || "bei "}Schulschluss`,
    school_start: `${offTxt || "bei "}Schulbeginn`,
    lesson_end: `${offTxt || "bei "}Ende der ${d.lesson_number}. Stunde`,
    lesson_start: `${offTxt || "bei "}Beginn der ${d.lesson_number}. Stunde`,
  }[d.trigger] || d.trigger;
  const days = WEEKDAYS.filter(([k]) => (d.weekdays || []).includes(k)).map(([, l]) => l).join(", ");
  const cond = (DAY_CONDITIONS.find(([k]) => k === d.day_condition) || [, ""])[1];
  return `${t} · ${days || "keine Tage"} · ${cond}`;
}

class UntisNotifyPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._state = { tab: "overview", entryId: null, data: null, edit: null, preview: null, msg: null, busy: false,
      login: { method: "qr", schools: [] } };
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._load();
  }

  set narrow(v) { this._narrow = v; }

  get entry() {
    const d = this._state.data;
    if (!d || !d.entries.length) return null;
    return d.entries.find((e) => e.entry_id === this._state.entryId) || d.entries[0];
  }

  async _ws(type, payload = {}) {
    return this._hass.callWS({ type: `untis_notify/${type}`, ...payload });
  }

  async _load(keepEdit = false) {
    try {
      const data = await this._ws("overview");
      this._state.data = data;
      if (!this._state.entryId && data.entries.length) this._state.entryId = data.entries[0].entry_id;
      if (!keepEdit) this._state.edit = null;
    } catch (err) {
      this._state.msg = { error: true, text: `Laden fehlgeschlagen: ${err.message || err}` };
    }
    this._render();
  }

  _flash(text, error = false) {
    this._state.msg = { text, error };
    this._render();
    clearTimeout(this._flashTimer);
    this._flashTimer = setTimeout(() => { this._state.msg = null; this._render(); }, 6000);
  }

  async _act(fn, okText) {
    this._state.busy = true;
    this._render();
    try {
      const res = await fn();
      if (res && res.ok === false) {
        this._flash(ERRORS[res.error] || res.error || "Fehler", true);
      } else if (okText) {
        this._flash(okText);
      }
      return res;
    } catch (err) {
      this._flash(err.message || String(err), true);
      return null;
    } finally {
      this._state.busy = false;
      this._render();
    }
  }

  // ------------------------------------------------------------------ rendering

  _render() {
    const s = this._state;
    const e = this.entry;
    const tabs = [["overview", "Übersicht"], ["schedules", "Anrufe & Nachrichten"], ["notify", "Benachrichtigungen"],
      ["account", "Untis-Konto"]];
    this.shadowRoot.innerHTML = `
      <style>${CSS}</style>
      <div class="top">
        <ha-menu-button></ha-menu-button>
        <div class="title">🎒 Untis Benachrichtigungen</div>
        ${s.data && s.data.entries.length > 1 ? `<select data-action="entry">${s.data.entries.map((x) =>
          `<option value="${x.entry_id}" ${e && x.entry_id === e.entry_id ? "selected" : ""}>${esc(x.title)}</option>`).join("")}</select>` : ""}
      </div>
      ${s.msg ? `<div class="msg ${s.msg.error ? "err" : ""}">${esc(s.msg.text)}</div>` : ""}
      ${!s.data ? `<div class="card">Lade …</div>` : !e ? this._renderEmpty() : `
        <div class="tabs">${tabs.map(([k, l]) => `<button class="tab ${s.tab === k ? "on" : ""}" data-tab="${k}">${l}</button>`).join("")}</div>
        <div class="content ${s.busy ? "busy" : ""}">${this._renderTab(e)}</div>`}
    `;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    if (menu) { menu.hass = this._hass; menu.narrow = this._narrow; }
    this._bind();
  }

  _renderEmpty() {
    return `<div class="card"><h2>Noch kein Stundenplan verbunden</h2>
      <p>Füge die Integration hinzu: <a href="/config/integrations/integration/untis_notify">Einstellungen → Geräte & Dienste → Untis Benachrichtigungen</a>.</p></div>`;
  }

  _renderTab(e) {
    switch (this._state.tab) {
      case "schedules": return this._state.edit ? this._renderEditor(e) : this._renderSchedules(e);
      case "notify": return this._renderNotify(e);
      case "account": return this._renderAccount(e);
      default: return this._renderOverview(e);
    }
  }

  _statusLine(e) {
    const st = e.status || {};
    const src = e.options.source === "untis"
      ? `Untis-Login (${e.login.method === "qr" ? "QR-Code" : "Passwort"}) · ${esc(e.login.school || "")} · ${esc(st.account || e.login.user || "")}`
      : "Vorhandene Untis-Integration";
    return `<div class="status ${st.ok === false ? "bad" : "good"}">
      ${st.ok === false ? "⚠️" : "✅"} ${src}
      ${st.error ? `<br><b>${esc(st.error)}</b>` : ""}
      <br><span class="muted">Stunden geladen: ${st.lessons ?? "–"} · zuletzt aktualisiert: ${fmtDate(st.last_refresh)}
      · WhatsApp: ${WA_STATE[e.whatsapp_state] || (e.addon ? "Add-on gefunden" : (this._state.data.helpers.whatsapp_service ? "über WhatsApp-Integration" : "nicht gefunden"))}</span>
      ${["pairing", "logged_out", "unreachable", "no_addon"].includes(e.whatsapp_state) ? `<br><b class="errtxt">⚠️ WhatsApp ist nicht verbunden – ${
        e.whatsapp_state === "unreachable" ? "das WhatsApp-Add-on läuft nicht (Einstellungen → Apps → starten)." :
        e.whatsapp_state === "no_addon" ? "kein WhatsApp-Add-on gefunden." :
        "im WhatsApp-Add-on (Seitenleiste „Untis WhatsApp“) per QR-Code neu koppeln."}</b>` : ""}
      <button class="small" data-action="refresh">↻ Aktualisieren</button></div>`;
  }

  _renderOverview(e) {
    const hw = e.homework.length ? e.homework.map((h) => `<li><b>${fmtDay(h.due)} – ${esc(h.subject)}</b><br>${esc(h.text).replace(/\n/g, "<br>")}</li>`).join("")
      : "<li class='muted'>Keine offenen Hausübungen in den nächsten 3 Tagen 🎉</li>";
    const ex = e.exams.length ? e.exams.map((x) => `<li><b>${fmtDay(x.date)} – ${esc(x.subject)}</b> ${esc(x.text)}</li>`).join("")
      : "<li class='muted'>Keine Prüfungen in den nächsten 7 Tagen</li>";
    const od = e.overdue.length ? `<h3>⚠️ Überfällig</h3><ul>${e.overdue.map((h) => `<li>${fmtDay(h.due)} – ${esc(h.subject)}: ${esc(h.text.split("\n")[0])}</li>`).join("")}</ul>` : "";
    const runs = e.schedules.length ? e.schedules.map((s) => `<li><b>${esc(s.title)}</b>: ${s.data.enabled ? fmtDate(s.next_run) : "aus"}
      ${s.last_result && s.last_result.status ? ` · zuletzt ${STATUS[s.last_result.status] || s.last_result.status}` : ""}</li>`).join("")
      : `<li class='muted'>Noch keine – unter „Anrufe & Nachrichten“ anlegen.</li>`;
    return `${this._statusLine(e)}
      <div class="grid">
        <div class="card"><h2>📝 Hausübungen</h2><ul>${hw}</ul>${od}</div>
        <div class="card"><h2>🎓 Prüfungen</h2><ul>${ex}</ul>
          <h2>📞 Nächste Anrufe & Nachrichten</h2><ul>${runs}</ul></div>
      </div>`;
  }

  _renderSchedules(e) {
    const whom = (d) => [...(d.recipients || []), ...(d.call_group_members ? [`alle in „${e.options.whatsapp_group_name || "Gruppe"}“`] : [])];
    const cards = e.schedules.map((s) => {
      const d = s.data;
      const action = (ACTIONS.find(([k]) => k === d.action) || [, ""])[1];
      const last = s.last_result || {};
      return `<div class="card sched ${d.enabled ? "" : "off"}">
        <div class="row"><h2>${esc(s.title)}</h2>
          <label class="switch"><input type="checkbox" data-action="toggle" data-id="${s.id}" ${d.enabled ? "checked" : ""}><span></span></label></div>
        <div>${action}${whom(d).length ? ` an ${esc(whom(d).join(", "))}` : ""}</div>
        <div class="muted">${esc(describeWhen(d))}</div>
        <div class="muted">Inhalt: ${esc(BLOCKS.filter(([k]) => (d.content || []).includes(k)).map(([, l]) => l).join(", ") || (d.template ? "eigener Text" : "–"))}</div>
        <div>Nächstes Mal: <b>${d.enabled ? fmtDate(s.next_run) : "deaktiviert"}</b>
          ${last.status ? ` · zuletzt: ${STATUS[last.status] || last.status} (${fmtDate(last.time)})` : ""}
          ${last.error ? `<br><span class="errtxt">${esc(last.error)}</span>` : ""}</div>
        <div class="buttons">
          <button data-action="edit" data-id="${s.id}">✏️ Bearbeiten</button>
          <button data-action="run" data-id="${s.id}">▶️ Jetzt ausführen</button>
          <button class="danger" data-action="delete" data-id="${s.id}">🗑️ Löschen</button>
        </div></div>`;
    }).join("");
    return `<div class="buttons"><button class="primary" data-action="new">＋ Neuer Anruf / neue Nachricht</button></div>
      ${cards || `<div class="card muted">Noch nichts angelegt. Beispiel: „Hausübungen am Heimweg“ – 10 Minuten nach Schulschluss anrufen.</div>`}
      <p class="muted">Jede angerufene Nummer muss im WhatsApp-Add-on unter <b>Anrufe → Erlaubte Rufnummern → Ausgehend</b> eingetragen sein.</p>`;
  }

  _renderEditor(e) {
    const ed = this._state.edit;
    const d = ed.data;
    const checks = (name, list, values) => list.map(([k, l]) =>
      `<label class="chip"><input type="checkbox" name="${name}" value="${k}" ${(values || []).includes(k) ? "checked" : ""}> ${l}</label>`).join("");
    const select = (name, list, value) => `<select name="${name}">${list.map(([k, l]) =>
      `<option value="${k}" ${k === value ? "selected" : ""}>${l}</option>`).join("")}</select>`;
    const pv = this._state.preview;
    const relative = d.trigger !== "time";
    const isGroup = String(e.options.whatsapp_to || "").endsWith("@g.us");
    return `<form class="card editor" id="editor">
      <h2>${ed.id ? "Bearbeiten" : "Neu"}: ${esc(ed.title)}</h2>
      <label>Name <input name="title" value="${esc(ed.title)}" required></label>
      <label class="inline"><input type="checkbox" name="enabled" ${d.enabled ? "checked" : ""}> Aktiv</label>
      <label>Was soll passieren ${select("action", ACTIONS, d.action)}</label>
      <label>Nummern (mit Ländervorwahl, mehrere mit Komma)
        <input name="recipients" value="${esc((d.recipients || []).join(", "))}" placeholder="+43 664 1234567"></label>
      <label class="inline ${isGroup ? "" : "dim"}"><input type="checkbox" name="call_group_members" ${d.call_group_members ? "checked" : ""} ${isGroup ? "" : "disabled"}>
        Alle Mitglieder der WhatsApp-Gruppe ${isGroup ? `„${esc(e.options.whatsapp_group_name || "")}“ ` : ""}anrufen (nacheinander)</label>
      ${isGroup ? "" : `<div class="muted">Dafür zuerst unter „Benachrichtigungen → WhatsApp“ eine eigene Gruppe erstellen.</div>`}

      <h3>🕐 Wann</h3>
      <label>Zeitpunkt ${select("trigger", TRIGGERS, d.trigger)}</label>
      <div class="cols">
        <label class="${relative ? "dim" : ""}">Uhrzeit <input type="time" name="time" value="${hhmm(d.time)}"></label>
        <label class="${relative ? "" : "dim"}">Versatz (min, negativ = vorher) <input type="number" name="offset_minutes" value="${d.offset_minutes}" min="-600" max="720"></label>
        <label class="${["lesson_end", "lesson_start"].includes(d.trigger) ? "" : "dim"}">Stunde Nr. <input type="number" name="lesson_number" value="${d.lesson_number}" min="1" max="16"></label>
      </div>
      <div class="field">Wochentage<div class="chips">${checks("weekdays", WEEKDAYS, d.weekdays)}</div></div>
      <label>Bedingung ${select("day_condition", DAY_CONDITIONS, d.day_condition)}</label>
      <div class="cols">
        <label>Uhrzeit an Tagen ohne Schule <input type="time" name="free_day_time" value="${hhmm(d.free_day_time)}"></label>
        <label>Frühestens <input type="time" name="not_before" value="${hhmm(d.not_before)}"></label>
        <label>Spätestens <input type="time" name="not_after" value="${hhmm(d.not_after)}"></label>
      </div>

      <h3>💬 Inhalt</h3>
      <div class="field">Was wird gesagt/geschickt<div class="chips">${checks("content", BLOCKS, d.content)}</div></div>
      <div class="cols">
        <label>Hausübungen der nächsten … Tage <input type="number" name="homework_days" value="${d.homework_days}" min="1" max="14"></label>
        <label>Prüfungen der nächsten … Tage <input type="number" name="exam_days" value="${d.exam_days}" min="1" max="60"></label>
        <label>Stundenplan von ${select("plan_day", [["next_school_day", "nächstem Schultag"], ["today", "heute"]], d.plan_day)}</label>
      </div>
      <label>Nur diese Fächer (Kürzel oder Name, Komma; leer = alle)
        <input name="subject_filter" value="${esc((d.subject_filter || []).join(", "))}"></label>
      <div class="cols">
        <label>Begrüßung <input name="greeting" value="${esc(d.greeting)}"></label>
        <label>Schluss-Satz <input name="closing" value="${esc(d.closing)}"></label>
      </div>
      <label class="inline"><input type="checkbox" name="skip_if_empty" ${d.skip_if_empty ? "checked" : ""}> Auslassen, wenn es nichts zu sagen gibt</label>
      <details ${d.template ? "open" : ""}><summary>Eigener Text (Vorlage, für Fortgeschrittene)</summary>
        <textarea name="template" rows="4" placeholder="{{ default }} Viel Erfolg!">${esc(d.template)}</textarea>
        <div class="muted">Variablen: default, homework (day, subject, text, spoken), exams, overdue, plan, changes, today, weekday, name</div>
      </details>

      <h3>📞 Anruf</h3>
      <div class="cols">
        <label>WhatsApp-Konto <input name="call_client" value="${esc(d.call_client)}"></label>
        <label>Max. Länge (Zeichen) <input type="number" name="max_length" value="${d.max_length}" min="100" max="1000" step="10"></label>
        <label>Wiederholen, wenn nicht abgehoben <input type="number" name="retries" value="${d.retries}" min="0" max="5"></label>
        <label>… alle (min) <input type="number" name="retry_minutes" value="${d.retry_minutes}" min="1" max="60"></label>
      </div>
      <label class="inline"><input type="checkbox" name="send_text_too" ${d.send_text_too ? "checked" : ""}> Zusätzlich als Nachricht schicken</label>
      <label class="inline"><input type="checkbox" name="fallback_message" ${d.fallback_message ? "checked" : ""}> Nachricht schicken, wenn niemand abhebt</label>

      <div class="buttons">
        <button type="button" class="primary" data-action="save">💾 Speichern</button>
        <button type="button" data-action="preview">👁️ Vorschau</button>
        <button type="button" data-action="cancel">Abbrechen</button>
      </div>
      ${pv ? `<div class="preview"><h3>So würde es klingen (${pv.length} Zeichen)</h3><p>${esc(pv.speech)}</p>
        <h3>Nachricht</h3><pre>${markup(pv.message)}</pre>
        ${pv.targets_error ? `<div class="errtxt">${esc(pv.targets_error)}</div>` : pv.targets && pv.targets.length ? `<div>📞 Würde anrufen: ${esc(pv.targets.join(", "))}</div>` : ""}
        <div class="muted">Nächste Termine: ${pv.next_runs.length ? pv.next_runs.map(fmtDate).join(" · ") : "keine in den nächsten 14 Tagen"}</div></div>` : ""}
    </form>`;
  }

  _renderNotify(e) {
    const o = e.options;
    const h = this._state.data.helpers;
    const opt = (list, value, empty = "") => `${empty !== null ? `<option value="">${empty}</option>` : ""}${list.map(([k, l]) =>
      `<option value="${esc(k)}" ${k === value ? "selected" : ""}>${esc(l)}</option>`).join("")}`;
    const days = WEEKDAYS.map(([k, l]) => `<label class="chip"><input type="checkbox" name="reminder_weekdays" value="${k}"
      ${(o.reminder_weekdays || []).includes(k) ? "checked" : ""}> ${l}</label>`).join("");
    const tpl = (key, label) => `<label>${label}<input name="${key}" value="${esc(o[key] || "")}" placeholder="leer = Standardtext"></label>`;
    return `<form class="card" id="notify">
      <h2>📨 Wohin sollen Nachrichten gehen?</h2>
      <label>Kanal <select name="channel">${opt(CHANNELS, o.channel, null)}</select></label>
      <div class="sub ${o.channel === "telegram" ? "" : "hide"}">
        <label>Telegram-Bot <select name="telegram_config_entry">${opt(h.telegram.map((t) => [t.id, t.name]), o.telegram_config_entry, "Standard")}</select></label>
        <label>Chat-ID(s) (optional, mit Komma) <input name="telegram_chat_id" value="${esc(o.telegram_chat_id || "")}"></label>
      </div>
      <div class="sub ${o.channel === "whatsapp" ? "" : "hide"}">
        ${String(o.whatsapp_to || "").endsWith("@g.us") ? `<div class="msg">👥 Nachrichten gehen in die Gruppe <b>${esc(o.whatsapp_group_name || o.whatsapp_to)}</b>.</div>` : ""}
        <label>WhatsApp-Empfänger (Nummer mit Ländervorwahl oder Gruppen-ID) <input name="whatsapp_to" value="${esc(o.whatsapp_to || "")}" placeholder="+43 664 1234567"></label>
        <label>WhatsApp-Konto <input name="whatsapp_client" value="${esc(o.whatsapp_client || "default")}"></label>
        <div class="group">
          <h3>👥 Eigene WhatsApp-Gruppe</h3>
          <p class="muted">Damit Untis-Nachrichten nicht mit anderen Meldungen (z. B. der Alarmanlage) im selben Chat landen, legt
          Home Assistant eine eigene Gruppe an und schickt ab dann alles dorthin. Die Mitglieder müssen im Add-on unter
          <b>Anrufe → Erlaubte Rufnummern → Ausgehend</b> freigegeben sein.</p>
          <div class="cols">
            <label>Gruppenname <input name="group_name" value="${esc(this._state.groupName || `🎒 Untis – ${e.title}`)}" maxlength="100"></label>
            <label>Mitglieder (Nummern mit Ländervorwahl, Komma) <input name="group_members" placeholder="+43 664 1234567"></label>
          </div>
          <label class="inline"><input type="checkbox" name="group_announce" checked> Nur Home Assistant darf in die Gruppe schreiben</label>
          <div class="buttons"><button type="button" data-action="create-group">👥 Gruppe erstellen</button></div>
        </div>
      </div>
      <div class="sub ${o.channel === "notify" ? "" : "hide"}">
        <label>Notify-Dienst <select name="notify_target">${opt(h.notify.map((n) => [n, n]), o.notify_target, "bitte wählen")}</select></label>
      </div>
      <div class="buttons"><button type="button" data-action="test-message">✉️ Testnachricht senden</button></div>
      <label>Warnung, wenn WhatsApp nicht verbunden ist, an <select name="alert_target">${opt(h.notify.map((n) => [n, n]), o.alert_target, "keine Warnung")}</select></label>
      <div class="muted">Am besten die Home-Assistant-App am Handy (notify.mobile_app_…) – über WhatsApp selbst ginge die Warnung ja nicht.</div>

      <h2>🔔 Erinnerungen an Stunden</h2>
      <div class="cols">
        <label class="inline"><input type="checkbox" name="notify_before_start" ${o.notify_before_start ? "checked" : ""}> Vor Stundenbeginn</label>
        <label>Minuten vorher <input type="number" name="minutes_before_start" value="${o.minutes_before_start}" min="1" max="60"></label>
      </div>
      <label class="inline"><input type="checkbox" name="only_first_lesson" ${o.only_first_lesson ? "checked" : ""}> … nur vor der ersten Stunde des Tages</label>
      <label class="inline"><input type="checkbox" name="only_room_change" ${o.only_room_change ? "checked" : ""}> … nur wenn sich der Raum ändert</label>
      <label class="inline"><input type="checkbox" name="notify_half_time" ${o.notify_half_time ? "checked" : ""}> Halbzeit der Stunde</label>
      <div class="cols">
        <label class="inline"><input type="checkbox" name="notify_before_end" ${o.notify_before_end ? "checked" : ""}> Vor Stundenende (mit nächster Stunde)</label>
        <label>Minuten vorher <input type="number" name="minutes_before_end" value="${o.minutes_before_end}" min="1" max="60"></label>
      </div>
      <label class="inline"><input type="checkbox" name="only_last_lesson" ${o.only_last_lesson ? "checked" : ""}> … nur vor Ende der letzten Stunde</label>
      <div class="field">An diesen Tagen<div class="chips">${days}</div></div>
      <div class="cols">
        <label>Nur ab <input type="time" name="active_from" value="${hhmm(o.active_from)}"></label>
        <label>Nur bis <input type="time" name="active_to" value="${hhmm(o.active_to)}"></label>
      </div>
      <label>Fächer ignorieren (Kürzel oder Name, Komma) <input name="ignore_subjects" value="${esc((o.ignore_subjects || []).join(", "))}"></label>
      <details><summary>Eigene Texte für Erinnerungen</summary>
        <div class="muted">Variablen: subject, room, teacher, start, end, minutes, minutes_left, lessons_after, school_end, next_subject, next_start, room_changed, is_first, is_last</div>
        ${tpl("template_start_title", "„Stunde beginnt“ – Titel")}${tpl("template_start_message", "„Stunde beginnt“ – Text")}
        ${tpl("template_half_title", "„Halbzeit“ – Titel")}${tpl("template_half_message", "„Halbzeit“ – Text")}
        ${tpl("template_end_title", "„Stunde endet“ – Titel")}${tpl("template_end_message", "„Stunde endet“ – Text")}
      </details>

      <h2>⚠️ Stundenplan-Änderungen</h2>
      <label class="inline"><input type="checkbox" name="notify_changes" ${o.notify_changes ? "checked" : ""}> Änderungen melden</label>
      <div class="cols">
        <label>für die nächsten … Tage <input type="number" name="changes_days" value="${o.changes_days}" min="1" max="14"></label>
        <label>Ruhezeit von <input type="time" name="changes_quiet_from" value="${hhmm(o.changes_quiet_from)}"></label>
        <label>bis <input type="time" name="changes_quiet_to" value="${hhmm(o.changes_quiet_to)}"></label>
      </div>
      <div class="buttons"><button type="button" class="primary" data-action="save-options">💾 Speichern</button></div>
    </form>`;
  }

  _renderAccount(e) {
    const l = this._state.login;
    const h = this._state.data.helpers;
    const o = e.options;
    const ent = (list, value) => `<option value="">–</option>${list.map((c) =>
      `<option value="${esc(c.id)}" ${c.id === value ? "selected" : ""}>${esc(c.name)} (${esc(c.id)})</option>`).join("")}`;
    return `${this._statusLine(e)}
      <div class="card">
        <h2>🔑 Bei Untis anmelden</h2>
        <div class="tabs small">
          ${[["qr", "QR-Code (empfohlen)"], ["password", "Benutzer & Passwort"], ["entities", "Vorhandene Integration"]].map(([k, t]) =>
            `<button class="tab ${l.method === k ? "on" : ""}" data-login="${k}">${t}</button>`).join("")}
        </div>
        ${l.method === "qr" ? `<form id="login">
          <p>WebUntis im Browser öffnen → oben rechts <b>Profil</b> → <b>Freigaben</b> → bei „Zugriff über Untis Mobile“ auf <b>Anzeigen</b>.
          Den QR-Code mit dem Handy scannen und den Text (<code>untis://…</code>) hier einfügen – <b>oder</b> die vier Werte darunter abtippen.</p>
          <label>Text aus dem QR-Code <input name="qr_code" placeholder="untis://setschool?url=…"></label>
          <details><summary>Werte von Hand eingeben</summary><div class="cols">
            <label>Server <input name="server" placeholder="nessa.webuntis.com" value="${esc(e.login.server || "")}"></label>
            <label>Schule <input name="school" value="${esc(e.login.school || "")}"></label>
            <label>Benutzer <input name="user" value="${esc(e.login.user || "")}"></label>
            <label>Schlüssel <input name="key" type="password"></label></div></details>
        </form>` : ""}
        ${l.method === "password" ? `<form id="login">
          <div class="cols"><label>Schule suchen <input name="query" placeholder="z. B. HTL Rennweg Wien"></label>
          <div class="buttons"><button type="button" data-action="search">🔎 Suchen</button></div></div>
          ${l.schools.length ? `<label>Schule <select name="school_pick">${l.schools.map((s, i) =>
            `<option value="${i}">${esc(s.name)} – ${esc(s.address)}</option>`).join("")}</select></label>` : ""}
          <div class="cols">
            <label>Server <input name="server" value="${esc(l.server || e.login.server || "")}"></label>
            <label>Schule (Login-Name) <input name="school" value="${esc(l.school || e.login.school || "")}"></label>
            <label>Benutzer <input name="user" value="${esc(e.login.method === "password" ? e.login.user : "")}"></label>
            <label>Passwort <input name="password" type="password"></label></div>
        </form>` : ""}
        ${l.method === "entities" ? `<form id="login">
          <p>Daten aus einer anderen WebUntis-Integration in Home Assistant lesen (z. B. „WebUntis (QR-Login)“ oder „Untis“).</p>
          <label>Stundenplan-Kalender <select name="timetable_calendar">${ent(h.calendars, o.timetable_calendar)}</select></label>
          <label>Hausübungen <select name="homework_entity">${ent([...h.homework_sensors, ...h.calendars], o.homework_entity)}</select></label>
          <label>Prüfungen <select name="exam_calendar">${ent(h.calendars, o.exam_calendar)}</select></label>
        </form>` : ""}
        <div class="buttons">
          ${l.method !== "entities" ? `<button type="button" data-action="login-test">🧪 Testen</button>` : ""}
          <button type="button" class="primary" data-action="login-save">💾 Speichern</button>
        </div>
        ${l.result ? `<div class="msg ${l.result.ok ? "" : "err"}">${l.result.ok ? `✅ Angemeldet als ${esc(l.result.name)}` : esc(ERRORS[l.result.error] || l.result.error)}</div>` : ""}
        <p class="muted">Zugangsdaten werden nur in Home Assistant gespeichert (wie bei jeder Integration).</p>
      </div>`;
  }

  // ------------------------------------------------------------------ events

  _bind() {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
      this._state.tab = b.dataset.tab; this._state.edit = null; this._state.preview = null; this._render();
    }));
    root.querySelectorAll("[data-login]").forEach((b) => b.addEventListener("click", () => {
      this._state.login = { ...this._state.login, method: b.dataset.login, result: null }; this._render();
    }));
    root.querySelectorAll("[data-action]").forEach((el) => {
      const ev = el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "click";
      el.addEventListener(ev, (event) => this._onAction(el.dataset.action, el, event));
    });
    const channel = root.querySelector("#notify select[name=channel]");
    if (channel) channel.addEventListener("change", () => {
      this.entry.options.channel = channel.value;
      Object.assign(this.entry.options, this._formData(root.querySelector("#notify")));
      this._render();
    });
    const pick = root.querySelector("select[name=school_pick]");
    if (pick) {
      const apply = () => { const s = this._state.login.schools[Number(pick.value)]; this._state.login.server = s.server; this._state.login.school = s.school;
        root.querySelector("#login input[name=server]").value = s.server; root.querySelector("#login input[name=school]").value = s.school; };
      pick.addEventListener("change", apply);
      apply();
    }
    const trig = root.querySelector("#editor select[name=trigger]");
    if (trig) trig.addEventListener("change", () => { this._readEditor(); this._render(); });
  }

  _formData(form) {
    const out = {};
    if (!form) return out;
    const multi = new Set(["weekdays", "content", "reminder_weekdays"]);
    const lists = new Set(["recipients", "subject_filter", "ignore_subjects"]);
    form.querySelectorAll("input, select, textarea").forEach((el) => {
      if (!el.name) return;
      if (el.type === "checkbox") {
        if (multi.has(el.name)) { (out[el.name] = out[el.name] || []); if (el.checked) out[el.name].push(el.value); }
        else out[el.name] = el.checked;
      } else if (el.type === "number") {
        out[el.name] = el.value === "" ? null : Number(el.value);
      } else if (el.type === "time") {
        out[el.name] = el.value ? `${el.value}:00` : "";
      } else if (lists.has(el.name)) {
        out[el.name] = el.value.split(",").map((x) => x.trim()).filter(Boolean);
      } else {
        out[el.name] = el.value;
      }
    });
    multi.forEach((k) => { if (form.querySelector(`input[name=${k}]`) && !out[k]) out[k] = []; });
    return out;
  }

  _readEditor() {
    const form = this.shadowRoot.querySelector("#editor");
    if (!form) return;
    const data = this._formData(form);
    this._state.edit.title = data.title;
    delete data.title;
    this._state.edit.data = { ...this._state.edit.data, ...data };
  }

  async _onAction(action, el, event) {
    const e = this.entry;
    const s = this._state;
    switch (action) {
      case "entry": s.entryId = el.value; s.edit = null; this._render(); break;
      case "refresh": await this._act(() => this._ws("refresh", { entry_id: e.entry_id }), "Aktualisiert"); await this._load(true); break;
      case "new": {
        const tpl = { enabled: true, action: "call", recipients: [], call_client: "default", trigger: "school_end", time: "15:30:00",
          offset_minutes: 10, lesson_number: 1, weekdays: ["mon", "tue", "wed", "thu", "fri"], day_condition: "school_day",
          content: ["homework", "exams", "overdue"], plan_day: "next_school_day", homework_days: 3, exam_days: 7,
          greeting: "Hallo, hier ist dein Stundenplan.", closing: "", template: "", skip_if_empty: false, subject_filter: [],
          max_length: 1000, retries: 2, retry_minutes: 5, send_text_too: true, fallback_message: true, call_group_members: false };
        s.edit = { id: null, title: "Hausübungen am Heimweg", data: tpl }; s.preview = null; this._render(); break;
      }
      case "edit": {
        const sc = e.schedules.find((x) => x.id === el.dataset.id);
        s.edit = { id: sc.id, title: sc.title, data: JSON.parse(JSON.stringify(sc.data)) }; s.preview = null; this._render(); break;
      }
      case "cancel": s.edit = null; s.preview = null; this._render(); break;
      case "preview": {
        this._readEditor();
        const res = await this._act(() => this._ws("schedule/preview", { entry_id: e.entry_id, title: s.edit.title, data: s.edit.data }));
        if (res) { s.preview = res; this._render(); }
        break;
      }
      case "save": {
        this._readEditor();
        const res = await this._act(() => this._ws("schedule/save", { entry_id: e.entry_id, title: s.edit.title, data: s.edit.data,
          ...(s.edit.id ? { subentry_id: s.edit.id } : {}) }), "Gespeichert");
        if (res && res.ok) { s.preview = null; setTimeout(() => this._load(), 800); }
        break;
      }
      case "toggle": {
        const sc = e.schedules.find((x) => x.id === el.dataset.id);
        await this._act(() => this._ws("schedule/save", { entry_id: e.entry_id, subentry_id: sc.id, title: sc.title,
          data: { ...sc.data, enabled: el.checked } }), el.checked ? "Aktiviert" : "Deaktiviert");
        setTimeout(() => this._load(), 800); break;
      }
      case "run": await this._act(() => this._ws("schedule/run", { entry_id: e.entry_id, subentry_id: el.dataset.id }),
        "Gestartet – Ergebnis erscheint gleich hier"); setTimeout(() => this._load(), 4000); break;
      case "delete": {
        const sc = e.schedules.find((x) => x.id === el.dataset.id);
        if (!window.confirm(`„${sc.title}“ wirklich löschen?`)) return;
        await this._act(() => this._ws("schedule/delete", { entry_id: e.entry_id, subentry_id: sc.id }), "Gelöscht");
        setTimeout(() => this._load(), 800); break;
      }
      case "save-options": {
        const opts = { ...e.options, ...this._formData(this.shadowRoot.querySelector("#notify")) };
        const res = await this._act(() => this._ws("options/save", { entry_id: e.entry_id, options: opts }), "Gespeichert");
        if (res) setTimeout(() => this._load(), 1000);
        break;
      }
      case "create-group": {
        const form = this.shadowRoot.querySelector("#notify");
        const name = form.querySelector("input[name=group_name]").value.trim();
        const members = form.querySelector("input[name=group_members]").value.split(",").map((x) => x.trim()).filter(Boolean);
        const announce = form.querySelector("input[name=group_announce]").checked;
        if (!name || !members.length) { this._flash("Bitte Gruppenname und mindestens eine Nummer angeben", true); return; }
        this._state.groupName = name;
        const res = await this._act(() => this._ws("whatsapp/create_group", { entry_id: e.entry_id, name, members, announce }));
        if (res && res.ok) {
          this._flash(res.invited && res.invited.length
            ? "Gruppe erstellt. Nicht alle konnten direkt hinzugefügt werden – sie haben eine Einladung per WhatsApp bekommen."
            : "Gruppe erstellt – ab jetzt landen alle Untis-Nachrichten dort.");
          setTimeout(() => this._load(), 1500);
        } else if (res && res.message && !ERRORS[res.error]) {
          this._flash(res.message, true);
        }
        break;
      }
      case "test-message": await this._act(() => this._ws("test_message", { entry_id: e.entry_id }), "Testnachricht gesendet"); break;
      case "search": {
        const q = this.shadowRoot.querySelector("#login input[name=query]").value;
        const res = await this._act(() => this._ws("schools", { query: q }));
        if (res) { s.login = { ...s.login, schools: res.schools || [] }; if (!res.schools.length) this._flash("Keine Schule gefunden", true); this._render(); }
        break;
      }
      case "login-test": case "login-save": {
        const f = this._formData(this.shadowRoot.querySelector("#login"));
        delete f.query; delete f.school_pick;
        if (s.login.method === "entities") {
          if (!f.timetable_calendar) { this._flash("Bitte einen Stundenplan-Kalender wählen", true); return; }
          const payload = { entry_id: e.entry_id, timetable_calendar: f.timetable_calendar };
          if (f.homework_entity) payload.homework_entity = f.homework_entity;
          if (f.exam_calendar) payload.exam_calendar = f.exam_calendar;
          await this._act(() => this._ws("login/use_entities", payload), "Gespeichert");
          setTimeout(() => this._load(), 2500); return;
        }
        Object.keys(f).forEach((k) => { if (!f[k]) delete f[k]; });
        const type = action === "login-test" ? "login/test" : "login/save";
        const res = await this._act(() => this._ws(type, action === "login-save" ? { entry_id: e.entry_id, ...f } : f),
          action === "login-save" ? "Gespeichert – wird neu geladen" : null);
        if (res) { s.login = { ...s.login, result: res }; this._render(); }
        if (res && res.ok && action === "login-save") setTimeout(() => this._load(), 3000);
        break;
      }
      default: break;
    }
  }
}

const CSS = `
  :host { display: block; min-height: 100vh; background: var(--primary-background-color); color: var(--primary-text-color);
    font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); font-size: 14px; }
  .top { display: flex; align-items: center; gap: 12px; height: 56px; padding: 0 12px; background: var(--app-header-background-color, var(--primary-color));
    color: var(--app-header-text-color, #fff); }
  .top .title { font-size: 20px; flex: 1; }
  .top select { max-width: 220px; }
  .tabs { display: flex; gap: 4px; padding: 8px 16px 0; flex-wrap: wrap; }
  .tabs.small { padding: 0 0 12px; }
  .tab { border: none; background: transparent; padding: 10px 14px; border-bottom: 3px solid transparent; color: var(--secondary-text-color); cursor: pointer; font-size: 14px; }
  .tab.on { color: var(--primary-color); border-bottom-color: var(--primary-color); font-weight: 500; }
  .content { padding: 16px; max-width: 1100px; }
  .content.busy { opacity: .6; pointer-events: none; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }
  .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px); padding: 16px;
    box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.15)); margin-bottom: 16px; }
  .card.off { opacity: .6; }
  h2 { font-size: 17px; margin: 4px 0 10px; font-weight: 500; }
  h3 { font-size: 15px; margin: 18px 0 6px; font-weight: 500; }
  ul { padding-left: 18px; margin: 0; } li { margin-bottom: 8px; }
  .muted { color: var(--secondary-text-color); font-size: 13px; }
  .errtxt { color: var(--error-color, #db4437); }
  .status { padding: 12px 16px; border-radius: 12px; margin-bottom: 16px; background: var(--card-background-color); border-left: 4px solid var(--success-color, #43a047); }
  .status.bad { border-left-color: var(--error-color, #db4437); }
  .status .small { float: right; margin-top: -4px; }
  .msg { margin: 12px 16px 0; padding: 10px 14px; border-radius: 8px; background: rgba(67,160,71,.15); }
  .msg.err { background: rgba(219,68,55,.15); }
  .card .msg { margin: 12px 0 0; }
  .row { display: flex; justify-content: space-between; align-items: center; }
  .sched > div { margin-bottom: 4px; }
  label { display: block; margin: 8px 0; font-size: 13px; color: var(--secondary-text-color); }
  label.inline { display: flex; align-items: center; gap: 8px; color: var(--primary-text-color); font-size: 14px; }
  label.dim { opacity: .45; }
  input, select, textarea { display: block; width: 100%; box-sizing: border-box; margin-top: 4px; padding: 8px 10px; font-size: 14px;
    border: 1px solid var(--divider-color); border-radius: 6px; background: var(--secondary-background-color, var(--card-background-color));
    color: var(--primary-text-color); font-family: inherit; }
  input[type=checkbox] { display: inline-block; width: 18px; height: 18px; margin: 0; accent-color: var(--primary-color); }
  .cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 0 12px; align-items: end; }
  .field { margin: 8px 0; font-size: 13px; color: var(--secondary-text-color); }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .chip { display: inline-flex; align-items: center; gap: 6px; margin: 0; padding: 6px 10px; border: 1px solid var(--divider-color);
    border-radius: 16px; color: var(--primary-text-color); font-size: 13px; cursor: pointer; }
  .buttons { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
  button { padding: 8px 14px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color);
    color: var(--primary-text-color); cursor: pointer; font-size: 14px; }
  button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  button.danger { color: var(--error-color, #db4437); }
  button.small { padding: 4px 10px; font-size: 12px; }
  .sub.hide { display: none; }
  .group { margin-top: 12px; padding: 4px 12px 12px; border: 1px dashed var(--divider-color); border-radius: 8px; }
  details { margin: 10px 0; } summary { cursor: pointer; color: var(--primary-color); }
  .preview { margin-top: 16px; padding: 12px; border-radius: 8px; background: var(--secondary-background-color, rgba(0,0,0,.04)); }
  .preview p { font-size: 15px; line-height: 1.5; }
  pre { white-space: pre-wrap; font-family: inherit; margin: 0; }
  code { font-size: 12px; }
  .switch { position: relative; width: 40px; height: 22px; display: inline-block; margin: 0; }
  .switch input { opacity: 0; width: 0; height: 0; }
  .switch span { position: absolute; inset: 0; background: var(--divider-color); border-radius: 22px; transition: .2s; cursor: pointer; }
  .switch span:before { content: ""; position: absolute; width: 16px; height: 16px; left: 3px; top: 3px; background: #fff; border-radius: 50%; transition: .2s; }
  .switch input:checked + span { background: var(--primary-color); }
  .switch input:checked + span:before { transform: translateX(18px); }
  a { color: var(--primary-color); }
`;

customElements.define("untis-notify-panel", UntisNotifyPanel);
