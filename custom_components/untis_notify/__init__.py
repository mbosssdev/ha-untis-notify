"""Untis Benachrichtigungen: WebUntis reminders via Telegram/WhatsApp/notify and WhatsApp calls that read homework."""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, SUBENTRY_SCHEDULE
from .manager import UntisNotifyManager
from .schedule import Schedule
from .websocket import async_register as async_register_websocket

_LOGGER = logging.getLogger(__name__)
PANEL_URL = "untis-notify"
STATIC_URL = "/untis_notify_static"

PLATFORMS = [Platform.SENSOR, Platform.BUTTON, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type UntisNotifyConfigEntry = ConfigEntry[UntisNotifyManager]

ATTR_ENTRY = "config_entry_id"
ATTR_SCHEDULE = "schedule"
ATTR_TO = "to"
ATTR_MESSAGE = "message"
ATTR_CLIENT = "client_id"
ATTR_WAIT = "wait"

RUN_SCHEMA = vol.Schema({
    vol.Optional(ATTR_ENTRY): cv.string,
    vol.Required(ATTR_SCHEDULE): cv.string,
    vol.Optional(ATTR_TO): vol.All(cv.ensure_list, [cv.string]),
    vol.Optional(ATTR_WAIT, default=False): cv.boolean,
})
CALL_SCHEMA = vol.Schema({
    vol.Optional(ATTR_ENTRY): cv.string,
    vol.Required(ATTR_TO): cv.string,
    vol.Optional(ATTR_MESSAGE): cv.string,
    vol.Optional(ATTR_CLIENT, default="default"): cv.string,
})
ENTRY_SCHEMA = vol.Schema({vol.Optional(ATTR_ENTRY): cv.string})


def _managers(hass: HomeAssistant, call: ServiceCall) -> list[UntisNotifyManager]:
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    if entry_id := call.data.get(ATTR_ENTRY):
        entries = [e for e in entries if e.entry_id == entry_id]
    if not entries:
        raise ServiceValidationError("Kein geladener Eintrag von Untis Benachrichtigungen gefunden.")
    return [e.runtime_data for e in entries]


def _find_schedule(hass: HomeAssistant, call: ServiceCall) -> Schedule:
    wanted = call.data[ATTR_SCHEDULE].strip().lower()
    for manager in _managers(hass, call):
        for schedule in manager.schedules.values():
            if wanted in (schedule.id.lower(), schedule.name.lower()):
                return schedule
    raise ServiceValidationError(f"Ablauf „{call.data[ATTR_SCHEDULE]}“ nicht gefunden.")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def run(call: ServiceCall) -> ServiceResponse:
        schedule = _find_schedule(hass, call)
        if call.data[ATTR_WAIT]:
            return await schedule.async_run(False, call.data.get(ATTR_TO))
        schedule.start(False, call.data.get(ATTR_TO))
        return None

    async def call_now(call: ServiceCall) -> ServiceResponse:
        manager = _managers(hass, call)[0]
        if manager.overview is None:
            await manager.async_refresh()
        text = call.data.get(ATTR_MESSAGE) or manager.overview_speech
        return await manager.async_call(call.data[ATTR_CLIENT], call.data[ATTR_TO], text)

    async def send_overview(call: ServiceCall) -> None:
        for manager in _managers(hass, call):
            await manager.async_refresh()
            await manager.async_send("📝 Übersicht", manager.overview_message)

    async def refresh(call: ServiceCall) -> None:
        for manager in _managers(hass, call):
            await manager.async_refresh()

    hass.services.async_register(DOMAIN, "run", run, schema=RUN_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "call", call_now, schema=CALL_SCHEMA,
                                 supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "send_overview", send_overview, schema=ENTRY_SCHEMA)
    hass.services.async_register(DOMAIN, "refresh", refresh, schema=ENTRY_SCHEMA)
    if "websocket_api" in hass.config.components:
        async_register_websocket(hass)
    return True


async def _async_register_panel(hass: HomeAssistant) -> None:
    """Side panel "Untis" (once, admins only). Skipped when the frontend is not loaded (tests)."""
    if hass.data.get(f"{DOMAIN}_panel") or "frontend" not in hass.config.components:
        return
    hass.data[f"{DOMAIN}_panel"] = True
    try:
        from homeassistant.components import panel_custom  # noqa: PLC0415
        from homeassistant.components.http import StaticPathConfig  # noqa: PLC0415

        folder = Path(__file__).parent / "frontend"
        from homeassistant.loader import async_get_integration  # noqa: PLC0415

        version = str((await async_get_integration(hass, DOMAIN)).version)
        await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(folder), False)])
        await panel_custom.async_register_panel(
            hass, frontend_url_path=PANEL_URL, webcomponent_name="untis-notify-panel",
            module_url=f"{STATIC_URL}/untis-panel.js?v={version}", sidebar_title="Untis",
            sidebar_icon="mdi:school-outline", require_admin=True, config={})
    except Exception as err:  # noqa: BLE001 - the panel is a convenience, never block the setup
        hass.data.pop(f"{DOMAIN}_panel", None)
        _LOGGER.warning("Untis-Seitenleiste konnte nicht registriert werden: %s", err)


async def async_setup_entry(hass: HomeAssistant, entry: UntisNotifyConfigEntry) -> bool:
    await _async_register_panel(hass)
    manager = UntisNotifyManager(hass, entry)
    entry.runtime_data = manager
    await manager.async_start()
    for subentry in entry.subentries.values():
        if subentry.subentry_type == SUBENTRY_SCHEDULE:
            manager.schedules[subentry.subentry_id] = Schedule(manager, subentry)
    await manager.async_refresh()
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
