// VNet + subnets for the VA Form Automation project.
//
// Owns ONLY the network fabric. Private Endpoints + DNS zones live with
// their target resources (cosmos.bicep, storage.bicep) — this keeps each
// resource module self-contained and lets you opt-out of network isolation
// per-service.
//
// Originally provisioned via az CLI 2026-05-15 (Cosmos 503 fix) — migrated
// to Bicep 2026-06-05 to make fresh-RG reprovisioning possible.

@description('Azure region for VNet')
param location string

@description('Project name (used in resource naming)')
@minLength(3)
param projectName string

@description('Environment suffix (dev/staging/prod)')
@minLength(2)
param environment string

@description('VNet address space. /16 is the project default.')
param vnetAddressPrefix string = '10.0.0.0/16'

@description('Subnet for App Service / Function App VNet integration. Must be delegated to Microsoft.Web/serverFarms.')
param appSubnetPrefix string = '10.0.1.0/24'

@description('Subnet for Private Endpoints. PE network policies disabled.')
param privateEndpointSubnetPrefix string = '10.0.2.0/24'

@description('Optional: ID of an existing NSG to attach to subnet-app. In MCAPS tenants, the platform auto-creates an NSG named `{vnet}-subnet-app-nsg-{region}` when a webapp delegation exists — pass its resourceId here to keep Bicep in sync with the live state. Leave empty for non-MCAPS deployments.')
param appSubnetNetworkSecurityGroupId string = ''

var vnetName = 'vnet-${projectName}-${environment}'

resource vnet 'Microsoft.Network/virtualNetworks@2025-05-01' = {
  name: vnetName
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [vnetAddressPrefix]
    }
    subnets: [
      {
        name: 'subnet-app'
        properties: {
          addressPrefix: appSubnetPrefix
          delegations: [
            {
              // Name is '0' (not a descriptive label) because the original
              // subnet was created via az CLI which auto-assigns numeric
              // names. Changing the name forces a delegation recreate, which
              // would disrupt the Function App VNet integration. Keep as-is.
              name: '0'
              properties: {
                serviceName: 'Microsoft.Web/serverFarms'
              }
            }
          ]
          privateEndpointNetworkPolicies: 'Disabled'
          privateLinkServiceNetworkPolicies: 'Enabled'
          networkSecurityGroup: empty(appSubnetNetworkSecurityGroupId) ? null : {
            id: appSubnetNetworkSecurityGroupId
          }
        }
      }
      {
        name: 'subnet-private-endpoints'
        properties: {
          addressPrefix: privateEndpointSubnetPrefix
          privateEndpointNetworkPolicies: 'Disabled'
          privateLinkServiceNetworkPolicies: 'Enabled'
        }
      }
    ]
  }
}

output vnetName string = vnet.name
output vnetId string = vnet.id
output appSubnetId string = '${vnet.id}/subnets/subnet-app'
output privateEndpointSubnetId string = '${vnet.id}/subnets/subnet-private-endpoints'
