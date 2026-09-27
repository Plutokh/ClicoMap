param([switch]$Offline, [switch]$Refresh)
$ErrorActionPreference = 'Stop'
$caseRoot = Split-Path -Parent $PSScriptRoot
$casePython = Join-Path $caseRoot '.venv-policy/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $casePython)) {
    throw 'Project Python is missing. Follow README environment setup first.'
}
if ($Offline -and $Refresh) { throw 'Choose Offline or Refresh, not both.' }
$caseArgs = @((Join-Path $caseRoot 'scripts/research/validate_policy_cases.py'))
if ($Offline) { $caseArgs += '--offline' }
if ($Refresh) { $caseArgs += '--refresh' }
& $casePython @caseArgs
exit $LASTEXITCODE
