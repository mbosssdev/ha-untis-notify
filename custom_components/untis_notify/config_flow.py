"""Config flow, options flow (menu) and the subentry flow for schedules ("Abläufe")."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector as sel

from .const import (
    ACTION_BOTH,
    ACTION_CALL,
    ACTION_MESSAGE,
    BLOCKS,
    CHANNEL_NONE,
    CHANNEL_TELEGRAM,
    CHANNEL_WHATSAPP,
    CHANNELS,
    CONF_ACTION,
    CONF_ACTIVE_FROM,
    CONF_ACTIVE_TO,
    CONF_BEFORE_END,
    CONF_BEFORE_END_MIN,
    CONF_BEFORE_START,
    CONF_BEFORE_START_MIN,
    CONF_CALL_CLIENT,
    CONF_CHANGES,
    CONF_CHANGES_DAYS,
    CONF_CHANGES_SILENT_FROM,
    CONF_CHANGES_SILENT_TO,
    CONF_CHANNEL,
    CONF_CLOSING,
    CONF_CONTENT,
    CONF_DAY_CONDITION,
    CONF_ENABLED,
    CONF_EXAM_DAYS,
    CONF_EXAMS,
    CONF_FALLBACK_MSG,
    CONF_FREE_DAY_TIME,
    CONF_GREETING,
    CONF_HALF_TIME,
    CONF_HOMEWORK,
    CONF_HOMEWORK_DAYS,
    CONF_IGNORE_SUBJECTS,
    CONF_LESSON_NO,
    CONF_MAX_LEN,
    CONF_NAME,
    CONF_NOT_AFTER,
    CONF_NOT_BEFORE,
    CONF_NOTIFY_TARGET,
    CONF_OFFSET,
    CONF_ONLY_FIRST,
    CONF_ONLY_LAST,
    CONF_ONLY_ROOM_CHANGE,
    CONF_PLAN_DAY,
    CONF_RECIPIENTS,
    CONF_REMINDER_DAYS,
    CONF_RETRIES,
    CONF_RETRY_MIN,
    CONF_SEND_TEXT,
    CONF_SKIP_EMPTY,
    CONF_SUBJECT_FILTER,
    CONF_TELEGRAM_CHAT,
    CONF_TELEGRAM_ENTRY,
    CONF_TEMPLATE,
    CONF_TIME,
    CONF_TIMETABLE,
    CONF_TPL_END_MSG,
    CONF_TPL_END_TITLE,
    CONF_TPL_HALF_MSG,
    CONF_TPL_HALF_TITLE,
    CONF_TPL_START_MSG,
    CONF_TPL_START_TITLE,
    CONF_TRIGGER,
    CONF_WA_CLIENT,
    CONF_WA_TO,
    CONF_WEEKDAYS,
    DAY_CONDITIONS,
    DEFAULTS,
    DOMAIN,
    PLAN_NEXT,
    PLAN_TODAY,
    SCHEDULE_DEFAULTS,
    SUBENTRY_SCHEDULE,
    TRIGGERS,
    WEEKDAYS,
)

INT_KEYS = (CONF_BEFORE_START_MIN, CONF_BEFORE_END_MIN, CONF_CHANGES_DAYS, CONF_OFFSET, CONF_LESSON_NO,
            CONF_HOMEWORK_DAYS, CONF_EXAM_DAYS, CONF_MAX_LEN, CONF_RETRIES, CONF_RETRY_MIN)
OPTIONAL_TEXT = (CONF_HOMEWORK, CONF_EXAMS, CONF_TELEGRAM_ENTRY, CONF_TELEGRAM_CHAT, CONF_NOTIFY_TARGET,
                 CONF_ACTIVE_FROM, CONF_ACTIVE_TO, CONF_CHANGES_SILENT_FROM, CONF_CHANGES_SILENT_TO,
                 CONF_TPL_START_TITLE, CONF_TPL_START_MSG, CONF_TPL_HALF_TITLE, CONF_TPL_HALF_MSG,
                 CONF_TPL_END_TITLE, CONF_TPL_END_MSG, CONF_FREE_DAY_TIME, CONF_NOT_BEFORE, CONF_NOT_AFTER,
                 CONF_GREETING, CONF_CLOSING, CONF_TEMPLATE)


# ---------------------------------------------------------------- selectors


def _num(min_: int, max_: int, unit: str | None = None, step: int = 1):
    config: dict = {"min": min_, "max": max_, "step": step, "mode": sel.NumberSelectorMode.BOX}
    if unit:
        config["unit_of_measurement"] = unit
    return sel.NumberSelector(sel.NumberSelectorConfig(**config))


def _select(options: list[str], key: str, multiple: bool = False, dropdown: bool = False):
    return sel.SelectSelector(sel.SelectSelectorConfig(
        options=options, translation_key=key, multiple=multiple,
        mode=sel.SelectSelectorMode.DROPDOWN if dropdown or multiple else sel.SelectSelectorMode.LIST))


TEXT = sel.TextSelector()
MULTILINE = sel.TextSelector(sel.TextSelectorConfig(multiline=True))
TEXT_LIST = sel.TextSelector(sel.TextSelectorConfig(multiple=True))
TEMPLATE = sel.TemplateSelector()
TIME = sel.TimeSelector()
BOOL = sel.BooleanSelector()


def _field(key: str, v: dict, required: bool = False):
    """Field with the current value pre-filled (default for required, suggestion for optional)."""
    value = v.get(key)
    if required:
        return vol.Required(key) if value in (None, "") else vol.Required(key, default=value)
    if value in (None, "", []):
        return vol.Optional(key)
    return vol.Optional(key, description={"suggested_value": value})


def _flatten(user_input: dict) -> dict:
    """Merge section dicts into one flat dict and clean the values."""
    flat: dict[str, Any] = {}
    for key, value in user_input.items():
        if isinstance(value, dict):
            flat.update(value)
        else:
            flat[key] = value
    for key in INT_KEYS:
        if flat.get(key) is not None:
            flat[key] = int(flat[key])
    return flat


def _merge(data: dict, new: dict, keys) -> dict:
    """Apply a form result: optional fields missing from the input are removed."""
    out = {**data}
    for key in keys:
        if key in new:
            out[key] = new[key]
        elif key in OPTIONAL_TEXT or key in (CONF_IGNORE_SUBJECTS, CONF_SUBJECT_FILTER, CONF_RECIPIENTS):
            out.pop(key, None)
    return out


def _keys(schema: vol.Schema) -> list[str]:
    keys: list[str] = []
    for marker, value in schema.schema.items():
        if isinstance(value, section):
            keys.extend(str(k) for k in value.schema.schema)
        else:
            keys.append(str(marker))
    return keys


# ---------------------------------------------------------------- main entry schemas


def schema_sources(v: dict) -> vol.Schema:
    return vol.Schema({
        _field(CONF_TIMETABLE, v, True): sel.EntitySelector(sel.EntitySelectorConfig(domain="calendar")),
        _field(CONF_HOMEWORK, v): sel.EntitySelector(sel.EntitySelectorConfig(domain=["sensor", "calendar"])),
        _field(CONF_EXAMS, v): sel.EntitySelector(sel.EntitySelectorConfig(domain="calendar")),
        _field(CONF_CHANNEL, v, True): _select(CHANNELS, "channel"),
    })


def schema_channel(channel: str, v: dict) -> vol.Schema:
    if channel == CHANNEL_TELEGRAM:
        return vol.Schema({
            _field(CONF_TELEGRAM_ENTRY, v): sel.ConfigEntrySelector(sel.ConfigEntrySelectorConfig(integration="telegram_bot")),
            _field(CONF_TELEGRAM_CHAT, v): TEXT,
        })
    if channel == CHANNEL_WHATSAPP:
        return vol.Schema({
            _field(CONF_WA_CLIENT, v, True): TEXT,
            _field(CONF_WA_TO, v, True): TEXT,
        })
    return vol.Schema({_field(CONF_NOTIFY_TARGET, v, True): TEXT})


def schema_reminders(v: dict) -> vol.Schema:
    return vol.Schema({
        _field(CONF_BEFORE_START, v, True): BOOL,
        _field(CONF_BEFORE_START_MIN, v, True): _num(1, 60, "min"),
        _field(CONF_ONLY_FIRST, v, True): BOOL,
        _field(CONF_ONLY_ROOM_CHANGE, v, True): BOOL,
        _field(CONF_HALF_TIME, v, True): BOOL,
        _field(CONF_BEFORE_END, v, True): BOOL,
        _field(CONF_BEFORE_END_MIN, v, True): _num(1, 60, "min"),
        _field(CONF_ONLY_LAST, v, True): BOOL,
        vol.Required("filters"): section(vol.Schema({
            _field(CONF_REMINDER_DAYS, v, True): _select(WEEKDAYS, "weekday", multiple=True),
            _field(CONF_ACTIVE_FROM, v): TIME,
            _field(CONF_ACTIVE_TO, v): TIME,
            _field(CONF_IGNORE_SUBJECTS, v): TEXT_LIST,
        }), {"collapsed": True}),
        vol.Required("templates"): section(vol.Schema({
            _field(CONF_TPL_START_TITLE, v): TEMPLATE,
            _field(CONF_TPL_START_MSG, v): TEMPLATE,
            _field(CONF_TPL_HALF_TITLE, v): TEMPLATE,
            _field(CONF_TPL_HALF_MSG, v): TEMPLATE,
            _field(CONF_TPL_END_TITLE, v): TEMPLATE,
            _field(CONF_TPL_END_MSG, v): TEMPLATE,
        }), {"collapsed": True}),
    })


def schema_changes(v: dict) -> vol.Schema:
    return vol.Schema({
        _field(CONF_CHANGES, v, True): BOOL,
        _field(CONF_CHANGES_DAYS, v, True): _num(1, 14, "d"),
        _field(CONF_CHANGES_SILENT_FROM, v): TIME,
        _field(CONF_CHANGES_SILENT_TO, v): TIME,
    })


# ---------------------------------------------------------------- schedule schema


def schema_schedule(v: dict, with_name: bool) -> vol.Schema:
    base: dict = {}
    if with_name:
        base[_field(CONF_NAME, v, True)] = TEXT
    base.update({
        _field(CONF_ENABLED, v, True): BOOL,
        _field(CONF_ACTION, v, True): _select([ACTION_CALL, ACTION_MESSAGE, ACTION_BOTH], "action"),
        _field(CONF_RECIPIENTS, v): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.TEL, multiple=True)),
        vol.Required("when"): section(vol.Schema({
            _field(CONF_TRIGGER, v, True): _select(TRIGGERS, "trigger", dropdown=True),
            _field(CONF_TIME, v, True): TIME,
            _field(CONF_OFFSET, v, True): _num(-600, 720, "min"),
            _field(CONF_LESSON_NO, v, True): _num(1, 16),
            _field(CONF_WEEKDAYS, v, True): _select(WEEKDAYS, "weekday", multiple=True),
            _field(CONF_DAY_CONDITION, v, True): _select(DAY_CONDITIONS, "day_condition", dropdown=True),
            _field(CONF_FREE_DAY_TIME, v): TIME,
            _field(CONF_NOT_BEFORE, v): TIME,
            _field(CONF_NOT_AFTER, v): TIME,
        }), {"collapsed": False}),
        vol.Required("content_section"): section(vol.Schema({
            _field(CONF_CONTENT, v, True): _select(BLOCKS, "content", multiple=True),
            _field(CONF_HOMEWORK_DAYS, v, True): _num(1, 14, "d"),
            _field(CONF_EXAM_DAYS, v, True): _num(1, 60, "d"),
            _field(CONF_PLAN_DAY, v, True): _select([PLAN_NEXT, PLAN_TODAY], "plan_day"),
            _field(CONF_SUBJECT_FILTER, v): TEXT_LIST,
            _field(CONF_GREETING, v): TEXT,
            _field(CONF_CLOSING, v): TEXT,
            _field(CONF_SKIP_EMPTY, v, True): BOOL,
            _field(CONF_TEMPLATE, v): TEMPLATE,
        }), {"collapsed": False}),
        vol.Required("call_section"): section(vol.Schema({
            _field(CONF_CALL_CLIENT, v, True): TEXT,
            _field(CONF_MAX_LEN, v, True): _num(100, 1000, None, 10),
            _field(CONF_RETRIES, v, True): _num(0, 5),
            _field(CONF_RETRY_MIN, v, True): _num(1, 60, "min"),
            _field(CONF_SEND_TEXT, v, True): BOOL,
            _field(CONF_FALLBACK_MSG, v, True): BOOL,
        }), {"collapsed": True}),
    })
    return vol.Schema(base)


def validate_schedule(data: dict) -> dict[str, str]:
    errors: dict[str, str] = {}
    if data.get(CONF_ACTION) in (ACTION_CALL, ACTION_BOTH) and not [r for r in data.get(CONF_RECIPIENTS) or [] if r.strip()]:
        errors["base"] = "recipient_required"
    elif not data.get(CONF_WEEKDAYS):
        errors["base"] = "weekday_required"
    elif not data.get(CONF_CONTENT) and not data.get(CONF_TEMPLATE):
        errors["base"] = "content_required"
    return errors


# ---------------------------------------------------------------- flows


class UntisNotifyConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 2

    def __init__(self) -> None:
        self._data: dict[str, Any] = {**DEFAULTS}
        self._title = "Stundenplan"

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_SCHEDULE: ScheduleSubentryFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return UntisNotifyOptionsFlow()

    async def async_step_hassio(self, discovery_info: Any) -> ConfigFlowResult:
        """The WhatsApp (TTS Calls) add-on announced itself. Offer the setup once."""
        if self._async_current_entries(include_ignore=True):
            return self.async_abort(reason="already_configured")
        await self.async_set_unique_id("addon_discovery")
        self._abort_if_unique_id_configured()
        return await self.async_step_hassio_confirm()

    async def async_step_hassio_confirm(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_user()
        self._set_confirm_only()
        return self.async_show_form(step_id="hassio_confirm")

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_TIMETABLE])
            self._abort_if_unique_id_configured()
            self._title = user_input.pop(CONF_NAME)
            self._data = _merge(self._data, user_input, _keys(schema_sources({})))
            if self._data[CONF_CHANNEL] == CHANNEL_NONE:
                return await self.async_step_first_call()
            return await self.async_step_channel()
        schema = vol.Schema({vol.Required(CONF_NAME, default="Stundenplan"): TEXT}).extend(
            schema_sources(self._data).schema)
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_channel(self, user_input: dict | None = None) -> ConfigFlowResult:
        schema = schema_channel(self._data[CONF_CHANNEL], self._data)
        if user_input is not None:
            self._data = _merge(self._data, user_input, _keys(schema))
            return await self.async_step_first_call()
        return self.async_show_form(step_id="channel", data_schema=schema,
                                    description_placeholders={"channel": self._data[CONF_CHANNEL]})

    async def async_step_first_call(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Optionally create a first schedule: call after school with homework."""
        if user_input is not None:
            subentries: list[ConfigSubentryData] = []
            if number := str(user_input.get("phone") or "").strip():
                data = {**SCHEDULE_DEFAULTS, CONF_RECIPIENTS: [number],
                        CONF_OFFSET: int(user_input.get(CONF_OFFSET, 10))}
                subentries.append(ConfigSubentryData(data=data, subentry_type=SUBENTRY_SCHEDULE,
                                                     title="Hausübungen am Heimweg", unique_id=None))
            return self.async_create_entry(title=self._title, data={}, options=self._data, subentries=subentries)
        return self.async_show_form(step_id="first_call", data_schema=vol.Schema({
            vol.Optional("phone"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.TEL)),
            vol.Required(CONF_OFFSET, default=10): _num(-120, 600, "min"),
        }))


