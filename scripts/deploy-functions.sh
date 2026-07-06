#!/usr/bin/env bash
# deploy-functions.sh — Build and deploy the main Azure Function App.
#
# Bundles function_app.py + host.json + requirements.txt along with sibling
# modules (pdf/, agents/, forms/) into a zip, then deploys via AAD-bearer
# /api/zipdeploy (basic auth is denied under MCAPS — see Logs/lessons/2026-06-01.md).
#
# NOTE (2026-06-02): This retrofit adds exhaustive verbose logging per
# verbose-logging.instructions.md. The .python_packages/ bundling fix is a
# SEPARATE next step — see Logs/issues/2026-06-01-func-vaform-dev-broken-404.md.
#
# Usage: bash scripts/deploy-functions.sh [--resource-group RG] [--name FUNC_NAME]

set -euo pipefail

# ── Source logging library ──────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

if [[ ! -f "$SCRIPT_DIR/lib/log.sh" ]]; then
    echo "[FATAL] Logging library missing: $SCRIPT_DIR/lib/log.sh" >&2
    exit 2
fi
# shellcheck source=lib/log.sh
source "$SCRIPT_DIR/lib/log.sh"

# Run from project root so Logs/logging/ resolves correctly.
cd "$PROJECT_ROOT"
log_init "deploy-functions"
log_startup_diagnostics

# ── Defaults (override via flags or env) ────────────────────────────────────
RG="${AZURE_RG:-${AZURE_RESOURCE_GROUP:-rg-va-form-automation-dev}}"
FUNC_NAME="${AZURE_FUNC_NAME:-${FUNCTION_APP:-func-vaform-dev}}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --resource-group|-g) RG="$2"; shift 2 ;;
        --name|-n)           FUNC_NAME="$2"; shift 2 ;;
        *)                   log_error "Unknown flag: $1"; exit 1 ;;
    esac
done

log_info "ARGS: resource_group=$RG function_app=$FUNC_NAME"

FUNC_DIR="$PROJECT_ROOT/backend/functions"
BACKEND_DIR="$PROJECT_ROOT/backend"

# ── Pre-flight: validate required files + record sizes/hashes ───────────────
log_info "=== PRE-FLIGHT: source file inventory ==="
preflight_fail=0
for f in "$FUNC_DIR/function_app.py" "$FUNC_DIR/host.json" "$FUNC_DIR/requirements.txt"; do
    if [[ ! -f "$f" ]]; then
        log_error "Required file missing: $f"
        preflight_fail=1
        continue
    fi
    size=$(wc -c < "$f" | tr -d ' ')
    sha=$(shasum -a 256 "$f" | awk '{print $1}')
    log_info "SOURCE FILE: $f size=${size}B sha256=${sha}"
done
if [[ $preflight_fail -ne 0 ]]; then
    log_critical "Pre-flight failed: required source files missing"
    exit 1
fi

for d in "$BACKEND_DIR/pdf" "$BACKEND_DIR/agents" "$BACKEND_DIR/forms"; do
    if [[ ! -d "$d" ]]; then
        log_error "Required sibling module missing: $d"
        preflight_fail=1
    else
        count=$(find "$d" -type f | wc -l | tr -d ' ')
        log_info "SOURCE DIR: $d files=${count}"
    fi
done
if [[ $preflight_fail -ne 0 ]]; then
    log_critical "Pre-flight failed: required sibling directories missing"
    exit 1
fi

# Warn loudly about the known .python_packages omission so it shows up in logs
# every run until Step 2 fix lands.
if [[ ! -d "$FUNC_DIR/.python_packages" ]]; then
    log_warning "KNOWN-BUG: $FUNC_DIR/.python_packages NOT PRESENT — Run-From-Package will be missing pip deps. See Logs/issues/2026-06-01-func-vaform-dev-broken-404.md"
fi

# ── Stage payload ──────────────────────────────────────────────────────────
STAGING=$(mktemp -d)
trap 'log_info "Cleaning staging dir: $STAGING"; rm -rf "$STAGING"' EXIT

log_info "=== STAGING ==="
log_info "Staging directory: $STAGING"

log_file_op "COPY" "$FUNC_DIR/function_app.py"
cp "$FUNC_DIR/function_app.py" "$STAGING/"
log_file_op "COPY" "$FUNC_DIR/host.json"
cp "$FUNC_DIR/host.json" "$STAGING/"
log_file_op "COPY" "$FUNC_DIR/requirements.txt"
cp "$FUNC_DIR/requirements.txt" "$STAGING/"

