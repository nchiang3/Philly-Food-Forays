"""Order tour stops by opening hours within the selected visit window.

A visit is the time spent at a stop plus the walk to the next one. Walks come
from the street walking route when the app has one, and otherwise from the
straight-line distance with a typical city detour.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time
from typing import Any

from .distance import haversine_miles
from .hours import format_clock, open_intervals
from .route import LEG_COLUMN, WALK_MINUTES_COLUMN


VISIT_ORDER_COLUMN = "visit order"
ARRIVAL_COLUMN = "arrive around"
NOT_IN_WINDOW = "Doesn't fit window"

# Time spent at each stop (eating, ordering, a short rest). Walking between
# stops is added on top of it.
DEFAULT_MINUTES_PER_STOP = 30

# Typical city walking pace (3 mph).
WALK_MINUTES_PER_MILE = 20
# Street walks are usually 20-40% longer than the straight line, so a
# straight-line leg is stretched by this much when no street route is known.
STRAIGHT_LINE_DETOUR = 1.3

Point = tuple[float, float]
Stop = dict[str, Any]
# Minutes to walk to ``stop`` from ``previous`` (None: from the start point,
# or nothing at all when the tour has no start point).
Travel = Callable[[Stop | None, Stop], float]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def earliest_visit(
    hours_json: str | None,
    weekday: str,
    not_before: int,
    window_end: int,
    minutes_per_stop: int = 0,
) -> tuple[int, int] | None:
    """Return ``(arrival, closing)`` for the first opening that fits the stay.

    Arrival is at or after ``not_before``, in minutes after midnight.
    The stay may end exactly at closing or at the end of the tour window.
    """
    for open_start, open_end in open_intervals(hours_json, weekday):
        arrival = max(not_before, open_start)
        deadline = min(open_end, window_end)
        if arrival < deadline and arrival + minutes_per_stop <= deadline:
            return arrival, open_end
    return None


def _check_window(
    start_time: time, end_time: time, minutes_per_stop: int
) -> tuple[int, int]:
    window_start = _minutes(start_time)
    window_end = _minutes(end_time)
    if window_end <= window_start:
        raise ValueError("End time must be later than start time.")
    if minutes_per_stop <= 0:
        raise ValueError("Minutes per stop must be positive.")
    return window_start, window_end


def _stop_point(stop: Stop) -> Point:
    return float(stop["latitude"]), float(stop["longitude"])


def _point_or_none(stop: Stop) -> Point | None:
    try:
        return _stop_point(stop)
    except (KeyError, TypeError, ValueError):
        return None


def _has_points(stops: list[Stop]) -> bool:
    return all(_point_or_none(stop) is not None for stop in stops)


def estimated_walk_minutes(here: Point, there: Point) -> float:
    """Walking minutes between two points from the straight-line distance,
    stretched by :data:`STRAIGHT_LINE_DETOUR` for city streets."""
    miles = haversine_miles(*here, *there)
    return miles * STRAIGHT_LINE_DETOUR * WALK_MINUTES_PER_MILE


def straight_line_travel(start: Point | None = None) -> Travel:
    """Travel times estimated from straight-line distances.

    The first stop is reached from ``start`` when given, and right away
    otherwise. Stops without coordinates take no walking time.
    """

    def travel(previous: Stop | None, stop: Stop) -> float:
        here = start if previous is None else _point_or_none(previous)
        there = _point_or_none(stop)
        if here is None or there is None:
            return 0.0
        return estimated_walk_minutes(here, there)

    return travel


def leg_walk_minutes(row: Stop) -> float:
    """Walking minutes for the leg into ``row`` of a measured route.

    Uses the street walking minutes when the route has them, and otherwise
    the leg's straight-line miles with the usual detour.
    """
    minutes = row.get(WALK_MINUTES_COLUMN)
    if minutes is not None:
        return float(minutes)
    return float(row.get(LEG_COLUMN) or 0) * STRAIGHT_LINE_DETOUR * WALK_MINUTES_PER_MILE


def route_leg_travel(route_rows: list[Stop], start: Point | None = None) -> Travel:
    """Travel times for stops in the order of a measured route.

    ``route_rows`` come from :func:`food_tour.route.add_route_legs`, so each
    row knows the walk into it from the stop before (or from the start). A
    pair of stops that isn't consecutive on that route, because a stop in
    between is skipped, falls back to the straight-line estimate.
    """
    known: dict[tuple[int | None, int], float] = {}
    previous: Stop | None = None
    for row in route_rows:
        known[(None if previous is None else id(previous), id(row))] = leg_walk_minutes(row)
        previous = row
    fallback = straight_line_travel(start)

    def travel(previous: Stop | None, stop: Stop) -> float:
        key = (None if previous is None else id(previous), id(stop))
        if key in known:
            return known[key]
        return fallback(previous, stop)

    return travel


# (stop, arrival, walk minutes into it, minute the walk got there)
Visit = tuple[Stop, int, float, int]
Visits = list[Visit]


def _rows(visits: Visits, skipped: list[Stop]) -> list[Stop]:
    planned = [
        {**stop, VISIT_ORDER_COLUMN: number, ARRIVAL_COLUMN: format_clock(arrival)}
        for number, (stop, arrival, _walk, _ready) in enumerate(visits, start=1)
    ]
    return planned + [
        {**stop, VISIT_ORDER_COLUMN: None, ARRIVAL_COLUMN: NOT_IN_WINDOW}
        for stop in skipped
    ]


def _in_order(
    stops: list[Stop],
    weekday: str,
    window_start: int,
    window_end: int,
    minutes_per_stop: int,
    hours_key: str,
    travel: Travel,
) -> tuple[Visits, list[Stop]]:
    """Visit ``stops`` in order: stay, walk to the next one, and wait for it
    to open if needed. A stop that can't be reached in time is skipped, and
    the walk goes straight on to the stop after it."""
    visits: Visits = []
    skipped: list[Stop] = []
    clock = window_start
    previous: Stop | None = None
    for stop in stops:
        walk = travel(previous, stop)
        ready = round(clock + walk)
        visit = earliest_visit(
            stop.get(hours_key), weekday, ready, window_end, minutes_per_stop
        )
        if visit is None:
            skipped.append(stop)
            continue
        arrival, _closing = visit
        visits.append((stop, arrival, walk, ready))
        clock = arrival + minutes_per_stop
        previous = stop
    return visits, skipped


def _soonest_first(
    stops: list[Stop],
    weekday: str,
    window_start: int,
    window_end: int,
    minutes_per_stop: int,
    hours_key: str,
    travel: Travel,
    nearest: bool = False,
    start: Point | None = None,
    first: int | None = None,
) -> list[Stop]:
    """Greedy order: the next stop is always one that can be visited soonest,
    counting the walk to it.

    Ties go to the stop that closes soonest, then the better-ranked one. With
    ``nearest``, ties go to the stop closest to where the walker is (``start``
    or the last stop), so places open at the same time are walked in a line
    rather than in rank order. ``first`` forces which stop (by index) comes
    first; the result is empty if it can't be visited.
    """
    remaining = list(enumerate(stops))
    order: list[Stop] = []
    clock = window_start
    here = start
    previous: Stop | None = None
    while remaining:
        options = []
        for position, (rank, stop) in enumerate(remaining):
            if first is not None and not order and rank != first:
                continue
            ready = round(clock + travel(previous, stop))
            visit = earliest_visit(
                stop.get(hours_key), weekday, ready, window_end, minutes_per_stop
            )
            if visit is None:
                continue
            arrival, closing = visit
            if nearest and here is not None:
                tie = haversine_miles(*here, *_stop_point(stop))
            else:
                tie = closing
            options.append((arrival, tie, rank, position))
        if not options:
            if first is not None and not order:
                return []
            break
        arrival, _tie, _rank, position = min(options)
        _, stop = remaining.pop(position)
        order.append(stop)
        previous = stop
        clock = arrival + minutes_per_stop
        if nearest:
            here = _stop_point(stop)
    return order + [stop for _, stop in remaining]


def plan_visit_order(
    stops: list[Stop],
    weekday: str,
    start_time: time,
    end_time: time,
    minutes_per_stop: int = DEFAULT_MINUTES_PER_STOP,
    hours_key: str = "hours_json",
    start: Point | None = None,
    travel: Travel | None = None,
) -> list[Stop]:
    """Order ``stops`` so each is visited while it is open, within the window,
    without zigzagging across the city.

    Each stop takes ``minutes_per_stop``, and then the tour walks to the
    next one. Walking times come from ``travel``; by default they are
    estimated from straight-line distances (from ``start`` for the first
    stop, when given). The full stay must fit before closing and finish by
    ``end_time``. Several candidate orders are scheduled and compared:

    * opening hours first: the next stop is always the one that can be
      visited soonest (ties go to the one that closes soonest, then the
      better-ranked one);
    * the same, but ties go to the nearest stop (tried from ``start``, or
      from every possible first stop);
    * the shortest walking order (from ``start`` when given), and its
      reverse, waiting for any place that opens later.

    The winner fits the most stops in the window, then has the least walking
    plus waiting time, then comes earliest in the list above. Stops without
    coordinates get the opening-hours order only.

    Every row gains a ``visit order`` (1, 2, ...) and an ``arrive around``
    time. Stops that cannot be reached in the window are listed last with no
    visit order and ``arrive around`` set to "Doesn't fit window".
    """
    window_start, window_end = _check_window(start_time, end_time, minutes_per_stop)
    travel = travel or straight_line_travel(start)
    args = (weekday, window_start, window_end, minutes_per_stop, hours_key, travel)

    candidates = [_soonest_first(stops, *args)]
    if stops and _has_points(stops):
        # Imported here to keep the import list of route helpers short.
        from .route import WALK_ORDER_COLUMN, order_walking_route

        if start is not None:
            candidates.append(_soonest_first(stops, *args, nearest=True, start=start))
        else:
            candidates.extend(
                _soonest_first(stops, *args, nearest=True, first=index)
                for index in range(len(stops))
            )
        walk = [
            {key: value for key, value in row.items() if key != WALK_ORDER_COLUMN}
            for row in order_walking_route(stops, start)
        ]
        candidates.append(walk)
        if start is None:
            candidates.append(walk[::-1])

        def cost(order: list[Stop]) -> tuple[int, float]:
            visits, _skipped = _in_order(order, *args)
            waiting = sum(arrival - ready for _stop, arrival, _walk, ready in visits)
            walking = sum(walk for _stop, _arrival, walk, _ready in visits)
            return -len(visits), round(waiting + walking, 6)

        candidates = [order for order in candidates if order]
        scored = [(cost(order), index) for index, order in enumerate(candidates)]
        candidates = [candidates[min(scored)[1]]]

    return _rows(*_in_order(candidates[0], *args))


def schedule_in_order(
    stops: list[Stop],
    weekday: str,
    start_time: time,
    end_time: time,
    minutes_per_stop: int = DEFAULT_MINUTES_PER_STOP,
    hours_key: str = "hours_json",
    start: Point | None = None,
    travel: Travel | None = None,
) -> list[Stop]:
    """Schedule ``stops`` in the order given, waiting for any that open later.

    This is for an order the person chose, and for re-timing a planned order
    with street walking times. Each stop is visited at the first open moment
    after the previous visit and the walk from it. A stop that can't fit
    the full stay by closing or ``end_time`` is skipped (listed last,
    as in :func:`plan_visit_order`) and the clock does not move for it.
    """
    window_start, window_end = _check_window(start_time, end_time, minutes_per_stop)
    travel = travel or straight_line_travel(start)
    return _rows(
        *_in_order(
            stops, weekday, window_start, window_end, minutes_per_stop, hours_key, travel
        )
    )


def unscheduled_message(plan: list[Stop]) -> str | None:
    """Explain how many stops could not be fit into the visit window."""
    skipped = sum(row.get(VISIT_ORDER_COLUMN) is None for row in plan)
    if not skipped:
        return None
    noun = "stop doesn't" if skipped == 1 else "stops don't"
    return (
        f"{skipped} {noun} fit in the visit window at this pace. They are "
        f"listed last. Try fewer minutes per stop, fewer stops, or a later "
        f"end time."
    )
