import io
import json
import unittest

from src.food_tour.chains import row_chain_key
from src.food_tour.export import build_tour_plan, plan_text
from src.food_tour.model_explained import breakdown_html, ranking_terms_html
from src.food_tour.food_matching import FOOD_ALIASES
from src.food_tour.multi_food import (
    FOOD_COLORS,
    MULTI_FOOD_COLOR,
    food_color,
    rgb,
    serves_several,
    stop_color,
    stop_foods,
    FOOD_COLUMN,
    OTHER_FOODS_COLUMN,
    coverage_message,
    edits_key,
    food_counts,
    food_mix,
    food_ranks,
    foods_label,
    interleave,
    rank_foods,
    select_close_together_by_food,
)
from src.food_tour.review_highlights import collect_reviews_by_food
from src.food_tour.stop_details import why_picked


def restaurant(business_id, latitude=39.95, longitude=-75.16, reviews=100):
    return {
        "business_id": business_id,
        "name": business_id.upper(),
        "address": f"{business_id} St",
        "is_open": "1",
        "stars": "4.0",
        "review_count": str(reviews),
        "latitude": str(latitude),
        "longitude": str(longitude),
        "hours_json": "",
    }


def sentiment(business_id, food, mentions, positive):
    return {
        "business_id": business_id,
        "food": food,
        "matched_reviews": str(mentions),
        "positive_reviews": str(positive),
        "positive_share": str(positive / mentions),
        "average_review_stars": "4.0",
    }


def stop(business_id, food, latitude=39.95, longitude=-75.16, name=None):
    return {
        "business_id": business_id,
        "name": name or business_id.upper(),
        "latitude": latitude,
        "longitude": longitude,
        FOOD_COLUMN: food,
    }


RESTAURANTS = [restaurant(name) for name in ("a", "b", "c", "d", "e")]
SENTIMENT = [
    sentiment("a", "Hoagie", 50, 45),
    sentiment("b", "Hoagie", 30, 20),
    sentiment("c", "Hoagie", 10, 6),
    sentiment("d", "Water Ice", 40, 38),
    sentiment("e", "Water Ice", 8, 4),
    # "b" also serves water ice, but is better ranked for hoagies.
    sentiment("b", "Water Ice", 5, 4),
]


class RankFoodsTests(unittest.TestCase):
    def test_each_food_ranked_on_its_own_and_tagged(self) -> None:
        ranked = rank_foods(RESTAURANTS, SENTIMENT, ["Hoagie", "Water Ice"], 1, True)
        self.assertEqual([row["business_id"] for row in ranked["Hoagie"]], ["a", "b", "c"])
        self.assertEqual([row["business_id"] for row in ranked["Water Ice"]], ["d", "e", "b"])
        self.assertTrue(all(row[FOOD_COLUMN] == "Hoagie" for row in ranked["Hoagie"]))
        hoagie_b = ranked["Hoagie"][1]
        self.assertEqual(hoagie_b[OTHER_FOODS_COLUMN], "Water Ice")
        self.assertEqual(ranked["Hoagie"][0][OTHER_FOODS_COLUMN], "")

    def test_interleave_takes_turns_and_lists_each_business_once(self) -> None:
        ranked = rank_foods(RESTAURANTS, SENTIMENT, ["Hoagie", "Water Ice"], 1, True)
        merged = interleave(ranked)
        self.assertEqual(
            [(row["business_id"], row[FOOD_COLUMN]) for row in merged],
            [("a", "Hoagie"), ("d", "Water Ice"), ("b", "Hoagie"),
             ("e", "Water Ice"), ("c", "Hoagie")],
        )
        self.assertEqual(food_ranks(merged), {"a": 1, "d": 1, "b": 2, "e": 2, "c": 3})
        self.assertEqual(food_counts(merged), {"Hoagie": 3, "Water Ice": 2})
        self.assertEqual(food_mix(merged[:3], ["Hoagie", "Water Ice"]), "2 Hoagie · 1 Water Ice")

    def test_one_food_matches_its_plain_ranking(self) -> None:
        ranked = rank_foods(RESTAURANTS, SENTIMENT, ["Hoagie"], 1, True)
        self.assertEqual(
            [row["business_id"] for row in interleave(ranked)], ["a", "b", "c"]
        )

    def test_labels(self) -> None:
        self.assertEqual(foods_label(["Hoagie"]), "Hoagie")
        self.assertEqual(foods_label(["Hoagie", "Scrapple"]), "Hoagie and Scrapple")
        self.assertEqual(
            foods_label(["Hoagie", "Scrapple", "Water Ice"]),
            "Hoagie, Scrapple and Water Ice",
        )
        self.assertNotEqual(edits_key(["Hoagie"]), edits_key(["Hoagie", "Scrapple"]))


