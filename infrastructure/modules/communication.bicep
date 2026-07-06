// Azure Communication Services — email notifications
param environment string
param projectName string

var communicationName = 'acs-${projectName}-${environment}'

resource communication 'Microsoft.Communication/communicationServices@2025-05-01' = {
  name: communicationName
  location: 'global'
  properties: {
    dataLocation: 'unitedstates'
  }
}

output endpoint string = 'https://${communicationName}.unitedstates.communication.azure.com'
output resourceId string = communication.id
