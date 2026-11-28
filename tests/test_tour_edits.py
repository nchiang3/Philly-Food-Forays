import sys
import unittest
from datetime import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from food_tour.schedule import (  # noqa: E402
    ARRIVAL_COLUMN,
    NOT_IN_WINDOW,
    VISIT_ORDER_COLUMN,
    schedule_in_order,
)
from food_tour.stop_details import why_picked  # noqa: E402
from food_tour.tour_edits import (  # noqa: E402
    ADDED_COLUMN,
    TourEdits,
    apply_edits,
    apply_order,
)


def stop(business_id, hours=None):
    return {
        "business_id": business_id,
        "name": business_id.upper(),
        "hours_json": hours,
        "recommendation score": 50.0,
        "matching food reviews": 10,
        "food positive sentiment": 0.8,
    }


POOL = [stop(name) for name in "abcdefg"]


class TourEditsTest(unittest.TestCase):
    def test_no_edits_keeps_suggested_stops(self):
        edits = TourEdits(food="Hoagie")
        self.assertTrue(edits.is_empty)
        self.assertEqual(apply_edits(POOL[:3], POOL, edits), POOL[:3])

    def test_remove_and_add(self):
        edits = TourEdits(food="Hoagie")
        edits.remove("b")
        edits.add("f")
        tour = apply_edits(POOL[:3], POOL, edits)
        self.assertEqual([row["business_id"] for row in tour], ["a", "c", "f"])
        self.assertTrue(tour[-1][ADDED_COLUMN])
        self.assertNotIn(ADDED_COLUMN, tour[0])
        self.assertEqual(edits.summary(), "1 removed, 1 added")

    def test_removing_an_added_stop_forgets_it(self):
        edits = TourEdits(food="Hoagie")
        edits.add("f")
        edits.remove("f")
        self.assertTrue(edits.is_empty)

    def test_adding_back_a_removed_stop_undoes_the_removal(self):
        edits = TourEdits(food="Hoagie")
        edits.remove("a")
        edits.add("a")
        self.assertTrue(edits.is_empty)
        self.assertEqual(apply_edits(POOL[:2], POOL, edits), POOL[:2])

    def test_added_stop_missing_from_pool_is_dropped(self):
        edits = TourEdits(food="Hoagie", added=["zzz"])
        self.assertEqual(apply_edits(POOL[:2], POOL, edits), POOL[:2])

    def test_added_stop_already_suggested_is_not_duplicated(self):
        edits = TourEdits(food="Hoagie", added=["a"])
        self.assertEqual(len(apply_edits(POOL[:2], POOL, edits)), 2)

    def test_move_sets_an_order(self):
        edits = TourEdits(food="Hoagie")
        edits.move(["a", "b", "c"], "c", -1)
        self.assertEqual(edits.order, ["a", "c", "b"])
        edits.move(edits.order, "a", -1)
        self.assertEqual(edits.order, ["a", "c", "b"])
        edits.reset_order()
        self.assertIsNone(edits.order)

    def test_apply_order_puts_unknown_stops_last(self):
        ordered = apply_order(POOL[:4], ["c", "a"])
        self.assertEqual([row["business_id"] for row in ordered], ["c", "a", "b", "d"])
        self.assertEqual(apply_order(POOL[:2], None), POOL[:2])

    def test_apply_order_slots_new_stops_where_they_add_least_walking(self):
        def at(business_id, latitude):
            return {"business_id": business_id, "latitude": latitude, "longitude": -75.16}

        stops = [at("a", 39.92), at("c", 39.94), {**at("new", 39.93), "longitude": -75.175}]
        ordered = apply_order(stops, ["a", "c"])
        self.assertEqual([row["business_id"] for row in ordered], ["a", "new", "c"])
        # With a start to the west, the new stop fits best before "a".
        ordered = apply_order(stops, ["a", "c"], start=(39.93, -75.19))
        self.assertEqual([row["business_id"] for row in ordered], ["new", "a", "c"])

    def test_remove_drops_stop_from_order(self):
        edits = TourEdits(food="Hoagie", order=["a", "b"])
        edits.remove("a")
        self.assertEqual(edits.order, ["b"])

    def test_reset(self):
        edits = TourEdits(food="Hoagie", removed=["a"], added=["f"], order=["f"])
        edits.reset()
        self.assertTrue(edits.is_empty)


class ScheduleInOrderTest(unittest.TestCase):
    ALL_DAY = '{"Monday": "0:0-0:0"}'
    EVENING = '{"Monday": "17:0-22:0"}'

    def test_keeps_given_order_and_waits_for_late_openers(self):
        plan = schedule_in_order(
            [stop("late", self.EVENING), stop("early", self.ALL_DAY)],
            "Monday",
            time(12, 0),
            time(20, 0),
            45,
        )
        self.assertEqual([row["business_id"] for row in plan], ["late", "early"])
        self.assertEqual(plan[0][ARRIVAL_COLUMN], "5:00 PM")
        self.assertEqual(plan[1][ARRIVAL_COLUMN], "5:45 PM")
        self.assertEqual([row[VISIT_ORDER_COLUMN] for row in plan], [1, 2])

    def test_unreachable_stop_is_listed_last(self):
        plan = schedule_in_order(
            [stop("late", self.EVENING), stop("early", self.ALL_DAY)],
            "Monday",
            time(12, 0),
            time(14, 0),
            45,
        )
        self.assertEqual([row["business_id"] for row in plan], ["early", "late"])
        self.assertEqual(plan[1][ARRIVAL_COLUMN], NOT_IN_WINDOW)
        self.assertIsNone(plan[1][VISIT_ORDER_COLUMN])


class AddedReasonTest(unittest.TestCase):
    def test_added_stop_says_so(self):
        row = {**stop("a"), ADDED_COLUMN: True}
        reasons = why_picked(row, 4, 20, "Hoagie", [row])
        self.assertEqual(reasons[0], "You added this stop to the tour yourself.")
        self.assertIn("Ranked #4 of 20", reasons[1])


if __name__ == "__main__":
    unittest.main()
