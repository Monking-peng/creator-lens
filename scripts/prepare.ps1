$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ApiRoot = Join-Path $ProjectRoot "services\api"
$BundledPython = "C:\Users\Sunrise-Peng\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$BundledPnpm = "C:\Users\Sunrise-Peng\.cache\codex-runtimes\codex-primary-runtime\dependencies\bin\fallback\pnpm.cmd"

$Python = if (Test-Path -LiteralPath $BundledPython) { $BundledPython } else { "python" }
$Pnpm = if (Test-Path -LiteralPath $BundledPnpm) { $BundledPnpm } else { "pnpm" }
$VenvPython = Join-Path $ApiRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    & $Python -m venv (Join-Path $ApiRoot ".venv")
}

& $VenvPython -m pip install -e "${ApiRoot}[dev,runtime]"
& $Pnpm install --dir $ProjectRoot

Write-Host "CreatorLens preparation completed."
