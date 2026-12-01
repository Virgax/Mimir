<#
.SYNOPSIS
  Removes Mimir. Keeps your data (database, config) unless -RemoveData is given.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\Mimir'),
    [switch]$RemoveData
)
$ErrorActionPreference = 'Continue'

Stop-ScheduledTask -TaskName 'Mimir' -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'Mimir' -Confirm:$false -ErrorAction SilentlyContinue
Remove-Item (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Mimir.lnk') -ErrorAction SilentlyContinue

$py = Join-Path $InstallDir '.venv\Scripts\python.exe'
if ($RemoveData -and (Test-Path $py)) {
    # Remove the API token from Windows Credential Manager.
    & $py -c "import keyring, contextlib; from keyring.errors import PasswordDeleteError as E;`nwith contextlib.suppress(E): keyring.delete_password('Mimir', 'service-api-token')"
}
if (Get-NetFirewallRule -Group 'Mimir' -ErrorAction SilentlyContinue) {
    Write-Host 'Firewall rules remain; remove them as admin: installer\firewall.ps1 -Remove' -ForegroundColor Yellow
}
Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue
if ($RemoveData) {
    Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA 'Mimir') -ErrorAction SilentlyContinue
    Write-Host 'Mimir and all its data were removed.'
} else {
    Write-Host "Mimir was removed. Your data is still in $env:LOCALAPPDATA\Mimir (use -RemoveData to delete it)."
}