class CloseTogetherByFoodTests(unittest.TestCase):
    def test_takes_turns_and_skips_far_spots(self) -> None:
        by_food = {
            "Hoagie": [
                stop("h1", "Hoagie", 39.9533, -75.1590),
                stop("h2", "Hoagie", 39.9526, -75.1635),
                stop("h3", "Hoagie", 39.9555, -75.1556),
            ],
            "Water Ice": [
                stop("far", "Water Ice", 40.0800, -75.0300),
                stop("w1", "Water Ice", 39.9500, -75.1440),
            ],
        }
        tour = select_close_together_by_food(by_food, 1.5, 4)
        self.assertEqual([row["business_id"] for row in tour], ["h1", "w1", "h2", "h3"])
        self.assertEqual(tour[0]["miles from start"], 0.0)

    def test_outlier_at_the_top_does_not_anchor_the_tour(self) -> None:
        def scored(business_id, food, score, latitude, longitude):
            return {**stop(business_id, food, latitude, longitude), "recommendation score": score}

        by_food = {
            "Tomato Pie": [
                scored("manayunk", "Tomato Pie", 90, 40.0260, -75.2240),
                scored("pie2", "Tomato Pie", 85, 39.9380, -75.1580),
            ],
            "Water Ice": [
                scored("ice1", "Water Ice", 80, 39.9390, -75.1570),
                scored("ice2", "Water Ice", 75, 39.9370, -75.1590),
            ],
        }
        tour = select_close_together_by_food(by_food, 1.0, 3)
        # Ties go to the better-ranked first stop in the turn-taking list.
        self.assertEqual(
            [row["business_id"] for row in tour], ["ice1", "pie2", "ice2"]
        )
        # Covering every food comes first.
        self.assertEqual({row[FOOD_COLUMN] for row in tour}, {"Tomato Pie", "Water Ice"})

    def test_restaurant_used_once_across_foods(self) -> None:
        by_food = {
            "Hoagie": [stop("both", "Hoagie"), stop("h2", "Hoagie")],
            "Water Ice": [stop("both", "Water Ice"), stop("w2", "Water Ice")],
        }
        tour = select_close_together_by_food(by_food, 1.0, 4)
        self.assertEqual([row["business_id"] for row in tour], ["both", "w2", "h2"])

    def test_one_location_per_chain(self) -> None:
        by_food = {
            "Hoagie": [
                stop("wawa1", "Hoagie", name="Wawa"),
                stop("wawa2", "Hoagie", 39.951, -75.16, name="Wawa"),
            ],
            "Philadelphia Soft Pretzel": [
                stop("wawa3", "Philadelphia Soft Pretzel", name="WAWA"),
                stop("p1", "Philadelphia Soft Pretzel"),
            ],
        }
        tour = select_close_together_by_food(by_food, 1.0, 4, group_key=row_chain_key)
        self.assertEqual([row["business_id"] for row in tour], ["wawa1", "p1"])


class CoverageTests(unittest.TestCase):
    def test_single_food_has_no_message(self) -> None:
        self.assertIsNone(coverage_message(["Hoagie"], {"Hoagie": []}, []))

    def test_reports_missing_and_left_off_foods(self) -> None:
        message = coverage_message(
            ["Hoagie", "Scrapple", "Water Ice"],
            {"Hoagie": [stop("a", "Hoagie")], "Scrapple": [], "Water Ice": [stop("w", "Water Ice")]},
            [stop("a", "Hoagie")],
        )
        self.assertIn("Scrapple has no restaurants", message)
        self.assertIn("Water Ice isn't on your tour", message)

    def test_full_coverage_has_no_message(self) -> None:
        tour = [stop("a", "Hoagie"), stop("w", "Water Ice")]
        self.assertIsNone(
            coverage_message(["Hoagie", "Water Ice"], {"Hoagie": tour[:1], "Water Ice": tour[1:]}, tour)
        )


def scored(business_id, food, mentions, share, also=""):
    return {
        **stop(business_id, food),
        "recommendation score": 60.0,
        "matching food reviews": mentions,
        "food positive sentiment": share,
        OTHER_FOODS_COLUMN: also,
        "address": "1 Main St",
        "hours_json": "",
    }


class WhyPickedMultiFoodTests(unittest.TestCase):
    def test_uses_the_stops_own_food_and_count(self) -> None:
        hoagie = scored("a", "Hoagie", 50, 0.9, also="Water Ice")
        water = scored("d", "Water Ice", 90, 0.8)
        reasons = why_picked(hoagie, 1, {"Hoagie": 3, "Water Ice": 2}, "Hoagie and Water Ice", [hoagie, water])
        self.assertIn("Ranked #1 of 3 Hoagie spots", reasons[0])
        # Compared only with other hoagie stops, of which there are none.
        self.assertNotIn("the most", reasons[1])
        self.assertIn("also matches your other pick: Water Ice", reasons[2])

    def test_compares_with_same_food_stops(self) -> None:
        first = scored("a", "Hoagie", 50, 0.9)
        second = scored("b", "Hoagie", 20, 0.7)
        water = scored("d", "Water Ice", 90, 0.95)
        reasons = why_picked(first, 1, {"Hoagie": 3}, "x", [first, second, water])
        self.assertIn("the most of any stop for it on this tour", reasons[1])


