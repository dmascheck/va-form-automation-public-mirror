# Troubleshooting Guide

**Last Updated:** 2025-11-16

---

## Azure Authentication Issues

### Service Principal Authentication (Default Method)

**Symptoms:**
- `DefaultAzureCredential failed to retrieve a token`
- `EnvironmentCredential authentication unavailable`
- `403 Forbidden` errors
- `This request is not authorized to perform this operation`
- `Connection timeout` or `Connection refused`

---

### Step 1: Verify Service Principal Credentials

**Check environment variables are set:**

**Local Development:**
```bash
echo $AZURE_CLIENT_ID
echo $AZURE_TENANT_ID
echo $AZURE_CLIENT_SECRET
```

**Azure App Service:**
```bash
az webapp config appsettings list --name myapp --resource-group mygroup | grep AZURE_
```

**Test Service Principal login:**
```bash
az login --service-principal \
  -u $AZURE_CLIENT_ID \
  -p $AZURE_CLIENT_SECRET \
  --tenant $AZURE_TENANT_ID

# If this fails, credentials are incorrect or expired
```

**Common Issues:**
- **"EnvironmentCredential authentication unavailable"**
  - Cause: Environment variables not set
  - Fix: Set AZURE_CLIENT_ID, AZURE_TENANT_ID, AZURE_CLIENT_SECRET

- **"Invalid client secret"**
  - Cause: Service Principal secret expired or incorrect
  - Fix: Generate new secret: `az ad sp credential reset --id $AZURE_CLIENT_ID`

---

### Step 2: Verify RBAC Permissions

**List role assignments for Service Principal:**
```bash
az role assignment list --assignee $AZURE_CLIENT_ID --all

# Verify required roles are assigned:
# - Storage Blob Data Contributor (for Storage)
# - Cosmos DB Account Reader Role (for Cosmos DB)
# - Key Vault Secrets User (for Key Vault)
```

**Assign missing roles:**

**Storage Blob Data Contributor:**
```bash
az role assignment create \
  --assignee $AZURE_CLIENT_ID \
  --role "Storage Blob Data Contributor" \
  --scope /subscriptions/{subscription-id}/resourceGroups/{resource-group}/providers/Microsoft.Storage/storageAccounts/{storage-account}
```

**Cosmos DB Account Reader Role:**
```bash
az role assignment create \
  --assignee $AZURE_CLIENT_ID \
  --role "Cosmos DB Account Reader Role" \
  --scope /subscriptions/{subscription-id}/resourceGroups/{resource-group}/providers/Microsoft.DocumentDB/databaseAccounts/{cosmos-account}
```

**Key Vault Secrets User:**
```bash
az role assignment create \
  --assignee $AZURE_CLIENT_ID \
  --role "Key Vault Secrets User" \
  --scope /subscriptions/{subscription-id}/resourceGroups/{resource-group}/providers/Microsoft.KeyVault/vaults/{keyvault-name}
```

**Note:** Role assignment propagation can take 5-10 minutes.

**Common Issues:**
- **"403 Forbidden"**
  - Cause: Service Principal lacks RBAC permissions
  - Fix: Assign appropriate role (see commands above)

---

### Step 3: Check Azure Firewall Rules ⚠️

**This is the most common issue after authentication is configured correctly.**

Even with correct Service Principal credentials and RBAC permissions, Azure firewalls can block access.

#### Storage Account Firewall

**Check firewall rules:**
```bash
az storage account show \
  --name mystorageaccount \
  --resource-group mygroup \
  --query "networkRuleSet"
```

**Azure Portal Check:**
1. Navigate to Storage Account
2. Go to **Networking** → **Firewalls and virtual networks**
3. Check settings:
   - ✅ "Enabled from selected virtual networks and IP addresses" OR "Enabled from all networks"
   - ✅ "Allow Azure services on the trusted services list to access this storage account" is checked
   - ✅ Your IP address is in the allowed list (for local development)

