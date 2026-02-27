"""
Deterministic word-to-number parser for dollar amounts in legal documents.

Replaces `word2number` which has known bugs with phrases like
"one million two hundred thousand" (it returns 1,201,200 instead of 1,200,000).

This parser handles the number patterns found in deeds and legal documents.
It is pure Python with zero dependencies — fully auditable.
"""

import re

ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}

TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

SCALES = {"hundred", "thousand", "million", "billion"}

# Words to strip from legal deed amount text
FILLER_WORDS = {
    "dollars", "dollar", "only", "exactly", "the", "of", "a",
    "cents", "usd", "us", "no", "and/100",
}

# Patterns to strip: "00/100", "50/100", etc. (fractional cent notation in deeds)
FRACTION_PATTERN = re.compile(r"\d{1,2}/100")


def words_to_number(text: str) -> int:
    """
    Convert a written-out number to an integer.

    Examples:
        "one million two hundred thousand" -> 1_200_000
        "One Million Two Hundred Fifty Thousand Dollars" -> 1_250_000
        "five hundred thousand" -> 500_000
        "Twenty-Five Thousand Dollars and 00/100" -> 25_000
        "twelve" -> 12

    Raises ValueError if the text cannot be parsed.
    """
    # Normalize: lowercase, strip filler, handle hyphens
    text = text.lower().strip()
    text = text.replace("-", " ")
    text = text.replace("&", "and")

    # Remove fractional cent notation: "00/100", "50/100", etc.
    text = FRACTION_PATTERN.sub("", text)

    # Remove "and" — common in legal amounts ("one hundred and fifty")
    text = text.replace(" and ", " ").replace(",", " ")

    words = [w for w in text.split() if w.strip() and w not in FILLER_WORDS]

    if not words:
        raise ValueError(f"No number words found in: '{text}'")

    # Filter out any remaining non-number tokens with a helpful message
    valid_vocab = set(ONES) | set(TENS) | SCALES
    unrecognized = [w for w in words if w not in valid_vocab]
    if unrecognized:
        raise ValueError(
            f"Unrecognized words in amount: {unrecognized}. "
            f"Input was: '{text}'"
        )

    # Parse using standard grouping algorithm:
    #   current accumulates small numbers within a group.
    #   When a scale word is hit, it multiplies/adds to result.
    #
    # "one million two hundred thousand" ->
    #   current=1, hit "million" -> result += 1*1M, current=0
    #   current=2, hit "hundred" -> current=200
    #   hit "thousand" -> result += 200*1K, current=0
    #   final: result=1,200,000

    result = 0       # Running total for large scales already processed
    current = 0      # Accumulator for the current group

    for word in words:
        if word in ONES:
            current += ONES[word]
        elif word in TENS:
            current += TENS[word]
        elif word == "hundred":
            if current == 0:
                current = 1
            current *= 100
        elif word == "thousand":
            if current == 0:
                current = 1
            result += current * 1_000
            current = 0
        elif word == "million":
            if current == 0:
                current = 1
            result += current * 1_000_000
            current = 0
        elif word == "billion":
            if current == 0:
                current = 1
            result += current * 1_000_000_000
            current = 0

    result += current

    if result == 0 and "zero" not in words:
        raise ValueError(f"Parsed amount is 0 but input doesn't say 'zero': '{text}'")

    return result
