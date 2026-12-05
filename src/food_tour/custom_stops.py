"""Restaurants a person adds that aren't in the 2022 Yelp snapshot.

Places are found with OpenStreetMap's free, key-less Nominatim search. Its
usage policy (https://operations.osmfoundation.org/policies/nominatim/)
asks for an identifying User-Agent, at most one request per second for the
whole app, no search-as-you-type, and caching. The app searches only when
the person presses Search, caches results, and :class:`RequestSpacer`
spaces requests from every visitor at least a second apart.

A custom stop is an ordinary tour row with a ``custom:`` business id, so the
map, schedule, stop details, and exports handle it like any other stop. It
has no recommendation score or review numbers. When the person doesn't give
opening hours, the row is planned as if open all day and flagged with
:data:`HOURS_UNKNOWN_COLUMN`, so the app can say the hours weren't given
instead of "Open 24 hours".
"""

from __future__ import annotations

import json
import threading
import time as clock
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .hours import WEEKDAYS, format_clock, format_day_hours, format_weekly_hours
from .multi_food import FOOD_COLUMN, OTHER_FOODS_COLUMN
from .ranking import HOURS_JSON_COLUMN
from .schedule import FIXED_TIME_COLUMN, STAY_COLUMN, fixed_time
from .tour_edits import ADDED_COLUMN
from .walking import USER_AGENT


NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
# Philadelphia and a little around it: west, north, east, south.
PHILLY_VIEWBOX = (-75.30, 40.14, -74.95, 39.86)
MAX_RESULTS = 5
DEFAULT_TIMEOUT_SECONDS = 8
MIN_SECONDS_BETWEEN_REQUESTS = 1.0

CUSTOM_ID_PREFIX = "custom:"
CUSTOM_COLUMN = "your own pick"
HOURS_UNKNOWN_COLUMN = "hours not given"
SOURCE_COLUMN = "location source"
OSM_SOURCE = "OpenStreetMap"
TYPED_SOURCE = "the address you entered"
# Yelp's "0:0-0:0" means open all day.
ALWAYS_OPEN_HOURS = json.dumps({day: "0:0-0:0" for day in WEEKDAYS})
HOURS_NOT_GIVEN = "Hours not given"


@dataclass(frozen=True)
class PlaceMatch:
    """One search result from OpenStreetMap."""

    name: str
    address: str
    latitude: float
    longitude: float
    kind: str = ""
    opening_hours: str = ""  # OpenStreetMap's own hours text, when listed.

    @property
    def label(self) -> str:
        parts = [self.name or self.address]
        if self.name and self.address:
            parts.append(self.address)
        if self.kind:
            parts.append(self.kind)
        return " · ".join(parts)


class RequestSpacer:
    """Keeps requests at least ``interval`` seconds apart across threads."""

    def __init__(
        self,
        interval: float = MIN_SECONDS_BETWEEN_REQUESTS,
        now: Callable[[], float] = clock.monotonic,
        sleep: Callable[[float], None] = clock.sleep,
    ) -> None:
        self.interval = interval
        self._now = now
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last: float | None = None

    def wait(self) -> None:
        with self._lock:
            if self._last is not None:
                remaining = self._last + self.interval - self._now()
                if remaining > 0:
                    self._sleep(remaining)
            self._last = self._now()


_SPACER = RequestSpacer()


def search_url(query: str, base_url: str = NOMINATIM_SEARCH_URL) -> str:
    west, north, east, south = PHILLY_VIEWBOX
    params = {
        "q": query,
        "format": "jsonv2",
        "addressdetails": 1,
        "extratags": 1,
        "limit": MAX_RESULTS,
        "viewbox": f"{west},{north},{east},{south}",
        "bounded": 1,
        "countrycodes": "us",
    }
    return f"{base_url}?{urlencode(params)}"


def _street(address: dict[str, Any]) -> str:
    road = address.get("road") or address.get("pedestrian") or address.get("footway") or ""
    number = address.get("house_number") or ""
    return " ".join(part for part in (str(number), str(road)) if part).strip()


