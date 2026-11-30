"""A schedule ("Ablauf"): when to call / send what to whom. One per config subentry."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import CALLBACK_TYPE
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.util import dt as dt_util

from . import texts
from .const import (
    ACTION_BOTH,
    ACTION_CALL,
    ACTION_MESSAGE,
    BLOCK_OVERDUE,
    BLOCK_TOMORROW,
    CONF_ACTION,
    CONF_CALL_CLIENT,
    CONF_CALL_GROUP,
    CONF_CLOSING,
    CONF_CONTENT,
    CONF_DAY_CONDITION,
    CONF_ENABLED,
    CONF_EXAM_DAYS,
    CONF_FALLBACK_MSG,
    CONF_FREE_DAY_TIME,
    CONF_GREETING,
    CONF_HOMEWORK_DAYS,
    CONF_LESSON_NO,
    CONF_MAX_LEN,
    CONF_NOT_AFTER,
    CONF_NOT_BEFORE,
    CONF_OFFSET,
    CONF_PLAN_DAY,
    CONF_RECIPIENTS,
    CONF_RETRIES,
    CONF_RETRY_MIN,
    CONF_SEND_TEXT,
    CONF_SKIP_EMPTY,
    CONF_SUBJECT_FILTER,
    CONF_TEMPLATE,
    CONF_TIME,
    CONF_TRIGGER,
    CONF_WEEKDAYS,
    DAY_FREE,
    DAY_SCHOOL,
    DAY_SCHOOL_TOMORROW,
    DOMAIN,
    EVENT_RUN,
    SCHEDULE_DEFAULTS,
    SNAPSHOT_DAYS,
    TRIGGER_LESSON_START,
    TRIGGER_SCHOOL_END,
    TRIGGER_SCHOOL_START,
    TRIGGER_TIME,
    WEEKDAYS,
)
from .manager import parse_time

if TYPE_CHECKING:
    from .manager import UntisNotifyManager

_LOGGER = logging.getLogger(__name__)


class Schedule:
    def __init__(self, manager: UntisNotifyManager, subentry: ConfigSubentry) -> None:
        self.manager = manager
        self.hass = manager.hass
        self.subentry = subentry
        self.id = subentry.subentry_id
        self.name = subentry.title
        self.conf: dict[str, Any] = {**SCHEDULE_DEFAULTS, **subentry.data}
        stored = manager.stored.get("schedules", {}).get(self.id, {})
        self.last_run_date: str | None = stored.get("last_run_date")
        self.last_result: dict[str, Any] = stored.get("last_result", {})
        self.next_run: datetime | None = None
        self._timer: CALLBACK_TYPE | None = None
        self._task: asyncio.Task | None = None
        self.preview_speech = ""
        self.preview_message = ""

    # ---------------------------------------------------------------- persistence / lifecycle

    def state_to_store(self) -> dict[str, Any]:
        return {"last_run_date": self.last_run_date, "last_result": self.last_result}

    def stop(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None
        if self._task and not self._task.done():
            self._task.cancel()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    # ---------------------------------------------------------------- planning

    def _school(self, day: date) -> bool | None:
        return self.manager.is_school_day(day)

    def candidate(self, day: date) -> datetime | None:
        """When this schedule would run on `day` (None = not on that day)."""
        c = self.conf
        if WEEKDAYS[day.weekday()] not in (c.get(CONF_WEEKDAYS) or []):
            return None
        school = self._school(day)
        cond = c.get(CONF_DAY_CONDITION)
        if cond == DAY_SCHOOL and school is not True:
            return None
        if cond == DAY_FREE and school is not False:
            return None
        if cond == DAY_SCHOOL_TOMORROW and self._school(day + timedelta(days=1)) is not True:
            return None

        trigger = c.get(CONF_TRIGGER)
        midnight = dt_util.start_of_local_day(day)
        when: datetime | None = None
        if trigger == TRIGGER_TIME:
            t = parse_time(c.get(CONF_TIME))
            if t:
                when = midnight.replace(hour=t.hour, minute=t.minute, second=t.second)
        else:
            starts = sorted({l.start for l in self.manager.lessons_on(day) if not l.cancelled})
            groups = texts.group_same_start(self.manager.lessons_on(day))
            if starts:
                if trigger == TRIGGER_SCHOOL_END:
                    base = max(l.end for g in groups.values() for l in g)
                elif trigger == TRIGGER_SCHOOL_START:
                    base = starts[0]
                else:
                    idx = int(c.get(CONF_LESSON_NO) or 1) - 1
                    if idx >= len(starts):
                        return None
                    base = starts[idx] if trigger == TRIGGER_LESSON_START else max(l.end for l in groups[starts[idx]])
                when = dt_util.as_local(base) + timedelta(minutes=int(c.get(CONF_OFFSET) or 0))
            elif t := parse_time(c.get(CONF_FREE_DAY_TIME)):
                when = midnight.replace(hour=t.hour, minute=t.minute, second=t.second)
        if when is None:
            return None
        if (nb := parse_time(c.get(CONF_NOT_BEFORE))) and when.time() < nb:
            when = midnight.replace(hour=nb.hour, minute=nb.minute, second=nb.second)
        if (na := parse_time(c.get(CONF_NOT_AFTER))) and when.time() > na:
            when = midnight.replace(hour=na.hour, minute=na.minute, second=na.second)
        return when

    def plan(self, now: datetime) -> None:
        """(Re)compute the next run. A running, unchanged timer is kept."""
        if self._timer and self.next_run and self.next_run <= now:
            return  # due right now - never cancel a timer that is about to fire
        when = None
        if self.conf.get(CONF_ENABLED):
            today = dt_util.as_local(now).date()
            for offset in range(SNAPSHOT_DAYS):
                day = today + timedelta(days=offset)
                if self.last_run_date == day.isoformat():
                    continue
                cand = self.candidate(day)
                if cand and cand > now:
                    when = cand
                    break
        if self._timer and when == self.next_run:
            return
        if self._timer:
            self._timer()
            self._timer = None
        self.next_run = when
        if when:
            self._timer = async_track_point_in_time(self.hass, self._async_fire, when)

    async def _async_fire(self, now: datetime) -> None:
        self._timer = None
        self.next_run = None
        self.last_run_date = dt_util.as_local(now).date().isoformat()
        await self.manager.async_save()
        self.start(scheduled=True)
        self.plan(dt_util.now())
        self.manager.signal()

    # ---------------------------------------------------------------- running

    def start(self, scheduled: bool = False, recipients: list[str] | None = None) -> None:
        """Run in the background (calls can take minutes)."""
        if self.running:
            _LOGGER.info("%s läuft bereits", self.name)
            return
        self._task = self.hass.async_create_background_task(
            self.async_run(scheduled, recipients), f"{DOMAIN}_{self.id}")

    async def async_build(self) -> tuple[texts.Content, str, str]:
        c = self.conf
        blocks = list(c.get(CONF_CONTENT) or [])
        content = await self.manager.async_content(
            int(c.get(CONF_HOMEWORK_DAYS) or 3), int(c.get(CONF_EXAM_DAYS) or 7), BLOCK_OVERDUE in blocks,
            c.get(CONF_PLAN_DAY) if BLOCK_TOMORROW in blocks else None, c.get(CONF_SUBJECT_FILTER))
        speech = texts.build_speech(content, blocks, c.get(CONF_GREETING) or "", c.get(CONF_CLOSING) or "",
                                    int(c.get(CONF_MAX_LEN) or 1000))
        message = texts.build_message(content, blocks, dt_util.as_local)
        if c.get(CONF_TEMPLATE):
            variables = {**texts.content_variables(content), "default": speech, "default_message": message,
                         "name": self.name}
            speech = self.manager.render(c[CONF_TEMPLATE], variables, speech)[: int(c.get(CONF_MAX_LEN) or 1000)]
        self.preview_speech, self.preview_message = speech, message
        return content, speech, message

    async def async_run(self, scheduled: bool = False, recipients: list[str] | None = None) -> dict[str, Any]:
        c = self.conf
        content, speech, message = await self.async_build()
        result: dict[str, Any] = {"time": dt_util.now().isoformat(), "scheduled": scheduled, "speech": speech,
                                  "calls": [], "message_sent": False}
        empty = content.is_empty if c.get(CONF_TEMPLATE) else content.is_empty_for(list(c.get(CONF_CONTENT) or []))
        if scheduled and c.get(CONF_SKIP_EMPTY) and empty:
            result["status"] = "skipped"
            return self._finish(result)

        action = c.get(CONF_ACTION)
        title = f"📝 {self.name}"
        unanswered = False
        if action in (ACTION_CALL, ACTION_BOTH):
            targets = recipients or [r for r in c.get(CONF_RECIPIENTS) or [] if str(r).strip()]
            if not recipients and c.get(CONF_CALL_GROUP):
                try:
                    targets = await self.async_targets()
                except Exception as err:  # noqa: BLE001
                    result.update(status="error", error=f"Gruppenmitglieder: {err}")
                    return self._finish(result)
            if not targets:
                result.update(status="error", error="Keine Telefonnummer eingestellt")
                return self._finish(result)
            for to in targets:
                attempts = int(c.get(CONF_RETRIES) or 0) + 1
                for attempt in range(1, attempts + 1):
                    call = await self.manager.async_call(c.get(CONF_CALL_CLIENT) or "default", str(to).strip(), speech)
                    call["attempt"] = attempt
                    result["calls"].append(call)
                    self.last_result = {**result, "status": "running"}
                    self.manager.signal()
                    if call["success"] and call["answered"] is not False:
                        break
                    if attempt < attempts:
                        await asyncio.sleep(int(c.get(CONF_RETRY_MIN) or 5) * 60)
                else:
                    unanswered = True

        if action in (ACTION_MESSAGE, ACTION_BOTH) or (
                action == ACTION_CALL and (c.get(CONF_SEND_TEXT) or (unanswered and c.get(CONF_FALLBACK_MSG)))):
            if message.strip():
                result["message_sent"] = await self.manager.async_send(title, message)

        ok_calls = [x for x in result["calls"] if x["success"]]
        if action == ACTION_MESSAGE:
            result["status"] = "ok" if result["message_sent"] else "error"
        elif not ok_calls:
            result["status"] = "error"
            result["error"] = next((x.get("error") for x in result["calls"] if x.get("error")), "Anruf fehlgeschlagen")
        else:
            result["status"] = "unanswered" if unanswered else "ok"
        return self._finish(result)

    async def async_targets(self) -> list[str]:
        """Numbers from the form plus (optionally) everyone in the WhatsApp group, without duplicates."""
        targets = [str(r).strip() for r in self.conf.get(CONF_RECIPIENTS) or [] if str(r).strip()]
        if self.conf.get(CONF_CALL_GROUP):
            targets += await self.manager.async_group_targets()
        seen: list[str] = []
        for t in targets:
            key = "".join(ch for ch in t.split("@")[0] if ch.isdigit()) + ("@lid" if t.endswith("@lid") else "")
            if key not in {"".join(ch for ch in s.split("@")[0] if ch.isdigit()) + ("@lid" if s.endswith("@lid") else "") for s in seen}:
                seen.append(t)
        return seen

    def _finish(self, result: dict[str, Any]) -> dict[str, Any]:
        self.last_result = result
        self.hass.bus.async_fire(EVENT_RUN, {"schedule": self.name, "subentry_id": self.id, **{
            k: v for k, v in result.items() if k != "calls"}, "answered": [x.get("answered") for x in result["calls"]]})
        self.hass.async_create_task(self.manager.async_save())
        self.manager.signal()
        return result
