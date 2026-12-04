"""Runtime core: timetable polling, lesson reminders, change detection, sending and calling."""

from __future__ import annotations

import asyncio
import aiohttp
from datetime import date, datetime, time, timedelta
import html
import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_point_in_time, async_track_time_change, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from . import texts
from .addon import AddonApi, AddonError, async_find_addon
from .untis_api import UntisClient, UntisError, UntisLogin
from .const import (
    CALL_END_EVENT,
    CALL_END_TIMEOUT,
    CHANNEL_NONE,
    CHANNEL_NOTIFY,
    CHANNEL_TELEGRAM,
    CHANNEL_WHATSAPP,
    CONF_ACTIVE_FROM,
    CONF_ALERT_TARGET,
    CONF_ACTIVE_TO,
    CONF_BEFORE_END,
    CONF_BEFORE_END_MIN,
    CONF_BEFORE_START,
    CONF_BEFORE_START_MIN,
    CONF_CHANGES,
    CONF_CHANGES_DAYS,
    CONF_CHANGES_SILENT_FROM,
    CONF_CHANGES_SILENT_TO,
    CONF_CHANNEL,
    CONF_EXAMS,
    CONF_HALF_TIME,
    CONF_HOMEWORK,
    CONF_IGNORE_SUBJECTS,
    CONF_NOTIFY_TARGET,
    CONF_ONLY_FIRST,
    CONF_SOURCE,
    CONF_UNTIS,
    SOURCE_UNTIS,
    CONF_ONLY_LAST,
    CONF_ONLY_ROOM_CHANGE,
    CONF_REMINDER_DAYS,
    CONF_TELEGRAM_CHAT,
    CONF_TELEGRAM_ENTRY,
    CONF_TIMETABLE,
    CONF_TPL_END_MSG,
    CONF_TPL_END_TITLE,
    CONF_TPL_HALF_MSG,
    CONF_TPL_HALF_TITLE,
    CONF_TPL_START_MSG,
    CONF_TPL_START_TITLE,
    CONF_WA_CLIENT,
    CONF_WA_TO,
    DEFAULTS,
    DOMAIN,
    REFRESH_MINUTES,
    SIGNAL_UPDATE,
    SNAPSHOT_DAYS,
    WA_SERVICE_LIMIT,
    WEEKDAYS,
)

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1
_PHONE = re.compile(r"^\+?([1-9][0-9]{4,14})$")


def hm(value: datetime) -> str:
    return dt_util.as_local(value).strftime("%H:%M")


def parse_time(value: Any) -> time | None:
    if value in (None, ""):
        return None
    return dt_util.parse_time(str(value))


def in_window(now: datetime, start: time | None, end: time | None) -> bool:
    """True if `now` (local) is inside [start, end). Windows over midnight are supported."""
    if start is None and end is None:
        return True
    t = dt_util.as_local(now).time()
    start = start or time(0, 0)
    end = end or time(23, 59, 59)
    return start <= t < end if start <= end else (t >= start or t < end)


def normalize_target(value: str) -> str:
    """Phone number -> WhatsApp JID (same rules as the WhatsApp integration)."""
    raw = str(value).strip()
    if "@" in raw:
        return raw
    digits = re.sub(r"[\s\-/().]", "", raw)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    match = _PHONE.fullmatch(digits)
    if not match:
        raise HomeAssistantError(f"Ungültige Telefonnummer: {value} (bitte mit Ländervorwahl, z. B. +43…)")
    return f"{match.group(1)}@s.whatsapp.net"


# ---------------------------------------------------------------- message markup
# Texts use **bold** and ~~strike~~; every channel gets its own format.
_BOLD = re.compile(r"\*\*(.+?)\*\*", re.S)
_STRIKE = re.compile(r"~~(.+?)~~", re.S)


def bold_title(title: str) -> str:
    """Titles are bold as a whole unless they already mark their own bold part."""
    return title if "**" in title or not title else f"**{title}**"


def markup_whatsapp(text: str) -> str:
    return _STRIKE.sub(r"~\1~", _BOLD.sub(r"*\1*", text or ""))


