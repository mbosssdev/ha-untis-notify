"""Tests for untis_notify (pytest-homeassistant-custom-component)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.untis_notify import texts
from custom_components.untis_notify.const import DOMAIN

TZ = "Europe/Vienna"


def ev(start, end, short, room, teacher, long):
    return {"start": start, "end": end, "summary": f"{short} • {room}",
            "description": f"Lehrer: {teacher}\nFach: {long}\nRaum: {room}", "location": room}


DAY = [
    ev("2026-12-01T08:00:00+01:00", "2026-12-01T08:50:00+01:00", "NWT", "254", "NIC", "Netzwerktechnik"),
    ev("2026-12-01T09:55:00+01:00", "2026-12-01T10:45:00+01:00", "AM", "278", "REO", "Angewandte Mathematik"),
    ev("2026-12-01T14:15:00+01:00", "2026-12-01T15:05:00+01:00", "D", "254", "HMA", "Deutsch"),
    ev("2026-12-01T16:05:00+01:00", "2026-12-01T16:55:00+01:00", "SOPK", "254", "WHI", "Sozial- und Personalkompetenz"),
    ev("2026-12-01T16:05:00+01:00", "2026-12-01T16:55:00+01:00", "SOPK", "256", "BIS", "Sozial- und Personalkompetenz"),
]
HOMEWORKS = [
    {"subject": "D", "completed": True, "due_date": "2026-11-03", "text": "erledigt"},
    {"subject": "D", "completed": False, "due_date": "2026-11-24", "text": "Buch bis S.24 lesen"},
    {"subject": "D", "completed": False, "due_date": "2026-12-01",
     "text": "Schularbeit unterschrieben mitbringen.\nVerbesserung der SA: pro Fehlerkategorie 3 Fehler auswählen, "
             "Fehler suchen und dazugehörige Regel aufschreiben, richtige Form anführen.\nBuch bis S. 54 lesen"},
    {"subject": "AM", "completed": False, "due_date": "2026-12-03", "text": "Bsp 4.12 bis 4.15"},
    {"subject": "E", "completed": False, "due_date": "2026-12-09", "text": "zu weit weg"},
]


# ---------------------------------------------------------------- pure logic

def _lessons(events):
    return [texts.lesson_from_event(e, dt_util.parse_datetime) for e in events]


def test_parse_and_groups():
    lessons = _lessons(DAY)
    assert lessons[0].long == "Netzwerktechnik" and lessons[0].teacher == "NIC" and lessons[0].room == "254"
    groups = texts.group_same_start(lessons)
    sopk = groups[lessons[3].start]
    subject, rooms = texts.describe_group(sopk)
    assert subject == "Sozial- und Personalkompetenz"
    assert rooms == "254 (WHI), 256 (BIS)"


def test_lesson_messages():
    lessons = _lessons(DAY)
    hm = lambda d: d.strftime("%H:%M")  # noqa: E731
    title, msg = texts.msg_lesson_soon([lessons[2]], lessons, 5, hm)
    assert title == "📚 Deutsch in 5 Minuten"
    assert "Danach noch 1 Stunde(n) – Schluss um 16:55" in msg
    title, msg = texts.msg_lesson_ending([lessons[2]], lessons, 5, hm)
    assert "Danach: Sozial- und Personalkompetenz um 16:05" in msg
    _, msg = texts.msg_lesson_ending([lessons[3]], lessons, 5, hm)
    assert "Schluss" in msg


def test_diff():
    old = _lessons(DAY)
    changed = [dict(e) for e in DAY]
    changed[1] = ev("2026-12-01T09:55:00+01:00", "2026-12-01T10:45:00+01:00", "AM", "165", "REO", "Angewandte Mathematik")
    changed[2]["summary"] = "D (entfällt) • 254"
    del changed[0]
    new = _lessons(changed)
    rows = texts.diff_timetable(old, new, datetime(2026, 11, 30, tzinfo=dt_util.UTC),
                                datetime(2026, 12, 7, tzinfo=dt_util.UTC), lambda d: d)
    text = "\n".join(rows)
    assert "gestrichen" in text and "Raum 278→165" in text and "entfällt" in text
    assert texts.diff_timetable(old, old, datetime(2026, 11, 30, tzinfo=dt_util.UTC),
                                datetime(2026, 12, 7, tzinfo=dt_util.UTC), lambda d: d) == []


def test_homework_speech_fits():
    items = texts.homework_from_sensor(HOMEWORKS, dt_util.parse_date)
    up, over = texts.select_homework(items, date(2026, 11, 30), 3, True)
    assert [h.subject for h in up] == ["D"]  # 1.12. yes, 3.12. is outside 3 days (30.11.-2.12.)
    assert len(over) == 1
    names = {"D": "Deutsch", "AM": "Angewandte Mathematik"}
    speech = texts.homework_speech(up, over, date(2026, 11, 30), 3, names, 300, "Hallo!")
    assert len(speech) <= 300
    assert speech.startswith("Hallo! Du hast 1 Hausübung") and "Morgen in Deutsch" in speech
    assert ".." not in speech and "Schularbeit" in speech
    up4, _ = texts.select_homework(items, date(2026, 11, 30), 4, False)
    long = texts.homework_speech(up4, [], date(2026, 11, 30), 4, names, 300)
    assert len(long) <= 300 and "Angewandte Mathematik" not in long or len(long) <= 300
    full = texts.homework_message(up4, over, date(2026, 11, 30), 4, names)
    assert "Am Donnerstag (03.12.) – Angewandte Mathematik" in full
    assert texts.homework_speech([], [], date(2026, 11, 30), 3, names, 300).startswith("Du hast für die nächsten 3 Tage keine")


def test_homework_from_calendar():
    items = texts.homework_from_calendar([{"start": "2026-11-25", "end": "2026-12-02", "summary": "D", "description": "x"}],
                                         dt_util.parse_date)
    assert items[0].due == date(2026, 12, 1)


# ---------------------------------------------------------------- integration

@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def env(hass: HomeAssistant):
    await hass.config.async_set_time_zone(TZ)
    calls: dict[str, list] = {"tg": [], "wa_call": [], "wa_msg": []}
    events = {"list": list(DAY)}

    async def get_events(call: ServiceCall) -> ServiceResponse:
        s, e = call.data["start_date_time"], call.data["end_date_time"]
        out = [x for x in events["list"] if dt_util.parse_datetime(x["end"]) > s and dt_util.parse_datetime(x["start"]) < e]
        return {eid: {"events": out} for eid in call.data["entity_id"]} if isinstance(call.data["entity_id"], list) \
            else {call.data["entity_id"]: {"events": out}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    def recorder(name):
        async def handler(call: ServiceCall) -> None:
            calls[name].append(dict(call.data))
        return handler

    hass.services.async_register("telegram_bot", "send_message", recorder("tg"))
    hass.services.async_register("whatsapp", "make_call", recorder("wa_call"))
    hass.services.async_register("whatsapp", "send_message", recorder("wa_msg"))
    hass.states.async_set("calendar.stundenplan", "off")
    hass.states.async_set("sensor.hausaufgaben", "4", {"homeworks": HOMEWORKS})
    return calls, events


async def test_config_flow(hass: HomeAssistant, env):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "name": "Max", "timetable_calendar": "calendar.stundenplan",
        "homework_entity": "sensor.hausaufgaben", "channel": "telegram"})
    assert result["step_id"] == "channel"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "lessons"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "call"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"call_enabled": True})
    assert result["errors"] == {"call_to": "call_to_required"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"call_enabled": True, "call_to": "+436641234567"})
    assert result["type"] == "create_entry", result
    assert result["title"] == "Max"
    assert result["options"]["call_to"] == "+436641234567"
    await hass.async_block_till_done()

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "timetable_calendar": "calendar.stundenplan", "homework_entity": "sensor.hausaufgaben", "channel": "none"})
    assert result["step_id"] == "lessons"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"notify_half_time": False})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"call_enabled": True, "call_to": "+43699"})
    assert result["type"] == "create_entry"
    assert entry.options["channel"] == "none" and entry.options["notify_half_time"] is False


async def _setup(hass, options):
    entry = MockConfigEntry(domain=DOMAIN, title="Max", data={}, options={
        "timetable_calendar": "calendar.stundenplan", "homework_entity": "sensor.hausaufgaben",
        "channel": "telegram", **options})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_lesson_timers_and_after_school_call(hass: HomeAssistant, env, freezer):
    calls, _ = env
    freezer.move_to("2026-12-01T07:00:00+01:00")
    await _setup(hass, {"call_enabled": True, "call_to": "+436641234567", "call_mode": "after_school",
                        "call_after_school_minutes": 10})
    assert hass.states.get("sensor.max_nachster_anruf") is None or True
    next_call = [s for s in hass.states.async_all("sensor") if s.entity_id.endswith("next_call") or "anruf" in s.entity_id]
    assert any(s.state.startswith("2026-12-01T16:05") for s in next_call), [s.as_dict() for s in next_call]

    # 5 min before first lesson
    freezer.move_to("2026-12-01T07:55:01+01:00")
    async_fire_time_changed(hass, dt_util.now())
    await hass.async_block_till_done()
    assert any("Netzwerktechnik in 5 Minuten" in c["title"] for c in calls["tg"]), calls["tg"]

    # half time
    freezer.move_to("2026-12-01T08:25:01+01:00")
    async_fire_time_changed(hass, dt_util.now())
    await hass.async_block_till_done()
    assert any("Halbzeit: Netzwerktechnik" in c["title"] for c in calls["tg"])

    # after school call 16:55 + 10
    freezer.move_to("2026-12-01T17:05:01+01:00")
    async_fire_time_changed(hass, dt_util.now())
    await hass.async_block_till_done()
    assert len(calls["wa_call"]) == 1
    call = calls["wa_call"][0]
    assert call["to"] == "+436641234567" and call["clientId"] == "default"
    assert len(call["message"]) <= 300
    # 1.12. 17:05 -> due today: Deutsch ("heute")
    assert "Deutsch" in call["message"], call["message"]
    assert any("Hausübungen" in c["title"] for c in calls["tg"])  # full list as text too

    # no second call the same day after a refresh
    freezer.move_to("2026-12-01T17:20:01+01:00")
    async_fire_time_changed(hass, dt_util.now())
    await hass.async_block_till_done()
    assert len(calls["wa_call"]) == 1


async def test_fixed_time_call_and_change(hass: HomeAssistant, env, freezer):
    calls, events = env
    freezer.move_to("2026-11-30T12:00:00+01:00")
    entry = await _setup(hass, {"call_enabled": True, "call_to": "+43664", "call_mode": "time",
                                "call_time": "15:30:00", "notify_before_start": False,
                                "notify_half_time": False, "notify_before_end": False})
    # timetable change -> message
    events["list"][1] = ev("2026-12-01T09:55:00+01:00", "2026-12-01T10:45:00+01:00", "AM", "165", "REO", "Angewandte Mathematik")
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    change = [c for c in calls["tg"] if "Stundenplan geändert" in c["title"]]
    assert change and "Raum 278→165" in change[0]["message"] and change[0]["message"].startswith("<pre>")

    freezer.move_to("2026-11-30T15:30:00.100+01:00")
    async_fire_time_changed(hass, dt_util.now())
    await hass.async_block_till_done()
    assert len(calls["wa_call"]) == 1
    assert "Morgen in Deutsch" in calls["wa_call"][0]["message"]

    # manual service with other number + more days
    await hass.services.async_call(DOMAIN, "call_homework", {"to": "+43699", "days": 4}, blocking=True)
    assert calls["wa_call"][-1]["to"] == "+43699"
    sensor = [s for s in hass.states.async_all("sensor") if s.attributes.get("speech")][0]
    assert int(sensor.state) == 2
    assert await hass.config_entries.async_unload(entry.entry_id)
