/**
 * Phase 4 — UploadReviewPage.
 *
 * Split-pane review UI for uploads. Left pane renders the original uploaded
 * PDF via react-pdf with per-field bounding-box overlays from Azure Content
 * Understanding grounding data. Right pane renders the extracted fields
 * with confidence badges and editable inputs.
 *
 * Interactions:
 *   - Click a field row    → scrolls its bounding box into view + flashes it.
 *   - Hover a field row    → soft highlight on the matching polygon overlay.
 *   - Edit any value       → stored locally until submit.
 *   - Submit               → POST /api/upload/{job}/submit → /confirmation.
 *
 * The PDF is fetched from /api/upload/{job}/pdf as `inline` octet-stream,
 * rendered by react-pdf at a fixed width so we can compute the px-per-inch
 * factor for absolute-positioned bbox overlays.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useOutletContext, useParams } from "react-router-dom";
import { Document, Page, pdfjs } from "react-pdf";
import { pollUploadJob, submitUpload, uploadPdfUrl } from "@/services/api";
import type { SharedLayoutContext } from "../SharedLayout/SharedLayout";
import type { ConfirmationData, UploadField, UploadJobStatus } from "@/types";
import { logger } from "@/utils/logger";
import { extractFieldPolygons, type GroundingPolygon } from "./grounding";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";
import "./UploadReviewPage.css";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

const COLOR_BADGE: Record<string, string> = {
  green: "🟢",
  yellow: "🟡",
  red: "🔴",
};

/** Target rendered width for each PDF page (px). The bbox overlay scaling
 *  uses the page's actual original size (in points, 1pt = 1/72") reported
 *  by react-pdf, so this width is purely a visual choice. */
const PDF_PAGE_WIDTH = 620;

interface PageDims {
  /** PDF native size in points (1pt = 1/72"). */
  widthPt: number;
  heightPt: number;
}

