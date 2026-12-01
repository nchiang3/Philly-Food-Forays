# Philly Food Forays developer design specification

## Product and implementation scope

Philly Food Forays helps visitors choose Philadelphia restaurants for a themed
walking tour. It answers three questions: where to try each dish, which stops
are practical to visit together, and in what order to visit them.

The core app supports Philly Cheesesteak, Roast Pork Sandwich, Hoagie,
Philadelphia Soft Pretzel, Tomato Pie, Scrapple, and Water Ice. This spec
describes the app on `main`, including the
[departure-time check](https://github.com/nchiang3/Philly-Food-Forays/pull/28)
and [compact review highlights](https://github.com/nchiang3/Philly-Food-Forays/pull/29).

## Architecture

```mermaid
flowchart LR
    Yelp["Local Yelp business and review files"] --> Prep["Stream and filter Philadelphia data"]
    Prep --> Biz["Restaurant CSV"]
    Prep --> Reviews["Philadelphia review JSONL"]
    Reviews --> Train["Train and evaluate sentiment classifier"]
    Train --> Model["Local model artifact"]
    Reviews --> Food["Match dishes and predict sentiment for excerpts"]
    Model --> Food
    Food --> Summary["Food sentiment CSV"]
    Biz --> App["Streamlit session"]
    Summary --> App
    Biz --> Highlights["Optional compact highlights builder"]
    Summary --> Highlights
    Reviews --> Highlights
    Highlights --> Compact["Compact highlights JSON"]
    Compact --> App
    Reviews -->|Optional upload| App
    App -->|Ordered coordinates| OSRM["OSRM pedestrian routing"]
    OSRM -->|Street geometry and leg times| App
    App --> Outputs["Tour map, stop cards, itinerary, and exports"]
```

| Location | Responsibility |
| --- | --- |
| [app.py](app.py) | Streamlit entry point. Handles navigation, data uploads, filters, edits, and rendering. |
| [scripts](scripts) | Offline Yelp preprocessing, model training, restaurant-food aggregation, and compact review highlights generation. |
| [src/food_tour](src/food_tour) | Dataset validation, scoring, business-hours logic, scheduling, routing, review highlights, and exports. |
| [tests](tests) | Unit tests for data processing and application logic. |
| [assets](assets) and [.streamlit](.streamlit) | App styling, images, and Streamlit configuration. |
| `data/raw/`, `data/processed/`, `models/`, `reports/` | Local Yelp files, generated datasets, model artifacts, and evaluation results. Git ignores their generated contents. |

## Data contracts

Yelp `business_id` is the join key between restaurant and review data. A
restaurant and food label together identify a food sentiment or compact
highlights record. Keep input files from the same preprocessing run when
possible so the IDs and counts agree.

| File | Key fields and purpose |
| --- | --- |
| `philadelphia_restaurants.csv` | One row per business. ID, name, address, location, business categories, Yelp stars and review count, open flag, and weekly hours. Required for the app. |
| `philadelphia_reviews.jsonl` | One review per line. Business ID, review ID, text, stars, date, and useful votes where available. Used offline and by the optional live highlights and review validation paths. |
| `food_sentiment.csv` | Business ID and food, matched-review count, predicted positive/neutral/negative counts, positive share, and average review stars. Required for the app. |
| `review_highlights.json` | Optional nested mapping from food to business ID. Contains review counts, the 4–5-star share, and common words near dish mentions. See the [compact highlights contract](docs/COMPACT_REVIEW_HIGHLIGHTS_DESIGN.md). |

App uploads are scoped to the active session. The app uses the compact
sentiment CSV directly and requires no model artifact for interactive planning.
The public walking router receives the ordered coordinates needed to calculate
route geometry and leg times.

## Offline machine learning

1. [Preprocess Yelp data](scripts/preprocess_yelp.py). Stream input JSONL,
   retain Philadelphia food businesses, and keep reviews belonging to those
   businesses. Write processed files and a preprocessing summary.
2. [Train sentiment](scripts/train_sentiment.py). Sample up to 20,000 reviews
   per class by default. Use 1–2 stars as a negative label, 3 as neutral, and
   4–5 as positive. Fit TF-IDF on single words and pairs of words, then fit
   logistic regression. Evaluate on a stratified 20% held-out split and save the
   model and report locally.
3. [Build food sentiment](scripts/build_food_sentiment.py). Use
   [food matching](src/food_tour/food_matching.py) to normalize text, identify
   aliases and likely misspellings, and skip some false matches. Predict
   sentiment on excerpts mentioning each dish and aggregate the predictions by
   business and food.
4. Optionally [build compact review highlights](docs/COMPACT_REVIEW_HIGHLIGHTS_DESIGN.md).
   These use review star ratings and word counts. Their displayed 4–5-star share
   is a separate statistic from the model's predicted positive share.

The saved local evaluation measured 77.2% accuracy on 12,000 balanced,
held-out whole reviews. That test measures agreement with the star-derived
labels. Performance on individual dish excerpts remains unmeasured.

## Visitor workflow

| Screen | Main actions and output |
| --- | --- |
| **Instructions** | Upload the two required CSVs. Optionally supply review data for highlights or validation. |
| **Plan your tour** | Choose foods, minimum review count, chain and open-business preferences, distance mode, and an optional visit window. Preview stops and add or remove businesses. |
| **Preview the map** | Inspect numbered stops, route legs, and public restroom listings. Reorder and edit stops or open Google Maps walking directions. |
| **Stop details** | See address, weekly hours, recommendation reasons, timing notes, and review highlights when available. Export the plan as PDF, Word, or a calendar file, or open an email draft. |
| **Details & stats** | Inspect the ranked restaurants, tour itinerary, and optional review file statistics. |
| **Model explained** | Inspect the source data, methodology, score breakdowns, and design decisions. |

## Ranking and stop selection

[The ranker](src/food_tour/ranking.py) filters candidates by food, minimum
mentions, the optional Yelp open flag, and overlap with the selected visit
window. Each eligible candidate receives this score:

```text
score = 100 × (0.55 × adjusted_sentiment + 0.30 × food_volume + 0.15 × specialty)

adjusted_sentiment = (positive_reviews + 20 × candidate_positive_share)
                     / (matched_reviews + 20)
food_volume = log(1 + matched_reviews) / log(1 + highest_candidate_matches)
specialty = min(1, matched_reviews / max(overall_reviews, matched_reviews) / 0.25)
```

The candidate positive share is total predicted positives divided by total
matched reviews for that food across eligible businesses. The adjustment pulls
small samples toward that average. The logarithm gives additional reviews
diminishing weight. Full specialty credit starts when one quarter of the
restaurant's reviews mention the food.

- [Multi-food selection](src/food_tour/multi_food.py) ranks each food separately
  and interleaves the lists. A business appears once, with an assigned food
  and any additional matching foods.
- [Distance filtering](src/food_tour/distance.py) uses Haversine miles.
  **Close to each other** tries multiple high-ranked seeds and grows groups of
  pairwise-nearby stops. The multi-food variant prioritizes food coverage.
  **Close to a starting point** applies a radius around a selected landmark
  or the top-ranked restaurant. These rules implement geographic grouping
  described in the current code. K-means was an early proposal.
- [Chain handling](src/food_tour/chains.py) groups similarly normalized
  business names when enabled. [Tour edits](src/food_tour/tour_edits.py) apply
  user additions, removals, and manual order to the automatic selection.

## Scheduling and routing

```mermaid
flowchart TD
    A["Rank and filter restaurants"] --> B["Build stop list and apply edits"]
    B --> C{"Visit window enabled?"}
    C -->|No| D["Use manual order or nearest-neighbor plus 2-opt"]
    C -->|Yes| E["Schedule manual order or compare candidate orders"]
    E --> F["Separate scheduled and skipped stops"]
    D --> G["Request street route for ordered stops"]
    F --> G
    G --> H{"Street route available?"}
    H -->|Yes| I["Use street geometry and leg times"]
    H -->|No| J["Use straight-line geometry and estimates"]
    I --> K{"Visit window enabled?"}
    J --> K
    K -->|Yes| L["Re-time stops and refresh route if stops drop"]
    K -->|No| M["Build final tour"]
    L --> M
    M --> N["Render map, stop details, itinerary, and exports"]
```

[Route ordering](src/food_tour/route.py) tries nearest-neighbor paths and
improves them with 2-opt, which reverses sections when that shortens the walk.
With a visit window, [the scheduler](src/food_tour/schedule.py) checks recorded
open intervals, walking times, and time per stop. Candidate orders favor visiting
more stops, then less combined walking and waiting. A stop may be skipped if it
cannot fit. The entire stay must finish by both closing and the tour end.
Finishing exactly at either deadline is allowed. If the business reopens later,
the scheduler can use the next interval that fits the full stay. Manual orders
and street-time rechecks use the same rule.

[Street routing](src/food_tour/walking.py) requests a pedestrian route from
OSRM. The app caches successful routes for 24 hours, limits request time, and
backs off after a failure. When it has a street route, the app rechecks a timed
tour using street leg minutes. [Exports](src/food_tour/export.py) draw from the
resulting ordered tour. Yelp hours reflect a snapshot, and the routing heuristics
can miss a better itinerary.

## Local setup and verification

From the repository root in Windows PowerShell, using the existing virtual
environment and processed files:

```powershell
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
python -m streamlit run app.py
```

For a fresh setup, follow the [README](README.md) and
[team Git workflow](docs/TEAM_GIT_WORKFLOW.md). Run data generation or model training
only when rebuilding those artifacts. Keep generated Yelp data, the virtual
environment, and local notes out of feature commits.

| Smoke test | Expected behavior |
| --- | --- |
| Upload the required CSVs and choose a single food | Ranked picks appear and can be opened on the map. |
| Choose multiple foods and edit a stop | The stop's assigned food and edits agree across the map, details, and exports. |
| Enable a narrow visit window | Infeasible stops are identified and excluded from the scheduled map route. |
| Reorder a scheduled tour | The route and itinerary reflect the new order and recheck feasibility. |
| Simulate unavailable street routing | The app shows a straight-line fallback with estimated timing where applicable. |
| Open Stop details with compact data | Covered stops display highlights with the full review input empty. |

## Enhancement roadmap

| Enhancement | Status in this design | Developer acceptance criteria |
| --- | --- | --- |
| **1. Time and walking budgets** | Full-stay check is implemented. Walking limit and finish-time breakdown are planned. | Full stays respect closing and tour end. An optional walking limit applies across the whole route, including a fixed start leg. Display walking, waiting, time at stops, and expected finish. |
| **2. Feasible stop replacement** | Proposed. Walking-budget enforcement depends on #1. | Let a user preserve a must-visit stop and preview one feasible replacement, including changes in walking time and food coverage. Apply an accepted swap consistently across planner outputs. |
| **3. Compact review highlights** | Optional upload and one-food-per-run builder are implemented. | Display aggregate highlights from optional compact JSON. Preserve the full-review fallback for uncovered stops. See the [feature spec](docs/COMPACT_REVIEW_HIGHLIGHTS_DESIGN.md) for generation, schema, validation, and tests. |
