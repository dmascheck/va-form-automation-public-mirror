import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { ConfirmationPanel } from "@/components/ConfirmationPanel/ConfirmationPanel";
import type { ConfirmationData } from "@/types";

interface LocationState {
  confirmation?: ConfirmationData;
}

/**
 * Route wrapper for ConfirmationPanel. Reads confirmation data from
 * react-router location state (set by FormPage on generate_pdf). If a user
 * lands here directly (no state), bounce them back to /welcome.
 */
export function ConfirmationPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const state = location.state as LocationState | null;

  if (!state?.confirmation) {
    return <Navigate to="/welcome" replace />;
  }

  return (
    // Page-level scroll container — confirmation receipt is a tall page
    // (banner + two cards + routing footer) and should scroll if the viewport
    // can't hold it all. flex:1 fills the SharedLayout content area; overflow
    // re-enables scrolling that the FormPage explicitly disabled.
    <div
      style={{
        flex: 1,
        overflowY: "auto",
        display: "flex",
        flexDirection: "column",
      }}
    >
      <ConfirmationPanel
        data={state.confirmation}
        onStartNew={() => navigate("/welcome")}
      />
    </div>
  );
}
