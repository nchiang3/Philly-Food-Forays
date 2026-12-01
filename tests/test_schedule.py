import unittest
from datetime import time

from src.food_tour.route import LEG_COLUMN, WALK_MINUTES_COLUMN, add_route_legs
from src.food_tour.schedule import (
    ARRIVAL_COLUMN,
    NOT_IN_WINDOW,
    VISIT_ORDER_COLUMN,
    earliest_visit,
    estimated_walk_minutes,
    leg_walk_minutes,
    plan_visit_order,
    route_leg_travel,
    schedule_in_order,
    unscheduled_message,
)


def stop(name: str, monday_hours: str | None) -> dict:
    hours = None if monday_hours is None else f'{{"Monday": "{monday_hours}"}}'
    return {"name": name, "hours_json": hours}


def names(plan: list[dict]) -> list[str]:
    return [row["name"] for row in plan]


class EarliestVisitTests(unittest.TestCase):
    def test_open_now_and_opening_later(self) -> None:
        hours = '{"Monday": "11:0-14:0,17:0-22:0"}'
        self.assertEqual(earliest_visit(hours, "Monday", 12 * 60, 20 * 60), (720, 840))
        self.assertEqual(
            earliest_visit(hours, "Monday", 15 * 60, 20 * 60), (1020, 1320)
        )

    def test_none_when_it_opens_after_the_window(self) -> None:
        hours = '{"Monday": "18:0-22:0"}'
        self.assertIsNone(earliest_visit(hours, "Monday", 12 * 60, 17 * 60))

    def test_none_without_hours(self) -> None:
        self.assertIsNone(earliest_visit(None, "Monday", 12 * 60, 17 * 60))

    def test_waits_for_next_opening_if_first_cannot_fit_the_stay(self) -> None:
        hours = '{"Monday": "11:0-12:10,13:0-14:0"}'
        self.assertEqual(earliest_visit(hours, "Monday", 720, 840, 30), (780, 840))


class PlanVisitOrderTests(unittest.TestCase):
    def test_open_at_start_first_and_later_openings_after(self) -> None:
        # Ranked best-first: the top spot opens latest.
        stops = [
            stop("Dinner Spot", "16:0-22:0"),
            stop("Lunch Counter", "11:0-15:0"),
            stop("Afternoon Cafe", "13:0-18:0"),
        ]
        plan = plan_visit_order(stops, "Monday", time(12, 0), time(17, 0), 60)
        self.assertEqual(
            names(plan), ["Lunch Counter", "Afternoon Cafe", "Dinner Spot"]
        )
        self.assertEqual(
            [row[ARRIVAL_COLUMN] for row in plan],
            ["12:00 PM", "1:00 PM", "4:00 PM"],
        )
        self.assertEqual([row[VISIT_ORDER_COLUMN] for row in plan], [1, 2, 3])

    def test_waits_for_a_later_opening_when_nothing_else_is_open(self) -> None:
        stops = [stop("Late Opener", "14:30-20:0")]
        plan = plan_visit_order(stops, "Monday", time(12, 0), time(17, 0))
        self.assertEqual(plan[0][ARRIVAL_COLUMN], "2:30 PM")

    def test_closing_soonest_goes_first_then_rank(self) -> None:
        stops = [
            stop("All Day", "0:0-0:0"),
            stop("Closes Soon", "9:0-13:0"),
            stop("Also All Day", "0:0-0:0"),
        ]
        plan = plan_visit_order(stops, "Monday", time(12, 0), time(17, 0), 30)
        self.assertEqual(names(plan), ["Closes Soon", "All Day", "Also All Day"])

    def test_stop_without_enough_time_for_full_stay_is_listed_last(self) -> None:
        stops = [
            stop("Long Lunch", "11:0-17:0"),
            stop("Short Window", "11:0-12:10"),
            stop("Another", "11:0-17:0"),
        ]
        plan = plan_visit_order(stops, "Monday", time(12, 0), time(17, 0), 30)
        self.assertEqual(names(plan), ["Long Lunch", "Another", "Short Window"])
        self.assertEqual([row[VISIT_ORDER_COLUMN] for row in plan], [1, 2, None])

    def test_stop_that_closes_before_it_can_be_reached_is_listed_last(self) -> None:
        stops = [stop("Long Lunch", "11:0-17:0"), stop("Gone", "11:0-12:0")]
        plan = plan_visit_order(stops, "Monday", time(12, 0), time(17, 0), 60)
        self.assertEqual(names(plan), ["Long Lunch", "Gone"])
        self.assertIsNone(plan[1][VISIT_ORDER_COLUMN])
        self.assertEqual(plan[1][ARRIVAL_COLUMN], NOT_IN_WINDOW)

    def test_stops_past_the_window_end_do_not_fit(self) -> None:
        stops = [stop(f"Spot {i}", "0:0-0:0") for i in range(4)]
        plan = plan_visit_order(stops, "Monday", time(12, 0), time(14, 0), 60)
        self.assertEqual([row[VISIT_ORDER_COLUMN] for row in plan], [1, 2, None, None])
        self.assertIn("2 stops don't fit", unscheduled_message(plan))

    def test_overnight_hours_from_previous_day_count(self) -> None:
        late_night = {"name": "Night Owl", "hours_json": '{"Sunday": "20:0-3:0"}'}
        plan = plan_visit_order([late_night], "Monday", time(1, 0), time(2, 0))
        self.assertEqual(plan[0][ARRIVAL_COLUMN], "1:00 AM")

    def test_keeps_other_columns_and_handles_empty_input(self) -> None:
        row = {**stop("Spot", "9:0-17:0"), "recommendation score": 88.0}
        plan = plan_visit_order([row], "Monday", time(12, 0), time(13, 0))
        self.assertEqual(plan[0]["recommendation score"], 88.0)
        self.assertEqual(plan_visit_order([], "Monday", time(12, 0), time(13, 0)), [])
        self.assertIsNone(unscheduled_message(plan))

    def test_rejects_bad_window_and_pace(self) -> None:
        with self.assertRaises(ValueError):
            plan_visit_order([], "Monday", time(17, 0), time(12, 0))
        with self.assertRaises(ValueError):
            plan_visit_order([], "Monday", time(12, 0), time(17, 0), 0)


