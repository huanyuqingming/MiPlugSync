[CmdletBinding()]
param(
    [string]$PythonPath,
    [switch]$SkipDependencyInstall,
    [switch]$KeepDist
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $Root '.venv\Scripts\python.exe'
if ($PythonPath) {
    $VenvPython = (Get-Command $PythonPath -ErrorAction Stop).Source
}
if (-not (Test-Path $VenvPython)) {
    throw "Python not found: $VenvPython. Run scripts\install.ps1 -PrepareOnly first."
}

if (-not $SkipDependencyInstall) {
    Write-Host '==> Install build dependencies'
    & $VenvPython -m pip install --disable-pip-version-check --no-deps python-miio==0.5.12
    if ($LASTEXITCODE -ne 0) { throw 'python-miio installation failed.' }
    & $VenvPython -m pip install --disable-pip-version-check -r (Join-Path $Root 'requirements-build.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Build dependency installation failed.' }
}

Write-Host '==> Generate synchronized version resources'
& $VenvPython (Join-Path $Root 'scripts\generate_version_info.py')
if ($LASTEXITCODE -ne 0) { throw 'Version resource generation failed.' }

$GuiExe = Join-Path $Root 'dist\MiPlugSync\MiPlugSync.exe'
$ServiceExe = Join-Path $Root 'dist\MiPlugSync\MiPlugSyncService.exe'
$DistRoot = Join-Path $Root 'dist\MiPlugSync'
foreach ($processName in @('MiPlugSync', 'MiPlugSyncService')) {
    $lockedProcess = Get-Process $processName -ErrorAction SilentlyContinue | Where-Object {
        $_.Path -and $_.Path.StartsWith($DistRoot, [System.StringComparison]::OrdinalIgnoreCase)
    } | Select-Object -First 1
    if ($lockedProcess) {
        throw "$processName.exe is running from $DistRoot and locks the build output. Close the GUI from the tray or run MiPlugSync.exe --exit; stop that development service with MiPlugSyncService.exe stop, then rebuild."
    }
}

Write-Host '==> Build shared onedir distribution (GUI + Service)'
Push-Location $Root
try {
    & $VenvPython -m PyInstaller --noconfirm --clean (Join-Path $Root 'packaging\MiPlugSync.spec')
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE." }
} finally {
    Pop-Location
}

foreach ($exe in @($GuiExe, $ServiceExe)) {
    if (-not (Test-Path $exe)) { throw "Build output not found: $exe" }
}
$guiInfo = (Get-Item $GuiExe).VersionInfo
$serviceInfo = (Get-Item $ServiceExe).VersionInfo
$guiExpected = @{
    FileDescription = 'MiPlugSync'
    ProductName = 'MiPlugSync'
    InternalName = 'MiPlugSync'
    OriginalFilename = 'MiPlugSync.exe'
}
$serviceExpected = @{
    FileDescription = 'MiPlugSync Service'
    ProductName = 'MiPlugSync Service'
    InternalName = 'MiPlugSyncService'
    OriginalFilename = 'MiPlugSyncService.exe'
}
foreach ($entry in @(@($guiInfo, $guiExpected), @($serviceInfo, $serviceExpected))) {
    $info = $entry[0]
    $expected = $entry[1]
    foreach ($field in $expected.Keys) {
        $actual = $info.$field
        Write-Host "$($info.OriginalFilename): $field=$actual"
        if ($actual -ne $expected[$field]) {
            throw "Version resource field $field is '$actual', expected '$($expected[$field])'."
        }
    }
}

$Iscc = $null
$candidates = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
)
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path $candidate)) {
        $Iscc = $candidate
        break
    }
}
if (-not $Iscc) {
    throw 'Inno Setup 6 was not found. Install it with: winget install JRSoftware.InnoSetup, then rerun scripts\build_release.ps1.'
}

Write-Host '==> Compile Inno Setup installer'
& $Iscc (Join-Path $Root 'installer\MiPlugSync.iss')
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed with exit code $LASTEXITCODE." }

$version = (Get-Item $GuiExe).VersionInfo.ProductVersion
$setup = Join-Path $Root "release\MiPlugSync-Setup-v$version.exe"
if (-not (Test-Path $setup)) { throw "Installer output not found: $setup" }
if (-not $KeepDist) {
    if (Test-Path $DistRoot) {
        Remove-Item -LiteralPath $DistRoot -Recurse -Force
    }
    $DistParent = Split-Path -Parent $DistRoot
    if ((Test-Path $DistParent) -and -not (Get-ChildItem -LiteralPath $DistParent -Force)) {
        Remove-Item -LiteralPath $DistParent -Force
    }
}
Write-Host "Release installer complete: $setup"
