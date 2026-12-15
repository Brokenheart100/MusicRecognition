#requires -Version 7.0
<#
.SYNOPSIS
  Start the MusicRecognition local stack from an installed bundle or the build output.
.DESCRIPTION
  Runs the published API, Worker and Nuxt production server from this bundle and
  PostgreSQL in Docker. Recognition tools must already exist in RuntimeRoot; the
  bundle never downloads a runtime unless -BootstrapRuntime is passed explicitly.
  State is written to <DataRoot>/local-run.json in the same schema as the P1
  scripts/local/start-local.ps1 so stop-local.ps1 keeps working.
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
    [string]$Node = '',
    [string]$EnvironmentName = 'Production',
    [switch]$SkipWeb,
    [switch]$BootstrapRuntime,
    [switch]$ValidateOnly,
    [switch]$SkipRuntimeCheck,
    [switch]$SkipCommandCheck
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$common = Join-Path $PSScriptRoot '../release/lib/release-common.ps1'
if (!(Test-Path -LiteralPath $common -PathType Leaf)) {
    Write-Host "ERROR: shared release library not found at $common" -ForegroundColor Red
    exit 1
}
. $common

$bundleRoot = Get-LayoutNormalizedPath -Path ((Resolve-Path (Join-Path $PSScriptRoot '../..')).Path)
$manifestPath = Join-Path $bundleRoot 'bundle-manifest.json'
$appRoot = Join-Path $bundleRoot 'app'
$apiRoot = Join-Path $appRoot 'api'
$workerRoot = Join-Path $appRoot 'worker'
$webRoot = Join-Path $appRoot 'web'
$logRoot = ''
$statePath = ''

function Set-ProcessEnv([string]$Name, [string]$Value) {
    [Environment]::SetEnvironmentVariable($Name, $Value, 'Process')
}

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
    if (!(Test-PortFree $Port)) { throw (New-ReleaseException 'PORT_IN_USE' "$Name port $Port is already in use.") }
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
    throw (New-ReleaseException 'SERVICE_NOT_READY' "$Name did not become ready at $Url within $TimeoutSeconds seconds ($last).")
}

function Wait-Postgres([string]$Container, [int]$TimeoutSeconds) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        & docker exec $Container pg_isready -U $databaseUser -d $databaseName 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return }
        Start-Sleep -Milliseconds 750
    }
    throw (New-ReleaseException 'POSTGRES_NOT_READY' "PostgreSQL container '$Container' did not become ready within $TimeoutSeconds seconds.")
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

function Get-ServiceCommand([string]$Root, [string]$Name) {
    $exe = Join-Path $Root ("$Name.exe")
    $dll = Join-Path $Root ("$Name.dll")
    if (Test-Path -LiteralPath $exe -PathType Leaf) {
        return [pscustomobject]@{ File = $exe; Arguments = ''; WorkingDirectory = $Root; Kind = 'apphost' }
    }
    if (Test-Path -LiteralPath $dll -PathType Leaf) {
        return [pscustomobject]@{ File = 'dotnet'; Arguments = '"' + $dll + '"'; WorkingDirectory = $Root; Kind = 'dotnet' }
    }
    throw (New-ReleaseException 'ENTRYPOINT_MISSING' "Neither $($Name).exe nor $($Name).dll exists in $Root.")
}