def placed(name: str, monday_hours: str, latitude: float, longitude: float) -> dict:
    return {**stop(name, monday_hours), "latitude": latitude, "longitude": longitude}


class GeographicVisitOrderTests(unittest.TestCase):
    # Four places on a north-south line, ranked so rank order zigzags.
    ALL_DAY = "0:0-0:0"

    def line_stops(self) -> list[dict]:
        return [
            placed("South", self.ALL_DAY, 39.92, -75.16),
            placed("North", self.ALL_DAY, 39.96, -75.16),
            placed("Middle South", self.ALL_DAY, 39.93, -75.16),
            placed("Middle North", self.ALL_DAY, 39.95, -75.16),
        ]

    def test_places_open_together_are_walked_in_a_line(self) -> None:
        plan = plan_visit_order(self.line_stops(), "Monday", time(12, 0), time(18, 0), 45)
        self.assertIn(
            names(plan),
            (
                ["South", "Middle South", "Middle North", "North"],
                ["North", "Middle North", "Middle South", "South"],
            ),
        )

    def test_walk_begins_near_the_start(self) -> None:
        plan = plan_visit_order(
            self.line_stops(), "Monday", time(12, 0), time(18, 0), 45,
            start=(39.965, -75.16),
        )
        self.assertEqual(names(plan), ["North", "Middle North", "Middle South", "South"])

    def test_opening_hours_still_win_over_distance(self) -> None:
        stops = self.line_stops()
        # The far end only opens late in the window, so it must come last.
        stops[0] = placed("South", "16:0-22:0", 39.92, -75.16)
        plan = plan_visit_order(
            stops, "Monday", time(12, 0), time(18, 0), 45, start=(39.915, -75.16)
        )
        self.assertEqual(names(plan)[-1], "South")
        self.assertTrue(all(row[VISIT_ORDER_COLUMN] for row in plan))

    def test_never_fits_fewer_stops_than_opening_hours_order(self) -> None:
        stops = [
            placed("Near Late", "11:0-17:0", 39.951, -75.16),
            placed("Far Short", "11:0-13:0", 39.99, -75.16),
            placed("Near Two", "11:0-17:0", 39.952, -75.16),
        ]
        # The shortest walk saves the far stop for last, after it closes. The
        # far stop is about a 70-minute walk away, and all three still fit.
        plan = plan_visit_order(stops, "Monday", time(12, 0), time(17, 0), 60)
        self.assertEqual(names(plan)[0], "Far Short")
        self.assertEqual([row[VISIT_ORDER_COLUMN] for row in plan], [1, 2, 3])


