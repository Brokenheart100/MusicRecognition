#requires -Version 7.0
<#
.SYNOPSIS
  Uninstall a per-user MusicRecognition installation.
.DESCRIPTION
  Stops a running local stack through the installed stop-local.ps1, removes the
  current pointer, versioned app directories, launcher and shortcuts, and the
  HKCU uninstall entry. User data (local) and the recognition runtime are kept
  by default; use -RemoveData and -RemoveRuntime to delete them. Only paths
  under the resolved install root are ever removed.
#>
[CmdletBinding()]
param(
    [string]$InstallRoot = '',
    [string]$StartMenuRoot = '',
    [string]$UninstallRegistryRoot = '',
    [switch]$KeepData,
    [switch]$KeepRuntime,
    [switch]$RemoveData,
    [switch]$RemoveRuntime,
    [switch]$Force,
    [switch]$Quiet
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$result = [ordered]@{ status = 'failed' }
try {
    $libCandidates = @(
        (Join-Path $PSScriptRoot 'lib/release-common.ps1'),
        (Join-Path $PSScriptRoot '../lib/release-common.ps1'),
        (Join-Path $PSScriptRoot '../../scripts/release/lib/release-common.ps1'),
        (Join-Path $PSScriptRoot '../../../scripts/release/lib/release-common.ps1')
    )
    $libPath = $null
    foreach ($candidate in $libCandidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $libPath = $candidate; break }
    }
    if (!$libPath) { throw 'The release helper library lib/release-common.ps1 was not found next to the uninstaller.' }
    . $libPath
    Assert-ReleaseWindows

    if ($KeepData -and $RemoveData) { throw (New-ReleaseException 'INVALID_ARGUMENT' '-KeepData and -RemoveData cannot be combined.') }
    if ($KeepRuntime -and $RemoveRuntime) { throw (New-ReleaseException 'INVALID_ARGUMENT' '-KeepRuntime and -RemoveRuntime cannot be combined.') }

    if (!$InstallRoot) {
        $localAppData = [Environment]::GetFolderPath('LocalApplicationData')
        if (!$localAppData) { throw (New-ReleaseException 'INSTALL_ROOT_UNKNOWN' 'Could not resolve LOCALAPPDATA. Pass -InstallRoot explicitly.') }
        $InstallRoot = Join-Path $localAppData 'MusicRecognition'
    }
    $installRoot = Assert-ReleaseInstallRoot $InstallRoot
    $appRoot = Join-Path $installRoot 'app'
    $binRoot = Join-Path $installRoot 'bin'
    $dataRoot = Join-Path $installRoot 'local'
    $runtimeRoot = Join-Path $installRoot 'runtime'
    $stateFile = Join-Path $appRoot 'state.json'

    $looksInstalled = (Test-Path -LiteralPath $stateFile -PathType Leaf) -or (Test-Path -LiteralPath $appRoot -PathType Container)
    if (!$looksInstalled -and !$Force) {
        throw (New-ReleaseException 'NOT_INSTALLED' "No MusicRecognition install was found under '$installRoot'. Pass -Force to clear only leftover shortcuts and registration.")
    }

    $current = ''
    if (Test-Path -LiteralPath $stateFile -PathType Leaf) {
        $state = Read-ReleaseState -InstallRoot $installRoot
        $current = [string](Get-ReleaseJsonProperty -Object $state -Name 'current' -Default '')
    }

    # Stop a running local stack through the installed stop script, if available.
    $stopScript = ''
    if ($current) {
        $candidate = Join-Path (Join-Path $appRoot $current) 'scripts/local/stop-local.ps1'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $stopScript = $candidate }
    }
    if (!$stopScript) {
        $candidate = Join-Path $installRoot 'scripts/local/stop-local.ps1'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $stopScript = $candidate }
    }
    $stopped = $false
    $stopExit = $null
    if ($stopScript) {
        Write-ReleaseStep "Stopping the local stack via $stopScript"
        $pwsh = Get-ReleasePwshPath
        $stopArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $stopScript, '-DataRoot', $dataRoot)
        $stopProcess = Start-Process -FilePath $pwsh -ArgumentList $stopArgs -PassThru -Wait -WindowStyle Hidden
        $stopExit = $stopProcess.ExitCode
        if ($stopExit -eq 0) { $stopped = $true; Write-ReleaseOk 'Local stack stopped' }
        else { Write-ReleaseWarn "The stop script exited with code $stopExit; continuing with file cleanup." }
    }
    else {
        Write-ReleaseWarn 'No installed stop-local.ps1 was found; assuming no stack is running. Stop it manually with scripts/local/stop-local.ps1 if needed.'
    }

    $removed = New-Object System.Collections.Generic.List[string]
    $removalErrors = New-Object System.Collections.Generic.List[string]

    # 1. Current pointer.
    if (Test-Path -LiteralPath (Join-Path $appRoot 'current')) {
        try { $null = Remove-ReleaseCurrentPointer -InstallRoot $installRoot; $removed.Add('app/current') }
        catch { $removalErrors.Add('app/current: ' + $_.Exception.Message) }
        Write-ReleaseStep 'Removed the current pointer'
    }

    # 2. Versioned app directories and interrupted staging directories only.
    if (Test-Path -LiteralPath $appRoot -PathType Container) {
        $versionPattern = '^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z\.\-]+)?$'
        $appDirs = Get-ChildItem -LiteralPath $appRoot -Directory -Force -ErrorAction Stop
        foreach ($dir in $appDirs) {
            if ($dir.Name -eq 'current') { continue }
            $isVersion = ($dir.Name -match $versionPattern)
            $isStaging = $dir.Name.StartsWith('.install-') -or $dir.Name.StartsWith('.update-')
            if (!$isVersion -and !$isStaging) {
                Write-ReleaseWarn "Leaving unexpected directory in place: $($dir.FullName)"
                continue
            }
            try {
                $null = Remove-ReleaseTree -Path $dir.FullName -Root $appRoot -Code 'APP_DELETE_REFUSED'
                $removed.Add('app/' + $dir.Name)
            }
            catch {
                $removalErrors.Add(('app/' + $dir.Name) + ': ' + $_.Exception.Message)
            }
        }
    }

    # 3. Launcher and helper copies.
    if (Test-Path -LiteralPath $binRoot -PathType Container) {
        try { $null = Remove-ReleaseTree -Path $binRoot -Root $installRoot -Code 'BIN_DELETE_REFUSED'; $removed.Add('bin') }
        catch { $removalErrors.Add('bin: ' + $_.Exception.Message) }
    }

    # 4. State file and the now-empty app directory.
    if (Test-Path -LiteralPath $stateFile -PathType Leaf) {
        try { Remove-Item -LiteralPath $stateFile -Force -ErrorAction Stop; $removed.Add('app/state.json') }
        catch { $removalErrors.Add('app/state.json: ' + $_.Exception.Message) }
    }
    if ((Test-Path -LiteralPath $appRoot -PathType Container) -and !(Get-ChildItem -LiteralPath $appRoot -Force | Select-Object -First 1)) {
        try { Remove-Item -LiteralPath $appRoot -Force -ErrorAction Stop; $removed.Add('app') }
        catch { $removalErrors.Add('app: ' + $_.Exception.Message) }
    }
    else {
        $leftovers = @(Get-ChildItem -LiteralPath $appRoot -Force -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
        if ($leftovers.Count -gt 0) { $removalErrors.Add('app still contains: ' + ($leftovers -join ', ')) }
    }

    # 5. Optional data and runtime removal (never outside the install root).
    $dataRemoved = $false
    if ($RemoveData -and !$KeepData) {
        if (Test-Path -LiteralPath $dataRoot) {
            Write-ReleaseStep "Removing user data at $dataRoot"
            $null = Remove-ReleaseTree -Path $dataRoot -Root $installRoot -Code 'DATA_DELETE_REFUSED'
            $dataRemoved = $true
            $removed.Add('local')
        }
    }
    $runtimeRemoved = $false
    if ($RemoveRuntime -and !$KeepRuntime) {
        if (Test-Path -LiteralPath $runtimeRoot) {
            Write-ReleaseStep "Removing runtime at $runtimeRoot"
            $null = Remove-ReleaseTree -Path $runtimeRoot -Root $installRoot -Code 'RUNTIME_DELETE_REFUSED'
            $runtimeRemoved = $true
            $removed.Add('runtime')
        }
    }

    # 6. Shortcut and HKCU uninstall entry.
    $shortcutRemoved = $false
    try { $shortcutRemoved = [bool](Remove-ReleaseShortcut -StartMenuRoot $StartMenuRoot) }
    catch { Write-ReleaseWarn ('Could not remove the Start Menu shortcut: ' + $_.Exception.Message) }
    $uninstallEntryRemoved = $false
    try { $uninstallEntryRemoved = [bool](Remove-ReleaseUninstallEntry -UninstallRegistryRoot $UninstallRegistryRoot) }
    catch { Write-ReleaseWarn ('Could not remove the HKCU uninstall entry: ' + $_.Exception.Message) }

    if ($removalErrors.Count -gt 0) {
        throw (New-ReleaseException 'UNINSTALL_INCOMPLETE' ('Some files could not be removed (stop the app and retry): ' + ($removalErrors -join ' | ')))
    }

    # 7. Remove the install root only when it is empty of everything we know.
    if ((Test-Path -LiteralPath $installRoot -PathType Container)) {
        $remaining = @(Get-ChildItem -LiteralPath $installRoot -Force -ErrorAction SilentlyContinue)
        if ($remaining.Count -eq 0) {
            Remove-Item -LiteralPath $installRoot -Force -ErrorAction SilentlyContinue
        }
    }

    $keptData = (Test-Path -LiteralPath $dataRoot)
    $keptRuntime = (Test-Path -LiteralPath $runtimeRoot)
    $result = [ordered]@{
        status = 'uninstalled'
        installRoot = $installRoot
        currentVersion = $current
        stopAttempted = [bool]$stopScript
        stopScript = $stopScript
        stopExitCode = $stopExit
        stopped = $stopped
        removed = @($removed)
        dataKept = $keptData
        dataPath = $(if ($keptData) { $dataRoot } else { '' })
        runtimeKept = $keptRuntime
        runtimePath = $(if ($keptRuntime) { $runtimeRoot } else { '' })
        shortcutRemoved = $shortcutRemoved
        uninstallEntryRemoved = $uninstallEntryRemoved
    }
    if (!$Quiet) {
        Write-Host ''
        Write-Host 'MusicRecognition has been uninstalled.' -ForegroundColor Green
        if ($keptData) { Write-Host ("User data was kept at " + $dataRoot) }
        if ($keptRuntime) { Write-Host ("Recognition runtime was kept at " + $runtimeRoot) }
        if (!$keptData -and !$keptRuntime) { Write-Host 'All application files, data and runtime were removed.' }
    }
    Write-ReleaseResult $result
    exit 0
}
catch {
    $code = 'UNEXPECTED_ERROR'
    if (Get-Command Get-ReleaseErrorCode -ErrorAction SilentlyContinue) {
        $code = Get-ReleaseErrorCode $_
        Write-ReleaseError $_.Exception.Message
    }
    else {
        Write-Host ('ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    }
    $result = [ordered]@{ status = 'failed'; code = $code; message = $_.Exception.Message }
    if (Get-Command Write-ReleaseResult -ErrorAction SilentlyContinue) {
        Write-ReleaseResult $result
    }
    else {
        Write-Output ('MUSICRECOGNITION_RESULT ' + ($result | ConvertTo-Json -Depth 6 -Compress))
    }
    exit 1
}
