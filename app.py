"""Streamlit entry point for the Philadelphia Food Tour Optimizer."""

from __future__ import annotations

import sys
import threading
from base64 import b64encode
from datetime import date, time
from html import escape
from pathlib import Path
from urllib.parse import urlencode

import pydeck as pdk
import streamlit as st

APP_DIR = Path(__file__).resolve().parent
SRC_DIR = APP_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def forget_stale_modules() -> None:
    """Re-import ``food_tour`` after its code changes on disk.

    Streamlit reruns this script on every update but keeps modules it
    already imported. After a deploy pulls new code, the new app.py would
    otherwise meet the old ``food_tour`` modules and fail to import names
    that only exist in the new code.
    """
    stamp = tuple(
        sorted(
            (path.name, path.stat().st_mtime_ns)
            for path in (SRC_DIR / "food_tour").glob("*.py")
        )
    )
    # Sessions run in threads; one lock (kept on ``sys`` so it outlives
    # reruns) stops two sessions from clearing modules at the same time.
    lock = sys.__dict__.setdefault("_food_tour_reload_lock", threading.Lock())
    with lock:
        package = sys.modules.get("food_tour")
        if package is not None and getattr(package, "_source_stamp", None) != stamp:
            for name in [n for n in sys.modules if n == "food_tour" or n.startswith("food_tour.")]:
                sys.modules.pop(name, None)
        import food_tour

        food_tour._source_stamp = stamp


forget_stale_modules()

from food_tour.data_access import (  # noqa: E402
    DatasetValidationError,
    load_food_sentiment,
    load_restaurants,
    load_review_highlights as load_compact_review_highlights,
    summarize_reviews,
)
from food_tour.distance import (  # noqa: E402
    ANCHOR_CANDIDATES,
    DISTANCE_COLUMN,
    LANDMARKS,
    TOP_RANKED_START,
    filter_near_start,
    max_pairwise_miles,
    select_close_together,
    stop_shortfall_message,
)
from food_tour.chains import (  # noqa: E402
    CHAIN_LOCATIONS_COLUMN,
    collapse_chains,
    merged_chain_count,
    row_chain_key,
    select_close_together_one_per_chain,
)
from food_tour import care_notes  # noqa: E402
from food_tour.custom_stops import (  # noqa: E402
    CUSTOM_ID_PREFIX,
    OSM_SOURCE,
    TYPED_SOURCE,
    custom_stop,
    hours_json as custom_hours_json,
    is_custom,
    search_places,
    with_day_hours,
)
from food_tour.food_matching import FOOD_ALIASES  # noqa: E402
from food_tour.multi_food import (  # noqa: E402
    FOOD_COLUMN,
    MULTI_FOOD_COLOR,
    MULTI_FOOD_RING,
    OTHER_FOODS_COLUMN,
    coverage_message,
    food_color,
    rgb,
    serves_several,
    stop_color,
    stop_foods,
    edits_key,
    food_counts,
    food_mix,
    food_ranks,
    foods_label,
    interleave,
    rank_foods,
    select_close_together_by_food,
)
from food_tour.hours import WEEKDAYS  # noqa: E402
from food_tour.ranking import (  # noqa: E402
    FOOD_REVIEW_SHARE_COLUMN,
    FOOD_REVIEW_VOLUME_WEIGHT,
    FOOD_SPECIALTY_WEIGHT,
    HOURS_JSON_COLUMN,
    SENTIMENT_WEIGHT,
    SPECIALTY_FULL_SHARE,
)
from food_tour.restrooms import (  # noqa: E402
    NEAREST_RESTROOM_MAX_MILES,
    RESTROOM_RADIUS_MILES,
    nearby_restrooms,
    stops_without_restroom,
)
from food_tour.route import (  # noqa: E402
    CUMULATIVE_COLUMN,
    GOOGLE_MAPS_MAX_POINTS,
    LEG_COLUMN,
    WALK_MINUTES_COLUMN,
    WALK_ORDER_COLUMN,
    add_route_legs,
    google_maps_walking_urls,
    long_walk_message,
    map_markers,
    map_view,
    order_walking_route,
    route_path,
    route_points,
)
from food_tour.review_highlights import (  # noqa: E402
    collect_reviews_by_food,
    summarize_food_reviews,
)
from food_tour.stop_details import (  # noqa: E402
    WARNING,
    full_address,
    google_maps_place_url,
    planned_visits,
    row_weekly_hours,
    timing_notes,
    why_picked,
)
from food_tour import export as plan_export  # noqa: E402
from food_tour.tour_edits import (  # noqa: E402
    ADDED_COLUMN,
    TourEdits,
    apply_edits,
    apply_order,
)
from food_tour import model_explained  # noqa: E402
from food_tour import weather as tour_weather  # noqa: E402
from food_tour.walking import (  # noqa: E402
    RoutingOutage,
    WalkingRoute,
    fetch_walking_route,
)
from food_tour.schedule import (  # noqa: E402
    ARRIVAL_COLUMN,
    DEFAULT_MINUTES_PER_STOP,
    NOT_IN_WINDOW,
    EARLIEST_START,
    LATEST_END,
    clock_time,
    fixed_time,
    stay_minutes,
    suggest_windows,
    window_ranges,
    VISIT_ORDER_COLUMN,
    plan_visit_order,
    route_leg_travel,
    schedule_in_order,
    unscheduled_message,
)


VISIT_TIMES = [time(hour, minute) for hour in range(24) for minute in (0, 30)]


def format_visit_time(value: time) -> str:
    """Display an explicit, user-friendly 12-hour time."""
    return value.strftime("%I:%M %p").lstrip("0")

STEP_LABELS = (
    "Instructions",
    "1. Plan your tour",
    "2. Preview the map",
    "3. Stop details",
    "4. Details & stats",
    "5. Model explained",
)
LAST_STEP = len(STEP_LABELS) - 1
STOP_DETAILS_STEP = 3
STATS_STEP = 4
MODEL_STEP = 5
CLOSE_TOGETHER = "Close to each other"
SET_TIMES = "Start and end time"
TIME_BUDGET = "Hours I have"
NEAR_START = "Close to a starting point"
FOOD_CHOICES = list(FOOD_ALIASES)

# True when the person picked more than one food; set once the foods are read.
multi_food_tour = False


def sync_food_choice() -> None:
    """Carry the food over when switching between one food and several."""
    if st.session_state.get("multi_food"):
        current = st.session_state.get("selected_food") or FOOD_CHOICES[0]
        st.session_state["selected_foods"] = [current]
    else:
        chosen = st.session_state.get("selected_foods") or [FOOD_CHOICES[0]]
        st.session_state["selected_food"] = chosen[0]


def row_food(row: dict, fallback: str) -> str:
    return row.get(FOOD_COLUMN) or fallback


def food_tag_html(food: str, extra_class: str = "") -> str:
    """A pill in the food's own color."""
    return (
        f'<span class="tour-row-tag tour-row-food {extra_class}" '
        f'style="background: {food_color(food)}">{escape(food)}</span>'
    )


def several_foods_badge_html(row: dict, extra_class: str = "") -> str:
    """Charcoal badge with a gold ring for a stop that serves several picked foods."""
    count = len(stop_foods(row))
    return (
        f'<span class="tour-row-tag tour-row-several {extra_class}" '
        f'title="Serves {count} of your foods">★ {count} of your foods</span>'
    )


def stop_food_tags_html(row: dict, extra_class: str = "") -> str:
    """Every picked food a stop serves, plus the several-foods badge if it applies."""
    tags = "".join(food_tag_html(food, extra_class) for food in stop_foods(row))
    if serves_several(row):
        tags += several_foods_badge_html(row, extra_class)
    return tags


def number_badge_html(row: dict, number) -> str:
    """Round stop number, colored by food on tours of several foods."""
    if not multi_food_tour:
        return f'<span class="tour-row-num" aria-hidden="true">{number}</span>'
    ring = " tour-row-num-several" if serves_several(row) else ""
    return (
        f'<span class="tour-row-num{ring}" aria-hidden="true" '
        f'style="background: {stop_color(row)}">{number}</span>'
    )


def food_legend_html(foods: list[str], stops: list[dict]) -> str:
    """Color key for the chosen foods, plus the several-foods color if used."""
    items = [
        f'<span class="food-legend-item" role="listitem"><span class="food-legend-dot" '
        f'style="background: {food_color(food)}"></span>{escape(food)}</span>'
        for food in foods
    ]
    if any(serves_several(row) for row in stops):
        items.append(
            '<span class="food-legend-item" role="listitem"><span class="food-legend-dot '
            f'food-legend-several" style="background: {MULTI_FOOD_COLOR}"></span>'
            "★ Serves several of your foods</span>"
        )
    return (
        '<div class="food-legend" role="list" aria-label="Stop colors">'
        + "".join(items)
        + "</div>"
    )


def change_step(step: int) -> None:
    st.session_state["active_step"] = step


def load_session_dataset(upload, loader, cache_key):
    """Reuse parsed data within this session until the uploaded file changes."""
    if upload is None:
        st.session_state.pop(cache_key, None)
        return None, None

    cached = st.session_state.get(cache_key)
    if cached is None or cached[0] != upload.file_id:
        try:
            cached = (upload.file_id, loader(upload), None)
        except (DatasetValidationError, UnicodeDecodeError) as error:
            cached = (upload.file_id, None, str(error))
        st.session_state[cache_key] = cached
    return cached[1], cached[2]


def restaurant_key(row, one_per_chain):
    """Identity used to keep one row per restaurant (or per chain)."""
    if one_per_chain:
        return row_chain_key(row)
    return row["business_id"]


def tour_edits(food: str) -> TourEdits:
    """This session's edits to the tour; a new food choice starts fresh."""
    edits = st.session_state.get("tour_edits")
    if edits is None or edits.food != food:
        edits = TourEdits(food=food)
        st.session_state["tour_edits"] = edits
    return edits


def edit_tour(action: str, *args) -> None:
    """Button callback: apply one edit before the app reruns."""
    if action == "remove" and str(args[0]).startswith(CUSTOM_ID_PREFIX):
        remove_custom_stop(args[0])
        return
    getattr(st.session_state["tour_edits"], action)(*args)


def custom_stops() -> list[dict]:
    """Restaurants the person added that aren't in the Yelp data.

    They live apart from the per-food tour edits, so they stay on the tour
    when the foods or filters change, until the person removes them.
    """
    return st.session_state.setdefault("custom_stops", [])


