// VA Form Automation — Main deployment orchestrator
// Commercial Azure (non-MCAPS). Uses Managed Identity + RBAC throughout.
// Simplified from AI Foundry → direct Azure OpenAI (fewer resources, same capability for demo)
//
// PRE-DEPLOY:  Run `bash scripts/whatif-filter.sh` instead of raw
// `az deployment group what-if`. The wrapper hides ~30 benign Azure-default
// modifications and surfaces only real changes.
//
// WHAT-IF NOISE THAT'S NORMAL:
// - 'Unsupported' entries on role assignments — what-if can't evaluate
//   guid(scope, functions.outputs.principalId, roleId) because principalId
//   doesn't exist until functions.bicep deploys. Documented Microsoft
//   behavior, not a bug. Resolves at actual deploy.
// - 'Modify' on PE ipVersionType, DNS resolutionPolicy, container indexing
//   policy — Azure auto-injected defaults we intentionally don't declare.
targetScope = 'resourceGroup'

@description('Azure region for all resources')
param location string

@allowed(['dev', 'staging', 'prod'])
@description('Environment name')
param environment string = 'dev'

@description('Base project name used in resource naming')
param projectName string = 'vaform'

@description('Optional override for the NSG attached to subnet-app. MCAPS auto-creates this NSG (named `vnet-{project}-{env}-subnet-app-nsg-{region}`) when the webapp delegation is applied. scripts/deploy.sh detects whether it exists and passes the ID here; empty means "do not attach an NSG" (fresh-RG first pass).')
param appSubnetNetworkSecurityGroupId string = ''

// ──────────────────────────────────────────────
// Monitoring (no dependencies)
// ──────────────────────────────────────────────
module monitoring 'modules/monitoring.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
  }
}

// ──────────────────────────────────────────────
// Networking (no dependencies)
// Must deploy BEFORE cosmos/storage/functions because they consume its
// subnet outputs for Private Endpoints and VNet integration.
// ──────────────────────────────────────────────
module networking 'modules/networking.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
    appSubnetNetworkSecurityGroupId: appSubnetNetworkSecurityGroupId
  }
}

// ──────────────────────────────────────────────
// Data layer (depends on networking for PE subnet)
// ──────────────────────────────────────────────
module cosmos 'modules/cosmos.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
    privateEndpointSubnetId: networking.outputs.privateEndpointSubnetId
    vnetId: networking.outputs.vnetId
  }
}

module storage 'modules/storage.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
    privateEndpointSubnetId: networking.outputs.privateEndpointSubnetId
    vnetId: networking.outputs.vnetId
  }
}

// ──────────────────────────────────────────────
// AI (no dependencies)
// ──────────────────────────────────────────────
module openai 'modules/openai.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
  }
}

module docIntelligence 'modules/docintelligence.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
  }
}

module contentUnderstanding 'modules/contentunderstanding.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
  }
}

// ──────────────────────────────────────────────
// Communication (no dependencies)
// ──────────────────────────────────────────────
module communication 'modules/communication.bicep' = {
  params: {
    environment: environment
    projectName: projectName
  }
}

// ──────────────────────────────────────────────
// Frontend (no dependencies)
// ──────────────────────────────────────────────
module staticWebApp 'modules/staticwebapp.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
  }
}

// ──────────────────────────────────────────────
// Compute — depends on monitoring, data, AI, communication, networking
// ──────────────────────────────────────────────
module functions 'modules/functions.bicep' = {
  params: {
    location: location
    environment: environment
    projectName: projectName
    appInsightsConnectionString: monitoring.outputs.appInsightsConnectionString
    cosmosEndpoint: cosmos.outputs.accountEndpoint
    cosmosDatabase: cosmos.outputs.databaseName
    storageAccountName: storage.outputs.storageAccountName
    openaiEndpoint: openai.outputs.endpoint
    openaiDeployment: openai.outputs.deploymentName
    communicationEndpoint: communication.outputs.endpoint
    docIntelligenceEndpoint: docIntelligence.outputs.endpoint
    contentUnderstandingEndpoint: contentUnderstanding.outputs.endpoint
    appSubnetId: networking.outputs.appSubnetId
  }
}

// ──────────────────────────────────────────────
// RBAC — wire Function App managed identity to all data/AI resources
// Uses a second deployment pass per module to avoid circular deps.
// Note: data modules are called WITHOUT vnetId/subnet params so the PE
// resources are skipped on this pass (PEs were already created above).
// ──────────────────────────────────────────────
module cosmosRbac 'modules/cosmos.bicep' = {
  name: 'cosmos-rbac'
  params: {
    location: location
    environment: environment
    projectName: projectName
    functionAppPrincipalId: functions.outputs.principalId
  }
}

module storageRbac 'modules/storage.bicep' = {
  name: 'storage-rbac'
  params: {
    location: location
    environment: environment
    projectName: projectName
    functionAppPrincipalId: functions.outputs.principalId
  }
}

module openaiRbac 'modules/openai.bicep' = {
  name: 'openai-rbac'
  params: {
    location: location
    environment: environment
    projectName: projectName
    functionAppPrincipalId: functions.outputs.principalId
  }
}

module docIntelligenceRbac 'modules/docintelligence.bicep' = {
  name: 'docintelligence-rbac'
  params: {
    location: location
    environment: environment
    projectName: projectName
    functionAppPrincipalId: functions.outputs.principalId
  }
}

module contentUnderstandingRbac 'modules/contentunderstanding.bicep' = {
  name: 'contentunderstanding-rbac'
  params: {
    location: location
    environment: environment
    projectName: projectName
    functionAppPrincipalId: functions.outputs.principalId
  }
}

// ──────────────────────────────────────────────
// Outputs
// ──────────────────────────────────────────────
output cosmosEndpoint string = cosmos.outputs.accountEndpoint
output cosmosDatabase string = cosmos.outputs.databaseName
output storageAccountName string = storage.outputs.storageAccountName
output storageBlobEndpoint string = storage.outputs.storageBlobEndpoint
output openaiEndpoint string = openai.outputs.endpoint
output openaiDeployment string = openai.outputs.deploymentName
output functionAppHostname string = functions.outputs.defaultHostName
output swaHostname string = staticWebApp.outputs.defaultHostname
output communicationEndpoint string = communication.outputs.endpoint
output docIntelligenceEndpoint string = docIntelligence.outputs.endpoint
output contentUnderstandingEndpoint string = contentUnderstanding.outputs.endpoint
