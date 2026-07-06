import { useState } from "react";
import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
  useNavigate,
} from "react-router-dom";
import type { VeteranProfile } from "@/types";
import { LoginPage } from "@/components/LoginPage/LoginPage";
import { SharedLayout } from "@/components/SharedLayout/SharedLayout";
import { WelcomePage } from "@/components/WelcomePage/WelcomePage";
import { CatalogPage } from "@/components/CatalogPage/CatalogPage";
import { FormPage } from "@/components/FormPage/FormPage";
import { UploadPage } from "@/components/UploadPage/UploadPage";
import { UploadReviewPage } from "@/components/UploadReviewPage/UploadReviewPage";
import { ConfirmationPage } from "@/components/ConfirmationPage/ConfirmationPage";
import { AdminDataPage } from "@/components/AdminDataPage/AdminDataPage";

/**
 * Auth wrapper: LoginPage handles its own onLogin callback, which we use to
 * push the veteran into state and navigate to /welcome.
 */
function LoginRoute({
  onLogin,
}: {
  onLogin: (veteran: VeteranProfile) => void;
}) {
  const navigate = useNavigate();

  function handleLogin(veteran: VeteranProfile) {
    onLogin(veteran);
    navigate("/welcome", { replace: true });
  }

  return <LoginPage onLogin={handleLogin} />;
}

export default function App() {
  const [veteran, setVeteran] = useState<VeteranProfile | null>(null);

  function handleLogout() {
    setVeteran(null);
  }

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginRoute onLogin={setVeteran} />} />

        {/* Authenticated routes inside SharedLayout (VA header + outlet). */}
        {veteran ? (
          <Route
            element={<SharedLayout veteran={veteran} onLogout={handleLogout} />}
          >
            <Route path="/welcome" element={<WelcomePage />} />
            <Route path="/catalog" element={<CatalogPage />} />
            <Route path="/form/:formId" element={<FormPage />} />
            <Route path="/upload" element={<UploadPage />} />
            <Route
              path="/upload/review/:jobId"
              element={<UploadReviewPage />}
            />
            <Route path="/confirmation" element={<ConfirmationPage />} />
            <Route path="/admin/data" element={<AdminDataPage />} />
            <Route path="*" element={<Navigate to="/welcome" replace />} />
          </Route>
        ) : (
          <Route path="*" element={<Navigate to="/login" replace />} />
        )}
      </Routes>
    </BrowserRouter>
  );
}
