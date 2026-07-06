import { Outlet, useNavigate } from "react-router-dom";
import type { VeteranProfile } from "@/types";
import "./SharedLayout.css";

export interface SharedLayoutContext {
  veteran: VeteranProfile;
}

interface SharedLayoutProps {
  veteran: VeteranProfile;
  onLogout: () => void;
}

/**
 * Persistent app chrome (VA header + sign-out) wrapping all authenticated
 * routes. Page content renders inside <Outlet/>. The veteran profile is
 * passed via outlet context so pages can call:
 *
 *   const { veteran } = useOutletContext<SharedLayoutContext>();
 */
export function SharedLayout({ veteran, onLogout }: SharedLayoutProps) {
  const navigate = useNavigate();
  const vetName = `${veteran.veteran_info.first_name} ${veteran.veteran_info.last_name}`;

  function handleLogout() {
    onLogout();
    navigate("/login", { replace: true });
  }

  return (
    <div className="shared-layout">
      <header className="va-header">
        <button
          className="va-header__brand"
          onClick={() => navigate("/welcome")}
          type="button"
          aria-label="Return to welcome page"
        >
          <span className="va-header__logo">VA</span>
          <span className="va-header__divider" />
          <span className="va-header__title">Form Assistant</span>
        </button>
        <div className="va-header__user">
          <span>{vetName}</span>
          <button
            className="va-header__admin"
            onClick={() => navigate("/admin/data")}
            title="Demo Data Admin (requires function key)"
            type="button"
          >
            Admin
          </button>
          <button className="va-header__logout" onClick={handleLogout}>
            Sign Out
          </button>
        </div>
      </header>

      <main className="shared-layout__content">
        <Outlet context={{ veteran } satisfies SharedLayoutContext} />
      </main>
    </div>
  );
}
