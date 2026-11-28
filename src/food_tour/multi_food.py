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

from .distance import (
    ANCHOR_CANDIDATES,
    _coordinates,
    _with_distance,
    anchor_positions,
    closest_to,
    group_value,
    haversine_miles,
)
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
    anchor_count: int = ANCHOR_CANDIDATES,
) -> list[dict[str, Any]]:
    """Close-together tour that takes turns between foods.

    On each food's turn, its best-ranked restaurant within ``max_miles`` of
    every stop already chosen joins the tour. A restaurant (or, with
    ``group_key``, a chain) is used at most once across all foods. Among a
    chain's locations that fit, the one closest on average to the chosen
    stops is used. A food with nothing left that fits drops out, and the
    other foods keep taking turns until ``max_stops`` is reached.

    The first stop is tried as each of the top ``anchor_count`` restaurants
    of the combined, turn-taking list (see :func:`interleave`), with the
    turns starting at the next food. The tour kept covers the most foods,
    then has the highest combined recommendation score, then the most
    stops; ties go to the better-ranked first stop.
    """
    key_of = group_key or (lambda row: row["business_id"])
    lists = [rows for rows in ranked_by_food.values() if rows]
    if not lists:
        return []
    merged = interleave({str(index): rows for index, rows in enumerate(lists)})
    rank_of = {id(row): position for position, row in enumerate(merged)}
    list_of = {id(row): index for index, rows in enumerate(lists) for row in rows}

    best: list[dict[str, Any]] = []
    best_value: tuple | None = None
    for anchor in anchor_positions(merged, key_of, max(1, anchor_count)):
        seed = merged[anchor]
        chosen = _grow_by_food(
            lists, max_miles, max_stops, key_of, list_of[id(seed)], seed
        )
        foods = len({list_of[id(row)] for row in chosen})
        # A chain's other location can sit outside the merged list, where
        # rows already taken for an earlier food are skipped; it ranks last.
        ranks = {id(row): rank_of.get(id(row), len(merged)) for row in chosen}
        value = (foods, *group_value(chosen, ranks))
        if best_value is None or value > best_value:
            best, best_value = chosen, value
    if not best:
        return []
    origin = _coordinates(best[0])
    return [_with_distance(row, origin) for row in best]


def _grow_by_food(
    lists: list[list[dict[str, Any]]],
    max_miles: float,
    max_stops: int,
    key_of: Callable[[dict[str, Any]], Hashable],
    seed_list: int,
    seed: dict[str, Any],
) -> list[dict[str, Any]]:
    """Foods take turns adding their best fitting restaurant, after ``seed``
    (a row of ``lists[seed_list]``) as the first stop."""
    chosen: list[dict[str, Any]] = [seed]
    used: set[Hashable] = {key_of(seed), seed["business_id"]}
    # The turns start with the food after the seed's.
    lists = lists[seed_list + 1 :] + lists[: seed_list + 1]
    cursors = [0] * len(lists)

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
    return chosen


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


# One fixed color per food, so a food keeps its color whatever else is
# picked. All are dark enough for white text (at least 4.5:1 contrast).
FOOD_COLORS: dict[str, str] = {
    "Philly Cheesesteak": "#2C629B",  # blue
    "Roast Pork Sandwich": "#B04A17",  # rust
    "Hoagie": "#2E7D46",  # green
    "Philadelphia Soft Pretzel": "#7A6400",  # mustard
    "Tomato Pie": "#6B3FA0",  # purple
    "Scrapple": "#0F6F78",  # teal
    "Water Ice": "#B0346A",  # raspberry
}
OTHER_FOOD_COLOR = "#5A5A5A"
# Stops that serve more than one of the chosen foods.
MULTI_FOOD_COLOR = "#3A3335"  # charcoal
MULTI_FOOD_RING = "#E0A526"  # gold outline on map markers and badges


def stop_foods(row: dict[str, Any]) -> list[str]:
    """The chosen foods this stop serves: its own food, then any others."""
    foods = [row[FOOD_COLUMN]] if row.get(FOOD_COLUMN) else []
    also = str(row.get(OTHER_FOODS_COLUMN) or "")
    foods += [food.strip() for food in also.split(",") if food.strip()]
    return foods


def serves_several(row: dict[str, Any]) -> bool:
    return len(stop_foods(row)) > 1


def food_color(food: str) -> str:
    return FOOD_COLORS.get(food, OTHER_FOOD_COLOR)


def stop_color(row: dict[str, Any]) -> str:
    """Hex color for a stop: its food's color, or charcoal if it serves several."""
    if serves_several(row):
        return MULTI_FOOD_COLOR
    return food_color(row.get(FOOD_COLUMN, ""))


def rgb(hex_color: str) -> list[int]:
    """``"#2C629B"`` -> ``[44, 98, 155]`` for map layers."""
    value = hex_color.lstrip("#")
    return [int(value[index : index + 2], 16) for index in (0, 2, 4)]
