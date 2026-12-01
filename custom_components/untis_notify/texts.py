"""Pure helpers: parse WebUntis calendar data and build message / speech texts.

No Home Assistant imports here, so this module is unit-testable on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import re

CANCEL_WORDS = ("entf", "ausfall", "cancel")
WEEKDAYS_SHORT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
WEEKDAYS_LONG = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]

_RE_FACH = re.compile(r"Fach:\s*(.+)")
_RE_LEHRER = re.compile(r"Lehrer:\s*(.+)")
_RE_RAUM = re.compile(r"Raum:\s*(.+)")


@dataclass(frozen=True)
class Lesson:
    """One lesson (one calendar event) of the timetable."""

    start: datetime
    end: datetime
    short: str
    long: str
    room: str
    teacher: str
    cancelled: bool = False

    @property
    def key(self) -> str:
        return "|".join((self.start.isoformat(), self.short, self.room, self.teacher, str(self.cancelled)))


@dataclass
class Homework:
    due: date
    subject: str
    text: str
    completed: bool = False
    teacher: str = ""


@dataclass
class Exam:
    day: date
    subject: str
    text: str
    start: datetime | None = None


@dataclass
class Change:
    """One changed lesson slot."""

    start: datetime
    subject: str
    details: list[str] = field(default_factory=list)  # short notes (legacy table)
    spoken: str = ""  # for speech
    icon: str = "🔄"
    text: str = ""  # one readable line with **bold** markup (messages)


# ================================================================ parsing


def _first(regex: re.Pattern, text: str) -> str:
    match = regex.search(text or "")
    return match.group(1).strip() if match else ""


def is_cancelled(summary: str, description: str | None) -> bool:
    text = f"{summary or ''} {description or ''}".lower()
    return any(word in text for word in CANCEL_WORDS)


def lesson_from_event(event: dict, parse_dt) -> Lesson | None:
    """Build a Lesson from a calendar.get_events item (all-day events are skipped)."""
    start, end = parse_dt(str(event.get("start", ""))), parse_dt(str(event.get("end", "")))
    if not isinstance(start, datetime) or not isinstance(end, datetime) or len(str(event.get("start", ""))) <= 10:
        return None
    summary = event.get("summary") or ""
    description = event.get("description") or ""
    parts = [p.strip() for p in summary.split(" • ")]
    short = re.sub(r"\(entf[^)]*\)", "", parts[0], flags=re.I).strip() if parts else ""
    room = (event.get("location") or _first(_RE_RAUM, description) or (parts[1] if len(parts) > 1 else "")).strip()
    return Lesson(
        start=start,
        end=end,
        short=short,
        long=_first(_RE_FACH, description) or short,
        room=room,
        teacher=_first(_RE_LEHRER, description),
        cancelled=is_cancelled(summary, description),
    )


def subject_names(lessons: list[Lesson]) -> dict[str, str]:
    """Map short subject codes to long names, learned from the timetable."""
    return {l.short: l.long for l in lessons if l.short and l.long and l.long != l.short}


def homework_from_sensor(items: list[dict], parse_date) -> list[Homework]:
    """Parse the `homeworks` attribute of the WebUntis (JonasJoKuJonas) homework sensor."""
    result = []
    for item in items or []:
        due = parse_date(str(item.get("due_date", ""))[:10])
        if due is None:
            continue
        result.append(Homework(due=due, subject=str(item.get("subject") or ""),
                               text=str(item.get("text") or "").strip(), completed=bool(item.get("completed")),
                               teacher=str(item.get("teacher") or "")))
    return result


def homework_from_calendar(events: list[dict], parse_date) -> list[Homework]:
    """All-day homework events: end date is exclusive -> due = end - 1 day."""
    result = []
    for event in events or []:
        raw_end = str(event.get("end", ""))
        end = parse_date(raw_end[:10])
        if end is None:
            continue
        due = end - timedelta(days=1) if len(raw_end) <= 10 else end
        result.append(Homework(due=due, subject=str(event.get("summary") or "").split(" • ")[0],
                               text=str(event.get("description") or "").strip()))
    return result


def exams_from_calendar(events: list[dict], parse_date, parse_dt) -> list[Exam]:
    result = []
    for event in events or []:
        raw = str(event.get("start", ""))
        day = parse_date(raw[:10])
        if day is None:
            continue
        start = parse_dt(raw) if len(raw) > 10 else None
        summary = str(event.get("summary") or "")
        result.append(Exam(day=day, subject=summary.split(" • ")[0].strip() or summary,
                           text=str(event.get("description") or "").strip(), start=start))
    return result


def group_same_start(lessons: list[Lesson]) -> dict[datetime, list[Lesson]]:
    """Group active lessons by start time (parallel groups / two teachers)."""
    groups: dict[datetime, list[Lesson]] = {}
    for lesson in sorted(lessons, key=lambda l: l.start):
        if not lesson.cancelled:
            groups.setdefault(lesson.start, []).append(lesson)
    return groups


def uniq(values) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def describe_group(group: list[Lesson]) -> tuple[str, str]:
    """Return (subject, 'room (teacher), ...') for lessons starting together."""
    subject = " / ".join(uniq(l.long for l in group))
    rooms = ", ".join(uniq(f"{l.room} ({l.teacher})" if l.teacher else l.room for l in group))
    return subject, rooms


# ================================================================ lesson reminders


def lesson_variables(group: list[Lesson], same_day: list[Lesson], now: datetime, hm) -> dict:
    """Variables for reminder templates (and for the default texts)."""
    subject, rooms = describe_group(group)
    start = group[0].start
    end = max(l.end for l in group)
    active = [l for l in same_day if not l.cancelled]
    later = [l for l in active if l.start > start]
    after_end = [l for l in active if l.start >= end]
    nxt = None
    if after_end:
        first = min(l.start for l in after_end)
        nxt = [l for l in after_end if l.start == first]
    starts = sorted({l.start for l in active})
    prev_rooms = {l.room for l in active if starts and start in starts and starts.index(start) > 0
                  and l.start == starts[starts.index(start) - 1]}
    return {
        "subject": subject,
        "short": " / ".join(uniq(l.short for l in group)),
        "room": ", ".join(uniq(l.room for l in group)),
        "teacher": ", ".join(uniq(l.teacher for l in group)),
        "rooms": rooms,
        "start": hm(start),
        "end": hm(end),
        "minutes_left": max(0, round((end - now).total_seconds() / 60)),
        "lessons_after": len({l.start for l in later}),
        "school_end": hm(max(l.end for l in active)) if active else hm(end),
        "is_first": bool(starts) and start == starts[0],
        "is_last": not later,
        "room_changed": bool(prev_rooms) and not ({l.room for l in group} & prev_rooms),
        "next_subject": describe_group(nxt)[0] if nxt else "",
        "next_rooms": describe_group(nxt)[1] if nxt else "",
        "next_start": hm(nxt[0].start) if nxt else "",
    }


def _who(rooms: str, teacher: str) -> str:
    parts = [f"📍 Raum {rooms}" if rooms else "", f"👤 {teacher}" if teacher else ""]
    return " · ".join(p for p in parts if p)


def default_start(v: dict, minutes: int) -> tuple[str, str]:
    title = f"📚 **{v['subject']}** in {minutes} Minuten"
    lines = [f"🕗 {v['start']} – {v['end']}"]
    if who := _who(v["room"], v["teacher"]):
        lines.append(who)
    if v.get("room_changed") and not v.get("is_first"):
        lines.append("🚶 Raumwechsel!")
    if v["lessons_after"] == 0:
        lines.append("🎉 Letzte Stunde heute")
    else:
        n = v["lessons_after"]
        lines.append(f"⏭️ Danach noch {n} {'Stunde' if n == 1 else 'Stunden'} · Schluss {v['school_end']}")
    return title, "\n".join(lines)


def default_half(v: dict) -> tuple[str, str]:
    return f"⏳ **Halbzeit** · {v['subject']}", f"Noch {v['minutes_left']} Minuten · Ende {v['end']}"


def default_end(v: dict, minutes: int) -> tuple[str, str]:
    title = f"🔔 **{v['subject']}** endet um {v['end']}"
    if not v["next_subject"]:
        return title, "🎉 Danach hast du Schluss!"
    lines = [f"➡️ Danach **{v['next_subject']}** um {v['next_start']}"]
    if v.get("next_rooms"):
        lines.append(f"📍 Raum {v['next_rooms']}")
    return title, "\n".join(lines)


# kept for backwards compatibility of callers/tests
def msg_lesson_soon(group, same_day, minutes, hm):
    return default_start(lesson_variables(group, same_day, group[0].start, hm), minutes)


def msg_half_time(group, now, hm):
    return default_half(lesson_variables(group, group, now, hm))


def msg_lesson_ending(group, same_day, minutes, hm):
    return default_end(lesson_variables(group, same_day, group[0].start, hm), minutes)


# ================================================================ timetable changes


def _speak_time(dt: datetime) -> str:
    return f"{dt.hour} Uhr" if dt.minute == 0 else f"{dt.hour} Uhr {dt.minute}"


def _rooms_teachers(lessons: list[Lesson]) -> str:
    return ", ".join(uniq(" · ".join(x for x in (f"Raum {l.room}" if l.room else "", l.teacher) if x) for l in lessons))


def diff_timetable(old: list[Lesson], new: list[Lesson], window_start: datetime, window_end: datetime, local,
                   names: dict[str, str] | None = None) -> list[Change]:
    """Compare two timetable snapshots inside the window and return the changed slots."""
    names = names or {}

    def in_window(l: Lesson) -> bool:
        return window_start <= l.start < window_end

    old_l = [l for l in old if in_window(l)]
    new_l = [l for l in new if in_window(l)]
    old_keys, new_keys = {l.key for l in old_l}, {l.key for l in new_l}
    gone = [l for l in old_l if l.key not in new_keys]
    added = [l for l in new_l if l.key not in old_keys]

    changes: list[Change] = []
    for slot in sorted({l.start for l in gone + added}):
        w = [l for l in gone if l.start == slot]
        d = [l for l in added if l.start == slot]
        subject = (d or w)[0].short
        long = names.get(subject, (d or w)[0].long)
        if not d:
            icon, det, spoken = "➖", ["gestrichen ➖"], f"{long} ist gestrichen"
            text = f"~~{long}~~ – gestrichen"
        elif all(l.cancelled for l in d) and not any(l.cancelled for l in w):
            icon, det, spoken = "❌", ["entfällt ❌"], f"{long} entfällt"
            text = f"**{long}** entfällt"
        elif not w:
            icon = "➕"
            det = [f"neu {x} ➕" for x in uniq(f"{l.short} {l.room}·{l.teacher}".strip("·") for l in d)]
            spoken = f"neu: {long} in Raum {', '.join(uniq(l.room for l in d))}"
            still = [l for l in new_l if l.start == slot and l not in d and not l.cancelled]
            text = (f"**{long}** – zusätzlich {_rooms_teachers(d)}" if still
                    else f"**{long}** – neu ({_rooms_teachers(d)})")
        elif len(w) == 1 and len(d) == 1:
            a, b = w[0], d[0]
            det, said, parts = [], [], []
            icon = "🔄"
            if a.short != b.short:
                det.append(f"Fach {a.short}→{b.short}")
                said.append(f"{names.get(b.short, b.long)} statt {names.get(a.short, a.long)}")
                long = names.get(b.short, b.long)
                parts.append(f"statt ~~{names.get(a.short, a.long)}~~")
            if a.room != b.room:
                det.append(f"Raum {a.room}→{b.room}")
                said.append(f"jetzt in Raum {b.room}")
                parts.append(f"Raum ~~{a.room}~~ → **{b.room}**")
            if a.teacher != b.teacher:
                det.append(f"Lehrer {a.teacher}→{b.teacher}")
                said.append(f"bei {b.teacher}")
                parts.append(f"👤 ~~{a.teacher or '–'}~~ → **{b.teacher or '–'}**")
            if a.cancelled and not b.cancelled:
                det.append("findet wieder statt ✅")
                said.append("findet wieder statt")
                parts.append("findet wieder statt")
                icon = "✅"
            det = det or ["geändert"]
            spoken = f"{long} " + ", ".join(said or ["geändert"])
            text = f"**{long}** – " + ", ".join(parts or ["geändert"])
        else:
            icon = "🔄"
            det = ["vorher " + ", ".join(uniq(f"{l.room}·{l.teacher}" for l in w)),
                   "jetzt " + ", ".join(uniq(f"{l.room}·{l.teacher}" for l in d))]
            spoken = f"{long} jetzt in Raum {', '.join(uniq(l.room for l in d))}"
            text = f"**{long}** – jetzt {_rooms_teachers(d)} (vorher {_rooms_teachers(w)})"
        dt = local(slot)
        changes.append(Change(start=slot, subject=subject, details=det, icon=icon, text=text,
                              spoken=f"{WEEKDAYS_LONG[dt.weekday()]} um {_speak_time(dt)}: {spoken}"))
    return changes


def date_label(day: date, today: date | None = None) -> str:
    """'Heute, Di 1.12.' / 'Morgen, Mi 2.12.' / 'Donnerstag, 3.12.'"""
    short = f"{WEEKDAYS_SHORT[day.weekday()]} {day.day}.{day.month}."
    if today is not None and (day - today).days in (0, 1, 2):
        return f"{cap(day_word(day, today))}, {short}"
    return f"{WEEKDAYS_LONG[day.weekday()]}, {day.day}.{day.month}."


def changes_message(changes: list[Change], local, today: date | None = None) -> str:
    """Changes grouped by day, one readable line per lesson (phone friendly)."""
    days: dict[date, list[Change]] = {}
    for c in sorted(changes, key=lambda c: c.start):
        days.setdefault(local(c.start).date(), []).append(c)
    blocks = []
    for day, items in days.items():
        lines = [f"📅 **{date_label(day, today)}**"]
        lines += [f"{c.icon} {local(c.start):%H:%M} · {c.text}" for c in items]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def changes_table(changes: list[Change], local) -> str:
    """Legacy monospace table (kept for templates/compatibility)."""
    if not changes:
        return ""
    fmt = "{:<6} {:<5} {:<5} {}"
    rows = [fmt.format("Tag", "Zeit", "Fach", "Änderung"), "─" * 30]
    for c in changes:
        dt = local(c.start)
        for i, line in enumerate(c.details):
            if i == 0:
                rows.append(fmt.format(f"{WEEKDAYS_SHORT[dt.weekday()]} {dt:%d.}", f"{dt:%H:%M}", c.subject[:5], line))
            else:
                rows.append(fmt.format("", "", "", line))
    return "\n".join(rows)


# ================================================================ homework / exams / plan


def select_homework(items: list[Homework], today: date, days: int, include_overdue: bool,
                    subjects: list[str] | None = None) -> tuple[list[Homework], list[Homework]]:
    """Return (due within `days` days starting today, overdue) - both without completed items."""
    open_items = [h for h in items if not h.completed and (not subjects or h.subject in subjects)]
    upcoming = sorted((h for h in open_items if today <= h.due < today + timedelta(days=days)),
                      key=lambda h: (h.due, h.subject))
    overdue = sorted((h for h in open_items if h.due < today), key=lambda h: h.due) if include_overdue else []
    return upcoming, overdue


def select_exams(items: list[Exam], today: date, days: int, subjects: list[str] | None = None) -> list[Exam]:
    return sorted((e for e in items if today <= e.day < today + timedelta(days=days)
                   and (not subjects or e.subject in subjects)), key=lambda e: e.day)


def day_word(day: date, today: date) -> str:
    delta = (day - today).days
    if delta == 0:
        return "heute"
    if delta == 1:
        return "morgen"
    if delta == 2:
        return "übermorgen"
    if 0 < delta < 7:
        return f"am {WEEKDAYS_LONG[day.weekday()]}"
    return f"am {WEEKDAYS_LONG[day.weekday()]}, {day.day}.{day.month}."


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def speakable(text: str) -> str:
    """Make homework text speech friendly."""
    text = re.sub(r"\bS\.\s*(\d)", r"Seite \1", text)
    text = re.sub(r"\bSA\b", "Schularbeit", text)
    text = re.sub(r"\bBsp\.?\s*", "Beispiel ", text)
    text = re.sub(r"\bz\.\s?B\.", "zum Beispiel", text)
    text = re.sub(r"[.;:,]?\s*\n+\s*", ". ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.rstrip(".") + "." if text else ""


def day_plan(lessons: list[Lesson], day: date, local) -> dict | None:
    active = sorted((l for l in lessons if not l.cancelled and local(l.start).date() == day), key=lambda l: l.start)
    if not active:
        return None
    starts = sorted({l.start for l in active})
    first = [l for l in active if l.start == starts[0]]
    subject, _ = describe_group(first)
    return {
        "date": day,
        "count": len(starts),
        "start": local(starts[0]),
        "end": local(max(l.end for l in active)),
        "first_subject": subject,
        "first_room": ", ".join(uniq(l.room for l in first)),
        "subjects": uniq(l.long for l in active),
        "cancelled": len([l for l in lessons if l.cancelled and local(l.start).date() == day]),
    }


def next_school_day(lessons: list[Lesson], after: date, local) -> date | None:
    days = sorted({local(l.start).date() for l in lessons if not l.cancelled and local(l.start).date() > after})
    return days[0] if days else None


@dataclass
class Content:
    """Everything a schedule may talk about."""

    today: date
    homework_days: int
    homework: list[Homework]
    overdue: list[Homework]
    exams: list[Exam]
    plan: dict | None
    changes: list[Change]
    names: dict[str, str]

    def name(self, short: str) -> str:
        return self.names.get(short, short)

    @property
    def is_empty(self) -> bool:
        return not (self.homework or self.overdue or self.exams or self.changes)

    def is_empty_for(self, blocks: list[str]) -> bool:
        """Nothing worth telling for the selected blocks (the day plan alone does not count)."""
        found = {"homework": self.homework, "overdue": self.overdue, "exams": self.exams, "changes": self.changes}
        return not any(found.get(b) for b in blocks)


def _speech_blocks(c: Content, blocks: list[str]) -> list[str]:
    out: list[str] = []
    for block in blocks:
        if block == "homework":
            if not c.homework:
                out.append(f"Für die nächsten {c.homework_days} Tage hast du keine offenen Hausübungen.")
                continue
            n = len(c.homework)
            items = [f"{cap(day_word(h.due, c.today))} in {c.name(h.subject)}: {speakable(h.text)}" for h in c.homework]
            out.append(f"Du hast {n} Hausübung{'en' if n != 1 else ''} in den nächsten {c.homework_days} Tagen.")
            out.extend(items)
        elif block == "exams" and c.exams:
            for e in c.exams:
                extra = f" {speakable(e.text)}" if e.text else ""
                out.append(f"{cap(day_word(e.day, c.today))} hast du eine Prüfung in {c.name(e.subject)}.{extra}")
        elif block == "overdue" and c.overdue:
            n = len(c.overdue)
            subjects = ", ".join(uniq(c.name(h.subject) for h in c.overdue))
            out.append(f"Außerdem {'ist' if n == 1 else 'sind'} {n} Hausübung{'en' if n != 1 else ''} überfällig, in {subjects}.")
        elif block == "plan" and c.plan:
            p = c.plan
            when = day_word(p["date"], c.today)
            out.append(f"{cap(when)} hast du {p['count']} Stunden, von {_speak_time(p['start'])} bis {_speak_time(p['end'])}. "
                       f"Du beginnst mit {p['first_subject']} in Raum {p['first_room']}.")
        elif block == "changes" and c.changes:
            out.append(f"Es gibt {len(c.changes)} Stundenplanänderung{'en' if len(c.changes) != 1 else ''}.")
            out.extend(ch.spoken + "." for ch in c.changes)
    return out


def build_speech(c: Content, blocks: list[str], greeting: str, closing: str, max_len: int) -> str:
    """Spoken text, at most max_len characters. Whole sentences are dropped from the end if needed."""
    head = greeting.strip()
    tail = closing.strip()
    parts = _speech_blocks(c, blocks)
    for keep in range(len(parts), 0, -1):
        missing = len(parts) - keep
        more = " Den Rest schicke ich dir als Nachricht." if missing else ""
        text = " ".join(x for x in [head, *parts[:keep]] if x) + more + (" " + tail if tail else "")
        if len(text) <= max_len:
            return text.strip()
    text = " ".join(x for x in [head, *parts, tail] if x)
    if len(text) <= max_len:
        return text
    cut = text[: max_len - 1].rsplit(" ", 1)[0].rstrip(",.:;")
    return cut + "…"


def build_message(c: Content, blocks: list[str], local) -> str:
    """Written overview (Telegram / WhatsApp / notify) with **bold** markup, one block per topic."""
    sections: list[str] = []
    for block in blocks:
        lines: list[str] = []
        if block == "plan" and c.plan:
            p = c.plan
            n = p["count"]
            lines += [f"🗓️ **{date_label(p['date'], c.today)}**",
                      f"{n} {'Stunde' if n == 1 else 'Stunden'} · {p['start']:%H:%M} – {p['end']:%H:%M}",
                      f"Zuerst **{p['first_subject']}** (Raum {p['first_room']})"]
            if p.get("cancelled"):
                lines.append(f"❌ {p['cancelled']} Stunde(n) entfallen")
        elif block == "homework":
            if not c.homework:
                lines.append(f"✅ Keine offenen Hausübungen für die nächsten {c.homework_days} Tage")
            else:
                lines.append(f"📝 **Hausübungen** · nächste {c.homework_days} Tage")
                for h in c.homework:
                    lines.append(f"\n📅 **{date_label(h.due, c.today)}** · {c.name(h.subject)}")
                    lines += [f"• {part.strip()}" for part in h.text.splitlines() if part.strip()]
        elif block == "exams" and c.exams:
            lines.append("🎓 **Prüfungen**")
            lines += [f"• **{date_label(e.day, c.today)}** · {c.name(e.subject)}"
                      + (f" – {e.text.splitlines()[0]}" if e.text else "") for e in c.exams]
        elif block == "overdue" and c.overdue:
            lines.append(f"⚠️ **Überfällig** ({len(c.overdue)})")
            lines += [f"• {c.name(h.subject)} ({h.due.day}.{h.due.month}.): {h.text.splitlines()[0] if h.text else ''}"
                      for h in c.overdue]
        elif block == "changes" and c.changes:
            lines.append("⚠️ **Stundenplanänderungen**")
            lines.append(changes_message(c.changes, local, c.today))
        if lines:
            sections.append("\n".join(lines))
    return "\n\n".join(sections)


def content_variables(c: Content) -> dict:
    """Variables for user templates of schedules."""
    return {
        "today": c.today,
        "weekday": WEEKDAYS_LONG[c.today.weekday()],
        "homework": [{"due": h.due, "day": day_word(h.due, c.today), "subject": c.name(h.subject), "short": h.subject,
                      "text": h.text, "spoken": speakable(h.text)} for h in c.homework],
        "overdue": [{"due": h.due, "subject": c.name(h.subject), "text": h.text} for h in c.overdue],
        "exams": [{"date": e.day, "day": day_word(e.day, c.today), "subject": c.name(e.subject), "text": e.text}
                  for e in c.exams],
        "plan": c.plan,
        "changes": [ch.spoken for ch in c.changes],
        "homework_days": c.homework_days,
    }


# ---------------------------------------------------------------- backwards compatible helpers


def homework_message(upcoming, overdue, today, days, names):
    c = Content(today, days, upcoming, overdue, [], None, [], names)
    return build_message(c, ["homework", "overdue"], lambda d: d)


def homework_speech(upcoming, overdue, today, days, names, max_len, greeting=""):
    c = Content(today, days, upcoming, overdue, [], None, [], names)
    return build_speech(c, ["homework", "overdue"], greeting, "", max_len)
