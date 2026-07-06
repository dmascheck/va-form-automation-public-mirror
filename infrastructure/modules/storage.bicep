// Storage Account — PDF output + form catalog blobs
param location string
@minLength(2)
param environment string
@minLength(3)
param projectName string

@description('Subnet ID to attach storage Private Endpoints to. Empty disables PE provisioning (use only for non-MCAPS dev).')
param privateEndpointSubnetId string = ''

@description('VNet ID to link the privatelink.* storage DNS zones to. Required when privateEndpointSubnetId is set.')
param vnetId string = ''

// Storage names: 3-24 lowercase alphanumeric only
var storageAccountName = 'st${replace(projectName, '-', '')}${environment}'
var peSubResourceTypes = ['blob', 'file', 'queue', 'table']
var enablePrivateEndpoints = !empty(privateEndpointSubnetId) && !empty(vnetId)
// Extract VNet name from VNet ID for use in the DNS link resource name
var vnetNameFromId = empty(vnetId) ? '' : last(split(vnetId, '/'))

resource storageAccount 'Microsoft.Storage/storageAccounts@2025-01-01' = {
  name: storageAccountName
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2025-01-01' = {
  parent: storageAccount
  name: 'default'
}

resource pdfContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2025-01-01' = {
  parent: blobService
  name: 'va-pdfs'
}

resource catalogContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2025-01-01' = {
  parent: blobService
  name: 'form-catalog'
}

// ──────────────────────────────────────────────────────────────────────────
// Private Endpoints + DNS (MCAPS requirement)
//
// When storage has publicNetworkAccess=Disabled (MCAPS baseline), the
// Functions host needs a private network path to read function keys, host
// keys, and lease blobs from AzureWebJobsStorage. Without these PEs every
// call to a function-key-gated endpoint returns HTTP 500 in ~100ms with no
// body — the host fails the auth-precheck before Python ever runs.
//
// Originally provisioned via az CLI on 2026-06-03 (out-of-band) — migrated
// to Bicep on 2026-06-05. See:
//   Logs/decisions/2026-06-03-storage-private-endpoints.md
//
// VNet + subnet IDs are passed in from main.bicep → networking.bicep so
// this module no longer needs `existing` lookups (which don't trigger
// implicit dependency ordering in a fresh-RG deployment).
// ──────────────────────────────────────────────────────────────────────────

resource privateDnsZones 'Microsoft.Network/privateDnsZones@2024-06-01' = [
  for sub in peSubResourceTypes: if (enablePrivateEndpoints) {
    name: 'privatelink.${sub}.${az.environment().suffixes.storage}'
    location: 'global'
  }
]

resource privateDnsVnetLinks 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [
  for (sub, i) in peSubResourceTypes: if (enablePrivateEndpoints) {
    parent: privateDnsZones[i]
    name: 'link-${vnetNameFromId}'
    location: 'global'
    properties: {
      virtualNetwork: {
        id: vnetId
      }
      registrationEnabled: false
    }
  }
]

resource storagePrivateEndpoints 'Microsoft.Network/privateEndpoints@2025-05-01' = [
  for sub in peSubResourceTypes: if (enablePrivateEndpoints) {
    name: 'pe-st-${sub}-${projectName}-${environment}'
    location: location
    properties: {
      subnet: {
        id: privateEndpointSubnetId
      }
      privateLinkServiceConnections: [
        {
          name: 'conn-${sub}'
          properties: {
            privateLinkServiceId: storageAccount.id
            groupIds: [sub]
          }
        }
      ]
    }
  }
]

resource storagePeDnsZoneGroups 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2025-05-01' = [
  for (sub, i) in peSubResourceTypes: if (enablePrivateEndpoints) {
    parent: storagePrivateEndpoints[i]
    name: 'default'
    properties: {
      privateDnsZoneConfigs: [
        {
          name: sub
          properties: {
            privateDnsZoneId: privateDnsZones[i].id
          }
        }
      ]
    }
    dependsOn: [
      privateDnsVnetLinks[i]
    ]
  }
]

// RBAC — Storage Blob Data Owner for Functions host + app data
param functionAppPrincipalId string = ''

var storageBlobDataOwnerRoleId = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'

resource storageRbac 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(functionAppPrincipalId)) {
  name: guid(storageAccount.id, functionAppPrincipalId, storageBlobDataOwnerRoleId)
  scope: storageAccount
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataOwnerRoleId)
    principalId: functionAppPrincipalId
    principalType: 'ServicePrincipal'
  }
}

output storageAccountName string = storageAccount.name
output storageAccountId string = storageAccount.id
output storageBlobEndpoint string = storageAccount.properties.primaryEndpoints.blob