**Fix - Add your IP address (for local development):**
```bash
# Get your public IP
MY_IP=$(curl -s ifconfig.me)

# Add to storage account firewall
az storage account network-rule add \
  --account-name mystorageaccount \
  --resource-group mygroup \
  --ip-address $MY_IP
```

**Fix - Allow Azure services (for Azure-hosted apps):**
```bash
az storage account update \
  --name mystorageaccount \
  --resource-group mygroup \
  --bypass AzureServices
```

**Fix - Add Azure App Service outbound IPs:**
```bash
# Get App Service outbound IPs
OUTBOUND_IPS=$(az webapp show \
  --name myapp \
  --resource-group mygroup \
  --query "outboundIpAddresses" -o tsv)

# Add each IP to firewall
for IP in $(echo $OUTBOUND_IPS | tr ',' ' '); do
  az storage account network-rule add \
    --account-name mystorageaccount \
    --resource-group mygroup \
    --ip-address $IP
done
```

#### Cosmos DB Firewall

**Check firewall rules:**
```bash
az cosmosdb show \
  --name mycosmosdb \
  --resource-group mygroup \
  --query "ipRules"
```

**Azure Portal Check:**
1. Navigate to Cosmos DB Account
2. Go to **Networking** → **Firewall and virtual networks**
3. Check settings:
   - ✅ "Selected networks" is selected
   - ✅ "Allow access from Azure Portal" is checked
   - ✅ "Allow access from Azure datacenters" is checked (for Azure-hosted apps)
   - ✅ Your IP address is in the allowed list (for local development)

**Fix - Add your IP:**
```bash
MY_IP=$(curl -s ifconfig.me)

az cosmosdb update \
  --name mycosmosdb \
  --resource-group mygroup \
  --ip-range-filter $MY_IP
```

**Fix - Allow Azure services:**
```bash
az cosmosdb update \
  --name mycosmosdb \
  --resource-group mygroup \
  --enable-virtual-network true
```

#### Key Vault Firewall

**Check firewall rules:**
```bash
az keyvault show \
  --name mykeyvault \
  --query "properties.networkAcls"
```

**Azure Portal Check:**
1. Navigate to Key Vault
2. Go to **Networking** → **Firewalls and virtual networks**
3. Check settings:
   - ✅ "Allow public access from specific virtual networks and IP addresses" is selected
   - ✅ "Allow trusted Microsoft services to bypass this firewall" is checked
   - ✅ Your IP address is in the allowed list (for local development)

**Fix - Add your IP:**
```bash
MY_IP=$(curl -s ifconfig.me)

az keyvault network-rule add \
  --name mykeyvault \
  --ip-address $MY_IP
```

**Fix - Allow trusted services:**
```bash
az keyvault update \
  --name mykeyvault \
  --bypass AzureServices
```

#### SQL Database Firewall

**Check firewall rules:**
```bash
az sql server firewall-rule list \
  --server myserver \
  --resource-group mygroup
```

**Azure Portal Check:**
1. Navigate to SQL Server
2. Go to **Networking** → **Firewalls and virtual networks**
3. Check settings:
   - ✅ "Allow Azure services and resources to access this server" is ON
   - ✅ Your IP address is in the allowed list (for local development)

**Fix - Add your IP:**
```bash
MY_IP=$(curl -s ifconfig.me)

az sql server firewall-rule create \
  --server myserver \
  --resource-group mygroup \
  --name AllowMyIP \
  --start-ip-address $MY_IP \
  --end-ip-address $MY_IP
```

**Fix - Allow Azure services:**
```bash
az sql server firewall-rule create \
  --server myserver \
  --resource-group mygroup \
  --name AllowAzureServices \
  --start-ip-address 0.0.0.0 \
  --end-ip-address 0.0.0.0
```

---

### Step 4: Test Connectivity

**Test DNS resolution:**
```bash
nslookup mystorageaccount.blob.core.windows.net
```

**Test HTTP connectivity:**
```bash
curl -I https://mystorageaccount.blob.core.windows.net
```

