# Start the separate simulation-only manual GUI.
$ErrorActionPreference = 'Stop'
$pythonExecutable = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExecutable)) { $pythonExecutable = 'python' }
& $pythonExecutable (Join-Path $PSScriptRoot 'start_manual.py') --open
