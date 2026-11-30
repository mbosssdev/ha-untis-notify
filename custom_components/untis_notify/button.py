"""Buttons: call now / send homework now."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UntisNotifyConfigEntry
from .entity import UntisNotifyEntity


async def async_setup_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry, add: AddConfigEntryEntitiesCallback) -> None:
    manager = entry.runtime_data
    add([CallButton(manager, "call_now"), SendButton(manager, "send_now")])


class CallButton(UntisNotifyEntity, ButtonEntity):
    _attr_icon = "mdi:phone-outgoing"

    async def async_press(self) -> None:
        await self.manager.async_call_homework()


class SendButton(UntisNotifyEntity, ButtonEntity):
    _attr_icon = "mdi:send"

    async def async_press(self) -> None:
        await self.manager.async_send_homework()