**Test port connectivity:**
```bash
telnet mystorageaccount.blob.core.windows.net 443
# Or use nc (netcat)
nc -zv mystorageaccount.blob.core.windows.net 443
```

**Common Issues:**
- **"Connection timeout"**
  - Cause: Firewall blocking access or network issue
  - Fix: Add your IP to firewall rules

- **"Connection refused"**
  - Cause: Service not accessible or firewall blocking
  - Fix: Check firewall rules and service status

---

### Step 5: Common Firewall Scenarios

#### Scenario 1: Local Development

**Problem:** Can't access Azure resources from local machine

**Solution:**
1. Get your public IP: `curl ifconfig.me`
2. Add IP to each Azure service firewall (see commands above)
3. Enable "Allow Azure services" for services that support it

#### Scenario 2: Azure-Hosted App

**Problem:** App Service can't access Azure resources

**Solution:**
1. Get App Service outbound IPs:
   ```bash
   az webapp show --name myapp --resource-group mygroup --query "outboundIpAddresses" -o tsv
   ```
2. Add all outbound IPs to Azure service firewalls
3. OR enable "Allow Azure services" (simpler but less secure)
4. OR use VNet integration with service endpoints (most secure)

#### Scenario 3: CI/CD Pipeline

**Problem:** GitHub Actions / Azure DevOps pipeline can't access Azure resources

**Solution:**
1. Use Microsoft-hosted agents: Enable "Allow Azure services"
2. Use self-hosted agents: Add agent IPs to firewalls
3. OR use self-hosted agents within Azure VNet

#### Scenario 4: VPN/Corporate Network

**Problem:** Can access from home but not from office

**Solution:**
1. Get office public IP
2. Add to Azure service firewalls
3. OR configure VPN to route through allowed IP

---

## Transition to Managed Identity (Later)

If you've transitioned to Managed Identity and authentication fails:

### Check Managed Identity is Enabled

```bash
az webapp identity show --name myapp --resource-group mygroup

# Should show:
# "type": "SystemAssigned"
# "principalId": "xxx-xxx-xxx"
```

### Check RBAC Roles Assigned to Managed Identity

```bash
PRINCIPAL_ID=$(az webapp identity show --name myapp --resource-group mygroup --query principalId -o tsv)

az role assignment list --assignee $PRINCIPAL_ID --all
```

### Verify Service Principal Credentials are Removed

```bash
# Should NOT show AZURE_CLIENT_ID, AZURE_TENANT_ID, AZURE_CLIENT_SECRET
az webapp config appsettings list --name myapp --resource-group mygroup
```

### Check Firewall Rules for Managed Identity

Managed Identity uses the same firewall rules as Service Principal. Follow Step 3 above.

---

## Quick Troubleshooting Checklist

When authentication fails, check in this order:

1. ✅ **Environment variables set** (AZURE_CLIENT_ID, AZURE_TENANT_ID, AZURE_CLIENT_SECRET)
2. ✅ **Service Principal can login** (`az login --service-principal`)
3. ✅ **RBAC roles assigned** (`az role assignment list`)
4. ✅ **Firewall allows your IP** (Azure Portal → Networking)
5. ✅ **"Allow Azure services" enabled** (for Azure-hosted apps)
6. ✅ **Network connectivity** (`curl`, `telnet`, `nslookup`)

**90% of authentication issues after initial setup are firewall-related.**

---

## Getting Help

If you're still stuck:

1. Check Azure Portal → Resource → Activity Log for detailed errors
2. Enable diagnostic logging for the Azure service
3. Check Application Insights for detailed error traces
4. Review Azure service health status
5. Contact Azure support with:
   - Exact error message
   - Timestamp of error
   - Resource IDs
   - Steps to reproduce

---

## Prevention

**To avoid these issues:**

1. **Document firewall rules** in PROJECT_CONTEXT.md
2. **Add firewall setup** to deployment scripts
3. **Test from multiple locations** (local, Azure, CI/CD)
4. **Use infrastructure as code** (Bicep/Terraform) to configure firewalls
5. **Monitor firewall changes** with Azure Policy or alerts

