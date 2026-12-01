"""Validation and streaming access for user-supplied project datasets."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from typing import Any, BinaryIO

from .food_matching import FOOD_ALIASES


RESTAURANT_REQUIRED_FIELDS = {
    "business_id",
    "name",
    "city",
    "state",
    "latitude",
    "longitude",
    "stars",
    "review_count",
    "is_open",
    "categories",
    "hours_json",
}

REVIEW_REQUIRED_FIELDS = {"review_id", "business_id", "stars", "text", "date"}

FOOD_SENTIMENT_REQUIRED_FIELDS = {
    "business_id",
    "food",
    "matched_reviews",
    "positive_reviews",
    "neutral_reviews",
    "negative_reviews",
    "positive_share",
    "average_review_stars",
}


class DatasetValidationError(ValueError):
    """Raised when an uploaded dataset does not match the expected schema."""


def _text_reader(binary_file: BinaryIO) -> io.TextIOWrapper:
    binary_file.seek(0)
    return io.TextIOWrapper(binary_file, encoding="utf-8", newline="")


def load_restaurants(binary_file: BinaryIO) -> list[dict[str, str]]:
    """Load and validate the compact restaurant CSV."""
    text_file = _text_reader(binary_file)
    try:
        reader = csv.DictReader(text_file)
        fields = set(reader.fieldnames or [])
        missing = RESTAURANT_REQUIRED_FIELDS - fields
        if missing:
            raise DatasetValidationError(
                "Restaurant CSV is missing columns: " + ", ".join(sorted(missing))
            )
        rows = list(reader)
    finally:
        text_file.detach()
        binary_file.seek(0)

    if not rows:
        raise DatasetValidationError("Restaurant CSV contains no data rows.")
    return rows


def load_food_sentiment(binary_file: BinaryIO) -> list[dict[str, str]]:
    """Load and validate restaurant-by-food sentiment summaries."""
    text_file = _text_reader(binary_file)
    try:
        reader = csv.DictReader(text_file)
        fields = set(reader.fieldnames or [])
        missing = FOOD_SENTIMENT_REQUIRED_FIELDS - fields
        if missing:
            raise DatasetValidationError(
                "Food sentiment CSV is missing columns: " + ", ".join(sorted(missing))
            )
        rows = list(reader)
    finally:
        text_file.detach()
        binary_file.seek(0)

    if not rows:
        raise DatasetValidationError("Food sentiment CSV contains no data rows.")
    return rows


def load_review_highlights(binary_file: BinaryIO) -> dict[str, dict[str, dict[str, Any]]]:
    """Load compact, quote-free summaries indexed by food and business ID."""
    binary_file.seek(0)
    try:
        highlights = json.load(binary_file)
    except json.JSONDecodeError as error:
        raise DatasetValidationError("Review highlights file is not valid JSON.") from error

    if not isinstance(highlights, dict) or not highlights:
        raise DatasetValidationError("Review highlights must contain at least one food.")
    for food, businesses in highlights.items():
        if food not in FOOD_ALIASES or not isinstance(businesses, dict) or not businesses:
            raise DatasetValidationError("Review highlights must map supported foods to restaurants.")
        for business_id, summary in businesses.items():
            if not business_id.strip() or not isinstance(summary, dict):
                raise DatasetValidationError("Invalid restaurant in review highlights.")
            count = summary.get("review_count")
            share = summary.get("positive_share")
            themes = summary.get("themes")
            if (
                type(count) is not int
                or count < 1
                or type(share) not in (int, float)
                or not 0 <= share <= 1
                or not isinstance(themes, list)
                or not all(
                    isinstance(theme, list)
                    and len(theme) == 2
                    and isinstance(theme[0], str)
                    and theme[0].isalnum()
                    and type(theme[1]) is int
                    and 1 <= theme[1] <= count
                    for theme in themes
                )
            ):
                raise DatasetValidationError(f"Invalid review highlights summary for {business_id}.")
            businesses[business_id] = {"review_count": count, "positive_share": share, "themes": themes}
    return highlights


def summarize_reviews(binary_file: BinaryIO) -> dict[str, Any]:
    """Validate a review JSONL stream without retaining review text in memory."""
    total = 0
    malformed = 0
    missing_fields = 0
    business_ids: set[str] = set()
    star_counts: Counter[str] = Counter()
    sample: list[dict[str, Any]] = []

    text_file = _text_reader(binary_file)
    try:
        for line in text_file:
            total += 1
            try:
                review = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                continue
            if not isinstance(review, dict) or not REVIEW_REQUIRED_FIELDS.issubset(review):
                missing_fields += 1
                continue

            business_ids.add(str(review["business_id"]))
            star_counts[str(review["stars"])] += 1
            if len(sample) < 5:
                sample.append(
                    {
                        "business_id": review["business_id"],
                        "stars": review["stars"],
                        "date": review["date"],
                        "text_preview": str(review["text"])[:160],
                    }
                )
    finally:
        text_file.detach()
        binary_file.seek(0)

    if total == 0:
        raise DatasetValidationError("Review JSONL contains no records.")
    if malformed or missing_fields:
        raise DatasetValidationError(
            f"Review JSONL failed validation: {malformed} malformed lines and "
            f"{missing_fields} records missing required fields."
        )

    return {
        "review_count": total,
        "business_count": len(business_ids),
        "star_counts": dict(sorted(star_counts.items())),
        "sample": sample,
    }
