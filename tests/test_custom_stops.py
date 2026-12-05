import io
import json
import unittest
from datetime import time
from urllib.parse import parse_qs, urlparse

from src.food_tour.custom_stops import (
    ALWAYS_OPEN_HOURS,
    HOURS_NOT_GIVEN,
    OSM_SOURCE,
    RequestSpacer,
    custom_stop,
    day_hours,
    hours_json,
    is_custom,
    parse_results,
    search_places,
    search_url,
    week_hours,
    with_day_hours,
)
from src.food_tour.export import build_tour_plan, plan_text
from src.food_tour.schedule import VISIT_ORDER_COLUMN, schedule_in_order
from src.food_tour.stop_details import PlannedVisit, timing_notes, why_picked


NOMINATIM_RESULT = {
    "lat": "39.9625",
    "lon": "-75.2010",
    "name": "Down North Pizza",
    "type": "restaurant",
    "display_name": "Down North Pizza, 2804, West Lehigh Avenue, Philadelphia",
    "address": {"house_number": "2804", "road": "West Lehigh Avenue", "city": "Philadelphia"},
    "extratags": {"opening_hours": "We-Su 12:00-21:00"},
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class SearchTest(unittest.TestCase):
    def test_url_is_bounded_to_philadelphia(self) -> None:
        params = parse_qs(urlparse(search_url("pizza")).query)
        self.assertEqual(params["q"], ["pizza"])
        self.assertEqual(params["bounded"], ["1"])
        self.assertEqual(params["format"], ["jsonv2"])

    def test_parse_result(self) -> None:
        [match] = parse_results([NOMINATIM_RESULT, {"name": "no coordinates"}])
        self.assertEqual(match.name, "Down North Pizza")
        self.assertEqual(match.address, "2804 West Lehigh Avenue, Philadelphia, PA")
        self.assertAlmostEqual(match.latitude, 39.9625)
        self.assertEqual(match.opening_hours, "We-Su 12:00-21:00")
        self.assertIn("restaurant", match.label)

    def test_search_sends_user_agent(self) -> None:
        seen = {}

        def opener(request, timeout):
            seen["agent"] = request.get_header("User-agent")
            return FakeResponse(json.dumps([NOMINATIM_RESULT]).encode())

        matches = search_places("down north", opener=opener, spacer=RequestSpacer(0))
        self.assertEqual(len(matches), 1)
        self.assertIn("PhillyFoodForays", seen["agent"])

    def test_search_failure_is_none(self) -> None:
        def opener(request, timeout):
            raise OSError("offline")

        self.assertIsNone(search_places("x", opener=opener, spacer=RequestSpacer(0)))
        self.assertEqual(search_places("  ", opener=opener), [])

    def test_spacer_waits_between_requests(self) -> None:
        now = [10.0]
        slept = []
        spacer = RequestSpacer(1.0, now=lambda: now[0], sleep=slept.append)
        spacer.wait()
        now[0] = 10.4
        spacer.wait()
        self.assertEqual(len(slept), 1)
        self.assertAlmostEqual(slept[0], 0.6)


class CustomStopTest(unittest.TestCase):
    def test_hours_json(self) -> None:
        self.assertIsNone(hours_json(None, time(9)))
        hours = json.loads(hours_json(time(11), time(0), ["Monday"]))
        self.assertNotIn("Monday", hours)
        self.assertEqual(hours["Tuesday"], "11:0-0:0")

    def test_stop_without_hours_is_planned_as_open(self) -> None:
        row = custom_stop("New Spot", "1 Main St", 39.95, -75.16, "Hoagie")
        self.assertTrue(is_custom(row))
        self.assertIsNone(row["recommendation score"])
        self.assertEqual(row["hours_json"], ALWAYS_OPEN_HOURS)
        self.assertEqual(day_hours(row, "Monday"), HOURS_NOT_GIVEN)
        self.assertEqual(with_day_hours(row, "Friday")["Friday hours"], HOURS_NOT_GIVEN)
        plan = schedule_in_order([row], "Monday", time(12), time(13), 30)
        self.assertEqual(plan[0][VISIT_ORDER_COLUMN], 1)

    def test_stop_with_hours(self) -> None:
        row = custom_stop("New Spot", "1 Main St", 39.95, -75.16, "Hoagie",
                          hours_json(time(16), time(22), ["Sunday"]))
        self.assertEqual(day_hours(row, "Sunday"), "Closed / unavailable")
        self.assertEqual(week_hours(row)[0], ("Monday", "4:00 PM–10:00 PM"))
        plan = schedule_in_order([row], "Monday", time(12), time(14), 30)
        self.assertIsNone(plan[0][VISIT_ORDER_COLUMN])

    def test_notes_and_reasons(self) -> None:
        row = custom_stop("New Spot", "1 Main St", 39.95, -75.16, "Hoagie")
        notes = timing_notes(
            row, PlannedVisit(750, 1440, 0), scheduled=True, position=1,
            weekday="Monday", start_time=time(12), end_time=time(15), minutes_per_stop=30,
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("didn't enter opening hours", notes[0].text)
        self.assertNotIn("24 hours", notes[0].text)
        reasons = why_picked(row, 0, 10, "Hoagie", [row])
        self.assertIn("You added this Hoagie stop yourself.", reasons)
        self.assertTrue(any(OSM_SOURCE in reason for reason in reasons))

    def test_export_includes_custom_stop(self) -> None:
        row = {**custom_stop("New Spot", "1 Main St", 39.95, -75.16, "Hoagie"), "leg miles": 0.0}
        plan = build_tour_plan([row], [], {}, 1, "Hoagie", {}, ("Monday", time(12), time(15), 30))
        text = plan_text(plan)
        self.assertIn("New Spot", text)
        self.assertEqual(plan.stops[0].day_hours, "Hours not given")
        self.assertIn("OpenStreetMap", text)


if __name__ == "__main__":
    unittest.main()
