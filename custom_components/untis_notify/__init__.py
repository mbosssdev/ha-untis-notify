"""Untis Benachrichtigungen: WebUntis reminders via Telegram/WhatsApp/notify and homework phone calls."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .manager import UntisNotifyManager

PLATFORMS = [Platform.SENSOR, Platform.BUTTON]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type UntisNotifyConfigEntry = ConfigEntry[UntisNotifyManager]

ATTR_ENTRY = "config_entry_id"
ATTR_TO = "to"
ATTR_DAYS = "days"

BASE_SCHEMA = {vol.Optional(ATTR_ENTRY): cv.string}
CALL_SCHEMA = vol.Schema({**BASE_SCHEMA, vol.Optional(ATTR_TO): cv.string,
                          vol.Optional(ATTR_DAYS): vol.All(vol.Coerce(int), vol.Range(min=1, max=14))})
SEND_SCHEMA = vol.Schema({**BASE_SCHEMA, vol.Optional(ATTR_DAYS): vol.All(vol.Coerce(int), vol.Range(min=1, max=14))})
REFRESH_SCHEMA = vol.Schema(BASE_SCHEMA)


def _managers(hass: HomeAssistant, call: ServiceCall) -> list[UntisNotifyManager]:
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    if entry_id := call.data.get(ATTR_ENTRY):
        entries = [e for e in entries if e.entry_id == entry_id]
    if not entries:
        raise ServiceValidationError("Kein geladener Untis-Benachrichtigungen-Eintrag gefunden.")
    return [e.runtime_data for e in entries]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def call_homework(call: ServiceCall) -> None:
        for manager in _managers(hass, call):
            await manager.async_call_homework(call.data.get(ATTR_TO), call.data.get(ATTR_DAYS))

    async def send_homework(call: ServiceCall) -> None:
        for manager in _managers(hass, call):
            await manager.async_send_homework(call.data.get(ATTR_DAYS))

    async def refresh(call: ServiceCall) -> None:
        for manager in _managers(hass, call):
            await manager.async_refresh()

    hass.services.async_register(DOMAIN, "call_homework", call_homework, schema=CALL_SCHEMA)
    hass.services.async_register(DOMAIN, "send_homework", send_homework, schema=SEND_SCHEMA)
    hass.services.async_register(DOMAIN, "refresh", refresh, schema=REFRESH_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry) -> bool:
    manager = UntisNotifyManager(hass, entry)
    entry.runtime_data = manager
    await manager.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: UntisNotifyConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded
