"""Reproduce the reviewed plant/unit/month subset from the frozen provider CSV."""

import csv
import hashlib
import io
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.power_stack_history import FACILITIES, LAST_YEAR, PATH, SOURCE


RAW = ROOT / 'clicomap/data/raw/public_collection_2026-09-09/industry/kospo_emissions_2010_2025.csv'
COLUMNS = {'dust':'총먼지 배출량','nox':'질소산화물 배출량','sox':'황산화물 배출량'}


def normalize(body):
    if hashlib.sha256(body).hexdigest()!=SOURCE['raw_sha256']:
        raise ValueError('Provider file differs from the reviewed source.')
    plants = {'한국남부발전㈜'+name:(facility,start) for facility,(name,_,_,start) in FACILITIES.items()}
    reader = csv.DictReader(io.StringIO(body.decode('cp949')))
    if reader.fieldnames!=['사업장명','호기','년월',COLUMNS['sox'],COLUMNS['nox'],COLUMNS['dust']]:
        raise ValueError('Unexpected provider columns.')
    rows = {}
    for source_row,raw in enumerate(reader,2):
        if raw['사업장명'] not in plants:
            continue
        facility,start = plants[raw['사업장명']]
        month,unit = raw['년월'],raw['호기']
        if month<f'{start}-01':
            continue
        key = facility,month,unit
        if key in rows or not all(raw[column].isdigit() for column in COLUMNS.values()):
            raise ValueError(f'Unexpected numeric or duplicate source row {source_row}.')
        rows[key] = dict(facility=facility,month=month,unit=unit,source_row=source_row,
                         **{key:int(raw[column]) for key,column in COLUMNS.items()})
    expected = {(site,f'{year}-{month:02}',unit) for site,(_,_,units,start) in FACILITIES.items()
                for year in range(start,LAST_YEAR+1) for month in range(1,13) for unit in units}
    if set(rows)!=expected:
        raise ValueError('Review missing or extra plant-unit-month keys.')
    return [rows[key] for key in sorted(rows)]


if __name__=='__main__':
    rows = normalize(RAW.read_bytes())
    PATH.parent.mkdir(parents=True,exist_ok=True)
    with PATH.open('w',encoding='utf-8',newline='') as handle:
        writer = csv.DictWriter(handle,fieldnames=list(rows[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(f'{len(rows)} plant-unit-month rows: {hashlib.sha256(PATH.read_bytes()).hexdigest()}')
