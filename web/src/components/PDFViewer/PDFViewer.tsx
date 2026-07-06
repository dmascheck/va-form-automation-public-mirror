import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import type { VeteranProfile } from "@/types";
import { FIELD_MAP, buildLogicalFieldValues } from "./fieldMap";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";
import "./PDFViewer.css";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

const PDF_URL = "/VA_Form_21-0966_blank.pdf";

/** PDF page-width bounds (px). Below MIN the form becomes unreadable; above
 *  MAX the PDF dominates the viewport with no real density gain. */
const PDF_MIN_WIDTH = 480;
const PDF_MAX_WIDTH = 1100;
/** Horizontal margin (px) inside the scrollable body — leaves room for the
 *  scrollbar + a small visual breathing margin around the page shadow. */
const PDF_BODY_HORIZONTAL_MARGIN = 32;

interface PDFViewerProps {
  veteran: VeteranProfile;
  formData: Record<string, unknown>;
  /**
   * When false, the PDF renders with NO profile-derived fields filled in.
   * Only formData (from Sarah's tool calls) flows through. The veteran must
   * tell Sarah "yes, fill in my profile" before this flips to true.
   * Defaults to false (blank PDF on initial load).
   */
  enableProfileFill?: boolean;
}

/**
 * Renders the actual VA Form 21-0966 PDF inside the browser with real form
 * fields via react-pdf's annotation layer.  Fields are filled programmatically
 * when veteran profile data or chat formData changes, with a green glow
 * animation on each newly filled field.
 */
