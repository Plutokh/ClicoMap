"""Review hourly TOPIS counts into an auditable daily panel, preserving gaps."""
from pathlib import Path
from datetime import datetime
import hashlib
import json
import math
import re
import sys
import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'data/traffic_history/2026-10-25'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse(path, source, district_codes):
    workbook = openpyxl.load_workbook(path,read_only=True,data_only=True)
    sheets = [s for s in workbook if s.max_column==30 and next(s.iter_rows(values_only=True))[0]=='일자']
    if len(sheets)!=1:
        raise ValueError('Expected one station/hour sheet')
    sheet = sheets[0]
    if list(next(sheet.iter_rows(values_only=True))[6:]) != [f'{h}시' for h in range(24)]:
        raise ValueError('Hour schema changed')
    locations = {}
    for row in workbook['수집지점 주소 및 좌표'].iter_rows(min_row=2,values_only=True):
        if row[0] is None:
            continue
        if str(row[0]) in locations:
            raise ValueError('Duplicate station metadata')
        locations[str(row[0])] = row
    records = []
    for row_number,row in enumerate(sheet.iter_rows(min_row=2,values_only=True),2):
        if row[0] is None:
            continue
        day = datetime.strptime(str(int(row[0])),'%Y%m%d').date()
        if day.strftime('%Y-%m') != source['observation_month']:
            raise ValueError('Date outside source month')
        loc = locations.get(str(row[3]))
        if loc is None:
            raise ValueError('Missing station address/coordinates')
        address = str(loc[5] or '')
        found = re.search(r'(\S+구)',address)
        district = found.group(1) if found else ''
        # Only exact source-address district matches; no nearest-road or border transfer.
        # Observed city spelling variants; preserve the published address itself.
        region = district_codes.get(district,'') if re.match(r'^서울(?:특별시|시)?(?:[\s,]|$)',address) else ''
        counts = row[6:30]
        if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v) or v<0 or int(v)!=v) for v in counts):
            raise ValueError('Invalid hourly count')
        values = [int(v) for v in counts if v is not None]
        all_zero = len(values)==24 and sum(values)==0
        full = len(values)==24 and not all_zero
        identity = [str(row[3]),str(row[2]),str(row[4]),str(row[5]),region,loc[3],loc[4]]
        records.append(dict(date=day.isoformat(),region=region,district=district,station_id=str(row[3]),
            station_name=str(row[2]),direction=str(row[4]),movement=str(row[5]),latitude=loc[3],longitude=loc[4],
            address=address,station_key=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest(),
            reported_day_label=str(row[1]),calendar_weekday=day.weekday(),valid_hours=len(values),expected_hours=24,
            published_zero_hours=sum(v==0 for v in values),all_zero_suspect=all_zero,
            partial_hour_sum=sum(values) if values else None,complete_day_count=sum(values) if full else None,
            source_id=source['id'],source_sha256=source['sha256'],source_file=source['path'],
            source_sheet=sheet.title,source_row=row_number))
    workbook.close()
    return pd.DataFrame(records)


def main():
    manifest = json.loads((OUT/'source_manifest.json').read_text('utf-8'))
    for source in manifest['sources']:
        path = ROOT/source['path']
        if sha(path)!=source['sha256'] or path.stat().st_size!=source['bytes']:
            raise ValueError('Frozen source differs')
    geo = ROOT/'clicomap/data/static/sgg.geojson'
    props = [f['properties'] for f in json.loads(geo.read_text('utf-8'))['features']]
    codes = {p['sgg_short_name']:p['sgg_code'] for p in props if p['sido_code']=='11'}
    panel = pd.concat([parse(ROOT/s['path'],s,codes)
        for s in manifest['sources'] if s.get('observation_month')],ignore_index=True)
    keys = ['date','station_id','direction','movement']
    if panel.duplicated(keys).any():
        raise ValueError('Duplicate station-direction-movement day')
    path = OUT/'raw/daily-v2.parquet'
    panel.sort_values(['date','station_key']).to_parquet(path,index=False)
    stats = []
    for month,part in panel.groupby(panel.date.str[:7],sort=True):
        stats.append(dict(month=month,rows=len(part),stations=part.station_id.nunique(),
            districts=part.loc[part.region.ne(''),'region'].nunique(),complete_days=int(part.complete_day_count.notna().sum()),
            missing_hours=int((24-part.valid_hours).sum()),all_zero_suspect_days=int(part.all_zero_suspect.sum()),
            unmapped_rows=int(part.region.eq('').sum())))
    result = dict(version=2,reviewed_on='2026-10-25',grain='station_direction_movement_KST_calendar_day',
        panel=dict(path=path.relative_to(ROOT).as_posix(),sha256=sha(path),rows=len(panel)),months=stats,duplicate_keys=0,
        address_mapping=dict(file=geo.relative_to(ROOT).as_posix(),sha256=sha(geo),method='exact district plus observed Seoul city-prefix variants; original address preserved; boundary effects not verified',
            reviewed_aliases=[dict(station_id='D-10',address_raw='서울시, 노원구 공릉동 280-2',region='11350'),
                              dict(station_id='B-32',address_raw='서울 강서구 개화동 280-2',region='11500')]),
        hourly_definition='0시 means 00:00 through 01:00 in the published legend; 24 source cells form the calendar day.',
        zeros='Published numeric zero retained. All-24-hour zero days flagged suspect and excluded from complete totals; absence of traffic not independently verified.',
        day_label='Source weekday labels mark public holidays as 일. Calendar weekday is separately derived; holiday matching is not assumed.',
        measurement_boundary='Published detector station passages. Not unique vehicles, fuel/age VKT, district total, compliance, or measured policy effect.',
        sources=[dict(id=s['id'],path=s['path'],sha256=s['sha256'],bytes=s['bytes'],url=s['url'],
            observation_month=s.get('observation_month'),publication_date=s.get('publication_date'),reused=s.get('reused',False))
            for s in manifest['sources']],code_sha256=sha(Path(__file__)))
    (OUT/'validation-v2.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    print(json.dumps(dict(months=stats,rows=len(panel),duplicates=0),ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