function Assert-Runtime {
    $runtimeManifest = (Get-LayoutRuntime -RuntimeRoot $RuntimeRoot).ManifestPath
    if (!(Test-Path -LiteralPath $runtimeManifest -PathType Leaf)) {
        throw (New-ReleaseException 'RUNTIME_MISSING' "Runtime manifest not found: $runtimeManifest. Install a runtime with scripts/setup/bootstrap-local-runtime.ps1, pass -RuntimeRoot, or rebuild the bundle with -IncludeRuntime.")
    }
    $runtime = Read-ReleaseJson $runtimeManifest
    $status = [string](Get-ReleaseJsonProperty -Object $runtime -Name 'status' -Default '')
    if ($status -ne 'ready') {
        throw (New-ReleaseException 'RUNTIME_INVALID' "Runtime manifest status is '$status' at $runtimeManifest.")
    }
    $engine = Get-ReleaseJsonProperty -Object $runtime -Name 'engine'
    $adapter = Get-ReleaseJsonProperty -Object $runtime -Name 'adapter'
    $python = Get-ReleaseJsonProperty -Object $runtime -Name 'python'
    $poppler = Get-ReleaseJsonProperty -Object $runtime -Name 'poppler'
    $font = Get-ReleaseJsonProperty -Object $runtime -Name 'font'
    $files = @(
        (Join-Path ([string](Get-ReleaseJsonProperty -Object $engine -Name 'root' -Default '')) 'Audiveris.exe'),
        [string](Get-ReleaseJsonProperty -Object $engine -Name 'java' -Default ''),
        (Join-Path ([string](Get-ReleaseJsonProperty -Object $adapter -Name 'classes' -Default '')) 'musicrecognition/poc/ExportNotes.class'),
        [string](Get-ReleaseJsonProperty -Object $python -Name 'executable' -Default ''),
        [string](Get-ReleaseJsonProperty -Object $poppler -Name 'executable' -Default ''),
        [string](Get-ReleaseJsonProperty -Object $font -Name 'path' -Default '')
    )
    foreach ($file in $files) {
        if (!$file -or !(Test-Path -LiteralPath $file -PathType Leaf)) {
            throw (New-ReleaseException 'RUNTIME_FILE_MISSING' "Runtime file is missing: $file (runtime.json: $runtimeManifest)")
        }
    }
    return $runtime
}