def remove_custom_stop(business_id: str) -> None:
    st.session_state["custom_stops"] = [
        row for row in custom_stops() if row["business_id"] != business_id
    ]
    edits = st.session_state.get("tour_edits")
    if edits is not None and edits.order is not None and business_id in edits.order:
        edits.order.remove(business_id)


def add_chosen_stop(widget_key: str) -> None:
    business_id = st.session_state.get(widget_key)
    if business_id:
        st.session_state["tour_edits"].add(business_id)
    st.session_state[widget_key] = None


def addable_restaurants(tour_stops, pool, one_per_chain) -> list[dict]:
    """Pool rows not already on the tour, best-ranked first."""
    on_tour = {restaurant_key(row, one_per_chain) for row in tour_stops}
    return [row for row in pool if restaurant_key(row, one_per_chain) not in on_tour]


def show_add_stop_picker(addable: list[dict], widget_key: str) -> None:
    """Searchable list of every other matching restaurant."""
    names = {row["business_id"]: f"{row['name']} · {row['address']}" for row in addable}
    st.selectbox(
        "Add any matching restaurant",
        list(names),
        index=None,
        format_func=names.get,
        placeholder=f"Search {len(names):,} restaurants by name or address",
        key=widget_key,
        on_change=add_chosen_stop,
        args=(widget_key,),
        disabled=not names,
    )


def show_edit_summary(edits: TourEdits, key: str) -> None:
    if edits.is_empty:
        return
    note_column, reset_column = st.columns([3, 1.3], vertical_alignment="center")
    note_column.caption(f"Your edits: {edits.summary()}. Later steps use your edited tour.")
    reset_column.button(
        "Reset",
        key=key,
        icon=":material/restart_alt:",
        type="tertiary",
        help="Go back to the suggested stops",
        on_click=edit_tour,
        args=("reset",),
    )


def stop_row_html(row: dict, number=None, note: str | None = None) -> str:
    """One stop: number badge, name, tags, address, and score pill."""
    badge = number_badge_html(row, number) if number is not None else ""
    tags = ""
    if multi_food_tour and row.get(FOOD_COLUMN):
        tags += stop_food_tags_html(row)
    if fixed_time(row) is not None:
        tags += (
            '<span class="tour-row-tag tour-row-fixed">Be there at '
            f"{format_visit_time(clock_time(fixed_time(row)))}</span>"
        )
    if is_custom(row):
        tags += '<span class="tour-row-tag">Added by you · not in Yelp</span>'
    elif row.get(ADDED_COLUMN):
        tags += '<span class="tour-row-tag">Added by you</span>'
    if note:
        tags += f'<span class="tour-row-tag tour-row-warn">{escape(note)}</span>'
    label = f"{number}. " if number is not None else ""
    return (
        f'<div class="tour-row">{badge}<div class="tour-row-text">'
        f'<div class="tour-row-name"><span class="tour-row-sr">{label}</span>'
        f'{escape(row["name"])}{tags}</div>'
        f'<div class="tour-row-address">{escape(row["address"])}</div></div>'
        + score_pill_html(row)
        + "</div>"
    )


def score_pill_html(row: dict) -> str:
    score = row.get("recommendation score")
    if score is None:
        return (
            '<span class="tour-row-score tour-row-score-none" '
            'title="Not in the Yelp data, so it has no score">No score</span>'
        )
    return (
        f'<span class="tour-row-score" title="Recommendation score out of 100">'
        f"{score:.1f}</span>"
    )


def icon_button(column, label, key, icon, help_text, args, disabled=False) -> None:
    """Round icon button; the label stays for screen readers only."""
    column.button(
        label,
        key=f"tour_btn_{key}",
        icon=icon,
        help=help_text,
        disabled=disabled,
        on_click=edit_tour,
        args=args,
    )


def show_restaurant_preview(tour_stops, pool, one_per_chain, edits: TourEdits):
    """Two cards: the tour's stops to remove, and alternates to add."""
    alternates = addable_restaurants(tour_stops, pool, one_per_chain)
    tour_column, alternate_column = st.columns([3, 2], gap="medium")
    with tour_column, st.container(border=True, key="tour-list-picks"):
        count = len(tour_stops)
        st.markdown(f"**Your tour** · {count} stop{'s' if count != 1 else ''}")
        if not tour_stops:
            st.caption("No stops yet. Add an alternate or search for a restaurant.")
        for number, row in enumerate(tour_stops, start=1):
            text_column, button_column = st.columns([9, 1], vertical_alignment="center")
            text_column.html(stop_row_html(row, number))
            icon_button(
                button_column,
                f"Remove {row['name']}",
                f"remove_{row['business_id']}",
                ":material/close:",
                "Remove from the tour",
                ("remove", row["business_id"]),
            )
        show_edit_summary(edits, "reset_edits_plan")
    with alternate_column, st.container(border=True, key="tour-list-alternates"):
        st.markdown("**Alternates** · next best matches")
        if not alternates:
            st.caption(
                "Every matching restaurant is already on your tour."
                if pool
                else "No Yelp restaurants match your filters."
            )
        for row in alternates[:5]:
            text_column, button_column = st.columns([6, 1], vertical_alignment="center")
            text_column.html(stop_row_html(row))
            icon_button(
                button_column,
                f"Add {row['name']}",
                f"add_{row['business_id']}",
                ":material/add:",
                "Add to the tour",
                ("add", row["business_id"]),
            )
        show_add_stop_picker(alternates, "add_stop_plan")


def show_stop_editor(display_rows, order_column, addable, edits: TourEdits) -> None:
    """Reorder or remove the stops shown on the map, and add new ones."""
    heading_column, order_column_ui = st.columns([3, 1.3], vertical_alignment="center")
    heading_column.markdown("**Edit your stops**")
    order = [row["business_id"] for row in display_rows]
    if edits.order is None:
        st.caption(
            "The app picked this order. Move a stop up or down to walk it your "
            "own way; the map, times, and downloads follow your order."
        )
    else:
        order_column_ui.button(
            "Use the app's order",
            key="reset_order",
            icon=":material/route:",
            type="tertiary",
            on_click=edit_tour,
            args=("reset_order",),
        )
        st.caption("You set this order. Stops you add go at the end.")
    for index, row in enumerate(display_rows):
        business_id = row["business_id"]
        text_column, up_column, down_column, remove_column = st.columns(
            [16, 1, 1, 1], vertical_alignment="center", gap="small"
        )
        number = row.get(order_column)
        text_column.html(
            stop_row_html(
                row,
                number,
                None if number is not None else "Doesn't fit the visit window",
            )
        )
        icon_button(
            up_column, f"Move {row['name']} earlier", f"up_{business_id}",
            ":material/arrow_upward:", "Visit earlier",
            ("move", order, business_id, -1), disabled=index == 0,
        )
        icon_button(
            down_column, f"Move {row['name']} later", f"down_{business_id}",
            ":material/arrow_downward:", "Visit later",
            ("move", order, business_id, 1), disabled=index == len(display_rows) - 1,
        )
        icon_button(
            remove_column, f"Remove {row['name']}", f"mapremove_{business_id}",
            ":material/close:", "Remove from the tour",
            ("remove", business_id),
        )
    show_add_stop_picker(addable, "add_stop_map")
    show_edit_summary(edits, "reset_edits_map")


class PlaceSearchUnavailable(Exception):
    """Raised so a failed place search is not cached."""


@st.cache_data(ttl=24 * 60 * 60, show_spinner="Searching OpenStreetMap...")
def _cached_place_search(query: str) -> list[dict]:
    matches = search_places(query)
    if matches is None:
        raise PlaceSearchUnavailable
    return [{**vars(match), "label": match.label} for match in matches]


def find_places(query: str) -> list[dict] | None:
    """OpenStreetMap places in Philadelphia, cached a day; None if unreachable."""
    query = " ".join(query.split())
    if not query:
        return []
    try:
        return _cached_place_search(query.lower())
    except PlaceSearchUnavailable:
        return None


CUSTOM_FORM_KEYS = (
    "custom_query", "custom_name", "custom_address", "custom_add_hours",
    "custom_closed", "custom_pick", "custom_set_time", "custom_arrive_at", "custom_stay",
)


def fixed_time_conflicts(stops, start: time, end: time, minutes_per_stop: int) -> list[str]:
    """Warnings for set-time stops that fall outside the visit window."""
    window_start = start.hour * 60 + start.minute
    window_end = end.hour * 60 + end.minute
    messages = []
    for row in stops:
        appointment = fixed_time(row)
        if appointment is None:
            continue
        stay = stay_minutes(row, minutes_per_stop)
        if appointment < window_start or appointment + stay > window_end:
            messages.append(
                f"You need to be at {row['name']} at "
                f"{format_visit_time(clock_time(appointment))} for {stay} minutes, "
                f"but your tour window is {format_visit_time(start)} to "
                f"{format_visit_time(end)}. Change the window to include it, or "
                "it will be left off the tour."
            )
    return messages


def choose_budget_window(slot, stops, weekday, budget_minutes, minutes_per_stop, start):
    """Offer the start times that fit the most stops in the time budget.

    Returns the chosen ``(start, end)``. Set-time stops are always kept, so
    with one the windows are the ones around it.
    """
    hours = f"{budget_minutes / 60:g} hour" + ("" if budget_minutes == 60 else "s")
    with slot:
        if not stops:
            st.caption("Add stops to see the best times to go.")
            return time(12, 0), clock_time(12 * 60 + budget_minutes)
        options = suggest_windows(stops, weekday, budget_minutes, minutes_per_stop, start)
        if not options:
            st.warning(
                f"No {hours} window on {weekday} fits your tour"
                + (
                    " and your set-time stop. Add more hours, or check that the set "
                    "time and stay fit in that many hours."
                    if any(fixed_time(row) is not None for row in stops)
                    else ". Add more hours or fewer stops."
                )
            )
            return time(12, 0), clock_time(12 * 60 + budget_minutes)
        by_start = {option.start: option for option in options}
        if st.session_state.get("budget_start") not in by_start:
            st.session_state.pop("budget_start", None)
        best = options[0]
        fit = (
            f"all {best.total} stops fit"
            if best.fits == best.total
            else f"up to {best.fits} of your {best.total} stops fit"
        )
        anchor = next((row for row in stops if fixed_time(row) is not None), None)
        around = (
            f" around your {format_visit_time(clock_time(fixed_time(anchor)))} stop at {anchor['name']}"
            if anchor
            else ""
        )
        st.markdown(
            f"**Best times to go{around}:** with {hours} on {weekday}, {fit} if you "
            f"start at {window_ranges(options)}."
        )
        chosen = st.selectbox(
            "Start your tour at",
            list(by_start),
            format_func=lambda minute: by_start[minute].label,
            key="budget_start",
        )
        option = by_start[chosen]
        return option.start_time, option.end_time


