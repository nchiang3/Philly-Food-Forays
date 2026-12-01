"""Build a compact, quote-free review highlights file for one signature food."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.food_tour.data_access import load_food_sentiment, load_restaurants
from src.food_tour.food_matching import FOOD_ALIASES
from src.food_tour.ranking import rank_restaurants
from src.food_tour.review_highlights import collect_food_reviews, summarize_food_reviews


PROCESSED_DATA = Path("data/processed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviews", type=Path, default=PROCESSED_DATA / "philadelphia_reviews.jsonl")
    parser.add_argument("--restaurants", type=Path, default=PROCESSED_DATA / "philadelphia_restaurants.csv")
    parser.add_argument("--sentiment", type=Path, default=PROCESSED_DATA / "food_sentiment.csv")
    parser.add_argument("--output", type=Path, default=PROCESSED_DATA / "review_highlights.json")
    parser.add_argument("--food", choices=FOOD_ALIASES, default="Philly Cheesesteak")
    parser.add_argument("--limit", type=int, default=15, help="Number of top-ranked restaurants to scan.")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be at least 1")

    with args.restaurants.open("rb") as file:
        restaurants = load_restaurants(file)
    with args.sentiment.open("rb") as file:
        sentiment = load_food_sentiment(file)
    ranked = rank_restaurants(restaurants, sentiment, args.food, minimum_mentions=1, open_only=True)
    business_ids = [row["business_id"] for row in ranked[:args.limit]]
    with args.reviews.open("rb") as file:
        reviews_by_id = collect_food_reviews(file, business_ids, args.food)

    highlights = {}
    for business_id in business_ids:
        reviews = reviews_by_id[business_id]
        if reviews:
            summary = summarize_food_reviews(reviews, args.food)
            highlights[business_id] = {
                field: summary[field] for field in ("review_count", "positive_share", "themes")
            }
    if not highlights:
        parser.error(f"No matching reviews found for {args.food}. Check the input datasets.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({args.food: highlights}, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {len(highlights)} {args.food} summaries to {args.output} "
        f"({args.output.stat().st_size:,} bytes)."
    )


if __name__ == "__main__":
    main()
