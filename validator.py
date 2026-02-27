"""
Deterministic deed validation — the "paranoid" layer.

CRITICAL DESIGN PRINCIPLE:
  NOTHING in this file calls an LLM. Every check is pure code.
  This is intentional: we cannot trust an LLM to validate itself.
  If the LLM hallucinated a number, asking it "is this number right?"
  would just get a confident "yes." Only code catches code-level errors.
"""

import math
import re
from datetime import date

from models import DeedData, EnrichedDeed, ValidationError, ValidationResult
from word_parser import words_to_number


def validate_deed(enriched: EnrichedDeed) -> ValidationResult:
    """
    Run ALL deterministic validation checks on an enriched deed.

    Returns a ValidationResult with all errors and warnings collected.
    """
    result = ValidationResult(is_valid=True)
    deed = enriched.deed

    _check_date_sequence(deed, result)
    _check_future_dates(deed, result)
    _check_amount_validity(deed, result)
    _check_amount_consistency(deed, result)
    _check_party_names(deed, result)
    _check_apn_format(deed, result)
    _check_document_status(deed, result)
    _check_state_code(deed, result)

    return result


# ─── Date Checks ───────────────────────────────────────────


def _check_date_sequence(deed: DeedData, result: ValidationResult):
    """
    LOGIC CHECK: A deed cannot be recorded before it is signed.

    This is a hard physical constraint — you can't file a document
    that doesn't exist yet. This catches OCR errors, data entry
    mistakes, and potential fraud.
    """
    if deed.date_recorded < deed.date_signed:
        result.add(ValidationError(
            code="DATE_SEQUENCE_ERROR",
            severity="ERROR",
            message=(
                f"Recorded date ({deed.date_recorded}) is BEFORE signed date "
                f"({deed.date_signed}). A deed cannot be recorded before it is "
                f"signed. Difference: {(deed.date_signed - deed.date_recorded).days} day(s)."
            ),
            field="date_recorded, date_signed",
        ))


def _check_future_dates(deed: DeedData, result: ValidationResult):
    """
    Dates in the future are impossible — likely OCR garble or data error.
    """
    today = date.today()

    if deed.date_signed > today:
        result.add(ValidationError(
            code="FUTURE_DATE_ERROR",
            severity="ERROR",
            message=f"Signed date ({deed.date_signed}) is in the future.",
            field="date_signed",
        ))

    if deed.date_recorded > today:
        result.add(ValidationError(
            code="FUTURE_DATE_ERROR",
            severity="ERROR",
            message=f"Recorded date ({deed.date_recorded}) is in the future.",
            field="date_recorded",
        ))


# ─── Amount Checks ─────────────────────────────────────────


def _check_amount_validity(deed: DeedData, result: ValidationResult):
    """
    A deed amount must be a positive, finite number.
    Zero, negative, or infinite amounts are always invalid.
    """
    if math.isnan(deed.amount_numeric) or math.isinf(deed.amount_numeric):
        result.add(ValidationError(
            code="AMOUNT_INVALID",
            severity="ERROR",
            message=f"Amount is not a valid number: {deed.amount_numeric}",
            field="amount_numeric",
        ))
        return

    if deed.amount_numeric <= 0:
        result.add(ValidationError(
            code="AMOUNT_INVALID",
            severity="ERROR",
            message=f"Amount (${deed.amount_numeric:,.2f}) is zero or negative — invalid for a deed.",
            field="amount_numeric",
        ))


def _check_amount_consistency(deed: DeedData, result: ValidationResult):
    """
    MONEY CHECK: The numeric dollar amount must match the written-out amount.

    In legal documents, if digits and words disagree, it's a red flag.
    We convert the written words to a number using our own deterministic
    parser (word_parser.py, NOT an LLM) and compare.
    """
    if not deed.amount_words or not deed.amount_words.strip():
        result.add(ValidationError(
            code="AMOUNT_WORDS_MISSING",
            severity="WARNING",
            message="No written-out amount found — cannot cross-check against numeric amount.",
            field="amount_words",
        ))
        return

    try:
        amount_from_words = float(words_to_number(deed.amount_words))
    except ValueError as e:
        result.add(ValidationError(
            code="AMOUNT_WORDS_PARSE_ERROR",
            severity="ERROR",
            message=f"Could not parse written amount '{deed.amount_words}' to a number: {e}",
            field="amount_words",
        ))
        return

    if amount_from_words != deed.amount_numeric:
        discrepancy = abs(deed.amount_numeric - amount_from_words)
        result.add(ValidationError(
            code="AMOUNT_MISMATCH",
            severity="ERROR",
            message=(
                f"DISCREPANCY between numeric amount (${deed.amount_numeric:,.2f}) "
                f"and written amount '{deed.amount_words}' "
                f"(parsed as ${amount_from_words:,.2f}). "
                f"Difference: ${discrepancy:,.2f}. "
                f"Neither value was auto-selected — human review required."
            ),
            field="amount_numeric, amount_words",
        ))


