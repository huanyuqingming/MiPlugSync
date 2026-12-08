[CmdletBinding()]
param(
    [string]$PythonPath,
    [switch]$KeepFastStartup,
    [switch]$DisableFastStartup,
    [switch]$NoPrompt,
    [switch]$NoTray,
    [switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$ServiceName = 'MiPlugSyncSvc'
$TaskName = 'MiPlugSyncTray'
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root '.venv'
$DataDir = Join-Path $env:ProgramData 'MiPlugSync'

function Assert-Admin {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Please run this script from an elevated PowerShell window.'
    }
}

function Find-Python {
    if ($PythonPath) {
        $candidate = (Get-Command $PythonPath -ErrorAction Stop).Source
        if (Test-Path $candidate -PathType Leaf) { return $candidate }
        return $PythonPath
    }
    foreach ($name in @('python', 'py')) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($command) { return $command.Source }
    }
    throw 'Python was not found. Install Python 3.10+ 64-bit or pass -PythonPath C:\path\python.exe.'
}

function Invoke-Checked {
    param([string]$FilePath, [string[]]$Arguments, [string]$Description)
    Write-Host "==> $Description"
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Description failed with exit code $LASTEXITCODE. Command: $FilePath $($Arguments -join ' ')"
    }
}

Assert-Admin
$BasePython = Find-Python
$BasePythonw = Join-Path (Split-Path -Parent $BasePython) 'pythonw.exe'
if (-not (Test-Path $BasePythonw)) { throw "pythonw.exe was not found next to $BasePython" }
$PythonTools = Join-Path $Root 'scripts\python_tools.py'
Invoke-Checked $BasePython @($PythonTools, 'validate-base') 'Validate base Python'

$FastStartupKey = 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power'
if ($KeepFastStartup -and $DisableFastStartup) { throw '-KeepFastStartup and -DisableFastStartup are mutually exclusive.' }
$FastStartupValue = (Get-ItemProperty -Path $FastStartupKey -Name HiberbootEnabled -ErrorAction SilentlyContinue).HiberbootEnabled
$FastStartup = $FastStartupValue -eq 1
if ($FastStartup) {
    Write-Warning 'Windows Fast Startup is enabled. Normal shutdown may use hybrid shutdown and may not deliver SERVICE_CONTROL_PRESHUTDOWN.'
    if ($DisableFastStartup) {
        Set-ItemProperty -Path $FastStartupKey -Name HiberbootEnabled -Value 0 -Type DWord
        Write-Warning 'HiberbootEnabled was set to 0. Restart Windows once to apply the change.'
    } elseif (-not $KeepFastStartup) {
        if ($NoPrompt) { throw 'Fast Startup is enabled and -NoPrompt was used. Re-run with -DisableFastStartup or -KeepFastStartup.' }
        $answer = Read-Host 'Disable Fast Startup for reliable shutdown power-off? [Y/n]'
        if ($answer -notmatch '^(n|no)$') {
            Set-ItemProperty -Path $FastStartupKey -Name HiberbootEnabled -Value 0 -Type DWord
            Write-Warning 'Fast Startup disabled in the registry. Restart Windows once to apply it.'
        } else {
            Write-Warning 'Keeping Fast Startup. Shutdown power-off is best-effort until HiberbootEnabled=0.'
        }
    } else {
        Write-Warning 'Keeping Fast Startup by explicit request. Shutdown power-off is best-effort.'
    }
}

