"""Order tour stops by opening hours within the selected visit window."""

from __future__ import annotations

from datetime import time
from typing import Any

from .distance import haversine_miles
from .hours import format_clock, open_intervals


VISIT_ORDER_COLUMN = "visit order"
ARRIVAL_COLUMN = "arrive around"
NOT_IN_WINDOW = "Doesn't fit window"

DEFAULT_MINUTES_PER_STOP = 45

# Rough city walking pace, used to weigh extra walking against waiting for a
# place to open when comparing visit orders.
WALK_MINUTES_PER_MILE = 20

Point = tuple[float, float]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def earliest_visit(
    hours_json: str | None,
    weekday: str,
    not_before: int,
    window_end: int,
) -> tuple[int, int] | None:
    """Return ``(arrival, closing)`` for the first open moment at or after
    ``not_before`` and before ``window_end``, in minutes after midnight.

    Returns ``None`` when the business does not open again before the window
    ends (or has no usable hours).
    """
    for open_start, open_end in open_intervals(hours_json, weekday):
        arrival = max(not_before, open_start)
        if arrival < open_end and arrival < window_end:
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


Visits = list[tuple[dict[str, Any], int]]


def _rows(visits: Visits, skipped: list[dict[str, Any]]) -> list[dict[str, Any]]:
    planned = [
        {**stop, VISIT_ORDER_COLUMN: number, ARRIVAL_COLUMN: format_clock(arrival)}
        for number, (stop, arrival) in enumerate(visits, start=1)
    ]
    return planned + [
        {**stop, VISIT_ORDER_COLUMN: None, ARRIVAL_COLUMN: NOT_IN_WINDOW}
        for stop in skipped
    ]


def _in_order(
    stops: list[dict[str, Any]],
    weekday: str,
    window_start: int,
    window_end: int,
    minutes_per_stop: int,
    hours_key: str,
) -> tuple[Visits, list[dict[str, Any]]]:
    """Visit ``stops`` in order, each at its first open moment after the last."""
    visits: Visits = []
    skipped: list[dict[str, Any]] = []
    clock = window_start
    for stop in stops:
        visit = earliest_visit(stop.get(hours_key), weekday, clock, window_end)
        if visit is None:
            skipped.append(stop)
            continue
        arrival, _closing = visit
        visits.append((stop, arrival))
        clock = arrival + minutes_per_stop
    return visits, skipped


def _stop_point(stop: dict[str, Any]) -> Point:
    return float(stop["latitude"]), float(stop["longitude"])


def _has_points(stops: list[dict[str, Any]]) -> bool:
    try:
        for stop in stops:
            _stop_point(stop)
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _soonest_first(
    stops: list[dict[str, Any]],
    weekday: str,
    window_start: int,
    window_end: int,
    minutes_per_stop: int,
    hours_key: str,
    nearest: bool = False,
    start: Point | None = None,
    first: int | None = None,
) -> list[dict[str, Any]]:
    """Greedy order: the next stop is always one that can be visited soonest.

    Ties go to the stop that closes soonest, then the better-ranked one. With
    ``nearest``, ties go to the stop closest to where the walker is (``start``
    or the last stop), so places open at the same time are walked in a line
    rather than in rank order. ``first`` forces which stop (by index) comes
    first; the result is empty if it can't be visited.
    """
    remaining = list(enumerate(stops))
    order: list[dict[str, Any]] = []
    clock = window_start
    here = start
    while remaining:
        options = []
        for position, (rank, stop) in enumerate(remaining):
            if first is not None and not order and rank != first:
                continue
            visit = earliest_visit(stop.get(hours_key), weekday, clock, window_end)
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
        clock = arrival + minutes_per_stop
        if nearest:
            here = _stop_point(stop)
    return order + [stop for _, stop in remaining]


def plan_visit_order(
    stops: list[dict[str, Any]],
    weekday: str,
    start_time: time,
    end_time: time,
    minutes_per_stop: int = DEFAULT_MINUTES_PER_STOP,
    hours_key: str = "hours_json",
    start: Point | None = None,
) -> list[dict[str, Any]]:
    """Order ``stops`` so each is visited while it is open, within the window,
    without zigzagging across the city.

    Each visit, including walking to the next stop, takes
    ``minutes_per_stop``. A stop must be reached before it closes and before
    ``end_time``. Several candidate orders are scheduled and compared:

    * opening hours first: the next stop is always the one that can be
      visited soonest (ties go to the one that closes soonest, then the
      better-ranked one);
    * the same, but ties go to the nearest stop (tried from ``start``, or
      from every possible first stop);
    * the shortest walking order (from ``start`` when given), and its
      reverse, waiting for any place that opens later.

    The winner fits the most stops in the window, then has the least walking
    plus waiting time (walking counted at about 20 minutes a mile), then
    comes earliest in the list above. Stops without coordinates get the
    opening-hours order only.

    Every row gains a ``visit order`` (1, 2, ...) and an ``arrive around``
    time. Stops that cannot be reached in the window are listed last with no
    visit order and ``arrive around`` set to "Doesn't fit window".
    """
    window_start, window_end = _check_window(start_time, end_time, minutes_per_stop)
    args = (weekday, window_start, window_end, minutes_per_stop, hours_key)

    candidates = [_soonest_first(stops, *args)]
    if stops and _has_points(stops):
        # Imported here to keep schedule.py usable without route helpers.
        from .route import WALK_ORDER_COLUMN, order_walking_route, path_miles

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

        def cost(order: list[dict[str, Any]]) -> tuple[int, float]:
            visits, _skipped = _in_order(order, *args)
            waiting, clock = 0, window_start
            for _stop, arrival in visits:
                waiting += arrival - clock
                clock = arrival + minutes_per_stop
            points = ([start] if start is not None else []) + [
                _stop_point(stop) for stop, _ in visits
            ]
            walking = path_miles(points) * WALK_MINUTES_PER_MILE
            return -len(visits), round(waiting + walking, 6)

        candidates = [order for order in candidates if order]
        scored = [(cost(order), index) for index, order in enumerate(candidates)]
        candidates = [candidates[min(scored)[1]]]

    return _rows(*_in_order(candidates[0], *args))


def schedule_in_order(
    stops: list[dict[str, Any]],
    weekday: str,
    start_time: time,
    end_time: time,
    minutes_per_stop: int = DEFAULT_MINUTES_PER_STOP,
    hours_key: str = "hours_json",
) -> list[dict[str, Any]]:
    """Schedule ``stops`` in the order given, waiting for any that open later.

    This is for an order the person chose. Each stop is visited at the first
    open moment after the previous visit ends. A stop that can't be reached
    before it closes or before ``end_time`` is skipped (listed last, as in
    :func:`plan_visit_order`) and the clock does not move for it.
    """
    window_start, window_end = _check_window(start_time, end_time, minutes_per_stop)
    return _rows(
        *_in_order(stops, weekday, window_start, window_end, minutes_per_stop, hours_key)
    )


def unscheduled_message(plan: list[dict[str, Any]]) -> str | None:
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
