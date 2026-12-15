#requires -Version 7.0
<#
.SYNOPSIS
  Start the P1 local recognition stack: PostgreSQL, API, Worker and Nuxt web.
.DESCRIPTION
  Runs the real API and Worker as local .NET processes on this machine's CPU.
  Only PostgreSQL uses Docker. Recognition tools come from bootstrap-local-runtime.ps1.
  State is written to <DataRoot>/local-run.json so stop-local.ps1 can clean up.
#>
[CmdletBinding()]
param(
    [string]$DataRoot = '',
    [string]$RuntimeRoot = '',
    [int]$ApiPort = 5080,
    [int]$WorkerPort = 5081,
    [int]$WebPort = 3000,
    [int]$PostgresPort = 55432,
    [int]$RecognitionTimeoutSeconds = 1800,
    [string]$PostgresContainer = 'musicrecognition-local-postgres',
    [string]$PostgresVolume = 'musicrecognition-local-pgdata',
    [string]$PostgresImage = 'postgres:17-alpine',
    [string]$OfflineMsi = '',
    [string]$PopplerDirectory = '',
    [switch]$SkipRuntimeBootstrap,
    [switch]$SkipWeb,
    [switch]$NoBuild,
    [switch]$RecreatePostgres
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$root = (Resolve-Path "$PSScriptRoot/../..").Path
if (!$IsWindows) { throw 'The P1 local runner currently supports Windows only.' }

$layoutCandidates = @(
    (Join-Path $PSScriptRoot '../lib/layout.ps1'),
    (Join-Path $PSScriptRoot '../../scripts/lib/layout.ps1')
)
$layoutPath = $null
foreach ($candidate in $layoutCandidates) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $layoutPath = $candidate; break }
}
if (!$layoutPath) { throw 'scripts/lib/layout.ps1 was not found next to the local start script.' }
. $layoutPath
$repository = Get-LayoutRepository -RepositoryRoot $root
$root = $repository.Root

if (!$DataRoot) { $DataRoot = Get-LayoutDefaultDataRoot }
if (!$RuntimeRoot) { $RuntimeRoot = Get-LayoutDefaultRuntimeRoot }
$currentDirectory = (Get-Location).ProviderPath
$DataRoot = Get-LayoutNormalizedPath -Path $DataRoot -BaseDirectory $currentDirectory
$RuntimeRoot = Get-LayoutNormalizedPath -Path $RuntimeRoot -BaseDirectory $currentDirectory
$statePath = Join-Path $DataRoot 'local-run.json'
$logRoot = Join-Path $DataRoot 'logs'
$databaseName = 'recognitiondb'
$databaseUser = 'postgres'
$databasePassword = 'musicrecognition-local-only'
$connectionString = "Host=127.0.0.1;Port=$PostgresPort;Database=$databaseName;Username=$databaseUser;Password=$databasePassword"

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host "    $Message" -ForegroundColor Green }
function Set-ProcessEnv([string]$Name, [string]$Value) { [Environment]::SetEnvironmentVariable($Name, $Value, 'Process') }

function Test-PortFree([int]$Port) {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
    try {
        $listener.Start()
        return $true
    }
    catch {
        return $false
    }
    finally {
        try { $listener.Stop() } catch { }
    }
}

function Assert-PortFree([int]$Port, [string]$Name) {
    if (!(Test-PortFree $Port)) { throw "$Name port $Port is already in use." }
}

function Wait-Http([string]$Url, [int]$TimeoutSeconds, [string]$Name) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $last = ''
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -TimeoutSec 3 -SkipHttpErrorCheck
            if ($response.StatusCode -eq 200) { return }
            $last = "HTTP $($response.StatusCode)"
        }
        catch {
            $last = $_.Exception.Message
        }
        Start-Sleep -Milliseconds 500
    }
    throw "$Name did not become ready at $Url within $TimeoutSeconds seconds ($last)."
}

function Wait-Postgres([string]$Container, [int]$TimeoutSeconds) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        & docker exec $Container pg_isready -U $databaseUser -d $databaseName 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return }
        Start-Sleep -Milliseconds 750
    }
    throw "PostgreSQL container '$Container' did not become ready within $TimeoutSeconds seconds."
}

