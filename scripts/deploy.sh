#!/usr/bin/env bash
# Bicep infrastructure deployment for VA Form Automation.
#
# Usage:
#   bash scripts/deploy.sh [dev|staging|prod] [--whatif]
#
# Defaults: dev environment, full deployment.
#
# What this script does:
#   1. Resolves resource group + parameter file from environment
#   2. Detects whether the MCAPS-auto-created NSG already exists
#      (vnet-{project}-{env}-subnet-app-nsg-{region}). If yes, passes its
#      resource ID so Bicep claims it; if no, omits it (MCAPS will create it
#      mid-deploy; second run will claim it on a steady-state pass).
#   3. Runs `az deployment group what-if` for review (use --whatif to stop here)
#   4. Prompts before applying
#   5. Runs `az deployment group create`
#
# Why the NSG detection: MCAPS policy creates the subnet NSG automatically
# when a Microsoft.Web/serverFarms delegation is applied. If Bicep references
# it before it exists (fresh RG), the deploy fails. If it doesn't reference
# it after creation, Bicep tries to detach it on every subsequent deploy.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib/log.sh
source "$SCRIPT_DIR/lib/log.sh"
log_init "deployment"
log_startup_diagnostics

# ─── args ───────────────────────────────────────────────────────────────────
ENVIRONMENT="${1:-dev}"
MODE="apply"
for arg in "$@"; do
    case "$arg" in
        --whatif) MODE="whatif" ;;
    esac
done

PROJECT_NAME="vaform"
RG="rg-va-form-automation-${ENVIRONMENT}"
LOCATION="eastus2"
TEMPLATE="infrastructure/main.bicep"
PARAM_FILE="infrastructure/parameters/${ENVIRONMENT}.bicepparam"

log_info "Environment:    $ENVIRONMENT"
log_info "Resource Group: $RG"
log_info "Template:       $TEMPLATE"
log_info "Parameter file: $PARAM_FILE"
log_info "Mode:           $MODE"

# ─── preflight ──────────────────────────────────────────────────────────────
log_info "Preflight: verifying parameter file exists"
if [[ ! -f "$PARAM_FILE" ]]; then
    log_error "Parameter file not found: $PARAM_FILE"
    exit 1
fi

log_info "Preflight: verifying RG exists"
if ! az group show -n "$RG" --query name -o tsv 2>>"$LOG_FILE" 1>>"$LOG_FILE"; then
    log_error "Resource group $RG does not exist. Create it first: az group create -n $RG -l $LOCATION"
    exit 1
fi

# ─── NSG detection (Concern 2 fix) ──────────────────────────────────────────
NSG_NAME="vnet-${PROJECT_NAME}-${ENVIRONMENT}-subnet-app-nsg-${LOCATION}"
log_info "Preflight: checking for MCAPS-auto-created NSG: $NSG_NAME"

NSG_ID=""
if az network nsg show -g "$RG" -n "$NSG_NAME" --query id -o tsv 2>>"$LOG_FILE" 1>/tmp/nsg-id.$$; then
    NSG_ID=$(cat /tmp/nsg-id.$$)
    rm -f /tmp/nsg-id.$$
    log_info "NSG exists → will pass id to Bicep"
    log_info "NSG_ID=$NSG_ID"
else
    rm -f /tmp/nsg-id.$$
    log_warning "NSG does not exist yet (fresh RG?). Omitting param \u2014 MCAPS will create it; rerun this script after deploy completes to claim it in Bicep."
fi

# ─── build args ─────────────────────────────────────────────────────────────
DEPLOY_ARGS=(
    --resource-group "$RG"
    --template-file "$TEMPLATE"
    --parameters "$PARAM_FILE"
)
if [[ -n "$NSG_ID" ]]; then
    # Bicep param override syntax: bicepparam values + CLI override
    DEPLOY_ARGS+=(--parameters "appSubnetNetworkSecurityGroupId=$NSG_ID")
fi

# ─── what-if (filtered) ─────────────────────────────────────────────────────
log_info "Running filtered what-if (see scripts/whatif-filter.sh for what's hidden)"
if ! bash "$SCRIPT_DIR/whatif-filter.sh" "$RG" "$TEMPLATE" "$PARAM_FILE" "$NSG_ID"; then
    log_error "what-if failed"
    exit 1
fi

if [[ "$MODE" == "whatif" ]]; then
    log_info "--whatif specified; stopping before apply"
    exit 0
fi

# ─── confirm + apply ────────────────────────────────────────────────────────
echo ""
read -r -p "Apply the changes above? [y/N] " confirm
if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
    log_warning "User aborted"
    exit 0
fi

log_info "Applying deployment\u2026"
log_cmd az deployment group create "${DEPLOY_ARGS[@]}" -o table

log_info "=========================================="
log_info "Deployment complete"
log_info "=========================================="

if [[ -z "$NSG_ID" ]]; then
    log_warning "NSG was not yet present at deploy start. MCAPS should have created it by now."
    log_warning "Rerun: bash scripts/deploy.sh $ENVIRONMENT  \u2014 this time it'll claim the NSG."
fi