function Test-BundleEntrypoints {
    if (!(Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_MISSING' "Bundle manifest not found: $manifestPath")
    }
    $manifest = Read-ReleaseJson $manifestPath
    if ([string](Get-ReleaseJsonProperty -Object $manifest -Name 'product' -Default '') -ne $script:ReleaseProduct) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Unexpected bundle manifest product in $manifestPath.")
    }
    $entrypoints = Get-ReleaseJsonProperty -Object $manifest -Name 'entrypoints'
    if ($null -eq $entrypoints) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest has no entrypoints: $manifestPath")
    }
    foreach ($name in @('api', 'worker', 'agent', 'web')) {
        $relative = [string](Get-ReleaseJsonProperty -Object $entrypoints -Name $name -Default '')
        if (!$relative) { throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle entrypoint '$name' is missing.") }
        if (!(Test-Path -LiteralPath (Join-Path $bundleRoot $relative.Replace('/', '\')) -PathType Leaf)) {
            throw (New-ReleaseException 'ENTRYPOINT_MISSING' "Bundle entrypoint '$name' does not exist: $relative")
        }
    }
    return $manifest
}

function Assert-StartCommands {
    $service = Get-ServiceCommand $apiRoot 'MusicRecognition.Api'
    if ($service.Kind -eq 'dotnet') { Assert-ReleaseCommand 'dotnet' 'Install the .NET 10 runtime or rebuild the bundle with -SelfContained.' }
    Assert-ReleaseCommand 'docker' 'Docker Desktop is required for the local PostgreSQL container.'
    if (!$SkipWeb) { Assert-ReleaseCommand 'node' 'Node.js is required to run the bundled Nuxt server; install Node.js 20 or newer.' }
}

try {
    Assert-ReleaseWindows
}
catch {
    Write-ReleaseError $_.Exception.Message
    exit 1
}

try {
    $manifest = Test-BundleEntrypoints
    $bundleVersion = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'version' -Default '')

    if (!$DataRoot) { $DataRoot = Get-LayoutDefaultDataRoot }
    if (!$RuntimeRoot) { $RuntimeRoot = Get-LayoutDefaultRuntimeRoot }
    $currentDirectory = (Get-Location).ProviderPath
    $DataRoot = Get-LayoutNormalizedPath -Path $DataRoot -BaseDirectory $currentDirectory
    $RuntimeRoot = Get-LayoutNormalizedPath -Path $RuntimeRoot -BaseDirectory $currentDirectory
    $statePath = Join-Path $DataRoot 'local-run.json'
    $logRoot = Join-Path $DataRoot 'logs'

    $runtimeManifestPath = (Get-LayoutRuntime -RuntimeRoot $RuntimeRoot).ManifestPath
    if (!(Test-Path -LiteralPath $runtimeManifestPath -PathType Leaf)) {
        $bundledRuntime = Join-Path $bundleRoot 'runtime'
        if (Test-Path -LiteralPath (Join-Path $bundledRuntime 'runtime.json') -PathType Leaf) {
            $RuntimeRoot = $bundledRuntime
            Write-ReleaseWarn "No runtime at the default location; using the runtime shipped inside this bundle: $RuntimeRoot"
        }
    }

    if ($ValidateOnly) {
        if (!$SkipRuntimeCheck) { Assert-Runtime | Out-Null }
        if (!$SkipCommandCheck) { Assert-StartCommands }
        $result = [ordered]@{
            status = 'ready'
            validateOnly = $true
            bundleRoot = $bundleRoot
            version = $bundleVersion
            runtimeRoot = $RuntimeRoot
        }
        Write-ReleaseOk "Bundle $bundleVersion passed validation."
        Write-ReleaseResult $result
        exit 0
    }

    foreach ($port in @($ApiPort, $WorkerPort)) { Assert-PortFree $port 'Service' }
    if (!$SkipWeb) { Assert-PortFree $WebPort 'Web' }
    if (!$SkipCommandCheck) { Assert-StartCommands }

    if (Test-Path -LiteralPath $statePath) {
        $existing = Read-ReleaseJson $statePath
        $alive = @()
        $existingProcesses = Get-ReleaseJsonProperty -Object $existing -Name 'processes'
        if ($existingProcesses) {
            foreach ($property in $existingProcesses.PSObject.Properties) {
                if ($property.Value -and (Get-Process -Id ([int]$property.Value) -ErrorAction SilentlyContinue)) { $alive += $property.Value }
            }
        }
        if ($alive.Count -gt 0) {
            throw (New-ReleaseException 'STACK_RUNNING' "A local stack is already running ($statePath). Stop it first with scripts/local/stop-local.ps1.")
        }
        Remove-Item -LiteralPath $statePath -Force
    }

    New-Item -ItemType Directory -Force -Path $DataRoot, $logRoot | Out-Null

    Write-ReleaseStep 'Checking local recognition runtime'
    if ($BootstrapRuntime -and !(Test-Path -LiteralPath (Get-LayoutRuntime -RuntimeRoot $RuntimeRoot).ManifestPath -PathType Leaf)) {
        $setupScript = (Get-LayoutRepository -RepositoryRoot $bundleRoot).SetupScriptPath
        if (!(Test-Path -LiteralPath $setupScript -PathType Leaf)) {
            throw (New-ReleaseException 'SETUP_SCRIPT_MISSING' "Runtime bootstrap script not found: $setupScript")
        }
        Write-ReleaseStep 'Bootstrapping local runtime (may download tools)'
        & $setupScript -RuntimeRoot $RuntimeRoot | Out-Host
        if ($LASTEXITCODE) {
            throw (New-ReleaseException 'RUNTIME_BOOTSTRAP_FAILED' "Runtime bootstrap failed with exit code $LASTEXITCODE.")
        }
    }
    $runtime = Assert-Runtime
    $engine = Get-ReleaseJsonProperty -Object $runtime -Name 'engine'
    $python = Get-ReleaseJsonProperty -Object $runtime -Name 'python'
    Write-ReleaseOk "Audiveris $([string](Get-ReleaseJsonProperty -Object $engine -Name 'version' -Default 'unknown')); Python $([string](Get-ReleaseJsonProperty -Object $python -Name 'executable' -Default 'unknown'))"

    $databaseName = 'recognitiondb'
    $databaseUser = 'postgres'
    $databasePassword = 'musicrecognition-local-only'
    $connectionString = "Host=127.0.0.1;Port=$PostgresPort;Database=$databaseName;Username=$databaseUser;Password=$databasePassword"

    Write-ReleaseStep 'Starting PostgreSQL container'
    & docker info 1>$null 2>$null
    if ($LASTEXITCODE) { throw (New-ReleaseException 'DOCKER_UNAVAILABLE' 'Docker is not running. Start Docker Desktop first.') }
    $exists = (@(& docker ps -a --filter "name=^/$PostgresContainer$" --format '{{.Names}}') -join '').Trim()
    if ($exists -eq $PostgresContainer) {
        & docker start $PostgresContainer 1>$null | Out-Null
        if ($LASTEXITCODE) { throw (New-ReleaseException 'POSTGRES_START_FAILED' "Could not start PostgreSQL container '$PostgresContainer'.") }
    }
    else {
        $dockerArgs = @('run', '-d', '--name', $PostgresContainer,
            '-e', "POSTGRES_DB=$databaseName", '-e', "POSTGRES_USER=$databaseUser", '-e', "POSTGRES_PASSWORD=$databasePassword",
            '-p', ("127.0.0.1:" + $PostgresPort + ":5432"), '-v', ($PostgresVolume + ':/var/lib/postgresql/data'), $PostgresImage)
        & docker @dockerArgs 1>$null | Out-Null
        if ($LASTEXITCODE) { throw (New-ReleaseException 'POSTGRES_CREATE_FAILED' "Could not create PostgreSQL container '$PostgresContainer'.") }
    }
    Wait-Postgres $PostgresContainer 60
    Write-ReleaseOk "PostgreSQL ready on 127.0.0.1:$PostgresPort"

    $adapter = Get-ReleaseJsonProperty -Object $runtime -Name 'adapter'
    $poppler = Get-ReleaseJsonProperty -Object $runtime -Name 'poppler'
    $font = Get-ReleaseJsonProperty -Object $runtime -Name 'font'
    Set-ProcessEnv 'ConnectionStrings__recognitiondb' $connectionString
    Set-ProcessEnv 'Recognition__RepositoryRoot' $bundleRoot
    Set-ProcessEnv 'Recognition__DataRoot' $DataRoot
    Set-ProcessEnv 'Recognition__Python' ([string](Get-ReleaseJsonProperty -Object $python -Name 'executable' -Default ''))
    Set-ProcessEnv 'Recognition__Pdftoppm' ([string](Get-ReleaseJsonProperty -Object $poppler -Name 'executable' -Default ''))
    Set-ProcessEnv 'Recognition__Font' ([string](Get-ReleaseJsonProperty -Object $font -Name 'path' -Default ''))
    Set-ProcessEnv 'Recognition__AudiverisRoot' ([string](Get-ReleaseJsonProperty -Object $engine -Name 'root' -Default ''))
    Set-ProcessEnv 'Recognition__AdapterClasses' ([string](Get-ReleaseJsonProperty -Object $adapter -Name 'classes' -Default ''))
    Set-ProcessEnv 'Recognition__TimeoutSeconds' ([string]$RecognitionTimeoutSeconds)
    Set-ProcessEnv 'Recognition__WorkerCount' '1'
    Set-ProcessEnv 'Recognition__MinimumFreeSpaceMiB' '128'
    Set-ProcessEnv 'Recognition__ApplyMigrationsOnStart' 'true'
    Set-ProcessEnv 'LocalHost__Enabled' 'true'
    Set-ProcessEnv 'LocalHost__RuntimeRoot' $RuntimeRoot
    Set-ProcessEnv 'LocalHost__SetupScript' (Get-LayoutRepository -RepositoryRoot $bundleRoot).SetupScriptPath
    Set-ProcessEnv 'ASPNETCORE_ENVIRONMENT' $EnvironmentName

    $processes = [ordered]@{}
    try {
        $apiCommand = Get-ServiceCommand $apiRoot 'MusicRecognition.Api'
        Write-ReleaseStep "Starting API on http://127.0.0.1:$ApiPort"
        Set-ProcessEnv 'ASPNETCORE_URLS' "http://127.0.0.1:$ApiPort"
        $api = Start-LoggedProcess $apiCommand.File $apiCommand.Arguments $apiCommand.WorkingDirectory 'api'
        $processes['api'] = $api.Process.Id
        Wait-Http "http://127.0.0.1:$ApiPort/health" 60 'API'

        $workerCommand = Get-ServiceCommand $workerRoot 'MusicRecognition.Worker'
        Write-ReleaseStep "Starting Worker on http://127.0.0.1:$WorkerPort"
        Set-ProcessEnv 'ASPNETCORE_URLS' "http://127.0.0.1:$WorkerPort"
        $worker = Start-LoggedProcess $workerCommand.File $workerCommand.Arguments $workerCommand.WorkingDirectory 'worker'
        $processes['worker'] = $worker.Process.Id
        Wait-Http "http://127.0.0.1:$WorkerPort/health" 90 'Worker'

        $web = $null
        if (!$SkipWeb) {
            $webEntry = Join-Path $webRoot 'server/index.mjs'
            if (!(Test-Path -LiteralPath $webEntry -PathType Leaf)) {
                throw (New-ReleaseException 'WEB_ENTRYPOINT_MISSING' "Bundled web server not found: $webEntry")
            }
            $nodeCommand = if ($Node) { Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $Node) } else { (Get-Command node -ErrorAction Stop).Source }
            Write-ReleaseStep "Starting web on http://127.0.0.1:$WebPort"
            Set-ProcessEnv 'NUXT_API_BASE' "http://127.0.0.1:$ApiPort"
            Set-ProcessEnv 'PORT' ([string]$WebPort)
            Set-ProcessEnv 'HOST' '127.0.0.1'
            $web = Start-LoggedProcess $nodeCommand 'server/index.mjs' $webRoot 'web'
            $processes['web'] = $web.Process.Id
            Wait-Http "http://127.0.0.1:$WebPort/" 120 'Web'
        }

        $state = [ordered]@{
            status = 'running'
            startedAt = [DateTime]::UtcNow.ToString('o')
            bundleRoot = $bundleRoot
            bundleVersion = $bundleVersion
            repositoryRoot = $bundleRoot
            dataRoot = $DataRoot
            runtimeRoot = $RuntimeRoot
            apiUrl = "http://127.0.0.1:$ApiPort"
            workerUrl = "http://127.0.0.1:$WorkerPort"
            webUrl = if ($SkipWeb) { $null } else { "http://127.0.0.1:$WebPort" }
            postgres = [ordered]@{ container = $PostgresContainer; volume = $PostgresVolume; port = $PostgresPort }
            processes = $processes
            logs = [ordered]@{
                apiOut = $api.Stdout; apiErr = $api.Stderr;
                workerOut = $worker.Stdout; workerErr = $worker.Stderr;
                webOut = if ($web) { $web.Stdout } else { $null }; webErr = if ($web) { $web.Stderr } else { $null }
            }
        }
        Write-ReleaseJsonAtomic -Path $statePath -Value $state
        Write-Host ''
        Write-Host 'Local recognition stack is ready.' -ForegroundColor Green
        Write-Host "  Web:  http://127.0.0.1:$WebPort"
        Write-Host "  API:  http://127.0.0.1:$ApiPort/health"
        Write-Host "  Data: $DataRoot"
        Write-Host "  Stop: scripts/local/stop-local.ps1"
        Write-ReleaseResult ([ordered]@{ status = 'running'; version = $bundleVersion; statePath = $statePath; webUrl = $state['webUrl']; apiUrl = $state['apiUrl']; processes = $processes })
        exit 0
    }
    catch {
        foreach ($process in $processes.Values) {
            try { & taskkill /PID $process /T /F 2>$null | Out-Null } catch { }
        }
        foreach ($name in @('api', 'worker', 'web')) {
            Show-LogTail (Join-Path $logRoot "$name.err.log")
            Show-LogTail (Join-Path $logRoot "$name.out.log")
        }
        throw
    }
}
catch {
    $code = Get-ReleaseErrorCode $_
    Write-ReleaseError $_.Exception.Message
    if ($_.ScriptStackTrace) { Write-Host $_.ScriptStackTrace -ForegroundColor DarkGray }
    Write-ReleaseResult ([ordered]@{ status = 'failed'; code = $code; message = $_.Exception.Message })
    exit 1
}