function Start-LoggedProcess([string]$FilePath, [string]$Arguments, [string]$WorkingDirectory, [string]$Name) {
    $stdout = Join-Path $logRoot "$Name.out.log"
    $stderr = Join-Path $logRoot "$Name.err.log"
    Remove-Item -LiteralPath $stdout, $stderr -Force -ErrorAction SilentlyContinue
    $process = Start-Process -FilePath $FilePath -ArgumentList $Arguments -WorkingDirectory $WorkingDirectory -RedirectStandardOutput $stdout -RedirectStandardError $stderr -WindowStyle Hidden -PassThru
    return [pscustomobject]@{ Process = $process; Stdout = $stdout; Stderr = $stderr }
}

function Show-LogTail([string]$Path, [int]$Lines = 25) {
    if (!(Test-Path -LiteralPath $Path)) { return }
    Write-Host "--- $Path" -ForegroundColor Yellow
    Get-Content -LiteralPath $Path -Tail $Lines | ForEach-Object { Write-Host "    $_" }
}

function Invoke-RuntimeBootstrap([switch]$ValidateOnly) {
    $arguments = @{ RuntimeRoot = $RuntimeRoot; ValidateOnly = $ValidateOnly; WithOpenCV = $true }
    if ($OfflineMsi) { $arguments.OfflineMsi = $OfflineMsi }
    if ($PopplerDirectory) { $arguments.PopplerDirectory = $PopplerDirectory }
    $output = & "$PSScriptRoot/../setup/bootstrap-local-runtime.ps1" @arguments
    $code = $LASTEXITCODE
    $text = ($output | Out-String).Trim()
    if ($code) { throw "Local runtime bootstrap failed: $text" }
    $start = $text.IndexOf('{')
    $end = $text.LastIndexOf('}')
    if ($start -lt 0 -or $end -le $start) { throw "Local runtime bootstrap returned no JSON: $text" }
    return ($text.Substring($start, $end - $start + 1) | ConvertFrom-Json)
}

function Assert-Runtime($Runtime) {
    if ($Runtime.status -ne 'ready') { throw "Local runtime manifest status is '$($Runtime.status)'." }
    $files = @(
        (Join-Path ([string]$Runtime.engine.root) 'Audiveris.exe'),
        [string]$Runtime.engine.java,
        (Join-Path ([string]$Runtime.adapter.classes) 'musicrecognition/poc/ExportNotes.class'),
        [string]$Runtime.python.executable,
        [string]$Runtime.poppler.executable,
        [string]$Runtime.font.path
    )
    foreach ($file in $files) {
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Local runtime file is missing: $file" }
    }
}

