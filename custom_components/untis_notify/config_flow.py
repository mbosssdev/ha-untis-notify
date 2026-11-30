"""Config + options flow (all settings editable in the UI)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from .const import (
    CALL_MODE_AFTER_SCHOOL,
    CALL_MODE_TIME,
    CHANNEL_NONE,
    CHANNEL_NOTIFY,
    CHANNEL_TELEGRAM,
    CHANNEL_WHATSAPP,
    CHANNELS,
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
    WEEKDAYS,
)


def _opt(key: str, values: dict, required: bool = False):
    """Optional/Required with the current value (or default) as suggested value."""
    value = values.get(key, DEFAULTS.get(key))
    marker = vol.Required if required else vol.Optional
    if value is None or value == "":
        return marker(key)
    return marker(key, default=value) if required else marker(key, description={"suggested_value": value})


def _minutes(max_: int = 60):
    return sel.NumberSelector(sel.NumberSelectorConfig(min=1, max=max_, step=1, mode=sel.NumberSelectorMode.BOX,
                                                       unit_of_measurement="min"))


def _bool(key: str, v: dict):
    return vol.Required(key, default=bool(v.get(key, DEFAULTS.get(key))))


def schema_sources(v: dict) -> vol.Schema:
    return vol.Schema({
        _opt(CONF_TIMETABLE, v, True): sel.EntitySelector(sel.EntitySelectorConfig(domain="calendar")),
        _opt(CONF_HOMEWORK, v): sel.EntitySelector(sel.EntitySelectorConfig(domain=["sensor", "calendar"])),
        _opt(CONF_CHANNEL, v, True): sel.SelectSelector(
            sel.SelectSelectorConfig(options=CHANNELS, translation_key="channel", mode=sel.SelectSelectorMode.LIST)),
    })


def schema_channel(channel: str, v: dict) -> vol.Schema:
    if channel == CHANNEL_TELEGRAM:
        return vol.Schema({
            _opt(CONF_TELEGRAM_ENTRY, v): sel.ConfigEntrySelector(sel.ConfigEntrySelectorConfig(integration="telegram_bot")),
            _opt(CONF_TELEGRAM_CHAT, v): sel.TextSelector(),
        })
    if channel == CHANNEL_WHATSAPP:
        return vol.Schema({
            _opt(CONF_WA_CLIENT, v, True): sel.TextSelector(),
            _opt(CONF_WA_TO, v, True): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.TEL)),
        })
    return vol.Schema({_opt(CONF_NOTIFY_TARGET, v, True): sel.TextSelector()})


def schema_lessons(v: dict) -> vol.Schema:
    return vol.Schema({
        _bool(CONF_BEFORE_START, v): sel.BooleanSelector(),
        _opt(CONF_BEFORE_START_MIN, v, True): _minutes(),
        _bool(CONF_HALF_TIME, v): sel.BooleanSelector(),
        _bool(CONF_BEFORE_END, v): sel.BooleanSelector(),
        _opt(CONF_BEFORE_END_MIN, v, True): _minutes(),
        _bool(CONF_CHANGES, v): sel.BooleanSelector(),
        _bool(CONF_HOMEWORK_MSG, v): sel.BooleanSelector(),
        _opt(CONF_HOMEWORK_MSG_TIME, v, True): sel.TimeSelector(),
    })


def schema_call(v: dict) -> vol.Schema:
    return vol.Schema({
        _bool(CONF_CALL, v): sel.BooleanSelector(),
        _opt(CONF_CALL_TO, v): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.TEL)),
        _opt(CONF_CALL_CLIENT, v, True): sel.TextSelector(),
        _opt(CONF_CALL_MODE, v, True): sel.SelectSelector(sel.SelectSelectorConfig(
            options=[CALL_MODE_AFTER_SCHOOL, CALL_MODE_TIME], translation_key="call_mode", mode=sel.SelectSelectorMode.LIST)),
        _opt(CONF_CALL_OFFSET, v, True): _minutes(180),
        _opt(CONF_CALL_TIME, v, True): sel.TimeSelector(),
        _opt(CONF_CALL_WEEKDAYS, v, True): sel.SelectSelector(sel.SelectSelectorConfig(
            options=WEEKDAYS, multiple=True, translation_key="weekday")),
        _opt(CONF_CALL_DAYS, v, True): sel.NumberSelector(sel.NumberSelectorConfig(
            min=1, max=14, step=1, mode=sel.NumberSelectorMode.BOX)),
        _bool(CONF_INCLUDE_OVERDUE, v): sel.BooleanSelector(),
        _opt(CONF_CALL_GREETING, v): sel.TextSelector(),
        _opt(CONF_CALL_MAX_LEN, v, True): sel.NumberSelector(sel.NumberSelectorConfig(
            min=100, max=1000, step=10, mode=sel.NumberSelectorMode.BOX)),
        _bool(CONF_CALL_SKIP_EMPTY, v): sel.BooleanSelector(),
        _bool(CONF_CALL_SEND_TEXT, v): sel.BooleanSelector(),
    })


def _clean(data: dict) -> dict:
    """Store numbers as int (NumberSelector returns float)."""
    for key in (CONF_BEFORE_START_MIN, CONF_BEFORE_END_MIN, CONF_CALL_OFFSET, CONF_CALL_DAYS, CONF_CALL_MAX_LEN):
        if key in data and data[key] is not None:
            data[key] = int(data[key])
    return data


class _Steps:
    """Shared step logic for config and options flow."""

    _data: dict[str, Any]

    def _finish(self) -> ConfigFlowResult:  # pragma: no cover - overridden
        raise NotImplementedError

    async def _sources(self, step_id: str, user_input: dict | None) -> ConfigFlowResult:
        if user_input is not None:
            self._data.update(user_input)
            if user_input.get(CONF_HOMEWORK) is None:
                self._data.pop(CONF_HOMEWORK, None)
            if self._data[CONF_CHANNEL] == CHANNEL_NONE:
                return await self.async_step_lessons()
            return await self.async_step_channel()
        schema = schema_sources(self._data)
        if step_id == "user":
            schema = vol.Schema({vol.Required(CONF_NAME, default="Stundenplan"): sel.TextSelector()}).extend(schema.schema)
        return self.async_show_form(step_id=step_id, data_schema=schema)  # type: ignore[attr-defined]

    async def async_step_channel(self, user_input: dict | None = None) -> ConfigFlowResult:
        channel = self._data[CONF_CHANNEL]
        if user_input is not None:
            for key in (CONF_TELEGRAM_ENTRY, CONF_TELEGRAM_CHAT, CONF_NOTIFY_TARGET):
                self._data.pop(key, None)
            self._data.update(user_input)
            return await self.async_step_lessons()
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="channel", data_schema=schema_channel(channel, self._data),
            description_placeholders={"channel": channel},
        )

    async def async_step_lessons(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._data.update(_clean(user_input))
            return await self.async_step_call()
        return self.async_show_form(step_id="lessons", data_schema=schema_lessons(self._data))  # type: ignore[attr-defined]

    async def async_step_call(self, user_input: dict | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _clean(user_input)
            if user_input.get(CONF_CALL) and not str(user_input.get(CONF_CALL_TO) or "").strip():
                errors[CONF_CALL_TO] = "call_to_required"
            elif user_input.get(CONF_CALL) and not user_input.get(CONF_CALL_WEEKDAYS):
                errors[CONF_CALL_WEEKDAYS] = "weekday_required"
            else:
                if CONF_CALL_TO not in user_input:
                    self._data.pop(CONF_CALL_TO, None)
                self._data.update(user_input)
                return self._finish()
            self._data.update(user_input)
        return self.async_show_form(step_id="call", data_schema=schema_call(self._data), errors=errors)  # type: ignore[attr-defined]


class UntisNotifyConfigFlow(_Steps, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data = {}

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_TIMETABLE])
            self._abort_if_unique_id_configured()
        return await self._sources("user", user_input)

    def _finish(self) -> ConfigFlowResult:
        title = self._data.pop(CONF_NAME, "Stundenplan")
        return self.async_create_entry(title=title, data={}, options=self._data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return UntisNotifyOptionsFlow()


class UntisNotifyOptionsFlow(_Steps, OptionsFlow):
    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        if not self._data:
            self._data = {**self.config_entry.data, **self.config_entry.options}
        return await self._sources("init", user_input)

    def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self._data)
