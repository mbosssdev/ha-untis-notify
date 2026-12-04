"""Tests for the direct add-on connection and the discovery flow."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.untis_notify.addon import AddonApi, AddonError
from custom_components.untis_notify.const import DOMAIN

from .test_untis_notify import _setup, auto_enable_custom_integrations, env  # noqa: F401

URL = "http://local-whatsapp-tts:3000"


async def test_addon_api_requests(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post(f"{URL}/voice/call", json={"status": "calling"})
    aioclient_mock.post(f"{URL}/sendMessage", json={"key": {"id": "1"}})
    api = AddonApi(hass, URL, "secret")
    await api.async_call("default", "436641234567@s.whatsapp.net", "Hallo")
    await api.async_send_text("default", "436641234567@s.whatsapp.net", "Text")
    (_, _, call_json, call_headers), (_, _, msg_json, _) = aioclient_mock.mock_calls
    assert call_json == {"clientId": "default", "to": "436641234567@s.whatsapp.net", "message": "Hallo"}
    assert call_headers["Authorization"] == "Bearer secret"
    assert msg_json == {"clientId": "default", "to": "436641234567@s.whatsapp.net", "body": {"text": "Text"}}


async def test_addon_api_error(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post(f"{URL}/voice/call", status=403,
                        json={"error": {"code": "recipient_not_allowed", "message": "Nummer nicht erlaubt"}})
    api = AddonApi(hass, URL, "secret")
    try:
        await api.async_call("default", "1@s.whatsapp.net", "x")
    except AddonError as err:
        assert err.status == 403 and err.code == "recipient_not_allowed" and "nicht erlaubt" in str(err)
    else:
        raise AssertionError("no error")


class FakeAddon:
    def __init__(self, hass, reject_long: bool = False) -> None:
        self.hass = hass
        self.calls: list[tuple] = []
        self.texts: list[tuple] = []
        self.reject_long = reject_long

    async def async_call(self, client_id, to, message):
        if self.reject_long and len(message) > 300:
            raise AddonError("Provide one WhatsApp user JID in to.", 400, "invalid_request")
        self.calls.append((client_id, to, message))
        self.hass.loop.call_soon(self.hass.bus.async_fire, "whatsapp_tts_call_ended",
                                 {"direction": "outgoing", "answered": True})

    async def async_send_text(self, client_id, to, text):
        self.texts.append((client_id, to, text))

    async def async_status(self):
        return {"default": "connected"}


async def test_manager_uses_addon_directly(hass: HomeAssistant, env, freezer):  # noqa: F811
    freezer.move_to("2026-11-30T12:00:00+01:00")
    fake = FakeAddon(hass, reject_long=True)
    with patch("custom_components.untis_notify.manager.async_find_addon", return_value=fake):
        entry = await _setup(hass, {"channel": "whatsapp", "whatsapp_to": "+43 664 7654321"},
                             schedules={"Heimweg": {"recipients": ["+436641234567"], "action": "both",
                                                    "trigger": "time", "time": "15:00:00"}})
        result = await hass.services.async_call(DOMAIN, "run", {"schedule": "Heimweg", "wait": True},
                                                blocking=True, return_response=True)
    # old add-on rejected the long text -> second try shortened to 300 characters
    assert len(fake.calls) == 1 and fake.calls[0][1] == "436641234567@s.whatsapp.net"
    assert len(fake.calls[0][2]) <= 300
    assert fake.texts and fake.texts[-1][1] == "436647654321@s.whatsapp.net"
    assert fake.texts[-1][2].startswith("*📝 Heimweg*\n") and "*Hausübungen*" in fake.texts[-1][2]
    assert env.calls["wa_call"] == [] and env.calls["wa_msg"] == []
    assert result["status"] == "ok" and entry.runtime_data.addon is fake


async def test_whatsapp_service_fallback_format(hass: HomeAssistant, env, freezer):  # noqa: F811
    freezer.move_to("2026-11-30T12:00:00+01:00")
    entry = await _setup(hass, {"channel": "whatsapp", "whatsapp_to": "120363000000000000@g.us"})
    assert entry.runtime_data.addon is None
    await entry.runtime_data.async_send("Titel", "Text")
    assert env.calls["wa_msg"][-1]["message"] == {"active_choice": "Text", "Text": "*Titel*\nText"}
    assert env.calls["wa_msg"][-1]["to"] == "120363000000000000@g.us"


async def test_hassio_discovery_flow(hass: HomeAssistant, env):  # noqa: F811
    info = SimpleNamespace(config={"url": URL, "api_token": "x"}, name="WhatsApp (TTS Calls)",
                           slug="abc_whatsapp_tts", uuid="1234")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "hassio"}, data=info)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "hassio_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "name": "Max", "login_method": "entities"})
    assert result["step_id"] == "entities"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "timetable_calendar": "calendar.stundenplan"})
    assert result["step_id"] == "channel"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"channel": "none"})
    assert result["step_id"] == "first_call"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"offset_minutes": 10})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    # second discovery is ignored once something is configured
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "hassio"}, data=info)
    assert result["type"] is FlowResultType.ABORT


async def test_find_addon_from_discovery(hass: HomeAssistant):
    from custom_components.untis_notify import addon as addon_mod

    messages = [SimpleNamespace(service="mqtt", config={"host": "x"}),
                SimpleNamespace(service="whatsapp", config={"url": "http://other:3000", "api_token": "a"}),
                SimpleNamespace(service="untis_notify", config={"host": "local-whatsapp-tts", "port": 3000, "api_token": "b"})]
    client = SimpleNamespace(discovery=SimpleNamespace(list=lambda: _async(messages)))
    with patch.object(addon_mod, "is_hassio", return_value=True), \
            patch("homeassistant.components.hassio.get_supervisor_client", return_value=client):
        api = await addon_mod.async_find_addon(hass)
    assert api.url == URL and api.token == "b"


async def _async(value):
    return value


async def test_unused_entry_import():
    assert MockConfigEntry  # keep import used


async def test_create_group_via_websocket(hass: HomeAssistant, env, freezer, hass_ws_client):  # noqa: F811
    ws = await hass_ws_client(hass)
    freezer.move_to("2026-11-30T12:00:00+01:00")

    class GroupAddon(FakeAddon):
        async def async_create_group(self, client_id, subject, members, description="", announce=True):
            self.group = (client_id, subject, members, announce)
            if members == ["439999999999@s.whatsapp.net"]:
                raise AddonError("nicht erlaubt", 403, "recipient_not_allowed")
            return {"status": "created", "jid": "120363000000000001@g.us", "subject": subject, "invited": []}

    fake = GroupAddon(hass)
    with patch("custom_components.untis_notify.manager.async_find_addon", return_value=fake):
        entry = await _setup(hass, {"channel": "telegram"})
        await ws.send_json({"id": 1, "type": "untis_notify/whatsapp/create_group", "entry_id": entry.entry_id,
                            "name": "🎒 Untis – Max", "members": ["+43 999 9999999"]})
        assert (await ws.receive_json())["result"]["error"] == "recipient_not_allowed"
        await ws.send_json({"id": 2, "type": "untis_notify/whatsapp/create_group", "entry_id": entry.entry_id,
                            "name": "🎒 Untis – Max", "members": ["+43 664 1234567"], "announce": False})
        res = (await ws.receive_json())["result"]
        await hass.async_block_till_done()
    assert res == {"ok": True, "jid": "120363000000000001@g.us", "invited": []}
    assert fake.group == ("default", "🎒 Untis – Max", ["436641234567@s.whatsapp.net"], False)
    assert fake.texts[-1][1] == "120363000000000001@g.us"  # welcome message in the group
    assert entry.options["channel"] == "whatsapp" and entry.options["whatsapp_to"] == "120363000000000001@g.us"
    assert entry.options["whatsapp_group_name"] == "🎒 Untis – Max"


async def test_call_all_group_members(hass: HomeAssistant, env, freezer, hass_ws_client):  # noqa: F811
    ws = await hass_ws_client(hass)
    freezer.move_to("2026-11-30T12:00:00+01:00")

    class GroupAddon(FakeAddon):
        def __init__(self, hass):
            super().__init__(hass)
            self.lookups = []

        async def async_group_members(self, client_id, group):
            self.lookups.append(group)
            # Home Assistant (superadmin) is already filtered out by AddonApi; see test below
            return [{"jid": "436641234567@s.whatsapp.net", "lid": None, "admin": None},
                    {"jid": None, "lid": "123456789012@lid", "admin": None}]

    fake = GroupAddon(hass)
    with patch("custom_components.untis_notify.manager.async_find_addon", return_value=fake):
        entry = await _setup(hass, {"channel": "whatsapp", "whatsapp_to": "120363000000000001@g.us",
                                    "whatsapp_group_name": "🎒 Untis – Max"},
                             schedules={"Gruppe": {"recipients": ["+43 664 1234567"], "call_group_members": True,
                                                   "trigger": "time", "time": "15:00:00", "retries": 0,
                                                   "send_text_too": False}})
        # preview shows who would be called (duplicate number only once)
        await ws.send_json({"id": 1, "type": "untis_notify/schedule/preview", "entry_id": entry.entry_id,
                            "data": {"action": "call", "recipients": [], "call_group_members": True,
                                     "content": ["homework"]}})
        pv = (await ws.receive_json())["result"]
        assert pv["targets"] == ["+436641234567", "Gruppenmitglied (Nummer verborgen)"] and pv["targets_error"] is None
        # saving without numbers is fine when the group is called
        await ws.send_json({"id": 2, "type": "untis_notify/schedule/save", "entry_id": entry.entry_id, "title": "Nur Gruppe",
                            "data": {"action": "call", "recipients": [], "call_group_members": True,
                                     "content": ["homework"], "weekdays": ["mon"]}})
        assert (await ws.receive_json())["result"]["ok"]
        await hass.async_block_till_done()
        sched = [s for s in entry.runtime_data.schedules.values() if s.name == "Gruppe"][0]
        result = await sched.async_run()
    assert [c[1] for c in fake.calls] == ["436641234567@s.whatsapp.net", "123456789012@lid"]
    assert result["status"] == "ok" and fake.lookups[-1] == "120363000000000001@g.us"


async def test_group_members_without_group(hass: HomeAssistant, env, freezer):  # noqa: F811
    freezer.move_to("2026-11-30T12:00:00+01:00")
    with patch("custom_components.untis_notify.manager.async_find_addon", return_value=FakeAddon(hass)):
        entry = await _setup(hass, {"channel": "telegram"},
                             schedules={"Gruppe": {"recipients": [], "call_group_members": True, "trigger": "time",
                                                   "time": "15:00:00"}})
        result = await _sched_of(entry).async_run()
    assert result["status"] == "error" and "Keine WhatsApp-Gruppe" in result["error"]


def _sched_of(entry):
    return list(entry.runtime_data.schedules.values())[0]


async def test_addon_group_members_filters_home_assistant(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post(f"{URL}/groupMetadata", json={
        "jid": "1@g.us", "subject": "x", "owner": "430000000000@s.whatsapp.net",
        "participants": [{"jid": "430000000000@s.whatsapp.net", "lid": None, "admin": "superadmin"},
                         {"jid": "436641234567@s.whatsapp.net", "lid": "1@lid", "admin": None},
                         {"jid": None, "lid": "2@lid", "admin": "admin"}]})
    members = await AddonApi(hass, URL, "t").async_group_members("default", "1@g.us")
    assert [m.get("jid") or m.get("lid") for m in members] == ["436641234567@s.whatsapp.net", "2@lid"]
    assert aioclient_mock.mock_calls[0][2] == {"clientId": "default", "to": "1@g.us"}


async def test_whatsapp_health_issue_and_alert(hass: HomeAssistant, env, freezer):  # noqa: F811
    from homeassistant.helpers import issue_registry as ir

    freezer.move_to("2026-12-04T15:00:00+01:00")
    alerts = []

    async def notify_handler(call):
        alerts.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_handy", notify_handler)

    class StatusAddon(FakeAddon):
        state = "connected"

        async def async_status(self):
            if self.state == "down":
                raise AddonError("nicht erreichbar")
            return {"default": self.state}

    fake = StatusAddon(hass)
    with patch("custom_components.untis_notify.manager.async_find_addon", return_value=fake):
        entry = await _setup(hass, {"channel": "whatsapp", "whatsapp_to": "120363000000000001@g.us",
                                    "alert_target": "notify.mobile_app_handy"})
        m = entry.runtime_data
        issue_id = f"whatsapp_down_{entry.entry_id}"
        registry = ir.async_get(hass)
        assert m.whatsapp_state == "connected" and registry.async_get_issue(DOMAIN, issue_id) is None

        fake.state = "logged_out"
        await m.async_refresh()
        await hass.async_block_till_done()
        issue = registry.async_get_issue(DOMAIN, issue_id)
        assert issue is not None and issue.translation_placeholders["state"] == "logged_out"
        assert len(alerts) == 1 and "nicht verbunden" in alerts[0]["title"] and "neu koppeln" in alerts[0]["message"]
        await m.async_refresh()  # still down: no second alert
        assert len(alerts) == 1

        fake.state = "connected"
        await m.async_refresh()
        await hass.async_block_till_done()
        assert registry.async_get_issue(DOMAIN, issue_id) is None
        assert len(alerts) == 2 and "wieder verbunden" in alerts[1]["title"]

        fake.state = "reconnecting"  # short reconnects are tolerated
        await m.async_refresh()
        assert registry.async_get_issue(DOMAIN, issue_id) is None

        fake.state = "down"
        await m.async_refresh()
        await hass.async_block_till_done()
        assert m.whatsapp_state == "unreachable" and registry.async_get_issue(DOMAIN, issue_id) is not None
        assert "läuft nicht" in alerts[-1]["message"]
        sensor = [s for s in hass.states.async_all("sensor") if s.attributes.get("options") and "no_addon" in s.attributes["options"]]
        assert sensor and sensor[0].state == "unreachable"


async def test_whatsapp_health_not_needed(hass: HomeAssistant, env, freezer):  # noqa: F811
    freezer.move_to("2026-12-04T15:00:00+01:00")
    entry = await _setup(hass, {"channel": "telegram"})
    assert entry.runtime_data.whatsapp_state is None


async def test_broken_status_check_does_not_break_setup(hass: HomeAssistant, env, freezer):  # noqa: F811
    freezer.move_to("2026-12-04T15:00:00+01:00")

    class Weird(FakeAddon):
        async def async_status(self):
            raise RuntimeError("kaputt")

    with patch("custom_components.untis_notify.manager.async_find_addon", return_value=Weird(hass)):
        entry = await _setup(hass, {"channel": "whatsapp", "whatsapp_to": "1@g.us"})
    assert entry.runtime_data.whatsapp_state is None
