import unittest

from src.food_tour.food_matching import extract_food_snippets, match_foods, normalize_text


class FoodMatchingTests(unittest.TestCase):
    def test_normalizes_case_and_punctuation(self) -> None:
        self.assertEqual(normalize_text("  Philly CHEESE-STEAK!! "), "philly cheese steak")

    def test_matches_each_supported_food(self) -> None:
        examples = {
            "Best CHEESESTEAK in town": "Philly Cheesesteak",
            "The roast pork sandwich was excellent": "Roast Pork Sandwich",
            "I ordered two hoagies": "Hoagie",
            "A warm soft pretzel": "Philadelphia Soft Pretzel",
            "Loved the tomato pie": "Tomato Pie",
            "Breakfast scrapple was crispy": "Scrapple",
            "Refreshing Italian ice": "Water Ice",
            "The mango gelati was refreshing": "Water Ice",
        }
        for text, expected in examples.items():
            with self.subTest(text=text):
                self.assertIn(expected, match_foods(text))

    def test_tolerates_misspellings(self) -> None:
        self.assertIn("Philly Cheesesteak", match_foods("The cheesteak was fantastic"))
        self.assertIn("Philadelphia Soft Pretzel", match_foods("Great soft pretzle"))
        self.assertIn("Water Ice", match_foods("Loved the watter ice"))

    def test_does_not_match_unrelated_food(self) -> None:
        self.assertEqual(match_foods("The pizza and salad were delicious"), [])

    def test_ignores_words_that_only_look_like_food(self) -> None:
        for text in (
            "The green tea gelatin dessert was lovely",
            "Our fries were gelatinous",
            "I had to scrape the sauce off",
            "We scrapped the plan and left",
        ):
            with self.subTest(text=text):
                self.assertEqual(match_foods(text), [])

    def test_ignores_comparisons(self) -> None:
        for text in (
            "Great if you want something fancier than a Philly cheesesteak",
            "Something other than a cheesesteak for once",
            "We had pizza instead of a hoagie",
        ):
            with self.subTest(text=text):
                self.assertEqual(match_foods(text), [])
        self.assertIn(
            "Philly Cheesesteak", match_foods("This cheesesteak is better than Pat's")
        )

    def test_roast_pork_means_the_sandwich(self) -> None:
        for text in (
            "I ordered the duck and roast pork noodle soup",
            "Try the fried dumplings and roast pork",
            "The roast pork banh mi was great",
            "The pulled pork sandwich was smoky",
        ):
            with self.subTest(text=text):
                self.assertNotIn("Roast Pork Sandwich", match_foods(text))
        for text in (
            "Roast pork with sharp provolone and broccoli rabe",
            "The roast pork sandwich at the Chinatown stall",
        ):
            with self.subTest(text=text):
                self.assertIn("Roast Pork Sandwich", match_foods(text))

    def test_soft_pretzel_excludes_buns_and_flavors(self) -> None:
        for text in (
            "The burger came on a pretzel bun",
            "Salted caramel pretzel was my favorite flavor",
            "Chocolate covered pretzels by the register",
            "The ice cream had butterscotch, caramel and pretzels",
        ):
            with self.subTest(text=text):
                self.assertNotIn("Philadelphia Soft Pretzel", match_foods(text))
        self.assertIn(
            "Philadelphia Soft Pretzel", match_foods("A warm pretzel with mustard")
        )
        self.assertIn(
            "Philadelphia Soft Pretzel",
            match_foods("Soft pretzel and an ice cream cone"),
        )

    def test_extracts_only_food_specific_sentence(self) -> None:
        snippets = extract_food_snippets(
            "The service was wonderful. The cheesesteak was dry and disappointing."
        )
        self.assertEqual(
            snippets["Philly Cheesesteak"],
            "The cheesesteak was dry and disappointing.",
        )


if __name__ == "__main__":
    unittest.main()
