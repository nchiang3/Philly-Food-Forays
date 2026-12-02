# Philly Food Forays

Philadelphia Food Tour Optimizer

## Project Overview

Philly Food Forays is a Streamlit app for planning Philadelphia food tours.
Pick one or more signature dishes, compare restaurants using dish-specific Yelp
review signals, and build an editable walking itinerary around distance and
opening hours.

## Repository guide

| Path | Purpose |
|---|---|
| `app.py` | Streamlit interface for uploading local data and exploring ranked food recommendations. |
| `scripts/preprocess_yelp.py` | Streams the raw Yelp JSON files and creates Philadelphia-only business and review datasets. |
| `scripts/train_sentiment.py` | Trains and evaluates the TF-IDF and logistic-regression sentiment model. |
| `scripts/build_food_sentiment.py` | Finds signature-food mentions, predicts sentence-level sentiment, and creates restaurant-food summaries. |
| `scripts/build_review_highlights.py` | Generates optional compact review highlights from the local review file. |
| `src/food_tour/data_access.py` | Validates restaurant, review, food sentiment, and compact highlights uploads. |
| `src/food_tour/food_matching.py` | Normalizes review text and matches the seven supported foods, aliases, and misspellings. |
| `src/food_tour/multi_food.py` | Builds tours that mix several foods: ranks each food on its own, takes turns between them, and labels each stop's food. |
| `src/food_tour/ranking.py` | Scores restaurants using food sentiment, dish-specific review volume, and food specialty. |
| `src/food_tour/schedule.py` | Checks whether visits fit business hours and the tour window, accounting for walking and time at each stop. |
| `src/food_tour/route.py` | Orders tour stops into a short walking route, measures each leg, and builds the map data and Google Maps links. |
| `src/food_tour/walking.py` | Fetches street walking routes, distances, and times from the free FOSSGIS OSRM server, with a straight-line fallback. |
| `src/food_tour/stop_details.py` | Builds each tour stop's full address, weekly hours, "why this stop" reasons, and opening-hours notes for the Stop details step. |
| `src/food_tour/export.py` | Turns the tour plan into a PDF, Word document, calendar (.ics) file, and email draft link, using only the standard library. |
| `src/food_tour/review_highlights.py` | Streams the optional review JSONL for the tour's stops and summarizes what reviewers say about the food, without an API. |
| `src/food_tour/model_explained.py` | Content and live score breakdowns for the Model explained step: data citation and date, model, score formula, and design decisions. |
| `tests/` | Automated tests for preprocessing, uploads, food matching, and ranking. |
| `docs/PROJECT_FEATURES.md` | Detailed summary of application features, models, and current limitations. |
| `docs/TEAM_GIT_WORKFLOW.md` | Team instructions for setup, branches, pull requests, merging, and local updates. |
| `data/raw/` | Local Yelp source files; ignored by Git. |
| `data/processed/` | Locally generated datasets; ignored by Git. |
| `models/` | Locally trained model artifacts; ignored by Git. |
| `reports/` | Local model-evaluation reports; ignored by Git. |

See the [Developer Design Spec](DEVELOPER_DESIGN_SPEC.md) for architecture and
flow diagrams, the [Project Features and ML Summary](docs/PROJECT_FEATURES.md)
for feature details, and the [Team Git Workflow](docs/TEAM_GIT_WORKFLOW.md)
for contributor instructions.

## Dataset

The app uses Philadelphia businesses and reviews from the **Yelp Open Dataset**.
Coordinates support nearby-stop selection and routing. Review text and stars
provide signals for dish matching and sentiment. Business categories identify
food venues, and recorded weekly hours support scheduling.

## Machine Learning Approach

TF-IDF and logistic regression predict positive, neutral, or negative
sentiment. The offline pipeline applies the saved model to review excerpts
that mention a dish. The app scores restaurants using those predictions,
the number of matching reviews, and the share of reviews about the dish.

## Application features

- Plan a single- or multi-food tour, with filters for review count, chain
  locations, distance, and a visit window.
- Add, remove, or reorder stops. View the walking route and approximate leg
  times on a map.
- Schedule a stop only when its full planned stay fits by both closing and
  the end of the tour. Hours come from the Yelp snapshot.
- Read stop details and optional compact review highlights, then export the
  itinerary as PDF, Word, or a calendar file, or open an email draft.

## Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python |
| Web application | Streamlit |
| Dataset | Yelp Open Dataset |
| Data processing | Python streaming CSV and JSON tools |
| Sentiment classification | scikit-learn / NLP |
| Stop selection and routing | Haversine distance, route-order heuristics, and OSRM street walking times |
| Mapping | pydeck with a free CARTO/OpenStreetMap basemap, plus Google Maps walking-direction links |
| Version control | GitHub |
| Deployment | Streamlit Community Cloud |

## Data preprocessing

Keep the original Yelp JSON files local; they are excluded from Git. Generate
the Philadelphia datasets with the streaming preprocessing script:

```bash
python3 scripts/preprocess_yelp.py \
  --businesses data/raw/yelp_academic_dataset_business.json \
  --reviews data/raw/yelp_academic_dataset_review-001.json
```

Generated files are written under `data/processed/`:

- `philadelphia_restaurants.csv`: restaurant attributes for analysis and the app
- `philadelphia_reviews.jsonl`: reviews associated with selected restaurants
- `preprocessing_summary.json`: record counts, malformed rows, and output sizes

The script reads each source file one line at a time, so it can process the full
review dataset without loading several gigabytes into memory. It retains Yelp
restaurants plus relevant bakeries, dessert shops, pretzel shops, water-ice
shops, delis, and food stands. Use `--open-only` to exclude businesses Yelp
marks as closed.

Run the preprocessing tests with:

```bash
python3 -m unittest discover -s tests -v
```

## Run the application

Install the application dependency and start Streamlit:

```bash
python3 -m pip install -r requirements.txt
streamlit run app.py
```

The app asks each user to upload their locally generated restaurant CSV and
compact `food_sentiment.csv`. For dish-specific highlights in Stop details,
upload either a compact highlights JSON or the full review JSONL. To generate
the compact file locally from the processed datasets, run this from the
repository root:

```powershell
python -m scripts.build_review_highlights
```

By default this writes a single `data/processed/review_highlights.json` for
the top 50 ranked restaurants per supported food. Use `--food` for a
single-food file or `--limit` to adjust the number of candidates per food.
Upload the JSON under Instructions. If you already uploaded an older file,
remove it and upload the newly generated file. For stops outside the compact
file's coverage, use the optional review JSONL for highlights on demand.

Uploaded files remain temporary session inputs;
they are not stored in Git or bundled with the application. The project-level
Streamlit configuration allows the approximately 535 MB review file to pass the
default 200 MB upload ceiling when it is needed.

## Sentiment and signature-food analysis

The first model intentionally stays simple: TF-IDF text features and logistic
regression. Yelp stars provide reproducible proxy labels: 1-2 stars are
negative, 3 stars are neutral, and 4-5 stars are positive.

```bash
python3 scripts/train_sentiment.py \
  --reviews data/processed/philadelphia_reviews.jsonl

python3 scripts/build_food_sentiment.py \
  --reviews data/processed/philadelphia_reviews.jsonl
```

The second command identifies reviews mentioning one of seven supported foods
and creates `data/processed/food_sentiment.csv`, summarized by restaurant and
food. Sentiment is predicted from the sentence mentioning the food rather than
unrelated parts of the review. Matching is case-insensitive, recognizes curated
aliases, and tolerates modest misspellings for:

- Philly Cheesesteak
- Roast Pork Sandwich
- Hoagie
- Philadelphia Soft Pretzel
- Tomato Pie
- Scrapple
- Water Ice

The locally trained model, evaluation report, and Yelp-derived summary remain
excluded from Git. The scripts and matching rules are version-controlled.

Restaurant recommendations use an explainable weighted score: 55% Bayesian
food-specific sentiment, 30% food-specific review volume, and 15% food
specialty (the share of a restaurant's reviews that mention the food, with
full credit at 25%). Logarithmic volume scaling prevents the largest restaurant
from automatically winning while ensuring that a tiny perfect sample cannot
dominate hundreds of consistently positive reviews. The specialty term keeps
multi-vendor food halls such as Reading Terminal Market, and restaurants that
mention a food only in passing, from ranking high for every food.

## Project Status

The planner, walking maps, full-stay scheduling check, and compact review
highlights are implemented. Planned enhancements include a total walking
budget, a tour finish-time breakdown, and feasible replacement suggestions.

## Team

Yue Teng
Lindsay Nielsen
Nicole Chiang
