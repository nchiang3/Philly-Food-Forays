"""Content and score breakdowns for the "Model explained" step.

The page is written for a data-science audience: where the data comes from,
how current it is, how the sentiment model and ranking score work, and why
each tour-building rule was chosen. Numbers that come from code (score
weights, the prior strength, thresholds) are read from their modules so the
page cannot drift from the model it describes.
"""

from __future__ import annotations

import math
from html import escape
from collections.abc import Mapping
from typing import Any

from .chains import REFERENCE_COUNT
from .distance import ANCHOR_CANDIDATES
from .multi_food import food_color, foods_label
from .ranking import (
    FOOD_REVIEW_SHARE_COLUMN,
    FOOD_REVIEW_VOLUME_WEIGHT,
    FOOD_SPECIALTY_WEIGHT,
    PRIOR_STRENGTH,
    SENTIMENT_WEIGHT,
    SPECIALTY_FULL_SHARE,
    food_specialty,
)
from .restrooms import NEAREST_RESTROOM_MAX_MILES, RESTROOM_RADIUS_MILES
from .review_highlights import MAX_REVIEWS_PER_BUSINESS
from .hours import format_clock
from .schedule import (
    DEFAULT_MINUTES_PER_STOP,
    EARLIEST_START,
    START_STEP_MINUTES,
    STRAIGHT_LINE_DETOUR,
    WALK_MINUTES_PER_MILE,
)
from .weather import FORECAST_DAYS, HISTORY_YEARS, WINDOW_DAYS


# Measured from the team's copy of the Yelp Open Dataset (the JSON files in
# yelp_dataset.tar are timestamped 2022-01-19) by scanning every review's
# "date" field. The newest review in the full file and in the Philadelphia
# subset is dated 2022-01-19, so the snapshot is effective as of that day.
SNAPSHOT_DATE = "January 19, 2022"
FIRST_REVIEW_DATE = "February 16, 2005"
ALL_REVIEW_COUNT = 6_990_280
PHILLY_REVIEW_COUNT = 708_284
DATASET_URL = "https://www.yelp.com/dataset"

CITATION_TEXT = (
    "Yelp Inc. (2022). <em>Yelp Open Dataset</em> [Data set]. "
    f'Snapshot of January 19, 2022. <a href="{DATASET_URL}">{DATASET_URL}</a>'
)
BIBTEX = f"""@misc{{yelp_open_dataset_2022,
  author       = {{{{Yelp Inc.}}}},
  title        = {{Yelp Open Dataset}},
  year         = {{2022}},
  note         = {{Snapshot of 2022-01-19; reviews dated 2005-02-16 to 2022-01-19}},
  howpublished = {{\\url{{{DATASET_URL}}}}}
}}"""

SCORE_LATEX = (
    r"\text{score} = 100\left("
    rf"{SENTIMENT_WEIGHT:.2f}\,\underbrace{{\frac{{p + k\,\bar{{s}}}}{{n + k}}}}_{{\text{{shrunk sentiment}}}}"
    rf" + {FOOD_REVIEW_VOLUME_WEIGHT:.2f}\,\underbrace{{\frac{{\ln(1+n)}}{{\ln(1+n_{{\max}})}}}}_{{\text{{food volume}}}}"
    rf" + {FOOD_SPECIALTY_WEIGHT:.2f}\,\underbrace{{\min\left(1, \frac{{n/N}}{{{SPECIALTY_FULL_SHARE:g}}}\right)}}_{{\text{{food specialty}}}}"
    r"\right)"
)

SEGMENTS = (
    ("sentiment", "Shrunk food sentiment", SENTIMENT_WEIGHT),
    ("food-volume", "Food review volume", FOOD_REVIEW_VOLUME_WEIGHT),
    ("specialty", "Food specialty", FOOD_SPECIALTY_WEIGHT),
)


def _percent(weight: float) -> str:
    return f"{weight * 100:.0f}%"


