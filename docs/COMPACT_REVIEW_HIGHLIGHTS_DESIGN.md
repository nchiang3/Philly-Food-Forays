# Compact review highlights developer design

## Purpose and scope

Show dish-specific review highlights on **Stop details** with a small optional
upload. Previously, visitors had to upload the full Philadelphia review JSONL,
roughly 550 MB, and request a scan. The prototype generated from the team's local
data covers 15 cheesesteak restaurants in a 7.5 KB JSON file. The existing
on-demand path remains available for stops outside that coverage.

The required restaurant and food sentiment CSVs still drive the tour. Review
highlights are display data and have no effect on ranking, routing, or the
sentiment model. The feature is implemented on `main`. It uses manual upload
and generates one food per run.

## Architecture

```mermaid
flowchart LR
    R["Restaurant CSV"] --> B["Offline highlights builder"]
    S["Food sentiment CSV"] --> B
    Y["Local review JSONL"] --> B
    B --> J["Compact highlights JSON"]
    J --> U["Optional upload on Instructions"]
    U --> V["Validate and cache by upload ID"]
    V --> D["Stop details"]
    R --> T["Tour selection"]
    S --> T
    T --> D
    F["Optional full review JSONL"] --> O["On-demand scan for uncovered stops"]
    O --> D
```

| Component | Responsibility |
| --- | --- |
| [Offline builder](../scripts/build_review_highlights.py) | Select eligible businesses, scan the local review file, and write the compact JSON. |
| [Review highlights](../src/food_tour/review_highlights.py) | Match review text to dishes and calculate aggregate highlights. Both the builder and on-demand flow reuse this logic. |
| [Dataset loader](../src/food_tour/data_access.py) | Validate the optional JSON before the app uses it. Retain only the aggregate fields. |
| [Streamlit app](../app.py) | Cache the parsed file for the current session, look up each stop, and render highlights or offer the fallback. |

## Offline generation

1. Load the restaurant and food sentiment CSVs from the same data snapshot as
   the review JSONL. Rank restaurants using the existing ranker for the selected
   food, with at least one food mention and the Yelp open-business filter.
2. Take the first `--limit` ranked rows and stream the review file once for those
   business IDs. Use sentences that mention the selected food. If a business has
   more than 1,500 matching reviews, summarize the most recent 1,500.
3. For each business with matching reviews, write the review count, 4–5-star
   share, and common words. Raw snippets and direct quotes stay out of the
   compact file. If no business has matches, the command exits with an error.

From the repository root, using the project's Python environment:

```powershell
python -m scripts.build_review_highlights
python -m scripts.build_review_highlights --food "Tomato Pie" --output data/processed/tomato_pie_highlights.json
```

The first command defaults to **Philly Cheesesteak**, 15 candidates, and
`data/processed/review_highlights.json`. The second writes to a separate path
to preserve the cheesesteak file. Run the module with `--help` for input path
overrides and supported foods. Use the ignored `data/processed/` directory for
generated files.

## JSON contract

The lookup key is **food → Yelp business ID**. The generator emits one food per
file. The loader accepts multiple supported foods in a single file. The example
below uses a synthetic ID and counts. Production IDs come from the input CSVs.

```json
{
  "Philly Cheesesteak": {
    "example-business-id": {
      "review_count": 24,
      "positive_share": 0.75,
      "themes": [["roll", 9], ["onions", 5]]
    }
  }
}
```

| Field | Meaning and validation |
| --- | --- |
| Food key | Exact supported label from [food matching](../src/food_tour/food_matching.py). Each food maps to at least one business. |
| Business ID | Nonblank string. The app matches it exactly to the stop's ID. |
| `review_count` | Positive integer. Number of food-matching reviews used for this summary. |
| `positive_share` | Number from 0 to 1. Fraction of those reviews with 4–5 Yelp stars. This is calculated from review ratings. |
| `themes` | Array of `[word, review_count]` pairs, possibly empty. A word is alphanumeric and its count is an integer from 1 through the summary's review count. The generator returns up to six words, each found in at least two reviews. |

## What happens in the app

```mermaid
flowchart TD
    A["Open Stop details"] --> B["Look up each stop by assigned food and business ID"]
    B --> C{"Compact summary exists?"}
    C -->|Yes| D["Display What reviewers say"]
    C -->|No| E{"On-demand summary cached?"}
    E -->|Yes| D
    E -->|No| F{"Full review JSONL uploaded?"}
    F -->|Yes| G["Scan when visitor clicks Summarize reviews for uncovered stops"]
    G --> H["Cache and display the result"]
    F -->|No| I["Keep the stop card available and show upload guidance"]
```

- **Upload and validation.** The optional **Compact review highlights JSON** input
  accepts up to 5 MB. The app parses once per upload ID per session. Replacing
  or clearing the upload updates the lookup. Invalid JSON or an invalid schema
  shows a warning on Instructions while the required CSVs can still enable
  planning.
- **Multi-food tours.** Each stop uses its assigned food. A summary for the
  same restaurant under a different food does not satisfy the lookup.
- **Precedence.** Compact data takes priority for covered stops. On-demand
  results are cached separately by full-review upload ID, food, and business
  ID. The fallback scans only uncovered stops whose results are missing from
  the cache.

## Verification and prototype limits

| Scenario | Expected result |
| --- | --- |
| Upload both required CSVs and the generated JSON, then open the default cheesesteak tour | Covered stops show **What reviewers say** with the full review uploader empty. |
| Choose an uncovered stop or remove the compact file | The stop card remains usable and the app offers upload guidance when no full review file is present. |
| Upload malformed JSON | Instructions shows a warning and the rest of the app remains available. |
| Supply the full review JSONL and request summaries for uncovered stops | Existing on-demand summaries render for those stops. Covered stops keep their compact summaries. |
| Use one business ID for two supported food keys | Each lookup returns that food's own highlights. |

Before merge, the feature branch passed 209 unit tests. Local Streamlit checks
covered the five-stop default cheesesteak tour, upload removal, invalid JSON,
and the full-review fallback. Street routing was mocked for those checks.

To rerun the automated suite and check the change:

```powershell
python -m unittest discover -s tests -v
git diff --check
```

The prototype's coverage follows the selected food and top-ranked candidate
limit. Different filters or edits may bring uncovered restaurants into the
tour. If the team later wants built-in summaries for all foods, decide how to
generate, refresh, and distribute the files before making them hosted app data.
