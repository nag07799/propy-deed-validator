# Bad Deed Validator

A "paranoid" deed validation pipeline that uses an LLM for text extraction but **never trusts it** — all validation is done with deterministic code.

## Architecture

```
OCR Text ──> [LLM Extraction] ──> [County Enrichment] ──> [Validation] ──> ACCEPT / REJECT
               (AI zone)           (fuzzy match)          (pure code)
                  │                     │                      │
              extractor.py          enricher.py           validator.py
```

### Design Principle: Trust Boundaries

The LLM is **only** used in Step 1 (extraction). It converts messy OCR text into a structured object. After that, it's out of the loop entirely.

**Why?** If the LLM hallucinates a number, asking it "is this number correct?" would produce a confident "yes." Only deterministic code can catch LLM errors. This is the core of "paranoid engineering."

## What Each Module Does

| Module | Uses LLM? | Purpose |
|---|---|---|
| `extractor.py` | **Yes** | Parse OCR text into structured data (with robust JSON extraction, field validation, type-safe parsing) |
| `enricher.py` | **No** | Match "S. Clara" → "Santa Clara" via abbreviation expansion + `difflib` fuzzy matching |
| `validator.py` | **No** | 8 deterministic checks: dates, amounts, party names, APN, status, state code |
| `word_parser.py` | **No** | Convert written dollar amounts to numbers — zero dependencies, handles legal notation (00/100, "and", etc.) |
| `models.py` | **No** | Plain dataclasses with case-insensitive severity handling |
| `main.py` | Orchestrator | Runs the pipeline with typed exception handling and distinct exit codes |

## Validation Checks (All Deterministic)

### 1. Date Sequence Check (`DATE_SEQUENCE_ERROR`)
Compares `date_recorded` against `date_signed` using Python's `datetime`. A deed cannot be recorded before it's signed — that's a physical impossibility. This catches the Jan 10 vs Jan 15 error in the sample.

### 2. Future Date Check (`FUTURE_DATE_ERROR`)
Both signed and recorded dates are checked against today's date. A deed signed or recorded in the future is impossible — likely an OCR garble or data entry error.

### 3. Amount Validity Check (`AMOUNT_INVALID`)
Catches zero, negative, NaN, or infinite amounts — all impossible for a real deed.

### 4. Amount Consistency Check (`AMOUNT_MISMATCH`)
Converts the written-out amount ("One Million Two Hundred Thousand") to a number using a custom word-to-number parser (`word_parser.py` — zero-dependency, fully auditable). We initially tried the `word2number` library but it has a known bug where "one million two hundred thousand" returns 1,201,200 instead of 1,200,000. Our custom parser handles the standard number patterns in legal documents correctly, including:
- Fractional cent notation: "and 00/100"
- Filler words: "Dollars", "Only", "Exactly"
- Hyphenated numbers: "Twenty-Five"

Compares the parsed result against the numeric amount ($1,250,000). The $50,000 discrepancy is flagged, and **neither value is auto-selected** — human review is required.

### 5. Party Name Checks (`GRANTOR_MISSING`, `GRANTEE_MISSING`, `SAME_PARTY_ERROR`)
Validates that both grantor and grantee are present and non-empty. Also detects self-transfers (grantor == grantee after normalization) which are legally invalid and likely extraction errors.

### 6. APN Format Check (`APN_FORMAT_WARNING`)
Validates the Assessor's Parcel Number for non-numeric characters. Letters like "XA" in "992-001-XA" are flagged as a possible OCR error.

### 7. Document Status Check (`STATUS_NOT_FINAL`)
Checks status against a whitelist of finalized statuses: RECORDED, OFFICIAL, FILED, REGISTERED. Flags deeds with `PRELIMINARY` or other non-final statuses.

### 8. State Code Validation (`STATE_CODE_INVALID`)
Ensures the state field is a valid 2-letter code.

## How County Matching Works

The enricher uses a **two-step deterministic approach** (no LLM):

1. **Abbreviation expansion**: An ordered list maps common abbreviations (`S.` → `Santa`, `St.` → `Saint`, `Ft.` → `Fort`, etc.). Ordering matters — longer prefixes (`St.`) are checked before shorter ones (`S.`) to prevent conflicts.
2. **Fuzzy matching**: `difflib.SequenceMatcher` scores the expanded name against known counties, with a minimum threshold of 0.6.

This means `"S. Clara"` → expand → `"santa clara"` → exact match → `"Santa Clara"` (tax rate: 1.2%).

## Robustness Features

- **Extractor**: Regex-based JSON extraction handles markdown fences, surrounding text; validates all required fields; safely cleans `$1,250,000.00` → `float`; handles LLM returning `null`/`N/A` for dates
- **Enricher**: Ordered abbreviation expansion prevents conflicts; validates `counties.json` schema on load; guards against empty county names
- **Validator**: 8 independent checks — any subset can fire without blocking others; uses case-insensitive severity matching
- **Main**: Typed exception handling (AuthenticationError, RateLimitError, APIConnectionError, ValueError); exit codes: 0 = clean pass, 1 = errors, 2 = warnings only

## Prerequisites

- **Python 3.10+**
- **OpenAI API key** (used only for the extraction step)

## Setup & Run

```bash
# 1. Clone the repository
git clone https://github.com/<your-username>/propy-deed-validator.git
cd propy-deed-validator

# 2. (Optional) Create a virtual environment
python -m venv venv
source venv/bin/activate        # Linux/Mac
venv\Scripts\activate           # Windows

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set up your API key
cp .env.example .env
# Then edit .env and paste your actual OpenAI API key

# 5. Run the validator
python main.py
```

### Exit Codes

| Code | Meaning |
|------|---------|
| `0`  | All checks passed — deed is valid |
| `1`  | Critical errors found — deed rejected |
| `2`  | Warnings only — deed accepted but review recommended |

## Expected Output

The script will:
1. **Extract** data via LLM (Step 1)
2. **Enrich** — match "S. Clara" to "Santa Clara" via fuzzy matching (Step 2)
3. **Validate** — flag **two critical errors** (Step 3):
   - `DATE_SEQUENCE_ERROR`: Recorded date (Jan 10) is before signed date (Jan 15)
   - `AMOUNT_MISMATCH`: $1,250,000 (digits) vs $1,200,000 (words) — $50k discrepancy
4. Flag **warnings** for APN format (`992-001-XA` has letters) and `PRELIMINARY` status
5. **REJECT** the deed (exit code 1)

## Project Structure

```
├── .env.example       # Template — copy to .env and add your key
├── .gitignore         # Excludes .env, __pycache__, venv
├── counties.json      # Reference tax data (county names + rates)
├── requirements.txt   # Python dependencies (openai, python-dotenv)
├── models.py          # Dataclasses: DeedData, EnrichedDeed, ValidationResult
├── extractor.py       # LLM extraction (the ONLY module that calls AI)
├── enricher.py        # Fuzzy county matching (difflib, no AI)
├── validator.py       # 8 deterministic validation checks (no AI)
├── word_parser.py     # Word-to-number parser (zero dependencies, no AI)
├── main.py            # Pipeline orchestrator
└── README.md
```

## Dependencies

| Package | Purpose | Used in AI? |
|---------|---------|-------------|
| `openai` | LLM API client | Yes (extraction only) |
| `python-dotenv` | Load API key from `.env` | No |
| `difflib` (stdlib) | Fuzzy string matching | No |
| `word_parser.py` (included) | Word-to-number conversion | No |