# ─── Party Checks ──────────────────────────────────────────


def _check_party_names(deed: DeedData, result: ValidationResult):
    """
    Grantor and grantee must be non-empty and must not be the same entity.
    A self-transfer is legally questionable and likely an extraction error.
    """
    if not deed.grantor or not deed.grantor.strip():
        result.add(ValidationError(
            code="GRANTOR_MISSING",
            severity="ERROR",
            message="Grantor name is empty or missing.",
            field="grantor",
        ))

    if not deed.grantee or not deed.grantee.strip():
        result.add(ValidationError(
            code="GRANTEE_MISSING",
            severity="ERROR",
            message="Grantee name is empty or missing.",
            field="grantee",
        ))

    # Normalize for comparison: lowercase, strip punctuation, collapse whitespace
    if deed.grantor and deed.grantee:
        norm_grantor = re.sub(r"[^a-z0-9]", "", deed.grantor.lower())
        norm_grantee = re.sub(r"[^a-z0-9]", "", deed.grantee.lower())
        if norm_grantor and norm_grantee and norm_grantor == norm_grantee:
            result.add(ValidationError(
                code="SAME_PARTY_ERROR",
                severity="ERROR",
                message=(
                    f"Grantor ('{deed.grantor}') and Grantee ('{deed.grantee}') "
                    f"appear to be the same entity. Self-transfers are invalid."
                ),
                field="grantor, grantee",
            ))


# ─── Format Checks ─────────────────────────────────────────


def _check_apn_format(deed: DeedData, result: ValidationResult):
    """
    APN (Assessor's Parcel Number) should contain only digits and dashes.

    Letters or special characters are suspicious and may indicate OCR errors.
    """
    if not deed.apn or not deed.apn.strip():
        result.add(ValidationError(
            code="APN_MISSING",
            severity="WARNING",
            message="APN is empty or missing.",
            field="apn",
        ))
        return

    # Check for non-alphanumeric characters other than dashes
    if re.search(r"[^0-9\-]", deed.apn):
        result.add(ValidationError(
            code="APN_FORMAT_WARNING",
            severity="WARNING",
            message=(
                f"APN '{deed.apn}' contains non-numeric characters — possible OCR error. "
                f"Expected format: digits separated by dashes (e.g., 123-456-789)."
            ),
            field="apn",
        ))


def _check_document_status(deed: DeedData, result: ValidationResult):
    """
    A deed should have a finalized status before processing.
    """
    FINAL_STATUSES = {"RECORDED", "OFFICIAL", "FILED", "REGISTERED"}

    if not deed.status or not deed.status.strip():
        result.add(ValidationError(
            code="STATUS_MISSING",
            severity="WARNING",
            message="Document status is empty or missing.",
            field="status",
        ))
        return

    if deed.status.upper().strip() not in FINAL_STATUSES:
        result.add(ValidationError(
            code="STATUS_NOT_FINAL",
            severity="WARNING",
            message=(
                f"Document status is '{deed.status}', expected one of: "
                f"{', '.join(sorted(FINAL_STATUSES))}. "
                f"This deed may not be finalized."
            ),
            field="status",
        ))


def _check_state_code(deed: DeedData, result: ValidationResult):
    """Validate state is a 2-letter code."""
    if not deed.state or not re.match(r"^[A-Z]{2}$", deed.state.strip().upper()):
        result.add(ValidationError(
            code="STATE_CODE_INVALID",
            severity="WARNING",
            message=f"State '{deed.state}' is not a valid 2-letter state code.",
            field="state",
        ))
