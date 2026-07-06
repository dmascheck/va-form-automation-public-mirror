# Storage Proxy

**Purpose:** Minimal Express.js proxy for Azure Storage and Cosmos DB access in MCAPS-managed tenants

**Deployment:** Azure App Service with Managed Identity

**Maintenance:** Rarely changes (1-2 updates per project)

---

## What This Is

A lightweight proxy that enables local development when MCAPS policies block direct access to Azure Storage and Cosmos DB from localhost.

**Architecture:**
```
Your Laptop (localhost) → Storage Proxy (Azure App Service)
                              ↓ (Managed Identity)
                          Azure Storage/Cosmos DB
```

---

## When to Deploy

**Trigger:** First time you add storage services to your project:
- Azure Storage (Blob, Table, Queue, File)
- Cosmos DB
- Azure SQL Database

**Copilot will:**
1. Detect storage service usage in code
2. Ask for approval to deploy proxy
3. Deploy automatically (15 minutes)
4. Configure local backend to use proxy

---

## Deployment

### Automatic (Recommended)

Copilot handles deployment automatically when storage services are detected.

### Manual

```bash
# From project root
./scripts/deploy-storage-proxy.sh
```

---

## Endpoints

### Table Storage

- `GET /api/table/:table/:partitionKey/:rowKey` - Get entity
- `POST /api/table/:table` - Create entity
- `PUT /api/table/:table` - Update entity
- `PUT /api/table/:table/upsert` - Upsert entity
- `DELETE /api/table/:table/:partitionKey/:rowKey` - Delete entity
- `POST /api/table/:table/query` - Query entities
- `GET /api/table/:table/list` - List all entities

### Blob Storage

- `POST /api/blob/:container/:blob` - Upload blob
- `GET /api/blob/:container/:blob` - Download blob
- `DELETE /api/blob/:container/:blob` - Delete blob
- `GET /api/blob/:container/list` - List blobs

### Cosmos DB

- `GET /api/cosmos/:database/:container/:id?partitionKey=value` - Get document
- `POST /api/cosmos/:database/:container` - Create document
- `PUT /api/cosmos/:database/:container/:id?partitionKey=value` - Update document
- `PUT /api/cosmos/:database/:container/upsert` - Upsert document
- `DELETE /api/cosmos/:database/:container/:id?partitionKey=value` - Delete document
- `POST /api/cosmos/:database/:container/query` - Query documents

### Health Check

- `GET /health` - Health check endpoint

---

## Local Development

### Test Locally (Before Deployment)

```bash
cd infrastructure/storage-proxy
npm install
npm start
```

**Note:** Won't work in MCAPS tenant (storage blocked). Only useful for testing proxy logic.

---

## Environment Variables

**Required:**
- `STORAGE_ACCOUNT_NAME` - Azure Storage account name
- `COSMOS_ENDPOINT` - Cosmos DB endpoint (optional, if using Cosmos)

**Automatic:**
- `PORT` - Set by Azure App Service (8080)

---

## Authentication

**Managed Identity** (no connection strings)

RBAC roles required:
- `Storage Blob Data Contributor`
- `Storage Table Data Contributor`
- `Cosmos DB Built-in Data Contributor` (if using Cosmos)

Copilot assigns these automatically during deployment.

---

## Monitoring

### Health Check

```bash
curl https://your-project-storage-proxy.azurewebsites.net/health
```

### Logs

```bash
# Stream logs
az webapp log tail --name your-project-storage-proxy --resource-group your-rg

# Download logs
az webapp log download --name your-project-storage-proxy --resource-group your-rg
```

---

## Troubleshooting

### 401 Unauthorized

**Cause:** Managed Identity doesn't have RBAC roles

**Solution:**
```bash
# Get Principal ID
PRINCIPAL_ID=$(az webapp identity show --name your-proxy --resource-group your-rg --query principalId -o tsv)

# Assign roles
az role assignment create \
  --assignee $PRINCIPAL_ID \
  --role "Storage Blob Data Contributor" \
  --scope /subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.Storage/storageAccounts/{storage}
```

### 500 Internal Server Error

**Cause:** Missing environment variables or code errors

**Solution:**
```bash
# Check app settings
az webapp config appsettings list --name your-proxy --resource-group your-rg

# Check logs
az webapp log tail --name your-proxy --resource-group your-rg
```

### Slow Response Times

**Cause:** App Service cold start or wrong SKU

**Solution:**
- Upgrade to higher SKU (B2, S1)
- Enable "Always On" in App Service settings
- Consider Azure Functions Premium plan for better cold start

---

## Maintenance

**Frequency:** Rarely (1-2 updates per project)

**When to update:**
- Add new storage endpoints
- Change authentication method
- Fix bugs

**How to update:**
```bash
# Make code changes
cd infrastructure/storage-proxy

# Deploy
zip -r proxy.zip .
az webapp deployment source config-zip \
  --name your-proxy \
  --resource-group your-rg \
  --src proxy.zip
```

---

## Transition to Full Azure

When ready for production, deploy full backend to Azure and remove proxy:

1. Deploy full backend to Azure App Service
2. Enable Managed Identity on backend
3. Assign RBAC roles to backend identity
4. Remove `STORAGE_PROXY_URL` from environment variables
5. Backend accesses storage directly
6. (Optional) Delete storage proxy App Service

**No code changes needed** - Backend automatically uses direct access when `STORAGE_PROXY_URL` is not set.

---

## Cost

**App Service Plan (B1):** ~$13/month
**Bandwidth:** Minimal (internal Azure traffic)
**Total:** ~$15/month

**Can be deleted after deploying full backend to Azure.**

---

End of Storage Proxy README