# pdf/
mkdir -p "$STAGING/pdf"
cp "$BACKEND_DIR/pdf/va_form_filler_complete.py" "$STAGING/pdf/"
[[ -f "$BACKEND_DIR/pdf/__init__.py" ]] && cp "$BACKEND_DIR/pdf/__init__.py" "$STAGING/pdf/"
log_info "BUNDLED pdf/: $(find "$STAGING/pdf" -type f | wc -l | tr -d ' ') files"

# agents/
mkdir -p "$STAGING/agents"
cp "$BACKEND_DIR/agents/sarah_agent.py" "$STAGING/agents/"
[[ -f "$BACKEND_DIR/agents/__init__.py" ]] && cp "$BACKEND_DIR/agents/__init__.py" "$STAGING/agents/"
[[ ! -f "$STAGING/agents/__init__.py" ]] && touch "$STAGING/agents/__init__.py"
log_info "BUNDLED agents/: $(find "$STAGING/agents" -type f | wc -l | tr -d ' ') files"

# forms/
cp -r "$BACKEND_DIR/forms" "$STAGING/forms"
log_info "BUNDLED forms/: $(find "$STAGING/forms" -type f -name '*.json' | wc -l | tr -d ' ') JSON files"

# seed_data/ — bundled flat next to function_app.py so /api/admin/reseed can find it
if [[ -d "$BACKEND_DIR/seed/seed_data" ]]; then
    mkdir -p "$STAGING/seed_data"
    cp "$BACKEND_DIR/seed/seed_data/"*.json "$STAGING/seed_data/" 2>/dev/null || true
    log_info "BUNDLED seed_data/: $(find "$STAGING/seed_data" -type f -name '*.json' | wc -l | tr -d ' ') JSON files"
else
    log_warning "backend/seed/seed_data/ not found — /api/admin/reseed will return 500"
fi

# .python_packages/ — bundle ONLY if present (Step 2 will populate this)
if [[ -d "$FUNC_DIR/.python_packages" ]]; then
    log_info "BUNDLING .python_packages/ from $FUNC_DIR/.python_packages"
    cp -r "$FUNC_DIR/.python_packages" "$STAGING/.python_packages"
    pkg_count=$(find "$STAGING/.python_packages" -maxdepth 4 -name '*.dist-info' -type d | wc -l | tr -d ' ')
    log_info "BUNDLED .python_packages/: ${pkg_count} dist-info entries"
else
    log_warning "SKIPPING .python_packages/ — not present in $FUNC_DIR (worker WILL fail to import)"
fi

# Full file inventory
log_info "=== STAGING INVENTORY ==="
STAGED_TOTAL=$(find "$STAGING" -type f | wc -l | tr -d ' ')
# Top-level entries only to avoid logging thousands of .python_packages files.
(cd "$STAGING" && find . -maxdepth 2 -mindepth 1 | sort) | while read -r line; do
    log_debug "  STAGED: $line"
done || true
log_info "Total staged files: ${STAGED_TOTAL}"
log_info "Total staged size:  $(du -sk "$STAGING" | awk '{print $1 " KB"}')"

# ── Create zip ──────────────────────────────────────────────────────────────
ZIPFILE="$STAGING/deploy.zip"
log_info "=== ZIP ==="
log_info "Creating $ZIPFILE"
(
    cd "$STAGING"
    zip -r deploy.zip . \
        -x "deploy.zip" \
        -x "*.pyc" \
        -x "__pycache__/*" \
        -x "local.settings.json" \
        >> "$LOG_FILE" 2>&1
)

ZIP_SIZE=$(stat -f%z "$ZIPFILE" 2>/dev/null || stat --printf="%s" "$ZIPFILE" 2>/dev/null)
ZIP_SHA=$(shasum -a 256 "$ZIPFILE" | awk '{print $1}')
ZIP_ENTRIES=$(unzip -l "$ZIPFILE" | tail -1 | awk '{print $2}')
log_info "ZIP CREATED: path=$ZIPFILE size=${ZIP_SIZE}B entries=${ZIP_ENTRIES} sha256=${ZIP_SHA}"