def markup_html(text: str) -> str:
    escaped = html.escape(text or "", quote=False)
    return _STRIKE.sub(r"<s>\1</s>", _BOLD.sub(r"<b>\1</b>", escaped))


def strip_markup(text: str) -> str:
    return _STRIKE.sub(r"\1", _BOLD.sub(r"\1", text or ""))


def shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(",.:;") + "…"


def _lesson_to_json(l: texts.Lesson) -> dict[str, Any]:
    return {"s": l.start.isoformat(), "e": l.end.isoformat(), "t": l.short, "f": l.long, "r": l.room,
            "l": l.teacher, "x": l.cancelled}


def _lesson_from_json(d: dict[str, Any]) -> texts.Lesson | None:
    start, end = dt_util.parse_datetime(d.get("s", "")), dt_util.parse_datetime(d.get("e", ""))
    if start is None or end is None:
        return None
    return texts.Lesson(start, end, d.get("t", ""), d.get("f", ""), d.get("r", ""), d.get("l", ""), bool(d.get("x")))


class UntisNotifyManager:
    """One instance per config entry. Schedules (subentries) hang off it."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.conf: dict[str, Any] = {**DEFAULTS, **entry.data, **entry.options}
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._unsubs: list[CALLBACK_TYPE] = []
        self._lesson_timers: dict[tuple, CALLBACK_TYPE] = {}
        self._quiet_timer: CALLBACK_TYPE | None = None
        self._call_lock = asyncio.Lock()
        self.addon: AddonApi | None = None
        self.untis: UntisClient | None = None
        if self.conf.get(CONF_SOURCE) == SOURCE_UNTIS and entry.data.get(CONF_UNTIS):
            http = async_create_clientsession(hass, cookie_jar=aiohttp.DummyCookieJar())
            self.untis = UntisClient(http, UntisLogin.from_dict(entry.data[CONF_UNTIS]))
        self._cache: dict[str, tuple[datetime, Any]] = {}
        self.whatsapp_state: str | None = None  # None = not used / no add-on
        self._whatsapp_bad_checks = 0
        self._whatsapp_alerted = False
        self.status: dict[str, Any] = {"source": self.conf.get(CONF_SOURCE), "ok": None, "error": None,
                                       "last_refresh": None, "account": None, "lessons": 0}
        self.schedules: dict[str, Any] = {}  # subentry_id -> Schedule

        self.lessons: list[texts.Lesson] = []
        self.names: dict[str, str] = {}
        self.snapshot: dict[str, Any] | None = None
        self.recent_changes: list[dict[str, Any]] = []  # {"at": iso, "change": Change}
        self._pending_changes: list[texts.Change] = []
        self.stored: dict[str, Any] = {}

        # global overview for the homework sensor
        self.overview: texts.Content | None = None
        self.overview_speech = ""
        self.overview_message = ""

    # ================================================================ lifecycle

    async def async_start(self) -> None:
        self.stored = await self._store.async_load() or {}
        self.snapshot = self.stored.get("snapshot")
        self.names = self.stored.get("names", {})
        self.addon = await async_find_addon(self.hass)
        self._unsubs.append(
            async_track_time_interval(self.hass, self._async_refresh_cb, timedelta(minutes=REFRESH_MINUTES))
        )
        self._unsubs.append(async_track_time_change(self.hass, self._async_refresh_cb, hour=0, minute=1, second=0))

    async def async_stop(self) -> None:
        for unsub in self._unsubs + list(self._lesson_timers.values()):
            unsub()
        self._unsubs.clear()
        self._lesson_timers.clear()
        if self._quiet_timer:
            self._quiet_timer()
        for schedule in self.schedules.values():
            schedule.stop()

    async def async_save(self) -> None:
        self.stored.update(snapshot=self.snapshot, names=self.names,
                           schedules={sid: s.state_to_store() for sid, s in self.schedules.items()})
        await self._store.async_save(self.stored)

    def signal(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))

    # ================================================================ refresh

    async def _async_refresh_cb(self, _now: datetime | None = None) -> None:
        await self.async_refresh()

    async def async_refresh(self) -> None:
        now = dt_util.now()
        try:
            lessons = await self._async_fetch_lessons(
                dt_util.start_of_local_day(), now + timedelta(days=SNAPSHOT_DAYS))
        except HomeAssistantError as err:
            _LOGGER.warning("Stundenplan konnte nicht gelesen werden: %s", err)
            lessons = None

        self.status.update(last_refresh=now.isoformat())
        if lessons is not None:
            self.status["lessons"] = len(lessons)
            self.lessons = lessons
            self.names.update(texts.subject_names(lessons))
            await self._async_check_changes(now, lessons)
            self._schedule_lesson_timers(now)
        for schedule in self.schedules.values():
            schedule.plan(now)

        await self._async_check_whatsapp()
        self.overview = await self.async_content(3, 7, True, None, None)
        self.overview_message = texts.build_message(self.overview, ["homework", "exams", "overdue"], dt_util.as_local)
        self.overview_speech = texts.build_speech(self.overview, ["homework", "exams", "overdue"], "", "", 1000)
        await self.async_save()
        self.signal()

    async def _async_get_events(self, entity_id: str, start: datetime, end: datetime) -> list[dict]:
        response = await self.hass.services.async_call(
            "calendar", "get_events",
            {"entity_id": entity_id, "start_date_time": start, "end_date_time": end},
            blocking=True, return_response=True,
        )
        return (response or {}).get(entity_id, {}).get("events", [])

    async def _async_fetch_lessons(self, start: datetime, end: datetime) -> list[texts.Lesson] | None:
        if self.untis:
            try:
                events = await self.untis.async_timetable(start.date(), end.date(), dt_util.get_default_time_zone())
            except UntisError as err:
                self.status.update(ok=False, error=str(err))
                _LOGGER.warning("WebUntis: %s", err)
                return None
            self.status.update(ok=True, error=None, account=self.untis.display_name)
        else:
            entity_id = self.conf.get(CONF_TIMETABLE)
            state = self.hass.states.get(entity_id) if entity_id else None
            if state is None or state.state == "unavailable":
                self.status.update(ok=False, error=f"{entity_id or 'Stundenplan-Kalender'} nicht verfügbar")
                return None
            events = await self._async_get_events(entity_id, start, end)
            self.status.update(ok=True, error=None)
        parsed = (texts.lesson_from_event(e, dt_util.parse_datetime) for e in events)
        return sorted((l for l in parsed if l is not None), key=lambda l: (l.start, l.short))

    def is_school_day(self, day: date) -> bool | None:
        """True/False if known from the timetable snapshot, None if outside of it."""
        if day > dt_util.now().date() + timedelta(days=SNAPSHOT_DAYS - 1):
            return None
        return any(not l.cancelled and dt_util.as_local(l.start).date() == day for l in self.lessons)

    def lessons_on(self, day: date) -> list[texts.Lesson]:
        return [l for l in self.lessons if dt_util.as_local(l.start).date() == day]

    # ================================================================ timetable changes

    async def _async_check_changes(self, now: datetime, lessons: list[texts.Lesson]) -> None:
        new_snapshot = {"from": now.isoformat(), "to": (now + timedelta(days=SNAPSHOT_DAYS)).isoformat(),
                        "lessons": [_lesson_to_json(l) for l in lessons]}
        old = self.snapshot
        self.snapshot = new_snapshot
        if not old:
            return
        old_lessons = [l for l in (_lesson_from_json(d) for d in old.get("lessons", [])) if l]
        if old_lessons and not lessons:
            self.snapshot = old  # an empty answer is almost always a fetch problem
            return
        days = int(self.conf.get(CONF_CHANGES_DAYS) or 7)
        window_start = max(now, dt_util.parse_datetime(old["from"]) or now)
        window_end = min(dt_util.parse_datetime(old["to"]) or now, now + timedelta(days=days))
        changes = texts.diff_timetable(old_lessons, lessons, window_start, window_end, dt_util.as_local, self.names)
        if not changes:
            return
        self.recent_changes = [c for c in self.recent_changes
                               if dt_util.parse_datetime(c["at"]) > now - timedelta(days=1)]
        self.recent_changes.extend({"at": now.isoformat(), "change": c} for c in changes)
        if not self.conf[CONF_CHANGES]:
            return
        quiet_from = parse_time(self.conf.get(CONF_CHANGES_SILENT_FROM))
        quiet_to = parse_time(self.conf.get(CONF_CHANGES_SILENT_TO))
        if quiet_from and quiet_to and in_window(now, quiet_from, quiet_to):
            self._pending_changes.extend(changes)
            if not self._quiet_timer:
                when = dt_util.as_local(now).replace(hour=quiet_to.hour, minute=quiet_to.minute, second=0, microsecond=0)
                if when <= now:
                    when += timedelta(days=1)
                self._quiet_timer = async_track_point_in_time(self.hass, self._async_flush_changes, when)
            return
        await self._async_send_changes(changes)

    async def _async_flush_changes(self, _now: datetime) -> None:
        self._quiet_timer = None
        pending, self._pending_changes = self._pending_changes, []
        upcoming = [c for c in pending if c.start > dt_util.now()]
        if upcoming:
            await self._async_send_changes(upcoming)

    async def _async_send_changes(self, changes: list[texts.Change]) -> None:
        await self.async_send("⚠️ **Stundenplan geändert**",
                              texts.changes_message(changes, dt_util.as_local, dt_util.now().date()))

    def changes_since(self, hours: int = 24) -> list[texts.Change]:
        border = dt_util.now() - timedelta(hours=hours)
        now = dt_util.now()
        return [c["change"] for c in self.recent_changes
                if dt_util.parse_datetime(c["at"]) > border and c["change"].start > now]

    # ================================================================ lesson reminders

    def _ignored(self, group: list[texts.Lesson]) -> bool:
        ignore = {s.strip().lower() for s in self.conf.get(CONF_IGNORE_SUBJECTS) or [] if s.strip()}
        return bool(ignore) and all(l.short.lower() in ignore or l.long.lower() in ignore for l in group)

    def _schedule_lesson_timers(self, now: datetime) -> None:
        """Plan reminder timers. Unchanged timers are kept, so a refresh never drops a due reminder."""
        horizon = now + timedelta(hours=26)
        before = int(self.conf[CONF_BEFORE_START_MIN])
        before_end = int(self.conf[CONF_BEFORE_END_MIN])
        days = self.conf.get(CONF_REMINDER_DAYS) or WEEKDAYS
        wanted: dict[tuple, None] = {}

        for start, group in texts.group_same_start(self.lessons).items():
            if start > horizon:
                break
            if WEEKDAYS[dt_util.as_local(start).weekday()] not in days or self._ignored(group):
                continue
            end = max(l.end for l in group)
            if self.conf[CONF_BEFORE_START]:
                wanted[("start", start, start - timedelta(minutes=before))] = None
            if self.conf[CONF_HALF_TIME]:
                wanted[("half", start, start + (end - start) / 2)] = None
            if self.conf[CONF_BEFORE_END]:
                wanted[("end", start, end - timedelta(minutes=before_end))] = None

        for key in list(self._lesson_timers):
            if key not in wanted:
                self._lesson_timers.pop(key)()
        for key in wanted:
            kind, start, when = key
            if key not in self._lesson_timers and when > now:
                self._lesson_timers[key] = async_track_point_in_time(
                    self.hass, self._make_lesson_cb(kind, start, key), when)

    def _make_lesson_cb(self, kind: str, start: datetime, key: tuple):
        async def _cb(now: datetime) -> None:
            self._lesson_timers.pop(key, None)
            await self.async_lesson_reminder(kind, start, now)
        return _cb

    async def async_lesson_reminder(self, kind: str, start: datetime, now: datetime) -> None:
        group = [l for l in self.lessons if l.start == start and not l.cancelled]
        if not group:
            return  # cancelled since scheduling
        if not in_window(now, parse_time(self.conf.get(CONF_ACTIVE_FROM)), parse_time(self.conf.get(CONF_ACTIVE_TO))):
            return
        same_day = self.lessons_on(dt_util.as_local(start).date())
        v = texts.lesson_variables(group, same_day, dt_util.now(), hm)
        if kind == "start":
            if (self.conf[CONF_ONLY_FIRST] and not v["is_first"]) or (
                    self.conf[CONF_ONLY_ROOM_CHANGE] and not v["is_first"] and not v["room_changed"]):
                return
            minutes = int(self.conf[CONF_BEFORE_START_MIN])
            title, msg = texts.default_start(v, minutes)
            tpl = (CONF_TPL_START_TITLE, CONF_TPL_START_MSG)
        elif kind == "half":
            title, msg = texts.default_half(v)
            tpl = (CONF_TPL_HALF_TITLE, CONF_TPL_HALF_MSG)
        else:
            if self.conf[CONF_ONLY_LAST] and not v["is_last"]:
                return
            minutes = int(self.conf[CONF_BEFORE_END_MIN])
            title, msg = texts.default_end(v, minutes)
            tpl = (CONF_TPL_END_TITLE, CONF_TPL_END_MSG)
        v["minutes"] = int(self.conf[CONF_BEFORE_START_MIN] if kind == "start" else self.conf[CONF_BEFORE_END_MIN])
        v["default_title"], v["default_message"] = title, msg
        title = self.render(self.conf.get(tpl[0]), v, title)
        msg = self.render(self.conf.get(tpl[1]), v, msg)
        if title or msg:
            await self.async_send(title, msg)

    def render(self, template: str | None, variables: dict, default: str) -> str:
        if not template or not str(template).strip():
            return default
        try:
            return str(Template(str(template), self.hass).async_render(variables, parse_result=False)).strip()
        except TemplateError as err:
            _LOGGER.warning("Vorlage fehlerhaft (%s) – Standardtext wird verwendet", err)
            return default

    # ================================================================ homework / exams

    async def _async_cached(self, key: str, loader, ttl: int = 300):
        """Avoid asking WebUntis several times per minute (every schedule builds its own content)."""
        now = dt_util.utcnow()
        if (hit := self._cache.get(key)) and (now - hit[0]).total_seconds() < ttl:
            return hit[1]
        value = await loader()
        self._cache[key] = (now, value)
        return value

    async def _async_load_homework(self) -> list[texts.Homework]:
        if self.untis:
            today = dt_util.now().date()
            try:
                items = await self._async_cached("homework", lambda: self.untis.async_homework(
                    today - timedelta(days=30), today + timedelta(days=30)))
            except UntisError as err:
                _LOGGER.warning("WebUntis-Hausübungen: %s", err)
                return []
            return texts.homework_from_sensor(items, dt_util.parse_date)
        entity_id = self.conf.get(CONF_HOMEWORK)
        if not entity_id or self.hass.states.get(entity_id) is None:
            return []
        if entity_id.startswith("calendar."):
            today = dt_util.start_of_local_day()
            try:
                events = await self._async_get_events(entity_id, today - timedelta(days=30), today + timedelta(days=30))
            except HomeAssistantError as err:
                _LOGGER.warning("Hausübungen konnten nicht gelesen werden: %s", err)
                return []
            return texts.homework_from_calendar(events, dt_util.parse_date)
        state = self.hass.states.get(entity_id)
        return texts.homework_from_sensor(state.attributes.get("homeworks", []), dt_util.parse_date)

    async def _async_load_exams(self, days: int) -> list[texts.Exam]:
        if self.untis:
            today = dt_util.now().date()
            try:
                events = await self._async_cached("exams", lambda: self.untis.async_exams(
                    today, today + timedelta(days=60)), ttl=1800)
            except UntisError as err:
                _LOGGER.debug("WebUntis-Prüfungen: %s", err)
                return []
            return texts.exams_from_calendar(events, dt_util.parse_date, dt_util.parse_datetime)
        entity_id = self.conf.get(CONF_EXAMS)
        if not entity_id or self.hass.states.get(entity_id) is None:
            return []
        today = dt_util.start_of_local_day()
        try:
            events = await self._async_get_events(entity_id, today, today + timedelta(days=days + 1))
        except HomeAssistantError as err:
            _LOGGER.warning("Prüfungen konnten nicht gelesen werden: %s", err)
            return []
        return texts.exams_from_calendar(events, dt_util.parse_date, dt_util.parse_datetime)

    async def async_content(self, homework_days: int, exam_days: int, overdue: bool, plan_day: str | None,
                            subjects: list[str] | None) -> texts.Content:
        today = dt_util.now().date()
        wanted = [s.strip() for s in subjects or [] if s.strip()]
        # subjects may be given as short code or long name
        reverse = {v.lower(): k for k, v in self.names.items()}
        wanted = [reverse.get(s.lower(), s) for s in wanted]
        hw, od = texts.select_homework(await self._async_load_homework(), today, homework_days, overdue, wanted or None)
        exams = texts.select_exams(await self._async_load_exams(exam_days), today, exam_days, wanted or None)
        plan = None
        if plan_day == "today":
            plan = texts.day_plan(self.lessons, today, dt_util.as_local)
        elif plan_day:
            day = texts.next_school_day(self.lessons, today, dt_util.as_local)
            plan = texts.day_plan(self.lessons, day, dt_util.as_local) if day else None
        return texts.Content(today, homework_days, hw, od, exams, plan, self.changes_since(24), self.names)

    # ================================================================ sending

    async def async_send(self, title: str, message: str, monospace: bool = False) -> bool:
        channel = self.conf.get(CONF_CHANNEL, CHANNEL_NONE)
        try:
            if channel == CHANNEL_TELEGRAM:
                await self._send_telegram(title, message, monospace)
            elif channel == CHANNEL_WHATSAPP:
                body = f"```{strip_markup(message)}```" if monospace else markup_whatsapp(message)
                gap = "\n\n" if "\n\n" in body or body.startswith("📅") else "\n"
                await self._send_whatsapp(f"{markup_whatsapp(bold_title(title))}{gap}{body}" if title else body)
            elif channel == CHANNEL_NOTIFY:
                await self._send_notify(title, message)
            else:
                return False
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Nachricht über %s fehlgeschlagen: %s", channel, err)
            return False
        return True

    # ================================================================ WhatsApp health

    def _whatsapp_needed(self) -> list[str]:
        """WhatsApp accounts this entry relies on (messages and/or calls)."""
        clients = set()
        if self.conf.get(CONF_CHANNEL) == CHANNEL_WHATSAPP:
            clients.add(self.conf.get(CONF_WA_CLIENT) or "default")
        for schedule in self.schedules.values():
            if schedule.conf.get("enabled") and schedule.conf.get("action") in ("call", "both"):
                clients.add(schedule.conf.get("call_client") or "default")
        return sorted(clients)

    async def _async_check_whatsapp(self) -> None:
        try:
            await self._async_check_whatsapp_inner()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("WhatsApp-Prüfung fehlgeschlagen: %s", err)

    async def _async_check_whatsapp_inner(self) -> None:
        """Every refresh: is WhatsApp connected? Raise a repair issue (and an optional phone alert) if not."""
        needed = self._whatsapp_needed()
        if not needed:
            self.whatsapp_state = None
            self._whatsapp_recovered()
            return
        addon = await self._async_addon()
        if addon is None:
            state = "no_addon" if not self.hass.services.has_service("whatsapp", "make_call") else None
        else:
            try:
                states = await addon.async_status()
                bad = [states.get(c, "unknown") for c in needed if states.get(c) != "connected"]
                state = bad[0] if bad else "connected"
            except AddonError:
                state = "unreachable"
            except Exception as err:  # noqa: BLE001 - a health check must never break the integration
                _LOGGER.debug("WhatsApp-Status unbekannt: %s", err)
                state = None
        self.whatsapp_state = state
        if state in (None, "connected"):
            self._whatsapp_bad_checks = 0
            self._whatsapp_recovered()
            return
        self._whatsapp_bad_checks += 1
        # A short reconnect is normal; logged out / pairing / add-on down is reported at once.
        if state in ("reconnecting", "connecting", "restarting") and self._whatsapp_bad_checks < 3:
            return
        ir.async_create_issue(
            self.hass, DOMAIN, f"whatsapp_down_{self.entry.entry_id}", is_fixable=False,
            severity=ir.IssueSeverity.ERROR, translation_key="whatsapp_down",
            translation_placeholders={"entry": self.entry.title, "state": state})
        if not self._whatsapp_alerted:
            self._whatsapp_alerted = True
            reason = {"pairing": "muss neu gekoppelt werden (QR-Code im Add-on scannen)",
                      "logged_out": "wurde von WhatsApp abgemeldet – im Add-on neu koppeln",
                      "unreachable": "das WhatsApp-Add-on läuft nicht",
                      "no_addon": "kein WhatsApp-Add-on gefunden"}.get(state, f"Status: {state}")
            await self._async_alert(f"⚠️ WhatsApp für „{self.entry.title}“ ist nicht verbunden",
                                    f"Untis-Nachrichten und Anrufe kommen gerade nicht an: {reason}.")

    def _whatsapp_recovered(self) -> None:
        if self._whatsapp_alerted:
            self._whatsapp_alerted = False
            self.hass.async_create_task(self._async_alert(
                f"✅ WhatsApp für „{self.entry.title}“ ist wieder verbunden", "Untis-Nachrichten kommen wieder an."))
        ir.async_delete_issue(self.hass, DOMAIN, f"whatsapp_down_{self.entry.entry_id}")

    async def _async_alert(self, title: str, message: str) -> None:
        """Warning over a second way (e.g. the Home Assistant phone app) - WhatsApp itself may be down."""
        target = str(self.conf.get(CONF_ALERT_TARGET) or "").strip()
        if not target:
            return
        try:
            if self.hass.states.get(target) is not None:
                await self.hass.services.async_call(
                    "notify", "send_message", {"entity_id": target, "title": title, "message": message}, blocking=True)
            else:
                await self.hass.services.async_call(
                    "notify", target.removeprefix("notify."), {"title": title, "message": message}, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Warnung an %s fehlgeschlagen: %s", target, err)

    async def _async_addon(self) -> AddonApi | None:
        if self.addon is None:
            self.addon = await async_find_addon(self.hass)
        return self.addon

    async def _send_whatsapp(self, text: str) -> None:
        client_id = self.conf.get(CONF_WA_CLIENT) or "default"
        to = normalize_target(self.conf[CONF_WA_TO])
        if addon := await self._async_addon():
            await addon.async_send_text(client_id, to, text)
            return
        # Fallback: WhatsApp integration (its message field is a "choose" selector).
        await self.hass.services.async_call(
            "whatsapp", "send_message",
            {"clientId": client_id, "to": to, "message": {"active_choice": "Text", "Text": text}}, blocking=True)

    async def _send_telegram(self, title: str, message: str, monospace: bool) -> None:
        body = f"<pre>{html.escape(strip_markup(message))}</pre>" if monospace else markup_html(message)
        data: dict[str, Any] = {"parse_mode": "html", "message": body}
        if title:
            data["title"] = markup_html(bold_title(title))
        if self.conf.get(CONF_TELEGRAM_ENTRY):
            data["config_entry_id"] = self.conf[CONF_TELEGRAM_ENTRY]
        if chat := str(self.conf.get(CONF_TELEGRAM_CHAT) or "").strip():
            data["chat_id"] = [int(c) for c in re.split(r"[,; ]+", chat) if c.lstrip("-").isdigit()]
        await self.hass.services.async_call("telegram_bot", "send_message", data, blocking=True)

    async def _send_notify(self, title: str, message: str) -> None:
        target = str(self.conf.get(CONF_NOTIFY_TARGET) or "")
        title, message = strip_markup(title), strip_markup(message)
        if self.hass.states.get(target) is not None:  # notify entity
            await self.hass.services.async_call(
                "notify", "send_message", {"entity_id": target, "title": title, "message": message}, blocking=True)
            return
        await self.hass.services.async_call(
            "notify", target.removeprefix("notify."), {"title": title, "message": message}, blocking=True)

    # ================================================================ calling

    def _whatsapp_client(self) -> Any | None:
        for entry in self.hass.config_entries.async_entries("whatsapp"):
            client = getattr(getattr(entry, "runtime_data", None), "client", None)
            if client is not None and hasattr(client, "async_make_call"):
                return client
        return None

    async def _async_start_call(self, client_id: str, to: str, message: str) -> str:
        """Start a call. Returns the text actually spoken (may be shortened)."""
        if addon := await self._async_addon():
            try:
                await addon.async_call(client_id, normalize_target(to), message)
                return message
            except AddonError as err:
                if not (len(message) > WA_SERVICE_LIMIT and err.status == 400):
                    raise
                # add-on older than 3.5.0-tts3: only 300 characters
                message = shorten(message, WA_SERVICE_LIMIT)
                await addon.async_call(client_id, normalize_target(to), message)
                return message
        if len(message) > WA_SERVICE_LIMIT and (client := self._whatsapp_client()):
            # The WhatsApp service caps messages at 300 characters, the add-on (>= 3.5.0-tts3) takes 1000.
            try:
                await client.async_make_call({"clientId": client_id, "to": normalize_target(to), "message": message})
                return message
            except Exception as err:  # noqa: BLE001 - older add-on: fall back to 300 characters
                _LOGGER.info("Langer Anruftext abgelehnt (%s) – kürze auf %s Zeichen", err, WA_SERVICE_LIMIT)
        message = shorten(message, WA_SERVICE_LIMIT)
        if not self.hass.services.has_service("whatsapp", "make_call"):
            raise HomeAssistantError("WhatsApp-Add-on nicht gefunden. Ist das Add-on „Untis Benachrichtigungen + WhatsApp“ (oder „WhatsApp (TTS Calls)“) installiert und gestartet?")
        await self.hass.services.async_call(
            "whatsapp", "make_call", {"clientId": client_id, "to": to, "message": message}, blocking=True)
        return message

    async def async_group_targets(self) -> list[str]:
        """Who is in this entry's WhatsApp group (without Home Assistant itself)."""
        group = str(self.conf.get(CONF_WA_TO) or "")
        if not group.endswith("@g.us"):
            raise HomeAssistantError("Keine WhatsApp-Gruppe eingerichtet (Benachrichtigungen → WhatsApp → Eigene Gruppe).")
        addon = await self._async_addon()
        if addon is None:
            raise HomeAssistantError("Gruppenmitglieder lesen geht nur mit dem WhatsApp-Add-on.")
        members = await addon.async_group_members(self.conf.get(CONF_WA_CLIENT) or "default", group)
        return [m.get("jid") or m.get("lid") for m in members if m.get("jid") or m.get("lid")]

    async def async_call(self, client_id: str, to: str, message: str) -> dict[str, Any]:
        """Place one call and wait until it ended.

        Result: success (call started), answered (True/False, None = unknown because the add-on
        does not report the end of calls), spoken, error.
        """
        async with self._call_lock:  # the add-on handles one call at a time
            loop = self.hass.loop
            ended: asyncio.Future = loop.create_future()

            @callback
            def _on_end(event: Event) -> None:
                if event.data.get("direction", "outgoing") == "outgoing" and not ended.done():
                    ended.set_result(dict(event.data))

            unsub = self.hass.bus.async_listen(CALL_END_EVENT, _on_end)
            result: dict[str, Any] = {"to": to, "time": dt_util.now().isoformat(), "answered": None}
            try:
                result["spoken"] = await self._async_start_call(client_id, to, message)
                result["success"] = True
                try:
                    data = await asyncio.wait_for(ended, CALL_END_TIMEOUT)
                    result["answered"] = bool(data.get("answered"))
                    result["reason"] = data.get("reason")
                    result["duration"] = data.get("duration_seconds")
                except TimeoutError:
                    pass
            except Exception as err:  # noqa: BLE001 - every failure is reported to the user
                result.update(success=False, answered=False, error=str(err))
                _LOGGER.warning("WhatsApp-Anruf an %s fehlgeschlagen: %s", to, err)
            finally:
                unsub()
            return result
