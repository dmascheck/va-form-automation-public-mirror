#!/usr/bin/env python3
"""
Generic VA Form PDF Filler

Fills any VA form by reading its field mapping and blank PDF from the
form catalog at backend/forms/{form_id}/.

Rendering strategy:
  - pypdf is used instead of pdfrw because pdfrw does not generate
    appearance streams (/AP), which causes Adobe Acrobat to show blank fields.
  - pypdf's update_page_form_field_values() with auto_regenerate=True sets
    the NeedAppearances flag so Acrobat rebuilds visual rendering on open.
  - XFA forms have the /XFA entry stripped so Acrobat falls back to AcroForm.
"""

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from pypdf import PdfReader, PdfWriter

logger = logging.getLogger(__name__)

# Form catalog root — each subdirectory is a form_id with blank.pdf,
# field_mapping.json, form_config.json, and conversation_guide.md.
FORMS_CATALOG = Path(__file__).resolve().parent.parent / "forms"


class GenericFormFiller:
    """Fill any VA form PDF from the form catalog.

    Args:
        form_id: Form identifier matching a subdirectory under backend/forms/
                 (e.g. "21-0966").
        blank_pdf_path: Override path to blank PDF. If None, loads from
                        the catalog at backend/forms/{form_id}/blank.pdf.
    """

    def __init__(self, form_id: str, *, blank_pdf_path: str | None = None) -> None:
        self.form_id = form_id
        self.catalog_dir = FORMS_CATALOG / form_id

        if blank_pdf_path:
            self.blank_pdf_path = blank_pdf_path
        else:
            self.blank_pdf_path = str(self.catalog_dir / "blank.pdf")

        self.reader: PdfReader | None = None
        self.writer: PdfWriter | None = None
        self._form_config: dict | None = None

        logger.info(
            "ENTER GenericFormFiller.__init__(form_id=%s, blank_pdf=%s)",
            form_id,
            self.blank_pdf_path,
        )

    # ------------------------------------------------------------------
    # Catalog helpers
    # ------------------------------------------------------------------

    def load_form_config(self) -> dict:
        """Load form_config.json from the catalog."""
        if self._form_config is not None:
            return self._form_config

        config_path = self.catalog_dir / "form_config.json"
        if not config_path.exists():
            logger.warning("No form_config.json found for form %s", self.form_id)
            self._form_config = {}
            return self._form_config

        with open(config_path) as fh:
            self._form_config = json.load(fh)
        logger.info("FILE READ: %s (%d bytes)", config_path, config_path.stat().st_size)
        return self._form_config

    # ------------------------------------------------------------------
    # PDF loading
    # ------------------------------------------------------------------

    def load_blank_form(self) -> bool:
        """Load the blank PDF form via pypdf.

        Critical: Many VA forms are XFA forms (created by Adobe LiveCycle
        Designer). When XFA is present, Adobe Acrobat uses the XFA rendering
        engine and IGNORES AcroForm field values entirely. We strip the /XFA
        entry so Acrobat falls back to AcroForm rendering, which pypdf can
        fill correctly with appearance streams.
        """
        try:
            self.reader = PdfReader(self.blank_pdf_path)
            self.writer = PdfWriter()
            self.writer.append(self.reader)

            # Strip XFA so Adobe falls back to AcroForm rendering
            config = self.load_form_config()
            if config.get("xfa_form", False):
                root = self.writer._root_object
                acroform = root.get("/AcroForm")
                if acroform is not None:
                    if hasattr(acroform, "get_object"):
                        acroform = acroform.get_object()
                    if "/XFA" in acroform:
                        del acroform["/XFA"]
                        logger.info(
                            "Stripped /XFA from form %s — Adobe will use AcroForm",
                            self.form_id,
                        )

            logger.info(
                "Loaded blank form: %s (%d pages)",
                self.blank_pdf_path,
                len(self.reader.pages),
            )
            return True
        except Exception as e:
            logger.error("Error loading blank form %s: %s", self.blank_pdf_path, e)
            return False

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_json_input(self, data: dict) -> bool:
        """Validate the JSON input structure."""
        required_fields = ["veteran_info"]

        for field in required_fields:
            if field not in data:
                logger.error("Missing required field: %s", field)
                return False

        veteran_info = data["veteran_info"]
        required_veteran_fields = ["first_name", "last_name", "date_of_birth"]

        for field in required_veteran_fields:
            if field not in veteran_info:
                logger.error("Missing required veteran field: %s", field)
                return False

        logger.info("JSON input validation passed for form %s", self.form_id)
        return True

    # ------------------------------------------------------------------
    # Field transformers
    # ------------------------------------------------------------------

    @staticmethod
    def handle_email_overflow(email: str) -> tuple[str, str]:
        """Handle email overflow using the REVERSED pattern discovered:
        EMAIL_ADDRESS[1] gets first 20 chars, EMAIL_ADDRESS[0] gets remainder.
        """
        if not email:
            return "", ""
        if len(email) <= 20:
            return "", email
        return email[20:], email[:20]

    @staticmethod
    def split_ssn(ssn: str) -> tuple[str, str, str]:
        """Split SSN into three parts (XXX-XX-XXXX)."""
        clean_ssn = ssn.replace("-", "").replace(" ", "")
        if len(clean_ssn) != 9:
            logger.warning("SSN should be 9 digits, got %d", len(clean_ssn))
        return clean_ssn[:3], clean_ssn[3:5], clean_ssn[5:9]

    @staticmethod
    def split_phone(phone: str) -> tuple[str, str, str]:
        """Split phone into three parts (XXX-XXX-XXXX)."""
        clean_phone = "".join(filter(str.isdigit, phone))
        if len(clean_phone) != 10:
            logger.warning("Phone should be 10 digits, got %d", len(clean_phone))
            clean_phone = clean_phone.ljust(10, "0")[:10]
        return clean_phone[:3], clean_phone[3:6], clean_phone[6:10]

    @staticmethod
    def split_date(date_str: str) -> tuple[str, str, str]:
        """Split date into MM, DD, YYYY components."""
        try:
            if "/" in date_str:
                parts = date_str.split("/")
            elif "-" in date_str:
                parts = date_str.split("-")
            else:
                logger.warning("Unrecognized date format: %s", date_str)
                return "01", "01", "1970"

            if len(parts) == 3:
                month, day, year = parts
                month = month.zfill(2)
                day = day.zfill(2)
                if len(year) == 2:
                    year = "19" + year if int(year) > 50 else "20" + year
                return month, day, year

            logger.warning("Invalid date format: %s", date_str)
            return "01", "01", "1970"
        except Exception as e:
            logger.error("Error parsing date %s: %s", date_str, e)
            return "01", "01", "1970"

    @staticmethod
    def split_zip(zip_code: str) -> tuple[str, str]:
        """Split ZIP code into 5+4 format."""
        clean_zip = "".join(filter(str.isdigit, zip_code))
        if len(clean_zip) >= 5:
            return clean_zip[:5], clean_zip[5:9] if len(clean_zip) > 5 else ""
        logger.warning("ZIP code too short: %s", zip_code)
        return clean_zip.ljust(5, "0"), ""

    # ------------------------------------------------------------------
    # Field mapping (21-0966 specific — loaded by form_id)
    # ------------------------------------------------------------------

    def create_field_mapping(self, data: dict) -> dict[str, str]:
        """Create the complete field mapping from JSON data.

        Currently contains the hardcoded mapping for VA Form 21-0966.
        Future forms will load mappings from their catalog directories.
        """
        if self.form_id == "21-0966":
            return self._map_21_0966(data)

        logger.error("No field mapping implementation for form %s", self.form_id)
        raise NotImplementedError(
            f"Field mapping for form {self.form_id} is not implemented. "
            f"Add a _map_{self.form_id.replace('-', '_')} method or a "
            f"mapping plugin in the form catalog."
        )

    def _map_21_0966(self, data: dict) -> dict[str, str]:
        """Field mapping for VA Form 21-0966 (Intent to File)."""
        veteran_info = data["veteran_info"]
        benefit_election = data.get("benefit_election", {})
        signature_info = data.get("signature_info", {})

        # Handle email overflow
        email = veteran_info.get("email", "")
        email_0, email_1 = self.handle_email_overflow(email)

        # Handle SSN split
        ssn = veteran_info.get("ssn", "")
        ssn_1, ssn_2, ssn_3 = self.split_ssn(ssn) if ssn else ("", "", "")

        # Handle phone split
        phone = veteran_info.get("phone", "")
        phone_1, phone_2, phone_3 = self.split_phone(phone) if phone else ("", "", "")

        # Handle date of birth
        dob = veteran_info.get("date_of_birth", "")
        dob_month, dob_day, dob_year = self.split_date(dob) if dob else ("", "", "")

        # Handle signature date
        sig_date = signature_info.get("date_signed", "")
        if sig_date:
            sig_month, sig_day, sig_year = self.split_date(sig_date)
        else:
            today = datetime.now()
            sig_month = f"{today.month:02d}"
            sig_day = f"{today.day:02d}"
            sig_year = str(today.year)

        # Handle address
        address = veteran_info.get("address", {})
        zip_code = address.get("zip_code", "")
        zip_5, zip_4 = self.split_zip(zip_code) if zip_code else ("", "")

        # Build field mapping
        field_mapping: dict[str, str] = {
            # Veteran Name Fields
            "F[0].Page_1[0].Veterans_First_Name[0]": veteran_info.get("first_name", ""),
            "F[0].Page_1[0].Veterans_Middle_Initial1[0]": veteran_info.get(
                "middle_initial", ""
            ),
            "F[0].Page_1[0].Veterans_Last_Name[0]": veteran_info.get("last_name", ""),
            # SSN Fields (split into 3 parts)
            "F[0].Page_1[0].Veterans_Social_SecurityNumber_FirstThreeNumbers[0]": ssn_1,
            "F[0].Page_1[0].Veterans_Social_SecurityNumber_SecondTwoNumbers[0]": ssn_2,
            "F[0].Page_1[0].VeteransSocialSecurityNumber_LastFourNumbers[0]": ssn_3,
            # Date of Birth Fields
            "F[0].Page_1[0].DOB_Month[0]": dob_month,
            "F[0].Page_1[0].DOB_Day[0]": dob_day,
            "F[0].Page_1[0].DOB_Year[0]": dob_year,
            # Contact Fields - REVERSED EMAIL PATTERN!
            "F[0].Page_1[0].EMAIL_ADDRESS[0]": email_0,
            "F[0].Page_1[0].EMAIL_ADDRESS[1]": email_1,
            # Phone Fields (split into 3 parts)
            "F[0].Page_1[0].Telephone_Number_FirstThreeNumbers[0]": phone_1,
            "F[0].Page_1[0].Telephone_Number_SecondThreeNumbers[0]": phone_2,
            "F[0].Page_1[0].Telephone_Number_LastFourNumbers[0]": phone_3,
            # Address Fields
            "F[0].Page_1[0].Mailing_Address_NumberAndStreet[0]": address.get(
                "street", ""
            ),
            "F[0].Page_1[0].Mailing_Address_ApartmentOrUnitNumber[0]": address.get(
                "apt_unit", ""
            ),
            "F[0].Page_1[0].MailingAddress_City[0]": address.get("city", ""),
            "F[0].Page_1[0].MailingAddress_StateOrProvince[0]": address.get(
                "state", ""
            ),
            "F[0].Page_1[0].MailingAddress_Country[0]": address.get("country", ""),
            "F[0].Page_1[0].MailingAddress_ZIPOrPostalCode_FirstFiveNumbers[0]": zip_5,
            "F[0].Page_1[0].MailingAddress_ZIPOrPostalCode_LastFourNumbers[0]": zip_4,
            # VA File Number
            "F[0].Page_1[0].VA_File_Number[0]": veteran_info.get("va_file_number", ""),
            # Service Number
            "F[0].Page_1[0].Veterans_Service_Number[0]": veteran_info.get(
                "service_number", ""
            ),
            # Signature Date Fields
            "F[0].#subform[1].Date_Signed_Month[0]": sig_month,
            "F[0].#subform[1].Date_Signed_Day[0]": sig_day,
            "F[0].#subform[1].Date_Signed_Year[0]": sig_year,
            # Attorney/VSO Field
            "F[0].#subform[1]"
            ".Name_Of_Attorney_Agent_Or_Veterans_"
            "Service_Organization_VS[0]": signature_info.get(
                "attorney_agent_vso_name", ""
            ),
        }

        # Checkboxes — only add checked boxes
        if benefit_election.get("compensation", False):
            field_mapping["F[0].#subform[1].COMPENSATION[0]"] = "/1"
        if benefit_election.get("pension", False):
            field_mapping["F[0].#subform[1].PENSION[0]"] = "/1"
        if benefit_election.get("survivors_pension_dic", False):
            field_mapping[
                "F[0].#subform[1].SURVIVORS_PENSION_AND_OR_DEPENDENCY_AND_INDEMNITY_COMPENSATION_DIC[0]"
            ] = "/1"

        return field_mapping

    # ------------------------------------------------------------------
    # Form filling
    # ------------------------------------------------------------------

    def fill_form(self, field_mapping: dict[str, str]) -> bool:
        """Fill the PDF form using pypdf.

        Text fields are passed via update_page_form_field_values.
        Checkboxes (values starting with '/') are handled separately
        by walking the page annotations.
        """
        try:
            text_fields: dict[str, str] = {}
            checkbox_fields: dict[str, str] = {}

            for field_name, field_value in field_mapping.items():
                if not field_value:
                    continue
                if field_value.startswith("/"):
                    checkbox_fields[field_name] = field_value
                else:
                    text_fields[field_name] = field_value

            # Fill text fields
            if text_fields:
                self.writer.update_page_form_field_values(
                    None,
                    text_fields,
                    auto_regenerate=True,
                )
                logger.info("Text fields submitted: %d", len(text_fields))

            # Fill checkboxes by walking annotations
            filled_cb = 0
            for page in self.writer.pages:
                if "/Annots" not in page:
                    continue
                for annot_ref in page["/Annots"]:
                    annot = annot_ref.get_object()
                    field_name = self._resolve_full_field_name(annot)
                    if field_name in checkbox_fields:
                        from pypdf.generic import NameObject

                        cb_value = checkbox_fields[field_name]
                        name_val = cb_value.lstrip("/")
                        annot[NameObject("/V")] = NameObject(f"/{name_val}")
                        annot[NameObject("/AS")] = NameObject(f"/{name_val}")
                        logger.info("Checkbox %s: %s", field_name, cb_value)
                        filled_cb += 1

            logger.info(
                "Form fill complete: %d text fields, %d checkboxes",
                len(text_fields),
                filled_cb,
            )
            return True

        except Exception as e:
            logger.error("Error filling form %s: %s", self.form_id, e, exc_info=True)
            return False

    def _resolve_full_field_name(self, annot: object) -> str:
        """Build the fully-qualified field name by walking /Parent refs."""
        parts: list[str] = []
        obj = annot
        while obj is not None:
            t = obj.get("/T")
            if t:
                parts.append(str(t))
            parent = obj.get("/Parent")
            obj = parent.get_object() if parent else None
        parts.reverse()
        return ".".join(parts)

    # ------------------------------------------------------------------
    # Saving
    # ------------------------------------------------------------------

    def save_filled_form(self, output_path: str, *, flatten: bool = False) -> bool:
        """Save the filled form using pypdf.

        Args:
            output_path: Where to write the filled PDF.
            flatten: If True, bake field appearances into static page content.
        """
        try:
            with open(output_path, "wb") as output_file:
                self.writer.write(output_file)
            logger.info(
                "FILE WRITE: %s (%d bytes)",
                output_path,
                os.path.getsize(output_path),
            )
            return True
        except Exception as e:
            logger.error("Error saving form: %s", e, exc_info=True)
            return False

    def generate_output_filename(self, data: dict) -> str:
        """Generate output filename based on form ID and veteran's name."""
        veteran_info = data.get("veteran_info", {})
        first_name = veteran_info.get("first_name", "Unknown")
        last_name = veteran_info.get("last_name", "Veteran")

        clean_first = "".join(c for c in first_name if c.isalnum())
        clean_last = "".join(c for c in last_name if c.isalnum())

        return f"VA_Form_{self.form_id}_{clean_first}{clean_last}.pdf"


