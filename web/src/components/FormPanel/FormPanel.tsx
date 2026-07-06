import { useEffect, useRef, useState } from "react";
import type { VeteranProfile } from "@/types";
import "./FormPanel.css";

interface FormPanelProps {
  veteran: VeteranProfile;
  formData: Record<string, unknown>;
}

interface FieldDef {
  label: string;
  key: string;
}

const PERSONAL_FIELDS: FieldDef[] = [
  { label: "First Name", key: "first_name" },
  { label: "Middle Initial", key: "middle_initial" },
  { label: "Last Name", key: "last_name" },
  { label: "SSN", key: "ssn" },
  { label: "Date of Birth", key: "date_of_birth" },
  { label: "VA File #", key: "va_file_number" },
];

const ADDRESS_FIELDS: FieldDef[] = [
  { label: "Street", key: "street" },
  { label: "Apt / Unit", key: "apt_unit" },
  { label: "City", key: "city" },
  { label: "State", key: "state" },
  { label: "ZIP Code", key: "zip_code" },
];

const CONTACT_FIELDS: FieldDef[] = [
  { label: "Phone", key: "phone" },
  { label: "Email", key: "email" },
];

const CLAIM_FIELDS: FieldDef[] = [
  { label: "Benefit Type", key: "benefit_type" },
  { label: "Confirmation", key: "confirmation" },
];

function maskSsn(ssn: string): string {
  if (ssn.length < 4) return ssn;
  return `***-**-${ssn.slice(-4)}`;
}

/** Build a flat map of all current field values from veteran profile + chat form_data. */
function buildFieldMap(
  veteran: VeteranProfile,
  formData: Record<string, unknown>,
): Record<string, string> {
  const info = veteran.veteran_info;
  const map: Record<string, string> = {
    first_name: info.first_name,
    middle_initial: info.middle_initial,
    last_name: info.last_name,
    ssn: maskSsn(info.ssn),
    date_of_birth: info.date_of_birth,
    va_file_number: info.va_file_number,
    street: info.address.street,
    apt_unit: info.address.apt_unit,
    city: info.address.city,
    state: info.address.state,
    zip_code: info.address.zip_code,
    phone: info.contact.phone,
    email: info.contact.email,
  };

  // Overlay chat-collected data
  for (const [k, v] of Object.entries(formData)) {
    if (v !== undefined && v !== null) {
      map[k] = typeof v === "boolean" ? (v ? "Yes" : "No") : String(v);
    }
  }

  return map;
}

function FieldRow({
  label,
  value,
  highlighted,
}: {
  label: string;
  value: string;
  highlighted: boolean;
}) {
  return (
    <div className={`form-field${highlighted ? " va-field-highlight" : ""}`}>
      <div className="form-field__label">{label}</div>
      <div
        className={`form-field__value ${value ? "form-field__value--filled" : "form-field__value--empty"}`}
      >
        {value || "—"}
      </div>
    </div>
  );
}

function Section({
  title,
  fields,
  fieldMap,
  highlightedKeys,
}: {
  title: string;
  fields: FieldDef[];
  fieldMap: Record<string, string>;
  highlightedKeys: Set<string>;
}) {
  return (
    <div className="form-section">
      <div className="form-section__title">{title}</div>
      {fields.map((f) => (
        <FieldRow
          key={f.key}
          label={f.label}
          value={fieldMap[f.key] ?? ""}
          highlighted={highlightedKeys.has(f.key)}
        />
      ))}
    </div>
  );
}

export function FormPanel({ veteran, formData }: FormPanelProps) {
  const fieldMap = buildFieldMap(veteran, formData);
  const prevFormDataRef = useRef<Record<string, unknown>>({});
  const [highlightedKeys, setHighlightedKeys] = useState<Set<string>>(
    new Set(),
  );

  // Detect newly changed keys and highlight them
  useEffect(() => {
    const prevData = prevFormDataRef.current;
    const newKeys = new Set<string>();

    for (const key of Object.keys(formData)) {
      if (JSON.stringify(formData[key]) !== JSON.stringify(prevData[key])) {
        newKeys.add(key);
      }
    }

    if (newKeys.size > 0) {
      setHighlightedKeys(newKeys);
      const timer = setTimeout(() => setHighlightedKeys(new Set()), 1500);
      prevFormDataRef.current = { ...formData };
      return () => clearTimeout(timer);
    }

    prevFormDataRef.current = { ...formData };
  }, [formData]);

  // Compute progress
  const allFields = [
    ...PERSONAL_FIELDS,
    ...ADDRESS_FIELDS,
    ...CONTACT_FIELDS,
    ...CLAIM_FIELDS,
  ];
  const filledCount = allFields.filter((f) => !!fieldMap[f.key]).length;
  const progressPct = Math.round((filledCount / allFields.length) * 100);

  return (
    <div className="form-panel">
      <div className="form-panel__header">
        <div className="form-panel__form-id">VA Form 21-0966</div>
        <div className="form-panel__title">Intent to File a Claim</div>
      </div>

      <div className="form-panel__body">
        <Section
          title="Personal Information"
          fields={PERSONAL_FIELDS}
          fieldMap={fieldMap}
          highlightedKeys={highlightedKeys}
        />
        <Section
          title="Mailing Address"
          fields={ADDRESS_FIELDS}
          fieldMap={fieldMap}
          highlightedKeys={highlightedKeys}
        />
        <Section
          title="Contact Information"
          fields={CONTACT_FIELDS}
          fieldMap={fieldMap}
          highlightedKeys={highlightedKeys}
        />
        <Section
          title="Claim Details"
          fields={CLAIM_FIELDS}
          fieldMap={fieldMap}
          highlightedKeys={highlightedKeys}
        />
      </div>

      <div className="form-progress">
        <div className="form-progress__bar">
          <div
            className="form-progress__fill"
            style={{ width: `${progressPct}%` }}
          />
        </div>
        <div className="form-progress__text">
          {filledCount}/{allFields.length} fields ({progressPct}%)
        </div>
      </div>
    </div>
  );
}
