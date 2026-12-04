"""Direct connection to the "WhatsApp (TTS Calls)" add-on (no extra WhatsApp integration needed)."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.hassio import is_hassio

_LOGGER = logging.getLogger(__name__)

# Discovery services posted by the add-on. Our own first, then the stock WhatsApp one.
DISCOVERY_SERVICES = ("untis_notify", "whatsapp")


class AddonError(HomeAssistantError):
    """The add-on refused a request."""

    def __init__(self, message: str, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class AddonApi:
    """Tiny client for the add-on's internal API (port 3000, Bearer token)."""

    def __init__(self, hass: HomeAssistant, url: str, token: str | None) -> None:
        self.hass = hass
        self.url = url.rstrip("/")
        self.token = token

    async def _post(self, path: str, payload: dict[str, Any], timeout: int = 60) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        session = async_get_clientsession(self.hass)
        try:
            async with session.post(f"{self.url}/{path}", json=payload, headers=headers,
                                    timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = {}
                if resp.status >= 400:
                    err = (data or {}).get("error") or {}
                    raise AddonError(err.get("message") or f"HTTP {resp.status}", resp.status, err.get("code", ""))
                return data if isinstance(data, dict) else {}
        except (aiohttp.ClientError, TimeoutError) as err:
            raise AddonError(f"WhatsApp-Add-on nicht erreichbar: {err}") from err

    async def async_status(self) -> dict[str, str]:
        """Connection state per WhatsApp account: connected, pairing, logged_out, reconnecting, ..."""
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            async with async_get_clientsession(self.hass).get(
                    f"{self.url}/status", headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status >= 400:
                    raise AddonError(f"HTTP {resp.status}", resp.status)
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise AddonError(f"WhatsApp-Add-on nicht erreichbar: {err}") from err
        return {c.get("id"): c.get("state") for c in (data or {}).get("clients") or [] if c.get("id")}

    async def async_call(self, client_id: str, to: str, message: str) -> None:
        data = await self._post("voice/call", {"clientId": client_id, "to": to, "message": message})
        if data.get("status") != "calling":
            raise AddonError("Das Add-on hat den Anruf nicht gestartet.")

    async def async_create_group(self, client_id: str, subject: str, members: list[str], description: str = "",
                                 announce: bool = True) -> dict[str, Any]:
        return await self._post("voice/group", {"clientId": client_id, "subject": subject, "members": members,
                                                "description": description, "announce": announce})

    async def async_group_members(self, client_id: str, group: str) -> list[dict[str, Any]]:
        """Participants of a group: [{jid, lid, admin}] (jid = phone JID if WhatsApp reveals it)."""
        data = await self._post("groupMetadata", {"clientId": client_id, "to": group}, timeout=30)
        owner = data.get("owner")
        return [p for p in data.get("participants") or []
                if p.get("admin") != "superadmin" and owner not in (p.get("jid"), p.get("lid"))]

    async def async_send_text(self, client_id: str, to: str, text: str) -> None:
        await self._post("sendMessage", {"clientId": client_id, "to": to, "body": {"text": text}})


async def async_find_addon(hass: HomeAssistant) -> AddonApi | None:
    """Find the add-on through Supervisor discovery (URL + API token)."""
    if not is_hassio(hass):
        return None
    try:
        from homeassistant.components.hassio import get_supervisor_client  # noqa: PLC0415

        messages = await get_supervisor_client(hass).discovery.list()
    except Exception as err:  # noqa: BLE001 - no Supervisor, no add-on
        _LOGGER.debug("Supervisor-Discovery nicht verfügbar: %s", err)
        return None
    for service in DISCOVERY_SERVICES:
        for msg in messages:
            if msg.service != service:
                continue
            config = msg.config or {}
            url = config.get("url") or (f"http://{config['host']}:{config.get('port', 3000)}" if config.get("host") else None)
            if url:
                return AddonApi(hass, url, config.get("api_token"))
    return None
