import { useState } from "react";
import type { FormEvent } from "react";
import { login } from "@/services/api";
import type { VeteranProfile } from "@/types";
import "./LoginPage.css";

interface LoginPageProps {
  onLogin: (veteran: VeteranProfile) => void;
}

const DEMO_PROFILES = [
  {
    username: "jrichardson",
    password: "VADemo2025!",
    label: "John Richardson — Army, Vietnam Era",
  },
  {
    username: "mflores",
    password: "VADemo2025!",
    label: "Maria Flores — Navy, Gulf War Era",
  },
  {
    username: "jwashington",
    password: "VADemo2025!",
    label: "James Washington — Marines, Post-9/11",
  },
];

export function LoginPage({ onLogin }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);

    try {
      const veteran = await login(username, password);
      onLogin(veteran);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Login failed";
      setError(message);
    } finally {
      setLoading(false);
    }
  }

  async function handleDemoLogin(demoUsername: string, demoPassword: string) {
    setUsername(demoUsername);
    setPassword(demoPassword);
    setError("");
    setLoading(true);

    try {
      const veteran = await login(demoUsername, demoPassword);
      onLogin(veteran);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Login failed";
      setError(message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page">
      <div className="login-card va-card">
        <div className="login-brand">
          <div className="login-brand__seal">🇺🇸</div>
          <div className="login-brand__title">VA Form Assistant</div>
          <div className="login-brand__subtitle">AI-Powered Claims Filing</div>
        </div>

        <div className="va-card__body">
          <form onSubmit={handleSubmit}>
            <div className="login-field">
              <label className="va-label" htmlFor="username">
                Username
              </label>
              <input
                id="username"
                className="va-input"
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                disabled={loading}
              />
            </div>

            <div
              className="login-field"
              style={{ marginTop: "var(--va-space-4)" }}
            >
              <label className="va-label" htmlFor="password">
                Password
              </label>
              <input
                id="password"
                className="va-input"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                disabled={loading}
              />
            </div>

            {error && <div className="login-error">{error}</div>}

            <button
              type="submit"
              className="va-button va-button--primary"
              style={{ width: "100%", marginTop: "var(--va-space-5)" }}
              disabled={loading || !username || !password}
            >
              {loading ? "Signing in…" : "Sign In"}
            </button>
          </form>

          <div className="login-demo-hint">
            <strong>Demo Profiles</strong> — click to auto-fill
            <div className="login-demo-profiles">
              {DEMO_PROFILES.map((p) => (
                <button
                  key={p.username}
                  type="button"
                  onClick={() => handleDemoLogin(p.username, p.password)}
                  disabled={loading}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