def score_components(ranked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split each ranked row's score into its three weighted parts (in points).

    ``ranked`` must be the full output of ``rank_restaurants`` for one search,
    because the food volume term is scaled by the largest count in that pool.
    The three parts add up to the row's recommendation score, up to rounding.
    """
    if not ranked:
        return []
    max_mentions = max(int(row["matching food reviews"]) for row in ranked)

    def log_share(value: int, largest: int) -> float:
        return math.log1p(value) / math.log1p(largest) if largest > 0 else 0.0

    breakdown = []
    for row in ranked:
        parts = {
            "sentiment": 100 * SENTIMENT_WEIGHT * float(row["volume-adjusted sentiment"]),
            "food-volume": 100
            * FOOD_REVIEW_VOLUME_WEIGHT
            * log_share(int(row["matching food reviews"]), max_mentions),
            "specialty": 100
            * FOOD_SPECIALTY_WEIGHT
            * food_specialty(float(row[FOOD_REVIEW_SHARE_COLUMN])),
        }
        breakdown.append(
            {
                "business_id": row.get("business_id"),
                "name": row["name"],
                "score": float(row["recommendation score"]),
                "parts": parts,
            }
        )
    return breakdown


def prior_positive_share(ranked: list[dict[str, Any]]) -> float | None:
    """Pool-wide share of positive food mentions, the shrinkage target."""
    mentions = sum(int(row["matching food reviews"]) for row in ranked)
    if not mentions:
        return None
    positive = sum(
        float(row["food positive sentiment"]) * int(row["matching food reviews"])
        for row in ranked
    )
    return positive / mentions


SNAPSHOT_YEAR = SNAPSHOT_DATE[-4:]


def compact_count(value: int) -> str:
    """Round a count for a headline: 6,159 -> "6.2K", 708,284 -> "708K"."""
    for size, suffix in ((1_000_000, "M"), (1_000, "K")):
        if value >= size:
            scaled = value / size
            text = f"{scaled:.1f}" if scaled < 10 else f"{scaled:.0f}"
            return text.removesuffix(".0") + suffix
    return f"{value:,}"


def glance_html(restaurant_count: int, food_rows: int, food_mentions: int) -> str:
    """Headline tiles: a rounded value, with the exact one on hover or focus."""
    tiles = (
        (SNAPSHOT_YEAR, SNAPSHOT_DATE, "Data effective date (newest review)"),
        (compact_count(PHILLY_REVIEW_COUNT), f"{PHILLY_REVIEW_COUNT:,}",
         "Philadelphia reviews in the snapshot"),
        (compact_count(restaurant_count), f"{restaurant_count:,}",
         "Food businesses in your restaurant file"),
        (compact_count(food_mentions), f"{food_mentions:,}",
         f"Food mentions scored, across {food_rows:,} business-food pairs"),
    )
    cells = "".join(
        f'<div class="mx-tile" tabindex="0">'
        f'<strong aria-hidden="true">{escape(short)}</strong>'
        f'<small class="mx-exact">{escape(exact)}</small>'
        f"<span>{escape(label)}</span></div>"
        for short, exact, label in tiles
    )
    return f'<div class="mx-tiles">{cells}</div>'


def data_source_html() -> str:
    return f"""
<section class="mx-card mx-source">
  <h3>Data source</h3>
  <p class="mx-citation">{CITATION_TEXT}</p>
  <dl class="mx-facts">
    <div><dt>Effective date</dt><dd>{SNAPSHOT_DATE}. That is the date of the newest review in
      the file, and the JSON files in Yelp's download are timestamped the same day.</dd></div>
    <div><dt>Review window</dt><dd>{FIRST_REVIEW_DATE} to {SNAPSHOT_DATE}.
      {ALL_REVIEW_COUNT:,} reviews in total, {PHILLY_REVIEW_COUNT:,} of them for the
      Philadelphia food businesses this app keeps.</dd></div>
    <div><dt>Point-in-time fields</dt><dd>Hours, the open or closed flag, stars and review counts
      describe businesses as of the snapshot, not today. The app says so wherever it shows them.</dd></div>
    <div><dt>Coverage notes</dt><dd>Philadelphia review volume roughly halves in 2020 and 2021
      (pandemic closures), and January 2022 is a partial month. Yelp's open dataset is a subset of
      Yelp's data, not a census of every business or review.</dd></div>
    <div><dt>Terms</dt><dd>Use is governed by the Dataset User Agreement included in Yelp's
      download. Raw and derived Yelp files stay local and are excluded from Git.</dd></div>
  </dl>
</section>
"""


PIPELINE = (
    ("1", "Filter", "Stream Yelp JSON; keep Philadelphia restaurants, bakeries, delis, pretzel and water-ice shops"),
    ("2", "Match foods", "Find the 7 signature foods with aliases and conservative fuzzy matching, then drop comparisons and look-alike dishes"),
    ("3", "Score sentences", "TF-IDF + logistic regression labels each food sentence negative, neutral or positive"),
    ("4", "Aggregate", "Count positive, neutral and negative mentions per business and food"),
    ("5", "Rank", "Shrunk sentiment, log-scaled volume and food specialty give one score per restaurant"),
    ("6", "Build the tour", "Distance, chain, hours and routing rules turn the ranking into a walk, "
     "with your own added stops, set-time stops, an optional \"Hours I have\" window, and the "
     "weather for your date"),
)


def pipeline_html() -> str:
    steps = "".join(
        f'<li><span class="mx-step-number">{number}</span>'
        f"<strong>{escape(title)}</strong><span>{escape(text)}</span></li>"
        for number, title, text in PIPELINE
    )
    return (
        '<section class="mx-card"><h3>Pipeline at a glance</h3>'
        f'<ol class="mx-pipeline" aria-label="Model pipeline">{steps}</ol></section>'
    )


def sentiment_html() -> str:
    return """
<section class="mx-card">
  <h3>Sentiment model</h3>
  <div class="mx-two-column">
    <div>
      <h4>How it works</h4>
      <ul>
        <li><b>Labels.</b> Yelp stars are weak labels: 1-2 stars negative, 3 neutral, 4-5 positive.</li>
        <li><b>Sample.</b> A seeded reservoir sample of up to 20,000 reviews per class (balanced),
          split 80/20 with stratification.</li>
        <li><b>Features.</b> TF-IDF on word unigrams and bigrams, lowercased and accent-stripped,
          <code>min_df=2</code>, capped at 30,000 features.</li>
        <li><b>Classifier.</b> Multinomial logistic regression with balanced class weights.</li>
        <li><b>Result.</b> About 77% accuracy on the balanced held-out set; the script also writes
          per-class precision, recall, F1 and a confusion matrix.</li>
        <li><b>Inference.</b> The model scores only the sentences that mention a food, so a review
          that loves the fries but not the cheesesteak counts against the cheesesteak.</li>
      </ul>
    </div>
    <div>
      <h4>Why this model</h4>
      <ul>
        <li>A strong, well-understood text baseline that trains in minutes on a laptop.</li>
        <li>Coefficients are inspectable, so the words that drive a prediction can be shown.</li>
        <li>Star-derived labels need no hand annotation and are reproducible from the data.</li>
        <li>No hosted model or API key, so the project runs entirely offline and for free.</li>
      </ul>
      <h4>Known caveats</h4>
      <ul>
        <li>Stars rate the whole visit, not one dish, so labels are noisy at the sentence level.</li>
        <li>The model trains on full reviews but predicts on short sentences (a domain shift).</li>
        <li>Neutral is the hardest class; 3-star reviews often mix praise and complaints.</li>
      </ul>
    </div>
  </div>
</section>
"""


def ranking_intro_html() -> str:
    return f"""
<section class="mx-card mx-ranking">
  <h3>Recommendation score</h3>
  <p>Each restaurant that matches the search gets a 0-100 score built from three parts. The
  pool for the prior and the volume maximum is the set of restaurants that pass the current filters
  (food, minimum reviews, open-only and visit window; in "Hours I have" mode, open at any time
  on your date). Stops you add yourself aren't in the Yelp data, so they have no score.</p>
  <div class="mx-weights" role="img" aria-label="Score weights: {_percent(SENTIMENT_WEIGHT)} sentiment, {_percent(FOOD_REVIEW_VOLUME_WEIGHT)} food review volume, {_percent(FOOD_SPECIALTY_WEIGHT)} food specialty">
    {"".join(f'<span class="mx-seg-{key}" style="flex: {weight}">{_percent(weight)} {escape(label)}</span>' for key, label, weight in SEGMENTS)}
  </div>
</section>
"""


def ranking_terms_html(
    prior: float | None | Mapping[str, float | None], food: str
) -> str:
    """Score terms. ``prior`` may map each food of a multi-food tour to its prior."""
    priors = prior if isinstance(prior, Mapping) else {food: prior}
    known = [(name, value) for name, value in priors.items() if value is not None]
    if len(known) == 1:
        prior_text = (
            f"For {escape(known[0][0])} with your current filters, s&#772; is "
            f"about {known[0][1]:.0%}."
        )
    elif known:
        prior_text = (
            "Each food is scored against its own pool. With your current "
            "filters, s&#772; is about "
            + "; ".join(f"{value:.0%} for {escape(name)}" for name, value in known)
            + "."
        )
    else:
        prior_text = ""
    return f"""
<div class="mx-two-column mx-terms">
  <div class="mx-card">
    <h4>Terms</h4>
    <ul>
      <li><i>p</i>: food mentions the model scored positive; <i>n</i>: all food mentions.</li>
      <li><i>s&#772;</i>: positive share across the whole pool (the prior mean). {prior_text}</li>
      <li><i>k</i> = {PRIOR_STRENGTH}: prior strength, in pseudo-reviews.</li>
      <li><i>N</i>: the restaurant's total Yelp reviews, for any food, so <i>n</i>/<i>N</i> is the
        share of its reviews that mention this food.</li>
      <li>The volume maximum is taken over the same pool, so every term runs from 0 to 1.</li>
    </ul>
  </div>
  <div class="mx-card">
    <h4>Why this form</h4>
    <ul>
      <li><b>Shrinkage.</b> A beta-binomial style posterior mean pulls small samples toward the
        pool average. Two glowing mentions cannot beat 300 that are 85% positive.</li>
      <li><b>Sentiment first.</b> The largest weight goes to what reviewers say about the food,
        so a well-loved spot beats a merely famous one.</li>
      <li><b>Log volume.</b> Rewards credible evidence with diminishing returns, so the busiest
        place does not win on size alone.</li>
      <li><b>Food specialty.</b> Full credit once {_percent(SPECIALTY_FULL_SHARE)} of a place's
        reviews mention the food. Water-ice stands and pretzel bakeries get full credit; a food
        hall like Reading Terminal Market, whose reviews cover dozens of vendors, or a sit-down
        restaurant that serves the food on the side, gets partial credit. It replaced an
        overall-review-volume term that let the biggest venues rank high for every food.</li>
      <li><b>Hand-set weights.</b> There is no ground-truth "best stop" label to learn weights
        from, so they are fixed and shown openly rather than fitted.</li>
    </ul>
    <p class="mx-muted">Alternatives considered: average stars (ignores the food and sample size),
    a Wilson lower bound (similar intent, harder to explain), and learning-to-rank (needs labels
    the data does not have).</p>
  </div>
</div>
"""


def breakdown_html(breakdown: list[dict[str, Any]], food: str) -> str:
    """Stacked bars showing how each tour stop's score splits into its parts."""
    if not breakdown:
        return ""
    multi_food = len({item.get("food") for item in breakdown}) > 1
    rows = []
    for item in breakdown:
        parts = item["parts"]
        segments = "".join(
            f'<span class="mx-seg-{key}" style="width: {parts[key]:.2f}%" '
            f'title="{escape(label)}: {parts[key]:.1f} points"></span>'
            for key, label, _ in SEGMENTS
        )
        detail = ", ".join(
            f"{escape(label.lower())} {parts[key]:.1f}" for key, label, _ in SEGMENTS
        )
        food_tag = (
            f'<span class="mx-bar-food" style="background: {food_color(item["food"])}">'
            f'{escape(item["food"])}</span>'
            if multi_food and item.get("food")
            else ""
        )
        rows.append(
            f'<li><span class="mx-bar-name">{escape(item["name"])}{food_tag}</span>'
            f'<span class="mx-bar" role="img" aria-label="Score {item["score"]:.1f}: {detail}">{segments}</span>'
            f'<span class="mx-bar-score">{item["score"]:.1f}</span></li>'
        )
    multi_note = (
        " Each stop is scored against the other restaurants for its own food."
        if multi_food
        else ""
    )
    legend = "".join(
        f'<span><i class="mx-seg-{key}"></i>{escape(label)}</span>' for key, label, _ in SEGMENTS
    )
    return f"""
<section class="mx-card">
  <h3>Your tour's scores, decomposed</h3>
  <p class="mx-muted">Live from your current {escape(food)} search. Each bar is out of 100 points;
  hover a segment for its exact value.{multi_note}</p>
  <div class="mx-legend">{legend}</div>
  <ol class="mx-bars">{''.join(rows)}</ol>
</section>
"""


DECISIONS = (
    (
        "Rule-based food matching",
        "Curated aliases (\"wooder ice\", \"gelati\"), plural forms, and fuzzy matching only for "
        "distinctive food words (similarity of at least 0.84, same first letter). Context rules "
        "then drop comparisons (\"fancier than a cheesesteak\"), pretzel buns and pretzel ice "
        "cream flavors, Chinese roast pork and other pork sandwiches, and look-alike words such "
        "as \"gelatin\" and \"scraped\".",
        "Every match can be traced to a rule and the whole corpus runs offline. Precision beats "
        "recall here: a missed mention lowers volume a little, a false one adds a wrong stop.",
        "Some false positives remain, such as a dessert shop review that mentions a roast pork "
        "sandwich from a stall next door. The food specialty term keeps them from ranking high.",
    ),
    (
        "Walking-distance filter",
        "Two modes: every stop within the limit of every other stop, or every stop within the "
        "limit of a start. Straight-line haversine miles from Yelp coordinates. On by default "
        "at 1 mile; a tour with more than 3 miles of walking gets a warning on the map.",
        "A direct distance limit on the ranked list answers the tourist's question: which top "
        "places can I walk between? Clustering (such as K-means) was considered, but it only "
        "groups places by location and doesn't choose which top places to visit.",
        "Straight lines understate walks by about 20-40%, which the app notes.",
    ),
    (
        "\"Close to each other\" selection from several starting stops",
        f"Try each of the top {ANCHOR_CANDIDATES} restaurants as the first stop. From each one, walk "
        "the ranking in order and keep a restaurant only if it is within the limit of every stop "
        "already chosen. Keep the group with the highest combined recommendation score (with "
        "several foods, the group that covers the most foods first).",
        "Guarantees the largest gap never exceeds the limit and still favors top-ranked places, "
        "but one strong outlier, such as a top tomato pie bakery in Manayunk, no longer drags the "
        "whole tour to a neighborhood with nothing else nearby. It takes a few hundredths of a "
        "second.",
        "The #1 restaurant may not be on the tour when a denser group scores higher overall; "
        "add it back with the tour editor. Each start is still built greedily, so the best "
        "possible group is not guaranteed.",
    ),
    (
        "Fewer-stops warning",
        "When fewer restaurants fit than the stop count asks for, the app says how many fit and "
        "which filter to loosen.",
        "A shorter tour without explanation looks like a bug. Naming the binding constraint "
        "keeps the filter honest.",
        "The hint lists likely causes; it does not test which one binds.",
    ),
    (
        "Opening-hours ordering",
        "With a visit window, schedule a few candidate orders: soonest-available first (ties to "
        "the one closing sooner, or to the nearest), and the shortest walk and its reverse. Keep "
        "the one that fits the most stops, then has the least walking plus waiting. Overnight "
        "hours carry over. Hours are checked for the weekday of the date you pick. A "
        "set-time stop is treated as open only for its slot, and is tried at every position "
        "in each order, so the plan keeps it whenever it can.",
        "Never sends you to a closed door, and stops the earliest-available rule from zigzagging "
        "across town when several places are open at once. A greedy order alone could walk "
        "past a reservation; trying every position keeps it.",
        "Compares a handful of orders rather than every one, and picks the order with estimated "
        "walks before the street route is known.",
    ),
    (
        "Visit times from real walks",
        "Each stop gets the minutes you choose for eating (default "
        f"{DEFAULT_MINUTES_PER_STOP}), then the walk to the next stop is added. The order is "
        "planned with estimated walks (straight-line miles times "
        f"{STRAIGHT_LINE_DETOUR:g} for city streets, at {WALK_MINUTES_PER_MILE} minutes a mile), "
        "then re-timed with the street walking minutes from the routing service. A stop that "
        "the real walks push past closing or past the window is dropped and the route measured "
        "again; if the late stop has a set time, the stop just before it is dropped instead. A "
        "set-time stop keeps its own stay length. A tour from a landmark also counts the walk "
        "to the first stop.",
        "A fixed pace treated a one-block hop and a mile-long walk the same, so arrival times, "
        "\"closes soon\" warnings and calendar events drifted on spread-out tours. The same "
        "times now drive the itinerary, the stop notes and every export (calendar, PDF, Word, "
        "email).",
        "Routed minutes assume a steady 3 mph and no waits at crossings or lines. When the routing "
        "service is down, the detour estimate is used instead, and the app waits 5 minutes "
        "before asking the service again so pages don't stall on timeouts.",
    ),
    (
        "Shortest walking order",
        "Without a visit window: nearest-neighbour from every possible first stop, improved with "
        "2-opt, keeping the shortest one-way route. Streets come from the free FOSSGIS OSRM server.",
        "Near-optimal for 15 stops or fewer in well under a second, with one routing request "
        "per tour.",
        "The order is chosen with straight-line distances; only the drawn line and minutes follow streets.",
    ),
    (
        "One location per chain",
        "Names that match after normalising case, accents, punctuation, a leading \"The\" and "
        "\"&\" are merged. The chain keeps its best rank but shows the location closest to the "
        f"rest of the tour (or to the top {REFERENCE_COUNT} other picks).",
        "Five Wawas is not a food tour. Keeping the best rank stays fair to the chain, while "
        "the closest location keeps the walk short.",
        "Exact-name matching on purpose: \"Wawa\" and \"Wawa Welcome America\" stay separate.",
    ),
    (
        "Review highlights without an API",
        "Optional: shown as \"What reviewers say\" on Stop details only after you upload the "
        "compact review highlights file or the full review file on Instructions. For each stop, "
        f"read up to its {MAX_REVIEWS_PER_BUSINESS:,} most recent reviews, count the words that "
        "appear with the food, and quote the real 4-5 star and 1-2 star sentences that best "
        "match them. Stops you add yourself have no reviews, so they get no highlights.",
        "The team chose not to add a paid LLM API key. Extractive summaries cost nothing, run "
        "offline, and every quote is a real reviewer's words, so nothing can be hallucinated.",
        "Less fluent than a written summary, and word counts can miss sarcasm or negation.",
    ),
    (
        "Free maps and restroom data",
        "pydeck on CARTO's OpenStreetMap basemap, key-free Google Maps direction links, and "
        f"OpenStreetMap and city restroom listings within {RESTROOM_RADIUS_MILES:g} miles of the route, "
        f"plus each stop's closest listing within {NEAREST_RESTROOM_MAX_MILES:g} mile when none is closer.",
        "No Google Cloud billing or secrets to manage, and the app still hands off to Google Maps "
        "for turn-by-turn directions.",
        "Community-mapped restroom data can be incomplete or out of date, and is thin in South "
        "Philadelphia, so some stops have no listing nearby.",
    ),
    (
        "Manually add a stop",
        "Find a place with OpenStreetMap's free Nominatim search (only when you press Search, "
        "cached for a day, at most one request a second) or type an address. Pick which food "
        "it's for, or \"Not a food stop\", and optionally enter opening hours. It joins the tour "
        "with no score, skips the filters, and stays until you remove it.",
        "The Yelp snapshot is from early 2022, so newer spots are missing. A key-free search "
        "that follows the service's usage policy fills that gap without an account or cost.",
        "OpenStreetMap can miss small or brand-new places. Added stops have no score or reviews, "
        "a stop without hours is planned as if open (with a reminder to check), and added stops "
        "are cleared when the page is refreshed.",
    ),
    (
        "Set-time stops and \"Hours I have\"",
        "A stop can be marked \"I need to be here at a set time\", with an arrival time and how "
        "long you'll stay; the plan reaches it exactly then. In \"Hours I have\" mode, the app "
        f"tries a start every {START_STEP_MINUTES} minutes from {format_clock(EARLIEST_START)}, "
        "plans each window, and offers the ones that fit the most stops, always around any "
        "set-time stop. A set time outside a chosen start and end time gets a warning.",
        "People often have a reservation or a show, or know how long they have rather than "
        "exactly when. Building those into the plan beats leaving people to work around it.",
        "Windows are compared with estimated walks before street routes are known, starts are "
        "on the half hour, and a tight set time may push other stops off the tour.",
    ),
    (
        "Weather for your date",
        f"Open-Meteo's free, key-less APIs. Within {FORECAST_DAYS} days: the forecast, with hourly "
        "temperatures and rain chances for the visit window and each stop's arrival. Later "
        f"dates: an estimate averaging the same calendar days (give or take {WINDOW_DAYS}) over "
        f"the past {HISTORY_YEARS} years of the historical archive, with highs, lows and the "
        "share of days with at least 1 mm of rain. Alerts flag storms, rain, snow, wind, heat and "
        "cold, and a badge says live forecast, less certain (a week or more out), or estimate.",
        "Weather shapes a walking tour more than almost anything else, and this needs no account "
        "or key (the data is CC BY 4.0 and credited on the page).",
        "One point (City Hall) stands in for the whole tour. Estimates are typical weather, not "
        "a forecast, and describe temperature and rain only, since the archive's daily sky codes "
        "are too coarse to describe a typical day.",
    ),
    (
        "Check-before-you-go notes",
        "A small warning icon on each step, and text in every export, asks people to check "
        "Google Maps for current hours, says the app can't confirm accessibility or "
        "food-allergy information, and points to outside reviews, calling the business, and "
        "Philadelphia's Office for People with Disabilities.",
        "The data can't answer these questions, and saying so plainly is better than implying "
        "the plan has checked them. Hover popups keep the pages uncluttered.",
        "The notes name the gap but don't close it; accessibility data is a next step.",
    ),
)


def decisions_html() -> str:
    cards = "".join(
        f"""<article class="mx-decision">
  <h4>{escape(title)}</h4>
  <p><span class="mx-tag">What</span>{escape(what)}</p>
  <p><span class="mx-tag mx-tag-why">Why</span>{escape(why)}</p>
  <p><span class="mx-tag mx-tag-tradeoff">Trade-off</span>{escape(tradeoff)}</p>
</article>"""
        for title, what, why, tradeoff in DECISIONS
    )
    return (
        '<section class="mx-card"><h3>Design decisions</h3>'
        '<p class="mx-muted">Each rule that turns the ranking into a tour, why it was chosen, '
        "and what it gives up.</p>"
        f'<div class="mx-decisions">{cards}</div></section>'
    )


def limitations_html() -> str:
    return """
<section class="mx-card mx-limits">
  <h3>Limitations and next steps</h3>
  <ul>
    <li>The snapshot is from early 2022, so some businesses have since closed, moved or changed hours.</li>
    <li>Sentiment uses star-based weak labels; a small hand-labelled set of food sentences would
      measure sentence-level accuracy directly.</li>
    <li>Score weights are fixed by judgement; a sensitivity check or a short user study would
      show how much the rankings depend on them.</li>
    <li>You pick a date, but hours are checked by its weekday only, so holidays and special
      closures are not checked. Hours can also change, so the app asks people to check Google
      Maps before they go.</li>
    <li>The app can't confirm accessibility (step-free entrances, accessible restrooms)
      or how a business handles food allergies, and we recognize this is a limitation.
      The app points people to outside reviews, calling the business, and the
      <a href="https://www.phila.gov/departments/office-for-people-with-disabilities/"
      target="_blank" rel="noopener">Philadelphia Office for People with Disabilities</a>.
      Adding accessibility data, such as OpenStreetMap's wheelchair tags, is a possible
      next step.</li>
    <li>Public restroom listings come from community maps and may be out of date, closed
      to the public, or not accessible.</li>
  </ul>
</section>
"""


def score_explainer(
    foods: list[str],
    minimum_mentions: int,
    open_only: bool,
    visit: tuple[str, str, str] | None = None,
    distance_filter: bool = False,
) -> str:
    """Short, plain-language note on what the preview's scores mean.

    It names the chosen foods and the filters that decide which restaurants
    are scored together, since the volume term and the sentiment prior are
    both measured against that group. ``visit`` is ``(day, start, end)``
    with the times already formatted for display, or ``(day, None, None)``
    when only the day is set.
    """
    if not foods:
        return ""
    if len(foods) == 1:
        food = foods[0]
        compared = f"other {food} spots"
    else:
        food = "that food"
        compared = "places for the same food"
    reviews = "review that mentions" if minimum_mentions == 1 else "reviews that mention"
    rules = [f"have at least {minimum_mentions} {reviews} {food}"]
    if open_only:
        rules.append("are marked open on Yelp")
    if visit is not None:
        day, start, end = visit
        rules.append(
            f"are open {day} from {start} to {end}" if start else f"are open on {day}"
        )
    group = rules[0] if len(rules) == 1 else ", ".join(rules[:-1]) + f" and {rules[-1]}"
    text = (
        f"**What the score means:** Each score is out of 100 and compares a "
        f"restaurant with the {compared} that fit your filters. For "
        f"{foods_label(foods)}, these places {group}. The score blends how "
        f"positive the reviews about {food} are "
        f"({_percent(SENTIMENT_WEIGHT)}, pulled toward the average when there "
        f"are only a few), how many reviews mention it "
        f"({_percent(FOOD_REVIEW_VOLUME_WEIGHT)}), and how much of the "
        f"restaurant's reviews are about it "
        f"({_percent(FOOD_SPECIALTY_WEIGHT)}). Scores are relative to this "
        f"group, so changing these filters can shift them."
    )
    if distance_filter:
        text += (
            " Walking distance only decides which top spots make the tour; "
            "it doesn't change the scores."
        )
    return text
