"""Philadelphia restroom listings and proximity to a tour."""

import json
from functools import lru_cache
from math import cos, radians
from pathlib import Path

from .distance import haversine_miles

PHLUSH_SOURCE = "https://www.phila.gov/programs/philly-phlush/how-to-access-philly-phlush-restrooms/"
VISITOR_CENTER_SOURCE = "https://www.phlvisitorcenter.com/IndependenceVisitorCenter"
RESTROOM_RADIUS_MILES = 0.35
# A stop with nothing inside the radius still gets its closest listing, as
# long as it is within this walk.
NEAREST_RESTROOM_MAX_MILES = 1.0
OSM_RESTROOMS_PATH = Path(__file__).resolve().parents[2] / "data" / "philadelphia_osm_restrooms.json"

# Pins mark approximate facility or venue locations. Entrance notes come from
# the city or venue, and posted hours are informational rather than live status.
PUBLIC_RESTROOMS = (
    {
        "id": "center-city",
        "title": "Philly Phlush · Center City",
        "latitude": 39.9544,
        "longitude": -75.1650,
        "address": "15th and Arch streets, near LOVE Park",
        "leg": "Municipal Services Building, on the side facing LOVE Park.",
        "hours": "Mon–Fri 8 a.m.–10 p.m. · Sat–Sun 8 a.m.–11 p.m. · City holidays 9 a.m.–5 p.m.",
        "accessibility": "Wheelchair accessible · Changing table",
        "fee": "Free",
        "source": PHLUSH_SOURCE,
    },
    {
        "id": "fotterall-square",
        "title": "Philly Phlush · Fotterall Square",
        "latitude": 39.9901,
        "longitude": -75.1507,
        "address": "2400 N. 11th St., off W. Cumberland Street",
        "leg": "Near the mini pitch and basketball court.",
        "hours": "Mon–Fri 10 a.m.–8 p.m. · Sat–Sun 10 a.m.–9 p.m. · City holidays 11 a.m.–3 p.m.",
        "accessibility": "Wheelchair accessible · Changing table",
        "fee": "Free",
        "source": PHLUSH_SOURCE,
    },
    {
        "id": "clark-park",
        "title": "Philly Phlush · Clark Park",
        "latitude": 39.9489,
        "longitude": -75.2090,
        "address": "South 43rd Street and Regent Square",
        "leg": "Near the basketball court.",
        "hours": "Mon–Fri 9 a.m.–9 p.m. · Sat–Sun 9 a.m.–10 p.m. · City holidays 10 a.m.–4 p.m.",
        "accessibility": "Wheelchair accessible · Changing table",
        "fee": "Free",
        "source": PHLUSH_SOURCE,
    },
    {
        "id": "independence-visitor-center",
        "title": "Independence Visitor Center",
        "latitude": 39.9512,
        "longitude": -75.1500,
        "address": "599 Market St.",
        "leg": "Inside the visitor center.",
        "hours": "Venue lists daily 9 a.m.–6 p.m. · Check the source for seasonal hours.",
        "accessibility": "Wheelchair accessible venue",
        "fee": "Free",
        "source": VISITOR_CENTER_SOURCE,
    },
)


@lru_cache(maxsize=1)
def _restroom_listings() -> tuple[dict, ...]:
    """Combine the verified venues with the bundled ODbL snapshot."""
    snapshot = json.loads(OSM_RESTROOMS_PATH.read_text(encoding="utf-8"))
    mapped = []
    for element in snapshot["elements"]:
        lat, lon = element["latitude"], element["longitude"]
        if any(
            haversine_miles(lat, lon, venue["latitude"], venue["longitude"]) < 0.035
            for venue in PUBLIC_RESTROOMS
        ):
            continue
        tags = element["tags"]

        def toilet_tag(name):
            return tags.get(f"toilets:{name}", tags.get(name))

        access = toilet_tag("access")
        access_label = {
            "yes": "Public access mapped",
            "public": "Public access mapped",
            "permissive": "Public access by permission",
        }.get(access, "Public access unconfirmed")
        wheelchair = {"yes": "Wheelchair accessible", "no": "No wheelchair access", "limited": "Limited wheelchair access"}
        accessibility = wheelchair.get(toilet_tag("wheelchair"), "Wheelchair access unknown")
        if toilet_tag("changing_table") == "yes":
            accessibility += " · Changing table mapped"

        kind, osm_id = element["type"], element["id"]
        address = " ".join(
            tags[key] for key in ("addr:housenumber", "addr:street") if key in tags
        )
        mapped.append({
            "id": f"osm-{kind}-{osm_id}",
            "title": tags.get("name") or "Mapped restroom",
            "latitude": lat,
            "longitude": lon,
            "address": address,
            "leg": access_label,
            "hours": toilet_tag("opening_hours") or "Unknown",
            "accessibility": accessibility,
            "fee": {"yes": "Fee required", "no": "Free"}.get(toilet_tag("fee"), "Unknown"),
            "source": f"https://www.openstreetmap.org/{kind}/{osm_id}",
            "source_label": "View OpenStreetMap listing",
        })
    return (*PUBLIC_RESTROOMS, *mapped)


