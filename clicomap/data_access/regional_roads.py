"""Frozen non-Seoul observations; no automatic age/fuel or point/link join."""
import csv
from hashlib import sha256
import json
from pathlib import Path

from clicomap.planning.road_observations import categories

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT/'data/regional_roads/2026-10-22'
COUNT_COLUMNS = ('total','passenger','van','taxi','bus_medium','bus_large','motorcycle',
                 'truck_small','truck_medium','truck_large','special','speed_cell')
UNIT_LABELS={'vehicles/window':'대/선택 관측 시간구간','vehicles/survey_day':'대/조사일(24시간)',
             'vehicles/12h':'대/12시간','vehicles/lane/hour':'대/차로·시간'}


def load_regional_roads(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path/'audit.json').read_text(encoding='utf-8'))
    for name in ('volume_records.csv','speed_records.csv','source_manifest.json','join_assessment.json'):
        if sha256((path/name).read_bytes()).hexdigest() != audit['outputs'][name]:
            raise ValueError('지역 도로 자료 해시가 변경됐습니다. 자료를 다시 검토하세요.')
    manifest = json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    sources = {r['name']:r for r in manifest['sources']}
    def read(name, numeric):
        with (path/name).open(encoding='utf-8', newline='') as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            for key in numeric:
                row[key] = float(row[key]) if row.get(key) not in (None,'') else None
            receipt = sources[row['source_file']]
            row['source_sha256'] = receipt['sha256']
            row['source_url'] = receipt['source_page']
        return rows
    volumes = read('volume_records.csv', COUNT_COLUMNS)
    speeds = read('speed_records.csv', ('speed_kmh','source_length_km'))
    versions = dict(bundle='regional_roads_2026-10-22', **{name: audit['outputs'][name]
                    for name in ('volume_records.csv','speed_records.csv','source_manifest.json','join_assessment.json')})
    return volumes, speeds, versions


def for_region(rows, region):
    return [dict(row) for row in rows if row['region_code']==str(region)[:2]]
