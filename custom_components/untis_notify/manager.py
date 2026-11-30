"""Runtime logic: timetable polling, lesson timers, change detection, homework and calls."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import html
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import texts
from .const import (
    CALL_MODE_AFTER_SCHOOL,
    CHANNEL_NONE,
    CHANNEL_NOTIFY,
    CHANNEL_TELEGRAM,
    CHANNEL_WHATSAPP,
    CONF_BEFORE_END,
    CONF_BEFORE_END_MIN,
    CONF_BEFORE_START,
    CONF_BEFORE_START_MIN,
    CONF_CALL,
    CONF_CALL_CLIENT,
    CONF_CALL_DAYS,
    CONF_CALL_GREETING,
    CONF_CALL_MAX_LEN,
    CONF_CALL_MODE,
    CONF_CALL_OFFSET,
    CONF_CALL_SEND_TEXT,
    CONF_CALL_SKIP_EMPTY,
    CONF_CALL_TIME,
    CONF_CALL_TO,
    CONF_CALL_WEEKDAYS,
    CONF_CHANGES,
    CONF_CHANNEL,
    CONF_HALF_TIME,
    CONF_HOMEWORK,
    CONF_HOMEWORK_MSG,
    CONF_HOMEWORK_MSG_TIME,
    CONF_INCLUDE_OVERDUE,
    CONF_NOTIFY_TARGET,
    CONF_TELEGRAM_CHAT,
    CONF_TELEGRAM_ENTRY,
    CONF_TIMETABLE,
    CONF_WA_CLIENT,
    CONF_WA_TO,
    DEFAULTS,
    DOMAIN,
    EVENT_CALL,
    REFRESH_MINUTES,
    SIGNAL_UPDATE,
    SNAPSHOT_DAYS,
    WEEKDAYS,
)

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1


def _hm(value: datetime) -> str:
    return dt_util.as_local(value).strftime("%H:%M")


def _parse_time(value: str | None, fallback: str) -> time:
    parsed = dt_util.parse_time(str(value or fallback)) or dt_util.parse_time(fallback)
    return parsed  # type: ignore[return-value]


def _lesson_to_json(l: texts.Lesson) -> dict[str, Any]:
    return {"s": l.start.isoformat(), "e": l.end.isoformat(), "t": l.short, "f": l.long,
            "r": l.room, "l": l.teacher, "x": l.cancelled}


def _lesson_from_json(d: dict[str, Any]) -> texts.Lesson | None:
    start, end = dt_util.parse_datetime(d.get("s", "")), dt_util.parse_datetime(d.get("e", ""))
    if start is None or end is None:
        return None
    return texts.Lesson(start, end, d.get("t", ""), d.get("f", ""), d.get("r", ""), d.get("l", ""), bool(d.get("x")))


class UntisNotifyManager:
    """One instance per config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.conf: dict[str, Any] = {**DEFAULTS, **entry.data, **entry.options}
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._unsubs: list[CALLBACK_TYPE] = []
        self._lesson_timers: dict[tuple, CALLBACK_TYPE] = {}
        self._call_timer: CALLBACK_TYPE | None = None

        self.lessons: list[texts.Lesson] = []
        self.names: dict[str, str] = {}
        self.snapshot: dict[str, Any] | None = None
        self.last_call_date: str | None = None

        # Public state for the sensor entities.
        self.homework_upcoming: list[texts.Homework] = []
        self.homework_overdue: list[texts.Homework] = []
        self.homework_text = ""
        self.homework_speech = ""
        self.next_call: datetime | None = None
        self.last_call: dict[str, Any] = {}
        self.last_change: str = ""

    # ------------------------------------------------------------------ lifecycle

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        self.snapshot = stored.get("snapshot")
        self.last_call_date = stored.get("last_call_date")
        self.names = stored.get("names", {})

        self._unsubs.append(
            async_track_time_interval(self.hass, self._async_refresh_cb, timedelta(minutes=REFRESH_MINUTES))
        )
        if self.conf[CONF_HOMEWORK_MSG]:
            t = _parse_time(self.conf[CONF_HOMEWORK_MSG_TIME], DEFAULTS[CONF_HOMEWORK_MSG_TIME])
            self._unsubs.append(
                async_track_time_change(self.hass, self._async_homework_msg_cb, hour=t.hour, minute=t.minute, second=0)
            )
        if self.conf[CONF_CALL] and self.conf[CONF_CALL_MODE] != CALL_MODE_AFTER_SCHOOL:
            t = _parse_time(self.conf[CONF_CALL_TIME], DEFAULTS[CONF_CALL_TIME])
            self._unsubs.append(
                async_track_time_change(self.hass, self._async_scheduled_call_cb, hour=t.hour, minute=t.minute, second=0)
            )
        # Midnight: plan the after-school call for the new day.
        self._unsubs.append(async_track_time_change(self.hass, self._async_refresh_cb, hour=0, minute=1, second=0))
        await self.async_refresh()

    async def async_stop(self) -> None:
        for unsub in self._unsubs + list(self._lesson_timers.values()):
            unsub()
        self._unsubs.clear()
        self._lesson_timers.clear()
        if self._call_timer:
            self._call_timer()
            self._call_timer = None

    async def _async_save(self) -> None:
        await self._store.async_save(
            {"snapshot": self.snapshot, "last_call_date": self.last_call_date, "names": self.names}
        )

    # ------------------------------------------------------------------ refresh

    async def _async_refresh_cb(self, _now: datetime | None = None) -> None:
        await self.async_refresh()

    async def async_refresh(self) -> None:
        now = dt_util.now()
        try:
            lessons = await self._async_fetch_lessons(now - timedelta(hours=2), now + timedelta(days=SNAPSHOT_DAYS))
        except HomeAssistantError as err:
            _LOGGER.warning("Stundenplan konnte nicht gelesen werden: %s", err)
            lessons = None

        if lessons is not None:
            self.lessons = lessons
            self.names.update(texts.subject_names(lessons))
            await self._async_check_changes(now, lessons)
            self._schedule_lesson_timers(now)
            self._schedule_after_school_call(now)

        await self._async_update_homework()
        await self._async_save()
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))

    async def _async_get_events(self, entity_id: str, start: datetime, end: datetime) -> list[dict]:
        response = await self.hass.services.async_call(
            "calendar",
            "get_events",
            {"entity_id": entity_id, "start_date_time": start, "end_date_time": end},
            blocking=True,
            return_response=True,
        )
        return (response or {}).get(entity_id, {}).get("events", [])

    async def _async_fetch_lessons(self, start: datetime, end: datetime) -> list[texts.Lesson] | None:
        entity_id = self.conf[CONF_TIMETABLE]
        state = self.hass.states.get(entity_id)
        if state is None or state.state == "unavailable":
            return None
        events = await self._async_get_events(entity_id, start, end)
        parsed = (texts.lesson_from_event(e, dt_util.parse_datetime) for e in events)
        return sorted((l for l in parsed if l is not None), key=lambda l: (l.start, l.short))

    # ------------------------------------------------------------------ timetable changes

    async def _async_check_changes(self, now: datetime, lessons: list[texts.Lesson]) -> None:
        new_snapshot = {
            "from": now.isoformat(),
            "to": (now + timedelta(days=SNAPSHOT_DAYS)).isoformat(),
            "lessons": [_lesson_to_json(l) for l in lessons],
        }
        old = self.snapshot
        self.snapshot = new_snapshot
        if not self.conf[CONF_CHANGES] or not old:
            return
        old_lessons = [l for l in (_lesson_from_json(d) for d in old.get("lessons", [])) if l]
        if old_lessons and not lessons:
            # An empty answer is almost always a fetch problem, not a free week.
            self.snapshot = old
            return
        window_start = max(now, dt_util.parse_datetime(old["from"]) or now)
        window_end = min(dt_util.parse_datetime(old["to"]) or now, now + timedelta(days=SNAPSHOT_DAYS))
        rows = texts.diff_timetable(old_lessons, lessons, window_start, window_end, dt_util.as_local)
        if rows:
            self.last_change = "\n".join(rows)
            await self.async_send("⚠️ Stundenplan geändert", self.last_change, monospace=True)

    # ------------------------------------------------------------------ lesson timers

    def _schedule_lesson_timers(self, now: datetime) -> None:
        """Plan reminder timers. Unchanged timers are kept, so a refresh never drops a due reminder."""
        horizon = now + timedelta(hours=26)
        before = int(self.conf[CONF_BEFORE_START_MIN])
        before_end = int(self.conf[CONF_BEFORE_END_MIN])
        wanted: dict[tuple[str, datetime, datetime], None] = {}

        for start, group in texts.group_same_start(self.lessons).items():
            if start > horizon:
                break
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
                    self.hass, self._make_lesson_cb(kind, start, key), when
                )

    def _make_lesson_cb(self, kind: str, start: datetime, key):
        async def _cb(now: datetime) -> None:
            self._lesson_timers.pop(key, None)
            group = [l for l in self.lessons if l.start == start and not l.cancelled]
            if not group:
                return  # cancelled since scheduling
            day = dt_util.as_local(start).date()
            same_day = [l for l in self.lessons if dt_util.as_local(l.start).date() == day]
            if kind == "start":
                title, msg = texts.msg_lesson_soon(group, same_day, int(self.conf[CONF_BEFORE_START_MIN]), _hm)
            elif kind == "half":
                title, msg = texts.msg_half_time(group, dt_util.now(), _hm)
            else:
                title, msg = texts.msg_lesson_ending(group, same_day, int(self.conf[CONF_BEFORE_END_MIN]), _hm)
            await self.async_send(title, msg)

        return _cb

    # ------------------------------------------------------------------ homework

    async def _async_load_homework(self) -> list[texts.Homework]:
        entity_id = self.conf.get(CONF_HOMEWORK)
        if not entity_id:
            return []
        state = self.hass.states.get(entity_id)
        if state is None:
            return []
        if entity_id.startswith("calendar."):
            today = dt_util.start_of_local_day()
            try:
                events = await self._async_get_events(entity_id, today - timedelta(days=30), today + timedelta(days=30))
            except HomeAssistantError as err:
                _LOGGER.warning("Hausübungen konnten nicht gelesen werden: %s", err)
                return []
            return texts.homework_from_calendar(events, dt_util.parse_date)
        return texts.homework_from_sensor(state.attributes.get("homeworks", []), dt_util.parse_date)

    async def _async_update_homework(self, days: int | None = None) -> None:
        days = int(days or self.conf[CONF_CALL_DAYS])
        today = dt_util.now().date()
        items = await self._async_load_homework()
        self.homework_upcoming, self.homework_overdue = texts.select_homework(
            items, today, days, bool(self.conf[CONF_INCLUDE_OVERDUE])
        )
        self.homework_text = texts.homework_message(self.homework_upcoming, self.homework_overdue, today, days, self.names)
        self.homework_speech = texts.homework_speech(
            self.homework_upcoming, self.homework_overdue, today, days, self.names,
            int(self.conf[CONF_CALL_MAX_LEN]), self.conf.get(CONF_CALL_GREETING) or "",
        )

    async def _async_homework_msg_cb(self, _now: datetime) -> None:
        await self.async_send_homework()

    async def async_send_homework(self, days: int | None = None) -> None:
        await self._async_update_homework(days)
        await self.async_send("📝 Hausübungen", self.homework_text)

    # ------------------------------------------------------------------ call

    def _weekday_ok(self, day: date) -> bool:
        return WEEKDAYS[day.weekday()] in (self.conf.get(CONF_CALL_WEEKDAYS) or [])

    def _schedule_after_school_call(self, now: datetime) -> None:
        if not self.conf[CONF_CALL] or self.conf[CONF_CALL_MODE] != CALL_MODE_AFTER_SCHOOL:
            return
        today = dt_util.as_local(now).date()
        todays = [l for l in self.lessons if not l.cancelled and dt_util.as_local(l.start).date() == today]
        when: datetime | None = None
        if todays and self._weekday_ok(today) and self.last_call_date != today.isoformat():
            when = max(l.end for l in todays) + timedelta(minutes=int(self.conf[CONF_CALL_OFFSET]))
        if self._call_timer and when == self.next_call:
            return  # unchanged - keep the running timer
        if self._call_timer:
            self._call_timer()
            self._call_timer = None
        self.next_call = None
        if when is None or when <= now:
            return
        self.next_call = when
        self._call_timer = async_track_point_in_time(self.hass, self._async_scheduled_call_cb, when)

    async def _async_scheduled_call_cb(self, now: datetime) -> None:
        self._call_timer = None
        self.next_call = None
        today = dt_util.as_local(now).date()
        if not self._weekday_ok(today) or self.last_call_date == today.isoformat():
            return
        self.last_call_date = today.isoformat()
        await self._async_save()
        await self.async_call_homework(scheduled=True)

    async def async_call_homework(self, to: str | None = None, days: int | None = None, scheduled: bool = False) -> None:
        await self._async_update_homework(days)
        target = to or self.conf.get(CONF_CALL_TO)
        if not target:
            raise HomeAssistantError("Keine Telefonnummer für den Anruf eingestellt.")
        if scheduled and self.conf[CONF_CALL_SKIP_EMPTY] and not self.homework_upcoming:
            _LOGGER.debug("Keine Hausübungen - Anruf übersprungen")
            return
        if not self.hass.services.has_service("whatsapp", "make_call"):
            raise HomeAssistantError("Die WhatsApp-Integration (whatsapp.make_call) ist nicht installiert.")

        result: dict[str, Any] = {"to": target, "message": self.homework_speech, "time": dt_util.now().isoformat()}
        try:
            await self.hass.services.async_call(
                "whatsapp",
                "make_call",
                {"clientId": self.conf.get(CONF_CALL_CLIENT) or "default", "to": target, "message": self.homework_speech},
                blocking=True,
            )
            result["success"] = True
        except Exception as err:  # noqa: BLE001 - report every failure to the user
            result.update(success=False, error=str(err))
            _LOGGER.warning("WhatsApp-Anruf fehlgeschlagen: %s", err)
        self.last_call = result
        self.hass.bus.async_fire(EVENT_CALL, result)
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))

        if self.conf[CONF_CALL_SEND_TEXT] and (self.homework_upcoming or self.homework_overdue):
            await self.async_send("📝 Hausübungen", self.homework_text)
        if not result["success"] and not scheduled:
            raise HomeAssistantError(f"WhatsApp-Anruf fehlgeschlagen: {result['error']}")

    # ------------------------------------------------------------------ sending

    async def async_send(self, title: str, message: str, monospace: bool = False) -> None:
        channel = self.conf.get(CONF_CHANNEL, CHANNEL_NONE)
        try:
            if channel == CHANNEL_TELEGRAM:
                await self._send_telegram(title, message, monospace)
            elif channel == CHANNEL_WHATSAPP:
                body = f"```{message}```" if monospace else message
                await self.hass.services.async_call(
                    "whatsapp", "send_message",
                    {"clientId": self.conf.get(CONF_WA_CLIENT) or "default", "to": self.conf[CONF_WA_TO],
                     "message": f"*{title}*\n{body}"},
                    blocking=True,
                )
            elif channel == CHANNEL_NOTIFY:
                await self._send_notify(title, message)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Nachricht über %s fehlgeschlagen: %s", channel, err)

    async def _send_telegram(self, title: str, message: str, monospace: bool) -> None:
        body = html.escape(message)
        data: dict[str, Any] = {
            "parse_mode": "html",
            "title": f"<b>{html.escape(title)}</b>",
            "message": f"<pre>{body}</pre>" if monospace else body,
        }
        if self.conf.get(CONF_TELEGRAM_ENTRY):
            data["config_entry_id"] = self.conf[CONF_TELEGRAM_ENTRY]
        if chat := str(self.conf.get(CONF_TELEGRAM_CHAT) or "").strip():
            data["chat_id"] = [int(c) for c in chat.replace(";", ",").split(",") if c.strip().lstrip("-").isdigit()]
        await self.hass.services.async_call("telegram_bot", "send_message", data, blocking=True)

    async def _send_notify(self, title: str, message: str) -> None:
        target = str(self.conf.get(CONF_NOTIFY_TARGET) or "")
        if self.hass.states.get(target) is not None:  # notify entity
            await self.hass.services.async_call(
                "notify", "send_message", {"entity_id": target, "title": title, "message": message}, blocking=True
            )
            return
        service = target.removeprefix("notify.")
        await self.hass.services.async_call("notify", service, {"title": title, "message": message}, blocking=True)
