// Azure AI Content Understanding (Foundry Tools) — schema-driven document
// extraction with confidence + grounding + multi-model cross-validation.
// Replaces the hand-rolled Doc Intel + GPT-4o vision pipeline.
//
// Ships as an Azure AI Foundry account (kind: AIServices) which exposes
// the Content Understanding API surface at /contentunderstanding/analyzers.
// GA API: 2025-11-01.
//
// Region note: eastus2 IS supported per Microsoft docs as of 2025-11 GA.
// MCAPS note: managed identity + private endpoint + customer-managed keys
// all supported (verified in Content Understanding 2025-11 GA release notes).
param location string
param environment string
param projectName string

var accountName = 'cu-${projectName}-${environment}'

resource contentUnderstanding 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: accountName
  location: location
  kind: 'AIServices'
  sku: {
    // S0 is required for Content Understanding (no free tier as of GA).
    name: 'S0'
  }
  properties: {
    customSubDomainName: accountName
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
  }
}

// RBAC — Cognitive Services User role for Function App's managed identity.
// This role grants data-plane access (analyzer CRUD + document analyze)
// via Entra ID tokens, no API keys.
param functionAppPrincipalId string = ''

var cognitiveServicesUserRoleId = 'a97b65f3-24c7-4388-baec-2e87135dc908'
// AIServices kind uses GPT completion models internally for field extraction.
// The MI needs OpenAI User role in addition to Cognitive Services User.
var cognitiveServicesOpenAIUserRoleId = '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'

resource rbacCognitiveServicesUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (functionAppPrincipalId != '') {
  name: guid(contentUnderstanding.id, functionAppPrincipalId, cognitiveServicesUserRoleId)
  scope: contentUnderstanding
  properties: {
    principalId: functionAppPrincipalId
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUserRoleId)
    principalType: 'ServicePrincipal'
  }
}

resource rbacCognitiveServicesOpenAIUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (functionAppPrincipalId != '') {
  name: guid(contentUnderstanding.id, functionAppPrincipalId, cognitiveServicesOpenAIUserRoleId)
  scope: contentUnderstanding
  properties: {
    principalId: functionAppPrincipalId
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      cognitiveServicesOpenAIUserRoleId
    )
    principalType: 'ServicePrincipal'
  }
}

output endpoint string = contentUnderstanding.properties.endpoint
output accountName string = contentUnderstanding.name
