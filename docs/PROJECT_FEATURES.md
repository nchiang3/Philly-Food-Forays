# Philly Food Forays: Features and ML Summary

## Project purpose

Philly Food Forays recommends Philadelphia restaurants for themed food tours.
The first version supports seven local foods:

- Philly Cheesesteak
- Roast Pork Sandwich
- Hoagie
- Philadelphia Soft Pretzel
- Tomato Pie
- Scrapple
- Water Ice

The project intentionally uses small, explainable models and rules suitable for
an MSBA course project.

## Data preparation

`scripts/preprocess_yelp.py` streams Yelp's newline-delimited JSON files without
loading them fully into memory. It:

1. Selects Philadelphia food businesses.
2. Includes restaurants and relevant specialty categories such as bakeries,
   dessert shops, pretzel shops, delis, food stands, and ice-cream shops.
3. Extracts only reviews belonging to selected businesses.
4. Produces a business CSV, review JSONL, and validation summary.

The Yelp source and derived datasets remain local and are excluded from Git.

## Signature-food identification

`src/food_tour/food_matching.py` uses transparent NLP normalization and matching:

- Case-insensitive matching
- Punctuation and accent normalization
- Curated alternative names, including `Italian ice`, `wooder ice`, and `gelati`
- Plural forms
- Conservative fuzzy matching for modest misspellings
- Context rules that drop mentions that are not the food itself: comparisons
  ("fancier than a cheesesteak", "instead of a hoagie"), pretzel buns, crusts
  and pretzel ice cream flavors, Chinese roast pork (noodle soup, dim sum,
  banh mi) and other pork sandwiches (pulled, BBQ, Cuban), and words that only
  look like a food ("gelatin" is not gelati, "scraped" is not scrapple)
- Sentence extraction so sentiment is evaluated around the named food

This component is rule-based by design. It is easier to inspect and explain
than a large language model and does not require an API.

## Sentiment model

`scripts/train_sentiment.py` trains a three-class sentiment classifier:

- 1-2 Yelp stars: negative
- 3 Yelp stars: neutral
- 4-5 Yelp stars: positive

The model is a scikit-learn pipeline containing TF-IDF text features and
logistic regression. Training uses a reproducible balanced sample and reports
precision, recall, F1, accuracy, and a confusion matrix. The current baseline
achieved approximately 77% accuracy on a balanced local test set.

## Food-level aggregation

`scripts/build_food_sentiment.py`:

1. Finds supported foods mentioned in each review.
2. Extracts only the sentence or sentences mentioning each food.
3. Predicts sentiment for those snippets.
4. Aggregates positive, neutral, and negative review counts by business and food.
5. Creates the compact `food_sentiment.csv` used by the app.

## Restaurant ranking

`src/food_tour/ranking.py` creates an explainable recommendation score:

- 55% volume-adjusted food-specific sentiment
- 30% number of food-specific reviews (log-scaled)
- 15% food specialty: the share of the restaurant's reviews that mention the
  food, with full credit once 25% of them do

Bayesian adjustment prevents a restaurant with a tiny perfect sample from
outranking an established restaurant with hundreds of strong reviews.
Logarithmic volume scaling prevents the largest restaurant from winning only
because it has the most reviews. The specialty term replaced an overall Yelp
review volume term (15%) that put Reading Terminal Market, a food hall whose
5,721 reviews cover dozens of vendors, in the top three for five of the seven
foods. Water-ice stands and pretzel bakeries get full specialty credit, while
food halls and restaurants that mention a food in passing get partial credit.
The weights live in `ranking.py` and can be tuned there.

## Streamlit application

The app currently provides:

- Temporary upload of locally generated datasets, with the three uploaders
  side by side in a collapsible "Upload files here" section that starts open
  and collapses once the restaurant and food sentiment CSVs are uploaded
- A bordered "Tune your search" settings panel under "Explore signature
  foods" that lays the search controls out horizontally instead of in one
  long column. The top row holds the food picker, the minimum food reviews
  slider, and the open-only and one-location-per-chain toggles. Below a
  divider, the visit day and time filter and the walking distance filter sit
  side by side, and each one's sub-controls (day, start and end time;
  distance mode, maximum miles, number of stops or starting point) appear
  inside its own half of the panel when its toggle is on
- Selection from the seven supported foods, one at a time by default, or
  several at once with the "Select multiple" toggle (see below)
