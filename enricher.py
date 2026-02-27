"""
County enrichment: resolves abbreviated/messy county names to official names.

DESIGN DECISION:
  This uses stdlib difflib for fuzzy matching — NO LLM involved.
  County name resolution is a lookup problem, not a generation problem.
  Using deterministic fuzzy matching means the result is reproducible
  and auditable, unlike an LLM call which could vary between runs.
"""

import json
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

from models import DeedData, EnrichedDeed


# Common abbreviations found in OCR-scanned legal docs.
# IMPORTANT: Longer prefixes must come before shorter ones.
# "St." must be checked before "S." to avoid "St. Johns" -> "Santa. Johns".
ABBREVIATIONS = [
    ("st.", "saint"),
    ("ft.", "fort"),
    ("mt.", "mount"),
    ("s.", "santa"),
    ("n.", "north"),
    ("e.", "east"),
    ("w.", "west"),
]


def _expand_abbreviations(name: str) -> str:
    """Expand known abbreviations: 'S. Clara' -> 'santa clara'."""
    name_lower = name.lower().strip()
    for abbr, full in ABBREVIATIONS:
        name_lower = name_lower.replace(abbr, full)
    return name_lower.strip()


def _similarity(a: str, b: str) -> float:
    """Compute similarity ratio between two strings."""
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def load_counties(path: str = "counties.json") -> list[dict]:
    """
    Load the county reference data from JSON.

    Raises ValueError with a clear message if the file is missing or malformed.
    """
    file_path = Path(__file__).parent / path
    try:
        with open(file_path, "r") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise ValueError(f"County reference file not found: {file_path}")
    except json.JSONDecodeError as e:
        raise ValueError(f"County reference file is not valid JSON: {e}")

    # Validate each entry has required keys
    for i, entry in enumerate(data):
        if "name" not in entry or "tax_rate" not in entry:
            raise ValueError(
                f"County entry at index {i} is missing 'name' or 'tax_rate': {entry}"
            )

    return data


def match_county(raw_county: str, counties: list[dict], threshold: float = 0.6) -> Optional[dict]:
    """
    Match a raw/abbreviated county name to official county records.

    Strategy (deterministic, no LLM):
      1. Guard against empty input
      2. Expand known abbreviations (S. -> Santa, St. -> Saint, etc.)
      3. Try exact match on expanded name
      4. Fall back to fuzzy similarity scoring
      5. Require minimum threshold to prevent false matches

    Returns the matched county dict, or None if no match found.
    """
    if not raw_county or not raw_county.strip():
        return None

    expanded = _expand_abbreviations(raw_county)

    best_match = None
    best_score = 0.0

    for county in counties:
        official = county["name"].lower()

        # Exact match after expansion
        if expanded == official:
            return county

        # Fuzzy match
        score = _similarity(expanded, official)
        if score > best_score:
            best_score = score
            best_match = county

    if best_score >= threshold:
        return best_match

    return None


def enrich_deed(deed: DeedData, counties_path: str = "counties.json") -> EnrichedDeed:
    """
    Enrich a DeedData with official county name and tax rate.

    Raises ValueError if county cannot be matched.
    """
    counties = load_counties(counties_path)
    matched = match_county(deed.county, counties)

    if matched is None:
        raise ValueError(
            f"Could not match county '{deed.county}' to any known county. "
            f"Available: {[c['name'] for c in counties]}"
        )

    return EnrichedDeed(
        deed=deed,
        county_official_name=matched["name"],
        tax_rate=matched["tax_rate"],
        estimated_annual_tax=round(deed.amount_numeric * matched["tax_rate"], 2),
    )
