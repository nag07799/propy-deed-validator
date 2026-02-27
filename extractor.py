"""
LLM-based extraction: parses messy OCR text into structured DeedData.

IMPORTANT DESIGN DECISION:
  The LLM is ONLY used for text extraction / normalization.
  ALL validation (dates, amounts, business rules) is done
  deterministically in validator.py — never by the LLM.
"""

import json
import re
from datetime import date
from openai import OpenAI, AuthenticationError, RateLimitError, APIConnectionError

from models import DeedData


EXTRACTION_PROMPT = """You are a document data-extraction assistant.
Given raw OCR text of a property deed, extract EXACTLY these fields as JSON:

{
  "document_number": "string — the doc/deed number",
  "county": "string — county name as written in the text",
  "state": "string — two-letter state code",
  "date_signed": "string — YYYY-MM-DD or null if not found",
  "date_recorded": "string — YYYY-MM-DD or null if not found",
  "grantor": "string — full name of grantor",
  "grantee": "string — full name(s) of grantee",
  "amount_numeric": "number — the dollar amount from digits (no $ or commas)",
  "amount_words": "string — the dollar amount as written in words, exactly as it appears",
  "apn": "string — assessor parcel number as written",
  "status": "string — document status"
}

Rules:
- Extract values EXACTLY as they appear. Do NOT correct or fix anything.
- For county, keep the abbreviation/short form as-is (e.g. "S. Clara" stays "S. Clara").
- For amount_words, copy the parenthetical text verbatim without the parentheses.
- If a field is not present in the document, use null for that field.
- Return ONLY valid JSON, no markdown fences, no commentary.
"""

REQUIRED_FIELDS = [
    "document_number", "county", "state", "date_signed", "date_recorded",
    "grantor", "grantee", "amount_numeric", "amount_words", "apn", "status",
]


def _extract_json(raw: str) -> dict:
    """
    Robustly extract a JSON object from LLM output.

    Handles: raw JSON, markdown-fenced JSON, JSON with surrounding text.
    """
    # Try direct parse first (ideal case)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Strip markdown fences: ```json ... ``` or ~~~ ... ~~~
    defenced = re.sub(r"^```\w*\n?", "", raw.strip())
    defenced = re.sub(r"\n?```$", "", defenced.strip())
    try:
        return json.loads(defenced)
    except json.JSONDecodeError:
        pass

    # Last resort: find the first { ... } block via regex
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    raise ValueError(f"Could not extract valid JSON from LLM response:\n{raw[:500]}")


def _clean_amount(value) -> float:
    """
    Clean and convert an amount value to float.

    Handles: 1250000, "1250000", "$1,250,000.00", "1,250,000", etc.
    """
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace("$", "").replace(",", "").strip()
        return float(cleaned)
    raise ValueError(f"Cannot parse amount: {value!r}")


def _parse_date(value, field_name: str) -> date:
    """
    Parse a date value from LLM output.

    Handles: "2024-01-15", None, "N/A", "".
    Raises ValueError with a clear message on failure.
    """
    if value is None or (isinstance(value, str) and value.strip().lower() in ("", "n/a", "null", "unknown")):
        raise ValueError(f"Field '{field_name}' is missing or not a valid date (got: {value!r})")
    return date.fromisoformat(str(value).strip())


def extract_deed_data(ocr_text: str, client: OpenAI, model: str = "gpt-4o-mini") -> DeedData:
    """
    Call the LLM to extract structured data from raw OCR text.

    Raises:
        ValueError: If the LLM output cannot be parsed or is missing required fields.
        AuthenticationError: If the API key is invalid.
        RateLimitError: If the API rate limit is hit.
        APIConnectionError: If the API is unreachable.
    """
    if not ocr_text or not ocr_text.strip():
        raise ValueError("OCR text is empty — nothing to extract.")

    response = client.chat.completions.create(
        model=model,
        temperature=0,
        max_tokens=1000,
        timeout=30,
        messages=[
            {"role": "system", "content": EXTRACTION_PROMPT},
            {"role": "user", "content": ocr_text},
        ],
    )

    raw_content = response.choices[0].message.content
    if not raw_content:
        raise ValueError("LLM returned an empty response.")

    parsed = _extract_json(raw_content.strip())

    # Validate all required fields are present
    missing = [f for f in REQUIRED_FIELDS if f not in parsed]
    if missing:
        raise ValueError(f"LLM response is missing required fields: {missing}")

    return DeedData(
        document_number=str(parsed.get("document_number") or "UNKNOWN"),
        county=str(parsed.get("county") or ""),
        state=str(parsed.get("state") or ""),
        date_signed=_parse_date(parsed["date_signed"], "date_signed"),
        date_recorded=_parse_date(parsed["date_recorded"], "date_recorded"),
        grantor=str(parsed.get("grantor") or ""),
        grantee=str(parsed.get("grantee") or ""),
        amount_numeric=_clean_amount(parsed["amount_numeric"]),
        amount_words=str(parsed.get("amount_words") or ""),
        apn=str(parsed.get("apn") or ""),
        status=str(parsed.get("status") or "UNKNOWN"),
    )
