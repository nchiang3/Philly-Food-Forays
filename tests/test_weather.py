import io
import json
import unittest
from datetime import date, time, timedelta
from urllib.parse import parse_qs, urlparse

from src.food_tour.export import build_tour_plan, plan_text
from src.food_tour.weather import (
    DayWeather,
    HourWeather,
    advice,
    archive_url,
    fetch_weather,
    forecast_url,
    in_forecast_range,
    parse_forecast,
    stop_weather,
    summary,
    typical_weather,
    window_summary,
)


DAY = date(2026, 12, 8)
FORECAST = {
    "daily": {
        "time": ["2026-12-08"],
        "weather_code": [61],
        "temperature_2m_max": [52.4],
        "temperature_2m_min": [41.0],
        "precipitation_sum": [0.02],
        "wind_speed_10m_max": [9.0],
        "precipitation_probability_max": [30],
    },
    "hourly": {
        "time": [f"2026-12-08T{hour:02d}:00" for hour in range(24)],
        "temperature_2m": [40 + hour / 2 for hour in range(24)],
        "precipitation_probability": [30 if hour < 6 else 5 for hour in range(24)],
        "weather_code": [61 if hour < 6 else 2 for hour in range(24)],
    },
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def archive_payload(years: int = 3) -> dict:
    days, highs, lows, rain, codes, wind = [], [], [], [], [], []
    for year in range(2022, 2022 + years):
        start = date(year, 4, 1)
        for offset in range(40):
            day = start + timedelta(days=offset)
            days.append(day.isoformat())
            highs.append(70.0 if abs((day - date(year, 4, 17)).days) <= 3 else 40.0)
            lows.append(50.0)
            rain.append(0.2 if day.day % 2 else 0.0)
            codes.append(3)
            wind.append(10.0)
    return {
        "daily": {
            "time": days,
            "temperature_2m_max": highs,
            "temperature_2m_min": lows,
            "precipitation_sum": rain,
            "weather_code": codes,
            "wind_speed_10m_max": wind,
        }
    }


class WeatherTest(unittest.TestCase):
    def test_forecast_range(self) -> None:
        today = date(2026, 12, 5)
        self.assertTrue(in_forecast_range(today, today))
        self.assertTrue(in_forecast_range(today + timedelta(days=15), today))
        self.assertFalse(in_forecast_range(today + timedelta(days=16), today))

    def test_urls(self) -> None:
        params = parse_qs(urlparse(forecast_url(DAY)).query)
        self.assertEqual(params["start_date"], ["2026-12-08"])
        self.assertEqual(params["temperature_unit"], ["fahrenheit"])
        params = parse_qs(urlparse(archive_url(date(2016, 1, 1), date(2026, 11, 28))).query)
        self.assertEqual(params["end_date"], ["2026-11-28"])

    def test_parse_forecast_uses_daytime_sky(self) -> None:
        weather = parse_forecast(FORECAST, DAY)
        self.assertTrue(weather.is_forecast)
        self.assertEqual(weather.code, 2)  # the 3 AM rain doesn't label the day
        self.assertEqual(weather.rain_chance, 30)
        self.assertEqual(len(weather.hours), 24)
        self.assertIn("Partly cloudy, high 52°F, low 41°F, 30% chance of rain", summary(weather))
        self.assertTrue(summary(weather, emoji=False).startswith("Partly cloudy"))

    def test_window_and_stop_weather(self) -> None:
        weather = parse_forecast(FORECAST, DAY)
        self.assertEqual(
            window_summary(weather, time(12), time(14)),
            "About 46°F during your visit, rain unlikely",
        )
        self.assertEqual(
            window_summary(weather, time(1), time(4)),
            "40–42°F during your visit, up to a 30% chance of rain",
        )
        stop = stop_weather(weather, 13 * 60 + 20)
        self.assertIn("Around 1:00 PM: partly cloudy, 46°F, 5% chance of rain", stop)
        self.assertIsNone(stop_weather(None, 600))

    def test_typical_weather(self) -> None:
        weather = typical_weather(archive_payload(), date(2027, 4, 17))
        self.assertEqual(weather.kind, "typical")
        self.assertEqual(weather.years, 3)
        self.assertAlmostEqual(weather.high, 70.0)
        self.assertEqual(weather.hours, ())
        text = summary(weather)
        self.assertIn("Typical for April 17", text)
        self.assertIn("past 3 years", text)
        self.assertIsNone(stop_weather(weather, 600))

    def test_fetch_picks_the_right_api(self) -> None:
        urls = []

        def opener(request, timeout):
            urls.append(request.full_url)
            payload = archive_payload() if "archive" in request.full_url else FORECAST
            return FakeResponse(json.dumps(payload).encode())

        today = date(2026, 12, 5)
        self.assertTrue(fetch_weather(DAY, today, opener=opener).is_forecast)
        self.assertEqual(fetch_weather(date(2027, 4, 17), today, opener=opener).kind, "typical")
        self.assertIn("archive-api", urls[-1])

    def test_fetch_failure(self) -> None:
        def opener(request, timeout):
            raise OSError("offline")

        self.assertIsNone(fetch_weather(DAY, date(2026, 12, 5), opener=opener))

    def test_advice(self) -> None:
        rainy = DayWeather(DAY, "forecast", 92, 75, 70, 0.5, 10, 63)
        tips = advice(rainy)
        self.assertTrue(any("umbrella" in tip for tip in tips))
        self.assertTrue(any("hot" in tip for tip in tips))
        typical = DayWeather(DAY, "typical", 60, 45, 45, 0.1, 10, 3, years=10)
        self.assertTrue(any("forecast closer" in tip for tip in advice(typical)))

    def test_export_includes_weather(self) -> None:
        weather = parse_forecast(FORECAST, DAY)
        row = {
            "business_id": "a", "name": "Spot", "address": "1 Main St",
            "latitude": 39.95, "longitude": -75.16, "leg miles": 0.0,
            "recommendation score": 80.0, "hours_json": json.dumps({"Tuesday": "0:0-0:0"}),
        }
        plan = build_tour_plan(
            [row], [], {"a": 1}, 1, "Hoagie", {}, ("Tuesday", time(12), time(15), 30),
            visit_date=DAY, weather=weather,
        )
        text = plan_text(plan)
        self.assertIn("Weather: Partly cloudy", text)
        self.assertNotIn("⛅", text)


if __name__ == "__main__":
    unittest.main()


class AlertTest(unittest.TestCase):
    def test_storm_in_window_is_danger(self) -> None:
        hours = tuple(HourWeather(h, 70, 80 if h == 14 else 10, 95 if h == 14 else 2) for h in range(24))
        weather = DayWeather(DAY, "forecast", 75, 60, 80, 0.5, 28, 95, hours)
        from src.food_tour.weather import DANGER, alerts, panel_html
        found = alerts(weather, time(12), time(17))
        self.assertEqual(found[0].level, DANGER)
        self.assertIn("Thunderstorms", found[0].text)
        self.assertTrue(any("Very windy" in alert.text for alert in found))
        # A storm outside the visit window isn't flagged.
        self.assertFalse(any("Thunder" in a.text for a in alerts(weather, time(17), time(20))))
        html = panel_html(weather, DAY, time(12), time(17))
        self.assertIn("Live forecast", html)
        self.assertIn("wx-danger", html)

    def test_estimate_badge_and_calm_day(self) -> None:
        from src.food_tour.weather import CALM, alerts, panel_html
        typical = DayWeather(date(2027, 5, 1), "typical", 70, 52, 10, 0.02, 9, 3, years=10)
        self.assertEqual(alerts(typical)[0].level, CALM)
        html = panel_html(typical, date(2026, 12, 5))
        self.assertIn("Estimate · not a forecast", html)
        self.assertIn("wx-estimate", html)
        later = DayWeather(date(2026, 12, 15), "forecast", 50, 40, 5, 0, 5, 1)
        self.assertIn("less certain", panel_html(later, date(2026, 12, 5)))
