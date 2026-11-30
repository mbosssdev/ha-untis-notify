"""Tests: own WebUntis login (client, config flow, data source) and the side panel websocket API."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.untis_notify import untis_api
from custom_components.untis_notify.const import DOMAIN, SCHEDULE_DEFAULTS
from custom_components.untis_notify.untis_api import UntisClient, UntisLogin, parse_qr, totp

from .test_untis_notify import _settle, auto_enable_custom_integrations, env  # noqa: F401

SERVER = "nessa.webuntis.com"
RPC = f"https://{SERVER}/WebUntis/jsonrpc.do?school=htl3r"
INTERN = f"https://{SERVER}/WebUntis/jsonrpc_intern.do?m=getUserData2017&school=htl3r&v=i3.2"
QR = f"untis://setschool?url={SERVER}&school=htl3r&user=26050&key=GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ&schoolNumber=1"

PERIODS = [
    {"id": 1, "date": 20261201, "startTime": 800, "endTime": 850, "su": [{"id": 1, "name": "NWT", "longname": "Netzwerktechnik"}],
     "ro": [{"id": 1, "name": "254"}], "te": [{"id": 1, "name": "NIC"}]},
    {"id": 2, "date": 20261201, "startTime": 955, "endTime": 1045, "su": [{"id": 2, "name": "AM", "longname": "Angewandte Mathematik"}],
     "ro": [{"id": 2, "name": "278"}], "te": [{"id": 2, "name": "REO"}], "code": "cancelled"},
    {"id": 3, "date": 20261201, "startTime": 1415, "endTime": 1505, "su": [{"id": 3, "name": "D", "longname": "Deutsch"}],
     "ro": [{"id": 1, "name": "254"}], "te": [{"id": 3, "name": "HMA"}]},
]
HOMEWORK = {"data": {
    "homeworks": [{"id": 9746, "lessonId": 77, "date": 20261125, "dueDate": 20261201, "text": "Buch bis S. 54 lesen", "completed": False},
                  {"id": 9651, "lessonId": 77, "date": 20261021, "dueDate": 20261103, "text": "alt", "completed": True}],
    "lessons": [{"id": 77, "subject": "D"}], "records": [{"homeworkId": 9746, "teacherId": 5}], "teachers": [{"id": 5, "name": "HMA"}]}}
EXAMS = {"data": {"exams": [{"id": 1, "examDate": 20261204, "subject": "AM", "name": "Test", "text": "Kapitel 4"}]}}


def test_totp_and_qr():
    # RFC 6238 test vector (SHA1, T=59 s -> 94287082, last 6 digits)
    assert totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", at=59) == "287082"
    login = parse_qr(QR)
    assert (login.server, login.school, login.user, login.method) == (SERVER, "htl3r", "26050", "qr")
    assert parse_qr(QR.replace("untis://setschool", "")).user == "26050"
    with pytest.raises(ValueError):
        parse_qr("https://example.com")
    assert untis_api.normalize_server("https://Nessa.WebUntis.com/WebUntis/") == SERVER


async def test_client_password_login_and_data(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post(RPC, json={"result": {"sessionId": "ABC", "personType": 5, "personId": 42, "klasseId": 7}})
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    client = UntisClient(async_get_clientsession(hass), UntisLogin(SERVER, "htl3r", "max", password="geheim"))
    summary = await client.async_login()
    assert summary == {"name": "max", "person_type": 5} and client.session_id == "ABC"
    body = aioclient_mock.mock_calls[0][2]
    assert body["method"] == "authenticate" and body["params"]["password"] == "geheim"

    aioclient_mock.clear_requests()
    aioclient_mock.post(RPC, json={"result": PERIODS})
    tz = dt_util.get_time_zone("Europe/Vienna")
    lessons = await client.async_timetable(date(2026, 12, 1), date(2026, 12, 7), tz)
    _, _, body, headers = aioclient_mock.mock_calls[0]
    assert body["method"] == "getTimetable" and body["params"]["options"]["element"] == {"id": 42, "type": 5}
    assert "JSESSIONID=ABC" in headers["Cookie"]
    assert lessons[0]["summary"] == "NWT • 254" and "Fach: Netzwerktechnik" in lessons[0]["description"]
    assert lessons[0]["start"] == "2026-12-01T08:00:00+01:00"
    assert lessons[1]["summary"] == "AM (entfällt) • 278"

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"https://{SERVER}/WebUntis/api/homeworks/lessons", json=HOMEWORK)
    aioclient_mock.get(f"https://{SERVER}/WebUntis/api/exams", json=EXAMS)
    hw = await client.async_homework(date(2026, 11, 1), date(2026, 12, 31))
    assert hw[0] == {"homework_id": 9746, "subject": "D", "teacher": "HMA", "completed": False,
                     "date_assigned": "2026-11-25", "due_date": "2026-12-01", "text": "Buch bis S. 54 lesen"}
    exams = await client.async_exams(date(2026, 12, 1), date(2026, 12, 31))
    assert exams[0]["start"] == "2026-12-04" and exams[0]["summary"] == "AM"


async def test_client_qr_login_and_relogin(hass: HomeAssistant, aioclient_mock):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    aioclient_mock.post(INTERN, json={"result": {"userData": {"elemType": "STUDENT", "elemId": 42, "displayName": "Max M.",
                                                              "klassenIds": [7]}}},
                        cookies={"JSESSIONID": "QRS"})
    client = UntisClient(async_get_clientsession(hass), parse_qr(QR))
    summary = await client.async_login()
    assert summary["name"] == "Max M." and client.person_type == 5 and client.person_id == 42
    body = aioclient_mock.mock_calls[0][2]
    assert body["method"] == "getUserData2017" and len(str(body["params"][0]["auth"]["otp"])) <= 6

    # expired session -> one re-login, then the call succeeds
    calls = {"n": 0}

    async def rpc_side_effect(method, url, data):
        calls["n"] += 1
        from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse
        if calls["n"] == 1:
            return AiohttpClientMockResponse(method, url, json={"error": {"code": -8520, "message": "not authenticated"}})
        return AiohttpClientMockResponse(method, url, json={"result": PERIODS[:1]})

    aioclient_mock.post(RPC, side_effect=rpc_side_effect)
    lessons = await client.async_timetable(date(2026, 12, 1), date(2026, 12, 7), None)
    assert len(lessons) == 1 and calls["n"] == 2


async def test_config_flow_qr_login(hass: HomeAssistant, env):  # noqa: F811
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"name": "Max", "login_method": "qr"})
    assert result["step_id"] == "qr"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"qr_code": "kaputt"})
    assert result["errors"] == {"base": "invalid_qr"}

    async def fake_test(hass, data):
        assert data["key"] and data["server"] == SERVER
        return UntisLogin.from_dict(data), {"name": "Max M."}

    with patch("custom_components.untis_notify.config_flow.async_test_login", side_effect=fake_test):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"qr_code": QR})
    assert result["step_id"] == "channel"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"channel": "none"})
    with patch("custom_components.untis_notify.manager.UntisClient.async_timetable", return_value=[]), \
            patch("custom_components.untis_notify.manager.UntisClient.async_homework", return_value=[]), \
            patch("custom_components.untis_notify.manager.UntisClient.async_exams", return_value=[]):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"offset_minutes": 10})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.data["untis"]["user"] == "26050" and entry.data["untis"]["key"]
    assert entry.options["source"] == "untis" and entry.unique_id == f"{SERVER}|htl3r|26050"


async def test_config_flow_school_search_password(hass: HomeAssistant, env):  # noqa: F811
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"name": "Max", "login_method": "password"})
    assert result["step_id"] == "school_search"
    schools = [{"server": SERVER, "school": "htl3r", "name": "HTL Rennweg", "address": "Wien"}]
    with patch("custom_components.untis_notify.config_flow.async_search_schools", return_value=schools):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "rennweg"})
    assert result["step_id"] == "school_select"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"school_index": "0"})
    assert result["step_id"] == "password"
    with patch("custom_components.untis_notify.config_flow.async_test_login", side_effect=ValueError("invalid_auth")):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"user": "max", "password": "falsch"})
    assert result["errors"] == {"base": "invalid_auth"}
    async def ok(hass, data):
        assert data["password"] == "richtig" and data["school"] == "htl3r"
        return UntisLogin.from_dict(data), {"name": "max"}

    with patch("custom_components.untis_notify.config_flow.async_test_login", side_effect=ok):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"user": "max", "password": "richtig"})
    assert result["step_id"] == "channel"


async def _async(value):
    return value


def _ev(start, end, short, room, long):
    return {"start": start, "end": end, "summary": f"{short} • {room}", "description": f"Fach: {long}\nRaum: {room}",
            "location": room}


async def _setup_untis(hass, schedules=None):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Max", version=2,
        data={"untis": {"server": SERVER, "school": "htl3r", "user": "26050", "password": "", "key": "GEZDGNBVGY3TQOJQ"}},
        options={"source": "untis", "channel": "telegram"},
        subentries_data=[ConfigSubentryData(data={**SCHEDULE_DEFAULTS, **d}, subentry_type="schedule", title=t, unique_id=None)
                         for t, d in (schedules or {}).items()])
    entry.add_to_hass(hass)
    lessons = [_ev("2026-12-01T08:00:00+01:00", "2026-12-01T08:50:00+01:00", "NWT", "254", "Netzwerktechnik"),
               _ev("2026-12-01T14:15:00+01:00", "2026-12-01T15:05:00+01:00", "D", "254", "Deutsch")]
    hw = [{"subject": "D", "completed": False, "due_date": "2026-12-01", "text": "Buch bis S. 54 lesen"}]
    exams = [{"start": "2026-12-04", "end": "2026-12-05", "summary": "AM", "description": "Kapitel 4"}]
    patches = [patch("custom_components.untis_notify.manager.UntisClient.async_timetable", return_value=lessons),
               patch("custom_components.untis_notify.manager.UntisClient.async_homework", return_value=hw),
               patch("custom_components.untis_notify.manager.UntisClient.async_exams", return_value=exams)]
    for p in patches:
        p.start()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, patches


async def test_manager_with_untis_source(hass: HomeAssistant, env, freezer):  # noqa: F811
    freezer.move_to("2026-11-30T12:00:00+01:00")
    entry, patches = await _setup_untis(hass)
    try:
        m = entry.runtime_data
        assert m.untis is not None and m.status["ok"] is True and m.status["lessons"] == 2
        assert m.overview.homework[0].subject == "D" and m.overview.name("D") == "Deutsch"
        assert m.overview.exams[0].subject == "AM"
        assert "Morgen in Deutsch: Buch bis Seite 54 lesen." in m.overview_speech
    finally:
        for p in patches:
            p.stop()


async def test_websocket_api(hass: HomeAssistant, env, freezer, hass_ws_client):  # noqa: F811
    ws = await hass_ws_client(hass)  # authenticate before freezing the clock
    freezer.move_to("2026-11-30T12:00:00+01:00")
    entry, patches = await _setup_untis(hass, {"Heimweg": {"recipients": ["+43664"]}})
    try:
        await ws.send_json({"id": 1, "type": "untis_notify/overview"})
        res = (await ws.receive_json())["result"]
        e = res["entries"][0]
        assert e["login"] == {"method": "qr", "server": SERVER, "school": "htl3r", "user": "26050"}
        assert "key" not in str(e["login"]) or e["login"].get("key") is None
        assert e["homework"][0]["subject"] == "Deutsch" and e["schedules"][0]["title"] == "Heimweg"
        assert e["schedules"][0]["next_run"].startswith("2026-12-01T15:15")
        assert "calendars" in res["helpers"]

        await ws.send_json({"id": 2, "type": "untis_notify/schedule/preview", "entry_id": entry.entry_id, "title": "Test",
                            "data": {"content": ["plan", "homework"], "trigger": "time", "time": "18:00:00",
                                     "weekdays": ["mon", "tue"], "day_condition": "always"}})
        pv = (await ws.receive_json())["result"]
        assert "Morgen hast du 2 Stunden" in pv["speech"] and pv["next_runs"][0].startswith("2026-11-30T18:00")

        await ws.send_json({"id": 3, "type": "untis_notify/schedule/save", "entry_id": entry.entry_id, "title": "Abends",
                            "data": {"action": "message", "trigger": "time", "time": "19:00:00", "weekdays": ["sun"],
                                     "content": ["exams"], "homework_days": "5"}})
        saved = (await ws.receive_json())["result"]
        assert saved["ok"]
        await hass.async_block_till_done()
        sub = entry.subentries[saved["subentry_id"]]
        assert sub.title == "Abends" and sub.data["homework_days"] == 5 and sub.data["weekdays"] == ["sun"]

        await ws.send_json({"id": 4, "type": "untis_notify/schedule/save", "entry_id": entry.entry_id, "title": "Kaputt",
                            "data": {"action": "call", "recipients": []}})
        assert (await ws.receive_json())["result"] == {"ok": False, "error": "recipient_required"}

        await ws.send_json({"id": 5, "type": "untis_notify/options/save", "entry_id": entry.entry_id,
                            "options": {"channel": "none", "minutes_before_start": "10", "active_from": "",
                                        "ignore_subjects": ["BSPK"], "source": "entities"}})
        assert (await ws.receive_json())["result"]["ok"]
        await hass.async_block_till_done()
        assert entry.options["minutes_before_start"] == 10 and entry.options["channel"] == "none"
        assert entry.options["source"] == "untis" and "active_from" not in entry.options  # login not changeable here

        await ws.send_json({"id": 6, "type": "untis_notify/schedule/delete", "entry_id": entry.entry_id,
                            "subentry_id": saved["subentry_id"]})
        assert (await ws.receive_json())["result"]["ok"]
        await hass.async_block_till_done()
        assert saved["subentry_id"] not in entry.subentries

        with patch("custom_components.untis_notify.websocket.async_test_login", side_effect=ValueError("invalid_auth")):
            await ws.send_json({"id": 7, "type": "untis_notify/login/test", "qr_code": QR})
            assert (await ws.receive_json())["result"] == {"ok": False, "error": "invalid_auth"}

        await ws.send_json({"id": 8, "type": "untis_notify/login/use_entities", "entry_id": entry.entry_id,
                            "timetable_calendar": "calendar.stundenplan"})
        assert (await ws.receive_json())["result"]["ok"]
        await hass.async_block_till_done()
        assert entry.options["source"] == "entities" and "untis" not in entry.data
    finally:
        for p in patches:
            p.stop()


async def test_school_search_parsing(hass: HomeAssistant, aioclient_mock):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    aioclient_mock.post(untis_api.SCHOOL_SEARCH_URL, json={"result": {"schools": [
        {"displayName": "HTL Rennweg", "loginName": "htl3r", "server": "nessa.webuntis.com", "address": "Wien"},
        {"displayName": "ohne Login"}]}})
    schools = await untis_api.async_search_schools(async_get_clientsession(hass), "rennweg")
    assert schools == [{"server": SERVER, "school": "htl3r", "name": "HTL Rennweg", "address": "Wien"}]


def test_unused():
    assert SimpleNamespace
