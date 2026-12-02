"""Build a compact, quote-free review highlights file for signature foods."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.food_tour.data_access import load_food_sentiment, load_restaurants
from src.food_tour.food_matching import FOOD_ALIASES
from src.food_tour.ranking import rank_restaurants
from src.food_tour.review_highlights import collect_reviews_by_food, summarize_food_reviews


PROCESSED_DATA = Path("data/processed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviews", type=Path, default=PROCESSED_DATA / "philadelphia_reviews.jsonl")
    parser.add_argument("--restaurants", type=Path, default=PROCESSED_DATA / "philadelphia_restaurants.csv")
    parser.add_argument("--sentiment", type=Path, default=PROCESSED_DATA / "food_sentiment.csv")
    parser.add_argument("--output", type=Path, default=PROCESSED_DATA / "review_highlights.json")
    parser.add_argument("--food", choices=FOOD_ALIASES, help="Build for one food. Defaults to all foods.")
    parser.add_argument("--limit", type=int, default=50, help="Number of top-ranked restaurants per food.")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be at least 1")

    with args.restaurants.open("rb") as file:
        restaurants = load_restaurants(file)
    with args.sentiment.open("rb") as file:
        sentiment = load_food_sentiment(file)
    foods = [args.food] if args.food else FOOD_ALIASES
    business_ids_by_food = {}
    for food in foods:
        ranked = rank_restaurants(restaurants, sentiment, food, minimum_mentions=1, open_only=True)
        business_ids_by_food[food] = [row["business_id"] for row in ranked[:args.limit]]
    with args.reviews.open("rb") as file:
        reviews_by_food = collect_reviews_by_food(file, business_ids_by_food)

    highlights = {}
    for food, business_ids in business_ids_by_food.items():
        summaries = {}
        for business_id in business_ids:
            reviews = reviews_by_food[food][business_id]
            if not reviews:
                continue
            summary = summarize_food_reviews(reviews, food, praise_count=0, critique_count=0)
            summaries[business_id] = {
                field: summary[field] for field in ("review_count", "positive_share", "themes")
            }
        if summaries:
            highlights[food] = summaries
        else:
            print(f"No matching reviews found for {food}.")
    if not highlights:
        parser.error("No matching reviews found. Check the input datasets.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(highlights, indent=2) + "\n", encoding="utf-8")
    total = sum(len(summaries) for summaries in highlights.values())
    print(
        f"Wrote {total} summaries across {len(highlights)} foods to {args.output} "
        f"({args.output.stat().st_size:,} bytes)."
    )


if __name__ == "__main__":
    main()
