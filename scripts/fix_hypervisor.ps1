# Turns on what Docker Desktop needs on Windows: the hypervisor at boot and the two Windows features.
# Run it YOURSELF as Administrator (right-click PowerShell > Run as administrator):
#   powershell -ExecutionPolicy Bypass -File C:\Users\sahra\sypen\scripts\fix_hypervisor.ps1
# It shows what it finds, changes only what is off, and tells you to restart Windows.
$ErrorActionPreference = "Stop"

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { Write-Host "Run this from PowerShell opened as Administrator." -ForegroundColor Red; exit 1 }

$changed = $false

$boot = (bcdedit /enum "{current}") -join "`n"
$launch = if ($boot -match "hypervisorlaunchtype\s+(\w+)") { $Matches[1] } else { "(not set)" }
Write-Host "hypervisorlaunchtype: $launch"
if ($launch -ne "Auto") {
    bcdedit /set hypervisorlaunchtype auto | Out-Null
    Write-Host "  -> set to Auto" -ForegroundColor Yellow
    $changed = $true
}

foreach ($f in "VirtualMachinePlatform", "Microsoft-Windows-Subsystem-Linux") {
    $state = (Get-WindowsOptionalFeature -Online -FeatureName $f).State
    Write-Host "$f : $state"
    if ($state -ne "Enabled") {
        Enable-WindowsOptionalFeature -Online -FeatureName $f -All -NoRestart | Out-Null
        Write-Host "  -> enabled" -ForegroundColor Yellow
        $changed = $true
    }
}

if ($changed) {
    Write-Host "`nDone. Restart Windows now (restarting Docker alone is not enough)." -ForegroundColor Green
} else {
    Write-Host "`nEverything was already on. If Docker still says the hypervisor is not running, check that" -ForegroundColor Cyan
    Write-Host "virtualization (Intel VT-x) is enabled in the BIOS/UEFI, then restart." -ForegroundColor Cyan
}
