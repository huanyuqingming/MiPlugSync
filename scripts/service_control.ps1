[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Start', 'Restart', 'Stop')]
    [string]$Action
)

$ErrorActionPreference = 'Stop'
$serviceName = 'MiPlugSyncSvc'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'This operation requires administrator privileges.'
}

$service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
if (-not $service) {
    throw "Service $serviceName is not installed."
}

switch ($Action) {
    'Start' { Start-Service -Name $serviceName }
    'Restart' {
        if ($service.Status -eq 'Stopped') {
            Start-Service -Name $serviceName
        } else {
            Restart-Service -Name $serviceName
        }
    }
    'Stop' { Stop-Service -Name $serviceName -Force }
}

for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    $service = Get-Service -Name $serviceName
    if ($Action -eq 'Stop' -and $service.Status -eq 'Stopped') { break }
    if ($Action -ne 'Stop' -and $service.Status -eq 'Running') { break }
}

$service = Get-Service -Name $serviceName
Write-Host "Service status: $($service.Status)"
if ($Action -eq 'Stop' -and $service.Status -ne 'Stopped') { exit 1 }
if ($Action -ne 'Stop' -and $service.Status -ne 'Running') { exit 1 }
exit 0
