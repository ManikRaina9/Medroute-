"""Deterministic expiry and medicine details parser for MedRoute.

Extracts medicine name, strength, expiry date, and calculates is_expired flag.
Adheres strictly to the specification:
- Returns NOT_FOUND for any field that is not clearly printed. Never guess.
- Treats expiry as the end of the stated month (e.g., March 2027 -> 2027-03-31).
- Distinguishes Manufacturing (Mfg) from Expiry (Exp) and never confuses them.
- Deterministic, rule-based parsing with no hallucinations.
"""

import calendar
from datetime import date, datetime
import re
from typing import Any, Dict, List, Optional, Tuple, Union

NOT_FOUND = "NOT_FOUND"

MONTH_NAMES: Dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

EXPIRY_PREFIX = (
    r"(?:exp(?:iry)?(?:\s*date|\s*dt)?|exp\b|use\s*(?:before|by)|"
    r"best\s*before|b\.?b\.?|valid\s*(?:till|upto|up\s*to))\s*[:\.-]?\s*"
)

STRENGTH_REGEX = re.compile(
    r"\b(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu|%\s*(?:w/v|v/v)?)"
    r"(?:\s*/\s*\d*(?:\.\d+)?\s*(?:mg|mcg|g|ml))?)(?!\w)",
    re.IGNORECASE,
)

METADATA_LINE_PATTERN = re.compile(
    r"\b(?:mfg|mfd|exp|expiry|batch|lot|b\.no|m\.l\.|lic|mrp|rs\.|price|"
    r"use\s*before|best\s*before|keep\s*out|storage|store\s*in|store\s*below|"
    r"dosage|warning|schedule\s*[hxg]|prescription|manufactured|marketed|mkt|"
    r"pharma|pvt|ltd|limited|inc|corp)\b",
    re.IGNORECASE,
)

DOSAGE_FORMS_PATTERN = re.compile(
    r"\b(?:film[- ]coated|dispersible|extended[- ]release|sustained[- ]release|"
    r"tablets?|capsules?|syrup|suspension|solution|injection|ointment|drops|"
    r"cream|gel|ip|bp|usp)\b",
    re.IGNORECASE,
)


def get_end_of_month(year: int, month: int) -> str:
    """Return the last date of the given month as 'YYYY-MM-DD'."""
    _, last_day = calendar.monthrange(year, month)
    return f"{year:04d}-{month:02d}-{last_day:02d}"


def normalize_year(year: int) -> int:
    """Convert 2-digit year to 4-digit year (e.g. 27 -> 2027)."""
    if year < 100:
        return 2000 + year
    return year


def check_is_expired(expiry_str: str, reference_date: Optional[date] = None) -> bool:
    """Check if the given expiry string ('YYYY-MM-DD') is before reference_date (defaults to today).
    
    If expiry_str is NOT_FOUND, returns False.
    """
    if expiry_str == NOT_FOUND:
        return False
    try:
        exp_date = datetime.strptime(expiry_str, "%Y-%m-%d").date()
        ref = reference_date or date.today()
        return exp_date < ref
    except Exception:
        return False


