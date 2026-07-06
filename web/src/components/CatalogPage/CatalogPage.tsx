import { useEffect, useState } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import { getForms } from "@/services/api";
import type { FormCatalogEntry } from "@/types";
import type { SharedLayoutContext } from "../SharedLayout/SharedLayout";
import { logger } from "@/utils/logger";
import "./CatalogPage.css";

/**
 * Hardcoded preview of forms that will be added to the catalog. Rendered as
 * disabled cards in the "Coming Soon" section to (a) fill the layout when only
 * one form is live and (b) make the extensibility story visible without the
 * veteran needing to ask.
 *
 * When a form here becomes available in the backend catalog, drop it from this
 * array and add the form_config.json under backend/forms/{form_id}/.
 */
const COMING_SOON_FORMS: Array<{
  form_id: string;
  short_title: string;
  pages: number;
  estimated_completion_minutes: number;
}> = [
  {
    form_id: "21-526EZ",
    short_title: "Disability Compensation",
    pages: 8,
    estimated_completion_minutes: 25,
  },
  {
    form_id: "21-22",
    short_title: "Appointment of VSO",
    pages: 2,
    estimated_completion_minutes: 5,
  },
  {
    form_id: "21-4138",
    short_title: "Statement in Support of Claim",
    pages: 1,
    estimated_completion_minutes: 5,
  },
  {
    form_id: "10-10EZ",
    short_title: "Health Benefits Enrollment",
    pages: 6,
    estimated_completion_minutes: 20,
  },
];

/**
 * Form catalog page. Lists available VA forms as text-forward cards alongside
 * an informational "About this form" sidebar (NOT a chat — Sarah only lives
 * on the form-filling page itself, where she can actually help). Disabled
 * "Coming Soon" cards beneath show the roadmap so the page never looks empty
 * when only one form is live.
 */
export function CatalogPage() {
  const { veteran } = useOutletContext<SharedLayoutContext>();
  const navigate = useNavigate();
  const [forms, setForms] = useState<FormCatalogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    logger.info("CatalogPage: fetching /api/forms");
    getForms()
      .then((data) => {
        if (cancelled) return;
        logger.info("CatalogPage: received forms", { count: data.length });
        setForms(data);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : "Failed to load forms";
        logger.error("CatalogPage: load failed", { error: msg });
        setError(msg);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function handleSelectForm(formId: string) {
    logger.info("CatalogPage: navigating to form", { formId });
    navigate(`/form/${formId}`);
  }

  const firstName = veteran.veteran_info.first_name;
  // Pick the first active form to feature in the "About this form" panel.
  // When there's more than one, this could become hover-driven; for now,
  // showing the only available form gives the veteran context.
  const featuredForm = forms[0];

  return (
    <div className="catalog-page">
      <div className="catalog-page__header">
        <h1 className="catalog-page__title">Select a Form</h1>
        <p className="catalog-page__subtitle">
          {firstName}, choose the VA form you'd like to file.
        </p>
      </div>

      <div className="catalog-page__body">
        <div className="catalog-page__forms">
          <div className="catalog-page__section-label">Available now</div>

          {loading && (
            <div className="catalog-page__loading">Loading forms…</div>
          )}
          {error && (
            <div className="catalog-page__error">
              <strong>Couldn't load form catalog.</strong>
              <div>{error}</div>
            </div>
          )}
          {!loading && !error && forms.length === 0 && (
            <div className="catalog-page__empty">
              No forms available right now.
            </div>
          )}
          {forms.map((form) => (
            <button
              key={form.form_id}
              className="form-card"
              type="button"
              onClick={() => handleSelectForm(form.form_id)}
            >
              <div className="form-card__id">VA Form {form.form_id}</div>
              <div className="form-card__title">{form.short_title}</div>
              <div className="form-card__long-title">{form.title}</div>
              <div className="form-card__meta">
                <span className="form-card__chip">
                  {form.pages} {form.pages === 1 ? "page" : "pages"}
                </span>
                <span className="form-card__chip">
                  ~{form.estimated_completion_minutes} min
                </span>
                <span className="form-card__chip">
                  Rev. {form.revision_date}
                </span>
              </div>
              <div className="form-card__cta">Start with Sarah →</div>
            </button>
          ))}

          <div className="catalog-page__section-label catalog-page__section-label--muted">
            Coming soon
          </div>
          <div className="catalog-page__coming-soon-grid">
            {COMING_SOON_FORMS.map((form) => (
              <div
                key={form.form_id}
                className="form-card form-card--disabled"
                aria-disabled="true"
              >
                <div className="form-card__id">VA Form {form.form_id}</div>
                <div className="form-card__title">{form.short_title}</div>
                <div className="form-card__meta">
                  <span className="form-card__chip">
                    {form.pages} {form.pages === 1 ? "page" : "pages"}
                  </span>
                  <span className="form-card__chip">
                    ~{form.estimated_completion_minutes} min
                  </span>
                </div>
                <div className="form-card__cta form-card__cta--muted">
                  Coming soon
                </div>
              </div>
            ))}
          </div>
        </div>

        <aside className="catalog-page__about">
          {featuredForm ? (
            <>
              <div className="catalog-page__about-header">
                <div className="catalog-page__about-label">
                  About this form
                </div>
                <div className="catalog-page__about-form-id">
                  VA Form {featuredForm.form_id}
                </div>
              </div>
              <div className="catalog-page__about-body">
                <p>
                  <strong>{featuredForm.short_title}</strong> tells the VA you
                  intend to file a claim. Filing it locks in today's date as
                  your effective date — so any benefits awarded later are
                  back-dated to now.
                </p>
                <div className="catalog-page__about-facts">
                  <div className="catalog-page__about-fact">
                    <div className="catalog-page__about-fact-label">
                      Best for
                    </div>
                    <div className="catalog-page__about-fact-value">
                      Anyone preparing to file a disability, pension, or
                      survivor benefits claim
                    </div>
                  </div>
                  <div className="catalog-page__about-fact">
                    <div className="catalog-page__about-fact-label">
                      Time to file
                    </div>
                    <div className="catalog-page__about-fact-value">
                      About {featuredForm.estimated_completion_minutes} minutes
                      with Sarah's help
                    </div>
                  </div>
                  <div className="catalog-page__about-fact">
                    <div className="catalog-page__about-fact-label">
                      What's next
                    </div>
                    <div className="catalog-page__about-fact-value">
                      After filing, you have up to 12 months to submit your
                      full claim
                    </div>
                  </div>
                </div>
              </div>
            </>
          ) : (
            <div className="catalog-page__about-empty">
              Select a form to see details here.
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
