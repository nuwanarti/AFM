# Start the local virtual workspace; prefer the project Python environment and open its browser.
$ErrorActionPreference = 'Stop'
$projectDirectory = $PSScriptRoot
# Selection order: project virtual environment, local Conda Python, then Python on PATH.
$pythonCandidates = @(
    (Join-Path $projectDirectory '.venv\Scripts\python.exe'),
    (Join-Path $env:USERPROFILE 'AppData\Local\miniconda3\python.exe')
)
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCommand) { $pythonCandidates += $pythonCommand.Source }
$selectedPython = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $selectedPython) { throw 'Install Python 3.11 or later, then install requirements.txt.' }
& $selectedPython (Join-Path $projectDirectory 'start.py') --open
