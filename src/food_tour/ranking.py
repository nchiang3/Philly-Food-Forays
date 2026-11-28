"""Transparent restaurant ranking that rewards quality, credible volume, and
places known for the food."""

from __future__ import annotations

import math
from datetime import time
from typing import Any

from .hours import format_day_hours, format_weekly_hours, is_open_at, is_open_during


# Weights add up to 1. Sentiment leads, so a place people love beats one that
# is merely busy. Food volume rewards credible evidence with diminishing
# returns. Food specialty rewards places whose reviewers talk about this food,
# which keeps multi-vendor food halls (Reading Terminal Market) and big
# restaurants with an occasional mention from winning on total traffic alone.
SENTIMENT_WEIGHT = 0.55
FOOD_REVIEW_VOLUME_WEIGHT = 0.30
FOOD_SPECIALTY_WEIGHT = 0.15
PRIOR_STRENGTH = 20
# A restaurant gets full specialty credit once this share of all its reviews
# mentions the food. Specialists (water-ice stands, pretzel bakeries) sit far
# above it; food halls and sit-down restaurants mentioning it in passing sit
# well below it.
SPECIALTY_FULL_SHARE = 0.25
HOURS_JSON_COLUMN = "hours_json"
FOOD_REVIEW_SHARE_COLUMN = "share of reviews about the food"


def food_specialty(review_share: float) -> float:
    """Specialty credit from 0 to 1: the share of a restaurant's reviews that
    mention the food, as a fraction of :data:`SPECIALTY_FULL_SHARE`, capped at 1."""
    return min(1.0, max(0.0, review_share) / SPECIALTY_FULL_SHARE)


def rank_restaurants(
    restaurants: list[dict[str, str]],
    food_sentiment: list[dict[str, str]],
    selected_food: str,
    minimum_mentions: int,
    open_only: bool,
    visit_day: str | None = None,
    visit_start_time: time | None = None,
    visit_end_time: time | None = None,
) -> list[dict[str, Any]]:
    """Rank restaurants using Bayesian sentiment, logarithmic food review
    volume, and how much of each restaurant's reviews mention the food."""
    restaurant_by_id = {row["business_id"]: row for row in restaurants}
    candidates = [
        row
        for row in food_sentiment
        if row["food"] == selected_food
        and int(row["matched_reviews"]) >= minimum_mentions
        and row["business_id"] in restaurant_by_id
        and (
            not open_only
            or restaurant_by_id[row["business_id"]].get("is_open") == "1"
        )
        and (
            visit_day is None
            or visit_start_time is None
            or (
                is_open_during(
                    restaurant_by_id[row["business_id"]].get("hours_json"),
                    visit_day,
                    visit_start_time,
                    visit_end_time,
                )
                if visit_end_time is not None
                else is_open_at(
                    restaurant_by_id[row["business_id"]].get("hours_json"),
                    visit_day,
                    visit_start_time,
                )
            )
        )
    ]
    if not candidates:
        return []

    total_positive = sum(int(row["positive_reviews"]) for row in candidates)
    total_mentions = sum(int(row["matched_reviews"]) for row in candidates)
    prior_positive_share = total_positive / total_mentions
    max_mentions = max(int(row["matched_reviews"]) for row in candidates)

    ranked: list[dict[str, Any]] = []
    for sentiment in candidates:
        restaurant = restaurant_by_id[sentiment["business_id"]]
        mentions = int(sentiment["matched_reviews"])
        positive = int(sentiment["positive_reviews"])
        overall_reviews = int(restaurant["review_count"])
        # Yelp's total can lag the reviews in the file, so never go below n.
        review_share = mentions / max(overall_reviews, mentions)

        adjusted_sentiment = (
            positive + PRIOR_STRENGTH * prior_positive_share
        ) / (mentions + PRIOR_STRENGTH)
        food_volume = math.log1p(mentions) / math.log1p(max_mentions)
        specialty = food_specialty(review_share)
        score = 100 * (
            SENTIMENT_WEIGHT * adjusted_sentiment
            + FOOD_REVIEW_VOLUME_WEIGHT * food_volume
            + FOOD_SPECIALTY_WEIGHT * specialty
        )

        result = {
            # Hidden in the app; links a stop back to its reviews and details.
            "business_id": restaurant["business_id"],
            "name": restaurant["name"],
            "address": restaurant["address"],
            "opening hours": format_weekly_hours(restaurant.get("hours_json")),
            "recommendation score": round(score, 1),
            "Yelp stars": float(restaurant["stars"]),
            "overall Yelp reviews": overall_reviews,
            "matching food reviews": mentions,
            FOOD_REVIEW_SHARE_COLUMN: round(review_share, 4),
            "food positive sentiment": round(float(sentiment["positive_share"]), 4),
            "volume-adjusted sentiment": round(adjusted_sentiment, 4),
            "food review stars": float(sentiment["average_review_stars"]),
            "latitude": float(restaurant["latitude"]),
            "longitude": float(restaurant["longitude"]),
            # Raw Yelp hours, kept for visit-order planning; hidden in the app.
            HOURS_JSON_COLUMN: restaurant.get("hours_json"),
        }
        if visit_day is not None:
            result[f"{visit_day} hours"] = format_day_hours(
                restaurant.get("hours_json"), visit_day
            )
        ranked.append(result)

    ranked.sort(key=lambda row: row["recommendation score"], reverse=True)
    return ranked
