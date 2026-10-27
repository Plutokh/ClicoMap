# Re-fetch public originals with Windows' normal TLS validation. Never overwrite
# a cached original or accept changed live bytes as the frozen source.
param([string]$ManifestPath='data/power_actuals/2026-10-23/source_manifest.json')
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$manifestData=Get-Content -LiteralPath (Join-Path $projectRoot $ManifestPath) -Raw -Encoding utf8 | ConvertFrom-Json
$rawRoot=Join-Path $projectRoot 'clicomap/data/raw/site_cost_followup_2026-10-23'
$tempRoot=Join-Path $projectRoot 'tmp/planning/power-actuals/collection'
New-Item -ItemType Directory -Force -Path $rawRoot,$tempRoot | Out-Null
foreach ($sourceRow in $manifestData.sources) {
    if ([IO.Path]::GetFileName($sourceRow.name) -ne $sourceRow.name) { throw 'Invalid source filename' }
    $rawTarget=Join-Path $rawRoot $sourceRow.name
    if (Test-Path -LiteralPath $rawTarget) {
        if ((Get-FileHash -LiteralPath $rawTarget -Algorithm SHA256).Hash.ToLowerInvariant() -ne $sourceRow.sha256) { throw "Cached source differs: $($sourceRow.name)" }
        Write-Output "Verified cache: $($sourceRow.name)"
        continue
    }
    $downloadPath=Join-Path $tempRoot ([guid]::NewGuid().ToString()+'.download')
    $requestArgs=@{Uri=$sourceRow.url;Method=$sourceRow.method;TimeoutSec=60;OutFile=$downloadPath;PassThru=$true}
    if ($sourceRow.method -eq 'POST') {
        $formValues=@{}
        foreach ($property in $sourceRow.form.PSObject.Properties) { $formValues[$property.Name]=[string]$property.Value }
        $requestArgs.Body=$formValues
    }
    $response=Invoke-WebRequest @requestArgs
    $digest=(Get-FileHash -LiteralPath $downloadPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($response.StatusCode -ne 200 -or $digest -ne $sourceRow.sha256) {
        throw "Live source changed; frozen cache unchanged. Inspect candidate: $downloadPath"
    }
    $payloadBytes=[IO.File]::ReadAllBytes($downloadPath)
    $stream=[IO.File]::Open($rawTarget,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
    try { $stream.Write($payloadBytes,0,$payloadBytes.Length) } finally { $stream.Dispose() }
    $receiptMeta=@{name=$sourceRow.name;url=$sourceRow.url;source_page=$sourceRow.source_page;method=$sourceRow.method;form=$sourceRow.form;transport='PowerShell Invoke-WebRequest; Windows default certificate validation';retrieved_at_utc=[DateTime]::UtcNow.ToString('o');status_code=200;bytes=$payloadBytes.Length;sha256=$digest}
    $receiptPath=$rawTarget+'.source.json'
    $stream=[IO.File]::Open($receiptPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
    try {
        $payloadBytes=[Text.Encoding]::UTF8.GetBytes(($receiptMeta|ConvertTo-Json -Depth 10))
        $stream.Write($payloadBytes,0,$payloadBytes.Length)
    } finally { $stream.Dispose() }
    Write-Output "Collected exact original: $($sourceRow.name)"
}
