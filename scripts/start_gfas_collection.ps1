param(
    [ValidatePattern('^\d{4}-\d{2}-\d{2}$')][string]$Start = '2018-01-01',
    [ValidatePattern('^\d{4}-\d{2}-\d{2}$')][string]$End = '2025-12-03'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $projectRoot '.venv-policy/Scripts/python.exe'
$logDirectory = Join-Path $projectRoot 'clicomap/data/raw/model_improvement_2026-09-12/gfas/regional'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$runStamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$stdoutPath = Join-Path $logDirectory "collection_$runStamp.log"
$stderrPath = Join-Path $logDirectory "collection_$runStamp.error.log"
$env:OMP_NUM_THREADS = '4'
$env:OPENBLAS_NUM_THREADS = '4'
$env:PYTHONUTF8 = '1'
$collectionProcess = Start-Process -FilePath $pythonExe -ArgumentList @(
    '-u','-m','clicomap.pipeline.gfas_collect','run','--start',$Start,'--end',$End
) -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath
[pscustomobject]@{ ProcessId=$collectionProcess.Id; Start=$Start; End=$End; Log=$stdoutPath; ErrorLog=$stderrPath }