---

End of Troubleshooting Guide


---

## MCAPS Policy Issues

### Storage Suddenly Unreachable

**Symptoms:**
- Code worked yesterday, broken today
- Error: `getaddrinfo ENOTFOUND mystorageaccount.blob.core.windows.net`
- Error: `Connection refused`
- Error: `ETIMEDOUT`
- Azure Portal shows storage exists and is healthy
- Authentication is correct (Service Principal/Managed Identity working)

**Diagnosis:**
```bash
# Check if public access was disabled by MCAPS policy
az storage account show \
  --name mystorageaccount \
  --resource-group mygroup \
  --query "publicNetworkAccess"

# Output: "Disabled" means MCAPS policy was enforced
# Output: "Enabled" means something else is wrong
```

**Root Cause:**
MCAPS tenant policy enforced `publicNetworkAccess = Disabled` on storage account. Your laptop can no longer reach storage over public internet.

**Solutions:**

**Option 1: Deploy Storage Proxy (Recommended)**

Copilot will offer this automatically when storage services are detected.

Manual deployment:
```bash
./scripts/deploy-storage-proxy.sh
```

This deploys a minimal proxy to Azure App Service that:
- Runs inside Azure network (can reach private storage)
- Has public endpoint (your laptop can reach it)
- Uses Managed Identity (MCAPS compliant)
- Maintains fast iteration (3s for business logic)

**Option 2: Deploy Full Backend to Azure**

If you're close to demo/production, deploy entire backend:
```bash
# Deploy backend to App Service
az webapp up --name myapp-backend --runtime "NODE:20-lts"

# Enable Managed Identity
az webapp identity assign --name myapp-backend --resource-group mygroup

# Grant storage access
PRINCIPAL_ID=$(az webapp identity show --name myapp-backend --resource-group mygroup --query principalId -o tsv)
az role assignment create \
  --assignee $PRINCIPAL_ID \
  --role "Storage Blob Data Contributor" \
  --scope /subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.Storage/storageAccounts/{storage}
```

**Option 3: Request Policy Exemption (Temporary)**

Contact your Azure admin to request temporary exemption for development. This is usually not granted for MCAPS tenants.

**Option 4: Use Private Endpoint + VPN**

Set up Private Endpoint and connect via VPN (complex, not recommended for development).

---

### Storage Proxy Deployment Failed

**Symptoms:**
- `deploy-storage-proxy.sh` script fails
- App Service won't start
- Proxy returns 500 errors

**Common Causes:**

**1. App Service Plan Quota Exceeded**

**Diagnosis:**
```bash
# Check quota
az vm list-usage --location eastus --query "[?name.value=='cores']"
```

**Solution:**
Request quota increase via Azure Portal (Support → New support request → Service and subscription limits)

---

**2. Wrong Node.js/Python Version**

**Diagnosis:**
```bash
# Check runtime
az webapp config show --name myproxy --resource-group mygroup --query linuxFxVersion
```

**Solution:**
```bash
# Update runtime
az webapp config set \
  --name myproxy \
  --resource-group mygroup \
  --linux-fx-version "NODE|20-lts"
```

---

**3. Missing Environment Variables**

**Diagnosis:**
```bash
# Check app settings
az webapp config appsettings list --name myproxy --resource-group mygroup
```

**Solution:**
```bash
# Add missing variables
az webapp config appsettings set \
  --name myproxy \
  --resource-group mygroup \
  --settings \
    STORAGE_ACCOUNT_NAME=myaccount \
    COSMOS_ENDPOINT=https://mycosmosdb.documents.azure.com:443/
```

---

**4. Managed Identity Not Configured**

**Diagnosis:**
```bash
# Check identity
az webapp identity show --name myproxy --resource-group mygroup
```

**Solution:**
```bash
# Enable if missing
az webapp identity assign --name myproxy --resource-group mygroup
```