- Open-business filtering
- Readable weekly opening hours from the Yelp business dataset
- Optional visit-window filtering that includes restaurants open at any point
  between the selected start and end times
- Adjustable minimum number of food-specific reviews
- One location per chain restaurant, choosing the location nearest the other
  top picks (see below)
- Optional distance filtering that keeps recommended spots within walking
  distance (see below)
- A "Your tour" section with a map of the stops numbered in walking order
  and joined by the street walking route, walking miles and minutes per leg
  and in total, and a link that opens the same route as walking directions in Google Maps (see below)
- A suggested visit order with approximate arrival times, based on each
  stop's opening hours within the visit window (see below)
- Ranked restaurant results with transparent component metrics
- Optional upload and validation of the full review JSONL

Uploaded files are session inputs and are not committed to GitHub.
Opening hours reflect the Yelp Open Dataset snapshot rather than live business
hours, and businesses without recorded hours are omitted when visit filtering
is enabled.

## Tours with several foods

The "Select multiple" toggle under the food picker in step 1 swaps the
single-food dropdown for a multi-select, starting with the food already
chosen. `src/food_tour/multi_food.py` builds the tour:

- Each food is ranked on its own with the usual score, because the score's
  shrinkage prior and volume terms compare a restaurant only with the other
  places serving the same food. Scores for different foods are therefore not
  compared with each other.
- The foods take turns, in the order they were picked: the best spot for each
  food, then the second best for each, and so on. The first stops of the tour,
  the alternates, and the full ranking table all follow this order, so every
  food gets stops before any food gets a second one.
- A restaurant that matches more than one chosen food is listed once, for the
  food it reached first, and its "also matches" column and "Why this stop"
  reasons name the others.
- "Close to each other" also takes turns: on each food's turn, its best spot
  within the distance limit of every stop already chosen joins the tour. A
  food with nothing nearby drops out and the others keep going. One location
  per chain and a restaurant used once across foods still apply. Each of the
  top 10 restaurants in the turn-taking list is tried as the first stop; the
  tour that covers the most foods, then has the highest combined score, wins.
- "Close to a starting point", the visit window, opening-hours ordering, and
  tour edits work as for one food. Changing the chosen foods resets the edits,
  just as changing the single food does.
- A warning appears in step 1 and Stop details when a chosen food has no
  matches, or has none of the tour's stops (for example, three foods and two
  stops), alongside the existing fewer-stops warning.
