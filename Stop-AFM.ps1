# Stop only the recorded server belonging to this project. This terminates the process; it is not the scan Stop button.
$ErrorActionPreference = 'Stop'
$pidFile = Join-Path $PSScriptRoot 'server.pid'
if (-not (Test-Path -LiteralPath $pidFile)) { Write-Output 'No background application was recorded. Close its terminal with Ctrl+C.'; exit }
$applicationProcessId = [int](Get-Content -LiteralPath $pidFile -Raw)
$applicationEntry = Join-Path $PSScriptRoot 'start.py'
# Verify the command line before terminating a PID that may have been reused by another program.
$applicationProcess = Get-CimInstance Win32_Process -Filter ("ProcessId = " + $applicationProcessId)
if ($applicationProcess -and $applicationProcess.CommandLine.Contains($applicationEntry)) {
    Stop-Process -Id $applicationProcessId
    Write-Output 'SThJump Studio stopped. Saved experiment data is retained.'
} else { Write-Output 'The recorded application process is no longer running.' }
