"""Read a small directional slice from the verified Seoul traffic archive."""

from functools import lru_cache
import json

import pandas as pd

from clicomap.data_access.paths import REPOSITORY
from clicomap.data_access.traffic_clock import FIELDS, PANEL, _counts, revisions, verified_archive
from clicomap.planning.traffic_clock import _validate_row


NEARBY = ('D-22','D-24','D-26')


def observations(fields):
    stamp = fields.get('observation_date')
    if not stamp:
        return None
    areas=tuple(fields[key]['code'] for key in ('a','b') if key in fields)
    detectors=tuple(fields.get('detectors', ()))
    if not detectors and set(areas)=={'11530','11545'}:
        detectors=NEARBY
    if not areas or not any(area.startswith('11') for area in areas):
        return dict(date=stamp,rows=[],scope='서울 관측 원장 밖의 지역',digest=None)
    if stamp[:7] not in ('2024-01','2025-01'):
        return dict(date=stamp,rows=[],scope='보존 관측월 밖의 날짜',digest=None)
    if not detectors:
        return dict(date=stamp,rows=[],scope='비교할 관측 검지기를 지정해 주세요',digest=None)
    try:
        return _read(stamp,detectors,revisions())
    except (OSError,ValueError,KeyError):
        return dict(date=stamp,rows=[],scope='보존 원장과 출처를 확인할 수 없음',digest=None)


@lru_cache(maxsize=16)
def _read(stamp, detectors, revision):
    manifest,validation=verified_archive(REPOSITORY)
    sources={item['id']:item for item in manifest['sources']}
    frame=pd.read_parquet(REPOSITORY/PANEL,filters=[('date','==',stamp),('station_id','in',detectors)])
    if set(frame.columns)!=set(FIELDS) or frame.duplicated(['date','station_key']).any():
        raise ValueError('같은 관측 날짜와 지점 키가 중복됐습니다.')
    rows=json.loads(frame.to_json(orient='records',force_ascii=False,double_precision=15))
    for row in rows:
        row['hourly_counts']=_counts(row['hourly_counts'])
        _validate_row(row,sources,row['region'])
    rows.sort(key=lambda row:(row['station_id'],row['direction'],row['movement']))
    return dict(date=stamp,rows=rows,scope='공개 검지기 지점·방향별 통과량',digest=validation['panel']['sha256'])