def _distance_to_segment(latitude, longitude, first, last):
    # Scale longitude for the local projection onto this short Philly segment.
    scale = cos(radians(latitude))
    start_lon, start_lat = first
    end_lon, end_lat = last
    dx = (end_lon - start_lon) * scale
    dy = end_lat - start_lat
    squared_length = dx * dx + dy * dy
    fraction = 0.0
    if squared_length:
        projection = ((longitude - start_lon) * scale * dx + (latitude - start_lat) * dy)
        fraction = min(1.0, max(0.0, projection / squared_length))
    return haversine_miles(
        latitude,
        longitude,
        start_lat + fraction * (end_lat - start_lat),
        start_lon + fraction * (end_lon - start_lon),
    )


def _near_route(restroom: dict, segments) -> bool:
    return any(
        _distance_to_segment(restroom["latitude"], restroom["longitude"], first, last)
        <= RESTROOM_RADIUS_MILES
        for first, last in segments
    )


def nearby_restrooms(
    path: list[list[float]], stops: list[tuple[float, float]] | None = None
) -> list[dict]:
    """Find listed restrooms for a tour.

    ``path`` is the route line as ``[longitude, latitude]`` pairs. Listings
    within :data:`RESTROOM_RADIUS_MILES` of the line are included. With
    ``stops`` (``(latitude, longitude)`` in tour order), every stop also gets
    its closest listing when nothing is within the radius of it, up to
    :data:`NEAREST_RESTROOM_MAX_MILES` away, so stops in areas with few
    mapped restrooms aren't left without one. Each listing then gains
    ``nearest_stop`` (1-based tour number), ``miles_to_stop`` and a short
    ``near`` label, and the list is sorted by tour number so pins follow
    the walk.
    """
    if not path:
        return []
    segments = list(zip(path, path[1:])) or [(path[0], path[0])]
    listings = _restroom_listings()
    chosen = [restroom for restroom in listings if _near_route(restroom, segments)]
    if not stops:
        return chosen

    def miles_to(restroom, stop):
        return haversine_miles(restroom["latitude"], restroom["longitude"], *stop)

    chosen_ids = {restroom["id"] for restroom in chosen}
    for stop in stops:
        if any(miles_to(restroom, stop) <= RESTROOM_RADIUS_MILES for restroom in chosen):
            continue
        closest = min(listings, key=lambda restroom: miles_to(restroom, stop), default=None)
        if (
            closest is not None
            and closest["id"] not in chosen_ids
            and miles_to(closest, stop) <= NEAREST_RESTROOM_MAX_MILES
        ):
            chosen.append(closest)
            chosen_ids.add(closest["id"])

    annotated = []
    for restroom in chosen:
        number, stop = min(
            enumerate(stops, start=1), key=lambda item: miles_to(restroom, item[1])
        )
        miles = miles_to(restroom, stop)
        annotated.append({
            **restroom,
            "nearest_stop": number,
            "miles_to_stop": round(miles, 2),
            "near": f"{miles:.2f} mi from stop {number}",
        })
    return sorted(annotated, key=lambda row: (row["nearest_stop"], row["miles_to_stop"]))


def stops_without_restroom(
    restrooms: list[dict], stops: list[tuple[float, float]]
) -> list[int]:
    """Tour numbers (1-based) of stops with no listing within the radius."""
    return [
        number
        for number, (latitude, longitude) in enumerate(stops, start=1)
        if not any(
            haversine_miles(row["latitude"], row["longitude"], latitude, longitude)
            <= RESTROOM_RADIUS_MILES
            for row in restrooms
        )
    ]