---

**5. RBAC Roles Not Assigned**

**Symptoms:**
- Proxy returns 401 Unauthorized
- Logs show "AuthorizationPermissionMismatch" errors

**Diagnosis:**
```bash
# Get Principal ID
PRINCIPAL_ID=$(az webapp identity show --name myproxy --resource-group mygroup --query principalId -o tsv)

# Check role assignments
az role assignment list --assignee $PRINCIPAL_ID --output table
```

**Solution:**
```bash
# Assign required roles
az role assignment create \
  --assignee $PRINCIPAL_ID \
  --role "Storage Blob Data Contributor" \
  --scope /subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.Storage/storageAccounts/{storage}

az role assignment create \
  --assignee $PRINCIPAL_ID \
  --role "Storage Table Data Contributor" \
  --scope /subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.Storage/storageAccounts/{storage}

# Wait 5-10 minutes for role propagation
```

---

### Storage Proxy Returns Errors

**401 Unauthorized**

**Cause:** Managed Identity doesn't have RBAC roles or roles haven't propagated yet

**Solution:**
1. Verify roles are assigned (see above)
2. Wait 5-10 minutes for propagation
3. Restart App Service: `az webapp restart --name myproxy --resource-group mygroup`

---

**500 Internal Server Error**

**Diagnosis:**
```bash
# Check logs
az webapp log tail --name myproxy --resource-group mygroup

# Or download logs
az webapp log download --name myproxy --resource-group mygroup --log-file proxy-logs.zip
```

**Common Issues:**
- Missing environment variables (STORAGE_ACCOUNT_NAME, COSMOS_ENDPOINT)
- Incorrect storage account name
- Network connectivity issues
- Code errors in proxy
- Storage account doesn't exist

**Solution:**
1. Check logs for specific error
2. Verify environment variables are set correctly
3. Test storage account exists: `az storage account show --name myaccount --resource-group mygroup`
4. Restart App Service

---

**Slow Response Times**

**Cause:** App Service cold start or wrong SKU

**Solution:**
- Upgrade to higher SKU (B2, S1, P1v2)
- Enable "Always On" in App Service settings
- Consider Azure Functions Premium plan for better cold start performance

---

### Local Backend Can't Reach Proxy

**Symptoms:**
- Local backend returns connection errors
- `ECONNREFUSED` or `ETIMEDOUT` errors
- Proxy URL not resolving

**Diagnosis:**
```bash
# Test proxy URL
curl https://myproject-storage-proxy.azurewebsites.net/health

# Check DNS resolution
nslookup myproject-storage-proxy.azurewebsites.net
```

**Common Issues:**

**1. Proxy URL Not Set**

**Solution:**
```bash
# Add to .env
echo "STORAGE_PROXY_URL=https://myproject-storage-proxy.azurewebsites.net" >> .env
```

**2. Proxy Not Started**

**Solution:**
```bash
# Check proxy status
az webapp show --name myproject-storage-proxy --resource-group mygroup --query state

# Start if stopped
az webapp start --name myproject-storage-proxy --resource-group mygroup
```

**3. Corporate Firewall Blocking**

**Solution:**
- Check if corporate firewall blocks *.azurewebsites.net
- Request firewall exception
- Or use VPN

---

### MCAPS Quick Troubleshooting Checklist

When storage suddenly stops working:

- [ ] Check if `publicNetworkAccess = Disabled` (MCAPS policy)
- [ ] Check if storage proxy is deployed
- [ ] Check if `STORAGE_PROXY_URL` is set in .env
- [ ] Check if proxy is running (health check)
- [ ] Check if Managed Identity has RBAC roles
- [ ] Check proxy logs for errors
- [ ] Wait 5-10 minutes for role propagation
- [ ] Restart proxy App Service
- [ ] Test with curl: `curl https://proxy-url/health`

---


---

## Private Endpoint and VNet Integration Issues

### DNS Resolution Fails (Resolves to Public IP)

