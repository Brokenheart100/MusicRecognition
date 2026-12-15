#requires -Version 7.0
<#
.SYNOPSIS
  Verifies scripts/lib/layout.ps1 against the shared layout contract.
.DESCRIPTION
  Reads tests/layout/layout-cases.json, the same file consumed by the
  Infrastructure contract tests, so a rule change that only updates one side
  fails here as well.
#>
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
. (Join-Path $repositoryRoot 'scripts/lib/layout.ps1')

$casesPath = Join-Path $PSScriptRoot 'layout-cases.json'
$cases = Get-Content -LiteralPath $casesPath -Raw | ConvertFrom-Json -Depth 32
$failures = [System.Collections.Generic.List[string]]::new()
$checks = 0
$comparison = if ($IsWindows) { [System.StringComparison]::OrdinalIgnoreCase } else { [System.StringComparison]::Ordinal }

function Assert-PathEqual {
    param([string]$Case, [string]$Field, [string]$Expected, [string]$Actual)
    $script:checks++
    $expectedPath = Get-LayoutNormalizedPath -Path $Expected
    $actualPath = Get-LayoutNormalizedPath -Path $Actual
    if (![string]::Equals($expectedPath, $actualPath, $comparison)) {
        $script:failures.Add("$Case/$Field expected '$expectedPath' but got '$actualPath'")
    }
}

function Assert-LayoutField {
    param([string]$Case, $Layout, [string]$Field, [string]$Expected)
    $actual = Get-LayoutJsonProperty -Object $Layout -Name $Field -Default ''
    Assert-PathEqual -Case $Case -Field $Field -Expected $Expected -Actual ([string]$actual)
}

try {
    Assert-PathEqual -Case 'defaults' -Field 'installRoot' -Expected (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'MusicRecognition') -Actual (Get-LayoutDefaultInstallRoot)
    Assert-PathEqual -Case 'defaults' -Field 'runtimeRoot' -Expected (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'MusicRecognition/runtime') -Actual (Get-LayoutDefaultRuntimeRoot)
    Assert-PathEqual -Case 'defaults' -Field 'dataRoot' -Expected (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'MusicRecognition/local') -Actual (Get-LayoutDefaultDataRoot)

    foreach ($item in $cases.installation) {
        $layout = Get-LayoutInstallation -InstallRoot $item.installRoot -Version $item.version
        foreach ($field in @('installRoot', 'appRoot', 'versionRoot', 'currentPointer', 'statePath', 'dataRoot', 'binRoot', 'launcherPath')) {
            Assert-LayoutField -Case $item.name -Layout $layout -Field $field -Expected ([string]$item.expected.$field)
        }
    }

    foreach ($item in $cases.repository) {
        $layout = Get-LayoutRepository -RepositoryRoot $item.repositoryRoot
        foreach ($field in @('root', 'scriptsRoot', 'runtimeScriptsRoot', 'toolsRoot', 'setupScriptPath', 'layoutLibraryPath')) {
            Assert-LayoutField -Case $item.name -Layout $layout -Field $field -Expected ([string]$item.expected.$field)
        }
    }

    foreach ($item in $cases.runtime) {
        $layout = Get-LayoutRuntime -RuntimeRoot $item.runtimeRoot
        foreach ($field in @('runtimeRoot', 'manifestPath', 'engineRoot', 'adapterClasses', 'python', 'pdftoppm', 'font')) {
            Assert-LayoutField -Case $item.name -Layout $layout -Field $field -Expected ([string]$item.expected.$field)
        }
    }

    foreach ($item in $cases.invalid) {
        $script:checks++
        $threw = $false
        try {
            switch ($item.operation) {
                'installation' { Get-LayoutInstallation -InstallRoot $item.installRoot -Version $item.version | Out-Null }
                'repository' { Get-LayoutRepository -RepositoryRoot $item.repositoryRoot | Out-Null }
                'runtime' { Get-LayoutRuntime -RuntimeRoot $item.runtimeRoot | Out-Null }
                default { throw "Unknown operation '$($item.operation)'." }
            }
        }
        catch {
            $threw = $true
        }
        if (!$threw) { $script:failures.Add("$($item.name) was accepted but should have been rejected") }
    }
}
catch {
    $failures.Add("Unexpected error: $($_.Exception.Message)")
}

if ($failures.Count -gt 0) {
    foreach ($failure in $failures) { Write-Host "FAIL $failure" -ForegroundColor Red }
    Write-Host "$($failures.Count) failure(s) in $checks checks" -ForegroundColor Red
    exit 1
}

Write-Host "Layout contract passed: $checks checks" -ForegroundColor Green
exit 0
