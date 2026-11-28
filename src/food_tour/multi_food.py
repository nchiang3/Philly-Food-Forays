"""Tours that mix several Philadelphia foods, such as cheesesteaks and water ice.

Each food is ranked on its own, because a recommendation score compares a
restaurant with the other places serving the same food. The tour then takes
turns between the foods, best-ranked first, so every chosen food gets stops.
A restaurant that matches more than one chosen food appears once, for the
food it ranks best for, and remembers the others.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
from datetime import time
from typing import Any

from .distance import _coordinates, _with_distance, closest_to, haversine_miles
from .ranking import rank_restaurants


FOOD_COLUMN = "food"
OTHER_FOODS_COLUMN = "also matches"


def foods_label(foods: list[str]) -> str:
    """"Hoagie", "Hoagie and Scrapple", or "Hoagie, Scrapple and Water Ice"."""
    if len(foods) <= 1:
        return "".join(foods)
    return ", ".join(foods[:-1]) + f" and {foods[-1]}"


def edits_key(foods: list[str]) -> str:
    """Identity of a food search, so tour edits reset when the foods change."""
    return " + ".join(foods)


def rank_foods(
    restaurants: list[dict[str, str]],
    food_sentiment: list[dict[str, str]],
    foods: list[str],
    minimum_mentions: int,
    open_only: bool,
    visit_day: str | None = None,
    visit_start_time: time | None = None,
    visit_end_time: time | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Rank each food separately; every row is tagged with its food.

    A row also lists, under ``also matches``, the other chosen foods the
    same restaurant ranks for with these filters.
    """
    ranked_by_food = {
        food: rank_restaurants(
            restaurants,
            food_sentiment,
            food,
            minimum_mentions,
            open_only,
            visit_day,
            visit_start_time,
            visit_end_time,
        )
        for food in foods
    }
    foods_by_id: dict[str, list[str]] = {}
    for food, rows in ranked_by_food.items():
        for row in rows:
            foods_by_id.setdefault(row["business_id"], []).append(food)
    return {
        food: [
            {
                **row,
                FOOD_COLUMN: food,
                OTHER_FOODS_COLUMN: ", ".join(
                    other for other in foods_by_id[row["business_id"]] if other != food
                ),
            }
            for row in rows
        ]
        for food, rows in ranked_by_food.items()
    }


def interleave(ranked_by_food: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Take turns between foods: #1 of each, then #2 of each, and so on.

    A restaurant already taken for an earlier food is skipped, so each
    business appears once. With one food this is just that food's ranking.
    """
    lists = list(ranked_by_food.values())
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index in range(max((len(rows) for rows in lists), default=0)):
        for rows in lists:
            if index < len(rows) and rows[index]["business_id"] not in seen:
                seen.add(rows[index]["business_id"])
                merged.append(rows[index])
    return merged


def split_by_food(rows: list[dict[str, Any]], foods: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Group rows by their food, keeping their order, in the order of ``foods``."""
    grouped: dict[str, list[dict[str, Any]]] = {food: [] for food in foods}
    for row in rows:
        grouped.setdefault(row.get(FOOD_COLUMN, ""), []).append(row)
    return grouped


def food_ranks(pool: list[dict[str, Any]]) -> dict[str, int]:
    """Each restaurant's rank (1 = best) among pool rows for the same food."""
    counts: dict[str, int] = {}
    ranks: dict[str, int] = {}
    for row in pool:
        food = row.get(FOOD_COLUMN, "")
        counts[food] = counts.get(food, 0) + 1
        ranks[row["business_id"]] = counts[food]
    return ranks


def food_counts(pool: list[dict[str, Any]]) -> dict[str, int]:
    """How many pool rows there are for each food."""
    counts: dict[str, int] = {}
    for row in pool:
        food = row.get(FOOD_COLUMN, "")
        counts[food] = counts.get(food, 0) + 1
    return counts


def select_close_together_by_food(
    ranked_by_food: dict[str, list[dict[str, Any]]],
    max_miles: float,
    max_stops: int,
    group_key: Callable[[dict[str, Any]], Hashable] | None = None,
) -> list[dict[str, Any]]:
    """Close-together tour that takes turns between foods.

    On each food's turn, its best-ranked restaurant within ``max_miles`` of
    every stop already chosen joins the tour. A restaurant (or, with
    ``group_key``, a chain) is used at most once across all foods. Among a
    chain's locations that fit, the one closest on average to the chosen
    stops is used. A food with nothing left that fits drops out, and the
    other foods keep taking turns until ``max_stops`` is reached.
    """
    key_of = group_key or (lambda row: row["business_id"])
    lists = [rows for rows in ranked_by_food.values() if rows]
    cursors = [0] * len(lists)
    chosen: list[dict[str, Any]] = []
    used: set[Hashable] = set()

    def fits(row: dict[str, Any]) -> bool:
        return all(
            haversine_miles(*_coordinates(row), *_coordinates(stop)) <= max_miles
            for stop in chosen
        )

    active = True
    while active and len(chosen) < max_stops:
        active = False
        for index, rows in enumerate(lists):
            if len(chosen) >= max_stops:
                break
            # Rows that don't fit now never will (the tour only grows), and
            # used keys stay used, so the cursor only moves forward.
            while cursors[index] < len(rows):
                row = rows[cursors[index]]
                cursors[index] += 1
                key = key_of(row)
                if key in used or row["business_id"] in used or not fits(row):
                    continue
                locations = [
                    other
                    for other in rows[cursors[index] - 1 :]
                    if key_of(other) == key and fits(other)
                ]
                pick = (
                    closest_to(locations, [_coordinates(stop) for stop in chosen])
                    if chosen and len(locations) > 1
                    else row
                )
                used.add(key)
                used.add(pick["business_id"])
                chosen.append(pick)
                active = True
                break
    if not chosen:
        return []
    origin = _coordinates(chosen[0])
    return [_with_distance(row, origin) for row in chosen]


def coverage_message(
    foods: list[str],
    ranked_by_food: dict[str, list[dict[str, Any]]],
    tour: list[dict[str, Any]],
) -> str | None:
    """Explain when a chosen food has no matches, or no stop on the tour."""
    if len(foods) < 2:
        return None
    no_matches = [food for food in foods if not ranked_by_food.get(food)]
    on_tour = {row.get(FOOD_COLUMN) for row in tour}
    left_off = [food for food in foods if food not in on_tour and food not in no_matches]
    parts = []
    if no_matches:
        verb = "has" if len(no_matches) == 1 else "have"
        parts.append(f"{foods_label(no_matches)} {verb} no restaurants that match your filters.")
    if left_off:
        verb = "isn't" if len(left_off) == 1 else "aren't"
        parts.append(
            f"{foods_label(left_off)} {verb} on your tour yet. Add more stops, "
            "a larger distance, or add a matching restaurant yourself."
        )
    return " ".join(parts) or None


def food_mix(rows: list[dict[str, Any]], foods: list[str]) -> str:
    """Short count of stops per food, such as "2 Hoagie · 1 Water Ice"."""
    counts = food_counts(rows)
    return " · ".join(f"{counts[food]} {food}" for food in foods if counts.get(food))
