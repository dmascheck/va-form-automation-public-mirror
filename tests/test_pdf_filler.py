"""
Phase 0 — PDF Verification Gate

Tests the VA Form 21-0966 PDF filler against all three veteran profiles.
Each profile is loaded from seed data, transformed to the PDF filler's
expected format, and filled into a PDF. The test verifies:
  - The PDF filler loads the blank form successfully
  - JSON input validation passes
  - All expected fields are mapped and filled
  - The output PDF file is created and non-empty
  - Field counts match expectations per profile

IMPORTANT: After these tests pass, manually open each output PDF and
visually verify all 75 fields land in the correct positions.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

# Add project root to path so we can import the filler
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend" / "pdf"))

from va_form_filler_complete import GenericFormFiller

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PDF_DIR = PROJECT_ROOT / "backend" / "pdf"
BLANK_PDF = PDF_DIR / "VA_Form_21-0966_blank.pdf"
SEED_DATA = PROJECT_ROOT / "backend" / "seed" / "seed_data" / "veteran_profiles.json"
OUTPUT_DIR = PROJECT_ROOT / "tests" / "output"


def flatten_veteran_for_pdf(profile: dict) -> dict:
    """Transform a Cosmos DB veteran profile into the flat format
    expected by VAForm21_0966Filler.create_field_mapping().

    Cosmos DB schema nests contact info under veteran_info.contact,
    but the PDF filler expects email/phone at the veteran_info top level.
    """
    veteran_info = profile["veteran_info"]
    contact = veteran_info.get("contact", {})

    flat_veteran_info: dict = {
        "first_name": veteran_info["first_name"],
        "middle_initial": veteran_info.get("middle_initial", ""),
        "last_name": veteran_info["last_name"],
        "ssn": veteran_info.get("ssn", ""),
        "date_of_birth": veteran_info.get("date_of_birth", ""),
        "va_file_number": veteran_info.get("va_file_number", ""),
        "service_number": veteran_info.get("service_number", ""),
        "address": veteran_info.get("address", {}),
        "email": contact.get("email", ""),
        "phone": contact.get("phone", ""),
    }

    return {
        "veteran_info": flat_veteran_info,
        "benefit_election": profile.get("benefit_election", {}),
        "signature_info": {"date_signed": "05/11/2025"},
    }


@pytest.fixture(scope="module")
def veteran_profiles() -> list[dict]:
    """Load all veteran profiles from seed data."""
    logger.info("FILE READ: %s", SEED_DATA)
    with open(SEED_DATA, "r") as fh:
        profiles = json.load(fh)
    logger.info("Loaded %d veteran profiles from seed data", len(profiles))
    return profiles


@pytest.fixture(autouse=True)
def _ensure_output_dir() -> None:
    """Create the test output directory if it does not exist."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestPDFFillerPhase0:
    """Phase 0 verification gate — all three veteran profiles must produce
    correctly filled PDFs."""

    def test_blank_pdf_exists(self) -> None:
        """Verify the blank PDF template is present."""
        assert BLANK_PDF.exists(), f"Blank PDF not found at {BLANK_PDF}"
        assert BLANK_PDF.stat().st_size > 0, "Blank PDF is empty"
        logger.info(
            "Blank PDF verified: %s (%d bytes)", BLANK_PDF, BLANK_PDF.stat().st_size
        )

    def test_seed_data_exists(self) -> None:
        """Verify the seed data JSON is present and has 3 profiles."""
        assert SEED_DATA.exists(), f"Seed data not found at {SEED_DATA}"
        with open(SEED_DATA) as fh:
            profiles = json.load(fh)
        assert len(profiles) == 3, f"Expected 3 profiles, got {len(profiles)}"
        logger.info("Seed data verified: %d profiles", len(profiles))

    def test_filler_loads_blank_form(self) -> None:
        """GenericFormFiller can load the blank PDF."""
        filler = GenericFormFiller("21-0966", blank_pdf_path=str(BLANK_PDF))
        result = filler.load_blank_form()
        assert result is True, "Failed to load blank PDF"
        assert filler.reader is not None
        logger.info("Blank form loaded successfully")

    @pytest.mark.parametrize(
        "profile_index,expected_username",
        [(0, "jrichardson"), (1, "mflores"), (2, "jwashington")],
        ids=["john-richardson", "maria-flores", "james-washington"],
    )
    def test_fill_veteran_profile(
        self, veteran_profiles: list[dict], profile_index: int, expected_username: str
    ) -> None:
        """Fill PDF for a single veteran and verify output file."""
        profile = veteran_profiles[profile_index]
        assert profile["username"] == expected_username

        # Transform to PDF filler format
        pdf_input = flatten_veteran_for_pdf(profile)
        logger.info(
            "ENTER test_fill_veteran_profile(username=%s, benefit=%s)",
            expected_username,
            pdf_input["benefit_election"],
        )

        # Initialize filler
        filler = GenericFormFiller("21-0966", blank_pdf_path=str(BLANK_PDF))
        assert filler.load_blank_form(), (
            f"Failed to load blank form for {expected_username}"
        )

        # Validate JSON input
        assert filler.validate_json_input(pdf_input), (
            f"JSON validation failed for {expected_username}"
        )

        # Create field mapping and verify field count
        field_mapping = filler.create_field_mapping(pdf_input)
        non_empty_fields = {k: v for k, v in field_mapping.items() if v}
        logger.info(
            "Field mapping for %s: %d total, %d non-empty",
            expected_username,
            len(field_mapping),
            len(non_empty_fields),
        )

        # Expect at least 15 non-empty fields
        # (name, SSN, DOB, address, phone, email, etc.)
        assert len(non_empty_fields) >= 15, (
            f"Expected >=15 non-empty fields for"
            f" {expected_username}, got {len(non_empty_fields)}"
        )

        # Fill the form
        assert filler.fill_form(field_mapping), (
            f"Form fill failed for {expected_username}"
        )

        # Save output
        output_file = OUTPUT_DIR / f"VA_Form_21-0966_{expected_username}.pdf"
        assert filler.save_filled_form(str(output_file)), (
            f"Failed to save PDF for {expected_username}"
        )

        # Verify output exists and has content
        assert output_file.exists(), f"Output PDF not found: {output_file}"
        file_size = output_file.stat().st_size
        assert file_size > 10_000, (
            f"Output PDF suspiciously small for {expected_username}: {file_size} bytes"
        )
        logger.info(
            "EXIT test_fill_veteran_profile → %s (%d bytes)",
            output_file.name,
            file_size,
        )

    def test_field_mapping_john_richardson(self, veteran_profiles: list[dict]) -> None:
        """Verify specific field values for John Richardson (primary demo profile)."""
        profile = veteran_profiles[0]
        pdf_input = flatten_veteran_for_pdf(profile)
        filler = GenericFormFiller("21-0966", blank_pdf_path=str(BLANK_PDF))
        filler.load_blank_form()

        mapping = filler.create_field_mapping(pdf_input)

        # Name fields
        assert mapping["F[0].Page_1[0].Veterans_First_Name[0]"] == "John"
        assert mapping["F[0].Page_1[0].Veterans_Middle_Initial1[0]"] == "M"
        assert mapping["F[0].Page_1[0].Veterans_Last_Name[0]"] == "Richardson"

        # SSN split
        assert (
            mapping[
                "F[0].Page_1[0].Veterans_Social_SecurityNumber_FirstThreeNumbers[0]"
            ]
            == "234"
        )
        assert (
            mapping["F[0].Page_1[0].Veterans_Social_SecurityNumber_SecondTwoNumbers[0]"]
            == "56"
        )
        assert (
            mapping["F[0].Page_1[0].VeteransSocialSecurityNumber_LastFourNumbers[0]"]
            == "7890"
        )

        # DOB split
        assert mapping["F[0].Page_1[0].DOB_Month[0]"] == "03"
        assert mapping["F[0].Page_1[0].DOB_Day[0]"] == "14"
        assert mapping["F[0].Page_1[0].DOB_Year[0]"] == "1952"

        # Phone split
        assert mapping["F[0].Page_1[0].Telephone_Number_FirstThreeNumbers[0]"] == "713"
        assert mapping["F[0].Page_1[0].Telephone_Number_SecondThreeNumbers[0]"] == "555"
        assert mapping["F[0].Page_1[0].Telephone_Number_LastFourNumbers[0]"] == "0142"

        # Address
        assert (
            mapping["F[0].Page_1[0].Mailing_Address_NumberAndStreet[0]"]
            == "4821 Westheimer Rd"
        )
        assert (
            mapping["F[0].Page_1[0].Mailing_Address_ApartmentOrUnitNumber[0]"]
            == "Apt 302"
        )
        assert mapping["F[0].Page_1[0].MailingAddress_City[0]"] == "Houston"
        assert mapping["F[0].Page_1[0].MailingAddress_StateOrProvince[0]"] == "TX"

        # Email (reversed pattern — first 20 chars in [1], remainder in [0])
        email = "john.richardson@veteranmail.com"
        assert mapping["F[0].Page_1[0].EMAIL_ADDRESS[1]"] == email[:20]
        assert mapping["F[0].Page_1[0].EMAIL_ADDRESS[0]"] == email[20:]

        # Compensation checkbox should be set
        assert "F[0].#subform[1].COMPENSATION[0]" in mapping
        assert mapping["F[0].#subform[1].COMPENSATION[0]"] == "/1"

        # Pension checkbox should NOT be in mapping (false = omitted)
        assert "F[0].#subform[1].PENSION[0]" not in mapping

        logger.info("All field mappings verified for John Richardson")

    def test_field_mapping_maria_flores_pension(
        self, veteran_profiles: list[dict]
    ) -> None:
        """Verify Maria Flores gets pension checkbox, not compensation."""
        profile = veteran_profiles[1]
        pdf_input = flatten_veteran_for_pdf(profile)
        filler = GenericFormFiller("21-0966", blank_pdf_path=str(BLANK_PDF))
        filler.load_blank_form()

        mapping = filler.create_field_mapping(pdf_input)

        # Pension should be checked
        assert "F[0].#subform[1].PENSION[0]" in mapping
        assert mapping["F[0].#subform[1].PENSION[0]"] == "/1"

        # Compensation should NOT be in mapping
        assert "F[0].#subform[1].COMPENSATION[0]" not in mapping

        logger.info("Pension checkbox verified for Maria Flores")

    def test_field_mapping_james_washington_no_va_file(
        self, veteran_profiles: list[dict]
    ) -> None:
        """Verify James Washington has empty VA file number (first-time filer)."""
        profile = veteran_profiles[2]
        pdf_input = flatten_veteran_for_pdf(profile)
        filler = GenericFormFiller("21-0966", blank_pdf_path=str(BLANK_PDF))
        filler.load_blank_form()

        mapping = filler.create_field_mapping(pdf_input)

        # VA file number should be empty
        assert mapping["F[0].Page_1[0].VA_File_Number[0]"] == ""

        # But service number should be populated
        assert mapping["F[0].Page_1[0].Veterans_Service_Number[0]"] == "USMC-44918201"

        logger.info("VA file number empty, service number present for James Washington")
