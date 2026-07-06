// Azure Functions — Python v2 programming model, Linux, B1
param location string
param environment string
param projectName string

// Wired from other modules
param appInsightsConnectionString string
param cosmosEndpoint string
param cosmosDatabase string
param storageAccountName string
param openaiEndpoint string
param openaiDeployment string
param communicationEndpoint string
param docIntelligenceEndpoint string = ''
param contentUnderstandingEndpoint string = ''

@description('Subnet ID for Function App VNet integration. Must be delegated to Microsoft.Web/serverFarms. Empty disables VNet integration.')
param appSubnetId string = ''

var planName = 'plan-${projectName}-${environment}'
var functionAppName = 'func-${projectName}-${environment}'
var enableVnetIntegration = !empty(appSubnetId)

resource plan 'Microsoft.Web/serverfarms@2024-11-01' = {
  name: planName
  location: location
  kind: 'linux'
  sku: {
    name: 'B1'
    tier: 'Basic'
  }
  properties: {
    reserved: true
  }
}

resource functionApp 'Microsoft.Web/sites@2024-11-01' = {
  name: functionAppName
  location: location
  kind: 'functionapp,linux'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    // VNet integration — required so the Function App can reach Cosmos via PE
    // and so the host can validate function keys against storage PEs. The
    // subnet must be delegated to Microsoft.Web/serverFarms (handled in
    // networking.bicep).
    virtualNetworkSubnetId: enableVnetIntegration ? appSubnetId : null
    siteConfig: {
      linuxFxVersion: 'Python|3.11'
      alwaysOn: true
      // Route all outbound traffic through the VNet (set to true if you need
      // egress to flow through a NAT Gateway or firewall in the same VNet).
      vnetRouteAllEnabled: false
      cors: {
        allowedOrigins: [
          '*'
        ]
      }
      appSettings: [
        { name: 'AzureWebJobsStorage__accountName', value: storageAccountName }
        { name: 'FUNCTIONS_EXTENSION_VERSION', value: '~4' }
        { name: 'FUNCTIONS_WORKER_RUNTIME', value: 'python' }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsightsConnectionString }
        { name: 'COSMOS_ENDPOINT', value: cosmosEndpoint }
        { name: 'COSMOS_DATABASE', value: cosmosDatabase }
        { name: 'AZURE_OPENAI_ENDPOINT', value: openaiEndpoint }
        { name: 'AZURE_OPENAI_DEPLOYMENT', value: openaiDeployment }
        { name: 'ACS_ENDPOINT', value: communicationEndpoint }
        { name: 'DOCUMENT_INTELLIGENCE_ENDPOINT', value: docIntelligenceEndpoint }
        { name: 'CONTENT_UNDERSTANDING_ENDPOINT', value: contentUnderstandingEndpoint }
      ]
    }
  }
}

output functionAppName string = functionApp.name
output principalId string = functionApp.identity.principalId
output defaultHostName string = functionApp.properties.defaultHostName
