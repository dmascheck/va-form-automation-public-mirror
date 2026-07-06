// Azure AI Document Intelligence — OCR/form extraction for VA form intake
param location string
param environment string
param projectName string

var accountName = 'docint-${projectName}-${environment}'

resource documentIntelligence 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: accountName
  location: location
  kind: 'FormRecognizer'
  sku: {
    name: 'F0' // Free tier — 500 pages/month, sufficient for demo
  }
  properties: {
    customSubDomainName: accountName
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
  }
}

// RBAC — Cognitive Services User for Function App
param functionAppPrincipalId string = ''

var cognitiveServicesUserRoleId = 'a97b65f3-24c7-4388-baec-2e87135dc908'

resource rbacCognitiveServicesUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (functionAppPrincipalId != '') {
  name: guid(documentIntelligence.id, functionAppPrincipalId, cognitiveServicesUserRoleId)
  scope: documentIntelligence
  properties: {
    principalId: functionAppPrincipalId
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUserRoleId)
    principalType: 'ServicePrincipal'
  }
}

output endpoint string = documentIntelligence.properties.endpoint
output accountName string = documentIntelligence.name
