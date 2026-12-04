"""Sensors: overview of homework/exams, per schedule next run and last result."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UntisNotifyConfigEntry
from .entity import UntisNotifyEntity


async def async_setup_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    manager = entry.runtime_data
    add([HomeworkSensor(manager, "homework"), ExamSensor(manager, "exams"), WhatsappSensor(manager, "whatsapp")])
    for schedule in manager.schedules.values():
        add([NextRunSensor(manager, "next_run", schedule), LastResultSensor(manager, "last_result", schedule)],
            config_subentry_id=schedule.id)


class HomeworkSensor(UntisNotifyEntity, SensorEntity):
    _attr_icon = "mdi:notebook-edit-outline"

    @property
    def native_value(self) -> int | None:
        return len(self.manager.overview.homework) if self.manager.overview else None

    @property
    def extra_state_attributes(self) -> dict:
        o = self.manager.overview
        if not o:
            return {}
        return {
            "speech": self.manager.overview_speech,
            "message": self.manager.overview_message,
            "overdue": len(o.overdue),
            "items": [{"due": h.due.isoformat(), "subject": o.name(h.subject), "text": h.text} for h in o.homework],
        }


class ExamSensor(UntisNotifyEntity, SensorEntity):
    _attr_icon = "mdi:school-outline"

    @property
    def native_value(self) -> int | None:
        return len(self.manager.overview.exams) if self.manager.overview else None

    @property
    def extra_state_attributes(self) -> dict:
        o = self.manager.overview
        if not o:
            return {}
        return {"items": [{"date": e.day.isoformat(), "subject": o.name(e.subject), "text": e.text} for e in o.exams]}


class WhatsappSensor(UntisNotifyEntity, SensorEntity):
    """Is WhatsApp connected? (only meaningful when this entry uses WhatsApp)"""

    _attr_icon = "mdi:whatsapp"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["connected", "pairing", "logged_out", "reconnecting", "connecting", "restarting",
                     "disconnected", "recovery_paused", "unreachable", "no_addon", "unknown"]

    @property
    def native_value(self):
        state = self.manager.whatsapp_state
        return state if state in self._attr_options else (None if state is None else "unknown")


class NextRunSensor(UntisNotifyEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:calendar-clock"

    @property
    def native_value(self):
        return self.schedule.next_run


class LastResultSensor(UntisNotifyEntity, SensorEntity):
    _attr_icon = "mdi:phone-check"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ok", "error", "unanswered", "skipped", "running"]

    @property
    def native_value(self):
        return self.schedule.last_result.get("status") if self.schedule.last_result else None

    @property
    def extra_state_attributes(self) -> dict:
        r = self.schedule.last_result or {}
        return {
            "time": r.get("time"),
            "speech": r.get("speech"),
            "message_sent": r.get("message_sent"),
            "error": r.get("error"),
            "calls": [{k: v for k, v in c.items() if k != "spoken"} for c in r.get("calls", [])],
        }