def parse_results(results: Iterable[dict[str, Any]]) -> list[PlaceMatch]:
    """Turn Nominatim ``jsonv2`` results into :class:`PlaceMatch` rows."""
    matches = []
    for result in results:
        try:
            latitude = float(result["lat"])
            longitude = float(result["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        address = result.get("address") or {}
        name = str(result.get("name") or "").strip()
        street = _street(address)
        if not street:
            # Fall back to the first parts of the full display name.
            parts = [p.strip() for p in str(result.get("display_name") or "").split(",")]
            parts = [p for p in parts if p and p != name]
            street = ", ".join(parts[:2])
        city = str(address.get("city") or address.get("town") or address.get("village") or "")
        region = " ".join(part for part in ("PA", str(address.get("postcode") or "")) if part)
        if city and street:
            street = f"{street}, {city}, {region}"
        kind = str(result.get("type") or "").replace("_", " ")
        if kind in ("yes", "house", "building"):
            kind = ""
        matches.append(
            PlaceMatch(
                name=name,
                address=street,
                latitude=latitude,
                longitude=longitude,
                kind=kind,
                opening_hours=str((result.get("extratags") or {}).get("opening_hours") or ""),
            )
        )
    return matches


def search_places(
    query: str,
    *,
    opener: Callable[..., Any] = urlopen,
    spacer: RequestSpacer | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[PlaceMatch] | None:
    """Search OpenStreetMap for places in Philadelphia matching ``query``.

    Returns the matches (possibly empty), or ``None`` when the service
    can't be reached, so the caller can tell "nothing found" from "try again".
    """
    query = query.strip()
    if not query:
        return []
    (spacer or _SPACER).wait()
    request = Request(search_url(query), headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, list):
        return None
    return parse_results(payload)


def hours_json(
    opens: time | None,
    closes: time | None,
    closed_days: Iterable[str] = (),
) -> str | None:
    """Yelp-style hours: the same opening every day except ``closed_days``.

    Closing at or before opening means after midnight (11 AM to 12 AM is
    "11:0-0:0"). Returns ``None`` when no times are given.
    """
    if opens is None or closes is None:
        return None
    closed = set(closed_days)
    span = f"{opens.hour}:{opens.minute}-{closes.hour}:{closes.minute}"
    if opens == closes:
        span = "0:0-0:0"
    return json.dumps({day: span for day in WEEKDAYS if day not in closed})


def new_custom_id(name: str, latitude: float, longitude: float) -> str:
    return f"{CUSTOM_ID_PREFIX}{name.strip().lower()}@{latitude:.5f},{longitude:.5f}"


def appointment_hours(arrive_at: int, stay: int) -> str:
    """Yelp-style hours open only for the set visit, every day, so the
    scheduler can reach the stop exactly at ``arrive_at`` (minutes after
    midnight) and nowhere else."""
    end = min(arrive_at + stay, 24 * 60 - 1)
    span = f"{arrive_at // 60}:{arrive_at % 60}-{end // 60}:{end % 60}"
    return json.dumps({day: span for day in WEEKDAYS})


def custom_stop(
    name: str,
    address: str,
    latitude: float,
    longitude: float,
    food: str,
    hours: str | None = None,
    source: str = OSM_SOURCE,
    arrive_at: time | None = None,
    stay: int | None = None,
) -> dict[str, Any]:
    """A tour row for a place the person adds themselves.

    With ``arrive_at`` the stop has a set time (a reservation, a tour, a
    show): the plan must reach it then and stay ``stay`` minutes. Its hours
    are replaced by that one slot, so every scheduler honors it.
    """
    fixed = arrive_at.hour * 60 + arrive_at.minute if arrive_at is not None else None
    if fixed is not None:
        stay = stay or 60
        hours = appointment_hours(fixed, stay)
    row = {
        "business_id": new_custom_id(name, latitude, longitude),
        "name": name.strip(),
        "address": address.strip(),
        "opening hours": format_weekly_hours(hours) if hours else HOURS_NOT_GIVEN,
        "recommendation score": None,
        "latitude": float(latitude),
        "longitude": float(longitude),
        HOURS_JSON_COLUMN: hours or ALWAYS_OPEN_HOURS,
        HOURS_UNKNOWN_COLUMN: not hours,
        FOOD_COLUMN: food,
        OTHER_FOODS_COLUMN: "",
        ADDED_COLUMN: True,
        CUSTOM_COLUMN: True,
        SOURCE_COLUMN: source,
    }
    if fixed is not None:
        row[FIXED_TIME_COLUMN] = fixed
        row[HOURS_UNKNOWN_COLUMN] = False
        row["opening hours"] = f"Be here at {format_clock(fixed)}"
        row["business_id"] += f"@{fixed}"
    if stay:
        row[STAY_COLUMN] = int(stay)
    return row


def is_custom(row: dict[str, Any]) -> bool:
    return bool(row.get(CUSTOM_COLUMN))


def hours_unknown(row: dict[str, Any]) -> bool:
    return bool(row.get(HOURS_UNKNOWN_COLUMN))


def day_hours(row: dict[str, Any], weekday: str, hours_key: str = HOURS_JSON_COLUMN) -> str:
    """One day's hours for display; "Hours not given" for a custom stop without
    them, and the set time for a stop you need to reach at a set time."""
    appointment = fixed_time(row)
    if appointment is not None:
        return f"Be here at {format_clock(appointment)}"
    if hours_unknown(row):
        return HOURS_NOT_GIVEN
    return format_day_hours(row.get(hours_key), weekday)


def week_hours(row: dict[str, Any], hours_key: str = HOURS_JSON_COLUMN) -> list[tuple[str, str]]:
    """``(weekday, hours)`` for all seven days, honoring custom stops."""
    if fixed_time(row) is not None:
        return [("Your set time", day_hours(row, WEEKDAYS[0], hours_key))]
    return [(day, day_hours(row, day, hours_key)) for day in WEEKDAYS]


def with_day_hours(row: dict[str, Any], weekday: str | None) -> dict[str, Any]:
    """Add the ``"<weekday> hours"`` column the ranked rows carry."""
    if weekday is None:
        return row
    return {**row, f"{weekday} hours": day_hours(row, weekday)}