export function PDFViewer({
  veteran,
  formData,
  enableProfileFill = false,
}: PDFViewerProps) {
  const [numPages, setNumPages] = useState<number>(0);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pageWidth, setPageWidth] = useState<number>(PDF_MIN_WIDTH);
  const containerRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const prevValuesRef = useRef<Record<string, string>>({});

  // Observe the scrollable body's width so the PDF Page can re-render at the
  // right pixel size whenever the user resizes the window or the chat column
  // changes width.
  useEffect(() => {
    const body = bodyRef.current;
    if (!body) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const available = entry.contentRect.width - PDF_BODY_HORIZONTAL_MARGIN;
        const clamped = Math.max(
          PDF_MIN_WIDTH,
          Math.min(PDF_MAX_WIDTH, available),
        );
        setPageWidth((prev) =>
          // Skip micro-updates (< 1px) to avoid render thrash
          Math.abs(prev - clamped) > 0.5 ? clamped : prev,
        );
      }
    });
    ro.observe(body);
    return () => ro.disconnect();
  }, []);

  // Build the flat logical key → value map
  const fieldValues = useMemo(
    () => buildLogicalFieldValues(veteran, formData, enableProfileFill),
    [veteran, formData, enableProfileFill],
  );

  // Count filled fields for progress
  const totalMappedKeys = Object.keys(FIELD_MAP).length;
  const filledCount = Object.keys(FIELD_MAP).filter(
    (k) => fieldValues[k] && fieldValues[k].trim() !== "",
  ).length;
  const progressPct = Math.round((filledCount / totalMappedKeys) * 100);

  function onDocumentLoadSuccess({ numPages: n }: { numPages: number }): void {
    setNumPages(n);
    setLoadError(null);
  }

  function onDocumentLoadError(error: Error): void {
    setLoadError(error.message ?? "Failed to load PDF");
  }

  /**
   * After react-pdf renders the annotation layer, find <input> elements by
   * their data-annotation-id or name attribute and set their values.
   *
   * pdf.js assigns each widget annotation an `id` like
   *   `pdfjs_internal_id_<N>R`
   * and a `name` attribute matching the field's /T name from the PDF.
   *
   * We search by `name` attribute which pdf.js populates from the AcroForm
   * field's fully-qualified name.
   */
  const fillFields = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;

    const prev = prevValuesRef.current;
    const changedKeys = new Set<string>();

    for (const [logicalKey, mapping] of Object.entries(FIELD_MAP)) {
      const rawValue = fieldValues[logicalKey] ?? "";
      if (!rawValue) continue;

      const values = mapping.transform(rawValue);

      for (let i = 0; i < mapping.pdfFieldNames.length; i++) {
        const pdfName = mapping.pdfFieldNames[i];
        if (!pdfName) continue;
        const value = values[i] ?? "";
        if (!value) continue;

        // pdf.js creates inputs with name="<full field name>"
        const inputs = container.querySelectorAll<
          HTMLInputElement | HTMLSelectElement
        >(`[name="${CSS.escape(pdfName)}"]`);

        for (const input of inputs) {
          const isCheckbox =
            input instanceof HTMLInputElement && input.type === "checkbox";

          if (isCheckbox) {
            const shouldCheck = value === "Yes" || value === "true";
            if (input.checked !== shouldCheck) {
              input.checked = shouldCheck;
              input.dispatchEvent(new Event("change", { bubbles: true }));
            }
          } else {
            if (input.value !== value) {
              // Use native setter to ensure React/pdf.js picks up the change
              const nativeInputValueSetter = Object.getOwnPropertyDescriptor(
                HTMLInputElement.prototype,
                "value",
              )?.set;
              if (nativeInputValueSetter) {
                nativeInputValueSetter.call(input, value);
              } else {
                input.value = value;
              }
              input.dispatchEvent(new Event("input", { bubbles: true }));
              input.dispatchEvent(new Event("change", { bubbles: true }));
            }
          }

          // Track changed fields for glow animation
          const prevFieldVal = prev[pdfName];
          if (prevFieldVal !== value) {
            changedKeys.add(pdfName);
          }

          // Mark filled
          input.classList.add("pdf-field-filled");
        }
      }
    }

    // Apply glow animation to changed fields
    for (const pdfName of changedKeys) {
      const inputs = container.querySelectorAll<HTMLElement>(
        `[name="${CSS.escape(pdfName)}"]`,
      );
      for (const el of inputs) {
        el.classList.remove("pdf-field-glow");
        // Force reflow so re-adding the class triggers the animation
        void el.offsetWidth;
        el.classList.add("pdf-field-glow");
      }
    }

    // Update previous values reference
    const newPrev: Record<string, string> = {};
    for (const [logicalKey, mapping] of Object.entries(FIELD_MAP)) {
      const rawValue = fieldValues[logicalKey] ?? "";
      if (!rawValue) continue;
      const values = mapping.transform(rawValue);
      for (let i = 0; i < mapping.pdfFieldNames.length; i++) {
        const pdfFieldName = mapping.pdfFieldNames[i];
        if (!pdfFieldName) continue;
        newPrev[pdfFieldName] = values[i] ?? "";
      }
    }
    prevValuesRef.current = newPrev;
  }, [fieldValues]);

  // Re-fill whenever fieldValues change, with a short delay for annotation
  // layer to render
  useEffect(() => {
    const timer = setTimeout(fillFields, 300);
    return () => clearTimeout(timer);
  }, [fillFields, numPages]);

  // Also observe DOM mutations for when annotation layer loads asynchronously.
  // We debounce + filter out the field-glow class mutations that fillFields
  // itself causes, otherwise we get an infinite re-fill loop that fights the
  // user's scroll position and burns CPU.
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let timer: number | undefined;
    const observer = new MutationObserver((mutations) => {
      // Ignore mutations caused by fillFields itself: class toggles on
      // <input> / <select> elements (pdf-field-filled, pdf-field-glow).
      // Only react when react-pdf adds new annotation children.
      const hasStructuralChange = mutations.some(
        (m) =>
          m.type === "childList" &&
          (m.addedNodes.length > 0 || m.removedNodes.length > 0),
      );
      if (!hasStructuralChange) return;

      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
      timer = window.setTimeout(() => {
        fillFields();
      }, 150);
    });

    observer.observe(container, {
      childList: true,
      subtree: true,
      // Explicitly do NOT observe attribute changes — that's what
      // fillFields itself triggers via classList.add().
      attributes: false,
    });

    return () => {
      observer.disconnect();
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [fillFields]);

  return (
    <div className="pdf-viewer" ref={containerRef}>
      <div className="pdf-viewer__header">
        <div>
          <div className="pdf-viewer__form-id">VA Form 21-0966</div>
          <div className="pdf-viewer__title">Intent to File a Claim</div>
        </div>
        <div className="pdf-viewer__progress">
          {filledCount}/{totalMappedKeys} fields ({progressPct}%)
        </div>
      </div>

      {loadError ? (
        <div className="pdf-viewer__error">
          <div className="pdf-viewer__error-title">Unable to load PDF form</div>
          <div className="pdf-viewer__error-detail">{loadError}</div>
        </div>
      ) : (
        <div className="pdf-viewer__body" ref={bodyRef}>
          <Document
            file={PDF_URL}
            onLoadSuccess={onDocumentLoadSuccess}
            onLoadError={onDocumentLoadError}
            loading={
              <div className="pdf-viewer__loading">Loading VA form…</div>
            }
          >
            {Array.from({ length: numPages }, (_, i) => (
              <div key={`page-${i + 1}`} className="pdf-viewer__page-wrapper">
                <Page
                  pageNumber={i + 1}
                  renderForms={true}
                  renderTextLayer={false}
                  width={pageWidth}
                />
              </div>
            ))}
          </Document>
        </div>
      )}
    </div>
  );
}
