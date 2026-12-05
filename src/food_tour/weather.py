"""Weather for the tour date from Open-Meteo's free, key-less APIs.

Open-Meteo (https://open-meteo.com) needs no API key or account and is free
for non-commercial use under fair use (about 10,000 calls a day); its data
is CC BY 4.0, so the app credits it wherever weather is shown.

* Dates within :data:`FORECAST_DAYS` of today use the forecast API, with
  hourly detail for the visit window.
* Later dates have no forecast, so :func:`typical_weather` estimates them
  from the historical archive: the same calendar days (plus or minus
  :data:`WINDOW_DAYS`) in each of the past :data:`HISTORY_YEARS` years.

Fetch failures return ``None`` so the app can carry on without weather.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from statistics import mean
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .walking import USER_AGENT


FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
# City Hall; Center City tours stay within a few miles of it.
PHILLY_POINT = (39.9526, -75.1652)
TIMEZONE = "America/New_York"
# Open-Meteo forecasts up to 16 days, counting today.
FORECAST_DAYS = 16
HISTORY_YEARS = 10
WINDOW_DAYS = 3
# A "wet day" in climate statistics has at least 1 mm (0.04 inch) of rain;
# smaller amounts in the reanalysis archive are often just a trace.
WET_DAY_INCHES = 0.04
# Daytime hours used to pick a forecast day's typical sky, since the daily
# code is the day's most severe weather, even a brief shower at 3 AM.
DAYTIME_HOURS = range(9, 21)
DEFAULT_TIMEOUT_SECONDS = 8
ATTRIBUTION = "Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0)."

DAILY_FIELDS = (
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "wind_speed_10m_max",
)
UNITS = {
    "temperature_unit": "fahrenheit",
    "wind_speed_unit": "mph",
    "precipitation_unit": "inch",
    "timezone": TIMEZONE,
}

# WMO weather interpretation codes, as Open-Meteo reports them.
WEATHER_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear", "☀️"),
    1: ("Mostly clear", "🌤️"),
    2: ("Partly cloudy", "⛅"),
    3: ("Overcast", "☁️"),
    45: ("Fog", "🌫️"),
    48: ("Freezing fog", "🌫️"),
    51: ("Light drizzle", "🌦️"),
    53: ("Drizzle", "🌦️"),
    55: ("Heavy drizzle", "🌧️"),
    56: ("Freezing drizzle", "🌧️"),
    57: ("Freezing drizzle", "🌧️"),
    61: ("Light rain", "🌦️"),
    63: ("Rain", "🌧️"),
    65: ("Heavy rain", "🌧️"),
    66: ("Freezing rain", "🌧️"),
    67: ("Freezing rain", "🌧️"),
    71: ("Light snow", "🌨️"),
    73: ("Snow", "🌨️"),
    75: ("Heavy snow", "❄️"),
    77: ("Snow grains", "🌨️"),
    80: ("Rain showers", "🌦️"),
    81: ("Rain showers", "🌧️"),
    82: ("Violent rain showers", "⛈️"),
    85: ("Snow showers", "🌨️"),
    86: ("Heavy snow showers", "❄️"),
    95: ("Thunderstorms", "⛈️"),
    96: ("Thunderstorms with hail", "⛈️"),
    99: ("Thunderstorms with hail", "⛈️"),
}


def describe(code: int | None) -> tuple[str, str]:
    """``(label, emoji)`` for a WMO weather code."""
    if code is None:
        return ("Unknown", "🌡️")
    return WEATHER_CODES.get(int(code), ("Mixed", "🌡️"))


@dataclass(frozen=True)
class HourWeather:
    """Forecast for one hour (``hour`` is 0 to 23, local time)."""

    hour: int
    temperature: float
    rain_chance: int | None
    code: int | None


@dataclass(frozen=True)
class DayWeather:
    """Weather for the tour date.

    ``kind`` is ``"forecast"`` or ``"typical"``. For a typical day the
    numbers are averages over ``years`` past years, ``rain_chance`` is the
    share of those days with measurable rain, and ``hours`` is empty.
    """

    day: date
    kind: str
    high: float
    low: float
    rain_chance: int | None
    precipitation: float | None
    wind: float | None
    code: int | None
    hours: tuple[HourWeather, ...] = field(default_factory=tuple)
    years: int = 0

    @property
    def is_forecast(self) -> bool:
        return self.kind == "forecast"

    @property
    def label(self) -> str:
        return describe(self.code)[0]

    @property
    def emoji(self) -> str:
        return describe(self.code)[1]

    def hours_between(self, start: time, end: time) -> list[HourWeather]:
        """Forecast hours from ``start``'s hour through the hour before ``end``."""
        last = end.hour if end.minute or end.hour == 0 else end.hour - 1
        if end.hour == 0 and end.minute == 0:
            last = 23
        return [hour for hour in self.hours if start.hour <= hour.hour <= last]

    def at(self, minute: int) -> HourWeather | None:
        """The forecast hour containing ``minute`` after midnight, if any."""
        hour = (minute // 60) % 24
        return next((item for item in self.hours if item.hour == hour), None)


def in_forecast_range(day: date, today: date) -> bool:
    return today <= day < today + timedelta(days=FORECAST_DAYS)


def forecast_url(day: date, point: tuple[float, float] = PHILLY_POINT) -> str:
    params = {
        "latitude": point[0],
        "longitude": point[1],
        "daily": ",".join((*DAILY_FIELDS, "precipitation_probability_max")),
        "hourly": "temperature_2m,precipitation_probability,weather_code",
        "start_date": day.isoformat(),
        "end_date": day.isoformat(),
        **UNITS,
    }
    return f"{FORECAST_URL}?{urlencode(params)}"


def archive_url(start: date, end: date, point: tuple[float, float] = PHILLY_POINT) -> str:
    params = {
        "latitude": point[0],
        "longitude": point[1],
        "daily": ",".join(DAILY_FIELDS),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        **UNITS,
    }
    return f"{ARCHIVE_URL}?{urlencode(params)}"


def _get_json(url: str, opener: Callable[..., Any], timeout: float) -> dict | None:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    return payload


def _first(values: list | None) -> Any:
    return values[0] if values else None


def parse_forecast(payload: dict[str, Any], day: date) -> DayWeather | None:
    daily = payload.get("daily") or {}
    high = _first(daily.get("temperature_2m_max"))
    low = _first(daily.get("temperature_2m_min"))
    if high is None or low is None:
        return None
    hourly = payload.get("hourly") or {}
    hours = []
    for stamp, temperature, chance, code in zip(
        hourly.get("time") or [],
        hourly.get("temperature_2m") or [],
        hourly.get("precipitation_probability") or [],
        hourly.get("weather_code") or [],
    ):
        if temperature is None or not str(stamp).startswith(day.isoformat()):
            continue
        hours.append(
            HourWeather(
                hour=int(str(stamp)[11:13]),
                temperature=float(temperature),
                rain_chance=int(chance) if chance is not None else None,
                code=int(code) if code is not None else None,
            )
        )
    chance = _first(daily.get("precipitation_probability_max"))
    code = _first(daily.get("weather_code"))
    daytime = [hour.code for hour in hours if hour.hour in DAYTIME_HOURS and hour.code is not None]
    if daytime:
        # Most common daytime sky; ties go to the more severe weather.
        counts = Counter(daytime)
        code = max(counts, key=lambda value: (counts[value], value))
    return DayWeather(
        day=day,
        kind="forecast",
        high=float(high),
        low=float(low),
        rain_chance=int(chance) if chance is not None else None,
        precipitation=_first(daily.get("precipitation_sum")),
        wind=_first(daily.get("wind_speed_10m_max")),
        code=int(code) if code is not None else None,
        hours=tuple(hours),
    )


def _same_season(day: date, target: date, window: int) -> bool:
    """Whether ``day`` falls within ``window`` days of ``target``'s month and
    day in its own year (Feb 29 counts as Feb 28)."""
    try:
        anchor = target.replace(year=day.year)
    except ValueError:
        anchor = date(day.year, 2, 28)
    return abs((day - anchor).days) <= window


def typical_weather(
    payload: dict[str, Any],
    target: date,
    window: int = WINDOW_DAYS,
) -> DayWeather | None:
    """Average the archive's days around ``target``'s date in past years."""
    daily = payload.get("daily") or {}
    rows = zip(
        daily.get("time") or [],
        daily.get("temperature_2m_max") or [],
        daily.get("temperature_2m_min") or [],
        daily.get("precipitation_sum") or [],
        daily.get("weather_code") or [],
        daily.get("wind_speed_10m_max") or [],
    )
    highs, lows, rain, codes, winds, years = [], [], [], [], [], set()
    for stamp, high, low, precipitation, code, wind in rows:
        day = date.fromisoformat(str(stamp))
        if high is None or low is None or not _same_season(day, target, window):
            continue
        highs.append(float(high))
        lows.append(float(low))
        years.add(day.year)
        if precipitation is not None:
            rain.append(float(precipitation))
        if code is not None:
            codes.append(int(code))
        if wind is not None:
            winds.append(float(wind))
    if not highs:
        return None
    wet = sum(amount >= WET_DAY_INCHES for amount in rain)
    return DayWeather(
        day=target,
        kind="typical",
        high=mean(highs),
        low=mean(lows),
        rain_chance=round(100 * wet / len(rain)) if rain else None,
        precipitation=mean(rain) if rain else None,
        wind=mean(winds) if winds else None,
        code=Counter(codes).most_common(1)[0][0] if codes else None,
        years=len(years),
    )


def fetch_weather(
    day: date,
    today: date,
    *,
    opener: Callable[..., Any] = urlopen,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    years: int = HISTORY_YEARS,
) -> DayWeather | None:
    """Forecast for ``day`` if it's close enough, else typical weather."""
    if in_forecast_range(day, today):
        payload = _get_json(forecast_url(day), opener, timeout)
        return parse_forecast(payload, day) if payload else None
    # The archive lags a few days behind today; stop a week back to be safe.
    end = today - timedelta(days=7)
    start = date(end.year - years, end.month, 1)
    payload = _get_json(archive_url(start, end), opener, timeout)
    return typical_weather(payload, day) if payload else None


def summary(weather: DayWeather, emoji: bool = True) -> str:
    """One line, such as "⛅ Partly cloudy, high 61°F, low 48°F, 20% chance of rain".

    Pass ``emoji=False`` for exports, whose PDF fonts have no emoji.
    """
    text = _summary(weather)
    return text if emoji else text.split(" ", 1)[1]


def _summary(weather: DayWeather) -> str:
    temps = f"high {weather.high:.0f}°F, low {weather.low:.0f}°F"
    if weather.is_forecast:
        text = f"{weather.emoji} {weather.label}, {temps}"
        if weather.rain_chance is not None:
            text += f", {weather.rain_chance}% chance of rain"
        return text
    # The archive's daily sky codes are dominated by "overcast", so a
    # typical day is described by temperature and how often it rained.
    rainy = (weather.rain_chance or 0) >= 40
    text = (
        f"{'🌦️' if rainy else '🌤️'} Typical for {weather.day:%B} {weather.day.day}: "
        f"{temps}"
    )
    if weather.rain_chance is not None:
        text += f", rain on {weather.rain_chance}% of these days"
    return text + f" in the past {weather.years} years"


def window_summary(weather: DayWeather, start: time, end: time) -> str | None:
    """Temperatures and rain chance during the visit window (forecast only)."""
    hours = weather.hours_between(start, end)
    if not hours:
        return None
    temps = [hour.temperature for hour in hours]
    chances = [hour.rain_chance for hour in hours if hour.rain_chance is not None]
    text = f"{min(temps):.0f}–{max(temps):.0f}°F during your visit"
    if len(set(round(t) for t in temps)) == 1:
        text = f"About {temps[0]:.0f}°F during your visit"
    if chances and max(chances) >= 10:
        text += f", up to a {max(chances)}% chance of rain"
    elif chances:
        text += ", rain unlikely"
    return text


def advice(weather: DayWeather) -> list[str]:
    """Short, practical tips for a walking tour in this weather."""
    tips = []
    chance = weather.rain_chance or 0
    snowy = weather.code is not None and 71 <= weather.code <= 86 and weather.code not in (80, 81, 82)
    if not weather.is_forecast:
        if chance >= 40:
            tips.append("Rain is common this time of year: check the forecast closer to the date.")
    elif snowy:
        tips.append("Snow is possible: wear boots with grip and allow extra walking time.")
    elif chance >= 50:
        tips.append("Rain is likely: bring an umbrella, and consider fewer stops or a shorter walk.")
    elif chance >= 25:
        tips.append("Some chance of rain: an umbrella is worth packing.")
    if weather.high >= 88:
        tips.append("It's hot: carry water and plan shade or indoor breaks between stops.")
    elif weather.high <= 35:
        tips.append("It's cold: dress in layers; indoor seating will feel good.")
    if (weather.wind or 0) >= 25:
        tips.append("Expect strong wind gusts between stops.")
    return tips


def stop_weather(
    weather: DayWeather | None, arrival_minute: int | None, emoji: bool = True
) -> str | None:
    """Forecast at a stop's arrival time, such as "Around 1:00 PM: 58°F, 10% chance of rain"."""
    if weather is None or arrival_minute is None or not weather.is_forecast:
        return None
    hour = weather.at(arrival_minute)
    if hour is None:
        return None
    label, icon = describe(hour.code)
    clock = time(hour.hour).strftime("%I:%M %p").lstrip("0")
    text = f"Around {clock}: {label.lower()}, {hour.temperature:.0f}°F"
    if emoji:
        text = f"{icon} {text}"
    if hour.rain_chance is not None:
        text += f", {hour.rain_chance}% chance of rain"
    return text
