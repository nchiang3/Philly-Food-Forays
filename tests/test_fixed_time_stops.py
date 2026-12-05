import json
import unittest
from datetime import time

from src.food_tour.custom_stops import custom_stop, day_hours, week_hours
from src.food_tour.schedule import (
    ARRIVAL_COLUMN,
    VISIT_ORDER_COLUMN,
    plan_visit_order,
    schedule_in_order,
    suggest_windows,
    window_ranges,
)
from src.food_tour.stop_details import PlannedVisit, planned_visits, timing_notes, why_picked


ALL_DAY = json.dumps({day: "0:0-0:0" for day in (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")})


def stop(business_id: str, lat: float, lng: float = -75.16) -> dict:
    return {"business_id": business_id, "name": business_id, "address": "", "latitude": lat,
            "longitude": lng, "hours_json": ALL_DAY, "recommendation score": 50.0}


def appointment(at: time, stay: int = 60) -> dict:
    return custom_stop("Museum", "1 Art Way", 39.955, -75.16, "", arrive_at=at, stay=stay)


class FixedTimeTest(unittest.TestCase):
    def test_custom_stop_shows_set_time(self) -> None:
        row = appointment(time(14, 0))
        self.assertEqual(row["must arrive at"], 14 * 60)
        self.assertEqual(row["minutes here"], 60)
        self.assertEqual(day_hours(row, "Monday"), "Be here at 2:00 PM")
        self.assertEqual(week_hours(row), [("Your set time", "Be here at 2:00 PM")])

    def test_plan_reaches_set_time_exactly(self) -> None:
        stops = [stop(f"s{i}", 39.95 + i * 0.001) for i in range(5)] + [appointment(time(13, 0))]
        plan = plan_visit_order(stops, "Monday", time(12), time(17), 30)
        museum = next(row for row in plan if row["name"] == "Museum")
        self.assertIsNotNone(museum[VISIT_ORDER_COLUMN])
        self.assertEqual(museum[ARRIVAL_COLUMN], "1:00 PM")
        self.assertTrue(all(row[VISIT_ORDER_COLUMN] is not None for row in plan))

    def test_own_stay_moves_the_clock(self) -> None:
        stops = [appointment(time(12, 0), stay=90), stop("after", 39.955)]
        plan = schedule_in_order(stops, "Monday", time(12), time(17), 30)
        self.assertEqual(plan[1][ARRIVAL_COLUMN], "1:30 PM")
        visits = planned_visits(plan, "Monday", time(12), time(17), 30)
        self.assertEqual(visits[1].arrival, 13 * 60 + 30)

    def test_set_time_outside_window_is_skipped_with_reason(self) -> None:
        row = appointment(time(18, 0))
        plan = plan_visit_order([row], "Monday", time(12), time(17), 30)
        self.assertIsNone(plan[0][VISIT_ORDER_COLUMN])
        notes = timing_notes(plan[0], None, scheduled=False, position=0, weekday="Monday",
                             start_time=time(12), end_time=time(17), minutes_per_stop=30)
        self.assertIn("outside your", notes[0].text)
        on_time = timing_notes(row, PlannedVisit(18 * 60, 19 * 60, 10), scheduled=True, position=1,
                               weekday="Monday", start_time=time(12), end_time=time(20),
                               minutes_per_stop=30)
        self.assertIn("on time", on_time[0].text)
        self.assertIn("You need to be here at 6:00 PM", " ".join(why_picked(row, 0, 1, "Hoagie", [row])))

    def test_suggest_windows(self) -> None:
        stops = [stop(f"s{i}", 39.95 + i * 0.001) for i in range(3)]
        options = suggest_windows(stops, "Monday", 120, 30)
        self.assertTrue(options)
        self.assertTrue(all(option.fits == 3 for option in options))
        self.assertEqual(options[0].start, 6 * 60)
        self.assertIn("all 3 stops fit", options[0].label)

    def test_suggest_windows_around_set_time(self) -> None:
        stops = [stop("a", 39.95), appointment(time(15, 0))]
        options = suggest_windows(stops, "Monday", 120, 30)
        self.assertTrue(options)
        for option in options:
            self.assertLessEqual(option.start, 15 * 60)
            self.assertGreaterEqual(option.end, 16 * 60)
        self.assertEqual(suggest_windows([appointment(time(15, 0), stay=180)], "Monday", 120, 30), [])

    def test_window_ranges(self) -> None:
        from src.food_tour.schedule import WindowOption
        options = [WindowOption(s, s + 60, 2, 2) for s in (660, 690, 720, 900)]
        self.assertEqual(window_ranges(options), "11:00 AM to 12:00 PM, or 3:00 PM")


if __name__ == "__main__":
    unittest.main()