def parse_expiry_date(
    text: str, reference_date: Optional[date] = None
) -> Tuple[str, bool]:
    """Deterministically parse the expiry date from OCR text.
    
    Returns:
        (expiry_date_str, is_expired):
        - expiry_date_str: formatted 'YYYY-MM-DD' representing the end of the stated month,
          or 'NOT_FOUND'.
        - is_expired: boolean flag indicating if the expiry date is in the past.
    """
    if not text or not text.strip():
        return NOT_FOUND, False

    # 1. Check for compound headers where Mfg and Exp are paired together
    # e.g., "MFG / EXP : 04/24 / 03/27" -> expiry is the 2nd date
    compound_mfg_exp = re.search(
        r"(?:mfg|mfd)[^\w\n]+(?:exp|expiry)[^\w\n]*[:\s]+(\d{1,2}\s*[/.-]\s*\d{2,4})[^\w\n]+(\d{1,2}\s*[/.-]\s*\d{2,4})",
        text,
        re.IGNORECASE,
    )
    if compound_mfg_exp:
        exp_part = compound_mfg_exp.group(2)
        sm = re.match(r"(\d{1,2})\s*[/.-]\s*(\d{2,4})", exp_part)
        if sm:
            month = int(sm.group(1))
            year = normalize_year(int(sm.group(2)))
            if 1 <= month <= 12 and 1900 <= year <= 2100:
                expiry_date = get_end_of_month(year, month)
                return expiry_date, check_is_expired(expiry_date, reference_date)

    # e.g., "EXP / MFG : 03/27 / 04/24" -> expiry is the 1st date
    compound_exp_mfg = re.search(
        r"(?:exp|expiry)[^\w\n]+(?:mfg|mfd)[^\w\n]*[:\s]+(\d{1,2}\s*[/.-]\s*\d{2,4})[^\w\n]+(\d{1,2}\s*[/.-]\s*\d{2,4})",
        text,
        re.IGNORECASE,
    )
    if compound_exp_mfg:
        exp_part = compound_exp_mfg.group(1)
        sm = re.match(r"(\d{1,2})\s*[/.-]\s*(\d{2,4})", exp_part)
        if sm:
            month = int(sm.group(1))
            year = normalize_year(int(sm.group(2)))
            if 1 <= month <= 12 and 1900 <= year <= 2100:
                expiry_date = get_end_of_month(year, month)
                return expiry_date, check_is_expired(expiry_date, reference_date)

    # 2. Check for Expiry Prefix followed by dates
    # Pattern A: Day MonthName Year or MonthName Year
    # e.g. "Exp. Mar 2027", "EXP: 15 Mar 2027", "EXP MAR-27", "EXP MARCH 2027"
    m_name = re.search(
        EXPIRY_PREFIX + r"(?:\b\d{1,2}\s*[-/\s.]*)?([a-zA-Z]{3,9})\s*[-/\s.]*(\d{2,4})\b",
        text,
        re.IGNORECASE,
    )
    if m_name:
        mon_str, yr_str = m_name.group(1).lower(), m_name.group(2)
        if mon_str in MONTH_NAMES:
            month = MONTH_NAMES[mon_str]
            year = normalize_year(int(yr_str))
            if 1 <= month <= 12 and 1900 <= year <= 2100:
                expiry_date = get_end_of_month(year, month)
                return expiry_date, check_is_expired(expiry_date, reference_date)

    # Pattern B: ISO Year Month
    # e.g. "EXP: 2027-03", "EXP 2027/08"
    m_iso = re.search(
        EXPIRY_PREFIX + r"(\d{4})\s*[-/.]\s*(\d{1,2})\b",
        text,
        re.IGNORECASE,
    )
    if m_iso:
        year = int(m_iso.group(1))
        month = int(m_iso.group(2))
        if 1 <= month <= 12 and 1900 <= year <= 2100:
            expiry_date = get_end_of_month(year, month)
            return expiry_date, check_is_expired(expiry_date, reference_date)

    # Pattern C: DD/MM/YYYY or DD/MM/YY (3 numbers separated by 2 slashes/dashes/dots)
    # e.g. "Expiry Date: 31/12/2026", "EXP: 15/04/2027", "EXP 15-08-26"
    m_ddmmyy = re.search(
        EXPIRY_PREFIX + r"(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{2,4})\b",
        text,
        re.IGNORECASE,
    )
    if m_ddmmyy:
        p1, p2, yr_str = int(m_ddmmyy.group(1)), int(m_ddmmyy.group(2)), m_ddmmyy.group(3)
        year = normalize_year(int(yr_str))
        if 1 <= p2 <= 12:  # standard DD/MM/YYYY
            month = p2
        elif 1 <= p1 <= 12:  # fallback MM/DD/YYYY
            month = p1
        else:
            return NOT_FOUND, False
        if 1900 <= year <= 2100:
            expiry_date = get_end_of_month(year, month)
            return expiry_date, check_is_expired(expiry_date, reference_date)

    # Pattern D: MM/YYYY or MM/YY (2 numbers separated by slash/dash/dot)
    # e.g. "EXP 03/27", "Use before 03-2027", "EXP 03 / 27", "Mfg 04/24 Exp 03/27"
    m_mmyy = re.search(
        EXPIRY_PREFIX + r"(\d{1,2})\s*[-/.]\s*(\d{2,4})\b",
        text,
        re.IGNORECASE,
    )
    if m_mmyy:
        month = int(m_mmyy.group(1))
        year = normalize_year(int(m_mmyy.group(2)))
        if 1 <= month <= 12 and 1900 <= year <= 2100:
            expiry_date = get_end_of_month(year, month)
            return expiry_date, check_is_expired(expiry_date, reference_date)

    return NOT_FOUND, False


def parse_strength(text: str) -> str:
    """Deterministically extract medicine strength (e.g. '500mg', '250mg', '10mg/ml', '0.9%').
    
    Returns 'NOT_FOUND' if no valid strength is clearly printed.
    """
    if not text:
        return NOT_FOUND

    m = STRENGTH_REGEX.search(text)
    if m:
        raw = m.group(1).strip()
        # Remove spaces around slashes (e.g. "125 mg / 5 ml" -> "125 mg/5 ml")
        raw = re.sub(r"\s*/\s*", "/", raw)
        # Remove spaces between digits and units (e.g. "500 mg" -> "500mg")
        raw = re.sub(r"(\d+(?:\.\d+)?)\s*([a-zA-Z%]+)", r"\1\2", raw)
        return raw.lower()

    return NOT_FOUND


