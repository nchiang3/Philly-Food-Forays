"""Take-home copies of the tour plan: PDF, Word, calendar (.ics), and email.

Everything here is built with the Python standard library, so exports need
no extra packages, accounts, or API keys. :func:`build_tour_plan` gathers the
plan once (stops in map order, times, addresses, hours, and why each stop
was picked), and each writer turns that same plan into one file format.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from io import BytesIO
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape
from zipfile import ZIP_DEFLATED, ZipFile

from . import care_notes
from .custom_stops import day_hours, is_custom
from .hours import WEEKDAYS, format_clock
from .weather import DayWeather, advice, stop_weather, summary as weather_summary, window_summary
from .multi_food import FOOD_COLUMN, foods_label, stop_foods
from .route import CUMULATIVE_COLUMN, LEG_COLUMN, WALK_MINUTES_COLUMN
from .schedule import DEFAULT_MINUTES_PER_STOP, leg_walk_minutes, stay_minutes
from .stop_details import (
    full_address,
    google_maps_place_url,
    planned_visits,
    row_weekly_hours,
    timing_notes,
    why_picked,
)


TIMEZONE = "America/New_York"
MAILTO_MAX_LENGTH = 1900  # Many mail apps cut off longer mailto: links.
HOURS_KEY = "hours_json"


@dataclass(frozen=True)
class PlanStop:
    """One stop on the take-home plan."""

    number: int | None  # Map number; None for stops that didn't fit the plan.
    name: str
    address: str
    maps_url: str
    start_minute: int | None  # Planned arrival, minutes after midnight.
    stay_minutes: int
    walk_miles: float | None
    walk_minutes: int | None
    day_hours: str | None  # Hours on the visit day, when one is set.
    week_hours: list[tuple[str, str]]
    notes: list[str]
    reasons: list[str]
    food: str | None = None  # Set on tours of several foods.
    other_foods: tuple[str, ...] = ()  # Other chosen foods this stop serves.

    @property
    def arrive(self) -> str | None:
        return None if self.start_minute is None else format_clock(self.start_minute)

    @property
    def heading(self) -> str:
        if self.number is None:
            return f"{self.name} (didn't fit the plan)"
        return f"{self.number}. {self.name}"


@dataclass(frozen=True)
class TourPlan:
    """Everything the exports need, in map order."""

    title: str
    summary: list[str]
    stops: list[PlanStop]
    directions_urls: list[str] = field(default_factory=list)
    weekday: str | None = None
    timed: bool = False  # True when times come from a planned visit window.

    @property
    def mapped_stops(self) -> list[PlanStop]:
        return [stop for stop in self.stops if stop.number is not None]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def build_tour_plan(
    route_rows: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
    rank_by_id: dict[str, int],
    total_matches: int,
    food: str,
    restaurants_by_id: dict[str, dict[str, Any]],
    planned_window: tuple[str, time, time, int] | None,
    distance_start_label: str | None = None,
    *,
    route_start_label: str = "",
    directions_urls: list[str] | None = None,
    start_time: time = time(12, 0),
    minutes_per_stop: int = DEFAULT_MINUTES_PER_STOP,
    visit_date: date | None = None,
    weather: DayWeather | None = None,
) -> TourPlan:
    """Gather the plan shown on the Stop details step into one object.

    With a ``planned_window`` (weekday, start, end, minutes per stop) the
    arrival times are the app's own visit plan. Without one, stops are
    spaced ``minutes_per_stop`` apart from ``start_time`` so the calendar
    still has a sensible order of events.
    """
    tour = route_rows + skipped
    tour_foods = list(dict.fromkeys(row[FOOD_COLUMN] for row in tour if row.get(FOOD_COLUMN)))
    multi_food = len(tour_foods) > 1
    if planned_window is not None:
        weekday, window_start, window_end, stay = planned_window
        visits = planned_visits(route_rows, weekday, window_start, window_end, stay)
    else:
        weekday = window_start = window_end = None
        stay = minutes_per_stop
        visits = [None] * len(route_rows)

    stops: list[PlanStop] = []
    clock = _minutes(start_time)
    for position, (row, visit) in enumerate(zip(route_rows, visits), start=1):
        if visit is not None:
            start_minute = visit.arrival
        elif planned_window is None:
            if position > 1:
                clock += stay_minutes(route_rows[position - 2], stay) + _walk_estimate(row)
            start_minute = clock
        else:
            start_minute = None
        stops.append(
            _plan_stop(
                row, position, visit, start_minute, stay, weekday, window_start,
                window_end, restaurants_by_id, rank_by_id, total_matches, food,
                tour, distance_start_label, multi_food,
                weather_note=stop_weather(weather, start_minute, emoji=False),
            )
        )
    for row in skipped:
        stops.append(
            _plan_stop(
                row, None, None, None, stay, weekday, window_start, window_end,
                restaurants_by_id, rank_by_id, total_matches, food, tour,
                distance_start_label, multi_food,
            )
        )

    summary = []
    if multi_food:
        summary.append(f"Foods on this tour: {foods_label(tour_foods)}.")
    if visit_date is not None:
        summary.append(f"Tour date: {visit_date:%A, %B} {visit_date.day}, {visit_date.year}.")
    if weather is not None:
        summary.append(f"Weather: {weather_summary(weather, emoji=False)}.")
        if window_start is not None:
            during = window_summary(weather, window_start, window_end)
            if during:
                summary.append(during + ".")
        summary.extend(advice(weather))
    mapped = [stop for stop in stops if stop.number is not None]
    if planned_window is not None:
        summary.append(
            f"{weekday}, {format_clock(_minutes(window_start))} to "
            f"{format_clock(_minutes(window_end))}, {stay} minutes at each stop "
            "plus the walk to the next."
        )
    else:
        summary.append(
            "No visit date or time was set, so times below are suggestions: "
            f"{stay} minutes at each stop plus the walk to the next."
        )
    if route_rows:
        miles = route_rows[-1].get(CUMULATIVE_COLUMN)
        walk = f"{len(mapped)} stop{'s' if len(mapped) != 1 else ''}"
        if miles is not None:
            walk += f", about {float(miles):.2f} miles of walking"
        if route_start_label:
            walk += f", starting at {route_start_label}"
        summary.append(walk + ".")
    if skipped:
        summary.append(
            f"{len(skipped)} more stop{'s' if len(skipped) != 1 else ''} didn't "
            "fit the visit window and are listed at the end."
        )
    summary.append(
        "Hours and addresses come from the Yelp Open Dataset snapshot, so "
        "check before you go."
        + (
            " Stops you added yourself use OpenStreetMap or the address and "
            "hours you entered."
            if any(is_custom(row) for row in tour)
            else ""
        )
    )
    summary.append(care_notes.plain_note())
    return TourPlan(
        title=_plan_title(food, tour_foods if multi_food else None),
        summary=summary,
        stops=stops,
        directions_urls=list(directions_urls or []),
        weekday=weekday,
        timed=planned_window is not None,
    )


def _plan_title(food: str, foods: list[str] | None = None) -> str:
    if foods:
        return f"Philly food tour: {foods_label(foods)}"
    return f"{food} tour" if food.lower().startswith("philly") else f"Philly {food} tour"


def _walk_estimate(row: dict[str, Any]) -> int:
    """Walking minutes for the leg into ``row``, as the visit plan counts it:
    routed, or straight-line miles with the usual detour."""
    return round(leg_walk_minutes(row))


def _plan_stop(
    row, position, visit, start_minute, stay, weekday, window_start, window_end,
    restaurants_by_id, rank_by_id, total_matches, food, tour, start_label,
    multi_food=False, weather_note: str | None = None,
) -> PlanStop:
    restaurant = restaurants_by_id.get(row.get("business_id"), {})
    address = full_address(row, restaurant)
    notes = timing_notes(
        row,
        visit,
        scheduled=position is not None,
        position=position or 0,
        weekday=weekday,
        start_time=window_start,
        end_time=window_end,
        minutes_per_stop=stay if weekday is not None else None,
        restaurant=restaurant,
    )
    walk_minutes = row.get(WALK_MINUTES_COLUMN)
    return PlanStop(
        number=position,
        name=str(row.get("name") or "Unnamed stop"),
        address=address,
        maps_url=google_maps_place_url(row, address),
        start_minute=start_minute,
        stay_minutes=stay_minutes(row, stay),
        walk_miles=row.get(LEG_COLUMN) if position is not None else None,
        walk_minutes=int(walk_minutes) if walk_minutes is not None else None,
        day_hours=day_hours(row, weekday, HOURS_KEY) if weekday else None,
        week_hours=row_weekly_hours(row, HOURS_KEY),
        notes=[note.text for note in notes] + ([f"Forecast {weather_note[0].lower()}{weather_note[1:]}."] if weather_note else []),
        reasons=why_picked(
            row,
            rank_by_id.get(row.get("business_id"), 0),
            total_matches,
            food,
            tour,
            start_label,
        ),
        food=row.get(FOOD_COLUMN) if multi_food else None,
        other_foods=tuple(stop_foods(row)[1:]) if multi_food else (),
    )


def next_weekday(weekday: str | None, today: date) -> date:
    """The next date (today or later) that falls on ``weekday``."""
    if weekday not in WEEKDAYS:
        return today
    return today + timedelta(days=(WEEKDAYS.index(weekday) - today.weekday()) % 7)


def _walk_line(stop: PlanStop) -> str | None:
    if stop.number is None or not stop.walk_miles:
        return None
    line = f"Walk {stop.walk_miles:.2f} mi"
    if stop.walk_minutes:
        line += f" (about {stop.walk_minutes} min)"
    return line + " from the previous stop."


def _food_line(stop: PlanStop) -> str | None:
    if not stop.food:
        return None
    if not stop.other_foods:
        return f"Food: {stop.food}."
    foods = foods_label([stop.food, *stop.other_foods])
    return f"Foods: {foods} (serves {1 + len(stop.other_foods)} of your foods)."


def _time_line(stop: PlanStop, plan: TourPlan) -> str | None:
    if stop.arrive is None:
        return None
    prefix = "Arrive around" if plan.timed else "Suggested time"
    return f"{prefix} {stop.arrive}."


def _stop_blocks(stop: PlanStop, plan: TourPlan) -> list[tuple[str, str]]:
    """(kind, text) blocks for one stop, shared by the PDF and Word writers."""
    blocks: list[tuple[str, str]] = [("stop", stop.heading)]
    for line in (_food_line(stop), _time_line(stop, plan), _walk_line(stop)):
        if line:
            blocks.append(("strong", line))
    blocks.append(("text", stop.address or "Address unavailable"))
    blocks.append(("link", stop.maps_url))
    for note in stop.notes:
        blocks.append(("note", note))
    blocks.append(("label", "Why this stop"))
    blocks += [("bullet", reason) for reason in stop.reasons]
    blocks.append(("label", "Hours"))
    # Non-breaking spaces keep each day's hours together when lines wrap.
    blocks.append(
        (
            "small",
            "; ".join(
                f"{day[:3]} {hours}".replace(" ", " ")
                for day, hours in stop.week_hours
            ),
        )
    )
    return blocks


def _document_blocks(plan: TourPlan) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = [("title", plan.title)]
    blocks += [("text", line) for line in plan.summary]
    for url in plan.directions_urls:
        blocks.append(("label", "Walking directions in Google Maps"))
        blocks.append(("link", url))
    for stop in plan.stops:
        blocks += _stop_blocks(stop, plan)
    blocks.append(("small", "Made with Philly Food Forays."))
    return blocks


# ---------------------------------------------------------------- plain text


def plan_text(plan: TourPlan, *, detail: int = 2) -> str:
    """Plain-text plan. ``detail`` 2 is full, 1 drops reasons, 0 is a list."""
    lines = [plan.title, ""] + plan.summary
    for url in plan.directions_urls:
        lines += ["", f"Walking directions: {url}"]
    for stop in plan.stops:
        lines += ["", stop.heading]
        for line in (_food_line(stop), _time_line(stop, plan), _walk_line(stop)):
            if line:
                lines.append(line)
        lines.append(stop.address or "Address unavailable")
        if detail >= 1:
            lines.append(f"Map: {stop.maps_url}")
            lines += [f"Note: {note}" for note in stop.notes]
        if detail >= 2:
            lines.append("Why this stop:")
            lines += [f"- {reason}" for reason in stop.reasons]
    return "\n".join(lines) + "\n"


def mailto_url(plan: TourPlan, to: str = "", max_length: int = MAILTO_MAX_LENGTH) -> str:
    """A ``mailto:`` link that opens the person's own mail app with the plan.

    Nothing is sent by the app: the person's mail app opens a draft they can
    send to themselves. Long plans are shortened to fit, since many mail apps
    cut off long links; the downloads always have the full plan.
    """
    subject = quote(plan.title)
    recipient = quote(to.strip(), safe="@.+-_")

    def build(body: str) -> str:
        return f"mailto:{recipient}?subject={subject}&body={quote(body)}"

    footer = "\n(Download the PDF or Word file in the app for the full plan.)\n"
    for detail in (2, 1, 0):
        url = build(plan_text(plan, detail=detail))
        if len(url) <= max_length:
            return url
    # Keep the check-before-you-go note, in its shorter form, when space is tight.
    plan = TourPlan(
        plan.title,
        [care_notes.short_note() if line == care_notes.plain_note() else line for line in plan.summary],
        plan.stops, plan.directions_urls, plan.weekday, plan.timed,
    )
    for detail in (1, 0):
        url = build(plan_text(plan, detail=detail))
        if len(url) <= max_length:
            return url
    stops = list(plan.stops)
    while stops:
        stops.pop()
        hidden = len(plan.stops) - len(stops)
        short = TourPlan(plan.title, plan.summary, stops, [], plan.weekday, plan.timed)
        body = plan_text(short, detail=0) + f"\n...and {hidden} more stop(s).{footer}"
        url = build(body)
        if len(url) <= max_length:
            return url
    return build(plan.title + footer)


# ------------------------------------------------------------------ calendar


_NEW_YORK_VTIMEZONE = [
    "BEGIN:VTIMEZONE",
    f"TZID:{TIMEZONE}",
    "BEGIN:DAYLIGHT",
    "TZOFFSETFROM:-0500",
    "TZOFFSETTO:-0400",
    "TZNAME:EDT",
    "DTSTART:19700308T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU",
    "END:DAYLIGHT",
    "BEGIN:STANDARD",
    "TZOFFSETFROM:-0400",
    "TZOFFSETTO:-0500",
    "TZNAME:EST",
    "DTSTART:19701101T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU",
    "END:STANDARD",
    "END:VTIMEZONE",
]


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\n", "\\n")
    )


def _ics_fold(line: str) -> list[str]:
    """Split a content line into 75-octet pieces, as RFC 5545 requires."""
    pieces: list[str] = []
    current = ""
    limit = 75
    for char in line:
        if len((current + char).encode("utf-8")) > limit:
            pieces.append(current)
            current = " " + char
            limit = 75
        else:
            current += char
    pieces.append(current)
    return pieces


def _ics_time(day: date, minute: int) -> str:
    moment = datetime.combine(day, time()) + timedelta(minutes=minute)
    return moment.strftime("%Y%m%dT%H%M%S")


def plan_ics(plan: TourPlan, visit_date: date, now: datetime | None = None) -> bytes:
    """An .ics calendar with one event per mapped stop on ``visit_date``.

    Times are Philadelphia local time. Each event lasts the planned minutes
    per stop and carries the address, map link, hours, and why it was picked.
    """
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Philly Food Forays//Tour plan//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(plan.title)}",
        *_NEW_YORK_VTIMEZONE,
    ]
    for stop in plan.mapped_stops:
        if stop.start_minute is None:
            continue
        description = [
            line
            for line in (_food_line(stop), _time_line(stop, plan), _walk_line(stop))
            if line
        ]
        description += stop.notes
        description += ["", "Why this stop:"] + [f"- {r}" for r in stop.reasons]
        description += ["", f"Map: {stop.maps_url}", "", care_notes.plain_note()]
        uid_source = f"{plan.title}|{visit_date}|{stop.number}|{stop.name}"
        uid = hashlib.sha1(uid_source.encode("utf-8")).hexdigest()
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@philly-food-forays",
            f"DTSTAMP:{stamp.strftime('%Y%m%dT%H%M%SZ')}",
            f"DTSTART;TZID={TIMEZONE}:{_ics_time(visit_date, stop.start_minute)}",
            f"DTEND;TZID={TIMEZONE}:"
            f"{_ics_time(visit_date, stop.start_minute + stop.stay_minutes)}",
            f"SUMMARY:{_ics_escape(f'Stop {stop.number}: {stop.name}')}",
            f"LOCATION:{_ics_escape(stop.address or stop.name)}",
            f"DESCRIPTION:{_ics_escape(chr(10).join(description))}",
            f"URL:{stop.maps_url}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    folded = [piece for line in lines for piece in _ics_fold(line)]
    return ("\r\n".join(folded) + "\r\n").encode("utf-8")


# ---------------------------------------------------------------------- Word


_DOCX_STYLES = {
    # kind: (size in half-points, bold, italic, color, space after in twips)
    "title": (36, True, False, "A62336", 120),
    "stop": (28, True, False, "A62336", 60),
    "strong": (22, True, False, None, 40),
    "text": (22, False, False, None, 40),
    "note": (20, False, True, "6B4E3D", 40),
    "label": (22, True, False, None, 20),
    "bullet": (22, False, False, None, 20),
    "small": (18, False, False, "6B6B6B", 60),
    "link": (20, False, False, "1F5FAD", 40),
}


def _docx_run(text: str, kind: str) -> str:
    size, bold, italic, color, _ = _DOCX_STYLES[kind]
    props = "".join(
        part
        for part in (
            "<w:b/>" if bold else "",
            "<w:i/>" if italic else "",
            f'<w:color w:val="{color}"/>' if color else "",
            '<w:u w:val="single"/>' if kind == "link" else "",
            f'<w:sz w:val="{size}"/>',
        )
    )
    return (
        f'<w:r><w:rPr>{props}</w:rPr>'
        f'<w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r>'
    )


def plan_docx(plan: TourPlan) -> bytes:
    """A Word document (.docx) of the plan, built without extra packages."""
    paragraphs: list[str] = []
    links: list[str] = []
    for kind, text in _document_blocks(plan):
        after = _DOCX_STYLES[kind][4]
        before = 240 if kind == "stop" else 0
        props = f'<w:spacing w:before="{before}" w:after="{after}"/>'
        if kind == "bullet":
            props += '<w:ind w:left="360" w:hanging="220"/>'
            body = _docx_run("• " + text, kind)
        elif kind == "link":
            links.append(text)
            label = "Open walking directions" if "/dir/" in text else "Open in Google Maps"
            body = f'<w:hyperlink r:id="rIdLink{len(links)}">{_docx_run(label, kind)}</w:hyperlink>'
        else:
            body = _docx_run(text, kind)
        paragraphs.append(f"<w:p><w:pPr>{props}</w:pPr>{body}</w:p>")

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<w:body>" + "".join(paragraphs) +
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080" '
        'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>"
    )
    relationships = "".join(
        f'<Relationship Id="rIdLink{index}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        f'Target="{xml_escape(url, {chr(34): "&quot;"})}" TargetMode="External"/>'
        for index, url in enumerate(links, start=1)
    )
    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/docProps/core.xml" '
            'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            '<Relationship Id="rId2" '
            'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
            'Target="docProps/core.xml"/>'
            "</Relationships>"
        ),
        "docProps/core.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{xml_escape(plan.title)}</dc:title>"
            "<dc:creator>Philly Food Forays</dc:creator>"
            "</cp:coreProperties>"
        ),
        "word/_rels/document.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + relationships
            + "</Relationships>"
        ),
        "word/document.xml": document,
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


# ----------------------------------------------------------------------- PDF


# Helvetica advance widths (per 1000 em) for printable ASCII, from Adobe's
# standard Type 1 font metrics, so lines wrap where the PDF viewer draws them.
_HELVETICA = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
]
_HELVETICA_BOLD = [
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
    975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
    333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584,
]

# kind: (font, size, leading, color, indent, space before)
_PDF_STYLES = {
    "title": ("F2", 20, 26, (0.65, 0.14, 0.21), 0, 0),
    "stop": ("F2", 14, 19, (0.65, 0.14, 0.21), 0, 14),
    "strong": ("F2", 10.5, 14, (0.19, 0.13, 0.13), 0, 2),
    "text": ("F1", 10.5, 14, (0.19, 0.13, 0.13), 0, 2),
    "note": ("F3", 9.5, 13, (0.42, 0.31, 0.24), 0, 2),
    "label": ("F2", 10.5, 14, (0.19, 0.13, 0.13), 0, 6),
    "bullet": ("F1", 10.5, 14, (0.19, 0.13, 0.13), 12, 1),
    "small": ("F1", 8.5, 11, (0.42, 0.42, 0.42), 0, 2),
    "link": ("F1", 10, 14, (0.12, 0.37, 0.68), 0, 2),
}
_PAGE_WIDTH, _PAGE_HEIGHT, _MARGIN = 612, 792, 54

# Characters Helvetica's WinAnsi encoding lacks, swapped for close matches.
_PDF_REPLACEMENTS = {"★": "*", "→": "->", "≤": "<=", "≥": ">="}


def _pdf_text(text: str) -> bytes:
    for old, new in _PDF_REPLACEMENTS.items():
        text = text.replace(old, new)
    raw = text.encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _text_width(text: str, font: str, size: float) -> float:
    table = _HELVETICA_BOLD if font == "F2" else _HELVETICA
    total = 0
    for char in text:
        code = ord(char)
        if code == 0xA0:  # Non-breaking space.
            code = 32
        total += table[code - 32] if 32 <= code < 127 else 600
    return total * size / 1000


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in re.split(r"(?<= )", text):
        candidate = current + word
        if current and _text_width(candidate.rstrip(), font, size) > width:
            lines.append(current.rstrip())
            current = word
            while _text_width(current.rstrip(), font, size) > width and len(current) > 1:
                # A very long word, such as a URL: break it by characters.
                cut = len(current)
                while cut > 1 and _text_width(current[:cut], font, size) > width:
                    cut -= 1
                lines.append(current[:cut])
                current = current[cut:]
        else:
            current = candidate
    if current.strip() or not lines:
        lines.append(current.rstrip())
    return lines


def plan_pdf(plan: TourPlan) -> bytes:
    """A printable Letter-size PDF of the plan, built without extra packages.

    Uses the PDF viewer's built-in Helvetica fonts, and makes the map and
    directions lines clickable links.
    """
    pages: list[tuple[list[bytes], list[tuple[float, float, float, float, str]]]] = []
    commands: list[bytes] = []
    annotations: list[tuple[float, float, float, float, str]] = []
    y = _PAGE_HEIGHT - _MARGIN
    usable = _PAGE_WIDTH - 2 * _MARGIN

    def new_page() -> None:
        nonlocal commands, annotations, y
        commands, annotations = [], []
        pages.append((commands, annotations))
        y = _PAGE_HEIGHT - _MARGIN

    new_page()
    blocks = _document_blocks(plan)
    for index, (kind, text) in enumerate(blocks):
        font, size, leading, color, indent, before = _PDF_STYLES[kind]
        url = None
        if kind == "link":
            url = text
            text = "Open walking directions" if "/dir/" in text else "Open in Google Maps"
        prefix = ""
        if kind == "bullet":
            prefix = "• "
        lines = _wrap(text, font, size, usable - indent)
        needed = before + leading * len(lines)
        if kind == "stop":
            needed += 4 * 14  # Keep a stop's heading with its first lines.
        if y - needed < _MARGIN and y < _PAGE_HEIGHT - _MARGIN:
            new_page()
        else:
            y -= before
        for number, line in enumerate(lines):
            if y - leading < _MARGIN:
                new_page()
            y -= leading
            x = _MARGIN + indent
            shown = line
            if prefix:
                shown = (prefix if number == 0 else "   ") + line
            red, green, blue = color
            commands.append(
                f"BT /{font} {size} Tf {red:.2f} {green:.2f} {blue:.2f} rg "
                f"{x:.2f} {y + (leading - size) / 2:.2f} Td (".encode("ascii")
                + _pdf_text(shown)
                + b") Tj ET"
            )
            if url:
                width = _text_width(shown, font, size)
                base = y + (leading - size) / 2
                commands.append(
                    f"{red:.2f} {green:.2f} {blue:.2f} RG 0.6 w {x:.2f} {base - 1.5:.2f} m "
                    f"{x + width:.2f} {base - 1.5:.2f} l S".encode("ascii")
                )
                annotations.append((x, base - 3, x + width, base + size, url))
        if kind == "stop":
            commands.append(
                f"0.91 0.83 0.80 RG 0.8 w {_MARGIN} {y - 3:.2f} m "
                f"{_PAGE_WIDTH - _MARGIN} {y - 3:.2f} l S".encode("ascii")
            )
            y -= 4

    # Assemble objects: 1 catalog, 2 pages, 3-5 fonts, then each page.
    objects: list[bytes] = []
    font_objects = [
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Oblique /Encoding /WinAnsiEncoding >>",
    ]
    page_ids: list[int] = []
    page_objects: list[tuple[int, bytes]] = []
    next_id = 6
    total_pages = len(pages)
    for page_number, (page_commands, page_links) in enumerate(pages, start=1):
        footer = (
            f"BT /F1 8 Tf 0.42 0.42 0.42 rg {_MARGIN} {_MARGIN / 2:.2f} Td (".encode("ascii")
            + _pdf_text(f"{plan.title} - page {page_number} of {total_pages}")
            + b") Tj ET"
        )
        stream = b"\n".join(page_commands + [footer])
        page_id, content_id = next_id, next_id + 1
        next_id += 2
        annot_ids = []
        annot_objects = []
        for x0, y0, x1, y1, url in page_links:
            annot_ids.append(next_id)
            annot_objects.append(
                (
                    next_id,
                    f"<< /Type /Annot /Subtype /Link /Rect [{x0:.2f} {y0:.2f} {x1:.2f} {y1:.2f}] "
                    "/Border [0 0 0] /A << /S /URI /URI (".encode("ascii")
                    + _pdf_text(url)
                    + b") >> >>",
                )
            )
            next_id += 1
        annots = (
            " /Annots [" + " ".join(f"{i} 0 R" for i in annot_ids) + "]"
            if annot_ids
            else ""
        )
        page_objects.append(
            (
                page_id,
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_PAGE_WIDTH} {_PAGE_HEIGHT}] "
                    "/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> "
                    f"/Contents {content_id} 0 R{annots} >>"
                ).encode("ascii"),
            )
        )
        page_objects.append(
            (
                content_id,
                f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
                + stream
                + b"\nendstream",
            )
        )
        page_objects += annot_objects
        page_ids.append(page_id)

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        f"<< /Type /Pages /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] "
        f"/Count {len(page_ids)} >>".encode("ascii")
    )
    objects += font_objects
    objects += [body for _, body in sorted(page_objects)]
    objects.append(
        b"<< /Title (" + _pdf_text(plan.title) + b") /Creator (Philly Food Forays) >>"
    )
    info_id = len(objects)

    output = BytesIO()
    output.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(output.tell())
        output.write(f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {info_id} 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return output.getvalue()


def file_stem(plan: TourPlan) -> str:
    """A safe download file name such as ``philly-cheesesteak-tour``."""
    return re.sub(r"[^a-z0-9]+", "-", plan.title.lower()).strip("-") or "tour-plan"
