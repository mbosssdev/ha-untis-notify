"""Buttons: run a schedule now, send the overview."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UntisNotifyConfigEntry
from .entity import UntisNotifyEntity


async def async_setup_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    manager = entry.runtime_data
    add([SendOverviewButton(manager, "send_overview")])
    for schedule in manager.schedules.values():
        add([RunButton(manager, "run_now", schedule)], config_subentry_id=schedule.id)


class RunButton(UntisNotifyEntity, ButtonEntity):
    _attr_icon = "mdi:play"

    async def async_press(self) -> None:
        self.schedule.start()


class SendOverviewButton(UntisNotifyEntity, ButtonEntity):
    _attr_icon = "mdi:send"

    async def async_press(self) -> None:
        await self.manager.async_refresh()
        await self.manager.async_send("📝 Übersicht", self.manager.overview_message)
