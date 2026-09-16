"""Collect published annual FIRMS CSVs with source hashes; no authentication.

The inventory is authoritative for availability. Missing years are NOT zero fires.
Raw country files are preserved, including non-vegetation hotspot types.
"""
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'clicomap/data/raw/model_improvement_2026-09-12'
BASE = 'https://firms.modaps.eosdis.nasa.gov/data/country'


def download(name, url, kind='data'):
    subprocess.run([sys.executable, str(ROOT / 'scripts/collect_public_data.py'),
                    'firms/' + name, url, '--destination', str(DEST),
                    '--source-page', 'https://firms.modaps.eosdis.nasa.gov/country/',
                    '--kind', kind, '--max-mib', '100', '--note',
                    'VIIRS S-NPP annual standard product. Hotspots are not smoke emissions; '
                    'no detection is not proof of no fire. Availability must be checked by year.'], check=True)


def main():
    download('yearly_summary_files.txt', BASE + '/yearly_summary_files.txt', 'metadata')
    download('AttributesReadme.txt', BASE + '/AttributesReadme.txt', 'documentation')
    inventory = (DEST / 'firms/yearly_summary_files.txt').read_text(encoding='utf-8-sig')
    names = {r['filename'] for r in csv.DictReader(io.StringIO(inventory))}
    missing = []
    for year in range(2018, 2027):
        for country in ['Republic_of_Korea', 'Dem_Rep_Korea', 'China']:
            name = f'viirs-snpp_{year}_{country}.csv'
            if name not in names:
                missing.append(name)
                continue
            download(name, f'{BASE}/viirs-snpp/{year}/{name}')
    print(json.dumps({'unavailable_in_public_annual_inventory': missing}))


if __name__ == '__main__':
    main()
