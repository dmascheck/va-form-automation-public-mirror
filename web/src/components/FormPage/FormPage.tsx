import { useState } from "react";
import { useNavigate, useOutletContext, useParams } from "react-router-dom";
import { ChatPanel } from "@/components/ChatPanel/ChatPanel";
import { PDFViewer } from "@/components/PDFViewer/PDFViewer";
import type { AgentAction, ConfirmationData, VeteranProfile } from "@/types";
import type { SharedLayoutContext } from "../SharedLayout/SharedLayout";
import { logger } from "@/utils/logger";
import "./FormPage.css";

/**
 * Format a 10-digit US phone string as "(XXX) XXX-XXXX".
 * Falls back to the raw value if it doesn't have exactly 10 digits.
 */
function formatPhone(raw: string | undefined | null): string {
  if (!raw) return "";
  const digits = raw.replace(/\D/g, "");
  if (digits.length === 10) {
    return `(${digits.slice(0, 3)}) ${digits.slice(3, 6)}-${digits.slice(6)}`;
  }
  return raw;
}

/**
 * Convert ISO "YYYY-MM-DD" date strings to US "MM/DD/YYYY".
 * Pass-through for already-formatted values.
 */
function formatDob(raw: string | undefined | null): string {
  if (!raw) return "";
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw);
  if (iso) return `${iso[2]}/${iso[3]}/${iso[1]}`;
  return raw;
}

/**
 * Build a single human-readable address line from the veteran's structured
 * address. Drops missing components cleanly.
 */
function formatAddress(
  addr: VeteranProfile["veteran_info"]["address"],
): string {
  const line1 = addr.apt_unit
    ? `${addr.street}, ${addr.apt_unit}`
    : addr.street;
  const cityState = [addr.city, addr.state].filter(Boolean).join(", ");
  return `${line1}, ${cityState} ${addr.zip_code}`.trim();
}

/**
 * Build "First M. Last" — omits the middle-initial segment when not on file.
 */
function formatName(vet: VeteranProfile["veteran_info"]): string {
  const mi = vet.middle_initial ? ` ${vet.middle_initial}.` : "";
  return `${vet.first_name}${mi} ${vet.last_name}`;
}

/**
 * Form-filling page. Renders the chosen form's blank PDF on the left and
 * Sarah's chat panel on the right.
 *
 * Critical UX contract: the PDF MUST render blank until the veteran tells
 * Sarah "yes, fill in my profile." That's gated by `enableProfileFill` —
 * flipped when Sarah's agent calls `update_form_data` with
 * `confirmation: true`.
 *
 * On `generate_pdf` action, we collect the confirmation payload and route to
 * /confirmation with state.
 */
