/**
 * Maps logical field keys (from VeteranProfile / chat formData) to the actual
 * PDF AcroForm field names inside VA Form 21-0966.
 *
 * The PDF field names use the XFA-style dotted path
 * (e.g. "F[0].Page_1[0].Veterans_First_Name[0]").
 *
 * Some logical values must be split across multiple PDF fields (SSN → 3 fields,
 * phone → 3 fields, DOB → 3 fields, ZIP → 2 fields).
 */

import type { VeteranProfile } from "@/types";

/** A single mapping from one logical value to one or more PDF field names. */
interface FieldMapping {
  /** CSS selector suffix pdf.js uses in its annotation layer data attribute. */
  pdfFieldNames: string[];
  /** Function to split a logical value into per-field strings. */
  transform: (value: string) => string[];
}

/** Identity transform — value goes to a single field as-is. */
const identity = (v: string): string[] => [v];

/** Split SSN "123-45-6789" or "123456789" into [123, 45, 6789]. */
function splitSsn(ssn: string): string[] {
  const digits = ssn.replace(/\D/g, "");
  return [digits.slice(0, 3), digits.slice(3, 5), digits.slice(5, 9)];
}

/** Split phone "555-123-4567" into [555, 123, 4567]. */
function splitPhone(phone: string): string[] {
  const digits = phone.replace(/\D/g, "");
  return [digits.slice(0, 3), digits.slice(3, 6), digits.slice(6, 10)];
}

/** Split DOB "01/15/1985" or "1985-01-15" into [MM, DD, YYYY]. */
function splitDob(dob: string): string[] {
  if (dob.includes("/")) {
    const parts = dob.split("/");
    return [parts[0] ?? "", parts[1] ?? "", parts[2] ?? ""];
  }
  // ISO format YYYY-MM-DD
  const parts = dob.split("-");
  return [parts[1] ?? "", parts[2] ?? "", parts[0] ?? ""];
}

/** Split ZIP "12345-6789" into [12345, 6789]. */
function splitZip(zip: string): string[] {
  const parts = zip.split("-");
  return [parts[0] ?? "", parts[1] ?? ""];
}

/**
 * Split email for VA Form 21-0966's two-line field.
 * Returns [first 20 chars, remainder]. The caller maps these to
 * EMAIL_ADDRESS[1] (top line) and EMAIL_ADDRESS[0] (bottom line) respectively.
 */
function splitEmail(email: string): string[] {
  return [email.slice(0, 20), email.slice(20)];
}

/**
 * Master field map: logical key → PDF field names + transform.
 *
 * Page 1 is the veteran section. Page 2 (#subform[1]) has benefit type
 * checkboxes and signature.
 */
export const FIELD_MAP: Record<string, FieldMapping> = {
  first_name: {
    pdfFieldNames: ["F[0].Page_1[0].Veterans_First_Name[0]"],
    transform: identity,
  },
  middle_initial: {
    pdfFieldNames: ["F[0].Page_1[0].Veterans_Middle_Initial1[0]"],
    transform: identity,
  },
  last_name: {
    pdfFieldNames: ["F[0].Page_1[0].Veterans_Last_Name[0]"],
    transform: identity,
  },
  ssn: {
    pdfFieldNames: [
      "F[0].Page_1[0].Veterans_Social_SecurityNumber_FirstThreeNumbers[0]",
      "F[0].Page_1[0].Veterans_Social_SecurityNumber_SecondTwoNumbers[0]",
      "F[0].Page_1[0].VeteransSocialSecurityNumber_LastFourNumbers[0]",
    ],
    transform: splitSsn,
  },
  date_of_birth: {
    pdfFieldNames: [
      "F[0].Page_1[0].DOB_Month[0]",
      "F[0].Page_1[0].DOB_Day[0]",
      "F[0].Page_1[0].DOB_Year[0]",
    ],
    transform: splitDob,
  },
  va_file_number: {
    pdfFieldNames: ["F[0].Page_1[0].VA_File_Number[0]"],
    transform: identity,
  },
  service_number: {
    pdfFieldNames: ["F[0].Page_1[0].Veterans_Service_Number[0]"],
    transform: identity,
  },
  street: {
    pdfFieldNames: ["F[0].Page_1[0].Mailing_Address_NumberAndStreet[0]"],
    transform: identity,
  },
  apt_unit: {
    pdfFieldNames: ["F[0].Page_1[0].Mailing_Address_ApartmentOrUnitNumber[0]"],
    transform: identity,
  },
  city: {
    pdfFieldNames: ["F[0].Page_1[0].MailingAddress_City[0]"],
    transform: identity,
  },
  state: {
    pdfFieldNames: ["F[0].Page_1[0].MailingAddress_StateOrProvince[0]"],
    transform: identity,
  },
  country: {
    pdfFieldNames: ["F[0].Page_1[0].MailingAddress_Country[0]"],
    transform: identity,
  },
  zip_code: {
    pdfFieldNames: [
      "F[0].Page_1[0].MailingAddress_ZIPOrPostalCode_FirstFiveNumbers[0]",
      "F[0].Page_1[0].MailingAddress_ZIPOrPostalCode_LastFourNumbers[0]",
    ],
    transform: splitZip,
  },
  phone: {
    pdfFieldNames: [
      "F[0].Page_1[0].Telephone_Number_FirstThreeNumbers[0]",
      "F[0].Page_1[0].Telephone_Number_SecondThreeNumbers[0]",
      "F[0].Page_1[0].Telephone_Number_LastFourNumbers[0]",
    ],
    transform: splitPhone,
  },
  email: {
    // VA Form 21-0966 stores the email split across two physical fields.
    // [1] = first 20 chars, [0] = remainder (reversed index order).
    pdfFieldNames: [
      "F[0].Page_1[0].EMAIL_ADDRESS[1]",
      "F[0].Page_1[0].EMAIL_ADDRESS[0]",
    ],
    transform: splitEmail,
  },
  agree_electronic: {
    pdfFieldNames: ["F[0].Page_1[0].CheckBox1[0]"],
    transform: identity,
  },
  // Page 2 — benefit type checkboxes
  benefit_compensation: {
    pdfFieldNames: ["F[0].#subform[1].COMPENSATION[0]"],
    transform: identity,
  },
  benefit_pension: {
    pdfFieldNames: ["F[0].#subform[1].PENSION[0]"],
    transform: identity,
  },
  benefit_survivors: {
    pdfFieldNames: [
      "F[0].#subform[1].SURVIVORS_PENSION_AND_OR_DEPENDENCY_AND_INDEMNITY_COMPENSATION_DIC[0]",
    ],
    transform: identity,
  },
  // Page 2 — signature date (composite, split MM/DD/YYYY)
  signature_date: {
    pdfFieldNames: [
      "F[0].#subform[1].Date_Signed_Month[0]",
      "F[0].#subform[1].Date_Signed_Day[0]",
      "F[0].#subform[1].Date_Signed_Year[0]",
    ],
    transform: splitDob,
  },
};