NOT_FOOD_STOP = "Not a food stop"


def show_custom_stop_adder(foods: list[str], visit_planned: bool) -> None:
    """Add a place by hand: a spot missing from the Yelp data, or somewhere
    the person has to be at a set time."""
    if st.session_state.pop("custom_clear_form", False):
        for key in CUSTOM_FORM_KEYS:
            st.session_state.pop(key, None)
        st.session_state.pop("custom_results", None)
    added = st.session_state.pop("custom_added", None)
    if added:
        st.success(f"Added {added} to your tour. It's on the map and in every later step.")
    with st.container(key="manual-stop"), st.expander(
        "Manually add a stop",
        icon=":material/add_location_alt:",
        expanded=bool(st.session_state.get("custom_results")),
    ):
        st.markdown(
            "The Yelp data is from early 2022, so newer spots are missing. Find "
            "one on OpenStreetMap, or type its address. It joins your tour without "
            "a score or reviews.  \n"
            "Have to be somewhere at a specific time, like a reservation, a tour, "
            "or a show? Add that stop here too, say when you need to be there, and "
            "the tour is planned around it."
        )
        mode = st.radio(
            "Find it by", ["Name", "Address"], horizontal=True, key="custom_mode"
        )
        match = None
        name = address = ""
        if mode == "Name":
            query_column, button_column = st.columns([4, 1], vertical_alignment="bottom")
            query = query_column.text_input(
                "Place name", key="custom_query", placeholder="For example, Down North Pizza"
            )
            if button_column.button(
                "Search", key="custom_search", icon=":material/search:", width="stretch"
            ):
                st.session_state["custom_results"] = (query, find_places(query))
                st.session_state.pop("custom_pick", None)
            searched, results = st.session_state.get("custom_results") or ("", [])
            if searched and results is None:
                st.warning(
                    "OpenStreetMap search isn't responding right now. Try again in "
                    "a minute, or find the place by its address."
                )
            elif searched and not results:
                st.info(
                    f"No places in Philadelphia match “{searched}”. Try fewer words, "
                    "or find the place by its address."
                )
            elif results:
                pick = st.radio(
                    "Pick the right place",
                    list(range(len(results))),
                    format_func=lambda index: results[index]["label"],
                    key="custom_pick",
                )
                match = results[pick]
                name = match["name"]
                address = match["address"]
                if not name:
                    name = st.text_input("Name for this stop", key="custom_name")
        else:
            name = st.text_input("Place name", key="custom_name")
            address = st.text_input(
                "Street address in Philadelphia",
                key="custom_address",
                placeholder="For example, 3850 Lancaster Ave",
            )

        food_column, set_time_column = st.columns(2, vertical_alignment="bottom")
        food = food_column.selectbox(
            "What is this stop for?", [*foods, NOT_FOOD_STOP], key="custom_food"
        )
        food = "" if food == NOT_FOOD_STOP else food
        set_time = set_time_column.toggle(
            "I need to be here at a set time",
            key="custom_set_time",
            help="For a reservation, a tour, a show, or meeting someone.",
        )
        arrive_at = None
        stay = None
        if set_time:
            arrive_column, stay_column = st.columns(2)
            arrive_at = arrive_column.selectbox(
                "Be there at", VISIT_TIMES, index=VISIT_TIMES.index(time(14, 0)),
                format_func=format_visit_time, key="custom_arrive_at",
            )
            stay = stay_column.slider(
                "How long will you be there?", 15, 240, 60, step=15,
                format="%d min", key="custom_stay",
            )
            if not visit_planned:
                st.caption(
                    "Adding it turns on \"Filter by planned visit date and time\", "
                    "so the tour can be scheduled around it."
                )
        add_hours = False if set_time else st.toggle(
            "Add opening hours (optional)",
            key="custom_add_hours",
            help=(
                "Without hours, the plan assumes it's open whenever you arrive, "
                "and reminds you to check."
            ),
        )
        if match and match.get("opening_hours"):
            st.caption(f"OpenStreetMap lists these hours: {match['opening_hours']}")
        hours = None
        if add_hours:
            opens_column, closes_column, closed_column = st.columns([1, 1, 2])
            opens = opens_column.selectbox(
                "Opens", VISIT_TIMES, index=VISIT_TIMES.index(time(11, 0)),
                format_func=format_visit_time, key="custom_opens",
            )
            closes = closes_column.selectbox(
                "Closes", VISIT_TIMES, index=VISIT_TIMES.index(time(21, 0)),
                format_func=format_visit_time, key="custom_closes",
                help="12:00 AM is midnight. A time before opening means after midnight.",
            )
            closed = closed_column.multiselect("Closed on", WEEKDAYS, key="custom_closed")
            hours = custom_hours_json(opens, closes, closed)

        ready_to_add = bool(name.strip()) and (match is not None or bool(address.strip()))
        if not st.button(
            "Add to my tour",
            key="custom_add",
            type="primary",
            icon=":material/add:",
            disabled=not ready_to_add,
        ):
            return
        if match is not None:
            latitude, longitude, source = match["latitude"], match["longitude"], OSM_SOURCE
        else:
            found = find_places(address)
            if found is None:
                st.warning("OpenStreetMap isn't responding right now, so the address can't be placed on the map. Try again in a minute.")
                return
            if not found:
                st.warning(
                    "That address wasn't found in Philadelphia. Check the spelling, "
                    "or leave out the unit or suite number."
                )
                return
            latitude, longitude, source = found[0]["latitude"], found[0]["longitude"], TYPED_SOURCE
        row = custom_stop(
            name, address, latitude, longitude, food, hours, source,
            arrive_at=arrive_at, stay=stay,
        )
        stops = custom_stops()
        if all(stop["business_id"] != row["business_id"] for stop in stops):
            stops.append(row)
        st.session_state["custom_added"] = row["name"] + (
            f" (be there at {format_visit_time(arrive_at)})" if arrive_at else ""
        )
        if arrive_at and not visit_planned:
            st.session_state["turn_on_visit_filter"] = True
        st.session_state["custom_clear_form"] = True
        st.rerun()


class WeatherUnavailable(Exception):
    """Raised so a failed weather request is not cached."""


@st.cache_data(ttl=3 * 60 * 60, show_spinner="Checking the weather...")
def _cached_weather(day: date, today: date) -> tour_weather.DayWeather:
    result = tour_weather.fetch_weather(day, today)
    if result is None:
        raise WeatherUnavailable
    return result


def tour_date_weather(day: date) -> tour_weather.DayWeather | None:
    """Forecast or typical weather for ``day``, cached; None if unavailable."""
    try:
        return _cached_weather(day, date.today())
    except WeatherUnavailable:
        return None


def show_weather_panel(
    weather: tour_weather.DayWeather | None, start: time, end: time
) -> None:
    """The big red weather panel: forecast or estimate, alerts, and source."""
    if weather is not None:
        st.html(tour_weather.panel_html(weather, date.today(), start, end))


# Free CARTO basemap built on OpenStreetMap data; no API key needed.
CARTO_VOYAGER_STYLE = (
    "https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json"
)
ROUTE_COLOR = [44, 98, 155]
MULTI_ROUTE_COLOR = [110, 104, 108]
START_COLOR = [166, 35, 54]


class RoutingUnavailable(Exception):
    """Raised so a failed routing request is not cached."""


@st.cache_data(ttl=24 * 60 * 60, show_spinner="Finding walking routes...")
def _cached_walking_route(points: tuple[tuple[float, float], ...]) -> WalkingRoute:
    walking = fetch_walking_route(list(points))
    if walking is None:
        raise RoutingUnavailable
    return walking


@st.cache_resource
def routing_outage() -> RoutingOutage:
    """One shared record of routing failures for every visitor of the app."""
    return RoutingOutage()


def get_walking_route(
    points: list[tuple[float, float]],
) -> WalkingRoute | None:
    """Street walking route for ``points``, cached for a day; None on failure.

    Routes already cached are always used. After a failed request, new
    routes aren't requested for a few minutes, so an outage doesn't make
    every click wait for the server to time out.
    """
    if len(points) < 2:
        return None
    rounded = tuple((round(lat, 6), round(lng, 6)) for lat, lng in points)
    outage = routing_outage()
    try:
        if outage.active():
            # Only a cached route can be used now. Streamlit has no "peek",
            # so skip the call entirely while the outage lasts.
            return _cached_route_if_known(rounded)
        walking = _cached_walking_route(rounded)
    except RoutingUnavailable:
        outage.record_failure()
        return None
    outage.record_success()
    _known_routes().add(rounded)
    return walking


@st.cache_resource
def _known_routes() -> set:
    """Point tuples whose route is in the day-long cache."""
    return set()


def _cached_route_if_known(rounded) -> WalkingRoute | None:
    if rounded in _known_routes():
        try:
            return _cached_walking_route(rounded)
        except RoutingUnavailable:
            return None
    return None


