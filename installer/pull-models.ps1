<#
.SYNOPSIS
  One-time model download for the roles in Mimir's config (spec section 2.4).

.DESCRIPTION
  Reads the model names from config.toml ([models.roles]) and pulls each with Ollama.
  Names can be Ollama library tags (gpt-oss:20b) or Hugging Face GGUF repos, which Ollama
  pulls directly: hf.co/<user>/<repo>:<quant>, e.g. hf.co/bartowski/SomeModel-GGUF:Q4_K_M

  This is the only step that downloads models. The running app never does.
  Check docs\models.md before choosing a model: local weights, tool calling, licence, origin.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\Mimir'),
    [string[]]$Only
)
$ErrorActionPreference = 'Stop'

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host 'Ollama is not installed or not on PATH.' -ForegroundColor Red; exit 1
}
$Mimir = Join-Path $InstallDir '.venv\Scripts\mimir.exe'
$roles = (& $Mimir roles) | ConvertFrom-Json
# Downloads are allowed in this process only.
$env:HF_HUB_OFFLINE = '0'

$names = @($roles.agent, $roles.fast, $roles.classifier, $roles.embed) | Select-Object -Unique
if ($Only) { $names = $names | Where-Object { $_ -in $Only } }
foreach ($name in $names) {
    if ($name -match '(?i)cloud') {
        Write-Host "Skipping $name : cloud-hosted models are not allowed." -ForegroundColor Red
        continue
    }
    Write-Host "`n==> ollama pull $name" -ForegroundColor Cyan
    ollama pull $name
    if ($LASTEXITCODE -ne 0) { Write-Host "Failed to pull $name" -ForegroundColor Red; exit 1 }
}
Write-Host "`nModels ready:" -ForegroundColor Green
ollama list
