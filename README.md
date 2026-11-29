# Philly Food Forays

Philadelphia Food Tour Optimizer

## Project Overview

The Food Tour Optimizer is a proposed Streamlit application designed to help tourists discover highly rated restaurants specializing in a particular type of food within a walkable area.

When visiting a city known for a specific dish, tourists may struggle to identify the best restaurants and determine which areas of the city offer the most convenient options.

Our goal is to use machine learning to identify restaurants with positive customer feedback and recommend geographic areas where tourists can explore multiple restaurants without traveling long distances.

## Repository guide

| Path | Purpose |
|---|---|
| `app.py` | Streamlit interface for uploading local data and exploring ranked food recommendations. |
| `scripts/preprocess_yelp.py` | Streams the raw Yelp JSON files and creates Philadelphia-only business and review datasets. |
| `scripts/train_sentiment.py` | Trains and evaluates the TF-IDF and logistic-regression sentiment model. |
| `scripts/build_food_sentiment.py` | Finds signature-food mentions, predicts sentence-level sentiment, and creates restaurant-food summaries. |
| `src/food_tour/data_access.py` | Validates uploaded restaurant, review, and food-sentiment files. |
| `src/food_tour/food_matching.py` | Normalizes review text and matches the seven supported foods, aliases, and misspellings. |
| `src/food_tour/multi_food.py` | Builds tours that mix several foods: ranks each food on its own, takes turns between them, and labels each stop's food. |
| `src/food_tour/ranking.py` | Scores restaurants using sentiment and food-specific and overall review volume. |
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

For a concise technical overview, see [Project Features and ML Summary](docs/PROJECT_FEATURES.md).
Contributors should follow the [Team Git Workflow](docs/TEAM_GIT_WORKFLOW.md).

## Dataset

We plan to use the **Philadelphia restaurant data from the Yelp Open Dataset**.

In our initial review of the dataset, we identified several useful attributes:

- **Latitude and longitude:** Restaurant locations for geographic clustering
- **Review text:** Customer feedback for sentiment classification
- **Stars:** Customer ratings for evaluating restaurant quality
- **Categories:** Restaurant classifications for identifying relevant food types

We will use these attributes to filter restaurants by food category, analyze customer sentiment, and identify geographic clusters of restaurants.

## Machine Learning Approach

### 1. Sentiment Classification

We plan to use Natural Language Processing (NLP) to classify customer reviews based on their sentiment.

Reviews will be categorized as:
- Positive
- Neutral
- Negative

We will explore classification methods such as TF-IDF with Logistic Regression to analyze review text.

The resulting sentiment labels will help us evaluate customer satisfaction and identify restaurants with favorable feedback.

### 2. K-Means Clustering

We plan to use K-means clustering to group restaurants based on their geographic locations.

Using latitude and longitude, the model will identify clusters of restaurants within Philadelphia.

We can then evaluate these clusters based on restaurant ratings, review sentiment, and the number of relevant restaurants in each area.

The goal is to recommend **the best areas of the city for users to begin their food tour**, balancing restaurant quality with geographic convenience.

## Proposed Application Features

The Streamlit application will allow users to:

1. Select a food category or type of cuisine.
2. View restaurants matching their selection.
3. Filter restaurants by a planned visit day and time using stored Yelp hours.
4. Explore geographic clusters of restaurants.
5. See recommended areas based on restaurant ratings and customer sentiment.
6. View restaurant locations on an interactive map.

## Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python |
| Web application | Streamlit |
| Dataset | Yelp Open Dataset |
| Data processing | pandas, NumPy |
| Sentiment classification | scikit-learn / NLP |
| Geographic clustering | K-means (scikit-learn) |
| Mapping | pydeck with a free CARTO/OpenStreetMap basemap, plus Google Maps walking-direction links |
| Version control | GitHub |
| Deployment | Streamlit Community Cloud |

## Proposed Project Workflow

**Step 1: Data Preparation**
- Load and filter the Yelp dataset for Philadelphia.
- Identify restaurants by category.
- Merge restaurant information with customer reviews.
- Clean and prepare review text for analysis.

**Step 2: Sentiment Classification**
- Develop a model to classify customer reviews.
- Apply sentiment labels to restaurant reviews.
- Summarize sentiment results by restaurant.

**Step 3: Geographic Clustering**
- Apply K-means clustering to restaurant coordinates.
- Identify geographic concentrations of restaurants.
- Compare clusters based on restaurant ratings and sentiment.

**Step 4: Streamlit Application**
- Build an interface for selecting food categories.
- Display restaurant recommendations and cluster results.
- Visualize restaurant locations and recommended food-tour areas on a map.

**Step 5: Deployment**
- Deploy the application using Streamlit Community Cloud.
- Test the user interface and model outputs.

## Project Scope

For the initial version, we will focus exclusively on Philadelphia using the Yelp Open Dataset.

Our primary objective is to demonstrate how **sentiment classification and K-means clustering** can work together to recommend food-tour areas.

Optimized walking routes, live restaurant data, and price prediction are potential future enhancements, but are not part of the initial project scope.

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

By default this writes aggregate highlights for the top 15 cheesesteak
restaurants to `data/processed/review_highlights.json`. Use `--help` for
other foods and options. Upload the JSON under Instructions. For stops the
compact file does not cover, the optional review JSONL can still generate
highlights on demand.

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

Data preprocessing, signature-food matching, sentiment modeling, volume-aware
restaurant ranking, and the initial Streamlit interface are implemented.
Geographic clustering and map visualization are the next planned phase.

## Team

Yue Teng
Lindsay Nielsen
Nicole Chiang
