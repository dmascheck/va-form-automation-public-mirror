/** Veteran profile returned from /api/login. */
export interface VeteranProfile {
  id: string;
  username: string;
  session_token: string;
  veteran_info: {
    first_name: string;
    middle_initial: string;
    last_name: string;
    ssn: string;
    date_of_birth: string;
    va_file_number: string;
    service_number: string;
    previous_va_claim: boolean;
    branch: string;
    era: string;
    address: {
      street: string;
      apt_unit: string;
      city: string;
      state: string;
      country: string;
      zip_code: string;
    };
    contact: {
      phone: string;
      email: string;
      agree_electronic_correspondence: boolean;
    };
  };
  /** Pre-seeded benefit-election from veteran_profiles.json. Used as fallback
   *  for the confirmation panel's Benefit Type label when Sarah's chat data
   *  hasn't set it. */
  benefit_election?: {
    compensation: boolean;
    pension: boolean;
    survivors_pension_dic: boolean;
  };
}

/** Single form in the catalog from /api/forms. */
export interface FormCatalogEntry {
  form_id: string;
  title: string;
  short_title: string;
  revision_date: string;
  pages: number;
  estimated_completion_minutes: number;
}

/** An action the agent performed during a chat turn. */
export interface AgentAction {
  tool: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
}

/** Response from /api/chat. */
export interface ChatResponse {
  thread_id: string;
  response: string;
  form_data: Record<string, unknown>;
  actions: AgentAction[];
}

/** Single chat message in the UI. */
export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: Date;
  actions?: AgentAction[];
}

/** Doctor from /api/doctors. */
export interface Doctor {
  id: string;
  name: string;
  specialty: string;
  location: string;
  slots: AppointmentSlot[];
}

/** Appointment slot. */
export interface AppointmentSlot {
  slot_id: string;
  date: string;
  time: string;
  available: boolean;
}

/** Confirmation data after the full flow. */
export interface ConfirmationData {
  claim_reference: string;
  pdf_url: string;
  form_id: string;
  veteran_name: string;
  benefit_type: string;
  appointment?: {
    doctor_name: string;
    date: string;
    time: string;
    location: string;
  };
  email_sent: boolean;
  /** "upload" | "upload-intake" | "chat" */
  source?: string;
  /** Username of staff member who processed the form (intake only). */
  processed_by?: string;
}

/** Submission record returned from GET /api/submissions/{claim_reference}.
 *  Mirrors the Cosmos DB document written by _generate_pdf_internal. */
export interface SubmissionRecord {
  id: string;
  form_id: string;
  claim_reference: string;
  veteran_username: string;
  submitted_at: string;
  status: string;
  routing_org: string;
  pdf_blob_url: string;
  /** Origin of the submission. Sarah-flow submissions omit this field;
   *  upload-flow submissions set it to "upload" and populate upload_job_id. */
  source?: "upload";
  upload_job_id?: string;
  form_data: {
    veteran_info?: Record<string, unknown>;
    benefit_election?: Record<string, unknown>;
    signature_info?: Record<string, unknown>;
    [key: string]: unknown;
  };
}

/** Response from GET /api/manage/data-status. Drives the admin page counts. */
export interface DataStatusResponse {
  submission_count: number;
  blob_count: number;
  blob_total_bytes: number;
  last_submitted_at: string | null;
  ttl_seconds: number | null;
  cosmos_account: string;
  cosmos_container: string;
  storage_account: string;
  blob_container: string;
}

/** Response from DELETE /api/manage/purge-submissions. */
export interface PurgeResponse {
  cosmos_deleted: number;
  cosmos_errors: Array<Record<string, unknown>>;
  blob_deleted: number;
  blob_errors: Array<Record<string, unknown>>;
}

/** Overall app state phases. */
export type AppPhase =
  | "login"
  | "mode-select"
  | "chat"
  | "upload"
  | "confirmation";

// ─── Upload flow types (Content Understanding pipeline) ─────────────────

/** One field returned by the Content Understanding upload pipeline. */
export interface UploadField {
  logical_key: string;
  final_value: string;
  confidence: "green" | "yellow" | "red";
  source: string;
  message: string;
  required: boolean;
  user_edited?: boolean;
  cu_value?: string;
  cu_confidence?: number | null;
  profile_value?: string;
  grounding?: Array<{ raw?: string; page?: number; bbox?: number[] }>;
  format_validator_passed?: boolean;
  format_validator_message?: string;
}

/** Response from POST /api/upload/start. */
export interface UploadStartResponse {
  job_id: string;
  status: "accepted";
}

/** Response from GET /api/upload/{job_id}. */
export interface UploadJobStatus {
  id: string;
  veteran_username: string;
  file_name: string;
  file_size: number;
  blob_path: string;
  step: "uploading" | "reading_form" | "verifying_ai" | "cross_referencing";
  status:
    | "running"
    | "review_ready"
    | "rejected"
    | "unmatched"
    | "failed"
    | "submitted";
  created_at: string;
  updated_at: string;
  form_id: string | null;
  form_confidence: number | null;
  fields: UploadField[];
  cross_field_issues?: string[];
  extractor?: string;
  error: string | null;
  claim_reference?: string;
  /** Username of the veteran the form belongs to (may differ from uploader). */
  matched_veteran_username?: string;
  /** Display name of the matched veteran. */
  matched_veteran_name?: string;
  /** Username of the person who uploaded the form (set when intake). */
  processed_by?: string;
}

/** Response from POST /api/upload/{job_id}/submit. */
export interface UploadSubmitResponse {
  claim_reference: string;
  pdf_url: string;
  submitted_at: string;
}
