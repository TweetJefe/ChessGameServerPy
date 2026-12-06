param(
    [ValidateSet('alice-local', 'bob-local')][string]$Ticket = 'alice-local',
    [string]$ClientRoot = (Join-Path $env:USERPROFILE 'IdeaProjects/Moba Chess'),
    [string]$ServerUrl = 'wss://localhost:8765/ws',
    [string]$JavaHome = $env:JAVA_HOME
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not $JavaHome) {
    $jdk = Get-ChildItem -LiteralPath (Join-Path $env:USERPROFILE '.jdks') -Directory |
        Where-Object Name -Like '*21*' | Sort-Object Name -Descending | Select-Object -First 1
    if ($jdk) { $JavaHome = $jdk.FullName }
}
if (-not $JavaHome) { throw 'Set JAVA_HOME to JDK 21.' }
$env:JAVA_HOME = $JavaHome
$env:PATH = "$(Join-Path $JavaHome 'bin');$env:PATH"
$trustStore = Join-Path $projectRoot '.local/tls/truststore.p12'
if (-not (Test-Path -LiteralPath $trustStore)) { throw 'Run tools/dev/dev_tls.ps1 first.' }
Push-Location $ClientRoot
try {
    & './gradlew.bat' ':client-libgdx:run' "-PserverUrl=$ServerUrl" "-Pticket=$Ticket" "-PtrustStore=$trustStore"
    if ($LASTEXITCODE -ne 0) { throw 'Client exited with an error.' }
} finally { Pop-Location }
