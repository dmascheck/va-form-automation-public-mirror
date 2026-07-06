# Demo Mode, Mocks, Fallbacks, and Cleanup

**Purpose:** Define standard patterns for demo vs production behavior, mock data usage, backend fallbacks, and cleanup of demo-generated data for any project based on this template.

This is based on lessons learned from the VA Video Connect project but written to apply to *any* app.

---

## 1. Modes and Intent

Each project should explicitly decide its modes:

- `APP_MODE` (or equivalent) should be one of:
  - `demo` – for scripted demos, pre-seeded data, or guided flows.
  - `prod` – for real users/real data.
  - `test` – for automated tests.

> **Rule:** Do not infer mode purely from URL hacks or environment; use a single mode source of truth and document it in `PROJECT_CONTEXT.md`.

### Recommended pattern

- Backend and frontend both read from a shared mode variable (e.g. `APP_MODE`).
- A small mode helper (per app) provides:
  - `isDemoMode()`
  - `isProdMode()`
  - `isTestMode()`

Mode-aware behavior (mock usage, demo flows, relaxed validation) must pass through these helpers, not ad-hoc conditionals scattered everywhere.

---

## 2. Mock Data and Mock Mode

Mock data is often useful during early development and demos, but it must be **visible and controllable**.

### Core rules

- All mock/live decisions are centralized in a single module per app (e.g. `config/mockMode.*`).
- That module must:
  - Provide a single `isMockMode()` decision.
  - Export flags or helpers for each mockable subsystem (e.g. `useMockStorage`, `useMockPayments`).
  - Log clearly at startup which services are mock vs live when in demo or dev mode.

> **Rule:** You should never need to grep the entire codebase to know if a feature is using mocks; the mock config module is the source of truth.

### Mock mode audit

For any project that uses mocks beyond trivial stubs, create:

- `MOCK_MODE_AUDIT.md` with, at minimum:
  - List of all services/features that can run in mock mode.
  - For each: which files are involved and how to flip to real mode.
  - Current status for each environment (dev/test/prod).

This file ensures you can transition from a mock-heavy demo toward real backends without surprises.

---

## 3. Demo Flows and Demo-to-Production Plan

If the project supports demos or scripted scenarios (sample users, pre-filled data, etc.), it must define how those demos eventually become production-ready flows.

### Required doc when demos exist

- `DEMO_TO_PRODUCTION_PLAN.md` (per project), which should:
  - Describe each demo scenario.
  - Identify any dependencies on mock data or shortcuts.
  - List exact steps required to make the same journey production-safe.
  - Call out data migration work (e.g. from in-memory lists to durable storage).

The template itself does not ship project-specific demo plans, but **every project that introduces demos must create this file** in its `docs/` folder.

---

## 4. Backend Fallbacks (Resilience)

In many apps, particularly when using cloud services, a temporary backend or resource failure should not completely destroy the demo or test experience.

### Standard fallback pattern

- Define a **primary backend** (e.g. cloud-hosted API, production-like storage) and optionally a **local/mock fallback**.
- Implement a small, well-documented fallback helper per app, e.g.:
  - `fetchWithFallback(primaryUrl, fallbackUrl, options)`.
- When the primary call fails within a bounded time or specific error codes:
  - Log the failure with enough detail for root cause analysis.
  - Switch to fallback behavior for that request or session.
  - Show a visible, clear UI indicator (banner or badge) that the app is using fallback behavior.

> **Rule:** Fallbacks should be explicit and observable, not silent. The user (and you) must always know when the system is in degraded mode.

### Documentation

If fallbacks are implemented, document them in:

- `docs/DEMO_MODE_AND_FALLBACKS.md` (this file, expanded per project), and/or
- A feature-specific doc (e.g. `BACKEND_FALLBACK_SYSTEM.md`) describing:
  - Triggers for fallback.
  - Scope and limitations of fallback data.
  - How to disable fallback for production.

---

## 5. Demo Data and Cleanup

Any demo that writes data to durable stores (databases, storage, queues, logs) must ship with a way to safely clean up that data.

### Core requirements

- For each demo project, add:
  - A cleanup script or tool (e.g. `scripts/cleanup-demo-data.*`).
  - A doc (e.g. `docs/CLEANUP_GUIDE.md`) that explains:
    - What gets deleted (and what does *not*).
    - How to scope cleanup (single session vs all demos).
    - Safety checks to prevent accidental deletion of real data.

- Cleanup must:
  - Target demo-specific identifiers (e.g. clearly named partitions, tags, or container prefixes).
  - Avoid touching production data that shares the same resources.

> **Rule:** If a demo can create or mutate durable data, a clearly documented and tested cleanup path is mandatory before the project is considered "demo ready".

---

## 6. Logging and Observability for Modes and Fallbacks

To support debugging and audits across modes:

- At app startup, log:
  - Current `APP_MODE` and environment (dev/test/prod).
  - Whether mock mode is enabled and for which subsystems.
  - Whether any fallback systems are armed/enabled.

- When fallback is actually engaged for a request:
  - Log the reason (error type, status code, timeout, etc.).
  - Log which backend or data source is now in use.
  - In demo environments, consider logging extra detail to help debugging; in production, keep this scoped and privacy-safe.

This logging ties directly into the backend and frontend debugging protocols in `.github/rules/04-debugging-backend.md` and `05-debugging-frontend.md`.

---

## 7. How to Apply This in a New Project

When you create a new project from this template and you know it will have demos or mocks:

1. Decide your modes (`APP_MODE` values) and document them in `PROJECT_CONTEXT.md`.
2. Create a small mode helper in your code and hook it up to env/config.
3. Create `docs/MOCK_MODE_AUDIT.md` and fill out the initial inventory of mocks.
4. If you build demos:
   - Create `docs/DEMO_TO_PRODUCTION_PLAN.md` for that project.
   - Describe any fallback behavior in this file or a specific fallback doc.
   - Add a cleanup script and `docs/CLEANUP_GUIDE.md` once demo data can be written.

The template doesn’t force you to use demos or mocks, but **if you do**, these artifacts and patterns are required so the app can evolve cleanly from demo to production.
