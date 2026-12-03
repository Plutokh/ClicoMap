"""Normalize the reviewed KOWEPO CSV while keeping empty values and raw row IDs."""

import argparse
import csv
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.western_stack_history import END, FACILITIES, PATH, SOURCE, START


FIELDS = {'mwh':('발전량(MWh)',1),'dust':('먼지(TSP)',1000),'nox':('NOx',1000),'sox':('SOx',1000)}


def extract(blob):
    if sha256(blob).hexdigest()!=SOURCE['raw_sha256']:
        raise ValueError('The supplied KOWEPO archive is not the reviewed release.')
    reader = csv.DictReader(StringIO(blob.decode('utf-8-sig')))
    if reader.fieldnames!=['발전소','호기','날짜','발전용량(MW)','발전량(MWh)','SOx','NOx','먼지(TSP)','비고']:
        raise ValueError('Unexpected columns.')
    sites = {value[2]:(site,value[3]) for site,value in FACILITIES.items()}
    output = []
    seen = set()
    for line,row in enumerate(reader,2):
        month = row['날짜']
        if not START<=month<=END:
            continue
        site,units = sites[row['발전소']]
        unit = row['호기']
        key = site,month,unit
        if unit not in units or key in seen or not re.fullmatch(r'20\d{2}-(?:0[1-9]|1[0-2])',month):
            raise ValueError(f'Unexpected key at row {line}.')
        seen.add(key)
        values = {}
        for name,(column,factor) in FIELDS.items():
            text = row[column].strip()
            value = Decimal(text)*factor if text else None
            if value is not None and (not value.is_finite() or value<0 or value!=value.to_integral_value()):
                raise ValueError(f'Unexpected {column} at row {line}.')
            values[name] = int(value) if value is not None else None
        output.append(dict(site=site,month=month,unit=unit,source_row=line,**values))
    return output


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw',type=Path)
    rows = extract(parser.parse_args().raw.read_bytes())
    with PATH.open('w',encoding='utf-8',newline='') as handle:
        writer = csv.DictWriter(handle,fieldnames=list(rows[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows),sha256(PATH.read_bytes()).hexdigest())