if (-not (Test-Path (Join-Path $Venv 'Scripts\python.exe'))) {
    Invoke-Checked $BasePython @('-m', 'venv', $Venv) 'Create virtual environment'
}
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$VenvPythonw = Join-Path $Venv 'Scripts\pythonw.exe'
$GuiLauncher = Join-Path (Split-Path -Parent $BasePython) 'MiPlugSync.exe'
$ServiceLauncher = Join-Path $Venv 'Scripts\MiPlugSyncService.exe'
function Ensure-NamedLauncher {
    param([string]$Target, [string]$Launcher)
    if (Test-Path $Launcher) { Remove-Item -LiteralPath $Launcher -Force }
    try {
        New-Item -ItemType HardLink -Path $Launcher -Target $Target -ErrorAction Stop | Out-Null
    } catch {
        Copy-Item -LiteralPath $Target -Destination $Launcher -Force
    }
}
$PythonGuiLauncher = $GuiLauncher
Ensure-NamedLauncher -Target $BasePythonw -Launcher $PythonGuiLauncher
Ensure-NamedLauncher -Target $VenvPython -Launcher $ServiceLauncher
$BuiltGui = Join-Path $Root 'dist\MiPlugSync\MiPlugSync.exe'
if (Test-Path $BuiltGui) {
    $GuiLauncher = $BuiltGui
    $GuiArguments = '--minimized'
    $ShortcutArguments = ''
    Write-Host "Using packaged GUI: $GuiLauncher"
} else {
    $GuiArguments = '"{0}" --minimized' -f (Join-Path $Root 'run_gui.py')
    $ShortcutArguments = '"{0}"' -f (Join-Path $Root 'run_gui.py')
    Write-Host "Packaged GUI not found; using pythonw launcher: $GuiLauncher"
}
Invoke-Checked $VenvPython @('-m', 'pip', 'install', '--disable-pip-version-check', '--upgrade', 'pip') 'Upgrade pip'
Invoke-Checked $VenvPython @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-deps', 'python-miio==0.5.12') 'Install python-miio without the updater-only netifaces dependency'
Invoke-Checked $VenvPython @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $Root 'requirements.txt')) 'Install runtime dependencies'
Invoke-Checked $VenvPython @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $Root 'requirements-gui.txt')) 'Install PySide6 GUI dependencies'

Push-Location $Root
try {
    & $VenvPython $PythonTools check-runtime
    if ($LASTEXITCODE -ne 0) {
        $PostInstall = Join-Path $Venv 'Scripts\pywin32_postinstall.py'
        if (Test-Path $PostInstall) {
            Invoke-Checked $VenvPython @($PostInstall, '-install') 'Repair pywin32 registration'
        }
        & $VenvPython $PythonTools check-runtime
        if ($LASTEXITCODE -ne 0) { throw 'Runtime imports still fail after pywin32 post-install repair. Run scripts\python_tools.py check-runtime manually and check the pip output above.' }
    }
    & $VenvPython $PythonTools init-config
    if ($LASTEXITCODE -ne 0) { throw 'Could not initialize config.json.' }
    & $VenvPython $PythonTools check-gui
    if ($LASTEXITCODE -ne 0) { throw 'PySide6 GUI imports failed. Check requirements-gui.txt installation.' }
} finally {
    Pop-Location
}

if (-not (Test-Path $DataDir)) { New-Item -ItemType Directory -Path $DataDir -Force | Out-Null }
& icacls.exe $DataDir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not set the data directory ACL.' }
$DeviceFile = Join-Path $DataDir 'device.json'
if (Test-Path $DeviceFile) {
    & icacls.exe $DeviceFile /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not protect device.json.' }
}

if ($PrepareOnly) {
    Write-Host "Preparation complete. Run: & `"$VenvPython`" -m miplug_sync setup"
    Write-Host 'Then run scripts\install.ps1 again to register and start the service.'
    exit 0
}

if (-not (Test-Path $DeviceFile)) {
    throw "Missing $DeviceFile. Run: & `"$VenvPython`" -m miplug_sync setup"
}
Write-Host '==> Validate device configuration before service registration'
Push-Location $Root
try {
    & $VenvPython $PythonTools check-device
    if ($LASTEXITCODE -ne 0) { throw 'Device configuration validation failed. Rerun setup and check the local network.' }
} finally {
    Pop-Location
}

if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
    Write-Host '==> Remove the previous MiPlugSync service installation'
    Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
    & sc.exe delete $ServiceName | Out-Null
    for ($i = 0; $i -lt 20 -and (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue); $i++) {
        Start-Sleep -Milliseconds 500
    }
    if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
        throw 'The previous service is still registered as pending deletion. Wait a few seconds and rerun the installer.'
    }
}