def show_tour_map(
    route_rows: list[dict],
    start: tuple[float, float] | None,
    start_label: str,
    path: list[list[float]],
    restrooms: list[dict],
) -> dict | None:
    """Draw the numbered route on a key-free map, with Google Maps links."""
    markers = [
        {**marker, "color": START_COLOR if marker["is_start"] else ROUTE_COLOR}
        for marker in map_markers(route_rows, start, start_label)
    ]
    route_color = ROUTE_COLOR
    if multi_food_tour:
        # Neutral route line, so the colored stops stand out from it.
        route_color = MULTI_ROUTE_COLOR
        stop_markers = [marker for marker in markers if not marker["is_start"]]
        for marker, row in zip(stop_markers, route_rows):
            if row.get(FOOD_COLUMN):
                foods = stop_foods(row)
                marker["title"] += " · " + " + ".join(foods)
                if len(foods) > 1:
                    marker["title"] += f" (★ {len(foods)} of your foods)"
                marker["color"] = rgb(stop_color(row))
                if len(foods) > 1:
                    marker["ring"] = rgb(MULTI_FOOD_RING)
    for marker in markers:
        marker.setdefault("ring", [255, 255, 255])
    view = map_view(
        [(row["latitude"], row["longitude"]) for row in markers]
        + [(latitude, longitude) for longitude, latitude in path]
        + [(row["latitude"], row["longitude"]) for row in restrooms]
    )
    layers = [
        pdk.Layer(
            "PathLayer",
            data=[{"path": path}],
            get_path="path",
            get_color=route_color,
            width_min_pixels=4,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            id="tour-stops",
            data=markers,
            get_position=["longitude", "latitude"],
            get_fill_color="color",
            get_line_color="ring",
            stroked=True,
            line_width_min_pixels=3 if multi_food_tour else 2,
            get_radius=25,
            radius_min_pixels=13,
            pickable=True,
        ),
        pdk.Layer(
            "TextLayer",
            data=markers,
            get_position=["longitude", "latitude"],
            get_text="label",
            get_size=14,
            get_color=[255, 255, 255],
            get_text_anchor=pdk.types.String("middle"),
            get_alignment_baseline=pdk.types.String("center"),
        ),
    ]
    if restrooms:
        pin = b64encode((APP_DIR / "assets" / "restroom-pin.png").read_bytes()).decode("ascii")
        icon = {
            "url": f"data:image/png;base64,{pin}",
            "width": 64,
            "height": 72,
            "anchorY": 69,
        }
        layers.append(
            pdk.Layer(
                "IconLayer",
                id="public-restrooms",
                data=[
                    {
                        **restroom,
                        **{field: escape(restroom[field]) for field in ("title", "address", "leg")},
                        **(
                            {"leg": escape(f"{restroom['leg']} · {restroom['near']}")}
                            if restroom.get("near")
                            else {}
                        ),
                        "icon": icon,
                    }
                    for restroom in restrooms
                ],
                get_icon="icon",
                get_position=["longitude", "latitude"],
                get_size=24,
                # PyDeck treats bare strings as data accessors.
                size_units=pdk.types.String("pixels"),
                size_max_pixels=24,
                pickable=True,
            )
        )

    event = st.pydeck_chart(
        pdk.Deck(
            layers=layers,
            initial_view_state=pdk.ViewState(**view),
            map_provider="carto",
            map_style=CARTO_VOYAGER_STYLE,
            tooltip={"html": "<b>{title}</b><br/>{address}<br/>{leg}"},
        ),
        key="tour_map",
        on_select="rerun" if restrooms else "ignore",
        alt="Walking tour map with numbered food stops and optional public restroom pins",
    )

    links = google_maps_walking_urls(route_rows, start)
    if len(links) == 1:
        st.link_button("Open walking route in Google Maps", links[0])
    else:
        link_columns = st.columns(len(links))
        for part, (column, link) in enumerate(zip(link_columns, links), start=1):
            column.link_button(
                f"Open part {part} of {len(links)} in Google Maps", link
            )
        st.caption(
            f"Google Maps links hold up to {GOOGLE_MAPS_MAX_POINTS} points, "
            f"so the route is split into {len(links)} links. Each part starts "
            f"where the previous one ended."
        )

    if restrooms:
        selected = event["selection"]["objects"].get("public-restrooms", [])
        if selected:
            return next((row for row in restrooms if row["id"] == selected[0]["id"]), None)
    return None


def heading_with_tip(text: str, level: int = 3, target=None, **tip) -> None:
    """A heading followed by the check-before-you-go warning icon."""
    (target or st).markdown(
        f"{'#' * level} {escape(text)} {care_notes.tip_html(**tip)}",
        unsafe_allow_html=True,
    )


def show_restroom_details(restroom: dict) -> None:
    with st.container(border=True, key="restroom-details"):
        st.text(restroom["title"])
        if restroom["address"]:
            st.text(restroom["address"])
        st.text(restroom["leg"])
        if restroom.get("near"):
            st.text(restroom["near"].capitalize())
        st.text(
            f"Posted hours: {restroom['hours']}\n"
            f"Access: {restroom['accessibility']}\n"
            f"Fee: {restroom['fee']}"
        )
        query = urlencode({
            "api": 1,
            "destination": f"{restroom['latitude']},{restroom['longitude']}",
            "travelmode": "walking",
        })
        st.link_button("Walking directions", f"https://www.google.com/maps/dir/?{query}")
        st.caption(care_notes.RESTROOM_NOTE)
        source_label = restroom.get("source_label", "Check hours and entrance details")
        st.markdown(f"[{source_label}]({restroom['source']})")


def load_review_highlights(review_file, rows: list[dict], food: str) -> None:
    """Stream the review file once for stops not yet summarized this session.

    Each stop is summarized for its own food, so a tour of several foods
    still reads the file only once.
    """
    cache = st.session_state.setdefault("review_highlights", {})
    missing: dict[str, list[str]] = {}
    for row in rows:
        stop_food = row_food(row, food)
        if (review_file.file_id, stop_food, row["business_id"]) not in cache:
            missing.setdefault(stop_food, []).append(row["business_id"])
    if not missing:
        return
    with st.spinner(
        "Reading the review file for these stops (this can take a minute)..."
    ):
        found = collect_reviews_by_food(review_file, missing)
    for stop_food, reviews_by_id in found.items():
        for business_id, reviews in reviews_by_id.items():
            cache[(review_file.file_id, stop_food, business_id)] = (
                summarize_food_reviews(reviews, stop_food)
            )


def cached_review_highlights(review_file, business_id: str, food: str):
    if review_file is None:
        return None
    return st.session_state.get("review_highlights", {}).get(
        (review_file.file_id, food, business_id)
    )


def show_review_highlights(summary, food: str) -> None:
    """Common words and representative quotes about the food, if loaded."""
    if summary is None:
        return
    st.markdown("**What reviewers say**")
    if not summary["review_count"]:
        st.caption(f"No reviews in the uploaded file mention its {food}.")
        return
    share = summary["positive_share"] or 0
    lines = [
        f"From {summary['review_count']:,} reviews that mention its {food} "
        f"({share:.0%} gave 4-5 stars)."
    ]
    if summary["themes"]:
        themes = ", ".join(
            f"*{word}* ({count:,})" for word, count in summary["themes"]
        )
        lines.append(f"Words reviewers use most often with it: {themes}.")
    st.markdown("  \n".join(lines))
    for icon, field in (("👍", "praise"), ("👎", "critiques")):
        for quote in summary.get(field, ()):
            st.markdown(
                f"> {icon} “{quote['text']}” "
                f"({quote['stars']:.0f}★, {quote['date']})"
            )


def show_stop_details(
    route_rows: list[dict],
    skipped: list[dict],
    rank_by_id: dict[str, int],
    total_matches,
    food: str,
    restaurants_by_id: dict[str, dict],
    planned_window: tuple | None,
    distance_start_label: str | None,
    review_file,
    compact_highlights: dict,
    weather: tour_weather.DayWeather | None = None,
) -> None:
    """One card per stop, numbered like the map, then stops left off the map."""
    tour = route_rows + skipped
    if planned_window is not None:
        weekday, window_start, window_end, minutes = planned_window
        visits = planned_visits(route_rows, weekday, window_start, window_end, minutes)
    else:
        weekday = window_start = window_end = minutes = None
        visits = [None] * len(route_rows)

    st.caption(
        "Each card's number matches its marker on the map. Why each stop was "
        "picked comes from its ranking scores; hours and addresses come from "
        "the Yelp Open Dataset snapshot, so check before you go."
    )
    missing_highlights = [
        row
        for row in tour
        if not is_custom(row)
        and row["business_id"] not in compact_highlights.get(row_food(row, food), {})
    ]
    if missing_highlights:
        if review_file is None:
            st.info(
                "Some stops have no review highlights. On Instructions, upload a "
                "compact highlights JSON that covers these stops or the full review JSONL."
            )
        elif st.button("Summarize reviews for uncovered stops", type="primary"):
            load_review_highlights(review_file, missing_highlights, food)

    cards = [
        (position, row, visit, True)
        for position, (row, visit) in enumerate(zip(route_rows, visits), start=1)
    ]
    cards += [(None, row, None, False) for row in skipped]
    for position, row, visit, scheduled in cards:
        restaurant = restaurants_by_id.get(row["business_id"], {})
        address = full_address(row, restaurant)
        with st.container(border=True):
            heading = (
                f"{position}. {row['name']}"
                if scheduled
                else f"{row['name']} (not on the map)"
            )
            st.markdown(f"#### {heading}")
            if multi_food_tour:
                st.html(
                    '<div class="stop-food-tags">'
                    + stop_food_tags_html(row, "stop-food-tag")
                    + "</div>"
                )
            info_column, why_column = st.columns([2, 3], gap="large")
            with info_column:
                st.markdown(f"📍 {address or 'Address unavailable'}")
                st.link_button("Open in Google Maps", google_maps_place_url(row, address))
                hours_lines = [
                    f"**{day}: {hours}**" if day == weekday else f"{day}: {hours}"
                    for day, hours in row_weekly_hours(row)
                ]
                st.markdown(
                    "**Hours**"
                    + care_notes.tip_html(label="Check hours and access", align="start")
                    + "  \n"
                    + "  \n".join(hours_lines),
                    unsafe_allow_html=True,
                )
            with why_column:
                for note in timing_notes(
                    row,
                    visit,
                    scheduled=scheduled,
                    position=position or 0,
                    weekday=weekday,
                    start_time=window_start,
                    end_time=window_end,
                    minutes_per_stop=minutes,
                    restaurant=restaurant,
                ):
                    (st.warning if note.level == WARNING else st.info)(note.text)
                forecast = tour_weather.stop_weather(
                    weather, visit.arrival if visit is not None else None
                )
                if forecast:
                    hour = weather.at(visit.arrival)
                    stormy = (hour.code or 0) >= 95 or (hour.rain_chance or 0) >= 50
                    (st.warning if stormy else st.markdown)(f"**{forecast}**")
                st.markdown("**Why this stop**")
                reasons = why_picked(
                    row,
                    rank_by_id.get(row["business_id"], 0),
                    total_matches,
                    food,
                    tour,
                    distance_start_label,
                )
                st.markdown("\n".join(f"- {reason}" for reason in reasons))
                stop_food = row_food(row, food)
                business_id = row["business_id"]
                summary = compact_highlights.get(stop_food, {}).get(business_id)
                show_review_highlights(
                    summary or cached_review_highlights(review_file, business_id, stop_food),
                    stop_food,
                )


