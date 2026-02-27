"""
Data models for deed validation.

These are plain dataclasses — no magic, fully inspectable.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass
class DeedData:
    """Raw structured data extracted from OCR text by the LLM."""

    document_number: str
    county: str
    state: str
    date_signed: date
    date_recorded: date
    grantor: str
    grantee: str
    amount_numeric: float        # The dollar figure: 1250000.00
    amount_words: str            # The written-out form: "One Million Two Hundred Thousand"
    apn: str
    status: str


@dataclass
class EnrichedDeed:
    """Deed data after county enrichment with tax info."""

    deed: DeedData
    county_official_name: str
    tax_rate: float
    estimated_annual_tax: float  # amount_numeric * tax_rate


@dataclass
class ValidationError:
    """A single validation failure."""

    code: str          # Machine-readable: DATE_SEQUENCE, AMOUNT_MISMATCH, etc.
    severity: str      # "ERROR" or "WARNING"
    message: str       # Human-readable explanation
    field: str         # Which field(s) are involved


@dataclass
class ValidationResult:
    """Aggregated result of all validation checks."""

    is_valid: bool
    errors: list[ValidationError] = field(default_factory=list)
    warnings: list[ValidationError] = field(default_factory=list)

    def add(self, error: ValidationError):
        # Normalize severity to handle case inconsistency (e.g. "error" vs "ERROR")
        severity = error.severity.upper()
        if severity == "ERROR":
            self.errors.append(error)
            self.is_valid = False
        else:
            self.warnings.append(error)
