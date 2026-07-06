/**
 * Phase 3 UploadPage — drop zone + 4-step pipeline checklist.
 *
 * Flow:
 *   1. Veteran drops/browses a PDF/JPG/PNG of their hand-filled form
 *   2. File-type + size guards (Q7 locked: PDF/JPG/PNG, <=15 MB, <=4 pages)
 *   3. POST /api/upload/start → returns {job_id}
 *   4. Poll /api/upload/{job_id} every 1.5s, rendering the 4-step
 *      checklist (uploading → reading_form → verifying_ai →
 *      cross_referencing)
 *   5. On status=review_ready → navigate to /upload/review/{job_id}
 *   6. On status=rejected (identity mismatch) → inline error with reason
 *   7. On status=failed → inline error
 */
import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, DragEvent } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import { pollUploadJob, startUpload } from "@/services/api";
import type { SharedLayoutContext } from "../SharedLayout/SharedLayout";
import { logger } from "@/utils/logger";
import "./UploadPage.css";

type Step = "uploading" | "reading_form" | "verifying_ai" | "cross_referencing";

const STEPS: Array<{ id: Step; label: string; sublabel: string }> = [
  {
    id: "uploading",
    label: "Uploading your form",
    sublabel: "Storing securely in your VA workspace",
  },
  {
    id: "reading_form",
    label: "Reading the form",
    sublabel: "AI OCR + layout analysis",
  },
  {
    id: "verifying_ai",
    label: "Verifying with AI",
    sublabel: "Multi-model cross-validation + grounding",
  },
  {
    id: "cross_referencing",
    label: "Cross-referencing your VA profile",
    sublabel: "Catching typos, checking required fields",
  },
];

const ALLOWED_MIME = new Set(["application/pdf", "image/jpeg", "image/png"]);
const MAX_BYTES = 15 * 1024 * 1024; // 15 MB

type UiState =
  | { kind: "idle" }
  | { kind: "selected"; file: File }
  | {
      kind: "processing";
      file: File;
      jobId: string;
      step: Step;
      status: string;
    }
  | { kind: "error"; message: string }
  | { kind: "rejected"; reason: string; jobId: string };