class ExportMultiFoodTests(unittest.TestCase):
    def test_plan_names_foods_and_each_stops_food(self) -> None:
        rows = [scored("a", "Hoagie", 50, 0.9), scored("d", "Water Ice", 40, 0.9)]
        plan = build_tour_plan(
            rows, [], {"a": 1, "d": 1}, {"Hoagie": 3, "Water Ice": 2},
            "Hoagie and Water Ice", {}, None,
        )
        self.assertEqual(plan.title, "Philly food tour: Hoagie and Water Ice")
        self.assertIn("Foods on this tour: Hoagie and Water Ice.", plan.summary)
        self.assertEqual([stop.food for stop in plan.stops], ["Hoagie", "Water Ice"])
        self.assertIn("Food: Water Ice.", plan_text(plan))

    def test_stop_serving_several_foods_says_so(self) -> None:
        rows = [
            scored("a", "Hoagie", 50, 0.9, also="Water Ice"),
            scored("d", "Water Ice", 40, 0.9),
        ]
        plan = build_tour_plan(
            rows, [], {"a": 1, "d": 1}, {"Hoagie": 3, "Water Ice": 2},
            "Hoagie and Water Ice", {}, None,
        )
        self.assertIn(
            "Foods: Hoagie and Water Ice (serves 2 of your foods).", plan_text(plan)
        )

    def test_single_food_plan_is_unchanged(self) -> None:
        rows = [scored("a", "Hoagie", 50, 0.9)]
        plan = build_tour_plan(rows, [], {"a": 1}, 3, "Hoagie", {}, None)
        self.assertEqual(plan.title, "Philly Hoagie tour")
        self.assertIsNone(plan.stops[0].food)
        self.assertNotIn("Food:", plan_text(plan))


class ModelExplainedMultiFoodTests(unittest.TestCase):
    def test_priors_per_food(self) -> None:
        html = ranking_terms_html({"Hoagie": 0.8, "Water Ice": 0.9}, "Hoagie and Water Ice")
        self.assertIn("80% for Hoagie", html)
        self.assertIn("90% for Water Ice", html)

    def test_breakdown_tags_food(self) -> None:
        parts = {"sentiment": 30.0, "food-volume": 20.0, "specialty": 5.0}
        items = [
            {"name": "A", "score": 55.0, "parts": parts, "food": "Hoagie"},
            {"name": "D", "score": 55.0, "parts": parts, "food": "Water Ice"},
        ]
        self.assertIn('style="background: #B0346A">Water Ice<', breakdown_html(items, "x"))
        self.assertNotIn("mx-bar-food", breakdown_html(items[:1], "x"))


class ReviewsByFoodTests(unittest.TestCase):
    def test_one_pass_splits_reviews_by_food(self) -> None:
        lines = [
            {"business_id": "a", "stars": 5, "date": "2020-01-01",
             "text": "The hoagie was huge. Water ice was sweet."},
            {"business_id": "d", "stars": 4, "date": "2020-01-02",
             "text": "Great water ice."},
        ]
        data = io.BytesIO("\n".join(json.dumps(line) for line in lines).encode())
        found = collect_reviews_by_food(data, {"Hoagie": ["a"], "Water Ice": ["a", "d"]})
        self.assertEqual(found["Hoagie"]["a"][0]["snippet"], "The hoagie was huge.")
        self.assertEqual(found["Water Ice"]["a"][0]["snippet"], "Water ice was sweet.")
        self.assertEqual(len(found["Water Ice"]["d"]), 1)


class StopColorTests(unittest.TestCase):
    def test_every_food_has_its_own_readable_color(self) -> None:
        self.assertEqual(set(FOOD_COLORS), set(FOOD_ALIASES))
        colors = list(FOOD_COLORS.values()) + [MULTI_FOOD_COLOR]
        self.assertEqual(len(set(colors)), len(colors))

        def luminance(hex_color):
            channels = [value / 255 for value in rgb(hex_color)]
            linear = [
                c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
                for c in channels
            ]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        for color in colors:
            # White text on the color meets WCAG AA (4.5:1).
            self.assertGreaterEqual(1.05 / (luminance(color) + 0.05), 4.5, color)

    def test_example_colors(self) -> None:
        self.assertEqual(rgb(food_color("Philly Cheesesteak")), [44, 98, 155])
        self.assertEqual(food_color("Tomato Pie"), "#6B3FA0")

    def test_stop_serving_several_foods_gets_the_shared_color(self) -> None:
        single = {**stop("a", "Hoagie"), OTHER_FOODS_COLUMN: ""}
        several = {**stop("b", "Hoagie"), OTHER_FOODS_COLUMN: "Tomato Pie, Water Ice"}
        self.assertEqual(stop_foods(single), ["Hoagie"])
        self.assertFalse(serves_several(single))
        self.assertEqual(stop_color(single), FOOD_COLORS["Hoagie"])
        self.assertEqual(stop_foods(several), ["Hoagie", "Tomato Pie", "Water Ice"])
        self.assertTrue(serves_several(several))
        self.assertEqual(stop_color(several), MULTI_FOOD_COLOR)


if __name__ == "__main__":
    unittest.main()