def show_plan_exports(
    plan_inputs: dict,
    tour_date: date | None = None,
    weather: tour_weather.DayWeather | None = None,
) -> None:
    """Downloads (PDF, Word, calendar) and a mailto link for the tour plan.

    ``tour_date`` is the date set on the planner; without one the person
    picks a date here.
    """
    planned_window = plan_inputs["planned_window"]
    heading_with_tip("Take your plan with you", align="start")
    st.caption(
        "Save the plan as a PDF or Word file, add each stop to your calendar, "
        "or email it to yourself. Everything is made right here in the app: "
        "no account or sign-in needed."
    )
    date_column, time_column = st.columns(2)
    if tour_date is None:
        visit_date = date_column.date_input(
            "Tour date",
            value=date.today(),
            min_value=date.today(),
            format="MM/DD/YYYY",
            key="export_tour_date",
        )
    else:
        visit_date = tour_date
        st.caption(
            f"Tour date: {visit_date:%A, %B} {visit_date.day}, {visit_date.year}, "
            "as set on the planner."
        )
    start = time(12, 0)
    if planned_window is None:
        start = time_column.selectbox(
            "Start time",
            VISIT_TIMES[:-1],
            index=VISIT_TIMES.index(start),
            format_func=format_visit_time,
            key="export_start_time",
        )
        st.caption(
            f"No visit date and time is set, so suggested times allow "
            f"{plan_inputs['minutes_per_stop']} minutes at each stop plus the "
            "walk to the next. Turn on \"Filter by planned visit date and time\" on the "
            "planner to schedule around opening hours."
        )
    plan = plan_export.build_tour_plan(
        **plan_inputs, start_time=start, visit_date=visit_date, weather=weather
    )
    stem = plan_export.file_stem(plan)

    pdf_column, word_column, calendar_column = st.columns(3)
    pdf_column.download_button(
        "Download PDF",
        plan_export.plan_pdf(plan),
        file_name=f"{stem}.pdf",
        mime="application/pdf",
        icon=":material/picture_as_pdf:",
        width="stretch",
        on_click="ignore",
    )
    word_column.download_button(
        "Download Word",
        plan_export.plan_docx(plan),
        file_name=f"{stem}.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        icon=":material/description:",
        width="stretch",
        on_click="ignore",
    )
    calendar_column.download_button(
        "Add to calendar (.ics)",
        plan_export.plan_ics(plan, visit_date),
        file_name=f"{stem}.ics",
        mime="text/calendar",
        icon=":material/calendar_add_on:",
        width="stretch",
        on_click="ignore",
    )
    st.caption(
        "The calendar file opens in Google Calendar, Apple Calendar, or "
        "Outlook with one event per stop, in Philadelphia time."
    )

    with st.container(border=True):
        st.markdown("**Email it to yourself**")
        email_column, button_column = st.columns([3, 2], vertical_alignment="bottom")
        address = email_column.text_input(
            "Your email (optional)",
            key="export_email",
            placeholder="you@example.com",
            help="Only fills in the To line of the draft. The app doesn't send or store it.",
        )
        button_column.link_button(
            "Open an email draft",
            plan_export.mailto_url(plan, address),
            icon=":material/mail:",
            width="stretch",
        )
        st.caption(
            "Opens your own mail app with the plan in a new message, ready to "
            "send. Long plans are shortened to fit, so attach the PDF for "
            "every detail."
        )


def show_model_explained(
    ranked_by_food: dict[str, list[dict]],
    tour_stops: list[dict],
    food: str,
    restaurant_count: int,
    food_sentiment: list[dict],
) -> None:
    """Data source, model, score formula, and design decisions."""
    st.header("5. Model explained")
    st.caption(
        "How Philly Food Forays turns Yelp reviews into a walking tour, written "
        "for readers comfortable with basic statistics and machine learning."
    )
    food_mentions = sum(int(row["matched_reviews"]) for row in food_sentiment)
    st.html(model_explained.glance_html(restaurant_count, len(food_sentiment), food_mentions))
    st.html(model_explained.data_source_html())
    with st.expander("Cite the dataset (BibTeX)"):
        st.code(model_explained.BIBTEX, language="latex")
    st.html(model_explained.pipeline_html())
    st.html(model_explained.sentiment_html())
    st.html(model_explained.ranking_intro_html())
    with st.container(key="model-formula"):
        st.latex(model_explained.SCORE_LATEX)
    priors = {
        name: model_explained.prior_positive_share(rows)
        for name, rows in ranked_by_food.items()
    }
    st.html(
        model_explained.ranking_terms_html(
            priors if len(priors) > 1 else next(iter(priors.values()), None), food
        )
    )
    # Volume terms are scaled within each food's own pool.
    components = {
        (name, item["business_id"]): {**item, "food": name}
        for name, rows in ranked_by_food.items()
        for item in model_explained.score_components(rows)
    }
    first_food = next(iter(ranked_by_food), food)
    st.html(
        model_explained.breakdown_html(
            [
                components[key]
                for row in tour_stops
                if (key := (row_food(row, first_food), row["business_id"])) in components
            ],
            food,
        )
    )
    st.html(model_explained.decisions_html())
    st.html(model_explained.limitations_html())


st.set_page_config(
    page_title="Philly Food Forays",
    page_icon="🥨",
    layout="wide",
)

st.html(APP_DIR / "assets" / "theme.css")

restaurant_upload = st.session_state.get("restaurant_upload")
review_upload = st.session_state.get("review_upload")
sentiment_upload = st.session_state.get("sentiment_upload")
restaurants, restaurant_error = load_session_dataset(
    restaurant_upload, load_restaurants, "parsed_restaurants"
)
food_sentiment, sentiment_error = load_session_dataset(
    sentiment_upload, load_food_sentiment, "parsed_food_sentiment"
)
compact_highlights, highlights_error = load_session_dataset(
    st.session_state.get("highlights_upload"), load_compact_review_highlights, "parsed_highlights"
)
ready = restaurants is not None and food_sentiment is not None
active_step = st.session_state.get("active_step", 0) if ready else 0
st.session_state["active_step"] = active_step

with st.container(key="tour-step-bar"):
    for step, column in enumerate(st.columns(len(STEP_LABELS), gap="small")):
        column.button(
            STEP_LABELS[step],
            key=f"step_{step}",
            type="primary" if step == active_step else "secondary",
            disabled=step > 0 and not ready,
            width="stretch",
            on_click=change_step,
            args=(step,),
        )

# Keep the upload and filter widgets mounted to retain their session state.
# Hide the inactive panel visually and from the accessibility tree.
if active_step != 0:
    st.html("<style>.st-key-instructions-panel { display: none; }</style>")
if active_step != 1:
    st.html("<style>.st-key-planning-panel { display: none; }</style>")

with st.container(key="tour-page-layout"):
    left_rail, content, right_rail = st.columns([1, 8, 1], gap="small")
    if active_step > 0:
        left_rail.button(
            (
                "← Instructions",
                "← Edit filters",
                "← Back to map",
                "← Stop details",
                "← Details & stats",
            )[
                active_step - 1
            ],
            key="previous_step",
            width="stretch",
            on_click=change_step,
            args=(active_step - 1,),
        )
    if active_step < LAST_STEP:
        right_rail.button(
            (
                "Start planning →",
                "View map →",
                "Stop details →",
                "Details & stats →",
                "Model explained →",
            )[
                active_step
            ],
            key="next_step",
            width="stretch",
            type="primary",
            disabled=not ready,
            on_click=change_step,
            args=(active_step + 1,),
        )

with content, st.container(key="instructions-panel"):
    if active_step == 0:
        bell_image = b64encode((APP_DIR / "assets" / "liberty-bell.webp").read_bytes()).decode("ascii")
        st.html(
            f"""
            <div class="food-forays-hero">
              <img src="data:image/webp;base64,{bell_image}" alt="" class="food-forays-bell">
              <div class="food-forays-intro">
                <h1>Philly Food Forays</h1>
                <p>Find Philly’s signature foods and turn your favorite stops into a walking tour.</p>
              </div>
            </div>
            """
        )

    st.header("Instructions")
    st.markdown(
        "1. **Plan your tour.** Pick a Philly food, or turn on **Select multiple** to mix several, "
        "and set your visit, distance, and stop preferences, "
        "then remove picks or add alternates to make the tour your own. "
        "A newer spot that's missing from the 2022 Yelp data? Add it yourself.\n"
        "2. **Preview the map.** Explore the walking route, reorder, remove, or add stops, "
        "and return to the planner to adjust it. Every later step follows your edits.\n"
        "3. **Stop details.** See each numbered stop's address, hours, why it was picked, "
        "and any timing conflicts with your plan.\n"
        "4. **Details & stats.** Browse restaurant rankings, the itinerary, and review data.\n"
        "5. **Model explained.** See the data source and date, how stops are scored, and why "
        "each tour rule was chosen."
    )
    st.markdown("**Upload the restaurant and food sentiment CSVs to start.**")
    st.caption("Your uploaded files are used only for the active Streamlit session.")

    with st.expander("How to prepare the files", expanded=False):
        st.code(
            "python3 scripts/preprocess_yelp.py \\\n  --businesses yelp_academic_dataset_business.json \\\n  --reviews yelp_academic_dataset_review-001.json",
            language="bash",
        )

    # The uploaders' keys hold the current files in session state before the
    # widgets render, so the expander can stay open until both required files
    # are in and then collapse on the next rerun.
    with st.expander("Upload files here", expanded=not ready):
        upload_column_a, upload_column_b, upload_column_c = st.columns(3)
        with upload_column_a:
            st.file_uploader(
                "Philadelphia restaurant CSV",
                type=["csv"],
                max_upload_size=25,
                key="restaurant_upload",
                help="Expected file: philadelphia_restaurants.csv (approximately 6.35 MB).",
            )
        with upload_column_b:
            st.file_uploader(
                "Philadelphia review JSONL (optional)",
                type=["jsonl"],
                max_upload_size=650,
                key="review_upload",
                help="Full review data for on-demand highlights and review validation.",
            )
        with upload_column_c:
            st.file_uploader(
                "Food sentiment summary CSV",
                type=["csv"],
                max_upload_size=25,
                key="sentiment_upload",
                help="Expected file: food_sentiment.csv, created by build_food_sentiment.py.",
            )
        st.file_uploader(
            "Compact review highlights JSON (optional)",
            type=["json"],
            max_upload_size=5,
            key="highlights_upload",
            help="Upload review_highlights.json to show summaries for covered stops.",
        )
        if highlights_error:
            st.warning(highlights_error)
    if restaurant_error or sentiment_error:
        for error in (restaurant_error, sentiment_error):
            if error:
                st.error(error)
    elif ready:
        st.success("Required files are ready. Select Start planning or Step 1.")

