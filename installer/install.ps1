<#
.SYNOPSIS
  Installs or upgrades Mimir for the current Windows user.

.DESCRIPTION
  Run from the extracted release folder:
      powershell -ExecutionPolicy Bypass -File .\installer\install.ps1

  What it does (each step is idempotent, so re-running it upgrades in place):
    1. Checks Windows and the CPU architecture (native Arm64 or x64).
    2. Installs uv (Python manager) with winget if missing.
    3. Copies Mimir to %LOCALAPPDATA%\Programs\Mimir and installs a native Python 3.12
       plus all libraries into a private environment. SQLite is part of Python, so no
       separate database server is needed.
    4. Refuses to continue if Python would run under x64 emulation on an Arm64 machine.
    5. Creates the local config and the API token (stored in Windows Credential Manager).
    6. Installs the model runtime (Ollama by default) if missing and binds it to 127.0.0.1.
    7. Optionally pulls the models (installer\pull-models.ps1). Setup-time only.
    8. Sets telemetry kill switches, registers a logon task, adds a Start menu shortcut.
    9. Runs `mimir doctor`.

  Network is used only during setup (winget, Python packages, model download). The running
  app never downloads anything. Firewall rules need admin: see installer\firewall.ps1.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\Mimir'),
    [ValidateSet('ollama', 'llamacpp', 'none')]
    [string]$Runtime = 'ollama',
    [switch]$SkipModels,
    [switch]$SkipTask,
    [switch]$SkipFirewall
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$Source = Split-Path -Parent $PSScriptRoot

function Step([string]$Text) { Write-Host "`n==> $Text" -ForegroundColor Cyan }
function Fail([string]$Text) { Write-Host "ERROR: $Text" -ForegroundColor Red; exit 1 }
function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}
function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal $id).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

# ---- 1. platform --------------------------------------------------------------------------
Step 'Checking this computer'
if ($env:OS -ne 'Windows_NT') { Fail 'Mimir''s installer is for Windows.' }
$arch = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
Write-Host "Windows $([Environment]::OSVersion.Version), architecture $arch"
if ($arch -notin @('Arm64', 'X64')) { Fail "Unsupported architecture: $arch" }
if (-not (Test-Path (Join-Path $Source 'pyproject.toml'))) {
    Fail "Run this script from the extracted Mimir folder (pyproject.toml not found in $Source)."
}

# ---- 2. uv --------------------------------------------------------------------------------
Step 'Checking uv (Python manager)'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail 'winget is not available. Install uv from https://docs.astral.sh/uv/ and re-run.'
    }
    winget install --id astral-sh.uv --exact --silent --accept-source-agreements --accept-package-agreements
    Refresh-Path
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Fail 'uv was installed but is not on PATH. Open a new terminal and re-run.' }
}
uv --version

# ---- 3. files + environment ------------------------------------------------------------------
Step "Installing Mimir to $InstallDir"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
# /MIR mirrors the release; the private environment (.venv) is kept between upgrades.
robocopy $Source $InstallDir /MIR /XD .git .venv .github __pycache__ .mypy_cache .ruff_cache .pytest_cache /XF *.db *.db-wal *.db-shm /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { Fail "Copy failed (robocopy exit code $LASTEXITCODE)." }

$env:UV_PYTHON_PREFERENCE = 'only-managed'   # use uv's own Python build, matched to this CPU
$env:UV_NO_PROGRESS = '1'
Push-Location $InstallDir
try {
    uv python install 3.12
    if ($LASTEXITCODE -ne 0) { Fail 'Could not install Python 3.12.' }
    uv sync --frozen --no-dev --extra microsoft --extra windows --python 3.12
    if ($LASTEXITCODE -ne 0) { Fail 'Installing Python libraries failed. See the output above.' }
} finally { Pop-Location }

$Py = Join-Path $InstallDir '.venv\Scripts\python.exe'
$PyW = Join-Path $InstallDir '.venv\Scripts\pythonw.exe'
$Mimir = Join-Path $InstallDir '.venv\Scripts\mimir.exe'

