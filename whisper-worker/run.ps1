# One command on the Windows Whisper PC (same as ./run.sh).
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (Test-Path .env) {
  Get-Content .env | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) { return }
    $pair = $line.Split("=", 2)
    if ($pair.Count -ne 2) { return }
    $name = $pair[0].Trim()
    $value = $pair[1].Trim().Trim("'").Trim('"')
    if (-not [Environment]::GetEnvironmentVariable($name)) {
      Set-Item -Path "Env:$name" -Value $value
    }
  }
}

$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
  python -m venv .venv
}

$stamp = ".\.venv\.deps-ok"
$need = -not (Test-Path $stamp)
if (-not $need) {
  if ((Get-Item requirements.txt).LastWriteTime -gt (Get-Item $stamp).LastWriteTime) {
    $need = $true
  }
}
if ($need) {
  & $py -m pip install -r requirements.txt
  & $py -m pip install "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*"
  New-Item -ItemType File -Path $stamp -Force | Out-Null
}

if (-not $env:HOST) { $env:HOST = "0.0.0.0" }
if (-not $env:PORT) { $env:PORT = "8090" }
if (-not $env:WHISPER_DEVICE) { $env:WHISPER_DEVICE = "cuda" }
if (-not $env:WHISPER_MODEL) { $env:WHISPER_MODEL = "large-v3" }
if (-not $env:WHISPER_COMPUTE_TYPE) { $env:WHISPER_COMPUTE_TYPE = "float16" }
if (-not $env:WHISPER_ALIGNER) { $env:WHISPER_ALIGNER = "auto" }

if ($env:WHISPER_ALIGNER -eq "whisperx" -or $env:WHISPER_ALIGNER -eq "auto") {
  $hasX = $false
  try {
    & $py -c "import whisperx" | Out-Null
    if ($LASTEXITCODE -eq 0) { $hasX = $true }
  } catch {
    $hasX = $false
  }
  if (-not $hasX) {
    Write-Host "Installing optional whisperx (force-align official lyrics)…"
    try {
      & $py -m pip install -r requirements-whisperx.txt
    } catch {
      Write-Host "whisperx install failed; faster-whisper fallback stays."
    }
  }
}

Write-Host "Whisper worker → http://$($env:HOST):$($env:PORT)"
Write-Host "  device=$($env:WHISPER_DEVICE) model=$($env:WHISPER_MODEL) aligner=$($env:WHISPER_ALIGNER)"
& $py server.py