**Symptoms:**
```bash
# From Web App console
nslookup mystorageaccount.blob.core.windows.net
# Returns: 20.x.x.x (public IP instead of 10.0.2.x)
```

**Diagnosis:**
```bash
# Check if Private DNS Zone exists
az network private-dns zone show \
  --name privatelink.blob.core.windows.net \
  --resource-group $RG

# Check if DNS Zone is linked to VNet
az network private-dns link vnet list \
  --resource-group $RG \
  --zone-name privatelink.blob.core.windows.net

# Check if A Record exists
az network private-dns record-set a list \
  --resource-group $RG \
  --zone-name privatelink.blob.core.windows.net
```

**Solutions:**

1. **DNS Zone not created:**
   ```bash
   az network private-dns zone create \
     --resource-group $RG \
     --name privatelink.blob.core.windows.net
   ```

2. **DNS Zone not linked to VNet:**
   ```bash
   az network private-dns link vnet create \
     --resource-group $RG \
     --zone-name privatelink.blob.core.windows.net \
     --name dns-link-blob \
     --virtual-network $VNET_NAME \
     --registration-enabled false
   ```

3. **A Record missing or incorrect:**
   ```bash
   # Get Private Endpoint IP
   PRIVATE_IP=$(az network private-endpoint show \
     --name pe-storage-blob \
     --resource-group $RG \
     --query 'customDnsConfigs[0].ipAddresses[0]' -o tsv)
   
   # Create A Record
   az network private-dns record-set a create \
     --resource-group $RG \
     --zone-name privatelink.blob.core.windows.net \
     --name $STORAGE_NAME
   
   az network private-dns record-set a add-record \
     --resource-group $RG \
     --zone-name privatelink.blob.core.windows.net \
     --record-set-name $STORAGE_NAME \
     --ipv4-address $PRIVATE_IP
   ```

4. **Restart app:**
   ```bash
   az webapp restart --name $WEBAPP_NAME --resource-group $RG
   ```

---

### VNet Integration Not Working

**Symptoms:**
```bash
# App can't reach Private Endpoints
# Connection timeouts or refused
```

**Diagnosis:**
```bash
# Check if VNet Integration is enabled
az webapp vnet-integration list \
  --name $WEBAPP_NAME \
  --resource-group $RG

# Check WEBSITE_VNET_ROUTE_ALL setting
az webapp config appsettings list \
  --name $WEBAPP_NAME \
  --resource-group $RG \
  --query "[?name=='WEBSITE_VNET_ROUTE_ALL'].value" -o tsv
```

**Solutions:**

1. **VNet Integration not enabled:**
   ```bash
   az webapp vnet-integration add \
     --name $WEBAPP_NAME \
     --resource-group $RG \
     --vnet $VNET_NAME \
     --subnet subnet-webapp
   ```

2. **Route all traffic not enabled:**
   ```bash
   az webapp config appsettings set \
     --name $WEBAPP_NAME \
     --resource-group $RG \
     --settings WEBSITE_VNET_ROUTE_ALL=1
   ```

3. **Subnet too small (no available IPs):**
   ```bash
   # Check subnet usage
   az network vnet subnet show \
     --vnet-name $VNET_NAME \
     --name subnet-webapp \
     --resource-group $RG \
     --query '{addressPrefix:addressPrefix, availableIPs:availableIpAddressCount}'
   
   # If no IPs available, expand subnet or create new one
   az network vnet subnet update \
     --vnet-name $VNET_NAME \
     --name subnet-webapp \
     --resource-group $RG \
     --address-prefix 10.0.1.0/23  # Doubles available IPs
   ```

4. **Restart app:**
   ```bash
   az webapp restart --name $WEBAPP_NAME --resource-group $RG
   ```

---

### Private Endpoint Not Created or Misconfigured

**Symptoms:**
```bash
# Connection refused or timeout
# Even though DNS resolves correctly
```