# ---- 4. native, not emulated ------------------------------------------------------------------
Step 'Checking Python runs natively'
$pyPlat = (& $Py -c "import sysconfig; print(sysconfig.get_platform())").Trim()
Write-Host "Python platform: $pyPlat"
if ($arch -eq 'Arm64' -and $pyPlat -ne 'win-arm64') {
    Fail "Python is $pyPlat on an Arm64 PC (it would run under emulation). Remove it with 'uv python uninstall 3.12' and re-run."
}

# ---- 5. config + token -----------------------------------------------------------------------
Step 'Creating local configuration'
& $Mimir init
if ($LASTEXITCODE -ne 0) { Fail 'mimir init failed.' }

# ---- 6. model runtime -------------------------------------------------------------------------
if ($Runtime -eq 'ollama') {
    Step 'Checking Ollama (local model runtime)'
    # Bind to loopback only, never the network.
    [Environment]::SetEnvironmentVariable('OLLAMA_HOST', '127.0.0.1:11434', 'User')
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        winget install --id Ollama.Ollama --exact --silent --accept-source-agreements --accept-package-agreements
        Refresh-Path
    }
    if (Get-Command ollama -ErrorAction SilentlyContinue) { ollama --version }
    else { Write-Warning 'Ollama is not on PATH yet. Open a new terminal later and run installer\pull-models.ps1.' }
    Write-Host 'Turn off automatic updates in Ollama''s settings (tray icon > Settings). See docs\telemetry.md.' -ForegroundColor Yellow
} elseif ($Runtime -eq 'llamacpp') {
    Step 'llama.cpp'
    Write-Host 'Install llama-server manually and set [models] runtime/base_url in config. See docs\models.md.'
}

# ---- 7. models ------------------------------------------------------------------------------
if (-not $SkipModels -and $Runtime -eq 'ollama' -and (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Step 'Downloading models (one-time)'
    & (Join-Path $InstallDir 'installer\pull-models.ps1') -InstallDir $InstallDir
}

# ---- 8. kill switches, logon task, shortcut ----------------------------------------------------
Step 'Turning off telemetry in libraries'
foreach ($pair in @(
        @('DO_NOT_TRACK', '1'), @('HF_HUB_DISABLE_TELEMETRY', '1'), @('HF_HUB_OFFLINE', '1'),
        @('TRANSFORMERS_OFFLINE', '1'), @('ANONYMIZED_TELEMETRY', 'False'),
        @('OTEL_SDK_DISABLED', 'true'), @('OTEL_TRACES_EXPORTER', 'none'))) {
    [Environment]::SetEnvironmentVariable($pair[0], $pair[1], 'User')
}

if (-not $SkipTask) {
    Step 'Starting Mimir at logon'
    # A per-user logon task, not a Windows service: services run in session 0 and cannot
    # drive Word/Excel on the user's desktop (ADR 0008).
    $action = New-ScheduledTaskAction -Execute $PyW -Argument '-m mimir serve' -WorkingDirectory $InstallDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) `
        -StartWhenAvailable -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName 'Mimir' -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Description 'Mimir local assistant service (127.0.0.1 only)' -Force | Out-Null
    Stop-ScheduledTask -TaskName 'Mimir' -ErrorAction SilentlyContinue
    Start-ScheduledTask -TaskName 'Mimir'
}

Step 'Adding Start menu shortcut'
$startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut((Join-Path $startMenu 'Mimir.lnk'))
$lnk.TargetPath = $PyW
$lnk.Arguments = '-m mimir open'
$lnk.WorkingDirectory = $InstallDir
$lnk.Description = 'Open Mimir'
$lnk.Save()

# ---- firewall ------------------------------------------------------------------------------
if (-not $SkipFirewall) {
    if (Test-Admin) {
        & (Join-Path $InstallDir 'installer\firewall.ps1') -InstallDir $InstallDir
    } else {
        Write-Host "`nFirewall rules need admin rights. In an elevated PowerShell run:" -ForegroundColor Yellow
        Write-Host "  powershell -ExecutionPolicy Bypass -File `"$InstallDir\installer\firewall.ps1`""
    }
}

# ---- 9. doctor --------------------------------------------------------------------------------
Step 'Checking everything (mimir doctor)'
Start-Sleep -Seconds 3
& $Mimir doctor
Write-Host "`nMimir is installed. Open it from the Start menu (Mimir)." -ForegroundColor Green
