import unittest

from src.food_tour.distance import haversine_miles
from src.food_tour.restrooms import (
    RESTROOM_RADIUS_MILES,
    nearby_restrooms,
    stops_without_restroom,
)

# Real tour stops: John's Roast Pork (far South Philly, few mapped restrooms
# nearby) and Reading Terminal Market (many).
JOHNS = (39.9210273851, -75.1450284438)
READING_TERMINAL = (39.9533414645, -75.1588545174)


def line(*stops):
    return [[longitude, latitude] for latitude, longitude in stops]


class NearbyRestroomTests(unittest.TestCase):
    def test_route_only_lists_restrooms_near_the_line(self) -> None:
        for row in nearby_restrooms(line(READING_TERMINAL)):
            self.assertLessEqual(
                haversine_miles(row["latitude"], row["longitude"], *READING_TERMINAL),
                RESTROOM_RADIUS_MILES + 1e-6,
            )

    def test_every_stop_gets_its_closest_listing(self) -> None:
        stops = [JOHNS, READING_TERMINAL]
        restrooms = nearby_restrooms(line(*stops), stops)
        near_first = [row for row in restrooms if row["nearest_stop"] == 1]
        self.assertTrue(near_first, "the South Philly stop should get a restroom")
        self.assertTrue(any(row["nearest_stop"] == 2 for row in restrooms))
        # Sorted to follow the walk, and labeled with the distance to the stop.
        self.assertEqual(
            [row["nearest_stop"] for row in restrooms],
            sorted(row["nearest_stop"] for row in restrooms),
        )
        self.assertIn("from stop 1", near_first[0]["near"])

    def test_stops_without_restroom(self) -> None:
        stops = [JOHNS, READING_TERMINAL]
        restrooms = nearby_restrooms(line(READING_TERMINAL), [READING_TERMINAL])
        self.assertEqual(stops_without_restroom(restrooms, stops), [1])
        self.assertEqual(stops_without_restroom([], stops), [1, 2])

    def test_empty_path(self) -> None:
        self.assertEqual(nearby_restrooms([], [JOHNS]), [])


if __name__ == "__main__":
    unittest.main()