# ── Ensure SCM_DO_BUILD_DURING_DEPLOYMENT=true (informational under R-F-P) ─
log_info "=== APPSETTINGS ==="
log_info "Setting SCM_DO_BUILD_DURING_DEPLOYMENT=true on $FUNC_NAME"
log_cmd az functionapp config appsettings set \
    --name "$FUNC_NAME" \
    --resource-group "$RG" \
    --settings "SCM_DO_BUILD_DURING_DEPLOYMENT=true" \
    --output json || {
    log_error "Failed to set appsettings"
    exit 1
}
log_warning "NOTE: under WEBSITE_RUN_FROM_PACKAGE the build flag is IGNORED. Pip deps must already be in the zip."

# ── Acquire AAD bearer for Kudu ─────────────────────────────────────────────
log_info "=== AUTH ==="
log_info "Requesting AAD token (resource=https://management.azure.com)"
KUDU_TOKEN=$(az account get-access-token --resource https://management.azure.com --query accessToken -o tsv 2>>"$LOG_FILE")
if [[ -z "$KUDU_TOKEN" ]]; then
    log_critical "Failed to acquire AAD token. Run 'az login' first."
    exit 1
fi
log_info "AAD TOKEN: acquired (length=${#KUDU_TOKEN} chars)"

# ── Deploy via AAD-bearer zipdeploy ─────────────────────────────────────────
ZIPDEPLOY_URL="https://${FUNC_NAME}.scm.azurewebsites.net/api/zipdeploy?isAsync=false&Deployer=zip_push_deployment"
log_info "=== DEPLOY ==="
log_info "HTTP POST $ZIPDEPLOY_URL"
log_info "Headers: Authorization=Bearer <${#KUDU_TOKEN}-char-token>, Content-Type=application/zip"
log_info "Body: @${ZIPFILE} (${ZIP_SIZE} bytes)"

RESPONSE_FILE="/tmp/deploy-functions-response-$$.json"
HTTP_CODE=$(curl -sS -o "$RESPONSE_FILE" -w "%{http_code}" \
    -X POST \
    -H "Authorization: Bearer $KUDU_TOKEN" \
    -H "Content-Type: application/zip" \
    --data-binary "@$ZIPFILE" \
    "$ZIPDEPLOY_URL")

DEPLOY_RESPONSE=$(cat "$RESPONSE_FILE" 2>/dev/null || echo "")
log_info "HTTP RESPONSE: status=$HTTP_CODE bytes=$(wc -c < "$RESPONSE_FILE" | tr -d ' ')"
log_info "RESPONSE BODY:"
echo "$DEPLOY_RESPONSE" | tee -a "$LOG_FILE"
rm -f "$RESPONSE_FILE"

# Known SCM behavior under MCAPS: gateway returns 502/504 after ~3 min even
# when the deploy is actually still landing on the backend. Lesson logged
# in Logs/lessons/2026-06-09.md (#4). Before aborting, poll Kudu's
# /api/deployments to see if the deploy succeeded out-of-band.
if [[ "$HTTP_CODE" == "502" || "$HTTP_CODE" == "504" ]]; then
    log_warning "HTTP $HTTP_CODE from SCM zipdeploy. Checking Kudu deployment history before aborting (known false alarm under MCAPS)."
    DEPLOYMENTS_URL="https://${FUNC_NAME}.scm.azurewebsites.net/api/deployments?\$top=1"
    for attempt in 1 2 3 4 5 6; do
        sleep 30
        log_info "Kudu poll attempt $attempt/6: GET $DEPLOYMENTS_URL"
        STATUS_JSON=$(curl -sS -m 30 -H "Authorization: Bearer $KUDU_TOKEN" "$DEPLOYMENTS_URL" 2>>"$LOG_FILE" || echo "[]")
        # status_text becomes 'Success' (or other terminal value) once the
        # backend finishes the post-upload steps (oryx build + sync).
        # active==true on the latest deployment also means it took.
        IS_DONE=$(echo "$STATUS_JSON" | python3 -c "import sys,json
try:
    d = json.load(sys.stdin)
    if not d: print('NO')
    else:
        x = d[0]
        end = x.get('end_time') or ''
        active = x.get('active', False)
        progress = (x.get('progress') or '').strip()
        # Treat 'completed with end_time and active==True' as success.
        if end and active and (not progress or 'success' in progress.lower() or progress == ''):
            print('YES')
        elif end and progress and 'fail' in progress.lower():
            print('FAILED')
        else:
            print('PENDING')
except Exception as e:
    print(f'ERR:{e}', file=sys.stderr)
    print('NO')" 2>>"$LOG_FILE")
        log_info "Kudu state: $IS_DONE"
        if [[ "$IS_DONE" == "YES" ]]; then
            log_info "Kudu confirms deploy landed despite HTTP $HTTP_CODE — continuing post-deploy steps."
            HTTP_CODE="200"
            break
        elif [[ "$IS_DONE" == "FAILED" ]]; then
            log_critical "Kudu reports deployment failed."
            break
        fi
    done
fi

if [[ "$HTTP_CODE" != "200" ]]; then
    log_critical "Deployment HTTP $HTTP_CODE — aborting before smoke test"
    exit 1
fi
log_info "Deployment HTTP 200 accepted"

# ── Post-deploy verification: SitePackages mount inspection ────────────────
log_info "=== POST-DEPLOY: SitePackages inspection ==="
VFS_URL="https://${FUNC_NAME}.scm.azurewebsites.net/api/vfs/data/SitePackages/"
log_info "HTTP GET $VFS_URL"
VFS_RESPONSE=$(curl -sS -w "\nHTTP_CODE:%{http_code}" -H "Authorization: Bearer $KUDU_TOKEN" "$VFS_URL" || echo "HTTP_CODE:000")
VFS_BODY=$(echo "$VFS_RESPONSE" | sed '$d')
VFS_CODE=$(echo "$VFS_RESPONSE" | tail -1 | cut -d: -f2)
log_info "VFS RESPONSE: status=$VFS_CODE"
log_info "VFS BODY:"
echo "$VFS_BODY" | tee -a "$LOG_FILE"

# ── Post-deploy verification: smoke test /api/forms (auth-free GET) ───────
# Previously POSTed /api/login with a hardcoded password. Two failure modes
# hit us repeatedly:
#   1. Password rotation (e.g. demo123 → VADemo2025!) silently broke the smoke
#      test; every successful deploy reported CRITICAL.
#   2. Credentials in this script = secret-scan false positives + key rotation
#      coupling that has no business living in a deploy script.
# /api/forms is an anonymous GET endpoint (see function_app.py route="forms"),
# returns the form catalog as JSON, and proves the worker is serving without
# requiring any credentials.
log_info "=== SMOKE TEST: GET /api/forms (auth-free) ==="
SMOKE_URL="https://${FUNC_NAME}.azurewebsites.net/api/forms"
log_info "HTTP GET $SMOKE_URL"
SMOKE_RESPONSE_FILE="/tmp/deploy-functions-smoke-$$.json"
SMOKE_CODE=$(curl -sS -o "$SMOKE_RESPONSE_FILE" -w "%{http_code}" \
    -X GET "$SMOKE_URL" \
    -H "Accept: application/json" || echo "000")
SMOKE_BODY=$(cat "$SMOKE_RESPONSE_FILE")
SMOKE_BYTES=$(wc -c < "$SMOKE_RESPONSE_FILE" | tr -d ' ')
log_info "SMOKE RESPONSE: status=$SMOKE_CODE bytes=$SMOKE_BYTES"
log_info "SMOKE BODY (first 300 chars):"
echo "$SMOKE_BODY" | head -c 300 | tee -a "$LOG_FILE"
echo "" | tee -a "$LOG_FILE"
rm -f "$SMOKE_RESPONSE_FILE"

if [[ "$SMOKE_CODE" != "200" ]]; then
    log_critical "SMOKE TEST FAILED: /api/forms returned $SMOKE_CODE (expected 200). Deployment landed but worker is not serving — check $LOG_FILE and SitePackages mount above."
    exit 1
fi

# Sanity check: response must be non-empty JSON (catches edge case where
# Kestrel 200s but the worker returned an empty body).
if [[ -z "$SMOKE_BODY" ]] || [[ "${SMOKE_BODY:0:1}" != "[" && "${SMOKE_BODY:0:1}" != "{" ]]; then
    log_critical "SMOKE TEST FAILED: /api/forms returned 200 but body is empty/non-JSON. Worker may be starting up — retry in 30s or check Kudu logs."
    exit 1
fi

log_info "✅ DEPLOY COMPLETE — $FUNC_NAME serving /api/forms with HTTP 200"
log_info "Endpoint: https://$FUNC_NAME.azurewebsites.net/api/"
