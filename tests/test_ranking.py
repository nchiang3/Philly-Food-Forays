import unittest
from datetime import time

from src.food_tour.ranking import food_specialty, rank_restaurants


class RankingTests(unittest.TestCase):
    def test_review_volume_outweighs_tiny_perfect_sample(self) -> None:
        restaurants = [
            {
                "business_id": "tiny",
                "name": "Tiny Sample",
                "address": "1 A St",
                "is_open": "1",
                "stars": "5.0",
                "review_count": "10",
                "latitude": "1",
                "longitude": "2",
                "hours_json": '{"Monday": "9:0-17:0"}',
            },
            {
                "business_id": "popular",
                "name": "Popular Shop",
                "address": "2 B St",
                "is_open": "1",
                "stars": "4.5",
                "review_count": "2500",
                "latitude": "1",
                "longitude": "2",
                "hours_json": '{"Monday": "9:0-17:0"}',
            },
        ]
        sentiment = [
            {
                "business_id": "tiny",
                "food": "Philly Cheesesteak",
                "matched_reviews": "5",
                "positive_reviews": "5",
                "positive_share": "1.0",
                "average_review_stars": "5.0",
            },
            {
                "business_id": "popular",
                "food": "Philly Cheesesteak",
                "matched_reviews": "500",
                "positive_reviews": "375",
                "positive_share": "0.75",
                "average_review_stars": "4.3",
            },
        ]

        ranked = rank_restaurants(
            restaurants, sentiment, "Philly Cheesesteak", 1, True
        )

        self.assertEqual(ranked[0]["name"], "Popular Shop")

    def test_food_hall_does_not_win_on_traffic_alone(self) -> None:
        def place(business_id: str, review_count: int) -> dict[str, str]:
            return {
                "business_id": business_id,
                "name": business_id,
                "address": "1 A St",
                "is_open": "1",
                "stars": "4.5",
                "review_count": str(review_count),
                "latitude": "1",
                "longitude": "2",
                "hours_json": "",
            }

        def mentions(business_id: str, matched: int, positive: int) -> dict[str, str]:
            return {
                "business_id": business_id,
                "food": "Water Ice",
                "matched_reviews": str(matched),
                "positive_reviews": str(positive),
                "positive_share": str(positive / matched),
                "average_review_stars": "4.4",
            }

        # A food hall with a huge review count and a few water ice mentions,
        # against a stand whose reviews are almost all about water ice.
        ranked = rank_restaurants(
            [place("Food Hall", 6000), place("Water Ice Stand", 220)],
            [mentions("Food Hall", 220, 176), mentions("Water Ice Stand", 200, 160)],
            "Water Ice",
            1,
            True,
        )
        self.assertEqual(ranked[0]["name"], "Water Ice Stand")
        self.assertAlmostEqual(ranked[1]["share of reviews about the food"], 0.0367, places=4)

    def test_food_specialty_is_capped(self) -> None:
        self.assertEqual(food_specialty(0.0), 0.0)
        self.assertAlmostEqual(food_specialty(0.10), 0.4)
        self.assertEqual(food_specialty(0.25), 1.0)
        self.assertEqual(food_specialty(0.90), 1.0)

    def test_filters_for_planned_visit_time(self) -> None:
        restaurants = [
            {
                "business_id": "lunch",
                "name": "Lunch Shop",
                "address": "1 A St",
                "is_open": "1",
                "stars": "4.5",
                "review_count": "100",
                "latitude": "1",
                "longitude": "2",
                "hours_json": '{"Monday": "14:0-17:0"}',
            },
            {
                "business_id": "dinner",
                "name": "Dinner Shop",
                "address": "2 B St",
                "is_open": "1",
                "stars": "4.5",
                "review_count": "100",
                "latitude": "1",
                "longitude": "2",
                "hours_json": '{"Monday": "17:0-23:0"}',
            },
        ]
        sentiment = [
            {
                "business_id": business_id,
                "food": "Hoagie",
                "matched_reviews": "20",
                "positive_reviews": "16",
                "positive_share": "0.8",
                "average_review_stars": "4.2",
            }
            for business_id in ("lunch", "dinner")
        ]

        ranked = rank_restaurants(
            restaurants,
            sentiment,
            "Hoagie",
            1,
            True,
            "Monday",
            time(12, 0),
            time(16, 0),
        )

        self.assertEqual([row["name"] for row in ranked], ["Lunch Shop"])
        self.assertEqual(ranked[0]["Monday hours"], "2:00 PM–5:00 PM")


if __name__ == "__main__":
    unittest.main()