def parse_medicine_name(
    text_or_lines: Union[str, List[str]], detected_strength: Optional[str] = None
) -> str:
    """Deterministically extract medicine name from OCR text or lines.
    
    Filters out manufacturing lines, metadata, dosage forms, pharmacopoeia, and strength.
    Returns 'NOT_FOUND' if no clear medicine name is identified.
    """
    if not text_or_lines:
        return NOT_FOUND

    if isinstance(text_or_lines, str):
        raw_lines = text_or_lines.splitlines()
        # If single line with metadata mixed in, try splitting before metadata
        if len(raw_lines) <= 1 and any(
            k in text_or_lines.lower() for k in ["exp", "mfg", "batch", "b.no", "mrp", "use before"]
        ):
            m = METADATA_LINE_PATTERN.search(text_or_lines)
            if m:
                before = text_or_lines[: m.start()].strip()
                if before:
                    raw_lines = [before]
    else:
        raw_lines = list(text_or_lines)

    candidates: List[str] = []
    for line in raw_lines:
        cleaned = line.strip()
        if not cleaned:
            continue
        if METADATA_LINE_PATTERN.search(cleaned):
            # If line has metadata, see if there is text before the metadata
            m = METADATA_LINE_PATTERN.search(cleaned)
            if m and m.start() > 3:
                before = cleaned[: m.start()].strip()
                if before:
                    candidates.append(before)
        else:
            candidates.append(cleaned)

    for cand in candidates:
        # Strip Rx prescription symbol
        cand = re.sub(r"^(?:rx|℞)\s*", "", cand, flags=re.IGNORECASE)
        # Strip strength
        cand = STRENGTH_REGEX.sub("", cand)
        # Strip dosage forms and pharmacopoeia
        cand = DOSAGE_FORMS_PATTERN.sub("", cand)
        # Clean punctuation and extra spaces
        cand = re.sub(r"[^a-zA-Z0-9\s-]", " ", cand)
        cand = re.sub(r"\s+", " ", cand).strip()

        # Must have at least 2 alphabetic characters and not be purely numerical
        if len(cand) >= 2 and re.search(r"[a-zA-Z]{2,}", cand):
            return cand.strip()

    return NOT_FOUND


def parse_medicine_strip(
    text_or_lines: Union[str, List[str]], reference_date: Optional[date] = None
) -> Dict[str, Any]:
    """Parse complete medicine strip OCR text into structured data.
    
    Returns:
        {
            "name": str,
            "strength": str,
            "expiry": str,
            "is_expired": bool
        }
    """
    if isinstance(text_or_lines, list):
        full_text = "\n".join(text_or_lines)
        lines = text_or_lines
    else:
        full_text = text_or_lines
        lines = text_or_lines.splitlines()

    expiry, is_expired = parse_expiry_date(full_text, reference_date=reference_date)
    strength = parse_strength(full_text)
    name = parse_medicine_name(lines, detected_strength=strength)

    return {
        "name": name,
        "strength": strength,
        "expiry": expiry,
        "is_expired": is_expired,
    }


def normalize_expiry_input(
    expiry_str: str, reference_date: Optional[date] = None
) -> Tuple[str, bool]:
    """Normalize a user- or scan-supplied expiry string to 'YYYY-MM-DD' and check expiry.

    Supports ISO dates ('YYYY-MM-DD'), ISO year-months ('YYYY-MM'), and formats like
    '03/27', 'Mar 2027', or 'EXP 03/27'. Returns (NOT_FOUND, False) if unparseable.
    """
    if not expiry_str or not expiry_str.strip():
        return NOT_FOUND, False

    s = expiry_str.strip()
    if s.upper() == NOT_FOUND:
        return NOT_FOUND, False

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        try:
            parsed = datetime.strptime(s, "%Y-%m-%d").date()
            ref = reference_date or date.today()
            return s, parsed < ref
        except ValueError:
            return NOT_FOUND, False

    if re.fullmatch(r"\d{4}-\d{2}", s):
        year_s, month_s = s.split("-")
        year, month = int(year_s), int(month_s)
        if 1 <= month <= 12 and 1900 <= year <= 2100:
            exp = get_end_of_month(year, month)
            return exp, check_is_expired(exp, reference_date)
        return NOT_FOUND, False

    # Never treat a manufacturing-only date as an expiry date
    if re.search(r"\b(?:mfg|mfd)\b", s, re.IGNORECASE) and not re.search(
        r"\b(?:exp|expiry|use\s*(?:before|by)|best\s*before|b\.?b\.?|valid)\b",
        s,
        re.IGNORECASE,
    ):
        return NOT_FOUND, False

    parsed_exp, is_exp = parse_expiry_date(s, reference_date=reference_date)
    if parsed_exp != NOT_FOUND:
        return parsed_exp, is_exp

    return parse_expiry_date(f"EXP {s}", reference_date=reference_date)