if not ready:
    st.stop()

with content, st.container(key="planning-panel"):
    st.header("1. Plan your tour")
    with st.container(border=True):
        st.markdown("**Tune your search**")
        st.caption(
            "Pick a food, or several, then adjust the filters. Matches update "
            "as you go."
        )

        basics_food, basics_reviews, basics_toggles = st.columns([2, 2, 1.6])
        with basics_food:
            if st.session_state.get("multi_food"):
                selected_foods = st.multiselect(
                    "Which Philadelphia foods?",
                    FOOD_CHOICES,
                    key="selected_foods",
                    placeholder="Choose one or more foods",
                    help=(
                        "The tour takes turns between your foods, best spots "
                        "first, in the order you pick them."
                    ),
                )
            else:
                selected_foods = [
                    st.selectbox(
                        "Which Philadelphia food?", FOOD_CHOICES, key="selected_food"
                    )
                ]
            st.toggle(
                "Select multiple",
                key="multi_food",
                on_change=sync_food_choice,
                help="Mix several foods, such as cheesesteaks and water ice, on one tour.",
            )
        multi_food_tour = len(selected_foods) > 1
        selected_food = foods_label(selected_foods) or "food"
        minimum_mentions = basics_reviews.slider(
            "Minimum matching food reviews", 1, 100, 5
        )
        with basics_toggles:
            open_only = st.toggle("Show only businesses marked open", value=True)
            one_per_chain = st.toggle(
                "Show one location per chain",
                value=True,
                help=(
                    "Chains such as Wawa appear once, using the location closest "
                    "to the other top-ranked spots."
                ),
            )

    st.markdown("**Optional filters**")
    visit_panel, planner_distance_panel = st.columns(2)
    with visit_panel, st.container(border=True, key="visit-filters"):
        if st.session_state.pop("turn_on_visit_filter", False):
            st.session_state["filter_by_visit"] = True
        filter_by_visit = st.toggle(
            "Filter by planned visit date and time", value=False, key="filter_by_visit"
        )
        visit_date = st.date_input(
            "Date visiting",
            value=date.today(),
            min_value=date.today(),
            max_value=date.today().replace(year=date.today().year + 1),
            format="MM/DD/YYYY",
            key="visit_date",
            disabled=not filter_by_visit,
            help=(
                "Opening hours are checked for this day of the week. Within "
                f"{tour_weather.FORECAST_DAYS} days you get a forecast; later "
                "dates show typical weather from past years."
            ),
        )
        visit_day = visit_date.strftime("%A")
        window_mode = st.radio(
            "Plan by",
            [SET_TIMES, TIME_BUDGET],
            horizontal=True,
            key="window_mode",
            disabled=not filter_by_visit,
            help=(
                "Set your own start and end time, or say how many hours you "
                "have and the app suggests when to go."
            ),
        )
        budget_mode = filter_by_visit and window_mode == TIME_BUDGET
        budget_minutes = 0
        window_slot = None
        if window_mode == TIME_BUDGET:
            budget_hours = st.slider(
                "How many hours do you have?",
                1.0, 12.0, 3.0, step=0.5,
                format="%.1f hours",
                key="budget_hours",
                disabled=not filter_by_visit,
            )
            budget_minutes = round(budget_hours * 60)
            # Filled in once the tour is known, with the start times that fit it.
            window_slot = st.container()
            # Until then, rank restaurants open at any point that day.
            visit_start_time = clock_time(EARLIEST_START)
            visit_end_time = clock_time(LATEST_END)
        else:
            visit_column_a, visit_column_b = st.columns(2)
            visit_start_time = visit_column_a.selectbox(
                "Start Time",
                VISIT_TIMES[:-1],
                index=VISIT_TIMES.index(time(12, 0)),
                format_func=format_visit_time,
                disabled=not filter_by_visit,
                key="visit_start",
            )
            end_time_options = [value for value in VISIT_TIMES if value > visit_start_time]
            default_end_time = time(17, 0)
            if default_end_time not in end_time_options:
                default_end_time = end_time_options[-1]
            if st.session_state.get("visit_end") not in end_time_options:
                st.session_state.pop("visit_end", None)
            visit_end_time = visit_column_b.selectbox(
                "End Time",
                end_time_options,
                index=end_time_options.index(default_end_time),
                format_func=format_visit_time,
                disabled=not filter_by_visit,
                key="visit_end",
            )
        minutes_per_stop = st.slider(
            "Minutes at each stop (walking time is added)",
            10,
            120,
            DEFAULT_MINUTES_PER_STOP,
            step=5,
            disabled=not filter_by_visit,
            help=(
                "Time to order, eat and rest at each stop. The walk to the "
                "next stop is added from the street walking route."
            ),
        )
        tour_forecast = tour_date_weather(visit_date) if filter_by_visit else None
        if filter_by_visit and tour_forecast is None:
            st.caption("Weather for this date isn't available right now.")
        if filter_by_visit and not budget_mode:
            for message in fixed_time_conflicts(
                custom_stops(), visit_start_time, visit_end_time, minutes_per_stop
            ):
                st.warning(message)

if active_step == 2:
    heading_with_tip("2. Preview the map", level=2, target=content, align="start")
distance_panel = content if active_step == 2 else planner_distance_panel

with distance_panel, st.container(border=True, key="distance-filters"):
    filter_by_distance = st.toggle(
        "Keep top spots within walking distance",
        value=True,
        key="filter_by_distance",
        help=(
            "On by default, so the tour is walkable. Turn it off to see the "
            "top spots anywhere in the city."
        ),
    )
    distance_mode = st.radio(
        "Measure distance",
        [CLOSE_TOGETHER, NEAR_START],
        horizontal=True,
        key="distance_mode",
        disabled=not filter_by_distance,
        help=(
            "Close to each other: every stop is within the limit of "
            "every other stop. Close to a starting point: every stop "
            "is within the limit of the chosen start."
        ),
    )
    distance_column_a, distance_column_b = st.columns(2)
    max_miles = distance_column_a.slider(
        "Maximum distance (miles)", 0.25, 5.0, 1.0,
        step=0.25,
        key="max_miles",
        disabled=not filter_by_distance,
    )
    max_stops = distance_column_b.slider(
        "Number of stops", 1, 15, 5, key="max_stops"
    )
    start_name = st.selectbox(
        "Starting point",
        [TOP_RANKED_START, *LANDMARKS],
        key="start_name",
        disabled=not (filter_by_distance and distance_mode == NEAR_START),
    )

ranked_by_food = rank_foods(
    restaurants,
    food_sentiment,
    selected_foods,
    minimum_mentions,
    open_only,
    visit_day if filter_by_visit else None,
    visit_start_time if filter_by_visit else None,
    visit_end_time if filter_by_visit else None,
)
# One food: that food's ranking. Several: the foods take turns, best first.
ranked = interleave(ranked_by_food)

filtered = ranked
if filter_by_distance:
    limit_label = f"{max_miles:g} mile" + ("" if max_miles == 1 else "s")
    if distance_mode == CLOSE_TOGETHER and multi_food_tour:
        filtered = select_close_together_by_food(
            ranked_by_food,
            max_miles,
            max_stops,
            group_key=row_chain_key if one_per_chain else None,
        )
        if one_per_chain:
            locations: dict = {}
            for row in ranked:
                locations[row_chain_key(row)] = locations.get(row_chain_key(row), 0) + 1
            filtered = [
                {**row, CHAIN_LOCATIONS_COLUMN: locations.get(row_chain_key(row), 1)}
                for row in filtered
            ]
    elif distance_mode == CLOSE_TOGETHER and one_per_chain:
        filtered = select_close_together_one_per_chain(ranked, max_miles, max_stops)
    elif distance_mode == CLOSE_TOGETHER:
        filtered = select_close_together(ranked, max_miles, max_stops)
    else:
        filtered = filter_near_start(ranked, max_miles, LANDMARKS.get(start_name))
        if one_per_chain:
            filtered = collapse_chains(filtered)
elif one_per_chain:
    filtered = collapse_chains(ranked)

# Restaurants that could join the tour. "Close to each other" keeps only the
# chosen group in ``filtered``, so the wider ranked list supplies alternates.
if filter_by_distance and distance_mode == CLOSE_TOGETHER:
    pool = collapse_chains(ranked) if one_per_chain else ranked
else:
    pool = filtered
# Ranks count within each stop's own food, so they match its score.
rank_by_id = food_ranks(pool)
total_matches = food_counts(pool) if multi_food_tour else len(pool)
edits = tour_edits(edits_key(selected_foods))
tour_stops = apply_edits(filtered[:max_stops], pool, edits)
# Restaurants the person added that aren't in the Yelp data. They skip the
# filters, since the person chose them on purpose.
tour_stops += [
    with_day_hours(row, visit_day if filter_by_visit else None)
    for row in custom_stops()
]
food_coverage = coverage_message(selected_foods, ranked_by_food, tour_stops)
# The walk's starting point, when the person picked one.
route_start = None
route_start_label = ""
if filter_by_distance and distance_mode == NEAR_START and start_name != TOP_RANKED_START:
    route_start = LANDMARKS[start_name]
    route_start_label = start_name
if budget_mode:
    visit_start_time, visit_end_time = choose_budget_window(
        window_slot, tour_stops, visit_day, budget_minutes, minutes_per_stop, route_start
    )
elif window_slot is not None:
    with window_slot:
        st.caption("Turn on the filter above to see the best times to go.")
