$ErrorActionPreference = "SilentlyContinue"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RuntimeRoot = Join-Path $ProjectRoot ".runtime"

function Get-CreatorLensListenerIds {
    $Ids = foreach ($Line in (netstat -ano)) {
        if ($Line -match '^\s*TCP\s+\S+:(?:3020|8020)\s+\S+\s+LISTENING\s+(\d+)\s*$') {
            [int]$Matches[1]
        }
    }
    return @($Ids | Sort-Object -Unique)
}

$FoundPidFile = $false
$RecordedProcessIds = @()
foreach ($Name in @("api", "web")) {
    $PidFile = Join-Path $RuntimeRoot "$Name.pid"
    if (Test-Path -LiteralPath $PidFile) {
        $FoundPidFile = $true
        $RecordedProcessIds += [int](Get-Content -LiteralPath $PidFile -Raw)
        Remove-Item -LiteralPath $PidFile -Force
    }
}

# Older or manually started CreatorLens processes may predate the PID files.
# With normal PID files present, the two ports are reserved for this workspace;
# stopping the actual listeners avoids slow or unreliable whole-system tree scans.
$ListenerIds = Get-CreatorLensListenerIds
if ($FoundPidFile) {
    foreach ($ListenerId in $ListenerIds) {
        Stop-Process -Id $ListenerId -Force -ErrorAction SilentlyContinue
    }
    foreach ($RecordedProcessId in $RecordedProcessIds) {
        Stop-Process -Id $RecordedProcessId -Force -ErrorAction SilentlyContinue
    }
} else {
    # PID files can be missing after a crash or an older manual launch. In that
    # uncommon case, inspect only the one or two listener ancestries and stop a
    # listener only when its command chain points back to this exact workspace.
    $EscapedRoot = [Regex]::Escape($ProjectRoot)
    foreach ($ListenerId in $ListenerIds) {
        $CurrentId = $ListenerId
        $CommandChain = @()
        for ($Depth = 0; $Depth -lt 6 -and $CurrentId -gt 0; $Depth++) {
            $ProcessRecord = Get-CimInstance Win32_Process -Filter "ProcessId = $CurrentId"
            if (-not $ProcessRecord) { break }
            $CommandChain += [string]$ProcessRecord.CommandLine
            $CurrentId = [int]$ProcessRecord.ParentProcessId
        }
        $CombinedCommand = $CommandChain -join " `n"
        if (
            $CombinedCommand -match $EscapedRoot -and
            $CombinedCommand -match 'creator_lens\.main:app|next.*\bdev\b|@creator-lens/web'
        ) {
            Stop-Process -Id $ListenerId -Force -ErrorAction SilentlyContinue
        }
    }
}
