#requires -Version 7.0
<#
.SYNOPSIS
  Stop the P1 local recognition stack.
.DESCRIPTION
  Terminates the API, Worker and Nuxt processes recorded by start-local.ps1,
  then stops the PostgreSQL container. Data and the PostgreSQL volume are kept
  unless -RemoveData is passed.
#>
[CmdletBinding()]
param(
    [string]$DataRoot = '',
    [switch]$KeepPostgres,
    [switch]$RemovePostgres,
    [switch]$RemoveData
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$layoutCandidates = @(
    (Join-Path $PSScriptRoot '../lib/layout.ps1'),
    (Join-Path $PSScriptRoot '../../scripts/lib/layout.ps1')
)
$layoutPath = $null
foreach ($candidate in $layoutCandidates) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $layoutPath = $candidate; break }
}
if (!$layoutPath) { throw 'scripts/lib/layout.ps1 was not found next to the local stop script.' }
. $layoutPath

if (!$DataRoot) { $DataRoot = Get-LayoutDefaultDataRoot }
$DataRoot = Get-LayoutNormalizedPath -Path $DataRoot -BaseDirectory (Get-Location).ProviderPath
$statePath = Join-Path $DataRoot 'local-run.json'

function Get-ListenerProcessId([int]$Port) {
    if ($Port -le 0) { return 0 }
    foreach ($line in @(& netstat -ano -p TCP 2>$null)) {
        if ($line -match ":$Port\s+\S+\s+LISTENING\s+(\d+)\s*$") { return [int]$Matches[1] }
    }
    return 0
}

function Stop-Tree([int]$ProcessId, [string]$Name) {
    $process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if (!$process) {
        Write-Host "    $Name ($ProcessId) is not running." -ForegroundColor DarkGray
        return
    }
    Write-Host "    Stopping $Name ($ProcessId)" -ForegroundColor Cyan
    & taskkill /PID $ProcessId /T /F 2>$null | Out-Null
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (!(Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { return }
        Start-Sleep -Milliseconds 250
    }
    throw "Could not stop $Name ($ProcessId)."
}

if (!(Test-Path -LiteralPath $statePath)) {
    Write-Host "No local stack state found at $statePath." -ForegroundColor Yellow
}
else {
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    foreach ($name in @('web', 'worker', 'api')) {
        $targets = [System.Collections.Generic.List[int]]::new()
        $value = $state.processes.PSObject.Properties[$name]
        if ($value -and $value.Value) { $targets.Add([int]$value.Value) }
        $url = switch ($name) {
            'web' { [string]$state.webUrl }
            'worker' { [string]$state.workerUrl }
            'api' { [string]$state.apiUrl }
        }
        $port = 0
        if ($url) { try { $port = ([Uri]$url).Port } catch { $port = 0 } }
        $listener = Get-ListenerProcessId $port
        if ($listener -gt 0 -and !$targets.Contains($listener)) { $targets.Add($listener) }
        foreach ($target in $targets) { Stop-Tree $target $name }
    }

    if (!$KeepPostgres) {
        $container = [string]$state.postgres.container
        if ($container) {
            $running = (@(& docker ps --filter "name=^/$container$" --format '{{.Names}}') -join '').Trim()
            if ($running -eq $container) {
                Write-Host "    Stopping PostgreSQL container $container" -ForegroundColor Cyan
                & docker stop $container 1>$null | Out-Null
            }
            if ($RemovePostgres) {
                & docker rm -f $container 1>$null 2>$null
            }
        }
    }
    Remove-Item -LiteralPath $statePath -Force
}

if ($RemoveData) {
    $resolved = [System.IO.Path]::GetFullPath($DataRoot)
    $expected = Get-LayoutDefaultDataRoot
    if ($resolved -eq $expected) {
        Write-Host "    Removing local data directory $resolved" -ForegroundColor Yellow
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
    else {
        throw "Refusing to remove a custom DataRoot automatically: $resolved"
    }
}

Write-Host 'Local stack stopped.' -ForegroundColor Green
