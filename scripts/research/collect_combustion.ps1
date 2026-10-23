# Normal Windows TLS; preserve originals and inspect changed live candidates.
param([string]$ManifestPath='data/combustion/2026-10-23/source_manifest.json')
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$allowedRaw=[IO.Path]::GetFullPath((Join-Path $projectRoot 'clicomap/data/raw'))+[IO.Path]::DirectorySeparatorChar
$sourceManifest=Get-Content -LiteralPath (Join-Path $projectRoot $ManifestPath) -Raw -Encoding utf8 | ConvertFrom-Json
$tempRoot=Join-Path $projectRoot 'tmp/planning/combustion/collection'
New-Item -ItemType Directory -Force -Path $tempRoot | Out-Null
foreach ($row in $sourceManifest.sources) {
    $target=[IO.Path]::GetFullPath((Join-Path $projectRoot $row.path))
    if (-not $target.StartsWith($allowedRaw,[StringComparison]::OrdinalIgnoreCase)) { throw 'Raw target outside workspace raw directory' }
    if (Test-Path -LiteralPath $target) {
        if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant() -ne $row.sha256) { throw "Cached source differs: $($row.id)" }
        Write-Output "Verified existing raw: $($row.id)"
        continue
    }
    $candidate=Join-Path $tempRoot ([guid]::NewGuid().ToString()+'.download')
    $response=Invoke-WebRequest -Uri $row.url -Method GET -TimeoutSec 60 -OutFile $candidate -PassThru
    $digest=(Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($response.StatusCode -ne 200 -or $digest -ne $row.sha256) { throw "Live bytes differ; inspect $candidate. Frozen source unchanged." }
    New-Item -ItemType Directory -Force -Path ([IO.Path]::GetDirectoryName($target)) | Out-Null
    $bytes=[IO.File]::ReadAllBytes($candidate)
    $stream=[IO.File]::Open($target,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
    try { $stream.Write($bytes,0,$bytes.Length) } finally { $stream.Dispose() }
    $receipt=@{name=$row.id;url=$row.url;source_page=$row.source_page;method='GET';transport='Windows default TLS validation';retrieved_at_utc=[DateTime]::UtcNow.ToString('o');status_code=200;bytes=$bytes.Length;sha256=$digest}
    $bytes=[Text.Encoding]::UTF8.GetBytes(($receipt|ConvertTo-Json -Depth 10))
    $stream=[IO.File]::Open(($target+'.source.json'),[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
    try { $stream.Write($bytes,0,$bytes.Length) } finally { $stream.Dispose() }
    Write-Output "Collected exact original: $($row.id)"
}
