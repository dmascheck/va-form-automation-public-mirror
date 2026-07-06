import { useCallback, useEffect, useState } from "react";
import {
  getDataStatus,
  listSubmissions,
  purgeSubmissions,
  reseedReferenceData,
} from "@/services/api";
import type {
  DataStatusResponse,
  PurgeResponse,
  SubmissionRecord,
} from "@/types";
import { logger } from "@/utils/logger";
import "./AdminDataPage.css";

/**
 * Demo data admin page — NOT linked from the main UI. Reachable only by
 * pasting the URL with a function key:
 *
 *   /admin/data?code=FUNCTION_KEY_HERE
 *
 * Shows live counts of demo-generated data (form-submissions Cosmos docs
 * + va-pdfs blobs) and exposes two destructive buttons:
 *
 *   🧹 Purge Demo Data  — wipes form-submissions + va-pdfs
 *   🌱 Reseed Reference — re-runs /api/manage/reseed (veterans, doctors)
 *
 * Both API calls require the function key passed in the URL. If no key is
 * present (or it's wrong), the API returns 401 and we show a hint.
 */

const TTL_24_HOURS = 86400;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatRelative(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  });
}

function formatTtl(seconds: number | null): string {
  if (seconds == null) return "Unknown";
  if (seconds < 0) return "Disabled (records kept forever)";
  if (seconds === TTL_24_HOURS) return "24 hours (recommended)";
  if (seconds % 3600 === 0) return `${seconds / 3600} hours`;
  return `${seconds} seconds`;
}

