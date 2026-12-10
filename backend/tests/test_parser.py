from datetime import date
import pytest
from app.services.parser import (
    parse_expiry_date,
    parse_strength,
    parse_medicine_name,
    parse_medicine_strip,
    NOT_FOUND,
)

# Fixed reference date for deterministic testing of is_expired flag
TEST_REF_DATE = date(2026, 11, 9)


@pytest.mark.parametrize(
    "sample_text, expected_expiry, expected_is_expired",
    [
        # 1. Standard format: "EXP 03/27"
        ("EXP 03/27", "2027-03-31", False),
        # 2. Named month format: "Exp. Mar 2027"
        ("Exp. Mar 2027", "2027-03-31", False),
        # 3. Use before format: "Use before 03-2027"
        ("Use before 03-2027", "2027-03-31", False),
        # 4. Mfg followed by Exp: "Mfg 04/24 Exp 03/27"
        ("Mfg 04/24 Exp 03/27", "2027-03-31", False),
        # 5. Exp followed by Mfg: "EXP 03/27 Mfg 04/24"
        ("EXP 03/27 Mfg 04/24", "2027-03-31", False),
        # 6. Compound label: "MFG / EXP : 04/24 / 03/27"
        ("MFG / EXP : 04/24 / 03/27", "2027-03-31", False),
        # 7. Compound label inverted: "EXP / MFG : 03/27 / 04/24"
        ("EXP / MFG : 03/27 / 04/24", "2027-03-31", False),
        # 8. Full dates with Mfg and Exp: "MFG DATE: 01/2023, EXP DATE: 12/2026"
        ("MFG DATE: 01/2023, EXP DATE: 12/2026", "2026-12-31", False),
        # 9. Only Mfg (no Exp) - must NEVER confuse Mfg with Exp
        ("MFG 04/24", NOT_FOUND, False),
        # 10. Only Mfg Date - must return NOT_FOUND
        ("MFG DATE: 10/2023 BATCH NO. 123", NOT_FOUND, False),
        # 11. Best before format: "BEST BEFORE 05/2028"
        ("BEST BEFORE 05/2028", "2028-05-31", False),
        # 12. Day DD/MM/YYYY format: "Expiry Date: 31/12/2026"
        ("Expiry Date: 31/12/2026", "2026-12-31", False),
        # 13. Mid-month day: "EXP: 15/04/2027" (ends at end of stated month)
        ("EXP: 15/04/2027", "2027-04-30", False),
        # 14. ISO format: "EXP: 2027-08"
        ("EXP: 2027-08", "2027-08-31", False),
        # 15. Leap year February: "EXPIRY: 02/2024" (February 2024 has 29 days)
        ("EXPIRY: 02/2024", "2024-02-29", True),
        # 16. Non-leap year February: "EXP: 02/2025" (February 2025 has 28 days)
        ("EXP: 02/2025", "2025-02-28", True),
        # 17. Named month short: "EXP. NOV 2025"
        ("EXP. NOV 2025", "2025-11-30", True),
        # 18. Valid upto format: "Valid Upto: 07/26" (July 2026 is before Nov 2026)
        ("Valid Upto: 07/26", "2026-07-31", True),
        # 19. BB format: "BB: 10/2029"
        ("BB: 10/2029", "2029-10-31", False),
        # 20. Spaces around separator: "EXP 03 / 27"
        ("EXP 03 / 27", "2027-03-31", False),
        # 21. Dot separator: "EXP. 03.2027"
        ("EXP. 03.2027", "2027-03-31", False),
        # 22. Clearly expired date: "EXP: 01/2020"
        ("EXP: 01/2020", "2020-01-31", True),
        # 23. Far future date: "EXP: 12/2035"
        ("EXP: 12/2035", "2035-12-31", False),
        # 24. Multiline text with Exp on next line
        ("EXPIRY DATE\n03/2027", "2027-03-31", False),
        # 25. Text with no dates at all
        ("Paracetamol Tablets IP 500mg Store in a dry place", NOT_FOUND, False),
    ],
)
def test_parse_expiry_date_samples(sample_text, expected_expiry, expected_is_expired):
    """Test deterministic expiry date parsing across 25 distinct sample strings."""
    actual_expiry, actual_is_expired = parse_expiry_date(sample_text, reference_date=TEST_REF_DATE)
    assert actual_expiry == expected_expiry
    assert actual_is_expired == expected_is_expired


def test_mfg_never_confused_with_exp():
    """Verify that when both Mfg and Exp dates appear, Mfg is never extracted as expiry."""
    text1 = "MFD 01/2024 EXP 10/2027"
    exp1, _ = parse_expiry_date(text1, reference_date=TEST_REF_DATE)
    assert exp1 == "2027-10-31"

    text2 = "EXP: 05/2028, MFG: 02/2024"
    exp2, _ = parse_expiry_date(text2, reference_date=TEST_REF_DATE)
    assert exp2 == "2028-05-31"

    # Only Mfg date printed -> must return NOT_FOUND, never guess
    text3 = "Date of Mfg: 03/2023. Keep out of reach of children."
    exp3, is_exp3 = parse_expiry_date(text3, reference_date=TEST_REF_DATE)
    assert exp3 == NOT_FOUND
    assert is_exp3 is False


def test_parse_strength_samples():
    """Verify deterministic extraction of medicine strengths."""
    assert parse_strength("Paracetamol 500mg Tablets") == "500mg"
    assert parse_strength("Amoxicillin 250 mg Capsules") == "250mg"
    assert parse_strength("Dolo 650 MG") == "650mg"
    assert parse_strength("Syrup 125 mg / 5 ml") == "125mg/5ml"
    assert parse_strength("Saline Solution 0.9% w/v") == "0.9% w/v"
    assert parse_strength("Vitamin D3 60000 IU") == "60000iu"
    assert parse_strength("Metformin Tablets IP") == NOT_FOUND


def test_parse_medicine_name_samples():
    """Verify deterministic extraction of medicine name from OCR text lines."""
    lines1 = [
        "PARACETAMOL 500mg TABLETS IP",
        "Mfg. Lic. No: 12345",
        "MFG 01/24 EXP 03/27",
    ]
    assert parse_medicine_name(lines1) == "PARACETAMOL"

    lines2 = [
        "Rx Amoxicillin and Potassium Clavulanate Tablets IP",
        "500mg / 125mg",
        "Exp. Mar 2027",
    ]
    assert parse_medicine_name(lines2) == "Amoxicillin and Potassium Clavulanate"

    lines3 = [
        "MFG. 10/2023",
        "EXP. 09/2026",
        "B.NO. 456",
    ]
    # No medicine name printed
    assert parse_medicine_name(lines3) == NOT_FOUND


def test_parse_medicine_strip_complete():
    """Verify complete strip parser returns dictionary with all 4 required fields."""
    sample = [
        "AZITHROMYCIN TABLETS IP 500mg",
        "Batch No: AZ987",
        "Mfg 04/24 Exp 03/27",
    ]
    result = parse_medicine_strip(sample, reference_date=TEST_REF_DATE)
    assert result["name"] == "AZITHROMYCIN"
    assert result["strength"] == "500mg"
    assert result["expiry"] == "2027-03-31"
    assert result["is_expired"] is False
