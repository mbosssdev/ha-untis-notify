"""Sensors: homework overview, next call, last call."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UntisNotifyConfigEntry
from .entity import UntisNotifyEntity


async def async_setup_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry, add: AddConfigEntryEntitiesCallback) -> None:
    manager = entry.runtime_data
    add([HomeworkSensor(manager, "homework"), NextCallSensor(manager, "next_call"), LastCallSensor(manager, "last_call")])


class HomeworkSensor(UntisNotifyEntity, SensorEntity):
    _attr_icon = "mdi:notebook-edit-outline"

    @property
    def native_value(self) -> int:
        return len(self.manager.homework_upcoming)

    @property
    def extra_state_attributes(self) -> dict:
        names = self.manager.names
        return {
            "speech": self.manager.homework_speech,
            "message": self.manager.homework_text,
            "overdue": len(self.manager.homework_overdue),
            "items": [
                {"due": h.due.isoformat(), "subject": names.get(h.subject, h.subject), "text": h.text}
                for h in self.manager.homework_upcoming
            ],
        }


class NextCallSensor(UntisNotifyEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:phone-clock"

    @property
    def native_value(self):
        return self.manager.next_call


class LastCallSensor(UntisNotifyEntity, SensorEntity):
    _attr_icon = "mdi:phone-check"

    @property
    def native_value(self):
        if not self.manager.last_call:
            return None
        return "ok" if self.manager.last_call.get("success") else "fehler"

    @property
    def extra_state_attributes(self) -> dict:
        return dict(self.manager.last_call)
