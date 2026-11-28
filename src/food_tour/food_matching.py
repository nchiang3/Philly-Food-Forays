"""Simple, explainable matching for Philadelphia's signature foods."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher


FOOD_ALIASES: dict[str, tuple[str, ...]] = {
    "Philly Cheesesteak": (
        "philly cheesesteak",
        "philadelphia cheesesteak",
        "cheesesteak",
        "cheese steak",
    ),
    "Roast Pork Sandwich": (
        "roast pork sandwich",
        "roasted pork sandwich",
        "roast pork",
        "pork sandwich",
    ),
    "Hoagie": (
        "hoagie",
        "hoagies",
        "hoagy",
        "hoagys",
    ),
    "Philadelphia Soft Pretzel": (
        "philadelphia soft pretzel",
        "philly soft pretzel",
        "soft pretzel",
        "soft pretzels",
        "pretzel",
        "pretzels",
    ),
    "Tomato Pie": (
        "tomato pie",
        "tomato pies",
    ),
    "Scrapple": ("scrapple",),
    "Water Ice": (
        "water ice",
        "wooder ice",
        "italian ice",
        "gelati",
    ),
}


def normalize_text(text: str) -> str:
    """Normalize capitalization, accents, punctuation, and whitespace."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    lowercase = ascii_text.casefold().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", lowercase)).strip()


def _token_similar(left: str, right: str) -> bool:
    if left == right:
        return True
    if min(len(left), len(right)) <= 3:
        return False
    if left[0] != right[0] or abs(len(left) - len(right)) > 2:
        return False
    return SequenceMatcher(None, left, right).ratio() >= 0.84


# Words that look like a food word to the fuzzy matcher but are not food:
# "gelatin" is close to "gelati", and "scraped" or "scrapped" to "scrapple".
NEVER_FUZZY = frozenset(
    """
    gelatin gelatine gelatins gelatiny gelatinous
    scrape scraped scrapes scraping scrapped scrapper scrapping scrappy
    """.split()
)

# A food mentioned right after one of these is a comparison, not the food
# being eaten: "fancier than a cheesesteak", "instead of a hoagie".
COMPARISON_WORDS = frozenset({"than", "besides"})
COMPARISON_LOOKBACK = 3

# A pretzel bun, pretzel crust or chocolate-covered pretzel is not a
# Philadelphia soft pretzel.
NOT_SOFT_PRETZEL_NEXT = frozenset(
    """
    bun buns roll rolls bread crust crusted encrusted crumb crumbs crumble
    chip chips piece pieces rod rods stick sticks coated bagel bagels
    """.split()
)
NOT_SOFT_PRETZEL_BEFORE = frozenset(
    "caramel chocolate covered crushed dipped butterscotch yogurt".split()
)
# A bare "pretzel" next to these words is an ice cream flavor or a dessert
# topping. "Soft pretzel" still counts.
PRETZEL_DESSERT_CONTEXT = frozenset(
    """
    cream flavor flavors flavour scoop scoops sundae milkshake shake cone
    gelato custard fudge brownie cookie cookies cheesecake
    """.split()
)

# Chinese and Vietnamese roast pork (char siu, banh mi) is a different dish
# from the Philadelphia roast pork sandwich.
ASIAN_ROAST_PORK_CONTEXT = frozenset(
    """
    noodle noodles rice duck wonton wontons mein congee bun buns bao siu
    dumpling dumplings ramen pho soup chow vermicelli dim sum cantonese
    chinese chinatown hong kong banh
    """.split()
)
# "Pork sandwich" after these is a different sandwich.
OTHER_PORK_SANDWICH_BEFORE = frozenset(
    "pulled bbq barbecue barbeque smoked jerk cuban shredded".split()
)

Hit = tuple[str, int, int]


def _find_phrase(tokens: list[str], phrase: tuple[str, ...]) -> list[int]:
    width = len(phrase)
    return [
        index
        for index in range(len(tokens) - width + 1)
        if tuple(tokens[index : index + width]) == phrase
    ]