class UntisNotifyOptionsFlow(OptionsFlow):
    """Menu with the main settings. Schedules are edited as subentries (⋮ on the entry)."""

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    def _load(self) -> None:
        if not self._data:
            self._data = {**DEFAULTS, **self.config_entry.data, **self.config_entry.options}

    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        self._load()
        return self.async_show_menu(step_id="init", menu_options=["sources", "reminders", "changes", "save"])

    async def async_step_save(self, user_input: dict | None = None) -> ConfigFlowResult:
        return self.async_create_entry(data=self._data)

    async def async_step_sources(self, user_input: dict | None = None) -> ConfigFlowResult:
        self._load()
        schema = schema_sources(self._data)
        if user_input is not None:
            self._data = _merge(self._data, user_input, _keys(schema))
            if self._data[CONF_CHANNEL] == CHANNEL_NONE:
                return await self.async_step_init()
            return await self.async_step_channel()
        return self.async_show_form(step_id="sources", data_schema=schema)

    async def async_step_channel(self, user_input: dict | None = None) -> ConfigFlowResult:
        schema = schema_channel(self._data[CONF_CHANNEL], self._data)
        if user_input is not None:
            self._data = _merge(self._data, user_input, _keys(schema))
            return await self.async_step_init()
        return self.async_show_form(step_id="channel", data_schema=schema,
                                    description_placeholders={"channel": self._data[CONF_CHANNEL]})

    async def async_step_reminders(self, user_input: dict | None = None) -> ConfigFlowResult:
        self._load()
        schema = schema_reminders(self._data)
        if user_input is not None:
            self._data = _merge(self._data, _flatten(user_input), _keys(schema))
            return await self.async_step_init()
        return self.async_show_form(step_id="reminders", data_schema=schema)

    async def async_step_changes(self, user_input: dict | None = None) -> ConfigFlowResult:
        self._load()
        schema = schema_changes(self._data)
        if user_input is not None:
            self._data = _merge(self._data, _flatten(user_input), _keys(schema))
            return await self.async_step_init()
        return self.async_show_form(step_id="changes", data_schema=schema)


class ScheduleSubentryFlow(ConfigSubentryFlow):
    """Add / edit a schedule (call or message at a chosen moment)."""

    async def async_step_user(self, user_input: dict | None = None) -> SubentryFlowResult:
        data = {**SCHEDULE_DEFAULTS, CONF_NAME: "Hausübungen am Heimweg"}
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _merge(data, _flatten(user_input), _keys(schema_schedule(data, True)))
            if not (errors := validate_schedule(data)):
                title = data.pop(CONF_NAME)
                return self.async_create_entry(title=title, data=data)
        return self.async_show_form(step_id="user", data_schema=schema_schedule(data, True), errors=errors)

    async def async_step_reconfigure(self, user_input: dict | None = None) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        data = {**SCHEDULE_DEFAULTS, **subentry.data, CONF_NAME: subentry.title}
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _merge(data, _flatten(user_input), _keys(schema_schedule(data, True)))
            if not (errors := validate_schedule(data)):
                title = data.pop(CONF_NAME)
                return self.async_update_and_abort(self._get_entry(), subentry, title=title, data=data)
        return self.async_show_form(step_id="reconfigure", data_schema=schema_schedule(data, True), errors=errors)