class WalkingTimeTests(unittest.TestCase):
    ALL_DAY = "0:0-0:0"

    def test_estimate_stretches_the_straight_line(self) -> None:
        # About 0.69 straight-line miles, times 1.3 for streets, at 20 min a mile.
        minutes = estimated_walk_minutes((39.95, -75.16), (39.96, -75.16))
        self.assertAlmostEqual(minutes, 0.691 * 1.3 * 20, delta=0.2)

    def test_arrivals_add_the_walk_after_each_stay(self) -> None:
        stops = [
            placed("First", self.ALL_DAY, 39.95, -75.16),
            placed("Second", self.ALL_DAY, 39.96, -75.16),
        ]
        plan = schedule_in_order(stops, "Monday", time(12, 0), time(17, 0), 30)
        # 30 minutes at the first stop, then an 18-minute walk.
        self.assertEqual([row[ARRIVAL_COLUMN] for row in plan], ["12:00 PM", "12:48 PM"])

    def test_walk_from_the_start_point_comes_first(self) -> None:
        stops = [placed("Only", self.ALL_DAY, 39.96, -75.16)]
        plan = schedule_in_order(
            stops, "Monday", time(12, 0), time(17, 0), 30, start=(39.95, -75.16)
        )
        self.assertEqual(plan[0][ARRIVAL_COLUMN], "12:18 PM")

    def test_street_legs_replace_the_estimate(self) -> None:
        stops = [
            placed("First", self.ALL_DAY, 39.95, -75.16),
            placed("Second", self.ALL_DAY, 39.96, -75.16),
        ]
        rows = add_route_legs(stops)
        rows[1] = {**rows[1], WALK_MINUTES_COLUMN: 25}
        self.assertEqual(leg_walk_minutes(rows[1]), 25)
        plan = schedule_in_order(
            rows, "Monday", time(12, 0), time(17, 0), 30, travel=route_leg_travel(rows)
        )
        self.assertEqual(plan[1][ARRIVAL_COLUMN], "12:55 PM")

    def test_straight_line_leg_without_street_minutes(self) -> None:
        self.assertAlmostEqual(leg_walk_minutes({LEG_COLUMN: 1.0}), 26.0)

    def test_street_walk_can_make_the_full_stay_overrun_the_window(self) -> None:
        rows = add_route_legs(
            [
                placed("First", "11:0-12:30", 39.95, -75.16),
                placed("Second", self.ALL_DAY, 39.96, -75.16),
            ]
        )
        args = (rows, "Monday", time(12, 0), time(13, 18), 30)
        estimated = schedule_in_order(*args)
        self.assertEqual([row[VISIT_ORDER_COLUMN] for row in estimated], [1, 2])

        rows[1][WALK_MINUTES_COLUMN] = 19
        street = schedule_in_order(*args, travel=route_leg_travel(rows))
        self.assertEqual([row[VISIT_ORDER_COLUMN] for row in street], [1, None])

    def test_skipped_stop_walks_straight_to_the_next(self) -> None:
        rows = add_route_legs(
            [
                placed("First", self.ALL_DAY, 39.95, -75.16),
                placed("Closed", "9:0-10:0", 39.99, -75.16),
                placed("Third", self.ALL_DAY, 39.951, -75.16),
            ]
        )
        plan = schedule_in_order(
            rows, "Monday", time(12, 0), time(17, 0), 30, travel=route_leg_travel(rows)
        )
        self.assertEqual(names(plan), ["First", "Third", "Closed"])
        # From First to Third directly: about 0.07 miles, a 2-minute walk.
        self.assertEqual(plan[1][ARRIVAL_COLUMN], "12:32 PM")

    def test_long_walks_can_push_a_stop_out_of_the_window(self) -> None:
        stops = [
            placed("Here", self.ALL_DAY, 39.95, -75.16),
            placed("Across Town", self.ALL_DAY, 40.05, -75.16),
        ]
        # About 6.9 miles, a 3-hour walk, so the second stop misses a 2-hour window.
        plan = schedule_in_order(stops, "Monday", time(12, 0), time(14, 0), 30)
        self.assertEqual(plan[1][ARRIVAL_COLUMN], NOT_IN_WINDOW)


if __name__ == "__main__":
    unittest.main()
