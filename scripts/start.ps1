$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ApiRoot = Join-Path $ProjectRoot "services\api"
$RuntimeRoot = Join-Path $ProjectRoot ".runtime"
$VenvPython = Join-Path $ApiRoot ".venv\Scripts\python.exe"
$BundledPnpm = "C:\Users\Sunrise-Peng\.cache\codex-runtimes\codex-primary-runtime\dependencies\bin\fallback\pnpm.cmd"
$Pnpm = if (Test-Path -LiteralPath $BundledPnpm) { $BundledPnpm } else { "pnpm" }
$CacheRoot = Join-Path $ProjectRoot ".cache"
$env:HF_HOME = Join-Path $CacheRoot "huggingface"
$env:HF_HUB_CACHE = Join-Path $env:HF_HOME "hub"
$env:MODELSCOPE_CACHE = Join-Path $CacheRoot "modelscope"
$env:TORCH_HOME = Join-Path $CacheRoot "torch"
$env:TEMP = Join-Path $CacheRoot "tmp"
$env:TMP = $env:TEMP
foreach ($Directory in @($env:HF_HOME, $env:HF_HUB_CACHE, $env:MODELSCOPE_CACHE, $env:TORCH_HOME, $env:TEMP)) {
    New-Item -ItemType Directory -Force -Path $Directory | Out-Null
}

$ModelRoot = Join-Path $ProjectRoot "models"
$PrimaryModel = Join-Path $ModelRoot "Qwen3-ASR-1.7B"
$FallbackModel = Join-Path $ModelRoot "Qwen3-ASR-0.6B"
$AlignerModel = Join-Path $ModelRoot "Qwen3-ForcedAligner-0.6B"
if (Test-Path -LiteralPath (Join-Path $PrimaryModel "config.json")) {
    $env:CREATOR_LENS_ASR_MODEL = $PrimaryModel
}
if (Test-Path -LiteralPath (Join-Path $FallbackModel "config.json")) {
    $env:CREATOR_LENS_ASR_FALLBACK_MODEL = $FallbackModel
}
if (Test-Path -LiteralPath (Join-Path $AlignerModel "config.json")) {
    $env:CREATOR_LENS_ALIGNER_MODEL = $AlignerModel
}

function Test-Port([int]$Port) {
    try {
        $Client = [System.Net.Sockets.TcpClient]::new()
        $Task = $Client.ConnectAsync("127.0.0.1", $Port)
        $Connected = $Task.Wait(250) -and $Client.Connected
        $Client.Dispose()
        return $Connected
    } catch {
        return $false
    }
}

if (-not (Test-Path -LiteralPath $VenvPython) -or -not (Test-Path -LiteralPath (Join-Path $ProjectRoot "node_modules"))) {
    & (Join-Path $PSScriptRoot "prepare.ps1")
}

New-Item -ItemType Directory -Force -Path $RuntimeRoot | Out-Null

if (-not (Test-Port 8020)) {
    $Api = Start-Process -FilePath $VenvPython `
        -ArgumentList "-m", "uvicorn", "creator_lens.main:app", "--host", "127.0.0.1", "--port", "8020" `
        -WorkingDirectory $ApiRoot -WindowStyle Hidden -PassThru
    Set-Content -LiteralPath (Join-Path $RuntimeRoot "api.pid") -Value $Api.Id
}

if (-not (Test-Port 3020)) {
    $Web = Start-Process -FilePath $Pnpm `
        -ArgumentList "--filter", "@creator-lens/web", "dev" `
        -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru
    Set-Content -LiteralPath (Join-Path $RuntimeRoot "web.pid") -Value $Web.Id
}

$Deadline = [DateTime]::UtcNow.AddSeconds(30)
while ([DateTime]::UtcNow -lt $Deadline) {
    if ((Test-Port 8020) -and (Test-Port 3020)) { break }
    Start-Sleep -Milliseconds 400
}

if (-not ((Test-Port 8020) -and (Test-Port 3020))) {
    throw "CreatorLens did not start within 30 seconds."
}

Start-Process "http://localhost:3020"