**Diagnosis:**
```bash
# Check if Private Endpoint exists
az network private-endpoint list \
  --resource-group $RG \
  --query "[].{name:name, provisioningState:provisioningState}"

# Check Private Endpoint details
az network private-endpoint show \
  --name pe-storage-blob \
  --resource-group $RG \
  --query '{state:provisioningState, subnet:subnet.id, ip:customDnsConfigs[0].ipAddresses[0]}'

# Check connection state
az network private-endpoint show \
  --name pe-storage-blob \
  --resource-group $RG \
  --query 'privateLinkServiceConnections[0].privateLinkServiceConnectionState'
```

**Solutions:**

1. **Private Endpoint not created:**
   ```bash
   # Get resource ID
   STORAGE_ID=$(az storage account show \
     --name $STORAGE_NAME \
     --resource-group $RG \
     --query id -o tsv)
   
   # Create Private Endpoint
   az network private-endpoint create \
     --name pe-storage-blob \
     --resource-group $RG \
     --vnet-name $VNET_NAME \
     --subnet subnet-private-endpoints \
     --private-connection-resource-id $STORAGE_ID \
     --group-id blob \
     --connection-name pe-storage-blob-connection
   ```

2. **Private Endpoint in wrong subnet:**
   ```bash
   # Delete and recreate in correct subnet
   az network private-endpoint delete \
     --name pe-storage-blob \
     --resource-group $RG
   
   # Recreate in subnet-private-endpoints
   az network private-endpoint create \
     --name pe-storage-blob \
     --resource-group $RG \
     --vnet-name $VNET_NAME \
     --subnet subnet-private-endpoints \
     --private-connection-resource-id $STORAGE_ID \
     --group-id blob \
     --connection-name pe-storage-blob-connection
   ```

3. **Connection not approved:**
   ```bash
   # Check connection state
   az network private-endpoint show \
     --name pe-storage-blob \
     --resource-group $RG \
     --query 'privateLinkServiceConnections[0].privateLinkServiceConnectionState.status' -o tsv
   
   # If "Pending", approve it (usually auto-approved in same subscription)
   # Manual approval not typically needed for same-subscription resources
   ```

---

### "Public network access is disabled" Error

**Symptoms:**
```bash
Error: Public network access is disabled from all networks
Error: This request is not authorized to perform this operation
```

**Cause:** Trying to access resource from outside VNet (e.g., from local machine, Azure Portal)

**Solutions:**

1. **From local machine - Use Azure CLI with your identity:**
   ```bash
   # This won't work - public access disabled
   az storage blob list --account-name $STORAGE_NAME --container-name mycontainer
   
   # Solution: Temporarily enable public access for your IP (if allowed by policy)
   # OR: Access via Web App that has Private Endpoint
   ```

2. **From Azure Portal - Use Storage Browser with Private Endpoint:**
   - Azure Portal may not work if public access is disabled
   - Use Azure Storage Explorer desktop app with Azure AD authentication
   - OR: Use Web App console to access storage

3. **For development - Use Web App console:**
   ```bash
   # SSH into Web App
   az webapp ssh --name $WEBAPP_NAME --resource-group $RG
   
   # From Web App console, test storage access
   curl https://$STORAGE_NAME.blob.core.windows.net
   # Should work because Web App has Private Endpoint access
   ```

---

### Subnet "private-endpoint-network-policies" Not Disabled

**Symptoms:**
```bash
Error: Private endpoint network policies must be disabled for subnet
```

**Diagnosis:**
```bash
# Check subnet configuration
az network vnet subnet show \
  --vnet-name $VNET_NAME \
  --name subnet-private-endpoints \
  --resource-group $RG \
  --query privateEndpointNetworkPolicies -o tsv
```

**Solution:**
```bash
# Disable private endpoint network policies
az network vnet subnet update \
  --vnet-name $VNET_NAME \
  --name subnet-private-endpoints \
  --resource-group $RG \
  --private-endpoint-network-policies Disabled
```

---

### Multiple Private Endpoints for Same Resource

