# Environment Management Guide

**Purpose:** Standardize how every project created from this template manages configuration and secrets across environments (dev/test/prod) and services (frontend, backend, batch jobs, etc.).

This guide is intentionally generic so it can apply to any stack (Node, Python, .NET, etc.).

---

## 1. Core Principles

- **1.1 Per-environment configuration**
  - Each environment (development, test, production) has its own config.
  - Never mix dev and prod credentials in the same file.

- **1.2 Per-service responsibility**
  - Each service (frontend, backend, functions, workers) owns its own env files.
  - No single monolithic `.env` controlling the entire system.

- **1.3 Fail-fast on misconfiguration**
  - If critical config is missing or malformed, the process should exit with a clear error rather than "limp along".

- **1.4 No secrets in git**
  - Only templates and examples (`.env.example`) are committed.
  - Real secrets live in local `.env.*` files or Azure App Settings/Key Vault.

---

## 2. Standard Files and Naming

The template assumes the following pattern at the **project root** and can be replicated per service if needed:

- `.env.example`
  - Checked in.
  - Contains **names** of environment variables and safe example values.
  - No real secrets.

- `.env.dev`
  - Gitignored.
  - Development environment values for local usage.

- `.env.test`
  - Gitignored.
  - Test environment values (CI, integration tests, etc.).

- `.env.prod`
  - Gitignored.
  - Production environment values.

If a specific service needs its own env files (e.g. `backend/.env.dev`, `web/.env.dev`), follow the same naming convention inside that service folder.

> **Rule:** Every project created from this template must decide once, up front, where env files live (root vs per-service) and document that in `PROJECT_CONTEXT.md`.

---

## 3. Required Contents of `.env.example`

`.env.example` must contain **all** required variables needed to run the project, grouped by concern:

- **Azure identity** (for Service Principal or Managed Identity-based auth)
  - `AZURE_CLIENT_ID`
  - `AZURE_TENANT_ID`
  - `AZURE_CLIENT_SECRET`
  - `KEYVAULT_URL`

- **Azure resources (names/URLs, never connection strings)**
  - `STORAGE_ACCOUNT_NAME`
  - `COSMOS_ENDPOINT`
  - `SQL_SERVER_FQDN`
  - `APPLICATIONINSIGHTS_CONNECTION_STRING` (safe to store here if example)

- **Application mode / environment**
  - `APP_ENV` (e.g. `development`, `test`, `production`)
  - `APP_MODE` (e.g. `demo`, `prod`, `test`) when applicable.

- **Service endpoints**
  - `API_BASE_URL`
  - `FRONTEND_BASE_URL`

Each concrete `.env.*` file (`.env.dev`, `.env.test`, `.env.prod`) must contain **all** keys present in `.env.example`, with real values appropriate to the environment.

---

## 4. Environment Selection and Fail-Fast

Every service must resolve its environment explicitly and fail early if required configuration is missing.

High-level pattern (language-agnostic):

1. **Load env file** (for local/dev/test) using your stack's standard approach (e.g. `dotenv`).
2. **Detect environment** from a single canonical variable (`APP_ENV` or existing framework variable like `NODE_ENV`).
3. **Validate required variables** based on environment.
4. **Exit with a clear error** if any critical variable is missing or invalid.

### Example checks (conceptual)

- Backend service on startup:
  - Verify `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_SECRET` **or** Managed Identity is available.
  - Verify `STORAGE_ACCOUNT_NAME` and other resource names.
  - Log a short configuration summary (without secrets).
  - If any required config is missing → **log and exit non‑zero**.

- Frontend service on startup:
  - Verify `VITE_API_URL` (or equivalent) is defined.
  - Verify `APP_MODE` is one of the allowed values if used.
  - If a critical variable is missing → show an immediate console error and fail the build/dev server.

> **Rule:** Do not silently fall back to placeholder/defaults for production-critical config. Either the configuration is valid, or the process should fail loudly.

---

## 5. Local Development vs Azure Environments

- **Local development**
  - Use `.env.dev` loaded via `dotenv` or equivalent.
  - Run against dev-tier Azure resources whenever possible.
  - Secrets come from `.env.dev` or your local Azure developer identity.

- **Test/CI**
  - Use `.env.test` or CI pipeline variables.
  - Values should point to disposable or test resources.

- **Production**
  - `.env.prod` is **never** deployed directly to Azure.
  - Instead, translate values into **Azure App Settings** / Key Vault secrets.
  - Code continues to rely on the same environment variable names; only the source of those values changes.

> **Rule:** The set of environment variables used by the code must be identical across dev/test/prod. Only the *values* and the *source* (local file vs Azure App Settings/Key Vault) change.

---

## 6. Documentation Requirements

For each new project derived from this template:

- Document the chosen environment strategy in `PROJECT_CONTEXT.md`:
  - Where env files live (root vs per-service).
  - Which variables are required in each environment.
  - How production values are provisioned (App Settings, Key Vault, pipeline variables).

- Link to this file (`docs/ENVIRONMENT_MANAGEMENT_GUIDE.md`) from:
  - `.github/rules/01-project-standards.md` (already references env files in project structure).
  - Any project-specific environment walkthrough you create in `docs/`.

This guide is the **baseline**. Project-specific env quirks (e.g., extra environments, complex multi-tenant setups) should be captured in dedicated docs under `docs/` and referenced from `PROJECT_CONTEXT.md`.