try {
    foreach ($command in @('docker', 'dotnet')) {
        if (!(Get-Command $command -ErrorAction SilentlyContinue)) { throw "Required command not found: $command" }
    }
    if (!$SkipWeb -and !(Get-Command 'npm.cmd' -ErrorAction SilentlyContinue)) { throw 'npm.cmd was not found; install Node.js or pass -SkipWeb.' }

    if (Test-Path -LiteralPath $statePath) {
        $existing = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
        $alive = @($existing.processes.PSObject.Properties.Value | Where-Object { $_ -and (Get-Process -Id $_ -ErrorAction SilentlyContinue) })
        if ($alive.Count -gt 0) { throw "A local stack is already running ($statePath). Run scripts/local/stop-local.ps1 first." }
        Remove-Item -LiteralPath $statePath -Force
    }

    foreach ($port in @($ApiPort, $WorkerPort)) { Assert-PortFree $port 'Service' }
    if (!$SkipWeb) { Assert-PortFree $WebPort 'Web' }

    New-Item -ItemType Directory -Force -Path $DataRoot, $logRoot | Out-Null

    Write-Step 'Checking local recognition runtime'
    $runtimeManifest = (Get-LayoutRuntime -RuntimeRoot $RuntimeRoot).ManifestPath
    if ($SkipRuntimeBootstrap -and !(Test-Path -LiteralPath $runtimeManifest)) {
        throw "Runtime manifest not found: $runtimeManifest. Run without -SkipRuntimeBootstrap first."
    }
    if (!$SkipRuntimeBootstrap) {
        if (!(Test-Path -LiteralPath $runtimeManifest)) {
            Write-Step 'Bootstrapping local runtime (first run may download tools)'
            Invoke-RuntimeBootstrap | Out-Null
        }
        else {
            try { Invoke-RuntimeBootstrap -ValidateOnly | Out-Null }
            catch {
                Write-Host '    Existing runtime is incomplete; repairing it.' -ForegroundColor Yellow
                Invoke-RuntimeBootstrap | Out-Null
            }
        }
    }
    $runtime = Get-Content -LiteralPath $runtimeManifest -Raw | ConvertFrom-Json
    Assert-Runtime $runtime
    Write-Ok "Audiveris $($runtime.engine.version); Python $($runtime.python.executable)"

    Write-Step 'Starting PostgreSQL container'
    & docker info 1>$null 2>$null
    if ($LASTEXITCODE) { throw 'Docker is not running. Start Docker Desktop first.' }
    if ($RecreatePostgres) {
        & docker rm -f $PostgresContainer 1>$null 2>$null
    }
    $exists = (@(& docker ps -a --filter "name=^/$PostgresContainer$" --format '{{.Names}}') -join '').Trim()
    if ($exists -eq $PostgresContainer) {
        & docker start $PostgresContainer 1>$null | Out-Null
        if ($LASTEXITCODE) { throw "Could not start PostgreSQL container '$PostgresContainer'." }
    }
    else {
        $dockerArgs = @('run', '-d', '--name', $PostgresContainer,
            '-e', "POSTGRES_DB=$databaseName", '-e', "POSTGRES_USER=$databaseUser", '-e', "POSTGRES_PASSWORD=$databasePassword",
            '-p', "127.0.0.1:${PostgresPort}:5432", '-v', ($PostgresVolume + ':/var/lib/postgresql/data'), $PostgresImage)
        & docker @dockerArgs 1>$null | Out-Null
        if ($LASTEXITCODE) { throw "Could not create PostgreSQL container '$PostgresContainer'." }
    }
    Wait-Postgres $PostgresContainer 60
    Write-Ok "PostgreSQL ready on 127.0.0.1:$PostgresPort"

    if (!$NoBuild) {
        Write-Step 'Building API and Worker (Release)'
        & dotnet build (Join-Path $root 'MusicRecognition.Api/MusicRecognition.Api.csproj') --configuration Release --nologo -v:minimal
        if ($LASTEXITCODE) { throw 'API build failed.' }
        & dotnet build (Join-Path $root 'MusicRecognition.Worker/MusicRecognition.Worker.csproj') --configuration Release --nologo -v:minimal
        if ($LASTEXITCODE) { throw 'Worker build failed.' }
    }

    $apiDll = Join-Path $root 'MusicRecognition.Api/bin/Release/net10.0/MusicRecognition.Api.dll'
    $workerDll = Join-Path $root 'MusicRecognition.Worker/bin/Release/net10.0/MusicRecognition.Worker.dll'
    foreach ($dll in @($apiDll, $workerDll)) {
        if (!(Test-Path -LiteralPath $dll -PathType Leaf)) { throw "Build output not found: $dll" }
    }

    # Shared recognition settings. Absolute paths keep the services independent of the current directory.
    Set-ProcessEnv 'ConnectionStrings__recognitiondb' $connectionString
    Set-ProcessEnv 'Recognition__RepositoryRoot' $repository.Root
    Set-ProcessEnv 'Recognition__DataRoot' $DataRoot
    Set-ProcessEnv 'Recognition__Python' ([string]$runtime.python.executable)
    Set-ProcessEnv 'Recognition__Pdftoppm' ([string]$runtime.poppler.executable)
    Set-ProcessEnv 'Recognition__Font' ([string]$runtime.font.path)
    Set-ProcessEnv 'Recognition__AudiverisRoot' ([string]$runtime.engine.root)
    Set-ProcessEnv 'Recognition__AdapterClasses' ([string]$runtime.adapter.classes)
    Set-ProcessEnv 'Recognition__TimeoutSeconds' ([string]$RecognitionTimeoutSeconds)
    Set-ProcessEnv 'Recognition__WorkerCount' '1'
    Set-ProcessEnv 'Recognition__MinimumFreeSpaceMiB' '128'
    Set-ProcessEnv 'Recognition__ApplyMigrationsOnStart' 'true'
    # 本机引擎管理只对回环地址开放；普通服务器部署不设置这一节。
    Set-ProcessEnv 'LocalHost__Enabled' 'true'
    Set-ProcessEnv 'LocalHost__RuntimeRoot' $RuntimeRoot
    Set-ProcessEnv 'LocalHost__SetupScript' $repository.SetupScriptPath
    Set-ProcessEnv 'ASPNETCORE_ENVIRONMENT' 'Development'

    $processes = [ordered]@{}
    try {
        Write-Step "Starting API on http://127.0.0.1:$ApiPort"
        Set-ProcessEnv 'ASPNETCORE_URLS' "http://127.0.0.1:$ApiPort"
        $api = Start-LoggedProcess 'dotnet' ('"' + $apiDll + '"') (Join-Path $root 'MusicRecognition.Api') 'api'
        $processes['api'] = $api.Process.Id
        Wait-Http "http://127.0.0.1:$ApiPort/health" 60 'API'

        Write-Step "Starting Worker on http://127.0.0.1:$WorkerPort"
        Set-ProcessEnv 'ASPNETCORE_URLS' "http://127.0.0.1:$WorkerPort"
        $worker = Start-LoggedProcess 'dotnet' ('"' + $workerDll + '"') (Join-Path $root 'MusicRecognition.Worker') 'worker'
        $processes['worker'] = $worker.Process.Id
        Wait-Http "http://127.0.0.1:$WorkerPort/health" 90 'Worker'

        $web = $null
        if (!$SkipWeb) {
            $webRoot = Join-Path $root 'MusicRecognition.Web'
            if (!(Test-Path -LiteralPath (Join-Path $webRoot 'node_modules'))) {
                throw 'MusicRecognition.Web/node_modules is missing. Run npm ci in MusicRecognition.Web first.'
            }
            Write-Step "Starting Nuxt web on http://127.0.0.1:$WebPort"
            Set-ProcessEnv 'NUXT_API_BASE' "http://127.0.0.1:$ApiPort"
            Set-ProcessEnv 'NUXT_PORT' ([string]$WebPort)
            $web = Start-LoggedProcess 'cmd.exe' '/d /c npm.cmd run dev:local' $webRoot 'web'
            $processes['web'] = $web.Process.Id
            Wait-Http "http://127.0.0.1:$WebPort/" 120 'Web'
        }

        $state = [ordered]@{
            status = 'running'
            startedAt = [DateTime]::UtcNow.ToString('o')
            repositoryRoot = $root
            dataRoot = $DataRoot
            runtimeRoot = $RuntimeRoot
            apiUrl = "http://127.0.0.1:$ApiPort"
            workerUrl = "http://127.0.0.1:$WorkerPort"
            webUrl = if ($SkipWeb) { $null } else { "http://127.0.0.1:$WebPort" }
            postgres = [ordered]@{ container = $PostgresContainer; volume = $PostgresVolume; port = $PostgresPort }
            processes = $processes
            logs = [ordered]@{ apiOut = $api.Stdout; apiErr = $api.Stderr; workerOut = $worker.Stdout; workerErr = $worker.Stderr; webOut = if ($web) { $web.Stdout } else { $null }; webErr = if ($web) { $web.Stderr } else { $null } }
        }
        $state | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $statePath -Encoding utf8
        Write-Host ''
        Write-Host 'Local recognition stack is ready.' -ForegroundColor Green
        Write-Host "  Web:  http://127.0.0.1:$WebPort"
        Write-Host "  API:  http://127.0.0.1:$ApiPort/health"
        Write-Host "  Data: $DataRoot"
        Write-Host "  Stop: scripts/local/stop-local.ps1"
    }
    catch {
        foreach ($process in $processes.Values) { try { & taskkill /PID $process /T /F 2>$null | Out-Null } catch { } }
        foreach ($name in @('api', 'worker', 'web')) {
            Show-LogTail (Join-Path $logRoot "$name.err.log")
            Show-LogTail (Join-Path $logRoot "$name.out.log")
        }
        throw
    }
}
catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host $_.ScriptStackTrace -ForegroundColor DarkGray
    exit 1
}
