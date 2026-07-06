import { useNavigate, useOutletContext } from "react-router-dom";
import type { SharedLayoutContext } from "../SharedLayout/SharedLayout";
import "./WelcomePage.css";

/**
 * Post-login landing page. Veteran chooses between starting a new form with
 * Sarah's help (→ /catalog) or uploading a completed form for OCR validation
 * (→ /upload).
 */
export function WelcomePage() {
  const { veteran } = useOutletContext<SharedLayoutContext>();
  const navigate = useNavigate();
  const firstName = veteran.veteran_info.first_name;

  return (
    <div className="welcome-page">
      <h1 className="welcome-page__title">Welcome, {firstName}</h1>
      <p className="welcome-page__subtitle">
        How would you like to work with your VA forms today?
      </p>

      <div className="welcome-page__cards">
        <button
          className="welcome-card"
          onClick={() => navigate("/catalog")}
          type="button"
        >
          <div className="welcome-card__icon">💬</div>
          <div className="welcome-card__title">Fill Form with Sarah</div>
          <div className="welcome-card__desc">
            Chat with our AI assistant to fill out a new VA form using your
            profile information.
          </div>
        </button>

        <button
          className="welcome-card"
          onClick={() => navigate("/upload")}
          type="button"
        >
          <div className="welcome-card__icon">📄</div>
          <div className="welcome-card__title">Upload Existing Form</div>
          <div className="welcome-card__desc">
            Upload a photo or scan of a completed form to verify it against your
            profile.
          </div>
        </button>
      </div>
    </div>
  );
}
