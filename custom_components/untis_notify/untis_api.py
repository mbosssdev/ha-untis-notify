"""Small WebUntis client: login with QR code (TOTP) or username/password, timetable, homework, exams.

Both login methods end in a normal WebUntis session (JSESSIONID). Everything after the login uses the
same calls as the WebUntis web app:

- QR code:   POST /WebUntis/jsonrpc_intern.do?m=getUserData2017  (one-time code from the QR key)
- Password:  POST /WebUntis/jsonrpc.do  method "authenticate"
- Timetable: POST /WebUntis/jsonrpc.do  method "getTimetable" (with subject/room/teacher names)
- Homework:  GET  /WebUntis/api/homeworks/lessons
- Exams:     GET  /WebUntis/api/exams
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import hmac
import logging
import struct
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

_LOGGER = logging.getLogger(__name__)

USER_AGENT = "UntisMobileAndroid"
CLIENT_NAME = "home-assistant-untis-notify"
SCHOOL_SEARCH_URL = "https://schoolsearch.webuntis.com/schoolquery2"
TIMEOUT = aiohttp.ClientTimeout(total=25)

# JSON-RPC person types
TYPE_CLASS = 1
TYPE_TEACHER = 2
TYPE_STUDENT = 5
TYPE_PARENT = 12
ELEMENT_TYPES = {"KLASSE": 1, "CLASS": 1, "TEACHER": 2, "SUBJECT": 3, "ROOM": 4, "STUDENT": 5, "PARENT": 12}

ERR_NOT_AUTHENTICATED = -8520
ERR_BAD_CREDENTIALS = -8504


class UntisError(Exception):
    """Anything that went wrong talking to WebUntis."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class UntisAuthError(UntisError):
    """Wrong credentials / expired QR code."""


# ================================================================ credentials


@dataclass
class UntisLogin:
    server: str  # host, e.g. "nessa.webuntis.com"
    school: str  # login name of the school
    user: str
    password: str = ""
    key: str = ""  # TOTP secret from the QR code

    @property
    def method(self) -> str:
        return "qr" if self.key else "password"

    def as_dict(self) -> dict[str, str]:
        return {"server": self.server, "school": self.school, "user": self.user,
                "password": self.password, "key": self.key}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UntisLogin:
        return cls(normalize_server(data.get("server", "")), str(data.get("school", "")).strip(),
                   str(data.get("user", "")).strip(), str(data.get("password", "")),
                   str(data.get("key", "")).replace(" ", "").upper())


def normalize_server(server: str) -> str:
    server = str(server or "").strip()
    parsed = urlparse(server if "://" in server else f"https://{server}")
    return (parsed.netloc or parsed.path.split("/", 1)[0]).strip().lower()


def parse_qr(payload: str) -> UntisLogin:
    """Parse 'untis://setschool?url=…&school=…&user=…&key=…' (also just the '?…' part)."""
    payload = str(payload or "").strip()
    if payload.startswith("?"):
        payload = "untis://setschool" + payload
    if not payload.startswith("untis://"):
        raise ValueError("not_untis_qr")
    query = parse_qs(urlparse(payload).query)

    def first(*names: str) -> str:
        for name in names:
            if query.get(name):
                return query[name][0]
        return ""

    login = UntisLogin(normalize_server(first("url", "server")), first("school"), first("user"),
                       key=first("key").replace(" ", "").upper())
    if not (login.server and login.school and login.user and login.key):
        raise ValueError("incomplete_qr")
    return login