export function UploadPage() {
  const { veteran } = useOutletContext<SharedLayoutContext>();
  const navigate = useNavigate();
  const [ui, setUi] = useState<UiState>({ kind: "idle" });
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const pollTimer = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (pollTimer.current !== null) window.clearTimeout(pollTimer.current);
    };
  }, []);

  function pickFile(file: File): void {
    if (
      file.type === "image/heic" ||
      file.name.toLowerCase().endsWith(".heic")
    ) {
      setUi({
        kind: "error",
        message:
          "HEIC files (iPhone default) are not supported. Please convert to JPG first using your iPhone's Files app: Share → Save to Files → choose JPG.",
      });
      return;
    }
    if (!ALLOWED_MIME.has(file.type)) {
      setUi({
        kind: "error",
        message: `Unsupported file type "${file.type || "unknown"}". Please upload a PDF, JPG, or PNG.`,
      });
      return;
    }
    if (file.size > MAX_BYTES) {
      setUi({
        kind: "error",
        message: `File too large (${(file.size / 1024 / 1024).toFixed(1)} MB). Maximum is 15 MB.`,
      });
      return;
    }
    if (file.size === 0) {
      setUi({ kind: "error", message: "File is empty." });
      return;
    }
    logger.info(
      `UploadPage: file selected name=${file.name} size=${file.size} type=${file.type}`,
    );
    setUi({ kind: "selected", file });
  }

  function onFileChange(e: ChangeEvent<HTMLInputElement>): void {
    const f = e.target.files?.[0];
    if (f) pickFile(f);
  }

  function onDragOver(e: DragEvent<HTMLDivElement>): void {
    e.preventDefault();
    setIsDragging(true);
  }

  function onDragLeave(e: DragEvent<HTMLDivElement>): void {
    e.preventDefault();
    setIsDragging(false);
  }

  function onDrop(e: DragEvent<HTMLDivElement>): void {
    e.preventDefault();
    setIsDragging(false);
    const f = e.dataTransfer.files?.[0];
    if (f) pickFile(f);
  }

  async function startProcessing(): Promise<void> {
    if (ui.kind !== "selected") return;
    const file = ui.file;
    setUi({
      kind: "processing",
      file,
      jobId: "",
      step: "uploading",
      status: "running",
    });
    logger.info(`UploadPage: POST /api/upload/start for ${file.name}`);
    try {
      const { job_id } = await startUpload(file, veteran.username);
      logger.info(`UploadPage: job started job_id=${job_id}`);
      setUi({
        kind: "processing",
        file,
        jobId: job_id,
        step: "reading_form",
        status: "running",
      });
      pollNow(job_id, file);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      logger.error(`UploadPage: startUpload failed: ${message}`);
      setUi({ kind: "error", message: `Upload failed to start: ${message}` });
    }
  }

  function pollNow(jobId: string, file: File): void {
    pollUploadJob(jobId)
      .then((job) => {
        logger.info(
          `UploadPage: poll step=${job.step} status=${job.status} fields=${job.fields.length}`,
        );
        if (job.status === "review_ready") {
          navigate(`/upload/review/${encodeURIComponent(jobId)}`);
          return;
        }
        if (job.status === "rejected" || job.status === "unmatched") {
          setUi({
            kind: "rejected",
            jobId,
            reason: job.error ?? "Could not process this form",
          });
          return;
        }
        if (job.status === "failed") {
          setUi({
            kind: "error",
            message: `Processing failed: ${job.error ?? "unknown error"}`,
          });
          return;
        }
        // Still running — update step and schedule next poll
        setUi({
          kind: "processing",
          file,
          jobId,
          step: job.step,
          status: job.status,
        });
        pollTimer.current = window.setTimeout(() => pollNow(jobId, file), 1500);
      })
      .catch((err) => {
        const message = err instanceof Error ? err.message : String(err);
        logger.error(`UploadPage: pollUploadJob failed: ${message}`);
        setUi({ kind: "error", message: `Status poll failed: ${message}` });
      });
  }

  function reset(): void {
    if (pollTimer.current !== null) window.clearTimeout(pollTimer.current);
    pollTimer.current = null;
    setUi({ kind: "idle" });
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  const currentStepIndex =
    ui.kind === "processing" ? STEPS.findIndex((s) => s.id === ui.step) : -1;

  return (
    <div className="upload-page">
      <header className="upload-page__header">
        <button
          type="button"
          className="upload-page__back"
          onClick={() => navigate("/welcome")}
        >
          ← Back
        </button>
        <h1>Upload an Existing Form</h1>
        <p className="upload-page__subtitle">
          Drop a PDF or photo of a form you've already filled out. Our AI will
          extract the fields, cross-check against your VA profile, and let you
          review every value before submitting.
        </p>
      </header>

      {ui.kind === "idle" || ui.kind === "selected" || ui.kind === "error" ? (
        <div
          className={`upload-dropzone ${isDragging ? "upload-dropzone--dragging" : ""}`}
          onDragOver={onDragOver}
          onDragLeave={onDragLeave}
          onDrop={onDrop}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept="application/pdf,image/jpeg,image/png"
            onChange={onFileChange}
            className="upload-dropzone__input"
          />
          <div className="upload-dropzone__icon" aria-hidden="true">
            📄
          </div>
          {ui.kind === "selected" ? (
            <>
              <p className="upload-dropzone__filename">{ui.file.name}</p>
              <p className="upload-dropzone__filesize">
                {(ui.file.size / 1024).toFixed(0)} KB · {ui.file.type}
              </p>
              <div className="upload-dropzone__actions">
                <button
                  type="button"
                  className="upload-dropzone__primary"
                  onClick={startProcessing}
                >
                  Start processing
                </button>
                <button
                  type="button"
                  className="upload-dropzone__secondary"
                  onClick={() => fileInputRef.current?.click()}
                >
                  Choose a different file
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="upload-dropzone__primary-text">
                Drop your form here
              </p>
              <p className="upload-dropzone__or">or</p>
              <button
                type="button"
                className="upload-dropzone__primary"
                onClick={() => fileInputRef.current?.click()}
              >
                Browse files
              </button>
              <p className="upload-dropzone__hint">
                PDF, JPG, or PNG · up to 15 MB · up to 4 pages
              </p>
            </>
          )}
          {ui.kind === "error" ? (
            <p role="alert" className="upload-dropzone__error">
              {ui.message}
            </p>
          ) : null}
        </div>
      ) : null}

      {ui.kind === "processing" ? (
        <div className="upload-checklist">
          <p className="upload-checklist__label">
            Processing <strong>{ui.file.name}</strong>
          </p>
          <ol className="upload-checklist__steps">
            {STEPS.map((step, idx) => {
              const state =
                idx < currentStepIndex
                  ? "done"
                  : idx === currentStepIndex
                    ? "active"
                    : "pending";
              return (
                <li
                  key={step.id}
                  className={`upload-step upload-step--${state}`}
                >
                  <span className="upload-step__icon" aria-hidden="true">
                    {state === "done" ? "✓" : state === "active" ? "⟳" : "○"}
                  </span>
                  <div className="upload-step__text">
                    <span className="upload-step__label">{step.label}</span>
                    <span className="upload-step__sublabel">
                      {step.sublabel}
                    </span>
                  </div>
                </li>
              );
            })}
          </ol>
          <p className="upload-checklist__hint">
            This usually takes 10–20 seconds. Don't close this tab.
          </p>
        </div>
      ) : null}

      {ui.kind === "rejected" ? (
        <div className="upload-rejected" role="alert">
          <h2>We couldn't match this form to a veteran</h2>
          <p>{ui.reason}</p>
          <p className="upload-rejected__hint">
            Please verify the name and date of birth on the form are legible.
            The veteran must have an existing profile in the system.
          </p>
          <button
            type="button"
            className="upload-dropzone__primary"
            onClick={reset}
          >
            Try another file
          </button>
        </div>
      ) : null}
    </div>
  );
}
