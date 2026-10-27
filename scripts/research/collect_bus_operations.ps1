# Restore only the exact public requests in the frozen manifest. Never overwrite a changed original.
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$manifest = Get-Content (Join-Path $repo 'data/bus_operations/2026-10-25/source_manifest.json') -Raw -Encoding utf8 | ConvertFrom-Json
foreach ($source in $manifest.sources) {
    $target = Join-Path $repo $source.path
    if (-not (Test-Path -LiteralPath $target)) {
        New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
        $candidate = $target + '.candidate'
        $args = @{ UseBasicParsing=$true; Uri=$source.url; Method=$source.method; OutFile=$candidate }
        if ($source.method -eq 'POST') {
            $body = @{}
            foreach ($field in $source.body.PSObject.Properties) { $body[$field.Name] = [string]$field.Value }
            $args.Body = $body
        }
        Invoke-WebRequest @args
        if ((Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLower() -ne $source.sha256) {
            throw "Changed live response retained at $candidate; frozen source not replaced."
        }
        Move-Item -LiteralPath $candidate -Destination $target
    }
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLower() -ne $source.sha256 -or
        (Get-Item -LiteralPath $target).Length -ne $source.bytes) { throw "Source differs: $($source.id)" }
    Write-Output "Verified $($source.id)"
}
