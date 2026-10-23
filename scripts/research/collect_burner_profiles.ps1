# Verify cached originals or collect exact public bytes with normal Windows TLS.
# Kim2021 full original was obtained through its public browser Download PDF
# link. A failed challenge/preview response never substitutes for those bytes.
param([string]$ManifestPath='data/burner_profiles/2026-10-23/source_manifest.json')
$ErrorActionPreference='Stop'
& (Join-Path $PSScriptRoot 'collect_combustion.ps1') -ManifestPath $ManifestPath
