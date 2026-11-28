"""Apply a person's own changes (remove, add, reorder) to the suggested tour."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .distance import haversine_miles


ADDED_COLUMN = "added by you"


@dataclass
class TourEdits:
    """Changes layered on top of the stops the app suggests.

    ``removed`` and ``added`` hold business ids. ``order`` is the walking
    order the person chose, or ``None`` to let the app pick the order.
    Edits belong to one food search, named by ``food``.
    """

    food: str = ""
    removed: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    order: list[str] | None = None

    @property
    def is_empty(self) -> bool:
        return not self.removed and not self.added and self.order is None

    def remove(self, business_id: str) -> None:
        if business_id in self.added:
            self.added.remove(business_id)
        elif business_id not in self.removed:
            self.removed.append(business_id)
        if self.order is not None and business_id in self.order:
            self.order.remove(business_id)

    def add(self, business_id: str) -> None:
        if business_id in self.removed:
            self.removed.remove(business_id)
        elif business_id not in self.added:
            self.added.append(business_id)

    def move(self, current_order: list[str], business_id: str, step: int) -> None:
        """Move a stop ``step`` places within ``current_order`` (the order shown)."""
        order = list(current_order)
        if business_id not in order:
            return
        here = order.index(business_id)
        there = max(0, min(len(order) - 1, here + step))
        order.insert(there, order.pop(here))
        self.order = order

    def reset_order(self) -> None:
        self.order = None

    def reset(self) -> None:
        self.removed.clear()
        self.added.clear()
        self.order = None

    def summary(self) -> str:
        """Short description of the edits, such as "1 removed, 2 added"."""
        parts = []
        if self.removed:
            parts.append(f"{len(self.removed)} removed")
        if self.added:
            parts.append(f"{len(self.added)} added")
        if self.order is not None:
            parts.append("your own order")
        return ", ".join(parts)


def apply_edits(
    suggested: list[dict[str, Any]],
    pool: list[dict[str, Any]],
    edits: TourEdits,
) -> list[dict[str, Any]]:
    """The tour after edits: suggested stops minus removed ones, plus added.

    Added stops are looked up in ``pool`` (every restaurant that could join
    the tour) and gain an ``added by you`` flag. An added stop that is no
    longer in the pool, for example after a filter change, is left out.
    """
    removed = set(edits.removed)
    stops = [row for row in suggested if row["business_id"] not in removed]
    on_tour = {row["business_id"] for row in stops}
    by_id = {row["business_id"]: row for row in pool}
    for business_id in edits.added:
        row = by_id.get(business_id)
        if row is not None and business_id not in on_tour:
            stops.append({**row, ADDED_COLUMN: True})
            on_tour.add(business_id)
    return stops


def apply_order(
    stops: list[dict[str, Any]],
    order: list[str] | None,
    start: tuple[float, float] | None = None,
) -> list[dict[str, Any]]:
    """Sort ``stops`` by the chosen ``order``.

    Stops the order doesn't name (ones added after the person reordered)
    are slotted in where they add the least walking, measured from
    ``start`` when given. Without coordinates they go last.
    """
    if order is None:
        return list(stops)
    position = {business_id: index for index, business_id in enumerate(order)}
    named = sorted(
        (row for row in stops if row["business_id"] in position),
        key=lambda row: position[row["business_id"]],
    )
    unnamed = [row for row in stops if row["business_id"] not in position]
    try:
        points = {id(row): (float(row["latitude"]), float(row["longitude"])) for row in stops}
    except (KeyError, TypeError, ValueError):
        return named + unnamed

    def miles(a, b) -> float:
        return haversine_miles(*a, *b) if a is not None and b is not None else 0.0

    ordered = list(named)
    for row in unnamed:
        here = points[id(row)]
        route = ([start] if start is not None else []) + [points[id(r)] for r in ordered]
        offset = 1 if start is not None else 0
        best_slot, best_extra = len(ordered), None
        for slot in range(len(ordered) + 1):
            before = route[slot + offset - 1] if slot + offset - 1 >= 0 else None
            after = route[slot + offset] if slot + offset < len(route) else None
            extra = miles(before, here) + miles(here, after) - miles(before, after)
            # Ties keep the stop later, nearer where it used to be added.
            if best_extra is None or extra <= best_extra + 1e-9:
                best_slot, best_extra = slot, extra
        ordered.insert(best_slot, row)
    return ordered
