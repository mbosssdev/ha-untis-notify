"""Switch per schedule: active yes/no (e.g. off during holidays)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UntisNotifyConfigEntry
from .const import CONF_ENABLED
from .entity import UntisNotifyEntity


async def async_setup_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    manager = entry.runtime_data
    for schedule in manager.schedules.values():
        add([EnabledSwitch(manager, "enabled", schedule)], config_subentry_id=schedule.id)


class EnabledSwitch(UntisNotifyEntity, SwitchEntity):
    _attr_icon = "mdi:calendar-check"

    @property
    def is_on(self) -> bool:
        return bool(self.schedule.conf.get(CONF_ENABLED))

    async def _set(self, value: bool) -> None:
        sub = self.schedule.subentry
        # Updating the subentry reloads the entry, which re-plans everything.
        self.hass.config_entries.async_update_subentry(self.manager.entry, sub, data={**sub.data, CONF_ENABLED: value})

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
