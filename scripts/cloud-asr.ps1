param(
    [ValidateSet("submit", "poll", "run")]
    [string]$Action = "run",
    [string]$ProjectId = "9c29cabe-8b9f-4204-a297-20fb9748db3b"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot "services\api\.venv\Scripts\python.exe"
& $Python (Join-Path $PSScriptRoot "cloud_asr.py") --action $Action --project-id $ProjectId
