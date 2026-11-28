"""Distance filters that keep recommended food-tour stops close together."""

from __future__ import annotations

import math
from collections.abc import Callable, Hashable
from typing import Any


EARTH_RADIUS_MILES = 3958.8

TOP_RANKED_START = "Top-ranked restaurant"

# Well-known starting points, so users can anchor a tour without geocoding.
LANDMARKS: dict[str, tuple[float, float]] = {
    "City Hall": (39.9526, -75.1635),
    "Reading Terminal Market": (39.9533, -75.1590),
    "Independence Hall": (39.9489, -75.1500),
    "Italian Market (9th St)": (39.9381, -75.1579),
    "South Street (4th & South)": (39.9415, -75.1489),
    "30th Street Station": (39.9557, -75.1820),
    "Philadelphia Museum of Art": (39.9656, -75.1810),
    "Rittenhouse Square": (39.9496, -75.1718),
}

DISTANCE_COLUMN = "miles from start"


def haversine_miles(
    latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float
) -> float:
    """Return the straight-line (great-circle) distance in miles."""
    phi_a = math.radians(latitude_a)
    phi_b = math.radians(latitude_b)
    delta_phi = math.radians(latitude_b - latitude_a)
    delta_lambda = math.radians(longitude_b - longitude_a)
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi_a) * math.cos(phi_b) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(min(1.0, a)))


def _coordinates(row: dict[str, Any]) -> tuple[float, float]:
    return float(row["latitude"]), float(row["longitude"])


def _with_distance(
    row: dict[str, Any], start: tuple[float, float]
) -> dict[str, Any]:
    miles = haversine_miles(*start, *_coordinates(row))
    return {**row, DISTANCE_COLUMN: round(miles, 2)}


def filter_near_start(
    ranked: list[dict[str, Any]],
    max_miles: float,
    start: tuple[float, float] | None = None,
) -> list[dict[str, Any]]:
    """Keep ranked restaurants within ``max_miles`` of a starting point.

    When ``start`` is omitted, the top-ranked restaurant is the starting point,
    so the result is the best spots clustered around the best spot. Ranking
    order is preserved, and each row gains a ``miles from start`` column.
    """
    if not ranked:
        return []
    origin = start if start is not None else _coordinates(ranked[0])
    nearby = [_with_distance(row, origin) for row in ranked]
    return [row for row in nearby if row[DISTANCE_COLUMN] <= max_miles]


def mean_miles(row: dict[str, Any], points: list[tuple[float, float]]) -> float:
    """Return the average straight-line distance from ``row`` to ``points``."""
    if not points:
        return 0.0
    here = _coordinates(row)
    return sum(haversine_miles(*here, *point) for point in points) / len(points)


def closest_to(
    locations: list[dict[str, Any]], points: list[tuple[float, float]]
) -> dict[str, Any]:
    """Pick the location with the smallest average distance to ``points``.

    Ties, and the case with no reference points, go to the earliest
    (best-ranked) location.
    """
    return min(locations, key=lambda row: mean_miles(row, points))


def leading_points(
    ranked: list[dict[str, Any]],
    group_key: Callable[[dict[str, Any]], Hashable],
    exclude: Hashable,
    count: int,
) -> list[tuple[float, float]]:
    """Coordinates of the best-ranked row of the top ``count`` other groups."""
    seen: set[Hashable] = {exclude}
    points: list[tuple[float, float]] = []
    for row in ranked:
        if len(points) >= count:
            break
        key = group_key(row)
        if key in seen:
            continue
        seen.add(key)
        points.append(_coordinates(row))
    return points


# "Close to each other" tours try each of this many top restaurants (or
# chains) as the first stop and keep the best group.
ANCHOR_CANDIDATES = 10
SCORE_COLUMN = "recommendation score"


def group_value(
    chosen: list[dict[str, Any]], rank_of: dict[int, int]
) -> tuple[int, float, int]:
    """How good a candidate tour is: a higher combined recommendation score,
    then more stops, then better ranks (a smaller sum of positions).

    Adding a stop always raises the combined score, so a full tour usually
    wins, but a few strong stops can beat more weak ones. ``rank_of`` maps
    ``id(row)`` to the row's position in the ranking."""
    total = sum(float(row.get(SCORE_COLUMN) or 0.0) for row in chosen)
    return round(total, 6), len(chosen), -sum(rank_of[id(row)] for row in chosen)


def anchor_positions(
    ranked: list[dict[str, Any]],
    key_of: Callable[[dict[str, Any]], Hashable],
    count: int,
) -> list[int]:
    """Positions of the best-ranked row of the first ``count`` distinct keys."""
    seen: set[Hashable] = set()
    positions: list[int] = []
    for position, row in enumerate(ranked):
        if len(positions) >= count:
            break
        key = key_of(row)
        if key not in seen:
            seen.add(key)
            positions.append(position)
    return positions


