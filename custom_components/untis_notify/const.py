"""Constants for Untis Benachrichtigungen."""

DOMAIN = "untis_notify"
SUBENTRY_SCHEDULE = "schedule"

# ------------------------------------------------------------------ sources
CONF_SOURCE = "source"
SOURCE_UNTIS = "untis"  # own WebUntis login (QR code or password)
SOURCE_ENTITIES = "entities"  # entities of another WebUntis integration
CONF_UNTIS = "untis"  # login data in entry.data: server, school, user, password, key
CONF_TIMETABLE = "timetable_calendar"
CONF_HOMEWORK = "homework_entity"
CONF_EXAMS = "exam_calendar"

# ------------------------------------------------------------------ channel for written messages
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
CONF_ALERT_TARGET = "alert_target"  # notify service/entity for "WhatsApp is down" warnings

# ------------------------------------------------------------------ lesson reminders
CONF_BEFORE_START = "notify_before_start"
CONF_BEFORE_START_MIN = "minutes_before_start"
CONF_ONLY_FIRST = "only_first_lesson"
CONF_ONLY_ROOM_CHANGE = "only_room_change"
CONF_HALF_TIME = "notify_half_time"
CONF_BEFORE_END = "notify_before_end"
CONF_BEFORE_END_MIN = "minutes_before_end"
CONF_ONLY_LAST = "only_last_lesson"
CONF_REMINDER_DAYS = "reminder_weekdays"
CONF_ACTIVE_FROM = "active_from"
CONF_ACTIVE_TO = "active_to"
CONF_IGNORE_SUBJECTS = "ignore_subjects"
CONF_TPL_START_TITLE = "template_start_title"
CONF_TPL_START_MSG = "template_start_message"
CONF_TPL_HALF_TITLE = "template_half_title"
CONF_TPL_HALF_MSG = "template_half_message"
CONF_TPL_END_TITLE = "template_end_title"
CONF_TPL_END_MSG = "template_end_message"

# ------------------------------------------------------------------ timetable changes
CONF_CHANGES = "notify_changes"
CONF_CHANGES_DAYS = "changes_days"
CONF_CHANGES_SILENT_FROM = "changes_quiet_from"
CONF_CHANGES_SILENT_TO = "changes_quiet_to"

# ------------------------------------------------------------------ schedules (subentries)
CONF_NAME = "name"
CONF_ENABLED = "enabled"
CONF_ACTION = "action"
ACTION_CALL = "call"
ACTION_MESSAGE = "message"
ACTION_BOTH = "both"
CONF_RECIPIENTS = "recipients"
CONF_CALL_GROUP = "call_group_members"  # call everyone in the entry's WhatsApp group
CONF_CALL_CLIENT = "call_client"

CONF_TRIGGER = "trigger"
TRIGGER_TIME = "time"
TRIGGER_SCHOOL_END = "school_end"
TRIGGER_SCHOOL_START = "school_start"
TRIGGER_LESSON_END = "lesson_end"
TRIGGER_LESSON_START = "lesson_start"
TRIGGERS = [TRIGGER_SCHOOL_END, TRIGGER_TIME, TRIGGER_SCHOOL_START, TRIGGER_LESSON_END, TRIGGER_LESSON_START]
CONF_TIME = "time"
CONF_OFFSET = "offset_minutes"
CONF_LESSON_NO = "lesson_number"
CONF_WEEKDAYS = "weekdays"
CONF_DAY_CONDITION = "day_condition"
DAY_ALWAYS = "always"
DAY_SCHOOL = "school_day"
DAY_FREE = "free_day"
DAY_SCHOOL_TOMORROW = "school_tomorrow"
DAY_CONDITIONS = [DAY_ALWAYS, DAY_SCHOOL, DAY_FREE, DAY_SCHOOL_TOMORROW]
CONF_FREE_DAY_TIME = "free_day_time"
CONF_NOT_BEFORE = "not_before"
CONF_NOT_AFTER = "not_after"

CONF_CONTENT = "content"
BLOCK_TOMORROW = "plan"
BLOCK_HOMEWORK = "homework"
BLOCK_EXAMS = "exams"
BLOCK_OVERDUE = "overdue"
BLOCK_CHANGES = "changes"
BLOCKS = [BLOCK_HOMEWORK, BLOCK_EXAMS, BLOCK_OVERDUE, BLOCK_TOMORROW, BLOCK_CHANGES]
CONF_PLAN_DAY = "plan_day"
PLAN_TODAY = "today"
PLAN_NEXT = "next_school_day"
CONF_HOMEWORK_DAYS = "homework_days"
CONF_EXAM_DAYS = "exam_days"
CONF_GREETING = "greeting"
CONF_CLOSING = "closing"
CONF_TEMPLATE = "template"
CONF_SKIP_EMPTY = "skip_if_empty"
CONF_SUBJECT_FILTER = "subject_filter"

CONF_MAX_LEN = "max_length"
CONF_RETRIES = "retries"
CONF_RETRY_MIN = "retry_minutes"
CONF_SEND_TEXT = "send_text_too"
CONF_FALLBACK_MSG = "fallback_message"

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SCHOOL_DAYS = ["mon", "tue", "wed", "thu", "fri"]

DEFAULTS = {
    CONF_SOURCE: SOURCE_ENTITIES,
    CONF_CHANNEL: CHANNEL_TELEGRAM,
    CONF_WA_CLIENT: "default",
    CONF_BEFORE_START: True,
    CONF_BEFORE_START_MIN: 5,
    CONF_ONLY_FIRST: False,
    CONF_ONLY_ROOM_CHANGE: False,
    CONF_HALF_TIME: True,
    CONF_BEFORE_END: True,
    CONF_BEFORE_END_MIN: 5,
    CONF_ONLY_LAST: False,
    CONF_REMINDER_DAYS: list(WEEKDAYS),
    CONF_IGNORE_SUBJECTS: [],
    CONF_CHANGES: True,
    CONF_CHANGES_DAYS: 7,
}

SCHEDULE_DEFAULTS = {
    CONF_ENABLED: True,
    CONF_ACTION: ACTION_CALL,
    CONF_RECIPIENTS: [],
    CONF_CALL_GROUP: False,
    CONF_CALL_CLIENT: "default",
    CONF_TRIGGER: TRIGGER_SCHOOL_END,
    CONF_TIME: "15:30:00",
    CONF_OFFSET: 10,
    CONF_LESSON_NO: 1,
    CONF_WEEKDAYS: list(SCHOOL_DAYS),
    CONF_DAY_CONDITION: DAY_SCHOOL,
    CONF_CONTENT: [BLOCK_HOMEWORK, BLOCK_EXAMS, BLOCK_OVERDUE],
    CONF_PLAN_DAY: PLAN_NEXT,
    CONF_HOMEWORK_DAYS: 3,
    CONF_EXAM_DAYS: 7,
    CONF_GREETING: "Hallo, hier ist dein Stundenplan.",
    CONF_CLOSING: "",
    CONF_TEMPLATE: "",
    CONF_SKIP_EMPTY: False,
    CONF_SUBJECT_FILTER: [],
    CONF_MAX_LEN: 1000,
    CONF_RETRIES: 2,
    CONF_RETRY_MIN: 5,
    CONF_SEND_TEXT: True,
    CONF_FALLBACK_MSG: True,
}

REFRESH_MINUTES = 10
SNAPSHOT_DAYS = 14
WA_SERVICE_LIMIT = 300
CALL_END_EVENT = "whatsapp_tts_call_ended"
CALL_END_TIMEOUT = 7 * 60
EVENT_RUN = f"{DOMAIN}_run"
SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"
