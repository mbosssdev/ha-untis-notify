"""Constants for Untis Benachrichtigungen."""

DOMAIN = "untis_notify"

# --- sources
CONF_TIMETABLE = "timetable_calendar"
CONF_HOMEWORK = "homework_entity"

# --- channel for written messages
CONF_CHANNEL = "channel"
CHANNEL_TELEGRAM = "telegram"
CHANNEL_WHATSAPP = "whatsapp"
CHANNEL_NOTIFY = "notify"
CHANNEL_NONE = "none"
CHANNELS = [CHANNEL_TELEGRAM, CHANNEL_WHATSAPP, CHANNEL_NOTIFY, CHANNEL_NONE]

CONF_TELEGRAM_ENTRY = "telegram_config_entry"
CONF_TELEGRAM_CHAT = "telegram_chat_id"
CONF_WA_CLIENT = "whatsapp_client"
CONF_WA_TO = "whatsapp_to"
CONF_NOTIFY_TARGET = "notify_target"

# --- lesson notifications
CONF_BEFORE_START = "notify_before_start"
CONF_BEFORE_START_MIN = "minutes_before_start"
CONF_HALF_TIME = "notify_half_time"
CONF_BEFORE_END = "notify_before_end"
CONF_BEFORE_END_MIN = "minutes_before_end"
CONF_CHANGES = "notify_changes"
CONF_HOMEWORK_MSG = "homework_message"
CONF_HOMEWORK_MSG_TIME = "homework_message_time"

# --- homework call
CONF_CALL = "call_enabled"
CONF_CALL_MODE = "call_mode"
CALL_MODE_TIME = "time"
CALL_MODE_AFTER_SCHOOL = "after_school"
CONF_CALL_TIME = "call_time"
CONF_CALL_OFFSET = "call_after_school_minutes"
CONF_CALL_WEEKDAYS = "call_weekdays"
CONF_CALL_TO = "call_to"
CONF_CALL_CLIENT = "call_client"
CONF_CALL_DAYS = "homework_days"
CONF_CALL_MAX_LEN = "call_max_length"
CONF_CALL_GREETING = "call_greeting"
CONF_CALL_SKIP_EMPTY = "call_skip_if_empty"
CONF_CALL_SEND_TEXT = "call_send_text"
CONF_INCLUDE_OVERDUE = "include_overdue"

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

DEFAULTS = {
    CONF_CHANNEL: CHANNEL_TELEGRAM,
    CONF_WA_CLIENT: "default",
    CONF_BEFORE_START: True,
    CONF_BEFORE_START_MIN: 5,
    CONF_HALF_TIME: True,
    CONF_BEFORE_END: True,
    CONF_BEFORE_END_MIN: 5,
    CONF_CHANGES: True,
    CONF_HOMEWORK_MSG: False,
    CONF_HOMEWORK_MSG_TIME: "17:00:00",
    CONF_CALL: False,
    CONF_CALL_MODE: CALL_MODE_AFTER_SCHOOL,
    CONF_CALL_TIME: "15:30:00",
    CONF_CALL_OFFSET: 10,
    CONF_CALL_WEEKDAYS: ["mon", "tue", "wed", "thu", "fri"],
    CONF_CALL_CLIENT: "default",
    CONF_CALL_DAYS: 3,
    CONF_CALL_MAX_LEN: 300,
    CONF_CALL_GREETING: "Hallo, hier ist dein Stundenplan.",
    CONF_CALL_SKIP_EMPTY: False,
    CONF_CALL_SEND_TEXT: True,
    CONF_INCLUDE_OVERDUE: True,
}

REFRESH_MINUTES = 10
SNAPSHOT_DAYS = 7
EVENT_CALL = f"{DOMAIN}_call"
SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"
