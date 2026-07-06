/**
 * API service layer for VA Form Automation backend.
 *
 * All calls go through the Vite dev proxy (/api → Azure Functions)
 * or directly in production (same-origin via SWA proxy).
 */

import type {
  ChatResponse,
  DataStatusResponse,
  Doctor,
  FormCatalogEntry,
  PurgeResponse,
  SubmissionRecord,
  UploadJobStatus,
  UploadStartResponse,
  UploadSubmitResponse,
  VeteranProfile,
} from "@/types";

const API_BASE = import.meta.env.VITE_API_BASE_URL
  ? `${import.meta.env.VITE_API_BASE_URL}/api`
  : "/api";

class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const url = `${API_BASE}${path}`;
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...options.headers },
    ...options,
  });

  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { error?: string };
      if (body.error) message = body.error;
    } catch {
      /* use default message */
    }
    throw new ApiError(response.status, message);
  }

  return response.json() as Promise<T>;
}

/** POST /api/login */
export function login(
  username: string,
  password: string,
): Promise<VeteranProfile> {
  return request<VeteranProfile>("/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

/** GET /api/forms */
export function getForms(): Promise<FormCatalogEntry[]> {
  return request<FormCatalogEntry[]>("/forms");
}

/** POST /api/chat */
export function sendChatMessage(
  message: string,
  formId: string,
  veteranUsername: string,
  threadId?: string,
): Promise<ChatResponse> {
  return request<ChatResponse>("/chat", {
    method: "POST",
    body: JSON.stringify({
      message,
      form_id: formId,
      veteran_username: veteranUsername,
      thread_id: threadId,
    }),
  });
}

/** GET /api/doctors */
export function getDoctors(): Promise<Doctor[]> {
  return request<Doctor[]>("/doctors");
}

/** POST /api/book-appointment */
export function bookAppointment(
  doctorId: string,
  slotId: string,
  veteranUsername: string,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>("/book-appointment", {
    method: "POST",
    body: JSON.stringify({
      doctor_id: doctorId,
      slot_id: slotId,
      veteran_username: veteranUsername,
    }),
  });
}

/** POST /api/send-confirmation */
export function sendConfirmation(
  veteranUsername: string,
  claimReference: string,
): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>("/send-confirmation", {
    method: "POST",
    body: JSON.stringify({
      veteran_username: veteranUsername,
      claim_reference: claimReference,
    }),
  });
}

/** GET /api/submissions/{claim_reference} — fetch the persisted Cosmos DB
 *  record so the confirmation page can prove the submission was stored. */
export function getSubmission(
  claimReference: string,
): Promise<SubmissionRecord> {
  return request<SubmissionRecord>(
    `/submissions/${encodeURIComponent(claimReference)}`,
  );
}

/** GET /api/manage/data-status — admin view of how much demo data exists.
 *  Demo POC: anonymous (admin endpoints intentionally don't require a
 *  function key — see backend admin routes). */
export function getDataStatus(): Promise<DataStatusResponse> {
  return request<DataStatusResponse>(`/manage/data-status`);
}

/** GET /api/manage/form-submissions — list every submitted form for the
 *  admin browser view. Reuses the generic admin container CRUD endpoint.
 *  Bypasses Cosmos public-network restrictions because the Function App
 *  MI uses the Private Endpoint path. Sorted client-side by submitted_at desc. */
export async function listSubmissions(): Promise<{
  submissions: SubmissionRecord[];
  count: number;
}> {
  const resp = await request<{
    container: string;
    count: number;
    items: SubmissionRecord[];
  }>(`/manage/form-submissions`);
  const sorted = [...resp.items].sort((a, b) =>
    (b.submitted_at || "").localeCompare(a.submitted_at || ""),
  );
  return { submissions: sorted, count: resp.count };
}

/** DELETE /api/manage/purge-submissions — wipe Cosmos form-submissions +
 *  va-pdfs blobs. Demo POC: anonymous. */
export function purgeSubmissions(): Promise<PurgeResponse> {
  return request<PurgeResponse>(`/manage/purge-submissions`, {
    method: "DELETE",
  });
}

/** POST /api/manage/reseed — reload reference data (veterans, doctors)
 *  from bundled JSON. Demo POC: anonymous. */
export function reseedReferenceData(): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>(`/manage/reseed`, {
    method: "POST",
  });
}

// ─── Content Understanding upload flow (4-step pipeline) ────────────────

/**
 * POST /api/upload/start — stage a PDF/JPG/PNG for OCR extraction.
 * Kicks off the Content Understanding pipeline in the background and
 * returns immediately with a job_id the client polls.
 */
export async function startUpload(
  file: File,
  username: string,
): Promise<UploadStartResponse> {
  const formData = new FormData();
  formData.append("file", file);
  const url = `${API_BASE}/upload/start?username=${encodeURIComponent(username)}`;

  const response = await fetch(url, { method: "POST", body: formData });

  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { error?: string };
      if (body.error) message = body.error;
    } catch {
      /* default message */
    }
    throw new ApiError(response.status, message);
  }
  return response.json() as Promise<UploadStartResponse>;
}

/** GET /api/upload/{job_id} — poll for job progress + final fields. */
export function pollUploadJob(jobId: string): Promise<UploadJobStatus> {
  return request<UploadJobStatus>(`/upload/${encodeURIComponent(jobId)}`);
}

/**
 * Return the absolute URL for streaming the uploaded PDF associated with
 * a job. react-pdf needs a URL it can fetch directly (it spawns its own
 * worker-thread XHR), so this is just URL construction — no fetch.
 */
export function uploadPdfUrl(jobId: string): string {
  return `${API_BASE}/upload/${encodeURIComponent(jobId)}/pdf`;
}

/**
 * POST /api/upload/{job_id}/submit — submit the reviewed/edited field
 * values. Backend fills the canonical PDF, writes the form-submission
 * record, returns the claim reference.
 */
export function submitUpload(
  jobId: string,
  fields: Record<string, string>,
): Promise<UploadSubmitResponse> {
  return request<UploadSubmitResponse>(
    `/upload/${encodeURIComponent(jobId)}/submit`,
    {
      method: "POST",
      body: JSON.stringify({ fields }),
    },
  );
}

export { ApiError };