- Every later step labels each stop's food: tags on the step 1 and map stop
  lists, the map tooltips, a "For the ..." tag and per-food rank on each Stop
  details card, a food column in the ranking and itinerary tables, a "Food:"
  line per stop in the PDF, Word, calendar, and email exports (titled "Philly
  food tour: ..."), and per-food priors and tags in Model explained. Review
  highlights summarize each stop's own food and still read the review file
  once.

### Color-coded stops

On a tour of several foods, each food has a fixed color, so it looks the same
whatever else is picked: Philly Cheesesteak blue, Roast Pork Sandwich rust,
Hoagie green, Philadelphia Soft Pretzel mustard, Tomato Pie purple, Scrapple
teal, and Water Ice raspberry. A stop that serves more than one of the chosen
foods is charcoal with a gold ring and a "★ N of your foods" badge. White text
on every color meets the WCAG AA 4.5:1 contrast ratio, and every color comes
with the food's name in text, so color is never the only cue.

- Step 1 shows a legend above the tour, colors each stop's number, and tags
  each stop and alternate with every chosen food it serves.
- The map colors each marker by food (several-food stops get the gold ring),
  draws the route in neutral gray so the stops stand out, names the foods in
  each marker's tooltip, and shows the legend above a colored stop list.
- The map step's stop editor and each Stop details card use the same tags,
  and Stop details repeats the legend.
- Model explained colors each score bar's food tag, and the exports' "Food:"
  line becomes "Foods: A and B (serves 2 of your foods)" for such stops.
- The colors live in `FOOD_COLORS` in `src/food_tour/multi_food.py`.

## Distance filtering between top locations

`src/food_tour/distance.py` adds a walking-distance filter that runs after
ranking, so recommendation scores stay comparable with and without it.
Distances are straight-line (haversine) miles computed from Yelp latitude and
longitude; no routing service or API key is needed. The filter is on by
default at 1 mile, so a first tour is walkable; with it off, the tour takes
the top spots anywhere in the city. Any tour with more than 3 miles of walking
gets a warning on the map step, with a hint to turn the filter on or tighten
it. The app offers two modes:

- **Close to each other.** Each of the top 10 restaurants is tried as the
  first stop. From each one, restaurants are taken in ranking order, and each
  one joins the tour only if it is within the chosen limit of every stop
  already selected. The group with the highest combined recommendation score
  is kept, so a highly ranked outlier (for tomato pie, Marchiano's Bakery in
  Manayunk) no longer pulls the tour to a neighborhood with nothing else
  nearby. The largest gap between any two stops never exceeds the limit, and
  a "Number of stops"
  slider caps the tour length (2 to 15). When fewer restaurants fit than the
  slider asks for, the app shows a warning such as "You asked for 5 stops, but
  only 3 restaurants fit your filters," with a hint to loosen the distance,
  minimum reviews, or visit window.
- **Close to a starting point.** Keeps every ranked restaurant within the limit
  of a start: the top-ranked restaurant or one of eight landmarks (City Hall,
  Reading Terminal Market, Independence Hall, Italian Market, South Street,
  30th Street Station, Philadelphia Museum of Art, Rittenhouse Square).

The maximum distance ranges from 0.25 to 5 miles in quarter-mile steps. Results
gain a `miles from start` column, and the caption reports the farthest pair of
stops (or the farthest stop from the start). Walking routes are typically
20-40% longer than straight-line distance, which the app notes for users.

This answers the instructor's question of what a simple distance filter offers
compared with K-means: it directly chooses which top places to visit near each
other or near the user, while clustering only groups places by location.

Tested with the team's Philadelphia files (6,159 restaurants). For Philly
Cheesesteak with a 1-mile, 5-stop limit, the filter returns five spots whose
farthest pair is 0.97 miles apart. Starting at the Italian Market with a 1-mile
radius keeps 108 of 535 cheesesteak restaurants. Unit tests cover the distance
formula, both modes, the stop limit, the fewer-stops-than-requested message,
and empty inputs.

## One location per chain

`src/food_tour/chains.py` keeps a tour from listing the same chain several
times (for example, three Wawas). A "Show one location per chain" toggle, on by
default, merges rows whose names match after ignoring case, accents,
apostrophes, punctuation, a leading "The", and "&" versus "and". Names must
otherwise match, so "Wawa" and "Wawa Welcome America" stay separate.

The chain keeps the rank of its best-reviewed location, and the app shows the
location closest to the rest of the tour, along with that location's own
scores. A `chain locations` column counts how many locations were merged, and a
caption notes how many chains were collapsed. How "closest" is measured depends
on the distance setting:

- **No distance filter.** The chosen location has the smallest average
  straight-line distance to the best location of each of the top 10 other
  restaurants or chains.
- **Close to each other.** Each chain is considered once, at the rank of its
  best location. Among its locations within the limit of every stop already
  chosen, the one with the smallest average distance to those stops joins the
  tour, so a chain is skipped only when none of its locations fit. If the chain
  is the first stop, the top 10 other restaurants are the reference instead.
- **Close to a starting point.** Locations outside the radius are dropped
  first, then the remaining locations of each chain are compared as in the
  no-filter case.

Unit tests in `tests/test_chains.py` cover name matching, the location choice
in each mode, rank preservation, unnamed rows, and empty inputs.

## Visit order by opening hours

`src/food_tour/schedule.py` turns the tour into a timed plan when the visit
day and time filter is on. The "Your tour" table below the ranked results then
shows a `visit order`, an approximate `arrive around` time, the day's hours,
the score, and the leg miles described in the next section (plus
`miles from start` when a distance filter is on).
The stops scheduled are the tour picked by the "Close to each other"
filter, or otherwise the top restaurants, with a "Stops in tour" slider
(up to 15, default 5).

The plan uses the weekly hours recorded in Yelp and tries to avoid zigzagging
across town. It schedules a few candidate orders and keeps the best one:

- **Soonest available:** starting at the window's start time, repeatedly pick
  the stop that can be visited soonest. Restaurants open at the start come
  first; one that opens later is scheduled once it opens, and the plan waits
  for it only when nothing else is open. Ties go to the stop that closes
  sooner, then the higher-ranked one.
- **Soonest available, nearest first:** the same, but ties go to the stop
  nearest the walker (tried from the landmark start, or from every possible
  first stop). Without this, a group of places that are all open at noon
  would be visited in rank order, which for a multi-food tour (where foods
  take turns in the ranking) bounces between neighborhoods.
- **Shortest walk:** the walking order described in the next section, and
  its reverse, with the plan waiting for any stop that opens later.

The winner fits the most stops in the window, then has the least walking plus
waiting time. While comparing orders, walks are estimated from the
straight-line distance times 1.3 for city streets, at 20 minutes a mile. It
can never fit fewer stops than the soonest-available order alone (the
original rule).

- The full stay must finish by closing and by the end of the tour window.
  Finishing exactly at either deadline is allowed. Each stop takes the
  "Minutes at each stop" you choose (10 to 120, default 30). The walk to the
  next stop is added after that stay.
- Once the order is chosen, the app fetches the street walking route for it
  and re-times the visits with the routed walking minutes. If the real walks
  push a stop past closing or past the window, it is dropped and the shorter
  route measured again. A tour from a landmark also counts the walk from the
  landmark to the first stop. These times drive the itinerary, the stop notes,
  and every export (calendar, PDF, Word, email). When routing is unavailable,
  the straight-line estimate is used.
- Stops whose full stay cannot fit are listed last as "Doesn't fit
  window", with a warning suggesting fewer minutes per stop, fewer stops, or a
  later end time.

On a cheesesteak plus tomato pie tour within 2 miles of a landmark, this cut
the planned walk by 15-45% (for example 8.1 to 6.2 straight-line miles from
City Hall on a Saturday, 11 AM to 6 PM), with the same six stops fitting.

Overnight hours from the previous day count (a Sunday 8 PM–3 AM bar is open at
1 AM on Monday). Times are approximate because walking time between stops is
folded into the per-stop minutes rather than routed. The raw Yelp hours travel
with each ranked row in a hidden `hours_json` column.

Unit tests in `tests/test_schedule.py` cover open-at-start ordering, waiting
for a later opening, the closing-time and rank tie-breaks, stops that close or
fall past the window, overnight hours, and invalid inputs, plus walking
same-time stops in a line, starting near the landmark, opening hours
outranking distance, and never fitting fewer stops than before.

## Tour map and walking route

`src/food_tour/route.py` powers the "Your tour" section, which appears below
the ranked results whenever any restaurants match. The tour is the stops
picked by the "Close to each other" filter, or otherwise the top restaurants,
with a "Stops in tour" slider (up to 15, default 5).

**Visit order.**

- When the visit day and time filter is on, the stops keep the opening-hours
  order from the previous section (which already weighs walking distance),
  and stops that don't fit the window are left off the map.
- When someone reorders stops by hand, their order is kept. A stop they add
  afterwards is slotted in where it adds the least walking instead of being
  tacked on at the end.
- Otherwise the app builds a short walking route. It tries each stop as the
  first one, walks to the nearest unvisited stop each time (nearest
  neighbor), then reverses any stretch of the route that makes it shorter
  (2-opt), and keeps the shortest result. The route is one-way and does not
  return to the first stop. With up to 15 stops this takes well under a
  second.
- When "Close to a starting point" uses a landmark, the walk starts at that
  landmark, which appears on the map as a blue "S" marker.

**Street walking routes.** `src/food_tour/walking.py` asks the free FOSSGIS
OSRM server (`routing.openstreetmap.de/routed-foot`) for a walking route
through the stops in order. It routes on OpenStreetMap streets, sidewalks,
and paths with a pedestrian profile, and needs no API key or account. One
request covers the whole tour and returns the street-following line for the
map plus the distance and walking time of each leg. The visiting order itself
is still chosen with straight-line distances, which keeps the order instant
and the request count to one per tour.

- The server is a donated public service with a fair-use policy, so the app
  sends a descriptive User-Agent, waits at most 5 seconds, and caches each
  route for a day (`st.cache_data`), so moving sliders back and forth does
  not resend the same request. Failed requests are not cached, but after a
  failure the app stops asking for 5 minutes (shared by every visitor), so an
  outage doesn't make each click wait for a timeout. Routes already cached
  are still used during that time.
- If the server is slow, down, or returns an unexpected answer, the app falls
  back to straight lines and straight-line miles, and shows a note that real
  walks are usually 20-40% longer.
- The free server is fine for a class project and demos. A deployment with
  heavy traffic should run its own OSRM or Valhalla server, or use a paid
  service such as OpenRouteService or Google; only `FOOT_ROUTING_URL` in
  `walking.py` would need to change for another OSRM server.

**Table and map.** The table adds a `walk order` (in walking mode), a
`walk from previous` column with each leg's miles along the streets, a
`walking minutes` column, and a `walked so far` running total (straight-line
miles, without minutes, in the fallback). Metrics show the total walk and
walking time. The map draws numbered markers (1, 2, 3, ...) joined by the
street route in visiting order; hovering a marker shows the name, address,
and leg distance and time. Walking times assume a steady pace and leave out
time spent eating. The opening-hours schedule adds these walking minutes to
the time at each stop.

**Public restrooms.** `src/food_tour/restrooms.py` combines four verified
city venues (Philly Phlush and the Independence Visitor Center) with a bundled
OpenStreetMap snapshot (`data/philadelphia_osm_restrooms.json`, about 100
listings). The map shows every listing within 0.35 miles of the route line,
plus, for any stop with nothing that close, its closest listing up to a mile
away, so stops in thinly mapped areas still get a pin. Each pin says which
stop it is nearest and how far, and a caption names stops with no listing
within 0.35 miles. The OpenStreetMap data is sparse in South Philadelphia
(only a handful of listings south of South Street), so those stops often
show a farther pin or none. Tests are in `tests/test_restrooms.py`.

**Why not an embedded Google map.** Google's embedded maps and its
JavaScript, Directions, and Distance Matrix APIs all need a Google Cloud API
key with billing turned on, and the key would have to be stored and kept out
of the repository. Instead:

- The map uses pydeck (already installed with Streamlit) on CARTO's free
  basemap, which is built on OpenStreetMap data and needs no key or account.
- An "Open walking route in Google Maps" button uses Google's documented,
  key-free directions link
  (`https://www.google.com/maps/dir/?api=1&origin=...&destination=...&waypoints=...&travelmode=walking`)
  with each stop's Yelp coordinates, in the same order. Google then shows real
  street-by-street walking directions, distance, and time. One link holds at
  most 11 points (origin, destination, and 9 stops in between), so a longer
  route is split into parts, each starting where the previous one ended.

Unit tests in `tests/test_route.py` cover the walking order (including a
fixed start and text coordinates from the CSV), the 2-opt step, leg and
total distances, the Google Maps links (waypoint order, start as origin,
splitting long routes, single stops), and the map markers, line, and zoom.
`tests/test_walking.py` uses a canned routing response, without network
access, to cover the request URL and User-Agent, parsing legs and the route
line, rejecting bad or mismatched answers, the offline fallback, and street
legs and minutes in the table and tooltips.

## Stop details

The "3. Stop details" step (between the map and "4. Details & stats") gives
one card per tour stop. Cards are numbered exactly like the map markers, and
stops that don't fit the visit window follow at the end, marked "not on the
map". `src/food_tour/stop_details.py` builds the content:

- **Address and hours.** The street address with city, state, and ZIP, a
  key-free Google Maps search link that opens the place's card, and all seven
  days of Yelp hours, with the visit day in bold.
- **Why this stop.** Plain-language reasons from the ranking: the stop's rank
  among all matches and its score, how many reviews mention the food and the
  share that read as positive, its overall Yelp stars, whether it leads the
  tour in food reviews or positivity, and chain and distance notes.
- **Timing notes.** With a visit window, the app replays the visit plan to
  get each stop's arrival and closing time, then calls out:
  - Warnings when the full stay cannot fit business hours or the tour window.
    A warning also flags businesses Yelp marks as closed for good.
  - Info notes when a stop is closed when the tour starts (with its real
    opening time, explaining why it comes later in the route) or when the tour
    waits for it to open.
  - Without a visit window, the days the stop is closed, or that Yelp has no
    hours for it.
  The step also repeats the "doesn't fit the window" and fewer-stops warnings.
- **What reviewers say.** An optional compact JSON supplies review counts,
  the share of 4–5-star reviews, and common words for covered restaurants and
  dishes. See the [compact review highlights spec](COMPACT_REVIEW_HIGHLIGHTS_DESIGN.md)
  for generation and validation. With a full review JSONL upload, the
  "Summarize reviews for uncovered stops" button streams the file once (other
  businesses' lines are skipped with a quick text check) and keeps only the
  sentences that mention the selected food, up to the 1,500 most recent per
  stop. `src/food_tour/review_highlights.py` then shows the words reviewers
  use most often with the food (counted once per review, ignoring common words
  and the food's own name) and quotes up to three 4-5 star sentences and one
  1-2 star sentence. Quotes are the sentences that best match those common
  words, favoring reviews other users voted useful and skipping near-duplicates.
  Results are kept for the session, so revisiting the step is instant.

The summaries are extractive rather than written by a large language model,
so they need no API key or paid service and every quote is a real review
sentence. Unit tests in `tests/test_stop_details.py` and
`tests/test_review_highlights.py` cover the address and map link, the replayed
visit plan, each timing note, the "why" reasons, review collection, themes,
quote selection, and empty inputs.

## Take your plan with you

The bottom of the "3. Stop details" step offers take-home copies of the tour.
`src/food_tour/export.py` gathers the plan once (stops in map order, arrival
times, walking legs, full addresses, Google Maps links, opening-hours notes,
the "why this stop" reasons, and all seven days of hours) and writes it out as:

- **PDF** for printing or sharing on a phone, with clickable map and walking
  directions links.
- **Word document (.docx)** for editing before the trip.
- **Calendar file (.ics)** with one event per mapped stop on the chosen tour
  date, in Philadelphia time (America/New_York). Each event lasts the minutes
  per stop and holds the address, map link, timing notes, and reasons. It
  opens in Google Calendar, Apple Calendar, and Outlook.
- **Email draft.** An "Open an email draft" button is a `mailto:` link that
  opens the person's own mail app with the plan in a new message. The optional
  email box only fills in the To line; the app never sends or stores it.
  Because many mail apps cut off long links, the body drops detail (reasons,
  then map links, then later stops) until it fits, and points to the PDF.

The tour date defaults to the next date that falls on the planned visit day,
and the step warns if a different weekday is picked. Without a visit window,
the person picks a start time and suggested times allow the minutes per stop
plus the walk to the next stop.

All four exports are built with the Python standard library, so they need no
new packages, accounts, email service, or API keys. Unit tests in
`tests/test_export.py` check stop order and times, the email link's length
limit, calendar escaping, line folding, and time zone, that every Word part is
well-formed XML, and that the PDF's cross-reference table points at each object.

## Model explained

The "5. Model explained" step, after "4. Details & stats", explains the
project to a data-science audience. `src/food_tour/model_explained.py` builds
its content:

- **Data source and date.** A citation for the Yelp Open Dataset (with a
  BibTeX entry) and its effective date. The date was measured, not assumed:
  scanning every review's `date` field in the team's copy shows reviews from
  2005-02-16 to 2022-01-19 (6,990,280 reviews in total, 708,284 for the
  6,159 Philadelphia food businesses), and the JSON files in
  `yelp_dataset.tar` are timestamped 2022-01-19. Hours, open flags, stars,
  and review counts describe businesses as of that snapshot.
- **Pipeline.** Six steps from raw Yelp JSON to a walking tour.
- **Sentiment model.** Labels, sampling, features, classifier, accuracy, why
  it was chosen, and its caveats (noisy star labels, review-to-sentence
  domain shift, the hard neutral class).
- **Recommendation score.** The formula rendered in LaTeX, with weights and
  the prior strength read from `ranking.py` so the page cannot drift from the
  model, an explanation of the shrinkage and log-volume terms, and the
  alternatives considered.
- **Live score breakdown.** Stacked bars split each current tour stop's
  score into its sentiment, food-volume, and food-specialty points.
- **Design decisions.** What, why, and trade-off cards for food matching,
  the distance filter versus K-means, "close to each other" selection from several starting stops,
  the fewer-stops warning, opening-hours ordering, the walking order, chain
  consolidation, API-free review highlights, and the free map and restroom
  data.
- **Limitations and next steps.**

Unit tests in `tests/test_model_explained.py` check that the score parts add
up to each score, the pooled prior, the citation and date, that weights come
from the ranking module, and HTML escaping.

## Planned next features

- Total walking budget and a breakdown of the expected finish time
- Feasible replacement suggestions for stops that do not fit
- Calendar-date filtering for holidays and special closures
- More restroom data for South Philadelphia, such as Free Library branches and
  other public buildings with restrooms
- User control over rating versus travel-distance preference
- A compact food-tour recommendation view
- Custom starting point: type an address or use the browser's location instead
  of picking a landmark
- Load files automatically from `data/processed/` when running locally, so
  teammates skip the upload step
