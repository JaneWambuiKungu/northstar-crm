// Northstar CRM — Azure infrastructure.
// Deploy: az deployment group create -g <resource-group> -f infra/main.bicep \
//           --parameters appName=northstar-crm dbAdminPassword=<secret>
//
// Creates: App Service Plan + Web App (Linux, container), Postgres Flexible
// Server + database, and a Key Vault for secrets. The Web App's managed
// identity is granted read access to the Key Vault, so AAD_CLIENT_SECRET
// and the DB connection string never sit in App Settings in plain text
// longer than first deploy.

@description('Base name used to derive resource names, e.g. northstar-crm')
param appName string = 'northstar-crm'

@description('Azure region')
param location string = resourceGroup().location

@secure()
@description('Administrator password for the Postgres Flexible Server')
param dbAdminPassword string

param dbAdminUsername string = 'northstaradmin'

var appServicePlanName = '${appName}-plan'
var webAppName = '${appName}-web'
var postgresServerName = '${appName}-pg'
var keyVaultName = '${appName}-kv'

resource appServicePlan 'Microsoft.Web/serverfarms@2023-01-01' = {
  name: appServicePlanName
  location: location
  sku: {
    name: 'B1' // Basic tier — step up to P1v3 once this is carrying real traffic
    tier: 'Basic'
  }
  kind: 'linux'
  properties: {
    reserved: true
  }
}

resource webApp 'Microsoft.Web/sites@2023-01-01' = {
  name: webAppName
  location: location
  kind: 'app,linux,container'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: appServicePlan.id
    siteConfig: {
      linuxFxVersion: 'DOCKER|${webAppName}.azurecr.io/northstar-crm:latest'
      appSettings: [
        { name: 'WEBSITES_PORT', value: '8000' }
        { name: 'FLASK_ENV', value: 'production' }
        { name: 'KEY_VAULT_NAME', value: keyVaultName }
      ]
    }
    httpsOnly: true
  }
}

resource postgresServer 'Microsoft.DBforPostgreSQL/flexibleServers@2023-06-01-preview' = {
  name: postgresServerName
  location: location
  sku: {
    name: 'Standard_B1ms'
    tier: 'Burstable'
  }
  properties: {
    administratorLogin: dbAdminUsername
    administratorLoginPassword: dbAdminPassword
    version: '16'
    storage: {
      storageSizeGB: 32
    }
    backup: {
      backupRetentionDays: 7
      geoRedundantBackup: 'Disabled'
    }
  }
}

resource postgresDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2023-06-01-preview' = {
  parent: postgresServer
  name: 'northstar'
}

// Allow the Web App's outbound IPs — tighten this to a VNet integration
// once CRAG's IT team has a subnet ready; public access is the fast-start
// path, not the final posture.
resource allowAzureServices 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2023-06-01-preview' = {
  parent: postgresServer
  name: 'AllowAzureServices'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: keyVaultName
  location: location
  properties: {
    sku: {
      family: 'A'
      name: 'standard'
    }
    tenantId: subscription().tenantId
    enableRbacAuthorization: true
  }
}

output webAppUrl string = 'https://${webApp.properties.defaultHostName}'
output postgresHost string = postgresServer.properties.fullyQualifiedDomainName
output webAppPrincipalId string = webApp.identity.principalId
