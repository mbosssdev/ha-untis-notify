"""Shared entity base."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_UPDATE
from .manager import UntisNotifyManager
from .schedule import Schedule


class UntisNotifyEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: UntisNotifyManager, key: str, schedule: Schedule | None = None) -> None:
        self.manager = manager
        self.schedule = schedule
        self._attr_translation_key = key
        if schedule is None:
            self._attr_unique_id = f"{manager.entry.entry_id}_{key}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, manager.entry.entry_id)}, name=manager.entry.title,
                manufacturer="Untis Benachrichtigungen", entry_type=DeviceEntryType.SERVICE)
        else:
            self._attr_unique_id = f"{manager.entry.entry_id}_{schedule.id}_{key}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{manager.entry.entry_id}_{schedule.id}")},
                name=f"{manager.entry.title} – {schedule.name}", manufacturer="Untis Benachrichtigungen",
                model="Ablauf", entry_type=DeviceEntryType.SERVICE,
                via_device=(DOMAIN, manager.entry.entry_id))

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(
            self.hass, SIGNAL_UPDATE.format(self.manager.entry.entry_id), self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
