"""Tests for untis_notify (pytest-homeassistant-custom-component)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.untis_notify import texts
from custom_components.untis_notify.const import DOMAIN, SCHEDULE_DEFAULTS

TZ = "Europe/Vienna"


def ev(start, end, short, room, teacher, long):
    return {"start": start, "end": end, "summary": f"{short} • {room}",
            "description": f"Lehrer: {teacher}\nFach: {long}\nRaum: {room}", "location": room}


DAY = [  # Tuesday 1.12.2026 and Wednesday 2.12.
    ev("2026-12-01T08:00:00+01:00", "2026-12-01T08:50:00+01:00", "NWT", "254", "NIC", "Netzwerktechnik"),
    ev("2026-12-01T09:55:00+01:00", "2026-12-01T10:45:00+01:00", "AM", "278", "REO", "Angewandte Mathematik"),
    ev("2026-12-01T14:15:00+01:00", "2026-12-01T15:05:00+01:00", "D", "254", "HMA", "Deutsch"),
    ev("2026-12-01T16:05:00+01:00", "2026-12-01T16:55:00+01:00", "SOPK", "254", "WHI", "Sozial- und Personalkompetenz"),
    ev("2026-12-01T16:05:00+01:00", "2026-12-01T16:55:00+01:00", "SOPK", "256", "BIS", "Sozial- und Personalkompetenz"),
    ev("2026-12-02T08:00:00+01:00", "2026-12-02T08:50:00+01:00", "BSPK", "TS.1", "HOP", "Bewegung und Sport"),
    ev("2026-12-02T11:35:00+01:00", "2026-12-02T12:25:00+01:00", "D", "254", "HMA", "Deutsch"),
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
EXAMS = [{"start": "2026-12-04", "end": "2026-12-05", "summary": "AM", "description": "Kapitel 4"}]
NAMES = {"D": "Deutsch", "AM": "Angewandte Mathematik"}


def _lessons(events):
    return [l for l in (texts.lesson_from_event(e, dt_util.parse_datetime) for e in events) if l]


def hm(d):
    return dt_util.as_local(d).strftime("%H:%M")


# ================================================================ pure logic


@pytest.fixture
def vienna():
    old = dt_util.get_default_time_zone()
    dt_util.set_default_time_zone(dt_util.get_time_zone(TZ))
    yield
    dt_util.set_default_time_zone(old)


def test_parse_groups_and_variables(vienna):
    lessons = _lessons(DAY)
    assert lessons[0].long == "Netzwerktechnik" and lessons[0].teacher == "NIC" and lessons[0].room == "254"
    tuesday = [l for l in lessons if l.start.day == 1]
    sopk = [l for l in tuesday if l.short == "SOPK"]
    assert texts.describe_group(sopk) == ("Sozial- und Personalkompetenz", "254 (WHI), 256 (BIS)")
    v = texts.lesson_variables([tuesday[2]], tuesday, tuesday[2].start, hm)
    assert v["lessons_after"] == 1 and v["next_subject"] == "Sozial- und Personalkompetenz"
    assert v["is_first"] is False and v["is_last"] is False and v["room_changed"] is True  # 278 -> 254
    title, msg = texts.default_start(v, 5)
    assert title == "📚 **Deutsch** in 5 Minuten" and "Schluss 16:55" in msg and "Raumwechsel" in msg


def test_diff_changes(vienna):
    old = _lessons(DAY)
    changed = [dict(e) for e in DAY]
    changed[1] = ev("2026-12-01T09:55:00+01:00", "2026-12-01T10:45:00+01:00", "AM", "165", "REO", "Angewandte Mathematik")
    changed[2] = {**changed[2], "summary": "D (entfällt) • 254"}
    del changed[0]
    changes = texts.diff_timetable(old, _lessons(changed), datetime(2026, 11, 30, tzinfo=dt_util.UTC),
                                   datetime(2026, 12, 7, tzinfo=dt_util.UTC), dt_util.as_local, NAMES)
    table = texts.changes_table(changes, dt_util.as_local)
    assert "gestrichen" in table and "Raum 278→165" in table and "entfällt" in table
    spoken = " ".join(c.spoken for c in changes)
    assert "Dienstag um 9 Uhr 55: Angewandte Mathematik jetzt in Raum 165" in spoken
    assert "Deutsch entfällt" in spoken
    assert texts.diff_timetable(old, old, datetime(2026, 11, 30, tzinfo=dt_util.UTC),
                                datetime(2026, 12, 7, tzinfo=dt_util.UTC), dt_util.as_local) == []


def _content(today=date(2026, 11, 30), days=3, plan=None):
    items = texts.homework_from_sensor(HOMEWORKS, dt_util.parse_date)
    hw, od = texts.select_homework(items, today, days, True)
    exams = texts.select_exams(texts.exams_from_calendar(EXAMS, dt_util.parse_date, dt_util.parse_datetime), today, 7)
    return texts.Content(today, days, hw, od, exams, plan, [], NAMES)


def test_speech_and_message(vienna):
    c = _content()
    assert [h.subject for h in c.homework] == ["D"] and len(c.overdue) == 1 and c.exams[0].subject == "AM"
    speech = texts.build_speech(c, ["homework", "exams", "overdue"], "Hallo!", "Tschüss!", 1000)
    assert speech.startswith("Hallo! Du hast 1 Hausübung in den nächsten 3 Tagen. Morgen in Deutsch: Schularbeit")
    assert "Seite 54" in speech and ".." not in speech
    assert "Am Freitag hast du eine Prüfung in Angewandte Mathematik. Kapitel 4." in speech
    assert "überfällig, in Deutsch" in speech and speech.endswith("Tschüss!")
    short = texts.build_speech(c, ["homework", "exams", "overdue"], "Hallo!", "", 300)
    assert len(short) <= 300 and "Den Rest schicke ich dir als Nachricht." in short
    msg = texts.build_message(c, ["homework", "exams", "overdue"], dt_util.as_local)
    assert "📅 **Morgen, Di 1.12.** · Deutsch" in msg and "**Prüfungen**" in msg and "**Überfällig** (1)" in msg
    empty = texts.Content(date(2026, 11, 30), 3, [], [], [], None, [], NAMES)
    assert empty.is_empty
    assert "keine offenen Hausübungen" in texts.build_speech(empty, ["homework"], "", "", 300)


def test_plan_block(vienna):
    lessons = _lessons(DAY)
    day = texts.next_school_day(lessons, date(2026, 12, 1), dt_util.as_local)
    plan = texts.day_plan(lessons, day, dt_util.as_local)
    assert plan["count"] == 2 and plan["first_subject"] == "Bewegung und Sport"
    c = _content(today=date(2026, 12, 1), plan=plan)
    s = texts.build_speech(c, ["plan"], "", "", 1000)
    assert s == "Morgen hast du 2 Stunden, von 8 Uhr bis 12 Uhr 25. Du beginnst mit Bewegung und Sport in Raum TS.1."


def test_homework_from_calendar():
    items = texts.homework_from_calendar([{"start": "2026-11-25", "end": "2026-12-02", "summary": "D", "description": "x"}],
                                         dt_util.parse_date)
    assert items[0].due == date(2026, 12, 1)


# ================================================================ Home Assistant


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def env(hass: HomeAssistant):
    await hass.config.async_set_time_zone(TZ)
    calls: dict[str, list] = {"tg": [], "wa_call": [], "wa_msg": []}
    events = {"list": list(DAY)}
    answers: list[bool] = []  # scripted answers of the fake add-on (empty = no end event)

    def bounds(x):
        st, en = x["start"], x["end"]
        st = dt_util.parse_datetime(st) if len(st) > 10 else dt_util.start_of_local_day(dt_util.parse_date(st))
        en = dt_util.parse_datetime(en) if len(en) > 10 else dt_util.start_of_local_day(dt_util.parse_date(en))
        return st, en

    async def get_events(call: ServiceCall) -> ServiceResponse:
        s, e = call.data["start_date_time"], call.data["end_date_time"]
        eid = call.data["entity_id"]
        eid = eid[0] if isinstance(eid, list) else eid
        src = {"calendar.stundenplan": events["list"], "calendar.pruefungen": EXAMS}.get(eid, [])
        return {eid: {"events": [x for x in src if bounds(x)[1] > s and bounds(x)[0] < e]}}

    def recorder(name):
        async def handler(call: ServiceCall) -> None:
            calls[name].append(dict(call.data))
            if name == "wa_call" and answers:
                answered = answers.pop(0)
                hass.loop.call_soon(hass.bus.async_fire, "whatsapp_tts_call_ended",
                                    {"direction": "outgoing", "answered": answered, "reason": "x"})
        return handler

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("telegram_bot", "send_message", recorder("tg"))
    hass.services.async_register("whatsapp", "make_call", recorder("wa_call"))
    hass.services.async_register("whatsapp", "send_message", recorder("wa_msg"))
    hass.states.async_set("calendar.stundenplan", "off")
    hass.states.async_set("calendar.pruefungen", "off")
    hass.states.async_set("sensor.hausaufgaben", "4", {"homeworks": HOMEWORKS})
    return SimpleNamespace(calls=calls, events=events, answers=answers)


BASE_OPTIONS = {"timetable_calendar": "calendar.stundenplan", "homework_entity": "sensor.hausaufgaben",
                "exam_calendar": "calendar.pruefungen", "channel": "telegram"}


async def _setup(hass, options=None, schedules=None):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Max", data={}, version=2, options={**BASE_OPTIONS, **(options or {})},
        subentries_data=[ConfigSubentryData(data={**SCHEDULE_DEFAULTS, **data}, subentry_type="schedule",
                                            title=title, unique_id=None) for title, data in (schedules or {}).items()])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tick(hass, freezer, when: str):
    freezer.move_to(when)
    async_fire_time_changed(hass, dt_util.utcnow())
    await _settle(hass)


async def _settle(hass):
    """Let background tasks progress (they may sleep in frozen time, so never wait for them to finish)."""
    for _ in range(30):
        await hass.async_block_till_done()
        await asyncio.sleep(0)


def _sched(entry):
    return list(entry.runtime_data.schedules.values())[0]


async def test_config_flow_creates_entry_and_first_schedule(hass: HomeAssistant, env):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"name": "Max", "login_method": "entities"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "timetable_calendar": "calendar.stundenplan", "homework_entity": "sensor.hausaufgaben"})
    assert result["step_id"] == "channel"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"channel": "telegram"})
    assert result["step_id"] == "channel_details"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "first_call"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"phone": "+436641234567",
                                                                                "offset_minutes": 15})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    sub = list(entry.subentries.values())[0]
    assert sub.title == "Hausübungen am Heimweg"
    assert sub.data["recipients"] == ["+436641234567"] and sub.data["offset_minutes"] == 15
    assert "exam_calendar" not in entry.options


async def test_options_menu_sections(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-11-30T12:00:00+01:00")
    entry = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "reminders"})
    assert result["step_id"] == "reminders"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "notify_before_start": True, "minutes_before_start": 10, "only_first_lesson": True, "only_room_change": False,
        "notify_half_time": False, "notify_before_end": True, "minutes_before_end": 3, "only_last_lesson": True,
        "filters": {"reminder_weekdays": ["mon", "tue"], "active_from": "07:00:00", "ignore_subjects": ["SOPK"]},
        "templates": {"template_start_title": "{{ subject }} um {{ start }}"}})
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "save"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    o = entry.options
    assert o["minutes_before_start"] == 10 and o["only_first_lesson"] and o["reminder_weekdays"] == ["mon", "tue"]
    assert o["ignore_subjects"] == ["SOPK"] and o["template_start_title"] == "{{ subject }} um {{ start }}"
    assert o["timetable_calendar"] == "calendar.stundenplan"


async def test_schedule_subentry_flow(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-11-30T12:00:00+01:00")
    entry = await _setup(hass)
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "schedule"), context={"source": "user"})
    assert result["step_id"] == "user"
    form = {
        "name": "Abends Prüfungen", "enabled": True, "action": "call", "recipients": [],
        "when": {"trigger": "time", "time": "19:00:00", "offset_minutes": 0, "lesson_number": 1,
                 "weekdays": ["sun", "mon"], "day_condition": "school_tomorrow"},
        "content_section": {"content": ["plan", "exams"], "homework_days": 2, "exam_days": 14,
                            "plan_day": "next_school_day", "skip_if_empty": False},
        "call_section": {"call_client": "default", "max_length": 500, "retries": 1, "retry_minutes": 3,
                         "send_text_too": False, "fallback_message": True},
    }
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], form)
    assert result["errors"] == {"base": "recipient_required"}
    form["recipients"] = ["+43 664 1234567"]
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], form)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    sub = list(entry.subentries.values())[0]
    assert sub.title == "Abends Prüfungen" and sub.data["exam_days"] == 14 and sub.data["max_length"] == 500
    sched = _sched(entry)  # entry reloaded with the new schedule
    assert sched.next_run == datetime(2026, 11, 30, 19, 0, tzinfo=dt_util.get_time_zone(TZ))

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "schedule"), context={"source": "reconfigure", "subentry_id": sub.subentry_id})
    assert result["step_id"] == "reconfigure"
    form["when"]["time"] = "19:30:00"
    form["name"] = "Abends"
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], form)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert list(entry.subentries.values())[0].title == "Abends"
    assert _sched(entry).next_run.isoformat().startswith("2026-11-30T19:30")


async def test_reminders_filters_and_templates(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-12-01T07:00:00+01:00")
    await _setup(hass, {"only_first_lesson": True, "notify_half_time": False, "only_last_lesson": True,
                        "template_start_title": "{{ subject }} um {{ start }} in {{ room }}",
                        "ignore_subjects": ["Sozial- und Personalkompetenz"]})
    tg = env.calls["tg"]
    await _tick(hass, freezer, "2026-12-01T07:55:01+01:00")
    assert [c["title"] for c in tg] == ["<b>Netzwerktechnik um 08:00 in 254</b>"]
    await _tick(hass, freezer, "2026-12-01T09:50:01+01:00")  # not the first lesson -> nothing
    assert len(tg) == 1
    await _tick(hass, freezer, "2026-12-01T16:50:01+01:00")  # SOPK is ignored
    assert len(tg) == 1


async def test_after_school_call_with_retry_and_fallback(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-12-01T07:00:00+01:00")
    env.answers.extend([False, False])
    entry = await _setup(hass, schedules={"Heimweg": {
        "recipients": ["+436641234567"], "offset_minutes": 10, "retries": 1, "retry_minutes": 5,
        "send_text_too": False, "fallback_message": True, "content": ["homework", "exams", "overdue"]}})
    sched = _sched(entry)
    assert sched.next_run.isoformat().startswith("2026-12-01T17:05")
    await _tick(hass, freezer, "2026-12-01T17:05:01+01:00")
    assert len(env.calls["wa_call"]) == 1
    call = env.calls["wa_call"][0]
    assert call["to"] == "+436641234567" and call["message"].startswith("Hallo, hier ist dein Stundenplan.")
    assert len(call["message"]) <= 300  # no direct client -> shortened for the service
    await _tick(hass, freezer, "2026-12-01T17:10:02+01:00")  # retry after 5 minutes
    assert len(env.calls["wa_call"]) == 2
    await hass.async_block_till_done()
    assert sched.last_result["status"] == "unanswered"
    assert any("Heimweg" in c.get("title", "") for c in env.calls["tg"])  # fallback message
    assert sched.next_run.isoformat().startswith("2026-12-02T12:35")  # next school day
    states = [s for s in hass.states.async_all("sensor") if s.entity_id.endswith("last_result")
              or "ergebnis" in s.entity_id]
    assert states and states[0].state == "unanswered"


async def test_long_text_goes_through_direct_client(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-11-30T12:00:00+01:00")
    direct = []

    class FakeClient:
        async def async_make_call(self, data):
            direct.append(data)
            hass.loop.call_soon(hass.bus.async_fire, "whatsapp_tts_call_ended",
                                {"direction": "outgoing", "answered": True})
            return {"status": "calling"}

    wa = MockConfigEntry(domain="whatsapp")
    wa.add_to_hass(hass)
    wa.runtime_data = SimpleNamespace(client=FakeClient())
    entry = await _setup(hass, schedules={"Lang": {"recipients": ["0043 664 1234567"], "trigger": "time",
                                                   "time": "15:30:00", "retries": 0}})
    response = await hass.services.async_call(DOMAIN, "run", {"schedule": "lang", "wait": True}, blocking=True,
                                              return_response=True)
    assert response["status"] == "ok"
    assert len(direct) == 1 and direct[0]["to"] == "436641234567@s.whatsapp.net"
    assert len(direct[0]["message"]) > 300 and env.calls["wa_call"] == []
    assert _sched(entry).last_result["calls"][0]["answered"] is True


async def test_free_day_message_and_switch(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-11-30T12:00:00+01:00")  # Monday, no lessons in the fake timetable
    entry = await _setup(hass, schedules={
        "Freier Tag": {"action": "message", "trigger": "school_end", "free_day_time": "18:00:00",
                       "day_condition": "free_day", "weekdays": ["mon", "sat", "sun"], "content": ["homework"]}})
    sched = _sched(entry)
    assert sched.next_run.isoformat().startswith("2026-11-30T18:00")
    await _tick(hass, freezer, "2026-11-30T18:00:01+01:00")
    assert sched.last_result["status"] == "ok"
    assert "📅 <b>Morgen, Di 1.12.</b> · Deutsch" in env.calls["tg"][-1]["message"]
    switch = hass.states.async_all("switch")[0]
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch.entity_id}, blocking=True)
    await hass.async_block_till_done()
    assert _sched(entry).next_run is None and list(entry.subentries.values())[0].data["enabled"] is False


async def test_template_and_skip_empty(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-11-30T12:00:00+01:00")
    env.answers.append(True)
    entry = await _setup(hass, schedules={
        "Vorlage": {"recipients": ["+43664"], "trigger": "time", "time": "13:00:00", "weekdays": ["mon"],
                    "day_condition": "always", "content": ["homework"], "send_text_too": False,
                    "template": "{{ name }}: {{ homework | length }} Aufgabe, {{ homework[0].day }} {{ homework[0].subject }}."},
        "Leer": {"recipients": ["+43664"], "trigger": "time", "time": "14:00:00", "weekdays": ["mon"],
                 "day_condition": "always", "content": ["exams"], "exam_days": 1, "skip_if_empty": True}})
    await _tick(hass, freezer, "2026-11-30T13:00:01+01:00")
    assert env.calls["wa_call"][-1]["message"] == "Vorlage: 1 Aufgabe, morgen Deutsch."
    await _tick(hass, freezer, "2026-11-30T14:00:01+01:00")
    leer = [s for s in entry.runtime_data.schedules.values() if s.name == "Leer"][0]
    assert leer.last_result["status"] == "skipped" and len(env.calls["wa_call"]) == 1


async def test_change_detection_and_quiet_time(hass: HomeAssistant, env, freezer):
    freezer.move_to("2026-11-30T21:00:00+01:00")
    entry = await _setup(hass, {"changes_quiet_from": "20:00:00", "changes_quiet_to": "07:00:00",
                                "notify_before_start": False, "notify_half_time": False, "notify_before_end": False})
    env.events["list"][1] = ev("2026-12-01T09:55:00+01:00", "2026-12-01T10:45:00+01:00", "AM", "165", "REO",
                               "Angewandte Mathematik")
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    assert not [c for c in env.calls["tg"] if "Stundenplan geändert" in c.get("title", "")]  # quiet time
    await _tick(hass, freezer, "2026-12-01T07:00:01+01:00")
    change = [c for c in env.calls["tg"] if "Stundenplan geändert" in c.get("title", "")]
    assert change and "Raum <s>278</s> → <b>165</b>" in change[0]["message"]
    assert change[0]["message"].startswith("📅 <b>Heute, Di 1.12.</b>")
    assert entry.runtime_data.changes_since(24)


def test_markup_per_channel(vienna):
    from custom_components.untis_notify.manager import bold_title, markup_html, markup_whatsapp, strip_markup

    text = "🔄 09:55 · **Mathe** – Raum ~~278~~ → **165** <b>"
    assert markup_whatsapp(text) == "🔄 09:55 · *Mathe* – Raum ~278~ → *165* <b>"
    assert markup_html(text) == "🔄 09:55 · <b>Mathe</b> – Raum <s>278</s> → <b>165</b> &lt;b&gt;"
    assert strip_markup(text) == "🔄 09:55 · Mathe – Raum 278 → 165 <b>"
    assert bold_title("📝 Heimweg") == "**📝 Heimweg**" and bold_title("⏳ **Halbzeit** · D") == "⏳ **Halbzeit** · D"


def test_changes_message_grouped_by_day(vienna):
    old = _lessons(DAY)
    new = [dict(e) for e in DAY]
    new[2] = {**new[2], "summary": "D (entfällt) • 254"}
    new[6] = ev("2026-12-02T11:35:00+01:00", "2026-12-02T12:25:00+01:00", "D", "254", "XYZ", "Deutsch")
    changes = texts.diff_timetable(old, _lessons(new), datetime(2026, 11, 30, tzinfo=dt_util.UTC),
                                   datetime(2026, 12, 7, tzinfo=dt_util.UTC), dt_util.as_local, NAMES)
    msg = texts.changes_message(changes, dt_util.as_local, date(2026, 12, 1))
    assert msg == ("📅 **Heute, Di 1.12.**\n❌ 14:15 · **Deutsch** entfällt\n\n"
                   "📅 **Morgen, Mi 2.12.**\n🔄 11:35 · **Deutsch** – 👤 ~~HMA~~ → **XYZ**")
