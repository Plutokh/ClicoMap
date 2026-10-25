# Public original requests only. Changed live responses remain candidates, never replacements.
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$manifest = Get-Content (Join-Path $repo 'data/operator_finance/2026-10-26/source_manifest.json') -Raw -Encoding utf8 | ConvertFrom-Json
foreach ($source in $manifest.sources) {
    $target = Join-Path $repo $source.path
    if (-not (Test-Path -LiteralPath $target)) {
        New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
        $candidate = $target + '.candidate'
        Invoke-WebRequest -UseBasicParsing -Method Get -Uri $source.url -OutFile $candidate
        if ((Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLower() -ne $source.sha256) {
            throw "Changed response retained at $candidate; original not replaced."
        }
        Move-Item -LiteralPath $candidate -Destination $target
    }
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLower() -ne $source.sha256 -or
        (Get-Item -LiteralPath $target).Length -ne $source.bytes) { throw "Original differs: $($source.id)" }
    Write-Output "Verified $($source.id)"
}
foreach ($source in $manifest.reused_sources) {
    $target = Join-Path $repo $source.path
    if (-not (Test-Path -LiteralPath $target)) { throw 'Restore the existing bus_operations sources and run its builder first.' }
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLower() -ne $source.sha256) { throw "Reused source differs: $($source.id)" }
}