export function AdminDataPage() {
  // Demo POC: admin endpoints are anonymous. The Function App lives in a
  // private VNet and the SWA is the only consumer, so the function-key
  // gate adds friction without buying meaningful protection for synthetic
  // demo data. If this ever ships beyond the demo, swap back to a
  // signed-in user check (we already have login).

  const [status, setStatus] = useState<DataStatusResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"idle" | "purging" | "reseeding">("idle");
  const [lastResult, setLastResult] = useState<{
    type: "purge" | "reseed";
    ok: boolean;
    message: string;
    detail?: PurgeResponse;
  } | null>(null);
  const [submissions, setSubmissions] = useState<SubmissionRecord[]>([]);
  const [submissionsLoading, setSubmissionsLoading] = useState(false);
  const [submissionsError, setSubmissionsError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      logger.info("AdminDataPage: fetching data status");
      const data = await getDataStatus();
      setStatus(data);
      logger.info("AdminDataPage: status loaded", {
        submissions: data.submission_count,
        blobs: data.blob_count,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to load status";
      logger.error("AdminDataPage: status load failed", { error: msg });
      setLoadError(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchSubmissions = useCallback(async () => {
    setSubmissionsLoading(true);
    setSubmissionsError(null);
    try {
      logger.info("AdminDataPage: fetching submissions list");
      const data = await listSubmissions();
      setSubmissions(data.submissions);
      logger.info("AdminDataPage: submissions loaded", { count: data.count });
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Failed to load submissions";
      logger.error("AdminDataPage: submissions load failed", { error: msg });
      setSubmissionsError(msg);
    } finally {
      setSubmissionsLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
    fetchSubmissions();
  }, [fetchStatus, fetchSubmissions]);

  async function handlePurge() {
    if (!status) return;
    const confirmMsg =
      `Permanently delete:\n` +
      `  • ${status.submission_count} Cosmos document(s)\n` +
      `  • ${status.blob_count} blob file(s) (${formatBytes(status.blob_total_bytes)})\n\n` +
      `This action cannot be undone.\n` +
      `Reference data (veterans, doctors, form catalog) is NOT touched.`;
    if (!window.confirm(confirmMsg)) {
      logger.info("AdminDataPage: purge cancelled by user");
      return;
    }

    setBusy("purging");
    setLastResult(null);
    try {
      logger.info("AdminDataPage: purging demo data");
      const result = await purgeSubmissions();
      logger.info("AdminDataPage: purge complete", {
        cosmos: result.cosmos_deleted,
        blobs: result.blob_deleted,
      });
      const errors = result.cosmos_errors.length + result.blob_errors.length;
      setLastResult({
        type: "purge",
        ok: errors === 0,
        message:
          errors === 0
            ? `✓ Deleted ${result.cosmos_deleted} Cosmos doc(s) and ${result.blob_deleted} blob(s)`
            : `⚠ Partial: ${result.cosmos_deleted} docs + ${result.blob_deleted} blobs deleted, ${errors} error(s)`,
        detail: result,
      });
      await fetchStatus();
      await fetchSubmissions();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Purge failed";
      logger.error("AdminDataPage: purge failed", { error: msg });
      setLastResult({ type: "purge", ok: false, message: `✗ ${msg}` });
    } finally {
      setBusy("idle");
    }
  }

  async function handleReseed() {
    if (
      !window.confirm(
        "Reload veteran profiles, doctors, and appointments from bundled JSON?\n\nThis upserts (overwrites) reference data.",
      )
    ) {
      return;
    }
    setBusy("reseeding");
    setLastResult(null);
    try {
      logger.info("AdminDataPage: reseeding reference data");
      await reseedReferenceData();
      logger.info("AdminDataPage: reseed complete");
      setLastResult({
        type: "reseed",
        ok: true,
        message: "✓ Reference data reseeded",
      });
      await fetchStatus();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Reseed failed";
      logger.error("AdminDataPage: reseed failed", { error: msg });
      setLastResult({ type: "reseed", ok: false, message: `✗ ${msg}` });
    } finally {
      setBusy("idle");
    }
  }

  return (
    <div className="admin-page">
      <header className="admin-page__header">
        <h1 className="admin-page__title">Demo Data Admin</h1>
        <p className="admin-page__subtitle">
          Manage form-submissions and PDF blobs created by demo runs. Reference
          data (veterans, doctors, form catalog) is preserved.
        </p>
      </header>

      {loadError && (
        <div className="admin-page__error">
          <strong>Couldn't load status.</strong>
          <div>{loadError}</div>
          <button
            className="va-button va-button--secondary"
            onClick={fetchStatus}
            type="button"
          >
            Retry
          </button>
        </div>
      )}

      {status && (
        <>
          <section className="admin-card">
            <div className="admin-card__header">
              <span className="admin-card__icon">📊</span>
              <span className="admin-card__title">Current State</span>
              <button
                className="admin-card__refresh"
                onClick={fetchStatus}
                disabled={loading}
                type="button"
                title="Refresh counts"
              >
                {loading ? "↻ Refreshing…" : "↻ Refresh"}
              </button>
            </div>
            <dl className="admin-stats">
              <div className="admin-stat">
                <dt>Cosmos submissions</dt>
                <dd className="admin-stat__count">{status.submission_count}</dd>
                <div className="admin-stat__sub">
                  <code>{status.cosmos_account}</code> /{" "}
                  <code>{status.cosmos_container}</code>
                </div>
              </div>
              <div className="admin-stat">
                <dt>PDF blobs</dt>
                <dd className="admin-stat__count">{status.blob_count}</dd>
                <div className="admin-stat__sub">
                  <code>{status.storage_account}</code> /{" "}
                  <code>{status.blob_container}</code> ·{" "}
                  {formatBytes(status.blob_total_bytes)}
                </div>
              </div>
              <div className="admin-stat">
                <dt>Last submission</dt>
                <dd className="admin-stat__time">
                  {formatRelative(status.last_submitted_at)}
                </dd>
              </div>
              <div className="admin-stat">
                <dt>Cosmos TTL</dt>
                <dd className="admin-stat__ttl">
                  {formatTtl(status.ttl_seconds)}
                </dd>
                <div className="admin-stat__sub">
                  Auto-deletes Cosmos docs after this many seconds. Blobs are
                  not auto-deleted — use Purge below.
                </div>
              </div>
            </dl>
          </section>

          <section className="admin-card admin-card--danger">
            <div className="admin-card__header">
              <span className="admin-card__icon">🧹</span>
              <span className="admin-card__title">Purge Demo Data</span>
            </div>
            <div className="admin-card__body">
              <p>
                Deletes <strong>everything</strong> created by running the demo.
                Does <strong>not</strong> touch login profiles, doctors, or the
                form catalog.
              </p>
              <ul className="admin-list">
                <li>
                  All <code>form-submissions</code> Cosmos docs (
                  {status.submission_count})
                </li>
                <li>
                  All <code>va-pdfs/</code> blob files ({status.blob_count},{" "}
                  {formatBytes(status.blob_total_bytes)})
                </li>
              </ul>
              <button
                className="va-button va-button--danger"
                onClick={handlePurge}
                disabled={
                  busy !== "idle" ||
                  (status.submission_count === 0 && status.blob_count === 0)
                }
                type="button"
              >
                {busy === "purging"
                  ? "Purging…"
                  : `🧹 Purge ${status.submission_count} doc(s) + ${status.blob_count} blob(s)`}
              </button>
            </div>
          </section>

          <section className="admin-card">
            <div className="admin-card__header">
              <span className="admin-card__icon">🌱</span>
              <span className="admin-card__title">Reseed Reference Data</span>
            </div>
            <div className="admin-card__body">
              <p>
                Re-loads veteran profiles, doctors, and appointments from
                bundled JSON. Use this if reference data was accidentally
                changed during testing.
              </p>
              <button
                className="va-button va-button--secondary"
                onClick={handleReseed}
                disabled={busy !== "idle"}
                type="button"
              >
                {busy === "reseeding"
                  ? "Reseeding…"
                  : "🌱 Reseed reference data"}
              </button>
            </div>
          </section>

          <section className="admin-card">
            <div className="admin-card__header">
              <span className="admin-card__icon">🗂️</span>
              <span className="admin-card__title">
                Browse Submissions ({submissions.length})
              </span>
              <button
                className="admin-card__refresh"
                onClick={fetchSubmissions}
                disabled={submissionsLoading}
                type="button"
                title="Refresh list"
              >
                {submissionsLoading ? "↻ Loading…" : "↻ Refresh"}
              </button>
            </div>
            <div className="admin-card__body">
              <p className="admin-submissions__hint">
                Live read from Cosmos via the Function App's Managed Identity
                (Private Endpoint path). Bypasses the public-internet firewall
                that blocks the Azure Portal Data Explorer.
              </p>
              {submissionsError && (
                <div className="admin-page__error">
                  Couldn't load submissions: {submissionsError}
                </div>
              )}
              {!submissionsError &&
                submissions.length === 0 &&
                !submissionsLoading && (
                  <div className="admin-submissions__empty">
                    No submissions yet. Submit a form via the demo flow and
                    it'll show up here.
                  </div>
                )}
              <ul className="admin-submissions">
                {submissions.map((s) => {
                  const isOpen = expandedId === s.id;
                  const source =
                    (s as { source?: string }).source === "upload"
                      ? "📤 Upload"
                      : "💬 Sarah";
                  return (
                    <li key={s.id} className="admin-submission">
                      <button
                        type="button"
                        className="admin-submission__head"
                        onClick={() => setExpandedId(isOpen ? null : s.id)}
                      >
                        <span className="admin-submission__chevron">
                          {isOpen ? "▼" : "▶"}
                        </span>
                        <span className="admin-submission__ref">
                          {s.claim_reference}
                        </span>
                        <span className="admin-submission__source">
                          {source}
                        </span>
                        <span className="admin-submission__when">
                          {formatRelative(s.submitted_at)}
                        </span>
                      </button>
                      {isOpen && (
                        <div className="admin-submission__detail">
                          <div className="admin-submission__detail-label">
                            Full Cosmos document for{" "}
                            <code>form-submissions / {s.id}</code>
                          </div>
                          <pre className="admin-submission__json">
                            {JSON.stringify(s, null, 2)}
                          </pre>
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          </section>

          {lastResult && (
            <div
              className={`admin-toast admin-toast--${lastResult.ok ? "ok" : "fail"}`}
              role="status"
            >
              {lastResult.message}
              {lastResult.detail &&
                (lastResult.detail.cosmos_errors.length > 0 ||
                  lastResult.detail.blob_errors.length > 0) && (
                  <details className="admin-toast__details">
                    <summary>View errors</summary>
                    <pre>
                      {JSON.stringify(
                        {
                          cosmos_errors: lastResult.detail.cosmos_errors,
                          blob_errors: lastResult.detail.blob_errors,
                        },
                        null,
                        2,
                      )}
                    </pre>
                  </details>
                )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