def _food_hits(tokens: list[str], normalized: str) -> list[Hit]:
    """Every place a food is mentioned, as ``(food, first, past_last)``."""
    padded = f" {normalized} "
    hits: list[Hit] = []
    for food, aliases in NORMALIZED_ALIASES.items():
        for alias_tokens in aliases:
            # The substring test is fast and rules out most sentences.
            if f" {' '.join(alias_tokens)} " in padded:
                hits.extend(
                    (food, index, index + len(alias_tokens))
                    for index in _find_phrase(tokens, alias_tokens)
                )

    # Fuzzy comparison is limited to distinctive food words and phrases. The
    # first-letter index avoids comparing every word with every alias.
    for index, token in enumerate(tokens):
        if token in NEVER_FUZZY:
            continue
        for target, food in FUZZY_SINGLE_BY_INITIAL.get(token[0], ()):
            if _token_similar(token, target):
                hits.append((food, index, index + 1))
        for phrase, food in FUZZY_PHRASE_BY_INITIAL.get(token[0], ()):
            window = tokens[index : index + len(phrase)]
            if len(window) == len(phrase) and all(
                actual not in NEVER_FUZZY and _token_similar(actual, expected)
                for actual, expected in zip(window, phrase)
            ):
                hits.append((food, index, index + len(phrase)))
    return hits


def _is_real_mention(hit: Hit, tokens: list[str], words: set[str]) -> bool:
    """Drop comparisons and look-alike dishes; keep everything else."""
    food, first, last = hit
    before = tokens[max(0, first - COMPARISON_LOOKBACK) : first]
    if COMPARISON_WORDS.intersection(before) or "instead of" in " ".join(before):
        return False
    previous = tokens[first - 1] if first > 0 else ""
    following = tokens[last] if last < len(tokens) else ""
    matched = tokens[first:last]

    if food == "Philadelphia Soft Pretzel":
        if following in NOT_SOFT_PRETZEL_NEXT or previous in NOT_SOFT_PRETZEL_BEFORE:
            return False
        if "soft" not in matched and PRETZEL_DESSERT_CONTEXT & words:
            return False
    if food == "Roast Pork Sandwich":
        if "banh" in words:
            return False
        if "sandwich" not in matched and ASIAN_ROAST_PORK_CONTEXT & words:
            return False
        if matched == ["pork", "sandwich"] and previous in OTHER_PORK_SANDWICH_BEFORE:
            return False
    return True


def match_foods(text: str) -> list[str]:
    """Return canonical foods mentioned in review text.

    The matcher combines curated aliases with conservative token-level fuzzy
    matching. This handles capitalization, punctuation, plurals, and modest
    misspellings while keeping every match explainable. A few context rules
    then drop mentions that are not the food itself: comparisons ("better
    than a cheesesteak"), pretzel buns and pretzel ice cream flavors, Chinese
    roast pork, other pork sandwiches, and words that only look like a food
    ("gelatin", "scraped").
    """
    normalized = normalize_text(text)
    tokens = normalized.split()
    if not tokens:
        return []
    words = set(tokens)
    matches = {
        hit[0]
        for hit in _food_hits(tokens, normalized)
        if _is_real_mention(hit, tokens, words)
    }
    return [food for food in FOOD_ALIASES if food in matches]


def extract_food_snippets(text: str) -> dict[str, str]:
    """Return only the review sentences that mention each supported food."""
    snippets: dict[str, list[str]] = {}
    sentences = re.split(r"(?<=[.!?])\s+|[\r\n]+", text)
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        for food in match_foods(sentence):
            snippets.setdefault(food, []).append(sentence)
    return {food: " ".join(parts) for food, parts in snippets.items()}


NORMALIZED_ALIASES: dict[str, tuple[tuple[str, ...], ...]] = {
    food: tuple(tuple(normalize_text(alias).split()) for alias in aliases)
    for food, aliases in FOOD_ALIASES.items()
}

FUZZY_SINGLE_BY_INITIAL: dict[str, tuple[tuple[str, str], ...]] = {
    "c": (("cheesesteak", "Philly Cheesesteak"),),
    "h": (("hoagie", "Hoagie"),),
    "p": (("pretzel", "Philadelphia Soft Pretzel"),),
    "s": (("scrapple", "Scrapple"),),
}

FUZZY_PHRASE_BY_INITIAL: dict[str, tuple[tuple[tuple[str, ...], str], ...]] = {
    "r": ((('roast', 'pork'), "Roast Pork Sandwich"),),
    "t": ((('tomato', 'pie'), "Tomato Pie"),),
    "w": ((('water', 'ice'), "Water Ice"), (('wooder', 'ice'), "Water Ice")),
    "i": ((('italian', 'ice'), "Water Ice"),),
}