**Symptoms:**
```bash
# Need both Blob and Table access from same Storage Account
# Only created Private Endpoint for Blob
```

**Solution:**
```bash
# Create separate Private Endpoint for each service type
STORAGE_ID=$(az storage account show \
  --name $STORAGE_NAME \
  --resource-group $RG \
  --query id -o tsv)

# Blob Private Endpoint
az network private-endpoint create \
  --name pe-storage-blob \
  --resource-group $RG \
  --vnet-name $VNET_NAME \
  --subnet subnet-private-endpoints \
  --private-connection-resource-id $STORAGE_ID \
  --group-id blob \
  --connection-name pe-storage-blob-connection

# Table Private Endpoint (separate endpoint)
az network private-endpoint create \
  --name pe-storage-table \
  --resource-group $RG \
  --vnet-name $VNET_NAME \
  --subnet subnet-private-endpoints \
  --private-connection-resource-id $STORAGE_ID \
  --group-id table \
  --connection-name pe-storage-table-connection

# Configure DNS for both
# (Create separate DNS zones and A records for each)
```

---

### App Restarted But Still Can't Connect

**Symptoms:**
```bash
# Restarted app but still getting connection errors
# DNS still resolves to public IP
```

**Solutions:**

1. **Wait for DNS propagation (2-3 minutes):**
   ```bash
   # DNS changes take time to propagate
   # Wait 2-3 minutes after creating DNS records
   ```

2. **Restart app again:**
   ```bash
   az webapp restart --name $WEBAPP_NAME --resource-group $RG
   ```

3. **Stop and start app (full restart):**
   ```bash
   az webapp stop --name $WEBAPP_NAME --resource-group $RG
   sleep 10
   az webapp start --name $WEBAPP_NAME --resource-group $RG
   ```

4. **Check app logs for DNS resolution:**
   ```bash
   az webapp log tail --name $WEBAPP_NAME --resource-group $RG
   ```

---

## MCAPS Private Endpoint Quick Troubleshooting Checklist

**When storage/database connection fails:**

1. **Check DNS resolution:**
   ```bash
   # From Web App console
   nslookup mystorageaccount.blob.core.windows.net
   # Should return 10.0.2.x (private IP)
   ```

2. **Check VNet Integration:**
   ```bash
   az webapp vnet-integration list --name $WEBAPP_NAME --resource-group $RG
   # Should show integration with correct VNet/subnet
   ```

3. **Check Private Endpoint exists:**
   ```bash
   az network private-endpoint list --resource-group $RG
   # Should show Private Endpoint for your resource
   ```

4. **Check DNS Zone linked to VNet:**
   ```bash
   az network private-dns link vnet list \
     --resource-group $RG \
     --zone-name privatelink.blob.core.windows.net
   # Should show link to your VNet
   ```

5. **Check A Record exists:**
   ```bash
   az network private-dns record-set a list \
     --resource-group $RG \
     --zone-name privatelink.blob.core.windows.net
   # Should show A record for your storage account
   ```

6. **Check RBAC permissions:**
   ```bash
   # Get Managed Identity
   IDENTITY_ID=$(az webapp identity show \
     --name $WEBAPP_NAME \
     --resource-group $RG \
     --query principalId -o tsv)
   
   # Check role assignments
   az role assignment list --assignee $IDENTITY_ID
   # Should show Storage Blob Data Contributor, etc.
   ```

7. **Restart app:**
   ```bash
   az webapp restart --name $WEBAPP_NAME --resource-group $RG
   ```

8. **Test from Web App console:**
   ```bash
   az webapp ssh --name $WEBAPP_NAME --resource-group $RG
   # Inside console:
   nslookup mystorageaccount.blob.core.windows.net
   curl https://mystorageaccount.blob.core.windows.net
   ```

---

**If all checks pass but still failing:**
- Wait 5-10 minutes for RBAC propagation
- Check app logs for specific error messages
- Verify resource is in same region as VNet
- Check for network security group (NSG) rules blocking traffic
- Verify subnet has available IP addresses

---
