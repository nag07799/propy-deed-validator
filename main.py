"""
Bad Deed Validator — Main Orchestrator
======================================

Pipeline:
  1. EXTRACT  — LLM parses messy OCR text into structured data
  2. ENRICH   — Deterministic fuzzy matching resolves county name + tax rate
  3. VALIDATE — Deterministic code checks catch logical errors
  4. REPORT   — Print results with clear pass/fail verdict

The LLM touches step 1 ONLY. Steps 2-4 are pure code.
This is "paranoid engineering" — we assume the LLM might be wrong
and verify everything it produced.
"""

import os
import sys
from dotenv import load_dotenv
from openai import OpenAI, AuthenticationError, RateLimitError, APIConnectionError

from extractor import extract_deed_data
from enricher import enrich_deed
from validator import validate_deed


# ──────────────────────────────────────────────
# The raw OCR input (ugly on purpose)
# ──────────────────────────────────────────────
RAW_OCR_TEXT = """*** RECORDING REQ ***
Doc: DEED-TRUST-0042
County: S. Clara  |  State: CA
Date Signed: 2024-01-15
Date Recorded: 2024-01-10
Grantor:  T.E.S.L.A. Holdings LLC
Grantee:  John  &  Sarah  Connor
Amount: $1,250,000.00 (One Million Two Hundred Thousand Dollars)
APN: 992-001-XA
Status: PRELIMINARY
*** END ***"""


def print_header(text: str):
    width = 60
    print("\n" + "=" * width)
    print(f"  {text}")
    print("=" * width)


def print_deed_data(deed):
    print(f"  Document:      {deed.document_number}")
    print(f"  County:        {deed.county}")
    print(f"  State:         {deed.state}")
    print(f"  Date Signed:   {deed.date_signed}")
    print(f"  Date Recorded: {deed.date_recorded}")
    print(f"  Grantor:       {deed.grantor}")
    print(f"  Grantee:       {deed.grantee}")
    print(f"  Amount ($):    ${deed.amount_numeric:,.2f}")
    print(f"  Amount (words): {deed.amount_words}")
    print(f"  APN:           {deed.apn}")
    print(f"  Status:        {deed.status}")


def main():
    load_dotenv()

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("ERROR: OPENAI_API_KEY not found in .env file.")
        sys.exit(1)

    client = OpenAI(api_key=api_key)

    # ── STEP 1: LLM Extraction ──────────────────────
    print_header("STEP 1: LLM Extraction")
    print("  Sending OCR text to LLM for structured extraction...")

    try:
        deed = extract_deed_data(RAW_OCR_TEXT, client)
    except AuthenticationError:
        print("\n  FATAL: Invalid OpenAI API key. Check your .env file.")
        sys.exit(1)
    except RateLimitError:
        print("\n  FATAL: OpenAI rate limit exceeded. Try again later.")
        sys.exit(1)
    except APIConnectionError:
        print("\n  FATAL: Cannot connect to OpenAI API. Check your internet connection.")
        sys.exit(1)
    except ValueError as e:
        print(f"\n  FATAL: LLM extraction failed — {e}")
        sys.exit(1)

    print("  Extraction complete.\n")
    print_deed_data(deed)

    # ── STEP 2: County Enrichment ────────────────────
    print_header("STEP 2: County Enrichment (Fuzzy Match)")
    print(f"  Raw county from OCR:  '{deed.county}'")

    try:
        enriched = enrich_deed(deed)
    except ValueError as e:
        print(f"\n  FATAL: County enrichment failed — {e}")
        sys.exit(1)

    print(f"  Matched to:           '{enriched.county_official_name}'")
    print(f"  Tax rate:             {enriched.tax_rate:.1%}")
    print(f"  Est. annual tax:      ${enriched.estimated_annual_tax:,.2f}")

    # ── STEP 3: Deterministic Validation ─────────────
    print_header("STEP 3: Deterministic Validation")
    print("  Running sanity checks (pure code, no LLM)...\n")

    result = validate_deed(enriched)

    if result.errors:
        print(f"  ERRORS ({len(result.errors)}):")
        for err in result.errors:
            print(f"    [{err.code}] {err.message}")
        print()

    if result.warnings:
        print(f"  WARNINGS ({len(result.warnings)}):")
        for warn in result.warnings:
            print(f"    [{warn.code}] {warn.message}")
        print()

    if not result.errors and not result.warnings:
        print("  All checks passed. No issues found.\n")

    # ── STEP 4: Final Verdict ────────────────────────
    print_header("FINAL VERDICT")

    if result.is_valid and not result.warnings:
        print("  ACCEPTED — Deed passed all checks.")
        exit_code = 0
    elif result.is_valid and result.warnings:
        print("  ACCEPTED WITH WARNINGS — Manual review recommended.")
        exit_code = 2  # Distinct from error, allows CI/CD to detect warnings
    else:
        print("  REJECTED — Deed has critical validation errors.")
        print(f"  {len(result.errors)} error(s), {len(result.warnings)} warning(s).")
        print("  This deed MUST NOT be recorded on-chain until errors are resolved.")
        exit_code = 1

    print()
    return exit_code


if __name__ == "__main__":
    code = main()
    sys.exit(code)
