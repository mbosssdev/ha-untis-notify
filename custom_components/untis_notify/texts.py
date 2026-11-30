"""Pure helpers: parse WebUntis calendar data and build message texts.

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
        return "|".join((self.start.isoformat(), self.short, self.room, self.teacher))


@dataclass
class Homework:
    """One homework item."""

    due: date
    subject: str
    text: str
    completed: bool = False
    teacher: str = ""
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------- parsing


def _first(regex: re.Pattern, text: str) -> str:
    match = regex.search(text or "")
    return match.group(1).strip() if match else ""


def is_cancelled(summary: str, description: str | None) -> bool:
    text = f"{summary or ''} {description or ''}".lower()
    return any(word in text for word in CANCEL_WORDS)


def lesson_from_event(event: dict, parse_dt) -> Lesson | None:
    """Build a Lesson from a calendar.get_events item (all-day events are skipped)."""
    start, end = parse_dt(event.get("start")), parse_dt(event.get("end"))
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        return None
    summary = event.get("summary") or ""
    description = event.get("description") or ""
    parts = [p.strip() for p in summary.split(" • ")]
    short = parts[0].replace("(entfällt)", "").strip() if parts else ""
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
        due = parse_date(str(item.get("due_date", "")))
        if due is None:
            continue
        result.append(
            Homework(
                due=due,
                subject=str(item.get("subject") or ""),
                text=str(item.get("text") or "").strip(),
                completed=bool(item.get("completed")),
                teacher=str(item.get("teacher") or ""),
            )
        )
    return result


def homework_from_calendar(events: list[dict], parse_date) -> list[Homework]:
    """Parse all-day homework calendar events (end date is exclusive -> due = end - 1 day)."""
    result = []
    for event in events or []:
        end = parse_date(str(event.get("end", ""))[:10])
        if end is None:
            continue
        result.append(
            Homework(
                due=end - timedelta(days=1),
                subject=str(event.get("summary") or ""),
                text=str(event.get("description") or "").strip(),
            )
        )
    return result


def group_same_start(lessons: list[Lesson]) -> dict[datetime, list[Lesson]]:
    """Group active lessons by start time (parallel groups / two teachers)."""
    groups: dict[datetime, list[Lesson]] = {}
    for lesson in sorted(lessons, key=lambda l: l.start):
        if not lesson.cancelled:
            groups.setdefault(lesson.start, []).append(lesson)
    return groups


def _uniq(values) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def describe_group(group: list[Lesson]) -> tuple[str, str]:
    """Return (subject, 'room (teacher), ...') for lessons starting together."""
    subject = " / ".join(_uniq(l.long for l in group))
    rooms = ", ".join(_uniq(f"{l.room} ({l.teacher})" if l.teacher else l.room for l in group))
    return subject, rooms


# ---------------------------------------------------------------- lesson messages


def msg_lesson_soon(group: list[Lesson], later: list[Lesson], minutes: int, hm) -> tuple[str, str]:
    """'Stunde in X Minuten' - group = lessons starting now, later = rest of the day."""
    subject, rooms = describe_group(group)
    first = group[0]
    title = f"📚 {subject} in {minutes} Minuten"
    lines = [f"🏫 {rooms}", f"🕐 {hm(first.start)} – {hm(max(l.end for l in group))}"]
    rest = [l for l in later if not l.cancelled and l.start > first.start]
    if not rest:
        lines.append("🎉 Letzte Stunde heute!")
    else:
        count = len({l.start for l in rest})
        lines.append(f"📊 Danach noch {count} Stunde(n) – Schluss um {hm(max(l.end for l in rest))}")
    return title, "\n".join(lines)


def msg_half_time(group: list[Lesson], now: datetime, hm) -> tuple[str, str]:
    subject, _ = describe_group(group)
    end = max(l.end for l in group)
    left = max(0, round((end - now).total_seconds() / 60))
    return f"⏳ Halbzeit: {subject}", f"Noch {left} Minuten – Ende um {hm(end)}"


def msg_lesson_ending(group: list[Lesson], following: list[Lesson], minutes: int, hm) -> tuple[str, str]:
    subject, _ = describe_group(group)
    end = max(l.end for l in group)
    title = f"🔔 {subject} endet in {minutes} Minuten ({hm(end)})"
    nxt = [l for l in following if not l.cancelled and l.start >= end]
    if not nxt:
        return title, "🎉 Danach hast du Schluss!"
    first_start = min(l.start for l in nxt)
    nsubject, nrooms = describe_group([l for l in nxt if l.start == first_start])
    return title, f"➡️ Danach: {nsubject} um {hm(first_start)}\n🏫 {nrooms}"


# ---------------------------------------------------------------- timetable changes


def diff_timetable(old: list[Lesson], new: list[Lesson], window_start: datetime, window_end: datetime, local) -> list[str]:
    """Compare two timetable snapshots inside the overlapping window.

    Returns table rows like the original Telegram automation ('Tag Zeit Fach Änderung').
    """
    def in_window(l: Lesson) -> bool:
        return window_start <= l.start < window_end

    old_l = [l for l in old if in_window(l)]
    new_l = [l for l in new if in_window(l)]
    old_keys = {l.key + "|" + str(l.cancelled) for l in old_l}
    new_keys = {l.key + "|" + str(l.cancelled) for l in new_l}
    gone = [l for l in old_l if l.key + "|" + str(l.cancelled) not in new_keys]
    added = [l for l in new_l if l.key + "|" + str(l.cancelled) not in old_keys]

    fmt = "{:<6} {:<5} {:<5} {}"
    rows: list[str] = []
    for slot in sorted({l.start for l in gone + added}):
        w = [l for l in gone if l.start == slot]
        d = [l for l in added if l.start == slot]
        subject = (d or w)[0].short
        if not d:
            det = ["gestrichen ➖"]
        elif all(l.cancelled for l in d) and not any(l.cancelled for l in w):
            det = ["entfällt ❌"]
        elif not w:
            det = [f"neu {x} ➕" for x in _uniq(f"{l.short} {l.room}·{l.teacher}".strip("·") for l in d)]
        elif len(w) == 1 and len(d) == 1:
            a, b = w[0], d[0]
            det = []
            if a.short != b.short:
                det.append(f"Fach {a.short}→{b.short}")
            if a.room != b.room:
                det.append(f"Raum {a.room}→{b.room}")
            if a.teacher != b.teacher:
                det.append(f"Lehrer {a.teacher}→{b.teacher}")
            if a.cancelled and not b.cancelled:
                det.append("findet wieder statt ✅")
            det = det or ["geändert"]
        else:
            det = [
                "vorher " + ", ".join(_uniq(f"{l.room}·{l.teacher}" for l in w)),
                "jetzt " + ", ".join(_uniq(f"{l.room}·{l.teacher}" for l in d)),
            ]
        dt = local(slot)
        for i, line in enumerate(det):
            if i == 0:
                rows.append(fmt.format(f"{WEEKDAYS_SHORT[dt.weekday()]} {dt:%d.}", f"{dt:%H:%M}", subject[:5], line))
            else:
                rows.append(fmt.format("", "", "", line))
    if not rows:
        return []
    return [fmt.format("Tag", "Zeit", "Fach", "Änderung"), "─" * 30, *rows]


# ---------------------------------------------------------------- homework


def select_homework(items: list[Homework], today: date, days: int, include_overdue: bool) -> tuple[list[Homework], list[Homework]]:
    """Return (due within `days` days starting today, overdue) - both without completed items."""
    open_items = [h for h in items if not h.completed]
    upcoming = sorted((h for h in open_items if today <= h.due < today + timedelta(days=days)), key=lambda h: (h.due, h.subject))
    overdue = sorted((h for h in open_items if h.due < today), key=lambda h: h.due) if include_overdue else []
    return upcoming, overdue


def day_word(due: date, today: date) -> str:
    delta = (due - today).days
    if delta == 0:
        return "heute"
    if delta == 1:
        return "morgen"
    if delta == 2:
        return "übermorgen"
    return f"am {WEEKDAYS_LONG[due.weekday()]}"


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _speakable(text: str) -> str:
    """Make homework text speech friendly."""
    text = re.sub(r"\bS\.\s*(\d)", r"Seite \1", text)
    text = re.sub(r"\bSA\b", "Schularbeit", text)
    text = re.sub(r"[.;:,]?\s*\n+\s*", ". ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.rstrip(".") + "."


def homework_message(upcoming: list[Homework], overdue: list[Homework], today: date, days: int, names: dict[str, str]) -> str:
    """Full written homework overview (Telegram / WhatsApp text)."""
    if not upcoming and not overdue:
        return f"✅ Keine offenen Hausübungen für die nächsten {days} Tage."
    lines = [f"📝 Hausübungen – nächste {days} Tage"]
    for h in upcoming:
        lines.append(f"\n📅 {_cap(day_word(h.due, today))} ({h.due:%d.%m.}) – {names.get(h.subject, h.subject)}")
        lines.extend(f"  • {part.strip()}" for part in h.text.splitlines() if part.strip())
    if overdue:
        lines.append(f"\n⚠️ Überfällig: {len(overdue)}")
        for h in overdue:
            first = h.text.splitlines()[0] if h.text else ""
            lines.append(f"  • {names.get(h.subject, h.subject)} ({h.due:%d.%m.}): {first}")
    return "\n".join(lines)


def homework_speech(upcoming: list[Homework], overdue: list[Homework], today: date, days: int, names: dict[str, str], max_len: int, greeting: str = "") -> str:
    """Spoken homework text for the WhatsApp call, at most `max_len` characters."""
    intro = (greeting.strip() + " ") if greeting.strip() else ""
    if not upcoming and not overdue:
        return (intro + f"Du hast für die nächsten {days} Tage keine offenen Hausübungen. Schönen Tag noch!")[:max_len]
    if upcoming:
        count = len(upcoming)
        intro += f"Du hast {count} Hausübung{'en' if count != 1 else ''} in den nächsten {days} Tagen. "
    parts = [f"{_cap(day_word(h.due, today))} in {names.get(h.subject, h.subject)}: {_speakable(h.text)}" for h in upcoming]
    outro = ""
    if overdue:
        outro = f" Außerdem {'ist' if len(overdue) == 1 else 'sind'} {len(overdue)} Hausübung{'en' if len(overdue) != 1 else ''} überfällig."

    # Fit into max_len: drop whole items from the end and say how many are missing.
    for keep in range(len(parts), 0, -1):
        missing = len(parts) - keep
        tail = f" Und {missing} weitere, siehe Nachricht." if missing else ""
        text = intro + " ".join(parts[:keep]) + tail + outro
        if len(text) <= max_len:
            return text.strip()
    if parts:
        # Not even the first item fits: shorten it on a word boundary.
        missing = len(parts) - 1
        tail = f" Und {missing} weitere, siehe Nachricht." if missing else " Details in der Nachricht."
        room = max_len - len(intro) - len(tail) - len(outro) - 1
        if room > 20:
            first = parts[0][:room].rsplit(" ", 1)[0].rstrip(",.:;") + "…"
            return (intro + first + tail + outro).strip()
    # Even the intro is too long: hard cut on a word boundary.
    text = (intro + " ".join(parts) + outro)[: max_len - 1]
    return text.rsplit(" ", 1)[0] + "…"
