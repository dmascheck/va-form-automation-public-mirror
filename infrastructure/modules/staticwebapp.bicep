// Static Web App — React frontend (Free tier for demo)
param location string
param environment string
param projectName string

var swaName = 'swa-${projectName}-${environment}'

resource staticWebApp 'Microsoft.Web/staticSites@2024-11-01' = {
  name: swaName
  location: location
  sku: {
    name: 'Free'
    tier: 'Free'
  }
  properties: {}
}

output defaultHostname string = staticWebApp.properties.defaultHostname
output resourceId string = staticWebApp.id
