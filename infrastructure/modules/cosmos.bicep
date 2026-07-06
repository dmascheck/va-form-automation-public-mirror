// Cosmos DB NoSQL — serverless, 4 containers, PE-only access (MCAPS)
param location string
param environment string
param projectName string

@description('IP addresses (CIDR or single IPs) allowed to reach Cosmos publicly. Empty list keeps the account fully PE-only. Note: even one IP rule keeps publicNetworkAccess=Disabled — the firewall still applies via the management plane.')
param allowedIpRanges array = [
  '108.237.80.32' // Dan home/office — Portal Data Explorer access
]

@description('Subnet ID to attach the Cosmos Private Endpoint to. Empty disables PE provisioning (use only for non-MCAPS dev).')
param privateEndpointSubnetId string = ''

@description('VNet ID to link the privatelink.documents.azure.com DNS zone to. Required when privateEndpointSubnetId is set.')
param vnetId string = ''

var accountName = 'cosmos-${projectName}-${environment}'
var databaseName = 'va-forms'
var enablePrivateEndpoint = !empty(privateEndpointSubnetId) && !empty(vnetId)

var containers = [
  { name: 'veterans', partitionKeyPath: '/username' }
  // form-submissions: 24h TTL so demo runs auto-clean. Admin /purge endpoint
  // is the manual override; this is the safety net for when no one purges.
  { name: 'form-submissions', partitionKeyPath: '/form_id', defaultTtl: 86400 }
  { name: 'appointments', partitionKeyPath: '/doctor_id' }
  { name: 'form-intake', partitionKeyPath: '/intake_id' }
  // upload-jobs: short-lived OCR job state for the upload flow. 1h TTL is
  // generous — typical job lives < 2 min from upload to review-submit.
  { name: 'upload-jobs', partitionKeyPath: '/id', defaultTtl: 3600 }
]

resource cosmosAccount 'Microsoft.DocumentDB/databaseAccounts@2025-04-15' = {
  name: accountName
  location: location
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    capabilities: [
      { name: 'EnableServerless' }
    ]
    locations: [
      {
        locationName: location
        failoverPriority: 0
      }
    ]
    consistencyPolicy: {
      defaultConsistencyLevel: 'Session'
    }
    disableLocalAuth: true
    publicNetworkAccess: 'Disabled'
    enableAutomaticFailover: true
    ipRules: [for ip in allowedIpRanges: { ipAddressOrRange: ip }]
    // INTENTIONALLY NOT DECLARED (Azure auto-injects, no project opinion):
    //   defaultIdentity, minimalTlsVersion, analyticalStorageConfiguration,
    //   enablePerRegionPerPartitionAutoscale, sqlEndpoint
    // Filter what-if output with scripts/whatif-filter.sh instead of
    // polluting Bicep with Azure defaults that drift across API versions.
  }
}

resource database 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2025-04-15' = {
  parent: cosmosAccount
  name: databaseName
  properties: {
    resource: {
      id: databaseName
    }
  }
}

resource cosmosContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2025-04-15' = [
  for c in containers: {
    parent: database
    name: c.name
    properties: {
      resource: {
        id: c.name
        partitionKey: {
          paths: [c.partitionKeyPath]
          kind: 'Hash'
        }
        // Optional per-container TTL. -1 (none) lets items live forever;
        // a positive int auto-deletes items N seconds after defaultTtl.
        defaultTtl: c.?defaultTtl ?? -1
      }
    }
  }
]

// Cosmos DB SQL RBAC — assigns Data Contributor to a principal
param functionAppPrincipalId string = ''

// Built-in Data Contributor role
var cosmosDataContributorRoleId = '00000000-0000-0000-0000-000000000002'

resource cosmosRbac 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2025-04-15' = if (!empty(functionAppPrincipalId)) {
  parent: cosmosAccount
  name: guid(cosmosAccount.id, functionAppPrincipalId, cosmosDataContributorRoleId)
  properties: {
    roleDefinitionId: '${cosmosAccount.id}/sqlRoleDefinitions/${cosmosDataContributorRoleId}'
    principalId: functionAppPrincipalId
    scope: cosmosAccount.id
  }
}

// ─────────────────────────────────────────────────────────────────────────
// Private Endpoint + DNS for SQL group (MCAPS requirement)
//
// Originally provisioned via az CLI 2026-05-15 (Cosmos 503 fix) — migrated
// to Bicep 2026-06-05. The PE alone is not enough: a private DNS zone
// linked to the consuming VNet is required so `cosmos-*.documents.azure.com`
// resolves to the 10.0.2.x private IP instead of the public endpoint.
// ─────────────────────────────────────────────────────────────────────────

resource cosmosPrivateDnsZone 'Microsoft.Network/privateDnsZones@2024-06-01' = if (enablePrivateEndpoint) {
  name: 'privatelink.documents.azure.com'
  location: 'global'
}

resource cosmosPrivateDnsVnetLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = if (enablePrivateEndpoint) {
  parent: cosmosPrivateDnsZone
  name: 'cosmos-dns-link'
  location: 'global'
  properties: {
    virtualNetwork: {
      id: vnetId
    }
    registrationEnabled: false
  }
}

resource cosmosPrivateEndpoint 'Microsoft.Network/privateEndpoints@2025-05-01' = if (enablePrivateEndpoint) {
  name: 'pe-cosmos-${projectName}-${environment}'
  location: location
  properties: {
    subnet: {
      id: privateEndpointSubnetId
    }
    privateLinkServiceConnections: [
      {
        name: 'cosmos-pe-connection'
        properties: {
          privateLinkServiceId: cosmosAccount.id
          // 'Sql' (capitalized) for Cosmos SQL API — differs from storage which uses lowercase 'blob'/'file'/etc.
          groupIds: ['Sql']
        }
      }
    ]
  }
}

resource cosmosPeDnsZoneGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2025-05-01' = if (enablePrivateEndpoint) {
  parent: cosmosPrivateEndpoint
  name: 'cosmos-dns-zone-group'
  properties: {
    privateDnsZoneConfigs: [
      {
        name: 'cosmos'
        properties: {
          privateDnsZoneId: cosmosPrivateDnsZone.id
        }
      }
    ]
  }
  dependsOn: [
    cosmosPrivateDnsVnetLink
  ]
}

output accountEndpoint string = cosmosAccount.properties.documentEndpoint
output accountId string = cosmosAccount.id
output accountName string = cosmosAccount.name
output databaseName string = databaseName