def totp(secret: str, at: float | None = None, digits: int = 6, step: int = 30) -> str:
    """RFC 6238 one-time code (no extra dependency needed)."""
    secret = secret.replace(" ", "").upper()
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    counter = int((time.time() if at is None else at) // step)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


# ================================================================ client


def _ymd(day: date) -> int:
    return int(day.strftime("%Y%m%d"))


def _parse_ymd(value: Any) -> date | None:
    try:
        return datetime.strptime(str(int(value)), "%Y%m%d").date()
    except (TypeError, ValueError):
        return None


def _hm(value: Any) -> tuple[int, int]:
    hours, minutes = divmod(int(value or 0), 100)
    return hours, minutes


class UntisClient:
    """One logged-in WebUntis session. Re-logs in automatically when the session expired."""

    def __init__(self, session: aiohttp.ClientSession, login: UntisLogin) -> None:
        self._http = session
        self.login = login
        self.session_id: str | None = None
        self.person_type: int | None = None
        self.person_id: int | None = None
        self.class_id: int | None = None
        self.display_name = ""

    # ---------------------------------------------------------------- helpers

    @property
    def base(self) -> str:
        return f"https://{self.login.server}/WebUntis"

    def _cookies(self) -> dict[str, str]:
        school = "_" + base64.b64encode(self.login.school.encode()).decode()
        return {"JSESSIONID": self.session_id or "", "schoolname": f'"{school}"'}

    def _cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self._cookies().items())

    async def _post_json(self, url: str, body: dict, headers: dict | None = None) -> tuple[dict, aiohttp.ClientResponse]:
        try:
            async with self._http.post(url, json=body, timeout=TIMEOUT,
                                       headers={"User-Agent": USER_AGENT, "Content-Type": "application/json",
                                                **(headers or {})}) as resp:
                if resp.status >= 400:
                    raise UntisError(f"WebUntis antwortet mit HTTP {resp.status}")
                data = await resp.json(content_type=None)
                return (data if isinstance(data, dict) else {}), resp
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UntisError(f"WebUntis nicht erreichbar: {err}") from err

    @staticmethod
    def _raise_rpc_error(data: dict) -> None:
        error = data.get("error")
        if not error:
            return
        code = error.get("code") if isinstance(error, dict) else None
        message = error.get("message", str(error)) if isinstance(error, dict) else str(error)
        if code in (ERR_BAD_CREDENTIALS, ERR_NOT_AUTHENTICATED) or "auth" in str(message).lower():
            raise UntisAuthError(message, code)
        raise UntisError(message, code)

    @staticmethod
    def _session_from(resp: aiohttp.ClientResponse, result: dict) -> str | None:
        if "JSESSIONID" in resp.cookies:
            return resp.cookies["JSESSIONID"].value
        for header in resp.headers.getall("Set-Cookie", []):
            if "JSESSIONID=" in header:
                return header.split("JSESSIONID=", 1)[1].split(";", 1)[0].strip()
        return result.get("sessionId")

    # ---------------------------------------------------------------- login

    async def async_login(self) -> dict[str, Any]:
        """Log in and return a short summary (name, class)."""
        if self.login.key:
            return await self._login_qr()
        return await self._login_password()

    async def _login_password(self) -> dict[str, Any]:
        body = {"id": CLIENT_NAME, "method": "authenticate", "jsonrpc": "2.0",
                "params": {"user": self.login.user, "password": self.login.password, "client": CLIENT_NAME}}
        data, resp = await self._post_json(f"{self.base}/jsonrpc.do?school={self.login.school}", body)
        self._raise_rpc_error(data)
        result = data.get("result") or {}
        self.session_id = self._session_from(resp, result)
        if not self.session_id:
            raise UntisAuthError("Anmeldung fehlgeschlagen")
        self.person_type = result.get("personType")
        self.person_id = result.get("personId")
        self.class_id = result.get("klasseId")
        self.display_name = self.login.user
        return {"name": self.display_name, "person_type": self.person_type}

    async def _login_qr(self) -> dict[str, Any]:
        try:
            code = totp(self.login.key)
        except (ValueError, TypeError) as err:
            raise UntisAuthError("Der Schlüssel aus dem QR-Code ist ungültig") from err
        body = {"id": CLIENT_NAME, "method": "getUserData2017", "jsonrpc": "2.0",
                "params": [{"auth": {"user": self.login.user, "otp": int(code),
                                     "clientTime": int(time.time() * 1000)},
                            "deviceOs": "AND", "deviceOsVersion": "13"}]}
        url = f"{self.base}/jsonrpc_intern.do?m=getUserData2017&school={self.login.school}&v=i3.2"
        data, resp = await self._post_json(url, body)
        self._raise_rpc_error(data)
        result = data.get("result") or {}
        self.session_id = self._session_from(resp, result)
        if not self.session_id:
            for cookie in self._http.cookie_jar:
                if cookie.key == "JSESSIONID":
                    self.session_id = cookie.value
        if not self.session_id:
            raise UntisAuthError("WebUntis hat keine Sitzung geliefert")
        user = result.get("userData") or {}
        elem_type = user.get("elemType")
        self.person_type = ELEMENT_TYPES.get(str(elem_type).upper(), elem_type) if isinstance(elem_type, str) else elem_type
        self.person_id = user.get("elemId") or user.get("personId")
        classes = user.get("klassenIds") or []
        self.class_id = classes[0] if classes else None
        self.display_name = user.get("displayName") or self.login.user
        return {"name": self.display_name, "person_type": self.person_type}

    # ---------------------------------------------------------------- JSON-RPC with re-login

    async def _rpc(self, method: str, params: dict, retry: bool = True) -> Any:
        if not self.session_id:
            await self.async_login()
        body = {"id": CLIENT_NAME, "method": method, "params": params, "jsonrpc": "2.0"}
        data, _ = await self._post_json(f"{self.base}/jsonrpc.do?school={self.login.school}", body,
                                        {"Cookie": self._cookie_header()})
        try:
            self._raise_rpc_error(data)
        except UntisAuthError:
            if not retry:
                raise
            self.session_id = None
            await self.async_login()
            return await self._rpc(method, params, retry=False)
        return data.get("result")

    async def _rest(self, path: str, params: dict, retry: bool = True) -> dict:
        if not self.session_id:
            await self.async_login()
        try:
            async with self._http.get(f"{self.base}{path}", params=params, timeout=TIMEOUT,
                                      headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                               "Cookie": self._cookie_header()}) as resp:
                if resp.status in (401, 403) and retry:
                    self.session_id = None
                    await self.async_login()
                    return await self._rest(path, params, retry=False)
                if resp.status >= 400:
                    raise UntisError(f"WebUntis antwortet mit HTTP {resp.status} ({path})")
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UntisError(f"WebUntis nicht erreichbar: {err}") from err
        return data if isinstance(data, dict) else {}

    # ---------------------------------------------------------------- data

    def _element(self) -> dict[str, int]:
        if self.person_type in (TYPE_STUDENT, TYPE_TEACHER) and self.person_id:
            return {"id": int(self.person_id), "type": int(self.person_type)}
        if self.class_id:  # e.g. parent accounts: timetable of the class
            return {"id": int(self.class_id), "type": TYPE_CLASS}
        raise UntisError("Für dieses Konto ist kein Stundenplan verfügbar")

    async def async_timetable(self, start: date, end: date, tz) -> list[dict[str, Any]]:
        """Lessons as calendar-like dicts: start, end (aware), summary 'SHORT • ROOM', description, location."""
        if not self.session_id:
            await self.async_login()
        options: dict[str, Any] = {
            "element": self._element(), "startDate": _ymd(start), "endDate": _ymd(end),
            "showInfo": True, "showSubstText": True, "showLsText": True,
            "subjectFields": ["id", "name", "longname"], "roomFields": ["id", "name", "longname"],
            "teacherFields": ["id", "name", "longname"], "klasseFields": ["id", "name"],
        }
        try:
            periods = await self._rpc("getTimetable", {"options": options})
        except UntisError as err:
            if isinstance(err, UntisAuthError):
                raise
            # some schools forbid teacher names for students
            options.pop("teacherFields")
            periods = await self._rpc("getTimetable", {"options": options})
        return [p for p in (self._period(period, tz) for period in periods or []) if p]

    @staticmethod
    def _period(period: dict[str, Any], tz) -> dict[str, Any] | None:
        day = _parse_ymd(period.get("date"))
        if day is None:
            return None
        sh, sm = _hm(period.get("startTime"))
        eh, em = _hm(period.get("endTime"))
        start = datetime(day.year, day.month, day.day, sh, sm, tzinfo=tz)
        end = datetime(day.year, day.month, day.day, eh, em, tzinfo=tz)
        subjects = period.get("su") or []
        rooms = period.get("ro") or []
        teachers = period.get("te") or []
        short = ", ".join(s.get("name", "") for s in subjects if s.get("name")) or period.get("lstext") or "?"
        long = ", ".join(s.get("longname") or s.get("name", "") for s in subjects) or short
        room = ", ".join(r.get("name", "") for r in rooms if r.get("name"))
        teacher = ", ".join(t.get("name", "") for t in teachers if t.get("name"))
        cancelled = period.get("code") == "cancelled"
        lines = [f"Lehrer: {teacher}" if teacher else "", f"Fach: {long}", f"Raum: {room}" if room else ""]
        if period.get("substText"):
            lines.append(f"Info: {period['substText']}")
        if cancelled:
            lines.append("Entfall")
        return {"start": start.isoformat(), "end": end.isoformat(),
                "summary": f"{short}{' (entfällt)' if cancelled else ''} • {room}".rstrip(" •"),
                "description": "\n".join(x for x in lines if x), "location": room}

    async def async_homework(self, start: date, end: date) -> list[dict[str, Any]]:
        """Homework in the format of the Untis integration's homework sensor."""
        data = (await self._rest("/api/homeworks/lessons", {"startDate": _ymd(start), "endDate": _ymd(end)})).get("data") or {}
        lessons = {l.get("id"): l for l in data.get("lessons") or []}
        teachers = {t.get("id"): t for t in data.get("teachers") or []}
        records = {r.get("homeworkId"): r for r in data.get("records") or []}
        result = []
        for hw in data.get("homeworks") or []:
            due = _parse_ymd(hw.get("dueDate"))
            if due is None:
                continue
            lesson = lessons.get(hw.get("lessonId")) or {}
            teacher = teachers.get((records.get(hw.get("id")) or {}).get("teacherId")) or {}
            assigned = _parse_ymd(hw.get("date"))
            result.append({"homework_id": hw.get("id"), "subject": lesson.get("subject", ""),
                           "teacher": teacher.get("name", ""), "completed": bool(hw.get("completed")),
                           "date_assigned": assigned.isoformat() if assigned else None,
                           "due_date": due.isoformat(), "text": (hw.get("text") or "").strip()})
        return result

    async def async_exams(self, start: date, end: date) -> list[dict[str, Any]]:
        """Exams as all-day calendar-like dicts."""
        params: dict[str, Any] = {"startDate": _ymd(start), "endDate": _ymd(end)}
        if self.person_type == TYPE_STUDENT and self.person_id:
            params["studentId"] = self.person_id
        if self.class_id:
            params["klasseId"] = self.class_id
        data = (await self._rest("/api/exams", params)).get("data") or {}
        result = []
        for exam in data.get("exams") or []:
            day = _parse_ymd(exam.get("examDate"))
            if day is None:
                continue
            text = " – ".join(x for x in (exam.get("name"), exam.get("text")) if x)
            result.append({"start": day.isoformat(), "end": (day + timedelta(days=1)).isoformat(),
                           "summary": exam.get("subject") or exam.get("name") or "Prüfung", "description": text})
        return result


# ================================================================ school search


async def async_search_schools(session: aiohttp.ClientSession, query: str) -> list[dict[str, str]]:
    body = {"id": f"untis-notify-{int(time.time() * 1000)}", "method": "searchSchool", "jsonrpc": "2.0",
            "params": [{"search": query}]}
    try:
        async with session.post(SCHOOL_SEARCH_URL, json=body, timeout=TIMEOUT,
                                headers={"Content-Type": "application/json"}) as resp:
            data = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise UntisError(f"Schulsuche nicht erreichbar: {err}") from err
    error = (data or {}).get("error")
    if error:
        # "too many results" comes back as an error
        raise UntisError(error.get("message", "Schulsuche fehlgeschlagen") if isinstance(error, dict) else str(error))
    schools = []
    for school in ((data or {}).get("result") or {}).get("schools") or []:
        server = normalize_server(school.get("server") or school.get("serverUrl") or "")
        if server and school.get("loginName"):
            schools.append({"server": server, "school": school["loginName"],
                            "name": school.get("displayName") or school["loginName"],
                            "address": school.get("address") or ""})
    return schools