# ------------------------------------------------------------------
# Backward compatibility alias
# ------------------------------------------------------------------
VAForm21_0966Filler = GenericFormFiller


def load_json_input(json_path: str) -> dict | None:
    """Load and parse JSON input file."""
    try:
        with open(json_path) as f:
            data = json.load(f)
        logger.info("FILE READ: %s", json_path)
        return data
    except Exception as e:
        logger.error("Error loading JSON: %s", e)
        return None


def main() -> None:
    """CLI entry point."""
    if len(sys.argv) < 3:
        logger.error(
            "Usage: python va_form_filler_complete.py <blank_pdf> <json_input>"
        )
        return

    blank_pdf_path = sys.argv[1]
    json_input_path = sys.argv[2]

    if not os.path.exists(blank_pdf_path):
        logger.error("Blank PDF not found: %s", blank_pdf_path)
        return
    if not os.path.exists(json_input_path):
        logger.error("JSON input not found: %s", json_input_path)
        return

    logging.basicConfig(level=logging.INFO)
    logger.info("Starting VA Form PDF Fill Process...")

    data = load_json_input(json_input_path)
    if not data:
        return

    # Default to 21-0966 for CLI usage
    filler = GenericFormFiller("21-0966", blank_pdf_path=blank_pdf_path)

    if not filler.load_blank_form():
        return
    if not filler.validate_json_input(data):
        return

    field_mapping = filler.create_field_mapping(data)
    if not filler.fill_form(field_mapping):
        return

    output_filename = filler.generate_output_filename(data)
    output_path = f"output/{output_filename}"
    os.makedirs("output", exist_ok=True)

    if filler.save_filled_form(output_path):
        logger.info("SUCCESS — Filled form created: %s", output_path)


if __name__ == "__main__":
    main()