export function UploadReviewPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const navigate = useNavigate();
  const { veteran } = useOutletContext<SharedLayoutContext>();

  const [job, setJob] = useState<UploadJobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editedValues, setEditedValues] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [numPages, setNumPages] = useState<number>(0);
  const [pageDims, setPageDims] = useState<Record<number, PageDims>>({});
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  const [pdfError, setPdfError] = useState<string | null>(null);

  const pageRefs = useRef<Record<number, HTMLDivElement | null>>({});

  useEffect(() => {
    if (!jobId) return;
    pollUploadJob(jobId)
      .then((j) => {
        setJob(j);
        logger.info(
          `UploadReviewPage: loaded job=${jobId} fields=${j.fields.length}`,
        );
      })
      .catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        setError(msg);
        logger.error(`UploadReviewPage: load failed: ${msg}`);
      });
  }, [jobId]);

  /** Pre-parse grounding polygons once per job load, keyed by logical_key. */
  const polygonsByKey = useMemo(() => {
    const out: Record<string, GroundingPolygon[]> = {};
    if (!job) return out;
    for (const f of job.fields) {
      const polys = extractFieldPolygons(f.grounding);
      if (polys.length > 0) out[f.logical_key] = polys;
    }
    return out;
  }, [job]);

  if (error) {
    return (
      <div className="review-error">
        <h2>Couldn't load review</h2>
        <p>{error}</p>
        <button type="button" onClick={() => navigate("/upload")}>
          Try again
        </button>
      </div>
    );
  }

  if (!job) {
    return <div className="review-loading">Loading review…</div>;
  }

  const allRequiredOk = job.fields
    .filter((f) => f.required)
    .every((f) => {
      const value =
        editedValues[f.logical_key] !== undefined
          ? editedValues[f.logical_key]
          : f.final_value;
      return (value ?? "").trim().length > 0;
    });

  function effectiveValue(f: UploadField): string {
    return editedValues[f.logical_key] !== undefined
      ? editedValues[f.logical_key]!
      : (f.final_value ?? "");
  }

  function onSubmit(): void {
    if (!jobId) return;
    setSubmitting(true);
    void (async () => {
      try {
        const merged: Record<string, string> = {};
        for (const f of job!.fields) {
          merged[f.logical_key] = effectiveValue(f);
        }
        logger.info(
          `UploadReviewPage: submit job=${jobId} fields=${Object.keys(merged).length}`,
        );
        const resp = await submitUpload(jobId, merged);
        logger.info(`UploadReviewPage: submitted ${resp.claim_reference}`);

        const benefitType = (merged.benefit_type ?? "Compensation").trim();
        const isIntake = !!job!.processed_by;
        const vetName =
          job!.matched_veteran_name ??
          `${veteran.veteran_info.first_name} ${veteran.veteran_info.last_name}`;
        const confirmation: ConfirmationData = {
          claim_reference: resp.claim_reference,
          pdf_url: resp.pdf_url,
          form_id: job!.form_id ?? "21-0966",
          veteran_name: vetName,
          benefit_type:
            benefitType.charAt(0).toUpperCase() + benefitType.slice(1),
          email_sent: false,
          source: isIntake ? "upload-intake" : "upload",
          processed_by: isIntake ? veteran.username : undefined,
        };
        navigate("/confirmation", { state: { confirmation } });
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        setError(msg);
        setSubmitting(false);
      }
    })();
  }

  /** Scroll the first polygon for a logical_key into view in the PDF pane. */
  function focusField(logicalKey: string): void {
    setActiveKey(logicalKey);
    const polys = polygonsByKey[logicalKey];
    if (!polys || polys.length === 0) return;
    const first = polys[0]!;
    const pageDiv = pageRefs.current[first.page];
    if (pageDiv) {
      pageDiv.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function onPageLoadSuccess(
    page: { originalWidth: number; originalHeight: number },
    pageNumber: number,
  ): void {
    setPageDims((prev) => ({
      ...prev,
      [pageNumber]: {
        widthPt: page.originalWidth,
        heightPt: page.originalHeight,
      },
    }));
  }

  /** Render the absolute-positioned bbox overlays for a given page. */
  function renderOverlaysForPage(pageNumber: number): React.ReactNode {
    const dims = pageDims[pageNumber];
    if (!dims) return null;
    // PDF.js renders pages at originalWidth (in points) * (cssWidth / points)
    // 1pt = 1/72". We rendered at PDF_PAGE_WIDTH px. Inch → px scale:
    //   pxPerInch = PDF_PAGE_WIDTH / (widthPt / 72)
    const pxPerInch = PDF_PAGE_WIDTH / (dims.widthPt / 72);

    const overlays: React.ReactNode[] = [];
    for (const [logicalKey, polys] of Object.entries(polygonsByKey)) {
      for (const poly of polys) {
        if (poly.page !== pageNumber) continue;
        const isActive = activeKey === logicalKey;
        const isHover = hoverKey === logicalKey;
        const cls = [
          "bbox-overlay",
          isActive ? "bbox-overlay--active" : "",
          isHover && !isActive ? "bbox-overlay--hover" : "",
        ]
          .filter(Boolean)
          .join(" ");
        overlays.push(
          <button
            type="button"
            key={`${logicalKey}-${pageNumber}-${poly.bbox.x.toFixed(2)}`}
            className={cls}
            style={{
              left: `${poly.bbox.x * pxPerInch}px`,
              top: `${poly.bbox.y * pxPerInch}px`,
              width: `${poly.bbox.width * pxPerInch}px`,
              height: `${poly.bbox.height * pxPerInch}px`,
            }}
            onClick={() => {
              setActiveKey(logicalKey);
              const row = document.getElementById(`field-row-${logicalKey}`);
              if (row) {
                row.scrollIntoView({ behavior: "smooth", block: "center" });
                const input =
                  row.querySelector<HTMLInputElement>("input[type='text']");
                if (input) input.focus();
              }
            }}
            aria-label={`Highlight for ${logicalKey}`}
            title={logicalKey}
          />,
        );
      }
    }
    return overlays;
  }

  const pdfHref = jobId ? uploadPdfUrl(jobId) : "";

  return (
    <div className="review-page">
      <header className="review-page__header">
        <button
          type="button"
          className="review-page__back"
          onClick={() => navigate("/upload")}
        >
          ← Upload a different file
        </button>
        <h1>Review extracted values</h1>
        <p className="review-page__subtitle">
          Welcome, {veteran.veteran_info.first_name}. Click any row to see where
          it came from on the form. 🟢 looks good, 🟡 may need a check, 🔴 is
          missing or invalid. Edit anything that's wrong before submitting.
        </p>
        <p className="review-page__meta">
          Form: {job.form_id ?? "unknown"} · Job: {job.id} · Extractor:{" "}
          {job.extractor ?? "n/a"}
        </p>
        {job.processed_by && job.matched_veteran_name && (
          <div className="review-page__intake-banner" role="status">
            📋 Processing form for: <strong>{job.matched_veteran_name}</strong>
          </div>
        )}
      </header>

      <div className="review-split">
        {/* ── Left: PDF preview with bbox overlays ────────────────── */}
        <div className="review-split__pdf">
          {pdfError ? (
            <div className="review-pdf-error">
              Couldn't load the uploaded PDF: {pdfError}
            </div>
          ) : (
            <Document
              file={pdfHref}
              onLoadSuccess={({ numPages: n }) => {
                setNumPages(n);
                setPdfError(null);
                logger.info(`UploadReviewPage: pdf loaded pages=${n}`);
              }}
              onLoadError={(err) => {
                setPdfError(err.message);
                logger.error(
                  `UploadReviewPage: pdf load failed: ${err.message}`,
                );
              }}
              loading={
                <div className="review-pdf-loading">Loading uploaded form…</div>
              }
            >
              {Array.from({ length: numPages }, (_, i) => i + 1).map((n) => (
                <div
                  key={n}
                  className="review-pdf-page"
                  ref={(el) => {
                    pageRefs.current[n] = el;
                  }}
                >
                  <Page
                    pageNumber={n}
                    width={PDF_PAGE_WIDTH}
                    renderTextLayer={false}
                    renderAnnotationLayer={false}
                    onLoadSuccess={(page) => onPageLoadSuccess(page, n)}
                  />
                  <div className="review-pdf-overlay-layer">
                    {renderOverlaysForPage(n)}
                  </div>
                </div>
              ))}
            </Document>
          )}
        </div>

        {/* ── Right: extracted field list ──────────────────────────── */}
        <div className="review-split__fields">
          <ol className="review-field-list">
            {job.fields
              .filter((f) => f.required || (f.final_value ?? "").length > 0)
              .map((f) => {
                const current = effectiveValue(f);
                const isActive = activeKey === f.logical_key;
                const hasPolygons =
                  (polygonsByKey[f.logical_key]?.length ?? 0) > 0;
                return (
                  <li
                    id={`field-row-${f.logical_key}`}
                    key={f.logical_key}
                    className={
                      "review-field" +
                      (isActive ? " review-field--active" : "") +
                      (hasPolygons ? " review-field--clickable" : "")
                    }
                    onMouseEnter={() => setHoverKey(f.logical_key)}
                    onMouseLeave={() =>
                      setHoverKey((k) => (k === f.logical_key ? null : k))
                    }
                  >
                    <button
                      type="button"
                      className="review-field__header"
                      onClick={() => focusField(f.logical_key)}
                      disabled={!hasPolygons}
                      title={
                        hasPolygons
                          ? "Click to see this on the form"
                          : "No location available"
                      }
                    >
                      <span className="review-field__badge" aria-hidden="true">
                        {COLOR_BADGE[f.confidence] ?? "⚪"}
                      </span>
                      <span className="review-field__name">
                        {f.logical_key.replace(/_/g, " ")}
                        {f.required ? (
                          <span className="review-field__required">*</span>
                        ) : null}
                      </span>
                      {hasPolygons ? (
                        <span
                          className="review-field__locator"
                          aria-hidden="true"
                        >
                          📍
                        </span>
                      ) : null}
                    </button>
                    <input
                      type="text"
                      className="review-field__input"
                      value={current}
                      onChange={(e) =>
                        setEditedValues((prev) => ({
                          ...prev,
                          [f.logical_key]: e.target.value,
                        }))
                      }
                      onFocus={() => setActiveKey(f.logical_key)}
                    />
                    <p className="review-field__message">{f.message}</p>
                  </li>
                );
              })}
          </ol>

          <div className="review-actions">
            <button
              type="button"
              className="review-submit"
              disabled={!allRequiredOk || submitting}
              onClick={onSubmit}
            >
              {submitting ? "Submitting…" : "Submit form"}
            </button>
            {!allRequiredOk ? (
              <span className="review-actions__hint">
                Fill in all required (*) fields before submitting.
              </span>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
