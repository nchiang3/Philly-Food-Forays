import unittest

from src.food_tour.model_explained import (
    BIBTEX,
    DECISIONS,
    breakdown_html,
    compact_count,
    data_source_html,
    decisions_html,
    glance_html,
    prior_positive_share,
    ranking_intro_html,
    ranking_terms_html,
    score_components,
    score_explainer,
)
from src.food_tour.ranking import rank_restaurants


def restaurant(business_id: str, name: str, review_count: int) -> dict[str, str]:
    return {
        "business_id": business_id,
        "name": name,
        "address": "1 Market St",
        "is_open": "1",
        "stars": "4.0",
        "review_count": str(review_count),
        "latitude": "39.95",
        "longitude": "-75.16",
        "hours_json": "",
    }


def sentiment(business_id: str, matched: int, positive: int) -> dict[str, str]:
    return {
        "business_id": business_id,
        "food": "Hoagie",
        "matched_reviews": str(matched),
        "positive_reviews": str(positive),
        "positive_share": str(positive / matched),
        "average_review_stars": "4.0",
    }


RANKED = rank_restaurants(
    [
        restaurant("a", "Big & Busy", 2000),
        restaurant("b", "Small <Shop>", 40),
        restaurant("c", "Middle", 300),
    ],
    [sentiment("a", 200, 150), sentiment("b", 3, 3), sentiment("c", 40, 30)],
    "Hoagie",
    1,
    open_only=True,
)


class ScoreComponentTests(unittest.TestCase):
    def test_parts_add_up_to_the_score(self) -> None:
        for item in score_components(RANKED):
            self.assertAlmostEqual(sum(item["parts"].values()), item["score"], delta=0.06)

    def test_largest_pool_member_gets_full_volume_points(self) -> None:
        top = next(item for item in score_components(RANKED) if item["business_id"] == "a")
        self.assertAlmostEqual(top["parts"]["food-volume"], 30.0)

    def test_specialty_points_follow_the_share_of_reviews(self) -> None:
        parts = {item["business_id"]: item["parts"] for item in score_components(RANKED)}
        # 200 of 2,000 reviews is 10%, which is 40% of full credit (25%).
        self.assertAlmostEqual(parts["a"]["specialty"], 15.0 * 0.4)
        # 3 of 40 reviews is 7.5%; 40 of 300 is about 13%.
        self.assertAlmostEqual(parts["b"]["specialty"], 15.0 * 0.3)
        self.assertAlmostEqual(parts["c"]["specialty"], 15.0 * (40 / 300) / 0.25, places=2)

    def test_prior_is_the_pooled_positive_share(self) -> None:
        self.assertAlmostEqual(prior_positive_share(RANKED), 183 / 243, places=3)

    def test_empty_inputs(self) -> None:
        self.assertEqual(score_components([]), [])
        self.assertIsNone(prior_positive_share([]))
        self.assertEqual(breakdown_html([], "Hoagie"), "")


class ContentTests(unittest.TestCase):
    def test_data_source_names_dataset_and_snapshot_date(self) -> None:
        html = data_source_html()
        self.assertIn("Yelp Open Dataset", html)
        self.assertIn("January 19, 2022", html)
        self.assertIn("2022-01-19", BIBTEX)

    def test_weights_come_from_the_ranking_module(self) -> None:
        html = ranking_intro_html()
        for label in ("55% Shrunk food sentiment", "30% Food review volume", "15% Food specialty"):
            self.assertIn(label, html)
        self.assertIn("<i>k</i> = 20", ranking_terms_html(0.8, "Hoagie"))
        self.assertIn("about 80%", ranking_terms_html(0.8, "Hoagie"))

    def test_names_are_escaped(self) -> None:
        html = breakdown_html(score_components(RANKED), "Hoagie")
        self.assertIn("Small &lt;Shop&gt;", html)
        self.assertNotIn("<Shop>", html)

    def test_glance_and_decisions_render(self) -> None:
        tiles = glance_html(6159, 5994, 59832)
        self.assertIn(">6.2K<", tiles)
        self.assertIn(">6,159<", tiles)
        self.assertIn(">2022<", tiles)
        self.assertIn("January 19, 2022", tiles)
        self.assertEqual(compact_count(708_284), "708K")
        self.assertEqual(compact_count(56_488), "56K")
        self.assertEqual(compact_count(1_000), "1K")
        self.assertEqual(compact_count(950), "950")
        html = decisions_html()
        self.assertEqual(html.count('class="mx-decision"'), len(DECISIONS))
        self.assertIn("without an API", html)


if __name__ == "__main__":
    unittest.main()


class ScoreExplainerTest(unittest.TestCase):
    def test_names_food_and_filters(self) -> None:
        text = score_explainer(
            ["Cheesesteak"], 5, True, ("Saturday", "12:00 PM", "5:00 PM"), True
        )
        self.assertIn("out of 100", text)
        self.assertIn("other Cheesesteak spots", text)
        self.assertIn("at least 5 reviews that mention Cheesesteak", text)
        self.assertIn("are marked open on Yelp", text)
        self.assertIn("are open Saturday from 12:00 PM to 5:00 PM", text)
        self.assertIn("(55%", text)
        self.assertIn("(30%)", text)
        self.assertIn("(15%)", text)
        self.assertIn("doesn't change the scores", text)

    def test_leaves_out_unused_filters(self) -> None:
        text = score_explainer(["Hoagie", "Water Ice"], 1, False)
        self.assertIn("For Hoagie and Water Ice", text)
        self.assertIn("places for the same food", text)
        self.assertIn("at least 1 review that mentions that food.", text)
        self.assertNotIn("marked open", text)
        self.assertNotIn("Walking distance", text)

    def test_empty_without_foods(self) -> None:
        self.assertEqual(score_explainer([], 5, True), "")
