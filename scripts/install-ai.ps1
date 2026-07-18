param(
    [switch]$DownloadModels
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ApiRoot = Join-Path $ProjectRoot "services\api"
$Python = Join-Path $ApiRoot ".venv\Scripts\python.exe"
$CacheRoot = Join-Path $ProjectRoot ".cache"
$TempRoot = Join-Path $CacheRoot "tmp"

$env:PIP_CACHE_DIR = Join-Path $CacheRoot "pip"
$env:HF_HOME = Join-Path $CacheRoot "huggingface"
$env:HF_HUB_CACHE = Join-Path $env:HF_HOME "hub"
$env:MODELSCOPE_CACHE = Join-Path $CacheRoot "modelscope"
$env:TORCH_HOME = Join-Path $CacheRoot "torch"
$env:TEMP = $TempRoot
$env:TMP = $TempRoot

foreach ($Directory in @(
    $env:PIP_CACHE_DIR,
    $env:HF_HOME,
    $env:HF_HUB_CACHE,
    $env:MODELSCOPE_CACHE,
    $env:TORCH_HOME,
    $TempRoot
)) {
    New-Item -ItemType Directory -Force -Path $Directory | Out-Null
}

if (-not (Test-Path -LiteralPath $Python)) {
    & (Join-Path $PSScriptRoot "prepare.ps1")
}

# CUDA 12.6 is compatible with the current RTX 4060 and installed NVIDIA 560 driver.
$WheelRoot = Join-Path $CacheRoot "wheels"
$TorchWheel = Join-Path $WheelRoot "torch-2.12.1+cu126-cp312-cp312-win_amd64.whl"
$TorchWheelSize = 2620768231
$TorchWheelHash = "71ee0eca3bde3a4067dfbc28c705b914d0773edd29ac4a634ad5e7a07f336aa1"
$TorchWheelUrl = "https://download-r2.pytorch.org/whl/cu126/torch-2.12.1%2Bcu126-cp312-cp312-win_amd64.whl"
$TorchWheelName = Split-Path -Leaf $TorchWheel
New-Item -ItemType Directory -Force -Path $WheelRoot | Out-Null

if (-not (Test-Path -LiteralPath $TorchWheel) -or (Get-Item -LiteralPath $TorchWheel).Length -ne $TorchWheelSize) {
    $Aria2 = Get-Command aria2c.exe -ErrorAction SilentlyContinue
    if ($Aria2) {
        $ProxyBackup = @{}
        foreach ($Name in @("ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY")) {
            $ProxyBackup[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process")
            [Environment]::SetEnvironmentVariable($Name, $null, "Process")
        }
        try {
            & $Aria2.Source `
                --dir=$WheelRoot `
                --out=$TorchWheelName `
                --continue=true `
                --split=16 `
                --max-connection-per-server=16 `
                --min-split-size=1M `
                --file-allocation=none `
                --checksum="sha-256=$TorchWheelHash" `
                $TorchWheelUrl
        } finally {
            foreach ($Name in $ProxyBackup.Keys) {
                [Environment]::SetEnvironmentVariable($Name, $ProxyBackup[$Name], "Process")
            }
        }
    }
}

if ((Test-Path -LiteralPath $TorchWheel) -and (Get-Item -LiteralPath $TorchWheel).Length -eq $TorchWheelSize) {
    & $Python -m pip install --timeout 600 --retries 20 $TorchWheel
} else {
    & $Python -m pip install --timeout 600 --retries 20 torch==2.12.1 `
        --index-url https://download.pytorch.org/whl/cu126
}
& $Python -m pip install --timeout 600 --retries 20 qwen-asr==0.0.6

if ($DownloadModels) {
    & $Python -m pip install --timeout 600 --retries 20 modelscope
    $ModelScope = Join-Path $ApiRoot ".venv\Scripts\modelscope.exe"
    $ModelRoot = Join-Path $ProjectRoot "models"
    New-Item -ItemType Directory -Force -Path $ModelRoot | Out-Null
    & $ModelScope download --model Qwen/Qwen3-ASR-1.7B --local_dir (Join-Path $ModelRoot "Qwen3-ASR-1.7B")
    & $ModelScope download --model Qwen/Qwen3-ASR-0.6B --local_dir (Join-Path $ModelRoot "Qwen3-ASR-0.6B")
    & $ModelScope download --model Qwen/Qwen3-ForcedAligner-0.6B --local_dir (Join-Path $ModelRoot "Qwen3-ForcedAligner-0.6B")
}

& $Python -c "import torch; from qwen_asr import Qwen3ASRModel; print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'unavailable')"
