# Use the existing exact-byte collector with this milestone's own manifest.
# Normal Windows TLS validation; cached/raw sources are never overwritten.
param([string]$ManifestPath='data/site_energy/2026-10-23/source_manifest.json')
$ErrorActionPreference='Stop'
& (Join-Path $PSScriptRoot 'collect_power_actuals.ps1') -ManifestPath $ManifestPath
