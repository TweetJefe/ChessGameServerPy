param([string]$JavaHome = $env:JAVA_HOME)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$tlsRoot = Join-Path $projectRoot '.local/tls'
New-Item -ItemType Directory -Force -Path $tlsRoot | Out-Null
$certificate = Join-Path $tlsRoot 'localhost.crt'
$key = Join-Path $tlsRoot 'localhost.key'
$trustStore = Join-Path $tlsRoot 'truststore.p12'
if (-not (Test-Path -LiteralPath $certificate) -or -not (Test-Path -LiteralPath $key)) {
    $opensslCommand = Get-Command openssl -ErrorAction SilentlyContinue
    $openssl = if ($opensslCommand) { $opensslCommand.Source } else { 'C:/Program Files/Git/usr/bin/openssl.exe' }
    if (-not (Test-Path -LiteralPath $openssl)) { throw 'OpenSSL is required to generate local TLS files.' }
    & $openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout $key -out $certificate -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1'
    if ($LASTEXITCODE -ne 0) { throw 'Local certificate generation failed.' }
}
if (-not (Test-Path -LiteralPath $trustStore)) {
    if (-not $JavaHome) {
        $jdk = Get-ChildItem -LiteralPath (Join-Path $env:USERPROFILE '.jdks') -Directory |
            Where-Object Name -Like '*21*' | Sort-Object Name -Descending | Select-Object -First 1
        if ($jdk) { $JavaHome = $jdk.FullName }
    }
    $keytool = Join-Path $JavaHome 'bin/keytool.exe'
    if (-not (Test-Path -LiteralPath $keytool)) { throw 'Set JAVA_HOME to JDK 21.' }
    & $keytool -importcert -noprompt -alias mobachess-local -file $certificate -keystore $trustStore -storetype PKCS12 -storepass changeit
    if ($LASTEXITCODE -ne 0) { throw 'Local truststore creation failed.' }
}
Write-Host "Local TLS certificate: $certificate"
Write-Host "Client truststore: $trustStore"