def select_close_together(
    ranked: list[dict[str, Any]],
    max_miles: float,
    max_stops: int | None = None,
    group_key: Callable[[dict[str, Any]], Hashable] | None = None,
    reference_count: int = 10,
    anchor_count: int = ANCHOR_CANDIDATES,
) -> list[dict[str, Any]]:
    """Pick top spots that are all within ``max_miles`` of each other.

    Each of the top ``anchor_count`` restaurants (or groups) is tried as the
    first stop. From there, the rest are considered in ranking order, and a
    restaurant joins only if it is within ``max_miles`` of every stop already
    chosen, so the largest gap between any two stops never exceeds the
    limit. The tour kept has the highest combined recommendation score, then
    the most stops, then the best ranks; ties go to the better-ranked first
    stop. This keeps one highly ranked outlier far from everything
    else from pulling the whole tour to its neighborhood. Stops come back in
    ranking order, with distances from the best-ranked one.

    When ``group_key`` is given (for example, a chain name), each group
    contributes at most one stop, considered at the rank of its best location.
    Among that group's locations that fit, the one with the smallest average
    distance to the stops already chosen is used. For the first stop, the
    reference is the best location of each of the next ``reference_count``
    groups.
    """
    if not ranked:
        return []
    groups: dict[Hashable, list[dict[str, Any]]] = {}
    if group_key is not None:
        for row in ranked:
            groups.setdefault(group_key(row), []).append(row)
    key_of = group_key or id
    # A chain counts at the rank of its best location, whichever is shown.
    first_position: dict[Hashable, int] = {}
    for position, row in enumerate(ranked):
        first_position.setdefault(key_of(row), position)
    rank_of = {id(row): first_position[key_of(row)] for row in ranked}

    best: list[dict[str, Any]] = []
    best_value: tuple[int, float, int] | None = None
    for anchor in anchor_positions(ranked, key_of, max(1, anchor_count)):
        order = [ranked[anchor], *ranked[:anchor], *ranked[anchor + 1 :]]
        chosen = _grow(
            ranked, order, max_miles, max_stops, group_key, groups, reference_count
        )
        value = group_value(chosen, rank_of)
        if best_value is None or value > best_value:
            best, best_value = chosen, value
    if not best:
        return []
    best = sorted(best, key=lambda row: rank_of[id(row)])
    origin = _coordinates(best[0])
    return [_with_distance(row, origin) for row in best]


def _grow(
    ranked: list[dict[str, Any]],
    order: list[dict[str, Any]],
    max_miles: float,
    max_stops: int | None,
    group_key: Callable[[dict[str, Any]], Hashable] | None,
    groups: dict[Hashable, list[dict[str, Any]]],
    reference_count: int,
) -> list[dict[str, Any]]:
    """Greedy close-together tour that considers restaurants in ``order``."""
    chosen: list[dict[str, Any]] = []
    used: set[Hashable] = set()
    for row in order:
        if max_stops is not None and len(chosen) >= max_stops:
            break
        if group_key is None:
            candidates = [row]
        else:
            key = group_key(row)
            if key in used:
                continue
            used.add(key)
            candidates = groups[key]
        fitting = [
            candidate
            for candidate in candidates
            if all(
                haversine_miles(*_coordinates(candidate), *_coordinates(stop))
                <= max_miles
                for stop in chosen
            )
        ]
        if not fitting:
            continue
        if len(fitting) == 1:
            chosen.append(fitting[0])
            continue
        points = [_coordinates(stop) for stop in chosen] or leading_points(
            ranked, group_key, key, reference_count
        )
        chosen.append(closest_to(fitting, points))
    return chosen


def max_pairwise_miles(rows: list[dict[str, Any]]) -> float:
    """Return the largest straight-line distance between any two rows."""
    points = [_coordinates(row) for row in rows]
    return max(
        (
            haversine_miles(*points[i], *points[j])
            for i in range(len(points))
            for j in range(i + 1, len(points))
        ),
        default=0.0,
    )


def stop_shortfall_message(requested: int, found: int) -> str | None:
    """Explain when fewer stops fit the filters than the user asked for.

    Returns ``None`` when the tour has as many stops as requested.
    """
    if found >= requested:
        return None
    noun = "restaurant fits" if found == 1 else "restaurants fit"
    return (
        f"You asked for {requested} stops, but only {found} {noun} your "
        f"filters. Try a larger distance, fewer minimum reviews, or a wider "
        f"visit window."
    )