if active_step == 1:
    with content:
        show_weather_panel(tour_forecast, visit_start_time, visit_end_time)
        if not filter_by_visit and any(fixed_time(row) is not None for row in tour_stops):
            st.info(
                "One of your stops has a set time. Turn on \"Filter by planned visit "
                "date and time\" so the tour is planned around it."
            )
        heading_with_tip("Restaurant preview", align="start")
        st.caption(
            model_explained.score_explainer(
                selected_foods,
                minimum_mentions,
                open_only,
                (
                    (visit_day, None, None)
                    if budget_mode
                    else (
                        visit_day,
                        format_visit_time(visit_start_time),
                        format_visit_time(visit_end_time),
                    )
                )
                if filter_by_visit
                else None,
                filter_by_distance,
            )
        )
        mix = f" ({food_mix(tour_stops, selected_foods)})" if multi_food_tour else ""
        st.caption(
            f"{len(tour_stops):,} tour picks{mix} · {len(filtered):,} matching "
            "restaurants. Remove a pick, or add an alternate or any other match, "
            "to make the tour your own."
        )
        if multi_food_tour:
            st.caption(
                "Your foods take turns on the tour, best spots first."
            )
            st.html(food_legend_html(selected_foods, pool))
        if food_coverage and pool:
            st.warning(food_coverage)
        if not selected_foods:
            st.info("Choose at least one food to see matching restaurants.")
        elif pool or tour_stops:
            show_restaurant_preview(tour_stops, pool, one_per_chain, edits)
        else:
            st.info("No restaurants match your filters.")
        if selected_foods:
            show_custom_stop_adder(selected_foods, filter_by_visit)

route_rows = []
skipped = []
plan = []
walking = None
if tour_stops and active_step >= 2:
    if filter_by_visit:
        if edits.order is None:
            plan = plan_visit_order(
                tour_stops,
                visit_day,
                visit_start_time,
                visit_end_time,
                minutes_per_stop,
                start=route_start,
            )
        else:
            plan = schedule_in_order(
                apply_order(tour_stops, edits.order, route_start),
                visit_day,
                visit_start_time,
                visit_end_time,
                minutes_per_stop,
                start=route_start,
            )
        scheduled = [row for row in plan if row[VISIT_ORDER_COLUMN] is not None]
        skipped = [row for row in plan if row[VISIT_ORDER_COLUMN] is None]
        # The order was planned with estimated walks. Re-time it with the
        # street walking times; if that pushes a stop out of the window, drop
        # it and measure the shorter route again.
        for _attempt in range(5):
            walking = get_walking_route(route_points(scheduled, route_start))
            measured = add_route_legs(scheduled, route_start, walking)
            retimed = schedule_in_order(
                measured,
                visit_day,
                visit_start_time,
                visit_end_time,
                minutes_per_stop,
                start=route_start,
                travel=route_leg_travel(measured, route_start),
            )
            still = [row for row in retimed if row[VISIT_ORDER_COLUMN] is not None]
            dropped = [
                {
                    key: value
                    for key, value in row.items()
                    if key not in (LEG_COLUMN, CUMULATIVE_COLUMN, WALK_MINUTES_COLUMN)
                }
                for row in retimed
                if row[VISIT_ORDER_COLUMN] is None
            ]
            if not dropped:
                scheduled = still
                break
            late_fixed = next(
                (row for row in dropped if fixed_time(row) is not None), None
            )
            ids = [row["business_id"] for row in measured]
            before = (
                [
                    row for row in measured[: ids.index(late_fixed["business_id"])]
                    if fixed_time(row) is None
                ]
                if late_fixed is not None
                else []
            )
            if before:
                # Street walks made a set-time stop late. Keep it, and drop
                # the stop just before it instead.
                give_way = before[-1]
                scheduled = [row for row in measured if row is not give_way]
                skipped = [
                    {
                        key: value
                        for key, value in give_way.items()
                        if key not in (LEG_COLUMN, CUMULATIVE_COLUMN, WALK_MINUTES_COLUMN)
                    }
                    | {VISIT_ORDER_COLUMN: None, ARRIVAL_COLUMN: NOT_IN_WINDOW}
                ] + skipped
                continue
            scheduled = still
            skipped = dropped + skipped
        else:
            walking = get_walking_route(route_points(scheduled, route_start))
        ordered_stops = scheduled
        route_rows = add_route_legs(ordered_stops, route_start, walking)
        table_rows = route_rows + skipped
        table_columns = [
            VISIT_ORDER_COLUMN,
            ARRIVAL_COLUMN,
            "name",
            "address",
            f"{visit_day} hours",
            "recommendation score",
            LEG_COLUMN,
            CUMULATIVE_COLUMN,
        ]
        order_column = VISIT_ORDER_COLUMN
    else:
        if edits.order is None:
            ordered_stops = order_walking_route(tour_stops, route_start)
        else:
            ordered_stops = [
                {**row, WALK_ORDER_COLUMN: position}
                for position, row in enumerate(
                    apply_order(tour_stops, edits.order, route_start), start=1
                )
            ]
        walking = get_walking_route(route_points(ordered_stops, route_start))
        route_rows = add_route_legs(ordered_stops, route_start, walking)
        table_rows = route_rows
        table_columns = [
            WALK_ORDER_COLUMN,
            "name",
            "address",
            "recommendation score",
            LEG_COLUMN,
            CUMULATIVE_COLUMN,
        ]
        order_column = WALK_ORDER_COLUMN

if active_step == 2:
    with content:
        show_restrooms = st.toggle(
            "Show public restrooms", value=True, key="show_public_restrooms"
        )
        if tour_stops:
            show_weather_panel(tour_forecast, visit_start_time, visit_end_time)
        if not pool and not tour_stops:
            st.info("No restaurants match your filters. Select Edit filters to adjust your search.")
        elif not tour_stops:
            st.info("Your tour has no stops. Add one below, or reset to the suggested stops.")
        elif not route_rows:
            st.info("No stops fit the visit window. Select Edit filters to adjust your visit, or change the stops below.")
        if route_rows:
            total_miles = route_rows[-1][CUMULATIVE_COLUMN]
            if walking is not None:
                metric_a, metric_b, _ = st.columns(3)
                metric_a.metric("Total walk", f"{total_miles:.2f} mi")
                metric_b.metric("Walking time", f"{walking.total_minutes:.0f} min")
                path = walking.path
            else:
                st.metric("Total walk (straight line)", f"{total_miles:.2f} mi")
                path = route_path(route_rows, route_start)
            long_walk = long_walk_message(
                total_miles,
                walking.total_minutes if walking is not None else None,
                filter_by_distance,
                straight_line=walking is None,
            )
            if long_walk:
                st.warning(long_walk)
            stop_points = [(float(row["latitude"]), float(row["longitude"])) for row in route_rows]
            restrooms = nearby_restrooms(path, stop_points) if show_restrooms else []
            if restrooms:
                caption = (
                    f"{len(restrooms)} restroom listings along the route or near a stop. "
                    "Select a light-green toilet pin for details. "
                )
                uncovered = stops_without_restroom(restrooms, stop_points)
                if uncovered:
                    numbers = " and ".join(
                        filter(None, [", ".join(map(str, uncovered[:-1])), str(uncovered[-1])])
                    )
                    caption += (
                        f"Stop{'s' if len(uncovered) > 1 else ''} {numbers} "
                        f"{'have' if len(uncovered) > 1 else 'has'} no listing within "
                        f"{RESTROOM_RADIUS_MILES:g} mi, so the closest listing within "
                        f"{NEAREST_RESTROOM_MAX_MILES:g} mi is shown if there is one. "
                    )
                st.caption(
                    caption
                    + "Community-mapped listings © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)."
                    + care_notes.tip_html(
                        care_notes.RESTROOM_NOTE, "About restrooms and access", align="start up"
                    ),
                    unsafe_allow_html=True,
                )
            elif show_restrooms:
                st.caption(
                    f"No listed public restrooms within {RESTROOM_RADIUS_MILES:g} mi of this "
                    f"route or {NEAREST_RESTROOM_MAX_MILES:g} mi of any stop."
                    + care_notes.tip_html(
                        care_notes.RESTROOM_NOTE, "About restrooms and access", align="start up"
                    ),
                    unsafe_allow_html=True,
                )
            map_panel, stops_panel = st.columns([3, 1], gap="medium")
            with map_panel:
                selected_restroom = show_tour_map(
                    route_rows, route_start, route_start_label, path, restrooms
                )
            with stops_panel:
                if selected_restroom:
                    show_restroom_details(selected_restroom)
                heading_with_tip("Stops", align="end")
                if multi_food_tour:
                    st.html(
                        food_legend_html(selected_foods, route_rows)
                        + '<ol class="map-stop-list">'
                        + "".join(
                            f'<li>{number_badge_html(row, row[order_column])}'
                            f'<span><span class="tour-row-sr">{row[order_column]}. </span>'
                            f'{escape(row["name"])}<br>'
                            f'<small>{escape(" + ".join(stop_foods(row)))}'
                            + (" · ★ several foods" if serves_several(row) else "")
                            + "</small></span></li>"
                            for row in route_rows
                        )
                        + "</ol>"
                    )
                else:
                    for row in route_rows:
                        st.text(f"{row[order_column]}. {row['name']}")
            if walking is not None:
                st.caption(
                    "The map line, miles, and minutes follow walkable streets and "
                    "paths from OpenStreetMap, routed by the free FOSSGIS OSRM "
                    "service (routing.openstreetmap.de). Times assume a steady "
                    "walking pace and leave out time spent eating. The Google Maps "
                    "link opens the same stops in the same order, with Google's "
                    "own directions."
                )
            elif len(route_points(route_rows, route_start)) > 1:
                st.info(
                    "Street walking routes are unavailable right now (the free "
                    "routing service didn't respond), so the map shows straight "
                    "lines between stops and visit times use an estimate. Real "
                    "walks are usually 20-40% longer. The app tries the service "
                    "again in a few minutes. "
                    "The Google Maps link still gives turn-by-turn walking "
                    "directions."
                )
        if pool or tour_stops:
            with st.container(border=True, key="tour-list-editor"):
                show_stop_editor(
                    route_rows + skipped,
                    VISIT_ORDER_COLUMN if filter_by_visit else WALK_ORDER_COLUMN,
                    addable_restaurants(tour_stops, pool, one_per_chain),
                    edits,
                )

