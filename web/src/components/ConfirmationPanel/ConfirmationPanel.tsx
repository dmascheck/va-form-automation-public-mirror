import { useEffect, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import type { ConfirmationData, SubmissionRecord } from "@/types";
import { getSubmission } from "@/services/api";
import { logger } from "@/utils/logger";
import "./ConfirmationPanel.css";

// Reuse the PDF worker config from PDFViewer (Vite-bundled worker).
pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

const API_BASE = import.meta.env.VITE_API_BASE_URL
  ? `${import.meta.env.VITE_API_BASE_URL}/api`
  : "/api";

interface ConfirmationPanelProps {
  data: ConfirmationData;
  onStartNew: () => void;
}

/**
 * Format an ISO timestamp as a human-readable line like
 * "June 8, 2026 at 1:42 PM UTC".
 */
function formatSubmittedAt(iso: string | undefined | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const datePart = d.toLocaleDateString("en-US", {
    year: "numeric",
    month: "long",
    day: "numeric",
  });
  const timePart = d.toLocaleTimeString("en-US", {
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  });
  return `${datePart} at ${timePart}`;
}

/**
 * Pretty-print a benefit_election object as ✓-prefixed bullet lines.
 * Falls back to a friendly "Compensation" default when nothing's set.
 */
function formatBenefitElection(
  obj: Record<string, unknown> | undefined,
): string[] {
  if (!obj) return [];
  const out: string[] = [];
  if (obj.compensation === true || obj.compensation === "true") {
    out.push("Compensation");
  }
  if (obj.pension === true || obj.pension === "true") {
    out.push("Pension");
  }
  if (
    obj.survivors_pension_dic === true ||
    obj.survivors_pension_dic === "true" ||
    obj.survivors === true
  ) {
    out.push("Survivors Pension / DIC");
  }
  return out;
}

/**
 * Truncate a path string with a middle ellipsis when it overflows. Used so
 * long claim references in the storage path don't break the card layout.
 */
function shortenPath(path: string, max = 50): string {
  if (path.length <= max) return path;
  const half = Math.floor((max - 1) / 2);
  return `${path.slice(0, half)}…${path.slice(-half)}`;
}

export function ConfirmationPanel({
  data,
  onStartNew,
}: ConfirmationPanelProps) {
  const [submission, setSubmission] = useState<SubmissionRecord | null>(null);
  const [verifyState, setVerifyState] = useState<
    "loading" | "verified" | "failed"
  >("loading");
  const [verifyError, setVerifyError] = useState<string | null>(null);
  const [pdfPageCount, setPdfPageCount] = useState<number>(0);
  const [pdfError, setPdfError] = useState<string | null>(null);

  const pdfDownloadUrl = `${API_BASE}/pdf/${encodeURIComponent(data.claim_reference)}`;

  // Live round-trip to GET /api/submissions/{claim_ref} — proves the record
  // is actually in Cosmos DB. The animated badge only flips to "verified"
  // after this resolves successfully.
  useEffect(() => {
    if (!data.claim_reference) {
      setVerifyState("failed");
      setVerifyError("Missing claim reference");
      return;
    }
    let cancelled = false;
    logger.info("ConfirmationPanel: verifying submission in Cosmos", {
      claim_reference: data.claim_reference,
    });
    getSubmission(data.claim_reference)
      .then((rec) => {
        if (cancelled) return;
        logger.info("ConfirmationPanel: submission verified live", {
          id: rec.id,
        });
        setSubmission(rec);
        setVerifyState("verified");
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : "Verification failed";
        logger.error("ConfirmationPanel: verify failed", { error: msg });
        setVerifyError(msg);
        setVerifyState("failed");
      });
    return () => {
      cancelled = true;
    };
  }, [data.claim_reference]);

  // Derived display values — prefer Cosmos record (authoritative), fall back
  // to the ConfirmationData supplied by FormPage.
  const submittedAt = formatSubmittedAt(submission?.submitted_at);
  const docId = submission?.id ?? "";
  const status = submission?.status ?? "Received";
  const routingOrg = submission?.routing_org ?? "VBA";
  const benefitLines =
    formatBenefitElection(
      submission?.form_data?.benefit_election as
        | Record<string, unknown>
        | undefined,
    ) || [];
  const fallbackBenefit = data.benefit_type
    ? data.benefit_type
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
    : ["Compensation"];
  const displayBenefits =
    benefitLines.length > 0 ? benefitLines : fallbackBenefit;

  // Storage path mirrors _generate_pdf_internal: "{form_id}/{claim_ref}.pdf"
  // in container "va-pdfs" on storage account "stvaformdev".
  const storagePath = `${data.form_id}/${data.claim_reference}.pdf`;
  const fullStoragePath = `stvaformdev / va-pdfs / ${storagePath}`;

  return (
    <div className="confirmation-panel">
      {/* ─── Hero banner ─── */}
      <div className="confirmation-banner">
        <div className="confirmation-banner__icon">✅</div>
        <div className="confirmation-banner__title">
          Intent to File Submitted
        </div>
        <div className="confirmation-banner__ref">
          Claim Reference:{" "}
          <strong className="confirmation-banner__ref-code">
            {data.claim_reference}
          </strong>
        </div>
        {submittedAt && (
          <div className="confirmation-banner__time">
            Submitted {submittedAt}
          </div>
        )}
        {(submission?.source === "upload" || data.source === "upload") &&
          !data.processed_by && (
            <div className="confirmation-banner__source">
              📤 Source: Uploaded form — auto-extracted with Azure Content
              Understanding
            </div>
          )}
        {(submission?.source === "upload-intake" ||
          data.source === "upload-intake") && (
          <div className="confirmation-banner__source confirmation-banner__source--intake">
            📋 Staff intake — processed by{" "}
            {data.processed_by ?? submission?.processed_by ?? "staff"}
          </div>
        )}
      </div>

      {/* ─── Proof: PDF in Storage  +  Record in Database ─── */}
      <div className="receipt-grid">
        {/* === LEFT: Filled PDF in Blob Storage === */}
        <section className="receipt-card receipt-card--storage">
          <header className="receipt-card__header">
            <span className="receipt-card__icon">📄</span>
            <span className="receipt-card__title">Filled PDF Stored</span>
            <span className="receipt-card__badge receipt-card__badge--ok">
              ✓ Saved
            </span>
          </header>

          <div className="receipt-card__pdf-preview">
            <Document
              file={pdfDownloadUrl}
              onLoadSuccess={({ numPages }) => setPdfPageCount(numPages)}
              onLoadError={(err) => setPdfError(err.message)}
              loading={
                <div className="receipt-card__pdf-loading">
                  Loading filled PDF…
                </div>
              }
            >
              {pdfError ? null : (
                <Page
                  pageNumber={1}
                  width={300}
                  renderForms={true}
                  renderTextLayer={false}
                  renderAnnotationLayer={true}
                />
              )}
            </Document>
            {pdfPageCount > 1 && (
              <div className="receipt-card__pdf-pagecount">
                Page 1 of {pdfPageCount}
              </div>
            )}
            {pdfError && (
              <div className="receipt-card__pdf-error">
                Couldn't load preview: {pdfError}
              </div>
            )}
          </div>

          <dl className="receipt-card__facts">
            <div className="receipt-card__fact">
              <dt>Storage account</dt>
              <dd className="receipt-card__fact-code">stvaformdev</dd>
            </div>
            <div className="receipt-card__fact">
              <dt>Container</dt>
              <dd className="receipt-card__fact-code">va-pdfs</dd>
            </div>
            <div className="receipt-card__fact">
              <dt>Blob path</dt>
              <dd
                className="receipt-card__fact-code receipt-card__fact-code--break"
                title={fullStoragePath}
              >
                {shortenPath(storagePath, 36)}
              </dd>
            </div>
            <div className="receipt-card__fact">
              <dt>Access</dt>
              <dd>Private Endpoint (no public network)</dd>
            </div>
          </dl>

          <div className="receipt-card__actions">
            <a
              className="va-button va-button--primary"
              href={pdfDownloadUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              📥 Download Filled PDF
            </a>
            <a
              className="va-button va-button--secondary"
              href={pdfDownloadUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              🔗 Open in new tab
            </a>
          </div>
        </section>

        {/* === RIGHT: Record in Cosmos DB === */}
        <section className="receipt-card receipt-card--database">
          <header className="receipt-card__header">
            <span className="receipt-card__icon">🗄️</span>
            <span className="receipt-card__title">Database Record Saved</span>
            <span
              className={`receipt-card__badge receipt-card__badge--${
                verifyState === "verified"
                  ? "ok"
                  : verifyState === "failed"
                    ? "fail"
                    : "loading"
              }`}
            >
              {verifyState === "loading" && (
                <>
                  <span className="receipt-card__spinner" />
                  Verifying…
                </>
              )}
              {verifyState === "verified" && "✓ Verified Live in DB"}
              {verifyState === "failed" && "⚠ Verification failed"}
            </span>
          </header>

          <div className="receipt-card__record">
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">id</div>
              <div className="receipt-card__record-val receipt-card__record-val--code">
                {docId || "—"}
              </div>
            </div>
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">claim_reference</div>
              <div className="receipt-card__record-val receipt-card__record-val--code">
                {data.claim_reference}
              </div>
            </div>
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">veteran</div>
              <div className="receipt-card__record-val">
                {submission?.veteran_username ?? data.veteran_name}
              </div>
            </div>
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">form_id</div>
              <div className="receipt-card__record-val receipt-card__record-val--code">
                {data.form_id}
              </div>
            </div>
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">status</div>
              <div className="receipt-card__record-val">
                <span className="receipt-status-pill">✓ {status}</span>
              </div>
            </div>
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">benefit_election</div>
              <div className="receipt-card__record-val">
                {displayBenefits.map((b) => (
                  <div key={b}>✓ {b}</div>
                ))}
              </div>
            </div>
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">submitted_at</div>
              <div className="receipt-card__record-val receipt-card__record-val--code">
                {submission?.submitted_at ?? "—"}
              </div>
            </div>
            <div className="receipt-card__record-row">
              <div className="receipt-card__record-key">routing_org</div>
              <div className="receipt-card__record-val">{routingOrg}</div>
            </div>
          </div>

          <dl className="receipt-card__facts">
            <div className="receipt-card__fact">
              <dt>Database</dt>
              <dd className="receipt-card__fact-code">Azure Cosmos DB</dd>
            </div>
            <div className="receipt-card__fact">
              <dt>Account</dt>
              <dd className="receipt-card__fact-code">cosmos-vaform-dev</dd>
            </div>
            <div className="receipt-card__fact">
              <dt>Container</dt>
              <dd className="receipt-card__fact-code">form-submissions</dd>
            </div>
            <div className="receipt-card__fact">
              <dt>Partition key</dt>
              <dd className="receipt-card__fact-code">/form_id</dd>
            </div>
          </dl>

          {verifyState === "failed" && verifyError && (
            <div className="receipt-card__error">
              {verifyError} — the record may still be in the database; the live
              verification call did not complete.
            </div>
          )}
        </section>
      </div>

      {/* ─── Routing footer ─── */}
      <section className="routing-card">
        <div className="routing-card__title">🏛️ Routed to {routingOrg}</div>
        <div className="routing-card__detail">
          Veterans Benefits Administration · Effective filing date locked in
          {submittedAt ? ` on ${submittedAt.split(" at ")[0]}` : ""}
          {data.appointment ? " · C&P exam scheduled" : ""}
        </div>
      </section>

      {data.appointment && (
        <section className="confirmation-section">
          <div className="confirmation-section__title">
            C&amp;P Exam Appointment
          </div>
          <div className="confirmation-detail">
            <div className="confirmation-detail__label">Doctor</div>
            <div className="confirmation-detail__value">
              {data.appointment.doctor_name}
            </div>
          </div>
          <div className="confirmation-detail">
            <div className="confirmation-detail__label">Date / Time</div>
            <div className="confirmation-detail__value">
              {data.appointment.date} at {data.appointment.time}
            </div>
          </div>
          <div className="confirmation-detail">
            <div className="confirmation-detail__label">Location</div>
            <div className="confirmation-detail__value">
              {data.appointment.location}
            </div>
          </div>
        </section>
      )}

      {data.email_sent && (
        <section className="confirmation-section">
          <div
            className="confirmation-detail__value"
            style={{ color: "var(--va-success)" }}
          >
            ✓ Confirmation email sent
          </div>
        </section>
      )}

      <div className="confirmation-actions">
        <button
          className="va-button va-button--primary"
          onClick={onStartNew}
          type="button"
        >
          File Another Form
        </button>
      </div>
    </div>
  );
}
