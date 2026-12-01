param([switch]$Mailbox, [switch]$SkipInstall)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$taskPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$taskDirectory = Join-Path $PSScriptRoot '.local\commissioning'
New-Item -ItemType Directory -Force -Path $taskDirectory | Out-Null

# Use an isolated 64-bit Python 3.11/3.12 environment; never copy a venv across PCs.
if (-not (Test-Path -LiteralPath $taskPython)) {
    $taskCreated = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($taskVersion in @('-3.12', '-3.11')) {
            try {
                & py $taskVersion -c "import sys; assert sys.maxsize > 2**32" 2>$null
            } catch { continue }
            if ($LASTEXITCODE -eq 0) {
                & py $taskVersion -m venv .venv
                if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
                $taskCreated = $true
                break
            }
        }
    }
    if (-not $taskCreated -and (Get-Command python -ErrorAction SilentlyContinue)) {
        & python -c "import sys; assert sys.version_info[:2] in [(3,11),(3,12)] and sys.maxsize > 2**32"
        if ($LASTEXITCODE -eq 0) {
            & python -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
            $taskCreated = $true
        }
    }
    if (-not $taskCreated) { throw 'Install 64-bit Python 3.12 or 3.11, then run this script again.' }
}
if (-not $SkipInstall) {
    & $taskPython -m pip install -r requirements-hardware.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed; no USB connection was attempted.' }
}
& $taskPython afm_cli.py environment | Set-Content -LiteralPath (Join-Path $taskDirectory 'environment.json') -Encoding UTF8
if ($LASTEXITCODE -ne 0) { throw 'Python environment check failed.' }

# This probe sends request messages only, and writes full results to an ignored local file.
$taskResult = Join-Path $taskDirectory 'probe.json'
& $taskPython afm_cli.py --enable-hardware probe --output $taskResult
$taskProbeExit = $LASTEXITCODE
Write-Host "Full connection results: $taskResult"
# Keep a short local report for text-based handoff without publishing device IDs.
& $taskPython -c "import json,pathlib; p=pathlib.Path('.local/commissioning/probe.json'); r=json.loads(p.read_text(encoding='utf-8-sig')); d=r.get('result',{}); print('Connection check:',r.get('ok')); [print(x.get('serial'),x.get('identity',{}).get('model_no'),x.get('ok'),x.get('error',''),x.get('piezo',{}).get('control_mode',''),x.get('detector',{}).get('mode','')) for x in d.get('devices',[])]; print(r.get('error',''))" | Tee-Object -FilePath (Join-Path $taskDirectory 'summary.txt')
if ($taskProbeExit -ne 0) { throw 'Connection check incomplete. Read probe.json; no movement was requested.' }
if ($Mailbox) {
    # Mailbox remains read-only. Physical movement needs a separate explicit CLI launch.
    & $taskPython afm_cli.py --enable-hardware serve
    exit $LASTEXITCODE
}