$BinPath = '"' + $ServiceLauncher + '" "' + (Join-Path $Root 'run_service.py') + '"'
$EscapedBinPath = $BinPath.Replace('"', '\"')
Write-Host '==> Register Windows service'
$scArguments = "create $ServiceName binPath= `"$EscapedBinPath`" start= auto DisplayName= MiPlugSyncService"
$scInfo = New-Object System.Diagnostics.ProcessStartInfo
$scInfo.FileName = Join-Path $env:SystemRoot 'System32\sc.exe'
$scInfo.Arguments = $scArguments
$scInfo.UseShellExecute = $false
$scInfo.CreateNoWindow = $true
$scInfo.RedirectStandardOutput = $true
$scInfo.RedirectStandardError = $true
$scProcess = [System.Diagnostics.Process]::Start($scInfo)
$scOutput = $scProcess.StandardOutput.ReadToEnd()
$scError = $scProcess.StandardError.ReadToEnd()
$scProcess.WaitForExit()
Write-Host $scOutput
if ($scProcess.ExitCode -ne 0) {
    throw "sc.exe create failed with exit code $($scProcess.ExitCode): $scError $scOutput"
}
& sc.exe description $ServiceName 'Synchronize Windows power state with a Mijia smart plug over the local network.' | Out-Null
$ServiceKey = "HKLM:\SYSTEM\CurrentControlSet\Services\$ServiceName"
New-ItemProperty -Path $ServiceKey -Name PreshutdownTimeout -Value 4000 -PropertyType DWord -Force | Out-Null

Write-Host '==> Start service and wait for Running state'
Start-Service -Name $ServiceName
$running = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    $service = Get-Service -Name $ServiceName
    if ($service.Status -eq 'Running') { $running = $true; break }
    if ($service.Status -eq 'Stopped') { break }
}
if (-not $running) {
    $status = Get-Service -Name $ServiceName
    Write-Host "Service status: $($status.Status)"
    $log = Join-Path $DataDir 'logs\miplug_sync.log'
    if (Test-Path $log) { Write-Host '--- Last log lines ---'; Get-Content -Path $log -Tail 40 }
    Write-Host '--- Python diagnostic ---'
    Push-Location $Root
    try { & $VenvPython $PythonTools diagnose } finally { Pop-Location }
    throw 'The service did not reach Running. Review the log and diagnostic output above. Common causes: missing device.json, invalid token, unreadable ProgramData ACL, or failed pywin32 imports.'
}

Write-Host '==> Verify named pipe IPC'
Push-Location $Root
try { & $VenvPython -m miplug_sync ping } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { throw 'The service is Running but IPC is unavailable. Check the named pipe ACL and logs.' }

if (-not $NoTray) {
    Write-Host '==> Register the per-user GUI/tray task'
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    }
    $Action = New-ScheduledTaskAction -Execute $GuiLauncher -Argument $GuiArguments -WorkingDirectory $Root
    $Trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName

    $ShortcutPath = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\MiPlugSync.lnk'
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $GuiLauncher
    $Shortcut.Arguments = $ShortcutArguments
    $Shortcut.WorkingDirectory = $Root
    $Shortcut.IconLocation = (Join-Path $Root 'assets\logo.ico') + ',0'
    $Shortcut.Description = 'MiPlugSync 米家插座电源同步'
    $Shortcut.Save()
    $ShortcutAppIdScript = Join-Path $Root 'scripts\set_shortcut_appid.ps1'
    & $ShortcutAppIdScript -ShortcutPath $ShortcutPath -AppUserModelId 'MiPlugSync.Desktop'
}

Write-Host "Installation complete. Service status: $((Get-Service -Name $ServiceName).Status)"
Write-Host "Config: $DataDir\config.json"
Write-Host "Logs:   $DataDir\logs"
if ($FastStartup -and -not $DisableFastStartup) { Write-Warning 'Fast Startup is still enabled. Normal shutdown power-off may not run.' }