/**
 * Build a flat logical-key → value map from the veteran profile.
 * Chat formData overlays on top.
 *
 * @param enableProfileFill When false, profile-derived fields are skipped —
 *   only formData (set by Sarah's tool calls) is used. This is the "blank PDF"
 *   state before Sarah confirms with the veteran that she should fill in
 *   the basic info. Defaults to true to preserve legacy behavior.
 */
export function buildLogicalFieldValues(
  veteran: VeteranProfile,
  formData: Record<string, unknown>,
  enableProfileFill: boolean = true,
): Record<string, string> {
  const info = veteran.veteran_info;
  const map: Record<string, string> = enableProfileFill
    ? {
        first_name: info.first_name,
        middle_initial: info.middle_initial,
        last_name: info.last_name,
        ssn: info.ssn,
        date_of_birth: info.date_of_birth,
        va_file_number: info.va_file_number,
        service_number: info.service_number ?? "",
        street: info.address.street,
        apt_unit: info.address.apt_unit,
        city: info.address.city,
        state: info.address.state,
        country: info.address.country ?? "US",
        zip_code: info.address.zip_code,
        phone: info.contact.phone,
        email: info.contact.email,
      }
    : {};

  if (enableProfileFill && info.contact.agree_electronic_correspondence) {
    map.agree_electronic = "Yes";
  }

  // Overlay chat-collected data
  for (const [k, v] of Object.entries(formData)) {
    if (v !== undefined && v !== null) {
      map[k] = typeof v === "boolean" ? (v ? "Yes" : "No") : String(v);
    }
  }

  // Map benefit_type string to individual checkboxes
  const bt = (map.benefit_type ?? "").toLowerCase();
  if (bt.includes("compensation")) map.benefit_compensation = "Yes";
  if (bt.includes("pension")) map.benefit_pension = "Yes";
  if (bt.includes("survivor")) map.benefit_survivors = "Yes";

  // Handle benefit_election as a plain string (GPT sends this format)
  const be = (map.benefit_election ?? "").toLowerCase();
  if (be.includes("compensation")) map.benefit_compensation = "Yes";
  if (be.includes("pension")) map.benefit_pension = "Yes";
  if (be.includes("survivor")) map.benefit_survivors = "Yes";

  // Handle backend's benefit_election.* dot-notation keys
  const bec = formData["benefit_election.compensation"];
  if (bec === true || bec === "true" || bec === "Yes")
    map.benefit_compensation = "Yes";
  const bep = formData["benefit_election.pension"];
  if (bep === true || bep === "true" || bep === "Yes")
    map.benefit_pension = "Yes";
  const bes = formData["benefit_election.survivors"];
  if (bes === true || bes === "true" || bes === "Yes")
    map.benefit_survivors = "Yes";

  return map;
}