if active_step == STOP_DETAILS_STEP:
    with content:
        heading_with_tip("3. Stop details", level=2, align="start")
        show_weather_panel(tour_forecast, visit_start_time, visit_end_time)
        if not tour_stops:
            st.info(
                "Your tour has no stops. Select Back to map or Plan your tour "
                "to adjust your search or add stops."
            )
        else:
            if filter_by_visit:
                unscheduled = unscheduled_message(plan)
                if unscheduled:
                    st.warning(unscheduled)
            if filter_by_distance and distance_mode == CLOSE_TOGETHER:
                shortfall = stop_shortfall_message(max_stops, len(filtered))
                if shortfall:
                    st.warning(shortfall)
            if food_coverage:
                st.warning(food_coverage)
            if multi_food_tour:
                st.html(food_legend_html(selected_foods, route_rows + skipped))
            if not edits.is_empty:
                st.caption(f"Showing your edited tour ({edits.summary()}).")
            show_stop_details(
                route_rows,
                skipped,
                rank_by_id,
                total_matches,
                selected_food,
                {row["business_id"]: row for row in restaurants},
                (
                    (visit_day, visit_start_time, visit_end_time, minutes_per_stop)
                    if filter_by_visit
                    else None
                ),
                (
                    ("the top-ranked restaurant" if start_name == TOP_RANKED_START else start_name)
                    if filter_by_distance and distance_mode == NEAR_START
                    else None
                ),
                review_upload,
                compact_highlights or {},
                tour_forecast,
            )
            if route_rows or skipped:
                planned_window = (
                    (visit_day, visit_start_time, visit_end_time, minutes_per_stop)
                    if filter_by_visit
                    else None
                )
                plan_inputs = dict(
                    route_rows=route_rows,
                    skipped=skipped,
                    rank_by_id=rank_by_id,
                    total_matches=total_matches,
                    food=selected_food,
                    restaurants_by_id={row["business_id"]: row for row in restaurants},
                    planned_window=planned_window,
                    distance_start_label=(
                        ("the top-ranked restaurant" if start_name == TOP_RANKED_START else start_name)
                        if filter_by_distance and distance_mode == NEAR_START
                        else None
                    ),
                    route_start_label=route_start_label,
                    directions_urls=google_maps_walking_urls(route_rows, route_start),
                    minutes_per_stop=minutes_per_stop,
                )
                show_plan_exports(
                    plan_inputs,
                    visit_date if filter_by_visit else None,
                    tour_forecast,
                )

if active_step == STATS_STEP:
    with content:
        st.header("4. Details & stats")
        open_count = sum(row.get("is_open") == "1" for row in restaurants)
        metric_a, metric_b, metric_c = st.columns(3)
        metric_a.metric("Restaurants", f"{len(restaurants):,}")
        metric_b.metric("Marked open", f"{open_count:,}")
        metric_c.metric("Uploaded size", f"{restaurant_upload.size / 1_000_000:.1f} MB")

        st.subheader("Restaurant rankings")
        st.caption(f"Showing {len(filtered):,} matching restaurants")
        if multi_food_tour:
            per_food = food_counts(filtered)
            st.caption(
                "By food: "
                + " · ".join(f"{per_food.get(name, 0):,} {name}" for name in selected_foods)
                + ". Each food is ranked on its own, and the list takes turns "
                "between them. A restaurant that matches several of your foods "
                f"is listed once; '{OTHER_FOODS_COLUMN}' names the others."
            )
        chain_count = merged_chain_count(filtered) if one_per_chain else 0
        if chain_count:
            chain_label = "1 chain is shown once" if chain_count == 1 else (
                f"{chain_count:,} chains are shown once each"
            )
            st.caption(
                f"{chain_label}, using "
                f"the location closest to the other top spots (see the "
                f"'{CHAIN_LOCATIONS_COLUMN}' column). A chain keeps the rank of its "
                f"best-reviewed location; the row shows the chosen location's own "
                f"scores."
            )
        if filter_by_distance and filtered:
            if distance_mode == CLOSE_TOGETHER:
                st.caption(
                    f"Each of the top {ANCHOR_CANDIDATES} restaurants was tried as "
                    "the first stop, "
                    + (
                        "with your foods taking turns, each food's best spots first"
                        if multi_food_tour
                        else "adding spots in ranking order"
                    )
                    + f" and keeping each one only if it is within {limit_label} of "
                    "every spot already chosen. The group with the highest combined "
                    "score is shown"
                    + (", covering as many of your foods as possible" if multi_food_tour else "")
                    + f". The farthest two stops are {max_pairwise_miles(filtered):.2f} "
                    "miles apart. Distances are straight-line from the first stop listed; "
                    "walking routes are usually 20-40% longer."
                )
            else:
                farthest = max(row[DISTANCE_COLUMN] for row in filtered)
                start_label = (
                    "the top-ranked restaurant"
                    if start_name == TOP_RANKED_START
                    else start_name
                )
                st.caption(
                    f"Restaurants within {limit_label} (straight line) of "
                    f"{start_label}. "
                    f"The farthest is {farthest:.2f} miles away; walking routes are "
                    f"usually 20-40% longer."
                )
        elif filter_by_distance and ranked:
            st.warning("No restaurants fit within that distance. Try a larger limit.")
        if filter_by_distance and distance_mode == CLOSE_TOGETHER:
            shortfall = stop_shortfall_message(max_stops, len(filtered))
            if shortfall:
                st.warning(shortfall)
        if filter_by_visit:
            st.caption(
                "Restaurants qualify if they are open at any point in the selected "
                "window. Hours come from the Yelp Open Dataset; businesses with "
                "missing hours are excluded."
            )
        ranking_rows = filtered[:500]
        if multi_food_tour:
            # Show each restaurant's food right after its name.
            ranking_rows = [
                {
                    "name": row["name"],
                    FOOD_COLUMN: row.get(FOOD_COLUMN),
                    OTHER_FOODS_COLUMN: row.get(OTHER_FOODS_COLUMN),
                    **row,
                }
                for row in ranking_rows
            ]
        st.dataframe(
            ranking_rows,
            width="stretch",
            hide_index=True,
            column_config={
                "food positive sentiment": st.column_config.NumberColumn(format="percent"),
                "volume-adjusted sentiment": st.column_config.NumberColumn(format="percent"),
                FOOD_REVIEW_SHARE_COLUMN: st.column_config.NumberColumn(format="percent"),
                "food review stars": st.column_config.NumberColumn(format="%.2f"),
                DISTANCE_COLUMN: st.column_config.NumberColumn(format="%.2f mi"),
                HOURS_JSON_COLUMN: None,
                "business_id": None,
                **(
                    {}
                    if multi_food_tour
                    else {FOOD_COLUMN: None, OTHER_FOODS_COLUMN: None}
                ),
            },
        )
        st.caption(
            f"Recommendation score: {SENTIMENT_WEIGHT:.0%} volume-adjusted food "
            f"sentiment, {FOOD_REVIEW_VOLUME_WEIGHT:.0%} food-specific review "
            f"volume, and {FOOD_SPECIALTY_WEIGHT:.0%} food specialty (full credit "
            f"once {SPECIALTY_FULL_SHARE:.0%} of a place's reviews mention the food)."
        )

        if route_rows or skipped:
            st.subheader("Tour itinerary")
            if not edits.is_empty:
                st.caption(f"Your edited tour ({edits.summary()}).")
            if walking is not None:
                table_columns.insert(table_columns.index(CUMULATIVE_COLUMN), WALK_MINUTES_COLUMN)
            if any(DISTANCE_COLUMN in row for row in table_rows):
                table_columns.append(DISTANCE_COLUMN)
            if multi_food_tour:
                table_columns.insert(table_columns.index("name") + 1, FOOD_COLUMN)

            st.dataframe(
                [{column: row.get(column) for column in table_columns} for row in table_rows],
                width="stretch",
                hide_index=True,
                column_config={
                    order_column: st.column_config.NumberColumn(format="%d"),
                    LEG_COLUMN: st.column_config.NumberColumn(format="%.2f mi"),
                    CUMULATIVE_COLUMN: st.column_config.NumberColumn(format="%.2f mi"),
                    WALK_MINUTES_COLUMN: st.column_config.NumberColumn(format="%d min"),
                    DISTANCE_COLUMN: st.column_config.NumberColumn(format="%.2f mi"),
                },
            )
            start_note = (
                f" The walk starts at {route_start_label}." if route_start else ""
            )
            if edits.order is not None:
                st.caption(
                    "Stops follow the order you set on the map step."
                    + (
                        " Each stop is reached at the first open moment after the "
                        "previous visit; stops that can't be reached before they "
                        "close or the window ends are listed last."
                        if filter_by_visit
                        else ""
                    )
                    + start_note
                )
                if filter_by_visit and unscheduled_message(plan):
                    st.warning(unscheduled_message(plan))
            elif filter_by_visit:
                st.caption(
                    f"Starting at {format_visit_time(visit_start_time)}, the order "
                    f"fits as many stops as possible while they're open, then keeps "
                    f"walking and waiting for places to open to a minimum, so the "
                    f"route doesn't zigzag across town. Every stop is reached before "
                    f"it closes and before {format_visit_time(visit_end_time)}. "
                    f"Times are approximate.{start_note}"
                )
                unscheduled = unscheduled_message(plan)
                if unscheduled:
                    st.warning(unscheduled)
            else:
                first_step = (
                    f"starts at {route_start_label}"
                    if route_start
                    else "tries each stop as the first one"
                )
                st.caption(
                    f"Stops are ordered to keep the walk short: the app {first_step}, "
                    "walks to the nearest unvisited stop each time, then reverses any "
                    "stretch of the route that makes it shorter. The order is chosen "
                    "with straight-line distances"
                    + ("; the miles shown are along the streets." if walking else ".")
                )
        st.subheader("Review data")
        if review_upload is None:
            st.info(
                "The review file is optional for browsing restaurants. Upload it when "
                "running sentiment analysis or other review-based features."
            )
        else:
            review_key = review_upload.file_id
            if st.button("Validate review file", type="primary"):
                with st.spinner("Streaming and validating the review file..."):
                    try:
                        st.session_state["review_summary"] = summarize_reviews(review_upload)
                        st.session_state["review_summary_key"] = review_key
                    except (DatasetValidationError, UnicodeDecodeError) as error:
                        st.error(str(error))

            if st.session_state.get("review_summary_key") == review_key:
                summary = st.session_state["review_summary"]
                review_a, review_b, review_c = st.columns(3)
                review_a.metric("Reviews", f"{summary['review_count']:,}")
                review_b.metric("Restaurants reviewed", f"{summary['business_count']:,}")
                review_c.metric("Uploaded size", f"{review_upload.size / 1_000_000:.1f} MB")
                st.write("Review star distribution", summary["star_counts"])
                st.dataframe(summary["sample"], width="stretch", hide_index=True)

if active_step == MODEL_STEP:
    with content:
        show_model_explained(
            ranked_by_food,
            (route_rows + skipped) or tour_stops,
            selected_food,
            len(restaurants),
            food_sentiment,
        )
