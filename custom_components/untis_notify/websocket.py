"""WebSocket API for the side panel (all settings in one place)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .addon import AddonError
from .config_flow import INT_KEYS, async_test_login, login_from_qr_form, validate_schedule
from .const import (
    CONF_SOURCE,
    CONF_UNTIS,
    DEFAULTS,
    DOMAIN,
    SCHEDULE_DEFAULTS,
    SNAPSHOT_DAYS,
    SOURCE_ENTITIES,
    SOURCE_UNTIS,
    SUBENTRY_SCHEDULE,
)
from .schedule import Schedule
from .manager import normalize_target
from .untis_api import UntisError, async_search_schools

# Settings the panel may change in entry.options (everything except the login).
OPTION_KEYS = set(DEFAULTS) | {
    "timetable_calendar", "homework_entity", "exam_calendar", "telegram_config_entry", "telegram_chat_id",
    "whatsapp_client", "whatsapp_to", "notify_target", "active_from", "active_to", "changes_quiet_from",
    "changes_quiet_to", "template_start_title", "template_start_message", "template_half_title",
    "template_half_message", "template_end_title", "template_end_message", "whatsapp_group_name", "alert_target",
}
SCHEDULE_KEYS = set(SCHEDULE_DEFAULTS) | {"free_day_time", "not_before", "not_after"}


def _entry(hass: HomeAssistant, entry_id: str) -> ConfigEntry:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise vol.Invalid("unknown entry")
    return entry


def _clean(data: dict[str, Any], allowed: set[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key not in allowed:
            continue
        if key in INT_KEYS and value not in (None, ""):
            value = int(value)
        if value in ("", None) or value == []:
            continue  # empty = not set
        out[key] = value
    return out


def _schedule_json(entry: ConfigEntry, sub: ConfigSubentry) -> dict[str, Any]:
    manager = entry.runtime_data if entry.state is ConfigEntryState.LOADED else None
    sched = manager.schedules.get(sub.subentry_id) if manager else None
    return {
        "id": sub.subentry_id, "title": sub.title, "data": {**SCHEDULE_DEFAULTS, **sub.data},
        "next_run": sched.next_run.isoformat() if sched and sched.next_run else None,
        "last_result": {k: v for k, v in (sched.last_result if sched else {}).items() if k != "calls"} | (
            {"answered": [c.get("answered") for c in sched.last_result.get("calls", [])]} if sched else {}),
        "running": bool(sched and sched.running),
    }


def _entry_json(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    loaded = entry.state is ConfigEntryState.LOADED
    manager = entry.runtime_data if loaded else None
    login = entry.data.get(CONF_UNTIS) or {}
    overview = manager.overview if manager else None
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "state": entry.state.value,
        "options": {**DEFAULTS, **entry.options},
        "login": {"method": "qr" if login.get("key") else ("password" if login else None),
                  "server": login.get("server"), "school": login.get("school"), "user": login.get("user")},
        "status": manager.status if manager else {"ok": False, "error": f"Eintrag nicht geladen ({entry.state.value})"},
        "addon": bool(manager and manager.addon),
        "whatsapp_state": manager.whatsapp_state if manager else None,
        "schedules": [_schedule_json(entry, s) for s in entry.subentries.values() if s.subentry_type == SUBENTRY_SCHEDULE],
        "homework": [{"due": h.due.isoformat(), "subject": overview.name(h.subject), "text": h.text}
                     for h in overview.homework] if overview else [],
        "overdue": [{"due": h.due.isoformat(), "subject": overview.name(h.subject), "text": h.text}
                    for h in overview.overdue] if overview else [],
        "exams": [{"date": e.day.isoformat(), "subject": overview.name(e.subject), "text": e.text}
                  for e in overview.exams] if overview else [],
    }


def _helpers(hass: HomeAssistant) -> dict[str, Any]:
    states = hass.states.async_all()
    notify = sorted({s.entity_id for s in states if s.domain == "notify"} |
                    {f"notify.{name}" for name in hass.services.async_services().get("notify", {})
                     if name not in ("send_message", "persistent_notification")})
    return {
        "calendars": [{"id": s.entity_id, "name": s.name} for s in states if s.domain == "calendar"],
        "homework_sensors": [{"id": s.entity_id, "name": s.name} for s in states
                             if s.domain == "sensor" and "homeworks" in s.attributes],
        "notify": notify,
        "telegram": [{"id": e.entry_id, "name": e.title} for e in hass.config_entries.async_entries("telegram_bot")],
        "whatsapp_service": hass.services.has_service("whatsapp", "make_call"),
    }


@callback
def async_register(hass: HomeAssistant) -> None:
    for handler in (ws_overview, ws_options_save, ws_login_test, ws_login_save, ws_use_entities, ws_schools,
                    ws_schedule_save, ws_schedule_delete, ws_schedule_run, ws_schedule_preview, ws_test_message,
                    ws_refresh, ws_create_group):
        websocket_api.async_register_command(hass, handler)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/overview"})
@callback
def ws_overview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    entries = [_entry_json(hass, e) for e in hass.config_entries.async_entries(DOMAIN)]
    connection.send_result(msg["id"], {"entries": entries, "helpers": _helpers(hass)})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/options/save", vol.Required("entry_id"): str,
                                  vol.Required("options"): dict})
@websocket_api.async_response
async def ws_options_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    entry = _entry(hass, msg["entry_id"])
    keep = {k: v for k, v in entry.options.items() if k in (CONF_SOURCE,)}
    options = {**keep, **_clean(msg["options"], OPTION_KEYS - {CONF_SOURCE})}
    hass.config_entries.async_update_entry(entry, options=options)
    connection.send_result(msg["id"], {"ok": True})


LOGIN_SCHEMA = {
    vol.Optional("qr_code"): str, vol.Optional("server"): str, vol.Optional("school"): str,
    vol.Optional("user"): str, vol.Optional("password"): str, vol.Optional("key"): str,
}


def _login_data(msg: dict) -> dict[str, str]:
    if msg.get("qr_code") or msg.get("key"):
        return login_from_qr_form(msg)
    return {k: str(msg.get(k) or "").strip() for k in ("server", "school", "user")} | {
        "password": str(msg.get("password") or ""), "key": ""}


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/login/test", **LOGIN_SCHEMA})
@websocket_api.async_response
async def ws_login_test(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    try:
        login, summary = await async_test_login(hass, _login_data(msg))
    except ValueError as err:
        connection.send_result(msg["id"], {"ok": False, "error": str(err)})
        return
    connection.send_result(msg["id"], {"ok": True, "name": summary.get("name"), "school": login.school})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/login/save", vol.Required("entry_id"): str,
                                  **LOGIN_SCHEMA})
@websocket_api.async_response
async def ws_login_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    entry = _entry(hass, msg["entry_id"])
    try:
        login, summary = await async_test_login(hass, _login_data(msg))
    except ValueError as err:
        connection.send_result(msg["id"], {"ok": False, "error": str(err)})
        return
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_UNTIS: login.as_dict()},
                                           options={**entry.options, CONF_SOURCE: SOURCE_UNTIS})
    hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
    connection.send_result(msg["id"], {"ok": True, "name": summary.get("name")})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/login/use_entities", vol.Required("entry_id"): str,
                                  vol.Required("timetable_calendar"): str, vol.Optional("homework_entity"): str,
                                  vol.Optional("exam_calendar"): str})
@websocket_api.async_response
async def ws_use_entities(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    entry = _entry(hass, msg["entry_id"])
    options = {k: v for k, v in entry.options.items() if k not in ("timetable_calendar", "homework_entity", "exam_calendar")}
    options.update({k: msg[k] for k in ("timetable_calendar", "homework_entity", "exam_calendar") if msg.get(k)})
    options[CONF_SOURCE] = SOURCE_ENTITIES
    data = {k: v for k, v in entry.data.items() if k != CONF_UNTIS}
    hass.config_entries.async_update_entry(entry, data=data, options=options)
    hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/schools", vol.Required("query"): str})
@websocket_api.async_response
async def ws_schools(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    try:
        schools = await async_search_schools(async_get_clientsession(hass), msg["query"])
    except UntisError as err:
        connection.send_result(msg["id"], {"ok": False, "error": str(err), "schools": []})
        return
    connection.send_result(msg["id"], {"ok": True, "schools": schools[:50]})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/schedule/save", vol.Required("entry_id"): str,
                                  vol.Optional("subentry_id"): str, vol.Required("title"): str,
                                  vol.Required("data"): dict})
@websocket_api.async_response
async def ws_schedule_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    entry = _entry(hass, msg["entry_id"])
    data = {**SCHEDULE_DEFAULTS, **_clean(msg["data"], SCHEDULE_KEYS)}
    for key in ("enabled", "skip_if_empty", "send_text_too", "fallback_message", "call_group_members"):
        if key in msg["data"]:
            data[key] = bool(msg["data"][key])
    for key in ("recipients", "content", "weekdays", "subject_filter"):
        if key in msg["data"]:
            data[key] = [str(x).strip() for x in msg["data"][key] or [] if str(x).strip()]
    if errors := validate_schedule(data):
        connection.send_result(msg["id"], {"ok": False, "error": errors["base"]})
        return
    title = msg["title"].strip() or "Ablauf"
    if sub_id := msg.get("subentry_id"):
        sub = entry.subentries.get(sub_id)
        if sub is None:
            connection.send_error(msg["id"], "not_found", "Ablauf nicht gefunden")
            return
        hass.config_entries.async_update_subentry(entry, sub, title=title, data=data)
    else:
        sub = ConfigSubentry(data=data, subentry_type=SUBENTRY_SCHEDULE, title=title, unique_id=None)
        hass.config_entries.async_add_subentry(entry, sub)
        sub_id = sub.subentry_id
    connection.send_result(msg["id"], {"ok": True, "subentry_id": sub_id})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/schedule/delete", vol.Required("entry_id"): str,
                                  vol.Required("subentry_id"): str})
@callback
def ws_schedule_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    entry = _entry(hass, msg["entry_id"])
    hass.config_entries.async_remove_subentry(entry, msg["subentry_id"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/schedule/run", vol.Required("entry_id"): str,
                                  vol.Required("subentry_id"): str})
@callback
def ws_schedule_run(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    entry = _entry(hass, msg["entry_id"])
    sched = entry.runtime_data.schedules.get(msg["subentry_id"])
    if sched is None:
        connection.send_error(msg["id"], "not_found", "Ablauf nicht gefunden (Eintrag neu geladen?)")
        return
    sched.start()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/schedule/preview", vol.Required("entry_id"): str,
                                  vol.Optional("title", default="Vorschau"): str, vol.Required("data"): dict})
@websocket_api.async_response
async def ws_schedule_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """What would this schedule say, and when would it run next? (nothing is saved)"""
    entry = _entry(hass, msg["entry_id"])
    manager = entry.runtime_data
    data = {**SCHEDULE_DEFAULTS, **_clean(msg["data"], SCHEDULE_KEYS)}
    for key in ("content", "weekdays", "subject_filter"):
        if key in msg["data"]:
            data[key] = list(msg["data"][key] or [])
    fake = SimpleNamespace(subentry_id="preview", title=msg["title"], data=data)
    sched = Schedule(manager, fake)  # type: ignore[arg-type]
    _, speech, message = await sched.async_build()
    targets, targets_error = [], None
    if data.get("action") in ("call", "both"):
        try:
            targets = await sched.async_targets()
        except Exception as err:  # noqa: BLE001
            targets_error = str(err)
    now = dt_util.now()
    next_runs = []
    for offset in range(SNAPSHOT_DAYS):
        cand = sched.candidate(now.date() + timedelta(days=offset))
        if cand and cand > now:
            next_runs.append(cand.isoformat())
        if len(next_runs) >= 3:
            break
    connection.send_result(msg["id"], {"speech": speech, "message": message, "length": len(speech),
                                       "next_runs": next_runs, "targets": [_pretty(t) for t in targets],
                                       "targets_error": targets_error})


def _pretty(target: str) -> str:
    if target.endswith("@s.whatsapp.net"):
        return "+" + target.split("@")[0]
    if target.endswith("@lid"):
        return "Gruppenmitglied (Nummer verborgen)"
    return target


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/test_message", vol.Required("entry_id"): str})
@websocket_api.async_response
async def ws_test_message(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    manager = _entry(hass, msg["entry_id"]).runtime_data
    ok = await manager.async_send("✅ Untis Benachrichtigungen", "Testnachricht – der Kanal funktioniert.")
    connection.send_result(msg["id"], {"ok": ok})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/refresh", vol.Required("entry_id"): str})
@websocket_api.async_response
async def ws_refresh(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    manager = _entry(hass, msg["entry_id"]).runtime_data
    await manager.async_refresh()
    connection.send_result(msg["id"], {"ok": True, "status": manager.status})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "untis_notify/whatsapp/create_group", vol.Required("entry_id"): str,
                                  vol.Required("name"): str, vol.Required("members"): [str],
                                  vol.Optional("announce", default=True): bool})
@websocket_api.async_response
async def ws_create_group(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """Create a WhatsApp group (via the add-on) and send all messages of this entry there."""
    entry = _entry(hass, msg["entry_id"])
    manager = entry.runtime_data
    addon = await manager._async_addon()  # noqa: SLF001
    if addon is None:
        connection.send_result(msg["id"], {"ok": False, "error": "addon_missing"})
        return
    try:
        members = [normalize_target(m) for m in msg["members"] if m.strip()]
    except Exception:  # noqa: BLE001
        connection.send_result(msg["id"], {"ok": False, "error": "invalid_number"})
        return
    if not members:
        connection.send_result(msg["id"], {"ok": False, "error": "invalid_number"})
        return
    client_id = entry.options.get("whatsapp_client") or "default"
    try:
        result = await addon.async_create_group(
            client_id, msg["name"].strip()[:100], members,
            "Benachrichtigungen von Home Assistant – Untis Benachrichtigungen", msg["announce"])
    except AddonError as err:
        connection.send_result(msg["id"], {"ok": False, "error": err.code or "group_failed", "message": str(err)})
        return
    try:
        await addon.async_send_text(client_id, result["jid"],
                                    f"✅ Hier kommen ab jetzt die Untis-Nachrichten für {entry.title}.")
    except AddonError:
        pass  # the group works anyway
    options = {**entry.options, "channel": "whatsapp", "whatsapp_to": result["jid"],
               "whatsapp_group_name": result.get("subject") or msg["name"], "whatsapp_client": client_id}
    hass.config_entries.async_update_entry(entry, options=options)
    connection.send_result(msg["id"], {"ok": True, "jid": result["jid"], "invited": result.get("invited", [])})
