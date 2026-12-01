<#
.SYNOPSIS
  Windows Firewall rules for Mimir (run as administrator).

.DESCRIPTION
  Windows Firewall cannot allow by hostname, so the real allowlist is enforced in code
  (src/mimir/net/allowlist.py). These rules are a second layer for Mimir's Python
  interpreter: outbound traffic is blocked on every port except HTTPS (443) and all UDP is
  blocked. Loopback traffic (UI <-> service <-> model runtime) is not affected.

  The rules target the base interpreter that the private environment uses (uv's managed
  Python). Other tools that share that interpreter are restricted the same way.
  See docs/firewall.md.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\Mimir'),
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'

$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not (New-Object Security.Principal.WindowsPrincipal $id).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'Run this script from an elevated (administrator) PowerShell.' -ForegroundColor Red
    exit 1
}

Get-NetFirewallRule -Group 'Mimir' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
if ($Remove) { Write-Host 'Mimir firewall rules removed.'; exit 0 }

$venvPy = Join-Path $InstallDir '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) { Write-Host "Mimir is not installed in $InstallDir" -ForegroundColor Red; exit 1 }
$basePy = (& $venvPy -c "import sys; print(sys._base_executable)").Trim()
$programs = @($basePy, (Join-Path (Split-Path $basePy) 'pythonw.exe'), $venvPy,
    (Join-Path $InstallDir '.venv\Scripts\pythonw.exe')) | Where-Object { Test-Path $_ } | Select-Object -Unique

foreach ($program in $programs) {
    $name = Split-Path $program -Leaf
    New-NetFirewallRule -Group 'Mimir' -DisplayName "Mimir: block non-HTTPS TCP ($name)" `
        -Direction Outbound -Program $program -Action Block -Protocol TCP `
        -RemotePort '1-442', '444-65535' -RemoteAddress 'Internet' -Profile Any | Out-Null
    New-NetFirewallRule -Group 'Mimir' -DisplayName "Mimir: block UDP ($name)" `
        -Direction Outbound -Program $program -Action Block -Protocol UDP `
        -RemoteAddress 'Internet' -Profile Any | Out-Null
    New-NetFirewallRule -Group 'Mimir' -DisplayName "Mimir: block inbound ($name)" `
        -Direction Inbound -Program $program -Action Block -RemoteAddress 'Internet','LocalSubnet' -Profile Any | Out-Null
}
Get-NetFirewallRule -Group 'Mimir' | Format-Table DisplayName, Direction, Action -AutoSize
