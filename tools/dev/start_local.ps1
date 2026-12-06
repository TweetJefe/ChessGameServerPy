param(
    [int]$Port = 8765,
    [ValidateSet('draft', 'ordinary', 'ebisu', 'ebisu_demo', 'heroes', 'three_heroes_demo', 'next_three_heroes_demo', 'terrain_trio_demo', 'life_trio_demo', 'final_five_demo')][string]$GameSetup = 'draft'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
Push-Location $projectRoot
try {
    & (Join-Path $PSScriptRoot 'dev_tls.ps1')
    $env:MOBACHESS_LOCAL_MODE = 'true'
    $env:MOBACHESS_GAME_SETUP = $GameSetup
    $env:MOBACHESS_PORT = "$Port"
    $env:MOBACHESS_TLS_CERTIFICATE = Join-Path $projectRoot '.local/tls/localhost.crt'
    $env:MOBACHESS_TLS_KEY = Join-Path $projectRoot '.local/tls/localhost.key'
    & (Join-Path $projectRoot '.venv/Scripts/python.exe') -m mobachess_server.main
    if ($LASTEXITCODE -ne 0) { throw 'Game server exited with an error.' }
} finally { Pop-Location }