export function FormPage() {
  const { veteran } = useOutletContext<SharedLayoutContext>();
  const navigate = useNavigate();
  const params = useParams<{ formId: string }>();
  const formId = params.formId ?? "21-0966";

  const [formData, setFormData] = useState<Record<string, unknown>>({});
  const [enableProfileFill, setEnableProfileFill] = useState(false);

  const info = veteran.veteran_info;
  const firstName = info.first_name;

  // Scripted opener — shows instantly when ChatPanel mounts, no GPT-4o call.
  // We list the actual values Sarah has on file so the veteran can verify
  // BEFORE answering yes, instead of taking it on faith.
  // SSN is intentionally omitted (Sarah's system prompt also forbids
  // revealing it beyond the last 4 digits, which the PDF will show after
  // confirmation).
  const scriptedOpener =
    `Hi ${firstName}, here's what I have on file for your VA Form ${formId} (Intent to File a Claim):\n\n` +
    `• Name: ${formatName(info)}\n` +
    `• Date of birth: ${formatDob(info.date_of_birth)}\n` +
    `• Address: ${formatAddress(info.address)}\n` +
    `• Phone: ${formatPhone(info.contact.phone)}\n` +
    `• Email: ${info.contact.email}\n\n` +
    `Should I fill these into your form, or do you need to update anything first?`;

  function handleFormDataUpdate(newData: Record<string, unknown>) {
    setFormData((prev) => ({ ...prev, ...newData }));
  }

  /**
   * Normalize the field keys Sarah hands us into the flat logical keys
   * that PDFViewer.fieldMap expects. Sarah's tool description says
   * "use dot notation" but the model often falls back to whatever shape
   * matches the conversation (e.g. ``address: "6122 Kuldell, Houston, TX, 77074"``
   * instead of ``street: "6122 Kuldell"``). Rather than rely on the LLM
   * getting it right every turn, normalize here so the PDF actually updates.
   *
   * Rules applied:
   *   - Strip ``veteran_info.`` / ``contact.`` / ``address.`` dot prefixes
   *     (the PDF map keys are flat: street, city, phone, etc.)
   *   - Recognize the common-sense alias ``address`` as a comma-delimited
   *     "Street, City, State ZIP" and split it into the 4 flat fields
   *   - Lowercase benefit_election strings into a value the renderer
   *     handles (compensation / pension / survivors_pension_dic)
   */
  function normalizeAgentFields(
    raw: Record<string, unknown>,
  ): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const [rawKey, value] of Object.entries(raw)) {
      // 1) Strip dotted prefixes — pdf-field-map uses flat leaf names.
      const key = rawKey.includes(".")
        ? (rawKey.split(".").pop() as string)
        : rawKey;

      // 2) Special-case: ``address`` arrives as a single comma-delimited
      //    string. Split into street + city + state + zip if it looks
      //    like one.
      if (key === "address" && typeof value === "string") {
        const parts = value.split(",").map((s) => s.trim());
        if (parts.length >= 1 && parts[0]) out.street = parts[0];
        if (parts.length >= 2 && parts[1]) out.city = parts[1];
        if (parts.length >= 3 && parts[2]) {
          // "TX" or "TX 77074" — split state + zip if both are present.
          const stateAndZip = parts[2].split(/\s+/).filter(Boolean);
          if (stateAndZip[0]) out.state = stateAndZip[0];
          if (stateAndZip[1]) out.zip_code = stateAndZip[1];
        }
        if (parts.length >= 4 && parts[3]) out.zip_code = parts[3];
        continue;
      }

      out[key] = value;
    }
    return out;
  }

  function handleActionsUpdate(actions: AgentAction[]) {
    for (const action of actions) {
      // Trigger 1: Sarah confirms profile fill (cascade-fill reveal)
      if (action.tool === "update_form_data" && action.arguments) {
        const args = action.arguments as Record<string, unknown>;

        if (args.confirmation === true && !enableProfileFill) {
          logger.info("FormPage: Sarah confirmed profile fill — revealing PDF");
          setEnableProfileFill(true);
        }

        // Continue to harvest fields from the tool call as well
        const fields = (args.fields ?? {}) as Record<string, unknown>;
        const extra: Record<string, unknown> = {};
        for (const [k, v] of Object.entries(args)) {
          if (k !== "fields" && k !== "confirmation") {
            extra[k] = v;
          }
        }
        const merged = normalizeAgentFields({ ...fields, ...extra });
        if (Object.keys(merged).length > 0) {
          logger.info("FormPage: merging tool-call fields into formData", {
            raw_keys: Object.keys({ ...fields, ...extra }),
            normalized_keys: Object.keys(merged),
          });
          setFormData((prev) => ({ ...prev, ...merged }));
        }
      }

      // Trigger 2: Sarah generates the PDF → build confirmation + route
      if (action.tool === "generate_pdf" && action.result) {
        const result = action.result as Record<string, string>;

        // Derive benefit-type label from formData (set by Sarah) or veteran
        // profile fallback (set at login from veteran_profiles.json).
        const labels: string[] = [];
        const be = String(formData.benefit_election ?? "").toLowerCase();
        if (be.includes("compensation")) labels.push("Compensation");
        if (be.includes("pension") && !be.includes("survivors"))
          labels.push("Pension");
        if (be.includes("survivors") || be.includes("dic"))
          labels.push("Survivors Pension / DIC");

        if (formData["benefit_election.compensation"] === true)
          labels.push("Compensation");
        if (formData["benefit_election.pension"] === true)
          labels.push("Pension");
        if (formData["benefit_election.survivors"] === true)
          labels.push("Survivors Pension / DIC");

        if (labels.length === 0 && veteran.benefit_election) {
          if (veteran.benefit_election.compensation)
            labels.push("Compensation");
          if (veteran.benefit_election.pension) labels.push("Pension");
          if (veteran.benefit_election.survivors_pension_dic)
            labels.push("Survivors Pension / DIC");
        }

        const uniqueLabels = Array.from(new Set(labels));
        const benefitType =
          uniqueLabels.length > 0 ? uniqueLabels.join(", ") : "Compensation";

        const confirmation: ConfirmationData = {
          claim_reference: result.claim_reference ?? "",
          pdf_url: result.pdf_url ?? "",
          form_id: formId,
          veteran_name: `${veteran.veteran_info.first_name} ${veteran.veteran_info.last_name}`,
          benefit_type: benefitType,
          email_sent: false,
        };

        logger.info(
          "FormPage: generate_pdf complete, routing to confirmation",
          {
            claimRef: confirmation.claim_reference,
          },
        );
        navigate("/confirmation", { state: { confirmation } });
      }
    }
  }

  return (
    <div className="form-page">
      <ChatPanel
        veteranUsername={veteran.username}
        formId={formId}
        scriptedOpener={scriptedOpener}
        onFormDataUpdate={handleFormDataUpdate}
        onActionsUpdate={handleActionsUpdate}
      />
      <PDFViewer
        veteran={veteran}
        formData={formData}
        enableProfileFill={enableProfileFill}
      />
    </div>
  );
}
