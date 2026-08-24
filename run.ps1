$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONPATH = "."
if (-not (Test-Path .\.venv\Scripts\uvicorn.exe)) {
  Write-Host "Create venv and install requirements first."
  exit 1
}
& .\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000 --reload
